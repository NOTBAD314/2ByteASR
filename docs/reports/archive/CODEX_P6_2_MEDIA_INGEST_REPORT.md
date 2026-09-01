# 2ByteASR P6.2 Media Ingest Foundation Report

Date: 2026-08-23  
Repository: `C:\Users\12\Desktop\2ByteASR`  
Overall acceptance: **PARTIAL / FORMAL GUI WORKFLOW NOT ACCEPTED**

This report uses the current source, focused tests, process instrumentation, and a headed real-dependency harness as evidence. The repository was already heavily dirty and 24 `twobyteasr/studio*.py` modules remain untracked Runtime source. No reset, checkout, clean, stash, deletion, batch formatting, or commit was performed.

## 1. Root causes

1. Studio child-process launch logic was scattered. In particular, `VideoThumbnailCache._extract()` launched `ffmpeg.exe` directly without Windows hidden-process flags, so Timeline repaint/Razor activity could create visible console windows.
2. `_attach_media_to_current()` / `_open_or_create_media_project()` reached synchronous media probing on the Qt GUI thread. The UI could not paint a loading state until FFprobe returned.
3. Media attach had no explicit `EMPTY / LOADING / READY / ERROR` lifecycle and no generation/project/source guard, so delayed work had no reliable stale-result boundary.
4. Waveform generation was already threaded, but it was not sequenced behind a single ingest result and had no visible Timeline lifecycle.
5. Thumbnail keys used exact timestamps; repeated repaint around nearby segment midpoints could generate avoidable work.
6. Adjacent same-name danmaku XML was manual-only.
7. `video_track_locked` already existed, but its Timeline control was small and visually ambiguous.

## 2. Actual modified files

P6.2 implementation and direct routing files:

- `twobyteasr/processes.py`: canonical hidden `run`/`Popen` helpers and opt-in JSONL instrumentation.
- `twobyteasr/media_ingest.py`: `MediaIngestResult`, bounded XML discovery, probe assembly, request matching.
- `twobyteasr/studio_helpers.py`: FFprobe ingest routed through the canonical helper.
- `twobyteasr/studio_ui.py`: Page-owned async ingest, state UI, stale guards, waveform state, Timeline lock/A1 integration.
- `twobyteasr/studio_project_controller.py`: async media attach/create entry and hidden project-cover extraction; `.flv` is present in both media pickers.
- `twobyteasr/studio_video_track.py`: hidden thumbnail extraction, normalized/250 ms cache keys, pending de-duplication, larger lock control.
- `twobyteasr/studio_highlight_ui.py`: automatic/ambiguous XML status plus change/unbind controls.
- `twobyteasr/waveform_cache.py`: waveform FFmpeg routed through the canonical hidden `Popen` helper.
- `twobyteasr/studio_mpv.py`: mpv routed through the same hidden `Popen` contract.
- `twobyteasr/studio_render.py`: capability/encoder probes and render process routed through the canonical helpers.
- `twobyteasr/studio_reasr.py`: extraction FFmpeg routed through the canonical helper.
- `twobyteasr/advanced_preview.py`, `twobyteasr/advanced_renderer.py`: Python-launched preview/render children routed through canonical helpers.
- `tests/test_p62_media_ingest.py`: P6.2 contract tests.
- `scripts/verify_p62_runtime.py`: headed real-dependency exercise and visible-window monitor.

The dirty repository has no clean P6.2 checkpoint, and several files above were already modified or untracked before this phase. Therefore an exact phase-only line-count diff cannot be derived honestly from `git diff`. The behavioral inventory above is the auditable P6.2 scope. The 24 untracked `studio*.py` Runtime modules remain present.

## 3. Actual diff summary

- Added one async ingest result instead of repeating metadata probing in mpv, waveform, thumbnail, and controller paths.
- Added one Windows child-process contract: `CREATE_NO_WINDOW` plus `STARTF_USESHOWWINDOW / SW_HIDE`.
- Added opt-in `TWOBYTEASR_CHILD_PROCESS_LOG`; normal user UI does not expose it.
- Added immediate loading/error/retry/reselect states and independent ingest/waveform generations.
- Added bounded same-directory XML matching: one normalized stem match auto-binds; multiple matches never auto-bind.
- Added path normalization and 250 ms bucketing to thumbnail cache keys while retaining pending-key de-duplication.
- Added a 78 x 38 Timeline lock target, distinct locked/editable appearance, hover, pointer cursor, and tooltips.
- Placed `V1 视频` directly beside `A1 音频波形`; subtitle tracks remain above that media pair.
- Added visible `.flv` support to the import and relink file-dialog filters, matching `STUDIO_MEDIA_SUFFIXES`.

