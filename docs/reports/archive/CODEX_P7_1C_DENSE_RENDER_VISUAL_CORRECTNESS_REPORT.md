# P7.1C - Dense Render Isolation + Visual Correctness Report

Date: 2026-08-25 (Asia/Shanghai)  
Repository: `C:\Users\12\Desktop\2ByteASR`  
Branch: `feature/subtitle-studio`  
Phase boundary: P7.1C only. No QML migration, renderer rewrite, product feature, destructive Git action, commit, or unrelated baseline repair was performed.

## Status

**Implementation status: visual correctness and isolation architecture verified; strict performance gate partial.**

The three reported visual defects are fixed in the production rendering paths and pass fresh pixel/headed evidence. Immutable render and persistence revisions, the persistent ASS compiler process, latest-wins Advanced rendering, and bounded mpv recovery are implemented and tested. P7.1B Razor/Undo/Redo performance remains within its gates.

This report does **not** declare `P7.1C COMPLETE`. The 10,000-cue first-feedback target `< 50 ms` is narrowly missed by:

- 2-hour overview: Stroke `52.525 ms`, Gradient `51.623 ms`, Shadow `57.679 ms`.
- 30-second zoom: Preset `64.847 ms`, Shadow `55.938 ms`.

The low-perturbation detailed runs also contain isolated process-level heartbeat gaps of `583.663 ms` and `643.200 ms` that could not be attributed to a caller running for that duration. The traced `_flush_deferred_updates` invocation inside the `643.200 ms` interval ran for `26.920 ms`; its Timeline paint ran for `14.199 ms`. It would be false to report a 643 ms `_flush_deferred_updates` call.

Evidence classes used below:

- **SOURCE VERIFIED**: current production source and targeted diff inspected.
- **TESTED**: automated Python/TypeScript tests passed.
- **MEASURED**: current-machine profiler or pixel measurement.
- **FORMAL HEADED VERIFIED**: production `MainWindow`, real mpv, and app-owned capture path exercised by automation.
- **BASELINE FAILURE**: independently reproducible failure outside P7.1C.
- **NOT VERIFIED**: no sufficient evidence in this phase.

`real_user_click=false`. **REAL USER CLICK NOT VERIFIED.**

---

## A. Root Causes

### A1. Transform interior tint

The pre-fix selection painter explicitly created the Studio accent color with alpha `24`, set it as the brush, and painted the whole rounded subtitle rectangle. This was a visual fill, not a side effect of mpv, QImage alpha extraction, a stylesheet, or the compositor. The same rectangle also served as the body hit region, which is why removing the rectangle itself would have broken drag behavior.

The repair changes only the visual brush to `Qt.BrushStyle.NoBrush`. `_subtitle_rect()`, `_handle_at()`, body `contains()` hit testing, resize anchors, coordinate mapping, and transform signals remain intact. The overlay remains one regular non-native child of native `MpvCanvas`; no top-level/native mirror was introduced.

**Root cause:** a deliberately painted selection fill was incorrectly coupled to an otherwise valid transparent interaction region. **SOURCE VERIFIED.**

### A2. Gradient with implicit enter/exit motion

Gradient itself did not contain a time function. It forced the cue onto the Advanced/Remotion route because native ASS cannot faithfully render true gradient glyph fill. The temporal bug appeared there because the old contract allowed `None`, a missing field, `{}`, and legacy motion dictionaries to reach the live and Remotion renderers without one explicit disabled state. Renderer-side fallback/legacy interpretation could therefore enable entrance/exit behavior even though the Motion UI was empty.

The repaired flow is:

```text
UI Motion empty
  -> normalize_motion_contract(...)
  -> {"mode": "none"}
  -> VisualCueSnapshot.motion_recipe
  -> AdvancedLiveCanvas static short-circuit
  -> Remotion motionEnabled = false
```

