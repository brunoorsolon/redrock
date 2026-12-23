# Hy4-Flash llama.cpp/HIP control on the R9700 (issue #32)

Status: **working control, but unqualified for coding by the frozen rule: no context size passes.** Unmodified upstream llama.cpp runs a 118 GiB Hy4-Flash file on the Radeon AI PRO R9700, with the experts in system memory and the Engram table read from disk by row. All three coding tasks, the tool call, recovery after a cancelled request and prompt reuse work. The long-context fixture fails at every size: at 761,856 tokens one prompt takes longer than the approved hour, and at the four standard sizes its last question (retrieve three seals and add three numbers, with reasoning off) is wrong each time. This is the reference for [#42](https://github.com/brunoorsolon/redrock/issues/42). It says nothing about Redrock's own engine.

**Graded since then:** under version 2 of the protocol, with reasoning on, the same file and build have a [report card](report-cards/hy4-llama-hip.md). What follows is the version 1 record.

Measured on 2026-12-22. All 81 attempts, including the 12 that did not pass, are in [attempts.json](hy4-hip-control/attempts.json).

## What #42 needs to know

- **What the verdict means.** The rule asks its long-context questions with reasoning off, while the models are used with reasoning on. The Qwen4 controls fail the same question ([HIP](qwen4-hip-control.md), [CUDA](qwen4-cuda-control.md)), and Qwen4 answered it correctly with reasoning on in an ungraded CUDA run. Hy4 was not tried that way here. [Version 2](comparison-protocol.md) of the protocol replaces the yes/no verdict with a graded report. This record stays under version 1.
- **Hy4 fails in other places than Qwen4.** Both get the combined question wrong at every size where it was asked, usually with wrong seals and not only a wrong sum. In the single-record questions, Qwen4 on HIP is right up to 131,072 tokens and misses some at larger sizes. Hy4 misses one at 131,072 and is right at 98,304, 196,608 and 262,144.
- **Use `reasoning_effort: high` for the coding tasks.** The template refuses the protocol's `medium`. The owner [chose `high`](https://github.com/brunoorsolon/redrock/issues/32#issuecomment-7946201015), the template's default, before the runs.
- **Send `no_think` to turn reasoning off.** The template accepts only `high` and `no_think`. The pinned server drops the protocol's `none`, and the template then falls back to `high`: reasoning would be on without any error. The runner sends `no_think` wherever the protocol says `none`, and each record says so.
- **Use the same grading image**, ID `b9923edc852c32779e1540e6347ef0da72d3d9460e64a5d4353fc1b78fbe9340`.

## Setup

| Item | Value |
| --- | --- |
| GPU | Radeon AI PRO R9700, `gfx1201`, 32,061,259,776 bytes, PCI `0000:03:00.0`, PCIe 5.0 x16, ROCr UUID `GPU-26508202313fa2ac` |
| Host | Ryzen 7 9800X3D, 123 GiB RAM, model file on an NVMe SSD (Kingston SKC3000), Fedora 44, kernel `7.3.9-200.fc44.x86_64` |
| llama.cpp | the [#26 build](llama-reference.md), tag `b13520`, commit `37ef73b56d010c3ea5de411e6bd9b02542ca9cb9`. `verify` passed before and after the runs with no build difference and no host library drift, so its record also identifies the ROCm libraries |
| Model | `Hy4-flash-220B-A12B-v1.0-Q2_K_XL.gguf`, 127,163,830,848 bytes, SHA-256 `d01500e26d1684afb05fd6a88b7ce08fed48529a6fa784df03c21215b89a498f`, checked after the download |
| Source and license | `Serveurperso/Hy4-flash-GGUF` at `464fd7168644641a12baba1bba812bb30ae959e4`; Tencent Hy License v1.0 |
| Tokenizer and template | embedded in the file; 120,832 token IDs; template SHA-256 `7ef2cd67236bbafd9477e436fe2882340c2c3cc07ab5a538424cb7c5b2f6065a` as the server reports it, which is not the hash of the raw string in the file |
| Placement | all layers on the GPU, routed experts in pinned system memory (`--cpu-moe --load-mode none`) with a cache of them on the GPU (`--moe-cache-mib`), Engram table read by row from the mapped file, FP16 KV, one slot |
| Drafting | off (`--spec-type none`). The file has no multi-token-prediction block |
| Sampling | temperature 0 and reasoning off; the coding tasks use temperature 0.6, top-k 20, top-p 0.95, seed 7 and `high` |

The owner [authorized the input, the use of the card and the limits](https://github.com/brunoorsolon/redrock/issues/32#issuecomment-7946201015) on 2026-12-22, before any run: 28 GiB of device memory, 72 GiB of process memory without swap, at least 16 GiB of available system memory, 60 minutes per attempt and 90 minutes per coding task. [control.py](hy4-hip-control/control.py) runs the Qwen4 control's [runner](qwen4-hip-control/run.py) with this model's placement and time limit, so enforcement, isolation and grading are the same.

### How this file differs from Redrock's proposed input

The [feasibility record](../HY4_HIP_FEASIBILITY.md) proposes an SQ-64 `.strata` pack with a separate Engram-Q8 shard for Redrock. This control cannot read those, so #42 compares two different quantizations of the same model.

| Part | This control: one GGUF file | Proposed Redrock input: two `.strata` files |
| --- | --- | --- |
| Routed experts | Q3_K (down) and Q2_K (gate and up) for every expert, with an importance matrix; 50.09 GiB | a mix chosen per expert: 10,496 with S2_K gate/up and S3_K down, 7,216 all S3_K, 3,280 all S4_K |
| Engram table | Q8_0; 62.70 GiB | int8 with an FP32 scale per row; 67,584,905,216 bytes |
| Everything else | mostly Q6_K; 5.6 GiB | in the trunk file, 62,030,467,072 bytes with the experts |
| SHA-256 | `d01500e2…a498f`, as above, checked here | trunk `b2cc38fe4bded35df82a701f9e868ea09c6fcd9be52c8446289e394f804417b2`, Engram `ab0cf9b3f9c64bd25f6212d4508e7443ab8b9bc133fbccc7bdfb83510a20c2c1`; the publisher's values, neither file was downloaded |

Do not attribute a difference in answers, speed or memory between the two to the engine alone. The numerical T1 and T2 comparisons need the same weights on both sides, so they do not apply between this file and the pack.

### Correction to the feasibility estimate

The feasibility record expected at least 12.5 GiB of the weights not to fit in memory. That assumed the whole Engram table had to stay resident. The pinned build reads its rows on demand, so only 50.4 GiB of weights need system memory, and at least 47.8 GiB stayed available throughout.

## Context

The largest size that loads within 28 GiB, in steps of 8,192, is 802,816 tokens; 811,008 crossed the limit. An attempt there was stopped after 157,710 prompt tokens, because the speeds measured so far projected 59.6 minutes for the prompt alone. The ladder's first size was then set to 761,856, the largest projected to finish with 5% of the time to spare. That projection was too optimistic: the prompt reached 95% when the hour was up, and at its last speed the prompt alone would have needed about 64 minutes.

**What this leaves open:** sizes between 262,144 and 761,856 were not tried, because the protocol goes from the first size straight to the standard ones. So the largest size that finishes a prompt within the hour is not known. It would not change the verdict for the sizes tried, but one of the untried sizes could in principle have passed.

| Context | Longest prompt | Retrieval | Retrieve and add | Prompt tokens/s, engine | First token, HTTP | First token with prompt reused, HTTP | Decode tokens/s, engine / HTTP | Expert cache, GiB | Peak GPU GiB |
| ---: | ---: | :---: | :---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 761,856 | 759,808 (99.7%) | no answer | not asked | 202 at 95% | over 60 min | – | – | 1 | 27.96 |
| 262,144 | 260,093 (99.2%) | 3 of 3 | wrong | 299 | 14.5 min | 0.77 s | 8.1 / 8.1 | 10 | 25.63 |
| 196,608 | 194,544 (99.0%) | 3 of 3 | wrong | 319 | 10.2 min | 0.51 s | 9.7 / 9.7 | 12 | 24.84 |
| 131,072 | 129,006 (98.4%) | 2 of 3 | wrong | 334 | 6.4 min | 0.52 s | 12.5 / 12.5 | 14 | 24.93 |
| 98,304 | 96,217 (97.9%) | 3 of 3 | wrong | 338 | 4.7 min | 0.43 s | 14.6 / 14.6 | 16 | 25.98 |

- **After the failure at 761,856,** the other three questions were not asked there, since each needs the same time. The micro-batch was 1,024 at that size and 2,048 at the standard ones.
- **Kind of error:** the wrong seals in the combined question belong to other records. At 262,144 the middle one comes from entry 170 instead of 3,196, and at 98,304 the same wrong seal appears twice. The sum is wrong each time as well.
- **Prompt reuse:** the questions were asked again in order with `cache_prompt` on, and 1 to 56 tokens were processed per question. At 98,304, 196,608 and 262,144 every question got the same verdict as with a fresh prompt. At 131,072 the 90% question was right with a fresh prompt and wrong with reuse. The column gives the median of the three retrieval questions.
- **Separate replays:** at 196,608 and 262,144 the reuse and decode figures come from their own attempts, `long-196608-replay` and `long-262144-replay`: the first question with a fresh prompt, then all four with reuse.
- **Other use of the card:** something else on this desktop held about 1.1 GiB of GPU memory, instead of the usual 0.26 GiB or less, before three attempts: the one at 761,856 and the first two at 262,144. The peaks in those two rows include it; the other 262,144 attempts peaked at 24.7 GiB.
- **Speed against micro-batch,** from the tuning runs at 98,304: 512 gave 213 tokens/s, 1,024 gave 291, and 2,048 to 8,192 gave 314 to 328. Prompt lengths (6,111 to 24,437 tokens) and expert caches (11 to 16 GiB) differed between them, so this chose a setting and is not a clean comparison. The GPU was 99% busy, and a second pass over text whose Engram rows were already in memory was no faster, so disk reads are not what limits it.

## Coding and tools

The unchanged acceptance harness ran each task with the server at 761,856 tokens, before the long-context failure there. The tasks, the tool call and the recovery check did not run at the standard sizes, which had already failed the long-context fixture. The harness tells its agent that the context is 32,768 tokens, so these runs show coding ability, not coding at long context.

| Task | Result | Time | Turns / tool calls | Generated tokens |
| --- | --- | ---: | ---: | ---: |
| `bugfix` | passed: 6 of 6 tests, test file unchanged | 174 s | 6 / 13 | 1,980 |
| `md-toc` | passed: 4 of 4 hidden tests, and its own 9 | 953 s | 11 / 10 | 11,554 |
| `kvstore` | passed: every black-box check | 924 s | 11 / 10 | 11,079 |

- **Tool call and continuation:** passed. One `lookup` call with `{"key":"redrock-check"}`, then `739281`.
- **Recovery:** a request cancelled mid-answer was followed by a correct one. Every attempt started a new server.

## Speed and resources

- **Short prompt** at 98,304 tokens: 256 tokens at 21.6, 22.3 and 22.4 tokens/s, by both engine and HTTP timing.
- **Engine only** (`llama-bench`, three repetitions, random tokens): prompts of 512, 4,096 and 16,384 tokens at 216, 315 and 303 tokens/s. Decode ran at 14.2 tokens/s. `llama-bench` has no expert cache on the GPU, so its decode computes the experts on the CPU; do not compare that figure with the server's.
- **Startup** at 98,304: 17.2 s with the file evicted from the page cache first, with 61.4 GB read. The other starts, at all sizes, took 12.3 to 20.7 s. None of them is a clean warm comparison: the page cache was not controlled, and every start copies the experts into pinned memory.
- **System memory:** up to 67.5 GiB resident in the server, of which about 50 GiB are the pinned experts and the rest mostly mapped Engram rows. The total charged to an attempt, file cache included, reached the 72 GiB limit in some attempts; the kernel then drops cache, and no attempt was killed for it. Available system memory never fell below 47.8 GiB.
- **Temperature:** at most 87 °C at the GPU hotspot and 72 °C at its memory, logged from 10:53 to 16:10 UTC, so without the sizing and tuning runs before and one short reference run after.

Speeds come from single runs unless a count is given. Peaks are sampled every 50 ms and cover the whole card. The local model router and ComfyUI were stopped for the session and started again afterwards. Other programs used the CPU at times; each attempt records the system load.

## Reference outputs

[references/](hy4-hip-control/references) has the same layout as the Qwen4 controls: 24 sequences of 128 scored steps, with exact token IDs and, per backend and step, the top token, its lead and the 20 most likely tokens. The 20 chat answers are HIP's own greedy ones, with reasoning off. The token IDs belong to Hy4's tokenizer and differ from Qwen4's. [summary.json](hy4-hip-control/references/summary.json) has the comparison per sequence.

| HIP against CPU, 21 sequences, 2,688 steps | Result |
| --- | --- |
| Mean KL, top 20 plus rest (the T2 noise floor) | 0.0145 nats; from 0.0015 to 0.0745 per sequence |
| Same top token | 97.4% |
| Different top token where HIP's lead is at least 0.5 nats | 18 of 2,476 positions, in 11 sequences; largest lead 1.53 nats |
| HIP repeated (three sequences, one of them twice) | bit for bit identical |

- **No CPU run for the three long texts** (16,384, 36,864 and 86,016 tokens). The owner [dropped them](https://github.com/brunoorsolon/redrock/issues/32#issuecomment-7957201790) on 2026-12-22, because Redrock's proposed input has other weights and cannot use this yardstick. So HIP's agreement with the CPU is unproven at long prompts for this file. Their HIP outputs are there.
- **Placement:** the HIP runs kept the experts in system memory with a 12 GiB cache on the GPU, like the server. The CPU runs used no GPU.
- **Memory of the CPU runs:** up to 89.6 GiB resident, mapped file pages included, and 31.8 GiB of private memory.

The full logits are on this host in `~/.local/share/redrock/evidence-32`, next to the logs and the coding runs, with their SHA-256 values in `attempts.json`.

## Attempts that did not pass

- **Four standard sizes** gave at least one wrong answer, and so did the two replays, as described above.
- **`long-761856-retrieval-10`** crossed the 60-minute limit. `long-761856-retrieval-50` was stopped by the operator while loading, since it would have done the same; its record is written by hand.
- **`long-851968-retrieval-10` and `fit-811008-ub1024`** crossed the 28 GiB limit while loading. The allocation-free sizing underestimates the real peak by up to 40% of the workspace.
- **`long-802816-retrieval-10`** was stopped by the operator, as described under [Context](#context).
- **`reference-text-16k-cpu`** was stopped by the operator seconds after it started, when the queue was ended before the dropped CPU runs; its record is written by hand.


## Repeat

Restore the [#26 build](llama-reference.md#reconstruct), then for example:

```sh
python3 docs/qualification/hy4-hip-control/control.py long --ctx 98304 --ubatch 2048 --moe-cache-mib 16384 --label long-98304 \
  --gpu GPU-26508202313fa2ac --bin /tmp/redrock-llama-reference/reference/build/bin \
  --model /path/to/Hy4-flash-220B-A12B-v1.0-Q2_K_XL.gguf --out /path/to/new-evidence
```

The exit status is nonzero when an attempt fails or gives a wrong answer; its JSON record and log stay either way. `control.py references` takes the same commands as the Qwen4 control's [references.py](qwen4-hip-control/references.py) and needs the logits helper [built as described there](qwen4-hip-control.md#repeat), plus `-DSTRATA_DUMP_MOE_CACHE`. Here its SHA-256 is `6af2e27249589e67da56eda2e942cc76180e12a8a84849d14988ed2e1a564c23`.
