# Inkling 2 Mini mainline GGUF in Redrock

**Text only, one request at a time.** `strata-poly-qwen4` already contains PolyStrata's Inkling loader. The executable name selects the package; the GGUF's `general.architecture=inkling2_loop` selects the native Inkling graph, not Qwen4 or `strata-ik2`. This is a separate path from the [qualified `strata-ik2` Old_Support configuration](INKLING_MINI_HIP.md).

## Exact input

Use Thinking Machines' Inkling 2 Mini 26B as quantized by Unsloth, **UD-Q4_K_XL** from **`Mainline_Support`**. This is the single-file input selected by [PolyStrata's installer at `de199322`](https://github.com/simplexai-labs/PolyStrata/blob/de199322e3e839c69090258c755aca1f477e6943/terminal/setup.py#L1000-L1055).

| Field | Selection |
|---|---|
| Repository and revision | [`unsloth/Inkling-2-Mini-GGUF` at `ea0c79b2ecd73669e774c8519b79bfabfddbc027`](https://huggingface.co/unsloth/Inkling-2-Mini-GGUF/tree/ea0c79b2ecd73669e774c8519b79bfabfddbc027/Mainline_Support) |
| File | [`Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf_file`](https://huggingface.co/unsloth/Inkling-2-Mini-GGUF/blob/ea0c79b2ecd73669e774c8519b79bfabfddbc027/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf_file) |
| Bytes / published SHA-256 | `17629760736` / `e64276656f072e9b2197a61723667cbdb71da66a716ffd966e572c21088f3cd3` |
| Model license | Apache-2.0; the engine's MIT attribution and source pins are [separate](../UPSTREAM.md#qwen4-engine-import-issue-59) |

From an operator-supplied local copy, verify the size and SHA-256 above (`stat -c %s FILE` and `sha256sum FILE`). Keep the bytes unchanged. The [publisher](https://huggingface.co/unsloth/Inkling-2-Mini-GGUF/blob/ea0c79b2ecd73669e774c8519b79bfabfddbc027/Mainline_Support/README.md) uses `.gguf_file` to distinguish layouts; rename it or use a local symlink ending in `.gguf`. Do not substitute `Old_Support`, an unspecified root GGUF, Inkling Small, or another quant with a similar name. The matching tokenizer and Jinja template are embedded. There is no conversion, separate vocabulary, pack, PLE sidecar, drafter, projector or expert profile required.

## Build and launch

Use a clean checkout with the pinned llama.cpp submodule prepared, and external build directories. The build wrapper packages the engine only. CUDA `86` is the configuration checked below; the same recipe also allows HIP `gfx1201`, but the mainline path has no Redrock HIP runtime result. [PolyStrata's upstream results](https://github.com/simplexai-labs/PolyStrata/blob/de199322e3e839c69090258c755aca1f477e6943/docs/models/inkling.md) include this input without drafting on NVIDIA and explicitly warn that their AMD path is experimental.

```sh
python3 tools/redrock.py check
python3 tools/redrock.py build --engine strata-poly-qwen4 --backend cuda --arch 86 \
  --candidate /chosen/existing-parent/inkling-mainline-candidate

ENGINE=/chosen/existing-parent/inkling-mainline-candidate/runtime/bin/strata-poly-qwen4
MODEL=/path/to/Inkling-2-Mini-UD-Q4_K_XL.gguf
```

**Native token protocol:** launch the following and drive stdin/stdout as described in [PROTOCOL.md](PROTOCOL.md). After `READY`, send `GEN <max_new> <id,id,...>` with the complete prompt encoded using the matching GGUF's tokenizer and template. Use `STOP` to cancel and drain, `QUIT` to exit. There is no raw-text CLI in this path. Context 8192 is an example, not a measured limit.

```sh
"$ENGINE" --model "$MODEL" --serve --max-context 8192 --kv fp16 --no-draft --window 1
```

For one native request instead, replace `--serve` with `--tokens @/path/to/prompt-ids.txt --max-new 32`, where the file contains comma-separated decimal IDs, not text. The adapter's `/apply-template` and `/tokenize` endpoints can supply these IDs from the same model: render the messages, then tokenize the rendered `prompt` with `parse_special: true` and `add_special: true` for ordinary text that does not contain literal control-token spellings. Use separate launches if the same device cannot host two copies.

**HTTP:** build `unbiased-strata` with the stock pinned llama.cpp submodule. The Qwen4-only tokenizer source preparation is not needed for this Inkling model.

```sh
cmake -S . -B /chosen/fresh-adapter-build -DCMAKE_BUILD_TYPE=Release \
  -DSTRATA_ENABLE_CUDA=OFF -DSTRATA_ENABLE_HIP=OFF -DSTRATA_BUILD_IK2=OFF \
  -DSTRATA_FRONTEND=ON -DSTRATA_PORTABLE=ON \
  -DSTRATA_GGML_DIR="$PWD/third_party/llama.cpp" \
  -DGGML_CPU_KLEIDIAI=OFF -DGGML_OPENMP_FETCH=OFF -DFETCHCONTENT_FULLY_DISCONNECTED=ON
cmake --build /chosen/fresh-adapter-build --parallel 2 --target unbiased-strata

/chosen/fresh-adapter-build/unbiased-strata --engine "$ENGINE" -m "$MODEL" \
  --jinja --host 127.0.0.1 --port 8080 --alias inkling-mini \
  -- --max-context 8192 --kv fp16 --no-draft --window 1

curl -fsS http://127.0.0.1:8080/health
curl -fsSN http://127.0.0.1:8080/v1/chat/completions -H 'Content-Type: application/json' \
  -d '{"model":"inkling-mini","messages":[{"role":"user","content":"Say hello."}],"reasoning_effort":"none","temperature":0,"max_tokens":32,"stream":true}'
```

Keep the `strata-poly-qwen4` basename in `--engine`. The adapter passes the `-m` file as the child's `--model`; do not provide a different file after `--`. `/props` reports the package as `strata-poly-qwen4`. The adapter reads the GGUF vocabulary only, mapping Inkling's o200k-style split and [whole-piece BPE behavior](https://github.com/ggml-org/llama.cpp/pull/32799) through the same pinned tokenizer compatibility path as old Inkling. It uses Inkling's embedded template and reply parser, not Qwen4 chat settings. The engine's ordinary `GEN`, `STOP`, `DONE` and `QUIT` protocol is unchanged, including `cache_prompt=0` when HTTP requests no reuse. Omit `--mmproj`, draft/model lookup options, batching, and alternate KV/cache or quantization switches.

## Evidence and limits

- **Native dispatch, no device execution:** the CUDA `86` executable selects the Inkling geometry loader for an `inkling2_loop` metadata fixture. It refuses the fixture's missing Inkling attention fields before GPU initialization and rejects a Qwen4-only PLE sidecar. This verifies dispatch, not full tensor loading or model output.
- **HTTP, CPU fixtures:** the real adapter with a fake child checks model binding, token IDs (whole pieces and Unicode marks), template selection and effort, serial streaming, child shutdown and text-only refusal. The old-layout control and Qwen4 tests remain separate. The Inkling fixture can also render the publisher's Jinja read from its public model metadata without weights.
- **Unproven here:** full checkpoint load, native and HTTP generation, numerical fidelity, stability under load, performance and hardware qualification. The existing Old_Support qualification does not transfer. No Redrock support for vision, drafting, concurrent requests or experimental KV/quantization modes is claimed by this integration.

Reproduce the CPU and CUDA pre-GPU dispatch checks after building the adapter and the CUDA `86` candidate above:

```sh
python3 frontend/tests/inkling_mainline.py /chosen/fresh-adapter-build/unbiased-strata \
  --cuda-engine "$ENGINE"
```

Omit `--cuda-engine` for the CPU-only adapter test used in CI. Do not pass a HIP executable to this probe: the HIP native factory queries devices before the geometry check.
