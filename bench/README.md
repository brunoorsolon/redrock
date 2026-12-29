# Benchmark inputs and historical runs

This directory retains engine probes, test inputs and upstream measurements. Results under [hy4-performance](hy4-performance/README.md) and [inkling](inkling/README.md) are historical comparisons, not Redrock compatibility claims.

Redrock uses [the scoring harness](correctness/score.py) and [profile corpus](profile_corpus.json) in the [frozen comparison protocol](../docs/qualification/comparison-protocol.md). Preserve these inputs. Use [the offline numerical check](correctness/verify_references.py) for the recorded GPU and CPU distributions. The [historical benchmark drivers](https://github.com/brunoorsolon/redrock/tree/3b8dfcbf068cd2af910655c145af05402aacb85a/bench) are not part of Redrock validation. For current regression work, follow the [qualification policy](../docs/qualification/README.md).
