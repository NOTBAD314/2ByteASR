# P7.1B — End-to-End Interaction Latency / mpv Actor / Event-Loop Settlement

## 1. Executive summary

Evidence status: **FORMAL HEADED VERIFIED** for the automated Windows/QTest harness; **REAL USER CLICK NOT VERIFIED**. The profiler uses the production visible `MainWindow`, native Windows QPA, bundled real mpv, and the retained 7,298,261 ms / 9,273,779,557-byte FLV. The complete interaction matrix contains 168 actions and no action error.

The P7.1B hard gates pass on the retained real-media project (3 cues): Razor first-feedback p95 13.468 ms, visual p95 21.031 ms, repeated max-to-quiet 114.400 ms; Undo first-feedback p95 11.797 ms, visual p95 17.113 ms, max-to-quiet 69.513 ms; Redo first-feedback p95 12.059 ms, visual p95 18.151 ms, max-to-quiet 71.180 ms. There is no >1,000 ms Razor/Undo/Redo action and no UI-thread mpv round trip during the after Razor run. **MEASURED**.

The full 10,000-cue / 2-hour overview matrix also passes the core gates: Razor first-feedback p95 21.065 ms / max 29.372 ms, visual p95 26.620 ms, quiet p95 85.180 ms / max 178.114 ms; Undo quiet max 83.109 ms; Redo quiet max 83.932 ms. Extreme-zoom cue rendering now coalesces sub-pixel cues into pixel spans instead of measuring and painting 10,000 text blocks. **FORMAL HEADED VERIFIED / MEASURED**.

The exact human-reported 3-second second Razor was not reproduced in this controlled fixture, so attributing that exact duration to one caller would be false. The old cascade and its amplification mechanism are, however, measured: every split-only Razor unnecessarily cloned the cue list, dirtied Native Subtitle and QC, generated/wrote/reloaded the full ASS, synchronously polled mpv from the GUI thread, and caused repeated whole-timeline paints. This produced about 417 ms p95 command-to-quiet even with only three cues and exposed an O(cue-count) Undo payload path. **PROFILED / MEASURED / exact 3-second duration NOT VERIFIED**.

## 2. Why P7.1A 10 ms did not match real user experience

P7.1A's Razor 9.976 ms, Undo 8.487 ms, and Redo 7.755 ms are synchronous callback-return measurements. They end at `T2`, before queued timers, queued signals, paint delivery, ASS compilation/write/reload, QC refresh, mpv reconciliation, and autosave persistence have drained. The P7.1A report itself recorded settled 10,000-cue text-edit p50 values of 595.976 ms and 584.813 ms. **SOURCE VERIFIED**.

The P7.1B before profiler makes the gap concrete: Razor command p95 was 10.313 ms while command-to-event-loop-quiet p95 was 417.155 ms. The command was not slow; the post-return cascade was. A second input can arrive while that cascade is still queued, so user-perceived latency is backlog plus the next mutation, not the next mutation alone. **MEASURED**.

## 3. Command vs visual vs settled latency definition

| Boundary | Definition |
|---|---|
| T0 | QTest user input dispatch begins |
| T1 | production command handler begins |
| T2 | input callback/command returns |
| T3 | first timeline `paintEvent` after T0 |
| T4 | timeline/Undo index/playhead/selection state predicate is correct |
| T5 | three successive event-loop frames have an unchanged settlement fingerprint and no critical render work |
| T6 | noncritical ASS/autosave workers are also complete |
| `command_ms` | T1 → T2 |
| `first_feedback_ms` | T0 → T3 |
| `visual_settled_ms` | T0 → T4 |
| `event_loop_settled_ms` | T0 → T5 |
| `background_ms` | T0 → T6 |

Settlement is deliberately not `processEvents()` once or command return. The fingerprint covers sequence revision/Undo index, playhead, selected cue, preview generations, worker-running flags, and relevant timers. **SOURCE VERIFIED**.

## 4. Repeated Razor raw timings

All values are milliseconds. `B` is the before implementation run; `A` is the after implementation run. Each sample is toolbar Razor selection followed by a QTest timeline click. **FORMAL HEADED VERIFIED / MEASURED**.

