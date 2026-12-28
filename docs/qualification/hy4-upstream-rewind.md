# Strata Hy4 edited-prefix rewind: defer the backport

[ADR 0001](../adr/0001-upstream-first.md) · [Capability inventory](../upstream-capabilities.md#inference-and-serving) · [B1 token fixtures](hy4-prefix-b1.md) · [B2 state and protocol evidence](hy4-prefix-b2.md)

**Keep exact-extension reuse and fresh prefill for edits.** Strata has a real in-memory rewind mechanism, but its bound can admit an edit after a shorter request has left needed sliding-window rows overwritten. The prompt-end snapshot copies the same deficient ring. That is a blocker in the upstream implementation, not a conclusion inherited from #96. A live-only slice with stricter eligibility is plausible without a new graph, but it does not resolve the upstream no-draft parity failure or constitute a verified backport. Import no code or dependency changes.

## What maps to Redrock

- **Source and inputs.** [Strata v0.2.20 introduction][intro] is an ancestor of [audited head `464a7bd`][head]. [Upstream PR #6527][pr] reports Linux HIP `gfx1200` with native Hy4-Flash SQ-64, Engram and optional DFly2, not the separate Hy4.1 GGUF path. Strata code is [MIT][license]; Redrock's [pinned SQ-64 and linked Engram-Q8][local] are separately licensed under the Tencent Hy License v1.0. Redrock's target for this comparison is text-only `strata-hy4 --serve` on `gfx1201`, with drafting off. The upstream report does not verify the Redrock artifact or backend configuration.
- **State and ownership.** [Strata's serve loop][serve] keeps exact extension as the first choice. With `--conversation-cache-dir` enabled, it tests the live ring and one pinned-host copy of all SWA layers taken at prompt end. It computes the exact token longest common prefix and [selects][cache] `s = min(LCP, ring_position, incoming_length − 1)` when `ring_position − s <= ring − window − 32`. It leaves chronological sparse KV and per-position `iv/ig` in the same runner. The [retained graph](../../src/hy4flash/run/hy4_graph.hip.h#L1711-L1770) regenerates a four-position pool when the resumed chunk completes it; the [indexer](../../src/hy4flash/run/hy4_indexer.hip.h#L95-L154) excludes the query's own group from pooled scoring and selects only causal positions. These are compatible state layouts, not proof that the ring still owns its rows or that a changed chunk split is numerically equivalent. No cross-client ownership is established by matching IDs; this comparison is for one owned text session.
- **Fallback and STOP.** [Disk read failure][disk] resets the selected start to zero in the upstream serve loop; that path is out of scope and does not detect a stale but readable in-memory ring. Upstream's partial-prefill STOP clears `fwd` but [does not drain the queued Engram lookup][cancel] before the next request can replace the token buffer it borrows. Redrock's [existing STOP path](../../src/hy4flash/run/hy4_serve.hip.h#L409-L414) waits for that work and invalidates pending lookups. After decode STOP, committed work can remain; logical `fwd` does not describe every physical ring write. Keep Redrock's existing handling and prove clean follow-ups before any new rewind path.
- **Corrections checked.** The only post-introduction change to `hy4_convcache.h` in the audited range is [`2d6014e6`][cuda], a CUDA copy-kind alias. The selector, prompt-end copy and in-memory restore decision are unchanged at the audited head. [`d45549e0`][gguf] adds the separate GGUF path, including Engram changes; its [session HTTP test][session-test] covers host parking, queued disconnects and optional sparse eviction, not this legacy HIP rewind sequence. [`1fc7ca50`][control] changes cache sizing in Control, not the legacy HIP ring. This was a targeted check of those paths, not a feed-wide audit or an update to source pins.

## A shorter prompt can leave a hole in the next window

Use the existing B1 `equal-length` seed (A, 8,192 IDs), the B2 `prefill-follow-up` (`A[:4300]`), and the B1 `boundary-edit-512` (an 8,192-ID edit of A). Evaluate them in that order, with upstream cache enabled, no initially parked history, drafting off and a one-token output cap so none of the emitted IDs is forwarded. Chunk 4,096 plus window 512 gives a 4,608-row SWA ring. A CPU probe compiled the unchanged upstream `rewind_limit`, `start_for` and `common` bodies from both pins and tracked absolute positions written through `pos % 4608`, as in the [MLA writer](../../src/hy4flash/run/mla_attn.hip.cpp#L110-L133). Both pins gave the same result:

| Request | Upstream reuse decision | Physical ring consequence |
|---|---:|---|
| A | 0 | After writes through position 8,191, live ring covers positions 3,584–8,191. |
| `A[:4300]` | 4,299 | The 511 history rows needed by the last query still exist. Only position 4,299 is rewritten. Upstream now labels both the live ring and the copied ring with extent 4,300. Neither copy has regained positions 1–511. |
| A edited at 512 | **512** | With the new label, `4300 − 512 = 3788 <= 4064`. The first resumed query needs positions 1–511, but slot 1 still holds position 4,609. The first resumed chunk writes positions 512–4,607 and does not repair slot 1. |

As controls, the direct A→edit-at-512 sequence rejects rewind (`8192 − 512 > 4064`), A→edit-at-8191 selects 8,191, and B1's short exact extension still selects 57. The upstream guard first admits an edit at 4,128 from the 8,192 seed, so B2's edit at 4,097 is not a positive control for this selector. These are branch and slot-address observations, not GPU output results. Copying after the shorter request cannot recover overwritten rows, and the erroneous match is accepted before any fresh fallback can run.

## Evidence and revisit condition

The unchanged B1 public-ID replay reproduced its [12-row digest](hy4-prefix-b1.md#reproduce-offline); the B2 real CPU adapter with the scripted child reproduced its [40-row digest](hy4-prefix-b2.md#reproduce-offline), including both cancellation and follow-up cases. The latter used the pinned `db1f382` vocabulary fixture and an adapter built at `18b68e4` (no build or adapter source difference from evaluation base `0e95dff`). Neither replay executes Hy4 state. No executable changed in this recommendation.

[Upstream PR #6527][pr] also reports that **rewind without DFly2 first differed from full prefill at generated token 10**. Its suggested explanation (history-dependent CPU/GPU expert placement) is a hypothesis; it does not isolate cache restoration from prefill geometry or establish a correct result. Do not equate that observation with the slot-address counterexample above. Numerical fidelity remains unproven for an adapted Redrock path; native recovery, endurance and model capability are not established by the CPU checks.

Revisit when a corrected upstream slice tracks which SWA rows actually survive consecutive rewinds (or rejects shortened histories), owns its sparse state, and drains canceled prefetch before accepting another request. A conservative live-only slice could reject shortened histories and skip the snapshot and SSD code, but still needs evidence: use the existing IDs for exact extension, a safe late edit, the consecutive-rewind reject and both STOP follow-ups. For the late edit compare fresh, same chunk geometry without restore and restored lanes with the same IDs and pinned inputs under the [B2 proof conditions](hy4-prefix-b2.md#what-an-upstream-solution-would-need-to-demonstrate). No new engine, cache algorithm or GPU campaign is proposed here.

[intro]: https://github.com/Niko1221/Strata/commit/7a2b207b12d11c4a0260109fce66ab79cd98acd9
[head]: https://github.com/Niko1221/Strata/tree/464a7bde8c67caf98a65a971fa8bc9856720941c
[pr]: https://github.com/Niko1221/Strata/pull/6527
[license]: https://github.com/Niko1221/Strata/blob/464a7bde8c67caf98a65a971fa8bc9856720941c/LICENSE
[local]: hy4-http.md#setup-and-controls
[serve]: https://github.com/Niko1221/Strata/blob/464a7bde8c67caf98a65a971fa8bc9856720941c/engine/src/hy4flash/run/hy4_serve.hip.h#L485-L530
[cache]: https://github.com/Niko1221/Strata/blob/464a7bde8c67caf98a65a971fa8bc9856720941c/engine/src/hy4flash/run/hy4_convcache.h#L88-L135
[disk]: https://github.com/Niko1221/Strata/blob/464a7bde8c67caf98a65a971fa8bc9856720941c/engine/src/hy4flash/run/hy4_convcache.h#L239-L279
[cancel]: https://github.com/Niko1221/Strata/blob/464a7bde8c67caf98a65a971fa8bc9856720941c/engine/src/hy4flash/run/hy4_serve.hip.h#L530-L575
[cuda]: https://github.com/Niko1221/Strata/commit/2d6014e61ce741dc1e3587c763b2b0ae41ca9561
[gguf]: https://github.com/Niko1221/Strata/commit/d45549e002add53344669b935dd1866977e96982
[session-test]: https://github.com/Niko1221/Strata/blob/464a7bde8c67caf98a65a971fa8bc9856720941c/tools/hy4_flash/session_http_test.py
[control]: https://github.com/Niko1221/Strata/commit/1fc7ca502da632e063e9cf4adf6fcf83e879d6ef
