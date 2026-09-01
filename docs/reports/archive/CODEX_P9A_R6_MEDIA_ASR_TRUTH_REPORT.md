# P9A-R6 Media Clock / FLV Demux / Multi-ASR Truth Report

Date: 2026-08-31  
Scope: P9A-R6 only. P9B was not entered. The existing dirty worktree was preserved.

## Evidence boundary

Source and focused tests establish implementation contracts. Packaged results are
real Qt-widget automation against the frozen executable. The deterministic ASR
fixture proves event/provenance persistence but is not real-provider execution.
No person operated the final GUI workflow in this round.

## Packaged provenance

Executable: `C:\Users\12\Desktop\2ByteASR\dist\2ByteASR\2ByteASR.exe`  
Build ID: `P9A-R6 2026-08-31 04:55:15 UTC git a520201+`  
Source SHA256: `6127c2660cef1dbe0277b59bd6f429425e9ca6cdedd7d218b58f19137bd5f0d4`  
Source file count: `328`  
`packaged=true`, `sys_frozen=true`, executable path matched the audit process.
The frozen startup log also reports `P9A_R6_CANONICAL_MEDIA_TIME_PRESENT: yes`,
`P9A_R6_MPV_PRIMARY_AUDIO_PRESENT: yes`,
`P9A_R6_WAVEFORM_ORIGIN_PRESENT: yes`, and
`P9A_R6_MODEL_AUDIT_PRESENT: yes` (`dist\2ByteASR\2byteasr-startup.log`).

## Audio-only clock

**AUDIO_ONLY CLOCK OWNER BEFORE:** Historical R5 packaged audio seek evidence
used the custom FFmpeg `AudioEngine` as a primary path and reported
`clock_timer_alive=true`; the reported regression was that timeline progress
could depend on video/mpv activity.

**AUDIO_ONLY CLOCK OWNER AFTER:** mpv is the sole primary media owner with
`--aid=auto`; the Studio `AudioEngine` is `SILENT` and has no continuous clock
timer. Packaged R6 audio evidence reports `project_clock_owner=mpv`, continuous
project/audio positions, successful seeks at 1/5/15 minutes, and visible review
cues.

**AUDIO-ONLY 30S DRIFT:** At the packaged R6 `30.0s` sample,
`project_clock_time=31467.565 ms` and `audio_clock_position=31441.479 ms`, a
`26.086 ms` difference. Across the 0-60 second sample series the recorded
clock-delta range was `81.840..151.537 ms` for the audit's sampling metric;
the endpoint difference at 60 seconds was `8.597 ms`.

Evidence: `tmp\p9a-r6\packaged-audio\runtime-result.json`.

## Primary playback ownership

**PRIMARY VIDEO OWNER:** mpv.  
**PRIMARY AUDIO OWNER:** mpv (`--aid=auto`).  
**PRIMARY MEDIA CLOCK OWNER:** mpv for the packaged primary media path.

**DUPLICATE PRIMARY AUDIO DECODE BEFORE:** mpv video plus custom FFmpeg
`AudioEngine` primary audio decode/sink.

**DUPLICATE PRIMARY AUDIO DECODE AFTER:** removed from the primary path. The
custom engine remains available for waveform/offline/secondary work, while mpv
owns primary demux, decode, A/V synchronization, and clock.

## Real FLV timestamp domain

Source: `H:\record\Bilibili\Bilibili\企鹅带带北极熊\2026-08-16 14-16-47 洛克！30颗棱镜球试试看！.flv`  
Duration: `3601.794 s`; video `H.264 2560x1440 60 fps`; audio `AAC 48 kHz stereo`.

**REAL FLV:**  
container start: `21.0 ms`  
video start: `998.0 ms`  
audio start: `21.0 ms`  
video/audio timebase: `1/1000`  
source/project origin: `21.0 ms`

Every seek records project time, source media time, video/audio stream-domain
expectations, mpv time, live frame info, and live audio PTS.

| Seek | Project -> source | Expected video/audio stream PTS | mpv/frame media time | Live audio PTS | Normalized A/V offset | Result |
| ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 1 min | 60000 -> 60000 ms | 60998 / 60021 ms | 60077 ms | 60082.000 ms | 16.000 ms | PASS |
| 10 min | 600000 -> 600000 ms | 600998 / 600021 ms | 600077 ms | 600091.979 ms | 6.021 ms | PASS |
| 30 min | 1800000 -> 1800000 ms | 1800998 / 1800021 ms | 1800060 ms | 1800081.979 ms | -0.979 ms | PASS |
| 1 h | 3600000 -> 3600000 ms | 3600998 / 3600021 ms | 3600110 ms | 3600090.306 ms | 40.694 ms | PASS |

