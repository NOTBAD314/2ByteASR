# P22.9 Release Candidate Stabilization / Product Friction Report

Date: 2026-08-18

## RC baseline

- Frozen commit: `00eeb1f feat: freeze P22 release candidate baseline`
- Annotated tag: `p22-rc1-baseline`
- Frozen evidence: `P22_ACCEPTANCE_REPORT.md`, `P22_RC_BASELINE.json`, `screenshots/p22/`
- Baseline guards: Cold Start 1131.324 ms, Page Switch p95 31.989 ms, Studio Open 13.292 ms, Cue Select 4.095 ms, Timeline Playback 1.345 ms.

## Stabilization changes

- Crash recovery now offers Restore Autosave, Open Formal Save, or Ignore. Recovered state remains dirty until explicitly saved.
- Normal shutdown runs the full Studio cleanup path: it joins and serializes autosave writes, flushes the newest snapshot, closes MPV, and removes event filters. Formal saves cannot be followed by a stale background autosave.
- Missing-media relink probes duration and basic metadata, warns on a clear mismatch, and requires explicit confirmation before binding it.
- Render output requires explicit overwrite. Partial output stays atomic; known hardware encoder failures can fall back to software and incompatible audio Copy can fall back to AAC with a visible notice.
- Home import accepts ordinary `.flv` and `.avi` recordings. `Ctrl+Enter` starts recognition and `Esc` safely requests cancellation.
- Applying one Style to many cues is now one atomic Undo command and one UI refresh. Consecutive edits to the same range merge and immediately release discarded 10,000-Cue payloads. This removes both the O(n-squared) refresh path and the retained Undo-memory spike found during soak.

## Real workflow evidence

Two source recordings were probed without writing beside the media:

| Material | Duration | Streams |
| --- | ---: | --- |
| `2026-08-16 16-16-46 洛克！30颗棱镜球试试看！.flv` | 684.850 s | H.264 2560x1440 + AAC 48 kHz stereo |
| `2026-08-14 19-54-28 一起看崩铁前瞻！.flv` | 2320.334 s | H.264 2560x1440 + AAC 48 kHz stereo |

A 15-second segment from the first real FLV completed this retained path:

`FLV source -> MP4 clip -> .2byteproj -> save/reload -> ASS -> H.264/AAC render -> FFprobe -> MPV decode`

Result: 15.000 s, 2560x1440, MPV decode return code 0. Evidence is under `tmp/p22.9-real-workflow/real-render-report.json`; screenshot: `screenshots/p22.9/real-media-studio.png`.

The full 11:24 and 38:40 recognition runs were not completed. The source launch reaches `MAIN_WINDOW_CREATED`, `FIRST_PAINT`, and `INTERACTIVE` in about 2.01 s, but the frameless Qt window exposes no targetable geometry/handle to the available desktop automation path when launched with media. A registered-app launch eventually exposed accessibility text, while indexed clicks still failed with `coordinate input geometry is unavailable`. This prevented a reliable real click-through of Start, Cancel, restart, Priority Review, and final render. Unit/integration results below are not presented as a substitute for that missing full run.

## Data safety and failures

### Crash recovery

- Automated: newer autosave recovery, recovered-dirty state, formal save commit, stale autosave generation, shutdown flush, and close-time worker joining.
- Result: covered by the focused Studio suite; passing.
- Not completed: a destructive real-process kill after each requested edit type. The live window targeting issue above prevented reliable state-by-state UI confirmation.

### Missing media relink

- Automated: matching metadata path and mismatched duration/metadata confirmation gate.
- Result: passing.
- Not completed: manual file-picker relink against a renamed full recording, for the same window-geometry limitation.

### Render recovery

- Real: existing output correctly raised `FileExistsError`; after retaining the previous file, the render completed and decoded in MPV.
- Automated: atomic replacement, hardware-to-software fallback classification, audio Copy-to-AAC fallback classification, and failure preservation.
- Not completed on a real filesystem/device: actual disk-full, permission-denied volume, hardware encoder removal, and user cancellation during a long render.

