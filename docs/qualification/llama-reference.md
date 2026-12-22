# Upstream llama.cpp/HIP reference build (T4, issue #26)

Status: **compiled and identified, hardware unqualified.** This is the separate control for the [#31](https://github.com/brunoorsolon/redrock/issues/31) Qwen4 and [#32](https://github.com/brunoorsolon/redrock/issues/32) Hy4-Flash runs under the [frozen comparison protocol](comparison-protocol.md). The runs with it are recorded in [qwen4-hip-control.md](qwen4-hip-control.md) and [hy4-hip-control.md](hy4-hip-control.md). It shares no source, library or installation with Redrock's engine, whose llama.cpp gitlink is unchanged.

## Selected source

`ggml-org/llama.cpp` tag `b13520`, commit `37ef73b56d010c3ea5de411e6bd9b02542ca9cb9`, unmodified (MIT). The `llama_cpp_reference` entry of [redrock.lock.json](../../redrock.lock.json) holds the commit and tree; the tag is only a label. It is a read-only pin, not a tracked feed.

- **Both models:** its history contains Qwen4 [#33626](https://github.com/ggml-org/llama.cpp/pull/33626) (`74e7f44650e264c311e777cd894e24f9847dc050`) and Hy4-Flash [#32960](https://github.com/ggml-org/llama.cpp/pull/32960) (`c943331339fb503503b21cc490f08d986bfdb1cf`).
- **Why not the stable `v1.2.0`:** that release predates [#32741](https://github.com/ggml-org/llama.cpp/pull/32741), which tunes sparse flash attention for RDNA4. In that PR's own R9700 log, Qwen4's attention shape (256/256, GQA 12, 2,048 selected positions) at 131,072 cached positions runs 14 to 28 times faster than before for batches of 1 to 8. A control without it would be handicapped at the 98,304-token floor. These are upstream's operator timings, not a measurement here.
- **Why not a later build:** rewritten Q2_K, Q3_K and IQ2 matrix kernels arrive from `b13524` (2026-12-19) on and had been upstream for two days at selection. `b13520` has the attention tuning without them. Upstream's `gpu-rocm (gfx1201)` and `hip` checks passed at this exact commit.

Open upstream reports to watch in #31: [#34920](https://github.com/ggml-org/llama.cpp/issues/34920) (Qwen4 output collapse, reported on CUDA with four slots and drafting) and [#34491](https://github.com/ggml-org/llama.cpp/issues/34491) (Qwen4 differs more between any two backends than Qwen3.6, which bears on the noise floor).

## Reconstruct

Use exactly these paths: the HIP compiler stamps every kernel object with an ID hashed from its path, so a build elsewhere works but does not match the recorded digests. `/tmp` is not durable; rebuild after a reboot. The source is fetched explicitly and the build acquires nothing. `--device` takes the ROCr UUID of the R9700, here this host's; it is `GPU-` followed by the card's `/sys/bus/pci/devices/<address>/unique_id`. Provision CMake, Ninja, GCC and the ROCm HIP, hipBLAS and rocBLAS development packages beforehand.

```sh
git init /tmp/redrock-llama-reference/source && cd /tmp/redrock-llama-reference/source
git fetch --depth 1 https://github.com/ggml-org/llama.cpp 37ef73b56d010c3ea5de411e6bd9b02542ca9cb9
git checkout --detach FETCH_HEAD
```

From a Redrock checkout:

```sh
env -i HOME="$HOME" PATH=/usr/bin:/bin python3 tools/llama_reference.py build \
  --source /tmp/redrock-llama-reference/source --out /tmp/redrock-llama-reference/reference \
  --gpu-compiler /usr/lib64/rocm/llvm/bin/clang++ --device GPU-26508202313fa2ac --jobs 14
env -i HOME="$HOME" PATH=/usr/bin:/bin python3 tools/llama_reference.py verify \
  --out /tmp/redrock-llama-reference/reference --device GPU-26508202313fa2ac
```

`build` refuses a source that is not the locked commit and tree or is not clean, and an output that exists or lies inside the checkout. It writes `/tmp/redrock-llama-reference/reference/build.json` last; a directory without it is incomplete. The tools are in `/tmp/redrock-llama-reference/reference/build/bin`: `llama-server`, `llama-bench`, `llama-perplexity` and `llama-tokenize`. Nothing is installed.

`verify` refuses the build unless:

- every built file and library link matches both that `build.json` and the committed [build record](llama-reference-build.json);
- both records are complete enough to repeat the build: the locked source, `gfx1201`, exactly this tool's build commands, a version for every build tool, the build packages and the environment;
- the device code is for `gfx1201` alone, both model architectures are present and `llama-server` reports the pinned commit;
- the loader takes every library of the build from the build;
- `--device` makes the R9700, and no other GPU, visible to the built tools that `build` and `verify` run. Any device masks already in the environment are ignored, and an index is refused because it can move to another GPU.

It prints two kinds of difference from the committed record without refusing them, because [the host moves forward](../KERNEL_POLICY.md): `build_differences` (paths, tools, packages or environment that produced this build) and `host_library_drift` (libraries it loads now). The second comes from what the loader opens during `llama-server --list-devices`, including the code-object library that HIP loads only once it sees a GPU. Keep that output with each run. A changed package can change the built files; then review the difference and commit a new record instead of bypassing the check.

## Run

Start every control run from a clean environment, in the same way as `verify`, with `--offline` and an absolute path to a local model:

```sh
env -i HOME="$HOME" PATH=/usr/bin:/bin ROCR_VISIBLE_DEVICES=GPU-26508202313fa2ac HIP_VISIBLE_DEVICES=0 \
  /tmp/redrock-llama-reference/reference/build/bin/llama-server --offline -m /absolute/path/to/model.gguf
```

`--offline` is required for all four tools. Without it, a remote model setting can start a download over plain HTTP even when `-m` names a local file, and `llama-server` then overwrites that file. The clean environment removes the `LLAMA_ARG_*` settings, which can name a remote model, and `LD_LIBRARY_PATH`, which takes precedence over the build's own library path.

## Recorded build

[llama-reference-build.json](llama-reference-build.json) holds the exact commands, environment, compiler versions, file digests, host libraries, and the packages that own the compilers, linkers, headers and device libraries it used. Links are recorded by their target. Observed on 2026-12-21, on kernel `7.3.9-200.fc44.x86_64`:

- Five clean builds at the paths above, from two separate fetches and each in a namespace without network access, produced identical digests for all 14 files.
- `verify` passed on the recorded build: 14 files and 14 links, no build differences and no host library drift. It refused a changed byte in `libllama`, a missing `libggml-cpu.so.1` link while a copy of that library was available elsewhere, a build library taken from another directory, a record with another architecture, no commands or no tool versions, a host where HIP saw no GPU, and `--device` naming an unknown GPU or an index. Its device check also refused the integrated GPU alone and both GPUs together. It reported a substituted `libamd_comgr.so.3` as drift, with the path that was loaded.
- With a loopback HTTP server as the remote, `llama-server`, `llama-perplexity` and `llama-tokenize` contacted it when `LLAMA_ARG_MODEL_URL` was set and `-m` named a local file, and `llama-bench` did with `-hf`; `llama-server` replaced the local file. With `--offline` none of the four sent a request and the file was unchanged.
- `llama-server --list-devices` with only the R9700 selected listed only the Radeon AI PRO R9700. Every library the loader reported came from the build or from the recorded host packages. rocBLAS also reads its `gfx1201` kernel files from `/usr/lib64/rocblas/library`, which belongs to the recorded rocBLAS package.

Deliberate differences from upstream's default recipe:

- The CPU backend targets AVX-512 with VBMI, VNNI and BF16, plus AVX-VNNI, by explicit flags rather than by detecting the build machine. It does not run on CPUs without them.
- There is no web interface and no OpenSSL. That blocks HTTPS downloads only; `--offline` blocks the rest.
- `RUNPATH` is exactly `$ORIGIN`.

Not established here: numerical correctness, model loading, memory fit, throughput or context capacity on the R9700. Those belong to #31 and #32.
