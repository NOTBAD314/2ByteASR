# CODEX P6.5 Runtime Repair / AI Style Report

Date: 2026-08-24  
Repository: `C:\Users\12\Desktop\2ByteASR`  
Scope: P6.5 only; Export redesign was not started.  
Overall acceptance: **PARTIAL**

P6.5 implementation, existing-project migration, real Google Antigravity A/B/C generation, and relevant automated regressions are complete. The result is `PARTIAL`, not `ACCEPTED`, because the current Windows desktop/assistive interface stopped exposing the real `quick_start.py` HWND. Consequently the required 20 Razor / 20 T / 20 Lock / 20 Delete / 10 Candidate Add sequence and post-fix screenshots could not be performed through the user's visible Runtime. No deterministic fixture, QWidget grab, or internal Runtime driver is substituted for that missing acceptance.

## 1. Actual modified surface

The repository was already a large dirty worktree with overlapping earlier phases. No phase-only clean baseline exists, so this report does not invent a P6.5-only `git diff --stat`. The files directly changed or added for this repair are:

- `twobyteasr/processes.py`: canonical Windows child launcher, explicit `.cmd/.bat` wrapping, hidden flags, pipe/DEVNULL policy, PID/command/window/exit instrumentation, timeout tree termination.
- `twobyteasr/studio_cue_controller.py`, `twobyteasr/studio_ui.py`, `twobyteasr/studio_workspace.py`: structural edit paths no longer request advanced still rendering.
- `twobyteasr/studio_project.py`, `twobyteasr/studio_hub.py`, `twobyteasr/studio_project_controller.py`: canonical Library summaries, recovery/migration, richer details, asynchronous cover cache.
- `twobyteasr/ai_providers.py`, `twobyteasr/ui.py`: 8-minute CLI/auth/model cache, cancellable connection test, timing breakdown, compact installed/authenticated Provider UI.
- `twobyteasr/studio_ai.py`: strict professional-design prompt, compact A/B/C decision schema, installed-font normalization, safe ASS/motion compilation and one validation retry.
- `twobyteasr/studio_highlight_ui.py`: candidate remove, clear and reorder controls with button affordance.
- `tests/test_p65_runtime_repair.py`, `tests/test_p62_media_ingest.py`: P6.5 contracts and explicit fake-runner compatibility.
- `scripts/repair_p65_project_library.py`, `scripts/accept_p65_real_ai.py`, `scripts/monitor_p65_process_tree.py`: one-shot real-project migration, real-provider acceptance, external descendant monitor.

No reset, checkout, clean, stash, deletion of dirty Studio Runtime, batch formatting, commit, or Export redesign was performed.

## 2. CMD / FFmpeg flash root cause

The real architectural trigger was not simply one missing `CREATE_NO_WINDOW` flag. `StudioCueController.changed()` and selection/model-change paths unconditionally requested `refresh_advanced=True`. Razor, T/split, delete, merge, lock, candidate changes and related sequence edits therefore invalidated the advanced cue preview even though they changed only the EditSequence/model. On advanced recipes this scheduled Remotion/Node/FFmpeg still work. A single UI action could fan out through debounce/selection/model notifications into multiple render helpers.

A second risk was Windows batch execution. `remotion.cmd`/other `.cmd` launchers cannot be executed directly by `CreateProcess`; implicit shell handling allowed a descendant `cmd.exe`/`conhost.exe` to escape the intended console policy. Scattered callers also risked inheriting standard handles from a GUI process.

The repair has two layers:

1. Structural edits now commit model/undo state and pure ASS state only. They call `changed(refresh_advanced=False)` / `select_cue(..., refresh_advanced=False)`. MPV refresh uses the existing IPC session. Razor, T, trim, delete, lock, undo/redo and candidate bookkeeping do not create media files, reprobe media, regenerate waveform/thumbnail, or render advanced stills.
2. All console work uses `twobyteasr.processes`. On Windows `.cmd/.bat` becomes `COMSPEC /d /s /c ...`; the shell and descendants inherit `CREATE_NO_WINDOW`, `STARTF_USESHOWWINDOW`, `SW_HIDE`, and non-inherited pipe/DEVNULL standard handles. Each direct child records start/exit, parent PID, child PID, normalized/original commands, purpose, flags, window snapshot, duration and return code.

## 3. Why the P6.4 monitor did not settle the user report

The P6.4 result was a run-specific false negative and is not reused as proof that the user's report was wrong. The environment-gated P6.4 driver exercised programmatic Runtime operations after its fixture/cache setup, rather than reproducing the user's exact visible click path and dirty project state. It also treated “hidden child” as the main acceptance boundary while the model-change path itself was still incorrectly launching an advanced render cascade.

