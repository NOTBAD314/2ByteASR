# P9A-R7 Real ASR / Long Media Report

Date: 2026-08-31  
Scope: P9A-R7 only. P9B was not entered. Studio visual design and AI subtitle motion were not changed.

## Evidence boundary

The user-supplied `8月30日_字幕任务报告.json` is the authoritative prior-failure evidence. That path is not present in the current checkout, so its reported state is retained from the supplied document: MOSS completed, while FireRed and Qwen reported `MODEL_FAILED`/`empty_result`. The R6 deterministic fixture is not counted as real ASR acceptance.

This round adds real local MOSS, FireRed-AED, and Qwen3 execution, a production fusion/reconciliation pass, and a fresh frozen-EXE audit against the actual 2h06m FLV. Automated evidence does not constitute human operation.

## Real ASR execution

Sample: `C:\Users\12\Desktop\8月30日.MP3`, first 120.0 seconds.

### FireRed

- FIRERED ROOT CAUSE: the previous packaged path checked paths and then admitted a neutral empty result; it did not invoke local inference.
- FIRERED PYTHON: `C:\Users\12\Desktop\2ByteASR\.venv-main\Scripts\python.exe`
- FIRERED ENTRYPOINT: `fireredasr2s.fireredasr2.FireRedAsr2.transcribe`; packaged launcher `firered_aed_worker.py`
- FIRERED MODEL PATH: registered model root `models\FireRedASR2-AED` (worker telemetry); exact persisted path is in the worker artifact.
- FIRERED DEVICE: `cuda:0`
- FIRERED CUDA: available and usable; GPU `NVIDIA GeForce RTX 5070 Ti`
- FIRERED REAL LOAD TIME: approximately 1.5 s
- FIRERED REAL INFERENCE TIME: 20.489 s
- FIRERED SEGMENTS: 345 parsed timestamp tokens
- FIRERED STDOUT/STDERR: successful worker result; stderr empty.

### Qwen3

- QWEN ROOT CAUSE: the frozen GUI had no Torch and treated `models\Qwen3-ASR-1.7B` as an executable runtime; no real inference was launched.
- QWEN PYTHON: `C:\Users\12\Desktop\2ByteASR\.venv-main\Scripts\python.exe`
- QWEN ENTRYPOINT: `qwen_asr.Qwen3ASRModel.transcribe`; packaged launcher `qwen_asr_worker.py`
- QWEN MODEL PATH: `models\Qwen3-ASR-1.7B`
- QWEN DEVICE: `cuda:0`
- QWEN INPUT CHUNKS: 5 VAD chunks
- QWEN REAL LOAD TIME: approximately 1.6 s
- QWEN REAL INFERENCE TIME: 10.774 s
- QWEN SEGMENTS: 5 parsed VAD-chunk results
- QWEN STDERR: successful worker result; stderr empty.
- QWEN confidence: emitted as `0.0`; TEXT_LOW_CONFIDENCE is therefore retained.

MOSS real isolated worker execution produced 34 parsed segments in approximately 21.0 s.

## GPU detection

- GPU DETECTION ROOT: `twobyteasr.hardware._probe_torch_runtime` / `collect_gpu_telemetry`, executed in the selected runtime rather than inferred from the GUI process.
- GPU STATUS: `READY`
- Torch: `2.11.0+cu128`; `torch.version.cuda=12.8`; `torch.cuda.is_available()=true`; device count `1`.
- Device: `NVIDIA GeForce RTX 5070 Ti`; total VRAM `15.920 GB`; free VRAM `14.685 GB`; driver `610.88`.
- NVML/nvidia-smi error: none.

The prior `total_vram_gb=0.0` was a runtime-detection failure, not proof that no GPU existed. The current parallel decision uses the explicit `READY`/`UNKNOWN` state.

## Cache contamination

- CACHE CONTAMINATION ROOT: prior cache acceptance relied on path/signature state without proving a successful current upstream model execution.
- Current selected local FireRed and Qwen stages emit `CACHE_REJECTED` with `real_execution_required` before inference. Cache validation also checks media fingerprint, model identity/signature, dependency/upstream hash, and schema.
- FIRERED_PRIMARY CACHE OWNER: `FireRed` only after current FireRed success; otherwise `MOSS_DEGRADED` and FireRed-derived output is rejected.
- FINAL_TIMING CACHE OWNER: `FireRed` only after current FireRed success; otherwise `MOSS_DEGRADED`.

## Real three-source cues

The completed run generated `real_execution.json` from the real MOSS/FireRed/Qwen workers and production fusion functions. That transient artifact is not preserved in the current checkout; the five rows below are the recorded reconciliation evidence, not a human acceptance claim.

| Cue | MOSS text / time | FireRed text / time | Qwen text / confidence | Final / owners |
|---|---|---|---|---|
| 1 | 对面是哦这是这也不算第五队五队啊不是第五队, 1.53-7.51 | 对面是哦这是这是也不算第五队五队啊不是第五, 1.46-7.59 | 对面是哦这是这也不算第五队五队啊不是第五队 / 0.0 | MOSS text, FireRed timing |
| 2 | 五队, 8.21-8.65 | 五队, 8.13-8.73 | 五队 / 0.0 | MOSS+FireRed+Qwen3, FireRed timing |
| 3 | 啊五队吗, 8.54-9.75 | 啊五队吗, 8.46-9.83 | 五队吗 / 0.0 | MOSS+FireRed+Qwen3, FireRed timing |
| 4 | 五队打恶队, 10.72-11.71 | 五队打恶队, 10.64-11.79 | 五队打二队 / 0.0 | MOSS+FireRed+Qwen3, FireRed timing |
| 5 | 五开吧首发应该是, 14.05-15.71 | 五开吧首发应该是, 13.97-15.79 | 五开的首发应该是 / 0.0 | MOSS+FireRed+Qwen3, FireRed timing |

