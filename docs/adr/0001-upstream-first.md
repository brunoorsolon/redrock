# Integrate upstream engines; leave model evaluation to the operator

**Accepted.** Redrock distributes existing Strata-family inference engines behind a reproducible build and headless API. We choose a small, maintainable integration over inventing a missing capability or qualifying every model on our desktops. This decision governs new work and roadmap selection, including older proposals that suggest otherwise.

## Before proposing work

1. Name the user-visible engine or adapter behavior. Check the [upstream register](../../UPSTREAM.md#official-upstreams) and the retained tree. Record the implementation revision, backend, known working artifact and companions, entry point and upstream evidence. Start with the upstream format and settings, not a preferred local quantization.
2. For a requested capability supported by a maintained Strata-family engine, default to integrating it. Prefer an existing path, then the smallest cohesive upstream import that covers the requested backends. Choose one implementation when it covers the contract. Keep necessary internal dependencies without promising every input format they can handle. Preserve offline builds, explicit selection, the headless interface, notices and rollback.
3. Standalone llama.cpp availability, an unmeasured speed advantage or lack of local model fit is not a reason to reject a Strata integration. When only standalone llama.cpp provides the capability, leave that route to Kopernik rather than wrapping it. If support is blocked, name the concrete compatibility, correctness, build or maintenance obstacle, the affected backend and what would resolve it.
4. If no compatible implementation exists, **record the gap and stop**. Say what would reopen it, such as a matching pack, supported backend or upstream patch. A new graph, kernel, codec, conversion scheme, cache algorithm or independent port needs a separate owner decision. Do not generate a research campaign, ask for a GPU window or file speculative implementation tickets by default.
5. Check the changed contract. Use the smallest relevant evidence: reproducible build, real adapter with fixtures, load and generation on an authorized compatible host, or targeted parity, cancellation and recovery checks as applicable. A demonstrated defect in shipped behavior is a reason for a bounded fix and regression, not a reason to redesign the engine. Check upstream for the fix first.

## Who owns the result?

The owner handles licensing and negotiations directly. Agents evaluate technical fit only. Treat licensing as settled for engineering across all upstreams, including RustingStrata and AnviLLM, even where older assessments listed it as a gate. Preserve provenance, attribution and packaged notices.

| Redrock | Kopernik and the operator |
|---|---|
| Package identity, source pins, backend compatibility, tokenizer and template handling, correct execution, protocol and process lifecycle | Installation and selection, machine admission, placement and offload tuning, context discovery, quantization comparisons, model grades, comparative performance and recurring endurance |
| Publish the exact artifact contract, supported arguments, limitations, verification evidence and any reproducer | Choose whether to test or use the configuration and feed reproducible engine defects back to Redrock |

RAM and CPU budgets are operator choices per launch, not fixed engine limits. Kopernik applies the selected budgets and checks whether the jobs can run together. Redrock exposes engine settings without prescribing a card split, thread count or number of simultaneous models.

A machine that cannot fit a model limits that measurement, not the integration. A successful upstream run does not verify a Redrock build. Use [precise status terms](../../CONTEXT.md) and preserve [release gates](../../RELEASING.md). The 96K coding minimum is not a packaging threshold. An unsupported Kopernik profile is a consumer gap, not an instruction to rebuild its benchmark suite here. Redrock remains usable without Kopernik.

Keep historical evidence and original verdicts, including negative results. Existing frozen checks still govern their claims. Before resuming a parked ticket, reconcile its scope with the [roadmap](../roadmap/README.md); neither a tracker label nor this decision grants execution or silently changes an approved mission.
