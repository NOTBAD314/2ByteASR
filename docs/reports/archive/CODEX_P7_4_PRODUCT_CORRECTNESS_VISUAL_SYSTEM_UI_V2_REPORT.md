# P7.4 - Product Correctness / Workflow / Visual System V2 / UI Redesign

Date: 2026-08-26

Checkout: `C:\Users\12\Desktop\2ByteASR`

Branch: `feature/subtitle-studio`

## Decision

```text
P7.4 PARTIAL / COMPLETE NOT DECLARED
FORMAL HEADED VERIFIED
USER VERIFIED: NOT VERIFIED
```

The implementation closes the principal data-safety, project-model, playback,
style-resolution, review, subtitle-export, provider-setup, preset/font, layered
visual, LIVE-motion, and UI defects in scope. It does not satisfy the P7.4
completion definition because at least one mandatory current gate is red and
several acceptance boundaries remain open:

1. The final production `quick_start.py` audit is `accepted=false`. Comic Burst
   first animated frame is `154.352 ms`, above the `<150 ms` complex-LIVE gate.
2. The broad shared-process suite is `245 passed, 1 failed`: the 10,000-cue
   Ctrl+A settled marker was `621.921 ms > 250 ms`. The exact test passes alone,
   so this is retained as strict-gate instability, not hidden by a wider limit.
3. Cold startup still contains an `8335.268 ms` event-loop gap. Warm lifecycle,
   close, and re-entry pass, but cold startup is not closed.
4. The older strict dense-style and drag/settlement tails remain incomplete.
   P7.1C recorded dense overview Stroke/Gradient/Shadow and zoom Preset/Shadow
   first feedback above `<50 ms`; no P7.4 result supersedes those measurements.
5. AI Style V4 schema and mocked-provider integration are verified, but a fresh
   real-provider A/B/C VisualDesignGraph response was not accepted in this run.
6. No person completed the required post-fix click/drag/edit/export/recovery
   workflow in the production GUI.

No `P7.4 COMPLETE` or ordinary-user acceptance claim is made.

## Evidence classes

| Class | Meaning |
| --- | --- |
| SOURCE VERIFIED | Production source and data contracts were inspected. |
| TEST VERIFIED | Automated focused or regression tests exercised the contract. |
| FORMAL HEADED VERIFIED | A headed production `MainWindow` / `quick_start.py` route produced runtime JSON, pixels, IPC, and process evidence. |
| REAL PROVIDER VERIFIED | A configured provider performed a real request. |
| USER VERIFIED | The user personally operated the final production GUI. This is not verified. |

The attached clipboard image supplied with the request is a video frame, not a
Subtitle Studio UI acceptance capture. It is not used as product evidence.

## Executive evidence

| Evidence | Result |
| --- | --- |
| Final full P7.4 audit | `tmp/p74/formal-quick-start-final-r41/runtime-result.json`: `accepted=false`; sole audit check failure is Comic first frame. |
| UI matrix | `tmp/p74/ui-matrix-final-r39/runtime-result.json`: 12/12 accepted across 1920x1080, 2560x1440, 3840x2160 and 125%, 150%, 175%, 200% DPI. |
| Close matrix | `tmp/p74/p73c-close-full-r40/runtime-result.json`: 12/12 passed; max visible response `45.796 ms`; max cleanup `1123.213 ms`; no residual child. |
| Seek matrix | `tmp/p74/p73c-seek-formal-r20/runtime-result.json`: 120 seconds without backstep; paused 30/30 and playing 30/30 settled. |
| Lifecycle | `tmp/p74/p73c-lifecycle-r21/runtime-result.json`: 20 iterations pass with one Studio/session/mpv actor and one stable mpv PID; cold startup gap remains `8335.268 ms`. |
| Provider | `tmp/p74/p73c-provider-smoke-r22/runtime-result.json`: configured Grok CLI returned exact `OK` in `5844 ms`, no retry/fallback, raw response not persisted. |
| Focused tests | P7.4-focused `56 passed`; export/theme/workflow `18 passed`; corrected regression subset `4 passed`. |
| Broad tests | `245 passed, 1 failed`; only shared-process 10k Ctrl+A settled marker `621.921 ms > 250 ms`; exact test passes independently. |
| TypeScript | `renderer\node_modules\.bin\tsc.cmd --noEmit -p renderer\tsconfig.json` passed. |
| Diff hygiene | `git diff --check` has no whitespace error; only existing CRLF-to-LF warnings in tracked files. |

