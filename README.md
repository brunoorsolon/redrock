# Redrock

Contents: [Status](#status-and-targets) · [Roadmap and specifications](docs/roadmap/README.md) · [Releases](#releases-and-updates) · [Preparation](#prepare-explicitly) · [Build](#build-a-new-candidate) · [Serving](#serving-boundary) · [Conversion](#optional-model-preparation) · [Checks](#checks-and-next-qualification) · [Credits](#credits-and-licenses).

**A minimal, reproducible Strata-family inference-engine distribution for AMD and NVIDIA.** Redrock adapts existing engines; it does not claim to have invented them. It is independent of any model manager or serving consumer, and is not a chat application.

[Upstream first](docs/adr/0001-upstream-first.md): integrate existing implementations and fix demonstrated defects. Kopernik handles machine-specific evaluation and model selection. [Availability](docs/roadmap/README.md#capability-inventory) is distinct from a measured result on one machine.

Redrock imports the [UnbiasedStrata](https://github.com/robertkarl/UnbiasedStrata) engine source, retains its headless adapter and adds an explicit preparation/build/package entry point. Its bounded downstream engine repair is documented in [UPSTREAM.md](UPSTREAM.md#redrock-engine-fixes). It does not include an installer, a UI, a model download or an active-installation switch.

## Status and targets

**Redrock 1.0.0 retains its accepted Qwen3.8-Flash-Next IQ2_XS/R9700 baseline at 128K with MTP OFF and ON. Inkling 2 Mini now has a separately qualified single-request, text-only R9700/HIP configuration at 8192 context.** [The Inkling qualification record](docs/INKLING_MINI_HIP.md) preserves the exact engine/adapter/model/runtime pair, real API proof, numerical checks and measurements. The exact engine/adapter pair and repaired ROCr completed attended functional checks and independent review PASS. [Release notes](releases/1.0.0.md) and [the immutable input manifest](releases/1.0.0.json) define the support boundary; published tags and assets are tracked on the [release page](https://github.com/brunoorsolon/redrock/releases/tag/v1.0.0). Stable does not mean general AMD/Linux compatibility. A known thinking-disabled model failure and thinking-trace nondeterminism remain explicit accepted limitations. The release notes preserve historical platform evidence; [the host kernel policy](docs/KERNEL_POLICY.md) targets the running platform, not an indefinite kernel freeze. Managed installation/serving integration still needs separate checks. Upstream measurements and inherited model-support claims are not Redrock qualification evidence.

| Separate target | Explicit selection | Redrock qualification |
| --- | --- | --- |
| Radeon AI PRO R9700 | HIP, `gfx1201` | Exact [1.0.0 Qwen baseline](releases/1.0.0.md) and separately qualified [Inkling Mini/8192](docs/INKLING_MINI_HIP.md). [Qwen4-35B-A3B IQ3_XXS](docs/qualification/qwen4-http.md) and [Hy4-Flash SQ-64/Engram-Q8](docs/qualification/hy4-http.md) each met the 96K coding minimum through `unbiased-strata`, one text request at a time, drafting off. See the [reconstruction and llama.cpp comparison](docs/qualification/r9700-coding.md). |
| Radeon RX 7700 XT | HIP, `gfx1101` | Unqualified; independent build and model checks required |
| NVIDIA RTX 3080, 20 GB | CUDA, `86`, `strata-poly-qwen4` | [Qwen4-35B-A3B IQ3_XXS qualified at 131,072 context](docs/qualification/qwen4-rtx3080.md): one request at a time, temperature 0, drafting off. No coding-quality claim; see the record's host memory-read caveat. |
| NVIDIA RTX A3000 | CUDA, `86` | Unqualified; the RTX 3080 result does not carry over. Confirm the actual device's compute capability before building |

The entry point accepts only these Linux x86-64 targets, one backend and one architecture per candidate. It builds `strata` (the Flash-Next pack-based engine), [`strata-poly` (the GGUF-based engine)](docs/strata-poly-models.md), [Qwen4](UPSTREAM.md#qwen4-engine-build-issue-62) as `strata-poly-qwen4` on HIP `gfx1201` or CUDA `86`, and separately selects `strata-ik2` (Inkling Mini) or [`strata-hy4`](docs/HY4.md#r9700hip-native-candidate) on HIP `gfx1201`. [`strata-dsv41`](docs/DEEPSEEK41-1017.md) selects the retained DeepSeek V4.1 Flash 1017 text path on HIP `gfx1201`/`gfx1101` or CUDA `86`. For 1214 on the same targets, select [`strata-dsv41-1214`](docs/DEEPSEEK41-1214.md). The table covers the recorded configurations only; fresh builds still start unqualified. Other inherited engines, tests and tools remain in source but are not part of this bootstrap package. Mixed-vendor multi-GPU execution is outside this milestone.

## Releases and updates

[RELEASING.md](RELEASING.md) defines versioning, evidence gates, dependency preservation and immutable publication. For the next release, choose the [Linux binary bundle](RELEASING.md#automated-validation-and-asset-builds) for HIP `gfx1201` (seven engines), HIP `gfx1101` (four), or CUDA `sm86` (five). Each includes a matching headless adapter, not model weights or GPU drivers. Fresh builds are unqualified until the exact payloads are verified. Existing/default installations remain separate from release publication.

For “check whether there are updates worth incorporating,” follow [the repeatable upstream procedure](UPSTREAM.md#repeatable-update-procedure). The [official register](UPSTREAM.md#official-upstreams) covers UnbiasedStrata, Strata, PolyStrata, Project Maya and strata-rdna4, separately from llama.cpp and platform dependencies. [redrock.lock.json](redrock.lock.json) distinguishes imported pins, comparison heads and reviewed-through bookmarks; deferred work stays in UPSTREAM.md. Checking recommends work without automatically importing, releasing or activating it.

## Prepare explicitly

Prerequisites must already exist: Git, Python 3.11+, CMake 3.24+, a C/C++20 toolchain, a build tool supported by CMake (normally Make), and the selected vendor's development toolkit. CUDA needs `nvcc`, CUDA runtime/cuBLAS development libraries and a host compiler accepted by that toolkit. HIP needs ROCm's `clang++` with CMake HIP support, HIP development files, hipBLAS and rocBLAS (plus their runtime kernel data); hipBLASLt is an optional inherited capability, not a qualification claim. The selected toolkit must support the requested architecture. Redrock installs none of these prerequisites and does not select a replacement toolkit. The 1.0.0 R9700 baseline requires its [repaired ROCr and exact runtime closure](releases/1.0.0.md#repaired-rocr); stock ROCr was insufficient for its selected-render-only isolation on this host. See each qualification record for the runtime and isolation it actually used.

```sh
git clone https://github.com/brunoorsolon/redrock.git
cd redrock
# Check out the reviewed Redrock commit before preparation.
python3 tools/redrock.py prepare
python3 tools/redrock.py check
```

`prepare` initializes the submodule at the committed gitlink, never at a branch head. It verifies the gitlink against [redrock.lock.json](redrock.lock.json) and refuses an existing checkout at another revision or with local changes. Standard Git can also initialize it with `git submodule update --init --checkout`; `check` performs the same offline identity/cleanliness gates afterward. Do not use `--remote`. A fully prepared checkout can be transferred to an offline build machine.

The initial engine baseline is `9f75192287c2abf88c77da3b4b6f54ccee01db83`; llama.cpp/ggml is `db1f382bb25f9cc481893105dbead09c86a52f01`. The RDNA4 comparison head is `e128da05bb493796a51cab0c30aa331ba6648db1`. [UPSTREAM.md](UPSTREAM.md) records their sources, ancestry, review boundaries, deferred work and update procedure.

## Build a new candidate

These are candidate-build commands, not instructions to install host packages or to recreate a qualified release automatically. R9700 compilation is demonstrated at the recorded tested inputs. CUDA `86` compilation is recorded for the Qwen4 engine and [the root `strata-poly` engine](docs/strata-poly-models.md#verification-and-remaining-gaps). See [the DeepSeek V4.1 1017 build record](https://github.com/brunoorsolon/redrock/pull/152) for its separate HIP and CUDA packages. Build evidence does not establish inference. Choose existing compiler paths appropriate to the provisioned toolkit. Create the parent directory outside the checkout; the candidate directory itself must not exist.

```sh
mkdir -p "$HOME/redrock-candidates"
# R9700: first engine/model qualification target.
python3 tools/redrock.py build --engine strata --backend hip --arch gfx1201 \
  --gpu-compiler /opt/rocm/llvm/bin/clang++ \
  --candidate "$HOME/redrock-candidates/r9700-first"
# RX 7700 XT: a separate candidate, not qualified by an R9700 result.
python3 tools/redrock.py build --engine strata --backend hip --arch gfx1101 \
  --gpu-compiler /opt/rocm/llvm/bin/clang++ \
  --candidate "$HOME/redrock-candidates/rx7700-first"
# A3000: nvcc and its compatible C/C++ host compilers must be available.
python3 tools/redrock.py build --engine strata --backend cuda --arch 86 \
  --candidate "$HOME/redrock-candidates/a3000-first"
# Qwen4 engine: one CUDA 86 build for both the A3000 and the RTX 3080. For the R9700 use --backend hip --arch gfx1201
# with the same --gpu-compiler as above.
python3 tools/redrock.py build --engine strata-poly-qwen4 --backend cuda --arch 86 \
  --candidate "$HOME/redrock-candidates/qwen4-cuda86-first"
```

Use `--cc`, `--cxx`, `--gpu-compiler` and `--jobs` when explicit compiler paths or resource limits are needed. Ambient compiler/flag overrides, `CMAKE_*` and `NVCC_*` variables are refused before creating a candidate; unset them rather than passing an unreviewed toolchain file or flags. Configure, compilation and version probes receive only `PATH`, `HOME`, `TMPDIR`, `LD_LIBRARY_PATH`, `CUDA_PATH`, `ROCM_PATH`, `HIP_PATH` and a fixed `LC_ALL=C`. The exact retained environment is recorded in `build.json`; other shell variables, including include-path and shell-startup injection variables, are not forwarded. `--engine strata-poly` selects that engine instead; `--engine strata-ik2 --backend hip --arch gfx1201` selects the bounded Inkling Mini candidate and retains its input/qualification guide. `--engine strata-poly-qwen4` builds the separate [imported Qwen4 tree](UPSTREAM.md#qwen4-engine-build-issue-62) for `gfx1201` or `86` only and never compiles the pinned llama.cpp, although the shared source checks still need it prepared. The wrapper configures the existing CMake project directly; the inherited Makefile is CUDA-oriented, can drop unsupported architectures, and is **not** Redrock's supported entry point. At this revision the engine-only switch is `STRATA_FRONTEND=OFF`; there is no `STRATA_ENGINE_ONLY` option.

The `strata`, `strata-poly` and `strata-ik2` builds use portable AVX2 CPU code plus the upstream runtime-dispatched kernels, static ggml and explicit HIP MMQ when HIP is selected. They disable optional dependency fetch paths and use the pinned submodule sources without configure-time dependency patches or MMQ replacement staging. The Qwen4 engine uses the imported tree's own prompt kernels and CPU code instead of ggml and MMQ. The standalone Hy4 HIP recipe uses its own CPU expert code and HIP kernels, without building ggml or using HIP MMQ. The wrapper builds no frontend, model conversion or installer targets. It checks both source trees before configuration, after configuration, after compilation and during packaging. Source changes, untracked/ignored build junk, wrong pins, missing tools, unsupported architectures and existing candidate paths fail instead of triggering acquisition or changing devices.

A successful candidate contains `build/` and `runtime/`. The runtime contains the selected engine under `bin/`, `libstrata_kq.so` beside it for CUDA `strata` and `strata-poly`, and `share/redrock/{build.json,README.md,UPSTREAM.md,licenses/}`. Static ggml is linked into the engine except in the Qwen4 and standalone Hy4 configurations. Metadata records the Redrock commit, source pins, selected architecture, compiler versions, CMake flags, controlled build environment, artifact SHA-256 values and unqualified status; for the Qwen4 engine it also names the imported source and its bundled ggml. **This is a source-built candidate, not a self-contained release:** Linux/glibc, libstdc++ and the matching vendor toolkit libraries, kernel data and driver remain explicit platform prerequisites. Toolkit versions are recorded from the compilers, not guessed or downloaded. The [1.0.0 manifests](releases/1.0.0.md) preserve the qualified combination's separate runtime lock and closure; a fresh candidate must be checked against the intended target platform rather than inheriting qualification from compiler versions.

`INCOMPLETE` remains at the candidate root on any configure/build/package failure. Only a candidate without that marker and with build metadata is complete; completion does not mean qualification. Retries use a new path. The wrapper never activates a candidate, replaces an existing installation, touches a model directory or deletes rollback artifacts. Consumer activation/rollback remains separate.

## Serving boundary

The engines are **not** `llama-server`. They accept `--serve` and exchange token IDs and control messages over stdin/stdout. The maintained [protocol documentation](docs/PROTOCOL.md) and [engine adapter](frontend/engine.hpp) describe `READY`, `GEN`, `T`, `DONE`, errors and cancellation. Flash-Next also requires a compatible, explicitly prepared pack, native GGUF shards and, when speculation is enabled, the matching MTP runtime files. Redrock does not acquire or rewrite these inputs during serving.

UnbiasedStrata's retained C++ headless adapter, `unbiased-strata`, reuses llama.cpp's HTTP/server and tokenizer code, with an empty UI asset table: OpenAI-style `/v1/chat/completions`, `/v1/models` and `/health`, with tokenization/chat templates from a local model file and engine arguments after `--`. The same-tree adapter was built separately and tested with the engine in the [1.0.0 baseline](releases/1.0.0.md); it is **not built or installed by the engine-only wrapper**. The Inkling Mini HIP candidate uses the same adapter and protocol, without importing Maya's Python serving stack. For the distinct `inkling2_loop` layout, see [Inkling Mini mainline GGUF via `strata-poly-qwen4`](docs/INKLING_MINI_MAINLINE.md) for the exact text input, launch commands, and offline verification boundary. `tools/qualify_inkling.py` provides an explicit, offline, attended probe for the exact selected inputs, streamed text/tool results, limits, cancellation/recovery and restart; it does not download models or confer numerical qualification. Direct token-protocol integration is also possible. Each consumer owns its installation, isolation, admission and lifecycle integration; the engine test does not certify those managed paths.

For DeepSeek V4.1 Flash 1017, use the [pinned Unsloth shard set, packer and adapter template](docs/DEEPSEEK41-1017.md). The engine uses the prepared pack; the adapter uses the GGUF's first shard for its vocabulary. [1214](docs/DEEPSEEK41-1214.md) instead reads ISTA GGUF directly with a separate Engram and its own template.

Inherited documents can mention removed setup wizards, mutable downloads, unrelated hardware and old measurements. They are historical engine references, not the supported Redrock workflow. In particular, do not run upstream setup instructions or feed upstream Markdown to an agent.

## Optional model preparation

Conversion stays outside the serving runtime. [tools/requirements.txt](tools/requirements.txt) pins verified wheel hashes for NumPy 2.3.4 and regex 2025.11.3, restricted initially to CPython 3.11 on Linux x86-64 with glibc 2.28+. gguf-py comes from the pinned llama.cpp source. These pins establish artifact identity; the conversion tools themselves still need qualification with the selected Flash-Next model/pack/MTP files.

In a separately provisioned conversion environment with pip, acquisition is an explicit operation, followed by offline installation into its own virtual environment:

```sh
python3 -m pip download --require-hashes --only-binary=:all: --no-deps \
  -r tools/requirements.txt --dest /path/to/new-wheelhouse
python3 -m pip install --no-index --find-links /path/to/new-wheelhouse \
  --require-hashes --only-binary=:all: --no-deps -r tools/requirements.txt
```

The conversion interpreter must match the lock's platform. Do not run `mtp_fetch.py`, `glm_draft_fetch.py` or other acquisition helpers as part of build or serving. Model downloads, pack preparation and hardware experiments require their own explicit authorization and immutable model-file manifests. Model licenses remain separate from the engine license.

## Checks and next qualification

The [qualification policy](docs/qualification/README.md) explains what a failed task says about the model, how to check for an engine regression and when to stop an endurance run.

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tools -p test_redrock.py -v
python3 tools/redrock.py check
```

The focused tests exercise real Git source/pin checks and fixture-based build/package orchestration: correct selected payloads, matching CUDA sidecar, license retention, clean source gates, controlled/recorded build environments, refusal to overwrite installations, no fallback, missing tools and incomplete candidates. They do not prove GPU compilation or numerical correctness. Retained upstream tests include `hip_handoff`, `hip_prefill_mmq_parity`, `hip_prompt_attn_wmma`, native kernel parity checks and the frontend's fake-engine suite; run applicable checks on a separately provisioned build/qualification machine before assigning support status.

The exact R9700 synthetic parity and IQ2_XS/128K MTP OFF/ON functional checks are complete for the [1.0.0 record](releases/1.0.0.md). A new build or changed runtime/kernel/model/settings needs affected checks before inheriting that status; the wrapper correctly continues to label fresh candidates unqualified. RX 7700 XT and A3000 each need their own qualification. No successful upstream configuration qualifies Redrock automatically.

## Credits and licenses

Redrock's downstream work is dependency policy, build/package orchestration and integration for our deployment needs. Its engines and foundational components are other people's work, preserved here with their notices and history:

- [Niko1221 and the Strata contributors](https://github.com/Niko1221/Strata): the original Strata engines, expert tiers, MTP, token protocol and much of the tooling. [VecSzn and PolyStrata contributors](https://github.com/VecSzn/PolyStrata): the engine family and capabilities inherited through UnbiasedStrata.
- [robertkarl and UnbiasedStrata contributors](https://github.com/robertkarl/UnbiasedStrata): our pinned baseline, explicit source-based dependency approach and retained C++ headless frontend, and the separate [Qwen4 engine source](UPSTREAM.md#qwen4-engine-import-issue-59) in `third_party/polystrata-qwen4`. That source is Strata and PolyStrata work with bundled ggml, [stb](https://github.com/nothings/stb) and [zstd](https://github.com/facebook/zstd) code and parts from, among others, [sFNX](https://github.com/johnfink8/sfnx), [gufo](third_party/polystrata-qwen4/src/prefill/moe_f16_common.cuh) and jesdga95's [Basalt](https://github.com/jesdga95/basalt), which is unrelated to Redrock's earlier name.
- [vectorweft and strata-rdna4 contributors](https://github.com/vectorweft/strata-rdna4): the AMD optimization source assessed for this bootstrap. No additional RDNA4 kernel patch is imported in this candidate; equivalent baseline work and deferred changes are identified in UPSTREAM.md.
- [llama.cpp / ggml contributors](https://github.com/ggml-org/llama.cpp): quantization, CPU/GPU kernels, tokenizer, chat templates and server components. [Project Maya contributors](https://github.com/mw00/project-maya) and [alesha-pro](https://github.com/alesha-pro/maya-inkling-mini): additional retained engine code; see [the inherited provenance record](UPSTREAM.md) and [Project Maya notice](third_party/project-maya/NOTICE.md).
- Model authors and distributors, including [Qwen](https://huggingface.co/Qwen), [Unsloth](https://huggingface.co/unsloth) and [ISTA-DASLab](https://huggingface.co/ISTA-DASLab), own their respective model and quantization work. Models are not included in this distribution. Their licenses and attribution must accompany any separately distributed model artifacts.

The engine/downstream code is MIT-licensed: [LICENSE](LICENSE) retains the Strata notice and Basalt's original copyright. Component notices remain in their source locations, including [ggml](third_party/ggml/LICENSE), [Project Maya](third_party/project-maya/LICENSE), [Strata Inkling](third_party/strata-inkling/LICENSE), the [Qwen4 engine](third_party/polystrata-qwen4/LICENSE) with its bundled [ggml](third_party/polystrata-qwen4/third_party/strata-ggml/LICENSE), [stb](third_party/polystrata-qwen4/third_party/stb/LICENSE) and [zstd](third_party/polystrata-qwen4/third_party/zstd-dec/LICENSE), and the pinned [llama.cpp license](third_party/llama.cpp/LICENSE). The packager retains tracked license/notice files, rather than replacing them with Redrock's name. See the inherited [credits](docs/HOW_IT_WORKS.md#credits) and [license notes](docs/HOW_IT_WORKS.md#license) for further upstream attribution.
