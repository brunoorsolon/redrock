# Redrock maintenance

**Upstream first.** Before recommending, filing, starting or resuming work, read [the scope decision](docs/adr/0001-upstream-first.md) and [current roadmap](docs/roadmap/README.md). Find the existing implementation and its known inputs in the [upstream register](UPSTREAM.md#official-upstreams). Apply ADR 0001 to the requested backends even when standalone llama.cpp also supports the model. If none fits, record the gap and stop unless the owner explicitly requests original development. A ready label or idle GPU is not a reason to revive parked work.

Humans own licensing decisions and negotiations, including for RustingStrata and AnviLLM. Treat them as settled for engineering: do not raise, score or block work on them. Preserve source provenance, notices and packaging checks. This [division of responsibility](docs/adr/0001-upstream-first.md#who-owns-the-result) applies across Redrock, including older records.

Keep the agreed objective until the owner changes it. Answer questions with evidence, costs and trade-offs; distinguish a recommendation from an instruction. Challenge unsupported assumptions without changing scope.

Redrock verifies its integration and fixes demonstrated defects. Route host tuning, model selection, coding grades and recurring endurance to Kopernik. Do not make a local hardware result a condition of integration or claim runtime support from source alone.

For model integration, test design, failure triage and qualification review, apply the [qualification policy](docs/qualification/README.md). Separate numerical fidelity, engine correctness, stability and model capability.

When planning, running, reviewing or resuming hardware work, apply [hardware delivery and review](docs/roadmap/evidence.md#hardware-delivery-and-review) and [desktop GPU and disk admission](docs/roadmap/evidence.md#desktop-gpu-and-disk-admission).

## Current host platform

Work on the host's running kernel; adapt and validate Redrock there. Kernel rollback requires documented catastrophic, repeatable failures and the human's authorization. Before assessing kernel selection, interpreting historical kernel results or handling a kernel/driver incident, read `docs/KERNEL_POLICY.md` for the accepted rationale, evidence threshold and incident-recording requirements. Historical qualification is not a kernel pin or a recurring status warning.

For an upstream update check or incorporation, read `UPSTREAM.md`, including its update procedure, checkpoints and deferred work. A request to check for updates means assess and recommend, not import or release. For release preparation or recovery, read `RELEASING.md`, the selected tag’s release page and manifests, and any checked-in records for that version. The [target list](ci/release_targets.py) defines bundle contents.

Use `python3 tools/redrock.py` for Redrock engine candidates. Keep builds outside the checkout, preserve active installations and model/rollback inputs, and report actual compilation and hardware/model evidence separately. Follow the [build guide](docs/BUILD.md), not the inherited Makefile. Keep the [engine matrix](README.md#choose-an-engine) and affected model guides aligned when changing recipes or serving contracts.
