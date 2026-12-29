# Reproduce the retained #159 observation

This is a diagnostic/replay artifact, never a build input to the shipped engine. The H1 run uses the [frozen protocol](../hy4-rewind-feasibility.md), pinned artifacts and separately coordinated admission on c34. Local raw receipts include guarded controller/driver versions and exact commands. Read those with the manager before any real run; this recipe grants no live authorization.

## Isolated build and native witness

1. In a separate local checkout of `2a9553d6fdeeb24b8fc6d94263f6a7983a5dd22d` with the locked, already present dependency, apply [`diagnostic.patch`](diagnostic.patch) and commit the same diagnostic tree locally. Run `python3 tools/redrock.py build --engine strata-hy4 --backend hip --arch gfx1201 --gpu-compiler /usr/lib64/rocm/llvm/bin/clang-20 --jobs 3 --candidate <external-scratch>` from that checkout. Do not copy the resulting tests, observer source or binaries into a shipping checkout. Current installed inputs and rollback stay untouched.
2. Reconstruct the frozen seed/edited arrays from the versioned public IDs and verify their hashes. Use the exact native scope command from a retained attempt, not a bare interactive runner. Enable `RR159_OBSERVE=1`. For M, `RR159_SCHEDULE=4096,204`, and no seed GEN. For the isolated frozen lanes, `RR159_FREEZE=1` in each process after initial placement. F/M start at zero; R seeds short with cap 1, then sends the exact edited target. Teacher lanes set `RR159_TEACHER=766,6594,198`; the second request in R and only request in F/M has cap 4 to enter the isolated forced loop. This observer emits a synthetic `DONE ... length` with no generated output **only** for that teacher loop; never report it as the greedy result. Counterorder as in frozen docs.
3. Key `OBS` records by request, absolute `p0`, `T` and layer. Require 42 writers per synchronized forward, physical SWA ring `p % 4608`, chronological sparse KV and iv/ig rows, and full groups of four pooled rows. Compare `state boundary` to `before` and `consume` inside R; compare the matching logical byte ranges across processes rather than addresses. Capture matching logical expert IDs and raw `moe` active-pair digest at the applied table, actual launch grid and choice, key list ordering, owner/request digests and Engram slot completion. For the stock counterexample compare exactly the frozen A → short → early edit; restore no state. For positive HTTP verify real loopback listener peer and native adapter closure; native diagnostic packets and actual `/completion` returned values are recorded separately.
4. Copy the native observer's exactly five FP32 arrays to the frozen five-row NPY order `4095,4299,4300,4301,4302`. The 4,095 capture in R comes from the contributing seed. Verify original row digest and absolutely positioned teacher against the supplied IDs. Run `score_rows.py hip-to-hip F.npy R.npy 4095:0:0 4299:1:1 4300:2:2 4301:3:3 4302:4:4` and analogous F/M and M/R; require all five rows and keep nonzero exits. State, dispatch and ownership remain separate and not inferred from KL.

## Independent CPU transport

Use the #157 output-only [`cpu-logit-tail.patch`](../hy4-rewind-feasibility/cpu-logit-tail.patch) and the [frozen CPU recipe](../hy4-rewind-feasibility.md#reproduction-and-admission-notes) on the same retained PolyStrata revision. In the external scratch copy of `include/strata/ngram/hy4_engram_reader.hpp` and `src/ngram/hy4_engram_reader.cpp`, apply [`cpu-engram-direct.patch`](cpu-engram-direct.patch) with `patch -p1 --fuzz=0`. Prepend that scratch include directory and compile the scratch reader instead of upstream reader. It changes no activation, cached row or model arithmetic; model descriptor metadata are unchanged. Rehearse exact 4 KiB aligned direct reads, metadata validation and short-page refusal before connecting it to the guarded oracle. Retain two independent CPU attempts if eligible, exact 208-row output and first five-row repeatability. Use the published scorer's `cpu-to-hip` mapping without source edits: `4095:0:0 4299:204:1 4300:205:2 4301:206:3 4302:207:4`. CPU-to-HIP scores cannot override failed HIP-to-HIP scores.

## Stock after removal

Verify that the historical rollback exactly restored the tree from before #158. This comparison is independent of later changes on `main`:

```sh
git diff --exit-code 507a898d1c71c98f237ed4d71e96d72e52a9d69b d49895fd4a2bc2c7b5df821446636c8116929c37
```

Separately, from the repository root with `HEAD` at the promotion candidate, compare against the synced `main` baseline that includes #162. The diff must be empty outside the #157 and #159 evidence:

```sh
git diff --exit-code e19b57d56ae5914ff07a783384d01a05306c64c4 HEAD -- . \
  ':(exclude)docs/qualification/hy4-rewind-feasibility.md' \
  ':(exclude)docs/qualification/hy4-rewind-feasibility/' \
  ':(exclude)docs/qualification/hy4-rewind-result.md' \
  ':(exclude)docs/qualification/hy4-rewind-result/'
```

Confirm source stock line input, exact extension and edit reread. The prior qualified package native and real HTTP runs are separate positive evidence on the pinned artifact; the rollback doesn't claim a new hardware configuration or run the diagnostic binary as stock.
