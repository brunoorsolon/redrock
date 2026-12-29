# Remote expert cache

The native `--expert-cache-remote` option assigns some experts to a helper GPU. Unlike [layer splitting](MULTI_GPU.md), it does not divide the main graph into pipeline stages. It also does not start a second server or increase the number of simultaneous HTTP requests.

The [upstream experiment](https://github.com/robertkarl/UnbiasedStrata/blob/9f75192287c2abf88c77da3b4b6f54ccee01db83/docs/SECOND_GPU.md) documents the placement controls mentioned in `strata --help`. Redrock's [release bundles](../RELEASING.md#automated-validation-and-asset-builds) do not promise a tested multi-device configuration.
