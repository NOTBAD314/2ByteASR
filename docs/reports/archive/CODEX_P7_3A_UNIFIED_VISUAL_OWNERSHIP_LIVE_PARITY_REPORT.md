# P7.3A Unified Visual Ownership + LIVE Renderer Parity Report

Date: 2026-08-26  
Branch: `feature/subtitle-studio`  
Scope: production implementation + formal headed visual/runtime regression verification  
Status: **P7.3A COMPLETE (FORMAL HEADED VERIFIED); USER VERIFIED: NOT VERIFIED**

## Executive summary

P7.3A replaces the previous "Native, LIVE, and Fidelity may all paint" behavior with one typed foreground-owner contract:

```text
Canonical Visual State
        -> Capability Router
        -> VisualOwnershipStateMachine
        -> NONE | NATIVE | ADVANCED_LIVE | ADVANCED_FIDELITY
        -> exactly zero or one foreground owner
```

The production path now suppresses every Advanced cue from the Native ASS snapshot as soon as its canonical route is Advanced. Seeking into an Advanced cue also revokes Native before the playhead command is posted. LIVE and Fidelity both replace mpv overlay ID `0`; they cannot coexist as two foreground overlays. Transform remains separate UI chrome on overlay ID `1` and is not counted as a foreground owner.

Fresh formal headed evidence passes Gradient, Shadow, Glow, and combined fixtures. The authoritative mpv acknowledgements for the first correct foreground are `61.730 ms`, `32.387 ms`, `49.170 ms`, and `56.470 ms`, respectively. Every first frame is in the correct Gradient family, Native is desired/observed false, and `foreground_owner_count == 1`.

Shadow and Glow are now implemented in the P7.2 LIVE compositor rather than appearing only after Fidelity. LIVE/Fidelity pixel checks find independent effect pixels and zero foreground-color corruption. Cue-list `Ctrl+A` is focus-scoped and range-selected; a 10,000-cue focused test passes the `<100 ms` gate. Deleting all selected cues is one `ReplaceCuesCommand`, one state transaction, and one Undo entry; Undo/Redo and reopen restore the full ordered cue set.

No P7.3B, QML, persistent Chromium, libmpv render API, C++ compositor, full VisualDesignGraph, or renderer-framework rewrite was started.

## Evidence classification

| Evidence | Classification | Result |
|---|---|---|
| Source and typed-contract inspection | SOURCE VERIFIED | PASS |
| Focused Python/Qt/renderer tests | TESTED | PASS, with documented unrelated baseline failures |
| `scripts/verify_p73a_visual_ownership.py` | FORMAL HEADED VERIFIED | PASS |
| P7.2 Gradient residency rerun | FORMAL HEADED VERIFIED | PASS |
| Transform `PrintWindow+Qt-overlay` rerun | FORMAL HEADED VERIFIED | PASS |
| Three production interaction profiler runs | FORMAL HEADED VERIFIED / MEASURED | Core gates PASS |
| User-operated mouse/keyboard session | USER VERIFIED | **NOT VERIFIED** |

Automated QTest, runtime IPC acknowledgement, app-owned screenshots, pixels, and headed process audits are not described as real-user clicks.

## A. Root causes

### A1. Double subtitle

The two complete glyph layers were:

```text
Native libass foreground
    +
Advanced foreground on overlay ID 0 (LIVE or Fidelity residency)
```

This was not LIVE + Fidelity. LIVE and Fidelity are two residency states for the same Advanced foreground transport. The repaired path uses the same overlay ID `0` and one owner state for both, so a Fidelity `overlay-add 0` replaces the LIVE `overlay-add 0`.

The prior contract intentionally kept a readable Native approximation while Advanced rendering was pending or failed. Advanced readiness then added its foreground without first removing the cue from the authoritative Native ASS track. That contract explains both a solid duplicate under Gradient and a persistent Native + Advanced double layer.

Proof after repair:

- Advanced cues are removed by `_ass_preview_snapshot()` / `_ass_render_revision()` according to `route_recipe(...)` before ASS compile.
- Runtime telemetry reports `native_cue_suppressed=true`, `native_desired=false`, `native_observed=false`, one owner, and Advanced overlay `0`.
- The compositor reports only overlays `[0, 1]`: foreground `0` plus non-foreground Transform `1`.
- LIVE and Fidelity both report foreground owner count `1` and overlay `0`; no second foreground overlay ID exists.

