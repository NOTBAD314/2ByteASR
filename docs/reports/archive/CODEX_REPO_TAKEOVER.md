# 2ByteASR Repository Takeover Audit

审计日期：2026-08-23  
审计模式：只读接管；除本报告外未修改正式代码  
分支：`feature/subtitle-studio`  
HEAD：`a52020134bdbd54a86c00e320137e4f285c98a8a` (`fix: stabilize P22 release candidate workflow`)

## 0. Audit rule and evidence levels

本报告不继承任何旧 Stage Report 的完成状态。判断顺序是：

1. 当前工作树代码和真实调用链；
2. 正式入口 `2ByteASR.bat -> quick_start.py -> run_desktop_app()` 的 Runtime 现象；
3. 能说明局部逻辑的测试；
4. 旧报告、旧截图和旧验收脚本只作为待核声明。

状态定义：

- `IMPLEMENTED`：当前 Runtime 有完整调用链，主要合同已由代码和相称证据支持。
- `PARTIAL`：存在真实实现和 Runtime 接线，但关键行为、产品体验或验收不完整。
- `NOT IMPLEMENTED`：没有对应产品能力或 Runtime 调用链。
- `BROKEN`：代码存在，但当前已知行为违反目标或有直接失败证据。
- `UNKNOWN`：本轮无法从代码或可完成的 Runtime 检查中确定。

## 1. Current repository truth

### 1.1 Git state

- `git status --short`：233 个状态项，其中 47 个 tracked 修改、186 个 untracked 项。
- `git diff --stat`：47 个 tracked 文件，`11651 insertions / 7339 deletions`。该统计不包含 untracked 模块。
- 当前有 24 个 untracked `twobyteasr/studio*.py` 模块。
- `git diff --check`：没有 whitespace error；只有 `runtime.py`、`service.py`、`settings.py`、`studio_ui.py` 的 CRLF/LF 警告。
- 本轮没有执行 `reset`、`checkout`、`clean`、stash、commit 或批量格式化。

这不是一个可用普通 diff 概括的“小改动分支”。Studio 当前 Runtime 同时依赖 tracked 大改文件和 untracked Python 模块；丢失 untracked 文件会直接破坏导入或产品能力。

### 1.2 Untracked Studio modules

当前 untracked Studio 模块共 24 个：

```text
studio_cue_controller.py       studio_danmaku.py
studio_debug_probe.py          studio_edit_commands.py
studio_edit_sequence.py        studio_export_ui.py
studio_find_replace.py         studio_geometry.py
studio_helpers.py              studio_highlight_analyzer.py
studio_highlight_ui.py         studio_hub.py
studio_project_controller.py   studio_qc.py
studio_review_ui.py            studio_sequence_mapper.py
studio_session.py              studio_shortcuts.py
studio_style_controller.py     studio_text_tools.py
studio_timing.py               studio_video_track.py
studio_widgets.py              studio_workspace.py
```

这些文件不是孤立草稿。多数已经被 tracked 的 `studio_ui.py` 或其他 Runtime 模块导入。

### 1.3 Requested module inventory