P6.5 therefore accepts the conflict explicitly: the source graph showed an unconditional render trigger even though the previous sampled run happened to record no visible console HWND. Fixing only monitoring or only flags would have left unnecessary FFmpeg/Remotion work in ordinary edits.

The first P6.5 external monitor also admitted unrelated Python processes because hidden IME HWNDs were treated as relevant windows. That diagnostic output is invalid. `scripts/monitor_p65_process_tree.py` now follows only the exact `quick_start.py` descendant tree; `formal-r2/process-tree.json` records only the two Python launcher/runtime processes and zero visible console/render windows. Direct application-side child records are retained separately so short-lived children cannot be missed.

## 4. Razor / T / Delete process counts

| Operation | Before P6.5 | Current implementation contract | Real post-fix 20-click acceptance |
| --- | --- | ---: | --- |
| Razor | unconditional advanced-preview invalidation; user observed a many-window burst | 0 FFmpeg/FFprobe/Remotion launches | **not completed** |
| T / split | unconditional advanced-preview invalidation; user observed a many-window burst | 0 | **not completed** |
| Delete / undo | unconditional advanced-preview invalidation; user observed a many-window burst | 0 | **not completed** |
| Lock toggle | model-change render invalidation possible | 0 | **not completed** |
| Candidate add/remove/reorder | model-change render invalidation possible | 0 | **not completed** |

No honest pre-fix numeric count can be reconstructed from the already-modified dirty Runtime, and the P6.4 count is specifically disallowed as contradictory evidence. The “0” current counts are enforced by source routing and focused tests, not presented as the missing real-click result.

Three clean real starts did record only asynchronous Library metadata/cover work: one FFprobe + one FFmpeg cover pair in `formal-r1`, and two FFmpeg cover pairs in each later Library start. Every canonical record has `hidden=true`, `creationflags=134217728` (`CREATE_NO_WINDOW`) and an empty immediate HWND snapshot. These are explicit cache-generation tasks, not structural timeline actions.

## 5. Project Library metadata root cause and repair

The Library trusted the shallow official `.2byteproj`/recent-project summary. Legacy Studio state could instead contain the real source in EditSequence, an autosave could contain richer cues, and the project preview ASS could remain after the official cue array became empty. The result was a playable Studio project displayed as `0 / 00:00 / 无源媒体 / CC`.

`library_project_snapshot()` now merges, in priority-aware fashion:

- official `.2byteproj`;
- normal autosave snapshots;
- EditSequence and Studio media candidates;
- recent-project metadata;
- preview ASS cues only as a last-resort recovery source.

It validates that media paths actually exist, accepts FLV, chooses the richest valid cue set, reads cached duration/resolution first, and runs FFprobe only when metadata is missing. A repair is written using the ordinary project save path, which creates a `.previous.2byteproj` backup before replacement.

Real migration result (`tmp/p65-real-runtime/library-migration.json`):

| Project | Media | Duration | Resolution | Cues | Cover |
| --- | --- | ---: | ---: | ---: | --- |
| 未命名工程 | no recoverable source | 0 | 0 × 0 | 0 | none |
| 未命名工程 2 | real `.flv` | 3,601,267 ms | 2560 × 1440 | 0 | generated |
| 未命名工程 3 | no recoverable source | 0 | 0 × 0 | 0 | none |
| 未命名工程 4 | real `.flv` | 7,298,261 ms | 2560 × 1440 | 4 recovered preview cues | generated |

Normal backups exist at:

- `C:\Users\12\AppData\Local\2ByteASR\Projects\未命名工程 2\backup\未命名工程 2.previous.2byteproj`
- `C:\Users\12\AppData\Local\2ByteASR\Projects\未命名工程 4\backup\未命名工程 4.previous.2byteproj`

未命名工程 and 未命名工程 3 genuinely contain no media, useful autosave, preview cues, or recent-media reference, so their `0 / 00:00 / 无源媒体` state is not fabricated into something else.

## 6. Thumbnail strategy and Library affordance

For a project with media and no cached cover, the Library queues one background job after the card is available. It seeks near `max(1 second, duration × 1%)`, capped at 90 seconds, before input for fast FLV seeking; it saves `preview/project-cover.jpg`. Future summaries discover that cache and do not block Library startup with extraction.

The misleading bottom-right circular Play icon was removed. Cards expose `继续编辑`; details live under `⋯ → 工程详情`. The details surface includes media name, resolution, video duration, cue count, last edit time and project path, with open-folder/rename/delete actions.

## 7. Provider Settings and Test Connection

The Antigravity settings area is compacted into a bounded status/configuration card. CLI and account state stay near the model and actions. Once installed, the installation guide is hidden from the primary action row; the login action is labeled `管理 Google 登录`. Existing OAuth state is never read or stored by 2ByteASR.

