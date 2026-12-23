# Qwen4 on the R9700 through Redrock's HTTP adapter (issue #43)

Status: **rules set, graded runs not started.** This page says what is run and how it is judged, before the first run that counts.

It tests Redrock the way a coding tool uses it: `unbiased-strata` serves the OpenAI-style HTTP interface, starts the Qwen4 engine and talks to it. The engine alone was compared with llama.cpp in [#41](qwen4-r9700.md).

## Rules set before the runs

**Protocol:** [version 2.1](comparison-protocol.md). The report card has the same tests, seeds, sampling, context size, grading image and points as the [llama.cpp card](report-cards/qwen4-llama-hip.md) for the same model file. The larger tasks and the open-ended jobs were added in 2.1, so the llama.cpp card has no results for them.

**The runs that count**, one at a time, each in a new server process. Nothing is repeated, and a failure does not end the queue:

| Runs | What they are | Where they count |
| --- | --- | --- |
| `start-cold`, `start-warm` | start with both model files evicted from the page cache, then again | published |
| `generate` | 256 tokens after a short prompt, three times | published |
| `interface`, `tool` | the checks below, reasoning off, temperature 0 | the interface verdict |
| `scored-98304` | tool call, recovery and the long-context questions, seeds 7, 8 and 9 | the grade |
| `coding-*` | the six coding tasks, seeds 7, 8 and 9 | the grade |
| `scored-131072`, `-196608`, `-262144` | the long-context questions, seeds 7, 8 and 9 | published, and the largest size with every answer right |
| `long-*` | the long-context questions with reasoning off at the four sizes, one new prompt and then all four with prompt reuse | speed next to [#31](qwen4-hip-control.md); answers are published and earn nothing |
| `hard-queue`, `hard-stock`, `hard-speed` | the larger tasks, seeds 7, 8 and 9 | their own score |
| `hard-pack`, `hard-route` | the open-ended jobs, seed 7 | plain results |

**Interface verdict.** Every one of these has to hold, in `interface`, `tool` and the end of every attempt:

- streamed text, and a whole reply with the same text
- reasoning in its own field, with no template marks in either field
- a valid tool call, and an answer that uses its result
- an output limit that ends the reply with `length`, and a prompt above the context size refused with HTTP 400, with a right answer after it
- a follow-up that reuses at least 90% of the prompt before it
- a right answer after a client left during the reply, and after one left while the prompt was still read, with the engine reporting `cancel`
- SIGTERM ends the adapter and its engine with exit code 0, and the next attempt starts again

**Qualified** means that the interface verdict holds and the card says yes to the 96K coding minimum: every long-context question right in at least two of three runs at one size of 98,304 tokens or more. Anything else is reported as unqualified. The grade is published either way.

**Limits:** 28 GiB of GPU memory, 72 GiB of process memory without swap, at least 16 GiB of available system memory, 15 minutes per attempt, 90 minutes per coding task and 6 hours per larger task. These are the limits of #31 and of protocol 2.1. The runner starts nothing while something else uses the card.

**Drafting** is off, as in the control. The engine's own count of offered draft tokens has to be 0 in every request.

## Known differences from the llama.cpp runs

- **Prompt reuse cannot be turned off.** The adapter ignores `cache_prompt: false`, and the engine always continues from the longest start it still has. The scored tests use reuse in both arms. Where #31 asked with a new prompt each time, only the first question here is new.
- **Speeds:** the card's prompt and decode speeds are the adapter's clock around the engine. Each record also has the engine's own times for every request (`engine_requests`).
- **Sampling order is the same** (top-k, top-p, min-p, temperature), but the random numbers are not, so one seed gives different text in the two engines.
- **Device memory:** the engine keeps 2 GiB free (`--vram-reserve-mib 2048`), as in #41.

## Trials before the rules were committed

Six attempts with seed 1 or without a seed, which never count, all passed: `interface`, `tool`, `generate`, `bugfix`, the six scored tests other than coding at 98,304 tokens, and two long-context questions at 262,144. Nothing was tuned after them.
