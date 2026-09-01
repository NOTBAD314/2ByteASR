# P6.8 — Subtitle Rendering / Transform / Project Open / ASR / AI Style Report

Date: 2026-08-25  
Scope: P6.8 only. Export redesign and Timeline editing core were intentionally left out.

## Outcome

P6.8 implementation is complete at the source, automated-test, and formal-headed-harness levels.

- Existing Native subtitles remain visible while an Advanced frame is preparing or has failed.
- Advanced subtitle and Transform pixels now cross mpv's native Windows composition boundary without creating another Qt top-level/native overlay window.
- Transform remains a non-window, non-native child; its visible rectangle and eight handles are mirrored into mpv while the same widget remains the only interaction/state owner.
- Project open schedules one asynchronous waveform extraction, launches no thumbnail extraction, and produced no new visible helper/CMD window in the final headed run.
- Clip Assistant, Studio recognition, quick-analysis routing, AI preview cards, Style Recipe V2, and preset batch management are implemented.
- The final Studio mpv screenshot visibly contains a large yellow-to-cyan gradient subtitle.

This is **not** a real-user acceptance claim. The final harness records `real_user_click: false`.

## Evidence classes

- **SOURCE VERIFIED** — implementation was inspected in the working tree.
- **TEST VERIFIED** — deterministic automated tests passed.
- **FORMAL HEADED VERIFIED** — automated Windows harness used the production `MainWindow`, real PySide/Win32 widgets, mpv/libass, and the trusted Remotion renderer.
- **REAL USER CLICK VERIFIED** — only valid after the user physically clicks/tests the build.
- **NOT VERIFIED** — no defensible runtime evidence was collected.

Formal artifact: [`tmp/p68-runtime/runtime-result.json`](tmp/p68-runtime/runtime-result.json)  
Harness: [`scripts/verify_p68_runtime.py`](scripts/verify_p68_runtime.py)

## Formal headed fixture and results

The final run used the retained real FLV:

- 9,273,779,557 bytes
- 7,298,261 ms (about 2:01:38)
- 2560×1440
- Windows device-pixel ratio 1.75 (175% DPI)

Final measurements:

| Check | Result | Evidence |
|---|---:|---|
| `open_studio_project()` return | 1168.4 ms | FORMAL HEADED VERIFIED |
| mpv ready wait after return | 543.0 ms | FORMAL HEADED VERIFIED |
| New visible windows during open + 5 s | 0 | FORMAL HEADED VERIFIED |
| Open-path waveform FFmpeg starts | 1 | FORMAL HEADED VERIFIED |
| Open-path thumbnail FFmpeg starts | 0 | FORMAL HEADED VERIFIED |
| Transform | non-window, non-native, 8 handles | FORMAL HEADED VERIFIED |
| 300 logical-pixel upward pointer drag | subtitle-space Y 1038 → 594 | FORMAL HEADED VERIFIED |
| Handle resize | font size 52 → 101 | FORMAL HEADED VERIFIED |
| Gradient frame | 1280×720; overlay IDs `[0, 1]` | FORMAL HEADED VERIFIED |
| AI cards | 3 real 640×240 renderer frames | FORMAL HEADED VERIFIED |
| AI sample | `(960, 540)`, 88 px, two lines | FORMAL HEADED VERIFIED |
| AI motion | seven renderer frames, then one playback pass | FORMAL HEADED VERIFIED |
| Razor/Undo new visible windows | 0 | FORMAL HEADED VERIFIED |

Screenshots:

- [`02-transform-mpv-composite.png`](tmp/p68-runtime/02-transform-mpv-composite.png) — Native subtitle plus complete Transform rectangle and eight handles in mpv's own screenshot.
- [`03-gradient-mpv-clean.png`](tmp/p68-runtime/03-gradient-mpv-clean.png) — clean real-video-plane yellow/cyan gradient.
- [`03-gradient-frame.png`](tmp/p68-runtime/03-gradient-frame.png) — independent transparent Remotion output.
- [`06-recognition-sheet.png`](tmp/p68-runtime/06-recognition-sheet.png) — themed in-Studio recognition sheet.
- [`07-ai-abc-motion.png`](tmp/p68-runtime/07-ai-abc-motion.png) — real centered AI renderer card.
- [`08-style-preset-manager.png`](tmp/p68-runtime/08-style-preset-manager.png) — grouped preset batch manager.

## Required answers

### 1. Why subtitles could disappear after P6.7

**SOURCE VERIFIED / FORMAL HEADED VERIFIED**

There were three interacting causes:

1. The route could assign Advanced ownership and suppress Native ASS before the user had dependable Advanced pixels.
2. a `PyObject` publication emitted from a plain Python render thread was not a reliable main-thread delivery boundary in the failing runtime, so a completed PNG could exist without ever becoming the live canvas frame.
3. On Windows, mpv renders through the native `--wid` D3D surface. A Qt alien child can report `visible == true` while its pixels are physically below that native plane. The P6.7 report proved the renderer PNG, but not that those pixels reached the real Studio video plane.

The repair is:

- `ensure_active_subtitle_renderer()` keeps Native ASS authoritative until a same-cue Advanced snapshot has real pixels and a valid geometry.
- Advanced failure explicitly restores/keeps the readable Native fallback or the last valid same-cue frame.
- worker results enter a queue drained on the Qt main thread.
- the one Qt-owned Advanced bitmap is mirrored through mpv `overlay-add` as BGRA. This crosses the native composition boundary without introducing another ownership model or top-level window.

Relevant source: `twobyteasr/studio_ui.py:10345`, `twobyteasr/studio_ui.py:10412`, `twobyteasr/studio_ui.py:10474`, `twobyteasr/studio_ui.py:10583`, `twobyteasr/studio_mpv.py:315`.

### 2. Why the Transform Box disappeared

**SOURCE VERIFIED / FORMAL HEADED VERIFIED**

Removing the P6.7 top-level mirror was correct, but the surviving non-native Transform child was subject to the same mpv/D3D paint-order boundary. Its Qt state existed while its pixels could be hidden by the native video plane. Lifecycle guards could also leave it hidden after open/seek/route changes.

The repaired lifecycle is centralized in `ensure_active_subtitle_renderer()`:

- project/video ready;
- cue selected;
- playhead inside cue;
- paused;
- Transform checked;
- no active T-key inline editor.

The interaction widget remains `isWindow() == false` and `WA_NativeWindow == false`. Its visual is rendered from that same widget into mpv overlay ID 1. The formal 175% DPI run captured the full rectangle and all eight handles and changed both persisted position and font size.

Relevant source: `twobyteasr/studio_ui.py:2642`, `twobyteasr/studio_ui.py:2931`, `twobyteasr/studio_ui.py:10474`.

### 3. Did `AdvancedLiveCanvas` block subtitles or mouse input?

**SOURCE VERIFIED / TEST VERIFIED / FORMAL HEADED VERIFIED**

It could obscure Native output logically when Advanced ownership was taken too early, but it no longer blocks input:

- `AdvancedLiveCanvas` is a non-native child.
- `WA_TransparentForMouseEvents == true`.
- visual order is `mpv < Advanced (ID 0) < Transform (ID 1)`.
- only the Transform widget accepts drag/resize events.

The formal trace recorded `advanced_is_window=false`, `transform_is_window=false`, `transform_native=false`, and active compositor IDs `[0,1]`.

### 4. Project Open flash: exact call site

**SOURCE VERIFIED / FORMAL HEADED VERIFIED**

The remaining P6.7 open-path process chain was:

`StudioProjectController.open_project()`  
→ `page._generate_waveform(project.media.path)` (`twobyteasr/studio_project_controller.py:526`)  
→ `generate_waveform_cache()`  
→ `_decode_level0()`  
→ FFmpeg.

The previous thumbnail chain was Timeline paint  
→ `VideoThumbnailCache.get(... request_missing=True)`  
→ `VideoThumbnailCache.request()`  
→ `VideoThumbnailCache._extract()`  
→ FFmpeg (`twobyteasr/studio_video_track.py:27-88`).

Both subprocess paths now use the hidden-process wrapper. Open deliberately sets `timeline.thumbnail_requests_enabled = False` (`twobyteasr/studio_project_controller.py:396`). The final open monitor observed the expected mpv process and one background waveform FFmpeg (plus hidden Windows console-host process state), but **zero visible HWNDs and zero visible CMD windows**.

### 5. Do waveform/thumbnail still start repeatedly?

**SOURCE VERIFIED / TEST VERIFIED / FORMAL HEADED VERIFIED**

- Waveform: one start in the final open run. `_generate_waveform()` first checks the loaded cache, then deduplicates by resolved media key through `_waveform_inflight`, and starts one daemon thread (`twobyteasr/studio_ui.py:8729-8763`).
- Thumbnail: zero starts in the final open run. Studio open may consume a disk thumbnail but cannot request a missing one. Cover generation is confined to ingest/library work, not Studio open.
- The UI enters `LOADING / 分析音频…` before the background waveform work begins.

### 6. Quick ASR cold/warm times

**NOT VERIFIED**

