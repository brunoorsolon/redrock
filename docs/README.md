# Redrock documentation

[Choose a model and engine](../README.md#choose-an-engine) · [Build from source](BUILD.md) · [Engine protocol](PROTOCOL.md)

## Use a release bundle

1. Open [Releases](https://github.com/brunoorsolon/redrock/releases). Choose the Linux x86-64 archive for your GPU architecture. A tag can exist before its assets finish building. If `SHA256SUMS` is absent, the download set is incomplete.
2. Download the binary archive, its build and runtime JSON files, and `SHA256SUMS` into a new directory. See [asset names](../RELEASING.md#automated-validation-and-asset-builds). GitHub’s automatic archives are source, not binaries.
3. Verify the files before unpacking. For example, with the three downloads for `gfx1201`:

```sh
set -e
archive=redrock-1.2.0-linux-x86_64-gfx1201.tar.gz
for file in "$archive" 1.2.0.json 1.2.0-runtime.json; do
  awk -v file="$file" '$2 == file { print }' SHA256SUMS | sha256sum --check --strict -
done
tar -xzf "$archive"
BUNDLE="$PWD/${archive%.tar.gz}"
```

4. Check the runtime inventory against the host. For [AMD HIP](AMD_HIP.md), select the included ROCr library for the process. For NVIDIA, provide the CUDA runtime, cuBLAS and driver and leave `libstrata_kq.so` beside the engines.
5. Use the adapter and engine from the same `bin/` directory. Keep model files separate. The [HTTP example](../README.md#serve-a-model) binds to loopback. `GET /health` checks readiness; `GET /v1/models` lists the served model. Serving defaults to one active generation. See [parallel text serving](BATCHING.md) for opt-in, capacity discovery and recovery.

## Find the right instructions

| Question | Reference |
| --- | --- |
| Which inputs, companion files and arguments? | [Engine and model guides](../README.md#choose-an-engine) |
| How do I call an engine without HTTP? | [Token protocol](PROTOCOL.md) |
| Where does the wrapper put files? | [Source builds and optional conversion](BUILD.md) |
| What actually ran on hardware? | [Evidence by model](roadmap/README.md#capability-inventory) and [what the results mean](../CONTEXT.md) |
| What does Redrock maintain? | [Scope decision](adr/0001-upstream-first.md) and [roadmap](roadmap/README.md) |
| How do I check an upstream or prepare a release? | [Sources and update procedure](../UPSTREAM.md), [release process](../RELEASING.md) |

## Historical material

[Qualification records](qualification/README.md) describe particular builds, not current defaults. The original [grading specification](CORRECTNESS-PLAN.md) is a hash-pinned test input, not a work plan. The [upstream inventory](upstream-capabilities.md) records a point-in-time comparison. Binary packages include the entry guides, not the full source or qualification archive. For deeper links, use the repository at the source commit named in your build manifest. For older design notes cited in inherited code comments, use the [imported documentation at its original revision](https://github.com/robertkarl/UnbiasedStrata/tree/9f75192287c2abf88c77da3b4b6f54ccee01db83/docs).
