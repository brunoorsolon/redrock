# E · Qwen4 references and cache behavior

[Roadmap](README.md#specifications) · [Original scope and criteria](https://github.com/brunoorsolon/redrock/blob/v1.2.0/docs/roadmap/E-qwen4.md)

The [Qwen4 launch guide](../QWEN4.md) covers the current recipe. Keep the [cache-control replay](../qualification/qwen4-cache-replay.md) for affected changes or concrete regressions. The [original HIP run](../qualification/qwen4-http.md) predates the opt-out and grid-rewind fixes.

| Work | Disposition |
| --- | --- |
| E1 | [#87 numerical repeat](../qualification/qwen4-rtx3080.md#numerical-rerun-87) renewed evidence only for the exact RTX 3080 inputs after the memory incident. |
| E2 | Mapping versus direct table reads is host-specific. The recorded mapping is not a comparative result. |
| E3 | [CUDA replay](../qualification/qwen4-z20-cache-measurement.md): the edited prompt matched fresh, but live append failed exact equivalence twice. Cause unresolved. HIP is unmeasured; no two-host pass. |
| E4 | Other device qualification is operator work. Matching compute capability is not matching hardware evidence. |
