# Build Redrock from source

Use this path to build one engine or change the adapter. [Release bundles](README.md#use-a-release-bundle) already include both. The inherited Makefile and upstream installers are not Redrock's build interface.

## Prepare explicitly

Use a clean Linux x86-64 Git checkout, Python 3.11+, CMake 3.24+, a C/C++20 toolchain and a supported build tool. The examples below use Ninja for the CPU adapter. Install zstd development headers for Hy4 and the adapter's pack reader. Choose the matching GPU development toolkit:

- **HIP:** ROCm Clang, HIP, hipBLAS, rocBLAS and the matching GPU kernel data. See [AMD runtime selection](AMD_HIP.md).
- **CUDA:** `nvcc`, a compatible host compiler, CUDA runtime and cuBLAS development files and the driver link library. Keep the matching NVIDIA driver available at runtime.

```sh
git clone https://github.com/brunoorsolon/redrock.git
cd redrock
# Select a reviewed tag or commit before preparing dependencies.
git switch --detach v1.2.0
python3 tools/redrock.py prepare
python3 tools/redrock.py check
```

`prepare` may use the network to initialize the [locked submodule](../redrock.lock.json). It won't update a branch or replace a different checkout. After preparation, checks and builds are offline. Use a Git checkout for the wrapper: the dependency source archive contains code, not the Git metadata used for identity checks.

## Build a new candidate

Choose **one** example, a fresh output directory outside the checkout and actual compiler paths. See the [engine matrix](../README.md#choose-an-engine) for valid combinations. The CUDA archive label `sm86` corresponds to `--arch 86`.

```sh
WORK="$HOME/redrock-candidates"
mkdir -p "$WORK"

python3 tools/redrock.py build --engine strata-poly --backend hip --arch gfx1201 \
  --gpu-compiler /opt/rocm/llvm/bin/clang++ --candidate "$WORK/poly-hip"

python3 tools/redrock.py build --engine strata-poly-qwen4 --backend cuda --arch 86 \
  --candidate "$WORK/qwen4-cuda"
```

Set compilers and parallelism with `--cc`, `--cxx`, `--gpu-compiler` and `--jobs`. The wrapper rejects ambient compiler or flag overrides including `CMAKE_*` and `NVCC_*`. The parent must exist; the candidate itself must not. Retry in a new directory if `INCOMPLETE` remains.

The engine is under `runtime/bin/`. Keep `libstrata_kq.so` beside CUDA `strata` and `strata-poly`. Build provenance, hashes, notices and recipe files are under `runtime/share/redrock/`. Compilation does not load a model, activate an installation or qualify a device.

## Build the HTTP adapter

For [Qwen4](QWEN4.md) and [Mistral 5 Nano](NATIVE-GGUF.md), prepare the tokenizer backports **before** configuring. The historical command name `qwen4-source` now exports both the Qwen4 and Tekken-num3 patches in one separate copy. Use that adapter for the gfx1201 and sm86 bundles. The engines do not link the adapter’s llama.cpp. Skip these two lines for a stock adapter.

```sh
python3 tools/redrock.py qwen4-source --out "$WORK/qwen4-source"
GGML_DIR="$WORK/qwen4-source/llama.cpp"
```

Use a new build directory for each adapter variant, at the same Redrock commit as the engine:

```sh
ADAPTER_BUILD="$WORK/adapter"
cmake -S . -B "$ADAPTER_BUILD" -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_RUNTIME_OUTPUT_DIRECTORY="$ADAPTER_BUILD/bin" \
  -DSTRATA_GGML_DIR="${GGML_DIR:-$PWD/third_party/llama.cpp}" \
  -DSTRATA_PORTABLE=ON -DSTRATA_FRONTEND=ON -DSTRATA_BUILD_TESTS=OFF \
  -DSTRATA_ENABLE_CUDA=OFF -DSTRATA_ENABLE_HIP=OFF \
  -DGGML_NATIVE=OFF -DGGML_CPU_KLEIDIAI=OFF -DGGML_OPENMP_FETCH=OFF \
  -DFETCHCONTENT_FULLY_DISCONNECTED=ON -DFETCHCONTENT_UPDATES_DISCONNECTED=ON
cmake --build "$ADAPTER_BUILD" --parallel 2 --target unbiased-strata
ADAPTER="$ADAPTER_BUILD/bin/unbiased-strata"
```

Use `$ADAPTER` with the absolute engine path and the [model-specific launch instructions](../README.md#choose-an-engine). A complete release build, including the repaired HIP runtime, follows [the release workflow](../RELEASING.md) instead.

## Optional model preparation

Conversion stays outside the serving runtime. [tools/requirements.txt](../tools/requirements.txt) pins verified wheel hashes for NumPy 2.3.4 and regex 2025.11.3, restricted initially to CPython 3.11 on Linux x86-64 with glibc 2.28+. gguf-py comes from the pinned llama.cpp source. These pins establish artifact identity; the conversion tools themselves still need qualification with the selected Flash-Next model/pack/MTP files.

In a separately provisioned conversion environment with pip, acquisition is an explicit operation, followed by offline installation into its own virtual environment:

```sh
python3 -m pip download --require-hashes --only-binary=:all: --no-deps \
  -r tools/requirements.txt --dest /path/to/new-wheelhouse
python3 -m pip install --no-index --find-links /path/to/new-wheelhouse \
  --require-hashes --only-binary=:all: --no-deps -r tools/requirements.txt
```

The conversion interpreter must match the lock's platform. Do not run `mtp_fetch.py`, `glm_draft_fetch.py` or other acquisition helpers as part of build or serving. Model downloads, pack preparation and hardware experiments require their own explicit authorization and immutable model-file manifests. Model licenses remain separate from the engine license.

## Check the build

```sh
python3 -B tools/redrock.py check
python3 -B -m unittest discover -s tools -p 'test_*.py'
```

Use the [CI prerequisites](../.github/workflows/validate.yml) for these tests. The [full validation script](../ci/validate.sh) also builds and exercises the adapter. Model-based checks are separate; use the [qualification policy](qualification/README.md) to scope them.
