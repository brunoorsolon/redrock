# Tencent Hy4-Flash text inference

`unbiased-strata` can launch a native `strata-hy4` child on NVIDIA CUDA or Apple Silicon Metal. Both read the same checkpoint. The child executes the graph and the front end loads the embedded BPE vocabulary, special-token IDs, merges and Jinja template into its vocabulary-only llama.cpp model. This path serves text, including streaming chat and parsed tool calls.

On one Radeon AI PRO R9700, the exact [SQ-64/Engram-Q8 HTTP configuration](qualification/hy4-http.md) also met the 96K coding minimum, text only and drafting off. Start with the [reconstruction and llama.cpp comparison](qualification/r9700-coding.md#hy4-redrock-40-native-42-http); the [native diagnostic](#r9700hip-native-candidate) below is not the coding run. The separate llama.cpp control uses different weights.

## Build and serve

From the repository root, initialize the pinned llama.cpp submodule. Install libzstd development files (`libzstd-dev` on Debian or `zstd` in Homebrew). Linux also needs the CUDA toolkit and a supported host C++ compiler. The Hy4 kernels target compute capability 7.0 or newer. Set `CUDA_ARCHS` to the card you plan to run on. An RTX 3090, 3090 Ti or A6000 uses 86.

```sh
git submodule update --init
make hy4 CUDA_ARCHS=86    # Linux
# make hy4                # Apple Silicon
```

Choose one text pack and put the shared `Hy4-Flash-Engram-Q8.strata` next to it on fast local storage. The SQ-64, SQ-96 and SQ-128 text files occupy 62.03, 89.58 and 113.65 GB respectively. The shared lookup table adds 67.58 GB. Strata lists an 8 GiB GPU paired with 64, 96 or 128 GiB of system RAM for the corresponding tier. The runner reads the required rows as it generates. All three published manifests specify the same tokenizer, chat template, text configuration and Engram hash. [Checkpoint files and checksums](https://huggingface.co/strata-engine/Hy4-Flash-Strata/tree/995bac227ab7e0d221772be641e2b5954a9fac06).

```sh
build-frontend/bin/unbiased-strata --engine build-hy4/bin/strata-hy4 \
    -m /models/hy4/Hy4-Flash-SQ-64.strata --jinja --alias hy4 --port 8080 \
    -- --ctx 4096 --draft auto

curl -sS http://127.0.0.1:8080/v1/chat/completions -H 'Content-Type: application/json' \
    -d '{"model":"hy4","messages":[{"role":"user","content":"What is 2 plus 2?"}],"reasoning_effort":"none","temperature":0,"max_tokens":32}'
```

Use `--engram /path/to/Hy4-Flash-Engram-Q8.strata` after the separator if the table is elsewhere. `--draft auto` enables the embedded DFly2 drafter when it can initialize. `--draft off` selects plain decode. The optional vision shard and HTTP image input require a different engine protocol from the fork’s existing image projector adapter.

### Serving SQ-64 on a 4090 and A6000

Build both CUDA architectures with `make hy4 'CUDA_ARCHS=86;89'`. Use the UUIDs printed by `nvidia-smi -L` to put the 4090 first and A6000 second. This launch uses the stock benchmark's sampler and gives the upstream planner control of the prefill chunk.

```sh
CUDA_DEVICE_ORDER=PCI_BUS_ID CUDA_VISIBLE_DEVICES="$GPU_4090_UUID,$GPU_A6000_UUID" \
  build-frontend/bin/unbiased-strata --engine build-hy4/bin/strata-hy4 \
  -m /models/hy4/Hy4-Flash-SQ-64.strata --alias hy4 --jinja --port 8080 \
  --temp 0.9 --top-k 64 --top-p 1 --min-p 0 \
  -- --gpus 0,1 --ctx 4096 --draft dfly2 --session-reuse 0
```

The loader should report all 20,992 experts in VRAM and zero on the CPU for this pair. The SQ-128 pack leaves 43.56 GB of experts on the CPU. For the measured long-context configuration, use `--ctx 131072 --chunk 1024`. The [CUDA experiment log](../bench/hy4-performance/UNBIASEDSTRATA.md) records the throughput and numerical comparisons.

Across all three text packs, the 4090 was faster as the primary GPU. With SQ-64 it sustained 88.9 output tokens/s, compared with 72.1 with the A6000 primary. The full measurements include both single GPUs, both GPU orders, three Metal cache settings, and the quality tradeoff between packs. [Pack measurements](../bench/hy4-performance/PACKS.md)

### Matching the CUDA oracle on an A6000

Strata engine 0.1.64 ships cuBLAS and cuBLASLt 12.9.2. On an RTX A6000, the same SQ-64 ledger prompt produced mean KL 0.002865 when the source build loaded system cuBLAS 12.4.5. Each executable reproduced its own logits in a fresh process. Launching the source build with the publisher’s libraries made all 163 scored logit vectors bit-identical to stock. With the A6000 primary and the 4090 secondary, this also gave identical SQ-128 logits at all 317 targets in the two conversations. [Repeat controls and logit hashes](../bench/hy4-performance/ampere-cublas.json)

For an oracle comparison, set the library search path for the server process to the directory containing the published `libcublas.so.12` and `libcublasLt.so.12`. The child runner inherits it. Check the resolution on the runner binary before launching the server.

```sh
STRATA_LIB_DIR=/path/to/published-strata-engine
export LD_LIBRARY_PATH="${STRATA_LIB_DIR}${LD_LIBRARY_PATH:+:${LD_LIBRARY_PATH}}"
ldd build-hy4/bin/strata-hy4 | grep libcublas
```

## Integration choice

| Approach | What the source comparison showed |
| --- | --- |
| Merge PolyStrata | The fork imported the tree of `d0cd84dc` in `0197ae86`, so Git cannot infer their common base. A three-way merge with that explicit base against PolyStrata `3e164216` reported 67 conflicted paths. PolyStrata had advanced 354 commits and changed 867 files since the import. Its main branch contained no Hy4 runner. [PolyStrata source](https://github.com/simplexai-labs/PolyStrata/tree/3e1642161) |
| Merge or cherry-pick Niko’s commits | The first GPU runner commit applies as nine added files, but it targets HIP. Later commits supply the line protocol, CUDA, expert tiering, Metal, and DFly2. 134 non-merge commits touch the family directory. An explicit-base merge from the last common Strata/PolyStrata ancestor (`477ac13c`, rename limit 1,000) reported 2,358 conflicted paths. A full tree diff since the fork’s previous Strata import (`96ca4383`) spans 8,540 files, including Strata’s relocation into `engine/`. [First runner commit](https://github.com/Niko1221/Strata/commit/423a0960f) |
| Port individual operations | A quantized matrix multiply covers one part of the graph. The model also needs four Engram injections, sparse index selection and sliding-window MLA, hyper-connections, routed expert placement, and the matching cache state during decode. llama.cpp PR 32517 implements a GGUF graph with converter and KV-memory changes. Its patch at `fc0b8338` touched 32 files and failed a clean apply on 23 paths at this fork’s llama.cpp pin. Its GGUF loader would also need a separate solution for Strata’s native packs. [llama.cpp implementation](https://github.com/ggml-org/llama.cpp/pull/32517) |
| Import the finished runner | The upstream runner already accepts token IDs and emits `READY`, `PP`, `T` and `DONE` over the fork’s existing child protocol. The import is 59 files and 32,242 lines, including the license. It preserves the checkpoint reader, graph, quantization arithmetic and scheduling. The fork supplies its build targets, vocabulary adapter and C++ HTTP server. [Pinned Strata runner](https://github.com/Niko1221/Strata/tree/6e38f588a646c0ee6948a74afbe670eb75896106/engine/src/hy4flash) |

The imported files keep their paths relative to Niko’s `engine/` except for `metal/src/{mtl_rt.h,mtl_rt.mm,resource_path.h}`, which live beside the Hy4 Metal runner here. The CMake build links system libzstd and includes the identical `stb_image.h` from the fork’s llama.cpp submodule. The C++ front end and standalone build are fork-specific. The upstream license accompanies the runner in `src/hy4flash/LICENSE`.

## Reproduce the comparison

On Apple Silicon, build the oracle from Niko’s checkout at the exact commit. Its build script expects the checkout at `$HY4_DIR/wt`.

```sh
oracle_dir=$(mktemp -d)
git clone https://github.com/Niko1221/Strata "$oracle_dir/wt"
git -C "$oracle_dir/wt" checkout --detach 6e38f588a646c0ee6948a74afbe670eb75896106
HY4_DIR="$oracle_dir" bash "$oracle_dir/wt/engine/src/hy4flash/metal/build_mac.sh" run
```

The comparison script requires Python, NumPy and Hugging Face Tokenizers. Supply a fresh output directory for each run. Raw logits, engine logs, greedy token IDs and timings are saved there.

```sh
STRATA_METAL_EXP_CACHE_GB=12 python3 bench/correctness/hy4_oracle.py \
    --oracle "$oracle_dir/bin/strata-hy4-metal" --candidate build-hy4/bin/strata-hy4 \
    --frontend build-frontend/bin/unbiased-strata \
    --model /models/hy4/Hy4-Flash-SQ-64.strata --engram /models/hy4/Hy4-Flash-Engram-Q8.strata \
    --draft both --long --out /tmp/hy4-results -- --cold-experts
```

The short inputs use opposite ends of the repository’s multilingual prompt corpus. The optional long input crosses the 2,048-entry sparse-index threshold. Both engines export every logit in the final 128-token chunk. Its first 127 positions have an observed next token for perplexity and accuracy. The timing test runs the same 128-token prefill and 32-token greedy decode with prompt reuse disabled, discards one warm-up and reports the median of three trials. `--frontend` also compares the streamed HTTP token IDs and measures time to first token and throughput between the first and last token.

## SQ-64 results on Apple Silicon

The independently built Strata oracle and UnbiasedStrata ran on the same 60-core M3 Ultra with 96 GB of unified memory. Both used the SHA-256-verified SQ-64 and Engram-Q8 files, a 4,096-token context, 128-token chunks and a 12 GB expert cache with on-demand reads. All three 128 × 120,832 float32 logit dumps were byte-identical. The long input issued 139,264 Engram lookups.

| Full-vocabulary metric | Strata | UnbiasedStrata |
| --- | ---: | ---: |
| Perplexity on 381 next tokens | 8.40109 | 8.40109 |
| Observed next-token accuracy | 230/381 (60.37%) | 230/381 (60.37%) |
| Top-1 agreement with oracle | — | 381/381 |
| Mean KL from oracle, nats | — | 0 |

The rates below are median tokens per second. Native rows use engine timings. HTTP rows compare elapsed time observed by the HTTP client with elapsed time observed by a client of Strata’s native protocol.

| Mode and measurement | Strata prompt | UnbiasedStrata prompt | Strata decode | UnbiasedStrata decode |
| --- | ---: | ---: | ---: | ---: |
| Plain, native runner | 38.42 | 39.39 | 11.35 | 11.02 |
| Plain, streamed HTTP | 38.41 | 40.12 | 11.00 | 10.96 |
| DFly2, native runner | 42.35 | 41.72 | 15.08 | 15.00 |
| DFly2, streamed HTTP | 42.34 | 36.98 | 14.61 | 15.07 |

All measured runs returned the same 32 greedy token IDs across engines, HTTP and draft settings. Both HTTP chat requests answered `4` and both servers exited cleanly after the streamed requests. The largest throughput difference was 12.7% on DFly2 HTTP prompt processing. These oracle comparisons cover SQ-64 on Metal. SQ-96 was checked at the manifest level. The CUDA checks and serving measurements follow.

### Backend checks

CUDA 12.4 with GCC 13 built the runner for `sm_75`, `sm_86` and `sm_89`. On an RTX 3090 Ti, upstream’s `sk_test --random-only` passed 74 matrix and embedding checks against CPU dequantization. Upstream’s `mla_test` passed 31 attention checks, including the real SQ-64 layer 5 sparse and layer 2 sliding-window projection, norm and sink tensors. Both tests linked this fork’s imported sources. Only the required tensors were transferred to the CUDA host.

The M3 Ultra passed the upstream attention and routing test and all 24 matrix checks on eight real SQ-64 trunk tensors. `make test` passed the existing adapter, literal handling, picture cache and HTTP regression tests. A controlled Hy4 tool-call reply also produced separate reasoning and a parsed OpenAI function call with the expected argument.

### R9700/HIP native candidate

Select the standalone runner explicitly, with ROCm Clang and system zstd development headers already available. Prepare the locked llama.cpp checkout for its `stb_image.h` header and license; the recipe does not build ggml, llama.cpp or the adapter. It packages only `strata-hy4` and its build provenance and notices; it neither downloads weights nor installs anything.

```sh
python3 tools/redrock.py build --engine strata-hy4 --backend hip --arch gfx1201 \
    --candidate /path/outside/checkout/hy4-candidate --gpu-compiler /path/to/rocm/clang++
```

This recipe selects one discrete `gfx1201` device, native SQ-64 plus its matching Engram-Q8 shard, text only and drafting off. Use the exact files and whole-file SHA-256 values in [`redrock.lock.json`](../redrock.lock.json) and the [feasibility decision](HY4_HIP_FEASIBILITY.md). Verify both before running; the runner checks the embedded shard linkage, not the whole-file digests. The weights derive from Tencent Hy4-Flash and remain under the [Tencent Hy License v1.0](https://huggingface.co/tencent/Hy4-flash/blob/d88c9dfd96ba4f2e6b92adba0b8e8f1c8696f959/LICENSE), separate from the code's MIT terms.

Use the [repaired ROCr](../releases/1.0.0.md#repaired-rocr) for this host and the intended device UUID; do not make a host-wide runtime change. Under a supervising client and resource limits, the 4,096-context native diagnostic used the following placement controls (GiB of GPU experts and decimal GB of CPU experts). Do not carry its 12 GiB expert arena into a long-context HTTP run: that startup failed at 262,144, and the [qualified HTTP configuration](qualification/hy4-http.md#setup-and-controls) uses 9 GiB instead.

```sh
ROCR_VISIBLE_DEVICES="$R9700_UUID" HIP_VISIBLE_DEVICES=0 LD_LIBRARY_PATH="$REPAIRED_ROCR_LIB" \
HY4_EXPERT_VRAM_GB=12 HY4_CPU_EXPERTS=1 HY4_RAM_BUDGET_GB=52 HY4_KV_HOST=0 HY4_ENGRAM_ODIRECT=1 \
    /path/outside/checkout/hy4-candidate/runtime/bin/strata-hy4 --serve \
    --model /models/hy4/Hy4-Flash-SQ-64.strata --engram /models/hy4/Hy4-Flash-Engram-Q8.strata \
    --ctx 4096 --chunk 128 --draft off --session-reuse 1
```

The retained Engram cache holds six million rows (about 0.65 GiB with indexing); the runner refuses the ignored expert/cache CLI options on HIP. The placement controls do not bound total runtime or system usage: monitor GPU and process memory, file cache, host reserve and cleanup independently. Use the [native protocol](PROTOCOL.md) with one request at a time; an extension of the resident prompt emits `RESUME n`. A fatal inference error ends the child even if its stdin stays open. See the [native diagnostic record](qualification/hy4-native-candidate.md) for measured results. This example is below 96K and cannot qualify Hy4 for coding.

### R9700/HIP matrix and expert check

The retained HIP kernels for dense S-quant matrices and routed experts build for `gfx1201` with ROCm Clang. `HY4_HIP_MATRIX_CHECK=ON` builds only their parity check instead of `strata-hy4`:

```sh
cmake -S src/hy4flash -B /path/outside/checkout -DHY4_HIP_MATRIX_CHECK=ON -DCMAKE_BUILD_TYPE=Release
cmake --build /path/outside/checkout
ROCR_VISIBLE_DEVICES=<R9700 UUID from rocminfo> HIP_VISIBLE_DEVICES=0 /path/outside/checkout/hy4-hip-matrix-check
```

The check uses synthetic weights and needs no model file. It refuses to run unless exactly one gfx12 device is visible. It compares `linear_h` and `moe_experts` with CPU dequantization of the same bytes. `linear_h` covers S2–S6 and S8 at 3072×1536, 1536×3072 and a 200-row tail, with M from 1 to 300. That spans the GEMV, small-tile and full WMMA paths, under the default and speculative GEMV limits and FP16, 1-term and 2-term INT8 WMMA, and the gfx12 prefill route that dequantizes weights to FP16 once. `moe_experts` covers mixed (S2,S3), (S3,S3) and (S4,S4) experts, decode and every grouped tile, the one-token, FP32-input and accumulate variants, and host placement. Host-resident experts are skipped on the device and computed by `CpuExperts` from a synthetic `.strata` file. The relative-L2 limits are set by activation precision before grading: 2e-3 for FP16 and 2-term paths and 3e-2 for 1-term INT8 or Q8 activations. The retained `hy4_cpu_experts.cpp` links unchanged and selects its own AVX-512 or AVX2 kernel, so the upstream split-out `hy4_cpu_k512.cpp` is not needed for this lane.

### R9700/HIP attention and cache check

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

## Regina CUDA runs

The Qwen3.8-Flash-Next GSQ-RCO IQ3_XXS comparison used the same front end and the branch’s QFN engine on an RTX 4090, with a 131,072-token context, Q4 KV and MTP. Two 5,573-token inventory requests ran at 956 and 1,013 prompt tokens/s and 50.9 and 55.1 generated tokens/s. Both answers included the requested inventory count and over 1,100 visible answer tokens. A tool-call round trip returned the expected lookup result. The four Regina pilot tasks all earned full credit. The first two scored BBW tasks earned 3/3 and 6/6 on file-ring and file-ring-traverse.

Hy4 supports full-vocabulary sampling with `top_k=0` on both backends. Direct native requests that omit top-k keep Strata’s default of 64. The same sampling distribution applies to plain generation and DFly2 target verification.
