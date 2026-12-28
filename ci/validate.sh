#!/usr/bin/env bash
# CPU-only checks; the fake engine tests protocol behavior, not model quality.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
build=${1:?usage: ci/validate.sh BUILD_DIRECTORY}
export PYTHONDONTWRITEBYTECODE=1
python3 "$root/tools/redrock.py" check
python3 "$root/docs/qualification/qwen4-cache-replay.py"
python3 -m unittest discover -s "$root/tools" -p 'test_*.py'
cmake -S "$root" -B "$build" -G Ninja \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_RUNTIME_OUTPUT_DIRECTORY="$build/bin" \
  -DSTRATA_PORTABLE=ON -DSTRATA_BUILD_TESTS=ON -DSTRATA_BUILD_CONVERSATION_TESTS=ON \
  -DSTRATA_ENABLE_CUDA=OFF -DSTRATA_ENABLE_HIP=OFF -DSTRATA_FRONTEND=ON \
  -DGGML_NATIVE=OFF -DGGML_CPU_KLEIDIAI=OFF -DGGML_OPENMP_FETCH=OFF \
  -DFETCHCONTENT_FULLY_DISCONNECTED=ON -DFETCHCONTENT_UPDATES_DISCONNECTED=ON
cmake --build "$build" --parallel 4
cmake --build "$build" --parallel 4 --target engine_test literals_test picture_cache_test hy4_sampling_test
# These two require a private full expert pack; they remain part of attended model validation.
ctest --test-dir "$build" --output-on-failure --no-tests=error --timeout 120 --parallel 2 \
  --exclude-regex '^(expert_parity|pool_test)$'
python3 "$root/tests/qwen4_grid_rewind.py" --test "$build/bin/qwen4_conversations_test"
"$build/bin/engine_test" "$root/frontend/tests/fake-engine.py"
for test in literals_test picture_cache_test hy4_sampling_test; do
  "$build/bin/$test"
done
timeout 180 bash "$root/frontend/tests/e2e.sh" "$build/bin/unbiased-strata"
timeout 30 python3 "$root/frontend/tests/dsv41_contract.py" "$build/bin/unbiased-strata"
timeout 30 python3 "$root/frontend/tests/dsv41_1214_contract.py" "$build/bin/unbiased-strata"
timeout 30 python3 "$root/frontend/tests/inkling_mainline.py" "$build/bin/unbiased-strata"
timeout 30 python3 "$root/frontend/tests/test_owned_run.py" -v
timeout 30 python3 "$root/docs/qualification/qwen4-rtx3080/test_soak.py" -v
trace_dir=$(mktemp -d "$build/mixed-turns-XXXXXX")
timeout 45 python3 "$root/frontend/tests/mixed_turns.py" "$build/bin/unbiased-strata" \
  "$root/third_party/llama.cpp/models/ggml-vocab-qwen35.gguf" "$trace_dir/attempt"
timeout 45 python3 "$root/frontend/tests/test_soak_replay.py" -v --adapter "$build/bin/unbiased-strata" \
  "$root/third_party/llama.cpp/models/ggml-vocab-qwen35.gguf" "$trace_dir/rehearsal"
timeout 75 python3 "$root/frontend/tests/test_soak_recovery.py" -v --adapter "$build/bin/unbiased-strata" \
  "$root/third_party/llama.cpp/models/ggml-vocab-qwen35.gguf" "$trace_dir/recovery"
