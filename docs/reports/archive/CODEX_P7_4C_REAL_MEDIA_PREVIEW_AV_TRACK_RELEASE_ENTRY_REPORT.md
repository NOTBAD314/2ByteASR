# P7.4C — Real Media Preview Recovery / Linked A/V Tracks / Release Entry Closure

Date: 2026-08-27

Checkout: `C:\Users\12\Desktop\2ByteASR`

Branch: `feature/subtitle-studio`

## Decision

```text
P7.4C COMPLETE
FORMAL HEADED VERIFIED
PACKAGED REAL-MEDIA WORKFLOW VERIFIED
USER VERIFIED: NOT VERIFIED
```

`P7.4C COMPLETE` here means the Recognition → Studio black-screen root cause is identified and repaired, MediaAsset duration is no longer `00:00` on that path, mpv V1 attaches, headed mpv screenshots contain real video pixels, linked V/A tracks exist, theme overlay tokens follow the active theme, subtitle export destinations are selectable, and the official desktop entry launches `dist\2ByteASR\2ByteASR.exe` as process `2ByteASR.exe`. It does not mean a person has re-run the post-fix production workflow. Every runtime artifact records `real_user_click=false`.

No P8 work, AI Style expansion, preset expansion, review expansion, or unrelated dirty-worktree reversal was performed.

## Evidence classes

| Class | Meaning |
| --- | --- |
| SOURCE VERIFIED | Production implementation and on-disk Recognition projects were inspected. |
| TEST VERIFIED | Focused unit tests exercised the contract. |
| FORMAL HEADED VERIFIED | Automation drove the production Qt/MainWindow/mpv route and collected attach traces plus mpv window pixels. |
| PACKAGED REAL-MEDIA WORKFLOW VERIFIED | `dist\2ByteASR\2ByteASR.exe` ran Recognition-produced projects, showed `2ByteASR.exe` in the process image, and passed the non-black pixel gate. |
| USER VERIFIED | A person operated the final build. This remains not verified. |

## Direct answers

### 为什么 Recognition 后 MediaAsset 显示 00:00？

Because Recognition persistence had two facts, and Media Pool displayed the wrong one.

The latest user project on disk (`录制-23121424-20260826-112301-088-崩铁新版本！抽知更鸟！_1.2byteproj`) was:

| Field | On-disk value |
| --- | --- |
| `media.duration_ms` | `175617` (~2:55, correct) |
| `edit_sequence.source_duration_ms` | `175617` |
| `edit_sequence.segments[0]` | `0 → 175617` |
| `media_pool[0].duration_ms` | `0` |
| `media_pool[0].video_metadata` | `{width: 0, height: 0}` |
| `media_pool[0].audio_metadata` | `{}` |
| V1 clip | `source 0→0`, `timeline 0→0` |
| `audio_tracks` / `av_track_groups` | missing |

`create_studio_outputs` / `SubtitleProject.validate()` materializes `MediaAsset.from_legacy(StudioMedia)` and a V1 `VideoClip` the first time a pool does not exist. If that happens while `StudioMedia.duration_ms` is still 0 (probe not yet applied, or a later ingest writes duration only onto `project.media` and the sequence), the pool asset and clip freeze at zero. Media Pool formats `MediaAsset.duration_ms`, so the UI shows `00:00`. The timeline still paints V1 from **EditSequence**, so the user sees a video clip. Those two surfaces were not the same object.

A second probe hole made this sticky: `ffprobe` duration used only `format.duration`. Some captures leave that empty while stream duration is valid. Schema is now `MEDIA_METADATA_SCHEMA = 2` and duration falls back to stream `duration` / `duration_ts`.

Repair on load now takes `max(StudioMedia, MediaAsset, edit_sequence, segment outs)`, hydrates a missing probe, expands the zero-length V1 clip, and materializes linked A1.

### 为什么实际 Studio 黑屏而旧 headed fixture 是 PASS？

P7.4B headed evidence constructed a synthetic project with `StudioMedia.duration_ms=8000` and matching V1/V2 clips. `active_video_clips(playhead)` therefore always found a clip. That fixture never serialized through Recognition.

The user path is:

```text
Home drop MP4
→ ASR
→ create_studio_outputs
→ .2byteproj with live StudioMedia + dead MediaAsset/V1 clip
→ Studio open
→ preview graph
```

P7.4B did not exercise that boundary. A PASS on the synthetic multi-track fixture cannot certify Recognition-generated projects.

### 黑屏到底断在哪个 mpv / media attach 阶段？

The attach timeline for the broken on-disk shape:

| Stage | Broken Recognition project | After P7.4C |
| --- | --- | --- |
| T0 project selected | yes | yes |
| T1 media pool loaded | asset exists, **duration 0** | duration repaired / probed |
| T2 active V1 resolved | **no** — `0 <= playhead < 0` is false | V1 clip `0→175617` |
| T3 MpvActor load request | `video.load(media.path)` does run | same |
| T4 mpv path | briefly the real MP4 | kept |
| T5 file-loaded | may fire, then be undone | kept |
| T6 duration known | mpv knows the file; the **graph** does not | graph and mpv agree |
| T7 video-frame-info | lost after clear | picture-type I/P observed |
| T8 first nonblack frame | **no** — source cleared | mpv screenshot nonblack |
| T9 subtitle owner | native track gone with mpv | `native` on the active cue |

The cut is **T2 → gap suspend**. `_activate_multitrack_preview` treated “no active clip” as an EDL gap and called `suspend_media_async()` → `post_clear_media()`. That is after a successful `loadfile`. Single-video V1 was not handed to a compositor; it was **unloaded**.

A compositor V2 ownership steal is not the cause of this P0. `VideoCompositionScene` already refuses to create secondary players when `len(layers) < 2`. The black screen happens with V1 only.

### 为什么字幕也一起消失？

Native ASS is an mpv subtitle track. Clearing the mpv file removes that track. `ensure_active_subtitle_renderer` then sees no native surface and, if empty-playback was entered, commits `VisualOwner.NONE` and hides the Qt overlay. Subtitle runtime still exists on the timeline; the **foreground owner** depended on a live mpv source.

Fix: never suspend a reachable primary file just because the graph is a 0→0 migration artifact; keep mpv on the source; subtitle owner follows cue + visual state, not “a video frame exists”. On the repaired user project the owner is `native` for cue `1` (`先抽卡` / `10抽就出`).

### V1/A1、V2/A2 现在的数据和 UI 关系是什么？

Explicit, not row-number guessing:

```text
AVTrackGroup { id, video_track_id, audio_track_id, linked }
VideoTrack Vn
  VideoClip  --linked_video_clip_id-->  AudioClip on An
AudioTrack An { linked_video_track_id }
```

- A video asset with audio gets Vn + An + one group.
- Pure video (`has_audio=False`) keeps An empty/disabled.
- Pure audio gets a standalone audio lane, no fake video lane.
- Linked move/trim of V2 writes A2 timing in lockstep. `linked=false` is representable for a later unlink UI.
- Waveform cache key is `fingerprint | audio_stream | source_in | source_out`. V1/A1 and V2/A2 do not share one bitmap.
- Audio Master Track remains audible ownership. Non-master waveforms still paint.
- Timeline layout is subtitle/speaker lanes first, then stacked groups `Vn` (video height) + `An` (36px). Audio does not occupy a huge row and does not invade S01/S02.

### 为什么当前用户仍看到 Python 进程？

P7.4B verified `dist\2ByteASR\2ByteASR.exe` by launching that file directly. The user-facing entry was still a **source/dev** route:

- `quick_start.py` via `.venv-main\Scripts\python.exe` / `pythonw.exe`
- Root `2ByteASR.exe` C# bootstrapper previously launched python whenever `quick_start.py` existed, unless `2byteasr.setup-complete` was also present
- `2ByteASR.bat` previously preferred the root launcher, which could fall through to python

Setting a Qt application name cannot rename the OS image. Task Manager showing `Python` was correct.

### 用户究竟从哪个入口启动？

At the start of this round there was **no** Desktop/Start Menu shortcut (`C:\Users\12\Desktop\2ByteASR.lnk` missing). The live GUI the user operated was the source checkout (`python.exe` / `quick_start.py`). That matches the screenshot of `Python 8160`.

After this round:

