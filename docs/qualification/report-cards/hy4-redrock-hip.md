# Report card: Hy4-Flash SQ-64/Engram-Q8 with Redrock on the R9700

**Grade A: 90.0 of 100 points.**

- **Largest context with every long-context answer right:** 262,144 tokens, runs per question: 1
- **Meets the 96K coding minimum:** yes (every long-context question right in at least 2 of 3 runs at one size of 98,304 tokens or more)
- **Sample size:** 3 runs per test. That shows large differences, not small ones: a single unlucky run moves a coding task by 3.3 points.
- **What this grade belongs to:** exactly the file, engine and hardware below. Speed is published but earns no points.

## Scores

All at 98,304 tokens of context, with reasoning on.

| Area | Test | Passed | Points |
| --- | --- | ---: | ---: |
| Coding | Fix three bugs (`bugfix`) | 3 of 3 | 10.0 of 10 |
| Coding | Write a command-line tool (`md-toc`) | 2 of 3 | 6.7 of 10 |
| Coding | Write an HTTP store that survives a restart (`kvstore`) | 1 of 3 | 3.3 of 10 |
| Coding | Find a cause that only the data shows (`investigate`) | 3 of 3 | 10.0 of 10 |
| Coding | Avoid the obvious fix that breaks another caller (`trap`) | 3 of 3 | 10.0 of 10 |
| Coding | Fix bugs late in a long session, following an early rule (`long-session`) | 3 of 3 | 10.0 of 10 |
| **Coding** | | | **50.0 of 60** |
| Long context | Find a record near the start (`retrieval-10`) | 3 of 3 | 6.0 of 6 |
| Long context | Find a record in the middle (`retrieval-50`) | 3 of 3 | 6.0 of 6 |
| Long context | Find a record near the end (`retrieval-90`) | 3 of 3 | 6.0 of 6 |
| Long context | Find three records and add three numbers (`retrieval-use`) | 3 of 3 | 12.0 of 12 |
| **Long context** | | | **30.0 of 30** |
| Tools and recovery | Call a tool and use its result (`tool`) | 3 of 3 | 5.0 of 5 |
| Tools and recovery | Answer correctly after a cancelled request (`recovery`) | 3 of 3 | 5.0 of 5 |
| **Tools and recovery** | | | **10.0 of 10** |

Mean time and tokens of a coding run: 7 min, 5,966 tokens. They earn no points and can help to choose between equal scores. Time depends on the hardware.

## Hard tasks

Not run.

## Open-ended jobs

No best answer exists for these, so they have no score. One run each. A file that does not come back counts with its full size, and a wrong or late plan with the cost of a simple one.

| Job | Result | Time | Tokens |
| --- | --- | ---: | ---: |
| Write a compressor for log files (`hard-pack`) | not run | – | – |
| Write a planner for delivery tours (`hard-route`) | not run | – | – |

## Context sizes

Only the scored size earns points. Cells show answers right out of runs.

| Context | Start | Middle | End | Three and add | Prompt tokens/s | First token, new prompt | Decode tokens/s | Peak GPU GiB | Least free RAM GiB |
| ---: | :---: | :---: | :---: | :---: | ---: | ---: | ---: | ---: | ---: |
| 262,144 | 1 of 1 | 1 of 1 | 1 of 1 | 1 of 1 | 826 | 307 s | 19.5 | 22.7 | 32.7 |
| 196,608 | 1 of 1 | 1 of 1 | 1 of 1 | 1 of 1 | 862 | 218 s | 17.4 | 21.2 | 33.1 |
| 131,072 | 1 of 1 | 1 of 1 | 1 of 1 | 1 of 1 | 902 | 136 s | 21.9 | 19.7 | 33.9 |
| 98,304 | 3 of 3 | 3 of 3 | 3 of 3 | 3 of 3 | 913 | 98 s | 22.2 | 19.1 | 34.0 |

## Startup and short prompts

- **Short prompt** at 98,304 tokens of context, 256 tokens generated each time: 18.3, 19.5, 21.7 tokens/s.

## Coding runs

