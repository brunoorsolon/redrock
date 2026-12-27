# Hy4-Flash on the R9700: #40 native-engine evidence

**Status:** standalone Linux `gfx1201` HIP runner compiled and packaged; exact native pair inspected and CPU full-model anchors measured. Native GPU generation, state continuation, an end-to-end fatal exit and candidate-vs-reference agreement are not yet measured. Neither these diagnostics nor a passing build qualify Hy4 for coding or through HTTP (#42).

## Candidate and exact inputs

- Source `84a063c441bc4b91fdf5d69e6db2071e2e6b7af5`, built with the [explicit recipe](../HY4.md#r9700hip-native-candidate), GCC `16.2.1`, ROCm clang `20.0.0`, CMake `4.3.0`. Build and package returned 0; shipped `strata-hy4` SHA-256 `9f3de8da74ae80c7a0ab8fba00e166575c37aed2ef91ad5c36bc6d1f4c559ebe`. Both device offload objects are `gfx1201`; CPU linker resolves selected repaired ROCr library `63fa08fa9461d6f5e652fa50d232116b317091dbf0bbe2204799dfd705b564ca` and system HIP, zstd and their dependents; no CUDA BLAS/llama.cpp/ggml library in this package. The package is engine-only with source pin, MIT and stb notices and `hardware_qualification: unqualified`.
- Running Fedora kernel `7.3.9-200.fc44.x86_64`; intended Radeon AI PRO R9700, PCI `0000:03:00.0`, ROCr UUID `GPU-26508202313fa2ac`. Read-only dependency resolution is not a GPU execution result. Under a sandbox with no device nodes, the package refused to start with exit 2.
- [Locked artifact pair](../../redrock.lock.json): SQ-64 verified at 62,030,467,072 bytes on Dec. 27 at 00:06:13 CET; Engram-Q8 at 67,584,905,216 bytes at 00:17:27 CET. Producer verified both whole-file SHA-256 values before making the filenames available. Independent header/directory check used those files: 1,433 trunk tensors and all 20,992 entries, 10,496 S2/S3, 7,216 S3/S3, 3,280 S4/S4, complete per-layer IDs and expected byte layout. SQ-64's Engram link agrees with the shard's section-4 digest `176944953bf2b601645d206171964f7fa51b77522ef5dc14ae61b0eb1c803d74` and 16,500,161 actual table pages. Code and weights have different licenses; there are no weights in the package.
- Packaged `--info` read the verified trunk and reported 42 layers, hidden 3,072, vocabulary 120,832, 512 routed experts, `drafter=none images=0`; `--export-tokenizer` extracted vocabulary JSON `2e3f3d22065c2be5765ce99ab2410411ae338b32ce809ea20dcdb61d00198e83` and raw template `63ddd5de294df36f10c8f2c8e5f7b2a9dc2011c8481335422f04554256aee4ad`. Missing file and wrong magic both refused with exit 1. The #32 GGUF has the same 120,832 token strings by ID, but different raw template (`11b12531403da5726b7e1f6003f479043b05999e6746d39af949cbcdfd715c35`) and nonidentical quantization and Engram encoding, so its logits cannot grade this engine.

## Native numerical controls

Freeze recorded before any candidate values, SHA-256 `25bdadac5ed19cbb9d7ba7d1244fe1f05a28dc1e6b246cb701a0aaebb9fe50d7`; forced ID manifest `0fe06a90a45f14e97ff9d20b6b8fda0cb06f96deda1eda0bdf79c0899d62d804`. The independent, CPU-only [forward test](../../third_party/polystrata-qwen4/src/hy4flash/cpu/hy4_cpu.cpp) uses native weight dequantization, non-absorbed attention, full-prompt recomputation (no runner cache), independent Engram reader and no HIP or runner calls. It is not a stock Strata executable. Run with full 42 layers, 8 threads, native Engram, `--dump --all-logits`, FP32 activations (`--act float`); repeat independently with quantized activations (`--act q8`) to report an arithmetic perturbation on the same weights. This is not the llama.cpp CPU/HIP noise floor and no #22 T1/T2 threshold is inferred from it. Check exact shape, finite logits and common IDs before comparing. The #32 data supply token IDs only; predictions come from the exact SQ-64 pair, not from either #32 logit arm or the candidate.

| Fixed input | Prompt tokens | Rows scored | Forced token file SHA-256 | Rendered prompt SHA-256 |
| --- | ---: | ---: | --- | --- |
| `chat-math` | 78 | 128 | `4b89660034849d5eb09a0ed87f24ff42e09edbfb06acec96252aab7011f9c956` | `4054de81f616814ffd3903067b5097e1c15f388885230381b9a472c6fd06e38d` |
| `chat-code` | 50 | 128 | `c85e23a1f9a9045f2e3b588b8818470d4eaffcfc8895bd1243be8c53d2f902b6` | `0083fa0bacd8dbed28a38bac4b84797dd61f8d3c69ca8a744290ac96e9fc7fe9` |
| `chat-trivia` | 47 | 128 | `5d337323ae15c73b21ba3ce1f5d10b013d102dd84d5b1d7a0fba7916b1c5e85b` | `5e7d78aa5b541a6d1f56b9dc020b41eb8c6456aeaaa52f5c89f5dc1e1c4f7eb7` |
| `text-window` | 528 | 16 | `d91fa545d1a08118c566e3f6791e9b3f2b5af13e5466c37884d63ded5f75b33e` | `92e40fe2a123e298ee988b59d086d11e8f6fb605a91407d0198c16c9900e8288` |
| `text-index` | 2064 | 16 | `b084891799a5158e76e18526e5681f42e04c63d3663effe447e4bef17d2b5aa7` | `517741ec7d1f127bff055bf8dda7f752c6c7eae61e836ab297f1317703c9af30` |

For chat inputs, concatenate each published `*.prompt.ids` and the first 127 `*.answer.ids` entries from [#32](hy4-hip-control/references), writing space-separated decimals followed by a newline. Score positions `prompt_length - 1` through the final supplied ID; each position predicts the next ID. For the two boundary inputs take 528 or 2,064 leading IDs of `text-4k.prompt.ids`, format them the same way, and score the last 16 rows. The window crosses 512 positions and the index test crosses 2,048. Decode each original prompt's IDs with the extracted tokenizer and specials retained for the rendered prompt identity. Candidate controls use `--ctx 4096 --draft off --gen 0 --all-logits --save-logits --temperature 0`, chunk equal to input length for the first three cases, 128 for the boundary cases. Comparison uses the existing top-20+rest scorer, direction exact-weight CPU float → other arm, plus top-token disagreements where the float margin is at least 0.5 nats. Report exact numeric results, not a coding or #22 pass.

Build the independent control with the local C++ toolchain, not the engine builder:

```sh
q=$PWD/third_party/polystrata-qwen4
c++ -std=c++17 -O3 -march=native -fopenmp -pthread -I"$q/include" -I"$q/src/hy4flash/run" \
  "$q/src/hy4flash/cpu/hy4_cpu.cpp" "$q/src/ngram/hy4_engram_reader.cpp" \
  "$q/src/artifact/strata_reader.cpp" "$q/src/quant/sk_codecs.cpp" -lzstd -o "$scratch/hy4-cpu-reference"
```

Run the following command separately for each input and `act` (`float` or `q8`), with a new output directory each time:

```sh
"$scratch/hy4-cpu-reference" --model "$trunk" --engram "$engram" --tokens "$forced_ids" \
  --layers 42 --threads 8 --act "$act" --all-logits --dump --out "$out"
```

CPU executable SHA-256 `ad0a8fc4d25b267a6ab25a1deba53a4d662c35820610af6a4000f29f4f0b4cf0`. Run each attempt with a private systemd scope and no GPU nodes, a 24 GiB group limit inclusive of file pages, no swap, 16 GiB MemAvailable floor and a 3,540-second attempt limit. All logs kept and no reported peak is a performance claim.

| Fixed input | CPU float / Q8 wall time | Top token agrees | Mismatches among margins ≥ 0.5 | Mean top-20+rest KL | Mean full-vocabulary KL |
| --- | ---: | ---: | ---: | ---: | ---: |
| `chat-math` | 158.50 s / 34.66 s | 128 / 128 | 0 / 121 | 0.000307799 | 0.000306374 |
| `chat-code` | 128.52 s / 25.14 s | 126 / 128 | 0 / 116 | 0.000867429 | 0.000863864 |
| `chat-trivia` | 112.08 s / 17.96 s | 128 / 128 | 0 / 124 | 0.003945931 | 0.003603411 |
| `text-window` | 330.90 s / 49.14 s | 13 / 16 | 0 / 12 | 0.134811428 | 0.009115802 |
| `text-index` | 1,259.72 s / 206.16 s | 14 / 16 | 0 / 7 | 0.047978664 | 0.011748169 |

All ten attempts read the exact pair and completed the full 42 layers. The CPU group peaked at 24 GiB including file cache, no attempt used swap, and minimum host MemAvailable was 55.37 GiB. Raw `logits.npy` SHA-256 values:

| Fixed input | FP32 activations | Q8 activations |
| --- | --- | --- |
| `chat-math` | `c7404ff153c1a03adacabb821b147d7775cac3085b9f395b88643b36cc0e0e38` | `0ad14aa1e0ca8a33c020d03833e00d8ec7985dfca32868ce4d4902f109658a10` |
| `chat-code` | `8e4e9c1189a62201597f7a0d14609a2046d5a8b0b1e6d40b6ea6f344d49904d4` | `0f7e082d2023ca274999766e259ef66aea8dcdf143e19ab643d09d7444c63314` |
| `chat-trivia` | `16d90d46a914221b8c0eacfb44267c0e6e0dcb6db12adb6dd9ce38dc98a31cdc` | `0b8817f1999cd74f6595d529f69360c07e2c2c4cef73443cb43bf3e1456a255b` |
| `text-window` | `71453bac753a4340f8a5cfd2f4853fcf55770bbc079cddfeb4504434db4aa2b4` | `a9b8ff6ce1785dd7e8114edd54d4551efdc2a23973d9d15904ae802100d8c3e0` |
| `text-index` | `a02a947107cada30c9541243f112ce3e7db5bf02fddeb5de4f544c6c74ef7894` | `427163a7616d2d56771757041d5dcad88891fbc9f106aded296a7d3608cf1605` |

The full logits, reconstruction controls and per-attempt memory, reads and clocks are preserved on the test host. The score is a comparison of the two independent CPU modes, not a result for the GPU candidate.

## Native protocol and limits

The frozen diagnostic is 4,096 context, FP16 KV on device, 128-token prefill chunks for the line protocol, one native child, no drafting or images, 12 GiB expert arena, at most 52 decimal GB for resident CPU experts, eight CPU threads, and on-demand Engram direct I/O. Guard headroom independently of placement values: candidate 25 GiB / whole R9700 28 GiB (enforce 25 GiB on the whole device conservatively), model and buffers 60 GiB (conservative user-scope RSS plus any GTT increase), 72 GiB group inclusive of file pages, zero swap, and at least 16 GiB MemAvailable. Sample every 50 ms, retain startup/read metrics and all failures, and bound elapsed time to under one hour per attempt including cleanup. Do not start while another workload holds the card.

The native smoke uses initial `chat-trivia` prompt IDs, streams eight greedy tokens at temperature 0 (seed 7), extends those IDs by the generated IDs and the first eight `chat-code` prompt IDs, and requests eight more. Check `READY`, `T`, `RESUME`, `DONE`, correct prompt/reuse counts and shutdown with `QUIT` while the pipe stays open. Repeat the identical extended prompt from fresh state as a lifecycle check, not as the numerical oracle. Refuse out-of-range IDs, malformed token lists, invalid output limits and over-context prompts before accepting further `GEN` requests. For fatal behavior, exercise the real native forward error by injecting EIO on a 4-KiB Engram page read after `READY`, without modifying the inputs; wait for `ERR` and exit 1 while the parent keeps stdin open. The CPU-only regression independently verifies exit/flush while the native reader holds stdin's lock; replacing `_Exit` with `exit` in a disposable copy made the test fail via its 5-second alarm.

The real HIP loader's host validation function accepted the exact pair and refused wrong magic, wrong profile, mismatched digest and a page-aligned truncated copy. No GPU device nodes were exposed for these guard checks. Both retained HIP operator-test targets still compiled, and the attention reference's own CPU check passed; earlier real-GPU operator results are in [HY4.md](../HY4.md#r9700hip-matrix-and-expert-check). A 00:42:15 CET admission attempt did not start the candidate: another workload was holding 11,481,284,608 bytes of device memory. This is not a GPU execution failure or a change to the #24 feasibility decision.