CLI detection, auth and model discovery use an 8-minute cache keyed by provider and executable. `重新检测` explicitly bypasses it. Test Connection runs in a worker thread, changes immediately to a cancellable state, shows `模型响应较慢，仍在等待…可取消` after five seconds, and checks cancellation while the CLI is running.

Final real Antigravity run, model `gemini-3.7-flash-high`:

| Stage | Time |
| --- | ---: |
| CLI startup | 0.125 s |
| auth + model discovery | 4.641 s |
| complete validation | 4.763 s |
| cached validation | 0.000 s |
| minimal model request | 12.136 s |
| uncached end-to-end | 16.899 s |
| cached end-to-end | 12.136 s |

The exact response was `2ByteASR_OK`; authentication remained valid.

## 8. Real AI prompt / parser architecture

The system prompt now identifies the model as a professional kinetic-subtitle designer and requires exactly three visibly different designs. Unless minimalism is explicitly requested, default white fill + one black stroke + soft fade is invalid. Each variant must change at least three visual dimensions and animated directions must contain non-empty motion or safe ASS.

The model receives an installed-font shortlist grouped as Chinese display/sans, serif, handwriting, pixel/game and cartoon. Returned fonts are normalized against that exact shortlist; the final real acceptance exits non-zero if any parsed variant uses a font outside it.

The decision schema is deliberately compact: font/fill/strokes/glow/background/position, motion enum choices, and safe ASS primitive names. Antigravity's native deeply nested constrained decoder repeatedly timed out at 120–210 seconds during diagnosis, while a plain compact JSON response returned in roughly 10–30 seconds. Therefore the CLI is asked for plain JSON and 2ByteASR performs strict local extraction, schema/range validation, font normalization, safe-primitives compilation, A/B/C signature comparison and one corrective retry. Raw code, raw ASS, renderer source and unknown fields remain rejected.

The ordinary user UI does not show raw model JSON. `查看 AI 原始 JSON` exists only when `TWOBYTEASR_DEBUG_AI=1`.

## 9. Real Antigravity A/B/C acceptance

Evidence: `tmp/p65-real-runtime/formal-r1/real-ai-acceptance-final-r2.json`.

Only the three requested prompts plus a neutral local cue text `示例字幕` were transmitted; no user project cue or media data was sent.

| Prompt | Time | A/B/C signatures | Installed fonts | ASS |
| --- | ---: | ---: | --- | --- |
| 黑白复古动画风格 | 28.820 s | 3 | yes | 3/3 enabled |
| 赛博朋克故障字幕，青色和洋红双层描边，出现时数字故障抖动 | 19.183 s | 3 | yes | 3/3 enabled |
| 手写便签纸，字像纸条展开，暖黄色底，深棕色描边 | 24.608 s | 3 | yes | 3/3 enabled |

Examples of the returned/parsed directions:

- Retro: `默片胶片字幕卡`, `橡胶管卡通律动`, `定格手撕纸条`; solid/gradient fills; `rotate_in + retro_jitter`, `elastic_pop + wiggle`, and `slide_up + micro_jitter`.
- Cyber: neon glitch, terminal matrix and overdrive tear; cyan/magenta-capable gradient/stroke decisions; `glitch_reveal`, `glitch_micro`, typewriter/micro-jitter and safe ASS.
- Paper: three warm paper directions using handwriting/cartoon shortlist fonts; `slide_right`, `elastic_pop` and `rotate_in` entrances plus float/wiggle/jitter holds.

Compact raw-response example (the full unmodified response is in the evidence JSON):

```json
{
  "name": "默片胶片字幕卡 (1920s Silent Card)",
  "fontFamily": "FangSong",
  "fill": {"type": "solid", "colors": ["#F4F1EA"]},
  "strokes": [{"color": "#111111", "width": 4}],
  "background": {"enabled": true, "color": "#1A1A1A", "style": "title_card"},
  "motion": {"entrance": "rotate_in", "hold": "retro_jitter", "exit": "wipe_out", "duration_ms": 320},
  "ass_primitives": ["t", "frz", "bord", "shad", "fade"]
}
```

Parsed primary `StyleRecipe`:

```json
{
  "engine": "remotion",
  "typography": {"fontFamily": "FangSong", "fontSize": 52, "bold": true},
  "layout": {"alignment": 5, "marginV": 120, "rotation": -2, "scale": 105},
  "colors": {"fill": "#F4F1EA", "outline": "#111111", "background": "#1A1A1A"},
  "motion": {
    "entrance": {"type": "rotate_in", "duration_ms": 320},
    "hold": {"type": "retro_jitter"},
    "exit": {"type": "wipe_out", "duration_ms": 320}
  },
  "ass": {"enabled": true, "tags": ["t", "frz", "bord", "shad", "fade"]}
}
```

The ASS names above are compiled by 2ByteASR into bounded structured tag objects; the AI cannot provide executable/raw override text.

## 10. Candidate delete / reorder

