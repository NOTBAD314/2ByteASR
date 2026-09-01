# P7.1A Runtime State Foundation — Completion Report

Date: 2026-08-25  
Branch: `feature/subtitle-studio`  
Evidence class: source + automated tests + automated headed Windows/Qt/mpv harness. No human click acceptance was performed.

## Outcome

P7.1A is implemented. Studio now owns one project-lifetime runtime state, commits mutations through typed transactions, propagates immutable scoped deltas, and serializes `edit_sequence` only at explicit persistence boundaries. The requested read-path and one-commit hard gates pass.

P7.1B readiness: **READY WITH ISSUES**. The runtime/state boundary is ready. Before treating later latency work as accepted, retain the low-frequency compatibility adapters listed below and address the settled text-edit/preview latency exposed by the broad legacy profiler. Human click acceptance is still not verified.

## A. Architecture

### Runtime and ownership

- `ProjectStateRuntime` is attached to the `SubtitleProject` for the project/session lifetime. It owns revision, commit count, current selection, bounded delta history, cue lookup, visible/active cue indexes, subscribers, and the canonical sequence runtime reference.
- `EditSequenceRuntime` owns the canonical `EditSequence` plus segment/candidate/marker indexes. `sequence_of(project)` returns this object directly; it does not parse, validate, serialize, or store.
- `SequenceState` and `SegmentState` are frozen snapshots used at transaction boundaries. `StateDelta` is frozen and contains action ID, typed dirty domains, affected cue IDs, sequence IDs/ranges, selection before/after, revision, and optional sequence before/after snapshots.

### Transaction flow

```text
QUndoCommand / controller action
  -> StateTransaction (nested calls join one root transaction)
  -> capture only relevant sequence/cue/style/metadata state
  -> mutate canonical runtime/project objects
  -> validate relevant state once
  -> commit one revision and one immutable StateDelta
  -> typed consumers update only interested UI/runtime domains
  -> queue autosave only when AUTOSAVE is dirty
```

- An exception or commit-time validation failure rolls back the captured sequence and scoped project state.
- Subscriber exceptions do not corrupt the committed state; they are recorded in `subscriber_errors` and surfaced as warnings.
- Nested transactions merge dirty domains and affected IDs into one root commit.

### DirtyDomain

The typed flags are: `PROJECT_METADATA`, `SEQUENCE_STRUCTURE`, `CUE_MODEL`, `CUE_CONTENT`, `CUE_TIMING`, `CUE_SELECTION`, `CUE_STYLE`, `TIMELINE_INDEX`, `TIMELINE_PIXELS`, `NATIVE_SUBTITLE`, `ADVANCED_PREVIEW`, `TRANSFORM`, `QC`, `CLIP_STATUS`, and `AUTOSAVE`.

The cue model, timeline, style inspector, native/advanced renderer, Transform, QC, Clip Assistant, and autosave consumer each react only to their relevant flags. Selection does not persist, autosave, validate the sequence, reset the cue model, or reindex the timeline. Playhead lookup is read-only and uses the active-cue index.

### Persistence boundary

```text
runtime sequence
  -> validate at save/autosave/snapshot boundary
  -> serialize to the existing project.edit_sequence mapping
  -> existing atomic project save/autosave path
```

- Legal boundaries are explicit save, autosave snapshot, close/save flows, and load/migration normalization.
- `SubtitleProject.to_dict()` is an explicit runtime-to-schema boundary.
- Direct external assignment to `project.edit_sequence` invalidates the runtime so compatibility/recovery code can replace persisted state safely.
- A first save and old payloads without an edit sequence materialize the legacy full-source identity sequence with the video track locked. The existing project schema and migration behavior remain intact.

### Undo/Redo

- Existing `QUndoStack` ownership and command semantics are preserved.
- Structural commands retain scoped before/after sequence and cue state, not full project JSON.
- Redo and Undo each execute one transaction, one validation pass for the relevant sequence state, one delta, and one logical autosave request.
- Selection restoration, split/merge cue identity, style scope, playhead/viewport preservation, and native mpv ownership remain covered by tests/headed harnesses.

## B. Files changed

