# Qwen4 with Redrock

Use `strata-poly-qwen4` on HIP `gfx1201` or CUDA `sm86`. The similarly named `strata-poly` runs other GGUF architectures. [Inkling mainline](INKLING_MINI_MAINLINE.md) shares the Qwen4 executable but does **not** use a Qwen4 table or chat settings.

## Inputs

Use the first IQ3_XXS shard and matching BF16 n-gram table from the [ISTA-DASLab revision](https://huggingface.co/ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF/tree/5ad37d0645bfce69cab202c1077fad1243e25bed). Check sizes and SHA-256 against `model` and `table` in the [input record](qualification/qwen4-http/identity.json). Keep the original filenames. The engine reads the table through `--ple-gguf`, not as a second model.

### Smaller table candidates (unverified with real files)

Keep the same ISTA IQ3_XXS trunk and BF16 reference above. Publisher metadata names two smaller alternatives for `--ple-gguf` (SHA-256 below is the publisher's LFS object ID, not a local file check):

| Table | Bytes | SHA-256 |
| --- | ---: | --- |
| [ISTA Q8_0](https://huggingface.co/ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF/tree/5ad37d0645bfce69cab202c1077fad1243e25bed/ngram) `Qwen4-35B-A3B-ngram-Q8_0.gguf` | 21,760,487,616 | `537fac733dd303202d4d13e517fd27eb0726b4e6452a45ae6540fa5db067ba0e` |
| [Unsloth UD-Q4_K_XL shard 2](https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF/tree/3260a77d6f04ad2a5b227b1915b6a1d148140fad/UD-Q4_K_XL) `Qwen4-35B-A3B-UD-Q4_K_XL-00002-of-00002.gguf` (IQ4_NL candidate) | 11,520,258,240 | `419b93856e79a6f2338160d98d3b6b75042c57786af92c3010405b7b808dc4b4` |

Both file sizes are consistent with the [reference geometry](qualification/qwen4-r9700-assessment.md): 192 bytes before 160,003,584 rows of 128 values, at 136 bytes per Q8_0 row or 72 per IQ4_NL row. Size does not prove header contents or row ordering. The engine requires a two-dimensional `per_layer_token_embd.weight`, matching head width and enough rows for every head, with a supported block-aligned type. `--ple-direct` is optional and falls back to mmap if its reader cannot open; observe the engine log. The [synthetic decode check](../tests/qwen4/ple_quant_decode_test.cpp) tests the engine's Q8_0 and IQ4_NL block conversion and direct reader on synthetic rows, not GGUF shape validation, the published files or complete engine. Neither table is numerically equivalent to BF16 merely because the trunk is unchanged. The adapter forwards the path and optional flag unchanged. No real-weight, real-file direct-I/O or numerical result is claimed for either candidate.

Use the matching [release adapter](README.md#use-a-release-bundle). For a source build, [prepare the Qwen4 vocabulary backport](BUILD.md#build-the-http-adapter) first. An adapter built from the unpatched submodule rejects `unknown pre-tokenizer type: 'qwen4'`.

## Serve

Set `BUNDLE` to the unpacked directory. For HIP, [select the bundled ROCr](AMD_HIP.md) first. This example starts a short text session with drafting and lookup disabled. Adjust context and placement for your machine.

```sh
MODELS=/absolute/path/to/qwen4
"$BUNDLE/bin/unbiased-strata" --engine "$BUNDLE/bin/strata-poly-qwen4" \
  -m "$MODELS/Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS-00001-of-00002.gguf" \
  --host 127.0.0.1 --port 8080 --alias local --jinja -- \
  --ple-gguf "$MODELS/Qwen4-35B-A3B-ngram-BF16.gguf" \
  --max-context 4096 --no-draft --lookup 0 --window 1 --vram-reserve-mib 2048
```

The adapter forwards `-m` to the child. Keep the executable name intact. Use the [HTTP example](../README.md#serve-a-model) to send a request. The model template does not accept `reasoning_effort: medium`.

## Evidence

[HIP HTTP](qualification/qwen4-http.md) and [CUDA](qualification/qwen4-rtx3080.md) results apply to the recorded configurations. For cache-sensitive use, see the [edited-prompt fix](../UPSTREAM.md#qwen4-edited-prompt-rewind-issue-108) and [unresolved CUDA append comparison](qualification/qwen4-cache-replay.md). On this engine, `cache_prompt: false` requests a full prompt read; it does not prevent subsequent reuse.