No real 13-minute ASR inference was run in this pass. Therefore there is no defensible cold-start time, warm-start time, 60–90 second target result, or real RTF to report.

What is verified:

- the sheet shows elapsed time from dispatch;
- runtime events map to `准备模型`, `加载权重`, `初始化 CUDA`, `分析音频`, `识别中`, and `写回工程`;
- completion displays actual media-duration / elapsed-time `× realtime`.

This is source/test evidence only, not a performance result.

### 7. Was a warm recognition worker/session adopted?

**SOURCE VERIFIED / TEST VERIFIED**

Yes, as a persistent in-process Studio ASR model session rather than a new visible helper process.

- Studio recognition starts `begin_local_asr_session(persistent=True)` through the service layer.
- Qwen and FunASR model objects are retained and counted as warm reuse.
- ordinary queue cleanup does not unload a persistent Studio session.
- forced app shutdown/model reset remains the release boundary.

The test verifies that the same model object is reused and the warm-reuse counter increments. Actual warm latency remains **NOT VERIFIED**.

Relevant source: `twobyteasr/asr.py:102-214`, `twobyteasr/service.py:332-392`.

### 8. Actual analysis vs final pipeline difference

**SOURCE VERIFIED / TEST VERIFIED**

Analysis mode is not the final-quality pipeline:

- stage budget is 8 instead of 11;
- it runs primary ASR, necessary timeline/alignment, master-draft construction, and local grouping;
- it skips Qwen review evidence, FireRedASR2-LLM dispute review, cloud polish, and AI grouping;
- analysis output is stored as `analysis.srt` / analysis transcript state and does not replace the formal cue list;
- final mode retains the expensive review/polish path and explicit replace policy.

Relevant source: `moss_firered_pipeline.py:2560-2575`, `moss_firered_pipeline.py:2777-3006`, `twobyteasr/studio_project.py:882-984`.

### 9. Why Gradient passed the formal renderer but failed real Studio

**SOURCE VERIFIED / FORMAL HEADED VERIFIED**

The old check stopped at “the renderer returned a correct PNG.” It did not prove:

- the worker result reached the Qt main thread;
- the Advanced canvas had non-zero, same-cue geometry;
- its pixels were above mpv's native D3D plane;
- Native suppression and Advanced ownership changed atomically.

P6.8 closes the entire chain. Advanced pixels are cropped, converted to Windows BGRA, scaled from device-independent Qt geometry to physical pixels using DPR, and sent to mpv overlay ID 0. Transform uses ID 1. The final mpv-owned screenshot clearly shows the gradient over the real FLV.

The final color sample also exposed a second visual defect: stroke and fill were painted in the same Remotion span stack. `TrustedSubtitle.tsx` now renders transparent stroke layers at z=1 and a dedicated gradient fill layer at z=2 (`renderer/src/components/TrustedSubtitle.tsx:145-146`).

### 10. AI Preview real position and size

**SOURCE VERIFIED / TEST VERIFIED / FORMAL HEADED VERIFIED**

- Snapshot: 640×240 (16:6).
- Sample: `精彩操作 Aa 123\n第二行测试字幕`.
- Subtitle position: project center `(960, 540)`, alignment 5.
- Minimum font size: 88 px.
- UI preview height: at least 180 px.
- Final formal run produced all three renderer-backed cards; no painted placeholder was accepted as renderer evidence.
- Motion renders seven seek-safe frames at 0, 90, 220, 520, 1120, 2050, and 2350 ms, then plays one 125 ms/frame pass.

Final formal timing was 6533.5 ms for three stills, 15310.1 ms to prepare the seven-frame motion sample, and 581.5 ms for playback completion. These are correctness measurements, not a performance target.

### 11. Background Card schema

**SOURCE VERIFIED / TEST VERIFIED**

The formal schema and trusted renderer support:

```text
background = {
  enabled, type, fill, gradient, opacity,
  padding_x, padding_y, radius,
  border, shadow, texture, transform
}
```

Trusted types include solid, paper, film card, speech bubble, label strip, pixel panel, neon frame, TV plate, and glitch terminal. Texture, border, shadow, transform, decorations, and panel gradient are normalized by `advanced_renderer.py` before entering the trusted React component.

The 1930s fixture includes a film card, film grain, border, shadow, vignette/perforation marks, and card transform. Formal AI cards reported `background_type=film_card` for all three generated variants.

### 12. New Motion vocabulary

**SOURCE VERIFIED / TEST VERIFIED / TypeScript VERIFIED**

