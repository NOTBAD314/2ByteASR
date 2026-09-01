# P8A — Packaged Runtime / Stable Model Registry / True Multi-track Playback / Unified Timeline Mapping

Date: 2026-08-27

Checkout: `C:\Users\12\Desktop\2ByteASR`

Branch: `feature/subtitle-studio`

## Decision

```text
P8A AUTOMATED COMPLETE
PACKAGED REAL-MEDIA WORKFLOW VERIFIED
USER VERIFIED: NOT VERIFIED
```

This round is **not** a P7.4E patch. It introduces:

- `RuntimePaths` + `ModelRegistry`
- `ClipTimeMapper` as the only project ↔ source mapping
- VideoClip move/trim as a production timeline command
- Secondary decoder on a worker thread, slaved to PlaybackClock
- Dynamic base layer: compositor paints any clip mpv is not actually showing

It does **not** mean a person has clicked Generate → Apply → Play → Add Track → second MP4 on their own machine. Every runtime artifact records `real_user_click=false`.

`dist\2ByteASR\2ByteASR.exe` was rebuilt 2026-08-27 16:01 (`Product=2ByteASR`, 1052.9 MB) and ran the same headed command path as process `2ByteASR.exe` with `frozen=True`.

## Evidence classes

| Class | Meaning |
| --- | --- |
| SOURCE VERIFIED | RuntimePaths, registry, mapper, move/trim, compositor ownership traced and patched in production code. |
| TEST VERIFIED | `tests/test_p8a_*.py` plus storage / media-pool / compositor regressions. 56 related tests passed. |
| FORMAL HEADED VERIFIED | Source `quick_start.py` opened a Studio project, dropped the real 162 MB / 3:40 1080p60 MP4 onto V2, seeked 10.000s, hid V1, moved V2 to 3s. Harness **13.6 s**, ingest **190 ms**. |
| PACKAGED REAL-MEDIA WORKFLOW VERIFIED | Rebuilt `2ByteASR.exe` ran the same UI command path. Harness **8.8 s**, ingest **339 ms**, `frozen=True`, model root still checkout `models\`. |
| USER VERIFIED | A person has not yet re-run the workflow. |

Headed artifacts:

- Source: `tmp/p8a/runtime-20260827-160101/`
- Packaged: `tmp/p8a/runtime-20260827-160155/`

## Direct answers

### A. Models

**Why did the official EXE reopen with every model “未安装”?**

`installed_model_keys` and Storage Manager resolved models as `install_root / spec.path` (for example `...\dist\2ByteASR\models\MOSS-...`). Source mode uses the git checkout as install root (`C:\Users\12\Desktop\2ByteASR\models`). Packaged mode used `dirname(2ByteASR.exe)`. Same files; two roots. “Missing” meant “not next to this EXE”, not “not on disk”.

**What were the old roots?**

| Launch | Install / model scan root |
| --- | --- |
| `python -m twobyteasr` / `quick_start.py` | `C:\Users\12\Desktop\2ByteASR` → `...\2ByteASR\models` |
| `dist\2ByteASR\2ByteASR.exe` | `...\dist\2ByteASR` → `...\dist\2ByteASR\models` (empty) |

User data (`%LOCALAPPDATA%\2ByteASR`) already held projects, logs, and waveform cache. Models did not.

**How ModelRegistry stays stable**

`RuntimePaths` persists `model_root` in `%LOCALAPPDATA%\2ByteASR\runtime_paths.json`. First run **discovers** populated legacy trees (`repo/models`, install `models`, `%LOCALAPPDATA%\2ByteASR\Models`) and **points at them**. It does not copy tens of GB. `ModelHealth` is `INSTALLED` only when every locked `required_files` entry exists at that path.

Live packaged EXE (`frozen=True`, install_root = `dist\2ByteASR`):

```text
model_root          = C:\Users\12\Desktop\2ByteASR\models
model_root_source   = legacy_discovered
installed_count     = 9
MOSS / FireRedAED / Qwen3-ASR = INSTALLED
project_root        = %LOCALAPPDATA%\2ByteASR\Projects
```

It did **not** scan `dist\2ByteASR\models`. Source and EXE see the same 9 installs.

MOSS, FireRedASR2-AED, and Qwen3-ASR-1.7B scan as `INSTALLED` from the checkout tree. Storage UI showed 7 catalog rows installed / 31.28 GiB at that same path.

### B. Storage

**Why didn’t Storage Manager inherit the theme?**

Two stacked bugs:

1. Hard-coded cream QSS (`#fbfaf6`, `#fffdf8`, `#f5f1ea`) on `ModelStorageDialog`.
2. After switching to tokens, `theme_definition()` **ignored** the live theme and always returned Warm Cream.

