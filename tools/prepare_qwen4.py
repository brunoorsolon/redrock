"""Prepare the pinned Qwen4 GSQ-RCO IQ3_XXS trunk and native pack from local files."""
# Fused row ranges adapted from Niko1221 and the Strata contributors (MIT; see LICENSE).
from __future__ import annotations

import argparse
import hashlib
from importlib.metadata import version
import json
from math import prod
import os
from pathlib import Path
import shutil
import subprocess
import sys

import iq_pack

HERE = Path(__file__).resolve().parent
ARCH = "qwen4exp"
MODEL = "ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF"
REVISION = "5ad37d0645bfce69cab202c1077fad1243e25bed"
INPUTS = (
    ("Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS-00001-of-00002.gguf", 15_537_914_144,
     "6c9edd5ee7913f23bb57160408b0f9c7acf9d92354b84dcaba7bdbc0a0e5b033"),
    ("ngram/Qwen4-35B-A3B-ngram-BF16.gguf", 40_960_917_696,
     "7acac59cc1bc60d702b85cb99bee81f9912a011b91e6051f836af5d45f70ad49"),
)
GGUF_REVISION = "db1f382bb25f9cc481893105dbead09c86a52f01"
TABLE = "per_layer_token_embd.weight"
TABLE_SHAPE = (128, 160_003_584)  # GGUF order: 128 BF16 values per row
TRUNK_LAYERS = 40
GIB = 2**30
DISK_RESERVE = 32 * GIB


def identity(path):
    with path.open("rb") as stream:
        return {"bytes": os.fstat(stream.fileno()).st_size,
                "sha256": hashlib.file_digest(stream, "sha256").hexdigest()}


def pinned_input(path, pin):
    name, size, digest = pin
    if not path.is_file() or path.stat().st_size != size or (got := identity(path))["sha256"] != digest:
        raise ValueError(f"{path}: size or SHA-256 does not match pinned {name}")
    return {"path": str(path), "publisher_path": name, **got}


def load_gguf():
    path = Path(os.environ.get("STRATA_GGUF_PY", HERE.parent / "third_party/llama.cpp/gguf-py")).resolve()

    def git(*args):
        return subprocess.check_output(["git", "-C", str(path), *args], text=True, timeout=15).strip()

    if not (path / "gguf/__init__.py").is_file() or git("rev-parse", "HEAD") != GGUF_REVISION or git(
        "status", "--porcelain", "--", "."
    ):
        raise ValueError(f"{path}: expected clean gguf-py at llama.cpp {GGUF_REVISION}")
    sys.path.insert(0, str(path))
    import gguf

    if Path(gguf.__file__).resolve() != path / "gguf/__init__.py":
        raise ValueError("gguf-py was loaded from outside the pinned checkout")
    return gguf, path


def read_shard(gguf, path):
    reader = gguf.GGUFReader(path, mode="r")
    if reader.endianess != gguf.GGUFEndian.LITTLE or reader.fields["GGUF.version"].contents() != 3:
        raise ValueError(f"{path}: expected little-endian GGUF v3")
    end = int(reader.data_offset)
    for t in sorted(reader.tensors, key=lambda t: t.data_offset):
        block, size = iq_pack.G.BLOCK_GEOMETRY[t.tensor_type.name]
        shape = [int(d) for d in t.shape]
        extent = t.data_offset + t.n_bytes
        if (not shape or min(shape) < 1 or shape[0] % block
                or t.n_bytes != prod(shape) // block * size
                or not end <= t.data_offset <= extent <= reader.data.nbytes
                or t.data_offset % reader.alignment):
            raise ValueError(f"{path}: invalid shape or data extent for {t.name}")
        end = extent
    return reader


def describe(t):
    return {"name": t.name, "type": t.tensor_type.name, "shape": [int(n) for n in t.shape]}


def field_value(reader, key):
    field = reader.get_field(key)
    return field.contents() if field is not None else None


