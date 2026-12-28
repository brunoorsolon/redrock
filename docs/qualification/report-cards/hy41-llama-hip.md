# Report card: Hy4.1-Flash 220B-A12B Q2_K_XL with llama.cpp on the R9700

**Grade A: 100.0 of 100 points.**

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

Mean time and tokens of a coding run: 23 min, 6,722 tokens. They earn no points and can help to choose between equal scores. Time depends on the hardware.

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
| 262,144 | 1 of 1 | 1 of 1 | 1 of 1 | 1 of 1 | 76 | 3,348 s | 3.2 | 24.5 | 96.1 |
| 196,608 | 1 of 1 | 1 of 1 | 1 of 1 | 0 of 1 | 78 | 2,404 s | 3.6 | 23.5 | 96.2 |
| 131,072 | 1 of 1 | 1 of 1 | 1 of 1 | 1 of 1 | 80 | 1,528 s | 4.4 | 22.7 | 97.0 |
| 98,304 | 3 of 3 | 3 of 3 | 3 of 3 | 3 of 3 | 82 | 1,098 s | 4.7 | 22.6 | 86.0 |

## Startup and short prompts


## Coding runs

| Task | Context | Seed | Result | Time | Turns / tool calls | Generated tokens | Largest context used |
| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: |
| `bugfix` | 98,304 | 7 | passed | 279 s | 7 / 13 | 1,567 | 4,459 |
| `bugfix` | 98,304 | 8 | passed | 348 s | 8 / 14 | 1,986 | 4,856 |
| `bugfix` | 98,304 | 9 | passed | 374 s | 7 / 13 | 2,073 | 4,906 |
| `md-toc` | 98,304 | 7 | passed | 1706 s | 13 / 12 | 9,701 | 12,837 |
| `md-toc` | 98,304 | 8 | passed | 1482 s | 13 / 12 | 8,744 | 11,458 |
| `md-toc` | 98,304 | 9 | passed | 1551 s | 12 / 11 | 9,040 | 12,187 |
| `kvstore` | 98,304 | 7 | passed | 2730 s | 22 / 21 | 15,393 | 22,559 |
| `kvstore` | 98,304 | 8 | passed | 2099 s | 18 / 17 | 12,219 | 18,222 |
| `kvstore` | 98,304 | 9 | passed | 2100 s | 10 / 9 | 12,754 | 14,717 |
| `investigate` | 98,304 | 7 | passed | 1127 s | 12 / 16 | 4,864 | 26,348 |
| `investigate` | 98,304 | 8 | passed | 1542 s | 16 / 20 | 7,925 | 23,640 |
| `investigate` | 98,304 | 9 | passed | 1598 s | 19 / 24 | 8,645 | 18,974 |
| `trap` | 98,304 | 7 | passed | 1533 s | 11 / 19 | 9,158 | 13,084 |
| `trap` | 98,304 | 8 | passed | 1226 s | 12 / 18 | 7,389 | 10,335 |
| `trap` | 98,304 | 9 | passed | 1158 s | 12 / 19 | 6,981 | 10,779 |
| `long-session` | 98,304 | 7 | passed | 1163 s | 15 / 14 | 797 | 77,206 |
| `long-session` | 98,304 | 8 | passed | 1195 s | 9 / 12 | 971 | 77,251 |
| `long-session` | 98,304 | 9 | passed | 1168 s | 7 / 13 | 792 | 77,057 |

## Everything that did not pass

- `retrieval-use` at 196,608, seed 7: no answer
- `retrieval-196608` failed as a whole: Pinned engine emitted a libstdc++ vector subscript assertion after 776 reasoning deltas on retrieval-use; terminal SSE and usage absent.
- `prefix-replay` failed as a whole: watchdog sample gap 0.203s
- `coding-md-toc-9` failed as a whole: Pre-release host admission refused: 95,021,162,496 B MemAvailable below the 96 GiB floor; no model/engine attempt took place.
- `coding-kvstore-9` failed as a whole: Pre-release host admission refused: 98,193,891,328 B MemAvailable below the 96 GiB floor; no model/engine attempt took place.
- `coding-long-session-9` failed as a whole: Pre-release host admission refused: five-sample sustained idle R9700 predicate did not hold. No model/engine attempt took place; reason does not prove a competing workload.
- `coding-long-session-7` does not count: Author relay rejected Pi's valid context-reduced second-turn output budget (19,227 < 24,576) before it reached the engine. First server turn finished; this was a client/harness fault, not a model or engine verdict.; `long-session` seed 7 failed

