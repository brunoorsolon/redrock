# DeepSeek V4.1 Flash 1214 GGUF: keep upstream for now

**Decision (2026-12-29): do not add a Redrock 1214 engine.** Strata is the smaller integration candidate, but it does not offer a GGUF-only GPU build and the exact ISTA files already have a publisher-documented standalone llama.cpp path. Maya has the stronger evidence for its own distinct model and Engram pair, but its packed runner also initializes EXL3 on GGUF startup and pulls in more shared infrastructure. Removing that coupling here would create a downstream engine variant without evidence of a benefit worth maintaining. Redrock's [1017 text engine](DEEPSEEK41-1017.md), packer, template and regressions are unchanged.

## Upstream comparison

| | Strata direct GGUF | Project Maya packed GGUF |
|---|---|---|
| Current source | [v0.2.44 main, `464a7bde`][strata], descended from the [v0.2.39 reintroduction][strata-release] ([tag source `4258c7b2`][strata-tag]). | [v1.2.45 main, `db0d0a23`][maya]. |
| Engine and backend evidence | [`strata-dsv41 --model … --engram …`][strata-cli] reads the files directly into an in-memory index. [Standalone CMake][strata-build] has separate CUDA and HIP builds with toolkit BLAS and a local CPU quant library, without linking ggml or llama.cpp. v0.2.39 shipped Linux x86-64 HIP and CUDA assets and reported R9700 and RTX 3090 runs, but its rows use abbreviated quant labels and do not pin shard or Engram digests. The [v0.2.44 release][strata-current-release] does not attach a `strata-dsv41` asset. | [`maya-ds4 --pack …`][maya-cli] reads an offline index written by [`tools/ds4/pack_gguf.py`][maya-pack]. The [Linux HIP/CUDA build][maya-build] links shared GPU/CPU kernels, speculation and toolkit BLAS; HIP also requires ggml MMQ; [Maya attempts a fused patch and falls back to unpatched sources][maya-mmq]. For the particular Maya-M 1214 variant, upstream reports [HIP on two R9700s][maya-hip] and [CUDA on two RTX 3090s][maya-cuda]. The HIP report records a first-attempt GPU memory fault followed by a successful repeat on v1.2.44 (`ccad2815`); it is not stability evidence or verification of v1.2.45. |
| GGUF-only boundary | The [kernel target][strata-exl-build] always builds EXL3 GPU/CPU code; even a direct GGUF load calls [`x3::prepare` before the GGUF-specific preparation][strata-exl-start]. That is not dormant dispatch: the EXL3 implementation [allocates device scratch][strata-exl-scratch]. No upstream build option was found to remove that dependency for text GGUF. | The [shared kernel library][maya-exl-build] includes EXL3 and the model also calls [`x3::prepare` unconditionally][maya-exl-start] during HIP/CUDA startup. Building only `maya-ds4` does not remove that dependency. It also does not isolate a copy of the runner from the project's shared build and libraries. |
| Licensing and redistribution | [Strata MIT][strata-license]; retain Maya port attribution and [ggml-derived CPU quant notices][strata-quant-license] even without a linked ggml. Vendor runtime libraries retain separate terms. | [Maya MIT and path-specific exceptions][maya-license]; keep ggml and other applicable third-party notices. Do not copy unrelated Maya-Attribution engines or assume the entire monorepo or ROCm/CUDA libraries can be redistributed under MIT. |