Latest real reconciliation classification: `MULTI_SOURCE_AGREEMENT=27`, `MULTI_SOURCE_CONFLICT=2`, `SINGLE_SOURCE_DEGRADED=0`, `TIMING_LOW_CONFIDENCE=5`, `TEXT_LOW_CONFIDENCE=34`. The old supplied report's `0/0/160` remains valid for its earlier failed run and was not rewritten.

## 2H+ FLV startup

Media: `H:\record\Bilibili\Bilibili\企鹅带带北极熊\2026-08-30 13-58-26 洛克！S3开门大吉！.flv`  
Duration: `7,603,894 ms` (approximately 2h06m). Project: `tmp\p9a-r7\real-flv-2h06\real-flv-2h06.2byteproj`.

| Milestone | Elapsed from project-open |
|---|---:|
| PROJECT_LOAD_START | 0.048 ms |
| MEDIA_METADATA_READY | 2.201 ms |
| MPV_LOADFILE_SENT | 42.987 ms |
| MPV_FILE_LOADED | 262.027 ms |
| MPV_FIRST_FRAME | 720.369 ms |
| MPV_FIRST_AUDIO | 873.864 ms |
| MEDIA_CLOCK_READY | 873.962 ms |
| WAVEFORM_REQUESTED | 265.708 ms |
| WAVEFORM_CACHE_LOOKUP | 267.396 ms |
| WAVEFORM_DECODE_START | 369.133 ms |
| WAVEFORM_FIRST_TILE_READY | 507.826 ms |
| WAVEFORM_VISIBLE | 515.787 ms |
| WAVEFORM_COMPLETE | 221,046.166 ms (trace; after the audit's 180 s refinement wait) |

THUMBNAIL_START/END: not recorded in this audit; project-open thumbnail requests were disabled.  
FFPROBE_START/END: not recorded for this already-hydrated project; metadata was loaded from project state.  
BACKGROUND_MEDIA_SCAN_START/END: not recorded.

Startup bottleneck: first frame/audio and waveform visibility are sub-second. The observed long operation is the full-file waveform refinement: one active ffmpeg remained present during the startup observation and completion arrived at 221.046 s. In the first 30 s, sampled process CPU peaked at 63.6%, disk reads at 18.95 MB/s, active ffmpeg was 1, active Python workers were 2, and Qt heartbeat gaps ranged from 0.479 to 624.329 ms. mpv dropped-frame/cache properties were unavailable (`null`) in this build, so no stronger dropped-frame claim is made.

## 2H seek

All five targets used the intended 2h06m FLV and produced native mpv screenshots. Times below are real-widget automation; `settled` means the outer audit reached the target, not that every inner quality gate passed.

| Target | First frame signal | First audio evidence | A/V offset | Audit elapsed | Result |
|---|---:|---:|---:|---:|---|
| 00:30 | 61.8 ms | observed PTS 30,121.990 ms | +9.010 ms | 1,100.5 ms | pass |
| 10:00 | 237.1 ms | observed PTS 600,111.990 ms | +2.010 ms | 3,386.2 ms | pass |
| 30:00 | 240.1 ms | observed PTS 1,800,068.994 ms | +45.006 ms | 4,142.3 ms | pass |
| 1:00:00 | 161.4 ms | no audio PTS within live window | not measurable | 4,619.2 ms | failed audio/inner visual-settlement gate |
| 1:50:00 | 159.8 ms | no audio PTS within live window; `mpv_seeking=true` at capture | not measurable | 4,912.6 ms | failed audio/inner visual-settlement gate |

The packaged result also records `all_seeks_settled=true`, target mapping within 150 ms, and screenshots for all five seeks, but `all_audio_pts_observed=false` and `all_av_offsets_under_150ms_when_observed=false`; therefore the overall audit is correctly `accepted=false`.

## Packaged provenance and verification

Package: `tmp\p9a-r7\dist-final\2ByteASR\2ByteASR.exe`  
Git SHA: `a52020134bdbd54a86c00e320137e4f285c98a8a`  
Source SHA-256: `f1afa96f106b48bdf0f88a04f312e304d580a376323f55cd61683e44fa8883b0`  
Build time: `2026-08-31T07:19:52Z`; source files: `333`; frozen runtime: `true`.  
Packaged fingerprint: `P9A_R7_REAL_ASR_WORKERS_PRESENT=true` (workers present at package root and `workers\`).

PACKAGED VERIFIED: NO — the fresh frozen EXE and trace are verified, but the R7 acceptance gates are false for missing late-seek audio PTS and bounded waveform-completion capture.  
REAL MODEL VERIFIED: PARTIAL — real MOSS/FireRed/Qwen inference and five three-source reconciliation rows are proven; the complete production task report was not regenerated from this exact run.  
USER VERIFIED: NOT VERIFIED
