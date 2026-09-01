# P8C-R6 HUMAN RUNTIME CLOSURE

Repository: `C:\Users\12\Desktop\2ByteASR`  
Branch: `feature/subtitle-studio`  
P9: not entered

## Audio Clock

- AUDIO CLOCK ROOT CAUSE: The old packaged path allowed an audio-only project to retain the mpv/video presentation path. Audio output could continue while the project playhead stopped when the video observer reached idle/EOF. The R6 path makes `AudioEngine` the sole external `ProjectClock` owner for audio-only media and keeps that owner alive until stop, close, or source replacement.
- AUDIO PLAYHEAD 60S: **AUTOMATED PASS**. The new packaged EXE produced 601 samples at 100 ms intervals; project clock owner remained `audio_engine`, playhead and timeline cursor advanced, and the position observer and clock timer stayed alive.
- AUDIO SUBTITLE ACTIVATION: **AUTOMATED PASS**. Active cues are queried from the same `ProjectClock`, with `audio_only_subtitle_promotion=true` and `advanced_live` foreground ownership in the packaged trace.
- AUDIO REVIEW: **AUTOMATED PASS** for the first 20 cues, including cue transitions and `CACHE_*`/`LIVE_READY` publication.
- AUDIO SEEK: 01:00 and 05:00 **PASS**. 15:00 is **NOT APPLICABLE / FAILING INPUT GATE** because the real source `8月29日.MP3` is 875233 ms (14:35.233), so a valid 15:00 seek cannot be asserted.

Evidence: `tmp/p8c-r6-audio/20260829-190134/r6-audio-summary.json` (`PACKAGED QT REAL-WIDGET AUTOMATION`, `real_user_click=false`).

## Provider State

- PROVIDER STATE DIVERGENCE ROOT CAUSE: The persisted profile contained a cross-provider DeepSeek model (`gemini-3.7-flash-high`). Profile resolution now heals that value against the shared service catalog; Studio and Home use the same resolved profile/catalog instead of an AI Design-local list.
- HOME/STUDIO PROVIDER REGISTRY UNIFIED: **AUTOMATED PASS** by current settings/catalog inspection and focused tests.
- DEEPSEEK HOME MODEL: `deepseek-v4-flash`
- DEEPSEEK STUDIO MODEL: `deepseek-v4-flash`
- DEEPSEEK MODEL LIST: `deepseek-v4-flash`, `deepseek-chat`, `deepseek-reasoner` (shared catalog; v4-flash is the resolved default).
- ANTIGRAVITY HOME MODEL: `gemini-3.7-flash-high`
- ANTIGRAVITY STUDIO MODEL: `gemini-3.7-flash-high`
- ANTIGRAVITY MODEL LIST: `gemini-3.7-flash-high` (shared catalog; CLI validation also reported the available Antigravity model set).

### Real Generate

- DEEPSEEK GENERATE HTTP/CLI: HTTP 200; parse passed.
- DEEPSEEK GENERATE FINAL: **EXACT_FAIL_STAGE=SCHEMA**, repair attempted and failed, then `LOCAL_FALLBACK`. The trace records `provider_id=deepseek`, `model=deepseek-v4-flash`, `transport=openai_compatible`.
- ANTIGRAVITY GENERATE HTTP/CLI: CLI validation/authentication READY; the full Studio Generate request timed out before a response.
- ANTIGRAVITY GENERATE FINAL: **EXACT_FAIL_STAGE=HTTP**, `provider_error_category=timeout`, then `LOCAL_FALLBACK`. The trace records `provider_id=google_antigravity`, `model=gemini-3.7-flash-high`, `transport=antigravity_cli`.

These are precise failure stages, not a generic “Provider failed” label. Neither provider produced a valid applied A/B/C design in the captured real request, so the provider human gate remains open.

## Review Audit

Current project: `C:\Users\12\AppData\Local\2ByteASR\Projects\8月29日\8月29日.2byteproj`  
Audit: `C:\Users\12\AppData\Local\2ByteASR\logs\review_risk_audit.json`

- REVIEW REAL PROJECT TOTAL: **330**
- AUTO_ACCEPT: **329**
- SUGGEST_CONFIRM: **0**
- NEEDS_REVIEW: **1**
- DUPLICATE TEXT REVIEW CARDS: **0**
- AI triage candidate count: **0** (obvious accepts are filtered before triage)

Risk dimensions: `LEXICAL=0`, `BOUNDARY=1`, `SPEAKER=0`, `TIMING=1`, `MIXED=1`. The only escalated cue is cue 300: 383 ms duration and 28.7 Chinese characters/sec. The previous 296/34 distribution was contaminated by neighboring evidence concatenation, duplicate model fields, and placeholder MOSS confidence being treated as acoustic confidence. Current evidence selection uses explicit refs, meaningful overlap, cue-text containment, and ignores placeholder confidence as a real low-confidence signal.

Top five current escalation reasons:

1. `短时间文字过多`: 1 (0.3%)
2. `阅读速度过快 28.7 字/秒`: 1 (0.3%)
3. `时长过短`: 1 (0.3%)

## Build Provenance

- Old EXE captured before rebuild: `dist\2ByteASR\2ByteASR.exe`, file version `0.2.0.0`, size 7956382 bytes, build git SHA `a52020134bdbd54a86c00e320137e4f285c98a8a`, source SHA `a2419263cf2f271e8edac65a3558f6772a1a2beac7018c6d062221eb4c062d87`, build time `2026-08-29T06:11:43Z`.
- New packaged EXE: `dist\2ByteASR\2ByteASR.exe`, build metadata matches `build\2byteasr_build.json`: git SHA `a52020134bdbd54a86c00e320137e4f285c98a8a`, source SHA `6d533f4bf531be38c344d3addfb426b3438cec1ea007f6666449735fb8b90e52`, dirty `true`, source file count `309`, build time `2026-08-29T10:59:09Z`.

## Completion

P8C COMPLETE: **NO**  
READY FOR P9: **NO**  
USER VERIFIED: **NOT VERIFIED**

### Root-cause answers

1. Audio had sound but the playhead stopped because the old audio-only path still depended on the mpv/video presentation observer; when that path went idle/EOF, it stopped the project clock while the audio device continued.
2. After reopening, the playhead could move but subtitles were absent because cue activation was still gated by the video-frame route. R6 activates cues from `ProjectClock` and promotes the audio-only LIVE renderer.
3. Home had v4-flash while Studio did not because the persisted profile/model state was cross-provider and AI Design exposed a divergent local catalog. Shared profile resolution now heals and supplies the same DeepSeek catalog.
4. Antigravity Home was READY because the CLI session/auth probe succeeded; Studio Generate used the same provider identity but the full request timed out at HTTP before model/parse, so local fallback was correct.
5. The old 296 suggestions were not a trustworthy project-wide rule result. They were inflated by unrelated neighboring evidence, duplicated `text`/`moss_text` rows, and placeholder MOSS confidence. On the real current 330-cue project, deterministic evidence now yields 329 obvious accepts and one genuine timing/boundary review item.

