# DeepSeek V4.1 Flash 1017 text (`strata-dsv41`)

Redrock builds the retained Strata **v0.2.4** implementation (`96ca4383c7b05a8a3e6064c65d9e9977d4b3bb59`, via UnbiasedStrata), itself ported from Project Maya. See [source provenance](../UPSTREAM.md#deepseek-v41-engine-srcdsv41-from-strata-v024) and the [Maya notice](../third_party/project-maya/NOTICE.md) (MIT). This is a different engine from `strata-poly`'s `deepseek4` path.

## Exact input

Use the [Unsloth **1017** `UD-Q8_K_XL` nine-shard set](https://huggingface.co/unsloth/DeepSeek-V4.1-Flash-1017-GGUF/tree/f924b94f19c1fea02c06a65c8475b0a45e2b88b1/UD-Q8_K_XL) at `f924b94f19c1fea02c06a65c8475b0a45e2b88b1` (model card: MIT). The files are `DeepSeek-V4.1-Flash-1017-UD-Q8_K_XL-00001-of-00009.gguf` through `…-00009-of-00009.gguf`. Keep **all nine** together: shard 1 carries the vocabulary and model metadata, shard 8 carries the MXFP8 Engram tables, and the set totals **508,376,763,197 bytes**. The name `UD-Q8_K_XL` is the published label; the engine reads MXFP4 routed experts and mostly BF16 dense weights. Compare your existing local files against [the nine hashes](../data/dsv41/unsloth-1017-UD-Q8_K_XL.sha256), which match [Strata's pinned byte sizes and hashes](https://github.com/Niko1221/Strata/blob/96ca4383c7b05a8a3e6064c65d9e9977d4b3bb59/setup.py#L666-L683).

No separate Engram, metadata donor, DSpark drafter, projector or expert profile is needed. The [historical ISTA run](DEEPSEEK41.md) used a *different* model/Engram pair; its historical snapshot is no longer published at the recorded revision. Do not mix it with this set or substitute a different Unsloth quant, a different shard split, or a V4.1 **1214** companion.

## Build and prepare

Use a clean checkout with the pinned llama.cpp submodule prepared (`python3 tools/redrock.py check`). [Build prerequisites](../README.md#prepare-explicitly) apply: Linux x86-64, Python 3.11+, CMake 3.24+, a C/C++ toolchain, an AVX2-class CPU for the native expert lane, and the matching GPU development toolkit. HIP needs ROCm clang++, HIP and hipBLAS/rocBLAS development files and runtime (including rocBLAS kernel data); CUDA needs nvcc, a compatible host compiler, CUDA runtime and cuBLAS. The binaries rely on system/toolkit libraries and a matching driver for inference; the candidate does not include them. Build one candidate per target, outside the checkout:

```bash
# HIP: --arch gfx1201 or gfx1101; use the ROCm clang++ on your installation.
python3 tools/redrock.py build --engine strata-dsv41 --backend hip --arch gfx1201 \
  --gpu-compiler /opt/rocm/llvm/bin/clang++ --candidate /absolute/path/dsv41-hip

# CUDA: compute capability 8.6; nvcc on PATH, or select it with --gpu-compiler.
python3 tools/redrock.py build --engine strata-dsv41 --backend cuda --arch 86 \
  --candidate /absolute/path/dsv41-cuda
```

The runtime has `bin/strata-dsv41` (no K-quant sidecar), build metadata, licenses, and this guide, the packer, hashes and adapter template under `share/redrock/`. It does not contain model files or the separately built adapter. Pack from your local files; the upstream packer uses only the Python standard library. Put the shard directory under an isolated parent containing no sibling `dspark-*.gguf`, `mmproj*.gguf`, `dspark/`, `vision/` or `Engram/`. The retained packer can discover companions there even with explicit `--shards`. If needed, create an isolated directory and symlink just the nine files; keep the links and their targets in place.

```bash
runtime=/absolute/path/dsv41-hip/runtime   # or the CUDA runtime above
share="$runtime/share/redrock"
engine="$runtime/bin/strata-dsv41"
model=/absolute/path/to/UD-Q8_K_XL
pack=/absolute/path/to/new-dsv41-1017-pack
shards=(DeepSeek-V4.1-Flash-1017-UD-Q8_K_XL-0000{1..9}-of-00009.gguf)

# Reads all 508 GB once; do this on the local files, not as part of the build or CI.
(cd "$model" && sha256sum --strict -c "$share/data/dsv41/unsloth-1017-UD-Q8_K_XL.sha256") &&
  python3 "$share/tools/dsv41/pack_gguf.py" --model "$model" --shards "${shards[@]}" --out "$pack" &&
  "$engine" --pack "$pack" --pack-info
```

`pack_gguf.py` writes `ds4.txt`, `tensors.txt`, `engram.bin` (hash parameters, not the table weights) and `tokenizer/`. It indexes the original GGUF files without copying the weights; if the directory moves, prepare a new pack. Use a fresh `--out`, not an existing installation. `--pack-info` checks the indexed files and their required lengths without loading the model or using a GPU. It does not authenticate weights, validate every model tensor or prove that the model will load. The checksum step covers even the metadata-only shard.

## Launch

Native text run with your own comma-separated prompt token IDs (or `--ids @/path/to/ids.txt`, using the matching 1017 vocabulary):

```bash
"$engine" --pack "$pack" --gpus 0 --max-context 4096 --dspark none --vision off --eos 1 \
  --ids "$ids" --n 32
```

For HTTP, build the adapter separately against Redrock's **pinned** llama.cpp (not the Qwen4 source overlay). With the CPU build tools above and zstd development headers:

```bash
cmake -S . -B /absolute/path/dsv41-adapter -DCMAKE_BUILD_TYPE=Release \
  -DSTRATA_FRONTEND=ON -DSTRATA_ENABLE_CUDA=OFF -DSTRATA_ENABLE_HIP=OFF \
  -DSTRATA_PORTABLE=ON -DSTRATA_BUILD_TESTS=OFF -DGGML_CPU_KLEIDIAI=OFF \
  -DGGML_OPENMP_FETCH=OFF -DFETCHCONTENT_FULLY_DISCONNECTED=ON
cmake --build /absolute/path/dsv41-adapter --parallel 4 --target unbiased-strata

/absolute/path/dsv41-adapter/unbiased-strata --engine "$engine" -m "$model/${shards[0]}" \
  --jinja --chat-template-file "$share/data/dsv41/chat_template-unsloth-1017.jinja" \
  --host 127.0.0.1 --port 8080 --alias deepseek-v4.1-flash-1017 \
  -- --pack "$pack" --gpus 0 --max-context 4096 --dspark none --vision off --eos 1
```

For this engine the adapter reads vocabulary metadata directly from shard 1 and overrides the architecture for that load. The pinned ggml cannot parse the MXFP8 tensor type, so the adapter must not follow the split into shard 8. The child gets `--pack` and the adapter adds `--serve`. Use the explicit template override: the [published Unsloth metadata](https://huggingface.co/api/models/unsloth/DeepSeek-V4.1-Flash-1017-GGUF/revision/f924b94f19c1fea02c06a65c8475b0a45e2b88b1?expand%5B%5D=gguf) exposes the same template as the [Strata v0.2.4 fixture](https://github.com/Niko1221/Strata/blob/96ca4383c7b05a8a3e6064c65d9e9977d4b3bb59/serve/fixtures/deepseek41/chat_template.jinja) (SHA-256 `06cada875e3a04665f9cf47deae9ef32e16ede2c6511205a4031c8b48140d01b`). Its Jinja `dict()` calls fail in the pinned minja. The bundled copy replaces those calls with object literals for the fields the renderer uses, preserving the spaced 1017 DSML tags needed by the adapter's V4.1 parser. Thinking is on by default; `chat_template_kwargs.enable_thinking: false` turns it off. The adapter handles one text request at a time. It can parse DSML tool output but does not constrain sampling with a grammar. `logit_bias`, `ignore_eos`, and repetition, frequency and presence penalties are not implemented by this runner; `top_k` is capped at 64 through the adapter. Do not pass `--mmproj`.

## Evidence and limits

The CPU check `python3 frontend/tests/dsv41_contract.py /path/to/unbiased-strata` uses synthetic split GGUFs with MXFP4 experts and an MXFP8 Engram shard. It checks pack indexing, first-shard vocabulary loading, streamed tool output, cancellation and shutdown with a fake child. Pass `--pack-info /path/to/strata-dsv41` to also inspect the synthetic pack with a compiled engine and check that a missing Engram shard is rejected. Neither check loads model weights or runs inference.

Strata [reported running this exact set](https://github.com/Niko1221/Strata/blob/96ca4383c7b05a8a3e6064c65d9e9977d4b3bb59/docs/DEEPSEEK41.md#L1-L24) on four 32 GB R9700s with 251 GB RAM. This is not a Redrock runtime result or a placement recommendation. Dense weights and cache must fit the selected GPUs; uncached experts and the 203 GB Engram table read from storage. `--gpus` enumerates visible device IDs, not a promise that `--gpus 0` fits. `--max-context 4096` is an example, not a tested context limit. This path does not cover 1214, EXL3, DSpark use, vision, concurrent native requests, or hardware/model qualification.