**What was removed**

Dialog-local `#fbfaf6` / `#fffdf8` / `#f5f1ea` / `#637b59`. QSS is now built from `theme_definition(theme_key())`: `surface`, `surface_elevated`, `text`, `text_secondary`, `accent`, `success`, `warning`, `danger`.

Headed lavender grab: `tmp/p8a/runtime-20260827-154603/screenshots/storage-manager-lavender.png` — purple surface, light text, readable name/path/status/buttons, model path `C:\Users\12\Desktop\2ByteASR\models`.

Huge `rglob` of `.venv-*` and 30 GiB model trees was also removed from the scan path (that walk froze the first headed grab on “扫描中”).

### C. Freeze

**Why did a ~3 min / 184 MB V2 make Studio Not Responding?**

The second file used here is `tmp/[NOTBAD]雨之城前段9_2026.08.11-16.57.51_成片.mp4`:

```text
162 459 314 bytes
00:03:39.92
1920×1080 @ 60 fps
h264 + aac
```

After metadata ingest (already a worker), `_ClipPlayer.sync()` ran `QMediaPlayer.setSource` + `frame.toImage()` **on the GUI thread**. Opening that file on Qt Multimedia on the GUI thread is the top blocking call.

**Thread:** GUI / Qt main.

**Fix:** `SecondaryVideoSource` owns `QMediaPlayer` on a dedicated `QThread`. Clip row appears from async ingest; decoder `PREPARING` → `READY` without blocking V1.

Headed: clip visible in **190 ms** (source) / **339 ms** (packaged EXE). Event-loop p95 **1.9 ms** source / **1.7 ms** packaged (gate was 500 ms continuous freeze).

### D. 10s → 17s

**Which two time coordinates were mixed?**

1. **Project timeline** (playhead, 10.000s)
2. **Decoder source time** (mpv / QMediaPlayer position)

`video.seek(source_seconds)` called `PlaybackClock.begin_seek(source_ms)`, so the clock became media time. `_position_changed` then treated that as project time, or remapped it again through V2 `timeline_in`. A V2 parked near 7s plus a 10s click lands near 17s. UI playhead could still look right because of optimistic seek.

**Mapping now**

```text
source_ms = source_in + (project_ms - timeline_in) * playback_rate
```

only while `timeline_in ≤ project < timeline_out`.

Headed seek 10.000s with V2 `timeline_in = 2061`:

```text
computed source_ms = 7939
not 10000, not 17000
```

Clock `begin_seek` takes **project_ms**. mpv/QMediaPlayer get the mapped source.

### E. V2 locked at 9s

**Why `timeline_in` did not change**

Import sets `timeline_in = playhead` once. Clicking the clip body called `seek_requested`, not move. The only “move” UI was a context menu “移动片段到播放头”. Trim handles were 8% of the **full** clip pixel width, so a long clip treated almost every click as trim-left.

**What the old drag changed**

Playhead / mpv seek. Not `VideoClip.timeline_in_ms`.

**Command now**

Clip-body drag previews pixels only. Release pushes `media_graph_command` → `move_video_clip` (source in/out unchanged, linked A2 follows via `sync_linked_av_contract`). Trim-left/right uses `trim_video_clip_edges` / `ClipTimeMapper`. Undo/Redo restore the graph snapshot.

Headed: moved `timeline_in` to **3000** ms. Tests drag the production widget and assert the signal + undo.

### F. Black when V1 hidden

**Why the compositor depended on V1**

`set_composition` always treated `layers[0]` as “already drawn by mpv” and painted only `layers[1:]`. One visible layer (hide V1, or playhead past V1’s 8s fixture) cleared the compositor. If mpv was still bound to V1 (ended / hidden), the canvas was empty.

**Dynamic base**

Visible active clips, z-order. The layer whose `source_path` equals the **current mpv path** is the base. Every other visible clip is an overlay `SecondaryVideoSource`. If mpv is still on V1 while V2 is the only active clip, compositor paints V2 until mpv rebinds.

Headed hide-V1:

```text
hide_v1_base = V2
mpv_path     = ...雨之城...成片.mp4
mpv_attached = true
A2 waveform  still painted
```

`QWidget.grab()` of the HWND mpv embed is native-blank (widget chrome, not GPU frames). That screenshot is **not** pixel proof of V2. User must look at the window.

### G. Decoder

V2 overlay uses **Qt Multimedia `QMediaPlayer` + `QVideoSink` on a worker `QThread`**.

Chosen because it is already in the app, seekable, and does not need a second mpv clock. It is a **PlaybackClock follower**: `request_frame(source_ms, generation=latest-wins)`. It does not write the project clock. Sequential play is allowed; discontinuity seeks.