def trunk_writer(gguf, trunk, ple, path):
    def meta(key):
        return field_value(trunk, key)

    n = TRUNK_LAYERS
    prefix = ARCH + "."
    total = len(trunk.tensors) + len(ple.tensors)
    for i, reader in enumerate((trunk, ple)):
        if [field_value(reader, "split." + k) for k in ("no", "count", "tensors.count")] != [i, 2, total]:
            raise ValueError(f"invalid split metadata in Qwen4 shard {i + 1}")
    if (meta("general.architecture") != ARCH or meta(prefix + "block_count") != n + 1
            or meta(prefix + "nextn_predict_layers") != 1):
        raise ValueError("expected Qwen4 trunk plus one in-file MTP block")
    if (len(ple.tensors) != 1 or ple.tensors[0].name != TABLE
            or ple.tensors[0].tensor_type != gguf.GGMLQuantizationType.BF16
            or tuple(ple.tensors[0].shape) != TABLE_SHAPE or meta(prefix + "ple.layers") != [1]):
        raise ValueError("expected the BF16 PLE table alone in shard 2, for trunk layer 1")
    if not (meta("tokenizer.ggml.tokens") and meta("tokenizer.chat_template")):
        raise ValueError("shard 1 lacks embedded vocabulary or chat template")

    ratios = meta(prefix + "attention.compress_ratios")
    recurrent = meta(prefix + "attention.recurrent_layers")
    if (ratios != [0, 0, 0, 4] * 10 + [4]
            or (recurrent is not None and recurrent != [r == 0 for r in ratios])):
        raise ValueError("invalid Qwen4 recurrent/compression metadata")
    w = gguf.GGUFWriter(path, arch=ARCH)
    w.data_alignment = int(trunk.alignment)
    changed = {}
    for key, f in trunk.fields.items():
        if key.startswith("GGUF.") or key == "general.architecture":
            continue
        value = f.contents()
        if key.startswith("split.") or key == prefix + "nextn_predict_layers":
            changed[key] = {"input": value, "output": None}
            continue
        if key == prefix + "block_count":
            changed[key] = {"input": value, "output": n}
            value = n
        if key in (prefix + "attention.compress_ratios", prefix + "attention.recurrent_layers"):
            changed[key] = {"input": value, "output": value[:n]}
            value = value[:n]
        w.add_key_value(key, value, *f.types)

    hidden, state, groups, inner, hc, rank = (meta(prefix + k) for k in (
        "embedding_length", "ssm.state_size", "ssm.group_count", "ssm.inner_size",
        "hyper_connection.count", "hyper_connection.low_rank"))
    if any(type(x) is not int or x < 1 for x in (hidden, state, groups, inner, hc, rank)) or inner % state:
        raise ValueError("invalid dimensions for Qwen4 fused projections")
    heads = inner // state
    # MIT Strata qwen4_split_gguf.py (e654c315); llama.cpp create_merged stores A rows then B rows.
    splits = {}
    for i, ratio in enumerate(ratios[:n]):
        b = f"blk.{i}."
        for stem in ("hc_attn_", "hc_ffn_"):
            splits[b + stem + "down_inject.weight"] = (hidden * hc, b + stem + "down", rank,
                                                        b + stem + "inject", hc)
        if ratio == 0:
            splits[b + "attn_qkv_gate.weight"] = (hidden, b + "attn_qkv", 2 * state * groups + inner,
                                                  b + "attn_gate", inner)
            splits[b + "ssm_beta_alpha.weight"] = (hidden, b + "ssm_beta", heads, b + "ssm_alpha", heads)
    names = {t.name for t in trunk.tensors}
    if TABLE in names or not splits.keys() <= names or not any(name.startswith(f"blk.{n}.") for name in names):
        raise ValueError("shard 1 lacks expected fused/MTP tensors or duplicates the PLE table")

    mapping, dense_upper = [], 0
    for t in trunk.tensors:
        src = describe(t)
        outputs = []
        if t.name in splits:
            width, a, rows_a, b, rows_b = splits[t.name]
            if src["shape"] != [width, rows_a + rows_b]:
                raise ValueError(f"{t.name}: expected fused shape {[width, rows_a + rows_b]}")
            for stem, begin, end in ((a, 0, rows_a), (b, rows_a, rows_a + rows_b)):
                name = stem + ".weight"
                w.add_tensor(name, t.data[begin:end], raw_dtype=t.tensor_type)
                outputs.append({"name": name, "type": src["type"], "shape": [width, end - begin],
                                "source_rows": [begin, end]})
        elif not t.name.startswith(f"blk.{n}."):
            w.add_tensor(t.name, t.data, raw_dtype=t.tensor_type)
            outputs.append(src)
        for dst in outputs:
            if not iq_pack.is_expert(dst["name"]) and (dst["type"] in iq_pack.FLOAT or iq_pack.form_of(dst["name"])):
                dense_upper += 4 * prod(dst["shape"]) + iq_pack.ALIGN
        mapping.append({"input": src, "trunk": outputs})
    return w, mapping, changed, dense_upper