**FLV SEEK 1MIN:** `855.2 ms`, live frame/audio observed.  
**FLV SEEK 10MIN:** `1109.0 ms`, live frame/audio observed.  
**FLV SEEK 30MIN:** `1217.6 ms`, live frame/audio observed.  
**FLV SEEK 1H:** `1515.9 ms`, live frame/audio observed.

**A/V OFFSET AT EACH SEEK:** `16.000 / 6.021 / -0.979 / 40.694 ms`; all are
below the `150 ms` hard gate and below the preferred `80 ms` target.

The FLV backend exposed fresh frame identity/timecode but not a numeric frame
PTS in these samples. The audit therefore uses mpv's normalized media clock as
the video presentation domain and the observed audio PTS for the offset, while
still recording the raw frame-info payload.

Evidence: `tmp\p9a-r6\packaged-real-flv-r6-final3\runtime-result.json` and
`tmp\p9a-r6\real-flv\real-flv.2byteproj`.

## Waveform mapping

**WAVEFORM SOURCE ORIGIN:** `sample_timeline_origin_ms=21.0`; waveform metadata
also persists `source_start_ms=21.0` and `stream_start_ms=21.0`.

**LIVE AUDIO SOURCE ORIGIN:** mpv normalized source media time, mapped through
the same `MediaTimeMapping`; audio stream PTS is interpreted with
`audio_start_ms=21.0`.

The corrected project was recreated through `MediaService().metadata(...,
refresh=True).to_dict()` before the final packaged run, so it does not contain
the stale `0.998 ms`/`0.021 ms` values from the earlier audit artifact.

## Multi-ASR execution truth

The production pipeline now emits explicit `MODEL_SELECTED`,
`MODEL_ENVIRONMENT_READY`, `MODEL_STARTED`, `MODEL_COMPLETED`, `MODEL_FAILED`,
and `MODEL_SKIPPED` transitions. Empty output is one `MODEL_FAILED` event, not a
neutral success. FireRed failure degrades timing ownership to MOSS explicitly;
Qwen failure degrades text evidence explicitly.

**MOSS STATUS:** `MODEL_COMPLETED`, 1 fixture segment. Role:
primary transcription/diarization.  
**FIRERED STATUS:** `MODEL_COMPLETED`, 1 fixture segment. Role: timeline
alignment evidence.  
**QWEN3 STATUS:** `MODEL_COMPLETED`, 1 fixture segment. Role: text verification
evidence.

**FINAL TEXT OWNER:** `MOSS+FireRed+Qwen3` for the demonstrated cue.  
**FINAL TIMING OWNER:** `FireRed` for the demonstrated cue; production fallback
is explicitly labeled `MOSS (degraded: FireRed unavailable)` when FireRed fails.

**THREE-SOURCE CUE EXAMPLE:** Fixture segment `1` contains:

```text
moss_text = 测试文本
moss_start/end = 10.0 / 12.0 s
firered_text = 测试文本
firered_start/end = 10.2 / 11.4 s
firered_alignment_confidence = 0.87
qwen_text = 测试文本
qwen_confidence = 0.93
final_text = 测试文本
final_start/end = 10.2 / 11.4 s
final_text_owner = MOSS+FireRed+Qwen3
final_timing_owner = FireRed
```

Evidence: `tmp\p9a-r6\model-fixture-final\runtime-result.json`, generated by
`scripts\verify_p9a_r6_model_fixture.py`. This is a deterministic fixture, not
real MOSS/FireRed/Qwen provider acceptance.

## Review classification

Classification runs after model fusion and keeps selected-model failures out of
neutral agreement.

**REVIEW:**  
multi-source agreement: `1`  
multi-source conflict: `0`  
single-source degraded: `0`  
timing low confidence: `0`  
text low confidence: `0`

These counts are from the same post-fusion production classifier on the
three-source fixture; they are not an assertion about a full real-provider run.

## Automated verification

Packaged R6 FLV audit: `accepted=true`; all seeks settled; all timeline/mpv
targets within 150 ms; all live frame/audio observations present; all normalized
A/V offsets under 150 ms.

Focused tests: `50 passed` across R6 media/ASR truth, R5 root-cause, R4 runtime
truth, Studio architecture, and playback-clock contracts.

The required human-like packaged sequences were instrumented and exercised by
the audit harness, but no person performed the final click/audio check. Real
provider completion was not run. Therefore the automated/package result must
not be promoted to human acceptance.

PACKAGED VERIFIED: YES (automated packaged evidence only)

USER VERIFIED: NOT VERIFIED