### A2. Pure-solid flash

The flash had the same ownership cause with a shorter overlap window. An Advanced cue remained in Native ASS, so libass could paint the solid approximation immediately after seek; only later did the LIVE or Fidelity foreground become ready.

The repair is route-driven, not timer-driven:

1. Determine the target cue and canonical route before posting seek.
2. If route is Advanced, post Native `sub-visibility=false` as foreground-priority work.
3. Keep the Advanced cue out of the Native ASS snapshot independent of preview readiness.
4. Prepare the correct LIVE image and commit `ADVANCED_LIVE` through the owner state machine.
5. Replace overlay `0` with current-generation Fidelity only after identity validation.

There is no debounce, delayed-hide timer, or temporary solid fallback. The final trace records the Native-false acknowledgement before overlay-0 acknowledgement. A short correct-family preparation interval is permitted; an incorrect Native frame is not.

### A3. Shadow appeared ineffective

The P7.1C canonical Shadow schema was still present and Fidelity/Export could consume it. The production defect was in the P7.2 LIVE path: it had become the immediate Advanced owner but did not provide the complete Shadow compositor/capability contract. Therefore the user's slider updated canonical data while the visible owner did not visibly implement the effect; Fidelity could make it appear only later.

The repair retains the existing canonical fields:

```text
enabled, color, opacity, offset_x, offset_y, blur, spread, strength
```

No second Shadow schema was introduced.

### A4. Glow appeared ineffective

Glow had the same renderer-boundary failure. UI/recipe data existed, but LIVE had no complete colored-halo compositing and routing did not treat Glow as a capability that Native lacks. The visible owner could therefore accept a setting and silently render no visible change.

The repair normalizes the current product controls into:

```text
enabled, color, opacity, radius/blur, intensity, spread, strength
```

`strength` remains the stable input when that is the only UI value; normalization derives radius/opacity/intensity without adding speculative controls.

## B. Visual Ownership

### B1. State model

`twobyteasr/visual_runtime.py` defines:

```text
VisualOwner.NONE
VisualOwner.NATIVE
VisualOwner.ADVANCED_LIVE
VisualOwner.ADVANCED_FIDELITY
```

`VisualOwnership` carries cue ID, snapshot hash, request key, monotonic revision, and commit time. Its `foreground_owner_count` is derived from the enum and can only be `0` or `1`; it is not reconstructed from unrelated booleans.

### B2. Transitions

```text
NONE -> NATIVE
  simple cue is active; libass owns foreground

NATIVE/NONE -> ADVANCED_LIVE
  canonical route is Advanced
  -> suppress cue from Native ASS
  -> prepare current LIVE snapshot
  -> Native false acknowledgement
  -> owner commit and overlay-add 0

ADVANCED_LIVE -> ADVANCED_FIDELITY
  validate current generation + cue + request key + snapshot identity
  -> owner commit
  -> overlay-add 0 replaces LIVE pixels

ADVANCED_FIDELITY -> ADVANCED_LIVE
  visual revision changes or interactive style drag invalidates Fidelity
  -> compile current LIVE snapshot
  -> owner commit
  -> overlay-add 0 replaces stale Fidelity pixels

ANY -> NONE
  no active cue, page hidden/closed, project unavailable, or Advanced result invalid
```

Prefetch fills the same cache and identity path. It cannot call an independent display/add path; becoming visible always passes through the same owner commit.

### B3. Transport and chrome

| Surface | ID/ownership | Rule |
|---|---|---|
| Native libass | mpv subtitle track | Foreground only for `VisualOwner.NATIVE` |
| Advanced LIVE | mpv raw overlay `0` | Foreground only for `ADVANCED_LIVE` |
| Advanced Fidelity | mpv raw overlay `0` | Replaces LIVE for `ADVANCED_FIDELITY` |
| Transform handles | mpv raw overlay `1` / Qt interaction child | UI chrome, never a subtitle foreground owner |

MPV actor work is prioritized as foreground ownership, playback, then deferred Transform chrome. Applied subtitle/overlay acknowledgements include a sequence and monotonic timestamp for evidence.

## C. Capability Matrix

This is a production manifest (`VISUAL_CAPABILITY_MATRIX`), not documentation-only metadata. Router requirements and `renderer_capability_gaps()` consume it.

