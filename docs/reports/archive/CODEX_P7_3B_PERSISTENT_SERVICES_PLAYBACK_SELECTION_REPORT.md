# P7.3B - Persistent Services / Playback Clock / Selection Runtime

Date: 2026-08-26 (Asia/Shanghai)  
Repository: `C:\Users\12\Desktop\2ByteASR`  
Branch: `feature/subtitle-studio`

## Decision

P7.3B production implementation is present and the recorded playback, selection,
renderer, visual-owner, and long-timeline scopes have fresh formal/runtime evidence.
The truthful phase label is:

```text
P7.3B IMPLEMENTED
PLAYBACK / CTRL+A / RENDERER FORMAL RUNTIME VERIFIED FOR THE RECORDED SCOPE
PROVIDER SUCCESS: NOT VERIFIED
STRICT STARTUP GATE: NOT MET
FORMAL HEADED VERIFIED
USER VERIFIED: NOT VERIFIED
P7.3B COMPLETE NOT DECLARED
```

`P7.3B COMPLETE` is not declared because:

1. The official P7.3B quick-start trace did not meet the historical startup `+/-10%`
   gate. Renderer and Provider are lazy and add no process to the constructor critical
   path, but the total current shell gate is still not clean.
2. A real Antigravity request timed out and returned no accepted provider result.
3. The broad retained suite still has the same three P7.2 baseline failures.
4. The fresh 10k P7.1 regression run had one ordinary Select settlement timeout out of
   198 actions, although first feedback and all Razor/Undo/Redo samples passed.
5. The 30-second playback trace ran before the renderer-load portion of that audit.
   Ctrl+A was measured under renderer load, but simultaneous Renderer/Provider plus
   continuous Playback is not formally verified.
6. No user-operated post-fix mouse/keyboard acceptance has occurred.

The worktree was already heavily dirty. All existing tracked/untracked work and runtime
evidence were preserved. No reset, checkout, clean, stash, bulk format, commit, or
unrelated rename was used.

## Evidence classes

| Class | Meaning in this report |
|---|---|
| SOURCE VERIFIED | Read from the current production checkout |
| TESTED | Automated Python/Qt/TypeScript contract evidence |
| AUTOMATED REAL PROCESS RUNTIME | Real Node/Chrome/CLI child-process lifecycle |
| FORMAL HEADED VERIFIED | Production `MainWindow`/Qt/mpv path driven by a headed harness |
| USER VERIFIED | User personally operated the production GUI |

Headed/QTest interaction, app-owned screenshots, mpv IPC acknowledgements, and process
audits are not described as user clicks.

---

## A. Playback jitter root cause

### A1. Actual source graph before the repair

There were **two continuous clocks capable of rewriting visible position**, plus several
explicit discontinuity writers:

```text
16 ms local interpolation ------------------------------------+
                                                              |
75/150 ms mpv time-pos / playback-time observation -----------+--> UI position
  property-change or actor heartbeat                           |      -> time label
                                                              |      -> timeline/playhead
optimistic seek ----------------------------------------------+      -> slider
pause / speed / load / EOF transitions -----------------------+      -> active cue
                                                                     -> follow viewport
                                                                     -> renderer time/owner
```

`property-change` and `heartbeat` were two delivery paths for the same mpv observed
clock, not two independent media clocks. The conflict was between:

1. the local interpolated presentation clock; and
2. direct adoption/re-anchoring of the later mpv observation.

The late observation was allowed to replace a newer visible value. Seek commands also
lacked a request epoch at the full actor/UI boundary, so an observation emitted before
seek N+1 could arrive after it and overwrite the optimistic target. A separate runtime
case was found where an older `pause` property could overwrite the optimistic local
pause state.

### A2. Measured conflict, not a visual guess

The final real-FLV trace contains observations that the new clock deliberately absorbed.
For generation 1, actor sequence 389 reported:

```text
presentation = 20113.561 ms
observed     = 20037.000 ms
drift        =   -76.561 ms
reason       = backward_absorbed
```

