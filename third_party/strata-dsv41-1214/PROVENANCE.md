# Strata DeepSeek V4.1 Flash 1214 slice

Source: https://github.com/Niko1221/Strata, commit 464a7bde8c67caf98a65a971fa8bc9856720941c, exported from engine/. Strata MIT license: LICENSE. Ported Project Maya files: project-maya/LICENSE and project-maya/NOTICE.md. Packaging notice: NOTICE-dsv41.txt. No model files included.

Only the dsv41, cleanroom quant, HIP compatibility, WMMA and platform sources needed by the CUDA/HIP engine, and two CPU tests, are included. Local changes: the CMake target/library names are isolated from the 1017 engine, use the bundled HIP runtime/WMMA rather than Redrock's, omit other backend subdirectories, and use the root build settings; the protocol reader is extracted and joined and stops reading at QUIT. For the serial adapter, a failed prompt emits only ERR, and cancellation resets when reading a new GEN rather than after dequeuing it. The root CMake file adds the opt-in target and includes the host reader tests in CPU CI. The CLI identifies the 1214 binary separately in help, version and model startup errors.

GGML-derived quantization code and layouts retain their upstream licenses: engine/third_party/strata-ggml/LICENSE and engine/third_party/ggml/LICENSE.
