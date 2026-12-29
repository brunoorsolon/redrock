# Layer splitting is not request batching

The `--layer-split` option in [Strata](../src/program/generate.cpp) partitions one model across visible devices. Pipeline windows can overlap work on different stages of that model. Neither option isolates multiple clients. [Remote expert caches](SECOND_GPU.md) are another placement strategy, not an extra HTTP slot.

Redrock builds one backend and architecture per candidate. The [single-device evidence](roadmap/README.md#capability-inventory) does not qualify split execution or mixed-vendor placement. For native flags cited in help, see the [original layer-split reference](https://github.com/robertkarl/UnbiasedStrata/blob/9f75192287c2abf88c77da3b4b6f54ccee01db83/docs/MULTI_GPU.md).
