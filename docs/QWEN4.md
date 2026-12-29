# Qwen4 with Redrock

Use `strata-poly-qwen4` on HIP `gfx1201` or CUDA `sm86`. The similarly named `strata-poly` runs other GGUF architectures. [Inkling mainline](INKLING_MINI_MAINLINE.md) shares the Qwen4 executable but does **not** use a Qwen4 table or chat settings.

## Inputs

Use the first IQ3_XXS shard and matching BF16 n-gram table from the [ISTA-DASLab revision](https://huggingface.co/ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF/tree/5ad37d0645bfce69cab202c1077fad1243e25bed). Check sizes and SHA-256 against `model` and `table` in the [input record](qualification/qwen4-http/identity.json). Keep the original filenames. The engine reads the table through `--ple-gguf`, not as a second model.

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
