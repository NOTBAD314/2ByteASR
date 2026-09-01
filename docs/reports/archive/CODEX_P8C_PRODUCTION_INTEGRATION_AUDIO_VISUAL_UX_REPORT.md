# P8C - Production Integration / Audio Ownership / Visual Fidelity / Hybrid UX Motion

Date: 2026-08-28

Checkout: `C:\Users\12\Desktop\2ByteASR`

Branch: `feature/subtitle-studio`

```text
OFFICIAL DIST REBUILT WITH P8B/P8C: YES
NO DUPLICATE AUDIO: YES
NO RESIDUAL APP PROCESS: YES

OUTSIDE STROKE VERIFIED: YES
STROKE STABLE AFTER 3S: YES
SHADOW PIXEL VERIFIED: YES

AI PROVIDER SELECTOR VERIFIED: YES
ART DIRECTION / GRAPH CONSISTENCY VERIFIED: YES
GEMINI COMPATIBILITY VERIFIED: NO

LOGO LAYOUT VERIFIED: YES
HYBRID UI MOTION PERFORMANCE VERIFIED: YES

PACKAGED WORKFLOW VERIFIED: YES
USER VERIFIED: NOT VERIFIED
```

```text
P8C PRODUCTION IMPLEMENTATION: COMPLETE
P8C AUTOMATED ACCEPTANCE: PARTIAL
P8C COMPLETE: NO
P9 NOT ENTERED
```

The implementation and official packaged workflow are complete. Formal P8C
acceptance remains partial for two explicit reasons: the selected Gemini 3.7
Flash High endpoint currently has no resolvable credential, so a real Gemini
request was not accepted; and no person has yet operated the final EXE. Tests,
headed automation, screenshots, audio-session measurements, and real Provider
requests are not relabeled as human acceptance.

## Official production build

All final packaged evidence used one production binary, not a staged copy:

```text
Path:        dist\2ByteASR\2ByteASR.exe
SHA-256:     A6DB234591302EE5168EE46082411149B3CBFC630413150B57C14CE2909E8652
Bytes:       7,841,038
MTime:       2026-08-28T12:45:36.9195324+08:00
Version:     0.2.0.0
Git SHA:     a52020134bdbd54a86c00e320137e4f285c98a8a
Dirty:       true
Build time:  2026-08-28T04:43:57Z
Channel:     stable
Source SHA:  c30f87e91335c4c7c45c4d9f90b15b2d0a6b0e292a5365b1ccba6043b2cbd743
Source files:297
```

The embedded build metadata is at `dist\2ByteASR\2byteasr_build.json`. Archive
inspection confirmed the final EXE contains the P8C modules
`p8c_runtime_audit`, `audio_playback_graph`, `secondary_video`,
`main_ui_dialogs`, and `visual_design_graph`.

Settings -> About exposes Version, Git SHA, Build time, Build channel, and
Executable path. Development identity additionally exposes Source hash and
Dirty state.

### Why the user could still run an old dist during P8B

P8B found a likely user-operated `dist\2ByteASR\2ByteASR.exe` process tree.
Because that session could contain unsaved work, it was not killed and the
production directory was not overwritten. P8B therefore built and tested
`tmp\p8b\packaged-build-20260827-224916\dist\2ByteASR\2ByteASR.exe` while the
normal shortcut continued to target the old production `dist`. A source fix
and a green staged EXE did not prove what the user launched.

P8C closed that provenance gap by waiting for the user session to end, cleanly
rebuilding the official production path, recording the identity above, and
running every final packaged audit against that exact hash.

## Audio ownership

### Root cause of the two sounds

The old composition had no single audio authority. The mpv base layer could
keep `aid=auto` while a secondary `QMediaPlayer` independently retained a
`QAudioOutput`. With V1 and V2 active, Windows therefore saw two legitimate
audio endpoints and both decoded sources could be audible.

P8C establishes `AudioPlaybackGraph` as the sole decision owner. Project state
stores master, mute, solo, and clip-audio intent; the graph resolves exactly
one concrete sink:

```text
Audio Master is current mpv base -> mpv aid=auto, no secondary QAudioOutput
Audio Master is not mpv base     -> mpv aid=no, one matching secondary QAudioOutput
Master muted/inactive/not soloed -> no fallback to another audible track
```