| Capability | Native | LIVE | Fidelity | Export |
|---|---:|---:|---:|---:|
| Solid fill | FULL | FULL | FULL | FULL |
| Gradient fill | NONE | FULL | FULL | FULL |
| Stroke | FULL | FULL | FULL | FULL |
| Multi-stroke | NONE | FULL | FULL | FULL |
| Shadow | LIMITED | FULL | FULL | FULL |
| Glow | NONE | FULL | FULL | FULL |
| Opacity | FULL | FULL | FULL | FULL |
| Background/panel | LIMITED | LIMITED | FULL | FULL |
| Transform | FULL | FULL | FULL | FULL |
| Alignment | FULL | FULL | FULL | FULL |
| Basic motion | LIMITED | LIMITED | FULL | FULL |
| Complex motion | NONE | NONE | FULL | FULL |
| Texture | NONE | NONE | FULL | FULL |
| Mask | NONE | NONE | LIMITED | LIMITED |
| Decoration | NONE | NONE | FULL | FULL |

Routing rules:

- A simple solid/stroke/alignment cue remains Native.
- Gradient, multi-stroke, Glow, or a Shadow requiring full semantics routes Advanced.
- If LIVE has a capability gap, it does not silently drop the field. It withholds LIVE ownership and waits for a capable, identity-validated Fidelity result while Native stays suppressed for that Advanced cue.
- Fidelity and Export share the normalized `TrustedSubtitle` composition contract.

## D. Shadow / Glow

### D1. Canonical flow

```text
Studio UI
  -> VisualStyleRecipe / StyleRecipe
  -> normalized canonical effect mapping
  -> VisualCueSnapshot
  -> capability requirements
  -> LIVE compositor and Fidelity/Export compiler
```

Snapshot serialization and stable hashing include the normalized effect fields, so changing Shadow or Glow changes visual identity and invalidates stale Fidelity.

### D2. LIVE compositor

The LIVE implementation uses this back-to-front order:

```text
Glow halo
  -> Shadow
  -> outer-to-inner strokes
  -> foreground solid/gradient fill
```

Glow renders a colored blurred/spread glyph halo behind the body. Shadow renders a separately translated, blurred/spread glyph path with its own color and opacity. The foreground is painted last, preventing Shadow blackening or Glow tinting the glyph fill.

### D3. Fidelity / Export

`TrustedSubtitle` uses a dedicated absolute Shadow layer behind strokes and fill. Glow is applied as a colored drop-shadow halo. The fill retains gradient clipping and transparent WebKit text fill. Fidelity and Export consume the same normalized recipe, so the refinement changes raster quality rather than introducing a missing capability.

## E. Visual Evidence

Primary evidence: `tmp/p73a/visual-ownership/runtime-result.json`  
Harness: `scripts/verify_p73a_visual_ownership.py`  
Class: **FORMAL HEADED VERIFIED**  
`real_user_click`: false

### E1. First correct foreground

| Fixture | MPV-ack first correct | First owner | Native desired/observed | Correct family | Owner count |
|---|---:|---|---|---|---:|
| Blue -> Yellow Gradient | 61.730 ms | ADVANCED_LIVE | false / false | Gradient | 1 |
| Gradient + black Shadow | 32.387 ms | ADVANCED_LIVE | false / false | Gradient + Shadow | 1 |
| Gradient + cyan Glow | 49.170 ms | ADVANCED_LIVE | false / false | Gradient + Glow | 1 |
| Gradient + Stroke + Shadow + Glow | 56.470 ms | ADVANCED_LIVE | false / false | Combined | 1 |

The Gradient time series includes T0/16/33/50/100/500-style samples as scheduling permits. The earliest captured nonblank LIVE frame is already blue/yellow Gradient; no captured foreground frame is a pure solid approximation. The final authoritative overlay acknowledgement is used for the latency gate rather than screenshot capture completion time.

### E2. LIVE/Fidelity effect pixels

Pixels are measured outside the foreground mask against the corresponding Gradient-only fixture.

| Effect | LIVE | Fidelity | Foreground corruption |
|---|---:|---:|---:|
| Shadow dark effect pixels | 1,560 | 1,222 | 0 / 0 |
| Glow cyan halo pixels | 11,662 | 7,478 | 0 / 0 |
| Combined cyan halo pixels | 6,351 | 7,820 | 0 / 0 |
| Combined dark effect pixels | 3,919 | 785 | 0 / 0 |

