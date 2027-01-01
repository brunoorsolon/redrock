# Native batches and HTTP requests

The [HTTP adapter](../frontend/strata_context.cpp) defaults to one active generation. `--parallel 1` is the same: it uses the original `GEN` path, including the child's serial cache and drafting where supported. A waiting client is not a second decoding slot.

For concurrent text requests, start with the standalone command for your local engine and its existing inputs. Add `--parallel 4 --metrics` **before** the `--` that separates adapter and child arguments; leave model and context options in their original positions. Use matching adapter and child builds; the child must advertise one of the BGEN variants below. The opt-in range is 2–8, and `--metrics` is optional.

Supply the count once. `LLAMA_ARG_N_PARALLEL` does not select Redrock generation capacity; only the adapter command line does. Use that option, not child `--batch`, `--slots` or `--parallel`. BGEN mode refuses vision (`--mmproj`/`--mmproj-gpu`), `--batch-groups`, and batch speculation (`--batch-mtp` or an enabling `STRATA_BATCH_MTP`). Known non-BGEN packaged runners are rejected before launch; otherwise the wire handshake below decides support, not a model-name allowlist. A refused launch exits with a reason; the operator can explicitly relaunch with `--parallel 1`. Standalone operators and managing processes use the same command line and HTTP API.

## Serial and batch controls

| Setting | Default or `--parallel 1` | `--parallel 2` through `--parallel 8` |
| --- | --- | --- |
| Request path | `GEN` for text. A second request waits. | `BGEN` from the **first** request, even with no peers. No silent `GEN` fallback, mode switch or replay. |
| Prompt caching | The child retains its existing serial reuse behavior. On `strata-poly-qwen4`, send `"cache_prompt": false` to reread the prompt for that request; other serial children do not receive that control. | The Qwen4 wire variant accepts the same request control; Strata and Poly BGEN return HTTP 501 for `cache_prompt: false`. This is not a cache purge or a promise of cache isolation beyond the supported protocol. |
| Sampling | Existing `GEN` behavior is unchanged. | Only Qwen4 BGEN accepts `logit_bias` (including `false` to ban a token). Strata and Poly BGEN return HTTP 501 for nonempty bias. All three return HTTP 501 for `ignore_eos: true`: the child controls which tokens end generation and this wire has no override. Strata can apply repetition, frequency, and presence penalties during admission, but its continued batch decoder does not use penalty history. Use `--parallel 1` if you need those penalties throughout Strata generation. |
| Drafting | Use the engine's options after `--`, and only with supported inputs. For example, Strata uses `--mtp DIR --spec T` (`T >= 2`); Poly and Qwen4 have `--lookup N`, `--lookup 0` to disable lookup, and `--no-draft` to disable the draft block. | Serial draft settings are not a request for per-slot speculation. Per-slot drafting is not enabled by this adapter; batch-MTP controls are refused. Use `--parallel 1` to exercise the serial draft path. |

For stochastic Poly and Poly-Qwen4 BGEN requests, the adapter sends a fresh nonzero seed when the request uses the default seed or the native `seed: 0` sentinel. This resets the shared admission RNG before the first draw. Explicit nonzero seeds (other than the default sentinel) still pass through; the native slot seeds its continuation RNG from that request's wire seed. Greedy requests, Strata BGEN and serial `GEN` are unchanged.

BGEN can use different prefill, cache and decode paths, even at one active request. Placement and cache choices can also affect numerics. Do not assume equal tokens, faster individual responses, or improved aggregate throughput. The cached token count in OpenAI-style usage (`prompt_tokens_details.cached_tokens`) or native `/completion` timings (`cache_n`) is what the child reported, not a check of KV contents or numerical fidelity. Native timings can also carry `draft_n` and `draft_n_accepted` when the child reports drafts.

## HTTP capacity