### Recognition degradation

- Passing automated coverage includes missing managed environment, cancellation/re-entry, CUDA requirement messaging, missing API keys, API/LLM failure fallback, glossary AI failure fallback, and `degraded_success` reporting.
- Result: `62 passed` in the focused degradation suites.
- Not completed on the live 11/38-minute recordings: real CUDA OOM, real network timeout, and real evidence-model failure while Primary ASR continues.

## 10,000-Cue stress and Undo integrity

The retained five-hour synthetic project contains 10,000 cues and four speakers.

- Cue selection: p95 8.082 ms in the first full profile; clean combined probe approximately 1-3 ms.
- Timeline horizontal scroll: p95 3.647 ms.
- Timeline zoom: p95 5.878 ms.
- Follow Playhead: p95 18.637 ms.
- Inline edit: p95 12.479 ms.
- Global Style change: before the fix, one control change created 10,000 commands and 10,000 full refreshes; after the fix it is one atomic command and completed in about 2.17 s including deferred UI work.
- Mixed chain: Text Edit -> Q/W Timing -> Split -> Speaker Change -> Style Change -> Speaker Merge -> Delete -> Undo x7 -> Redo x7.
- Integrity result: Undo exactly matched the initial serialized project, Redo exactly matched the final serialized project, and save/reload exactly matched the final state.

## Soak

The final synthetic editor soak completed and is recorded in `tmp/p22.9-real-workflow/soak-30min-report.json`.

| Metric | Initial | Final sampled / total | Result |
| --- | ---: | ---: | --- |
| Duration | - | 1800.36 s | Complete |
| Iterations | 0 | 27,572 | Complete |
| Select / Zoom / Playhead | 0 | 27,572 each | Complete |
| Resize / Panel / Style attempts | 0 | 111 / 69 / 56 | Complete |
| RSS | 178.82 MB | 209.89 MB at 1740 s | +31.07 MB (+17.4%) |
| QWidget | 2339 | 2339 | Stable |
| QTimer | 16 | 16 | Stable |
| Python threads | 1 | 1 | Stable |

The object/process counts do not indicate a QWidget, QTimer, or Python-thread leak. RSS did continue rising at roughly 1 MB/min rather than clearly plateauing inside 30 minutes, so this is retained as a residual memory high-water risk instead of being reported as fully stable.

A separate patched-code probe covered the operations not reached 100 times in the main soak:

- 100 Tool Panel toggles: RSS 248.39 -> 248.42 MB; Python heap 58.02 -> 58.04 MB; object counts unchanged.
- 100 real global Style changes over 10,000 cues: 214.707 s total; RSS +8.88 MB; traced Python heap +3.13 MB; Undo stack remained one merged command; Undo/Redo restored the final 54 px value.
- 20 Home <-> Studio project reentries: 9.026 s. After Qt DeferredDelete and `gc.collect()`, QWidget net growth was zero and traced Python heap returned from 58.39 to 58.16 MB (58.13 MB initial). RSS retained a +37.03 MB allocator high-water mark.
- No MPV/FFmpeg child was used by the isolated offscreen probe. The real render/decode path is reported separately above.

## Performance guard rerun

| Guard | P22 baseline | P22.9 final rerun | Status |
| --- | ---: | ---: | --- |
| Cold Start | 1131.324 ms | 1229.745 ms | Pass (< 3000 ms) |
| Page Switch p95 | 31.989 ms | 33.080 ms | Pass (< 100 ms) |
| Studio Open p95 | 13.292 ms | 14.232 ms | Pass (< 500 ms) |
| Cue Select p95 | 4.095 ms | 3.804 ms | Pass (< 20 ms) |
| Timeline Playback p95 | 1.345 ms | 1.747 ms | Pass (< 20 ms) |

No guard shows an obvious regression.

## Regression results

