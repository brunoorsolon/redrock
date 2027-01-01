#!/usr/bin/env bash
# CPU-only checks; the fake engine tests protocol behavior, not model quality.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
build=${1:?usage: ci/validate.sh BUILD_DIRECTORY}
export PYTHONDONTWRITEBYTECODE=1
python3 "$root/tools/redrock.py" check
python3 "$root/docs/qualification/qwen4-cache-replay.py"
python3 "$root/bench/correctness/verify_references.py"
python3 -m unittest discover -s "$root/tools" -p 'test_*.py'
mkdir -p "$build"
python3 "$root/tools/redrock.py" qwen4-source --out "$build/adapter-source"
cmake -S "$root" -B "$build" -G Ninja -DSTRATA_GGML_DIR="$build/adapter-source/llama.cpp" \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_RUNTIME_OUTPUT_DIRECTORY="$build/bin" \
  -DSTRATA_PORTABLE=ON -DSTRATA_BUILD_TESTS=ON -DSTRATA_BUILD_CONVERSATION_TESTS=ON -DSTRATA_HTTP_BATCH_TEST=ON \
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
timeout 30 python3 -u "$root/frontend/tests/batch_http.py" "$build/bin/unbiased-strata" \
  "$build/adapter-source/llama.cpp/models/ggml-vocab-qwen35.gguf"
timeout 180 bash "$root/frontend/tests/e2e.sh" "$build/bin/unbiased-strata"
timeout 30 python3 "$root/frontend/tests/dsv41_contract.py" "$build/bin/unbiased-strata"
timeout 30 python3 "$root/frontend/tests/dsv41_1214_contract.py" "$build/bin/unbiased-strata"
timeout 30 python3 "$root/frontend/tests/nemochonk_chat.py" "$build/bin/unbiased-strata"
timeout 30 python3 "$root/frontend/tests/hy41_chat.py" "$build/bin/unbiased-strata"
python3 "$root/tests/dsv41/direct_iq1_reader_test.py"
q4="$root/third_party/polystrata-qwen4"
c++ -std=c++17 -pthread -I "$q4/include" -I "$q4/src/poly" "$root/tests/qwen4/ple_quant_decode_test.cpp" \
  "$q4/src/quant/dequant.cpp" "$q4/src/quant/types.cpp" "$q4/src/ngram/ple_reader.cpp" "$q4/src/platform/direct_file.cpp" -o "$build/bin/ple_quant_decode_test"
timeout 10 "$build/bin/ple_quant_decode_test"
hy41="$root/third_party/strata-hy41-gguf"
c++ -std=c++20 -pthread -I "$hy41/src/hy4flash/run" "$hy41/tests/line_input_test.cpp" -o "$build/bin/hy41_line_input_test"
timeout 5 "$build/bin/hy41_line_input_test"
c++ -std=c++20 -I "$hy41/include" -I "$hy41/src/hy4flash/run" "$hy41/tests/rewind_test.cpp" -o "$build/bin/hy41_rewind_test"
timeout 5 "$build/bin/hy41_rewind_test"
timeout 30 python3 "$root/frontend/tests/inkling_mainline.py" "$build/bin/unbiased-strata"
timeout 30 python3 "$root/frontend/tests/test_owned_run.py" -v
trace_dir=$(mktemp -d "$build/mixed-turns-XXXXXX")
timeout 45 python3 "$root/frontend/tests/mixed_turns.py" "$build/bin/unbiased-strata" \
  "$root/third_party/llama.cpp/models/ggml-vocab-qwen35.gguf" "$trace_dir/attempt"
timeout 45 python3 "$root/frontend/tests/test_soak_replay.py" -v --adapter "$build/bin/unbiased-strata" \
  "$root/third_party/llama.cpp/models/ggml-vocab-qwen35.gguf" "$trace_dir/rehearsal"
timeout 75 python3 "$root/frontend/tests/test_soak_recovery.py" -v --adapter "$build/bin/unbiased-strata" \
  "$root/third_party/llama.cpp/models/ggml-vocab-qwen35.gguf" "$trace_dir/recovery"