| Task | Context | Seed | Result | Time | Turns / tool calls | Generated tokens | Largest context used |
| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: |
| `bugfix` | 98,304 | 7 | passed | 97 s | 6 / 12 | 1,659 | 4,421 |
| `bugfix` | 98,304 | 8 | passed | 88 s | 6 / 12 | 1,516 | 4,281 |
| `bugfix` | 98,304 | 9 | passed | 137 s | 7 / 14 | 2,487 | 5,370 |
| `md-toc` | 98,304 | 7 | failed | 301 s | 3 / 2 | 5,742 | 7,507 |
| `md-toc` | 98,304 | 8 | passed | 767 s | 12 / 11 | 14,968 | 17,351 |
| `md-toc` | 98,304 | 9 | passed | 706 s | 14 / 13 | 15,025 | 17,013 |
| `kvstore` | 98,304 | 7 | failed | 302 s | 3 / 2 | 1,117 | 2,855 |
| `kvstore` | 98,304 | 8 | failed | 455 s | 7 / 6 | 9,207 | 10,966 |
| `kvstore` | 98,304 | 9 | passed | 440 s | 6 / 5 | 9,624 | 11,319 |
| `investigate` | 98,304 | 7 | passed | 600 s | 15 / 19 | 7,433 | 28,208 |
| `investigate` | 98,304 | 8 | passed | 585 s | 13 / 17 | 5,877 | 34,353 |
| `investigate` | 98,304 | 9 | passed | 436 s | 14 / 18 | 5,639 | 26,859 |
| `trap` | 98,304 | 7 | passed | 298 s | 11 / 10 | 5,635 | 8,689 |
| `trap` | 98,304 | 8 | passed | 296 s | 11 / 19 | 5,857 | 9,496 |
| `trap` | 98,304 | 9 | passed | 624 s | 16 / 22 | 11,475 | 14,999 |
| `long-session` | 98,304 | 7 | passed | 310 s | 12 / 11 | 1,003 | 77,783 |
| `long-session` | 98,304 | 8 | passed | 352 s | 8 / 13 | 1,786 | 78,130 |
| `long-session` | 98,304 | 9 | passed | 249 s | 9 / 12 | 1,338 | 77,598 |

## Everything that did not pass

- `md-toc` at 98,304, seed 7: judge: `{"pass": false, "hidden": "3 failed, 1 passed in 0.06s", "own_tests": ""}`
- `kvstore` at 98,304, seed 7: judge: `{"pass": false, "why": "no kvstore.py"}`
- `kvstore` at 98,304, seed 8: judge: `{"pass": false, "why": "judge output unreadable"}`
- `fit-high-262144` failed as a whole: monitoring failed: KeyError: 'swap'
- `scored-262144-retrieval-10-7` failed as a whole: device memory above the 25 GiB limit
- `fit-off-98304` failed as a whole: Refused: 22.70 GiB of device memory already in use
- `scored-196608-retrieval-use-7` failed as a whole: RuntimeError: effective chat template differs from freeze
- `scored-131072-retrieval-10-7` failed as a whole: RuntimeError: effective chat template differs from freeze
- `scored-131072-retrieval-50-7` failed as a whole: RuntimeError: effective chat template differs from freeze
- `scored-131072-retrieval-use-7` failed as a whole: RuntimeError: mapped library changed on disk: /usr/lib64/libc.so.6
- `scored-196608-retrieval-use-7-start-retry-1` failed as a whole: RuntimeError: mapped library changed on disk: /usr/lib64/libc.so.6
- `scored-131072-retrieval-10-7-start-retry-1` failed as a whole: RuntimeError: mapped library changed on disk: /usr/lib64/libc.so.6
- `scored-131072-retrieval-50-7-start-retry-1` failed as a whole: RuntimeError: mapped library changed on disk: /usr/lib64/libc.so.6
- `scored-131072-retrieval-use-7-start-retry-1` failed as a whole: RuntimeError: mapped library changed on disk: /usr/lib64/libc.so.6
- `coding-md-toc-7` failed as a whole: RuntimeError: the agent did not finish: exit 137, last reply error, errors ['terminated']
- `coding-kvstore-7` failed as a whole: RuntimeError: the agent did not finish: exit 137, last reply error, errors ['terminated']
- `scored-98304-retrieval-90-9` failed as a whole: R9700 is busy
- `long-greedy-262144` failed as a whole: RuntimeError: wrong answers: retrieval-use (cached): '15c9ca3eed-7efee5b46d-975b77c9ab:1808'
- `long-greedy-196608` failed as a whole: RuntimeError: wrong answers: retrieval-50 (cached): 'f0b2900521'; retrieval-use (cached): 'f820431b37-3603fcd3c3-d7f9a81f8e:1677'
- `long-greedy-131072` failed as a whole: RuntimeError: wrong answers: retrieval-10 (uncached): '80bea32838'; retrieval-10 (cached): '80bea32838'; retrieval-50 (cached): '4e81cae381'; retrieval-use (cached): 'c8f3d79b43-e9256ebf4e-31a949c459-1970'
- `long-greedy-98304` failed as a whole: RuntimeError: wrong answers: retrieval-10 (uncached): '6d3acf390a'; retrieval-10 (cached): '666b16e434'; retrieval-use (cached): 'f3e3a6d6e0-c65c2ccd99-0008fd4c40:1615'

