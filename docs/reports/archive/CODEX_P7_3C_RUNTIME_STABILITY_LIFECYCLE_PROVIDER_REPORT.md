# P7.3C - Runtime Stability / Lifecycle Closure / Provider Success

Date: 2026-08-26 (Asia/Shanghai)
Repository: `C:\Users\12\Desktop\2ByteASR`
Branch: `feature/subtitle-studio`

## Decision

```text
P7.3C IMPLEMENTED
SEEK / LIFECYCLE / CLOSE / CONCURRENT LOCAL GATES VERIFIED
PROVIDER SUCCESS CURRENTLY BLOCKED BY EXTERNAL ANTIGRAVITY REQUEST VIABILITY
FORMAL HEADED VERIFIED
USER VERIFIED: NOT VERIFIED
P7.3C COMPLETE NOT DECLARED
READY FOR P7.4 NOT DECLARED
```

The current checkout has production fixes and fresh formal headed evidence for
seek-to-playable, leave/re-enter lifecycle, close-under-load, and simultaneous
playback/Renderer/Provider/autosave load. Those local gates pass in the recorded scope.

Completion is not declared for three reasons:

1. The current configured Antigravity request path returns no first response at 30, 45,
   or 60 seconds. An earlier request in this same phase succeeded, but current request
   viability is externally blocked and the current real-project request did not succeed.
2. The fresh lifecycle harness measures `MainWindow` construction after Python imports,
   not complete process-start-to-interactive cold startup. Its constructor is much better
   than the P7.3B constructor delta, but the full cold-app gate is not independently
   cleared and one cold event-loop gap of `1,188.775 ms` remains. The gap is reported as
   scheduling evidence, not falsely assigned to the Python frame sampled after it.
3. No post-fix user-operated mouse/keyboard acceptance has occurred.

The worktree was already heavily dirty. No reset, checkout, clean, stash, bulk format,
commit, unrelated rename, or P7.4/QML work was performed. Existing runtime evidence was
preserved.

## Evidence classes

| Class | Meaning |
|---|---|
| SOURCE VERIFIED | Current production checkout and call graph |
| TESTED | Automated Python/Qt/TypeScript contracts |
| CREDENTIALED PROVIDER | Real configured Antigravity executable/model request |
| FORMAL HEADED VERIFIED | Production `MainWindow`/Qt/mpv path driven by a headed harness |
| USER VERIFIED | User personally operated the production GUI |

Headed automation, `PrintWindow+Qt-overlay`, QTest, mpv IPC, and automatic dialog
approval are not described as user clicks.

---

## A. Seek-to-playable

Evidence: `tmp/p73c/seek-to-playable-final-2/runtime-result.json`.
Class: FORMAL HEADED VERIFIED, `real_user_click=false`.

### A1. Before and after

The P7.3B evidence only proved monotonic presentation position. It had no comparable
T5 first-target-frame or T7 sustained-playback measurement, so inventing numerical
"before" values would be misleading. The pre-P7.3C observable symptom was optimistic
playhead feedback followed by delayed video pixels/playback.

P7.3C records the full production timeline:

```text
T0 user input
T1 handler entered
T2 optimistic playhead visible
T3 command posted to MpvActor
T4 mpv accepted seek
T5 target-region frame observed
T6 seeking=false
T7 sustained playback progression
T8 cue / visual owner semantically correct
T9 critical event-loop work settled
```

Target-frame proof uses `video-frame-info + observed time-pos`; T8 checks cue identity,
renderer route, and single-owner semantics. Playhead movement alone is not accepted as
seek completion.

| Mode | Count | T0-T2 p50 / p95 / max | T0-T5 p50 / p95 / max | T0-T7 p50 / p95 / max | T0-T9 p50 / p95 / max |
|---|---:|---:|---:|---:|---:|
| Paused | 30 | 0.825 / 0.978 / 0.999 ms | 96.346 / 155.224 / 230.197 ms | N/A by paused contract | 126.973 / 282.484 / 282.638 ms |
| Playing | 30 | 0.545 / 0.871 / 0.977 ms | 92.597 / 109.606 / 126.445 ms | 184.309 / 244.698 / 254.901 ms | 197.916 / 256.029 / 285.822 ms |
| Rapid A/B | 30 commands | 0.576 / 0.867 / 1.068 ms feedback | final seek settled | final T8 passed | N/A |

