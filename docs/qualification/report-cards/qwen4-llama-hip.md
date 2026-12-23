# Report card: Qwen4 35B-A3B IQ3_XXS with llama.cpp on the R9700

**Grade A: 100.0 of 100 points.**

- **Largest context with every long-context answer right:** 196,608 tokens, runs per question: 3
- **Meets the 96K coding minimum:** yes (every long-context question right in at least 2 of 3 runs at one size of 98,304 tokens or more)
- **Sample size:** 3 runs per test. That shows large differences, not small ones: a single unlucky run moves a coding task by 3.3 points.
- **What this grade belongs to:** exactly the file, engine and hardware below. Speed is published but earns no points.

## Scores

All at 98,304 tokens of context, with reasoning on.

| Area | Test | Passed | Points |
| --- | --- | ---: | ---: |
| Coding | Fix three bugs (`bugfix`) | 3 of 3 | 10.0 of 10 |
| Coding | Write a command-line tool (`md-toc`) | 3 of 3 | 10.0 of 10 |
| Coding | Write an HTTP store that survives a restart (`kvstore`) | 3 of 3 | 10.0 of 10 |
| Coding | Find a cause that only the data shows (`investigate`) | 3 of 3 | 10.0 of 10 |
| Coding | Avoid the obvious fix that breaks another caller (`trap`) | 3 of 3 | 10.0 of 10 |
| Coding | Fix bugs late in a long session, following an early rule (`long-session`) | 3 of 3 | 10.0 of 10 |
| **Coding** | | | **60.0 of 60** |
| Long context | Find a record near the start (`retrieval-10`) | 3 of 3 | 6.0 of 6 |
| Long context | Find a record in the middle (`retrieval-50`) | 3 of 3 | 6.0 of 6 |
| Long context | Find a record near the end (`retrieval-90`) | 3 of 3 | 6.0 of 6 |
| Long context | Find three records and add three numbers (`retrieval-use`) | 3 of 3 | 12.0 of 12 |
| **Long context** | | | **30.0 of 30** |
| Tools and recovery | Call a tool and use its result (`tool`) | 3 of 3 | 5.0 of 5 |
| Tools and recovery | Answer correctly after a cancelled request (`recovery`) | 3 of 3 | 5.0 of 5 |
| **Tools and recovery** | | | **10.0 of 10** |

Mean time and tokens of a coding run: 1 min, 4,582 tokens. They earn no points and can help to choose between equal scores. Time depends on the hardware.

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
| 262,144 | 3 of 3 | 2 of 3 | 3 of 3 | 2 of 3 | 1,908 | 133 s | 56.5 | 20.4 | 106.6 |
| 196,608 | 3 of 3 | 3 of 3 | 3 of 3 | 3 of 3 | 1,992 | 94 s | 58.7 | 18.7 | 106.7 |
| 131,072 | 1 of 3 | 3 of 3 | 3 of 3 | 3 of 3 | 2,093 | 58 s | 61.4 | 17.1 | 108.2 |
| 98,304 | 3 of 3 | 3 of 3 | 3 of 3 | 3 of 3 | 2,154 | 42 s | 61.7 | 16.2 | 105.0 |

## Startup and short prompts

- **Cold start** at 98,304 tokens: 3.1 s with the model evicted from the page cache first, 15.5 GB read.
- **Other starts:** 1.0 to 1.1 s in 23 attempts. The page cache was not controlled.
- **Short prompt** at 98,304 tokens of context, 256 tokens generated each time: 69.0, 69.6, 69.7 tokens/s.

## Coding runs

