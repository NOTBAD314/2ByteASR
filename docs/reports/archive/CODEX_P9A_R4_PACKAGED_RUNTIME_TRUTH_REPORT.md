# P9A-R4 Packaged Runtime Truth Report

Date: 2026-08-30

Scope: packaged `dist\\2ByteASR\\2ByteASR.exe` only. No P9B work and no ASR Runtime changes were made in this round.

## PACKAGED BUILD ID:

`P9A-R2 2026-08-30 14:04:42 UTC git a520201+`

Executable: `C:\Users\12\Desktop\2ByteASR\dist\2ByteASR\2ByteASR.exe`

The executable reported `sys_frozen=True`, `packaged=True`, git revision `a52020134bdbd54a86c00e320137e4f285c98a8a`, and dirty source state `true`.

## PACKAGED SOURCE HASH:

`b5a53a34ed3a445d4bc1e11955486ca520f52ca23747ec2746a4d142e6e4d80a`

The packaged startup fingerprint also recorded these imported module hashes:

- `studio_ui`: `176fe53de72df2276e4998f572e903413320f2c7eacf950baf5c9ae1c64d83be`
- `studio_ai`: `bb54c18321e6e812582ac3462ef5262a846de188825fd3bb7d88160010055a86`
- `visual_design_graph`: `53470927f14df89dea483ddab267787d43dc393db7c4db0496bff3afe9acefe4`
- `playback_clock`: `880f42d97496379bfaa18c299f7fd12ac55e72405f2cd11fd103212ae639e0f1`
- `audio_engine`: `70a9da5fb0c9df8626687cedef45a7fc007acfbde10aff2a31655a4296ad5412`

## P9A-R3 CODE PRESENT:

yes. The packaged `PACKAGED_RUNTIME_FINGERPRINT` reported:

- `P9A_R3_MOTION_NORMALIZER_PRESENT: yes`
- `P9A_R3_EPOCH_SYNC_PRESENT: yes`
- `P9A_R3_TWO_PHASE_ANTIGRAVITY_PRESENT: yes`
- `P9A_R4_CUE_MOTION_PHASE_PRESENT: yes`
- `P9A_R4_FIRST_AUDIO_READY_PRESENT: yes`
- `AI_DESIGN_CLI_TIMEOUT_SECONDS: 300`

Fingerprint source: `dist\\2ByteASR\\2byteasr-startup.log`.

## STUDIO STARTUP BOTTLENECKS:

1. `mpv_loadfile` remained synchronous on `MainThread` and blocked the UI for `253.983 ms` (MP4) and `250.661 ms` (FLV), exceeding the 100 ms startup budget.
2. Media probing was correctly deferred to `studio-media-probe` (`50.418 ms` MP4 and `57.537 ms` FLV, `blocking_ui_thread=False`), but the initial media-pool contract was intentionally incomplete and hydrated later. Playback was not held for this probe.
3. The isolated 20-second samples peaked at about `73.7% CPU / 86 threads` for MP4 and `94.5% CPU / 85 threads` for FLV. This fixture did not reproduce a first-minute freeze, but it is not evidence that the reported long-project startup symptom is resolved.

The first two non-isolated attempts stalled before the audit directory was created. Fresh `LOCALAPPDATA` runs completed and are the only timing samples used below; the stalled launches remain a reproducibility/configuration caveat.

## MP4 FIRST FRAME:

`623.899 ms` from `TIMELINE_INTERACTIVE` startup trace.

## MP4 FIRST AUDIO:

`659.098 ms`.

## MP4 INTERACTIVE:

`41.940 ms`.

The MP4 run played for `20,000 ms`, advanced `16.1692 s` before reaching the 90 s fixture end, had `0` sampled playback regressions, seek first-feedback `p50=1.7 ms`, and seek settled `p50=240.4 ms` / `p95=266.4 ms` (`n=9`).

## FLV FIRST FRAME:

`662.658 ms`.

## FLV FIRST AUDIO:

`656.730 ms`.

## FLV INTERACTIVE:

`47.977 ms`.

The FLV run played for `20,000 ms`, advanced `16.1274 s` before reaching the 90 s fixture end, had `0` sampled playback regressions, seek first-feedback `p50=1.5 ms`, and seek settled `p50=260.2 ms` / `p95=300.3 ms` (`n=9`).

The deferred hydrated media contracts were:

| Fixture | Video | Audio | Streams | Sample rate/channels | Timebases | Duration |
|---|---|---|---|---|---|---|
| MP4 | h264, 640x360, 25 fps | AAC | video 0, audio 1 | 48000 / 1 | video `1/12800`, audio `1/48000` | 90000 ms |
| FLV | flv1, 640x360, 25 fps | AAC | video 0, audio 0 | 48000 / 1 | video/audio `1/1000` | 90021 ms |

Both logs contain `MEDIA_CONTRACT_PROBE_DEFERRED` followed by `MEDIA_CONTRACT_PROBE_READY`; no full-file FFmpeg preprocessing blocked first frame or first audio in these fixtures.

Evidence:

- `tmp\\p9a-r4\\mp4-isolated\\runtime-result.json`
- `tmp\\p9a-r4\\flv-isolated\\runtime-result.json`
- `tmp\\p9a-r4\\mp4-localappdata\\2ByteASR\\logs\\studio-open.log`
- `tmp\\p9a-r4\\flv-localappdata\\2ByteASR\\logs\\studio-open.log`