On the loopback launch above (port 8080 in the [standalone example](../README.md#serve-a-model)), inspect the negotiation before increasing client concurrency:

```sh
url=http://127.0.0.1:8080
curl -fsS "$url/health"
curl -fsS "$url/props"
curl -fsS "$url/slots"
curl -fsS "$url/metrics"  # if enabled
```

If the adapter uses `--api-key`, send `Authorization: Bearer <key>` on the protected calls. Start at the reported `total_slots`, not `requested_slots`: e.g., a launch requesting four may admit two and report a smaller per-sequence context than requested. If the count is under two, the opt-in launch fails; choose another supported configuration or relaunch explicitly in serial mode.

- `GET /props`: `requested_slots` and `total_slots` are the configured and effective counts. `generation_mode` is `gen` or `bgen`. `context_per_slot` (also `default_generation_settings.n_ctx`) is the actual per-sequence context in tokens, not the requested context. The adapter keeps eight positions back for BGEN and clamps the generation budget to what remains after the prompt. `shared_context_tokens: null` means no separate aggregate token pool is reported. `shared_device_memory: true` warns that batch slots still compete for memory; the context limit is not a promise that every slot can reach it together.
- `GET /slots` (disable with `--no-slots`): effective zero-based slot IDs with `n_ctx` and `is_processing`. Processing includes prompt admission and cancellation drain, not just decode. An idle engine slot is not a promise of immediate HTTP admission: another prompt may be admitting, or a previous client may still hold a response permit.
- `GET /metrics` (enable with `--metrics`): `llamacpp:requests_processing` counts owned native slots; `llamacpp:requests_deferred` counts tasks deferred in the adapter queue awaiting admission, not refused clients or work that has not reached that queue. Metrics and slots are sampled on the task loop. No prompt text or request identity is exposed by slot monitoring.
- `/health` and `/v1/health` retain the existing public liveness shape, including `busy` (any processing slot) and `max_context`. Capacity and monitoring routes use the same API-key middleware as completions. Health and monitoring stop reporting usable capacity on detected transport loss; restart the adapter and child together.

Submit text requests to the same endpoints as in serial mode. Treat HTTP 503 with `admission is full` as backpressure: reduce concurrent submissions or retry that refused request with backoff. On child loss an already-open stream can fail after HTTP 200: handle its error event or a disconnect before the expected terminal event as failure, not a completed answer. Check the process and startup log; after the old child is gone, launch a fresh adapter/child pair and recheck `/props`. The adapter does not replay interrupted requests.

## Retained source and release coverage

The inventory starts at [v1.3.1 (`dba8f8d660a5faebef5fb3c2bc5518df2568160e`)](https://github.com/brunoorsolon/redrock/releases/tag/v1.3.1). Backend columns describe the [retained build targets](../ci/release_targets.py), not observed execution of their batch modes.

| Engine | Linux release targets | Native admission and decode; adapter boundary |
| --- | --- | --- |
| [`strata`](../src/program/generate.cpp) (0.1.45) | HIP gfx1101/gfx1201, CUDA sm86 | `--batch` allocates separate sessions, with the same context as the serial session, before `INFO batch_slots`. `BGEN` reads the prompt and first token, breaks the read into chunks when slots are already writing, and copies state to a slot. `BADM` says whether it continues; the verify window advances rows from active slots and reports `BT`/`BDONE`. The VRAM plan can reduce the count or disable it; `BSTOP` stops a slot, and `BYIELD` can yield a long prefill. |
| [`strata-poly`](../src/poly/main.cpp) (0.1.45) | HIP gfx1101/gfx1201, CUDA sm86 | `--batch` adds separate KV/state sequences. `BGEN` admits via sequence zero and `BADM`; the prompt hook can call `Engine::step` for other slots between prompt pieces. The step advances the active sequences together and emits `BT`/`BDONE`. `BYIELD` is ignored here. |
| [`strata-poly-qwen4`](../third_party/polystrata-qwen4/src/poly/main.cpp) (0.1.66, [import `84445bc7`](../UPSTREAM.md#qwen4-engine-import-issue-59)) | HIP gfx1201, CUDA sm86 | The `BGEN`/`BADM` family also steps other live slots during admission, adds optional `BCO`/co-read and extra control/wire extensions, and can refuse a KV growth step under aggregate VRAM pressure. Neither extra features nor per-slot drafts are part of the negotiation below. |
| [`strata-dsv41-1214`](../third_party/strata-dsv41-1214/engine/src/dsv41/ds4_main.cpp) | HIP gfx1101/gfx1201, CUDA sm86 | `--parallel`, `READY … multi=N`, `GEN rid=…`, tagged replies and `STOP <rid>`. Several admitted conversations can reach `Model::step_multi`; prompt-piece interleaving is optional. This is not a BGEN handshake, and the adapter refuses the engine's parallel option. |
| [`maya-nemochonk`](../third_party/maya-nemochonk/src/nemochonk/nc_serve.cpp) | HIP gfx1201, CUDA sm86 | A separate `READY … pause multi=N` / tagged-RID protocol. `multi_decode_phase` groups sequences for `step_batch` while the loop can admit other requests. `READY` identifies the slot ceiling, not eager allocation of every conversation's KV; the packaged adapter forwards only serial launch options. |
| [`strata-dsv41`](../src/dsv41/ds4_main.cpp), [`strata-ik2`](../src/ik2/ik2_main.cu), [`strata-hy4`](../src/hy4flash/run/hy4_serve.hip.h), [`strata-hy41-gguf`](../third_party/strata-hy41-gguf/src/hy4flash/run/hy4_serve.hip.h) | 1017: both HIP targets and sm86; Inkling/Hy4: gfx1201; Hy4.1: gfx1201/sm86 | Retained serve loops do not advertise concurrent admission and decode. A parked conversation or GPU prompt batching is not an active decode slot. |

Issue [#11](https://github.com/brunoorsolon/redrock/issues/11) pins [Strata `0ad1f3d2`](https://github.com/Niko1221/Strata/blob/0ad1f3d24c201765f14a0946cff9b4547b2c0daf/terminal/serve/server.py) and [PolyStrata `e70c9f36`](https://github.com/simplexai-labs/PolyStrata/blob/e70c9f36bfb0161372f28c87fa1de752ee29b059/terminal/serve/server.py): their servers take the effective capacity from startup `INFO batch_slots`, not `--batch`, and report reductions; Strata handles `READY multi=N` separately. The retained BGEN implementations already have the necessary multi-sequence steps. No upstream server, dependency update or inference algorithm is imported.

## Internal BGEN launch handshake

The adapter's opt-in takes 2–8 requested slots and appends `--batch N`. It refuses duplicate or conflicting child options. The child must send `INFO … context=C batch_slots=M …` before a newline-terminated `READY C stop batch=P`. Supported `P` values are `strata-bgen-v1`, `poly-bgen-v1`, and `poly-qwen4-bgen-v1`; these identify the child wire variant, not the model or executable filename. The marker is new in #176: older children still launch serially, but their unmarked startup records are not sufficient for opt-in.

The adapter accepts `2 <= M <= N` and requires both context reports to agree and leave room for a prompt token and an output token after the reserve. On success it records and logs both slot counts, including reductions. On missing capability, fewer than two slots, inconsistent or invalid records, an error, or exit before readiness, it refuses the opt-in launch. It does not silently restart serially. The default does not request batch capacity and does not infer opt-in from unsolicited metadata.

`C` is a limit **per sequence**, not the sum of all contexts or a shared token pool. Poly's advertised slot count is also bounded by its step row width. Separate sequences still draw from the same device memory, can displace the expert cache and can grow KV on demand; `M` slots at startup are not a guarantee that every slot can reach `C` simultaneously.

## Internal BGEN event routing

[#177](https://github.com/brunoorsolon/redrock/issues/177) follows the pinned Strata and PolyStrata servers: one untagged prompt admission at a time, with tagged `BT`/`BDONE` events for already-active slots interleaved anywhere in that admission. [`Engine`](../frontend/engine.hpp) binds an adapter request ID to one use of a slot in one child transport. All three retained variants use `BGEN <slot> <max_new> …`, with `RESUME`/`PP` for prompt progress (`REUSED` also on Strata) and `T` for the first token. Optional Qwen4 `TTRACE` diagnostics are not request events.

`DONE` describes the admission only. A matching `BADM <slot> 0` ends the request with those counters; `BADM <slot> 1` leaves it active until its `BDONE`, including when there are no intervening `BT` tokens. `BDONE` counts the first token but times only the slot decode. The adapter holds `T` until `DONE` and the matching `BADM` validate the admission, emits that first token once, and merges the admission and slot accounting at final completion. Strata can end a slot with `nonfinite`; Qwen4 can end one with `length` without a new token when KV cannot grow.

An explicit admission refusal ends just that admission. An ambiguous error, malformed record, event for a slot that is not decoding, or incomplete stream invalidates the batch transport and produces a failure for each outstanding owner. Retire that child before submitting again. Ownership relies on the negotiated child obeying wire order: it emits every admission record before `BADM`, and a slot's last event is `BDONE` (or `BADM 0`). `T` has no wire identity and `BT` only has a slot number. A child emitting stale records that fit a new admission or an already-rebound decoding slot cannot be disambiguated by this protocol.

The transport is exercised over real child pipes by [`engine_test`](../frontend/tests/engine_test.cpp); HTTP opts into it via `--parallel`.

## Controlled HTTP admission

[#178](https://github.com/brunoorsolon/redrock/issues/178) uses the existing HTTP task queue with one prompt admission at a time and routes continued tokens through the bound slot owners. It checks the context per sequence and uses the child's effective slot count, not the requested count. Each accepted HTTP completion holds a permit through response teardown. Extra clients receive HTTP 503; up to one effective-slot count of already accepted tasks can be deferred in FIFO order while admission is busy or disconnected slots are draining. Before parsing, accepted completion bodies are capped at the larger of 1 MiB or eight bytes per token of the negotiated context, subject to the HTTP library's own body limit. The library has already buffered the body at that point. This bounds admitted generation work, not the HTTP transport or device memory.

[`frontend/tests/batch_http.py`](../frontend/tests/batch_http.py) runs the public CLI and real loopback HTTP interface with the pinned vocabulary-only fixture and a fake child. Its failure tests use shortened timeouts available only with `STRATA_BUILD_TESTS=ON` and `STRATA_HTTP_BATCH_TEST=ON`, for the loopback fixture only. There is no model, device-capacity, or performance result.

[#179](https://github.com/brunoorsolon/redrock/issues/179) checks request-local prompt rendering, sampling options, stop strings and tool parsing for streamed and ordinary replies. Qwen4 BGEN honors `cache_prompt=false`; the other negotiated variants do not implement that key and refuse it for that request instead of silently reusing a prefix. A partial stop string that never matches is still returned as text.

## Cancellation and recovery

[#180](https://github.com/brunoorsolon/redrock/issues/180) removes queued work through the existing HTTP cancellation queue. An admitting request owns the untagged `STOP` exchange through matching `BADM` (or an explicit refusal). The adapter waits for `RESUME` before sending `STOP`: the retained Strata, PolyStrata and Qwen4 producers read `STOP` asynchronously and clear the flag before starting a request. If admission still reports `BADM 1`, or a client leaves during decode, the adapter sends `BSTOP <slot>` and waits for `BDONE` before releasing the slot. A text stop uses this same slot drain, hides later text, and counts the native tokens actually decoded. It is not necessary for `BDONE` to say `cancel`: the producer may have reached its natural end first.

The adapter matches the stop to the slot use, not just its number. The retained producers clear slot stop state when assigning a new request. An in-flight late stop is read before the next request for that slot on the same pipe, or handled in another request's prefill hook while the old slot is still bound or idle. No stop is sent on a replacement pipe. This follows the pinned upstream servers' stop-and-drain behavior without using `BYIELD`, speculative replay, or adding a scheduling policy.

Batch writes are bounded to 5 seconds. Admission has a 600-second no-progress limit (the upstream quarantine interval); validated prompt progress resets it. Slot decode and `BSTOP` drain have a 30-second limit outside admission, because a producer can legitimately prefill before stepping any peers. An interrupted owner additionally has a 600-second wall-clock deadline from the stop request: neither prompt progress nor subsequent admissions can hold it indefinitely. More tokens are not a substitute for its terminal event. Exceeding these bounds, a bad wire record, or child death invalidates the transport, fails unfinished work, and retires the owned child; the adapter exits nonzero after giving HTTP readers a bounded opportunity to receive those failures. Recovery is a fresh adapter/child launch, as for serial child loss, not an in-process restart or silent replay. If an OS-blocked child cannot be reaped even after `SIGKILL`, the adapter reports that condition; verify the old child is gone before restarting. These limits cannot distinguish a hung child from a calculation that remains silent beyond the admission limit. The controlled HTTP and pipe tests exercise the boundaries without model weights; there is no hardware result.

## Reproduce the controlled HTTP check

From the root of a clean checkout with the [build prerequisites](BUILD.md#prepare-explicitly) and the locked submodule prepared (`python3 tools/redrock.py prepare`), build the CPU adapter with the CI test switches. The early steps use the pinned submodule; no model download, service manager, or GPU is needed. Leave the build outside the checkout.

```sh
WORK=$(mktemp -d)
python3 tools/redrock.py qwen4-source --out "$WORK/adapter-source"
GGML_DIR="$WORK/adapter-source/llama.cpp"
BUILD="$WORK/build"
cmake -S . -B "$BUILD" -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_RUNTIME_OUTPUT_DIRECTORY="$BUILD/bin" -DSTRATA_GGML_DIR="$GGML_DIR" \
  -DSTRATA_PORTABLE=ON -DSTRATA_FRONTEND=ON -DSTRATA_BUILD_TESTS=ON -DSTRATA_HTTP_BATCH_TEST=ON \
  -DSTRATA_ENABLE_CUDA=OFF -DSTRATA_ENABLE_HIP=OFF \
  -DGGML_NATIVE=OFF -DGGML_CPU_KLEIDIAI=OFF -DGGML_OPENMP_FETCH=OFF \
  -DFETCHCONTENT_FULLY_DISCONNECTED=ON -DFETCHCONTENT_UPDATES_DISCONNECTED=ON
cmake --build "$BUILD" --parallel 4 --target unbiased-strata engine_test
"$BUILD/bin/engine_test" "$PWD/frontend/tests/fake-engine.py"
timeout 30 python3 -u frontend/tests/batch_http.py "$BUILD/bin/unbiased-strata" \
  "$GGML_DIR/models/ggml-vocab-qwen35.gguf"
```

This builds the adapter and pipe test, **not** the native GPU engines. The Python check uses the public `--engine`, `-m` and `--parallel` options with real HTTP clients and exact wire replays. For each of the three BGEN variants it checks a request made alone, a reduction from three requested slots to two at a reported context of 64, two distinct streams with continued tokens before either finishes, bounded overload, cancellation and drained slot reuse, and child death followed by a clean launch. The same suite exercises tool and usage isolation, unsupported negotiation, malformed wire and timeout handling, plus default and explicit single-slot `GEN` with reported reuse and drafts. These are protocol and process-lifecycle results, not native overlap, VRAM fit, cache fidelity, numerical parity, throughput, or model capability results. See [request isolation](roadmap/G-concurrency.md) for scope.
