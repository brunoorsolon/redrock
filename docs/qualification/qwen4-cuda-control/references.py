#!/usr/bin/env python3
"""Teacher-forced references for #64 and #65: the same token IDs through the CUDA and the CPU backend.

references.py inputs <out> ...   render and tokenize the frozen prompts with the control's own server
references.py run <out> gpu|cpu ...   dump every scored step's full logits (large; keep outside the checkout)
references.py compact <out> <dest>   write token IDs and top-20 distributions of both backends, and the noise floor
"""
import argparse
import json
import os
from pathlib import Path
import sys

for name in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS"):
    os.environ.setdefault(name, "1")
import run  # noqa: E402

sys.path.insert(0, str(run.ROOT / "bench/correctness"))
CORPUS = run.ROOT / "bench/profile_corpus.json"
# Real text for the long sequences: committed documents in this order, cut at the token counts below.
DOCUMENTS = ("docs/DETAILS.md", "docs/INTEL.md", "UPSTREAM.md", "docs/MULTI_GPU.md")
STEPS = 128
LONG = {"text-4k": 4096, "text-16k": 16384, "text-36k": 36864, "text-84k": 86016}


def inputs(args):
    out = args.out / "inputs"
    out.mkdir(parents=True)
    corpus = json.loads(CORPUS.read_text())
    first = {}
    for index, entry in enumerate(corpus):
        first.setdefault(entry["d"], index)
    with run.Server(args, "reference-inputs", 4096) as server:
        server.ready()
        for domain, index in first.items():
            text, ids = server.render({"messages": [{"role": "user", "content": corpus[index]["p"]}], "reasoning_effort": "none"})
            write(out, f"chat-{domain}", ids, None, {"source": f"bench/profile_corpus.json[{index}]", "prompt_sha256": run.digest(text)})
        text = "\n\n".join((run.ROOT / name).read_text() for name in DOCUMENTS)
        ids = server.post("/tokenize", {"content": text, "add_special": False, "parse_special": False})["tokens"]
        for name, count in LONG.items():
            assert len(ids) >= count, (name, len(ids))
            write(out, name, ids[:count - STEPS], ids[count - STEPS:count], {"source": list(DOCUMENTS), "text_sha256": run.digest(text)})


def write(out, name, prompt, answer, meta):
    (out / f"{name}.prompt.ids").write_text(",".join(map(str, prompt)) + "\n")
    if answer:
        (out / f"{name}.answer.ids").write_text(",".join(map(str, answer)) + "\n")
    (out / f"{name}.json").write_text(json.dumps({**meta, "prompt_tokens": len(prompt), "steps": STEPS}, indent=2) + "\n")