|#|B cmd|B first|B visual|B quiet|A cmd|A first|A visual|A quiet|
|-:|-:|-:|-:|-:|-:|-:|-:|-:|-:|
|1|19.052|37.381|77.782|413.234|9.118|20.933|61.308|114.400|
|2|9.176|14.054|54.919|408.204|9.394|13.266|15.780|67.599|
|3|8.821|13.343|54.541|407.622|9.576|13.468|16.721|68.985|
|4|9.335|14.414|55.208|409.358|9.049|11.334|14.805|65.950|
|5|9.186|14.413|55.210|406.671|9.111|11.799|15.117|67.592|
|6|10.022|16.814|57.884|412.023|9.178|12.113|15.559|66.203|
|7|9.328|0.573|63.994|409.247|9.354|11.930|15.486|67.206|
|8|9.290|16.367|57.112|394.825|9.347|11.971|15.711|67.086|
|9|10.313|15.277|57.974|397.743|8.991|11.669|15.775|68.663|
|10|9.565|14.760|57.007|395.627|9.389|12.044|16.442|69.846|
|11|9.049|13.851|54.956|407.158|9.843|13.115|17.856|69.538|
|12|9.379|14.236|58.347|411.519|9.008|11.529|17.309|70.080|
|13|8.988|0.527|65.357|403.812|9.395|12.553|17.750|68.993|
|14|9.602|14.490|57.346|396.686|9.935|12.803|18.187|69.601|
|15|9.649|15.622|58.881|416.299|9.966|12.781|18.727|70.133|
|16|9.751|14.935|57.536|406.869|9.354|12.401|18.293|70.690|
|17|9.501|14.781|59.607|410.555|9.275|12.047|18.378|70.025|
|18|10.256|14.963|59.483|417.377|10.094|13.379|21.031|74.117|
|19|9.405|14.323|60.302|401.065|9.684|13.269|19.890|73.965|
|20|9.956|15.547|60.783|417.155|10.135|12.808|19.651|70.984|

Razor summary: command p95 10.313 → 10.094; first p95 16.814 → 13.468; visual p95 65.357 → 21.031; quiet p95 417.155 → 74.117; max quiet 417.377 → 114.400. Razor #2 is faster than #1 after the change, not slower. **MEASURED**.

## 5. Repeated Undo raw timings

|#|B cmd|B first|B visual|B quiet|A cmd|A first|A visual|A quiet|
|-:|-:|-:|-:|-:|-:|-:|-:|-:|-:|
|1|7.387|12.261|56.669|410.305|8.771|11.973|18.449|69.513|
|2|8.195|14.083|60.352|418.188|7.634|10.329|16.713|68.763|
|3|8.450|13.469|56.934|410.711|8.068|10.760|16.620|69.139|
|4|7.723|12.488|55.873|398.378|8.546|11.361|16.935|69.175|
|5|8.668|13.588|58.846|392.132|7.810|11.270|17.113|67.984|
|6|8.089|13.368|57.346|408.180|7.725|10.325|15.371|67.537|
|7|7.836|13.360|55.921|404.967|8.598|11.378|16.427|69.499|
|8|8.326|15.033|56.446|415.153|7.514|10.425|15.218|67.342|
|9|7.826|12.956|54.861|415.760|7.700|10.586|15.017|67.572|
|10|8.134|12.780|54.711|406.288|8.084|10.872|15.599|68.476|
|11|7.888|12.933|55.109|403.914|7.930|11.053|15.354|69.099|
|12|8.297|13.277|57.112|393.719|7.493|10.481|14.339|66.516|
|13|7.417|12.466|53.067|406.411|8.308|11.024|14.449|64.887|
|14|7.633|12.838|53.008|405.104|7.573|10.333|13.573|65.527|
|15|8.493|13.803|54.689|402.896|8.068|11.113|14.113|65.046|
|16|7.590|12.398|54.145|422.908|7.827|10.850|14.770|68.755|
|17|7.680|13.054|52.618|399.601|7.421|10.062|12.427|65.800|
|18|8.227|13.247|52.861|404.247|8.610|11.435|13.481|64.130|
|19|7.340|12.415|52.416|405.339|7.333|10.097|11.975|63.084|
|20|7.490|12.818|52.238|398.874|7.631|11.797|13.857|64.329|