## A. Data Safety

### Unified project replacement guard

`ProjectDirtyGuard` is the single Save / Don't Save / Cancel gate. It treats an
unclean undo stack or a recovered-autosave-pending project as dirty. Project
hub, new-project, open-project, close-project, application close, and any route
that replaces the active project call the guard; internal post-guard calls use
an explicit `skip_dirty_guard=True` rather than silently assigning a project.

Drag semantics are context dependent:

- a non-empty Studio adds media to the current project's Media Pool;
- a Timeline drop adds media and creates a clip on the selected video track;
- only an empty Studio may create a new project from dropped media.

This is SOURCE/TEST VERIFIED. A human has not repeated the original drag defect.

### Autosave and recovery

`AutosaveDeadline` combines short idle saving with a hard dirty-age deadline:

```text
due = min(last_edit + idle_delay, first_dirty + configured_interval)
```

Repeated edits update `last_edit` but never `first_dirty`. The deterministic
120-second test proves that edits every four seconds still become due at exactly
120 seconds. The headed audit accelerates the same contract to five seconds:

| Measurement | Result |
| --- | ---: |
| Continuous edit duration | `10315.503 ms` |
| First visible saving state | `5012.779 ms` |
| First atomic file | `5068.624 ms`, 10,970 bytes |
| Second generation | persisted and reopened |
| Visible states | unsaved, saving, autosaved timestamp, recovered pending |

The original two-minute setting therefore has a real maximum-unsaved-age
contract; it is not an endlessly restarted two-minute debounce. Recovery is
FORMAL HEADED VERIFIED using an atomic autosave and reopen simulation. An actual
OS crash initiated by the user remains part of manual acceptance.

## B. Multi-media Project

`SubtitleProject` now persists a real `media_pool` and ordered `video_tracks`.
`MediaAsset` owns stable `asset_id`, canonical source, fingerprint, duration,
video/audio metadata, proxy identity, and offline/relink state. `VideoClip`
references `asset_id` and carries timeline/source in/out values; clip identity
does not depend on an absolute path.

Video tracks support creation, rename, add/delete/move/trim clips, enabled/mute,
lock, and z-order. The Timeline has track headers and the Media Pool exposes
used/unused state, relink, and remove-unused operations. Legacy single-media
projects validate into one MediaAsset plus a V1 clip, then round-trip in the
current schema.

The production preview contract is intentionally limited and visible:

```text
topmost enabled online clip at playhead
fallback to primary/V1
overlapping video is not composited
```

The final headed run created two media assets and two tracks in one undo entry,
switched to a V2 clip, restored V1, saved/reopened two assets and two tracks,
and displayed `topmost enabled clip / overlapping video is not composited`.
This is real multi-track project data, not a claim of a full NLE compositor.

## C. Playback

The speed path reanchors `PlaybackClock` and the mpv actor at each rate change.
mpv runs with `--video-sync=audio` and `--audio-pitch-correction=yes`; the reset
matrix covers 2x, 1.5x, 0.5x, pause-reset, and rapid changes. All cases return
the actor and presentation snapshot to 1x. The final A/V sync absolute p95 is
`8 ms`, audio PTS and visible video progress continue, and mpv reports
`video-sync=audio`.

P7.3C seek was rerun rather than inferred from the speed property:

