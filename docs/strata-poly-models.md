# `strata-poly` model support and launch

These are **text GGUF** paths in Redrock's root `strata-poly` engine, not the separate `strata-poly-qwen4` engine. Start with one exact upstream file set below. No native pack, tokenizer export, model conversion, expert profile, draft model or projector is required for these launches. Redrock does not fetch models. Build commands assume a clean Linux x86-64 checkout and the [provisioned toolchain and runtime](../README.md#prepare-explicitly).

## Model files and loaders

The [build target](../CMakeLists.txt) links all five model implementations. [`Engine::open`](../src/poly/engine.cpp) dispatches on `general.architecture`, then loads model-specific geometry and tensors. [`Shards`](../src/poly/runtime.hpp) reads metadata from the first file, locates numbered siblings next to it, and indexes tensors across them. Geometry, tensor names, shapes, payloads and supported types matter; a matching architecture string is not a promise about every quantization or derivative.

| Model and retained loader | Exact upstream text input | Format and optional companions |
| --- | --- | --- |
| **DeepSeek V4 Flash 0731** · `deepseek4` → [`DeepSeek4`](../src/poly/deepseek4.cpp): compressed attention (ratios 0/4/128), hyper-connections and token-to-expert tables where required. | [Unsloth 0731, `fbbb5b93`][ds4], `UD-IQ2_XXS/DeepSeek-V4-Flash-0731-UD-IQ2_XXS-00001-of-00003.gguf` and its `00002` and `00003` siblings. [Inherited CUDA runs and hashes][fork-record]. | Mixed GGUF with MXFP4 down experts. The retained engine uses the file's expert types and includes an [MXFP4 device path](../src/kernels/cuda/native_mmvq.cu); the Q5_0 repack described in the older run notes is not a preparation step. No DSpark in this recipe. This is V4, not V4.1. Model: MIT. |
| **GLM 5.3 Flash** · `glm5-next` or `glm5next` → [`Glm5Next`](../src/poly/glm5next.cpp): hyper-connections, KDA and indexed attention, and routed plus shared experts. | [neuralll, `7feedfeb`][glm], `GLM-5.3-Flash-GSQ-RCO-3.0bit-q4kattn.gguf`. [Inherited CUDA runs and hash][fork-record]. | Mixed GSQ-RCO/Q4Kattn GGUF, no embedded draft in this file. `--draft-model` is for a matching external `nextn` block, not a second arbitrary GLM model. See [the recorded draft provenance][fork-record]; draft extraction is not part of this launch. Model: MIT. |
| **Qwen3.6 35B-A3B** · `qwen35moe` → [`Qwen35`](../src/poly/qwen35.cpp): recurrent/attention layers, MoE and Qwen3.6 rotary sections. | [Unsloth MTP, `5bc3e238`][qwen], `Qwen3.6-35B-A3B-UD-IQ4_XS.gguf` or `Qwen3.6-35B-A3B-UD-Q3_K_M.gguf`. [Inherited CUDA runs and hashes][fork-record]. | Each file is a complete GGUF with an embedded `nextn` block. Use the actual MTP repository; the non-MTP repository has identically named trunks with different bytes. Dense Qwen and the separate `strata` route are not covered here. Model: Apache-2.0. |
| **Gemma 4 26B-A4B IT** · `gemma4` → [`Gemma4`](../src/poly/gemma4.cpp): mixed full/sliding attention and MoE. Loader requires expert metadata and rejects shared KV layers and per-layer token embeddings; dense Gemma 4 is not implied. | [Unsloth, `c099eb48`][gemma], `gemma-4-26B-A4B-it-UD-Q4_K_M.gguf`. [PolyStrata manifest][poly-files] and [reported CUDA run][poly-runs]. | Mixed K-quant GGUF. Optional same-revision `MTP/mtp-gemma-4-26B-A4B-it-Q8_0.gguf` is a distinct `gemma4-assistant` file; the loader checks its geometry against the target. It is not the same-named QAT assistant. Neither assistant nor projector is needed for text without drafting. Model: Apache-2.0. |
| **LFM2 MoE (LFM2.5 24B-A2B)** · `lfm2moe` → [`Lfm2Moe`](../src/poly/lfm2moe.cpp): layer-wise attention or 3-tap short convolution and sigmoid expert routing. | [Unsloth, `aacc778`][lfm], `LFM2.5-24B-A2B-UD-Q4_K_XL.gguf`, or [Liquid AI, `d790f11`][lfm-qad], `LFM2.5-24B-A2B-QAD-Q4_0.gguf`. [Inherited CUDA runs](LFM.md#how-fast) and [upstream file identities][poly-lfm-pins]. | Single GGUF: mixed dynamic quantization or Liquid AI's quantization-aware Q4_0. No draft or image companion. [LFM Open License v1.0][lfm-license], not the engine's MIT license. |

The publisher metadata at the linked revisions lists these filenames and LFS SHA-256 values. Compare local `sha256sum` output against the linked manifests/records before starting (check **all three** DeepSeek shards). The old LFM Unsloth revision `faa77113` in the upstream run manifest no longer resolves through the publisher API; `aacc778` lists the same named file at the same size and SHA-256, not a replacement quantization. Upstream runs document those inputs on their respective builds and devices, not Redrock runtime results.

## Prepare and build

In the Redrock checkout:

```sh
python3 tools/redrock.py prepare  # source only; network needed if the pinned dependency is absent
python3 tools/redrock.py check    # offline

WORK="$HOME/redrock-candidates"  # choose a location outside the checkout
mkdir -p "$WORK"
CANDIDATE="$WORK/poly-cuda86"     # must not already exist
python3 tools/redrock.py build --engine strata-poly --backend cuda --arch 86 \
  --candidate "$CANDIDATE"
ENGINE="$CANDIDATE/runtime/bin/strata-poly"

ADAPTER_BUILD="$WORK/poly-adapter-cpu"
cmake -S . -B "$ADAPTER_BUILD" -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_RUNTIME_OUTPUT_DIRECTORY="$ADAPTER_BUILD/bin" \
  -DSTRATA_PORTABLE=ON -DSTRATA_FRONTEND=ON -DSTRATA_BUILD_TESTS=OFF \
  -DSTRATA_ENABLE_CUDA=OFF -DSTRATA_ENABLE_HIP=OFF \
  -DGGML_NATIVE=OFF -DGGML_CPU_KLEIDIAI=OFF -DGGML_OPENMP_FETCH=OFF \
  -DFETCHCONTENT_FULLY_DISCONNECTED=ON -DFETCHCONTENT_UPDATES_DISCONNECTED=ON
cmake --build "$ADAPTER_BUILD" --target unbiased-strata
ADAPTER="$ADAPTER_BUILD/bin/unbiased-strata"
```

For AMD, replace only the engine build's backend/arch flags with `--backend hip --arch gfx1201 --gpu-compiler /opt/rocm/llvm/bin/clang++` (or `--arch gfx1101` for that target), set a fresh `CANDIDATE`, and use the ROCm compiler path on your host. Keep the CUDA sidecar `libstrata_kq.so` beside the CUDA engine. The adapter is CPU-only; this does not provide a CPU-only `strata-poly` inference engine. The [builder](../tools/redrock.py) writes `runtime/share/redrock/build.json` and does not activate the candidate. If it reports ambient build overrides, unset them and use `--cc`, `--cxx` or `--gpu-compiler` to select tools explicitly.

## Launch one model

Select **one** `MODEL` line. The directory layout in this example is local; for DeepSeek, keep the same basenames and all sibling shards together. Both `-m` and `--model` must point at the same absolute first-shard or single-file path: `-m` is the adapter's vocab/template input; `--model` is the child's tensor input. The root Poly adapter launch does **not** fill or enforce that match. The adapter reads the embedded vocab and Jinja; only use `--chat-template-file /absolute/path/to/matched.jinja` (before `--`) for an intentional, model-matched override.

```sh
MODELS=/absolute/path/to/local/models
# DeepSeek V4 Flash 0731
MODEL="$MODELS/UD-IQ2_XXS/DeepSeek-V4-Flash-0731-UD-IQ2_XXS-00001-of-00003.gguf"
# GLM 5.3 Flash
# MODEL="$MODELS/GLM-5.3-Flash-GSQ-RCO-3.0bit-q4kattn.gguf"
# Qwen3.6 35B-A3B (or substitute UD-Q3_K_M from the same MTP repository)
# MODEL="$MODELS/Qwen3.6-35B-A3B-UD-IQ4_XS.gguf"
# Gemma 4 26B-A4B IT
# MODEL="$MODELS/gemma-4-26B-A4B-it-UD-Q4_K_M.gguf"
# LFM2.5 24B-A2B (or substitute the Liquid AI QAD-Q4_0 file above)
# MODEL="$MODELS/LFM2.5-24B-A2B-UD-Q4_K_XL.gguf"

"$ADAPTER" --engine "$ENGINE" -m "$MODEL" --alias poly-text \
  --host 127.0.0.1 --port 8080 --jinja --reasoning-format deepseek -- \
  --model "$MODEL" --max-context 4096 --no-draft --lookup 0
```

This is a small, single-request starting configuration, not a fit estimate. `--no-draft` disables the learned draft; `--lookup 0` separately disables text lookup guesses. Leave both off for first checks, including on the Qwen MTP file. `--reasoning-format deepseek` is the adapter's setting for separating reasoning in the API, not an engine or model selection. GLM's named template treats omitted or other `reasoning_effort` values as `max`; use `"chat_template_kwargs":{"reasoning_effort":"low"}` in a short GLM chat request.

On an admitted host, in another shell:

```sh
curl -fsS http://127.0.0.1:8080/health
curl -fsSN http://127.0.0.1:8080/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"poly-text","messages":[{"role":"user","content":"Say hello in one sentence."}],"chat_template_kwargs":{"reasoning_effort":"low"},"temperature":0,"max_tokens":128,"stream":true}'
```

For a direct native launch instead, use the same `MODEL` and `ENGINE` in that shell. Set `IDS` to a nonempty comma-separated list from the **matching** tokenizer (including any template/control IDs your prompt needs), then run:

```sh
"$ENGINE" --model "$MODEL" --max-context 4096 --no-draft --lookup 0 \
  --tokens "${IDS:?set comma-separated model token IDs}" --max-new 32
```

The native CLI emits token IDs, not templated chat. For an offline token-protocol client use `"$ENGINE" --model "$MODEL" --max-context 4096 --no-draft --lookup 0 --serve` and [wait for `READY` before sending `GEN`](PROTOCOL.md#framing-and-startup). For text-only diagnostics an adapter can render with `/apply-template` and return IDs with `/tokenize`; tokenizing the returned string is not a substitute for the chat path's literal/control-token handling in adversarial inputs. Do not copy token IDs or stop IDs from another model. The native CLI reads EOS/EOT/EOM from its GGUF unless explicitly overridden.

## Verification and remaining gaps

| Evidence level | Result |
| --- | --- |
| **Source integration** | All five dispatch paths and native/HTTP text entry points are selectable. Checked at Redrock [`feea138`][redrock] (UnbiasedStrata baseline [`9f75192`][upstream], pinned [llama.cpp `db1f382`][llama]). The adapter's GLM fallback overrides `general.architecture` to `llama` **only** for vocabulary loading; the engine still receives the original GGUF. |
| **Build verification** | The Redrock wrapper compiled and packaged CUDA `86` `strata-poly` and `libstrata_kq.so` at `feea138` with GCC 16.2.1 and CUDA 13.5.37. The same-tree CPU adapter built separately. This covers the common artifact, not selected tensor loads. HIP `gfx1201`/`gfx1101` are recipe selections; no corresponding compile result is reported here. |
| **CPU tokenizer and adapter fixtures** | Pinned llama.cpp `test-tokenizer-0-{qwen35,gemma-4}` passed their fixed-ID vocab-only cases; `test-chat` passed, including V4 Flash 0731 DSML, GLM-family XML, Qwen3.5 XML, Gemma 4 and LFM2-family Pythonic call fixtures. Redrock's [engine protocol](../frontend/tests/engine_test.cpp), [HTTP e2e](../frontend/tests/e2e.sh) and [mixed turns](../frontend/tests/mixed_turns.py) passed over fake children, including cancellation/recovery and shutdown. None executes a model graph. |
| **Runtime verification** | Not established for the Redrock build on any of these exact files. First check a named engine/adapter build, backend and file SHA-256 set: load, generate natively and serve one streamed text/tool-result turn, then verify STOP and clean shutdown. A successful fake-child request or upstream report is not that check. |
| **Hardware qualification** | None claimed here. A real smoke would not establish numerical parity, endurance, useful context or model capability on any host. |

CPU adapter probes also embedded the publisher API's Jinja metadata in vocab-only fixtures and used a fake child speaking the real token protocol. These checked startup arguments, user and tool-result rendering, one fragmented tool call with separated reasoning and shutdown. The table gives the limits of that evidence, not an assertion that the metadata template is byte-identical to the one embedded in every quantized file.

| Model | CPU adapter fixture | Exact-input check still missing |
| --- | --- | --- |
| DeepSeek V4 Flash 0731 | Published 0731 Jinja, substitute vocab, DSML call → streamed function + JSON args. The pinned parser also tests its own 0731 template. | Actual shard-1 tokenizer and fixed control IDs, embedded-template/stop behavior and a real generated call. The inherited run saw a stray `</think>` in a thinking-off response. |
| GLM 5.3 Flash | Synthetic `glm5-next` vocab-only GGUF with `glm4` pre-tokenizer exercised the fallback; published Jinja rendered `Reasoning Effort: Low` and parsed an XML call. | Fixed IDs/stops from the actual neuralll file and a streamed real turn; the synthetic GGUF does not supply GLM's token table. `glm5next` is also in native dispatch, not a second tested HTTP artifact. |
| Qwen3.6 | Retained Qwen35 vocab fixture plus the published MTP Jinja, reasoning and XML call. | Exact GGUF/template IDs, output/stop, and separate drafting ON parity if wanted. The existing [projector record][fork-record] is separate from this text path. |
| Gemma 4 MoE | Retained Gemma 4 vocab fixture plus the published 26B-A4B Jinja, thought channel and Gemma tool call. | Exact target GGUF load/stop and a real turn; separately check assistant pairing/draft parity or a projector before claiming those paths. |
| LFM2 MoE | Synthetic `lfm2moe` vocab-only GGUF with `lfm2` pre-tokenizer and published 24B-A2B Jinja, Pythonic call to JSON. | Token IDs and embedded template/stop behavior on the actual 24B vocabulary, and a real streamed turn. |

[redrock]: https://github.com/brunoorsolon/redrock/tree/feea1384d2c822c70ca430109dc6c0e33c77810a
[upstream]: https://github.com/robertkarl/UnbiasedStrata/tree/9f75192287c2abf88c77da3b4b6f54ccee01db83
[llama]: https://github.com/robertkarl/llama.cpp/tree/db1f382bb25f9cc481893105dbead09c86a52f01
[ds4]: https://huggingface.co/unsloth/DeepSeek-V4-Flash-0731-GGUF/tree/fbbb5b93fb787c21338159b0af3318bb3f4d9768/UD-IQ2_XXS
[glm]: https://huggingface.co/neuralll/GLM-5.3-Flash-GSQ-RCO-3.0bit-Q4Kattn-GGUF/tree/7feedfeb5ee924bfbe0064c63b124728b443ddc0
[qwen]: https://huggingface.co/unsloth/Qwen3.6-35B-A3B-MTP-GGUF/tree/5bc3e238d916f48a861bac2f8a1990a0e9b7e98d
[gemma]: https://huggingface.co/unsloth/gemma-4-26B-A4B-it-GGUF/tree/c099eb48e663fd284577b04978a94ffccb261841
[lfm]: https://huggingface.co/unsloth/LFM2.5-24B-A2B-GGUF/tree/aacc77834f6aa568c93b4dbd6d295059736be98c
[lfm-qad]: https://huggingface.co/LiquidAI/LFM2.5-24B-A2B-GGUF/tree/d790f111166905bfb36a81e12a403701ac23a1ca
[lfm-license]: https://huggingface.co/LiquidAI/LFM2.5-24B-A2B/blob/4d5edc994e9146ba9c02985c126b1c5c10be758e/LICENSE
[fork-record]: MODEL-FILES.md
[poly-files]: https://github.com/simplexai-labs/PolyStrata/blob/de199322e3e839c69090258c755aca1f477e6943/docs/bench-results/2026-10-24-community-rtx3060-polystrata-poly2-poly3/models.json
[poly-runs]: https://github.com/simplexai-labs/PolyStrata/blob/de199322e3e839c69090258c755aca1f477e6943/docs/bench-results/2026-10-24-community-rtx3060-polystrata-poly2-poly3/README.md#october-24-32k-allocation-driver-59159
[poly-lfm-pins]: https://github.com/simplexai-labs/PolyStrata/blob/de199322e3e839c69090258c755aca1f477e6943/terminal/setup.py#L964-L993