All 60 normal seeks settled and all 60 passed T8. The typical gates pass:

| Gate | Result |
|---|---|
| UI feedback p95 `<50 ms` | PASS, `0.978 ms` paused / `0.871 ms` playing |
| First target frame p95 `<200 ms` | PASS, `155.224 ms` paused / `109.606 ms` playing |
| Sustained playback p95 `<300 ms` | PASS, `244.698 ms` playing |

### A2. Continuous playback and pixels

The 120-second run sampled 121 checkpoints, advanced `119.976 s`, and recorded zero
visible backsteps over 50 ms. Event-loop max was `86.333 ms`; there were no 250/500/1000
ms freezes.

The final app-owned capture is
`tmp/p73c/seek-to-playable-final-2/formal-printwindow-qt-overlay.png`. It is nonblank and
records one foreground owner (`advanced_fidelity`), Native suppressed, mpv overlay IDs
0/1, and z-order `mpv < advanced < transform`.

---

## B. Seconds-long stall root cause

The verified blocking/lifecycle paths were:

1. Waveform cancellation could wait inside a large blocking `stdout.read()`. Waveform
   bytes are now drained by `waveform-ffmpeg-reader` into a queue while the owning worker
   polls cancellation and terminates the FFmpeg tree. This closes the concrete
   close/re-entry tail rather than labeling it "Python is slow".
2. Window close previously coupled visible response to service teardown. The main window
   now hides immediately, broadcasts cancellation, and runs bounded Studio cleanup on
   `studio-close-cleanup`. Provider, proxy, waveform, Renderer, mpv, and autosave waits
   have explicit bounds.
3. Seek-settlement callbacks could outlive the page. A closing page now expires the seek
   generation without touching destroyed widgets.
4. Renderer handles could remain pending or retry during shutdown. Shutdown now advances
   a generation, wakes pending handles, and prevents client retry across that generation.
5. AI Design used a UI-level timeout inconsistent with ProviderService. The production
   path now uses configured `polish_timeout_seconds` or a 45-second default and one
   absolute deadline.

After those changes, the seek run has `event_loop.max=167.193 ms`, the warm lifecycle
loop has `max=128.486 ms`, and the concurrent action run has `max=119.544 ms`. There are
zero action/warm gaps over 250 ms, 500 ms, or 1000 ms.

One cold startup gap of `1,188.775 ms` remains. The post-gap sample saw startup Qt timer
work, but sampling evidence is after the gap and is not causal proof. This is explicitly
carried as an unresolved cold-start tail.

---

## C. Close responsiveness

Formal headed close cases use production `MainWindow.closeEvent` and verify immediate
hide, cancellation, bounded cleanup, Provider/proxy idle, waveform/Advanced worker
shutdown, and zero remaining children.

| Active state | Visible response | Cleanup | Result / evidence |
|---|---:|---:|---|
| idle | 8.119 ms | 211.762 ms | PASS, `close-matrix-final-4` |
| playback | 7.334 ms | 132.981 ms | PASS, same |
| exact seek pending | 11.087 ms | 165.892 ms | PASS, same |
| rapid seek | 7.843 ms | 79.413 ms | PASS, same |
| Renderer | 9.240 ms | 397.955 ms | PASS, same |
| Renderer crash/restart | 10.436 ms | 334.122 ms | PASS, `close-matrix-crash-r7` |
| Provider CLI | 8.454 ms | 148.777 ms | PASS, `close-matrix-tail-r8` partial result |
| autosave | 8.730 ms | 106.583 ms | PASS, same partial result |
| waveform | 7.953 ms | 157.363 ms | PASS, `close-waveform-independent-r9` |
| proxy | 7.928 ms | 163.541 ms | PASS, `close-proxy-independent-r11` |
| Renderer + Provider | 10.244 ms | 360.473 ms | PASS, `close-renderer-provider-independent-r12` |
| ASR worker | 11.443 ms | 287.919 ms | PASS, `close-asr-independent-r20` |

The ASR case includes a running `QThread` plus the production `CancellationToken`.
After close: token cancelled, worker stopped, Studio cleanup complete, children empty,
and no event-loop gap over 100 ms. The clean latency uses harness-only automatic Yes;
production `closeEvent` and teardown are unchanged.