Blur kernels and font rasterization differ, so pixel counts need not match. Both renderers preserve the same capability family, effect direction, foreground Gradient colors, and transform/alignment semantics.

### E3. No-double-render gate

The headed gate combines:

- typed owner telemetry: `foreground_owner_count == 1`;
- Native desired and observed `sub-visibility == false` on Advanced fixtures;
- Advanced cue absent from the Native ASS snapshot;
- LIVE and Fidelity using the same foreground overlay ID `0`;
- controlled blue/yellow/cyan/black fixture pixels;
- overlay ID `1` classified as Transform chrome, not text.

All checks pass. The runtime leaves no child renderer processes after completion.

### E4. Gradient residency

Fresh `tmp/p72/gradient-residency/runtime-result.json`:

| Metric | Current | Gate |
|---|---:|---:|
| Cold correct ACK | 53.394 ms | PASS `<100 ms` |
| Re-entry after 1 s | 27.441 ms | PASS `<50 ms` |
| 20-round p95 | 37.982 ms | PASS `<50 ms` |
| 20-round max | 39.604 ms | PASS `<50 ms` |

All sampled frames are Gradient-family, and no renderer process remains after Fidelity.

### E5. Transform

Fresh `tmp/p71c/transform-headed/result.json` passes:

- transparent interior pixels: `0`;
- max interior alpha: `0`;
- handles: `8`;
- composite nonblank;
- no extra top-level/native helper window.

## F. Ctrl+A

`Ctrl+A` is dispatched only when `_cue_list_has_focus()` is true. Text editors and other input widgets retain Qt's normal select-all behavior.

The bulk path constructs one `QItemSelection` spanning contiguous model rows and calls the selection model once with `Select | Rows`. Selection-model signals are blocked during table synchronization; timeline selection and inspector scope are updated once. It does not loop through 10,000 `selectRow()` calls.

Focused test results:

- subtitle text editor: selects only text; cue selection remains one row;
- cue table: selects all cues and mirrors them once to the timeline;
- 10,000 cues: measured assertion passes `<100 ms` including event processing;
- selected rows and timeline IDs both equal 10,000.

The test records only the required `<100 ms` gate, not a durable exact sample, so this report does not claim the optional `<50 ms` ideal.

## G. Bulk Delete

Delete obtains the selected cue IDs in stable project order, computes one fallback selection, and pushes one `delete_cues_command()`. That command is a `ReplaceCuesCommand` containing the before/after ordered cue set.

The 10,000-cue test proves:

- exactly one Undo-stack entry;
- exactly one runtime state commit for Delete;
- project cue count becomes zero;
- autosave is coalesced through the existing generation/timer path;
- one Undo restores all 10,000 cues in original order with text/timing/style data;
- saved/reopened project retains first/last cue identity and timing;
- one Redo deletes the full set again.

No 10,000-command loop or 10,000 independent state transaction is created.

## H. Performance Regression

Fresh production headed profiler evidence:

- `tmp/p73a/regression/normal/profile-result.json`
- `tmp/p73a/regression/dense-overview/profile-result.json`
- `tmp/p73a/regression/dense-zoom30/profile-result.json`

| Run | Razor first p95 / quiet max | Undo first p95 / quiet max | Redo first p95 / quiet max |
|---|---:|---:|---:|
| Normal | 22.282 / 82.000 ms | 15.441 / 75.528 ms | 14.957 / 75.512 ms |
| 10k overview | 29.093 / 92.800 ms | 29.934 / 109.218 ms | 25.615 / 88.904 ms |
| 10k zoom30 | 28.429 / 93.229 ms | 22.433 / 83.669 ms | 23.858 / 87.790 ms |

All three runs contain 198 actions, zero action errors, and zero action-phase UI-thread mpv IPC. Core first-feedback `<50 ms` and quiet max `<250 ms` gates pass.

P7.2's 6h / 10k / 1k mixed formal Timeline evidence remains the current long-media gate: overview/zoom paint p95 `<33 ms` and seek first feedback `<50 ms`. P7.3A did not change Timeline indexing/LOD architecture, and the fresh dense interaction runs show no core regression.

This is not a claim that all performance is green. Dense style first feedback and difficult-seek settlement tails remain listed below.

## I. Test Matrix