Direct assignment of that observation would have produced a visible backward step over
the 40 ms gate. Across the 203 accepted observations in the final run, the observed minus
presentation distribution was:

| Metric | Drift |
|---|---:|
| min | -314.278 ms |
| p05 | -58.499 ms |
| p50 | +6.458 ms |
| p95 | +33.073 ms |
| max | +61.658 ms |

The large negative startup samples are generation 0; they are retained rather than
removed to make the distribution look better. There were 21 `backward_absorbed` and 178
`drift_absorbed` observations in the 30-second run.

### A3. Before/after second-boundary trace

The old failure shape was:

```text
local interpolation  21.900 -> 22.050 -> 22.200
late observation                         21.310
next interpolation                       22.xxx
```

The final real 18.9 to 19.1 second trace is:

| Source | Observed | Presentation | Label | Timeline | Active cue |
|---|---:|---:|---|---:|---|
| visual tick | 18837 | 18914.852 | `00:18.915` | 18915 | cue-00037 |
| visual tick | 18837 | 18925.541 | `00:18.926` | 18926 | cue-00037 |
| visual tick | 18837 | 18946.921 | `00:18.947` | 18947 | cue-00037 |
| visual tick | 18837 | 18957.610 | `00:18.958` | 18958 | cue-00037 |
| visual tick | 18837 | 18986.764 | `00:18.987` | 18987 | cue-00037 |
| visual tick | 19004 | 19021.197 | `00:19.021` | 19021 | cue-00038 |
| visual tick | 19004 | 19065.110 | `00:19.065` | 19065 | cue-00038 |
| visual tick | 19004 | 19098.045 | `00:19.098` | 19098 | cue-00038 |

The presentation value, label, timeline x, and active cue all advance from the same
presentation snapshot. No A-B-A cue oscillation occurred.

### A4. Final playback result

Evidence: `tmp/p73b/formal-runtime-20260826-r4/runtime-result.json`  
Fixture: 9,273,779,557-byte difficult FLV, production `MainWindow`, 10,000 cues.

| Check | Result |
|---|---:|
| Continuous duration | 30,116.631 ms |
| High-frequency samples | 2,536 |
| Presentation backward jumps over 40 ms | 0 |
| Timeline backward jumps over 40 ms | 0 |
| Observed negative deltas in sampled mpv position | 0 |
| Active-cue A-B-A oscillations | 0 |
| Pause/resume | 20/20 |
| Paused seeks | 30/30, no old-position pullback |
| Playing seeks | 30/30, no old-position pullback |
| Rapid A/B seeks | 30/30, no old-position pullback |
| 0.5x / 1x / 1.5x / 2x backward jumps | 0 |
| Action-phase synchronous GUI mpv IPC | 0 |

---

## B. PlaybackClock architecture

### B1. Single runtime snapshot

`twobyteasr/playback_clock.py` owns the immutable
`PlaybackPositionSnapshot`:

```text
playback_generation
source_generation
actor_sequence
observed_media_ms
presentation_media_ms
observed_monotonic_ts
presentation_monotonic_ts
playback_rate
paused
seeking
exact_seek_pending
source
```

`observed_media_ms` is the latest accepted mpv truth anchor.
`presentation_media_ms` is the only value exposed to continuous UI presentation.

### B2. Final source graph

```text
mpv property-change / heartbeat
  -> MpvActor source_generation + actor_sequence + monotonic timestamp
  -> PlaybackClock.observe()
     -> reject stale generation/sequence/seek target/pause acknowledgement
     -> update observed anchor
     -> absorb ordinary drift

seek / pause / speed / load / EOF
  -> explicit PlaybackClock transition

16 ms visual tick
  -> PlaybackClock.sample_presentation()
  -> one position_changed signal
  -> position label
  -> timeline/playhead
  -> slider
  -> active-cue resolver and follow viewport
  -> renderer time and VisualOwnershipStateMachine
```

