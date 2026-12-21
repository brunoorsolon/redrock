# Qwen4 llama.cpp/HIP control on the R9700 (issue #31)

Status: **working control, but unqualified for coding by the frozen rule: no context size passes.** Unmodified upstream llama.cpp runs the pinned Qwen4 files on the Radeon AI PRO R9700, with only the n-gram table left in system memory. All three coding tasks, the tool call, recovery after a cancelled request, prompt reuse and repeatable reference outputs work. The long-context fixture fails at every size, because its last question (retrieve three seals and add three numbers, with reasoning off) is wrong each time. This is the reference for [#41](https://github.com/brunoorsolon/redrock/issues/41) and [#43](https://github.com/brunoorsolon/redrock/issues/43). It says nothing about Redrock's own engine.

Measured on 2026-12-21 and 22. All 78 attempts made with the runner, including the 13 that failed or were refused, are in [attempts.json](qwen4-hip-control/attempts.json). Seven diagnostic runs outside it are [described below](#failed-and-refused-attempts).

## What #41 and #43 need to know

- **Compare long-context answers question by question.** The three retrieval questions are right up to 131,072 tokens. The combined question also fails at every size on the [CUDA control](qwen4-cuda-control.md), so the overall verdict cannot separate the engines.
- **Use `reasoning_effort: high` for the coding tasks.** This model's template refuses the protocol's `medium`. The owner [chose `high`](https://github.com/brunoorsolon/redrock/issues/31#issuecomment-7928183550), the template's default, before the runs.
- **The frozen "same top token" gate (T1) is stricter than llama.cpp's own agreement.** Its HIP and CPU backends disagree at 36 of 2,761 positions where HIP's lead is at least 0.5 nats. State a tolerance that accounts for this before judging Redrock. The KL gate (T2) works as frozen, with the noise floor below.
- **Use the same grading image**, ID `b9923edc852c32779e1540e6347ef0da72d3d9460e64a5d4353fc1b78fbe9340`. A rebuild gets another ID. `podman load -i ~/.local/share/redrock/us2-acceptance-b9923edc852c.tar` restores it on this host.

## Setup

| Item | Value |
| --- | --- |
| GPU | Radeon AI PRO R9700, `gfx1201`, 32,061,259,776 bytes, PCI `0000:03:00.0`, ROCr UUID `GPU-26508202313fa2ac`; 0.26 GiB in use before each attempt |
| Host | Ryzen 7 9800X3D, 123 GiB RAM, model files on an NVMe SSD (Kingston SKC3000), Fedora 44, kernel `7.3.9-200.fc44.x86_64` |
| llama.cpp | the [#26 build](llama-reference.md), tag `b13520`, commit `37ef73b56d010c3ea5de411e6bd9b02542ca9cb9`. `verify` passed before the runs, with no build difference and no host library drift, so its record also identifies the ROCm libraries |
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
| 548,864 | 546,784 (99.6%) | 1 of 3 | wrong | 1,602 | 341 s | 0.57 s | 46.9 / 46.9 | 27.96 |
| 262,144 | 260,075 (99.2%) | 2 of 3 | wrong | 1,884 | 138 s | 0.43 s | 53.3 / 53.4 | 20.61 |
| 196,608 | 194,522 (98.9%) | 2 of 3 | wrong | 1,967 | 98.9 s | 0.40 s | 55.0 / 55.0 | 18.93 |
| 131,072 | 129,017 (98.4%) | 3 of 3 | wrong | 2,065 | 62.5 s | 0.36 s | 58.6 / 58.6 | 17.25 |
| 98,304 | 96,229 (97.9%) | 3 of 3 | wrong | 2,120 | 45.4 s | 0.33 s | 59.9 / 59.9 | 16.41 |

- **Kind of error:** the retrieval questions that fail ask about the early part of the document: the 10% depth at 196,608 and 262,144, and also the 50% depth at 548,864. In the combined question at 98,304, all three seals are right and only the sum is wrong.
- **Prompt reuse** gave the same verdicts as a fresh prompt at the four standard sizes, and reprocessed about 500 tokens. At 548,864 the reuse and decode figures come from a separate attempt. Its 0.57 s is for a new question after the same document.
- **Time limit:** four fresh prompts at 548,864 do not fit in 15 minutes, so each question there had its own attempt.

## Coding and tools

The unchanged acceptance harness ran each task once, with the server at 548,864 tokens. The harness tells its agent that the context is 32,768 tokens, and no conversation used more than 13,773. These runs therefore show coding ability, not coding at long context. The coding tasks, the tool call and the recovery check did not run at the smaller sizes, which had already failed the long-context fixture. #43 has a matching result here only at 548,864.

| Task | Result | Time | Turns / tool calls | Generated tokens |
| --- | --- | ---: | ---: | ---: |
| `bugfix` | passed: 6 of 6 tests, test file unchanged | 26 s | 6 / 10 | 1,525 |
| `md-toc` | passed: 4 of 4 hidden tests, and its own 25 | 169 s | 14 / 16 | 10,447 |
| `kvstore` | passed: every black-box check | 103 s | 7 / 7 | 6,203 |

- **Tool call and continuation:** passed at 548,864. One `lookup` call with `{"key":"redrock-check"}`, then `739281`.
- **Recovery:** a request cancelled mid-answer was followed by a correct one. Every attempt started a new server.
- **Container runtime:** the harness calls `docker`, which is not running on this host. [docker-shim](qwen4-hip-control/docker-shim/docker) passes those calls to rootless Podman and lets the container reach the server on loopback. The harness files match the protocol's hashes.

## Speed and resources

- **Short prompt:** 256 tokens at 64.5 to 65.4 tokens/s, by both engine and HTTP timing, three runs.
- **Engine only** (`llama-bench`, three repetitions, random tokens): prompts of 512, 4,096 and 16,384 tokens at 2,307, 2,546 and 2,426 tokens/s. Decode ran at 65.6, 65.5 and 30.3 tokens/s. The slow third repetition is unexplained and was not rerun, so do not use the average of 53.8 as a baseline.
- **Startup at 98,304:** 4.0 s with both files evicted from the page cache, with 15.5 GB read. At 548,864 with a warm cache: 2.0 s.
- **System memory:** at most 2.6 GiB of private process memory. Mapped model files bring the resident size to at most 23.4 GiB, in a CPU reference run. The largest total charged to an attempt was 15.2 GiB, during the cold start, including file cache. Available system memory never fell below 97 GiB.
- **Temperature:** at most 83 °C at the GPU hotspot, logged from the 98,304 run onward.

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

- **Seven long-context runs** gave at least one wrong answer, as described above.
- **Four size searches** crossed the 28 GiB limit and were killed.
- **`start-cold-98304`** crashed with a segmentation fault because the runner had made `/tmp` read-only. The core dump's stack is in `libamdhip64`: `amd::HostQueue::terminate`, called while `hipMemsetAsync` creates its first stream. Seven short runs outside the runner found the cause and are not in `attempts.json`. The server started normally without the sandbox. Of six `llama-bench` runs in sandbox variants, the four with a read-only `/tmp` crashed and the two with a writable one passed. Each attempt now has a private `/tmp`.
- **`start-262144`** was refused, because the previous attempt's device memory had not been released yet. The runner now waits for that.

Every figure above comes from the fixed runner, except the cold start, which had only the first fix.

## Repeat

Restore the [#26 build](llama-reference.md#reconstruct), then for example:

```sh
python3 docs/qualification/qwen4-hip-control/run.py long --ctx 98304 --label long-98304 \
  --gpu GPU-26508202313fa2ac --bin /tmp/redrock-llama-reference/reference/build/bin \
  --model /path/to/Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS-00001-of-00002.gguf --out /path/to/new-evidence
```

`references.py run` needs the logits helper, which is linked to the control's library and not part of it: `g++ -O2 -std=c++17 tools/qwen35/q36_llama_dump.cpp -I<source>/include -I<source>/ggml/include -L<bin> -lllama -lggml -lggml-base -Wl,-rpath,<bin> -o llama-dump`. The one used here has SHA-256 `80dca76ad14d67142477d6bd084699456df92f430caad8ea3c01167f6b4165fa`.