| Path | First frame p95 | Playable p95 | Settled |
| --- | ---: | ---: | ---: |
| Paused seek, 30 cases | `106.591 ms` | N/A | 30/30 |
| Playing seek, 30 cases | `116.583 ms` | `190.541 ms` | 30/30 |

Continuous playback ran 120 seconds without backstep. PlaybackClock remains the
sole continuous presentation writer.

## D. Style Resolution

### Root cause

The defect was a missing fact boundary: cue placement and cue appearance were
carried through overlapping style/presentation snapshots. A transform commit
could therefore replay the appearance captured before `Apply All`, restoring
the old font/fill/stroke when a cue was moved or resized. The wrong behavior was
not caused by the scope radio itself or only by preview refresh.

The repair establishes one resolution contract:

```text
ResolvedCueVisual = base style + speaker/base selection
                  + cue appearance_override
                  + cue transform
```

`StudioCue.appearance_override` and `StudioCue.transform` are separately
persisted and separately captured in immutable render revisions. Transform live
preview and commit carry position/scale/rotation/font-size transform fields only;
they cannot write fill, gradient, stroke, shadow, glow, panel, or motion back.

### Scope and undo

Current, Selected, and All resolve explicit cue IDs. Applying a preset to All is
one `SetCuesPresentationCommand`, one refresh domain update, and one undo entry.
Appearance preset application preserves cue transform by default.

The headed audit applied one style to all four cues, moved one cue from
`(900,850)` to `(930,820)`, retained identical appearance, then proved transform
Undo and Redo. Save/reopen is covered by project round-trip tests.

## E. Review Queue

Review now consumes actual QC evidence and emits typed `ReviewItem` records.
Supported reason codes are `LOW_CONFIDENCE`, `MODEL_DISAGREEMENT`,
`TERM_CONFLICT`, `SPEAKER_UNCERTAIN`, `TIMING_OVERLAP`, `TOO_LONG`,
`SEGMENTATION_ANOMALY`, `PUNCTUATION_ANOMALY`, `LOW_COVERAGE`, and
`MANUAL_RULE`. Unsupported evidence is not fabricated.

Severity is `MUST_REVIEW`, `SUGGEST_REVIEW`, or `INFO`. Duplicate QC findings
coalesce by reason while retaining the highest severity, labels, descriptions,
models, evidence text, and real confidence when present. The UI shows the typed
severity and reason, with evidence/model details in the item detail/tooltip.

The calibration fixture contains:

| Fixture | Expected / result |
| --- | --- |
| Known wrong `Bruce-si` disagreement, confidence 0.44 | MUST/SUGGEST and MODEL_DISAGREEMENT |
| Known correct `air punch`, three-model agreement, confidence 0.98 | confident / INFO |
| Ambiguous two-model disagreement, confidence 0.68 | MUST/SUGGEST |

This is SOURCE/TEST VERIFIED, not a real-project human calibration session. A
larger labeled corpus is still needed before claiming production precision and
recall beyond the fixed wrong/correct/ambiguous cases.

## F. Export

The embedded Export workspace lets the user independently select SRT, ASS, TXT,
and JSON and choose combined, per-speaker, or both. SRT-only output is possible
without starting video rendering.

Artifact generation is speaker aware:

- combined SRT keeps the complete timeline;
- per-speaker SRT emits one full-timeline file per speaker with Unicode-safe
  sanitized names;
- ASS `Dialogue` Actor/Name carries `speaker_id`; existing visual Style remains
  independent and is not overwritten to encode the speaker;
- TXT and JSON preserve Unicode and speaker identity.

Each artifact is reopened and verified for format, timestamp ordering, cue
count, speaker scope, and Unicode. Focused tests produced exactly combined plus
two per-speaker SRT files and round-tripped all four formats. The headed UI audit
proves all selectors and SRT-only state are reachable, but the artifact parser
verification is TEST VERIFIED rather than a user-driven headed export.

## G. Provider Setup UX

