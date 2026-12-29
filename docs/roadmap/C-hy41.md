# C · Hy4.1 Flash

[Roadmap](README.md#specifications) · [Original scope and criteria](https://github.com/brunoorsolon/redrock/blob/v1.2.0/docs/roadmap/C-hy41.md)

[Decision](../qualification/hy41-decision.md): keep native Hy4 separate from the standalone llama.cpp Hy4.1 control. Revisit only with a compatible upstream loader and licensed inputs.

| Work | Disposition |
| --- | --- |
| C1 | [CPU feasibility](../qualification/hy41-c1.md) separated the GGUF control from the native artifact requirements. |
| C2 | [R9700 diagnostic](../qualification/hy41-c2.md) exercised load, text and streamed tool continuation. |
| C3 | [Standalone results](../qualification/hy41-c3.md): 36/36 graded results and a separate crash at 196,608 context. |
| C4 | [Native work stopped](https://github.com/brunoorsolon/redrock/issues/113#issuecomment-8141745702) at the licensed input gate. |
| C5 | [Recommendation and reconstruction](../qualification/hy41-decision.md) published in [#139](https://github.com/brunoorsolon/redrock/pull/139). |
