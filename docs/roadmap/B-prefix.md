# B · Hy4 prefix reuse

[Roadmap](README.md#specifications) · [Original scope and criteria](https://github.com/brunoorsolon/redrock/blob/v1.2.0/docs/roadmap/B-prefix.md)

Redrock reuses exact extensions and rereads edits. Under [#156](https://github.com/brunoorsolon/redrock/pull/165), the guarded candidate reused 4,096 of 4,300 tokens but failed the frozen numerical gate on four of five rows. [The evidence](../qualification/hy4-rewind-result.md) shipped; the runtime change did not. The separate fresh-versus-CPU discrepancy remains unresolved.

| Work | Disposition |
| --- | --- |
| B1 | [CPU replay](../qualification/hy4-prefix-b1.md) quantified shared tokens, not measured savings. |
| B2 | [State audit](../qualification/hy4-prefix-b2.md) established no safe new restore position. |
| B3 | The original implementation proposal was retired. [Upstream analysis](../qualification/hy4-upstream-rewind.md) later reproduced a stale-row eligibility defect. |
| B4 | No performance result. Neither the original plan nor the later guarded experiment reached timing. |