Provider adapters expose capability-based asynchronous model discovery. The
OpenAI-compatible adapter uses `/models` with cache/refresh; the CLI adapter uses
its provider status/model list. The worker supports loading, cancellation,
refresh, cached results, empty/error states, and the explicit unsupported copy:

```text
This provider does not support automatic model lists; enter a model ID manually.
```

The editable model combo opens when the text area is clicked, while preserving
typing and keyboard navigation. Provider, Account/Auth, Connection, Model, and
Capabilities are separate layout sections. API keys are hidden by default,
have an accessible reveal control, and are not put into telemetry/tooltips.

The final 175% DPI capture is 1052x503 logical pixels with no overlapping
sections. A real configured Grok CLI request returned exact `OK` in `5844 ms`
with zero retry and no fallback. That smoke verifies provider transport; it is
not a real AI Style V4 graph-generation acceptance.

## H. Preset / Font / Defaults

Built-in preset deletion is a user-level tombstone, not package deletion.
Hidden IDs persist across reload/upgrade and `Restore built-ins` clears them.
The flat preset library supports search, all/favorite/built-in/custom/AI filters,
favorite, rename, delete, restore, import, and export. The headed library has
six flat rows and no tree decoration or nested card structure.

`resolve_source_han_heavy()` checks real Windows/Qt aliases and styles, prefers
a Heavy face near weight 800, and returns an explicit bold fallback with a
reason when Source Han Heavy is absent. The test verifies that an available
`Source Han Sans SC / Heavy` wins. On this runtime machine Source Han Heavy is
not installed; the final preset resolves to `SimHei` as the explicit readable
fallback. It does not silently become Microsoft YaHei UI Regular.

The 2Byte default is white fill, black outline, readable shadow, and bottom
placement under resolution-aware scaling. Final mpv pixels contain 4,493 white
and 23,786 black pixels and are nonblank.

`FontFamilyDelegate` owns normal, hover, selected, disabled, and recent-badge
background/text pixels. The final popup has 162 rows, a visible scrollbar,
palette contrast `9.038:1`, and real dominant pixels matching the slate palette.
No font re-enumeration was introduced into hover/filter/theme changes.

## I. VisualDesignGraph

`VisualDesignGraph` V1 is a versioned renderer-neutral JSON graph with Text,
Panel, Decoration, Effect, and Motion layers. Validation rejects renderer code
keys such as `javascript`, `typescript`, `react`, `component`, `script`, and
`executable`. AI output is data, never executable renderer source.

Legacy `StyleRecipe` data compiles into a V1 graph and remains persisted for old
project compatibility. `CompiledLiveScene` compiles the graph once; per-frame
sampling changes only trusted parameters. Deterministic seeds drive Glitch and
Impact modulation, so preview and export do not depend on frame-time randomness.

Capability claims remain explicit:

| Feature | Native | LIVE | Fidelity | Export |
| --- | --- | --- | --- | --- |
| Solid | FULL | FULL | FULL | FULL |
| Gradient | NONE | FULL | FULL | FULL |
| Multi stroke | NONE | FULL | FULL | FULL |
| Shadow | LIMITED | FULL | FULL | FULL |
| Glow | NONE | FULL | FULL | FULL |
| Panel | LIMITED | FULL | FULL | FULL |
| Comic burst | NONE | FULL | NONE | NONE |
| Decorations | NONE | FULL | FULL | FULL |
| Glitch | NONE | FULL | LIMITED | LIMITED |
| Impact | NONE | FULL | LIMITED | LIMITED |
| Motion graph | NONE | FULL | NONE | NONE |

The table deliberately does not claim Fidelity/Export FULL for graph primitives
that are currently LIVE-only.

## J. AI Style V4

The AI request supplies cue text, speaker role, video resolution, safe area,
available fonts, capability manifest, project/style profile, and a frame/palette
only when the adapter declares vision capability. The response schema requires
exactly three complete V1 graphs and rejects variants that differ only by font,
color, or a renamed motion preset.