| Module | Exists | Tracked state | Runtime use | Actual role |
|---|---|---|---|---|
| `studio_workspace.py` | Yes | untracked | Yes | `SubtitleStudioPage.__init__` 动态导入并执行 `StudioWorkspaceBuilder.build()`；创建工程库、Studio 布局、Timeline、工具面板和信号连接。 |
| `studio_ui.py` | Yes | modified | Yes | `ui.py` 导入 `SubtitleStudioPage`；MainWindow 启动时直接实例化。仍是 Studio 页面编排和兼容 facade。 |
| `studio_project.py` | Yes | modified | Yes | `.2byteproj` schema、load/save/autosave/cache 路径；被 UI、controller、export、render 等使用。 |
| `studio_project_controller.py` | Yes | untracked | Yes | `SubtitleStudioPage` 实例化 `StudioProjectController`；工程库、空工程、媒体挂接、打开/保存/恢复。 |
| `studio_edit_sequence.py` | Yes | untracked | Yes | `EditSequence`、segments、lock、candidate、razor/ripple 映射的数据真源；UI、commands、export 使用。 |
| `studio_edit_commands.py` | Yes | untracked | Yes | UI 调用的 `QUndoCommand` 封装，覆盖 Razor、Ripple、lock、candidate/edit generation。 |
| `studio_video_track.py` | Yes | untracked | Yes | `WaveformTimeline.paintEvent` 经 `paint_video_track()` 绘制 V1；`VideoThumbnailCache` 异步抽帧。 |
| `studio_highlight_ui.py` | Yes | untracked | Yes | Workspace 实例化 `HighlightAssistantPanel`；`HighlightAnalyzeWorker` 调用 analyzer。 |
| `studio_highlight_analyzer.py` | Yes | untracked | Yes | 本地候选、XML/字幕摘要和 LLM 排序；并读取外部 Skill 文本。 |
| `studio_text_tools.py` | Yes | untracked | Yes | `studio_find_replace.py` 调用查找、整理、术语和 AI cleanup 逻辑。 |
| `studio_export_ui.py` | Yes | untracked | Yes | `_open_render_dialog()` 创建 `StudioExportWorkspace`，作为 Studio 内嵌导出页面。 |
| `studio_render.py` | Yes | modified | Yes | export UI/render queue 使用；构建 FFmpeg 命令、probe encoder、edit sequence concat 和进度。 |
| `studio_mpv.py` | Yes | modified | Yes | `studio_ui.py` 使用 `MpvController`/backend；负责媒体、字幕和 EDL 播放。 |
| `studio_style_controller.py` | Yes | untracked | Yes | `SubtitleStudioPage` 实例化；Page 上 Style 方法是兼容 wrapper，实际实现位于 controller。 |

结论：用户列出的 14 个模块全部存在且都进入当前 Runtime 图。不能据此推导其功能已经完成。

## 2. Architecture map

### 2.1 Formal entry and main navigation

```text
2ByteASR.bat
  -> .venv-main/Scripts/pythonw.exe quick_start.py
     -> twobyteasr.ui.run_desktop_app()
        -> MainWindow(...)
           -> SubtitleStudioPage(self)                 [studio_ui.py]
              -> StudioSession                         [studio_session.py]
              -> StudioProjectController               [studio_project_controller.py]
              -> StudioCueController                   [studio_cue_controller.py]
              -> StudioStyleController                 [studio_style_controller.py]
              -> StudioWorkspaceBuilder.build()        [studio_workspace.py]
```

`MainWindow.open_studio_project()` / `_open_subtitle_studio()` 切换到 `SubtitleStudioPage`，然后调用 `show_project_hub()` 或 `open_project()`。工程库并不是独立应用层；它是 `SubtitleStudioPage` 内由 `StudioWorkspaceBuilder` 创建的 `studio_empty`/library surface，由 `StudioHubMixin` 和 `StudioProjectController` 操作。

### 2.2 Project Library to Studio Workspace

```text
Main UI
  -> MainWindow.open_studio_project()
     -> SubtitleStudioPage.show_project_hub()
        -> Project Library UI                          [studio_workspace.py]
           -> new project
              -> StudioProjectController.create_blank_project()
              -> save_project(... .2byteproj)
              -> SubtitleStudioPage.open_project()
           -> import/open project
              -> StudioProjectController.open_project()
                 -> load_project / recovery / recent project
                 -> bind CueModel + Timeline
                 -> mpv load
                 -> waveform background scheduling
                 -> Studio Workspace visible
```

### 2.3 Studio subsystems