Structural edit refreshes may explicitly remap position as edit discontinuities. They
are not continuous playback clocks.

### B3. Monotonicity and correction

During normal forward playback, `sample_presentation()` does not return a value below
the prior presentation sample. Incoming observations do not directly replace the UI
position. Drift is absorbed by a bounded temporary rate correction:

```text
settle horizon = max(350 ms, 4 * measured source interval)
rate correction limit = 12% of playback rate
```

This threshold comes from the measured 50/75/150 ms actor cadence and the recorded drift
distribution. It is not an arbitrary one-second clamp. Explicit seek, load, loop, EOF,
or another declared discontinuity may snap the presentation anchor.

### B4. Seek and pause epochs

Every user seek increments `playback_generation`, immediately sets presentation to the
optimistic target, and posts the generation with the mpv command. `_MpvCommandActor`
advances its `source_generation` before issuing the matching seek. `observe()` rejects:

- `source_generation < playback_generation`;
- a non-increasing actor sequence in the current source generation;
- an observation from the wrong generation while exact seek is pending;
- an observed target outside the measured 40 ms acknowledgement tolerance;
- an old pause property that does not match the optimistic pause target.

This prevents `31.5 -> 30.2 -> 31.5` while still allowing a real explicit discontinuity
to re-anchor.

---

## C. Ctrl+A root cause

### C1. Why the P7.3A `<100 ms` result did not describe the user experience

The earlier test proved that one `QItemSelection` could be applied quickly. It did not
establish the full production boundary from keydown to first selected-row paint and
event-loop settlement. It also allowed consumers to materialize or copy all selected cue
IDs after the selection-model mutation.

The expensive chain matching the user report was:

```text
QItemSelection range
  -> selectionChanged
  -> selectedRows() creates 10k QModelIndex objects
  -> cue-ID conversion / set construction
  -> timeline selected-ID rebuild
  -> timeline repaint
  -> mixed style/speaker inspector aggregation
  -> toolbar/action refresh
  -> table paint
```

The exact historical two-second run was not captured with the new T0-T6 instrument, so
this report does not assign exactly 2,000 ms to a fabricated caller. The current runtime
still demonstrates the size of the removed materialization boundary:

```text
selection model correct             0.097 ms
first visible selected-row paint   27.240 ms
event loop settled                 71.536 ms
selectedRows() materialization    230.993 ms  (explicitly outside the gate)
```

Repeated 10k materialization by multiple observers plus repaint/inspection explains why
a callback-only test could pass while the production GUI remained visibly late.

### C2. Complete T0-T6 definition

| Marker | Definition |
|---|---|
| T0 | keydown dispatch begins |
| T1 | cue-list shortcut handler begins |
| T2 | one row-spanning `QItemSelection` has been applied |
| T3 | selection model state is correct |
| T4 | first visible selected-row paint is delivered |
| T5 | Timeline selection mirror is correct |
| T6 | three event-loop frames have settled |

The trace also counts `selectionChanged`, `currentChanged`, table paint, timeline mirror,
selection ranges, and inspector reload. The final 10k event has:

```text
QItemSelection ranges       1
timeline mirror             1
inspector reload            1
table paint                 1
timeline ID materialization 0
```

### C3. Canonical SelectionScope

`twobyteasr/selection_scope.py` provides:

```text
EMPTY
ALL
ROW_RANGE
EXPLICIT_IDS
```

Ctrl+A creates `SelectionScope.ALL(count, active_id)`. The Qt table receives one
row-spanning `QItemSelection`; Timeline stores the `ALL` descriptor and checks membership
only for visible cues during paint. It does not build 10,000 cue dirty rectangles or a
10,000-ID Timeline set.

Commands that need exact IDs, such as Delete, materialize once at the command boundary in
stable project order.

### C4. Row and focus semantics

The production cue table is explicitly:

```text
SelectionBehavior = SelectRows
SelectionMode     = ExtendedSelection
```

