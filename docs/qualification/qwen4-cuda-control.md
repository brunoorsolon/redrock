# Qwen4 llama.cpp/CUDA control on the RTX 3080 (issue #67)

Status: **working control, but the frozen long-context fixture passes at no size.** Unmodified upstream llama.cpp runs the pinned Qwen4 files entirely on the GeForce RTX 3080 in z20, apart from the n-gram table, which stays in system memory. Text, tool calls, prompt reuse and repeatable reference outputs all work. The fixture's last question, which retrieves three seals and adds three numbers, is wrong at every size with reasoning off. Above 131,072 tokens a plain retrieval question fails as well. This is a reference for [#64](https://github.com/brunoorsolon/redrock/issues/64) and [#65](https://github.com/brunoorsolon/redrock/issues/65). It qualifies neither Redrock nor any other card.

Initial control measured on 2026-12-21. Every original attempt, including the 19 failed ones, is in [attempts.json](qwen4-cuda-control/attempts.json). [#87](https://github.com/brunoorsolon/redrock/issues/87) regenerated the numerical references on 2026-12-27 after #81 found inconsistent reads of the model file. The rerun supersedes the original measurement for numerical comparisons; it did not repeat speed, HTTP, or long-context tests.

## What #64 and #65 need to know

- **Compare long-context answers question by question.** The three retrieval questions are correct up to 131,072 tokens. The fixture's combined question fails at every size, even with a 1,059-token prompt, so its overall verdict says nothing about context length on this model.
- **The frozen "same top token" gate (T1) is stricter than llama.cpp's own agreement.** Its CPU and CUDA backends disagree at 31 of 2,659 positions where CUDA's lead is at least 0.5 nats. State a tolerance that accounts for this before judging Redrock. The frozen KL gate (T2) is unaffected; its noise floor is recorded below.
- **`reasoning_effort: medium`, the protocol's setting for coding tasks, is refused** by this model's template with HTTP 400. It accepts `low`, `high` and `xhigh`, and `none` turns reasoning off. A coding run needs a decision on that setting first.

## Setup

| Item | Value |
| --- | --- |
| GPU | GeForce RTX 3080, 20,480 MiB, compute capability 8.6, `GPU-81c383ac-6537-0a43-cf95-47a50b07d46c`; no display or other process on it |
| Driver, CUDA | 620.85.02, CUDA 13.5 (nvcc 13.5.37) |
| Host | Ryzen 7 7800X3D, 61.9 GiB RAM, SATA SSD, Omarchy, kernel `7.3.10-1-omarchy` |
| llama.cpp | tag `b13520`, commit `37ef73b56d010c3ea5de411e6bd9b02542ca9cb9`, the locked `llama_cpp_reference`, unmodified |
| Model | GSQ-RCO IQ3_XXS, 15,537,914,144 bytes, SHA-256 `6c9edd5ee7913f23bb57160408b0f9c7acf9d92354b84dcaba7bdbc0a0e5b033` |
| N-gram table | BF16, 40,960,917,696 bytes, SHA-256 `7acac59cc1bc60d702b85cb99bee81f9912a011b91e6051f836af5d45f70ad49` |
| Tokenizer | embedded: `gpt2` with pre-tokenizer `qwen4`, 248,320 tokens; SHA-256 of the newline-joined token list `f307bf31f9c6130c016bc12538b9eea8877540d705167d1add3a2cb5605bf9a0`, of the merges `4ba698529766c7a2f5052083ea10cdf2485577f5237a332ee291054eb11e3332` |
| Chat template | embedded, SHA-256 `fa5c7fb06ab489f810663114f507c0473460162d89721c3b6b85081a1b65da4f`; the server reports it without its final newline, as `32f281fe…` |
| Placement | all layers on the GPU (`--gpu-layers 99 --fit off`), n-gram table memory-mapped from disk, FP16 KV, one slot, batch 2048, micro-batch 512, flash attention `auto` |
| Drafting | off (`--spec-type none`). The multi-token-prediction block is not loaded. The server's counters show 0 draft tokens in all 16 server runs that reached their final check, including repeated prompts |
| Sampling | temperature 0, `reasoning_effort: none`, unless a row says otherwise |

Both files come from revision `5ad37d0645bfce69cab202c1077fad1243e25bed` and match the sizes and hashes in the [assessment](qwen4-r9700-assessment.md). The second shard is a symbolic link to the original table file.

The owner authorized the downloads and runs on 2026-12-21 and [accepted these unattended runs as evidence for #67](https://github.com/brunoorsolon/redrock/pull/69#issuecomment-7927839876). Nobody watched them: [run.py](qwen4-cuda-control/run.py) enforced the limits proposed in #67 and stopped an attempt that crossed one. Those were 19 GiB of device memory, 44 GiB of process memory without swap, at least 8 GiB of available system memory, and 15 minutes per attempt. The device figure includes 0.4 GiB that the driver reserves.

## Context

The largest size that loads within 19 GiB, in steps of 8,192, is 204,800 tokens. 212,992 and above crossed the limit, and 262,144 ran out of GPU memory. The frozen fixture then ran at that size, at the protocol's standard sizes below it, and at three smaller sizes added because none had passed. Sizes between those were not tested. The [owner's decision on #21](https://github.com/brunoorsolon/redrock/issues/21#issuecomment-7920758081) sets no 96K minimum for this card, so the sizes below 98,304 count here:

| Context | Longest prompt | Retrieval | Retrieve and add | Prompt tokens/s, engine | First token, HTTP | First token with prompt reused, HTTP | Decode tokens/s, engine / HTTP | Peak GPU GiB |
| ---: | ---: | :---: | :---: | ---: | ---: | ---: | ---: | ---: |
| 204,800 | 202,747 (99.0%) | 2 of 3 | wrong | 2,697 | 75.2 s | 0.33 s | 93.9 / 93.9 | 18.97 |
| 196,608 | 194,522 (98.9%) | 2 of 3 | wrong | 2,689 | 72.4 s | 0.33 s | 94.7 / 94.7 | 18.76 |
| 131,072 | 129,017 (98.4%) | 3 of 3 | wrong | 2,818 | 45.8 s | 0.30 s | 99.1 / 99.1 | 17.16 |
| 98,304 | 96,229 (97.9%) | 3 of 3 | wrong | 2,900 | 33.2 s | 0.28 s | 102.5 / 102.5 | 16.36 |
| 65,536 | 63,470 (96.8%) | 3 of 3 | wrong | 2,982 | 21.3 s | 0.27 s | 105.6 / 105.6 | 15.57 |
| 49,152 | 47,091 (95.8%) | 3 of 3 | wrong | 3,015 | 15.6 s | 0.26 s | 107.3 / 107.3 | 15.17 |
| 32,768 | 30,695 (93.7%) | 3 of 3 | wrong | 3,057 | 10.0 s | 0.25 s | 101.0 / 101.7 | 14.78 |

- **Longest context that works:** by the frozen rule, none. Of the tested sizes, the longest with all three retrieval questions right is **131,072**, and the longest where the combined question also returns the right three seals is **98,304**.
- **Kind of error:** at 131,072 and above, most wrong seals belong to another ledger entry, often a neighbour (2044 instead of 2045). At 196,608 the answer to the first question is not a seal from the ledger at all. From 98,304 down to 32,768, every seal is right and only the sum is wrong.
- **Prompt reuse** gave the same verdicts as a fresh prompt. It reused all but about 500 tokens.
- **Ungraded diagnostic:** with `reasoning_effort: low` the combined question was right with the full 98,304-token document and with a 20-entry one. Without reasoning it was wrong in both, and in the 20-entry one the first seal was wrong too. Larger sizes were not tried with reasoning. Two earlier attempts at this used `medium` and were refused.
- The fixture cannot run at 16,384 or below: its 2,048-token reserve rules out 90% occupancy there.

## Other results

- **Tool call and continuation:** passed. One `lookup` call with `{"key":"redrock-check"}`, then `739281`.
- **Short prompt:** 256 tokens at 117.3 tokens/s, by both engine and HTTP timing, three runs.
- **Engine only** (`llama-bench`, three repetitions): prompts of 512, 4,096 and 16,384 tokens at 1,160, 1,307 and 1,404 tokens/s; decode at 111 tokens/s. This is about half the server's prompt speed. `llama-bench` uses random tokens; the cause of the gap was not established, so compare like with like.
- **Startup:** 30.3 s with both files evicted from the page cache (15.6 GB read), 1.8 s warm.
- **System memory:** at most 1.4 GiB of private process memory. Mapped model files bring the resident size to at most 19.8 GiB. The largest total charged to an attempt was 15.4 GiB, during the cold start, including file cache. Available system memory never fell below 47 GiB.

Another project's jobs were using the CPU during parts of the session. The context, speed, startup and tool runs had the GPU to themselves. The untimed reference and diagnostic runs partly overlapped each other, so the whole-card memory peaks of the CPU references in `attempts.json` can show their neighbour's use. Each attempt records the system load. Speeds come from single runs unless a count is given.

## Reference outputs

[references/](qwen4-cuda-control/references) holds 24 sequences of 128 scored steps: one prompt for each of the 20 kinds in `bench/profile_corpus.json`, continued with CUDA's own greedy answer, and four stretches of this repository's documents, continued with the real text. For each there are the exact prompt and answer token IDs, and per backend and step the top token, its lead and the 20 most likely tokens. [summary.json](qwen4-cuda-control/references/summary.json) has the comparison per sequence. All 24 CUDA and 23 CPU full-logit files from #87 were bit for bit identical to the originals, including every CUDA top token. The original prompt and forced answer IDs were unchanged. The figures below therefore hold for both measurements. See the [rerun evidence](qwen4-rtx3080/numerical-repeat/) for both memory checks, the per-reference comparison and the attempts.

| CUDA against CPU, 23 sequences, 2,944 steps | Result |
| --- | --- |
| Mean KL, top 20 plus rest (the T2 noise floor) | 0.0245 nats; from 0.0034 to 0.0651 per sequence |
| Same top token | 95.9% |
| Different top token where CUDA's lead is at least 0.5 nats | 31 of 2,659 positions, in 14 sequences; largest lead 2.03 nats |
| CUDA repeated (three sequences) | bit for bit identical |

T2 uses the floor of the positions being scored, so take it from the matching sequence. Which backend is closer to the original model was not determined.

**Missing:** the CPU side of the 86,016-token sequence. The 36,864-token one took 453 s, so this one would need more than the 15 minutes allowed; it was not attempted. Its CUDA side is recorded.

`bench/correctness/score.py` needs the full logits, about 127 MB per sequence and backend. They are on z20 in `~/.local/share/redrock/evidence-67`, with their SHA-256 values in `attempts.json`. On another machine, use the top-20 files, which contain everything the T1 and T2 rules need. Each row holds the 20 most likely tokens with their exact log-probabilities and the log of the probability left over, all computed from the full logits. Read them with `read_top20()` in references.py rather than rounding the values: rounded values can add up to more than 1 and leave nothing for the rest of the vocabulary, which skews T2. `references.py verify` checks the committed files against the full-logit figures in `summary.json`, and all 23 paired sequences match.

## Repeat

The build has only `sm_86` device code and ran without network access. [build.json](qwen4-cuda-control/build.json) has its command, tool versions, packages and file hashes. Whether a second build gives identical files was not checked.

```sh
D=~/.local/share/redrock/llama-reference-cuda
git init "$D/source" && cd "$D/source"
git fetch --depth 1 https://github.com/ggml-org/llama.cpp 37ef73b56d010c3ea5de411e6bd9b02542ca9cb9
git checkout --detach FETCH_HEAD
```

Then, from a Redrock checkout, run the command in `build.json`, and for example:

```sh
python3 docs/qualification/qwen4-cuda-control/run.py long --ctx 98304 --label long-98304 \
  --gpu GPU-81c383ac-6537-0a43-cf95-47a50b07d46c --bin "$D/build/bin" \
  --model /path/to/Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS-00001-of-00002.gguf --out /path/to/new-evidence
```

[references.py](qwen4-cuda-control/references.py) makes the reference outputs. It needs `llama-dump`; `build.json` has its command. `attempts.json` joins the records that `run.py` writes, with the server counters reduced to the draft count and the `llama-bench` output added. `run.py` changed twice after the recorded runs. It now stops an attempt when a GPU or system memory reading fails. It also writes a record and log for an attempt that is refused before its process starts, for example because too little system memory is available, or whose process cannot be started. None of the recorded attempts was refused: each started with at least 48 GiB available, and the limit is 12 GiB.
