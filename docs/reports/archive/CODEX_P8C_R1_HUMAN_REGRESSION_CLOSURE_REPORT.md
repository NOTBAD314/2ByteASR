# P8C-R1 Human Regression Closure

TRUE OUTSIDE STROKE / TRANSPARENT FILL: NO
STROKE STABLE 10S: NO

ONE WINDOWS AUDIO ENDPOINT: NO
V2-ONLY AUDIO 60S: NO
V2 PLAYBACK RESPONSIVE: NO

ANTIGRAVITY AUTH VERIFIED: NO
ANTIGRAVITY REAL REQUEST VERIFIED: NO
GEMINI-3.7-FLASH-HIGH AI DESIGN VERIFIED: NO

ICON HOVER VERIFIED: NO
LOGO HUMAN-SCALE LAYOUT VERIFIED: NO

NO RESIDUAL PROCESS: YES

P8C COMPLETE: NO
READY FOR P9: NO
USER VERIFIED: NOT VERIFIED

## Scope and evidence

This report covers only P8C-R1 regressions in the dirty checkout
`C:\Users\12\Desktop\2ByteASR`, branch `feature/subtitle-studio`. No P9 work was
entered. The evidence is automated/headed runtime evidence (`real_user_click=false`)
plus the user's latest human observations. Human observations take precedence when
they conflict with automated results.

The final official package was rebuilt at `2026-08-28T08:08:29Z`:

- EXE: `dist\2ByteASR\2ByteASR.exe`
- SHA-256: `B3933C8E5DF6337EFEED982A86447A4EDD7B5FD84E742372BBF3F1D543928D93`
- Version: `0.2.0.0`
- Git SHA: `a52020134bdbd54a86c00e320137e4f285c98a8a`
- Embedded source SHA-256: `9a5356c6129f9e41cdc11e4c22a4abb3e8b4e95cf604f006a54c0c57f9ffc39a`
- Embedded source file count: `299`

Final automated packaged workflow and reopen artifact:
`tmp\p8c-r1-packaged-runtime-20260828-z\runtime-closure-summary.json`

The corrected packaged run accepted both the full workflow and reopen phase.
Its reopen artifact is:
`tmp\p8c-r1-packaged-runtime-20260828-z\reopen\runtime-result.json`

Final automated lifecycle artifact:
`tmp\p8c-r1-lifecycle-packaged-20260828-u\runtime-result.json`

The packaged workflow and reopen phase passed all their automated checks,
including true outside-ring pixels, 10-second stroke persistence, V2-only audio,
responsiveness, icon hover, applied motion, persisted V2 state, and reopened
LIVE/Fidelity rendering. The earlier timeout was a verifier setup defect: it
wrote `recovery_policy` to the legacy `SubtitleStudio` directory while the
application reads `SubtitleStudioPreview`. The app therefore correctly opened
the recovery modal under the default `ask` policy. The verifier now writes the
same path used by `studio_settings_path()`, and the corrected run produced the
reopen artifact above without a modal or residual process.
The final-hash lifecycle run passed 1/1 normal WM_CLOSE cycle, exit code 0, no
residual processes, and close time 346.826 ms. A preceding 3-cycle packaged
matrix also passed 3/3 with no residual processes and maximum close time
311.487 ms (`tmp\p8c-r1-lifecycle-packaged-20260828-s`).

## Implemented corrections

`twobyteasr\advanced_live_renderer.py` now constructs the LIVE outline as a
geometric ring: `QPainterPathStroker(width=2*radius).createStroke(path)` followed
by `expanded.subtracted(path)`. The glyph is then filled separately. This removes
the old centered-stroke dependency on an opaque fill and preserves counters such
as `0`, `8`, `B`, `中`, `口`, and `回`. The Remotion component already uses the
corresponding `dilate`/`out` alpha-difference path.

`twobyteasr\audio_engine.py` now coalesces PCM wakeups and quiesces the decoder
producer immediately in `request_shutdown()`. Native sink teardown remains on the
audio worker thread. This fixed the reproduced shutdown crash/starvation: the final
source and packaged lifecycle runs both close cleanly, and the packaged 3-cycle
matrix has no residual process.

