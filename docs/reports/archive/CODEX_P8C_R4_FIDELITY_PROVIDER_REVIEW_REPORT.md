# P8C-R4 Fidelity / Provider / Review Report

DIAGNOSTIC FRAME LEAK ROOT CAUSE: The historical `TWOBYTEASR_R31_STROKE_PROBE` diagnostic preview could travel through the generic Fidelity publication path. Before R4, that boundary did not require `job_kind == production`, so a probe result could reach `_publish_advanced_frame` and call `set_visual`. The current source has no active production call site that injects the former TEMP A/B caption, and the historical `job_id` was not persisted in the available logs.
TEMP A/B REMOVED FROM PRODUCTION: YES

FIDELITY IDENTITY GATE: YES
STROKE STABLE 30S: NO (not verified in this turn; the available runtime probe is 10 seconds)
FIDELITY FOREGROUND SAFE: YES (implementation gate; packaged human operation remains unverified)

AI DESIGN HTTP REQUEST: YES
AI DESIGN HTTP STATUS: 200 (two existing packaged/user-flow requests; this turn's offscreen reproduction stopped before HTTP)
AI DESIGN PARSE: YES (the existing 200 trace reached parsing; the offscreen reproduction did not)
AI DESIGN SCHEMA: NO (no accepted final payload; the persisted trace does not distinguish final SCHEMA from QUALITY_VALIDATOR failure)
AI DESIGN REPAIR: YES (one repair request was attempted and did not produce an accepted payload)
REAL PROVIDER A/B/C: NO
LOCAL FALLBACK USED: YES

NORMALIZED TEXT AGREEMENT: YES
BOUNDARY-ONLY FILTER: YES
SPEAKER-ONLY CLASSIFIER: YES
AI REVIEW TRIAGE: YES

SPACE PAUSE: YES
E PAUSES BEFORE EDIT: YES

RECOGNITION PROGRESS THEMED: YES

ASR RUNTIME REGRESSION: NO (no regression observed in the focused suites; no new packaged human run was performed)

USER VERIFIED: NOT VERIFIED
P8C COMPLETE: NO
READY FOR P9: NO

## Scope and Evidence

This report closes the code and automated-test portion of P8C-R4 only. It does not promote QTest, headed automation, screenshots, packaged artifacts, or logs into human acceptance. The worktree remains dirty by design. Runtime/environment discovery, MOSS packaging and model paths, audio architecture, Provider Profile infrastructure, secret storage, export, V2 tracks, and P9 were left outside this phase.

## 1. Diagnostic Frame Isolation

The only remaining stroke probe is `twobyteasr/r31_stroke_probe.py`. It is opt-in through `TWOBYTEASR_R31_STROKE_PROBE=1`, samples the selected real cue, and does not inject a TEMP A/B caption. Current source/renderer asset scans find no `TEMP A/B`, `reverted probe`, or equivalent diagnostic caption payload in the normal production path.

R4 makes the former crossing impossible at the publication boundary:

- Renderer jobs have closed kinds: `production`, `diagnostic`, `thumbnail`, and `card_preview`.
- Every job carries `job_id`, `job_kind`, `cue_id`, `project_id`, `appearance_generation`, `snapshot_hash`, `graph_hash`, and `requested_at`.
- Probe jobs are `diagnostic`, use a diagnostic batch group, and take a background resource lease.
- `_publish_advanced_frame` requires a production job and matching cue/project/generation/snapshot/graph identity. Any mismatch emits `FIDELITY_IDENTITY_DROP` and leaves LIVE visible.
- Node queue replacement is latest-wins for the same production scope; queued and active stale work is rejected or cancelled before publication.

Therefore the answer to “which job put TEMP A/B into the production foreground?” is: the historical R31 diagnostic/probe render, accepted by the old generic Fidelity foreground publisher. The exact old job instance cannot be named from current logs because its identity was not recorded. Under R4, a diagnostic result cannot call the foreground takeover path.

## 2. Fidelity and Stroke

The R3.1 parity gate compared sampled stroke-color pixels. That was necessary for a transparent/dropped stroke, but insufficient for a wrong frame: a stale or contaminated bitmap could still contain enough matching dark pixels, and the old publication path had no complete job identity or geometry gate. This is why “stroke parity passed” did not prove that the frame belonged to the current production cue.

R4 keeps LIVE as the correctness fallback. Before takeover, the frame now passes both stroke parity and geometry checks: alpha occupancy, foreground bounding box, coverage, occupancy, relative area/center, and fill-pixel checks. A failed parity or geometry check emits `FIDELITY_STROKE_PARITY_DROP` or `FIDELITY_GEOMETRY_DROP`; it does not clear LIVE or display the failed Fidelity frame. TrustedSubtitle retains the single renderer-boundary ARGB-to-CSS conversion.

The available real probe evidence is 10 seconds, not the requested 30-second human flow. It therefore cannot support `STROKE STABLE 30S: YES`. The required person-operated sequence (stroke 4/10/20, play, pause, seek, cue change, return, and 30-second observation) remains open.

## 3. DeepSeek Provider Evidence

The current invocation log contains two credential-backed `studio_visual_design` requests:

| UTC timestamp | model | auth | HTTP |
| --- | --- | --- | --- |
| 2026-08-29 05:19:30 | `deepseek-v4-flash` | Windows DPAPI | 200 |
| 2026-08-29 05:19:45 | `deepseek-v4-flash` | Windows DPAPI | 200 |

The Studio trace for the corresponding attempt reached:

```text
GENERATING -> PARSING -> VALIDATING -> REPAIRING
-> GENERATING -> PARSING -> VALIDATING -> FAILED
-> BUILDING_LIVE -> RENDERING_FIDELITY -> COMPLETE
```

This proves authentication/transport/model selection reached HTTP 200 and response parsing. It does not prove a valid A/B/C Provider result. One repair pass was attempted; the final validation still failed and the application recorded `FINAL=LOCAL_FALLBACK`. Existing invocation logs retain HTTP metadata but not the validation error details, so the exact final split between `SCHEMA` and `QUALITY_VALIDATOR` is not recoverable. `tmp_aidesign_result.json` is empty. No real Provider A/B/C pass is claimed.

The fresh offscreen request run in this turn resolved the provider as unavailable before transport (`failure_stage=HTTP`, category `unavailable`, `AUTH/HTTP=NOT_RUN`, `FINAL=LOCAL_FALLBACK`). It therefore produced no new HTTP record and no parse/repair evidence. This is separate diagnostic evidence from the two recent user-flow records and is not treated as a Provider success or as a model/schema diagnosis.

The implementation now reports the actual category when it is available: connection/authentication, model availability, response parsing, schema completeness, quality validation, repair, or final fallback. Structured output degrades by capability (`STRICT_JSON_SCHEMA`, `JSON_MODE`, then text JSON), with at most one schema-repair request.

## 4. Review Intelligence

The previous false conflict compared hypotheses as exact cue lists, so `你 | 瞅他还能换衣服的` and `你瞅他还能换衣服的` differed even though their normalized lexical streams were equal. `ReviewEvidenceAggregator` now concatenates and normalizes model streams before comparing them, while keeping boundaries, speakers, and timing as separate dimensions.

- `LEXICAL`: normalized text differs; edit distance, phonetic similarity, model majority, acoustic confidence, and context consistency contribute to risk. Deterministic lexical disagreement requires human review.
- `BOUNDARY`: normalized text agrees but segmentation differs. It is automatically accepted unless word-internal or semantically damaging, materially overlapping, implausibly short/long, or contradicted by timing evidence.
- `SPEAKER`: text and timing agree but speaker candidates differ. The UI shows one text block plus speaker candidates, not duplicate text cards.
- `TIMING`: text agrees but time ranges differ. Deltas up to 150 ms are merged as non-text differences; materially larger differences become timing risk.

`ReviewTriageAI` runs after deterministic aggregation on a compact batch, never receives the whole video, and only decides whether a candidate merits human attention. It returns `KEEP_AUTO`, `NEEDS_HUMAN`, `LIKELY_BOUNDARY_ONLY`, or `LIKELY_SPEAKER_ONLY`. Provider failure returns deterministic decisions with `AI预审未运行`; it cannot downgrade a deterministic lexical conflict or override normalized lexical agreement.

## 5. Interaction and Theme

Space is a playback toggle; a second press while the review context is active pauses it, so rapid double-press ends paused rather than starting a second preview. `E` pauses first, then enters the editor and focuses the selected text. Review editing retains the candidate/cue lock through commit or cancel.

Recognition progress surfaces use active `ThemeDefinition` tokens through the rethemed application stylesheet. The 0%, intermediate, 100%, failed, and cancelled states use semantic accent/surface/status colors rather than fixed warm literals.

## Validation

- `tests/test_p8c_r4_review.py`: 6 passed
- `tests/test_p8c_r31_human_path.py`: 9 passed
- `tests/test_studio_render_queue.py`: 3 passed
- `tests/test_p73c_runtime_stability.py`: 18 passed
- `tests/test_studio_render.py`: 11 passed
- `tests/test_studio_mpv.py`: 20 passed
- `tests/test_studio_secondary_theme.py`: 6 passed
- `tests/test_studio_review.py`: 6 passed, 1 deprecation warning
- `tests/test_studio_ai.py`: 1 passed
- Combined focused total: 80 passed
- Python compilation, `node --check renderer/service.mjs`, and `git diff --check` passed in the completed R4 work.

## Known Baseline Failure

`tests/test_studio_ui.py::test_style_position_and_common_color_survive_save_and_compile` remains outside R4. It fails because the existing ASS compile path omits `\\pos(730,880)` after save. No R4 change touched that behavior.
