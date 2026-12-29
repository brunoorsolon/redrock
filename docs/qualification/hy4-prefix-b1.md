# Hy4 edited prompts: B1 CPU evidence (#115)

[Roadmap B](../roadmap/B-prefix.md) · [Decision spec #96](https://github.com/brunoorsolon/redrock/issues/96) · [Replay](hy4-prefix-b1/replay.py)

**Opportunity only.** The [B2 state audit](hy4-prefix-b2.md) found no verified safe new restore position. Two fixture renderers kept more than 24K IDs after a late coding edit or corrected tool result. A controlled late edit in real Hy4 IDs kept 8,191 IDs. This is enough to investigate a safe boundary, not a workload estimate or a claim that those positions can be recovered. An early tool or system change can erase most of the opportunity; the actual Hy4 template/tokenizer still needs to render the fictional conversations before their counts can be attributed to Hy4.

## Evidence boundaries

- **Fictional coding conversations, fixture vocabulary.** New CairnCalendar and LanternQueue cases include repository context, tool definitions, assistant calls, tool results, attempted edits/tests and repeated system messages. The long calendar tool result is a generated source listing (320 provider adapters); it is deliberately large, not a claim about normal request frequency or production occupancy. The actual CPU adapter rendered and tokenized each request. All 18 ID lists matched the `GEN` line sent to the fake child exactly, including order and special IDs; HTTP prompt totals matched too. Both templates used the same vocabulary-only Qwen3.5 GGUF. The Redrock Qwen4 test template preserves mid-history system placement; the pinned Tencent **Hy3** template hoists system content. Hy3 here is a template sensitivity control, **not** Hy4 and not an independent vocabulary. An initial run with the Qwen3 test template rejected a repeated mid-history system message, so it was not used for counts. No private transcript was used.
- **Real Hy4 IDs, controlled edits.** Published [#32 rendered IDs](hy4-hip-control/references) come from the Hy4 GGUF control, not Qwen or a mock vocabulary. [#40](hy4-native-candidate.md#native-numerical-controls) documents the same vocabulary strings by ID and uses #32's coding IDs and 528/2,064-token boundary slices as forced inputs in the native pack. That is valid native token-space evidence, not proof of native re-rendering. Here the exact slices/edits are computed from the public IDs (new constructed comparisons, not historical requests). None of these CPU replays ran an engine graph.
- **Missing native metadata on z20.** Local model/cache directories, prepared candidates/dependencies and Redrock fixtures contained no Hy4 pack or exported tokenizer/template matching the [#42 pins](hy4-http/identity.json#L52-L63). The older [published conversation oracle](https://github.com/brunoorsolon/redrock/blob/3b8dfcbf068cd2af910655c145af05402aacb85a/bench/hy4-performance/conversation_oracle.py) supplies a method but needs a tokenizer and adapter; its summaries aren't replayable prompt-ID lists. Neither test fixture vocabulary nor published ID sequences can tokenize arbitrary new text. No artifacts were fetched. A future CPU render can use an already-authorized verified local pack with the same adapter plus fake child (see below); this gap is not a GPU prerequisite.

## What the counts mean

`R` is the prior **forwarded** extent (`fwd`, exclusive), not emitted token count or a guarantee that every past state row is restorable. `N` is the incoming prompt length and `L` the exact longest common prefix of the resident IDs and incoming IDs. The first differing index is zero-based; when no ID differs before an input ends, the script reports which sequence ends there. For each fictional pair, model a one-token capped reply to the named predecessor, so `R` is that prompt's length: on the non-drafting Hy4 path the last emitted token (cap, EOG or canceled decode) is not forwarded. These are pairwise comparisons against the named predecessor, not a claim of cache history during the fake HTTP session.

For text-only, single-session, no-draft `--session-reuse 1`, stock Hy4 predicts `S = R` only if `0 < R < N` and `L == R`; otherwise `S = 0`. A fresh process reads `N`; predicted stock reads `N − S`. The **additional ceiling** for a restore followed by at least one input position to compute logits is `min(L, N − 1) − S`. It is not a count of retained rows, safe checkpoints, or actual saved work. Safe **new** recovery is **unproven in every row**; consequently none is credited. Hy4 device reuse was **not observed** for any new case; the mock actually reported zero cached tokens in all 18 requests, without an implemented reuse policy.

### Fictional coding pairs

Each cell is `R / N / L / extra ceiling`; here `L` is also the first differing index except for the fresh seeds (no resident). Predicted stock reuse is zero in every row, so predicted stock read equals the fresh baseline `N`. The JSONL records both differing IDs for every mismatch as well as exact input digests.

| Request (predecessor) | Qwen4 test renderer / fixture vocabulary | Hy3 renderer / same fixture vocabulary |
|---|---:|---:|
| Calendar inspection (fresh) | 0 / 24,027 / 0 / 0 | 0 / 24,195 / 0 / 0 |
| Calendar test result (inspection) | 24,027 / 24,153 / 24,022 / 24,022 | 24,195 / 24,380 / 32 / 32 |
| Calendar tail instruction edit (test result) | 24,153 / 24,155 / 24,139 / 24,139 | 24,380 / 24,382 / 24,358 / 24,358 |
| Calendar corrected tool result (test result) | 24,153 / 24,153 / 24,123 / 24,123 | 24,380 / 24,380 / 24,328 / 24,328 |
| Calendar drop recent history (test result) | 24,153 / 24,027 / 24,022 / 24,022 | 24,380 / 24,195 / 32 / 32 |
| Calendar tool-schema edit (test result) | 24,153 / 24,150 / 67 / 67 | 24,380 / 24,377 / 111 / 111 |
| Calendar repeated-system edit (test result) | 24,153 / 24,145 / 24,030 / 24,030 | 24,380 / 24,372 / 38 / 38 |
| Queue patch result (fresh) | 0 / 376 / 0 / 0 | 0 / 603 / 0 / 0 |
| Queue early requirement edit (patch result) | 376 / 375 / 187 / 187 | 603 / 602 / 306 / 306 |

Appending messages after a tool response is not necessarily a token extension: the previous assistant generation framing differs even in the fixture lane where it diverges close to the tail. Changing the repeated system prompt changes an early part of the Hy3 rendering. Do not select a rewind point from message structure, text equality or a requested cache flag.

### Exact Hy4-ID controls

Fresh read = `N`. The 4,096 chunk matches the historical #42 setting; edits at positions 511/512 and 7679/7680 straddle a 512-position distance from the start or end respectively, and 4095–4097 straddle a prefill boundary and four-ID pooled group. The test only measures IDs; it does not simulate ring or pool contents.

| Control | R | N | L / first difference or end | Stock reuse / read (predicted) | Extra ceiling |
|---|---:|---:|---|---:|---:|
| Exact extension of coding IDs | 57 | 58 | 57 / resident ends | 57 / 1 | 0 |
| Switch from coding to tool-shaped prompt | 57 | 77 | 17 / 15434 → 3681 | 0 / 77 | 17 |
| Equal IDs and length | 8,192 | 8,192 | 8,192 / both end | 0 / 8,192 | 8,191 |
| Incoming is an exact shorter prefix | 8,192 | 8,176 | 8,176 / incoming ends | 0 / 8,176 | 8,175 |
| Edit at 511 | 8,192 | 8,192 | 511 / 54593 → 2 | 0 / 8,192 | 511 |
| Edit at 512 | 8,192 | 8,192 | 512 / 26 → 2 | 0 / 8,192 | 512 |
| Edit at 4095 | 8,192 | 8,192 | 4095 / 13 → 2 | 0 / 8,192 | 4,095 |
| Edit at 4096 | 8,192 | 8,192 | 4096 / 4507 → 2 | 0 / 8,192 | 4,096 |
| Edit at 4097 | 8,192 | 8,192 | 4097 / 4239 → 2 | 0 / 8,192 | 4,097 |
| Edit at 7679 | 8,192 | 8,192 | 7679 / 356 → 2 | 0 / 8,192 | 7,679 |
| Edit at 7680 | 8,192 | 8,192 | 7680 / 14108 → 2 | 0 / 8,192 | 7,680 |
| Edit at 8191 | 8,192 | 8,192 | 8191 / 1728 → 2 | 0 / 8,192 | 8,191 |

### Historical device facts, not new measurements

| R9700 record (#42) | Incoming IDs | Actual reused / read | Prefix evidence |
|---|---:|---:|---|
| [Threaded extension](hy4-http.md#http-interface-restart-and-storage) | 40,020 | 40,003 / 17 | `RESUME`/terminal reuse establishes an exact resident extension of 40,003 IDs under the stock rule; actual ID values not in the ledger. |
| [Cache-requested 262,144-context ledger](report-cards/hy4-redrock-hip/attempts.json#L16057-L16154) | 260,067 for first replay; 260,068 for the next altered retrieval | 0 / 260,067; 0 / 260,068 respectively | Prompt counts and distinct digests are retained for altered requests. From the previous 260,067-ID prompt plus 7 emitted tokens ending `stop`, stock non-drafting source predicts resident extent 260,073 if no reset intervened. Exact divergent index and recoverable extent are not measured by the counters or digests. |

Read counts above are `N − actual reused`. The extension is not a restoration; #42's compared llama.cpp timing uses a different full configuration. No wall-time extrapolation or production savings estimate.

## Questions carried into B2

- The [Hy4 serve loop](../../src/hy4flash/run/hy4_serve.hip.h#L367-L417) resets its logical extent on prefill cancellation and discards prefetched Engram work. During decode it emits before testing stop/cancel/limit, then forwards and commits; cancellation does not uniformly imply an empty raw cache. Unless state and ownership can be established, require fresh fallback and a clean next request. The [adapter](../../frontend/strata_context.cpp#L511) forwards `cache_prompt=0` only to Qwen4; a clean process is the reliable Hy4 cold control. Use native `RESUME`/`DONE` counts; [`PP`](../PROTOCOL.md) reports absolute positions, not reread count.
- [Runner](../../src/hy4flash/run/hy4_graph.hip.h) writes sliding KV into a ring of `align16(512 + Tc)` rows, not a full copy for every logical prefix; older needed rows can be overwritten, and being near the tail does not prove validity. Sparse state includes per-position `iv/ig` and four-position pooled keys; check partial groups and chronological sparse KV across rewind. [Engram](../../src/hy4flash/run/hy4_engram.cpp#L151-L177) uses current and prior IDs (up to two back); verify correct prefix context and invalidate stale prefetched suffix work. The [shared conversation cache](../../include/strata/core/conversation_cache.hpp) supplies identity/ownership, invalidation, shape and retention lessons, not a verified Hy4 state image. No cross-client or persistent caching.
- The CPU audit did not establish native equivalence. If a compatible upstream solution warrants revisiting this, re-render with the native Hy4 metadata, then exercise exact continuation, edits, shorter/A-B-A/evicted histories, changed rendering, prefill/decode cancellation and clean follow-ups. For any proposed safe boundary, require matched greedy fresh vs original history with the same IDs and verified token counters and output IDs/finish; separate a matched forced split **without restore** from the restore lane. The [#108 Qwen4 control](https://github.com/brunoorsolon/redrock/issues/108#issuecomment-8132724470) found prefill geometry alone could reproduce its edit divergence; [#99's Qwen4 append](https://github.com/brunoorsolon/redrock/issues/99#issuecomment-8150946005) showed the warm answer could be more useful despite failed exact equivalence. Neither establishes Hy4 behavior. An unresolved divergence cannot authorize restoration; a wrong answer in both paths is not by itself a cache defect. Only separately authorized R9700 execution can establish actual Hy4 HIP recovery and benefit. Stop if exact fresh-equivalence or useful safe depth cannot be demonstrated.

| [Qualification question](README.md) | B1 result |
|---|---|
| Numerical fidelity | Unproven; no same-weight logits/operators run. |
| Engine and protocol correctness | Pass for CPU fixture rendering → exact fake `GEN` ID capture and token-count agreement. Real Hy4 adapter rendering of these conversations, device state equivalence and safe rollback unproven. |
| Operational stability | Not measured; finite CPU captures, no engine endurance/restart. |
| Model capability | Not measured; scripted replies, no capability score or grade. |

## Reproduce offline

From the repository root on z20, with Python 3 and the locally prepared **unpatched** llama.cpp pin `db1f382bb25f9cc481893105dbead09c86a52f01`, build only the [CPU adapter](hy4-http.md#repeat) out of tree. `dep` is that source path; `scratch` is a new scratch directory. The vocabulary fixture SHA-256 is `63ed952ff338996cf0bdf24a7b10015124273f75c6dc9bb427356aa3f67ec62c`; templates are the Redrock [Qwen4 fixture](../../frontend/tests/data/qwen4-chat-template.jinja) and `models/templates/tencent-Hy3.jinja` from that pinned dependency.

```bash
cmake -S . -B "$scratch/adapter" -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DSTRATA_FRONTEND=ON -DSTRATA_ENABLE_CUDA=OFF -DSTRATA_ENABLE_HIP=OFF \
  -DSTRATA_GGML_DIR="$dep"
cmake --build "$scratch/adapter" -j 10 --target unbiased-strata
replay=docs/qualification/hy4-prefix-b1/replay.py
python3 -B "$replay" public-ids --out "$scratch/public-ids" > "$scratch/public.jsonl"

for lane in qwen4 hy3; do (
  set -eu
  if [ "$lane" = qwen4 ]; then tpl="$PWD/frontend/tests/data/qwen4-chat-template.jinja"
  else tpl="$dep/models/templates/tencent-Hy3.jinja"; fi
  : > "$scratch/$lane.gen"
  FAKE_GEN_FILE="$scratch/$lane.gen" FAKE_CONTEXT=98304 FAKE_TOKENS=9707,9707 \
    "$scratch/adapter/unbiased-strata" -m "$dep/models/ggml-vocab-qwen35.gguf" \
    --engine "$PWD/frontend/tests/fake-engine.py" --jinja --chat-template-file "$tpl" \
    --host 127.0.0.1 --port 19315 --alias b1 > "$scratch/$lane.log" 2>&1 &
  pid=$!
  trap 'kill "$pid" 2>/dev/null || true; wait "$pid" || true' EXIT
  for i in {1..50}; do
    if curl -fsS http://127.0.0.1:19315/health >/dev/null 2>&1; then break; fi
    kill -0 "$pid"; sleep 0.1
  done
  python3 -B "$replay" chat http://127.0.0.1:19315 "$scratch/$lane.gen" \
    --lane fixture-vocab --out "$scratch/$lane" > "$scratch/$lane.jsonl"
) || exit; done
sha256sum "$scratch/"{public,qwen4,hy3}.jsonl
```

Expected SHA-256: `public` `be1c3344a210b44ee370d267a332160912d2ef82a60e4764bd53b181a2c67959`, `qwen4` `59304bc3fd84ab531c1ceaf0d33f4bc17b62c87609dd93b3c1f3ea85ccef2a22`, `hy3` `e593df67f798e3457ed5823daf199301771d795b2326aa82218403a3dd78f38c`. JSONL gives a compact summary and SHA-256 over each compact JSON ID array. `--out` preserves exact inputs and arrays (plus rendered text for chats); the script also captures and cross-checks the IDs in the fake child's log. No engine build, download, model execution or active-installation change is needed for these results.

For a future **native-metadata** CPU check, use a verified local #42 Hy4 pack as `-m`, keep the fake child (no HIP engine), leave out `--chat-template-file` to load the pack's own template, and select `--lane hy4-metadata`. Verify the pack/metadata/served template against the [identity record](hy4-http/identity.json) before attributing the result to Hy4; the replay's adapter-reported architecture and vocabulary size are only a sanity check. Reuse an ordinary non-stop Hy4 token twice as `FAKE_TOKENS` (e.g. `15434,15434`) so the fake child's one-token cap still models a length stop. Retain any rendering rejection or ID mismatch unchanged rather than substituting a fixture count. This arm was not run.