Golden graph fixtures are structurally distinct:

- Comic Burst: yellow/orange text, heavy black outline, `COMIC_BURST` panel,
  impact rays, halftone, `IMPACT`, panel burst scale, text impact, brief shake,
  stable hold, clean exit;
- Glitch: RGB offset, deterministic horizontal slice displacement, scanlines,
  flicker, readable hold, and clean exit;
- Clean and Streamer Gaming use different panel/decoration/effect/track graphs.

Local schema, compiler, golden, renderer, and mocked-provider integration tests
pass. The final mpv captures prove Comic and Glitch LIVE pixels. A current
credentialed provider was smoke-tested only for exact `OK`; no fresh real-model
A/B/C V1 graph response was accepted, so real-provider AI Style V4 remains
PARTIAL.

## K. LIVE Motion

Interactive motion uses the LIVE compositor. Fidelity remains a background
still/proof path and may replace LIVE only while paused or in static comparison.
The active cue samples `CompiledLiveScene` from PlaybackClock time; it does not
spawn Node/Chrome, serialize the project, perform disk PNG round-trips, compile
the full graph, or issue synchronous GUI-thread mpv IPC per frame.

Final production figures:

| Fixture | First frame | 60-frame interval p50 / p95 / max | Result |
| --- | ---: | ---: | --- |
| Comic Burst | `154.352 ms` | `20.902 / 27.562 / 31.662 ms` | **FAIL** first `<150 ms`; 30fps PASS |
| Glitch | `106.361 ms` | `14.662 / 32.099 / 36.147 ms` | PASS |

Both final compositions are nonblank; owners remain stable; Advanced LIVE is
visible while Advanced Fidelity is false. Native foreground is suppressed for
the Advanced cue. Advanced and Fidelity share mpv overlay ID `0`; Transform
chrome remains overlay ID `1`, preserving `mpv < Advanced < Transform`.

Because `154.352 ms` is outside the stated gate, it is not rounded down or
treated as noise. This single mandatory failure makes the final audit red.

## L. UI / Design System V2

P7.4 adds shared theme tokens/components rather than a one-shot global QSS
replacement. High-value migrated surfaces include the style scope selector,
font popup/delegate, preset library, provider setup, export workspace, shared
dialog surface, completion dialog, status/error/loading states, media pool, and
video-track headers.

The final slate UI matrix is 12/12 accepted across all required resolution/DPI
pairs. Actual physical pixels fit the target screen; popup backgrounds match the
palette; font states and recent badge render; Export activates independent
preview scrolling at constrained logical sizes; the summary never intersects
Queue/Start CTAs. MainWindow minimum size is `900x500`.

The completion dialog is one opaque 480x367 logical surface at 175% DPI with a
maximum width of 580, eliminating the transparent outer edge and oversized card.
The Export workspace has a compact CTA/result hierarchy and independently
scrollable settings/preview areas. Keyboard behavior is covered by focused tests,
but the broad-process 10k Ctrl+A settlement failure remains a performance risk.

Screenshots:

- `tmp/p74/formal-quick-start-final-r41/screenshots/preset-manager.png`
- `tmp/p74/formal-quick-start-final-r41/screenshots/font-popup.png`
- `tmp/p74/formal-quick-start-final-r41/screenshots/export-workspace.png`
- `tmp/p74/formal-quick-start-final-r41/screenshots/provider-setup.png`
- `tmp/p74/formal-quick-start-final-r41/screenshots/completion-dialog.png`
- `tmp/p74/formal-quick-start-final-r41/screenshots/default-subtitle-mpv.png`
- `tmp/p74/formal-quick-start-final-r41/screenshots/comic-burst-mpv-composite.png`
- `tmp/p74/formal-quick-start-final-r41/screenshots/glitch-mpv-composite.png`

## M. Regression

### P7.1-P7.3 contracts retained