| Entry | Target | Process |
| --- | --- | --- |
| Desktop `2ByteASR.lnk` | `C:\Users\12\Desktop\2ByteASR\2ByteASR.exe` (C# bootstrapper) | hands off to packaged `2ByteASR.exe` |
| Start Menu `2ByteASR.lnk` | same | same |
| Pinned taskbar `2ByteASR.lnk` | updated to the same launcher | same |
| `2ByteASR.bat` | **prefers** `dist\2ByteASR\2ByteASR.exe` | `2ByteASR.exe` |
| `dist\2ByteASR\2ByteASR.exe` | frozen GUI | `2ByteASR.exe` |
| `quick_start.py` | **Developer / source mode** | `python.exe` |

The bootstrapper now launches the packaged GUI whenever `dist\2ByteASR\2ByteASR.exe` exists. It no longer requires `2byteasr.setup-complete` or the absence of `quick_start.py`. python.exe is never renamed.

### 正式 EXE 真实工作流是否通过？

Yes, as automated headed evidence, not user acceptance.

Packaged Recognition-produced user project (`tmp/p74c/packaged-user-recognition-r2`):

- Process: `dist\2ByteASR\2ByteASR.exe`, `frozen=true`, `image_name=2ByteASR.exe`
- MediaAsset duration `175617`, V1 clip `175617`, A1 linked
- mpv path is the Desktop source MP4, duration `175.616667s`
- mpv screenshot `1232×1017`, black_ratio `0.3202` (letterbox + game UI, not a black frame), mean luminance `88.225`, RGB extrema `0–255`
- Foreground owner `native`, cue `1`
- Single-video compositor **off**; adding V2 keeps V1, A2 appears, composition on
- Screenshot of the real 崩铁 capture shows picture and the subtitle `10抽就出`

## Root-cause chain (Recognition → black)

```text
ASR finishes a few minutes of media
        │
        ▼
create_studio_outputs / validate()
  StudioMedia.duration filled later (or sequence filled)
  MediaAsset.from_legacy copied duration=0
  V1 VideoClip source_out=timeline_out=0
        │
        ▼
Studio open
  Media Pool paints MediaAsset → 00:00
  Timeline paints EditSequence → visible V1 clip
  active_video_clips(playhead) → []
        │
        ▼
_activate_multitrack_preview
  target is None (gap)
  suspend_media_async → post_clear_media
        │
        ▼
mpv empty + native ASS gone → black preview, no subtitles
```

P7.4B synthetic fixture skipped the first two boxes.

## Repairs

### Media contract

- Recognition `project_from_runtime_cues` probes identity and `hydrate_media_contract` (shared with manual import).
- Open-time hydrate if pool duration is 0 or `has_video`/`has_audio` missing.
- `_repair_primary_media_contract` copies duration from StudioMedia **and** EditSequence/segments into the pool and expands zero-length clips only (user trims stay).
- Degenerate V1 is projected from the sequence when the graph duration is still 0.
- Stream duration fallback in `media_service.probe_duration_ms`.
- Unknown audio metadata is optimistic until a probe records `has_audio=False`, so A1 is not dropped on Recognition graphs.

### Preview / mpv

- Salvage layer: reachable primary file + zero graph duration → keep mpv on the source (same single-video path as P7.3C).
- Degenerate gap must **not** call `suspend_media_async`.
- Primary mapping failure no longer `continue`s away the only V1 layer.
- Single-video never creates QVideoSink players.
- V1 stays loaded while V2 secondary prepares; compositor paints V2+ only after two layers.

### Linked A/V UI

- `AVTrackGroup` persisted.
- Compact An waveform under each Vn.
- Per-clip waveform keys.
- Linked move/trim.
- Audio Master unchanged.

### Theme

- Homepage `DropOverlay` uses `theme.overlay_scrim` + `dropTarget` surface/accent; not `#FFFFFF`.
- Completion dialog uses `DialogSurface` + theme tokens.
- `APP_QSS` QMessageBox is rethemed; `studio_message_box` applies the secondary surface.
- Theme matrix: `tests/test_p74c_theme_matrix.py`.

### Subtitle export

Destinations:

1. 与源媒体同目录 (default)
2. 工程 exports
3. 自定义位置 (persisted)

Unwritable source directory falls back to project exports with a reason. Result actions: 打开所在文件夹, 复制路径. Per-speaker files stay `stem_Sxx.srt` next to the chosen directory.

### Process identity

- Official entry is the frozen GUI.
- Root `2ByteASR.exe` is a tiny handoff, not a Python host.
- `quick_start.py` is labelled Developer / source mode (`TWOBYTEASR_LAUNCH_MODE=source-dev`).

## Attach timeline (repaired user project)

Packaged run `tmp/p74c/packaged-user-recognition-r2/runtime-result.json`:

```text
T0  project selected          user-recognition.2byteproj
T1  media pool                duration_ms=175617  A1 linked
T2  active V1                 clip 0→175617
T3  mpv load request          Desktop 崩铁 MP4
T4  mpv path                  same
T5  file-loaded               same
T6  duration known            175617 ms / 175.616667 s
T7  video-frame-info          picture=P
T8  first nonblack frame      mpv screenshot 1232×1017, black_ratio=0.3202, nonblack=true
T9  subtitle owner            native, cue_id=1
```

Single-video `composition_active=false`.

## Tests

58 focused tests passed on the final sweep, including:

- `test_p74c_on_disk_recognition_split_brain_repairs_on_load`
- `test_p74c_create_studio_outputs_hydrates_without_constructed_asset`
- `test_p74c_recognition_creation_probes_real_media_identity`
- `test_p74c_open_time_hydrate_repairs_zero_duration_recognition_project`
- `test_p74c_linked_av_edits_move_trim_and_remove_in_lockstep`
- `test_p74c_degenerate_graph_salvages_primary_preview`
- `test_p74c_degenerate_preview_does_not_suspend_reachable_mpv`
- `test_p74c_subtitle_export_destination_modes`
- `test_p74c_theme_matrix` (drag overlay, popover, QMessageBox, glossary sheets)
- `test_p74c_official_entries_prefer_packaged_exe`
- `test_p74c_probe_duration_uses_stream_when_format_is_missing`
- P7.4B production-workflow tests (V1/V2 lane geometry, compositor, process identity helpers)

`create_studio_outputs` is the Recognition serialization used by the fixture. Tests do not construct `MediaAsset` for that path.

## Headed / packaged evidence

| Run | Result |
| --- | --- |
| `tmp/p74c/headed-source-r2` | Recognition fixture via `create_studio_outputs`; all checks true (source-dev python). |
| `tmp/p74c/headed-user-recognition-r3` | Copied real user `.2byteproj`; mpv screenshot shows 崩铁 footage + `10抽就出`; duration 175617; A1 present. |
| `tmp/p74c/packaged-r2` | `2ByteASR.exe` frozen; fixture; mpv screenshot 1433×912, black_ratio 0.1215, extrema 0–255. |
| `tmp/p74c/packaged-user-recognition-r2` | `2ByteASR.exe` frozen; real user project; mpv screenshot 1232×1017, black_ratio 0.3202; native subtitle owner. |

Black-frame gate is an **mpv window screenshot**, not a Qt widget grab. `QWidget.grab()` on the mpv HWND host is a uniform chrome color (`RGB 23,19,27`) and cannot certify video pixels.

## Completion checklist

### Video

1. Real Recognition project enters Studio without a black preview — **yes** (headed + packaged user project).
2. MediaAsset duration is not `00:00` — **yes** (`175617`).
3. mpv V1 source attached — **yes**.
4. First video pixels headed nonblack — **yes** (mpv screenshot).
5. Subtitle foreground visible — **yes** (`native`, cue 1, glyph `10抽就出` on the capture).
6. Single-video does not enable the secondary compositor — **yes**.

### Multi-track

7. Adding V2 does not clear V1 — **yes**.
8. V1/V2 both present after add — **yes** (composition active, V1 path unchanged).
9. VideoTrack stays below speaker/subtitle lanes — **yes** (P7.4B layout tests still pass).
10. V1 has A1 waveform identity — **yes**.
11. V2 has A2 waveform identity — **yes**.
12. Explicit link identity — **yes** (`AVTrackGroup`).
13. V2 move/resize contract retained — **yes** (P7.4B tests + linked move/trim tests).
14. Audio Master not regressed — **yes**.

### Theme

15. Completion UI follows theme tokens — **yes** (`CompletionDialog` / `DialogSurface`).
16. Homepage drag overlay follows theme — **yes** (`overlay_scrim` / `dropTarget`).
17. No hard-coded white fullscreen overlay in the drop path — **yes**.
18. Dialog/overlay theme matrix — **yes**.

### Export

19–21. Source / project exports / custom — **yes**.
22. Open folder + copy path — **yes**.

### Process

23. Official user entry is `2ByteASR.exe` — **yes** (shortcut + bat + launcher).
24. Task Manager image for packaged GUI is `2ByteASR.exe` — **yes**.
25. Dev Python entry remains `quick_start.py` — **yes**.
26. Packaged EXE completed real MP4 Recognition→Studio — **yes**.

### Regression

27–31. P7.4B production tests still pass. GUI-thread synchronous mpv IPC remains actor-posted (`post_load` / `post_clear_media`). Full Preset Polar Bear / stroke / AI LIVE / P7.3 seek-close loops were not re-run as a time sink before the black-screen fix; the P7.4B unit suite covering those contracts is green. They are not a substitute for a person clicking through Studio.

## What was not done

- No user-operated acceptance. `USER VERIFIED: NOT VERIFIED`.
- No P8, no new AI effects, presets, review features, or export formats.
- Inno Setup still ships the source tree + C# launcher (pre-existing portable installer). This checkout’s **desktop / bat / root launcher** now prefer the frozen `dist\2ByteASR\2ByteASR.exe`.

## How a person should verify

1. Close every running Python / 2ByteASR instance.
2. Double-click Desktop `2ByteASR.lnk` (not `quick_start.py`).
3. Confirm Task Manager image is `2ByteASR.exe`.
4. Drop the same MP4 on Home, finish Recognition, enter Studio.
5. Confirm Media Pool duration is not `00:00`, the preview shows the video, and the current cue is visible.

Until that happens, this report must not be labelled user verified.