```text
Studio Workspace
├─ media / mpv
│  ├─ StudioProjectController._attach_media_to_current()
│  ├─ probe_media_identity()                           [studio_helpers.py]
│  ├─ Studio video widget -> MpvController             [studio_mpv.py]
│  └─ _generate_waveform() -> generate_waveform_cache  [waveform_cache.py]
├─ EditSequence / video track
│  ├─ sequence_of()/store_sequence()                   [studio_edit_sequence.py]
│  ├─ EditSequenceCommand + Razor/Ripple/lock          [studio_edit_commands.py]
│  ├─ timeline/source mapping + edl://                 [studio_sequence_mapper.py]
│  └─ paint_video_track + thumbnail cache              [studio_video_track.py]
├─ subtitle cues
│  ├─ StudioCueController                              [studio_cue_controller.py]
│  ├─ QUndo commands                                   [studio_commands.py]
│  └─ project cues/evidence                            [studio_project.py]
├─ Timeline
│  └─ WaveformTimeline                                 [studio_ui.py]
│     ├─ subtitle track paint/hit-test
│     ├─ V1 + candidate lane paint
│     └─ waveform cache paint
├─ Style / Advanced Style
│  ├─ Page compatibility wrappers                      [studio_ui.py]
│  ├─ StudioStyleController                            [studio_style_controller.py]
│  ├─ StyleRecipe routing                              [style_recipe.py]
│  └─ native/advanced preview + renderer
├─ AI Design
│  └─ studio_ai.py -> configured polish endpoint
├─ Review
│  ├─ StudioReviewMixin / UI                           [studio_review_ui.py]
│  └─ QC                                               [studio_qc.py]
├─ Batch Text Tools
│  ├─ FindReplaceDialog                                [studio_find_replace.py]
│  └─ find/tidy/glossary/AI cleanup                    [studio_text_tools.py]
├─ Highlight / Clip Assistant
│  ├─ HighlightAssistantPanel / QThread                [studio_highlight_ui.py]
│  ├─ local candidate + LLM rank                       [studio_highlight_analyzer.py]
│  └─ XML parser/aggregation                           [studio_danmaku.py]
└─ Export
   ├─ StudioExportWorkspace                            [studio_export_ui.py]
   ├─ RenderJob / FFmpeg / concat                      [studio_render.py]
   ├─ render queue                                     [studio_render_queue.py]
   └─ advanced renderer when StyleRecipe requires it
```

### 2.4 Critical Razor-to-FFmpeg path

```text
WaveformTimeline.video_razor_requested
  -> SubtitleStudioPage._razor_video_at(ms)
     -> razor_video_command(project, ms, _changed)
        -> EditSequenceCommand.redo()
           -> store_sequence() + _changed()
              -> Timeline update/repaint
                 -> paint_video_track(...)
                    -> VideoThumbnailCache.get()
                       -> request()
                          -> background thread _extract()
                             -> subprocess.run(ffmpeg.exe)  # no no-console flags
```

`split_at_playhead()` 本身确实只改 segment boundary，不转码也不复制源媒体；但整个用户操作会因重绘请求新的 segment 中点缩略图而启动 FFmpeg。因此旧报告“Razor 不启动 FFmpeg”的产品级结论为假。

## 3. P6 status matrix

### 3.1 Detailed findings