- `twobyteasr/studio_runtime_state.py`: new runtime, transaction, rollback, frozen snapshots/deltas, dirty domains, cue indexes, and subscription boundary.
- `twobyteasr/studio_edit_sequence.py`: canonical `EditSequenceRuntime`, cheap getters/indexes, explicit persistence API, legacy identity migration compatibility.
- `twobyteasr/studio_project.py`: explicit persistence in project snapshots/save/autosave and runtime invalidation for direct schema replacement.
- `twobyteasr/studio_session.py`: project/session runtime reference.
- `twobyteasr/studio_edit_commands.py`: structural sequence/cue commands migrated to one transaction without high-frequency stores.
- `twobyteasr/studio_commands.py`: text, translation, timing, batch, replace/split/merge/delete, and presentation/style commands migrated to scoped transactions.
- `twobyteasr/studio_cue_controller.py`: selection transaction, delta consumer routing, scoped compatibility commits, and removal of duplicate inspector reload.
- `twobyteasr/studio_ui.py`: runtime subscribe/unsubscribe, typed sequence/media/marker/danmaku commits, indexed playhead lookup, scoped sequence UI transition, and horizontal time-range marquee compatibility.
- `twobyteasr/studio_project_controller.py`: project assignment binds/unbinds the runtime subscriber.
- `twobyteasr/studio_style_controller.py`: keeps outline/background/stroke recipe fields consistent after Gradient + Stroke edits without starting a renderer redesign.
- `scripts/profile_gui_performance.py`: repaired the stale private `_inline_editor` harness path; public command path is used and schema is v3.
- `tests/test_p71_runtime_state.py`: P7.1A hard-gate, rollback, persistence, migration, selection, text, and Razor/Undo/Redo regressions.
- `tmp/p7-audit/profile_actions.py`: ignored public-action driver extended with exact watched-call counts while keeping normal timing separate from instrumentation.

The checkout was already heavily dirty. No reset, checkout, clean, stash, bulk format, or unrelated rollback was performed.

## C. Migrated paths

- Structural: Razor, Q/W ripple trim, video delete/restore/generate, cue add/delete/split/merge/replace, timing drag/resize, marker and clip-candidate mutations.
- Undo/Redo: migrated cue, sequence, timing, text, batch, and presentation commands commit through the same transaction route.
- Selection: selected cue changes commit only `CUE_SELECTION`, `TIMELINE_PIXELS`, and `TRANSFORM` state.
- Style: preset, fill, stroke, gradient, font/layout presentation, selected/current/all scope commands use scoped presentation transactions.
- Timeline: sequence reads, duration reads, visible segment/cue lookup, active cue lookup, and reindex triggers use runtime indexes and dirty-domain routing.
- Project: save, autosave, reopen, recovery, direct persisted replacement, new/legacy identity migration, media ingest, media marks, and danmaku binding.
- Consumers: cue model, timeline, inspector, Native/Advanced preview, Transform, QC, Clip Assistant, and autosave receive typed deltas instead of unconditional full fan-out.

## D. Compatibility paths

The following low-frequency adapters remain intentionally:

- `StudioCueController.changed/model_changed/cue_changed`: adapters for older direct mutations and callers without a bound Studio subscriber. Migrated high-frequency commands suppress these callbacks when the runtime subscriber is present.
- `SpeakerStateCommand` and `speaker_structure_changed`: speaker metadata/reassignment still validates the broader project and enters the compatibility commit. This is low-frequency and is not used by Razor, drag, text, selection, or style paths.
- Media relink uses the broad project-changed adapter after the user chooses a replacement source. This is a low-frequency project metadata operation.
- `store_sequence()` remains as an explicit compatibility write boundary for fixture/setup scripts and external callers. No production high-frequency caller invokes it; current production search finds only its definition, while remaining calls are in tests/verification fixture preparation.

## E. Benchmark

Fixture and action sequence are identical before/after: real copied long Studio project, visible Windows Qt page, real media/mpv route. Values below are normal synchronous action-return timing, not `sys.setprofile` wall time.

