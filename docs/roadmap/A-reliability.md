# A · Continuous server reliability

[Roadmap](README.md#specifications) · [Original scope and criteria](https://github.com/brunoorsolon/redrock/blob/v1.2.0/docs/roadmap/A-reliability.md)

The [reliability campaign](https://github.com/brunoorsolon/redrock/pull/146) measured uninterrupted serving and recovery separately. A passing window does not erase a failed restart check.

| Work | Disposition |
| --- | --- |
| A1 | Retained the [mixed-turn workload](../../frontend/tests/mixed_turns.py) for protocol and process continuity checks. |
| A2 | Retained failure injection and [recovery checks](../../frontend/tests/test_soak_recovery.py). |
| A3 | [Corrected Qwen4 CUDA](../qualification/qwen4-rtx3080/soak.md#corrected-endurance-only): 80 cycles; independent restart passed. Numerical fidelity is separate. |
| A4 | [Hy4 HIP](../qualification/hy4-http/soak.md): 90 cycles; recovery failed the thread-count tolerance (35 → 27 versus ±4). The replacement replied. This does not establish a leak. |
| A5 | Optional grading was not run. Recurring endurance and grading belong to Kopernik. |