The selected-row delegate paints the complete row and an accent edge. The shortcut only
routes to cue-list Ctrl+A when the cue list owns focus. Subtitle text editors retain Qt's
normal text-only Ctrl+A behavior.

---

## D. Ctrl+A after

Evidence: `tmp/p73b/formal-runtime-20260826-r4/runtime-result.json`.

| Fixture | T1 handler | T2 applied | T3 correct | T5 Timeline | T4 first visual | T6 settled |
|---|---:|---:|---:|---:|---:|---:|
| Normal 200 | 0.010 | 0.067 | 0.068 | 0.110 | 29.629 | 82.173 |
| 10k + renderer load | 0.011 | 0.096 | 0.097 | 0.119 | 27.240 | 71.536 |

All values are T0-relative milliseconds. The 10k keydown handler returned in 3.792 ms.
The 10k selection scope stayed `ALL`, count 10,000, with zero Timeline ID
materialization.

Bulk Delete on the same fixture:

| Operation | Time | Result |
|---|---:|---|
| Delete | 292.432 ms | 0 cues, one `ReplaceCuesCommand` |
| Undo | 322.969 ms | 10,000 cues restored in order |
| Redo | 327.668 ms | 0 cues |
| Undo entries added | 1 | PASS |
| State commits added | 1 | PASS |

The r1 Delete sample was 2,074.058 ms. Removing the O(n-squared) delete lookup reduced it
to 292.432 ms without changing the one-command/one-transaction contract.

The text-editor fixture selected exactly `focus contract`; cue-table selection was not
re-routed by the editor shortcut.

---

## E. Renderer Service

### E1. Process and browser lifecycle

```text
Studio / AdvancedPreviewCache
  -> RendererService (Python client, lazy)
  -> long-lived Node `renderer/service.mjs`
  -> cached Remotion bundle
  -> persistent headless Chromium
  -> cached composition metadata
```

The app shell does not synchronously start Node or Chrome. The first Fidelity need starts
the service in a background Advanced Preview lease. The default idle timeout is 300
seconds (minimum 30 seconds), after which the browser and Node service shut down in a
controlled path. Studio shutdown explicitly shuts down the renderer service.

Node, Chromium, bundle, and composition metadata are reused across stills, A/B/C cards,
and motion batches. The service records a `font_ready` lifecycle event after browser
initialization. Separate browser-font-cache residency was not independently benchmarked;
the rendered pixel results and warm timings are the current operational evidence.

### E2. Versioned protocol

Control plane: newline-framed JSON over persistent stdin/stdout, protocol version 1.
Temporary files are output artifacts only, not the control plane.

Request fields:

```text
version, type, request_id, generation, priority
snapshot_identity, render_type, resolution, batch_group
deadline_epoch_ms
jobs[]: output, input_props, frame, composition_id
```

Response fields:

```text
status, generation, renderer_generation
queue_ms, render_ms, total_ms
results[], telemetry[], error
```

### E3. Queue, latest-wins, batch, and cancel

Requests are priority ordered. A new request with the same `batch_group` drops queued
older requests and cancels an active stale request. A/B/C cards and seven motion frames
are submitted as one request and share the current bundle/browser/composition context.

Cancellation is implemented for queued and active requests with Remotion's cancel
signal. Artifacts publish by rendering to a partial file and atomically renaming only on
success.

### E4. Recovery and ownership boundary

- Browser render failure: close browser, warm one new browser, retry once.
- Node exit/broken pipe/malformed response: fail current generation; the Python client
  performs one bounded service restart on the next render attempt.
- Deadline: reject before execution or fail the active job.
- Shutdown: graceful protocol shutdown, then process-tree termination fallback.

RendererService never performs `overlay-add`. Fidelity returns to
`AdvancedPreviewCache`, then passes the existing generation, cue identity, snapshot
identity, request key, and `VisualOwnershipStateMachine` checks. LIVE correctness remains
independent of service startup or failure.

---

## F. Renderer benchmark