## Engine correctness

No formal T1 or T2 grade. The [#40 exact-weight diagnostics](../hy4-native-candidate.md#exact-weight-hip-diagnostic-results) compare this native build with independent CPU FP32 on 416 teacher-forced positions: 414 top tokens agree and none of the 380 positions at margin ≥0.5 nats disagree. The #32 GGUF quantizes different weights and has different tokenizer/template metadata, so its measured CPU/HIP floor proves nothing about this candidate. This coding report card is not a numerical grade.

## What was tested

| Item | Value |
| --- | --- |
| Rules | [Protocol 2.1](../comparison-protocol.md), commit `8868d81ca8179014614a1f839ebf776b32ed15c9`; [pre-run freeze](../hy4-http/frozen-plan.md) |
| Model | Released `Hy4-Flash-SQ-64.strata` and `Hy4-Flash-Engram-Q8.strata`, exact sizes, hashes, tokenizer and template in [identity.json](../hy4-http/identity.json); Tencent Hy License v1.0 |
| Engine and HTTP adapter | Recipe-v8 `strata-hy4` (`fb0d2fe4…19d1`) from `e923e7066983da58885acb48dae25a36236f7195`; `unbiased-strata` (`32d254d1…4048e`) from integration `ded232d9141bbfbdea9f32bc2ea623da20a9c60a` with pinned llama.cpp `db1f382bb25f9cc481893105dbead09c86a52f01` (vocabulary, template and HTTP only) |
| Host and GPU | Fedora 44, running kernel `7.3.9-200.fc44.x86_64`, Ryzen 7 9800X3D, Radeon AI PRO R9700 `gfx1201` on PCI `0000:03:00.0`, ROCr UUID `GPU-26508202313fa2ac`, NVMe |
| Placement | 52 GB decimal host CPU expert tier, 9 GiB GPU expert arena, 4,096-token chunks, device FP16 KV/IndexPool, on-demand direct Engram I/O, one text request at a time; drafting off |
| Settings | Reasoning `high`, temperature 0.6, top-k 20, top-p 0.95, min-p 0, no repeat penalty. Seeds 7/8/9 at 98,304; seed 7 at larger rungs. Retrievals start fresh |
| Limits | 25 GiB candidate/28 GiB whole card, whole-card monitoring trip at 25 GiB for the failed startup and first three successful 262,144-token probes, then 24 GiB, 60 GiB host model tier, 72 GiB group including file cache, no group swap, at least 16 GiB MemAvailable, ≤60 min ordinary/≤90 min standard coding; separate hard jobs bound by the protocol and mission deadline |
| Grading image | `b9923edc852c32779e1540e6347ef0da72d3d9460e64a5d4353fc1b78fbe9340` (matches #32; verified at every invocation) |
| Date | 2026-12-27 |

## Notes

- The [llama.cpp card](hy4-llama-hip.md) is a whole-configuration control, not an engine-only comparison. Inputs, placement and template differ, despite equivalent long-context messages and equal token counts in the high-reasoning probes.
- The 12 GiB startup exceeded the conservative candidate bound before any scored request started; the candidate-only peak is unknown. That failure stays in the ledger. The 9 GiB configuration is the one evaluated here.
- The [qualification record](../hy4-http.md) separately covers interface, startup, limits and numerical evidence. Unrun tasks and scores are never inferred from diagnostics.
