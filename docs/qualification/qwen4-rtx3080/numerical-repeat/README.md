# Qwen4 numerical rerun on z20 (#87)

Measured 2026-12-27, 13:10–13:33 UTC (model and memory runs). [#81](../../qwen4-rtx3080.md#does-the-output-repeat-81) found inconsistent reads on the host. This rerun supersedes the [#64 numerical measurement](../../qwen4-rtx3080.md#numerical-comparison) and confirms the [#67 references](../../qwen4-cuda-control.md#reference-outputs). It does not update speed, HTTP, or long-context results.

## What ran

z20, Ryzen 7 7800X3D, Linux `7.3.10-5-omarchy`, NVIDIA driver `620.85.02`, RTX 3080 20,480 MiB (`GPU-81c383ac-6537-0a43-cf95-47a50b07d46c`, CUDA capability 8.6). The owner approved an exclusive 60-minute window, 19 GiB whole-card VRAM, 44 GiB cgroup memory, no swap in the attempt scopes, and an 8 GiB available-RAM floor. Highest sampled VRAM was 17.25 GiB; the highest recorded cgroup peak was 14.02 GiB, and the lowest available RAM sample was 51.20 GiB.

These SHA-256 values matched the pinned inputs before running:

| Input | SHA-256 |
| --- | --- |
| Redrock `strata-poly-qwen4`, CUDA 86 candidate `080c577` | `93c482d25525ee5a8136abcbbbb0c07f0327803fb1ed9bdc41fa9dc6f417b949` |
| `llama-dump`, #67 build | `699b146e961ae2f2e4cf9a87e97047ba0410b20f8bc550e510d10303f59858eb` |
| IQ3_XXS model | `6c9edd5ee7913f23bb57160408b0f9c7acf9d92354b84dcaba7bdbc0a0e5b033` |
| BF16 n-gram table | `7acac59cc1bc60d702b85cb99bee81f9912a011b91e6051f836af5d45f70ad49` |

All hashed binaries and shared libraries in the [#67 build record](../../qwen4-cuda-control/build.json) also matched. The unchanged [reference runner](https://github.com/brunoorsolon/redrock/blob/3b8dfcbf068cd2af910655c145af05402aacb85a/docs/qualification/qwen4-cuda-control/references.py) was fed copies of #67's committed prompt and answer IDs, not asked to generate new inputs. It forced the same answer on both backends. As in #67, `text-84k` has a CUDA reference but no CPU counterpart. The [engine runner](https://github.com/brunoorsolon/redrock/blob/3b8dfcbf068cd2af910655c145af05402aacb85a/docs/qualification/qwen4-rtx3080/run.py) used the same IDs and #64 settings (`--max-context 131072`, 2,048 MiB reserve, no drafting), with a new process for each sequence and pass.

## Evidence

- [`ram-before.txt`](ram-before.txt) and [`ram-after.txt`](ram-after.txt): zero differing blocks, first 14 GiB and 40 passes on each check. This checks repeatability of reads, not all of system memory.
- [Reference and memory attempts](reference-and-memory-attempts.json): 24 CUDA, 23 CPU and 2 memory checks, all passed. [Reference drift](reference-drift.json) lists the bit-for-bit match per backend and sequence. The comparison verified both generations of full-logit files against their recorded SHA-256 values. The regenerated top-20 files and IDs are byte-for-byte unchanged, and the published summary adds only rerun provenance.
- [Engine attempts](engine-attempts.json): all 48 passed, two per sequence. Both passes emitted byte-identical `top` rows for all 3,072 steps. [First score](score.json) and [second score](score-repeat.json) apply to both generations of references and limits because the regenerated inputs to the scorer were identical.

The attempt files record argv, environment, timings, limits and log hashes; the raw logs and full logits remain on z20 in `~/.local/share/redrock/evidence-87.lpf4vx`. The historical #64 and #67 evidence remains intact. No model or memory attempts failed. In post-processing, the initial compaction command passed arguments the subcommand does not accept, a retry mistook its aggregate JSON for a per-attempt record, and the first repeat scoring invocation needed `--suffix=-repeat`; all were corrected without running the model again.