Non-master secondary videos do not merely set volume to zero: their audio
output object is detached/destroyed. Timeline A1/A2 exposes Mute, Solo, and
Master state, and that state persists with the project. Video visibility and
audio intent remain separate. If V1 video is hidden while A1 is master, A1
continues through the one secondary sink instead of silently switching tracks.

### Packaged audio evidence

The final workflow enumerated Windows sessions and measured real peaks:

| State | Master | mpv | secondary | observed peak owner |
| --- | --- | --- | --- | --- |
| A1 visible | V1/A1 | enabled | 0 attached | mpv `0.1617` |
| V1 video hidden | V1/A1 | disabled | V1 only | app `0.5515` |
| A2 visible | V2/A2 | disabled | V2 only | app `0.6005` |

The two media fixtures also had nonzero source RMS (`-24.148 dBFS` and
`-21.267 dBFS`), so the gate was not satisfied with silent files. The packaged
checks `audio_one_owner`, `audio_visibility_independent`, and
`audio_secondary_attachment_exclusive` all passed.

## Process lifecycle

### What the two Task Manager PIDs were

The preserved failed artifact `tmp\p8c-packaged-final-20260828-f` used the
now-stale EXE SHA
`03A1C0DC20822E3EE2E0CDEBD9874130B4A766415D6C27AAE9C5635172E7FCF2`.
It timed out while restoring V1 after the hidden-video audio probe. Its process
evidence identified:

| PID | Identity | Role |
| ---: | --- | --- |
| 48632 | `2ByteASR.exe` | main GUI and single-instance owner |
| 4248 | `2ByteASR.exe --multiprocessing-fork parent_pid=48632 ...` | frozen multiprocessing worker |
| 49140 | packaged `tools\mpv\mpv.exe` | Studio mpv child |
| 46956 | packaged `tools\node\node.exe renderer\service.mjs` | persistent Fidelity renderer child |

The two same-named Task Manager entries were therefore the GUI and a frozen
worker, not two GUI instances. The worker did not own the named mutex or
`QLocalServer` guard and did not execute GUI bootstrap.

### Why they remained after Close

The GUI stalled while synchronously tearing down an active secondary Windows
media backend. Calls such as `stop`, `setVideoSink`, `setAudioOutput`, and
`setSource` could block the GUI thread during WASAPI/media-backend detach. The
main process could not finish the bounded shutdown graph, so its worker, mpv,
and renderer children remained reachable and the single-instance guard was
not released.

Secondary shutdown now immediately mutes the audio object and schedules the
player, sink, and audio objects with `deleteLater` on their owning event loop.
It does not perform the synchronous detach calls above. A regression test uses
probes that raise if any of those methods run during shutdown.

### Final packaged lifecycle proof

`tmp\p8c-packaged-lifecycle-30-final-20260828-j` performed 30 cycles of:

```text
launch -> open Studio -> create V1/V2 -> enter real playback
       -> external WM_CLOSE -> bounded process audit -> relaunch
```

Result: `30/30` passed, no false single-instance cycle, no residual cycle,
no matching process after the run, and maximum close time `518.554 ms`.
A final path/name-aware `psutil` scan also returned an empty list for the
official EXE, workspace mpv, and workspace renderer Node service.

## Outside stroke and ownership stability

### Outside-stroke semantics

Canonical `stroke_width` is an outward radius in reference-video pixels. LIVE
builds the glyph path, paints a double-width outline, then redraws the original
fill. The inner half of the centered painter stroke is covered by the fill, so
the visible outline grows outward without consuming the white glyph body.
Remotion uses the same double-width transparent stroke layer followed by a
separate fill layer.

The final real LIVE/Remotion fixture measured:

| Stroke | LIVE outward radius | Remotion outward radius | LIVE inner white | Remotion inner white |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 0 px at AA threshold | 0 px at AA threshold | 1.003x | 1.000x |
| 5 | 1.00 px | 1.00 px | 1.000x | 1.000x |
| 10 | 3.00 px | 3.75 px | 1.000x | 1.000x |
| 20 | 8.00 px | 8.75 px | 1.000x | 1.000x |

Pixel area and effective radius are strictly ordered at 1/5/10/20, and stroke
20 remains close across the two renderers.

### Why thick stroke used to become thin

