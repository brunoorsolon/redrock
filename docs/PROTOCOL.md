# Redrock engine token protocol

This is the single-request stdin/stdout contract between the [HTTP adapter](../frontend/engine.hpp) and the [packaged engines](../README.md#choose-an-engine). For HTTP clients, see [Serve a model](../README.md#serve-a-model). Engine-specific flags are not interchangeable. Inkling's older `--serve-ik2` interface is a different protocol.

## Framing and startup

Start the selected engine with its explicitly prepared model inputs and `--serve`. Commands go to its stdin; replies arrive on stdout. Each message is one newline-terminated text line. Flush commands after writing. Read stdout continuously, keeping diagnostics on stderr separate; pipe backpressure can otherwise prevent completion or cancellation. There are no request IDs in this interface: send only one generation request at a time.

Before sending a request, wait for:

```text
INFO key=value key=value ...
READY <max_context> [stop [pause]]
```

`INFO` lines are optional metadata, with space-separated `key=value` fields; fields vary by engine. `READY` reports the context actually allocated, which may be smaller than requested. The optional literal `stop` advertises mid-request `STOP` support. Maya appends `pause` after `stop`; the adapter uses only `STOP`. Do not infer that capability from the context size or engine name. The adapter collects startup `INFO`, ignores other startup chatter, and treats `ERR`, `FATAL` or EOF before `READY` as startup failure. Use a bounded startup timeout appropriate to model loading (the retained HTTP adapter uses 3600 seconds).

## Requests

```text
GEN <max_new> [key=value ...] <id,id,...>
GENI <max_new> [key=value ...] image_pad=<id> <embeddings-file> <id,id,...>
```

`max_new` is a positive output-token limit. The final field is the complete prompt as comma-separated decimal token IDs, not raw text or just the newest turn. Tokenization, chat templates, tool-call formatting and detokenization belong to the caller. Match them to the loaded model. Keep the prompt and output budget within the actual context and engine-specific reserve; do not assume the requested context was allocated or that every engine clamps oversized requests identically.

The common sampling keys are `temperature`, `top_p`, `top_k`, `min_p` and `seed`. An absent or nonpositive temperature selects greedy decoding. Supported ranges and additional keys are engine-specific: for example, `strata` and `strata-poly` parse `penalty_last_n`, `penalty_repeat`, `penalty_freq` and `penalty_present`; the dedicated `strata-ik2` parser does not. `strata` also accepts `logit_bias=<id>:<bias>,...`; `strata-poly` does not. Unknown keys may be silently ignored, so acceptance of a request is not proof that every option took effect. See the parsers linked below before relying on an extension.

`cache_prompt=0` asks the engine to read the whole prompt without reusing a kept or pinned conversation, and to keep that request as the current conversation for later reuse. An absent or non-zero `cache_prompt` keeps normal reuse. Only `strata-poly-qwen4` follows this key, including when it runs [Inkling Mini mainline](INKLING_MINI_MAINLINE.md). In serial mode, the adapter sends it only to `strata-poly-qwen4` when the client asks for no reuse; other serial children do not receive the key. Opt-in BGEN uses the negotiated wire variant instead: Qwen4 receives `cache_prompt=0`, while the Strata and Poly BGEN variants reject `cache_prompt: false` with HTTP 501. See [serial and batch controls](BATCHING.md#serial-and-batch-controls).

`GENI` is an image-capable extension, not a universal requirement. In the retained `strata`/`strata-poly` path, the file contains encoded image embedding records (`SVE1`), not an image filename or URL; runs of `image_pad` tokens identify their positions in the prompt. The path must be accessible to the child and contain no whitespace; this field has no shell-quoting mechanism. Keep the file available through request completion. Image preparation and cache keys are implemented in the request handler. The Redrock Inkling Mini HIP path is text-only and rejects `GENI` with `ERR text_only`.

## Replies and completion

| Line | Meaning |
| --- | --- |
| `T <id>` | One generated token ID. Decode with the model's tokenizer; a token is not necessarily a complete text character. |
| `PP <done> <total> [<ms> <tok/s>]` | Prompt-processing progress. The adapter consumes the first two counts. |
| `RESUME <n>` | Number of prompt tokens reused before processing the remaining prompt. |
| `REUSED <n>` | Reuse information emitted by some engines after prompt processing. |
| `DONE <generated> <prompt> <prompt_ms> <decode_ms> <finish> [<drafts_accepted> <drafts_offered> <reused> ...]` | Terminal generation result. The first two fields are token counts; the next two are milliseconds. Trailing statistics vary by engine. |
| `ERR <message>` | Request refusal or failure; do not wait for a following `DONE`. Whether the process remains usable depends on the failure. |
| `FATAL <message>` | Fatal engine diagnostic; treat the session as failed, not as a successful completion. |
| `INFO ...` / `WARN ...` | Informational output, not generated tokens. |

Progress/reuse messages are optional; do not require them to occur on every request. The adapter ignores unknown informational lines (`OTHER`) and extra trailing `DONE` statistics. A direct client should likewise avoid assuming a fixed total field count or treating every stdout line as model text.

The recognized `finish` values are `stop` (normal stopping), `length` (output/context limit), `cancel` (cancellation) and `nonfinite` (numerical failure, not a successful answer). The adapter accepts the first five `DONE` fields and reads the three optional draft/reuse counters when present. EOF, a broken pipe or child death before a terminal reply is a failed request, never an implicit `DONE`. Bound waits and supervise/reap the child.

## Cancellation and shutdown

1. To cancel an active request, send and flush `STOP` on its own line. When `READY` advertised `stop`, the engine checks cancellation at its next supported execution boundary; it is not an immediate acknowledgement.
2. Continue draining stdout. Tokens already in flight can still arrive; discard unwanted answer tokens without stopping the read loop. Normally the request ends with `DONE ... cancel ...`; a completion racing with `STOP` may already have another finish reason. An error or child exit can also terminate the request.
3. Do not send the next `GEN` until the previous request has terminated. If `stop` was not advertised, expect the cancelled request to run to completion, or terminate the child under the consumer's shutdown policy.
4. Send `QUIT` to end the process. There is no required `QUIT` acknowledgement. Prefer cancelling/draining an active request first; do not assume every engine processes `QUIT` during generation. The retained adapter waits up to ten seconds, then kills and reaps a child that has not exited.

A consumer owns startup/request deadlines, process isolation and failure recovery. The protocol itself does not provide authentication or multiplexing; do not expose an untrusted command stream or arbitrary model/embedding paths directly to a remote caller.

## Engine-specific control extensions

These inherited commands are not a portable capability promise and are not exercised by the single-request fake-engine fixture. Do not probe arbitrary commands expecting a uniform error response: some engines ignore unsupported commands.

| Extension | Source and boundary |
| --- | --- |
| `SAVE <path>` / `RESTORE <path>` | `strata` disk sessions, between requests. Replies are `SAVED <tokens> <bytes> <ms>` or `RESTORED <tokens> <bytes> <ms>`, or `SERR <invalid\|storage\|memory\|io> <published 0\|1> <reason>`. These are not ordinary `DONE`/`ERR` replies; the published flag matters to storage recovery. See the disk-session handling in `generate.cpp` and [conversation_file.hpp](../include/strata/core/conversation_file.hpp) before use. |
| `VRAM [reserve_mib]` | `strata` and `strata-poly` expert-cache resizing between requests; success is `VRAM key=value ...`, refusal is `ERR ...`. This is not a model-switch command. |
| `BGEN`, `BGENI`, `BSTOP`, `BYIELD`, `BT`, `BDONE`, etc. | Engine-specific batch interfaces outside this single-request contract. See [retained variants, startup negotiation and event routing](BATCHING.md). HTTP serving uses the serial transport by default; `--parallel 2..8` opts in to a negotiated text BGEN transport. |

## Source and offline verification

- [Engine adapter](../frontend/engine.hpp): startup, line parsing, cancellation and process lifecycle.
- [Request handler](../frontend/strata_context.cpp): sampling-header construction, image records, token handling and HTTP boundary.
- [`strata` serve loop](../src/program/generate.cpp), [`strata-poly` parser/serve loop](../src/poly/main.cpp), [`strata-poly-qwen4` parser/serve loop](../third_party/polystrata-qwen4/src/poly/main.cpp), [`strata-ik2` parser/serve loop](../src/ik2/ik2_main.cu): engine-specific options and replies. Source capability is separate from release qualification.
- [Hy4 HIP](../src/hy4flash/run/hy4_serve.hip.h), [DeepSeek 1017](../src/dsv41/ds4_main.cpp) and [DeepSeek 1214](../third_party/strata-dsv41-1214/engine/src/dsv41/ds4_main.cpp): separate native implementations. On 1214 a serial prompt error ends with `ERR` alone. Do not assume a recoverable error leaves every engine synchronized; restart if framing is uncertain.
- [Maya Nano](../third_party/maya-nemochonk/src/nemochonk/nc_serve.cpp) uses one conversation and one terminal line per request: serial errors end at `ERR`, without upstream Maya’s extra `DONE`. [Hy4.1 GGUF](../third_party/strata-hy41-gguf/src/hy4flash/run/hy4_serve.hip.h) reserves one position, caps top-k at 64, rejects logit bias at the adapter and runs without session reuse. See the [launch contracts](NATIVE-GGUF.md).
- [Fake engine](../frontend/tests/fake-engine.py) and [adapter tests](../frontend/tests/engine_test.cpp): CPU-only examples covering startup, token/count parsing, cancellation/draining, backpressure, errors, child death and prompt-count mismatch. The test source includes a standalone C++ compilation command; place its binary outside the checkout. These checks do not prove real-model or GPU behavior.