| # | Item / status | File and class/function | Actual call path | Current behavior | Needs modification |
|---:|---|---|---|---|---|
| 1 | **FFmpeg black console — BROKEN** | `studio_video_track.py: VideoThumbnailCache._extract` | Razor/import/repaint -> `paint_video_track` -> cache `get/request` -> `_extract` -> `subprocess.run(ffmpeg)` | Thumbnail extraction has neither `CREATE_NO_WINDOW` nor `STARTUPINFO`. User screenshot shows the resulting `ffmpeg.exe` console. Other reviewed Studio paths (waveform, probe, cover, render, advanced preview/render, re-ASR, mpv) generally hide child windows. | **Yes, P0.** Centralize/use existing hidden subprocess kwargs and add Runtime instrumentation covering every Studio FFmpeg/ffprobe path. |
| 2 | **Media import speed — BROKEN** | `studio_project_controller.py: _attach_media_to_current`, `_open_or_create_media_project`; `studio_helpers.py: probe_media_identity` | import/drop -> `_open_or_create_media_project` -> synchronous `probe_media_identity(ffprobe)` -> create/store sequence -> `_changed` -> mpv load -> waveform thread | FFprobe runs on the GUI thread before V1/mpv/waveform scheduling. A slow FLV/probe can block visible progress. There is no immediate media row/loading state or shared `MediaProbeResult`; new project creation may probe before saving/opening and then mpv parses again. | **Yes, P0/P1.** Move probe off GUI thread, show immediate pending media state, share/cache metadata. |
| 3 | **Waveform background generation — PARTIAL** | `studio_ui.py: _generate_waveform`; `waveform_cache.py: generate_waveform_cache`, `_decode_level0` | media load -> `_generate_waveform` -> daemon thread -> disk cache -> signal -> `timeline.set_cache` | Generation is genuinely threaded, cache key includes resolved path + size + mtime, and FFmpeg is hidden. It starts only after synchronous probe/mpv work and the empty track has no “正在分析音频” state/progress. | **Yes.** Retain cache/threading, but integrate with async ingest state, cancellation and visible loading/failure state. |
| 4 | **Video lock — PARTIAL** | `studio_edit_sequence.py: EditSequence.video_track_locked`; `studio_edit_commands.py: set_video_lock_command`; `studio_ui.py: _toggle_video_lock`; `studio_video_track.py: paint_video_track` | timeline lock hit -> `video_lock_toggled` -> `_toggle_video_lock` -> Undo command -> repaint | Lock is real, persisted in edit sequence, defaults true and gates Razor/video Q/W routing. Visual affordance is a painted `V1 视频 🔒` plus a small hit rect/background, not a clear stateful control; supplied screenshot shows weak discoverability. | **Yes, UX.** Make state and click target unambiguous without changing lock/Undo semantics. |
| 5 | **Same-name XML auto-import — NOT IMPLEMENTED** | `studio_highlight_ui.py: _pick_xml`; `studio_ui.py: _import_danmaku_xml` | user presses “导入弹幕 XML” -> file dialog -> `xml_selected` -> store `sequence.danmaku_path` | Only manual XML selection exists. Media attach/open contains no sibling stem scan, candidate confirmation or auto-pair call. | **Yes.** Add bounded sibling matching after async media identity; avoid silently binding ambiguous XML. |
| 6 | **Highlight Analyzer — PARTIAL** | `studio_highlight_ui.py: HighlightAnalyzeWorker.run`; `studio_highlight_analyzer.py: analyze_highlights`, `discover_local_candidates`, `rank_candidates_with_llm` | panel Analyze -> `_analyze_highlights` -> QThread -> `analyze_highlights` -> XML parse/local candidates -> LLM -> Undo replace candidates -> UI | It is a real Runtime worker with XML/subtitle local pass and LLM rank. Defects: reaction counters are passed to LLM but do not affect local score; subtitle density uses a global median; overlapping LLM/local candidates are not merged; UI omits reason/quotes/category and rounds `score*100`, producing many indistinguishable `100` rows as in screenshot. | **Yes.** Repair scoring/baseline/merge and candidate presentation; add long-recording and overlap evidence. |
| 7 | **`livestream-clip-finder` actual logic — PARTIAL** | `studio_highlight_analyzer.py: HighlightSkillAdapter.discover`, `rank_candidates_with_llm` | analyzer -> discover/read `SKILL.md` -> append first 6000 chars to LLM system prompt | The Skill is discovered and its text influences the prompt. Its required `scripts/analyze_danmaku.py` workflow is never executed/imported. Runtime uses its own 5/10-second analyzer, whose scoring differs from the Skill script (notably nearby-window baseline and funny/chaos weights). “Skill 已接入” therefore overstates the integration. | **Yes.** Either execute/adapt the Skill algorithm as a structured component or relabel honestly as “rules loaded”; do not claim actual Skill workflow until verified. |
| 8 | **Studio subtitle recognition — NOT IMPLEMENTED** | `studio_ui.py: _reasr_current`; `studio_reasr.py: run_local_reasr` | selected existing cue -> local audio extraction thread -> configured review backend -> suggestion preview | Only current-cue re-ASR exists. It requires `project` plus `selected_cue_id`, extracts a short WAV and proposes replacement text. An empty/media-only Studio has no full-media recognition path that creates initial cues. | **Yes.** Add an explicit full Studio recognition workflow or route to the existing Recognition pipeline with progress, cancellation and project evidence preservation. |
| 9 | **Style Panel clipping — BROKEN** | `studio_workspace.py: _scroll_context_panel`; `studio_style_controller.py: _style_panel_p213` | workspace -> context drawer Style tab -> horizontal-scroll wrapper -> fixed horizontal galleries/action rows | The wrapper permits horizontal scrolling, but the content uses several non-wrapping `QHBoxLayout`s and English/internal labels. This hides rather than solves overflow. Supplied screenshot visibly clips preview text, gallery names and internal preset-like labels. P6.1 “right panel clipping COMPLETED” is false for the supplied Runtime state. | **Yes, P0 UX.** Reflow compact rows, elide/translate product-facing labels, and validate at supported widths/DPI in real headed Qt. |
| 10 | **Export path persistence — IMPLEMENTED** | `studio_export_ui.py: StudioExportWorkspace._file_settings`, `_choose_directory`, `_render_finished` | `_open_render_dialog` -> construct export workspace -> `QSettings("2ByteASR", "2ByteASR")` -> load/save `render/last_export_directory` | Last valid directory is restored; chooser, queue action and successful render persist it. Invalid saved directories fall back to project `exports`. | **No P6 fix required.** Add a focused reopen test if absent; preserve fallback behavior. |
| 11 | **Empty-project Studio — IMPLEMENTED (code), Runtime interaction not completed** | `studio_project_controller.py: create_blank_project`; `studio_workspace.py` new-project connections | Hub New Project -> create directories -> `SubtitleProject(StudioMedia(path=""))` -> save `.2byteproj` -> `open_project` -> empty-media Studio | Code path is real and connected; it creates a persisted blank project and skips mpv/waveform until media is attached. Focused tests cover it, but this audit could not click through the real frameless app, so no new formal-entry interactive acceptance is claimed. | **No core implementation needed.** Complete attended formal-entry acceptance before release. |
| 12 | **Razor / Ripple video editing — PARTIAL** | `studio_edit_sequence.py: split_at_playhead`, `delete_timeline_range`, `ripple_cues`; `studio_edit_commands.py`; `studio_ui.py: _razor_video_at`, `_trim_to_playhead`, `_reload_edit_playback`; `studio_render.py` | Timeline C/Q/W -> atomic Undo command -> EditSequence/cues -> mpv source/EDL reload -> export concat | Core segment model, cue ripple, atomic Undo, EDL/mapped playback and edited export plumbing exist. Razor boundary math itself avoids transcoding, but repaint can spawn thumbnail FFmpeg/black console. Real headed C/Q/W playback and formal-entry export were not redone in this audit. | **Yes.** First remove repaint side effect; then headed playback/Undo/save-reopen/export acceptance with real media. |
| 13 | **Batch Replace — IMPLEMENTED (code), Runtime interaction not completed** | `studio_workspace.py` button/Ctrl+H; `studio_ui.py: _open_find_replace`; `studio_find_replace.py: FindReplaceDialog`, `apply_occurrences`; `studio_text_tools.py` | button/Ctrl+H -> dialog -> 180 ms live search -> scoped preview/checks -> `BatchReplaceTextCommand` -> one Undo step | Live search, preview, multiple scopes/options, selective apply and atomic Undo are genuine. Focused tests exercise these paths. This audit did not complete a real formal-entry click-through. | **No core P6 fix required.** Perform headed acceptance; retain one-step Undo and locked-cue behavior. |
| 14 | **AI Cleanup — PARTIAL** | `studio_find_replace.py: _do_ai_preview`; `studio_text_tools.py: request_text_cleanup` | AI tab -> `_do_ai_preview` -> direct network `post_chat_completion` -> preview -> selective apply via Batch command | Endpoint call, JSON parsing, preview/accept/reject and atomic application exist. The network request is synchronous inside the dialog’s GUI slot, so up to the 90-second timeout can freeze UI. Scope is silently truncated to `wanted[:80]` with no batching/warning. | **Yes.** Move request to cancellable worker, batch deterministically, show coverage/partial failures and never silently omit cues. |