During interaction, LIVE compiled the current `VisualCueSnapshot`, so the new
stroke was initially correct. After Fidelity completed, paused ownership could
switch to a Remotion frame whose nested `visualGraph.textLayer.strokes` still
contained an older AI-graph width. Fidelity then covered correct LIVE pixels
with a stale thin outline.

The current snapshot is now authoritative at both compiler boundaries. The
trusted graph is synchronized with current typography, fill, strokes, shadow,
glow, spacing, and alignment before Fidelity rendering. Playback keeps LIVE in
front; paused Fidelity must match cue, generation, snapshot, and current
cue-local time.

The final packaged checkpoints at 0 ms, 50 ms, 250 ms, 1 s, and 3 s all
recorded canonical/snapshot/graph width `20`, `OUTSIDE`, the same Fidelity pixel
hash, and the same white/dark areas. Play, pause, seek, and save/reopen also
passed. No later owner path is currently observed overwriting the value.

## Shadow fidelity

### Why a large value could remain almost invisible

The prior route did not give every renderer one complete shadow contract. A
large generic strength/blur control did not guarantee that color, opacity,
offset, blur radius, and spread survived the snapshot and graph compilers.
Glyph-centric raster bounds could also clip the offset/blurred area, and an
opaque outline/fill composite could leave little visible shadow.

P8C makes the contract explicit in reference-video pixels:

```text
color, opacity, offset_x, offset_y, blur_radius, spread
draw order: Shadow -> Outline -> Fill
```

LIVE translates a copied glyph path, paints a bounded soft path with spread,
then paints outline/fill. Remotion uses an independent shadow text layer before
stroke and fill. Composition bounds include offset, blur, and spread.

For font 115, white fill, stroke 10, black 0.8 shadow, x/y 12, blur 12, spread
2, the final packaged workflow grew LIVE by 1,706 visible pixels and Fidelity
by 2,008. The independent golden fixture kept the inner white ratio at 1.0 and
grew LIVE/Remotion bounds by 8x8 and 11x12 pixels respectively.

## AI Design UX and semantic fidelity

Studio AI Design now consumes the same central provider/model/credential
configuration as the home page. The compact Provider and Model selectors are
populated from the shared service catalog/registry; Studio does not own a
third provider configuration. Only providers satisfying structured-output are
shown, with Vision capability surfaced separately.

Packaged real-widget input selected:

```text
Provider: Gemini
Model:    gemini-3.7-flash-high
Capabilities: Structured output / Vision
```

The selection updated the shared polish/group settings. This verifies selector,
model availability, capability declaration, shared configuration, and schema
routing. It does not verify a real Gemini request: the selected Gemini endpoint
currently has no resolvable API key. Therefore `GEMINI COMPATIBILITY VERIFIED`
is `NO`, not inferred from the dropdown state.

### Why motion prose used to end as `none`

Art direction prose and graph quality were previously evaluated too loosely.
A direction could say scanning, impact, or shards while the planner emitted no
track, a static effect layer, or only generic scale/fade. Numeric quality scores
did not deterministically prove that the named semantic existed in the graph.

P8C adds structural `ART_DIRECTION_MISMATCH` assertions:

- non-static `motion_concept` requires at least one `MotionGraph` track;
- glitch requires a GLITCH layer and an animated related property;
- scan, impact, and shard claims require their matching layer/target and motion;
- dramatic families require entrance, readable hold, and exit behavior;
- static directions are labeled static instead of claiming motion.

One bounded repair may materialize the declared structure. If the repaired
graph still violates its family or primitive contract, it is rejected rather
than accepted through prose or a score.

### Current real Provider evidence

`tmp\p8c-real-provider-deepseek-final-20260828-m` used the locally stored
DeepSeek credential in a process-only override; the user's saved Gemini
selection was not changed.

- Comic prompt: accepted, three family/graph signatures, one repair.
- Gaming prompt: accepted, three family/graph signatures, no repair.
- Cyber prompt: rejected after one repair because a `CYBER_HUD` graph retained
  forbidden `IMPACT`; category `structured_output`.

The complete matrix is truthfully `accepted=false` (2/3), while the rejection
proves the strict semantic/family validator is active. The earlier
`tmp\p8c-real-provider-deepseek-final-20260828-l` attempt is also preserved: an
incomplete in-memory override was routed by unified-model mode back to the
credentialless Gemini group endpoint and was rejected before network access.

