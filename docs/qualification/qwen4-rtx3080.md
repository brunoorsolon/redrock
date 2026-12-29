# Qwen4 on the RTX 3080 through Redrock (issue #64)

Status: **qualified at 131,072 tokens, for the exact setup below.** Redrock's Qwen4 engine runs the pinned model entirely on the 20 GB GeForce RTX 3080 in z20, apart from the n-gram table, which is mapped from disk. Every HTTP check passed, both numerical gates passed in two complete runs, and all three retrieval questions were right with a prompt filling 98.4% of the context. This covers one request at a time, temperature 0 and drafting off. It says nothing about coding quality, other settings or other cards. The [#87 numerical rerun](#numerical-rerun-87) on 2026-12-27 confirmed both numerical gates after #81 found that reads of the model file had been unreliable. The HTTP, speed and context results are still from the original run.

Measured on 2026-12-22, unattended. The owner approved the limits and unattended runs as evidence that day, in the working session. The [rules](#rules-set-before-the-runs) were committed in `96bafb0` and [posted on #64](https://github.com/brunoorsolon/redrock/issues/64#issuecomment-7958969044) before the first model run. All 61 attempts, including the 7 marked failed, are in [attempts.json](qwen4-rtx3080/attempts.json); they used 33 minutes of the 4 hours allowed.

## Setup

| Item | Value |
| --- | --- |
| GPU | GeForce RTX 3080, 20,480 MiB, compute capability 8.6, 250 W limit, `GPU-81c383ac-6537-0a43-cf95-47a50b07d46c`; no display or other process on it |
| Driver, CUDA | 620.85.02, CUDA 13.5 |
| Host | Ryzen 7 7800X3D, 61.9 GiB RAM, 22.7 GiB swap (not allowed for the runs), 512 GB SATA SSD, Omarchy, kernel `7.3.10-4-omarchy` |
| Redrock | `4152f98566f7e1689e74985fc371851a558466ad`. #43 and #65 should use this commit |
| Engine | CUDA `86` candidate from #62, built at `080c5776cc07f76c303fd57ac9978b39483270e8` with GCC 16.2.1 and nvcc 13.5.37; SHA-256 `93c482d25525ee5a8136abcbbbb0c07f0327803fb1ed9bdc41fa9dc6f417b949`. Its source, tree `a23748f3fdb7739788e4018d68b7e5989252e600`, is the same at both commits |
| HTTP adapter | built offline at `4152f98` for the CPU with GCC 16.2.1, on the pinned llama.cpp with the #29 tokenizer patch; SHA-256 `0588c447d71cfc5775fe0f421c9daf968f9f5fa6e02fbee2eee737c77e46ae9a` |
| Model | GSQ-RCO IQ3_XXS, SHA-256 `6c9edd5ee7913f23bb57160408b0f9c7acf9d92354b84dcaba7bdbc0a0e5b033` |
| N-gram table | BF16, SHA-256 `7acac59cc1bc60d702b85cb99bee81f9912a011b91e6051f836af5d45f70ad49`; both files as in [#67](qwen4-cuda-control.md#setup), hashed again before the runs |
| Engine settings | `--max-context 131072 --no-draft --lookup 0 --window 1 --vram-reserve-mib 2048`, FP16 KV; all 10,240 experts on the card (11.4 GiB) |
| Adapter settings | `--jinja --parallel 1`, loopback only |

## HTTP checks

All at 131,072 tokens through the real adapter, in `functional-131072` and `functional-131072-restart`:

| Check | Result |
| --- | --- |
| Streamed text | passed: one sentence in 35 pieces |
| Separated reasoning | passed: none with `none`; with `low` and `high`, in `reasoning_content` only. All three answers right |
| Tool call and continuation | passed: one `lookup` call with `{"key":"redrock-check"}`, then `739281` |
| Output limit | passed: 8 tokens asked for, 8 written, `length` |
| Context limit | passed: a 130,889-token prompt was answered until 131,064 tokens were used, then `length`. A 131,529-token prompt was refused with HTTP 400, `exceed_context_size_error` |
| Cancellation | passed: the engine stopped 0.05 s after a disconnect while writing and 0.2 s after one while reading a long prompt. The next request was right both times |
| Stop and restart | passed: exit code 0 in 1.6 s, no process left, GPU memory back to its starting value. The restarted server answered correctly |

## Context

Redrock against llama.cpp, with exactly the same prompt token IDs. llama.cpp's figures are from [#67](qwen4-cuda-control.md#context).

| Context | Longest prompt | Retrieval | Retrieve and add | Prompt tokens/s | First token | First token, prompt reused | Decode tokens/s | Peak GPU GiB |
| ---: | ---: | :---: | :---: | ---: | ---: | ---: | ---: | ---: |
| 262,144 | 260,044 read (99.2%) | first one wrong, then stopped at the memory limit | not reached | 1,816 | 143.3 s | not reached | not reached | 19.22 |
| 204,800 | 202,747 (99.0%) | 2 of 3 | wrong | 2,550 | 80 s | 0.98 s | 106.5 | 18.77 |
| 196,608 | 194,522 (98.9%) | 2 of 3 | wrong | 2,584 | 75 s | 0.95 s | 107.2 | 18.76 |
| **131,072** | 129,017 (98.4%) | **3 of 3** | wrong | 2,840 | 45.4 s | 0.83 s | 113.8 | 17.26 |
| 98,304 | 96,229 (97.9%) | 3 of 3 | wrong | 2,914 | 33.0 s | 0.78 s | 117.1 | 16.59 |
| 32,768 | 30,695 (93.7%) | 3 of 3 | wrong | 3,105 | 9.9 s | 0.70 s | 126.3 | 15.27 |
| *llama.cpp, 131,072* | 129,017 (98.4%) | 3 of 3 | wrong | 2,818 | 45.8 s | 0.30 s | 99.1 | 17.16 |

- **Longest working context: 131,072 tokens**, the same as llama.cpp. It was run twice, with the same answers. Sizes between it and 196,608 were not tested, and 65,536 and 49,152 were not needed.
- **Above that,** one plain retrieval question fails at 196,608 and at 204,800, each time the one that fails in llama.cpp. At 204,800 the wrong answer is identical too. At 262,144 the first question failed; llama.cpp could not load that size.
- **The add question** fails at every size where it was reached, here and in llama.cpp, so under the rules it does not decide. It is the only reason the runs at 131,072 and below are marked `failed` in `attempts.json`; their `retrieval_correct` is true.
- **262,144** ran with a 1,536 MiB reserve and crossed the 19 GiB limit after 151 s.

## Numerical rerun (#87)

**The earlier numerical verdict holds.** On 2026-12-27, both memory checks found 0 differing blocks in 40 passes over the first 14 GiB. All 24 CUDA and 23 CPU reference files matched the original full logits bit for bit. Both fresh engine passes on the same 24 forced answers reported identical top-20 outputs at all 3,072 steps. No CUDA greedy choice changed. The new references give exactly the old limits, and both passes clear both gates under either set of limits.

| 23 paired sequences, 2,944 steps | Old and new limit | 2026-12-27, both passes | 2026-12-22, first / second |
| --- | ---: | ---: | ---: |
| Mean KL, top 20 plus rest | 0.036735 | **0.021870** | 0.021923 / 0.022711 |
| Different top token with CUDA lead at least 0.5 nats, of 2,659 | 46 | **31** | 31 / 29 |
| Largest such lead, nats | 3.05115 | **2.0062** | 2.0062 / 2.0062 |
| Same top token | reported | 96.67% | 96.71% / 96.37% |

The unpaired `text-84k` sequence had mean KL 0.0531 and 95.3% top-token agreement. The strict, unrelaxed T1 gate still fails; it is not the #64 acceptance gate. See the [rerun evidence](qwen4-rtx3080/numerical-repeat/) for both scores, all attempts, input hashes, and the reference comparison.

## Numerical comparison

The original, superseded 2026-12-22 measurement used the same 24 sequences of 128 steps as #67, with its prompt and answer token IDs, through the engine alone at 131,072 tokens of context:

| 23 paired sequences, 2,944 steps | Limit | First run | Second run | llama.cpp CPU against CUDA |
| --- | ---: | ---: | ---: | ---: |
| Mean KL, top 20 plus rest | 0.0367 | **0.0219** | **0.0227** | 0.0245 |
| Different top token where the control's lead is at least 0.5 nats, of 2,659 | 46 | **31** | **29** | 31 |
| Largest such lead, nats | 3.051 | **2.006** | **2.006** | 2.034 |
| Same top token | reported | 96.7% | 96.4% | 95.9% |

- **Both gates pass.** By these measures Redrock is as close to llama.cpp's CUDA run as llama.cpp's own CPU run is. The frozen T1 gate, which allows no difference at all, fails, as it does for llama.cpp's own two backends.
- **Largest single steps** in the first run: 2.95 nats in `chat-ja`, where llama.cpp's CPU run is 2.17 away as well, and 2.17 nats in `chat-fr`, where it is only 0.09 away. All others are below 0.9. The second run's largest are the same two steps, at 3.10 and 2.07, and then 1.32.
- **The 85,888-token sequence** (`text-84k`, not gated): mean KL 0.0532 and 95.3% the same top token, in line with the 36,736-token one (0.0553; llama.cpp's own floor there is 0.0586).
- **The two runs do not match each other.** Only 4 of the 24 sequences gave identical figures twice. The mean difference between the two runs is 0.0048 nats, about a fifth of the floor, with a largest step of 0.52, and 35 of 3,072 top tokens changed. #81 found that reads of the model file on this host were not reliable that day, which is the leading explanation. See [Does the output repeat?](#does-the-output-repeat-81) and the [superseding rerun](#numerical-rerun-87).

Scores per sequence: [first run](qwen4-rtx3080/score.json), [second run](qwen4-rtx3080/score-repeat.json).

## Does the output repeat? (#81)

**In these tests, it does now.** On 2026-12-23, three short prompts with fixed answer tokens gave the same output in all 12 engine runs each, and one of them did in all 20 llama.cpp runs. The day before, the same tests varied. Between the two, the owner set the system memory to 5600, the machine was restarted and the kernel was updated. The [rules](#rules-for-the-repeat-after-the-memory-change-81) were committed in `7920d0a` before the new runs.

**Leading explanation, not proven:** reads on this host did not always return the same bytes, so processes could load slightly different weights. No run recorded which weights a process had really loaded. The result is the first case of the rules, which call it strong support for the old memory setting as the cause. The owner reports that the kernel update and a restart alone did not fix it, which leaves the memory frequency as the most likely cause.

| Repeats, one new process each | 2026-12-22 | 2026-12-23 |
| --- | ---: | ---: |
| Engine, `chat-code` | 9 different outputs in 12 runs | **1 in 12** |
| Engine, `chat-data` | 11 in 12 | **1 in 12** |
| Engine, `chat-trivia` | 6 in 10 | **1 in 12** |
| Unmodified llama.cpp, `chat-trivia` | 16 in 20 | **1 in 20** |
| Model file read 40 times by the CPU alone, first 14 GiB | 94 block reads differed from the first pass | **0** |

What was observed:

- **Why these prompts:** in #64, `chat-trivia` differed from the first step, `chat-code` from step 49, and `chat-data` was identical in both runs. `chat-data` varied here as well, so its match in #64 did not show that it repeats.
- **The new output is the old most common one,** digit for digit, for all three prompts, and bit for bit in llama.cpp.
- **The variation arose in both parts, reading the prompt and generating.** With default settings, some runs parted at the first output step and others only later, up to step 56. Eight more runs of `chat-trivia` recorded a checksum after every layer (`dump` in `repeat.json`). Four agreed to the end. Three of the others parted while the 45-token prompt was read, at positions 4, 4 and 26, and one during generation, at position 47, each in a different layer.
- **Inside one engine process nothing varied:** the same prompt gave identical layer checksums 12 times out of 12.
- **The CPU alone read changing bytes** on 2026-12-22, without the engine or the card. The 94 are not 94 separate faults: two blocks differed in every pass that was listed, probably because their first read was the wrong one. Copying the same 14 GiB to the card 15 times ([`load.cu`](qwen4-rtx3080/memory-check/load.cu)) gave 42 differing blocks, also that day; this was not run again.
- **Btrfs reported read-checksum mismatches.** In the saved kernel log excerpt, the model file has them at five places on 2026-12-22, two of them during #64. Its SHA-256 was right on 2026-12-23. Across all files, mismatches appear under kernels `7.3.10-1`, `7.3.10-4` and earlier boots of `7.3.10-5`; some places failed repeatedly, others once. The excerpt has no new ones between the start at 10:00 on 2026-12-23 and 11:55, when it was saved. The log does not say whether memory, the disk, the kernel or something else was at fault.

What the controls rule out, and what they do not:

- **Redrock's engine is not needed for the variation:** unmodified llama.cpp varied too.
- **Three settings did not remove it:** `CUDA_LAUNCH_BLOCKING=1`, `--no-graphs` and `--prompt-batch 1`, each in 8 runs of two prompts. That does not exclude every contribution from the engine or the card. `STRATA_GDN_MMA=0` was not tested; the rules asked for it only if the engine still varied.
- **The card's own checks found no errors** in 16,170 GiB of memory reads and 540 passes of arithmetic, at up to 1,830 MHz. The engine ran at up to 1,980 MHz.
- **The kernel update and a restart are unlikely causes.** The owner checked after those two, before changing the memory frequency, and reports that they did not fix it. The output of that check is not part of this record. The kernel log agrees as far as it goes: it has mismatches from earlier boots of `7.3.10-5`.
- **The memory frequency is most likely, but was not switched on its own.** The repeats above were run only before all three changes and after them. Going back to a state that returns wrong bytes would put the owner's files at risk, so it was not tried. The owner decided on 2026-12-23 to keep the memory at 5600 unless evidence shows that it is not the cause.
- **Not known:** how often reads failed at other times. llama.cpp repeated exactly in #67, on 2026-12-21, but once each and on other sequences than the one used here.
- **Not tested:** other prompts, long prompts, freely chosen answers, the HTTP adapter, prompt reuse and drafting. This is not a general promise that temperature 0 repeats.

**Recommendation: accept the engine as it is, and document this.** The default settings repeated in these tests, so there is no fix or special setting to recommend. Median speeds hardly changed: for the three prompts, 210 to 232 prompt tokens/s before and 208 to 229 after, and 125 against 124 to 125 decode tokens/s. If the output varies on some machine, first check that the model file reads back the same every time: compare its SHA-256, and run [`ram.c`](qwen4-rtx3080/memory-check/ram.c) as below. It takes less than a minute here and needs no GPU. Exit code 0 means that no read differed in this check, not that the memory is sound.

```sh
gcc -O3 -march=native -o ram docs/qualification/qwen4-rtx3080/memory-check/ram.c -lpthread
./ram /path/to/Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS-00001-of-00002.gguf 14 40 8
```

**What it means for #64 and #67.** The first #64 run of the three prompts equals the new output, and so does #67's CUDA reference for `chat-trivia`, the only one of its references checked. For the other figures it is not known whether they were affected. #87 repeats the numerical comparison.

The attempts are in [repeat.json](qwen4-rtx3080/repeat.json) (before: 113, 638 s of GPU time, 2 failed: one through a fault in the runner, one cut off by a command timeout; the single `clocks` run only recorded the card's clock rate) and [repeat-ram5600.json](qwen4-rtx3080/repeat-ram5600.json) (after: 56, 271 s, none failed), both made with [repeat.py](qwen4-rtx3080/repeat.py). The seconds leave out the single-process and card checks. The memory, card and single-process checks are in [memory-check/](qwen4-rtx3080/memory-check/). The recorded `ram.c` runs used its version in `fb17c18`, which did not yet refuse incomplete checks; both were complete. The raw logs are on z20 in `~/.local/share/redrock/evidence-81`, `evidence-81-serve` (single process, SHA-256 `44f2bce016348984195558abbcc02cca48de692f5fddc5100337965863c8223f`) and `evidence-81-ram5600` (`ram.txt`, SHA-256 `62c812ce309e9223457f4c46595a0a5e9f1815efa809fa094c269f6b7ec084e9`; `btrfs.txt`, the checksum errors from the kernel log, SHA-256 `28d099bdd46661ddb77971e502445ce411d324b3034a9ec49ed529e04c7ed033`). The printed output of the card checks and of the CPU check before the change was not kept as files; their results are only recorded here.

## Speed and memory

| At 131,072 tokens of context | Redrock | llama.cpp in #67, at 8,192 |
| --- | ---: | ---: |
| Short answer, 256 tokens | 141 to 142 tokens/s | 117.3 tokens/s |
| First token, 40-token prompt | 0.07 s; 0.12 s the first time, after a one-token warm-up request | 0.11 s; 0.28 s for the server's very first request |
| Startup, files in memory | 1.4 s; 3.1 to 9.1 s when they were probably only partly there | 1.8 s |
| Startup, files evicted from memory | 28.1 s | 30.3 s |
| Peak GPU memory | 17.26 GiB | 17.16 GiB at 131,072 |
| Peak private process memory, adapter and engine | 1.35 GiB | at most 1.4 GiB, any size |

- **The first answer after a cold start is slow.** Once the server is ready, only the n-gram table is still to be read from the SSD. At 131,072 tokens a one-token warm-up request came first and took 4.5 s to read its 28-token prompt. The first 256-token answer after it took 2.6 s to its first token and ran at 8.8 tokens/s; the next ones ran at 142. The first attempt, a cold start at 8,192 tokens with the smaller reserve, had no warm-up request: the server's very first request took 6.2 s to its first token and ran at 7.7 tokens/s.
- **The first request at 131,072 tokens was not timed over HTTP,** because the warm-up request precedes every timed one. The engine's log gives its prompt time: 4.5 s cold, 0.19 to 0.20 s with the files in memory.
- **System memory:** the resident size reached 40 GiB at 131,072 tokens and 42.8 GiB at most, nearly all of it mapped model files that the system can drop. The largest total charged to an attempt, including file cache, was 34.0 GiB, in the cold start at 8,192 tokens, and 32.9 GiB in the one at 131,072. Available memory never fell below 48.4 GiB.
- Decode speeds are the engine's own; the HTTP figures for the 256-token answers agree within 1%. Another project used the CPU at times, and each attempt records the system load.

## Edited-prompt cache diagnostic (#108)

For the same 33,871 rendered IDs and greedy settings, pinned original 008 returned seven exact IDs on a cold edit, but rewound to 33,844 after `long → extension → edit` and returned a different 32-token stream. With instrumented 009, forcing the same prefill split at 33,844 on a cold request (zero reuse) reproduced the deep lane's first logits and all 32 IDs. Cold and periodic rewind at 32,768 matched. The earlier prompt-end checkpoint introduced an off-grid prefill split: the tail changed from `1024+78` to `1024+52|26` before the final evaluation. This does not require corrupted restore state and does not isolate a particular kernel. [Instrumented evidence](https://github.com/brunoorsolon/redrock/issues/108#issuecomment-8132724470).

[Corrective-only 010](https://github.com/brunoorsolon/redrock/issues/108#issuecomment-8133228439) tested CUDA 86 source `dc9b10057b5a3eed961bb196254f88839bf4f35b`, binary SHA-256 `3fd6eaea4da105e39c9cd91e5961b3fa475e808d8bfe08eaeaa29992af3da2bc`. Both warm chains reused `0 / 33850 / 32768`. Both warm and both cold edits returned `[265,24574,220,15,15,16,248046]` (`revised 001`, `stop`), and both enclosing #87 checks passed. The corrected edit reread **1,076 more input tokens** than stock (1,103 vs. 27). Native prompt times were **496–499 ms** corrected warm, **90–93 ms** original warm **with the wrong output**, and **10.29–10.51 s** corrected cold. These are measurements of this diagnostic, not general latency estimates.

`python3 tests/qwen4_grid_rewind.py` emits the three digest-checked synthetic request bodies, one JSON object per line, without a model, tokenizer, or server. With `--test <qwen4_conversations_test>`, it checks exact checkpoint selection and loaded state on CPU. The corrected policy does not promise global numerical equivalence across prefill shapes or infer provenance for a mark read from an older persisted snapshot. 010 is evidence for its exact binary and workload, not qualification of this port, another backend, model capability, or endurance.

## Limitations

- **Prompt reuse cannot be turned off in the builds recorded here.** The adapter ignores `cache_prompt: false`, and the engine reuses whatever matches the previous prompt. The runs marked "without prompt cache" therefore send an unrelated request first and check that fewer than 16 tokens were reused. This limitation no longer applies from commit `253bb8a29bd421fdd43844303c078e2df58bed04` (#82), where the adapter forwards `cache_prompt: false` and the Qwen4 engine reads the whole prompt without reusing earlier tokens; the qualified binaries above predate that fix, and a new build containing it is not covered by this qualification until the #64 checks are run on it.
- **Reuse is slower than llama.cpp's,** 0.83 s against 0.30 s to the first token, because the engine reads about 2,000 of the 129,000 tokens again and llama.cpp about 500.
- **The memory reserve matters.** The engine fills the card up to its reserve, so a smaller `--vram-reserve-mib` than 2,048 is not covered.
- **Not tested:** drafting, sampling above temperature 0, more than one request at a time, contexts between the sizes above, the protocol's coding tasks, and `reasoning_effort: medium`, which this model's template refuses.

## Repeat

Build the engine as in the [build guide](../BUILD.md#build-a-new-candidate). CUDA builds are not byte-for-byte reproducible, so a new build needs these checks again. [build-adapter.sh](qwen4-rtx3080/build-adapter.sh) builds the adapter offline: copy it into a new folder that holds, as `source/llama.cpp`, the llama.cpp copy with the [#29 patch](../../UPSTREAM.md#qwen4-tokenizer-backport-issue-29) that `tools/redrock.py qwen4-source` makes, and pass it the checkout. Then, for example:

```sh
python3 docs/qualification/qwen4-rtx3080/run.py functional --ctx 131072 --label functional-131072 \
  --gpu GPU-81c383ac-6537-0a43-cf95-47a50b07d46c --engine /path/to/strata-poly-qwen4 --adapter /path/to/unbiased-strata \
  --model /path/to/Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS-00001-of-00002.gguf --out /path/to/new-evidence
```

The other modes are described at the top of [run.py](qwen4-rtx3080/run.py). Since `4bf2435`, the last commit before the remaining runs, it gained only `collect` and more detail in `score`: the largest steps and the comparison between repeats. After review it also refuses an attempt that might not fit in the four hours; before, it only checked that they were not already used up. How anything is measured or judged did not change. The full logs are on z20 in `~/.local/share/redrock/evidence-64`, with their SHA-256 values in `attempts.json`.

## Rules set before the runs

**Setup under test:** the CUDA `86` engine from #62 (`qwen4-cuda86-080c577`, SHA-256 `93c482d25525ee5a8136abcbbbb0c07f0327803fb1ed9bdc41fa9dc6f417b949`), the HTTP adapter built from `4152f98566f7e1689e74985fc371851a558466ad` on the #29 tokenizer source, and #67's model files. Drafting off (`--no-draft --lookup 0 --window 1`) as in the control, FP16 KV, one request at a time, temperature 0, `--vram-reserve-mib 1536` so that the engine, which otherwise fills the card, stays under the GPU limit.

**Changed after the first attempt:** its second and third answers reused 39 of their 40 prompt tokens although reuse was switched off in the request. From then on, the speed runs and the long-context questions without reuse send an unrelated request first (`fresh()` in `run.py`, commit `0943bd3`). The first attempt's speeds are therefore not used above, except for its cold first answer.

**Changed after the first long run:** the reserve is 2048 MiB. With 1536 the engine reached 19.22 GiB at 262,144 tokens, above the limit. That size had already failed on a wrong retrieval answer, so it was not repeated. The very first attempt, `speed-8192-cold`, also had 1536. Neither change altered a rule below.

**Limits, approved by the owner on 2026-12-22:** 19 GiB of GPU memory, 44 GiB of process memory without swap, at least 8 GiB of system memory available, 30 minutes per attempt, 4 hours in total, unattended. Every attempt is recorded, including failures.

**Numerical tolerance.** The engine answers #67's prompt token IDs with #67's answer IDs forced. For each of the 128 steps of a sequence, its 20 most likely tokens are compared with the control's CUDA run. The gates cover the 23 sequences (2,944 steps) that #67 also ran on the CPU:

- **Distribution (the frozen T2 gate):** mean KL over the top 20 plus rest at most 1.5 times #67's CUDA-against-CPU floor of 0.02449 nats, so at most **0.03673**.
- **Top token (replaces the frozen T1 gate):** the frozen gate allows no different top token where the control's lead is at least 0.5 nats, and llama.cpp's own two backends fail it at 31 of 2,659 positions, with leads up to 2.034 nats. The same factor of 1.5 gives at most **46** different positions, none with a lead above **3.051** nats. The frozen result is reported too.
- The 85,888-token sequence has no CPU floor. It is reported, not gated.

**Longest working context.** Sizes are tried from the largest down: 262,144, 204,800, 196,608, 131,072, 98,304, 65,536, 49,152, 32,768. A size works if it loads within the limits and all three retrieval questions of the frozen fixture are right, without and with prompt reuse, with the longest prompt filling at least 90% of it. The fixture's fourth question, which also adds three numbers, is reported but does not decide: #67 showed that this model gets it wrong at every size in llama.cpp too. There is no 96K minimum on this card.

**Qualified** means, for this exact setup: the HTTP checks (streamed text, separated reasoning, a tool call and its continuation, output and context limits, cancellation and a clean next request, stop and restart) all pass at the longest working context, and both numerical gates pass. Anything else is not qualified. The protocol's coding tasks are outside this ticket, so the result does not claim coding quality.

## Rules for the repeat after the memory change (#81)

Written on 2026-12-23, before any of these runs; the result is [above](#does-the-output-repeat-81). The [first runs](qwen4-rtx3080/repeat.json) of #81 suggested that bad memory reads make Qwen4's output vary, without confirming it. Since then the owner set the system memory to 5600 and tested it. The question is whether the output now repeats.

**Same as before:** the engine, `llama-dump`, model and n-gram table at the paths recorded in `repeat.json`, the default settings and the limits. The SHA-256 values of the engine, model and table were checked again and match the [setup](#setup). **Not the same:** the memory setting, a restart, and the kernel, which went from `7.3.10-4-omarchy` to `7.3.10-5-omarchy`. These runs cannot tell those three apart.

**Runs,** into the new folder `evidence-81-ram5600`:

| Runs | Number | Before the change |
| --- | ---: | --- |
| Engine, `chat-code` | 12 | 9 different outputs in 12 |
| Engine, `chat-data` | 12 | 11 in 12 |
| Engine, `chat-trivia` | 12 | 6 in 10 |
| Unmodified llama.cpp, `chat-trivia` | 20 | 16 in 20 |
| `memory-check/ram.c`, first 14 GiB of the model file, 8 threads | 40 passes | 94 block reads differed from the first pass |

**What counts as the same output:** for the engine, every printed digit of the 20 most likely tokens at all 128 steps; for llama.cpp, every bit of all logits at all 128 steps. One differing run is enough to call a prompt varying. The result is read only once all 36 engine and 20 llama.cpp runs have passed. A failed run is kept and reported, and replaced by one more run of the same prompt.

**How the result is read:**

1. **Every prompt gives 1 output, llama.cpp too, and `ram.c` finds 0 differences:** this strongly supports the old memory setting as the cause. It is evidence from before and after the change, with the number of repeats given, not proof that the output can never vary.
2. **llama.cpp repeats but the engine varies on any prompt:** the engine is a suspect again. `STRATA_GDN_MMA=0`, `--no-graphs` and `--prompt-batch 1` are then tested one at a time, within the remaining GPU time.
3. **Anything else,** so llama.cpp still varies or `ram.c` still finds differences: the machine is not sound yet. Stop and report to the owner.

Whether the new outputs equal the most common ones from before is reported too, but does not decide.
