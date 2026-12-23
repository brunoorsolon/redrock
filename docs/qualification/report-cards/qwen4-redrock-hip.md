# Report card: Qwen4 35B-A3B IQ3_XXS in Redrock on the R9700

**Grade A: 94.7 of 100 points.**

- **Largest context with every long-context answer right:** none of the tested sizes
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
| Long context | Find a record near the end (`retrieval-90`) | 2 of 3 | 4.0 of 6 |
| Long context | Find three records and add three numbers (`retrieval-use`) | 3 of 3 | 12.0 of 12 |
| **Long context** | | | **28.0 of 30** |
| Tools and recovery | Call a tool and use its result (`tool`) | 3 of 3 | 5.0 of 5 |
| Tools and recovery | Answer correctly after a cancelled request (`recovery`) | 3 of 3 | 5.0 of 5 |
| **Tools and recovery** | | | **10.0 of 10** |

Mean time and tokens of a coding run: 1 min, 3,916 tokens. They earn no points and can help to choose between equal scores. Time depends on the hardware.

## Hard tasks

**81.1% of the hidden checks hold,** as the mean of all runs.

This score is separate from the grade above. Each task has many hidden checks, and a run earns the share of them that hold.

| Task | Seed 7 | Seed 8 | Seed 9 | Mean time | Mean tokens |
| --- | ---: | ---: | ---: | ---: | ---: |
| Find every place where a job queue breaks its README (`hard-queue`) | 100% | 100% | 100% | 7 min | 33,846 |
| Change a data model in a whole program while old files keep working (`hard-stock`) | 96% | 91% | 96% | 13 min | 52,926 |
| Make slow functions fast without changing what they do (`hard-speed`) | 5% | 84% | 58% | 43 min | 134,304 |

Checks that did not hold, with the number of runs:

- `hard-queue`: none
- `hard-stock`: counts in the export (3), both programs on one journal (1)
- `hard-speed`: common pairs (3), common pairs with large baskets (3), the requested files are there (3), repeats returns the same objects (2), repeats with many keys (2), repeats with one key (2), rolling middle with a large window (2), rolling middle with a medium window (2), dependents in a long chain (1), dependents in a wide graph (1), dependents keep their order (1), rooms in random order (1), rooms in the order of time (1), settle ordinary messages (1), settle with everybody waiting (1), settle with one price (1), squeeze ordinary text (1), squeeze the same symbol (1)

## Open-ended jobs

No best answer exists for these, so they have no score. One run each. A file that does not come back counts with its full size, and a wrong or late plan with the cost of a simple one.

| Job | Result | Time | Tokens |
| --- | --- | ---: | ---: |
| Write a compressor for log files (`hard-pack`) | files 1248% of the size that `xz` makes of them; 0 of 7 checks hold | 40 min | 158,945 |
| Write a planner for delivery tours (`hard-route`) | tours cost 1.03 times the best known plans; 8 of 8 checks hold | 68 min | 123,663 |

## Context sizes

Only the scored size earns points. Cells show answers right out of runs.

| Context | Start | Middle | End | Three and add | Prompt tokens/s | First token, new prompt | Decode tokens/s | Peak GPU GiB | Least free RAM GiB |
| ---: | :---: | :---: | :---: | :---: | ---: | ---: | ---: | ---: | ---: |
| 262,144 | 3 of 3 | 3 of 3 | 3 of 3 | 2 of 3 | 2,529 | 100 s | 68.8 | 20.1 | 93.2 |
| 196,608 | 2 of 3 | 3 of 3 | 2 of 3 | 3 of 3 | 2,666 | 70 s | 72.4 | 18.7 | 94.6 |
| 131,072 | 1 of 3 | 3 of 3 | 3 of 3 | 3 of 3 | 2,825 | 43 s | 76.4 | 17.4 | 94.6 |
| 98,304 | 3 of 3 | 3 of 3 | 2 of 3 | 3 of 3 | 2,908 | 31 s | 78.0 | 17.6 | 73.4 |

## Startup and short prompts

- **Cold start** at 98,304 tokens: 3.9 s with the model evicted from the page cache first, 18.6 GB read.
- **Other starts:** 2.5 to 4.4 s in 40 attempts. The page cache was not controlled.
- **Short prompt** at 98,304 tokens of context, 256 tokens generated each time: 54.6, 90.2, 91.2 tokens/s.

## Coding runs