Undo summary: command p95 8.493 → 8.610; first p95 14.083 → 11.797; visual p95 58.846 → 17.113; quiet p95 418.188 → 69.499; max quiet 422.908 → 69.513. **MEASURED**.

## 6. Repeated Redo raw timings

|#|B cmd|B first|B visual|B quiet|A cmd|A first|A visual|A quiet|
|-:|-:|-:|-:|-:|-:|-:|-:|-:|-:|
|1|9.819|18.129|60.535|400.982|8.068|12.084|13.937|65.339|
|2|7.786|13.231|52.198|400.004|7.522|11.097|13.629|64.842|
|3|7.897|13.181|53.192|403.050|7.719|11.391|13.774|64.702|
|4|8.044|13.532|54.077|389.852|7.507|10.828|13.568|65.689|
|5|52.279|60.739|102.536|447.700|7.978|11.296|14.370|67.744|
|6|8.575|14.604|55.968|409.746|7.641|11.588|15.400|67.971|
|7|8.035|13.639|54.259|409.205|7.739|11.541|15.329|66.229|
|8|8.278|13.900|55.583|406.335|7.902|11.588|15.262|65.480|
|9|8.221|13.612|55.641|407.441|7.810|11.552|15.721|68.017|
|10|7.966|13.940|55.278|395.127|7.612|11.073|15.232|68.519|
|11|7.781|13.233|55.064|408.568|7.936|11.663|16.050|67.692|
|12|8.178|14.099|57.126|397.113|7.571|11.477|16.765|66.496|
|13|8.445|14.101|56.506|411.404|8.002|11.762|16.817|67.522|
|14|7.942|13.575|56.705|409.405|8.416|11.843|17.003|69.477|
|15|7.922|13.513|57.186|412.436|7.769|11.536|17.302|68.709|
|16|7.726|13.725|58.136|402.358|7.777|11.155|16.721|68.315|
|17|7.832|13.773|57.022|400.673|8.467|12.059|18.057|71.180|
|18|8.093|13.981|57.848|414.248|8.315|11.786|17.913|70.901|
|19|7.815|13.312|57.063|413.775|7.803|12.064|18.686|68.744|
|20|7.878|13.947|58.970|396.872|7.858|11.586|18.151|68.886|

Redo summary: command p95 9.819 → 8.416; first p95 18.129 → 12.059; visual p95 60.535 → 18.151; quiet p95 414.248 → 70.901; max quiet 447.700 → 71.180. **MEASURED**.

## 7. Event-loop stall trace

The high-precision timer records lateness buckets at >16, >33, >50, >100, >250, >500, and >1,000 ms with the active traced caller. Before, the complete action run had a 598.590 ms selection stall in `WaveformTimeline.paintEvent`; Razor/Undo/Redo maxima were 49.415/47.778/48.226 ms. After, Razor maximum timer lateness is 35.117 ms; Undo 9.295 ms; Redo 9.655 ms. In the 10,000-cue run the corresponding maxima are 86.090/9.547/10.238 ms. No core action has a >100 ms timer stall and none has a >1,000 ms timer stall. **MEASURED**.

The normal after run's remaining timer-lateness maxima are seek 50.522 ms and select 70.168 ms; their first-feedback p95 values are still 2.974 ms and 9.257 ms. In the dense run, true cue/style changes produce 438–618 ms ASS/GIL-related timer tails, while their immediate drag/select feedback stays 8.543/11.945 ms p95. **MEASURED**.

## 8. Queued work inventory

