# P7.4B - Production Workflow Closure / Multi-track Compositor / Visual Fidelity Integration

Date: 2026-08-27

Checkout: `C:\Users\12\Desktop\2ByteASR`

Branch: `feature/subtitle-studio`

## Decision

```text
P7.4B COMPLETE
FORMAL HEADED VERIFIED
PACKAGED EXE VERIFIED
REAL PROVIDER VERIFIED
USER VERIFIED: NOT VERIFIED
```

`P7.4B COMPLETE` here means that the named source, focused/regression test,
headed production, packaged executable, real Provider, lifecycle, and visual
fidelity gates are closed. It does not mean that a person has completed the
post-fix workflow. Every final runtime artifact records `real_user_click=false`.
QTest actions, automatic dialog approval, process inspection, screenshots, and
pixel comparisons are automated evidence, not human acceptance.

No P8 work, unrelated product expansion, reset, checkout, clean, stash, commit,
bulk formatting, or unrelated dirty-worktree reversal was performed.

## Evidence classes

| Class | Meaning |
| --- | --- |
| SOURCE VERIFIED | The production implementation and its ownership/fact boundaries were inspected. |
| TEST VERIFIED | Focused or regression automation exercised the contract. |
| FORMAL HEADED VERIFIED | Automation drove the real production Qt/MainWindow/mpv route and collected state, timing, and pixels. |
| PACKAGED EXE VERIFIED | The PyInstaller release executable, not `python -m`, ran the production workflow. |
| REAL PROVIDER VERIFIED | The currently configured external Provider returned and passed validation without fallback. |
| USER VERIFIED | A person operated the final build. This remains not verified. |

## Executive evidence

| Evidence | Final result |
| --- | --- |
| Packaged production workflow | `tmp/p74b/packaged-headed-r13/runtime-result.json`: `accepted=true`, 20/20 checks, `real_user_click=false`. |
| Packaged lifecycle | `tmp/p74b/packaged-lifecycle-r14/runtime-result.json`: 30/30 launch-close cycles, live-owner rejection, crash recovery, no residual child, `accepted=true`. |
| Real Provider matrix | `tmp/p74b/real-provider-matrix-r21-final/runtime-result.json`: `accepted=true`, three prompts, nine real V1 graphs, no fallback. |
| Fidelity/Export graph rendering | `tmp/p74b/visual-fidelity-r24-final/runtime-result.json`: `accepted=true`; Comic, Glitch, and Streamer nonblank and animated; all ablations changed pixels. |
| Renderer/ASR/playback close | `tmp/p73c/close-p74b-final-r22/runtime-result.json`: the three applicable active cases passed. |
| Explicit CLI Provider close | `tmp/p73c/close-p74b-final-provider-r23/runtime-result.json`: Provider and Renderer+Provider 2/2 passed. |
| Relevant P7.1-P7.4 regression | 178 passed; two Qt deprecation warnings. |
| Renderer TypeScript | `renderer\node_modules\.bin\tsc.cmd --noEmit -p renderer\tsconfig.json` passed. |
| Diff hygiene | `git diff --check` passed; only existing CRLF conversion warnings were emitted. |

## Direct answers to the reported production defects

### 1. Why did closing leave Python / a false second instance?

There were two separate defects.

First, the user-facing launch route was still a source/dev route. Windows was
therefore correct to show the host interpreter as `python.exe`; setting a Qt
application name or taskbar AppUserModelID cannot rename the OS process.

Second, the old single-instance contract used a `QLockFile` at
`%LOCALAPPDATA%\2ByteASR\app.lock` with a 30-second stale threshold. It was a
file-age/owner contract, not a pingable live-GUI contract. The old close route
could also leave the interpreter alive while synchronous Studio/worker cleanup
continued after the window had visibly disappeared. During that interval the
lock was still legitimately held, but the user only saw a vanished window and
a later "another instance" error.

The repair is structural:

- production starts as `dist\2ByteASR\2ByteASR.exe`;
- `SingleInstanceGuard` owns an installation-scoped Windows named mutex plus a
  `QLocalServer` endpoint;