- P22 A-E acceptance: pass.
- P22.9 focused stabilization/degradation suite: `162 passed`, two PySide6 deprecation warnings.
- Studio project/command/render subset: `25 passed` before the bulk-style fix; post-fix command/UI/performance subset: `46 passed`.
- Final affected-path rerun after autosave ordering, close cleanup, and merged-payload release: `88 passed`, two existing PySide6 deprecation warnings.
- Real Studio render acceptance: save/reload, ASS/TXT, Undo/Redo, FFmpeg render, FFprobe validation, and MPV decode passed.

## Filesystem and process hygiene

- No `.2byteproj`, autosave, preview ASS, cache, proxy, backup, or learning metadata was written beside either source recording.
- Project-internal evidence is under the workspace `tmp/` acceptance roots and `%LOCALAPPDATA%/2ByteASR` isolation roots.
- No MPV or FFmpeg worker remained after the checks. Test-created Python processes were explicitly closed.
- User-modified `2byteasr_settings.json` and unrelated untracked reports/screenshots remain outside the stabilization commit.

## Friction by severity

### P0 Blocking

None confirmed in the automated and retained render paths.

### P1 Major efficiency or confidence impact

1. Frameless Qt source launches can reach first paint while exposing no Windows main-window handle/geometry to accessibility automation.
   - Step: launch with a real FLV, then attempt to target or click the window.
   - Cause: frameless/native resize window integration does not expose stable geometry through the current Windows automation provider.
   - Fixed: No.
   - Recommendation: expose a stable native top-level window/accessibility geometry and add an automation smoke test for media import, Start, Cancel, and restart.

2. Full live 11:24 and 38:40 first-user E2E remains unverified.
   - Step: Import -> Profile/Glossary -> Start -> Cancel -> restart -> review -> Studio -> export/render.
   - Cause: item 1 prevented reliable live controls; headless tests cannot prove the full user journey.
   - Fixed: No.
   - Recommendation: rerun on an interactive desktop after the window-targeting issue is resolved; do not release based only on the retained short render.

3. Global Style update on 10,000 cues previously refreshed the entire Studio once per cue.
   - Step: choose all subtitles and change Style.
   - Cause: 10,000 `SetCuePresentationCommand` callbacks each called `_changed()`.
   - Fixed: Yes. One `SetCuesPresentationCommand` now performs one validation, one refresh, and one merged Undo entry; discarded merged payloads are released immediately.

### P2 Minor workflow friction

1. Retained render scripts that reuse output names now stop on existing output.
   - Step: rerun render acceptance over an existing final file.
   - Cause: the new explicit-overwrite safety contract is stricter than older scripts.
   - Fixed: Product behavior is correct; test workflow retains/renames the prior artifact before rerun.

2. Source-launched windows may take longer to become enumerable than their `INTERACTIVE` startup marker implies.
   - Step: source launch followed by immediate automation attach.
   - Cause: native handle exposure lags or remains absent.
   - Fixed: No; tracked with P1 item 1.

3. The 30-minute 10,000-Cue soak retained a rising RSS high-water mark.
   - Step: continuous select, timeline window/zoom, playhead reveal, resize, panel, and Style attempts.
   - Cause: no live QWidget/QTimer/thread growth was found; focused tracemalloc probes show temporary project/UI allocations are reclaimed from the Python heap while the Windows working set is not returned immediately.
   - Fixed: Partially. The concrete merged Style-command retention was fixed (100 changes now add about 3.13 MB traced heap instead of about 165 MB). The remaining 30-minute RSS slope did not clearly plateau.
   - Recommendation: run a 2-4 hour interactive soak before final public release and compare private bytes as well as RSS; do not start a broad performance rewrite in P22.9 without a retained-allocation trace.

### P3 Visual polish

No new P3 item was prioritized. Command Palette, Smart Timing Align, Timeline Minimap, Scene Detection, new models, and new Style features remain future work and were not implemented.

## Release recommendation

The 30-minute synthetic soak and focused operation probes are complete, the performance guards are healthy, and the concrete 10,000-Cue global Style regressions are fixed. Do not label P22.9 fully real-workflow validated until the full 11/38-minute interactive E2E is rerun on a targetable Windows window; retain the RSS high-water trend as a release risk requiring a longer soak. Stop here; do not start P23.