| Work | Trigger / delay | Before Razor | After Razor | Thread / priority |
|---|---|---:|---:|---|
| Timeline V1 index/pixels | typed state delta / immediate | 20 | 20 | GUI / P1 |
| Timeline paints | Qt update delivery | 67 | 20 | GUI / P0-P1 |
| Native ASS preview | 80 ms single-shot | 20 | 0 | worker then GUI callback / P2 |
| QC/check refresh | 350 ms single-shot | 20 | 0 for split-only mapping | GUI / P3 |
| mpv property reconciliation | 150/75/50 ms | 48 GUI poll callbacks | actor observations; GUI snapshot only | actor + GUI / P2 |
| Autosave debounce | latest timer, configured 5–60 s | one pending generation | one pending generation | `studio-autosave` / P4 |
| Advanced preview | 220 ms generation/latest-wins | not triggered | not triggered | worker / P2-P3 |
| Transform preview | 24 ms single-shot | not triggered | not triggered | worker / P2 |
| Waveform | source-load only | 0 action starts | 0 action starts | `studio-waveform` startup only / P5 |
| Thumbnail/cover/AI | no matching dirty domain | 0 | 0 | no action process/thread |

The inventory was produced from source search (`QTimer`, `singleShot`, signals) plus per-action thread, call, Qt event, and child-process probes. **SOURCE VERIFIED / PROFILED**.

## 9. Razor dependency graph

Before:

```text
toolbar click -> timeline click -> _razor_video_at
  -> EditSequenceCommand (clone before+after sequence and cue lists)
  -> QUndoStack.push -> redo -> StateTransaction -> validate -> delta
     -> sequence consumer -> reindex -> full timeline update/paint
     -> Native Subtitle dirty -> 80 ms timer -> snapshot -> compile/write full ASS
        -> _ass_ready -> synchronous mpv sub-remove/sub-add/sid
     -> QC dirty -> 350 ms timer -> review/check refresh
     -> autosave debounce
  -> 150 ms GUI reconcile -> six synchronous get_property IPC calls
```

After:

```text
toolbar click -> timeline click -> _razor_video_at
  -> EditSequenceCommand (sequence-only; cue list structurally shared)
  -> QUndoStack.push -> redo -> StateTransaction -> one validation -> delta
     -> V1 sequence index -> video-lane dirty region -> one paint
     -> no Native/QC invalidation because mapping and cues are unchanged
     -> autosave latest generation only
  -> mpv actor property observations -> GUI reads an in-memory snapshot
```

The top before aggregates over Razor x20 were: `paintEvent` 67 calls / 1,217.240 ms total; `_razor_video_at` 20 / 198.510 ms; `redo/_apply` 20 / 158.330 ms; `_ass_ready` 20 / 145.890 ms; `reload_subtitle` 20 / 143.130 ms. **PROFILED**.

## 10. Undo dependency graph

Undo and Redo use the same command `_apply` transaction and typed delta route as Razor. Before, a mapping-preserving Undo still restored a copied whole cue list and dirtied Native/QC, so it rebuilt ASS, reloaded mpv, repainted the timeline, and queued autosave. After, sequence-only commands retain no cue snapshot, never replace canonical cue identity, and emit only sequence/timeline/clip/autosave dirtiness. Mapping-changing delete/ripple/generate/restore commands still retain/remap cues and still invalidate Native/QC. **SOURCE VERIFIED**.

This is not a validation bypass: each Razor/Undo/Redo commit still runs the one relevant `EditSequence.validate` enforced by P7.1A. **SOURCE VERIFIED / TESTED**.

## 11. Autosave analysis

The UI thread now performs only cheap Studio-widget state capture, increments a generation, and starts at most one worker. `copy.deepcopy(project)`, runtime-to-schema materialization, validation, JSON serialization, atomic write, flush, and fsync run in `studio-autosave`. If edits arrive during a write, only the newest generation is started after completion; intermediate generations are discarded. **SOURCE VERIFIED**.

The final forced-dirty real-project sample returned from the UI callback in 1.911 ms; its worker snapshot/persist phases were 1.487/123.746 ms and background completion was 135.853 ms. The 10,000-cue sample returned in 5.976 ms but required 356.810 ms snapshot + 284.674 ms persist and reached T6 at 1,308.717 ms. No next interaction waits on the worker lock. Shutdown retains an explicit synchronous `flush_autosave` durability boundary. **MEASURED / SOURCE VERIFIED**.

