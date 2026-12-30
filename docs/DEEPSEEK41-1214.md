# DeepSeek V4.1 Flash 1214 · direct GGUF

Use `strata-dsv41-1214` on AMD HIP or NVIDIA CUDA. Unlike [1017](DEEPSEEK41-1017.md), this version reads GGUF directly and requires a **separate Engram**. It does not accept a 1017 pack, Maya-M or external EXL3 input.

## Exact input

Use all five IQ2_XXS shards and the IQ4_NL Engram from [ISTA revision `02631ea9`][ista-files] (**249,400,979,751 bytes** total). Keep the original filenames in one directory and verify [all six checksums](../data/dsv41/ista-1214-IQ2_XXS.sha256). The first shard supplies metadata and vocabulary. The raw Jinja template is incompatible with the pinned adapter: use the [packaged template](../data/dsv41/chat_template-ista-1214.jinja).

### Lower-bit candidates (not yet verified with real files)

The same [ISTA revision][ista-files] publishes five-shard IQ1_S (103,840,430,821 bytes) and IQ1_M (121,039,698,661 bytes) trunks. The separate IQ4_NL Engram adds 110,595,290,720 bytes. These are disk sizes, not memory-fit estimates. Publisher LFS SHA-256 values for the IQ1_S candidate are below; verify each original filename before use. They have not been checked against local bytes.

| File suffix | Bytes | SHA-256 |
| --- | ---: | --- |
| `IQ1_S-00001-of-00005.gguf` | 5,779,749 | `ff517301221edbf118db71da53ac416d99e2b0de1222eab9d75d633e1b44e3f2` |
| `IQ1_S-00002-of-00005.gguf` | 20,674,880,256 | `57b587cdfea6fcb396cd8935a9accc7d696a062d7cf8c90e1861d28b364a806e` |
| `IQ1_S-00003-of-00005.gguf` | 19,119,145,088 | `5579211f9f7efe8cbdeac62a7ddf322b614a2600f0dffb8a740be216036e30fe` |
| `IQ1_S-00004-of-00005.gguf` | 39,443,632,000 | `888a290b3c3462187c3bd5ea44bc19c90c54f9e8decd8ebe8dad27ce1ec2e564` |
| `IQ1_S-00005-of-00005.gguf` | 24,596,993,728 | `d7b32ac2e780d6fe4ccd9785c41d380df6c7b003d7d737f4f72c301152a15db8` |

Each suffix has prefix `DeepSeek-V4.1-Flash-1214-GSQ-RCO-`. The IQ4_NL Engram's SHA-256 is `ddac0174e07f396ddf1933e651b6e595681cadee1bb8719179ccae79fd3c214a`. The existing loader recognizes IQ1_S and IQ1_M; [a synthetic five-shard reader check](../tests/dsv41/direct_iq1_reader_test.py) covers expert registration and missing-shard rejection for both, not the actual files, their tensor allocation, the adapter template, numerical fidelity or generation. The launch example and checksum manifest below remain for IQ2_XXS only. Do not apply that manifest to IQ1_S; its first shard is the vocabulary input and it needs its own complete checksum check and the separate Engram. The packaged template is the 1214 template, but its compatibility with these actual variants is unverified.

## Build and launch

Set `runtime` to the [unpacked release directory](README.md#use-a-release-bundle). For a [source build](BUILD.md), use `--engine strata-dsv41-1214`, set `runtime` to the candidate’s `runtime/` directory and set `adapter` to your separately built `unbiased-strata`. The sample context and device ordinal illustrate argument binding, not memory fit.

```bash
set -e
runtime=/absolute/path/to/unpacked-bundle
adapter="$runtime/bin/unbiased-strata"
engine="$runtime/bin/strata-dsv41-1214"
share="$runtime/share/redrock"
model=/absolute/path/ista-1214
(cd "$model" && sha256sum --strict -c "$share/data/dsv41/ista-1214-IQ2_XXS.sha256")
first="$model/DeepSeek-V4.1-Flash-1214-GSQ-RCO-IQ2_XXS-00001-of-00005.gguf"
engram="$model/DeepSeek-V4.1-Flash-1214-Engram-IQ4_NL.gguf"
opts=(--engram "$engram" --gpus 0 --max-context 4096 --vision off --dspark none --suffix-lookahead off --decode-graphs off --eos 1)

"$adapter" --engine "$engine" -m "$first" \
  --jinja --chat-template-file "$share/data/dsv41/chat_template-ista-1214.jinja" \
  --host 127.0.0.1 --port 8080 --alias deepseek-v4.1-flash-1214 -- "${opts[@]}"
```

The adapter binds `-m` to the child’s `--model`. Do not supply another model after `--`. Serve one text request at a time. For a direct native request instead, use the same shell variables and comma-separated token IDs from the 1214 vocabulary:

```bash
"$engine" --model "$first" "${opts[@]}" --ids "${ids:?provide 1214 prompt token IDs}" --n 32
```

## Verification and limits

[Integration and build evidence](https://github.com/brunoorsolon/redrock/pull/162) covers HIP `gfx1201`, HIP `gfx1101` and CUDA `86`. The [adapter check](../frontend/tests/dsv41_1214_contract.py) uses a scripted child. CPU checks cover synthetic GGUF/Engram reads, early cancellation, single-terminal errors and shutdown with stdin open. They do not prove real-weight generation, numerical fidelity or throughput.

See the [source changes and notices](../third_party/strata-dsv41-1214/PROVENANCE.md) and [original comparison of Strata and Maya](https://github.com/brunoorsolon/redrock/blob/v1.2.0/docs/DEEPSEEK41-1214.md#upstream-comparison) for the selection rationale. Strata's internal EXL3 initialization is retained even on GGUF inputs.

[ista-files]: https://huggingface.co/ISTA-DASLab/DeepSeek-V4.1-Flash-1214-GSQ-RCO-GGUF/tree/02631ea947c2548e52b520d72a8fe63d43804bf5