- PlaybackClock remains the sole continuous position writer.
- Advanced foreground has one owner; overlay ID `0` is Advanced and ID `1` is
  Transform; Native + Advanced double foreground was not reintroduced.
- Action-phase synchronous GUI-thread mpv IPC is `0` in r41.
- P7.3C seek passes 60/60 ordinary cases plus rapid seek and 120-second monotonic
  playback.
- The final close matrix passes 12/12 with max visible response `45.796 ms`, max
  cleanup `1123.213 ms`, zero 500ms/1s close freeze, and zero residual child.
- Lifecycle passes 20 iterations with one Studio page/session/mpv actor and one
  stable mpv PID.
- Repository-local TypeScript validation passes.

### Retained failures and gaps

1. Broad shared-process Ctrl+A: settled `621.921 ms > 250 ms`; exact test passes
   alone. Threshold was not widened.
2. Cold startup: one `8335.268 ms` event-loop gap. Warm re-entry and close do not
   convert this cold number into PASS.
3. P7.1C strict dense style remains PARTIAL: overview Stroke `52.525 ms`,
   Gradient `51.623 ms`, Shadow `57.679 ms`; zoom Preset `64.847 ms`, Shadow
   `55.938 ms`, all above `<50 ms` first-feedback gate. Dense drag's first paint
   passed, but its older complete settlement tail and dense overview seek visual
   tail remain recorded risks.
4. `git diff --check` has only existing line-ending warnings. The heavily dirty
   worktree was preserved: no reset, stash, clean, checkout, bulk format, commit,
   or runtime-evidence deletion was performed.

## N. Manual acceptance

```text
FORMAL HEADED VERIFIED
USER VERIFIED: NOT VERIFIED
```

The headed audits drive the production Qt/MainWindow/mpv path, collect final
pixels, IPC state, process identity, and runtime timing. They are not a substitute
for the user personally performing the creator workflow.

Required manual sequence before any user-verified claim:

1. Open a real dirty Project A; drag a new video to Media Pool and Timeline;
   confirm Project A is not replaced and one Undo removes the add operation.
2. Exercise New/Open/Close/Exit with Save, Don't Save, and Cancel.
3. Keep editing for more than the configured two-minute interval, observe the
   saving/timestamp state, force-close, reopen, and confirm the latest text.
4. Add V2, trim/move clips, mute/lock/reorder tracks, save/reopen, and inspect the
   explicit topmost-only preview limitation.
5. Run 2x/1.5x/0.5x to 1x, pause/reset, rapid rate changes, and listen/watch sync.
6. Apply a preset to All; move/resize one cue; Undo/Redo; save/reopen; verify no
   old appearance returns.
7. Review known wrong/correct/ambiguous cues and inspect reason/evidence/model
   detail.
8. Export only SRT as combined and per-speaker; import the files into the target
   editor; inspect ASS Actor/Name.
9. Use CLI and URL/key providers; click the whole model field; refresh/cancel;
   verify unsupported manual fallback and secret reveal behavior.
10. Delete/restore a built-in preset, inspect Font states, play Comic/Glitch over
    real video, and close Studio while Renderer/Provider/autosave work is active.

## Completion-definition audit

Status meanings: PASS means the named contract has source/test or headed evidence;
PARTIAL means implementation exists but a required evidence or strict gate is
missing; FAIL means current measured evidence violates the named gate.