## 12. ASS / subtitle refresh analysis

Before, every one of 20 split-only Razors started a full Native preview generation, wrote an ASS file, delivered `_ass_ready`, and reloaded mpv. `sub-add` ran 20 times (101.400 ms total), `sub-remove` 20 times (9.310 ms), and `_ass_ready`/`reload_subtitle` consumed 145.890/143.130 GUI ms. This work was semantically unnecessary because splitting contiguous V1 segments does not change timeline-to-source mapping or any cue pixel. **PROFILED / SOURCE VERIFIED**.

After, `_mapping_signature` collapses contiguous split-only boundaries. Razor/its Undo/Redo therefore do not dirty `NATIVE_SUBTITLE` or `QC`; after Razor x20 has zero ASS worker, `_ass_ready`, subtitle reload, `sub-add`, and `sub-remove` calls. True cue/style/timing/mapping changes keep the existing generation/latest-wins full ASS worker and remain correctness-preserving. Incremental per-cue ASS mutation was not introduced because mpv/libass still consumes the authoritative generated track; eliminating semantically empty rebuilds removed the core cascade with less risk. **SOURCE VERIFIED / MEASURED**.

## 13. mpv IPC analysis

`_MpvCommandActor` owns one persistent named-pipe connection and is the only production IPC owner. Startup/diagnostic calls are serialized through it; seek, pause, speed, volume, subtitle reload, and compositor overlay operations post coalesced latest-wins actor messages. The actor observes video params, duration, pause, speed, EOF, idle, seeking, time-pos/playback-time, sid, and track-list. A 75 ms actor heartbeat drains property-change events; the GUI's reconcile timer reads a locked in-memory snapshot. **SOURCE VERIFIED**.

Before Razor x20: 328 GUI-thread `get_property` calls (91.030 ms), 20 `sub-add`, and 20 `sub-remove`; every record was UI-blocking. After Razor x20: only actor-thread heartbeat `get_property` calls; UI-blocking IPC count is zero and synchronous UI IPC >10 ms count is zero. Seek x30 first-feedback p95 is 2.974 ms; the observed real mpv state reports 2560×1440, duration 7,298.261 s, paused, `seeking=false`, and the generated external ASS selected. **PROFILED / MEASURED**.

## 14. Timeline paint analysis

Before Razor x20 generated 67 timeline paints, 1,217.240 ms aggregate, maximum 45.350 ms. After it generates exactly 20 paints, 121.280 ms aggregate, maximum 39.330 ms. Structural V1 updates reindex without immediately repainting, update only the video-lane dirty rectangle, and `paintEvent` returns after V1 plus playhead instead of traversing subtitle text layout and waveform LOD. `set_visible_window` and `set_playhead` are no-ops when values do not change. **PROFILED / SOURCE VERIFIED**.

At 10,000 cues and a 2-hour overview, cues are narrower than one pixel. The final path detects that LOD and coalesces cue blocks into per-speaker pixel spans while repainting selected cues distinctly. The dense Razor x20 paint maximum is 88.150 ms (first sample); quiet maximum is 178.114 ms, within the 250 ms hard gate. **MEASURED / SOURCE VERIFIED**.

## 15. GC/allocation analysis

The old `EditSequenceCommand` deep-copied the entire cue list into `before_cues` and `after_cues`, then copied it again into the project on every redo/undo even when Razor changed no cue. A 10,000-cue direct diagnostic measured first command construction 143.727 ms and redo 100.318 ms; the immediately following construction/redo measured 159.290/87.518 ms. After structural sharing, the same diagnostic measured 0.203/10.294 ms then 0.127/1.123 ms, and the command retains no cue payload. **MEASURED diagnostic; not headed**.

The headed profiler records `gc.get_count()` before/after every action and the traced caller around every event-loop stall. No Razor/Undo/Redo stall was attributed to Python GC, and no action crossed 1 second. Exact allocated/deallocated byte volume is **NOT VERIFIED**; the evidence establishes the removed O(cue-count) object churn and absence of a measured GC pause, not a full heap census.

