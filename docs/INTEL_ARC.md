# Intel Arc and SYCL

The [SYCL source](../sycl/) is inherited from the [experimental Intel port](https://github.com/robertkarl/UnbiasedStrata/blob/9f75192287c2abf88c77da3b4b6f54ccee01db83/docs/INTEL_ARC.md). The root CMake option points here because it selects a separate project, not a Redrock backend. Redrock provides no SYCL bundle or supported Intel build recipe. See the [available targets](../README.md#choose-an-engine).