`git diff --check` passed. Its only output was pre-existing CRLF-to-LF warnings for several dirty files.

## 4. Runtime call path before / after

Before:

```text
drop/import
  -> _open_or_create_media_project / _attach_media_to_current
  -> probe_media_identity
  -> subprocess.run(ffprobe.exe) on GUI thread
  -> project/media setup
  -> mpv + waveform + Timeline thumbnails

Timeline repaint / Razor
  -> paint_video_track
  -> VideoThumbnailCache.get/request/_extract
  -> subprocess.run(ffmpeg.exe) without hidden flags
```

After:

```text
drop/import
  -> _begin_media_ingest
  -> set LOADING and return to Qt event loop
  -> studio-media-ingest thread
      -> ingest_media
      -> probe_media_identity
      -> run_hidden_subprocess(ffprobe, purpose="ffprobe ingest")
      -> same-directory XML discovery
  -> media_ingest_ready_signal
  -> generation + project_id + resolved source guard
  -> project receives one MediaIngestResult
  -> READY -> mpv load immediately
  -> waveform thread starts independently

Timeline repaint / Razor
  -> normalized path + 250 ms thumbnail key
  -> pending-key de-duplication
  -> run_hidden_subprocess(ffmpeg, purpose="ffmpeg thumbnail")
```

Waveform has its own generation guard. Changing project, closing Studio, or starting another ingest invalidates old ingest and waveform results. A late thumbnail is source-keyed and only triggers a repaint; it does not mutate the active project or sequence.

## 5. Child-process instrumentation result

Evidence: `tmp/p62-runtime/child-processes-harness.jsonl` and `tmp/p62-runtime/runtime-result.json`.

- 15 recorded children: 1 FFprobe ingest, 1 waveform FFmpeg, 11 thumbnail FFmpeg jobs, 1 project-cover FFmpeg, 1 mpv.
- All 15 records report `hidden=true`.
- The 10 ms Windows monitor observed 14 FFmpeg/FFprobe PIDs and found `0` visible top-level windows.
- Recorded purposes include `ffprobe ingest`, `ffmpeg waveform`, `ffmpeg thumbnail`, `ffmpeg project cover`, and `mpv studio preview`.
- Static AST coverage found no direct `subprocess.run` or `subprocess.Popen` calls in the audited Studio modules outside the canonical `processes.py` helper.

The mpv record has return code `1` after the harness closes the Page. This is shutdown instrumentation, not proof of preview failure: the harness observed the controller running, and `mpv.log` records `first video frame after restart shown` and `playback restart complete`.

## 6. Import timing

Headed real-dependency harness, 80,236,817-byte 3840 x 2160 / 59.94 fps MP4:

| Observation | Elapsed from import |
| --- | ---: |
| `_open_or_create_media_project()` returned with `LOADING` visible | 0.4 ms |
| FFprobe metadata work | 66.4 ms |
| media READY and mpv controller running | 303.4 ms |
| waveform READY and cache loaded | 743.4 ms |

The observed order was loading paint -> metadata/media usability -> waveform. Preview did not wait for waveform completion. These numbers describe this fixture and machine only; they are not a general FLV performance guarantee.

## 7. XML match behavior

- Headed harness: `native-30s.mp4` plus one adjacent `native-30s.xml` produced `media_xml_match="automatic"`, persisted the resolved XML path, and displayed `✓ 已自动匹配`.
- The scanner only enumerates the media parent directory.
- Normalization is deliberately bounded to case-folding and removal of spaces, `_`, and `-` from the stem.
- Contract test: two normalized matches return both candidates and an empty automatic path. The panel displays `发现 N 个可能的弹幕 XML` and requires `选择…`.
- Manual `更换` and `解除匹配` are wired to project sequence persistence.

