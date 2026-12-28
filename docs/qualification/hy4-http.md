# Hy4-Flash on the R9700 through Redrock HTTP (#42)

**Status: qualified for this configuration, grade A (90.0/100).** The standalone HIP engine of [#40](hy4-native-candidate.md) serves the released SQ-64/Engram-Q8 pair through `unbiased-strata`. The real HTTP interface checks and 96K coding minimum passed. All four occupied high-reasoning questions passed in all three seeds at 98,304, and once at each of 262,144, 196,608 and 131,072 (seed 7). The qualification does not cover other models, devices, kernels, concurrent requests, images or drafting. See the [run freeze](hy4-http/frozen-plan.md), [exact identity](hy4-http/identity.json), and [report card](report-cards/hy4-redrock-hip.md).

See the [R9700 reconstruction and comparison guide](r9700-coding.md) for both qualified configurations and the differences between the control builds.

The separate [#111 endurance measurement](hy4-http/soak.md) passed a two-hour mixed-traffic interval on this configuration with tighter host memory controls, but failed its independent recovery tolerance. It does not change the #42 coding grade.

## Setup and controls

One request at a time, text only and drafting off. A real Fedora 44/R9700 `gfx1201` on kernel `7.3.9-200.fc44.x86_64` uses the selected repaired ROCr library, not a system/runtime change. The released `.strata` files and the #40 native build are byte-pinned. Each final pack filename was exposed only after whole-file hashing. The verified pair is identified by its acquisition receipt, immutable path and stat identity on this host. In the 196,608-token live attempt, `/proc` showed both expected pack file descriptors and the exact mapped libraries, including repaired ROCr, system HIP, and COMGR. Starting with the automated provenance check, attempts verify the pack stat identity and measure loaded libraries rather than assuming `ldd` is the runtime. The later FD check records the actual open pack descriptors and compares them directly to acquisition pins, not a re-stat of the filenames; [live read-only proof](hy4-http/live-input-fds.json) records the descriptors, mapped hashes and negative comparisons. The HTTP adapter is a separate offline CPU build, using llama.cpp only for tokenization, chat rendering/parsing and HTTP support. One fresh server per long-context scored request. The exposed ROCr device mask selects only the R9700; AMD requires the second enumerated render node at discovery. The coding harness and grader use the unchanged pinned image and scripts; [the isolation test](hy4-http/test-coding-isolation.sh) proves the networkless grading path can only reach the bound local server socket and that the parent cgroup caps memory and disables swap.

The first 262,144-token startup used 12 GiB expert VRAM and was stopped at 25.59 GiB of whole-card VRAM, from a 59,916,288-byte baseline. This is a potential candidate-cap overrun; the candidate-only peak is unknown. The sampled whole card remained below 28 GiB. Adapter READY and the scored request were never reached; retain the failed startup, without scoring it or calling it a void. Do not repeat that configuration. At 9 GiB expert VRAM, keeping the 52 decimal GB CPU tier and 4,096-token chunks, the first occupied pass peaked at 22.71 GiB whole card. The first successful 9 GiB runs retained the earlier 25 GiB trip; following attempts leave headroom using a 24 GiB whole-card monitoring trip point below the 25 GiB candidate cap. Each attempt records its actual trip limit. The earlier attempts also lack automatic per-run FD/map observation; do not impute that to them. The maximums are sampled lower bounds; cumulative cgroup memory uses the kernel's own peak.

| Context rung | Ledger records | Longest high-reasoning prompt | Occupancy |
| ---: | ---: | ---: | ---: |
| 262,144 | 6,229 | 253,418 | 96.67% |
| 196,608 | 4,618 | 187,886 | 95.56% |
| 131,072 | 3,007 | 122,366 | 93.36% |
| 98,304 | 2,201 | 89,580 | 91.13% |

These are the actual adapter-rendered prompt counts; the per-probe message, rendered-prompt and token-ID hashes were frozen before their runs. Allocating a rung is not proof of passing at its occupied size. The four standard rungs are evaluated descending. The model's absolute 1M limit is outside the demonstrated placement envelope.

## HTTP interface, restart and storage

All nine #43 interface checks passed at 98,304 tokens. A streamed `ready` matched the whole reply; the high-reasoning multiplication answer was `391` with a separate nonempty reasoning field and no template markers. The count request stopped at exactly 16 completion tokens with `finish_reason=length`. A prompt that rendered to 98,429 tokens was refused with HTTP 400 (`exceed_context_size_error`; 98,304 allocated, 1 reserved); the next request answered `ready`. The native runner reused 40,003 of 40,020 positions for a follow-up: 0.38 s client TTFT after 42.64 s for the initial 40,002-token prompt.

A disconnect during an occupied prefill reached the native engine, which returned `DONE … cancel` with zero generated tokens; a clean follow-up answered in 2.50 s from the client disconnect boundary. The separate tool fixture streamed exactly one `lookup({"key":"redrock-check"})`, then the appended result caused the next request to return `739281`. That run also cancelled while generating (22 tokens before native `cancel`) and returned `ready` to its following request. The interface process shut down through SIGTERM in 0.464 s with exit 0. A separate fresh adapter/engine pair on a new port then returned `ready`, and also exited 0 (`restart-after-interface`). No template validation, GPU guard or fake engine stands in for these HTTP observations.

| Startup at 98,304 | Adapter READY | First short streamed token | Observed process disk reads |
| --- | ---: | ---: | ---: |
| Cold-advised, both target files only | 9.619 s | 0.458 s | 62.0 GB |
| Immediate warm/uncontrolled repeat | 9.104 s | 0.431 s | 57.6 GB |
| #32 v1 cold GGUF | 17.2 s | Not directly compared | 61.4 GB |

`POSIX_FADV_DONTNEED` was applied to the two model files for the cold-advised run, not to the system cache; it is an advisory best effort, not proof of cold media. The next run still copied the expert tier and used native direct Engram I/O. Fit-only READY times do not measure model startup. The #32 warm starts were uncontrolled. In three short greedy 256-token requests at 98,304, Redrock sustained 18.28, 19.46 and 21.69 tokens/s at the client vs 21.6, 22.3 and 22.4 for #32; the native Redrock decode times were 13.95, 13.11 and 11.76 s.

## Observed upper-rung results

For the 262,144-token configuration, the four scored prompts generated 212, 238, 312 and 467 tokens through SSE. They all returned the exact requested answer, including `6acac35244-a35e80ecef-4ab3c2008d:688` for retrieve-and-add. All four had zero reused tokens, no draft tokens, no group swap, and clean adapter shutdown with memory returning to baseline.

| Context | Seed 7 correct | First prompt tokens | Native prefill, tokens/s | Streamed TTFT | HTTP decode, tokens/s |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 262,144 | 4/4 / 4/4 | 253,392 | 838 / 307 | 302.82 / 824.73 s | 18.57 / 7.58 |
| 196,608 | 4/4 / 4/4 | 187,860 | 867 / 320 | 216.83 / 588.00 s | 20.22 / 9.19 |
| 131,072 | 4/4 / 4/4 | 122,340 | 897 / 329 | 136.50 / 371.61 s | 22.02 / 11.77 |
| 98,304 | 4/4 / 4/4 | 89,554 | 912 / 342 | 98.35 / 261.73 s | 22.13 / 13.57 |

Each cell compares Redrock SQ-64/Engram-Q8 first, then #32 llama.cpp Q2_K_XL. Only the first question per rung is a fresh-prefill timing comparison (at 98,304 the control cached 11 of 89,554 tokens). llama.cpp reused the ledger on later questions, while Redrock started each probe from a new server. Report cache timings separately. The first generated token comes from the last prefill position; the engine's decode time and client sustained decode are different clocks.

Across the four Redrock attempts at each rung and the corresponding #32 v2 grouped attempt, measured peaks were:

| Context | Whole GPU peak, GiB | Cgroup peak, GiB | Process RSS peak, GiB | Minimum MemAvailable, GiB | Largest disk-read counter, GB |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 262,144 | 22.71 / 24.53 | 52.14 / 72.00 | 51.02 / 61.07 | 32.72 / 53.93 | 68.2 / 51.6 |
| 196,608 | 21.19 / 24.62 | 51.04 / 54.23 | 51.01 / 62.70 | 33.08 / 55.10 | 64.8 / 31.8 |
| 131,072 | 19.74 / 24.71 | 51.04 / 72.00 | 51.01 / 60.25 | 33.86 / 56.36 | 62.7 / 48.2 |
| 98,304 | 19.10 / 25.80 | 51.02 / 56.12 | 51.00 / 55.79 | 34.42 / 55.37 | 61.7 / 51.4 |

At 98,304 the Redrock values cover the four separate seed-7 probes; #32 recorded seeds 7–9 together (including tools and recovery), so its seed-7-only resources are unavailable. Host headroom at admission differed. Disk read counters cover the whole measured attempt, not bytes allocated by a specific tier; startup OS cache was uncontrolled in these runs. The lower Redrock peak GPU memory and larger read counts do not isolate an engine effect.

## Greedy timing and reuse (ungraded)

These runs use temperature 0 and template `no_think`, with the frozen 2,048-token reserve and the same ledger prefix counts as #32 v1. Redrock's native reuse is only for a token-for-token extension of its resident sequence; changing the question or repeating a request after it has generated an answer is not such an extension. Thus the cache-requested ledger replays and the demonstrably reused threaded follow-up above measure different paths. The adapter does not independently control `cache_prompt`; the fresh requests and native reuse settings in the ledger are recorded rather than inferring a cache hit from the flag.

| Context | First prompt tokens | Native prefill, tokens/s | Fresh TTFT | Middle replay TTFT | Full-context HTTP decode, tokens/s | Greedy replay answers correct |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 262,144 | 260,067 | 828 / 307 | 314.60 / 848.00 s | 312.69 / 0.82 s | 21.88 / 8.13 | 3/4 / 3/4 |
| 196,608 | 194,518 | 860 / 317 | 226.43 / 613.71 s | 224.41 / 0.67 s | 22.76 / 9.71 | 2/4 / 3/4 |
| 131,072 | 128,980 | 893 / 330 | 144.60 / 391.12 s | 142.58 / 0.52 s | 23.99 / 12.48 | 1/4 / 1/4 |
| 98,304 | 96,191 | 899 / 328 | 107.16 / 293.55 s | 104.43 / 0.43 s | 24.30 / 14.60 | 2/4 / 3/4 |

Redrock first, then [#32 v1](hy4-hip-control.md#context). Redrock ledger replays reused zero tokens. The #32 replay reused as many as 260,066 positions. The greedy retrieve-and-add answer was wrong in both arms, unlike the high-reasoning results. None of these timings or answers earns points.

## Coding tasks

All 36 scored first results exist: 33 passed. The six coding tasks passed 15/18 vs #32's 17/18; all 12 floor retrievals and six tool/recovery runs passed in both. The coding means were 7 minutes and 5,966 output tokens for Redrock, 8 minutes and 6,926 tokens for #32. Read these as whole-configuration observations, not a model ranking or an engine-only speed test.

The first frozen `bugfix` run (seed 7, 98,304 announced context, `high`) completed in 97 s with 1,659 generated tokens, six assistant turns and 12 completed tool calls. The actual work tree changed `pkg/duration.py`, `pkg/intervals.py` and `pkg/slug.py`, added `NOTES.md`, and left `tests/test_pkg.py` byte-identical (`946d4c0261b55e75bcd7b34818dc38666e254ea8dea8f78059f28b52f5a73ed8`). The pinned grader returned six passing tests. The untouched seed failed all six when run independently through the same judge. The matching #32 v2 seed passed in 121 s and generated 1,950 tokens. See the [report card](report-cards/hy4-redrock-hip.md) for all graded runs; one task pass is not the final grade.

The first `md-toc` and `kvstore` runs (seed 7) failed: the initial transport wrapper made Pi a child of the launcher rather than PID 1, and the unchanged tool watchdog terminated both Pi and the relay at about 300 s. The requests started, so those two results are counted failures, not replaced or voided. Return Pi to PID 1 and exempt only its dedicated relay from the tool watchdog; the 300-second timeout still applies to tool children. The retained isolation test covers both the relay exemption and the selection of an aged tool child. Seed 8 `md-toc` passed all four hidden and nine own tests after 767 s. Seed 8 `kvstore` finished, but its program returned 413 before draining an oversized upload, which produced a broken pipe in the unchanged judge. It is a counted coding failure, distinct from the old watchdog and the adapter itself; #32 reported the same underlying program defect on its seed 9. The corrected transport completed each later long run; seed 9 `kvstore` passed the unchanged judge. None of the three failures was removed from the grade.

## Comparison boundaries

The [#32 v2 report card](report-cards/hy4-llama-hip.md) grades the 127,163,830,848-byte Q2_K_XL GGUF from `Serveurperso/Hy4-flash-GGUF` on unmodified llama.cpp `37ef73b56d010c3ea5de411e6bd9b02542ca9cb9`. It earned A (96.7/100) and met the 96K minimum. Its older [v1 control](hy4-hip-control.md) ran the retrieval questions without reasoning and did not qualify; keep these two outcomes separate. The v2 card and this run use equivalent high-reasoning ledger messages at the same four prefix sizes. The GGUF differs in weights, expert quantization, Engram layout, tokenizer/template metadata, CPU/GPU expert placement, prefill chunk size and cache/reuse behavior. Differences in timing or accuracy therefore compare whole setups, not the engines alone.

The [#40 exact-weight diagnostics](hy4-native-candidate.md#exact-weight-hip-diagnostic-results) found 414/416 top-token matches against independent CPU FP32 and zero differences at 380 positions where the margin was at least 0.5 nats. The V8 engine preserved those five logit dumps byte for byte. On its own GGUF, #32 measured 97.4% top-token agreement between CPU and HIP over 2,688 positions, 18 disagreements in 2,476 positions with at least 0.5 nats leading margin (largest 1.53 nats), and mean top-20+rest KL of 0.0145 nats across 21 sequences. Its three longest prompts had no CPU results. The diagnostics use different weights, sequences and backends; do not ratio their KL values or call them parity. The #32 GGUF's CPU/HIP floor is not applicable to Redrock; no formal T1 or T2 grade. Neither diagnostic substitutes for coding task success or establishes numerical parity at the new long-context settings.

## Limits and deferred work

Beyond the first 12 GiB startup, the highest sampled whole-card VRAM was 22.71 GiB; the highest cgroup peak including file cache was 55.07 GiB, the RSS+GTT model-tier proxy was at most 51.24 GiB, and MemAvailable stayed at or above 32.72 GiB. No sampled process group used swap, and all 252 recorded native request endings reported zero offered draft tokens. Startup, admission and test failures are retained in the ledger. Resource peaks are not interchangeable with separate exact per-tier high-water marks.

The nine hard-task runs (`hard-queue`, `hard-stock`, `hard-speed`, seeds 7–9) and two open-ended jobs (`hard-pack`, `hard-route`, seed 7) were time-deferred, not started. The four measured no-reuse timing rungs took about 80 minutes total; when they finished at 06:37 CET only about 48 minutes remained before the 07:25 evidence buffer for review. #43 spent 4.95 hours on the 11 supplemental runs. Even its shortest hard-task family (`hard-queue`) used 33k–34.5k output tokens; at Hy4's observed ~20–24 tokens/s, that is about 24–29 minutes of decode alone, before repeated prefills, tools and judging, and the 150k cap permits substantially longer runs. The 75-minute admission estimate did not fit. No shortened caps or substitute attempts, no hard-task score and no inferred open-job results. Revisit with a separate reserved window; the supplemental jobs do not affect the completed protocol grade.

## Repeat

Use the [native recipe](../HY4.md#r9700hip-native-candidate) to build the engine offline or reuse its exact preserved package, using the locally prepared pinned dependency. Build the matching adapter from the source commit in [identity.json](hy4-http/identity.json), not from an active install:

```sh
cmake -S . -B "$scratch/adapter" -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DSTRATA_FRONTEND=ON -DSTRATA_ENABLE_CUDA=OFF -DSTRATA_ENABLE_HIP=OFF \
  -DSTRATA_GGML_DIR="$prepared_llama_cpp"
cmake --build "$scratch/adapter" -j 12 --target unbiased-strata
```

Use the two pinned binaries (or links) in one directory and the verified model pair at the acquisition-pinned path; do not activate them. A different host or copy needs its own acquisition and runtime identity rather than inheriting the original stat record. The deadline is a future authorized epoch, not the historical mission deadline. Example of one first-result request, with a fresh evidence directory and sufficient approved headroom:

```sh
python3 -B docs/qualification/hy4-http/run.py retrieval \
  --label scored-262144-retrieval-10-7 --test retrieval-10 --seed 7 --ctx 262144 \
  --freeze docs/qualification/hy4-http/high-262144.json \
  --gpu GPU-26508202313fa2ac --bin "$bin" --out "$scratch/runs" --scratch "$scratch" \
  --model "$models/Hy4-Flash-SQ-64.strata" --rocr "$repaired_rocr" --deadline "$approved_epoch"
```

[Queue](hy4-http/queue.sh) lists the required core with `q` bound to the same pinned inputs. The raw logs, replies, resource samples, coding outputs and judges remain in the private NVMe evidence root; the [attempt ledger](report-cards/hy4-redrock-hip/attempts.json) records results and attachment hashes. Regenerate the report with:

```sh
python3 -B docs/qualification/hy4-http/run.py collect "$scratch/runs" "$scratch/attempts.json"
python3 -B tools/report_card.py docs/qualification/report-cards/hy4-redrock-hip/card.json "$scratch/attempts.json"
```