Evidence: `tmp/p73b/services-20260826-r3/runtime-result.json`.  
Class: AUTOMATED REAL PROCESS RUNTIME.

| Metric | Result | Gate |
|---|---:|---|
| Cold still | 1,901.995 ms | cold allowed slower |
| Warm still | 231.113 ms | PASS `<300 ms` |
| Three A/B/C cards | 587.927 ms | PASS `<2 s` |
| Three distinct output hashes | true | PASS |
| Seven motion frames | 1,478.840 ms | PASS `<2 s` |
| Same service PID cold/warm | true | PASS |
| Cancel | 15.241 ms | PASS |
| Latest-wins | true | PASS |
| Browser crash recovery | true | PASS |
| Node crash recovery | true | PASS |
| Malformed-response recovery | true | PASS |
| Visible child windows | 0 | PASS |

The measured cold start includes approximately 858 ms bundle and 293 ms browser startup.
Warm render telemetry reported 228.434 ms internal render time. The benchmark is a
fidelity service benchmark; it is not a claim of Remotion at 60 fps.

---

## G. Provider Service

### G1. Boundary

```text
Studio / Recognition / Clip Assistant
  -> provider_for_stage()
  -> AIClient
  -> process-wide ProviderService broker
  -> adapter
     -> OpenAI-compatible HTTP
     -> Antigravity CLI (honest one-shot child)
     -> Grok CLI (honest one-shot child)
```

Production callers obtain `AIClient`; they no longer directly own CLI subprocess
lifecycle. CLI protocols remain one-shot because the installed CLIs do not expose a
verified persistent session protocol.

### G2. Typed state and capability

Provider health states:

```text
UNKNOWN, READY, AUTH_REQUIRED, DEGRADED, UNAVAILABLE, RATE_LIMITED
```

Capability manifest:

```text
text, vision, structured_output, streaming, reasoning
tool_calling, max_context, models
```

Current completed-response HTTP/CLI adapters honestly advertise `streaming=false`; the
broker accepts lifecycle callbacks but does not fabricate token deltas. Vision data is
only eligible for a provider whose manifest declares `vision=true`.

### G3. Deadline, cancel, retry, circuit, and telemetry

Each request has a handle, monotonic deadline, priority, cancel flag, and optional
`on_start/on_delta/on_usage/on_complete/on_error` callbacks. Provider work runs in lazy
broker threads under a `ResourceKind.AI` lease.

Adapters receive the remaining deadline and cancellation predicate. One-shot CLI
children use the shared hidden-process wrapper; timeout/cancel calls process-tree kill,
preventing orphan helpers.

Only connection/server/transient/rate-limit categories are retried, at most once and only
while deadline remains. Three eligible consecutive failures open a 30-second circuit and
subsequent requests fail fast as `DEGRADED`.

Telemetry records provider, adapter, model, queue, first response, total, cancel, retry,
status, fallback, and usage when available. Prompts, credentials, and response bodies are
excluded.

### G4. Credential transport limitation

HTTP API credentials remain in request headers/settings and are not logged as command
arguments. The installed Antigravity and Grok CLI contracts require `-p`; therefore their
prompt is still present in the child command line. The wrapper substitutes
`<redacted-prompt>` in process telemetry/logging, but Windows process inspection can still
see the real CLI argument while the child is alive. This limitation is reported rather
than hidden or worked around by breaking existing CLI authentication.

---

## H. Provider runtime

Live evidence: `tmp/p73b/services-20260826-051053/runtime-result.json`.

| Check | Result |
|---|---|
| Antigravity health | 8,294.523 ms; `models` timed out; auth remained uncertain |
| Antigravity request | FAILED after 30,154.737 ms with `AI CLI 请求超时。` |
| Accepted provider response | **NOT VERIFIED** |
| Real request cancellation | VERIFIED in 336.365 ms |
| Known unauthenticated Grok health | available, unauthenticated, 413.203 ms |
| Known unauthenticated Grok request | fail-fast `authentication_required` in 0.189 ms |
| Visible child windows | 0 |