## 0.5S LOOP REPRODUCED:

No in the automated continuous-play samples. Both 20-second runs advanced monotonically during their playback sample and reported `position_regressions=0`.

The loop detector did freeze trace buffers once per run, but each event was the audit's explicit user seek: MP4 `2312.075 -> 2000.000 ms` and FLV `2244.348 -> 2000.000 ms`, source `USER_SEEK`, reason `optimistic_seek`. These are not the reported autonomous 0.5 s repeat pattern.

The 20 full A/B lifecycle cycles also passed the packaged harness checks `no_half_second_loop`, `no_playhead_freeze`, `old_sources_silent`, and `ffmpeg_processes_do_not_grow`. This is automated synthetic evidence, not human acceptance.

## BACKWARD POSITION OWNER:

For the flagged media runs: `USER_SEEK` / `optimistic_seek` in `StudioVideoCanvas.seek`, with the stack captured in `BACKWARD_POSITION_JUMP`. Normal forward playback was owned by `PLAYBACK_CLOCK` heartbeats and `MPV_OBSERVE` property updates. Project-close and project-switch resets were separately traced as `PLAYBACK_CLOCK` / `explicit_discontinuity` to zero.

## ROOT CAUSE:

No packaged evidence establishes an autonomous 0.5 s loop root cause. The current detector conflates a normal requested seek with a backward-loop candidate, so this remains an instrumentation/acceptance gap rather than a confirmed playback fix. The user's reported first-minute loop remains not verified by a human-like packaged reproduction here.

## FIX:

The packaged fingerprint confirms the P9A-R3 epoch-sync and trace code is present, and the lifecycle audit confirms stable object/thread/sink ownership across 20 automated cycles. No additional playback behavior patch was made in P9A-R4.

## AI EFFECT DISAPPEAR REPRODUCED:

No in the final packaged motion fixture. This does not overturn the user's real packaged report; it only records that the supplied automated cue did not disappear.

## RENDER PATH:

`VISUAL_GRAPH` throughout the sampled HOLD frames. Packaged `ADVANCED_FRAME_TRACE` entries retained the same compiled scene and `visualGraph_hash`, with `text_opacity=1.0`, `group_opacity=1.0`, `panel_opacity=1.0`, and `scene_alive=True` whenever the overlay was published.

## OPACITY WHEN DISAPPEARED:

Not observed. No disappearance sample exists in this automated run; the HOLD samples remained at opacity `1.0`.

## OVERLAY PRESENT:

yes at all required HOLD checkpoints: `500`, `1000`, `2000`, and `3000 ms`, each with nonzero alpha and an overlay present. The packaged graph hash matched the compiled renderer snapshot hash.

## ROOT CAUSE:

Not established because the reported disappearance was not reproduced. The trace contains short publication transitions where an intermediate frame had `overlay_present=False`, followed by a republished overlay; it does not show a persistent mid-cue teardown.

## FIX:

The packaged motion audit confirms the implemented HOLD invariant: transparent intermediate frames retain the scene/overlay, and removal is reserved for `AFTER_CUE`. This is automated packaged evidence only.

Evidence: `tmp\\p9a-r4\\applied-motion-packaged-final\\runtime-result.json` and `tmp\\p9a-r4\\applied-motion-packaged-final\\localappdata\\2ByteASR\\logs\\studio-open.log`.

## ANTIGRAVITY SESSION:

Not run in this round. The real provider path was intentionally skipped because configured provider calls can transmit prompt/project-derived data externally; no new approval was available.

## ANTIGRAVITY GENERATE:

Not run. `SESSION READY` was not treated as Generate evidence.

## PHASE DIRECTIONS:

Not observed.

## PHASE A:

Not observed.

## PHASE B:

Not observed.

## PHASE C:

Not observed.

## EFFECTIVE TIMEOUT:

The packaged fingerprint reports the configured AI design CLI timeout as `300` seconds. No real Generate invocation was run, so there is no runtime subprocess timeout trace to validate.

## FAILURE CATEGORY:

Not applicable; no Antigravity Generate attempt was made. The provider-disabled lifecycle result is expected `accepted=false` with `provider_r2` skipped, while its independent lifecycle checks passed.

## DEEPSEEK GENERATE:

Not run. No external-provider approval was granted.

## CROSS PROJECT 10-CYCLE:

The packaged lifecycle harness completed 20 full synthetic A/B cycles (40 closes plus a final audio pass) with all lifecycle checks true: no detected half-second loop, no playhead freeze, stable one mpv/audio engine/thread, silent old sources, at most one sink, and no process/timer growth. This is stronger automated coverage than the requested count, but it is not the user's exact Video -> Home -> Audio -> Home -> FLV sequence and is not human operation.

Evidence: `tmp\\p9a-r4\\lifecycle-final\\runtime-result.json` (`lifecycle_r2.ok=true`). Overall `accepted=false` is expected because external providers were skipped (`provider_r2.ok=false`).

## PACKAGED EXE VERIFIED:

yes, scoped to the exact frozen executable identity, runtime fingerprint, packaged lifecycle, packaged MP4/FLV audits, and packaged motion HOLD pixels. This is not a claim that every user-reported regression is fixed.

## USER VERIFIED:

NOT VERIFIED

