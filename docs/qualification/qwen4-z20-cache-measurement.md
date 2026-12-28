# z20 Qwen4 cache measurement (#112)

**Ordinary and parking results are trusted; retained-miss attribution is incomplete and untrusted.** In two counterordered rounds the canonical **extension** changed its output at the first ID when it reused the long prompt. The canonical **edit** took the corrected grid rewind and matched its isolated fresh control in both rounds. These are separate outcomes: the edit match does not erase the extension failure.

This standalone [#112](https://github.com/brunoorsolon/redrock/issues/112) record belongs to [#99](https://github.com/brunoorsolon/redrock/issues/99) and uses the [shared #106 replay](qwen4-cache-replay.md). Reviewed evidence: [ordinary 006](https://github.com/brunoorsolon/redrock/issues/112#issuecomment-8147143153) and [parking 007](https://github.com/brunoorsolon/redrock/issues/112#issuecomment-8147277492). This is a one-host controlled diagnostic, not a new [#64 qualification](qwen4-rtx3080.md), a performance qualification, or evidence about HIP, Hy4, or another device. No installed engine, adapter, or model was changed.

## Results by qualification question

| Question | Result |
| --- | --- |
| Numerical fidelity | **Unproven here.** No independent same-weight numerical reference or tolerance test was run. Fresh #87 memory checks gate the evidence, not numerical equivalence. |
| Engine and protocol correctness | **Failed exact output equivalence for the canonical warm extension** in both rounds. Chat opt-outs and latest-state continuation, canonical edit, confirmed mid-prefill cancellation and the next request, and parked restore and eviction passed their tested checks. No stale-state or numerical mechanism is established. Retained-miss attribution remains unproven: neither retrospective bracket completed with trusted evidence. |
| Operational stability | **Observed for the trusted 006 and 007 brackets only:** all requested arms terminated and their owned process/GPU scopes cleared. No uptime claim; other attempts were interrupted or had incomplete evidence, including retained 008 and 009. |
| Model capability | **No grade.** Synthetic protocol answers and retained historical misses are not a coding or general capability assessment. |

## Setup and evidence boundaries

| Item | Exact measured configuration |
| --- | --- |
| Host and device | z20, x86-64, kernel `7.3.10-5-omarchy`; GeForce RTX 3080, 20,480 MiB, compute capability 8.6; driver `620.85.02`, CUDA runtime `13.5.37`, cuBLAS and cuBLASLt `13.10.0.20`. Device selection was bound to one UUID (ASCII SHA-256 `a68ae83f3e6102e1cf398f5dee7a39b49f98511dacdfe7fe9c82ea8f59cc8518`). |
| Native engine | Reviewed [#136](https://github.com/brunoorsolon/redrock/pull/136) source `28070e71b6a662317aee10aac5a2e0317168c8e7`, vendored Qwen4 tree `b731eede8e44a64198f5a403fee2c5204d87bf8c`, integration merge `4b6c675e52067f39fd22d2eccb852e4a495d2d1a`; existing CUDA `86` ELF SHA-256 `2506f78eba0d43257024e5b185bd72afeeea031542de2b1c944b00b66bc244cf`. This is a measurement dependency, not an engine merge or promotion. |
| HTTP adapter | **006/007:** unmodified post-#90 frontend at `28070e71b6a662317aee10aac5a2e0317168c8e7`, built CPU-only against locked llama.cpp `db1f382bb25f9cc481893105dbead09c86a52f01` with the [#29 Qwen4 tokenizer backport](https://github.com/brunoorsolon/redrock/issues/29); ELF SHA-256 `95bec759b8b2f33887cabbe424f82712df61eb8d0dae48507b7b18b8dea06ecd`. **Retained-miss stratum:** original #108/011 `4152f98566f7e1689e74985fc371851a558466ad` adapter with the same backport; ELF SHA-256 `0588c447d71cfc5775fe0f421c9daf968f9f5fa6e02fbee2eee737c77e46ae9a`. The older adapter is not used to test opt-out forwarding. |
| Input and table | Qwen4-35B-A3B GSQ-RCO IQ3_XXS split GGUF; model shard `00001-of-00002`, 15,537,914,144 B, SHA-256 `6c9edd5ee7913f23bb57160408b0f9c7acf9d92354b84dcaba7bdbc0a0e5b033`; BF16 n-gram table companion (second split), 40,960,917,696 B, SHA-256 `7acac59cc1bc60d702b85cb99bee81f9912a011b91e6051f836af5d45f70ad49`. These are the [same input bytes as #64](qwen4-rtx3080.md#setup); normal OS page cache, no forced cold-storage condition. The adapter loads the actual GGUF vocabulary and uses its default effective Jinja template (UTF-8 SHA-256 `32f281fe8dda4d01939d4e09d77804c507b5217f341525ec1b1e495638e9c64b`). |
| Placement and limits in the pair | Requested and native `READY` context 131,072, FP16 KV, all 10,240 routed experts on the GPU, 2,048 MiB VRAM reserve. Loopback-only adapter (`--jinja --parallel 1`, alias `qwen4`); one active request, greedy, max 32 new IDs, no draft (`--no-draft --lookup 0 --window 1`), batching, pins or spill. Six marks every 2,048 tokens. Parking off in 006; in 007, one parked slot with a 1,024 MiB budget and 1,024-token minimum. |
| Captures and runtime | Unmodified identified adapter and engine, with a bounded byte tee (SHA-256 `6f15806b0f90271fdbc6fb741e72c0e2a73f1b4744ca40036e41a965465e4a1b`). Fixed CUDA device visibility, CUDA disk cache disabled, `LC_ALL=C`, `TZ=UTC`. Runtime library digest map (sorted compact JSON of library role to SHA-256, including the loader) SHA-256 `37cc1cf44cc0e743f62f8141c020e7728411266c50679faa068517e6d4926f8f`. Raw traces, exact command paths, renders and token sequences are retained privately. |

Each isolated control and each chain began with a newly started pair. Round 1 was fresh then treatment; round 2 reversed the order. The parking comparison had an additional restore arm between fresh and displacement in both rounds. Chat prompts were checked against authoritative `/apply-template` and `/tokenize` IDs, and raw-ID requests against the exact fixture arrays. Adapter tasks, native `GEN`/`RESUME`/`T`/`DONE`, actual read counts and HTTP completions were reconciled. The same request, render, sampling, output limit and placement were required within each comparison. The largest observed prompt-plus-generated occupancy was **33,903** in 006 and **1,420** in 007; `READY 131072` is allocated context, not a claim that these workloads filled it.

## 006 — ordinary: chat, canonical append/edit, cancellation

| Test | Result in both rounds |
| --- | --- |
| Chat opt-out A (JSON), B (SSE) | **Pass.** A was primed with the same 6,291-ID render, then A and B forwarded native `cache_prompt=0`. A read all 6,291 IDs; B read all 6,292; both reused zero. Each matched its fresh native IDs, finish and parsed HTTP response. |
| Enabled chat continuation (SSE) | **Pass.** Next reused 6,294 of 6,311 IDs and read 17, versus all 6,311 fresh. A/prime shared 3,416 IDs with next. B and next shared the 4,096 grid mark, and the reuse depth fit B's verified kept state (including committed answer IDs), not A. Output IDs, finish and parsed HTTP matched fresh. |
| Canonical extension (SSE) | **Fail.** Exact same extension prompt/args, 33,871 IDs: cold read 33,871 and emitted **32 IDs, `length`, first ID 40**; chain reused **33,850**, read **21**, and emitted **7 IDs, `stop`, first ID 263**. First output difference at zero-based index **0** in both counterordered pairs; parsed HTTP results differed too. Each lane repeated its own result. Neither a stale-state mechanism nor a numerical failure is established. The first result stands; no rerun. |
| Canonical edit (SSE) | **Pass on the exercised path.** Cold read all 33,871; chain reused **32,768**, read **1,103**. Both emitted `[265,24574,220,15,15,16,248046]` with `stop` and matching HTTP in each round. The edit shares 33,859 prompt IDs with the extension. The [#136 grid-preference policy](https://github.com/brunoorsolon/redrock/blob/28070e71b6a662317aee10aac5a2e0317168c8e7/third_party/polystrata-qwen4/src/poly/conversations.hpp#L662-L686) avoided the 33,844 off-grid edit path; that depth was not exercised or shown safe. |
| Mid-prefill cancellation (SSE), then next (JSON) | **Pass.** Disconnected at 1,990 of 33,845 reported prompt IDs before any output; the same adapter task sent native `STOP` and the same engine drained `DONE cancel` with zero output and zero completed reads. The very next request on that pair read all 2,071, reused zero, and matched its clean controls. No surviving or reused mark is claimed. |

The [historical #108 reproducer](https://github.com/brunoorsolon/redrock/issues/108#issuecomment-8133223205) diverged on the **edit** at depth 33,844; a forced split also diverged with zero reuse. The [corrective CUDA observation](https://github.com/brunoorsolon/redrock/issues/108#issuecomment-8133228439) rewound to 32,768 and matched cold. The present canonical edit agrees with that corrected observation, but uses its own controls. The present **append** failure is a distinct comparison; neither the historical forced split nor these timings isolate its cause.

## 007 — parking: restore and observed eviction

All requests were JSON. A/B/C had disjoint first IDs and 1,154 / 1,284 / 1,414 prompt IDs. With one parked slot, B parked A's 1,153-ID mark (95,690,760 B, zero evictions). With no C, returning A logged a restore and reused 1,153, with one actual fresh read. During that return two cached blobs briefly accounted for 194,709,520 B, with no eviction. In the displacing chain, C parked B's 1,283-ID mark (99,018,760 B) and the eviction counter advanced by **one** before A returned. Returning A had zero eligible reuse and read all 1,154; parking C during that return was a later, separate counter change. This is measured displacement, not just a cold request after a reset. Both returns matched the isolated A output IDs, native finish and parsed HTTP in both rounds.

## Native observations and timing

Counts below were identical in both rounds. `Reused / read` are measured native counters, not a subtraction from HTTP usage. The output signature is a 16-hex SHA-256 prefix of the compact JSON array of generated IDs, shown as a locator; exact comparisons used the complete IDs and native finish, plus parsed HTTP. `Seed` rows are not paired probes in their own right.

| Attempt / request | Prompt IDs | Reused / read | Generated / finish | Output signature |
| --- | ---: | ---: | --- | --- |
| 006 chat prime (seed); A in either lane | 6,291 | 0 / 6,291 | 2 / stop | `cd80255de7ee0a75` |
| 006 chat B in either lane | 6,292 | 0 / 6,292 | 3 / stop | `1bef2a4a0ef2a2e8` |
| 006 next, fresh | 6,311 | 0 / 6,311 | 3 / stop | `1bef2a4a0ef2a2e8` |
| 006 next, chain | 6,311 | 6,294 / 17 | 3 / stop | `1bef2a4a0ef2a2e8` |
| 006 long (seed) | 33,845 | 0 / 33,845 | 6 / stop | `080eed254183b372` |
| 006 extension, fresh | 33,871 | 0 / 33,871 | 32 / length | `e09ca35f68385c3e` |
| 006 extension, chain | 33,871 | 33,850 / 21 | 7 / stop | `666d75a7f6690474` |
| 006 edit, fresh | 33,871 | 0 / 33,871 | 7 / stop | `61ff404ddbf8ce7d` |
| 006 edit, chain | 33,871 | 32,768 / 1,103 | 7 / stop | `61ff404ddbf8ce7d` |
| 006 interrupted request | 33,845 | 0 / 0 | 0 / cancel | `4f53cda18c2baa0c` |
| 006 after cancel, fresh and next | 2,071 | 0 / 2,071 | 6 / stop | `080eed254183b372` |
| 007 A fresh, seed A (both chains), and A after displacement | 1,154 | 0 / 1,154 | 6 / stop | `080eed254183b372` |
| 007 seed B (both chains) | 1,284 | 0 / 1,284 | 6 / stop | `080eed254183b372` |
| 007 seed C (displacement) | 1,414 | 0 / 1,414 | 6 / stop | `080eed254183b372` |
| 007 A after restore | 1,154 | 1,153 / 1 | 6 / stop | `080eed254183b372` |

### Paired timings

All values in milliseconds. Native prefill and decode are separate from client time from request start to first generated ID/content delta (SSE only) and to terminal response fully consumed. A first-token row is omitted for JSON because first-token latency is unobservable. R1/R2 are the two fixed rounds; Δ is treatment minus its same-round fresh control. The two displayed values in each lane give its range endpoints and their midpoint gives its median; the last column gives the paired-delta median and range. Startup is excluded. Extension timings describe requests that produced different outputs and lengths, **not** a performance gain for equivalent work. There is no matched previous-build baseline or latency-regression verdict. The byte tee, normal page cache, and small sample count limit timing interpretation.

| Probe | Metric | Fresh R1 / R2 | Treatment R1 / R2 | Δ R1 / R2 | Median Δ [min, max] |
| --- | --- | ---: | ---: | ---: | ---: |
| Chat A | Prefill | 2042.9 / 2427.3 | 1988.3 / 2003.8 | -54.6 / -423.5 | -239.1 [-423.5, -54.6] |
| Chat A | Decode | 10.8 / 328.6 | 7.1 / 7.1 | -3.7 / -321.5 | -162.6 [-321.5, -3.7] |
| Chat A | End-to-end | 2057.1 / 2759.2 | 1998.7 / 2014.2 | -58.4 / -745.0 | -401.7 [-745.0, -58.4] |
| Chat B | Prefill | 2083.3 / 2421.8 | 1980.3 / 1980.7 | -103.0 / -441.1 | -272.1 [-441.1, -103.0] |
| Chat B | Decode | 18.2 / 331.3 | 19.6 / 14.2 | +1.4 / -317.1 | -157.9 [-317.1, +1.4] |
| Chat B | First ID/delta | 2086.6 / 2425.2 | 1983.5 / 1983.4 | -103.1 / -441.8 | -272.4 [-441.8, -103.1] |
| Chat B | End-to-end | 2104.9 / 2756.7 | 2003.3 / 1997.7 | -101.6 / -758.9 | -430.3 [-758.9, -101.6] |
| Chat next | Prefill | 2284.3 / 2379.6 | 65.9 / 55.3 | -2218.4 / -2324.3 | -2271.3 [-2324.3, -2218.4] |
| Chat next | Decode | 17.9 / 18.1 | 15.2 / 15.4 | -2.7 / -2.7 | -2.7 [-2.7, -2.7] |
| Chat next | First ID/delta | 2287.9 / 2383.4 | 69.6 / 58.9 | -2218.4 / -2324.5 | -2271.4 [-2324.5, -2218.4] |
| Chat next | End-to-end | 2305.9 / 2401.6 | 84.7 / 74.4 | -2221.2 / -2327.1 | -2274.1 [-2327.1, -2221.2] |
| Extension | Prefill | 11245.6 / 11198.0 | 73.2 / 75.2 | -11172.4 / -11122.8 | -11147.6 [-11172.4, -11122.8] |
| Extension | Decode | 274.3 / 240.8 | 46.5 / 46.3 | -227.8 / -194.5 | -211.2 [-227.8, -194.5] |
| Extension | First ID/delta | 11253.4 / 11203.9 | 79.1 / 81.3 | -11174.2 / -11122.6 | -11148.4 [-11174.2, -11122.6] |
| Extension | End-to-end | 11526.2 / 11445.2 | 126.1 / 128.1 | -11400.1 / -11317.1 | -11358.6 [-11400.1, -11317.1] |
| Edit | Prefill | 10827.6 / 10943.1 | 488.7 / 496.0 | -10338.9 / -10447.1 | -10393.0 [-10447.1, -10338.9] |
| Edit | Decode | 52.9 / 371.4 | 44.7 / 44.7 | -8.2 / -326.7 | -167.4 [-326.7, -8.2] |
| Edit | First ID/delta | 10833.7 / 10949.2 | 494.2 / 501.7 | -10339.6 / -10447.5 | -10393.5 [-10447.5, -10339.6] |
| Edit | End-to-end | 10887.2 / 11321.1 | 539.5 / 546.9 | -10347.7 / -10774.2 | -10561.0 [-10774.2, -10347.7] |
| After cancel | Prefill | 760.5 / 762.6 | 681.2 / 678.4 | -79.3 / -84.2 | -81.8 [-84.2, -79.3] |
| After cancel | Decode | 40.6 / 41.0 | 40.9 / 40.7 | +0.3 / -0.3 | +0.0 [-0.3, +0.3] |
| After cancel | End-to-end | 802.7 / 805.2 | 724.1 / 721.1 | -78.6 / -84.1 | -81.4 [-84.1, -78.6] |
| A after restore | Prefill | 576.6 / 589.3 | 25.3 / 25.2 | -551.3 / -564.1 | -557.7 [-564.1, -551.3] |
| A after restore | Decode | 38.0 / 38.0 | 34.3 / 34.2 | -3.7 / -3.8 | -3.8 [-3.8, -3.7] |
| A after restore | End-to-end | 615.8 / 628.6 | 63.5 / 63.0 | -552.3 / -565.6 | -558.9 [-565.6, -552.3] |
| A after eviction | Prefill | 576.6 / 589.3 | 506.7 / 502.2 | -69.9 / -87.1 | -78.5 [-87.1, -69.9] |
| A after eviction | Decode | 38.0 / 38.0 | 34.0 / 34.3 | -4.0 / -3.7 | -3.9 [-4.0, -3.7] |
| A after eviction | End-to-end | 615.8 / 628.6 | 544.1 / 539.8 | -71.6 / -88.8 | -80.2 [-88.8, -71.6] |

Separate, unpaired precursor timings in R1 / R2 order:

| Precursor | Native prefill | Native decode | Client first | Client end-to-end |
| --- | ---: | ---: | ---: | ---: |
| Chat prime | 2744.3 / 2283.6 | 11.4 / 10.9 | — | 2759.0 / 2297.8 |
| Long seed | 10831.7 / 10838.5 | 40.7 / 40.5 | 10837.4 / 10844.7 | 10878.5 / 10885.7 |
| Restore seed A | 585.3 / 584.2 | 38.2 / 38.2 | — | 624.8 / 623.7 |
| Restore seed B | 510.5 / 511.3 | 33.6 / 34.2 | — | 548.1 / 549.2 |
| Displacement seed A | 590.2 / 592.3 | 37.8 / 37.9 | — | 629.2 / 631.4 |
| Displacement seed B | 509.8 / 508.2 | 33.5 / 33.7 | — | 547.1 / 545.6 |
| Displacement seed C | 524.7 / 526.4 | 34.0 / 34.3 | — | 562.6 / 564.7 |

For cancellation, request start to socket shutdown was **549.3 / 547.5 ms**; shutdown to recorded native and adapter cancel-terminal witness was **1188.8 / 1187.8 ms**, an observation bound, not an exact stop-delivery latency. Native canceled-prefill duration was **1717.1 / 1714.0 ms** and decode zero. There is no full client end-to-end time for an intentionally disconnected request.

## Resource and integrity gates

The [passing #87 numerical rerun and integrity evidence](qwen4-rtx3080.md#numerical-rerun-87) is separate. This run used the same official CPU checker (ELF SHA-256 `d52d0aa721f6cd8b888396c537daff3da87e49f8ab02267ab1b0ccdd20d80ca3`) on the pinned model shard, 40 passes on the first 14 GiB using eight threads. Fresh opening and post-cleanup closing both require exit zero and zero differing blocks. A separate post-abort CPU recovery is not a missing closing check and cannot make an earlier attempt trusted.

Hard attempt scope: **44 GiB memory**, **zero experiment swap**. Monitored thresholds: 42 GiB group early trip, 8 GiB minimum host available with 9 GiB early trip and 53 GiB verify/start admission, 18 GiB early and 19 GiB monitored **whole-card** VRAM thresholds. Poll target 0.5 s, 2 s telemetry-gap trip, independent 3 s runtime watchdog. Disk/evidence budget 10 GiB aggregate new scratch and evidence, 1,279 MiB reserved per attempt slot, 192 MiB per file. Phase bounds included pin verification up to 540 s (480 s hashing), 10 s quiet within 30 s at admission, 120 s model startup and request bounds, 370 s per workload arm, 120 s per RAM payload and 20 s owned cleanup. Bounds are safety controls, not timing targets; VRAM and host readings are sampled, not hard upper guarantees. Only experiment-owned processes could be stopped; no desktop or active installation was changed.

| Trusted bracket (2026-12-28 UTC) | Arms / requests | Opening / closing | Whole-card peak / group peak / min. host available | Samples / max gap | Pair startup median [min, max] | Cleanup |
| --- | ---: | --- | --- | --- | --- | --- |
| 006 ordinary (~398 s reserve to seal) | 18 / 30 | 13 s / 14 s, both zero | 17,261 MiB / 2.737 GiB / 53.080 GiB | 785 / 0.622 s | 2.280 s [2.177, 4.144] | 1.332–2.676 s; zero experiment swap, scope empty, port free and no owned GPU client |
| 007 parking (~238 s reserve to seal) | 6 / 16 | 13 s / 12 s, both zero | 17,263 MiB / 1.576 GiB / 53.716 GiB | 464 / 0.633 s | 2.229 s [2.173, 2.283] | 1.804–2.635 s; zero experiment swap, scope empty, port free and no owned GPU client |

The whole-card quiet baseline was 2 MiB; 006 retained a late 6% sample with no clients during cleanup, not a measured-scope fault. The parking budget fit used 25,600 B per row and 66,173,960 B per state, 201,365,520 B for the largest two planned saved states, and a conservative 2 GiB transient RAM reserve. The active engine plus one parked conversation is not a two-slot decoding setup.

Bound-plan digests use sorted compact JSON; trace and receipt digests are over their file bytes.

| Bracket | Canonical bound plan SHA-256 | Trace file SHA-256 | Receipt file SHA-256 |
| --- | --- | --- | --- |
| 006 | `1a306413458df42023096344e4d6ffea266d32e4866af683e2057de78c1c8580` | `31d1354508362308dc4093d3e9cd21f2e8c49165baad64cfa33d136865d8bce7` | `35e0880056234bd1cc91886e4c161f2f5340fb5c248b18fa5207b55912f40dd0` |
| 007 | `61b54c3d5f7be84a6495d0d0268e001322e8b6712714561f9f8078658bf949e3` | `004191cc3f8bac0033b201a87ada68619d7b32005c838534002c1a2126d4485d` | `c83bda4b49a5a5ae06ca02a2a28e4fd5ea82ac1a662f1c9f77efa81d81267e22` |

## Attempt ledger

A seal authenticates the retained result and its disposition; it does not make an incomplete run trusted. External cleanup means the owned scope retired, the port was free and no owned GPU clients remained. Separate CPU recovery checks passed after 001, 002, and 005, but did not regrade any earlier run. 006 and 007 remain as measured, including the 006 failure.

| Attempt | Disposition | Official opening / closing; cleanup | Receipt file SHA-256 |
| --- | --- | --- | --- |
| 001 | Sealed untrusted; monitor PID field error before any generation. | Zero / absent. Internal trip witness and external retirement; no verified baseline closing. Separate recovery passed. | `7e98ab6995e3a8a6206ef2e0be3de6a526cb02cf93256ea2d7a1d64e104d4fe0` |
| 002 | Sealed untrusted; old adapter omitted the required opt-out flag on the first fresh chat comparator. Input failure, not a cache verdict. | Zero / absent. Signal identity refusal; external retirement verified. Separate recovery passed. | `87afac3be52cd2c556bb088666532ce181e77eee25da7dc718b778126beac29f` |
| 003 | Unsealed; startup watchdog expired before first sample or any RAM/model payload. | Not started / not applicable. External retirement; no additional RAM recovery required. | None |
| 004 | Sealed untrusted; adapter package lacked the Qwen4 tokenizer backport; no HTTP readiness or generation. Later unattributed activity was also retained. | Zero / zero. Internal cleanup and external retirement verified. | `63c8edda5df778e67abb1a66b5ea55fb82e36cce15c961d064c08f50a6c4da46` |
| 005 | Sealed untrusted; old parser rejected one legitimate adapter STOP after the 32-ID canonical comparator reached native `length`. Eight complete chat lifecycles are retained, not counted as a pass. | Zero / absent. Signal identity refusal; empty trip witness and external retirement, no verified baseline closing. Separate recovery passed. | `b4880883f496af57ea100e1f26da642e5cd12de1a4fc69003b6c6c5e975bb970` |
| 006 | Sealed trusted ordinary: 18 arms, 30 requests, canonical extension mismatch. | Zero / zero; cleanup verified. | Above |
| 007 | Sealed trusted parking: 6 arms, 16 requests; restore and eviction measured. | Zero / zero; cleanup verified. | Above |
| 008 | Sealed incomplete/untrusted retained-miss attempt. Owner-free 9 MB/s PCIe write at 2 MiB, 0% utilization, no compute client; stopped before the next arm had a launch payload. Producer not attributed. Exact replay rejected the old abort-cleanup reference; not regraded. | Zero in 15 s / zero in 13 s. Independent examination of the exact trace verified last-pair cleanup, fresh abort cleanup, final CPU-only witness and external retirement. No extra recovery substituted. | `39a43b7ae0e9be24ce507c9c42f64c24b9b7ae1229efba2cbddb45479efb5924` |
| 009 | Sealed incomplete/untrusted retained-only successor. Bounded quiet wait expired before the next launch; replay agreed with the stop, with no replay errors. | Opening zero in 13 s / closing absent. Internal trip witness and external retirement verified; no closing gate. | `de69764b0c47bc29d254096c989c5ac97351ecf83aa723326a4951e25c1fa475` |

## Retained #108/011 miss attribution — incomplete

This stratum uses the original #108/011 adapter and original greedy streaming requests, including exact private precursors and historical finishes, on the same corrected CUDA engine. It does not rerun or reinterpret the canonical append failure. The [historical #108/011 record](https://github.com/brunoorsolon/redrock/issues/108#issuecomment-8138143764) supplies the frozen first results and 20 selected misses, not a present control. The preregistered matrix runs an isolated edit and the original chain in each of two counterordered rounds per miss. Comparability requires zero native reuse on fresh, exactly 0 / 33,850 / 32,768 reused across a true chain, and verified reproduced precursors. Compare ID and finish within each lane, between same-round lanes and separately against history. Do not treat a shared miss as proof of corruption, or split the evidence into passing slices from different brackets.

| Attempt | Coverage retained (not trusted) | Comparison observations |
| --- | --- | --- |
| 008 | 51 of 80 arms; 12 fully counterordered cases (`8, 12, 20, 21, 25, 26, 31, 32, 34, 35, 37, 43`). Case 44 round 1 paired; its round 2 chain completed but the fresh control never launched. | All 25 captured pairs matched IDs, finish and parsed HTTP. All 48 outcomes across the 12 complete cases repeated their original miss IDs and finish. |
| 009 | 31 of 80 arms, 63 of 160 requests. Seven fully counterordered cases (`8, 12, 20, 21, 25, 26, 31`), all already in 008. Case 32 round 1 paired; its round 2 chain completed but the fresh control never launched. | All 15 captured pairs matched IDs, finish and parsed HTTP. All 28 outcomes across the seven complete cases repeated their original miss IDs and finish. |

Both partial records verified the predecessor state on captured chains. Native reuse/read was `0 / 33,845` for long, `33,850 / 21` for extension, and `32,768 / 1,103` for chain edit; isolated edit controls read all 33,871 from zero reuse. Maximum observed occupancy was 33,903 in both attempts. The overlap is **seven cases**, not seven additional cases: across both attempts the distinct coverage is **12 fully paired cases and one single paired round (44)**. The second paired round for 44 is unmeasured, as are all rounds for `48, 50, 55, 58, 66, 68, 70`. No timing aggregate is reported from these untrusted brackets.

009 reacquired continuous quiet for 31 launches (10.5015–10.5265 s per launch). The 32nd wait ended at the 30 s bound without a new launch payload: 13 samples were marked nonquiet, with recurring unattributed 11 MB/s PCIe traffic roughly every two seconds at 2 MiB, 0% utilization and no compute clients. The guard did not waive activity or identify a producer. Reserve to seal was 1089.421 s (1090 s charged); 2,166 samples, maximum gap 0.508 s, whole-card peak 17,261 MiB, group peak 1.620 GiB, minimum available host RAM 53.158 GiB, and no experiment swap. The internal trip witness and external retirement found an empty owned scope and no GPU clients; external idle use was 2 MiB. This is not a closing RAM check. The canonical bound plan SHA-256 was `fc583a0e9f681ea550ddec90daf861fbacd94c6ac650981db947b86236c5176f`; trace file SHA-256 `3f1561349035750995cdd6d17d5df41ccd8464641e483e9402e5011090ba5045`; sealed trace tail `1ea72a36d66a887e7acba44b66df10bf80da189f5f6817d3e7c98ff8fed0abc4`.

The same misses with zero reuse and with a verified rewind weigh against reuse as the explanation for the observed variants. They do not distinguish ordinary model behavior from a shared mechanism, establish a trusted attribution verdict, or generalize to unmeasured variants. 008 and 009 remain separate first-result records, not a joined passing bracket. The original measurement series ended at 009. The follow-up below is separate; it neither completes the retained-miss comparison nor replaces a failed first result.

## Follow-up: what the append mismatch means

[The subsequent diagnostic](https://github.com/brunoorsolon/redrock/issues/99#issuecomment-8150946005) decoded both original pairs. Warm returned exactly `onward 001` and stopped after seven IDs. Fresh explained the ledger and reached 32 IDs without answering. **Exact equivalence failed in both rounds.** The useful warm answer does not establish numerical fidelity. A live append can continue at the resident position [without loading a checkpoint](../../third_party/polystrata-qwen4/src/poly/conversations.hpp#L667-L685); the counters alone do not identify the branch. The forced split in the [earlier edit diagnostic](qwen4-rtx3080.md#edited-prompt-cache-diagnostic-108) does not explain this append.

Three short coding comparisons (pagination, zero retries and CSV escaping) matched IDs and finish reasons and satisfied the tasks, one pair each. Both RAM checks and cleanup passed for that bracket. The instrumented long case stopped before inference on the idle-device check. The independent reference stopped before dispatch on an executable-map identity check. Neither supplied logits or a matched execution-shape comparison. The long-context cause remains unresolved; these are not HIP results, an endurance test or a grade.
