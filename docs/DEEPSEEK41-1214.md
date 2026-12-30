# DeepSeek V4.1 Flash 1214 · direct GGUF

Use `strata-dsv41-1214` on AMD HIP or NVIDIA CUDA. Unlike [1017](DEEPSEEK41-1017.md), this version reads GGUF directly and requires a **separate Engram**. It does not accept a 1017 pack, Maya-M or external EXL3 input.

## Exact input

Use all five IQ2_XXS shards and the IQ4_NL Engram from [ISTA revision `02631ea9`][ista-files] (**249,400,979,751 bytes** total). Keep the original filenames in one directory and verify [all six checksums](../data/dsv41/ista-1214-IQ2_XXS.sha256). The first shard supplies metadata and vocabulary. The raw Jinja template is incompatible with the pinned adapter: use the [packaged template](../data/dsv41/chat_template-ista-1214.jinja).

### Lower-bit candidates (not yet verified with real files)

The same [ISTA revision][ista-files] publishes five-shard [IQ1_S](../data/dsv41/ista-1214-IQ1_S.sha256) (103,840,430,821 bytes) and [IQ1_M](../data/dsv41/ista-1214-IQ1_M.sha256) (121,039,698,661 bytes) trunks. Each linked manifest includes the separate 110,595,290,720-byte IQ4_NL Engram. These are publisher LFS hashes and disk sizes, not locally checked bytes or estimates of memory use. For either candidate substitute its quantization in **both** the checksum filename and the first-shard filename below. Keep the 1214 template and Engram.

The [published tensor allocations][ista-alloc] are mixed: among 120 expert tensors IQ1_S uses 54 IQ1_S, 4 IQ1_M, 52 Q1_0, 8 IQ2_XS and 2 IQ2_XXS; IQ1_M uses 90 IQ1_S, 6 IQ1_M, 4 IQ2_S, 1 IQ2_XS and 19 IQ2_XXS. The retained reader recognizes these types. The [synthetic five-shard check](../tests/dsv41/direct_iq1_reader_test.py) covers registration, mixed expert block lengths and missing shards. Neither the actual GGUF metadata and vocabulary nor generation or fidelity on those inputs has been verified.

[ista-alloc]: https://huggingface.co/ISTA-DASLab/DeepSeek-V4.1-Flash-1214-GSQ-RCO-GGUF/tree/02631ea947c2548e52b520d72a8fe63d43804bf5/tensor-allocation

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

The HIP fast attention correction clears unused rows on partial WMMA tiles, without enabling the fast path on additional cards. To **compile only** its regression, configure `third_party/strata-dsv41-1214/engine/src/dsv41` as a separate CMake project with `-DSTRATA_ENABLE_HIP=ON -DCMAKE_HIP_ARCHITECTURES=gfx1201` (or `gfx1101`), then build target `ds4_q10_hip_test`. The CUDA control uses `-DSTRATA_ENABLE_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES=86` and `ds4_q10_cuda_test`. All three compiled. Running these tests requires separate device authorization. The HIP test forces `DS4_FAST_ATTN=1` and checks all outputs for finiteness and absolute error below 0.001 from n/(n+1).

[Integration and build evidence](https://github.com/brunoorsolon/redrock/pull/162) covers HIP `gfx1201`, HIP `gfx1101` and CUDA `86`. The [adapter check](../frontend/tests/dsv41_1214_contract.py) uses a scripted child. CPU checks cover synthetic GGUF/Engram reads, early cancellation, single-terminal errors and shutdown with stdin open. They do not prove real-weight generation, numerical fidelity or throughput.

See the [source changes and notices](../third_party/strata-dsv41-1214/PROVENANCE.md) and [original comparison of Strata and Maya](https://github.com/brunoorsolon/redrock/blob/v1.2.0/docs/DEEPSEEK41-1214.md#upstream-comparison) for the selection rationale. Strata's internal EXL3 initialization is retained even on GGUF inputs.

[ista-files]: https://huggingface.co/ISTA-DASLab/DeepSeek-V4.1-Flash-1214-GSQ-RCO-GGUF/tree/02631ea947c2548e52b520d72a8fe63d43804bf5