Entrance: fade, slide, scale, spring pop, overshoot, slam, wipe, mask reveal, type-on, letter stagger, flip, rotate, drop, squash/stretch.  
Hold: breath, micro-jitter, handheld, wiggle, float, pulse, flicker, film gate, chromatic split, boil, per-letter bounce.  
Exit: fade, slide, scale, collapse, scatter, mask close, wipe, drop, blur-out.  
Modifiers: delay, stagger, easing, spring, amplitude, frequency, seed, direction.

The Remotion implementation derives all motion from the current frame and recipe; there are no wall-clock-only animations, so stills and seeking are deterministic.

### 13. AI semantic validation

**SOURCE VERIFIED / TEST VERIFIED**

Provider output is parsed into validated recipes, not executable code. For semantic directions such as 1930s/rubber-hose/old-film, a result must hit at least three evidence categories such as palette, irregular layered outline, film card, grain, vintage marks, film-gate/flicker, squash/stretch, or suitable font. Default white text + one black stroke + fade is rejected. A failed first response receives a corrective retry with the validation error.

### 14. A/B/C diversity

**SOURCE VERIFIED / TEST VERIFIED**

Each recipe receives a six-dimensional signature: font category, fill, stroke, background, motion, and layout. All three signatures must be distinct and at least three dimensions must vary. Otherwise the provider receives one corrective retry. The deterministic offline fallback also generates three materially different variants.

### 15. Preset Manager

**SOURCE VERIFIED / TEST VERIFIED / FORMAL HEADED VERIFIED**

The Preset `…` menu opens an in-window Style Preset Manager grouped into:

- built-in (read-only);
- custom;
- AI generated.

It supports checkbox multi-select, favorite, rename, delete selected, delete all AI-generated, export, and import. Built-ins cannot be deleted. The formal run selected two AI presets and verified batch deletion while keeping built-ins.

Relevant source: `twobyteasr/style_presets.py:29-259`, `twobyteasr/studio_ui.py:10675`.

### 16. Tests

**TEST VERIFIED**

The exact 21 P14 test names exist in [`tests/test_p68_acceptance_contracts.py`](tests/test_p68_acceptance_contracts.py) and pass: **21 passed**.

Final combined P0/P6.6/P6.7/P6.8/ASR/session/mpv/geometry/recipe/AI/renderer regression: **138 passed, 11 warnings**.

Additional checks:

- Renderer TypeScript: `npm exec -- tsc --noEmit` — pass.
- `git diff --check` — exit 0; only pre-existing CRLF conversion warnings.
- Formal headed harness — exit 0.
- Legacy `tests/test_p4_stage_fixes.py` with workspace-local `LOCALAPPDATA`: **12 passed, 1 failed**. The remaining test monkeypatches the removed internal symbol `twobyteasr.studio_ai.post_chat_completion`; production AI now uses the provider abstraction. This legacy internal-API mismatch is not reported as a P6.8 pass.

### 17. Remaining issues

1. **REAL USER CLICK VERIFIED: NOT VERIFIED.** The user must still physically confirm open, drag, resize, gradient, and close/reopen behavior in the distributed GUI.
2. **Quick-ASR cold time, warm time, and RTF: NOT VERIFIED.** The architecture and UI telemetry are present, but a real 13-minute cold/warm pair was not run.
3. The formal harness uses `QTest` to inject Transform mouse events into the real headed widget. That verifies real widget logic and real mpv pixels, but it is not equivalent to a human mouse click.
4. Advanced previews invoke hidden Remotion/Chrome subprocesses. No visible HWND appeared, but AI motion preparation remains relatively slow (~15.3 s for seven frames) and could benefit from a retained renderer/browser worker in a later phase.
5. The old P4 endpoint unit test targets an obsolete private function and should be migrated to the provider contract; it was deliberately not hidden or counted as green.

## P6.7 non-regression

**TEST VERIFIED / FORMAL HEADED VERIFIED**

- Razor did not create a visible window and did not jump the playhead to zero.
- Undo/Redo, Q/W, Delete, and empty-timeline playback protections remain covered by the 138-test regression group.
- Advanced and Transform canvases remain non-window/non-native.
- No reset, checkout, clean, stash, commit, bulk format, or dirty-runtime deletion was performed.

## Final acceptance boundary

P6.8 stops here as requested.

- SOURCE VERIFIED: complete for the requested scope.
- TEST VERIFIED: complete for the requested scope.
- FORMAL HEADED VERIFIED: complete for A/B/C/D/E/F/H/I/J plus P6.7 regression.
- REAL USER CLICK VERIFIED: NOT VERIFIED.
- Quick-ASR real cold/warm/RTF: NOT VERIFIED.
