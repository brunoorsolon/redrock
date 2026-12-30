# Mistral 5 Nano and Hy4.1 Flash: native text candidates

These are **source candidates**, not v1.2.0 binaries or real-model qualification. Build the [engine and patched adapter](BUILD.md) from the same commit, selecting HIP `gfx1201` or CUDA `86`. Use the `qwen4-source` adapter preparation for these targets. Neither engine needs a second server. The examples assume a single visible GPU; replace `CTX` with a positive token count. The adapter supplies the child's model path and `--serve`.

## Mistral 5 Nano 95B-A7B Preview

Mistral 5 Nano engine by Peasant Smith / Project Maya - https://github.com/mw00/project-maya

Use one file from [peasantsmith's Maya GGUFs](https://huggingface.co/peasantsmith/NemoChonk-Nano-95B-A7B-Preview-Maya-GGUF/tree/77b6990f864d6be50f7f81b60634a82dde1594b8). Start with S. XS uses the same loader but different quantization. No projector, draft model, Flash 422B or Gyro input is implied.

| File | Bytes | SHA-256 |
|---|---:|---|
| `NemoChonk-Nano-95B-A7B-Preview-Maya-S-IQ2_M.gguf` | 38,628,042,176 | `72fc45471a23d6ff9d7304a3f76f75dcf0daf467035b008d39fb2adc474fdd86` |
| `NemoChonk-Nano-95B-A7B-Preview-Maya-XS-IQ2_XXS.gguf` | 28,444,141,024 | `d6460f16c4a43f21182299713c6679b0d07b6a0619875cb048ae2820b4f6641d` |

```sh
bin/unbiased-strata --engine maya-nemochonk -m "$MODEL" --host 127.0.0.1 --port 8080 \
  --jinja --chat-template-file share/redrock/data/nemochonk/chat_template.jinja \
  -- --backend hip --gpus 0 --max-context "$CTX"
```

Use `--backend cuda` for the CUDA build. Omitting the backend would select Maya's CPU path, so the adapter requires it. The adapter uses serial generation with drafting off. For a build from source use `data/nemochonk/chat_template.jinja` in the checkout, or under the engine's `runtime/share/redrock/`. The template uses `low`, `high` (default) or `max`; `none` and disabled thinking map to `low`, not a hard ban on reasoning. Other placement options are `--cpu-threads`, `--ram-gb`, `--reserve-gb`, `--expert-cache` (MiB), `--prefill-chunk`, `--prompt-cache`, `--kv`, `--kv-streaming` and `--kv-resident`. See the [source boundary](../third_party/maya-nemochonk/PROVENANCE.md).

## Tencent Hy4.1 Flash

Keep these two [AngelSlim IQ2_CH files](https://huggingface.co/AngelSlim/Hy4.1-flash-GGUF/tree/6e4532ba75ed34cb38480222dc72836f37a4693e) together under their published names. Check both digests before serving. The second shard is FP8 E4M3 Engram, not the [Hy4 SQ-64](HY4.md) pack's companion. The old `strata-hy4` engine and its arguments are unchanged.

| File | Bytes | SHA-256 |
|---|---:|---|
| `Hy4.1-flash-IQ2_CH-00001-of-00002.gguf` | 62,736,392,224 | `283f4548832bbd049aaf1545ee720a39aac29398c9062b7ed921cc6d5514a360` |
| `Hy4.1-flash-IQ2_CH-00002-of-00002.gguf` | 63,360,616,128 | `653156720fd560fea0f2c9b9cd5d25bef4b6946008d8624709e88bd3ad693ae3` |

```sh
bin/unbiased-strata --engine strata-hy41-gguf -m "$DIR/Hy4.1-flash-IQ2_CH-00001-of-00002.gguf" \
  --jinja --host 127.0.0.1 --port 8080 -- --gpu 0 --max-context "$CTX"
```

The child checks both sizes and reads the entire 63.36 GB companion for SHA-256 verification at startup. Budget for that I/O. It does not write a verification stamp beside the input. The first shard's SHA-256 is an operator check. The embedded template accepts `low`, `high`, `max` and `no_think`. The adapter selects the companion and disables drafting, session reuse and disk conversation caching. Other placement options are `--ram-experts-gb`, `--vram-experts-gb`, `--engram-cache-mib`, `--chunk`, `--kv` and `--kv-resident`. No edited-prefix or cache correctness claim. See the [source boundary](../third_party/strata-hy41-gguf/PROVENANCE.md).
