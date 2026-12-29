# Hy4 Flash on AMD HIP

Redrock ships `strata-hy4` for `gfx1201`. Use the [SQ-64 text checkpoint and its matching Engram-Q8 table](https://huggingface.co/strata-engine/Hy4-Flash-Strata/tree/995bac227ab7e0d221772be641e2b5954a9fac06). Verify both files against [the input hashes](qualification/hy4-http/identity.json). This is not a GGUF loader or a [Hy4.1 engine](qualification/hy41-decision.md).

## Serve over HTTP

Use the [release bundle](README.md#use-a-release-bundle) and [its ROCr library](AMD_HIP.md). This example uses the placement from the [recorded R9700 HTTP configuration](qualification/hy4-http.md#setup-and-controls): a 9 GiB GPU expert arena, a 52 GB host tier, device KV and direct Engram reads. These are **not** limits on total memory. Check available resources and filesystem support before starting. The engine requires exactly one visible discrete `gfx1201` GPU. Set `R9700_UUID` to its ROCr UUID from `rocminfo`.

```sh
MODELS=/absolute/path/to/hy4
ROCR_VISIBLE_DEVICES="${R9700_UUID:?set the ROCr GPU UUID}" HIP_VISIBLE_DEVICES=0 \
OMP_NUM_THREADS=8 HY4_CPU_THREADS=8 HY4_CPU_EXPERTS=1 HY4_EXPERT_VRAM_GB=9 \
HY4_RAM_BUDGET_GB=52 HY4_KV_HOST=0 HY4_KV_NO_GROW=1 HY4_ENGRAM_ODIRECT=1 \
  "$BUNDLE/bin/unbiased-strata" --engine "$BUNDLE/bin/strata-hy4" \
  -m "$MODELS/Hy4-Flash-SQ-64.strata" --host 127.0.0.1 --port 8080 \
  --alias local --jinja --min-p 0 --repeat-penalty 1 -- \
  --engram "$MODELS/Hy4-Flash-Engram-Q8.strata" --ctx 98304 --chunk 4096 \
  --draft off --session-reuse 1
```

Serve one text request at a time. With session reuse enabled, exact token extensions can reuse the resident sequence. Edits reread the prompt. The [guarded rewind experiment](qualification/hy4-rewind-result.md) failed the numerical gate and did not ship. See the [reconstruction guide](qualification/r9700-coding.md#hy4-redrock-40-native-42-http) for original binaries, settings and limitations, including the [separate recovery failure](qualification/hy4-http/soak.md).

## R9700/HIP native candidate

Select the standalone runner explicitly, with ROCm Clang and system zstd development headers already available. Prepare the locked llama.cpp checkout for its `stb_image.h` header and license; the recipe does not build ggml, llama.cpp or the adapter. It packages only `strata-hy4` and its build provenance and notices; it neither downloads weights nor installs anything.

```sh
python3 tools/redrock.py build --engine strata-hy4 --backend hip --arch gfx1201 \
    --candidate /path/outside/checkout/hy4-candidate --gpu-compiler /path/to/rocm/clang++
```

This recipe selects one discrete `gfx1201` device, native SQ-64 plus its matching Engram-Q8 shard, text only and drafting off. Use the exact files and whole-file SHA-256 values in [`redrock.lock.json`](../redrock.lock.json) and the [feasibility decision](HY4_HIP_FEASIBILITY.md). Verify both before running; the runner checks the embedded shard linkage, not the whole-file digests. The weights derive from Tencent Hy4-Flash and remain under the [Tencent Hy License v1.0](https://huggingface.co/tencent/Hy4-flash/blob/d88c9dfd96ba4f2e6b92adba0b8e8f1c8696f959/LICENSE), separate from the code's MIT terms.

Use the [repaired ROCr](../releases/1.0.0.md#repaired-rocr) for this host and the intended device UUID; do not make a host-wide runtime change. Under a supervising client and resource limits, the 4,096-context native diagnostic used the following placement controls (GiB of GPU experts and decimal GB of CPU experts). Do not carry its 12 GiB expert arena into a long-context HTTP run: that startup failed at 262,144, and the [qualified HTTP configuration](qualification/hy4-http.md#setup-and-controls) uses 9 GiB instead.

```sh
ROCR_VISIBLE_DEVICES="${R9700_UUID:?set the ROCr GPU UUID}" HIP_VISIBLE_DEVICES=0 LD_LIBRARY_PATH="$REPAIRED_ROCR_LIB" \
HY4_EXPERT_VRAM_GB=12 HY4_CPU_EXPERTS=1 HY4_RAM_BUDGET_GB=52 HY4_KV_HOST=0 HY4_ENGRAM_ODIRECT=1 \
    /path/outside/checkout/hy4-candidate/runtime/bin/strata-hy4 --serve \
    --model /models/hy4/Hy4-Flash-SQ-64.strata --engram /models/hy4/Hy4-Flash-Engram-Q8.strata \
    --ctx 4096 --chunk 128 --draft off --session-reuse 1
```

The retained Engram cache holds six million rows (about 0.65 GiB with indexing); the runner refuses the ignored expert/cache CLI options on HIP. The placement controls do not bound total runtime or system usage: monitor GPU and process memory, file cache, host reserve and cleanup independently. Use the [native protocol](PROTOCOL.md) with one request at a time; an extension of the resident prompt emits `RESUME n`. A fatal inference error ends the child even if its stdin stays open. See the [native diagnostic record](qualification/hy4-native-candidate.md) for measured results. This example is below 96K and cannot qualify Hy4 for coding.

## R9700/HIP matrix and expert check

The retained HIP kernels for dense S-quant matrices and routed experts build for `gfx1201` with ROCm Clang. `HY4_HIP_MATRIX_CHECK=ON` builds only their parity check instead of `strata-hy4`:

```sh
cmake -S src/hy4flash -B /path/outside/checkout -DHY4_HIP_MATRIX_CHECK=ON -DCMAKE_BUILD_TYPE=Release
cmake --build /path/outside/checkout
ROCR_VISIBLE_DEVICES=<R9700 UUID from rocminfo> HIP_VISIBLE_DEVICES=0 /path/outside/checkout/hy4-hip-matrix-check
```

The check uses synthetic weights and needs no model file. It refuses to run unless exactly one gfx12 device is visible. It compares `linear_h` and `moe_experts` with CPU dequantization of the same bytes. `linear_h` covers S2–S6 and S8 at 3072×1536, 1536×3072 and a 200-row tail, with M from 1 to 300. That spans the GEMV, small-tile and full WMMA paths, under the default and speculative GEMV limits and FP16, 1-term and 2-term INT8 WMMA, and the gfx12 prefill route that dequantizes weights to FP16 once. `moe_experts` covers mixed (S2,S3), (S3,S3) and (S4,S4) experts, decode and every grouped tile, the one-token, FP32-input and accumulate variants, and host placement. Host-resident experts are skipped on the device and computed by `CpuExperts` from a synthetic `.strata` file. The relative-L2 limits are set by activation precision before grading: 2e-3 for FP16 and 2-term paths and 3e-2 for 1-term INT8 or Q8 activations. The retained `hy4_cpu_experts.cpp` links unchanged and selects its own AVX-512 or AVX2 kernel, so the upstream split-out `hy4_cpu_k512.cpp` is not needed for this lane.

## R9700/HIP attention and cache check

The retained attention, indexer and cache code (`mla_attn.hip.cpp`, `hy4_indexer.hip.h` and their callers in `hy4_graph.hip.h`) also builds for `gfx1201` without source changes. It passes on the R9700; the results are below. `HY4_HIP_ATTENTION_CHECK=ON` builds the check, which needs the llama.cpp submodule for `stb_image.h`:

```sh
cmake -S src/hy4flash -B /path/outside/checkout -DHY4_HIP_ATTENTION_CHECK=ON -DCMAKE_BUILD_TYPE=Release
cmake --build /path/outside/checkout
/path/outside/checkout/hy4-attention-reference-test    # needs no GPU
ROCR_VISIBLE_DEVICES=<R9700 UUID from rocminfo> HIP_VISIBLE_DEVICES=0 /path/outside/checkout/hy4-hip-attention-check
```

The check uses synthetic weights and needs no model file. It refuses to run unless exactly one gfx12 device is visible. It calls the engine's own `Runner::attention_layer` and `Runner::kv_grow_to` on one sliding-window and one sparse layer, with FP16 cache rows and the buffer sizes and aliasing of `Runner::init`. One conversation runs past 98,304 tokens in chunks of 1 to 2,048 and makes the cache grow from its first 16,384 positions. Then shorter conversations at the planned chunk size of 1,024 start over the old cache contents, for each `kv_b_proj` format (S2–S6 and S8). Their chunks cross the full 512-token window, the wrap of the ring and the start of sparse selection at 2,048 tokens. If the cache does not grow as needed, the check stops with exit code 1 before anything else touches it, because the kernels write by position without a bounds check.

The reference is a scalar CPU implementation that follows llama.cpp's `hy-v4-flash.cpp` at `37ef73b56d010c3ea5de411e6bd9b02542ca9cb9`, the control's revision, and not the kernels. These limits were set before any GPU result:

| Compared | Limit |
| --- | --- |
| New cache rows and pooled keys without their rotated part, every token | relative L2 2e-3 |
| Rotated position part of both | relative L2 2e-2 |
| Layer input: the four residual streams mixed and normalized, every token | relative L2 2e-3 |
| Layer output after `o_proj`, sampled tokens of every chunk | relative L2 1e-2 |
| What the layer adds to the residual streams, which the next layer reads, same tokens | relative L2 1e-2 |
| Selected keys, sampled tokens | the same set, except pools scoring within 1% of the largest score of the threshold |
| Earlier rows after the cache grows | identical bits |

`hy4-attention-reference-test` checks the limits themselves. It imitates FP16 storage and FP32 angles on the CPU, near the start and beyond position 98,304, and requires every limit to be at least twice the difference this causes. The output differs by up to 1.3e-3, while the smallest of 13 deliberate mistakes (one pool too few) reaches 4.4e-2.

Two runs on 2026-12-23, on Linux 7.3.9 and built from commit `9ffda9e`, passed all 3,862 checks each. The second had `HY4_POISON=1`, which fills new device buffers with invalid values so that reads of uninitialised memory show up. Both gave the same figures. The largest differences were:

| Compared | Limit | Sliding window | Sparse |
| --- | --- | --- | --- |
| Layer input | 2e-3 | 2.3e-4 | 2.2e-4 |
| Cache rows without their rotated part | 2e-3 | 4.4e-4 | 4.4e-4 |
| Rotated part of the cache rows | 2e-2 | 4.0e-3 | 1.9e-3 |
| Pooled keys without their rotated part | 2e-3 | – | 1.0e-3 |
| Rotated part of the pooled keys | 2e-2 | – | 1.7e-3 |
| Layer output after `o_proj` | 1e-2 | 2.7e-3 | 2.6e-3 |
| Added to the residual streams | 1e-2 | 2.4e-3 | 1.9e-3 |

The selected keys matched the reference, and earlier rows stayed identical through all six cache growths, up to 114,688 positions. The runs took 41 and 42 seconds and at most 1.9 GiB of device memory, desktop included. Two sabotaged builds were caught: one that never grows the cache stopped before the first launch that needed the growth, and one whose layer never writes its result failed every comparison of what it adds, and nothing else.

The check does not cover the drafting kernels, moving the cache to host memory, or picture positions. It is an operator check: it does not qualify a model or the HTTP adapter.