Antigravity is **not** labelled unauthenticated because its model/auth probe timed out;
the state was uncertain. The broker reduced the acceptance request deadline to 30 seconds
and cancellation works, so the previous silent 150-second request was not repeated in
this evidence. A successful credentialed provider result is still required before the
provider success path can be accepted.

No local fallback was presented as a provider result in this runtime evidence.

---

## I. Resource impact

### I1. Renderer warm footprint

The service benchmark observed:

- Node: about 465 MB RSS, 50 threads;
- Chromium child family: about 433 MB RSS in the sampled process tree;
- hidden console host: about 12 MB RSS;
- renderer telemetry peak Node RSS field: about 525 MB.

The P7.3B formal app snapshot while mpv and renderer were resident reported:

- Studio process: 391.438 MB RSS, 44 threads;
- mpv: 252.504 MB RSS, 144 threads;
- renderer Node: 483.191 MB RSS, 50 threads;
- Chromium family: approximately 438 MB RSS in that snapshot.

These are point-in-time process RSS values, not a peak working-set or committed-memory
trace. VRAM was not sampled and is **NOT VERIFIED**.

### I2. Startup

Historical P7.2 shell constructor baseline: 2,457.485 ms.  
Historical `+10%` upper bound: 2,703.234 ms.

Official P7.3B quick-start r4:

```text
SETTINGS_LOADED      505.022 ms
MAIN_WINDOW_CREATED 4161.879 ms
constructor delta   3656.857 ms
INTERACTIVE         5088.449 ms
```

The constructor delta is about 48.8% over the historical baseline and does not pass the
strict gate. An isolated fresh-`LOCALAPPDATA` timeline run measured 7,276.630 ms because
first-time `qtawesome` installation copied 12 icon fonts into that isolated profile; a
cached production spot-check was about 2.332 seconds. This variability means the strict
official gate is not clean.

Source and process traces confirm that neither RendererService nor ProviderService starts
Node, Chrome, CLI, or provider worker threads during `MainWindow` construction. Their
incremental service cost on the shell critical path is therefore 0 ms in the recorded
trace. This does not convert the failing total shell number into a PASS.

---

## J. P7.3A regression

Evidence: `tmp/p73b/p73a-visual-regression-r2/runtime-result.json`, `pass=true`.

| Contract | Result |
|---|---|
| Native simple cue has one owner | PASS |
| Advanced cue suppresses Native | PASS |
| No Native + Advanced double subtitle | PASS |
| LIVE and Fidelity use same foreground overlay ID | PASS |
| First LIVE frames under 100 ms | PASS |
| First frame remains Gradient-family | PASS |
| Shadow pixels in LIVE and Fidelity | PASS |
| Glow pixels in LIVE and Fidelity | PASS |
| Combined Gradient/Stroke/Shadow/Glow | PASS |
| Foreground color corruption | 0 |
| Transform remains non-foreground chrome | PASS |
| Remaining renderer children after audit | 0 |

The persistent renderer changes Fidelity residency and latency only. They do not change
the canonical route or allow the service to bypass foreground ownership.

---

## K. P7.1 / P7.2 regression

### K1. Fresh P7.1 interaction profiler

Fresh post-P7.3B evidence:

- `tmp/p73b/p71-regression-normal-r1/profile-result.json`
- `tmp/p73b/p71-regression-dense-overview-r1/profile-result.json`

| Fixture/action | First feedback p95 | Visual p95 | Settled max | Result |
|---|---:|---:|---:|---|
| Normal Razor | 22.229 | 24.668 | 80.101 | PASS |
| Normal Undo | 14.066 | 17.867 | 70.764 | PASS |
| Normal Redo | 14.577 | 18.255 | 71.950 | PASS |
| 10k Razor | 26.052 | 30.658 | 169.436 | PASS |
| 10k Undo | 27.854 | 32.784 | 94.983 | PASS |
| 10k Redo | 25.926 | 30.311 | 89.346 | PASS |