| Action | Before ms | After ms | Delta ms | Delta |
|---|---:|---:|---:|---:|
| Razor | 18.748 | 9.976 | -8.772 | -46.8% |
| Drag cue | 18.471 | 6.863 | -11.608 | -62.8% |
| Undo | 16.296 | 8.487 | -7.809 | -47.9% |
| Redo | 15.828 | 7.755 | -8.073 | -51.0% |
| Select cue | 4.329 | 4.091 | -0.238 | -5.5% |
| Apply preset | 14.487 | 6.163 | -8.324 | -57.5% |
| Fill | 12.234 | 3.426 | -8.808 | -72.0% |
| Stroke after gradient | 16.684 | 6.940 | -9.744 | -58.4% |
| Gradient | 13.629 | 5.505 | -8.124 | -59.6% |
| Seek | 5.190 | 1.749 | -3.441 | -66.3% |
| Timeline first paint | 97.860 | 100.325 | +2.465 | +2.5% |

All measured high-frequency edit actions remain under the requested 50 ms normal-timing target. Timeline first paint is effectively flat/slightly slower in this run and is not presented as an improvement.

The repaired broad profiler completes successfully. Its timing includes two Qt event-loop pumps per sample and therefore queued renderer/autosave work; it is not mixed with the synchronous table above.

## F. Call-count evidence

### Exact counts available in the frozen baseline and final trace

| Instrumented trace | State | `sequence_of` | `from_dict` | `to_dict` | `EditSequence.validate` | `store_sequence` |
|---|---|---:|---:|---:|---:|---:|
| Seek | Before | 10 | 210 | 210 | 1,030 | 10 |
| Seek | After | 10 | 0 | 0 | 0 | 0 |
| Preset refresh | Before | N/C | 42 | 42 | 206 | N/C |
| Preset refresh | After | 9 | 0 | 0 | 0 | 0 |
| Razor | Before | 26 | 568 | 608 | 2,871 | 27 |
| Razor | After | 30 | 0 | 36 | 58 | 0 |

`N/C` means the original frozen driver retained only its top 25 functions and did not capture that low-count category. It is not treated as zero.

The final driver explicitly watches all requested propagation calls:

| Trace | full `changed` | timeline reindex | model reset | select cue | inspector reload | transaction commit |
|---|---:|---:|---:|---:|---:|---:|
| Seek | 0 | 0 | 0 | 0 | 0 | 0 |
| Preset refresh | 0 | 0 | 0 | 0 | 0 | 0 |
| Razor | 0 | 1 | 0 | 0 | 0 | 1 |

The final Razor trace settles the event loop long enough for one explicit autosave snapshot; its 36 `to_dict` and 58 validation calls are persistence work, not read-triggered work. The direct command hard-gate test proves Razor/Undo/Redo each have `from_dict=0`, `to_dict=0`, `store_sequence=0`, and exactly one relevant `EditSequence.validate` at commit.

Instrumented wall time is reported separately and is not compared to the normal callback table: Seek trace 425.141 -> 119.455 ms; Razor trace 1,037.034 -> 204.441 ms. Preset trace is event-loop/profile-noise dominated (93.462 -> 115.010 ms) even though all parse/serialize/validation/store counts fell to zero.

Artifacts and SHA-256:

- Before profile: `tmp/p71a/profile-before.json` — `F8C0525F206CA9C7FF12743AEA9E3E952A74BD82FCD4E536F334B5E8BD6E4777`
- Before interaction: `tmp/p71a/interaction-before.json` — `84F04F94E4264F9E7E9B806F9F04CFED60CF8F50967FC7D1BBBCC6FB275BDD0D`
- Final profile: `tmp/p7-audit/actions/profile-result.json` — `D3607740077780EBFF631C7D99D2B0A18D538AF8DF5E74473D08A5F48D8873D8`
- Final interaction: `tmp/p7-audit/actions/interaction-latency.json` — `FD3E1F1C06FED5618C3EDB13DA468A3C371674459309A69CEF52D533B52DBC13`
- Repaired broad profiler: `tmp/p71a/legacy-profiler-final.json` — `F82CA31B253A6EFE5E694F5D02C1A819D47A1B35F34284219B77D4F47C34B672`

Gradient + Stroke final evidence reports `binding_mismatch=false`.

## G. Regression verification

### Automated test matrix

Final scoped matrix: **PASS — 291 passed, 43 warnings, 0 failed**. After adding the final direct text-transaction hard gate, `tests/test_p71_runtime_state.py` was rerun: **PASS — 9 passed**. Warnings are existing PySide/Qt deprecation warnings.

