AUTO GLOSSARY BINDING: YES
SOURCE REMOVE: YES

AUDIO-ONLY PLAYBACK/SEEK/REVIEW: NO

SUBTITLE TRUE VISIBILITY: NO
TRANSFORM BOX PARITY: YES
VIDEO TRACK REASSIGN: YES

SHADOW MODEL COMPLETE: YES
STROKE LIVE LATENCY: NOT MEASURED (<100 ms target)

SUBTITLE EXPORT DIALOG: YES
CHECKBOX INDICATOR FIXED: YES

ANTIGRAVITY AUTO PROBE: YES
DEEPSEEK AUTO PROBE: YES

ANTIGRAVITY REAL DESIGN: NO
DEEPSEEK REAL DESIGN: NO
LOCAL FALLBACK USED: YES

REVIEW TOTAL: 330 (requested target; no current 330-cue source artifact was available)
AUTO ACCEPT: NOT AVAILABLE FOR THE REQUESTED 330-CUE SOURCE
SUGGEST CONFIRM: NOT AVAILABLE FOR THE REQUESTED 330-CUE SOURCE
NEEDS REVIEW: NOT AVAILABLE FOR THE REQUESTED 330-CUE SOURCE

P8C COMPLETE: NO
READY FOR P9: NO
USER VERIFIED: NOT VERIFIED

## Scope

This report closes the code and focused-test portion of P8C R5 on `feature/subtitle-studio`. P9 was not entered. Existing unrelated dirty work remains untouched. The status fields above deliberately separate implementation evidence from the required packaged/runtime and human-operated evidence.

## Changes completed

- `ProviderOutputAdapter` now accepts semantic provider rows under `variants`, `proposals`, `designs`, and `directions`, including common wrapper keys, then compiles them into the renderer-neutral graph contract.
- AI Design traces now retain the second provider response as `repair_response` before local fallback is built. Trace persistence redacts secret-key fields and common raw Bearer/API-token patterns while retaining design content.
- Review risk audit now records bounded provider triage errors in `triage_errors`; deterministic evidence and lexical conflicts remain authoritative. The audit schema includes risk distribution, score histograms, final buckets, per-cue evidence, triage and reason.
- Derived style resolution preserves explicit position, alignment, margins and scale while using `base_preset_id` for appearance, restoring ASS/LIVE/Fidelity layout parity.
- Legacy scalar Shadow values are used as a UI fallback when a rich recipe has no shadow mapping. Rich Shadow fields remain canonical across LIVE, Fidelity normalization and Remotion consumers: `enabled`, `color`, `opacity`, offsets, blur and spread.
- Narrow Studio context tabs keep bounded labels and right-side elision without enabling scroll buttons in the established wide layout.
- Audio-only preview now resolves a `ProjectClock` owner from a standalone audio lane or a migrated audio component even when a legacy `V1` video clip remains disabled. Audio-only projects no longer expose a stale video master or misleading black video viewport.
- Subtitle-track visibility now participates in the ASS preview revision: hidden speaker cues are removed from Native ASS, advanced preview generation is revoked, and the selected Transform overlay is hidden. Showing the track recompiles and restores the eligible preview route.

## Focused evidence

Using `.venv-main\\Scripts\\python.exe` with `QT_QPA_PLATFORM=offscreen`:

- `tests/test_p8c_r5_closure.py`: **15 passed** (13 test functions; the semantic-alias case is parameterized). Covers semantic aliases, trace redaction/repair separation contract, review audit structure and bounded triage errors, glossary binding, linked A/V reassign and collision rejection, export dialog state, audio-only target/clock contract, legacy disabled-video audio ownership, hidden subtitle-track ASS suppression, and provider probe state.
- `tests/test_p8c_r4_review.py`: **6 passed**.
- `tests/test_studio_export.py`: **7 passed**.
- `tests/test_studio_ai.py`: **1 passed**.
- `tests/test_p8c_r2_state_audio_provider.py`: **20 passed**.
- `tests/test_p8a_clip_move.py`: **4 passed**.
- `tests/test_p8c_production_integration.py`: **4 passed**.
- `tests/test_p8c_audio_ownership.py`: **13 passed**.
- `tests/test_playback_clock.py`: **7 passed**.
- Combined focused command (`tests/test_p8c_r5_closure.py tests/test_studio_mpv.py tests/test_p8c_audio_ownership.py tests/test_playback_clock.py`): **55 passed**.
- The report's remaining focused modules were rerun one by one in the same environment: **77 passed** total (15 + 6 + 7 + 1 + 20 + 4 + 4 + 13 + 7), with no module failures.
- `tests/test_studio_ui.py -k "not p204_window_shortcuts_cross_non_editing_focus_and_preserve_text_space"`: **73 passed, 1 deselected**.
- Python `compileall`, `node --check renderer/service.mjs`, and `git diff --check`: passed.

The 330-cue audit test uses a three-cue synthetic fixture only to verify output shape, bucket rules, bounded middle-risk batching and error persistence. No real 330-cue project was present, so no 296/34 distribution is claimed and no production `review_risk_audit.json` is asserted.

## Evidence still required

1. A person must operate the real 20-minute audio-only flow: play, seek to 5:00 and 15:00, pause, review, Space and E, with audible output and a progressing playhead.
2. A person must hide and show a subtitle track while observing native ASS, LIVE/Fidelity, Transform and export-preview visibility. The implementation revokes advanced frames and increments visibility generation on hide, but this turn did not produce fresh headed show/recovery evidence.
3. Real packaged Antigravity and DeepSeek Design requests must each produce and apply a valid A/B/C response. The latest available R4 records prove DeepSeek HTTP 200 plus parse/repair activity, not a valid final design; local fallback remains correctly reported.
4. The actual 330-cue project must be supplied and audited before any `AUTO ACCEPT`, `SUGGEST CONFIRM`, or `NEEDS REVIEW` counts can be filled in.
5. Measure keydown-to-first-LIVE-paint for Stroke interaction. The implementation uses immediate LIVE updates and defers Fidelity, but no fresh `<100 ms` measurement was captured here.

## Known baseline limitation

The full `tests/test_studio_ui.py` run still has a process/crash-like termination around `test_p204_window_shortcuts_cross_non_editing_focus_and_preserve_text_space` in the offscreen Qt environment. The remaining 73-test run passes; this report does not reclassify that environment instability as a product acceptance pass.