Normal: 198 actions, 0 errors.  
Dense overview: 198 actions, 1 error.

The dense error was Select #12: command 10.126 ms, first feedback 12.148 ms, but the
event-loop fingerprint did not settle within 6 seconds. The other 29 Select samples had
first-feedback p95 17.598 ms and measured settled max 198.055 ms. This residual tail is
not attributed to PlaybackClock without further evidence.

The only UI-blocking mpv record in each profiler was startup `loadfile`; there were zero
action-phase synchronous GUI mpv round trips and no new visible helper windows.

Known dense tails remain: overview style first-feedback p95 was 56.557 ms Fill,
61.113 ms Preset, 61.468 ms Gradient, 68.841 ms Shadow, and 133.717 ms Stroke. These do
not regress the P7.3B Ctrl+A gate, but they mean the older strict dense style `<50 ms`
target is still not fully green.

### K2. Fresh P7.2 Timeline

Evidence: `tmp/p73b/p72-timeline-regression-r2/runtime-result.json`, `pass=true`.

| View | Paint p95 | Seek feedback p95 | Result |
|---|---:|---:|---|
| 6h overview, 10k cues + 1k overlays | 29.177 ms | 32.590 ms | PASS |
| 30-second zoom | 7.284 ms | 15.892 ms | PASS |

Project open usable was 3,004.860 ms and remains outside the older `<800 ms` product
budget. No child process remained after the timeline audit.

### K3. Tests and static verification

| Check | Result |
|---|---|
| PlaybackClock/RendererService/ProviderService/CueController focused | `19 passed, 116 warnings` |
| Final retained broad suite | `353 passed, 3 failed, 162 warnings` |
| TypeScript renderer compile | PASS using local `renderer/node_modules/.bin/tsc.cmd` |
| Targeted Python compile | PASS |
| `git diff --check` | PASS; existing CRLF warnings only |

Retained broad failures:

1. `tests/test_studio_review.py::test_priority_review_real_key_events_and_editor_focus_safety`
2. `tests/test_studio_review.py::test_model_evidence_adoption_uses_undo_and_then_manual_learning_baseline`
3. `tests/test_studio_secondary_theme.py::test_menu_and_combobox_popup_share_top_level_theme`

They are the same P7.2 baseline failures and were not rewritten to manufacture a green
suite.

### K4. Consolidated regression matrix

| Surface | Evidence/result |
|---|---|
| Playback continuous/pause/resume/seek/rapid seek/speeds | FORMAL HEADED PASS |
| Razor/Undo/Redo | fresh normal + 10k headed PASS |
| Drag/Select | first feedback measured; one dense Select settle timeout retained |
| Ctrl+A under Fidelity renderer load | FORMAL HEADED PASS |
| Delete/Undo/Redo bulk | one command/transaction/Undo entry PASS |
| Preset/Fill/Stroke/Gradient/Shadow | fresh profiler; normal PASS, dense strict `<50 ms` partial |
| Glow/Transform/Gradient family | fresh P7.3A headed pixels PASS |
| Renderer cold/warm/batch/cancel/crash | real process runtime PASS |
| AI health/request/cancel/unauthenticated | cancel/fail-fast PASS; success NOT VERIFIED |
| Autosave | normal 113.088 ms settled; 10k 219.803 ms background |
| Reopen/project schema | broad/focused tests; no separate P7.3B manual reopen |
| Playback while Renderer and Provider are simultaneously busy | NOT VERIFIED |

---

## L. Manual acceptance

### Playback

1. Play a real project continuously for 30 seconds.
2. Watch the time label and playhead cross several second and cue boundaries.
3. Confirm there is no `previous second -> next second -> previous second` jump.
4. Pause/resume repeatedly, then seek while paused and while playing.
5. Rapidly alternate two distant positions and confirm the old position never pulls the
   playhead back.

### Ctrl+A