| Task | Context | Seed | Result | Time | Turns / tool calls | Generated tokens | Largest context used |
| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: |
| `bugfix` | 98,304 | 7 | passed | 19 s | 6 / 7 | 1,489 | 4,284 |
| `bugfix` | 98,304 | 8 | passed | 21 s | 6 / 10 | 1,598 | 4,410 |
| `bugfix` | 98,304 | 9 | passed | 21 s | 6 / 10 | 1,627 | 4,439 |
| `md-toc` | 98,304 | 7 | passed | 95 s | 13 / 14 | 7,654 | 11,014 |
| `md-toc` | 98,304 | 8 | passed | 80 s | 8 / 9 | 6,580 | 8,870 |
| `md-toc` | 98,304 | 9 | passed | 91 s | 9 / 8 | 7,224 | 17,526 |
| `kvstore` | 98,304 | 7 | failed | 68 s | 6 / 6 | 5,440 | 7,290 |
| `kvstore` | 98,304 | 8 | passed | 78 s | 8 / 8 | 6,305 | 8,484 |
| `kvstore` | 98,304 | 9 | passed | 70 s | 6 / 6 | 5,698 | 7,639 |
| `investigate` | 98,304 | 7 | passed | 71 s | 14 / 22 | 5,582 | 12,777 |
| `investigate` | 98,304 | 8 | passed | 53 s | 14 / 17 | 4,206 | 9,438 |
| `investigate` | 98,304 | 9 | passed | 59 s | 10 / 12 | 4,020 | 31,773 |
| `trap` | 98,304 | 7 | passed | 43 s | 9 / 8 | 3,415 | 6,319 |
| `trap` | 98,304 | 8 | passed | 42 s | 9 / 9 | 3,440 | 6,109 |
| `trap` | 98,304 | 9 | passed | 37 s | 9 / 9 | 3,009 | 6,188 |
| `long-session` | 98,304 | 7 | passed | 44 s | 7 / 8 | 1,133 | 81,492 |
| `long-session` | 98,304 | 8 | passed | 41 s | 6 / 7 | 940 | 81,223 |
| `long-session` | 98,304 | 9 | passed | 43 s | 6 / 10 | 1,119 | 81,423 |
| `hard-queue` | 98,304 | 7 | 25 of 25 checks hold | 433 s | 20 / 27 | 34,156 | 44,303 |
| `hard-queue` | 98,304 | 8 | 25 of 25 checks hold | 424 s | 27 / 33 | 32,884 | 43,820 |
| `hard-queue` | 98,304 | 9 | 25 of 25 checks hold | 431 s | 23 / 29 | 34,498 | 43,781 |
| `hard-stock` | 98,304 | 7 | 22 of 23 checks hold | 895 s | 84 / 88 | 63,755 | 82,427 |
| `hard-stock` | 98,304 | 8 | 21 of 23 checks hold | 646 s | 46 / 49 | 41,470 | 65,672 |
| `hard-stock` | 98,304 | 9 | 22 of 23 checks hold | 766 s | 78 / 77 | 53,552 | 82,601 |
| `hard-speed` | 98,304 | 7 | 1 of 19 checks hold | 803 s | 4 / 3 | 65,703 | 69,822 |
| `hard-speed` | 98,304 | 8 | 16 of 19 checks hold | 4460 s | 47 / 51 | 152,541 | 83,544 |
| `hard-speed` | 98,304 | 9 | 11 of 19 checks hold | 2521 s | 63 / 65 | 184,667 | 94,390 |
| `hard-pack` | 98,304 | 7 | 0 of 7 checks hold | 2380 s | 75 / 76 | 158,945 | 93,234 |
| `hard-route` | 98,304 | 7 | 8 of 8 checks hold | 4065 s | 114 / 113 | 123,663 | 84,203 |

## Everything that did not pass

- `retrieval-90` at 98,304, seed 7: answered `**8c8104343b**`, expected `8c8104343b`
- `kvstore` at 98,304, seed 7: judge: `{"pass": false, "why": "judge output unreadable"}`
- `retrieval-10` at 131,072, seed 8: answered `**2bd704d3ae**`, expected `2bd704d3ae`
- `retrieval-10` at 131,072, seed 9: answered `**2bd704d3ae**`, expected `2bd704d3ae`
- `retrieval-10` at 196,608, seed 8: answered `**d119f6feb1**`, expected `d119f6feb1`
- `retrieval-90` at 196,608, seed 8: answered `**0d7ee1e55a**`, expected `0d7ee1e55a`
- `retrieval-use` at 262,144, seed 8: answered `bc352e3692-a3845312ee-5ce78c20db:1894`, expected `bffa5c5baa-a3845312ee-5ce78c20db:2595`
- `long-98304` failed as a whole: RuntimeError: wrong answers: retrieval-use (cached): '29ebb41e19-29d611f017-8df89d3e87:1777'
- `long-131072` failed as a whole: RuntimeError: wrong answers: retrieval-use (cached): '1830199262-84e30926d8-30fd7fd1a8:1687'
- `long-196608` failed as a whole: RuntimeError: wrong answers: retrieval-10 (uncached): '6d2eb5dc58'; retrieval-10 (cached): '6d2eb5dc58'; retrieval-use (cached): '0363b6ad49-0ba07de291-8efc17a0d2:1290'
- `long-262144` failed as a whole: RuntimeError: wrong answers: retrieval-10 (uncached): '9864596534'; retrieval-10 (cached): '9864596534'; retrieval-use (cached): 'aada40e270-de92848522-a04d9679c0:1039'

