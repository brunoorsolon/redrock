# Qwen4 llama.cpp/HIP control on the R9700 (issue #31)

Status: **working control, but unqualified for coding by the frozen rule: no context size passes.** Unmodified upstream llama.cpp runs the pinned Qwen4 files on the Radeon AI PRO R9700, with only the n-gram table left in system memory. All three coding tasks, the tool call, recovery after a cancelled request, prompt reuse and repeatable reference outputs work. The long-context fixture fails at every size, because its last question (retrieve three seals and add three numbers, with reasoning off) is wrong each time. This is the reference for [#41](https://github.com/brunoorsolon/redrock/issues/41) and [#43](https://github.com/brunoorsolon/redrock/issues/43). It says nothing about Redrock's own engine.

**Graded since then:** under version 2 of the protocol, with reasoning on, the same file and build have a [report card](report-cards/qwen4-llama-hip.md), and so does the same file [in Redrock](qwen4-http.md). What follows is the version 1 record.

Measured on 2026-12-21 and 22. All 80 attempts made with the runner, including the 14 that failed or were refused, are in [attempts.json](qwen4-hip-control/attempts.json). Seven diagnostic runs outside it are [listed below](#diagnostic-runs-outside-the-runner).

## What #41 and #43 need to know

- **Compare long-context answers question by question.** The three retrieval questions are right up to 131,072 tokens. The combined question also fails at every size on the [CUDA control](qwen4-cuda-control.md), so the overall verdict cannot separate the engines.
- **Use `reasoning_effort: high` for the coding tasks.** This model's template refuses the protocol's `medium`. The owner [chose `high`](https://github.com/brunoorsolon/redrock/issues/31#issuecomment-7928183550), the template's default, before the runs.
- **The frozen gates stay as they are.** For context when reading a T1 ("same top token") result: llama.cpp's own HIP and CPU backends differ at 36 of 2,761 positions where HIP's lead is at least 0.5 nats. This record does not change T1 or set a tolerance for it. That would need a protocol revision approved by the owner. T2 uses the noise floor below.
- **Use the same grading image**, ID `b9923edc852c32779e1540e6347ef0da72d3d9460e64a5d4353fc1b78fbe9340`. A rebuild gets another ID. `podman load -i ~/.local/share/redrock/us2-acceptance-b9923edc852c.tar` restores it on this host.

## Setup

| Item | Value |
| --- | --- |
| GPU | Radeon AI PRO R9700, `gfx1201`, 32,061,259,776 bytes, PCI `0000:03:00.0`, ROCr UUID `GPU-26508202313fa2ac`; 0.26 GiB in use before each attempt |
| Host | Ryzen 7 9800X3D, 123 GiB RAM, model files on an NVMe SSD (Kingston SKC3000), Fedora 44, kernel `7.3.9-200.fc44.x86_64` |
| llama.cpp | the [#26 build](llama-reference.md), tag `b13520`, commit `37ef73b56d010c3ea5de411e6bd9b02542ca9cb9`. `verify` passed before the runs, and again before the 2026-12-22 ones on a copy restored after a reboot, with no build difference and no host library drift, so its record also identifies the ROCm libraries |
| Model | GSQ-RCO IQ3_XXS, 15,537,914,144 bytes, SHA-256 `6c9edd5ee7913f23bb57160408b0f9c7acf9d92354b84dcaba7bdbc0a0e5b033` |
| N-gram table | BF16, 40,960,917,696 bytes, SHA-256 `7acac59cc1bc60d702b85cb99bee81f9912a011b91e6051f836af5d45f70ad49` |
| Tokenizer and template | embedded in the first file; the server reports the template as `32f281fe8dda4d01939d4e09d77804c507b5217f341525ec1b1e495638e9c64b`, the same as in the CUDA control |
| Placement | all layers on the GPU (`--gpu-layers 99 --fit off`), n-gram table memory-mapped from disk, FP16 KV, one slot, batch 2048, micro-batch 512 |
| Flash attention | left on `auto`. The build has no RDNA kernel for attention over selected K/V rows (upstream enables it for NVIDIA only), so the server turns that variant off for this model's sparse attention, and likewise its direct depthwise convolution |
| Drafting | off (`--spec-type none`). The multi-token-prediction block is not loaded. Counters show 0 draft tokens in every server run that reached its final check, repeated prompts included |
| Sampling | temperature 0, `reasoning_effort: none`; the coding tasks use temperature 0.6, top-k 20, top-p 0.95, seed 7 and `high` |

Both files come from revision `5ad37d0645bfce69cab202c1077fad1243e25bed`. The second shard is a symbolic link to the table file.

The owner [authorized the inputs, unattended runs and limits](https://github.com/brunoorsolon/redrock/issues/31#issuecomment-7928183550) on 2026-12-21: 28 GiB of device memory, 72 GiB of process memory without swap, at least 16 GiB of available system memory, 15 minutes per attempt and 90 minutes per coding task. [run.py](qwen4-hip-control/run.py) enforced them and killed an attempt that crossed one. Each attempt had a read-only root and only the AMD device nodes. ROCr finds no GPU unless it can also open the integrated GPU's node, so the UUID mask, not file access, kept that GPU unused. The coding agent's own container ran outside these limits, with the harness's 2 GiB and two CPUs and without a GPU.

## Context

The largest size that loads within 28 GiB, in steps of 8,192, is 548,864 tokens; 557,056 crossed the limit. The frozen fixture ran there and at the four standard sizes.

| Context | Longest prompt | Retrieval | Retrieve and add | Prompt tokens/s, engine | First token, HTTP | First token with prompt reused, HTTP | Decode tokens/s, engine / HTTP | Peak GPU GiB |
| ---: | ---: | :---: | :---: | ---: | ---: | ---: | ---: | ---: |
| 548,864 | 546,784 (99.6%) | 1 of 3 | wrong | 1,602 | 341 s | 0.56 s | 46.9 / 46.9 | 27.96 |
| 262,144 | 260,075 (99.2%) | 2 of 3 | wrong | 1,884 | 138 s | 0.43 s | 53.3 / 53.4 | 20.61 |
| 196,608 | 194,522 (98.9%) | 2 of 3 | wrong | 1,967 | 98.9 s | 0.40 s | 55.0 / 55.0 | 18.93 |
| 131,072 | 129,017 (98.4%) | 3 of 3 | wrong | 2,065 | 62.5 s | 0.36 s | 58.6 / 58.6 | 17.25 |
| 98,304 | 96,229 (97.9%) | 3 of 3 | wrong | 2,120 | 45.4 s | 0.33 s | 59.9 / 59.9 | 16.41 |

- **Kind of error:** the retrieval questions that fail ask about the early part of the document: the 10% depth at 196,608 and 262,144, and also the 50% depth at 548,864. In the combined question at 98,304, all three seals are right and only the sum is wrong.
- **Prompt reuse:** the frozen questions were replayed in order against one server with `cache_prompt` on. Every question got the same verdict as with a fresh prompt, at every size. At the four standard sizes the replay followed the four fresh prompts, and each question reprocessed about 500 tokens. The column gives the typical time of the three retrieval questions.
- **Prompt reuse at 548,864** comes from a separate attempt, `long-548864-replay`: the first question with a fresh prompt (337 s to the first token), then all four in order with reuse. The prompts have the same token IDs as in the graded attempts. First tokens came after 0.16, 0.55, 0.56 and 0.63 s, with 4, 516, 516 and 547 tokens reprocessed. The first is that fast because it repeats the prompt just before it. The combined answer was wrong with other text than from the fresh prompt.
- **Decode speed at 548,864** comes from an older attempt, `long-548864-timing`, with 256 generated tokens. In the replay attempt the same request ended by itself after 146 tokens, at 48.3 tokens/s.
- **Time limit:** four fresh prompts at 548,864 do not fit in 15 minutes, so each question there had its own attempt.

## Coding and tools

The unchanged acceptance harness ran each task with the server at 548,864 tokens. The table shows the first run of each. The harness tells its agent that the context is 32,768 tokens, and no conversation used more than 13,773. These runs therefore show coding ability, not coding at long context. The coding tasks, the tool call and the recovery check did not run at the smaller sizes, which had already failed the long-context fixture. So #43 finds a matching coding, tool or recovery result here only at 548,864.

| Task | Result | Time | Turns / tool calls | Generated tokens |
| --- | --- | ---: | ---: | ---: |
| `bugfix` | passed: 6 of 6 tests, test file unchanged | 26 s | 6 / 10 | 1,525 |
| `md-toc` | passed: 4 of 4 hidden tests, and its own 25 | 169 s | 14 / 16 | 10,447 |
| `kvstore` | passed: every black-box check | 103 s | 7 / 7 | 6,203 |

- **Grading image:** all seven containers of these runs, agents and judges, started from the image ID [above](#what-41-and-43-need-to-know). The scripts name a tag that could have moved, so the proof is Podman's own journal, where each `podman run` process logged the ID that the tag resolved to. [grading-images.json](qwen4-hip-control/grading-images.json) lists them.
- **Pinned since then:** the shim now starts every container from the full image ID, refuses anything else and logs each start. `bugfix` ran once more that way (`coding-bugfix-pinned`) and passed again: 6 of 6 tests, 25 s, with the same turns, tool calls and token count.
- **Tool call and continuation:** passed at 548,864. One `lookup` call with `{"key":"redrock-check"}`, then `739281`.
- **Recovery:** a request cancelled mid-answer was followed by a correct one. Every attempt started a new server.
- **Container runtime:** the harness calls `docker`, which is not running on this host. [docker-shim](qwen4-hip-control/docker-shim/docker) passes those calls to rootless Podman and lets the container reach the server on loopback. The harness files match the protocol's hashes.

## Speed and resources

- **Short prompt:** 256 tokens at 64.5 to 65.4 tokens/s, by both engine and HTTP timing, three runs.
- **Engine only** (`llama-bench`, three repetitions, random tokens): prompts of 512, 4,096 and 16,384 tokens at 2,307, 2,546 and 2,426 tokens/s. Decode ran at 65.6, 65.5 and 30.3 tokens/s. The slow third repetition is unexplained and was not rerun, so do not use the average of 53.8 as a baseline.
- **Startup at 98,304:** 4.0 s with both files evicted from the page cache, with 15.5 GB read. At 548,864 with a warm cache: 2.0 s.
- **System memory:** at most 2.6 GiB of private process memory. Mapped model files bring the resident size to at most 23.4 GiB, in a CPU reference run. The largest total charged to an attempt was 17.2 GiB, including file cache, in the replay attempt that first read the model after a reboot. Available system memory never fell below 97 GiB.
- **Temperature:** at most 83 °C at the GPU hotspot, logged from the 98,304 run onward and during the two attempts added on 2026-12-22.

Speeds come from single runs unless a count is given. Peaks are sampled every 50 ms and cover the whole card. Nothing else large used the GPU: the local model server was stopped for the session and started again afterwards. Other programs used the CPU at times; each attempt records the system load.

## Reference outputs

[references/](qwen4-hip-control/references) has the same layout as the CUDA control: 24 sequences of 128 scored steps, with exact token IDs and, per backend and step, the top token, its lead and the 20 most likely tokens. All 24 prompts have the same token IDs as there. The 20 chat answers are HIP's own greedy ones, and 19 of them differ from CUDA's. [summary.json](qwen4-hip-control/references/summary.json) has the comparison per sequence.

| HIP against CPU, 24 sequences, 3,072 steps | Result |
| --- | --- |
| Mean KL, top 20 plus rest (the T2 noise floor) | 0.0297 nats; from 0.0029 to 0.0687 per sequence |
| Same top token | 95.9% |
| Different top token where HIP's lead is at least 0.5 nats | 36 of 2,761 positions, in 16 sequences; largest lead 3.02 nats |
| HIP repeated (three sequences) | bit for bit identical |

T2 uses the floor of the positions being scored, so take it from the matching sequence. Which backend is closer to the original model was not determined. The full logits are on this host in `~/.local/share/redrock/evidence-31`, next to the logs and the coding runs, with their SHA-256 values in `attempts.json`. Without them, read the top-20 files with `read_top20()` in [references.py](qwen4-hip-control/references.py); `references.py verify` checks them and needs NumPy.

## Failed and refused attempts

- **Eight long-context runs** gave at least one wrong answer, as described above.
- **Four size searches** crossed the 28 GiB limit and were killed.
- **`start-cold-98304`** crashed with a segmentation fault because the runner had made `/tmp` read-only. The core dump's stack is in `libamdhip64`: `amd::HostQueue::terminate`, called while `hipMemsetAsync` creates its first stream. The [diagnostic runs](#diagnostic-runs-outside-the-runner) below found the cause. Each attempt now has a private `/tmp`.
- **`start-262144`** was refused, because the previous attempt's device memory had not been released yet. The runner now waits for that.

Every figure above comes from the fixed runner, except the cold start, which had only the first fix.

### Diagnostic runs outside the runner

These seven runs on 2026-12-21 looked for the cause of the `start-cold-98304` crash. They are not in `attempts.json`, and none is a measurement. Each `llama-bench` run used 32 prompt tokens and 4 generated ones, in the runner's first sandbox with the change shown.

| Time (UTC) | Run | Outcome | Evidence |
| --- | --- | --- | --- |
| 22:23:07 | `llama-server` at 98,304 tokens, no sandbox | started, healthy within 3 s | `get-the-crash-backtrace-…txt` |
| 22:23:20 | `llama-bench`, sandbox unchanged (read-only `/tmp`) | crashed, exit 139 | `core-1591732` |
| between | private `/tmp` | passed, exit 0 | `isolate-which-sandbox-…txt` |
| 22:23:26 | the host's `/dev`, read-only `/tmp` | crashed, exit 139 | `core-1605001` |
| between | writable root, so a writable `/tmp` | passed, exit 0 | `isolate-which-sandbox-…txt` |
| 22:23:32 | the host's `/dev/shm`, read-only `/tmp` | crashed, exit 139 | `core-1615354` |
| 22:23:34 | own process namespace and `/proc`, read-only `/tmp` | crashed, exit 139 | `core-1619001` |

All four crashes have the same stack as `start-cold-98304` (`core-1550298`), so they failed at the same stage. The files are on this host in `~/.local/share/redrock/evidence-31/diagnostics`: the commands with their output, and for each crash the core dump and its stack. Two things could not be recovered. The `llama-bench` error output was discarded when the runs were made, and only the last lines of the `llama-server` log were kept. The same directory holds the seven earlier `llama-server --list-devices` checks, which loaded no model and showed that ROCr also needs the integrated GPU's node.

## Repeat

Restore the [#26 build](llama-reference.md#reconstruct), then for example:

```sh
python3 docs/qualification/qwen4-hip-control/run.py long --ctx 98304 --label long-98304 \
  --gpu GPU-26508202313fa2ac --bin /tmp/redrock-llama-reference/reference/build/bin \
  --model /path/to/Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS-00001-of-00002.gguf --out /path/to/new-evidence
```

The exit status is nonzero when an attempt fails or gives a wrong answer; its JSON record and log stay either way.

`references.py run` needs the logits helper, which is linked to the control's library and not part of it: `g++ -O2 -std=c++17 tools/qwen35/q36_llama_dump.cpp -I<source>/include -I<source>/ggml/include -L<bin> -lllama -lggml -lggml-base -Wl,-rpath,<bin> -o llama-dump`. The one used here has SHA-256 `80dca76ad14d67142477d6bd084699456df92f430caad8ea3c01167f6b4165fa`, built before the helper got its option for Hy4 (#32).