| Area | Result | Evidence / note |
|---|---|---|
| Visual owner state machine | PASS | typed contract + focused tests |
| Native simple cue route | PASS | headed Native fixture owns one foreground |
| Advanced Native suppression | PASS | ASS exclusion + desired/observed false |
| Gradient first-frame family | PASS | headed pixels and mpv ACK |
| No LIVE/Fidelity coexistence | PASS | same overlay ID `0` + one owner |
| Shadow LIVE/Fidelity | PASS | independent dark pixels, corruption 0 |
| Glow LIVE/Fidelity | PASS | independent cyan halo pixels, corruption 0 |
| Combined effects | PASS | both effect masks nonzero |
| Transform regression | PASS | fresh formal headed capture |
| P7.2 residency | PASS | cold/re-entry/repeat gates |
| Cue-list Ctrl+A | PASS | focus-scoped Qt tests |
| Text-editor Ctrl+A | PASS | standard text selection retained |
| 10k Ctrl+A | PASS | measured assertion `<100 ms` |
| 10k bulk Delete/Undo/Redo/reopen | PASS | one command/transaction + persistence |
| P7.1 core interaction gates | PASS | three fresh formal profiler runs |
| Action-phase UI-thread mpv IPC | PASS | `0` in all three runs |
| Renderer TypeScript compile | PASS | `tsc --noEmit` |
| Final scoped Python matrix | PASS | 174 passed; owner/capability, renderer, Ctrl+A/Delete, P7.1/P7.2, and Studio UI |
| Review/theme historical baseline | FAIL (retained) | 3 existing failures, not rewritten for P7.3A |
| P4 historical API test | FAIL (retained) | targets removed `studio_ai.post_chat_completion` API |
| User mouse/keyboard acceptance | **NOT VERIFIED** | checklist below |

The broad run initially exposed two tests that encoded the now-forbidden Native fallback. They were updated to the P7.3A ownership contract. Nine other expanded-suite failures were caused by sandboxed settings writes, and the remaining P4 failure targets an already-removed API; none was changed merely to make the suite green.

## J. Remaining Bottlenecks

1. **Dense style first feedback:** current dense Preset/Fill/Gradient/Shadow paths can still exceed the strict `<50 ms` style target. This is the known P7.1C/P7.2 style tail, not a core Razor/Undo/Redo regression.
2. **Dense Select settlement tail:** the fresh overview run contains one `1276.3 ms` Select settle tail. First feedback remains within gate, but settlement is not fully bounded.
3. **Shell startup:** retained 6h/10k shell construct is about `2.46 s` and usable about `2.97 s`; P7.3A intentionally did not begin the deferred lazy-shell work.
4. **Fidelity latency:** LIVE now supplies immediate correctness, but cold Fidelity can still take seconds. This does not alter first-correct-foreground semantics.
5. **Real-user acceptance:** no user-operated click/drag/keyboard confirmation has occurred after this build.

## Manual acceptance checklist

This checklist must be run by the user before changing `USER VERIFIED` from `NOT VERIFIED`.

### Gradient

1. Jump to the Gradient cue.
2. Jump away and back.
3. Repeat the round trip ten times.
4. Play continuously across both cue boundaries.
5. Confirm zero solid flash and zero double text.

### Shadow

1. Keep the Advanced cue visible.
2. Drag Shadow `0 -> 0.5 -> 1.0`.
3. Confirm a continuous directional/blur change.
4. Confirm Gradient foreground colors do not blacken.

### Glow

1. Drag Glow `0 -> medium -> max`.
2. Confirm a continuous colored halo behind the glyph.
3. Confirm the foreground is neither recolored nor clipped.

### Cue list

1. Focus the cue table and press `Ctrl+A`.
2. Press `Delete`, `Ctrl+Z`, and `Ctrl+Y`.
3. Confirm count, ordering, timing, content, style, timeline, and selection behavior.
4. Focus the subtitle text editor and press `Ctrl+A`; confirm only text is selected.

## Completion decision

The production implementation, typed contracts, pixels, mpv acknowledgements, process/window audit, focused/broad tests, TypeScript compile, Transform regression, Gradient residency, and interaction gates satisfy the P7.3A engineering completion definition.

Therefore:

```text
P7.3A COMPLETE (FORMAL HEADED VERIFIED)
USER VERIFIED: NOT VERIFIED
```

The second line is intentional. It must not be promoted until the user completes the manual checklist on the production GUI.