`close-asr-independent-r19` also exercised the actual modal button. It completed cleanup
and left zero children, but the automation took `694.839 ms` to drive the modal and
recorded a `536.868 ms` gap. That number includes confirmation automation and is not used
as teardown latency. It remains retained as a non-passing diagnostic run.

The older sequential `close-matrix-tail-r8` wrapper/Python tree (wrapper 57516, launcher
58520, Python 19472 at last inspection) stalled before the waveform row. It is reported
as a harness-infrastructure residual, not a child left by any passing production close
case. It was not forcibly killed after the system rejected that operation.

---

## D. Studio lifecycle

Evidence: `tmp/p73c/lifecycle-loop-20-post-shutdown-r3/runtime-result.json`.
Class: FORMAL HEADED VERIFIED, PASS.

| Iteration | Entry call | Usable | RSS MB | OS threads | Children | Active timers | Sessions | MpvActor |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 591.304 | 996.345 | 334.980 | 55 | 6 | 5 | 1 | 1 |
| 2 | 139.357 | 191.439 | 341.469 | 51 | 4 | 5 | 1 | 1 |
| 3 | 87.897 | 175.477 | 346.324 | 51 | 4 | 5 | 1 | 1 |
| 4 | 51.350 | 100.786 | 342.359 | 50 | 4 | 5 | 1 | 1 |
| 5 | 45.044 | 85.561 | 342.871 | 50 | 4 | 5 | 1 | 1 |
| 6 | 42.198 | 82.693 | 343.391 | 50 | 4 | 5 | 1 | 1 |
| 7 | 43.716 | 87.475 | 344.141 | 50 | 4 | 5 | 1 | 1 |
| 8 | 46.193 | 85.036 | 344.902 | 50 | 4 | 5 | 1 | 1 |
| 9 | 39.120 | 81.186 | 345.723 | 50 | 4 | 5 | 1 | 1 |
| 10 | 48.786 | 89.439 | 346.500 | 50 | 4 | 5 | 1 | 1 |

Iteration 10 is `91.068%` faster than iteration 1, so it does not violate the `>20%`
degradation gate. Iteration 20 is `88.993 ms`; warm last versus iteration 2 is
`-53.514%`.

Across 20 iterations there is one Studio page, one StudioSession, one MpvActor thread,
one persistent mpv PID, 23 timers / 5 active timers, and no stale-project callback.
Second-half RSS spans `6.156 MB` with a `0.684 MB/iteration` fitted slope. The loop close
responds in `17.640 ms`, cleans up in `144.295 ms`, and leaves no children.

---

## E. Re-entry root cause

The current page lifecycle is explicit: the app owns one persistent Studio page and one
process/session attachment; entering/leaving does not construct duplicate pages,
sessions, MpvActors, timers, or signal owners. Per-project transient work is cancelled or
detached; app-level service ownership remains process-wide.

The concrete degradation risks removed in this phase were uncancellable waveform reads,
stale seek callbacks, Renderer retry across shutdown, and close-time service waits. The
20-iteration trace proves those paths no longer compound.

There is no retained pre-repair iteration trace that isolates one exclusive cause for the
user's earlier "second entry takes tens of seconds" report. Therefore the report does not
claim a fabricated single-caller percentage. The after trace establishes that duplicate
page/session/MpvActor/timer growth is not present and re-entry is now 81-191 ms in the
first ten warm iterations.

---

## F. Startup

The three startup concepts are reported separately:

| Scenario | Measurement | Result |
|---|---:|---|
| `MainWindow` constructor after imports | 871.681 ms | improved from P7.3B constructor delta; not full process-start-to-interactive evidence |
| First Studio entry / project usable | 996.345 ms | at the `<1 s` product target in this loop |
| Studio re-entry iteration 2 | 191.439 ms | PASS `<1 s` |
| Studio re-entry iteration 10 | 89.439 ms | no degradation |
| Studio re-entry iteration 20 | 88.993 ms | no degradation |

The lifecycle harness does not retain a new full process-start/import/QApplication/theme
breakdown. Therefore it does not independently clear the complete cold-app baseline gate.
It does retain the following first-Studio-entry breakdown (`566.911 ms` total):

| Path | Wall time |
|---|---:|
| mpv initialization and media parse | 503.682 ms |
| UI and timeline construction/hydration | 46.164 ms |
| project schema/deserialization | 15.763 ms |
| waveform cache scheduling | 1.100 ms |
| ASS background scheduling | 0.002 ms |