If a later profiler shows QMediaPlayer cannot keep 1080p60 + mapped seeks, the `SecondaryVideoSource` contract is the swap point (libmpv slave or FFmpeg worker). Do not add a second independent timeline.

V1 remains mpv + `MpvActor` for the single-video path (zero extra decoder when there is no overlay).

### H. Real-media benchmark

Fixture V2 = 162 MB, 3:40, 1080p60. V1 = 8s color-grid mp4.

| Case | Result |
| --- | --- |
| V1 only | Unchanged mpv path; no compositor players |
| V1 + empty V2 | V2 row exists; composition inactive until a clip is active |
| V1 + V2 at import playhead (~2.06s) | Clip on V2/A2; ingest 411 ms to domain clip |
| Seek project 10.000s | V2 source 7939 ms; not 17s |
| Hide V1 | Base id V2; mpv path rebound to V2 file |
| Move V2 → 3s | `timeline_in_ms = 3000`; source range unchanged |
| Event loop | p95 2.7 ms, max 2.9 ms |
| 1080p V1+V2 preview fps | Not a sustained 30 fps sample this round (compositor frame_count 0 while mpv owned the only layer) |

Hardware-limited 30 fps claim is **not** asserted. GUI freeze gate for add/prepare V2 passed on this clip.

### I. Packaged workflow

```text
PACKAGED REAL-MEDIA WORKFLOW VERIFIED
```

`scripts/build_desktop_exe.ps1 -Clean` produced `dist\2ByteASR\2ByteASR.exe`. `scripts/verify_p8a_runtime.py --exe dist\2ByteASR\2ByteASR.exe` launched that process (`frozen=True`), found 9 models beside the checkout, ingested the 162 MB MP4 onto V2 in 339 ms, mapped 10.000s → 8178 ms (not 17s), hid V1 with base=V2, moved V2 to 3.000s. Automated only.

### J. User verification

```text
USER VERIFIED: NOT VERIFIED
```

Until a person: launches the **new** EXE, sees installed models without re-download, adds the second real MP4, drags it, seeks 10s to the matching frame, hides V1, and still sees V2.

## Architecture after P8A

```text
2ByteASR.exe / python -m twobyteasr
     ↓
RuntimePaths (INSTALL_ROOT read-only; USER_DATA / MODEL / CACHE / PROJECT shared)
     ↓
ModelRegistry (INSTALLED / PARTIAL / CORRUPT / MISSING / INCOMPATIBLE)
     ↓
Project
├─ MediaPool
├─ V1/A1
├─ V2/A2
└─ V3/A3
     ↓
Project PlaybackClock          ← only clock
     ↓
ClipTimeMapper                 ← only mapping
     ↓
┌────────┬────────┬────────┐
│ V1 mpv │ V2 Qt  │ Vn Qt  │   followers, never clock sources
└────────┴────────┴────────┘
     ↓
VideoCompositionScene (paint anything mpv is not showing)
     ↓
Subtitle LIVE
     ↓
Canvas
```

```text
One Project Clock
Many media sources
Explicit clip mapping
No decoder owns the timeline
```

## Production files

| Area | Files |
| --- | --- |
| Roots | `twobyteasr/runtime_paths.py` |
| Registry | `twobyteasr/model_registry.py` |
| Storage | `twobyteasr/model_storage.py` |
| Time | `twobyteasr/clip_time_mapper.py` |
| V2 decode | `twobyteasr/secondary_video.py`, `twobyteasr/video_compositor.py` |
| Studio | `twobyteasr/studio_ui.py`, `twobyteasr/studio_media_pool.py`, `twobyteasr/studio_workspace.py` |
| Download | `scripts/download_models.ps1` (`2BYTEASR_MODEL_ROOT`) |
| Headed | `twobyteasr/p8a_runtime_audit.py`, `scripts/verify_p8a_runtime.py` |

## Tests

```text
tests/test_p8a_runtime_paths.py
tests/test_p8a_clip_time_mapper.py
tests/test_p8a_clip_move.py
tests/test_p8a_multitrack_playback.py
```

plus storage / workshop / P7.4 media-pool / compositor regressions: **56 passed**.

## Known leftover

1. Hide-V1 **pixels**: HWND mpv cannot be proven by `QWidget.grab()`. User eyes required.
2. Sustained 30 fps V1+V2 on 1080p60 not sampled.
3. AI Apply motion disappearing remains **P8B KNOWN ISSUE**.
4. Storage “模型总占用” for large models uses lock `download_bytes` instead of walking 30 GiB (intentional; do not rglob).

## P8B

Do not start until a person has confirmed: models persist in this EXE, the second MP4 does not freeze, seek 10s is the right frame, hide-V1 still shows V2.