def prepare(source, table, out):
    if os.path.lexists(out):
        raise FileExistsError(f"{out}: choose a new output directory")
    inputs = [pinned_input(path, pin) for path, pin in zip((source, table), INPUTS)]
    gguf, gguf_py = load_gguf()
    model, ple = (read_shard(gguf, path) for path in (source, table))
    trunk = out / "trunk.gguf"
    pack = out / "pack"
    writer, mapping, changed, dense_upper = trunk_writer(gguf, model, ple, trunk)
    # Header growth from new tensor names/offsets and space for the small pack indexes, vocab export and manifest.
    trunk_upper = int(model.data_offset) + 2**20 + sum(
        int((t.nbytes + writer.data_alignment - 1) // writer.data_alignment * writer.data_alignment)
        for t in writer.tensors[0].values()
    )
    pack_upper = dense_upper + 4 * int(model.data_offset) + 2**20
    if (trunk_upper > 16 * GIB or pack_upper > 24 * GIB
            or shutil.disk_usage(out.parent).free < DISK_RESERVE + trunk_upper + pack_upper):
        raise ValueError("insufficient disk budget for trunk/pack and 32 GiB free-space reserve")

    out.mkdir()  # Exclusive: never write into an existing installation or output directory.
    try:
        try:
            writer.write_header_to_file()
            writer.write_kv_data_to_file()
            writer.write_tensors_to_file()
        finally:
            writer.close()
        pack_args = [str(HERE / "iq_pack.py"), "--gguf", str(trunk), "--out", str(pack), "--compat-bf16"]
        subprocess.run([sys.executable, *pack_args], check=True,
                       env={**os.environ, "STRATA_GGUF_PY": str(gguf_py)})
        # The retained packer writes an absolute source path in this optional report. Make it relocatable.
        compat_path = pack / "compat-bf16.json"
        compat = json.loads(compat_path.read_text(encoding="utf-8"))
        compat["source"] = trunk.name
        compat_path.write_text(json.dumps(compat, indent=2) + "\n", encoding="utf-8")
        manifest = {
            "schema": 1, "model": MODEL, "revision": REVISION, "model_license": "Apache-2.0",
            "inputs": inputs, "pack_args": pack_args[1:],
            "tool_sha256": {name: identity(HERE / name)["sha256"] for name in (
                "prepare_qwen4.py", "iq_pack.py", "_paths.py", "gguf_reader.py", "strata_tokenizer.py")},
            "dependencies": {"llama.cpp": GGUF_REVISION, "python": sys.version,
                             **{pkg: version(pkg) for pkg in ("numpy", "regex", "PyYAML")}},
            "metadata_changes": changed, "source_to_trunk": mapping,
            "outputs": {str(p.relative_to(out)): identity(p) for p in sorted(out.rglob("*")) if p.is_file()},
            "runtime_inputs": {"--native": trunk.name, "--native-dense-gguf": trunk.name,
                               "--ple-gguf": str(table), "--pack": pack.name, "mtp": False},
            "ple": {"layer": 1, "tensor": describe(ple.tensors[0]), "input": 1, "copied": False},
            "pack_conversions": "pack/conversions.json",
        }
        pending = out / "preparation.json.tmp"
        pending.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        pending.replace(out / "preparation.json")
    except (Exception, KeyboardInterrupt):
        shutil.rmtree(out)
        raise


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--gguf", required=True, type=Path, help="pinned model shard 1")
    ap.add_argument("--ple-gguf", required=True, type=Path, help="pinned publisher BF16 n-gram shard")
    ap.add_argument("--out", required=True, type=Path, help="new output directory with an existing parent")
    args = ap.parse_args()
    try:
        prepare(args.gguf.resolve(), args.ple_gguf.resolve(), args.out.absolute())
    except (OSError, ValueError, IndexError, KeyError, ImportError, subprocess.SubprocessError) as err:
        ap.exit(1, f"prepare_qwen4: {err}\n")
    print(args.out / "preparation.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