1. Focus the real cue list and press Ctrl+A in a 10k/production project.
2. Confirm visible rows become fully row-selected almost immediately.
3. Confirm the Timeline selection mirror is correct.
4. Press Delete, Ctrl+Z, and Ctrl+Y; confirm order/content/timing/style return correctly.
5. Focus the subtitle text editor and press Ctrl+A; confirm only the text is selected.

### Renderer

1. Rapidly drag Gradient, Shadow, and Glow controls.
2. Confirm LIVE changes immediately and does not wait for Fidelity.
3. Wait for Fidelity and confirm the basic effect family does not suddenly change.
4. Rapidly change A/B/C choices and confirm obsolete Fidelity frames are not published.

### AI

1. With Grok/another known provider logged out, click the AI action and confirm an
   actionable login/unavailable message appears in under two seconds.
2. With a credentialed provider, start a real request and cancel it.
3. Confirm the UI enters cancelling/cancelled promptly and no helper remains.
4. Run one successful provider request and verify the returned result is labelled as a
   provider result, not a local fallback.

Current status:

```text
FORMAL HEADED VERIFIED
USER VERIFIED: NOT VERIFIED
```

---

## Completion-definition audit

| # | Gate | Status |
|---:|---|---|
| 1 | No visible continuous backward jump | PASS for recorded 30 s |
| 2 | One presentation clock for playback UI | PASS |
| 3 | Stale observation cannot overwrite new seek | PASS |
| 4 | Pause/resume/seek/rapid seek | PASS |
| 5 | Active cue does not A-B-A from clock jitter | PASS |
| 6 | 30-second headed symptom trace | PASS |
| 7 | Full visual Ctrl+A latency measured | PASS |
| 8 | 10k first visual `<100 ms` | PASS, 27.240 ms |
| 9 | 10k settled `<250 ms` | PASS, 71.536 ms |
| 10 | Whole-row cue selection | PASS |
| 11 | Text-editor Ctrl+A | PASS |
| 12 | Bulk Delete one Undo transaction | PASS |
| 13 | Renderer reuses service/browser/bundle | PASS |
| 14 | Style no longer directly cold-spawns full Remotion chain | PASS |
| 15 | latest-wins/cancel/stale suppression | PASS |
| 16 | bounded renderer recovery | PASS |
| 17 | LIVE independent of RendererService | PASS |
| 18 | warm Fidelity improves over cold one-shot | PASS |
| 19 | Provider health/auth/capability/deadline/cancel broker | PASS source/tests |
| 20 | known unauthenticated provider `<2 s` | PASS, 0.189 ms request fail-fast |
| 21 | Studio does not directly own AI CLI lifecycle | PASS |
| 22 | No repeated 150-second acceptance wait | PASS for recorded 30-second deadline; real success absent |
| 23 | helper hidden/no orphan | PASS for recorded process audits |
| 24 | P7.3A owner/Shadow/Glow | PASS |
| 25 | P7.1/P7.2 no core regression | PARTIAL: core PASS; one dense Select settle timeout |
| 26 | action-phase GUI mpv IPC `0` | PASS |
| 27 | startup within baseline `+/-10%` | FAIL on official r4 |
| 28 | headed evidence not presented as user acceptance | PASS |

Additional required coverage not cleanly satisfied: credentialed provider success,
Renderer/Provider-load continuous-playback concurrency, the three retained broad-suite
failures, and user-operated acceptance. These prevent a `P7.3B COMPLETE` declaration.

## Evidence inventory

- `tmp/p73b/formal-runtime-20260826-r4/runtime-result.json`
- `tmp/p73b/services-20260826-r3/runtime-result.json`
- `tmp/p73b/services-20260826-051053/runtime-result.json`
- `tmp/p73b/p73a-visual-regression-r2/runtime-result.json`
- `tmp/p73b/p72-timeline-regression-r2/runtime-result.json`
- `tmp/p73b/p71-regression-normal-r1/profile-result.json`
- `tmp/p73b/p71-regression-dense-overview-r1/profile-result.json`