Provider and Renderer do not start a CLI, Node, or Chrome process on the constructor
critical path. Remaining startup concerns are the missing fresh full-process breakdown
and the separately measured cold event-loop tail: max `1,188.775 ms`, three gaps over
250 ms, one over 1000 ms. Warm re-entry and close contain no gap over 250 ms.

---

## G. Provider production path

Current production AI Design graph:

```text
AI Design click
-> SubtitleStudioPage._request_ai_suggestion
-> request_style_design
-> provider_for_stage(settings, "polish")
-> AIClient
-> process-wide ProviderService
-> AntigravityCLIProvider
-> configured agy.EXE / model / flags
-> structured parser
-> A/B/C validator
-> BUILDING_LIVE
-> Fidelity preview
```

There is no old direct Studio CLI invocation in this graph.

Answers to the P7.3B 30-second versus user-observed five-minute contradiction:

1. The current AI Design path does go through ProviderService.
2. Its default absolute request budget is 45 seconds; configured
   `polish_timeout_seconds` overrides it.
3. A timeout is not retried by the ProviderService transient retry loop. One extra
   generation is possible only when a returned structured payload fails validation; it
   shares the same absolute deadline.
4. Provider timeout creates an explicit local fallback. Fidelity may render those local
   cards, but it does not extend the Provider request to five minutes.
5. No five-minute Studio worker timeout exists in the current source.
6. `AI CLI 请求超时` originates at the CLI adapter and is mapped to category `timeout`;
   it is not mapped to authentication without auth-failure evidence.

The old five-minute observation therefore describes an earlier/other runtime instance,
an older code path, or elapsed UI time outside the current request budget. Current formal
telemetry is 30/45/60 seconds as configured by each harness, never five minutes.

---

## H. Antigravity CLI smoke

Evidence: `tmp/p73c/provider-short-smoke-final-r2/runtime-result.json`.
Class: CREDENTIALED PROVIDER, `real_user_click=false`.

The smoke uses the exact configured executable, model (`gemini-3.7-flash-high`), flags,
environment, and working directory.

| Probe | Result |
|---|---|
| CLI version | executable launched successfully |
| model discovery | `agy models` returned code 1 in about 1.622 s |
| shortest request | timeout at 30,141 ms |
| first stdout / first response | none |
| raw response length | 0 |
| retry count | 0 |
| parsed `OK` | false |

This proves `CLI_INSTALLED`. It does not prove or disprove
`SESSION_AUTHENTICATED` by treating model discovery as auth. The failing boundary is
`REQUEST_VIABLE`: the configured request returned no usable response before deadline.

---

## I. Provider successful request

An earlier credentialed request in this phase succeeded:
`tmp/p73c/provider-production-call/runtime-result.json`.

| Field | Result |
|---|---|
| Provider / transport | Google Antigravity / CLI |
| Model | `gemini-3.7-flash-high` |
| Total | 21,422 ms |
| First response | 21,407 ms |
| Structured variants | 3 |
| Distinct signatures | 3 |
| Schema/recipe validation | all passed |
| Retry / fallback | 0 / false |

That evidence proves the production adapter/parser/validator route could succeed with
credentials. It used a non-private synthetic project fixture, not a user click.

Current evidence is different:

| Evidence | Deadline | First response | Result |
|---|---:|---:|---|
| `provider-real-project-rerun` | 45 s | none | timeout, local fallback |
| `provider-real-project-60s` | 60 s | none | timeout, local fallback |
| `provider-short-smoke-final-r2` | 30 s | none | timeout, response length 0 |

The real-project payload was accepted by Studio as an explicit fallback, but it was not a
Provider success. Current Provider success is therefore
`BLOCKED BY EXTERNAL ANTIGRAVITY REQUEST VIABILITY`, not an unknown Studio parsing,
Renderer, or generic "please log in" failure. This unresolved current-success gate blocks
P7.3C completion.

---

## J. AI Design stage timing

The UI and telemetry expose:

```text
PREPARING_CONTEXT
CONNECTING_PROVIDER
GENERATING
PARSING
VALIDATING
BUILDING_LIVE
RENDERING_FIDELITY
COMPLETE / FAILED
```

Successful production-call timing:

| Stage | Time |
|---|---:|
| context | 0 ms at harness resolution |
| connect + generate | 21,422 ms |
| parse | 0 ms at harness resolution |
| validate | 0 ms at harness resolution |
| build LIVE | 0 ms at harness resolution |

Current 45-second real-project failure:

| Stage | Time |
|---|---:|
| preparing/context/connect | below harness resolution |
| Provider generation | 45,125 ms |
| first response / parse / validate | not reached |
| local fallback BUILDING_LIVE | reached immediately after typed timeout |

Failure copy is category-specific: auth requests login; timeout says Provider connection
timed out; model errors say the model is unavailable; Renderer failure says design was
generated but Fidelity failed. Provider failure plus local fallback remains explicit and
the button becomes `重试 Provider`.

---

## K. Concurrent-load runtime

Evidence: `tmp/p73c/concurrent-20x20-final-r2/runtime-result.json`.
Class: FORMAL HEADED VERIFIED.

Workload: continuous playback + active Antigravity CLI + persistent Renderer/Fidelity +
autosave, followed by seek x20, pause/play x20, timing nudge/undo, selection, Gradient,
Ctrl+A, and close.

| Action | Result |
|---|---:|
| Seek T0-T2 p95 | 9.537 ms |
| Seek T0-T5 p95 | 118.393 ms |
| Seek T0-T7 p95 | 222.653 ms |
| Pause/play callback p95 | 4.159 ms |
| Gradient callback | 21.279 ms |
| Ctrl+A callback / settled | 3.168 / 183.443 ms |
| Action event-loop max | 119.544 ms |
| >500 ms / >1000 ms freezes | 0 / 0 |
| Close visible response | 27.667 ms |
| Close cleanup | 396.721 ms |
| Remaining children | 0 |

ResourceGovernor telemetry observed an AI lease, a foreground Fidelity lease, active
autosave, active Renderer, and background yield (`ADVANCED_PREVIEW: 1`). Playback/seek
retained the foreground latency gates while background work yielded rather than being
globally disabled.

All local concurrent checks pass. The JSON's overall `pass=false` is solely
`provider_success_consumed_by_studio=false`: the Antigravity request timed out and Studio
consumed the typed local fallback. This is not reported as a local playback/close failure.

---

## L. Regression

Recorded scoped results:

| Suite / check | Result |
|---|---|
| Focused P7.1-P7.3C | 114 passed |
| `tests/test_studio_ui.py` | 72 passed |
| Studio mpv/project/render/AI | 42 passed |
| Total previously recorded scoped tests | 228 passed |
| Fresh `tests/test_p73c_runtime_stability.py` after ASR harness closure | 17 passed |
| Renderer TypeScript compile | PASS |
| P7.3C Python compile | PASS |
| `git diff --check` for final harness | PASS |

Fresh P7.3A ownership/pixels passed with one foreground owner and no child residual.
Gradient first ACK was `68.324 ms`, Shadow `23.576 ms`, Glow `35.900 ms`, and Combined
`42.568 ms`. Fresh P7.1 normal profiling recorded 198 actions, zero action errors, and
zero action-phase UI-thread mpv IPC.

One retained Select tail was feedback `57.550 ms`, settled `373.489 ms`, and Fidelity
background completion `2,278.935 ms`; it is not hidden by the focused suite.

The known historical baseline suite remains `3 failed, 8 passed`:

```text
test_priority_review_real_key_events_and_editor_focus_safety
test_model_evidence_adoption_uses_undo_and_then_manual_learning_baseline
test_menu_and_combobox_popup_share_top_level_theme
```

These are pre-existing retained failures and were not rewritten in P7.3C.

---

## M. Manual acceptance

```text
SOURCE VERIFIED
FOCUSED TESTS VERIFIED
CREDENTIALED PROVIDER SUCCESS: HISTORICAL-IN-PHASE ONLY
CURRENT PROVIDER REQUEST VIABILITY: EXTERNAL-BLOCKED
FORMAL HEADED VERIFIED
USER VERIFIED: NOT VERIFIED
```

Formal headed evidence establishes the recorded process, pixel, ownership, timing, and
cleanup behavior. It does not establish that the user's normal production click workflow
now feels correct on their desktop, and it does not turn the currently timed-out
Antigravity request into a success.

Final status remains:

```text
P7.3C COMPLETE NOT DECLARED
READY FOR P7.4 NOT DECLARED
```