## 16. Exact 3-second stall root cause

**Exact 3-second reproduction: NOT VERIFIED.** The controlled before run's worst Razor/Undo/Redo command-to-quiet result was 447.700 ms, and its worst action was a 664.741 ms select. Therefore this report does not claim that one measured caller took three seconds.

The measured amplification chain matching the human symptom is:

1. sequence-only Razor cloned/replaced the whole cue list and retained it twice in QUndoStack;
2. its overly broad dirty delta scheduled full ASS snapshot/compile/fsync and GUI subtitle-track replacement;
3. the GUI concurrently performed repeated full timeline paints and synchronous six-property mpv polling;
4. QC and autosave remained queued after command return;
5. a second input arriving in that backlog inherited all of the outstanding GUI work, and the cost scales with cue count and storage latency.

Items 1–3 are **SOURCE VERIFIED / PROFILED / MEASURED**. Their combination reaching exactly the user's 3-second duration on the user's interaction/project is **INFERRED / REAL USER CLICK NOT VERIFIED**. The implementation removes or isolates each measured multiplier rather than pretending the unreproduced duration was directly sampled.

## 17. Changes implemented

1. Added `scripts/profile_studio_interaction_latency.py`: visible production UI, real long mpv fixture, T0–T6, raw samples, percentiles, worst traces, Qt event lag, method/IPC/thread/process/GC probes, window audit, dense-cue mode, and the required repeated action matrix.
2. Added the persistent single-owner mpv actor, property observations, coalesced posts, async seek/pause/speed/volume/subtitle/overlay updates, and optimistic seek reconciliation.
3. Scoped split-only dirty domains by timeline-to-source mapping signature; removed semantically empty Native ASS/QC work while preserving it for real mapping/cue changes.
4. Changed sequence-only Undo commands to structurally share canonical cues rather than cloning/replacing the full cue list.
5. Moved autosave snapshot/serialization/write to a latest-generation background worker; profiled ASS snapshot/compile/write and autosave snapshot/persist phases.
6. Reduced position emissions, redundant visible-window/playhead updates, sequence repaint fan-out, and Razor paint to the V1 video dirty region.
7. Added dense-overview cue LOD, discrete playhead/cue invalidation, localized selection/hover/drag/seek paints, and avoided redundant tool-mode full repaints.
8. Kept the P7.1A transaction/delta/runtime architecture and relevant validation boundaries intact.

All are **SOURCE VERIFIED**.

## 18. Before/after repeated-action benchmark

| Action / metric | Before p95 | Before max | After p95 | After max | Gate |
|---|---:|---:|---:|---:|---|
| Razor first feedback | 16.814 | 37.381 | 13.468 | 20.933 | PASS <50 |
| Razor visual | 65.357 | 77.782 | 21.031 | 61.308 | PASS p95 <100 |
| Razor quiet | 417.155 | 417.377 | 74.117 | 114.400 | PASS max <250 |
| Undo first feedback | 14.083 | 15.033 | 11.797 | 11.973 | PASS <50 |
| Undo visual | 58.846 | 60.352 | 17.113 | 18.449 | PASS p95 <100 |
| Undo quiet | 418.188 | 422.908 | 69.499 | 69.513 | PASS max <250 |
| Redo first feedback | 18.129 | 60.739 | 12.059 | 12.084 | PASS <50 |
| Redo visual | 60.535 | 102.536 | 18.151 | 18.686 | PASS p95 <100 |
| Redo quiet | 414.248 | 447.700 | 70.901 | 71.180 | PASS max <250 |
| Drag first feedback | 12.863 | 15.609 | 4.580 | 4.767 | PASS p95 <33 |
| Seek first feedback | 3.431 | 4.171 | 2.974 | 3.107 | PASS <50 |
| Select first feedback | 18.731 | 29.478 | 9.257 | 13.009 | PASS <50 |
| Preset first feedback | 12.493 | 12.493 | 12.758 | 12.758 | PASS <50 |
| Fill first feedback | 9.274 | 9.274 | 15.105 | 15.105 | PASS <50 |

