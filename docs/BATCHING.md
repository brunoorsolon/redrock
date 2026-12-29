# Native batches and HTTP requests

The [HTTP adapter](../frontend/strata_context.cpp) owns one active generation. A waiting client is not a second decoding slot. Do not send a second `GEN` until the previous request terminates. Use the [serial cancellation procedure](PROTOCOL.md#cancellation-and-shutdown) before reusing the stream.

Native `--batch` options in [Strata](../src/program/generate.cpp) refer to a separate, engine-specific command set. They do not enable concurrent HTTP generation. See [the isolation requirements](roadmap/G-concurrency.md) and [original batch protocol](https://github.com/robertkarl/UnbiasedStrata/blob/9f75192287c2abf88c77da3b4b6f54ccee01db83/docs/BATCHING.md).