- a contender pings the live endpoint instead of looking for `python.exe`;
- an abnormal exit releases the OS mutex automatically and a stale local-server
  endpoint is removed before the next owner listens;
- main-window close makes the visible response first, then performs bounded
  Provider, Renderer, mpv, ASR, timer, and autosave cleanup;
- frozen helper discovery never treats `2ByteASR.exe` as a Python interpreter,
  so a helper cannot accidentally relaunch the GUI executable as a worker.

The packaged lifecycle result proves 30/30 launch-close-relaunch cycles, maximum
close `849.069 ms`, one live contender rejected with exit code 2, crash exit
code 1 followed by a successful recovery launch, and no residual children.

### 2. Why did V2 corrupt the subtitle lanes and preview?

P7.4 stored multiple video tracks but its preview contract still selected the
topmost active clip and switched the single mpv source. It did not composite
overlaps. Timeline row geometry and selection also lacked a sufficiently hard
domain boundary between speaker/subtitle rows and video rows. That explains the
reported combination: V2 could occupy an S02-looking row, switching visual
source could blank/replace the expected preview, the only audio owner remained
implicit, and there was no V2 canvas-transform surface to manipulate.

P7.4B separates the domains:

- subtitle/speaker lanes are laid out first;
- V1, V2, and later video lanes are pinned below the subtitle boundary in
  stable track order;
- video clip selection and subtitle selection are mutually exclusive domains;
- every `VideoClip` has its own normalized `VideoClipTransform` containing
  position, independent X/Y scale, rotation, opacity, anchor, and fit mode;
- transform updates do not touch source/timeline in/out values;
- move/resize is an undoable media-graph command and persists across reopen.

The packaged headed result records S02/S01 at y `34/86`, V1/V2 at y `138/196`,
V2 selected through QTest, a real move and resize, Undo/Redo, save/reopen, and a
final composite containing V1, V2, subtitle pixels, and Transform pixels.

### 3. How does multi-track composition work now?

The narrow compositor deliberately retains the proven single-video path:

```text
PlaybackClock / mpv V1 base
            +
QVideoSink/QMediaPlayer V2..Vn surfaces in VideoCompositionScene
            +
ADVANCED_LIVE subtitle foreground
            +
Transform / guides
```

`active_video_clips()` resolves every enabled, online clip at the playhead in
stable V1-to-Vn order. mpv remains the bottom visual and playback-clock owner.
`VideoCompositionScene` creates muted secondary decoders only when at least two
sources overlap, paints V2+ bottom-to-top using each clip transform, and exposes
real move/resize handles. A one-video project never pays this extra decoder cost.

The stable z-order is:

```text
mpv V1 < Qt V2+ < subtitle foreground < Transform
```

Native ASS is suppressed while multi-track composition promotes the subtitle to
the single `ADVANCED_LIVE` foreground owner. The packaged final state reports
overlay IDs `[0, 1]`, one foreground owner, Native hidden, and both subtitle and
Transform visible.

Audio is explicit but intentionally not a full mixer in this phase. One
undoable, persisted Audio Master Track owns audible playback; per-track mute and
per-clip audio-enable are respected, and the UI states which track is heard.
This closes the silent "visual V2, secretly always V1 audio" behavior without
claiming multi-source audio mixing.

At 1080p V1+V2 the packaged run measured secondary preview `30.411 fps`, event-
loop p95 `23.405 ms`, and zero action-phase GUI-thread mpv sends.

### 4. Why did moving a subtitle reset the preset to 2Byte default?

Preset identity had been treated as something that could be re-inferred from
the current/derived style. A transform transaction could produce or refresh a
derived style ID; the preset combo then failed to find that ID, selected the
default, emitted its normal change signal, and wrote the UI fallback back into
domain state.

The fact model is now explicit:

```text
PresetReference  = cue.base_preset_id
Appearance       = cue.appearance_override
Transform        = cue.transform
Resolved visual  = base preset + appearance override + transform
```

Transform commands write transform fields only. The cue controller refreshes
the combo from `base_preset_id` and blocks signals while setting the UI. It never
infers a preset from the derived style values and a programmatic refresh cannot
apply another preset.

