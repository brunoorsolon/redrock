# Qwen4 on the RTX 3080 through Redrock (issue #64)

Status: **plan, committed before the first model run.** Results replace this line.

## Rules set before the runs

**Setup under test:** the CUDA `86` engine from #62 (`qwen4-cuda86-080c577`, SHA-256 `93c482d25525ee5a8136abcbbbb0c07f0327803fb1ed9bdc41fa9dc6f417b949`), the HTTP adapter built from `4152f98566f7e1689e74985fc371851a558466ad` on the #29 tokenizer source, and #67's model files. Drafting off (`--no-draft --lookup 0 --window 1`) as in the control, FP16 KV, one request at a time, temperature 0, `--vram-reserve-mib 1536` so that the engine, which otherwise fills the card, stays under the GPU limit.

**Changed after the first long run:** the reserve is 2048 MiB. With 1536 the engine reached 19.22 GiB at 262,144 tokens, above the limit. That size had already failed on a wrong retrieval answer, so it was not repeated. No rule below changed.

**Limits, approved by the owner on 2026-12-22:** 19 GiB of GPU memory, 44 GiB of process memory without swap, at least 8 GiB of system memory available, 30 minutes per attempt, 4 hours in total, unattended. Every attempt is recorded, including failures.

**Numerical tolerance.** The engine answers #67's prompt token IDs with #67's answer IDs forced. For each of the 128 steps of a sequence, its 20 most likely tokens are compared with the control's CUDA run. The gates cover the 23 sequences (2,944 steps) that #67 also ran on the CPU:

- **Distribution (the frozen T2 gate):** mean KL over the top 20 plus rest at most 1.5 times #67's CUDA-against-CPU floor of 0.02449 nats, so at most **0.03673**.
- **Top token (replaces the frozen T1 gate):** the frozen gate allows no different top token where the control's lead is at least 0.5 nats, and llama.cpp's own two backends fail it at 31 of 2,659 positions, with leads up to 2.034 nats. The same factor of 1.5 gives at most **46** different positions, none with a lead above **3.051** nats. The frozen result is reported too.
- The 85,888-token sequence has no CPU floor. It is reported, not gated.

**Longest working context.** Sizes are tried from the largest down: 262,144, 204,800, 196,608, 131,072, 98,304, 65,536, 49,152, 32,768. A size works if it loads within the limits and all three retrieval questions of the frozen fixture are right, without and with prompt reuse, with the longest prompt filling at least 90% of it. The fixture's fourth question, which also adds three numbers, is reported but does not decide: #67 showed that this model gets it wrong at every size in llama.cpp too. There is no 96K minimum on this card.

**Qualified** means, for this exact setup: the HTTP checks (streamed text, separated reasoning, a tool call and its continuation, output and context limits, cancellation and a clean next request, stop and restart) all pass at the longest working context, and both numerical gates pass. Anything else is not qualified. The protocol's coding tasks are outside this ticket, so the result does not claim coding quality.