The packaged AI Card workflow is deterministic headed UI evidence, not a
credentialed Provider claim. Its A/B/C families were American Comic Burst,
Manga Impact, and Halftone Slam; all quality dimensions passed, card content
occupied `54.3-54.9%` useful width, first frame was `0.761 ms`, Play Motion
restarted, Apply retained the same graph hash, and save/reopen persisted it.

The controlled panel vocabulary now includes cut-corner, angled plate, ribbon,
bracket frame, tech frame, comic bubble, badge, and underline slab. Real
LIVE/Remotion pixel fixtures confirmed all were visible and structurally
distinct. Fill strategies remain family-constrained; Clean Editorial may stay
solid while dramatic/cyber families may use controlled gradients.

## Brand layout and hybrid UI motion

### Why the logo clipped and covered the title

The old header treated the mascot as an absolute/overlaid image and used a
header-focused crop. The image box did not reserve the complete ear height or
normal layout space beside the title. Scaling therefore clipped the ears and
allowed the mark to overlap `2ByteASR`.

The header now uses normal layout ownership: full-artwork `HeaderMascot`, gap,
brand text, separator, and product subtitle. The pixmap uses
`KeepAspectRatio`, a bounded mark-sized box, and DPI-aware raster caching.
At 125%, 150%, and 200%, the packaged matrix recorded mascot inside header,
pixmap inside label, and zero mascot/brand overlap.

### Motion that is safe to restore

The restored motion surface is intentionally narrow:

- popup/dialog opacity plus `translateY 6px -> 0`;
- 120/180/280 ms fast/standard/emphasis tokens;
- interruptible OutCubic transitions;
- immediate behavior when system/app Reduced Motion is enabled.

Steady-state packaged event-loop p95 was `1.77 / 2.05 / 1.94 ms` at
125/150/200%; max was `16.07 / 28.64 / 37.16 ms`, all below 50 ms. Cold first
open includes widget/theme creation and was recorded separately: p95
`19.97 / 20.88 / 23.63 ms`, max `42.19 / 70.64 / 105.20 ms`.

The native mpv HWND, waveform, timeline layout, project reload, and video
geometry remain outside animation. In particular, panel transitions never
continuously resize the native mpv surface. Those operations can invalidate
video composition or force costly QWidget/native-window work and therefore
must remain immediate or be covered by a non-native overlay.

## Packaged workflow

Final artifact: `tmp\p8c-packaged-workflow-final-20260828-h`

It passed startup/model health, continuous V2 move -> play -> hide V1 pixels,
stroke levels and 3-second stability, shadow pixels, audio owner switching,
Provider selector, three design cards, Play Motion, Apply, playback, save,
close, reopen, persistence, and zero residual processes. Peak main-process RSS
was `868,511,744` bytes and peak owned-tree RSS was `2,260,877,312` bytes,
below the 3 GB workflow gate.

Separate official-EXE artifacts:

- Header/DPI/motion: `tmp\p8c-packaged-header-final-20260828-i`
- External close/relaunch x30: `tmp\p8c-packaged-lifecycle-30-final-20260828-j`
- LIVE/real-Remotion pixels: `tmp\p8c-visual-fidelity-final-20260828-k`

The source teardown repair was first closed in
`tmp\p8c-source-audio-teardown-fix-20260828-g`; source lifecycle x30 is
`tmp\p8c-source-lifecycle-30-20260828-a`. These are supporting evidence, not a
substitute for the final official EXE.

## Regression and evidence tiers

```text
Focused/broad Python matrix: 163 passed, 4 existing Qt deprecation warnings
Build identity/About tests:  4 passed
Renderer TypeScript:         PASS
P8C Python compile:          PASS
git diff --check:            PASS; existing LF/CRLF warnings only
Official packaged workflow:  accepted=true
Official Header/DPI matrix:  125/150/200% accepted=true
Official lifecycle:          30/30, zero false instance, zero residual
LIVE/real Remotion pixels:   accepted=true
Current real DeepSeek:       2 accepted prompts, 1 strict rejected prompt
Current real Gemini:         NOT VERIFIED - no credential
Final process scan:          zero matching P8C processes
Human operation:             NOT VERIFIED
```

The dirty worktree and all historical red artifacts were preserved. No reset,
checkout, clean, stash, bulk formatting, or P9 work was performed.

USER VERIFIED: NOT VERIFIED