`motion_mode()` recognizes only explicit temporal content as `explicit`; otherwise it returns `none`. `normalize_motion_contract()` collapses every disabled legacy representation to exactly `{"mode": "none"}`. `AdvancedLiveCanvas.sync_time()` now short-circuits to base geometry and opacity `1.0`; `TrustedSubtitle` only runs interpolation when `mode === 'explicit'` (with legacy-field compatibility limited to schemas where `mode` is absent). Gradient continues to route Advanced, but does not create motion.

**Root cause:** Advanced routing exposed an ambiguous legacy/default Motion state; Gradient was the route trigger, not the temporal owner. **SOURCE VERIFIED + TESTED + MEASURED.**

### A3. Shadow blackening the glyph

The old path had two coupled defects:

1. Shadow values were not one canonical object. A scalar, ARGB color alpha, offsets, blur, and renderer-specific interpretations could represent different meanings at different stages.
2. Advanced shadow was applied through the same transparent gradient-clipped glyph/CSS text path. A black duplicate/text shadow could therefore contribute pixels inside the visible glyph silhouette. With `WebkitTextFillColor: transparent`, the black shadow was visible through the foreground region and could make a low numeric value look like a black fill.

The repair defines one canonical glyph-shadow contract:

```text
enabled, color, opacity, offset_x, offset_y, blur, spread, strength
```

For the legacy scalar slider, `strength` compiles deterministically to opacity `min(0.78, strength * 0.24)`, offsets `strength`, blur `strength * 1.5`, and spread `0`. ARGB alpha is separated into opacity and the canonical color is made opaque before rendering.

Remotion now paints a dedicated shadow glyph at `zIndex: 1`, strokes at `zIndex: 2`, and the solid/gradient foreground at `zIndex: 3`. The shadow layer has its own fill, opacity, offset, spread, and blur. It is behind the authoritative foreground rather than inherited by or painted over the foreground span.

**Root cause:** overloaded shadow semantics plus same-layer/transparent-glyph compositing allowed black shadow pixels into the foreground. **SOURCE VERIFIED + TESTED + MEASURED.**

---

## B. Architecture Changes

### B1. Immutable render boundary

`StudioRevisionStore` owns frozen, slot-based DTOs:

- `RenderCueDTO`
- `RenderStyleDTO`
- `SpeakerDTO`
- `MediaDTO`
- `SubtitleRenderRevision`
- `PersistenceRevision`

`SubtitleRenderRevision.compile_key` is `(project_id, mapping_revision, visual_revision, preview_key)`. Workers receive this immutable object and never traverse the mutable QWidget/controller/project graph.

Cue DTO tuples are structurally shared. A scoped cue delta replaces only affected DTOs; sequence-only edits preserve the cue/style tuples; style changes replace the style/recipe data without cloning the full project. Live text/transform overrides derive a narrow preview revision rather than a project deepcopy. Old-generation results cannot publish over a newer generation.

### B2. Persistent ASS compiler process

`AssCompileActor` owns one reusable spawned Python process and a latest-wins pending slot. It provides:

- immutable revision requests;
- duplicate `compile_key` cache hits;
- stale result suppression;
- replacement of intermediate pending revisions;
- process-death recovery;
- parent-pipe EOF as normal shutdown;
- bounded join, followed by terminate only on forced shutdown.

The authoritative model remains full ASS compile -> atomic file publish -> coalesced mpv reload. P7.1C does not introduce risky per-cue ASS patching.

### B3. Immutable autosave boundary

The GUI captures a `PersistenceRevision` at the debounced generation boundary. Heavy materialization, JSON serialization, atomic persistence, flush, and fsync execute on `studio-autosave`. The worker does not read the live mutable project graph. When a newer generation exists, intermediate generations are dropped and only the latest is scheduled. Explicit save/close retains synchronous durability through `flush_autosave()`.

### B4. mpv actor recovery

The persistent mpv actor now uses bounded pipe reads, marks itself degraded on timeout/broken pipe/process exit, performs one bounded reconnect/replay attempt, coalesces latest-wins interactive commands, and exits with bounded thread/process waits. The GUI does not perform a synchronous named-pipe round trip for the measured interactions.