The production QWidget/QTest route chose `polar-bear`, dragged the subtitle,
and verified the same preset ID, combo value, font/fill/stroke/shadow appearance,
Undo, Redo, disk save, and reopen.

### 5. Why did stroke thickness flash during drag?

The old drag path did not pin one visual owner. A transform preview could move
between Native, LIVE, and a completed Fidelity raster, whose resolution/DPI and
stroke compilation were not identical. The translation itself did not request
a wider stroke; the visible flash came from changing the raster/owner used to
display it.

At drag begin, P7.4B publishes canonical LIVE once and disables Fidelity
replacement for the interactive phase. Drag deltas change position/scale fields
on the existing resolved visual. At drag end it commits one transform command
and then schedules the latest Fidelity result. Native foreground remains hidden
and the owner remains `ADVANCED_LIVE` throughout the drag.

For a fixed 15 px black stroke, the packaged begin, mid-drag, end, and settled
captures have the same normalized pixel hash and the same stroke proxy
`2.331948`; all four report one LIVE owner and overlay IDs `[0, 1]`.

### 6. Why did the real Provider return empty Motion?

The request still tolerated legacy `StyleRecipe` motion maps, the complete V1
schema and per-prompt semantic constraints were not consistently in Provider
context, the 2,600-token output budget was too small for three complete graphs,
and a schema-valid but semantically weak empty motion object could pass. Grok
CLI also needed two completion turns for this structured workload; one turn was
not a viable contract. Some returned graphs then failed locally because values
such as `font.weight="bold"` were not numeric.

P7.4B now requires exactly three complete `VisualDesignGraph` V1 objects and
does not accept legacy StyleRecipe as Provider success. The request includes the
full schema, exact key/container rules, renderer capability manifest, installed
font shortlist, and semantic requirements for every variant. `font.weight` is
an integer from 100 to 1000. The output budget is 8,192 tokens. If validation or
structural richness fails, one repair request runs under the same absolute
deadline. A local fallback is visibly labelled fallback and never counts as
REAL PROVIDER VERIFIED.

The Grok adapter is also bounded and non-agentic: isolated cwd,
`--permission-mode dontAsk`, empty `--tools`, an explicit meta-tool denylist,
no subagents/web/plan, low reasoning, and at most two turns.

The final current-provider matrix used the externally configured production
settings without rewriting them:

```text
transport = openai_compatible
provider  = deepseek
model     = deepseek-v4-flash-vision-exp
```

Results were Streamer `45.047 s`, Comic `29.750 s`, and Glitch `20.594 s`.
Each returned three reparsable graphs and three structural signatures with no
fallback. Every Streamer variant has meaningful motion; every Comic variant has
panel/decoration/effect/motion; every Glitch variant has a `GLITCH` effect and
motion.

### 7. Why did Play Motion change no pixels?

The button was reading/playing the legacy flattened `entrance/hold/exit` maps
and was coupled to still/Fidelity preview work. A graph could therefore contain
real MotionTracks while the legacy maps were empty, leaving a clickable button
with no sampled graph and no changed frame.

The card now checks `visualGraph.motionGraph.tracks`. With tracks present it
compiles `CompiledLiveScene` once, samples the trusted graph on a 33 ms LIVE
timer, composites independent cached layers, and immediately publishes each
frame to the card. Without tracks the disabled button says `无动效`.

Focused actual-render tests enforce first frame `<100 ms` for simple and
`<150 ms` for complex graphs and 90-frame compositor p95 `<40 ms`. The final
Fidelity evidence independently proves Comic, Glitch, and Streamer each have
multiple distinct frame hashes and real motion pixel change.

### 8. How does VisualDesignGraph reach LIVE, Remotion, and Export?

The graph is no longer flattened away on Apply:

```text
Provider VisualDesignGraph V1
       -> validated trusted data
       -> StyleRecipe.visualGraph + cue visual snapshot
          |                         |
          |                         +-> CompiledLiveScene / LIVE layers
          |
          +-> compile_composition_data()
                 -> cue.visual.visualGraph
                 -> RendererService
                 -> VisualDesignGraphSubtitle.tsx
                 -> Fidelity frames / final export frames
```