Each accepted candidate card now has explicit bordered `↑`, `↓`, and `×` buttons. The bin header has `清空候选`. Remove returns the candidate to suggested status, clear returns all accepted candidates, and reorder changes the accepted list while preserving undo semantics. Candidate Preview/Add/Ignore/Details and the new controls are real `QPushButton` surfaces with pointer cursor, border, hover, pressed and focus styling rather than label-like text.

## 11. Style color interaction

Fill/stroke properties use a 36 × 36 square swatch. Solid colors paint the actual color; gradients paint the actual stops/angle. The property row also paints a low-opacity color or gradient tint from left to transparent before child text is drawn, retaining text contrast while making the selected appearance legible without aiming at a tiny strip.

## 12. Real `quick_start.py` and screenshots

The first formal P6.5 process was launched exactly as `.venv-main\Scripts\pythonw.exe quick_start.py`. It produced a real top-level HWND and one screenshot at `tmp/p65-real-runtime/formal-r1/01-library.png`, but that capture is **invalid as P6.5 Library acceptance**: it shows the Home recognition page and desktop contamination rather than the repaired Library.

The safe Computer Use path then failed twice while acquiring the current Windows accessibility state:

`SetIsBorderRequired failed: 不支持此接口 (0x80004002)`

Per the computer-control safety contract, no further input was sent and no direct PowerShell/Python mouse/keyboard automation was substituted. Fresh `quick_start.py` processes continued to run the Qt event loop. Read-only top-level instrumentation recorded a real `MainWindow` Show at geometry `[437, 157, 1320, 880]` with `visible=true` and no Hide/Close event (`formal-r3/top-level-windows.jsonl`), while the current Windows desktop session exposed `MainWindowHandle=0`. This is a desktop/assistive-session boundary, not an application-requested hide.

No QWidget grab, fixture screenshot, or internal P6.4 audit driver is promoted as final evidence. Therefore there are **no accepted new P6.5 post-fix Runtime screenshots**, and Library close/reopen visual persistence, Style-panel apply synchronization, and the 3→2 candidate UI sequence remain unaccepted at the real-click level.

The seven screenshots supplied by the user are retained as the real pre-fix baseline, not mislabeled as post-fix results.

## 13. Tests and evidence

- Final broad relevant regression: **128 passed**, 28 deprecation warnings, 183.04 s, exit code 0. Suites: P6.2 media ingest, P6.3 theme/highlight/providers, P6.4 Runtime/style, P6.5 repair, Studio UI, Studio project, advanced renderer.
- Final P6.5 focused after installed-font assertion: **8 passed**, 1 deprecation warning, exit code 0.
- P6.4 + P6.5 directed checkpoint before the final test-only font assertion: **22 passed**.
- `py_compile` for all modified Runtime/AI/Library/acceptance files: passed.
- Real Library migration: exit code 0; normal backups, two real FLV summaries and two covers created.
- Real Antigravity final acceptance: exit code 0; authenticated, exact `2ByteASR_OK`, 9 provider-backed variants, 9/9 fonts in shortlist, 9/9 ASS enabled.
- Canonical process records: all observed FFmpeg/FFprobe Library cache children hidden and no immediate HWND.

Primary evidence paths:

- `tmp/p65-real-runtime/library-migration.json`
- `tmp/p65-real-runtime/formal-r1/real-ai-acceptance-final-r2.json`
- `tmp/p65-real-runtime/formal-r1/canonical-children.jsonl`
- `tmp/p65-real-runtime/formal-r2/process-tree.json`
- `tmp/p65-real-runtime/formal-r3/top-level-windows.jsonl`

## 14. Remaining issues

1. **Real-click stress acceptance remains blocked.** The required 20 Razor / 20 T / 20 Lock / 20 Delete / 10 Candidate Add sequence, visible-HWND observation during those clicks, and action-by-action FFmpeg count were not completed because the current Windows accessibility/desktop interface could not attach to the real window.
2. **Post-fix screenshots remain blocked** for the same reason. The existing `01-library.png` is diagnostic and invalid, not acceptance evidence.
3. **未命名工程 and 未命名工程 3 are irrecoverably empty from available on-disk evidence.** They should remain honest empty cards unless the user later supplies the missing media/project state.
4. **UI-level AI apply synchronization is code/test accepted, not real-click accepted in P6.5.** The parser and StyleRecipe values are real-provider results, but the final font/fill/stroke/motion panel state could not be photographed in the visible Runtime.
5. Provider model latency remains about 12 seconds for the minimal request. The avoidable repeated validation cost is removed by TTL caching, but network/model inference latency cannot be eliminated locally.
6. The worktree remains intentionally dirty. Exact P6.5-only diff statistics are unavailable without the forbidden reset/stash/cleanup operations.

P6.5 stops here. Export redesign and unrelated feature expansion were not started.