### B5. Advanced still serialization

Advanced foreground rendering and prefetch share one serial worker with a single latest pending job. A new request replaces an intermediate pending request; stale completed generations are discarded before publish. This prevents overlapping Remotion jobs and keeps ordinary style interaction independent of a synchronous child-process start.

---

## C. Visual Fixes

| Reported defect | Production behavior after repair | Result |
|---|---|---|
| Transform interior mask | Outline, anchor, and 8 handles remain; interior visual alpha is zero; transparent body hit region remains active | PASS |
| Gradient + Motion None | Early/middle/late renderer pixel hashes are identical; live canvas keeps base geometry and opacity 1.0 | PASS |
| Gradient + explicit Motion | Early/middle/late hashes differ and the middle frame is more opaque than both ends | PASS |
| Shadow 0.5 blackens text | Separate behind-glyph layer; foreground darkening count is zero | PASS |
| Shadow combinations | Solid, gradient, stroke, gradient+stroke, and multiline tested at 0/0.1/0.5/1.0 | PASS |

The Transform repair did not hide the widget or disable interaction. The headed result records `handle_count=8`, child/non-native/non-top-level ownership, real mpv compositor overlay ID `1`, and nonblank composite pixels.

The Shadow pixel matrix compares each enabled value to Shadow Off using foreground masks. Every tested combination reports `darkened_foreground_pixels=0`; all five combination groups report `foreground_intact=true`.

---

## D. Performance

All values are p95 milliseconds unless marked `max`. P7.1C final runs use `--low-perturbation --collect-before-action`; this removes profiler-created generation-2 GC cycles from the action interval without changing production behavior.

### D1. P7.1B -> P7.1C comparisons

| Workload | P7.1B | P7.1C final | Assessment |
|---|---:|---:|---|
| Normal Razor first / visual | 13.468 / 21.031 | 16.244 / 21.610 | PASS; no material regression |
| Normal Undo first / visual | 11.797 / 17.113 | 12.420 / 18.310 | PASS; no material regression |
| Normal Redo first / visual | 12.059 / 18.151 | 13.259 / 20.393 | PASS; no material regression |
| Normal Drag first | 4.580 | 4.595 | PASS |
| Normal Preset first | 12.758 | 10.724 | Improved |
| Normal Fill first | 15.105 | 8.529 | Improved |
| Dense overview Razor first / visual / quiet max | 21.065 / 26.620 / 178.114 | 22.460 / 28.901 / 171.216 | PASS |
| Dense true Preset first | 336.149 | 47.064 overview / 64.847 zoom30 | Large reduction; zoom strict gate miss |
| Dense true Fill first | 288.724 | 44.941 overview / 47.531 zoom30 | PASS |
| Dense true Drag visual | 667.520 | 90.830 overview / 91.431 zoom30 | PASS |

P7.1B did not record comparable Stroke/Gradient/Shadow dense-style figures, so no invented before number is shown.

### D2. Normal project final

| Action | First feedback | Visual | Gate |
|---|---:|---:|---|
| Razor | 16.244 | 21.610 | PASS |
| Undo | 12.420 | 18.310 | PASS |
| Redo | 13.259 | 20.393 | PASS |
| Drag | 4.595 | 53.887 | PASS |
| Preset | 10.724 | 29.742 | PASS |
| Fill | 8.529 | 26.011 | PASS |
| Stroke | 11.514 | 30.580 | PASS |
| Gradient | 15.697 | 35.216 | PASS |
| Shadow | 18.474 | 37.238 | PASS |

### D3. Dense 10,000 cues - 2-hour overview