Both selected model distributions declare MIT independently of engine code: [ISTA's card][ista-card], [Maya's card][maya-card] and [DeepSeek's base license][deepseek-license]. Keep the applicable copyright and permission notices if redistributing source, binaries, or models. Redrock would not bundle weights, Engram, drafters, projectors, or toolkit runtimes for this evaluation.

### Exact input references (metadata only)

- **Strata / ISTA:** at [ISTA `02631ea9`][ista-files], one concrete text candidate is `DeepSeek-V4.1-Flash-1214-GSQ-RCO-IQ2_XXS-00001-of-00005.gguf` through `…-00005-of-00005.gguf` (shard 1 is metadata) plus `DeepSeek-V4.1-Flash-1214-Engram-IQ4_NL.gguf`: **249,400,979,751 bytes** in total. The [Engram file][ista-engram] is shared across ISTA's 1214 IQ1_S, IQ1_M and IQ2_XXS builds. The [upstream launcher catalog][strata-catalog] follows `main`, not a checksummed release input; this publisher revision is a reproducible candidate, not an attestation of what Strata's release matrix used. For text-only preparation Strata needs all five backbone files together, `--model` pointing to shard 1 and `--engram` naming the exact separate table. No pack conversion.
- **Maya / Maya-M:** use all six files `Maya-M/DeepSeek-V4.1-Flash-1214-Maya-M-IQ3_XXS-00001-of-00006.gguf` through `…-00006-of-00006.gguf` from [the per-variant `75dcbe97` revision][maya-files], not the catalog-wide revision. Q8_0 dense and IQ3_XXS/IQ2_XXS routed experts are in shards 1–4; the matching **1214 Q6_K Engram** is in shards 5–6. All six published sizes and LFS SHA-256 values match [Maya's manifest][maya-manifest] (**333,249,409,156 bytes**, excluding optional companions). For a text-only pack, use `pack_gguf.py --model DIR --shards <all six basenames> --out NEW_DIR` with the six local files isolated from autodiscovered draft/projector files, no `--engram` override, and inspect with `maya-ds4 --pack NEW_DIR --pack-info`. The pack indexes the original GGUFs; it does not copy their weights. The cited HIP run used a drafter; a text-only packaging recipe is not a reproduction of that run.

Neither pair uses 1017 Engram. These are distinct backbone/Engram combinations, not interchangeable just because both use `general.architecture=deepseek41`. For HTTP, ISTA embeds its 1214 template; Maya's packer [prefers a bundled legacy Jinja export][maya-pack-template], but Maya's own server [uses its vendored 1214 encoder][maya-encoder]. The pack export is not proof of 1214 prompt parity.

### Relevant upstream changes

- **Strata, v0.2.39 to current main:** [peer GPU mode][strata-peer] and [decode graph capture][strata-graphs] are new optional modes. [The follow-up guard][strata-graph-fix] prevents graph capture when peer devices are present, including when only one primary device is counted. The current [launcher fix][strata] is about download/launch wiring; the direct reader source is unchanged in this range. SYCL optimizations and launcher machinery do not help a Linux HIP/CUDA text-only join.
- **Maya, current v1.2.45 tree:** [Engram header and geometry validation][maya-engram-fix] checks `engram.bin` length and geometry before reading the arrays and rejects mismatches against `ds4.txt`; [helper teardown][maya-helper-fix] closes a shared-memory cleanup gap. The range leading to v1.2.45 also contains [multi-GPU YOCO staging fixes][maya-yoco-fix], [HIP prompt helper qualification][maya-hip-fix] and a [CUDA 12.0/Volta build fix][maya-cuda-fix]. These are reasons to start a future Maya assessment at the newer source, not to backport the pack format or assume runtime parity. Neither inspected head has advanced since the Dec 28 inventory; this is a targeted source check, not a fully reviewed history or an import.

## HTTP and standalone alternatives

The single-request text wire protocols are close: both upstream runners expose `READY … stop`, `GEN`, `T`, `DONE`, `STOP` and `QUIT`. Redrock [keys its 1017 vocabulary-only path on the executable basename](../frontend/strata_context.cpp#L1429-L1438), while Strata also names its 1214 binary `strata-dsv41`. A future integration needs a distinct package/engine identity and explicit `-m`/native input binding; don't put a different contract behind the existing name. Don't opt in to upstream parallel slots or copy a Python server for the serial C++ adapter.

The 1017 DSML parser recognizes spaced tags, but that is not 1214 prompt parity. In a disposable probe, substituting the exact [ISTA 1214 template][ista-template] (SHA-256 `903df607cc3b40f00e3385cda730c66a2b542489754b9a9d9add88bc7b1a5f6f`) for `TEMPLATE` in the [1017 synthetic adapter fixture](../frontend/tests/dsv41_contract.py) failed before `/health` (`Unexpected token: * of type 22`; template uses Jinja `**` unpacking). That tests template startup, not 1214 token IDs. Separately, both upstream runners detach their stdin reader and leave it reading after queuing `QUIT` ([Strata][strata-reader], [Maya][maya-reader]). That is the reader lifetime pattern Redrock removed from 1017; the [adapter holds stdin open during its exit wait](../frontend/engine.hpp#L219-L237). Require a native QUIT-with-stdin-open check before shipping a 1214 child, not just a successful fake-child shutdown.

**Standalone first for the ISTA pair.** Current [ggml-org/llama.cpp `fb89eb95`][llama] has the [DeepSeek V4.1 graph][llama-graph] and [an actual `--ple` extra-shard path][llama-ple]. ISTA documents `llama-server -m <first trunk shard> --ple <1214 IQ4_NL Engram>` for these same files, plus memory-mapped Engram, the 1214 template and optional drafting. Its published model-quality results used BF16 Engram, not IQ4_NL. No same-input advantage for a Redrock Strata package was established; different placement and paging mechanics alone do not prove one. Maya offers a distinct packed, SSD-backed Q6_K configuration with upstream runs; no standalone equivalence for that exact set is claimed. Use Maya upstream if that specific configuration is required, not as a second Redrock HTTP stack.

## Verification and reopen conditions

At the pinned sources, the CPU-only standalone Strata CMake build passed `ds4_q10_test` (including synthetic direct-reader/Engram cases) and `ds4_mv_arch_test`. Maya's CPU `ds4_engram_check_test` and `ds4_packinfo_test` passed. Redrock's 1017 synthetic pack/HTTP contract and native reader regression passed. The 1214 template probe above failed as described. These checks do not establish GPU compilation or packaging of a Redrock 1214 candidate, numerical fidelity, model capability, or runtime stability. None of those claims are made here.

Reopen for a maintained GGUF-only upstream target that removes the required EXL3 code and initialization, and a named deployment need standalone llama.cpp or Maya does not meet. Start with one pinned text pair and an offline build and notices; then check 1214 vocabulary/template, streamed tool output and STOP/QUIT through a separately named child. Real-model verification belongs to a separately authorized run. Neither implementation justifies an original engine or quantization change.

[strata]: https://github.com/Niko1221/Strata/commit/464a7bde8c67caf98a65a971fa8bc9856720941c
[strata-tag]: https://github.com/Niko1221/Strata/tree/4258c7b218e617ea20a110d298b2611aa7775db7
[strata-release]: https://github.com/Niko1221/Strata/releases/tag/v0.2.39
[strata-current-release]: https://github.com/Niko1221/Strata/releases/tag/v0.2.44
[strata-cli]: https://github.com/Niko1221/Strata/blob/464a7bde8c67caf98a65a971fa8bc9856720941c/engine/src/dsv41/ds4_main.cpp#L115-L124
[strata-build]: https://github.com/Niko1221/Strata/blob/464a7bde8c67caf98a65a971fa8bc9856720941c/engine/src/dsv41/CMakeLists.txt#L12-L95
[strata-exl-build]: https://github.com/Niko1221/Strata/blob/464a7bde8c67caf98a65a971fa8bc9856720941c/engine/src/dsv41/CMakeLists.txt#L257-L272
[strata-exl-start]: https://github.com/Niko1221/Strata/blob/464a7bde8c67caf98a65a971fa8bc9856720941c/engine/src/dsv41/ds4_model.cu#L2993-L3005
[strata-exl-scratch]: https://github.com/Niko1221/Strata/blob/464a7bde8c67caf98a65a971fa8bc9856720941c/engine/src/dsv41/vendor/exl3.cu#L1228-L1257
[strata-reader]: https://github.com/Niko1221/Strata/blob/464a7bde8c67caf98a65a971fa8bc9856720941c/engine/src/dsv41/ds4_main.cpp#L183-L203
[strata-license]: https://github.com/Niko1221/Strata/blob/464a7bde8c67caf98a65a971fa8bc9856720941c/LICENSE
[strata-quant-license]: https://github.com/Niko1221/Strata/blob/464a7bde8c67caf98a65a971fa8bc9856720941c/engine/src/quant/UPSTREAM.md
[strata-catalog]: https://github.com/Niko1221/Strata/blob/464a7bde8c67caf98a65a971fa8bc9856720941c/terminal/data/dsv41-sources.json
[strata-peer]: https://github.com/Niko1221/Strata/commit/bc11153126962b727f7e27977add88656d579c97
[strata-graphs]: https://github.com/Niko1221/Strata/commit/9ee024f870cbba40db222b7fa748a5a2393baaa5
[strata-graph-fix]: https://github.com/Niko1221/Strata/commit/c8adaa689f81088694c2a8d6c4e0812ef6b827e9
[maya]: https://github.com/mw00/project-maya/tree/db0d0a23bd89298e04249e95fef00c9a44aa09bc
[maya-cli]: https://github.com/mw00/project-maya/blob/db0d0a23bd89298e04249e95fef00c9a44aa09bc/src/ds4/ds4_main.cpp#L4896-L4947
[maya-pack]: https://github.com/mw00/project-maya/blob/db0d0a23bd89298e04249e95fef00c9a44aa09bc/tools/ds4/pack_gguf.py#L573-L617
[maya-pack-template]: https://github.com/mw00/project-maya/blob/db0d0a23bd89298e04249e95fef00c9a44aa09bc/tools/ds4/pack_gguf.py#L902-L906
[maya-encoder]: https://github.com/mw00/project-maya/blob/db0d0a23bd89298e04249e95fef00c9a44aa09bc/serve/frontend.py#L167-L181
[maya-build]: https://github.com/mw00/project-maya/blob/db0d0a23bd89298e04249e95fef00c9a44aa09bc/CMakeLists.txt#L1542-L1617
[maya-mmq]: https://github.com/mw00/project-maya/blob/db0d0a23bd89298e04249e95fef00c9a44aa09bc/CMakeLists.txt#L2985-L3025
[maya-exl-build]: https://github.com/mw00/project-maya/blob/db0d0a23bd89298e04249e95fef00c9a44aa09bc/CMakeLists.txt#L1248-L1264
[maya-exl-start]: https://github.com/mw00/project-maya/blob/db0d0a23bd89298e04249e95fef00c9a44aa09bc/src/ds4/ds4_model.cu#L5796-L5808
[maya-reader]: https://github.com/mw00/project-maya/blob/db0d0a23bd89298e04249e95fef00c9a44aa09bc/src/ds4/ds4_main.cpp#L208-L238
[maya-hip]: https://github.com/mw00/project-maya/issues/2309
[maya-cuda]: https://github.com/mw00/project-maya/blob/db0d0a23bd89298e04249e95fef00c9a44aa09bc/README.md#L284-L285
[maya-license]: https://github.com/mw00/project-maya/blob/db0d0a23bd89298e04249e95fef00c9a44aa09bc/LICENSES.md
[maya-manifest]: https://github.com/mw00/project-maya/blob/db0d0a23bd89298e04249e95fef00c9a44aa09bc/tools/ds4/download_1214.json#L93-L122
[maya-engram-fix]: https://github.com/mw00/project-maya/commit/307dd3ef173848cdc5e403742beac2d8fdb27aa0
[maya-helper-fix]: https://github.com/mw00/project-maya/commit/5e9f47037cf84058360c90fef69232b358007644
[maya-yoco-fix]: https://github.com/mw00/project-maya/commit/24ff33f792456e0bf795c7a2016420ee99c592b6
[maya-hip-fix]: https://github.com/mw00/project-maya/commit/3d9cd6b52f4e109ea3eda131c9fc39b81d7e3074
[maya-cuda-fix]: https://github.com/mw00/project-maya/commit/3ce42b4f23c42e7e0ecc1f5d6712fda744757e27
[ista-files]: https://huggingface.co/ISTA-DASLab/DeepSeek-V4.1-Flash-1214-GSQ-RCO-GGUF/tree/02631ea947c2548e52b520d72a8fe63d43804bf5
[ista-engram]: https://huggingface.co/ISTA-DASLab/DeepSeek-V4.1-Flash-1214-GSQ-RCO-GGUF/blob/02631ea947c2548e52b520d72a8fe63d43804bf5/DeepSeek-V4.1-Flash-1214-Engram-IQ4_NL.gguf
[ista-card]: https://huggingface.co/ISTA-DASLab/DeepSeek-V4.1-Flash-1214-GSQ-RCO-GGUF/blob/02631ea947c2548e52b520d72a8fe63d43804bf5/README.md
[ista-template]: https://huggingface.co/ISTA-DASLab/DeepSeek-V4.1-Flash-1214-GSQ-RCO-GGUF/blob/02631ea947c2548e52b520d72a8fe63d43804bf5/chat_template.jinja
[maya-files]: https://huggingface.co/peasantsmith/DeepSeek-V4.1-Flash-1214-Maya-GGUF/tree/75dcbe9759e3632d0d36cc6a437942a9d284c213/Maya-M
[maya-card]: https://huggingface.co/peasantsmith/DeepSeek-V4.1-Flash-1214-Maya-GGUF/blob/75dcbe9759e3632d0d36cc6a437942a9d284c213/README.md
[deepseek-license]: https://huggingface.co/deepseek-ai/DeepSeek-V4.1-Flash-1214/blob/1589ebaad349c28fa53ee02584ff0b48c1728522/LICENSE
[llama]: https://github.com/ggml-org/llama.cpp/tree/fb89eb95f8936e56d5ca22241a37f5cb1075dadb
[llama-graph]: https://github.com/ggml-org/llama.cpp/blob/fb89eb95f8936e56d5ca22241a37f5cb1075dadb/src/models/deepseek41.cpp#L999-L1016
[llama-ple]: https://github.com/ggml-org/llama.cpp/blob/fb89eb95f8936e56d5ca22241a37f5cb1075dadb/src/llama-model-loader.cpp#L699-L716