| Area | Result | Evidence |
|---|---|---|
| Select cue | PASS | scoped selection transaction test + public action driver |
| Edit text | PASS | one scoped commit/no reindex test + command/controller/UI regression tests |
| Drag / resize | PASS | command/UI/P6.6/P6.8 tests and public action driver |
| Razor | PASS | direct call-count hard gate, public action driver, P6.7/P6.8 headed harness |
| Split / merge / delete | PASS | cue controller, command, UI, and P6.6 regressions |
| Undo / Redo | PASS | direct sequence transaction test, command/UI matrix, headed harness |
| Preset / fill / stroke / gradient | PASS | style tests, action driver; Gradient + Stroke mismatch is false |
| Style Undo/Redo and current/selected/all scopes | PASS | Studio style/controller/UI/P6.4-P6.8 tests |
| Timeline first paint / seek / playhead / scroll / zoom | PASS | public action driver + repaired broad profiler + timeline/UI tests |
| Long fixture / visible-range index | PASS | real long fixture driver and 10,000-cue tests |
| Save / close-reopen / autosave / recovery | PASS | P7.1A, project, controller, media and recovery tests |
| Existing project compatibility / migration fixture | PASS | first-save locked identity regression, direct schema invalidation, P6.5/P7.1 tests |
| Native subtitles | PASS | automated P6.8 headed result: Native route visible and transformed |
| Advanced route | PASS | automated P6.8 headed result: Advanced gradient canvas/compositor visible |
| Transform | PASS | automated P6.8 headed result: visible, 8 handles, non-window, drag/resize changed project state |
| Human click acceptance | NOT VERIFIED | no person performed the requested interactions in the formal app |

Automated headed artifacts:

- `tmp/p67-runtime/runtime-result.json` — no error; ordinary interaction p95 23.761 ms, max 30.539 ms, zero ordinary child spawns, no unexpected Transform/Advanced top levels. SHA-256 `B57BC769BD4B619BE1509B53334D201B4E9E7547319FEC3E93A84793549A938E`.
- `tmp/p68-runtime/runtime-result.json` — no error; `real_user_click=false`; Native, Advanced and Transform evidence captured with real mpv/compositor. SHA-256 `8581A1BBE0167639D73ABAF454256D934E838DC3261904ACCA072C8E8E4D3F7C`.

Additional checks:

- Python compilation of every touched runtime/controller/command/profiler/test module: PASS.
- `git diff --check` on tracked touched files: PASS (only an existing CRLF normalization warning for `studio_ui.py`).
- Branch: PASS — `feature/subtitle-studio`.
- Dirty worktree preservation: PASS — no destructive Git or bulk workspace operation was used.

## H. Known issues

1. Human click acceptance is **NOT VERIFIED**. The headed harness is formal automated evidence, not a substitute for a user physically clicking the app.
2. The repaired broad profiler includes queued work via two `QApplication.processEvents()` pumps. On the 10,000-cue synthetic fixture, settled text samples remain high (`subtitle_text_edit` p50 595.976 ms; public command `inline_edit` p50 584.813 ms). The direct P7.1A transaction is one scoped commit with no sequence persistence or timeline reindex, so this is remaining ASS/preview/autosave event-loop work rather than the removed read/serialization defect. It should be profiled as a later latency task, not hidden or solved by weakening validation.
3. The low-frequency speaker metadata and media-relink adapters still use broad compatibility commits. They are explicitly outside the migrated high-frequency path and should be typed when those workflows are next changed.
4. Only the 291-test P7.1A/Studio/render regression matrix was executed. The repository-wide 1,175 tests were collected but not all run in this phase.

## I. P7.1B readiness

**READY WITH ISSUES**

The Runtime/transaction/delta/persistence foundation is ready for P7.1B. Before declaring later end-user latency accepted:

- perform real-user click verification in the formal app;
- isolate and reduce the settled text/ASS/preview/autosave event-loop cost without moving persistence back into getters;
- keep the listed compatibility adapters bounded or migrate them when their workflows enter scope.

No P7.1B mpv actor/property-observe work, QML/Qt Quick migration, renderer rewrite, persistent Remotion service, provider architecture, or VisualDesignGraph migration was started.