| Action | First feedback | Visual | Gate |
|---|---:|---:|---|
| Razor | 22.460 | 28.901 | PASS |
| Undo | 19.980 | 25.835 | PASS |
| Redo | 20.565 | 26.783 | PASS |
| Drag | 8.676 | 90.830 | PASS |
| Seek | 16.481 | 317.595 | first feedback PASS; visual remains a viewport-tail issue |
| Preset | 47.064 | 70.748 | PASS |
| Fill | 44.941 | 66.603 | PASS |
| Stroke | 52.525 | 74.319 | **FAIL first <50** |
| Gradient | 51.623 | 75.033 | **FAIL first <50** |
| Shadow | 57.679 | 80.807 | **FAIL first <50** |

### D4. Dense 10,000 cues - 30-second zoom

| Action | First feedback | Visual | Gate |
|---|---:|---:|---|
| Razor | 21.851 | 28.835 | PASS |
| Undo | 20.239 | 25.960 | PASS |
| Redo | 20.749 | 26.616 | PASS |
| Drag | 8.813 | 91.431 | PASS |
| Seek | 12.789 | 45.118 | PASS |
| Preset | 64.847 | 84.264 | **FAIL first <50**; visual <150 PASS |
| Fill | 47.531 | 56.070 | PASS |
| Stroke | 47.535 | 56.664 | PASS |
| Gradient | 49.495 | 60.082 | PASS |
| Shadow | 55.938 | 71.303 | **FAIL first <50** |

The misses are not ASS compile pauses on the GUI thread. In the largest samples, the action callback is about 16-25 ms and first paint is delivered about 28-34 ms later; the first zoom Preset sample incurred a one-time 51.068 ms post-callback paint wait with 109 Qt paints/36 layout requests. This remains a real gate miss, even though it is far below the P7.1B 288-336 ms dense-style tail.

---

## E. T0-T6

Definitions:

| Marker | Meaning |
|---|---|
| T0 | Input dispatch begins |
| T1 | Production command begins |
| T2 | Command callback returns |
| T3 | First Timeline paint after T0 |
| T4 | Immediate visual state is correct |
| T5 | Critical event-loop work settles |
| T6 | Noncritical ASS/autosave/Advanced work also completes |

Dense zoom30 p95 (`T0 -> marker`, milliseconds):

| Action | T2 | T3 | T4 | T5 | T6 |
|---|---:|---:|---:|---:|---:|
| Drag | 51.372 | 8.813 | 91.431 | 542.305 | 542.305 |
| Preset | 16.381 | 64.847 | 84.264 | 435.984 | 435.984 |
| Fill | 16.038 | 47.531 | 56.070 | 437.184 | 437.184 |
| Stroke | 16.592 | 47.535 | 56.664 | 432.550 | 432.550 |
| Gradient | 21.470 | 49.495 | 60.082 | 438.032 | 438.032 |
| Shadow | 24.569 | 55.938 | 71.303 | 1,539.855 | 4,327.695 |

Drag T2 is the complete multi-move callback group, so its T3 can precede group-level T2; the first drag paint itself remains `8.813 ms`.

Shadow T6 includes the serial high-fidelity Remotion still. It does not delay T3/T4 and is not a continuous GUI stall, but it remains a multi-second background fidelity tail.

### Autosave phases, 10,000 cues

| Viewport | UI callback | Snapshot | Materialize | Serialize | Persist | fsync | T6 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Overview | 6.088 | 1.570 | 4.071 | 100.955 | 4.573 | 1.386 | 192.488 |
| Zoom30 | 5.974 | 1.573 | 4.545 | 77.486 | 5.533 | 1.464 | 186.915 |

The UI callback passes the `<10 ms` gate. Serialize/persist/fsync run on `studio-autosave`; no worker reads the live mutable graph.

---

## F. GIL / Event Loop

### F1. ASS isolation result

Each final dense run used one ASS compiler PID for the entire run (`43412` overview, `15696` zoom30). Representative late full-track compiles:

- immutable revision snapshot: about `1.7-1.9 ms`;
- persistent-process compile: about `80.4-85.3 ms`;
- authoritative ASS size: about `1.255 MB`;
- file publish: variable `3.229-52.487 ms` in the shown late samples.

