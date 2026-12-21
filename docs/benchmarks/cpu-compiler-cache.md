# CPU validation compiler cache evaluation

**Recommendation: pilot a bounded compiler cache for hosted CPU validation in a separate change.** On the same GitHub runner and revision, a restored cache cut validation from 258.13 s to roughly 36 s including restore (86% less time); an empty cache cost about 13 s extra including save. That merits a pilot, not permanent activation: measure real PR hit rates and net savings across commits, and turn it off if toolchain changes or cache churn erase the benefit. This evaluation did not change production CI or release builds. See [#55](https://github.com/brunoorsolon/redrock/issues/55).

## Method

All three modes use `bash ci/validate.sh` at Redrock `8f924a7f4933a39c9ac4a8742dd690c3cd1c7962` with llama.cpp `db1f382bb25f9cc481893105dbead09c86a52f01`, fresh sibling build directories and four Ninja jobs. The warm directory is built after restoring the empty run's saved cache into a separate directory; no build outputs are restored. Each runner executes the modes once in sequence; OS filesystem caches were not reset. The [earlier two-job run](https://github.com/brunoorsolon/redrock/actions/runs/50789528541/job/156735968230) is context, not a control.

Ccache is attached at CMake configure time only, through explicit C and C++ launchers. Exporting the launcher variables for the entire script failed the Python tools' build-environment checks; the trial kept those checks intact and scoped the launcher to CMake. The hosted control also sets `GGML_CCACHE=OFF` to prevent ggml from discovering the installed ccache automatically. Both trials use a 256 MiB ccache limit, `compiler_check=content`, and no sloppiness settings.

## GitHub-hosted result

[Hosted run log](https://github.com/brunoorsolon/redrock/actions/runs/50849486940/job/156942436773) (steps: **Uncached validation**, **Empty-cache validation**, **Save trial cache**, **Restore trial cache**, **Warm-cache validation**) · [Trial workflow](https://github.com/brunoorsolon/redrock/blob/f0abaaff77262e8454874272668df7438799ae11/.github/workflows/issue-55-cache-trial.yml)

GitHub-hosted Ubuntu 24.04 image `20261129.29.1`, AMD EPYC 9V74, four vCPUs, GCC 13.3.0, CMake 3.31.6, Ninja 1.13.2, Python 3.11.18, ccache 4.9.1. Build time sums both `cmake --build` calls, including Ninja work other than compiler invocations. Validation is timed from `bash ci/validate.sh` start through the last test. Cache action wall times are provider step durations at whole-second resolution; they include packaging or extraction as well as network transfer.

| Mode | Build | Validation | Cache action | Total per mode, excluding shared setup | Hits / launcher calls | Local cache disk usage |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| No launcher | 224.34 s | 258.13 s | — | 258.13 s | — | 0 |
| Empty | 236.97 s | 268.93 s | ~2 s save | ~271 s | 0 / 266 (0%) | 18,460,672 bytes |
| Warm | 2.26 s | 35.25 s | ~1 s restore | ~36 s | 266 / 266 (100%) | 18,460,672 bytes |

Actions transferred a 14,757,930-byte archive. The combined three-mode job took 596 s, including 27 s of shared setup, checkout and dependency installation by step timers. Separate per-mode jobs and the incremental cost of installing ccache were not measured. The empty mode started with no cache directory and passed; the warm mode required an actual remote restore after moving the original cache out of the way. All three modes passed the same 126 Python tests, 48 CTest cases, four standalone tests and frontend e2e, with the same exclusions described below.

The hosted warm run saved about 222 s against the uncached run. By contrast, the Fedora trial saved 34 s and could cache only 29% of launcher calls. Do not extrapolate the hosted hit rate to a new compiler/image or changing PR source; the trial also did not measure cache eviction or network variance.

## Local timings and correctness

[Local run and invalidation log excerpts](cpu-compiler-cache-local.txt), including ccache counters and object digests.

Fedora 44 x86-64, Ryzen 7 9800X3D, GCC 16.2.1, CMake 4.3.0, Ninja 1.13.2, Python 3.11.18, ccache 4.12.3. Build time is the sum of the two `cmake --build` calls, including Ninja scanning and linking. Validation wall time includes configure, tests and cache handling, but not checkout or dependency setup. Tar/zstd was timed on local tmpfs; it is not a network transfer measurement.

| Mode | Build | Validation wall | Cache handling | Hits / cacheable calls | Local cache disk usage |
| --- | ---: | ---: | --- | ---: | ---: |
| No launcher | 119.67 s | 148.21 s | — | — | 0 |
| Empty | 127.40 s | 156.25 s | 0.01 s pack | 0 / 118 (0%) | 7,270,400 bytes |
| Warm | 85.35 s | 114.03 s | <0.01 s unpack (reported 0.00 s) | 118 / 118 (100%) | 7,270,400 bytes |

Archive: 5,603,240 bytes. The local warm run saved 34.18 s (23.1%) end-to-end; the missing-cache run completed successfully and cost 8.04 s (5.4%) more than no launcher. Even with 100% of cacheable calls hitting, only 118/411 compiler invocations hit; 293/411 were rejected as unsupported compiler options. The GCC 16/CMake build uses scanned C++ rules with `-fmodules-ts` and `-fmodule-mapper` for llama.cpp targets; these rules are not equivalent to the unscanned CPU test object rules.

The local logs show the same 126 Python tests, same set of 48 passing CTest cases, four passing standalone tests (`engine_test` against `fake-engine.py`, `literals_test`, `picture_cache_test`, `hy4_sampling_test`) and passing frontend e2e in all modes. The only configured CTest exclusions were `expert_parity` and `pool_test`, which require the private expert pack. No real model or GPU validation was part of this CPU trial.

### Invalidation log excerpts

Each row comes from `cmake --build <fresh-dir> --parallel 4 --target <object paths>` with stats reset by `ccache -z` beforehand and read with `ccache -sv`. Each probe starts with the original warm entries and changes one input. The probe working tree and pin were restored afterward.

| Probe | Hits / misses / uncacheable | Observed objects |
| --- | ---: | --- |
| Unchanged inputs | 3 / 0 / 1 | `conversation_file.cpp.o`, `conversation_file_test.cpp.o` and `ggml.c.o` hit; scanned `mtmd-helper.cpp.o` compiled without a cache entry. |
| Append a `static_assert` to `conversation_file.hpp` | 1 / 2 / 0 | Both conversation objects missed and compiled; unrelated `ggml.c.o` hit. The no-op assertion preserved the resulting bytes. |
| Move llama.cpp pin from `db1f382bb` to `213a3778e9d147eb9806495433fa648fb1b324ac` | 1 / 1 / 1 | `ggml.c.o` missed after the generated ggml version header changed; the changed `mtmd-helper.cpp.o` rebuilt without a cache entry. Both output objects differed; the conversation test object hit. |
| GCC/G++ 16.2.1 → 15.3.1 | 0 / 2 / 0 | `conversation_file_test.cpp.o` and `ggml.c.o` missed and compiled with GCC 15; both output objects differed. |

## Rollout boundary

If trialed again, cache only `CCACHE_DIR`, never a build tree, and cap it at 256 MiB per cache. Use an explicit runner OS/image, architecture, toolchain, ccache version and validation-config namespace and enforce a small retention budget for remote archives; the ccache limit is not a repository quota. Prefer a trusted `push` on protected `main` as the sole shared cache writer, with public-source-only contents and a restore-only step for PRs. Skip saving on PRs. Do not grant a privileged event cache writes while it checks out or executes PR code, or let a trusted job restore PR-produced caches. GitHub [scopes pull-request caches to the PR merge ref](https://docs.github.com/en/actions/reference/workflows-and-actions/dependency-caching#restrictions-for-accessing-a-cache); keys alone are not permissions, and a fork PR can read base caches. For release builds, leave the launcher and cache transfer entirely disabled, including when a release calls the shared validation workflow. A restore miss should continue with an empty cache.