## Engine correctness

This is the upstream control itself, not a new native operator or same-weight numerical candidate. No independent CPU/HIP noise floor, T0, T1 or T2 was measured for this XL file in C3. Neither previously measured Hy4 setup has the same weights and neither is a numerical oracle for Hy4.1. The matched edited-tail diagnostic compares task output and runtime counters, not logit parity.

## What was tested

| Item | Value |
| --- | --- |
| Rules | [Protocol 2.1](../comparison-protocol.md) at `1b28ef7d089f089a238c046e5901e72ee0ec10c1`; [C3 freeze](../hy41-c3.md#setup-and-freeze) |
| Model | Serveurperso Hy4.1 XL text `Hy4.1-flash-220B-A12B-v1.0-Q2_K_XL.gguf` at `f5e9853bb5456fef209ac82121a1ef308385d9d8`, 127,144,956,416 B, SHA-256 `86827008018bbe43f3bf709c834b1b9ec4752e6f55189047d329b15b64c306d0`; embedded fused Q8_0 Engram; Tencent Hy License v1.0 |
| Engine and HTTP adapter | Unmodified, separately built llama.cpp `fd36a77cf9f29abaabf0ab43dbd0667110077e15` / HIP `gfx1201`, exact `llama-server` SHA-256 `f4c5e9a67dcd5003a983c555d692fc1289cf4114521734e08abfb23241b19d84`; [C2 build and runtime](../hy41-c2.md#exact-inputs-and-build) |
| GPU and host | Radeon AI PRO R9700, `gfx1201`, `0000:03:00.0`, `GPU-26508202313fa2ac`; Ryzen 7 9800X3D, 123 GiB RAM, NVMe, Fedora 44 kernel `7.3.9-200.fc44.x86_64` |
| Placement | Exactly C2's 14/43 layers offloaded (including output), CPU mmap and lazy row reads, F16 KV, one slot with 128-token batch and microbatch, no context shift, drafting off |
| Scored settings | Reasoning `high`, temperature 0.6, top-k 20, top-p 0.95 and prompt reuse enabled; seeds 7, 8, 9 at 98,304; only seed 7 above the floor |
| Grader | Protocol 2.1 acceptance runner and judge rules, immutable local OCI image `b9923edc852c32779e1540e6347ef0da72d3d9460e64a5d4353fc1b78fbe9340` verified at every invocation |
| Limits | Initially 16 hours cumulative (later waived by owner, not exceeded), 80 GiB hard memory/no swap, 16 GiB global reserve, 25 GiB conservative whole-card guard for candidate within 28 GiB card, and per-phase physical read/teardown margins; see [C3 accounting](../hy41-c3.md#safety-and-accounting) |
| Grading freeze SHA-256 | `284d98d53052b00008af4f4dc0ae367283c786cefb2fea2998114ce5d7ae6675`; [frozen inputs and limits](hy41-llama-hip/freeze.json) |
| Date | 2026-12-27 to 2026-12-28 (UTC) |

## Notes

- Read the accompanying [C3 qualification record](../hy41-c3.md) for phase provenance, the difference between fit and actual occupied requests, service and reuse results, and whole-setup comparisons against the two Hy4 cards.
- Larger context results have only one seed per question. The fixed 98,304 context receives all grade points; the edited-tail check is ungraded.
- Physical disk reads are conservative device-wide upper bounds and may include other workloads; no OS cache was forcibly evicted. Whole-card VRAM is sampled, not an attributed candidate-only high-water mark.
- The 196,608-token use request failed after the pinned engine printed a vector assertion; final usage and terminal SSE did not arrive. It remains a failed first result. The seed-7 long-session model run is void only because the author relay rejected a valid smaller reply allowance before the second call reached the server; the protocol replacement is separately identified. Three pre-launch admissions and one ungraded telemetry interruption are not model grades.