Compile CPU work is in the child process, so it does not hold the GUI process GIL. mpv reload IPC remains actor-thread work. Duplicate revision cache, stale-generation rejection, and latest pending replacement are covered by focused tests.

### F2. Profiler perturbation

The first dense profiler implementation rebuilt a 10,000-cue settlement tuple every 16 ms. Periodic `100-130 ms` outliers moved exactly with generation-2 GC. The profiler now fingerprints runtime/revision identities and supports `--low-perturbation --collect-before-action`. This removed the profiler-created periodic GC outliers from final evidence; it did not alter production code.

### F3. Remaining gaps

- Final zoom30 low-perturbation maximum heartbeat lateness: `90.382 ms`.
- Final overview low-perturbation contained one `583.663 ms` Stroke #4 process heartbeat gap.
- A detailed GC-isolated overview run contained one `643.200 ms` Stroke #5 gap whose sampling context was `_flush_deferred_updates`.
- The actual traced `_flush_deferred_updates` duration in that interval was `26.920 ms`; `WaveformTimeline.paintEvent` was `14.199 ms`.
- No GUI-thread mpv IPC, child-process start, GC transition, ASS compile/write, or long Qt receiver event explains the full gap.
- A separate `QApplication.notify` trace ran 40 dense style changes. No style receiver/event exceeded `50 ms`; its slow Qt events occurred only during startup.

Therefore the gap is reported as **externally scheduled/unattributed process lateness**, not as a 583/643 ms production method. The desired event-loop `max <100 ms` is not cleanly satisfied by the overview evidence, so the GIL/event-loop gate remains partial despite the removal of the former deterministic GIL contention.

---

## G. Visual Evidence

### Renderer pixels

- Result: `tmp/p71c/renderer-pixels/result.json` (`pass=true`)
- Shadow contact sheet: `tmp/p71c/renderer-pixels/shadow-matrix-contact-sheet.png`
- Production chain recorded by the result: composition props -> Remotion `SubtitleOverlay` -> `TrustedSubtitle` -> PNG pixels.
- Motion None early/middle/late SHA-256 pixel hashes are identical.
- Explicit Motion hashes differ; middle opacity exceeds early and late.
- Shadow foreground darkening is zero for all tested combinations and strengths.

### Transform headed Runtime

- Result: `tmp/p71c/transform-headed/result.json` (`pass=true`)
- Contact sheet: `tmp/p71c/transform-headed/transform-headed-contact-sheet.png`
- Alpha layer: `tmp/p71c/transform-headed/transform-alpha-layer.png`
- `PrintWindow + Qt-overlay`: `tmp/p71c/transform-headed/transform-printwindow-qt-composite.png`
- mpv composite: `tmp/p71c/transform-headed/transform-mpv-composite.png`

Measured Transform facts:

```text
interior_nontransparent_pixels_excluding_controls = 0
interior_max_alpha_excluding_controls = 0
edge_max_alpha = 255
handle_count = 8
active_compositor_overlay_ids = [1]
is_window = false
native_window = false
```

This is **FORMAL HEADED VERIFIED** using production `MainWindow`, real mpv, and app-owned `PrintWindow + Qt-overlay`/mpv composite paths. It is not a foreground desktop capture and not a human click session.

`real_user_click=false`. **REAL USER CLICK NOT VERIFIED.**

---

## H. Regression

