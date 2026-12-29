# Native Strata diagnostics

Start with the [engine matrix](../README.md#choose-an-engine) and the [release runtime](README.md#use-a-release-bundle). The native help text includes options inherited from upstream. It is not a list of adapter or package features.

- **Startup:** keep the engine and matching adapter together. Check the vocabulary, template, pack and companion files against the model guide. If startup fails before `READY`, inspect stderr and the [protocol](PROTOCOL.md#framing-and-startup), not just the HTTP status.
- **File tier I/O:** an expert pack, its mapped weights and a cache are different resources. A memory setting for one component is not a total host or device limit. A result from another storage configuration is not a safe default.
- **Timing:** `STRATA_DECODE_TIMING=1` is an engine diagnostic, not end-to-end HTTP latency. Compare the same inputs, placement, context, prompt reuse and backend before attributing a change to the engine.

The [archived implementation notes](https://github.com/robertkarl/UnbiasedStrata/blob/9f75192287c2abf88c77da3b4b6f54ccee01db83/docs/DETAILS.md) explain older kernel and tuning flags referenced by native help. The upstream installer, control panel and startup tasks are not part of Redrock.