### 3.2 Summary counts

- `IMPLEMENTED`: 3 (`export path persistence`, empty project code path, Batch Replace code path)
- `PARTIAL`: 6 (waveform, lock, Highlight, Skill integration, Razor/Ripple, AI Cleanup)
- `NOT IMPLEMENTED`: 2 (same-name XML pairing, full Studio ASR)
- `BROKEN`: 3 (FFmpeg black console, media import responsiveness, Style clipping)

The category counts overlap the distinction between code implementation and fresh headed acceptance: empty project and Batch Replace are implemented in code but were not newly accepted through the formal GUI entry in this audit.

## 4. What actually works

The following claims are supported by current code and/or focused tests, without relying on Stage Report prose:

- Formal entry imports current modules and reaches a responsive `MainWindow`.
- MainWindow creates the real `SubtitleStudioPage`; Studio is not a disconnected prototype.
- Project schema/load/save/autosave and blank-project construction are present.
- Timeline has a persisted single-source `EditSequence` and V1 drawing path.
- Razor/Ripple/lock/candidate mutations use `QUndoCommand`; sequence and affected cues are captured atomically.
- Edited playback has source/`edl://`/mapped fallback plumbing, and export consumes edit segments.
- Waveform generation is off the GUI thread and disk-cached by path, size and mtime.
- Manual XML import, Bilibili XML parsing, local highlight candidates and LLM ranking are connected.
- Batch Find/Replace has live search, preview, scope and a single Undo step.
- AI Cleanup returns preview occurrences before mutation.
- Style Controller, Review, AI Design and Export workspace are Runtime-connected, not empty modules.
- Export directory persistence is implemented with `QSettings`.

