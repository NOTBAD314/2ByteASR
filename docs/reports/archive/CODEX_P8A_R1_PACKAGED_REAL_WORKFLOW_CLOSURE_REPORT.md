# P8A-R1 - Rebuilt EXE / Real User Workflow Closure

Date: 2026-08-27

Checkout: `C:\Users\12\Desktop\2ByteASR`

Branch: `feature/subtitle-studio`

```text
SOURCE CODE VERIFIED: YES
NEW PACKAGED EXE BUILT: YES
PACKAGED MODEL PERSISTENCE VERIFIED: YES
PACKAGED V2-ONLY PIXELS VERIFIED: YES
PACKAGED 10S SEEK VERIFIED: YES
PACKAGED V2 DRAG VERIFIED: YES
PACKAGED 60S MULTITRACK PLAYBACK VERIFIED: YES
PACKAGED SAVE/REOPEN VERIFIED: YES
USER VERIFIED: NOT VERIFIED
```

```text
P8A COMPLETE
READY FOR P8B
```

The completion statements above apply to automated source, real-widget, native
mpv pixel, and exact packaged-EXE evidence. They do not claim that a person has
performed the workflow. AI Style / P8B was not modified.

## Final packaged identity

The production build was generated with:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\build_desktop_exe.ps1 -Clean
```

| Field | Value |
| --- | --- |
| EXE | `dist\2ByteASR\2ByteASR.exe` |
| mtime | `2026-08-27 20:02:41 +08:00` |
| EXE bytes | `7,774,950` |
| EXE SHA-256 | `995438B98F3AABA05F30B8FE4EDEB32F7CA9C7C92908AA0F33F0663098C68AFE` |
| Product | `2ByteASR` |
| Description | `2ByteASR Subtitle Studio` |
| File version | `0.2.0.0` |
| Git SHA | `a52020134bdbd54a86c00e320137e4f285c98a8a` |
| Dirty snapshot | `true` |
| Build time | `2026-08-27T12:01:15Z` |
| Build channel | `stable` |
| Source SHA-256 | `b03ef7f4f13772374b54c76a7277aebb9bda25d519999e89b1350528fa176f7a` |
| Source files | `285` |

The old formal EXE was timestamped `19:16:22` with SHA-256
`5AF255A62D3BDFDE20E29985FC974C830B8C762BA1EC7037F362288993C80B70`.
The accepted run used the newer `20:02:41` EXE and recorded its exact identity
from inside `sys.frozen=True` processes.

## Root cause and repair

The previous 60-second run was a real playback defect, not only a weak metric:

- ProjectClock advanced while the visible Timeline stayed at about 10.017s.
- A dynamic base switch posted asynchronous `loadfile`, then separately posted
  `seek` before the new file was ready.
- mpv rejected the raced seek. PlaybackClock generation 10 remained pending
  while the last applied seek stayed at generation 9.
- `_position_changed()` consequently continued presenting the old exact target.

Production repair:

1. `MpvController.post_load_at()` now performs one mpv `loadfile` command with
   `start=<mapped source time>` and records `command=loadfile-start` against the
   matching generation.
2. `MpvCanvas.switch_media_at_async()` uses that atomic operation and no longer
   follows it with a separate seek.
3. The optimistic snapshot is adopted without synchronously emitting a position
   signal, preventing recursive dynamic-base activation and duplicate loads.
4. PlaybackClock now accepts same-generation target progress that legitimately
   advanced during the actor-to-GUI polling interval. It still rejects stale
   generations, observations before the target, and implausibly large forward
   jumps.

The final 2-second source diagnostic proved the corrected chain before packaging:

```text
Timeline advance:       1968 ms
ProjectClock advance:   1967.797 ms
mpv advance:            1950 ms
Clock generation:       10
Clock source generation:10
Actor generation:       10
Applied generation:     10
Applied command:        loadfile-start
exact_seek_pending:     false
Compositor frames:      110
Event-loop max:         31.339 ms
```

Artifact:
`tmp\p8a-r1\diagnostic-source6\workflow\runtime-result.json`

## Exact packaged verifier

Command:

```powershell
.\.venv-main\Scripts\python.exe -B scripts\verify_p8a_r1_packaged.py
```

Accepted run:

`tmp\p8a-r1\packaged-20260827-200319\packaged-closure-summary.json`

The summary has `accepted=true`, `real_user_click=false`, and all required gates
set to `true`.

### Model persistence

Five independent launches of the newly rebuilt EXE all reported:

```text
MODEL_ROOT: C:\Users\12\Desktop\2ByteASR\models
installed_count: 9
MOSS: INSTALLED
FireRedASR2-AED: INSTALLED
Qwen3-ASR-1.7B: INSTALLED
download started: false
frozen: true
```

Roots and counts were identical across all five launches.

### Real media and UI path

| Input | Size |
| --- | ---: |
| Real V1 | `184,483,362` bytes |
| Real V2, 3:39.92, 1920x1080, 60 fps | `162,459,314` bytes |

The workflow used production widgets and Qt events:

- clicked the actual Add Track button and observed V2/A2;
- sent real drag-enter, drag-move, and drop events to the Timeline;
- used real ruler mouse clicks for 5s, 10s, 17s, and 30s seeks;
- dragged the production V2 clip body with mouse events;
- toggled real V1/V2 track controls and the real play button;
- saved, closed, and launched the exact EXE again.

### V2-only native pixels

With V1 hidden, mpv was bound to the real V2 path and produced a native video
screenshot:

```text
Resolution:       1920x1080
Non-black ratio:  0.929589
Mean luma:        49.907
SHA-256:          7827FB88D7888F4BF3A4E4DB848ECE5B9220DB4522742324444BB6F64601A4ED
```

Artifact:
`tmp\p8a-r1\packaged-20260827-200319\workflow\screenshots\v2-only.png`

This was inspected as an actual Rain City video frame. It is not a QWidget grab,
domain-state assertion, placeholder, or black surface.

### Seek and drag

The packaged 10-second gate recorded:

```text
Requested project time: 10000 ms
Timeline:               10017 ms
ProjectClock:           10016.667 ms
mpv time-pos:           10.016667 s
video-frame-info:       present
```

All 5s/10s/17s/30s samples stayed within frame quantization and never converted
10 seconds into approximately 17 seconds. ProjectClock audit found no secondary
decoder or QMediaPlayer writes.

The production V2 body drag recorded:

```text
Real mouse path:           (508,197) -> (298,197)
Distance from left edge:   70.097 px
Trim handle width:         10 px
V2 timeline_in after:      0 ms
V2 source range before:    [0, 219916]
V2 source range after:     [0, 219916]
Linked A2 timeline_in:     0 ms
```

The pointer was outside the fixed trim handle, so this proves body move rather
than direct domain mutation or accidental trim.

### 60-second V1+V2 playback

```text
Requested wall interval:   60 s
Measured wall interval:    60.014 s
Timeline advance:          59920 ms
ProjectClock advance:      59920.027 ms
mpv advance:               59933.333 ms
Clock generation:          10
Source generation:         10
Actor generation:          10
Applied seek generation:   10
Applied command:           loadfile-start
exact_seek_pending:        false
Secondary frames:          1192
Secondary measured fps:    59.983
Secondary visible samples: 508
Event-loop p95:            18.993 ms
Event-loop max:            44.163 ms
```

The same run also completed 20 seeks, 20 pause/play cycles, and 20 visibility
toggles. The UI freeze gate was `<500 ms`; the measured maximum was 44.163 ms.

### Save and reopen

After save and a fresh exact-EXE launch:

```text
V2 timeline_in:          0 ms
V2 source_in:            0 ms
Linked A2 timeline_in:   0 ms
Reopen seek Timeline:    10017 ms
Reopen ProjectClock:     10016.667 ms
Reopen mpv time-pos:     10.016667 s
Reopen play advance:     1957 ms
Reopen non-black ratio:  0.965834
Reopen mean luma:        108.458
```

The reopened V2 screenshot is a later, visibly different real video frame:

`tmp\p8a-r1\packaged-20260827-200319\reopen\screenshots\reopen-v2-playing.png`

## Tests

Focused playback/actor/clock/runtime-audit suite:

```text
38 passed in 1.26s
```

Broader P8A, P7.4 media-pool/multitrack, P7.3C lifecycle, build-identity, and
Studio secondary-theme suite, using an isolated writable profile:

```text
114 passed, 1 warning in 9.47s
```

The warning is the existing Qt deprecation for `QColor.isValidColor`. The first
broad run had three `PermissionError` failures because the sandbox blocked the
real `%LOCALAPPDATA%` settings file; the same complete suite passed in the
isolated writable profile. `git diff --check` passed with only existing line
ending warnings.

## Evidence note

The inner workflow launch records `exit_code=1` even though it writes
`accepted=true`, has no runtime errors, completes every check, releases the
single instance, and is followed by a successful fresh reopen. This is the
audit shutdown ordering: it schedules `os._exit(0)` after 200ms but calls
`app.quit()` immediately, so Qt can exit first. The same harness behavior is
present in the previous run. The outer verifier completed with
`packaged-closure-summary.accepted=true`; this exit-code artifact was not used
to manufacture any gate.

No `2ByteASR.exe` or mpv process remained after the verifier. The remaining
ffmpeg process belongs to the separately running `biliLive-tools.exe`, not to
2ByteASR.

## Human boundary

```text
USER VERIFIED: NOT VERIFIED
```

The next human step is to launch the exact EXE identified above and repeat the
ordinary workflow. Until that occurs, this report must not be restated as a
human acceptance result.

## P8B note

P8B remains frozen. Its later direction is:

```text
LLM Art Direction
-> VisualDesignGraph
-> local visual quality validator
-> LIVE preview
-> Remotion Fidelity / Export
```

No Provider prompt, Remotion art direction, or AI Style behavior was changed in
P8A-R1.