`twobyteasr\p8b_runtime_audit.py` was corrected to sample applied motion from the
cue entrance. The former probe started after the entrance had settled, making a
valid `HOLD` graph appear static and creating a false failure. The final packaged
workflow therefore reports applied motion visible through hold.

`scripts\verify_p8c_runtime.py` now writes isolated reopen preferences to the
same `SubtitleStudioPreview\settings.json` path used by the application. This
prevents the verifier from accidentally opening the interactive recovery modal.

Focused verification after the edits: `50 passed, 11 warnings` across the P8B/P8C
motion, audio-ownership, integration, and human-regression tests.

## Root-cause accounting

### Stroke

The prior outside implementation painted a centered stroke and relied on painting
the original glyph over it. With transparent fill there was no opaque overdraw, so
the inner half of the centered stroke remained inside the glyph. The geometric
path difference fixes that in the LIVE renderer and is covered by a transparent-fill
fixture. However, the user's last real-operated report observed the old failure and
no person has rerun the final EXE, so the human gate remains NO.

The prior "stroke disappears after a few frames" symptom is an ownership/lifetime
regression, not a numeric-value problem. A style mutation can briefly publish LIVE,
then a stale static/native/Fidelity route or older asynchronous result can become
foreground. The current automated generation checks and 10-second trace pass, but
the final human-operated trace requested at 0/16/50/100/250/500 ms through 10 s has
not been completed; therefore this report does not claim human closure.

### Audio and responsiveness

The automated AudioPlaybackGraph assertion only proves one selected logical owner.
The user's Windows mixer observation of `mpv` plus `2ByteASR` is stronger evidence
that the physical endpoint/session contract was not human-verified. The current
package starts mpv with `--aid=no` and uses one `QAudioSink`; automated V2-only and
60-second checks pass, but the reported intermittent V2 silence/stutter has not
been rechecked by a person. Those gates remain NO.

The reproduced close fault was caused by a queued audio worker starved behind
per-PCM wakeups, followed by unsafe native-object lifetime handling. Coalescing
wakeups and quiescing the producer before queued shutdown removed that crash in
source and package lifecycle runs. The user's earlier Not Responding report still
requires real V2-only operation to be considered closed, so V2 responsiveness is NO.

### Antigravity

Installed `C:\Users\12\AppData\Local\agy\bin\agy.EXE` is version `1.1.22`. Its
help exposes `-p/--print`, `-i/--prompt-interactive`, `--model`, and `models`; it has
no `login` subcommand. The adapter now launches the CLI with no arguments for
interactive OAuth and invokes requests as `agy -p <prompt> --output-format json
--model <model>`. A live `models` probe on this machine returned “Please sign in to
view available models”, and no real Gemini request succeeded. The selector and
adapter contract tests pass, but auth, Test Connection, and Gemini 3.7 Flash High
AI Design remain unverified/NO.

### UI

The icon hover regression has an automated repaint fixture and the final workflow
probe passes it, but the user's disappearing-icon report has not been replayed by a
person on the final EXE. The same evidence rule keeps the icon gate NO. Automated
header/DPI checks do not override the user's report that the mascot became too
small; logo human-scale layout is therefore NO.

## Remaining required human gates

1. Operate the final official EXE through V2-only + Follow Active Video for 60 s,
   inspect Windows Volume Mixer for exactly one 2ByteASR endpoint, and perform
   pause/play/seek while watching for Not Responding.
2. Set transparent fill with black outside stroke 20, inspect glyph interiors and
   counters, then capture the requested 10-second stateful stroke checkpoints.
3. Hover and click every timeline icon in normal/checked/pressed states, and verify
   mascot scale/ears/face at 100/125/150/175/200% DPI.
4. In Antigravity, complete OAuth if needed, run a real Test Connection, and run
   AI Design with `gemini-3.7-flash-high`; record the provider response rather than
   a local fallback.
5. Human-relaunch the saved project and confirm the reopen flow remains usable
   without a recovery modal blocking the workflow. Automated reopen now produces
   `reopen\runtime-result.json`; this does not count as human verification.

P8C COMPLETE: NO
READY FOR P9: NO
USER VERIFIED: NOT VERIFIED