def dump(args):
    """Step 0 scores the prompt's last position; the answer's last token is never fed, so N ids give N steps."""
    where = args.out / "inputs"
    for path in sorted(where.glob("*.prompt.ids"), key=lambda p: p.stat().st_size):
        name = path.name.removesuffix(".prompt.ids")
        answer = where / f"{name}.answer.ids"
        if args.only and name not in args.only:
            continue
        label = f"reference-{name}-{args.backend}{args.suffix}"
        if (args.out / f"{label}.json").exists():
            continue
        prompt = path.read_text().strip().split(",")
        full = args.out / f"{name}.{args.backend}{args.suffix}.full"
        command = [args.bin / "llama-dump", "--model", args.model, "--tokens", f"@{path}", "--ngl", 99 if args.backend == "gpu" else 0,
                   "--dump-full-logits", full]
        if answer.exists():
            forced = where / f"{name}.force.ids"
            forced.write_text(",".join(answer.read_text().strip().split(",")[:-1]) + "\n")
            command += ["--force", f"@{forced}"]
        else:
            assert args.backend == "gpu", "the CUDA run writes the answer the CPU run is forced to follow"
            command += ["--n", STEPS]
        env = {"STRATA_DUMP_CTX": (len(prompt) + STEPS + 263) // 256 * 256, "STRATA_DUMP_UBATCH": args.ubatch, "STRATA_DUMP_THREADS": 8}
        if args.backend == "cpu":
            env["CUDA_VISIBLE_DEVICES"] = ""
        with run.Attempt(args, label, command, env) as attempt:
            attempt.run_to_end()
            attempt.record["full_logits_sha256"] = run.fixtures.sha256_file(full)
        if attempt.record["outcome"] == "passed" and not answer.exists():
            line = next(l for l in (args.out / f"{label}.log").read_text(errors="replace").splitlines() if l.startswith("gen:"))
            answer.write_text(",".join(line.split()[1:]) + "\n")


def compare(out, dest, name):
    """One sequence: its token IDs, both backends' top 20 per step, and how far the backends are apart."""
    import numpy as np
    import score
    rows, tops = {}, {}
    for backend in ("gpu", "cpu"):
        attempt = out / f"reference-{name}-{backend}.json"
        if not attempt.exists() or json.loads(attempt.read_text())["outcome"] != "passed":
            continue
        rows[backend] = np.stack([score.logsoftmax(row) for row in score.load_full(out / f"{name}.{backend}.full")])
        lines, tops[backend] = ["step\targmax\ttop2_gap\ttop20(id:logp)"], []
        for step, logp in enumerate(rows[backend]):
            top, _ = score.topk_dist(logp)
            tops[backend].append((int(top[0]), float(logp[top[0]] - logp[top[1]])))
            lines.append(f"{step}\t{top[0]}\t{tops[backend][-1][1]:.4f}\t" + " ".join(f"{i}:{logp[i]:.5f}" for i in top))
        (dest / f"{name}.{backend}.top20.tsv").write_text("\n".join(lines) + "\n")
    for part in ("prompt", "answer"):
        (dest / f"{name}.{part}.ids").write_text((out / "inputs" / f"{name}.{part}.ids").read_text())
    summary = {**json.loads((out / "inputs" / f"{name}.json").read_text()),
               "prompt_ids_sha256": run.digest((dest / f"{name}.prompt.ids").read_text().strip())}
    if len(rows) == 2:
        confident = [step for step, (_, gap) in enumerate(tops["gpu"]) if gap >= .5]
        summary["cuda_versus_cpu"] = {
            **score.floor(rows["gpu"], rows["cpu"]), "positions_with_gap_0.5": len(confident),
            "argmax_differs_at_gap_0.5": [{"step": step, "cuda_gap": round(tops["gpu"][step][1], 4), "cpu_gap": round(tops["cpu"][step][1], 4)}
                                          for step in confident if tops["gpu"][step][0] != tops["cpu"][step][0]]}
    return name, summary


def compact(args):
    from concurrent.futures import ProcessPoolExecutor
    names = sorted(path.name.removesuffix(".prompt.ids") for path in (args.out / "inputs").glob("*.prompt.ids"))
    # Four sequences at a time take about 4 GiB.
    with ProcessPoolExecutor(4) as pool:
        sequences = dict(pool.map(compare, [args.out] * len(names), [args.dest] * len(names), names))
    (args.dest / "summary.json").write_text(json.dumps({"vocabulary": int(os.environ["US2_VOCAB"]), "sequences": sequences}, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="mode", required=True)
    for name, action in (("inputs", inputs), ("run", dump), ("compact", compact)):
        command = commands.add_parser(name)
        command.set_defaults(action=action)
        command.add_argument("out", type=lambda p: Path(p).resolve())
        if name == "compact":
            command.add_argument("dest", type=Path)
            continue
        if name == "run":
            command.add_argument("backend", choices=("gpu", "cpu"))
            command.add_argument("--only", nargs="*")
            command.add_argument("--suffix", default="", help="names a repeat, for the determinism check")
        command.add_argument("--gpu", required=True)
        command.add_argument("--bin", type=lambda p: Path(p).resolve(), required=True)
        command.add_argument("--model", type=lambda p: Path(p).absolute(), required=True)
        command.add_argument("--ubatch", type=int, default=512)
    args = parser.parse_args()
    args.action(args)


if __name__ == "__main__":
    main()