## Engine correctness

This engine file agrees with llama.cpp as closely as llama.cpp's GPU and CPU runs agree with each other: T2 is 0.0237 nats (limit 0.0446), and T1 is 33 of 2,761 positions (limit 36). See the [record of #41](../qwen4-r9700.md#results).

## What was tested

| Item | Value |
| --- | --- |
| Rules | [protocol version 2.1](../comparison-protocol.md) and [what counts here](../qwen4-http.md#rules-set-before-the-runs), commit `ac15ec8474b0658c3082f0c10d0c64c30db4a0fa`, pushed before the first graded run |
| Model | Qwen4-35B-A3B GSQ-RCO IQ3_XXS, `ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF` at `5ad37d0645bfce69cab202c1077fad1243e25bed`; 15,537,914,144 bytes, SHA-256 `6c9edd5ee7913f23bb57160408b0f9c7acf9d92354b84dcaba7bdbc0a0e5b033` |
| N-gram table | BF16, 40,960,917,696 bytes, SHA-256 `7acac59cc1bc60d702b85cb99bee81f9912a011b91e6051f836af5d45f70ad49` |
| Engine | Redrock's `strata-poly-qwen4`, HIP `gfx1201`, the same file as in [#41](../qwen4-r9700.md); 32,513,944 bytes, SHA-256 `bd045118995faefc55653b638ebd681ed69fc66e834202b841418870d985e7ab` |
| HTTP server | Redrock's `unbiased-strata`, built from `3fbf634c85e8bfd05bb7f20d98ceb42d9a51d883`; 14,213,904 bytes, SHA-256 `811780bcd4da4db2bb35e6da505082f4d0f271287e6df4f10c862d4473755a71` |
| GPU | Radeon AI PRO R9700, 32 GB, `gfx1201`, ROCr UUID `GPU-26508202313fa2ac` |
| Host | Ryzen 7 9800X3D, 123 GiB RAM, NVMe SSD, Fedora 44, kernel `7.3.9-200.fc44.x86_64` |
| Placement | all 10,240 routed experts on the GPU, n-gram table mapped from disk, FP16 KV, one request at a time, drafting off |
| Settings | temperature 0.6, top-k 20, top-p 0.95, reasoning `high`, seeds 7, 8 and 9 |
| Limits | 28 GiB of GPU memory, 72 GiB of process memory, 16 GiB of free system memory, 15 minutes per attempt, 90 minutes per coding task, 6 hours per larger task |
| Grading image | `b9923edc852c32779e1540e6347ef0da72d3d9460e64a5d4353fc1b78fbe9340` |
| Date | 2026-12-23 |

## Notes

- **The failed `kvstore` run is a real bug in the model's program.** It refuses an upload above 1 MiB without reading it, and the client then sometimes sees a broken connection instead of the refusal. Judged again six times each, the recorded program of seed 7 failed twice, that of seed 9 failed five times and that of seed 8 never ([record](qwen4-redrock-hip/kvstore-judged-again.txt)). So seed 9 passed with some luck. Only the first result counts.
- **Bold answers.** The failed `retrieval-90` run at 98,304 and four of the five wrong answers at the larger sizes are the right seal written in bold. The question asks for the seal only, and the rule wants an exact match, so they count as wrong.
- **The `long-*` attempts ran with reasoning off** and earn nothing. Each is marked as failed because at least one of its answers was wrong. They are here for the speed comparison in the [qualification record](../qwen4-http.md#long-context-speed-and-prompt-reuse).
- **`hard-stock`:** all three runs miss the same check. A stock count that finds what was there must not move the `last_movement` column, which the task's `FORMATS.md` defines as the last event that changed the number of pieces.
- **`hard-speed`:** seed 7 spent one reply of 65,536 tokens, the limit for a reply, on thinking and changed no function. The runs with seeds 8 and 9 were stopped by the token budget. In seed 8 the model's own tests ran for longer than the five minutes that one tool call may take, and were ended.
- **`hard-pack`:** the token budget ended the run just after the model had rewritten its whole program without trying it. That version stops at a variable used before it is set, for every file that is not empty.
- **Two dropped connections.** In `hard-pack` and `hard-route` one request of the agent failed at once with "Connection error". Its retry two seconds later worked, and the runs went on. The cause is not known; see the [qualification record](../qwen4-http.md#limitations).
- **GPU memory at 98,304:** another program used about 0.9 GiB of the card during part of `hard-speed` seed 9 and `hard-pack`, and the 17.6 GiB peak comes from these two. The other attempts at this size stayed below 16.8 GiB.
- Before the rules were committed, six attempts with seed 1 or without a seed were made, which never count ([records](qwen4-redrock-hip/pilots.json)). All passed.