Dense-project core confirmation: Razor quiet p95/max 85.180/178.114 ms; Undo 82.270/83.109 ms; Redo 83.667/83.932 ms; Razor first-feedback p95/max 21.065/29.372 ms. Full raw JSON: `tmp/p71b/before/profile-result.json`, `tmp/p71b/after/profile-result.json`, and `tmp/p71b/after-dense-10000/profile-result.json`. **FORMAL HEADED VERIFIED / MEASURED**.

## 19. Regression results

Focused compilation and Studio/mpv/P7.1A/P6.6/P6.7/P6.8 test matrices pass: **175 passed, 40 warnings**. The formal P6.8 headed harness exited 0 and verified real mpv/libass Native rendering, Advanced compositor ownership, Transform behavior, AI cards, and hidden-window ownership. Its final transform and gradient `PrintWindow + Qt overlay` composites were visually inspected. **TESTED / FORMAL HEADED VERIFIED**.

Acceptance-side runtime facts for both final real-project and dense runs: action child-process starts 0; FFmpeg starts during Razor x20 0; Node/Chrome starts 0; waveform extraction starts 0; thumbnail extraction starts 0; UI-thread mpv IPC during after Razor x20 0; no action error; no >1 s Razor/Undo/Redo; new Win32/Qt visible-window deltas are empty. **MEASURED**.

A broad repository `pytest` attempt was not completed: it reached 85% with pre-existing failures/errors and was interrupted after a >10-minute, >5 GB high-memory test. It is not presented as green evidence. **TESTED / INCOMPLETE**.

This is automated headed evidence, not a human click session. Native video/subtitle pixels must be judged with the P6.8 mpv screenshot/composite path, not the ordinary foreground Qt screenshot's black native HWND region. **FORMAL HEADED VERIFIED / REAL USER CLICK NOT VERIFIED**.

## 20. Remaining bottlenecks

1. Core Razor/Undo/Redo has no >1-second action: the worst dense core quiet result is 178.114 ms. **MEASURED**.
2. A 10,000-cue forced autosave still reaches T6 at 1,308.717 ms (356.810 ms snapshot + 284.674 ms persist). The callback returns in 5.976 ms and the largest timer lateness is 694.288 ms, so this is a >1-second background-completion tail, not a >1-second continuous GUI stall. **MEASURED**.
3. Dense true Native changes remain the largest interactive tail: preset first-feedback p95 336.149 ms, fill 288.724 ms, drag visual p95 667.520 ms. ASS deepcopy/compile work is off the GUI thread but still contends for Python's GIL. **MEASURED / PROFILED**.
4. Autosave's worker deep-copy reads mutable Python project data while the GUI can continue editing; generation/latest-wins prevents backlog, but an immutable persistence snapshot would make cross-thread consistency explicit. **SOURCE VERIFIED / no observed corruption**.
5. mpv actor named-pipe reads are isolated from the GUI but actor recovery/reconnect under a hung/crashed mpv is not exercised here. **NOT VERIFIED**.
6. Exact real-user 3-second reproduction and ordinary-user click acceptance remain open. **REAL USER CLICK NOT VERIFIED**.

## 21. P7.1C recommendation

P7.1C should be a **dense true-subtitle render isolation and immutable snapshot phase**, not a new feature phase:

1. replace Python-thread full-project ASS snapshot/compile with an immutable revisioned render DTO and either chunked/native work or a process boundary so dense true cue/style edits do not hold the GIL;
2. introduce the same revisioned immutable persistence DTO for autosave, coalesce generations before snapshotting, and keep durability at the explicit flush boundary;
3. repeat the 10,000-cue matrix at 2-hour overview and 30-second zoom with explicit first-paint and T6 gates for preset/fill/drag;
4. add mpv actor timeout/reconnect/backpressure and stale-generation tests;
5. finish with a real-user click session on the reported project and explicitly compare Razor #1/#2, Undo/Redo bursts, drag, seek, and dense style changes.

This recommendation is **INFERRED from the remaining measured tails**; it does not expand P7.1B into QML, UI redesign, renderer redesign, or new product work.