AI never supplies React, JavaScript, ASS, or executable renderer code. The
Remotion component maps trusted Text, Panel, Decoration, Effect, and MotionTrack
data to fixed components. Comic Burst supplies the burst panel/rays/halftone/
impact/motion subset; Glitch supplies RGB offset/slices/scanlines/flicker; motion
tracks are sampled from cue-local Remotion frame time.

`tmp/p74b/visual-fidelity-r24-final/runtime-result.json` proves the graph remains
in both recipe props and cue props. Comic, Glitch, and Streamer are nonblank and
animated. Removing Comic panel, decorations, effects, or motion changes pixels;
removing Glitch effects or motion also changes pixels. Total render time was
`7010.839 ms` (`5482.005 ms` inside RendererService). This is Fidelity/Export
proof, not an interactive 60 fps Remotion claim; interactive playback remains
LIVE.

### 9. How does Review inherit the current subtitle-list filter?

Starting review now snapshots the already-filtered model instead of querying
the whole project again. `ReviewScopeSnapshot` stores filter mode, search query,
speaker filter, review severity, and the ordered visible cue IDs. The model is
then scoped to that immutable ID tuple for the session, so marking a cue done
cannot shrink or reorder the in-progress scope unpredictably. Leaving review
restores the captured filter and query.

The QTest fixture typed `alpha`, observed one visible cue, clicked Start Review,
and received a session total of one. Confirming it changed completed to one but
did not mutate the captured `("cue-a",)` scope.

## Packaging and process identity

The release reuses the same application `main()` as development mode and keeps
`python -m twobyteasr` available. PyInstaller packages the desktop application
runtime, Qt, bundled mpv/ffmpeg, Node/renderer assets, fonts, and Provider
integration. The spec explicitly excludes torch, torchaudio, transformers,
accelerate, Qwen ASR, FunASR, and the other heavyweight local-model stack.
Those dependencies and managed model weights remain external managed assets;
they are not embedded in the executable.

Final release metadata:

| Field | Value |
| --- | --- |
| Path | `dist/2ByteASR/2ByteASR.exe` |
| Product | `2ByteASR` |
| Description | `2ByteASR Subtitle Studio` |
| File/Product version | `0.2.0.0` |
| EXE bytes | `7,687,554` |
| Full release directory bytes | `1,095,987,608` |
| SHA-256 | `0D0C8CE760FEB0C1BC6DFB2858C1F2F878BB8C61EA8654973EF393E2ECB67896` |

The packaged headed process inventory names the main process
`2ByteASR.exe`; Win32 top-level windows belong to that executable, not
`python.exe`. mpv remains an identifiable child. Normal close leaves no
`2ByteASR.exe` or mpv process behind.

## Remaining P1 workflow details

### Export selection

SRT, ASS, TXT, and JSON controls now show explicit `☑/☐` state in addition to
color. Combined, per-speaker, and both remain radio semantics and show `●/○`.
The QTest fixture verified SRT/ASS check changes and `两者` radio selection.

### Preset Manager batch mode

Batch mode displays checkboxes and supports favorite/unfavorite, export,
delete, and built-in hide. Built-ins use tombstones; custom/AI items are deleted.
`Ctrl+A` checks only rows in the current search/filter result. The QTest fixture
searched `Alpha`, entered batch mode, selected the sole visible row, deleted it,
and proved the hidden `Beta` row remained.

## Regression and performance

- Relevant P7.1-P7.4 Python matrix: 178 passed, two Qt deprecation warnings.
- Renderer TypeScript validation passed using the repository-local compiler.
- Packaged headed workflow: 20/20 checks.
- V1+V2 secondary preview: `30.411 fps`.
- Event-loop interval p50/p95/max: `19.450/23.405/29.583 ms`.
- Action-phase synchronous GUI-thread mpv sends: 0.
- Subtitle stroke begin/mid/end/settled: identical normalized hash and proxy.
- Visual ownership: exactly one subtitle foreground owner.
- Video and subtitle Transform Undo/Redo and save/reopen: passed.
- Provider/Renderer/ASR/playback close active coverage: 5/5 when the CLI cases
  are run with an explicit CLI Provider fixture.
