# Report card: Hy4-Flash 220B-A12B Q2_K_XL with llama.cpp on the R9700

**Grade A: 96.7 of 100 points.**

- **Largest context with every long-context answer right:** 262,144 tokens, runs per question: 1
- **Meets the 96K coding minimum:** yes (every long-context question right in at least 2 of 3 runs at one size of 98,304 tokens or more)
- **Sample size:** 3 runs per test. That shows large differences, not small ones: a single unlucky run moves a coding task by 3.3 points.
- **What this grade belongs to:** exactly the file, engine and hardware below. Speed is published but earns no points.

## Scores

All at 98,304 tokens of context, with reasoning on.

| Area | Test | Passed | Points |
| --- | --- | ---: | ---: |
| Coding | Fix three bugs (`bugfix`) | 3 of 3 | 10.0 of 10 |
| Coding | Write a command-line tool (`md-toc`) | 3 of 3 | 10.0 of 10 |
| Coding | Write an HTTP store that survives a restart (`kvstore`) | 2 of 3 | 6.7 of 10 |
| Coding | Find a cause that only the data shows (`investigate`) | 3 of 3 | 10.0 of 10 |
| Coding | Avoid the obvious fix that breaks another caller (`trap`) | 3 of 3 | 10.0 of 10 |
| Coding | Fix bugs late in a long session, following an early rule (`long-session`) | 3 of 3 | 10.0 of 10 |
| **Coding** | | | **56.7 of 60** |
| Long context | Find a record near the start (`retrieval-10`) | 3 of 3 | 6.0 of 6 |
| Long context | Find a record in the middle (`retrieval-50`) | 3 of 3 | 6.0 of 6 |
| Long context | Find a record near the end (`retrieval-90`) | 3 of 3 | 6.0 of 6 |
| Long context | Find three records and add three numbers (`retrieval-use`) | 3 of 3 | 12.0 of 12 |
| **Long context** | | | **30.0 of 30** |
| Tools and recovery | Call a tool and use its result (`tool`) | 3 of 3 | 5.0 of 5 |
| Tools and recovery | Answer correctly after a cancelled request (`recovery`) | 3 of 3 | 5.0 of 5 |
| **Tools and recovery** | | | **10.0 of 10** |

Mean time and tokens of a coding run: 8 min, 6,926 tokens. They earn no points and can help to choose between equal scores. Time depends on the hardware.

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
| 262,144 | 1 of 1 | 1 of 1 | 1 of 1 | 1 of 1 | 307 | 825 s | 7.6 | 24.5 | 53.9 |
| 196,608 | 1 of 1 | 1 of 1 | 1 of 1 | 1 of 1 | 320 | 588 s | 9.2 | 24.6 | 55.1 |
| 131,072 | 1 of 1 | 1 of 1 | 1 of 1 | 1 of 1 | 329 | 372 s | 11.8 | 24.7 | 56.4 |
| 98,304 | 3 of 3 | 3 of 3 | 3 of 3 | 3 of 3 | 342 | 262 s | 13.8 | 25.9 | 53.9 |

## Startup and short prompts

- **Cold start** at 98,304 tokens: 16.9 s with the model evicted from the page cache first, 61.6 GB read.
- **Other starts:** 15.2 to 21.4 s in 23 attempts. The page cache was not controlled.
- **Short prompt** at 98,304 tokens of context, 256 tokens generated each time: 21.6, 22.4, 22.4 tokens/s.

## Coding runs