## 5. Fake, stale, or overstated report information

### 5.1 `GROK46_P6_STAGE_REPORT.md`

The report contains useful architecture descriptions, and much of the named code now exists. Its end-to-end completion claims are not reliable:

- “Razor only creates edit points / does not launch FFmpeg” is false at the user-operation level because repaint requests thumbnail FFmpeg.
- “P7 接入 livestream-clip-finder” means only reading Skill text into an LLM prompt; the Skill’s required script/algorithm is not run.
- “AI Highlight COMPLETED” omits scoring, overlap and UI defects visible in current code/screenshot.
- “P8 workflow acceptance COMPLETED” is not backed by a formal-entry headed workflow. The report itself admits headed mpv HWND playback was not captured.

### 5.2 `GROK46_P6_1_STAGE_REPORT.md`

Several code changes described by this report are real: V1 placement, blank project construction, live search and smaller minimum geometry. However:

- “P4-B 右侧面板裁切 COMPLETED” is contradicted by the supplied real screenshot and fixed horizontal Style layouts.
- The claimed screenshot driver directly constructs `MainWindow`/`SubtitleStudioPage`, replaces `video.load` and `_generate_waveform` with no-ops, and therefore cannot prove formal entry, mpv, media loading, waveform, or black-console behavior.
- Its blank-project tests prove method behavior under monkeypatching, not the full real click path.

### 5.3 `GROK46_P5_3_STAGE_REPORT.md`

- This report correctly says video track/Razor/Ripple/highlight were not done at P5.3; later P6 code added them.
- Its verification script simulates export progress and writes a fake 1 KB result before displaying success. Such a screenshot cannot prove a render succeeded.
- “AI Cleanup COMPLETED” may reflect a real API response, but does not cover current GUI-thread blocking or the silent 80-cue limit.

### 5.4 `GROK_VERIFICATION.md`

- This is an older 2026-08-13 independent audit of installer/runtime/Recognition and UX issues against a different tree state (66 tracked modifications at that time).
- It does not verify P6 Studio features and must not be used as proof of their current status.
- Its evidence discipline remains useful: it explicitly separates static chain proof from Runtime proof and calls out missing clean-VM validation.

### 5.5 Verification scripts and screenshots

- `scripts/verify_p6_stage.py`: constructs `SubtitleStudioPage` directly and replaces video/waveform work with no-ops.
- `scripts/verify_p61_stage.py`: constructs `MainWindow` directly, bypasses `quick_start.py`, and monkeypatches video/waveform.
- `scripts/verify_p53_stage.py`: simulates progress and creates a fake output file before success UI.
- These artifacts can show layout or deterministic model logic. They do **not** establish formal-entry workflows, actual clicks, mpv behavior, FFmpeg window behavior, import latency or real output creation.