| Task | Context | Seed | Result | Time | Turns / tool calls | Generated tokens | Largest context used |
| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: |
| `bugfix` | 98,304 | 7 | passed | 25 s | 6 / 10 | 1,525 | 4,337 |
| `bugfix` | 98,304 | 8 | passed | 26 s | 6 / 11 | 1,580 | 4,401 |
| `bugfix` | 98,304 | 9 | passed | 25 s | 7 / 8 | 1,518 | 4,305 |
| `md-toc` | 98,304 | 7 | passed | 168 s | 15 / 16 | 10,929 | 14,337 |
| `md-toc` | 98,304 | 8 | passed | 116 s | 11 / 11 | 7,176 | 15,390 |
| `md-toc` | 98,304 | 9 | passed | 88 s | 7 / 8 | 5,677 | 8,495 |
| `kvstore` | 98,304 | 7 | passed | 95 s | 6 / 6 | 6,116 | 8,233 |
| `kvstore` | 98,304 | 8 | passed | 135 s | 4 / 4 | 8,820 | 10,617 |
| `kvstore` | 98,304 | 9 | passed | 113 s | 8 / 8 | 7,237 | 9,446 |
| `investigate` | 98,304 | 7 | passed | 109 s | 19 / 21 | 6,790 | 16,008 |
| `investigate` | 98,304 | 8 | passed | 114 s | 18 / 20 | 7,109 | 16,821 |
| `investigate` | 98,304 | 9 | passed | 81 s | 9 / 11 | 4,984 | 15,514 |
| `trap` | 98,304 | 7 | passed | 55 s | 12 / 12 | 3,505 | 6,821 |
| `trap` | 98,304 | 8 | passed | 49 s | 10 / 10 | 3,165 | 5,903 |
| `trap` | 98,304 | 9 | passed | 47 s | 8 / 8 | 2,959 | 5,632 |
| `long-session` | 98,304 | 7 | passed | 57 s | 6 / 10 | 1,075 | 81,379 |
| `long-session` | 98,304 | 8 | passed | 58 s | 6 / 11 | 1,157 | 81,471 |
| `long-session` | 98,304 | 9 | passed | 58 s | 6 / 10 | 1,148 | 81,558 |

## Everything that did not pass

- `retrieval-10` at 131,072, seed 8: answered `**2bd704d3ae**`, expected `2bd704d3ae`
- `retrieval-10` at 131,072, seed 9: answered `**2bd704d3ae**`, expected `2bd704d3ae`
- `retrieval-50` at 262,144, seed 8: answered `**a3845312ee**`, expected `a3845312ee`
- `retrieval-use` at 262,144, seed 7: answered `2d2d902a67-a3845312ee-5ce78c20db:2264`, expected `bffa5c5baa-a3845312ee-5ce78c20db:2595`

## Engine correctness

This is the reference engine itself, so T1 and T2 do not apply to it. Its GPU and CPU outputs for this model, which Redrock's engine is compared with, are in the [Qwen4 control record](../qwen4-hip-control.md#reference-outputs).

## What was tested

| Item | Value |
| --- | --- |
| Rules | [protocol version 2](../comparison-protocol.md), commit `9923da6a45b69a0b9237dcf2357e8406be617a52`, pushed before the first graded run |
| Model | Qwen4-35B-A3B GSQ-RCO IQ3_XXS, `ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF` at `5ad37d0645bfce69cab202c1077fad1243e25bed`; 15,537,914,144 bytes, SHA-256 `6c9edd5ee7913f23bb57160408b0f9c7acf9d92354b84dcaba7bdbc0a0e5b033` |
| N-gram table | BF16, 40,960,917,696 bytes, SHA-256 `7acac59cc1bc60d702b85cb99bee81f9912a011b91e6051f836af5d45f70ad49` |
| Engine | unmodified llama.cpp `b13520`, commit `37ef73b56d010c3ea5de411e6bd9b02542ca9cb9`, HIP, the [#26 build](../llama-reference.md) |
| GPU | Radeon AI PRO R9700, 32 GB, `gfx1201`, ROCr UUID `GPU-26508202313fa2ac` |
| Host | Ryzen 7 9800X3D, 123 GiB RAM, NVMe SSD, Fedora 44, kernel `7.3.9-200.fc44.x86_64` |
| Placement | all layers on the GPU, n-gram table mapped from disk, FP16 KV, one slot, micro-batch 512, drafting off |
| Settings | temperature 0.6, top-k 20, top-p 0.95, reasoning `high`, seeds 7, 8 and 9 |
| Limits | 28 GiB of GPU memory, 72 GiB of process memory, 16 GiB of free system memory, 15 minutes per attempt, 90 minutes per coding task |
| Grading image | `b9923edc852c32779e1540e6347ef0da72d3d9460e64a5d4353fc1b78fbe9340` |
| Date | 2026-12-22 |

## Notes

- Three of the four wrong answers at the larger sizes are the right seal written in bold. The question asks for the seal only, and the rule wants an exact match, so they count as wrong.
- Every scored test passed, so this set of tests cannot tell this model from a better one.
- Before the rules were committed, the tests were tried on this model with seed 1 and contexts of 16,384 and 90,112 tokens, which never count ([records](qwen4-llama-hip/pilots.json)). Five of the six tests other than coding passed at 90,112, and so did the three new coding tasks. The attempt at 16,384 ended early, because that size cannot hold a 90% full prompt and the answer.
- The older [control record](../qwen4-hip-control.md) of the same file calls it unqualified. It was graded under version 1, which asked the long-context questions with reasoning off.
