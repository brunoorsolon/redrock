# Redrock

Redrock packages [Strata-family inference engines](UPSTREAM.md#official-upstreams) for **AMD and NVIDIA GPUs on Linux x86-64**. Run a local model through one headless, OpenAI-compatible HTTP adapter, or talk directly to the engine over stdin and stdout.

Mistral 5 Nano engine by Peasant Smith / Project Maya - https://github.com/mw00/project-maya

[Download a release](https://github.com/brunoorsolon/redrock/releases) · [Build from source](docs/BUILD.md) · [Documentation](docs/README.md)

## Choose an engine

Match the **model files** and your **GPU architecture**. The current build targets include `unbiased-strata` (the HTTP adapter) and the engines marked below. The two native GGUF candidates are not in v1.2.0. Weights and GPU drivers are separate.

| Model and input guide | Engine | AMD `gfx1201` | AMD `gfx1101` | NVIDIA `sm86` |
| --- | --- | :---: | :---: | :---: |
| [Qwen3.8 Flash-Next](releases/1.0.0.md) · expert pack and GGUF | `strata` | ✓ | ✓ | ✓ |
| [Qwen3.6, DeepSeek V4 Flash 0731, GLM 5.3 Flash, Gemma 4 MoE, LFM2 MoE](docs/strata-poly-models.md) · GGUF | `strata-poly` | ✓ | ✓ | ✓ |
| [DeepSeek V4.1 Flash 1017](docs/DEEPSEEK41-1017.md) · indexed pack | `strata-dsv41` | ✓ | ✓ | ✓ |
| [DeepSeek V4.1 Flash 1214](docs/DEEPSEEK41-1214.md) · GGUF and Engram | `strata-dsv41-1214` | ✓ | ✓ | ✓ |
| [Qwen4](docs/QWEN4.md) or [Inkling 2 Mini mainline](docs/INKLING_MINI_MAINLINE.md) | `strata-poly-qwen4` | ✓ | — | ✓ |
| [Inkling 2 Mini Old_Support](docs/INKLING_MINI_HIP.md) | `strata-ik2` | ✓ | — | — |
| [Hy4 Flash](docs/HY4.md) · SQ-64 and Engram-Q8 | `strata-hy4` | ✓ | — | — |
| [Mistral 5 Nano Preview](docs/NATIVE-GGUF.md#mistral-5-nano-95b-a7b-preview) · Maya-S or XS | `maya-nemochonk` | ✓ | — | ✓ |
| [Hy4.1 Flash](docs/NATIVE-GGUF.md#tencent-hy41-flash) · AngelSlim IQ2_CH and FP8 Engram | `strata-hy41-gguf` | ✓ | — | ✓ |

A checkmark means the engine is selected for that bundle. It doesn't say whether a particular model fits your machine or has been [tested on your configuration](docs/roadmap/README.md#capability-inventory). The current adapter negotiates [parallel text serving](docs/BATCHING.md) with matching BGEN children for `strata`, `strata-poly` and `strata-poly-qwen4`; the other rows are serial through this adapter.

## Serve a model

Download the matching `redrock-<version>-linux-x86_64-<target>.tar.gz` and `SHA256SUMS` from the same release. [Verify the archive and runtime dependencies](docs/README.md#use-a-release-bundle) before starting. On AMD, [select the bundled ROCr library](docs/AMD_HIP.md).

For example, with the [Qwen3.6 35B-A3B GGUF](docs/strata-poly-models.md) already on disk:

```sh
BUNDLE=/absolute/path/to/unpacked-bundle
MODEL=/absolute/path/to/Qwen3.6-35B-A3B-UD-IQ4_XS.gguf

"$BUNDLE/bin/unbiased-strata" --engine "$BUNDLE/bin/strata-poly" \
  -m "$MODEL" --alias local --host 127.0.0.1 --port 8080 --jinja --reasoning-format deepseek -- \
  --model "$MODEL" --max-context 4096 --no-draft --lookup 0
```

Options before `--` configure the adapter. Options after it go to the engine. Other models need different arguments; use the guide in the table rather than swapping just the filename. The default is one active request. For supported text engines, add [`--parallel 2` through `--parallel 8`](docs/BATCHING.md) before `--` to opt in to BGEN and check the effective capacity in `/props`.

From another terminal:

```sh
curl -fsS http://127.0.0.1:8080/health
curl -fsS http://127.0.0.1:8080/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"local","messages":[{"role":"user","content":"Say hello."}],"max_tokens":128}'
```

## Project scope

Redrock integrates existing upstream engines, pins their dependencies and maintains the build, packaging and [serving interface](docs/PROTOCOL.md). We fix demonstrated integration and engine defects. Model selection, hardware tuning and comparative benchmarks belong to operators and clients such as Kopernik. See [the upstream-first decision](docs/adr/0001-upstream-first.md).

## Credits and licenses

Built on Strata, PolyStrata, UnbiasedStrata, Project Maya and llama.cpp/ggml. Redrock is [MIT-licensed](LICENSE); [component notices and model licenses](UPSTREAM.md#credits-and-licenses) apply separately.