| # | Completion requirement | Status | Evidence / limitation |
| ---: | --- | --- | --- |
| 1 | Dragging new video never silently replaces unsaved project | PASS | Current-project drop semantics and dirty guard are SOURCE/TEST VERIFIED; user repeat pending. |
| 2 | DirtyGuard covers every project replacement | PASS | Unified new/open/hub/close/exit replacement gate; internal bypass is explicit post-guard only. |
| 3 | Configured autosave interval is real | PASS | 120s deterministic contract plus 5s accelerated headed atomic file at `5068.624 ms`. |
| 4 | Continuous editing cannot postpone autosave forever | PASS | Hard deadline uses first dirty time; 120s simulation and headed continuous edits pass. |
| 5 | Autosave state is visible | PASS | Unsaved/saving/autosaved/recovered states recorded in headed UI. |
| 6 | Crash/recovery passes | PASS | Atomic latest generation reopened with recovered-pending state; real-user OS kill pending. |
| 7 | Project supports MediaPool | PASS | Persisted MediaAsset pool, UI operations, and headed two-asset round-trip. |
| 8 | Multiple VideoTracks supported | PASS | Real V1/V2 data, track controls, clips, z-order, headed source switch. |
| 9 | Legacy single-video project migrates | PASS | Validation creates MediaAsset + V1 clip; round-trip test passes. |
| 10 | Save/reopen retains media and tracks | PASS | Headed two assets/two tracks round-trip. |
| 11 | Speed reset returns A/V to sync | PASS | Full reset matrix; A/V sync absolute p95 `8 ms`. |
| 12 | PlaybackClock/P7.3C seek does not regress | PASS | 120s no backstep; paused/playing 30/30 settle. |
| 13 | Apply All reaches every cue | PASS | Four/four headed cues share appearance. |
| 14 | Move/resize does not restore old appearance | PASS | Headed move keeps appearance; transform-only regression test. |
| 15 | Appearance and Transform fact sources are separate | PASS | Separate persisted fields, resolver, immutable revision fields, and command deltas. |
| 16 | Apply scope Undo/Redo is correct | PASS | Apply All is one logical command/undo; transform Undo/Redo headed pass. |
| 17 | Review reason is explainable | PASS | Typed reason, severity, real evidence and model fields in source/UI tests. |
| 18 | Obvious wrong fixture is captured | PASS | Known wrong disagreement enters MUST/SUGGEST with MODEL_DISAGREEMENT. |
| 19 | Obvious correct is not broadly false-positive | PASS | Known correct agreement is confident/INFO; only fixed small fixture, not corpus precision claim. |
| 20 | MUST/SUGGEST/INFO semantics are stable | PASS | Enum mapping, coalescing, severity ordering, and tests. |
| 21 | Can export only SRT | PASS | UI and artifact test generate SRT without other formats/video render. |
| 22 | Combined SRT supported | PASS | Generated, reopened, cue-count/timestamp/Unicode verified. |
| 23 | Per-speaker SRT supported | PASS | Unicode per-speaker files generated and verified. |
| 24 | ASS carries speaker identity | PASS | Dialogue Actor/Name contains speaker ID without replacing Style. |
| 25 | Export artifact round-trip passes | PASS | SRT/ASS/TXT/JSON parser verification passes in focused tests. |
| 26 | Auth/URL/key can asynchronously discover models | PASS | Adapter capability, worker/cache/refresh/cancel tests; real Grok transport separately passes. |
| 27 | Whole model selector is clickable | PASS | Text-area mouse event opens editable popup; keyboard path retained. |
| 28 | URL/Protocol/API key layout does not overlap | PASS | Sectioned provider UI and 12-case DPI matrix. |
| 29 | Unsupported discovery has manual fallback | PASS | Typed unsupported error and editable model ID test. |
| 30 | Built-in preset is user-deletable | PASS | Tombstone semantics and UI delete. |
| 31 | Hidden built-ins can be restored | PASS | Persist/reload/restore test. |
| 32 | Font popup is readable | PASS | 12-case real-pixel matrix; contrast `9.038:1`; required states. |
| 33 | Default resolves a real Source Han Heavy-like face | PASS WITH FALLBACK | Resolver prefers real Heavy when installed; current machine lacks it and explicitly uses bold `SimHei`. |
| 34 | Default white/black-outline/shadow visual passes | PASS | Nonblank final mpv capture with white and black pixels. |
| 35 | VisualDesignGraph V1 is implemented | PASS | Versioned validated graph and round-trip tests. |
| 36 | Legacy StyleRecipe migrates/compiles | PASS | Compatibility compiler and style round-trip tests. |
| 37 | AI cannot return executable renderer code | PASS | Forbidden-key validation and prompt/schema tests. |
| 38 | Comic Burst structure exists | PASS | Panel, rays, halftone, impact, motion tracks and final mpv pixels. |
| 39 | Glitch structure exists | PASS | RGB split/slices/scanlines/flicker, deterministic seed and final mpv pixels. |
| 40 | Panel/Decoration participate in MotionGraph | PASS | Independent layer cache/compositor and graph-track tests. |
| 41 | A/B/C are more than font/color variants | PARTIAL | Schema/mocked-provider tests enforce structural difference; no fresh real-provider V4 A/B/C acceptance. |
| 42 | Preview card animation no longer waits seconds | PASS | LIVE compile/play path; complex first frames `106.361-154.352 ms`, not Fidelity wait. |
| 43 | Video-layer animation uses LIVE | PASS | Headed owner is Advanced LIVE during motion. |
| 44 | Interactive frames do not cold-render Remotion | PASS | Compile-once parameter sampling; renderer PID unchanged and no per-frame helper starts. |
| 45 | Simple motion first frame `<100 ms` | PASS | Focused actual-render gate passes; complex fixtures are reported separately. |
| 46 | Complex LIVE first frame `<150 ms` | **FAIL** | Comic `154.352 ms`; Glitch `106.361 ms`. |
| 47 | 30fps interaction gate | PASS | Comic p95 `27.562 ms`; Glitch p95 `32.099 ms`, both `<40 ms`. |
| 48 | Fidelity does not interrupt LIVE | PASS | Ownership tests plus headed Advanced LIVE visible/Fidelity false during motion. |
| 49 | Completion dialog black edge fixed | PASS | One opaque surface; 480x367 logical, 175% DPI capture. |
| 50 | Completion result layout balanced | PASS | Compact max-width result/dialog components and export CTA/summary non-overlap tests. |
| 51 | Preset Manager unified | PASS | Flat searchable/filterable library and headed capture. |
| 52 | Provider Setup unified | PASS | Five sections, secret control, editable model and headed capture. |
| 53 | Font selector unified | PASS | Delegate owns all row states; persistent model/incremental filter retained. |
| 54 | Multi-resolution/DPI passes | PASS | 12/12 accepted at all required resolution/DPI pairs. |
| 55 | Keyboard shortcuts do not regress | PARTIAL | Functional focused tests pass; broad shared-process 10k Ctrl+A settled gate is unstable at `621.921 ms`. |
| 56 | P7.1 Razor/Undo/Redo has no obvious regression | PASS | Core retained profilers/focused regression pass; strict dense-style tails remain separately partial. |
| 57 | P7.2 long-media Timeline has no obvious regression | PASS | Retained long-media/timeline regression evidence and no action helper fan-out. |
| 58 | P7.3 visual owner does not regress | PASS | One foreground owner; overlay IDs `0/1`; Native suppressed for Advanced cue. |
| 59 | P7.3C seek/close/re-entry does not regress | PASS | Seek 60/60; close 12/12; lifecycle 20 iterations; cold startup gap remains open. |
| 60 | Action-phase GUI-thread synchronous mpv IPC is zero | PASS | r41 check is true. |

## Final label

```text
P7.4 PARTIAL / COMPLETE NOT DECLARED
FORMAL HEADED VERIFIED
USER VERIFIED: NOT VERIFIED
```

The next closure work is narrow and measurable: bring Comic first frame below
150 ms without weakening video/ownership correctness; reproduce and eliminate
the shared-process 10k Ctrl+A settlement instability; close the cold-start gap;
rerun the retained dense style/drag gates; accept one real-provider V4 A/B/C
response; then complete the ten-step human workflow above.
