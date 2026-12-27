# Qwen4 on the R9700 through Redrock's HTTP adapter (issue #43)

Status: **qualified, grade A (94.7 of 100).** Redrock serves Qwen4 on the R9700 well enough for coding work: every interface check holds, and every long-context question is right in at least two of three runs at 98,304, 196,608 and 262,144 tokens. The tests and points are on the [report card](report-cards/qwen4-redrock-hip.md).

This covers one request at a time, with drafting off, for exactly the files below. The coding tasks ran at 98,304 tokens only. Two requests out of several hundred lost their connection for an [unknown reason](#limitations); the client's retry worked both times.

It tests Redrock the way a coding tool uses it: `unbiased-strata` serves the OpenAI-style HTTP interface, starts the Qwen4 engine and talks to it. The engine alone was compared with llama.cpp in [#41](qwen4-r9700.md). See the [R9700 reconstruction and comparison guide](r9700-coding.md) for the exact build boundary and the separate Hy4 result.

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

- **Prompt reuse could not be turned off in the measured binaries.** The measured adapter ignored `cache_prompt: false`, and the engine continued from the longest start it still had. The scored tests use reuse in both arms. Where #31 asked with a new prompt each time, only the first question here is new. [#82 changed this for Qwen4](r9700-coding.md#qwen4-redrock-41-native-43-http); these measurements predate that change.
- **Speeds:** the card's prompt and decode speeds are the adapter's clock around the engine. Each record also has the engine's own times for every request (`engine_requests`).
- **Sampling order is the same** (top-k, top-p, min-p, temperature), but the random numbers are not, so one seed gives different text in the two engines.
- **Device memory:** the engine keeps 2 GiB free (`--vram-reserve-mib 2048`), as in #41.

## Trials before the rules were committed

Six attempts with seed 1 or without a seed, which never count, all passed: `interface`, `tool`, `generate`, `bugfix`, the six scored tests other than coding at 98,304 tokens, and two long-context questions at 262,144. Nothing was tuned after them.

## Setup

| Item | Value |
| --- | --- |
| GPU and host | Radeon AI PRO R9700, `gfx1201`, ROCr UUID `GPU-26508202313fa2ac`; the machine of the [control](qwen4-hip-control.md#setup), kernel `7.3.9-200.fc44.x86_64` |
| HTTP server | `unbiased-strata`, built from `3fbf634c85e8bfd05bb7f20d98ceb42d9a51d883` with the prepared Qwen4 tokenizer source (tree `9cd0e1a5ecda1565c1eeedfad4bf808072fc550dac1cb1ca127fae1375faf73f`), processor code only; 14,213,904 bytes, SHA-256 `811780bcd4da4db2bb35e6da505082f4d0f271287e6df4f10c862d4473755a71` |
| Engine | `strata-poly-qwen4`, the file of [#41](qwen4-r9700.md#setup); 32,513,944 bytes, SHA-256 `bd045118995faefc55653b638ebd681ed69fc66e834202b841418870d985e7ab`. Its source tree is unchanged since then |
| Model and n-gram table | the two files of the [control](qwen4-hip-control.md#setup), hashed again before the first graded run and the same |
| Runtime libraries | the 15 of #41; [identity.json](qwen4-http/identity.json) has every hash |
| Engine settings | `--no-draft --lookup 0 --window 1 --vram-reserve-mib 2048 --ple-gguf <table> --max-context <size>` |

Before the runs, the server's own tests, the chat-template test with the real model file and the end-to-end script passed.

## Results

All 42 planned attempts ran once, on 2026-12-23, in 5.9 hours. None crossed a limit, crashed or was repeated. 30 are recorded as passed. In the other 12 the model gave a wrong answer with reasoning off (4) or did not pass a coding task (8). The four `scored-*` attempts count as passed because every question was asked; 6 of their 54 answers are wrong. The card [lists everything that did not pass](report-cards/qwen4-redrock-hip.md#everything-that-did-not-pass).

| Rule | Result |
| --- | --- |
| Interface verdict | **holds**: all nine checks of `interface`, and the tool call with its continuation. All 42 attempts started, and ended with exit code 0 on SIGTERM |
| 96K coding minimum | **met** at 98,304, 196,608 and 262,144 tokens. At 131,072 the first question was right in one of three runs only; the other two answers are the right record in bold, which the exact match refuses |
| Drafting off | 0 draft tokens offered in 845 requests |
| Limits | at most 20.1 GiB of GPU memory, 32.0 GiB charged to an attempt with its file cache, 1.2 GiB of private process memory; at least 73 GiB of system memory stayed available |

- **Actual coding work:** 17 of 18 coding runs passed. They change files, run tests and depend on what the tools return. The larger tasks have [their own score](report-cards/qwen4-redrock-hip.md#hard-tasks), 81.1% of the hidden checks.
- **Follow-up:** a second question on a document of 48,743 tokens read 18 new tokens and answered after 0.09 s.
- **Client gone while the prompt was still read:** the engine stopped, and the next answer came 1.3 s later.
- **Start:** 3.9 s with both files evicted from the page cache, and 2.5 to 4.4 s otherwise.
- **First streamed token after a start,** for a prompt of 28 tokens: 0.48 s cold and 0.18 s in the start right after it. The cold attempt read 18.6 GB from disk, the other 1.7 GB.

## Next to llama.cpp

These are the same model files, card, tests, seeds and points. Redrock does not have to win, and three runs per test cannot rank two engines that are this close.

| | Redrock | llama.cpp |
| --- | ---: | ---: |
| Grade | [A, 94.7](report-cards/qwen4-redrock-hip.md) | [A, 100.0](report-cards/qwen4-llama-hip.md) |
| Scored runs passed | 34 of 36 | 36 of 36 |
| Long-context answers right at the three larger sizes | 31 of 36 | 32 of 36 |
| Mean tokens of a coding run | 3,916 | 4,582 |
| Short prompt, 256 tokens generated, tokens/s | 54.6, 90.2, 91.2 | 69.0, 69.6, 69.7 |

The two lost runs at 98,304 are one right answer written in bold and one real bug in a program the model wrote. The first short prompt was slower, probably because the n-gram table still had to come from disk: that attempt read 34.9 GB in total.

### Long-context speed and prompt reuse

These are the `long-*` attempts here and in [#31](qwen4-hip-control.md#context), with reasoning off and temperature 0. Each cell is Redrock, then llama.cpp.

| Context | Longest prompt | Prompt tokens/s | First token, new prompt | First token, prompt reused | Decode tokens/s | Peak GPU GiB |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 262,144 | 260,075 | 2,518 / 1,884 | 103 s / 138 s | 1.04 s / 0.43 s | 68.7 / 53.3 | 20.07 / 20.61 |
| 196,608 | 194,522 | 2,656 / 1,967 | 73.3 s / 98.9 s | 0.94 s / 0.40 s | 72.4 / 55.0 | 18.74 / 18.93 |
| 131,072 | 129,017 | 2,811 / 2,065 | 45.9 s / 62.5 s | 0.84 s / 0.36 s | 76.3 / 58.6 | 17.41 / 17.25 |
| 98,304 | 96,229 | 2,886 / 2,120 | 33.4 s / 45.4 s | 0.80 s / 0.33 s | 78.4 / 59.9 | 16.74 / 16.41 |

- **New prompts and decoding are faster here,** by about a third.
- **Reusing a prompt is slower here:** Redrock read about 2,000 tokens again for each new question on the same document, llama.cpp about 500. A repeat of the very same prompt took 0.03 to 0.06 s.
- **Answers with reasoning off:** the first question is right at 98,304 and 131,072 and wrong at the two larger sizes, and the second and third are right at every size. The combined question is wrong at every size, as it is with llama.cpp. With reasoning on it was right in 11 of 12 runs here.
- **Speeds are single runs.** Prompt speed and time come from the one new prompt of each attempt.

## Limitations

- **Two connections dropped, cause unknown.** In `hard-pack` and `hard-route`, one request of the coding agent each failed at once with "Connection error", right after the reply before it. The server logged nothing for either, kept running and answered the retry two seconds later. This is 2 of 733 agent replies; the agent runs with llama.cpp had none, but were too few to tell the engines apart. A [probe](qwen4-http/keepalive-probe.md) of 1,838 requests in a row, 1,187 of them through the container network of the coding runs, dropped none. A client that does not retry would have seen an error.
- **One request at a time,** text only, drafting off. Parallel requests, images and drafting were not tested.
- **The sizes ran from the smallest to the largest,** not from the largest down as #43 asks. All four ran, so this changes no result.
- **Sizes above 262,144** were not tried. The control loads up to 548,864.
- **No coding above 98,304.** The larger sizes have long-context questions only.
- **Grammar is not enforced.** For tool calls the server logs that this engine parses the reply and does not constrain it. All tool calls in the scored tests were valid.
- **Another program used about 0.9 GiB of the card** from some point in `hard-speed-9` to some point in `hard-pack-7`. The GPU peak of 17.6 GiB that the card shows at 98,304 comes from these two; the others of this size stayed below 16.8. So the rule that nothing starts while something else uses the card was not kept for `hard-pack-7`: the runner only refuses above 2 GiB. Other programs used the processor at times, and each attempt records the load.
- **Hard tasks and open-ended jobs** have no llama.cpp result on this machine to compare with.

## Repeat

Build the engine as in [#41](qwen4-r9700.md), and the server with CMake and `-DSTRATA_FRONTEND=ON -DSTRATA_ENABLE_CUDA=OFF -DSTRATA_ENABLE_HIP=OFF -DSTRATA_GGML_DIR=<prepared source>/llama.cpp`, where `python3 tools/redrock.py qwen4-source` prepares the source. Put both programs into one folder. Then for example:

```sh
python3 docs/qualification/qwen4-http/run.py interface --label interface --ctx 98304 \
  --gpu GPU-26508202313fa2ac --bin /path/to/bin --out /path/to/new-evidence \
  --model /path/to/Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS-00001-of-00002.gguf --table /path/to/Qwen4-35B-A3B-ngram-BF16.gguf
```

[queue.sh](qwen4-http/queue.sh) is the list of all 42 attempts as they ran. `run.py collect` joins the records, and this writes the card again:

```sh
cd docs/qualification/report-cards
python3 ../../../tools/report_card.py qwen4-redrock-hip/card.json qwen4-redrock-hip/attempts.json
```

The logs, the coding runs and the model's programs are on this host in `~/.local/share/redrock/evidence-43`. `attempts.json` has the SHA-256 of each attempt's log.