- Packaged launch-close-relaunch: 30/30; maximum close `849.069 ms`.
- `git diff --check`: no whitespace error; existing CRLF warnings only.

## Superseded harness-only diagnostics

Two earlier red artifacts are retained rather than deleted, but they are not
current product failures:

1. `tmp/p74b/packaged-headed-r12/runtime-result.json` isolated the GUI in a
   profile that did not contain the polar-bear preset created in another
   profile. It tested the wrong fixture boundary. r13 uses one coherent profile
   and passes 20/20.
2. `tmp/p73c/close-p74b-final-r22/runtime-result.json` expected a CLI child for
   Provider cases while the current production configuration was HTTP DeepSeek,
   so those two cases never activated the required child. Renderer, real-token
   ASR, and playback passed there. r23 injects Grok only into the two explicit
   CLI close cases without changing user settings and passes 2/2, with maximum
   visible response `19.112 ms` and maximum cleanup `721.339 ms`.

These diagnostics are reported as harness/configuration mismatches, not hidden
and not used to inflate acceptance.

## Completion-definition audit

| Area | Required contract | Status | Final evidence |
| --- | --- | --- | --- |
| Process | Main process is `2ByteASR.exe` | PASS | Packaged Win32/process inventory and version metadata. |
| Process | Normal close and 30x relaunch | PASS | r14 30/30; no residual child. |
| Process | Live contender and crash recovery | PASS | Contender exit 2; crash recovery launch passes. |
| Multi-track | V2 does not occupy subtitle lane | PASS | r13 separate speaker/video geometry. |
| Multi-track | V1+V2+subtitle+handles visible | PASS | r13 final pixel composite. |
| Multi-track | V2 move/resize/Undo/Redo/save/reopen | PASS | r13 QWidget actions and persisted transform. |
| Audio | Ownership explicit | PASS | Persisted Audio Master plus mute/clip-audio UI. |
| Style | Polar bear survives Transform | PASS | r13 preset ID, combo, appearance, Undo/Redo/reopen. |
| Stroke | Translation does not change thickness/owner | PASS | Four identical pixel samples; LIVE owner stable. |
| AI | Three real Streamer/Comic/Glitch graphs | PASS | r21 nine graphs, structural signatures, no fallback. |
| Motion | Button changes LIVE pixels within gates | PASS | Focused first-frame/p95 tests plus r24 motion pixels. |
| Apply | Cue retains complete graph | PASS | r24 graph in recipe and cue props. |
| Remotion | Panel/decoration/effect/motion retained | PASS | r24 full renders and layer ablations. |
| Review | Start Review uses visible scope | PASS | QTest search snapshot and immutable session IDs. |
| Export | Explicit format checks | PASS | QTest `☑/☐` plus radio `●/○`. |
| Presets | Batch actions and filtered Ctrl+A | PASS | QTest filtered partial deletion. |
| Regression | P7.1-P7.4/TypeScript/mpv ownership | PASS | 178 tests, TypeScript pass, GUI mpv sends 0. |

## Manual acceptance boundary

The next acceptance action belongs to the user, not to automation. The minimum
manual retest is:

1. Launch `dist\2ByteASR\2ByteASR.exe` and confirm Task Manager identity.
2. Close/relaunch normally, then force-kill once and relaunch.
3. Open a real project, add V2, move/resize it, listen to the selected Audio
   Master, save, close, and reopen.
4. Choose Polar Bear, drag the subtitle, watch the stroke, Undo/Redo, and reopen.
5. Generate Streamer/Comic/Glitch with the current Provider, play one card,
   apply it, preview it over real video, and inspect an exported result.
6. Start Review from each desired filter/search state.
7. Check Export symbols and Preset Manager partial batch operations.

Until that sequence is performed by a person, the final labels remain:

```text
FORMAL HEADED VERIFIED
PACKAGED EXE VERIFIED
REAL PROVIDER VERIFIED
USER VERIFIED: NOT VERIFIED
```