| Contract | Result | Evidence |
|---|---|---|
| Transform interior transparent | PASS | Unit pixel + headed alpha/composite |
| Transform body hit/resize handles retained | PASS | Hit test, 8 handles, headed overlay ownership |
| Gradient Motion None static | PASS | Live-canvas test + identical renderer pixels |
| Explicit Motion still animates | PASS | Live-canvas test + differing renderer pixels |
| Shadow foreground intact | PASS | 20-case renderer matrix |
| Solid/Gradient/Stroke/combined/multiline | PASS | Renderer matrix |
| Immutable render revision/parity/sharing | PASS | Focused tests |
| ASS persistent process/cache/latest/recovery/shutdown | PASS | Focused tests + final run PIDs |
| Immutable autosave and explicit flush | PASS | Focused tests + phase timings |
| mpv timeout/broken pipe/crash/latest/shutdown | PASS | Focused tests |
| Razor/Undo/Redo P7.1B gates | PASS | Normal + both dense viewports |
| Undo/Redo visual/runtime consistency | PASS | Focused runtime/UI suites |
| Existing project/autosave/reopen | PASS | Project/runtime tests |
| Python focused P7.1C + P7.1A core | PASS | `24 passed` |
| Focused non-UI/runtime | PASS | `98 passed, 2 warnings` |
| Advanced lifecycle/runtime | PASS | `63 passed, 521 warnings` |
| `tests/test_studio_ui.py` | PASS | `72 passed, 28 warnings` |
| TypeScript renderer | PASS | `tsc --noEmit -p renderer/tsconfig.json` |
| Python syntax | PASS | targeted `py_compile` |
| Strict dense first-feedback gate | **FAIL/PARTIAL** | Five viewport/action combinations above 50 ms |
| Event-loop max <100 ms | **PARTIAL** | zoom passes; isolated overview gaps remain unattributed |
| Real user click | **NOT VERIFIED** | `real_user_click=false` |

Stable failures outside P7.1C, independently rerun:

- `tests/test_studio_review.py`: review-key exit expectation.
- `tests/test_studio_review.py`: manual-learning baseline expectation after model adoption.
- `tests/test_studio_secondary_theme.py`: ComboBox popup translucency expectation.

These three are **BASELINE FAILURE** and were not rewritten or repaired to make P7.1C green.

The worktree's unrelated tracked/untracked changes were preserved. No reset, checkout, clean, stash, bulk format, or commit was used.

---

## I. Remaining Bottlenecks

1. **Strict dense first feedback:** overview Stroke/Gradient/Shadow and zoom30 Preset/Shadow remain 1.6-14.8 ms above the `<50 ms` target. The dominant measured shape is a 16-25 ms style callback followed by a roughly 28-34 ms first-paint wait, not a GUI-thread ASS compile.
2. **One-time Preset paint churn:** zoom30 Preset #1 produced 109 paints and 36 layout requests and reached first feedback at `64.847 ms`; later samples were near 47-51 ms. Control/layout invalidation should be narrowed without delaying feedback or extending debounce.
3. **Unattributed overview scheduling gaps:** the 583/643 ms process heartbeat gaps need OS/ETW-level scheduling evidence before assigning a production caller. Timeline should not be changed merely to hide an unproven attribution.
4. **Dense overview Seek visual tail:** first feedback is `16.481 ms`, but visual settle is `317.595 ms`. This is outside the primary P7.1C style gate but remains a real viewport tail.
5. **Advanced high-fidelity background tail:** Shadow T6 can exceed 4 seconds because a Remotion still is still a Node/Chrome job. It is serialized/latest-wins and does not block immediate feedback, but a persistent Remotion daemon remains future architecture work, outside P7.1C.
6. **Manual acceptance:** the user's original three defects now have formal production-path evidence, but post-fix human click/drag/resize/visual confirmation is still required before claiming ordinary-user acceptance.

## Final Decision

The production fixes and automated/formal evidence satisfy the visual correctness, immutable boundary, ASS isolation, autosave, mpv robustness, and P7.1B regression requirements. Because the strict dense first-feedback target and overview event-loop maximum are not fully green, the truthful final label is:

```text
P7.1C IMPLEMENTED
VISUAL CORRECTNESS VERIFIED
RENDER/AUTOSAVE ISOLATION VERIFIED
STRICT PERFORMANCE GATE PARTIAL
REAL USER CLICK NOT VERIFIED
P7.1C COMPLETE NOT DECLARED
```