## 6. Current bugs and risks

### P0 product bugs

1. `VideoThumbnailCache._extract()` spawns visible FFmpeg console windows on Windows.
2. Media attach/probe blocks the GUI thread before the workspace reaches an immediately useful state.
3. Style Panel content is genuinely clipped/overflowed at the supplied viewport.
4. AI Cleanup performs a potentially 90-second network call on the GUI thread.

### P1 correctness/usability gaps

5. No same-name XML discovery/pairing.
6. No full-media ASR inside Studio; only current-cue re-ASR.
7. Highlight local score ignores reaction counts; subtitle baseline is global rather than nearby; overlaps remain.
8. Highlight list hides evidence fields and rounds many values to `100`, making candidates hard to compare.
9. “Skill 已接入” is misleading because only prompt text is loaded.
10. Video lock is functional but visually weak.
11. Waveform has no pending/progress feedback and is sequenced after synchronous ingest work.
12. Many core Studio files are untracked; a careless cleanup or partial handoff can delete the active implementation.

### Residual validation risks

13. Real headed C/Q/W playback, save/reopen and edited export were not completed in this audit.
14. Empty-project creation, media import and Batch Replace were not clicked through in the formal-entry process this audit.
15. Existing focused tests do not cover Windows console visibility, actual GUI responsiveness, supported DPI Style layout, or whole-workflow media ingest.

## 7. Real Runtime verification

### 7.1 Completed

- Launched the formal entry with `.venv-main\Scripts\pythonw.exe quick_start.py`.
- `2byteasr-startup.log` records PID `13072`, `imports ok; calling run_desktop_app (real cold-start path)` and no subsequent startup crash/return during inspection.
- Process remained `Responding=True`.
- Accessibility inspection confirmed the actual homepage and controls were present.
- No startup exception or anonymous 2ByteASR top-level window was observed.

### 7.2 Not completed, and why

The in-app coordinate/screenshot automation could not interact with the frameless Qt window; it failed with `SetIsBorderRequired ... 0x80004002`. Therefore this audit did **not** complete these requested interactions:

- open Project Library;
- create a blank project;
- import a media file;
- open Studio through that new project.

This is a verification-tool limitation, not proof that the interactions fail or pass. They remain unaccepted in this takeover audit.

### 7.3 Supplied screenshot evidence

The supplied screenshots are consistent with the static call-path findings and count as user-observed Runtime evidence for:

- visible `tools\ffmpeg\bin\ffmpeg.exe` black console over Studio;
- Style panel horizontal clipping/overflow;
- weak V1 lock affordance;
- Highlight list containing many overlapping/indistinguishable `100` candidates.

No attempt was made to “repair and reshoot” these defects.

## 8. Tests executed

Command:

```powershell
pytest -q tests/test_p6_stage.py tests/test_p61_stage.py tests/test_p53_stage.py tests/test_studio_export.py tests/test_studio_project_controller.py
```

Result: `41 passed, 1 warning`.

What this establishes: selected sequence, project controller, export target, P6/P6.1 widget/model behavior remains executable in the current tree.

What it does not establish: no-console FFmpeg, import latency/responsiveness, auto XML pairing, full Studio ASR, real Style layout, real mpv/waveform, or formal-entry end-to-end operation. Multiple tests explicitly monkeypatch `video.load` and `_generate_waveform`.

## 9. P6 remaining work

Work still required before P6 can honestly be called complete:

1. Eliminate visible child-process windows, beginning with thumbnail extraction; instrument all FFmpeg/ffprobe launches.
2. Build an asynchronous media-ingest state machine with immediate UI, shared probe result, cancellation and failure recovery.
3. Integrate waveform and thumbnail scheduling into ingest; display pending/progress states and reuse caches.
4. Add deterministic same-stem XML discovery with ambiguity handling and visible binding state.
5. Decide and implement the honest `livestream-clip-finder` contract: structured algorithm integration or “prompt rules loaded” wording.
6. Repair Highlight scoring, local baseline, overlap merge and evidence-rich candidate UI.
7. Add full Studio recognition for media-only projects while preserving original ASR evidence and Undo/project boundaries.
8. Reflow Style/Advanced Style for supported widths/DPI; remove internal-looking labels from product UI.
9. Move AI Cleanup to a cancellable worker and handle scopes over 80 cues without silent omission.
10. Perform attended, formal-entry headed acceptance for blank project -> media -> Studio -> XML/ASR -> Razor/Ripple -> save/reopen -> export.