The unique-match path has headed runtime evidence. The ambiguous path has contract/UI-code evidence but was not separately clicked in the formal app.

## 8. Razor / lock / persistence verification

Headed harness observations:

- Initial V1 lock: Razor attempt kept segment count `1 -> 1`.
- Unlock: 10 Razor operations produced 11 segments.
- Undo/redo: `11 -> 10 -> 11` segments.
- Re-lock: another Razor attempt kept 11 segments.
- Save/reopen retained 11 segments, locked state, media path, and XML path.
- Thumbnail queue drained to 0 pending keys with 11 in-memory entries.
- `studio-ready.png` visibly contains 11 video segments, the `V1 视频 / 锁定` control, `A1 音频波形`, and a rendered waveform.

`QWidget.grab()` does not capture the native mpv child surface, so the black preview area in this screenshot is not accepted as video-frame visual evidence.

## 9. Tests

Final runs in separate processes:

- P6.2 + hidden subprocess + waveform: **14 passed**.
- mpv + render + render queue + advanced renderer + re-ASR: **30 passed**.
- project persistence + project controller + P6 sequence/lock: **32 passed**.
- P6.1 + P5.2 + P5.3 + export: **29 passed**, 1 warning.
- `py_compile` on all P6.2 implementation/test/harness files: passed.
- `git diff --check`: passed.

Known broader dirty-tree failures reproduced unchanged:

- `tests/test_studio_ui.py`: **69 passed, 2 failed**. One assertion assumes the primary subtitle track directly touches waveform and ignores the inserted V1 track; one assumes three context tabs while Runtime has four.
- `tests/test_studio_architecture.py`: **4 passed, 1 failed**. Its old parent-chain assertion does not include the existing `studioVideoOverlayHost` wrapper.

These assertions should be reconciled in a later scoped test-maintenance pass. They were not changed to make this phase look green.

## 10. Screenshots / evidence

Valid evidence:

- `tmp/p62-runtime/runtime-result.json`: structured timings, state, lock/Razor, persistence, thumbnail, and window-monitor results.
- `tmp/p62-runtime/child-processes-harness.jsonl`: actual child launch records and durations.
- `tmp/p62-runtime/studio-ready.png`: headed Studio/Timeline state after ingest and 10 Razor operations.
- `tmp/p62-runtime/localappdata/2ByteASR/SubtitleStudioPreview/logs/mpv.log`: actual media decode and first-frame log.

Invalid evidence:

- `tmp/p62-runtime/home.png` captured the Codex window because an automation window id was mistaken for an HWND. It must not be cited as app evidence.

Formal entry attempt:

- `.venv-main\Scripts\pythonw.exe quick_start.py` launched; wrapper PID 34820 and app PID 48044 stayed responsive.
- The real homepage accessibility tree was readable.
- The automation layer could not activate or click the frameless Qt window: screenshot failed with `SetIsBorderRequired ... 0x80004002`, coordinate input had no geometry, and keyboard activation failed.
- Therefore the required formal-entry click path `主页 -> 工程库 -> 新建空工程 -> 导入媒体 -> Studio` is **NOT ACCEPTED**.
- Both formal-entry `pythonw` processes were stopped after evidence collection. No FFmpeg, FFprobe, or mpv process remained.

## 11. Remaining issues

1. **Formal-entry end-to-end GUI acceptance remains NOT ACCEPTED.** This keeps the overall P6.2 Definition of Done open even though the headed real-dependency harness exercised the underlying workflow.
2. The native mpv child surface is absent from `QWidget.grab()` output. A future attended/manual screenshot or a capture method that includes child HWND content is needed for visual preview acceptance.
3. Ambiguous XML behavior is covered by a real filesystem contract test and wired UI state, but not by a formal-app manual click run.
4. Existing-project media relink still probes synchronously after the user selects a replacement. The P6.2 attach/create path is asynchronous; relink was not converted in this phase.
5. The three stale broader assertions listed above remain red and should not be presented as P6.2 regressions or silently rewritten without a separate scope decision.
6. Exact phase-only line statistics remain unavailable because no clean checkpoint exists and the repository contains overlapping dirty/untracked work.

No Full Studio ASR, AI Cleanup, Highlight redesign, Style/Advanced Style work, or Export UI expansion was started.