| Task | Context | Seed | Result | Time | Turns / tool calls | Generated tokens | Largest context used |
| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: |
| `bugfix` | 98,304 | 7 | passed | 121 s | 6 / 13 | 1,950 | 4,771 |
| `bugfix` | 98,304 | 8 | passed | 117 s | 6 / 13 | 1,771 | 4,589 |
| `bugfix` | 98,304 | 9 | passed | 81 s | 7 / 13 | 1,210 | 3,991 |
| `md-toc` | 98,304 | 7 | passed | 701 s | 9 / 8 | 12,497 | 14,469 |
| `md-toc` | 98,304 | 8 | passed | 697 s | 14 / 13 | 12,251 | 14,697 |
| `md-toc` | 98,304 | 9 | passed | 688 s | 12 / 11 | 11,895 | 15,382 |
| `kvstore` | 98,304 | 7 | passed | 807 s | 11 / 10 | 13,962 | 16,932 |
| `kvstore` | 98,304 | 8 | passed | 581 s | 14 / 13 | 9,956 | 12,976 |
| `kvstore` | 98,304 | 9 | failed | 481 s | 9 / 8 | 8,551 | 10,354 |
| `investigate` | 98,304 | 7 | passed | 439 s | 18 / 23 | 5,876 | 29,837 |
| `investigate` | 98,304 | 8 | passed | 660 s | 15 / 19 | 9,474 | 31,680 |
| `investigate` | 98,304 | 9 | passed | 373 s | 18 / 22 | 5,722 | 16,881 |
| `trap` | 98,304 | 7 | passed | 670 s | 12 / 20 | 11,611 | 15,229 |
| `trap` | 98,304 | 8 | passed | 387 s | 11 / 16 | 6,597 | 9,888 |
| `trap` | 98,304 | 9 | passed | 409 s | 12 / 21 | 7,034 | 10,430 |
| `long-session` | 98,304 | 7 | passed | 385 s | 10 / 17 | 1,742 | 78,107 |
| `long-session` | 98,304 | 8 | passed | 357 s | 15 / 14 | 1,283 | 77,708 |
| `long-session` | 98,304 | 9 | passed | 346 s | 6 / 12 | 1,289 | 77,440 |

## Everything that did not pass

- `kvstore` at 98,304, seed 9: judge: `{"pass": false, "why": "judge output unreadable"}`

## Engine correctness

This is the reference engine itself, so T1 and T2 do not apply to it. Its GPU and CPU outputs for this file are in the [Hy4 control record](../hy4-hip-control.md#reference-outputs). Redrock's proposed Hy4 input has other weights, so they cannot be used to check Redrock's engine with that input.

## What was tested

| Item | Value |
| --- | --- |
| Rules | [protocol version 2](../comparison-protocol.md), commit `9923da6a45b69a0b9237dcf2357e8406be617a52`, pushed before the first graded run |
| Model | `Hy4-flash-220B-A12B-v1.0-Q2_K_XL.gguf`, `Serveurperso/Hy4-flash-GGUF` at `464fd7168644641a12baba1bba812bb30ae959e4`; 127,163,830,848 bytes, SHA-256 `d01500e26d1684afb05fd6a88b7ce08fed48529a6fa784df03c21215b89a498f`. The Engram table is inside the file |
| Engine | unmodified llama.cpp `b13520`, commit `37ef73b56d010c3ea5de411e6bd9b02542ca9cb9`, HIP, the [#26 build](../llama-reference.md) |
| GPU | Radeon AI PRO R9700, 32 GB, `gfx1201`, ROCr UUID `GPU-26508202313fa2ac` |
| Host | Ryzen 7 9800X3D, 123 GiB RAM, NVMe SSD, Fedora 44, kernel `7.3.9-200.fc44.x86_64` |
| Placement | experts in pinned system memory (about 50 GiB) with a cache of 10 to 16 GiB on the GPU, Engram table read by row from disk, everything else on the GPU, FP16 KV, one slot, micro-batch 2,048, drafting off |
| Settings | temperature 0.6, top-k 20, top-p 0.95, reasoning `high`, seeds 7, 8 and 9; seed 7 only at the larger context sizes |
| Limits | 28 GiB of GPU memory, 72 GiB of process memory, 16 GiB of free system memory, 60 minutes per attempt, 90 minutes per coding task |
| Grading image | `b9923edc852c32779e1540e6347ef0da72d3d9460e64a5d4353fc1b78fbe9340` |
| Date | 2026-12-22 |

## Notes

- The failed `kvstore` run is a real bug in the server the model wrote. It refuses a value above 1 MiB without reading it first and closes the connection, so the client often gets a broken pipe instead of the 413 the task asks for. The judge printed that error where its result should be, which is why the entry reads "unreadable". Judged again ten times after the grading, the same server passed five times and failed five times ([output](hy4-llama-hip/kvstore-judged-again.txt)). The other two Hy4 servers and all three Qwen4 servers read the value first and passed three times out of three. The first result counts, so it stays a failure.
- The sizes above 98,304 tokens have one run per question, so they show that the model can do it, not how often.
- The memory charged to an attempt, file cache included, reached the 72 GiB limit in some attempts. The kernel then drops cache, and no attempt was stopped for it. The server itself held at most 62.7 GiB.
- Do not rank the two models by these cards. This card and the [Qwen4 card](qwen4-llama-hip.md) differ by one failed coding run in 18.
- The older [control record](../hy4-hip-control.md) of the same file calls it unqualified. It was graded under version 1, which asked the long-context questions with reasoning off.