## 10. Recommended implementation order

1. **Freeze and inventory the dirty baseline.** Do not begin until the 24 untracked Studio modules are deliberately preserved and the expected baseline failures are recorded.
2. **P0 child-process audit.** Fix thumbnail FFmpeg visibility first and add instrumentation tests that fail on any unhidden Studio FFmpeg/ffprobe launch.
3. **Async ingest foundation.** Introduce one media-ingest result/state path; keep project schema and existing caches stable.
4. **Waveform/thumbnail/XML consumers.** Make them consume ingest output and publish visible progress/failure states.
5. **Timeline regression acceptance.** Revalidate Razor/Ripple/lock/Undo/save-reopen/playback after ingest/process changes.
6. **Highlight correctness.** Implement the actual Skill contract, nearby baseline, reaction scoring, overlap merge and evidence UI.
7. **Full Studio ASR.** Reuse the established Recognition/runtime capabilities rather than creating an unrelated inference stack.
8. **AI Cleanup threading and batching.** Preserve preview and atomic Undo.
9. **Style responsive layout.** Validate real Windows Qt at minimum/default/large widths and multiple DPI settings.
10. **Formal-entry end-to-end acceptance.** Use real media and XML; capture process instrumentation, responsive UI, mpv/waveform, save/reopen and a probed output file.

## 11. Files that must not be touched casually

### Runtime ownership and native-window boundaries

- `twobyteasr/ui.py`, `twobyteasr/studio_ui.py`, `twobyteasr/studio_workspace.py`
- `twobyteasr/studio_mpv.py`, `twobyteasr/advanced_preview.py`, `twobyteasr/advanced_renderer.py`

These own MainWindow/Page lifecycle, Qt objects, native mpv HWND, overlays and high-fan-out compatibility imports. A mechanical cleanup can change object lifetime or create anonymous/top-level windows.

### Project and editing truth

- `twobyteasr/studio_project.py`, `twobyteasr/studio_session.py`, `twobyteasr/studio_project_controller.py`
- `twobyteasr/studio_edit_sequence.py`, `twobyteasr/studio_edit_commands.py`, `twobyteasr/studio_sequence_mapper.py`
- `twobyteasr/studio_commands.py`, `twobyteasr/studio_cue_controller.py`

These jointly own `.2byteproj`, autosave/recovery, Undo, segment/cue time mapping and migration. Do not change schema, direct `studio_state` mutation or command boundaries incidentally.

### Preview/export parity

- `twobyteasr/ass_compiler.py`, `twobyteasr/style_recipe.py`, `twobyteasr/visual_snapshot.py`
- `twobyteasr/studio_render.py`, `twobyteasr/studio_export_ui.py`, `twobyteasr/studio_render_queue.py`
- `twobyteasr/studio_style_controller.py`, `twobyteasr/studio_geometry.py`

These connect Project Cue/Style data to Studio preview and final output. A UI fix must not silently fork preview from export or drop advanced subtitles.

### Current untracked implementation

All 24 untracked `studio*.py` files listed in section 1.2 must be treated as live source. In particular, never run cleanup commands or prepare a patch/commit that assumes untracked means disposable.

## 12. Takeover conclusion

P6 is not wholly fake: its sequence model, video track, Undo commands, Highlight worker, text tools and export plumbing are substantial and Runtime-connected. The failure is the completion claim. The current product still has a proven FFmpeg black-window path, synchronous ingest, no XML auto-pairing, no full Studio ASR, broken Style responsiveness, incomplete Skill integration and unaccepted real GUI workflows.

The correct takeover state is therefore: **preserve the dirty tree, stop treating P6/P6.1 reports as acceptance, repair P0 process/ingest defects first, then revalidate the actual formal-entry workflow.**
