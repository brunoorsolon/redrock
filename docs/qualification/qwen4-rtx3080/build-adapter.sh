#!/bin/bash
# Usage: build-adapter.sh REDROCK_CHECKOUT, copied beside source/llama.cpp (made by "tools/redrock.py qwen4-source"): the CPU-only HTTP adapter, offline.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
env -i HOME="$HOME" PATH=/usr/bin:/bin LC_ALL=C unshare -cn sh -ec '
cmake -S "$1" -B "$2/build" -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_C_COMPILER=/usr/bin/gcc -DCMAKE_CXX_COMPILER=/usr/bin/g++ \
  -DSTRATA_GGML_DIR="$2/source/llama.cpp" -DSTRATA_FRONTEND=ON -DSTRATA_PORTABLE=ON -DSTRATA_BUILD_TESTS=OFF \
  -DSTRATA_ENABLE_CUDA=OFF -DSTRATA_ENABLE_HIP=OFF -DGGML_CPU_KLEIDIAI=OFF -DGGML_OPENMP_FETCH=OFF -DGGML_CCACHE=OFF \
  -DFETCHCONTENT_FULLY_DISCONNECTED=ON -DFETCHCONTENT_UPDATES_DISCONNECTED=ON
cmake --build "$2/build" --parallel 14 --target unbiased-strata' sh "$1" "$here"
