# P8B - Creative Engine V2 / AI Art Direction / Applied Motion Fidelity

Date: 2026-08-27

Checkout: `C:\Users\12\Desktop\2ByteASR`

Branch: `feature/subtitle-studio`

```text
P8A CARRYOVER V2-ONLY AFTER MOVE VERIFIED: YES
FALSE MODEL PROMPT FIXED: YES
STROKE LIVE/FIDELITY PARITY: YES

ART DIRECTION PIPELINE VERIFIED: YES
REAL PROVIDER A/B/C VERIFIED: YES
APPLIED MOTION VERIFIED: YES
REMOTION FIDELITY VERIFIED: YES

FORMAL PACKAGED WORKFLOW VERIFIED: YES
USER VERIFIED: NOT VERIFIED
```

```text
P8B COMPLETE
P8C NOT ENTERED
```

`P8B COMPLETE` above is an automated source, real-widget, real-mpv-pixel,
current credentialed Provider, real Remotion-process, and exact packaged-EXE
statement. It is not a claim that a person has completed the final workflow.

## Scope and final architecture

P8B implements this trusted route:

```text
Video / Cue / Speaker Context
             |
             v
      LLM Art Director
             |
             v
      ArtDirectionSpec
             |
             v
       Visual Planner
             |
             v
      VisualDesignGraph
             |
             v
      Quality Validator
        /           \
       v             v
     LIVE         Remotion
  Realtime     Fidelity / Export
```

The Provider emits semantic direction and structured graph data only. It does
not emit JSX, JavaScript, ASS, or executable renderer code. LIVE and Remotion
are trusted compilers of the same validated `VisualDesignGraph`.

No P8C work, transitions, blend modes, masks, multi-camera work, audio mixer,
or Model Management expansion was added.

## P8A carryover closure: V2 move, then hide V1

### Root cause

The black screen was a state-invalidation defect, not a V2 decoding defect.
`move_video_clip()` changed clip timing, but the media graph command previously
treated it mainly as track/timeline geometry. The active layer set, dynamic base
owner, media binding, and composition generation could retain the pre-move
state. After V1 was hidden, the project graph said V2 was visible at the current
project time, while the runtime could still hold the old base/cache identity.
That stale ownership/binding path could suspend the composition without rebinding
mpv to V2, producing black pixels.

The repair adds explicit `MEDIA_TIMING` and `VIDEO_COMPOSITION` dirty domains.
Timing and visibility signatures now invalidate:

- active base key, track, clip, source, and source/timeline offsets;
- cached volume ownership;
- video composition generation.

The next sample resolves visible active clips at the current project time,
chooses the lowest visible z layer as base, maps project time to source time,
and binds the new source using the generation-matched atomic
`loadfile-start` command. It does not reload the whole project and does not
post a raced follow-up seek.

### Why the old automated tests missed it

The earlier drag and V2-only checks were separate workflows. The drag check
ended while V1 and V2 were still visible; the V2-only check started from an
independently prepared state. Neither preserved the cached base owner across
the exact stateful sequence:

```text
real V2 body drag -> playback -> real V1 visibility toggle -> no extra seek
```

The P8B regression uses real Qt mouse events and production widgets in one
continuous EXE session, then requires real mpv pixels after the toggle.

### Exact packaged evidence

Artifact:
`tmp\p8b\packaged-runtime-20260827-225119\runtime-closure-summary.json`

```text
V2 timeline_in:                 0 ms
Project time at hide:           1686 ms
Visible layer set:              [V2]
Chosen base:                    V2
Mapped V2 source time:          1686 ms
Composition generation:         3 -> 4 on hide
mpv current source:             real V2 media
Applied command:                loadfile-start
Observed/source generation:     6 / 6
video-frame-info:               present
Extra seek after hide:          false
First-frame wait:               0.263 ms
V2 screenshot non-black ratio:  0.987517
V2 screenshot mean luma:        74.26
```

Screenshot:
`tmp\p8b\packaged-runtime-20260827-225119\workflow\screenshots\v2-after-drag-hide-no-seek.png`

## Startup model prompt

The startup wizard had an independent legacy installation decision. It could
derive download state from old path/settings/manifest facts instead of the
unified registry health already shown by Model Workshop. This allowed an
installed model to be reported as missing at startup.

Startup now computes the required keys from the saved recognition plan and
consumes only `scan_model_registry()` records. `MISSING`/`PARTIAL` prompt as
missing; `CORRUPT`/`INCOMPATIBLE` prompt as corrupt. Healthy installed models
and unrelated unselected catalog models do not prompt. `RuntimePaths`, storage,
and Model Workshop were not redesigned.

Packaged startup trace:

```text
Registry installed_count: 9
Required: firered_aed, firered_vad, moss, qwen_asr, speaker_embedding
Missing:  []
Corrupt:  []
MOSS:     INSTALLED
FireRed:  INSTALLED
Qwen:     INSTALLED
Prompt:   false
```

## Canonical stroke contract

`stroke_width` now has one meaning: outward outline radius in reference-video
pixels at the project PlayRes. A value of 20 is not a CSS stroke of 20 pixels
at an arbitrary preview width and is not a font-relative unit.

Resolution conversion occurs once at each renderer compiler boundary:

- LIVE: `radius * target/reference` becomes a `QPen` full stroke width of
  `radius * 2 * scale`.
- Remotion: the canonical graph radius remains unchanged until trusted TS
  compilation, where CSS receives `radius * 2 * scale`.
- A downsized static preview scales its normalized snapshot once; it does not
  rescale the nested canonical graph a second time.

### Why the stroke became thin after a few frames

During interaction, LIVE compiled the current `VisualCueSnapshot`, so stroke 20
looked correct. A few frames later Remotion Fidelity became ready and took
foreground ownership while paused. Its nested `visualGraph.textLayer.strokes`
could still contain the older AI graph width, so `advanced_fidelity` replaced
the correct LIVE pixels with a stale thin outline.

The fix makes the current snapshot authoritative. Before Fidelity compilation,
the trusted normalized graph is overwritten with the snapshot typography,
fill, strokes, shadow, glow, letter spacing, and alignment. Playback never lets
a static Fidelity still replace animated LIVE; paused Fidelity is rendered at
the current cue-local time.

### Pixel measurements

The stateful packaged workflow measured each renderer against its own stroke-0
baseline:

| Canonical stroke | LIVE effective radius | Fidelity effective radius |
| ---: | ---: | ---: |
| 1 | 0.25 px | 1.00 px |
| 5 | 2.00 px | 3.75 px |
| 10 | 6.00 px | 7.00 px |
| 20 | 14.00 px | 13.75 px |

Stroke 20 after the 50 ms ownership window remained `13.75 px`; it did not
collapse to a thin value. Pause, play, seek/re-entry, and save/reopen retained
the canonical value.

The separate real-Remotion golden fixture measured stroke 20 as `8.00 px`
LIVE and `8.75 px` Remotion at its target geometry. Both renderer routes passed
strict 1 < 5 < 10 < 20 pixel-area and radius gates.

## Art Direction pipeline

### Why previous output looked cheap

The old route asked a model to jump from a user prompt directly to renderer
primitives. The schema could validate individual primitives, but it did not
force a dominant idea, hierarchy, composition, temporal rhythm, density, or
family-specific motion. Generic scale/slide/fade therefore satisfied the
technical contract even when the result was only a differently colored demo.

P8B separates semantic design decisions from renderer parameters.
`ArtDirectionSpec` now carries concept, intent, emotion, visual language,
reference family, hierarchy, text emphasis, composition, shape and color
strategy, contrast, entrance/hold/exit feel, decoration/effect strategy,
density, energy, readability, avoid rules, dominant/secondary family weights,
and a regeneration anchor.

The planner then produces `VisualDesignGraph`; the Provider never designs in
Remotion code.

### Curated families

Thirteen template families are installed:

```text
American Comic Burst  Manga Impact       Halftone Slam
Speedline Punch       CRT Glitch         Signal Loss
Cyber HUD             Data Scan          Critical Hit
Achievement Pop       Streamer Emphasis  Kill Feed
Clean Editorial
```

Each template constrains allowed layers, recommended composition, motion
vocabulary, easing, density range, color strategy, readability rules, and
forbidden cheap patterns. Cross-family mixes retain one direction at 60% or
more; the default density is `MEDIUM`.

### Quality gates

Every graph receives separate scores for:

```text
readability, hierarchy, composition, motion_quality,
effect_specificity, visual_density, renderer_support
```

Named dramatic effects with only generic scale/slide/fade are marked
`CHEAP_MOTION`. Excess layers without hierarchy are marked `OVERDECORATED`.
Composition overflow is normally capped at 35%; Comic Burst may reach 60%.
At most one deterministic local repair runs under a 40 ms deadline. The
Provider path also permits only one structured-output retry within the total
request deadline; validation is never weakened to make a run green.

Video/cue/speaker context includes resolution, safe area, current style,
speaker role/color, and project palette. If the selected Provider declares
vision support, Studio captures the current mpv video frame on demand and sends
it with the request; non-vision Providers do not trigger the capture.

### A/B/C and real Provider evidence

The packaged UI produced three structurally different directions:

```text
A: American Comic Burst
B: Manga Impact
C: Halftone Slam
```

All three quality records were accepted, with different family and graph
signatures. The Card displays concept, short rationale, and motion sequence;
raw Provider dictionaries are available only in the explicit debug dialog.

Current credentialed DeepSeek evidence:
`tmp\p8b\real-provider-final-live-20260827-2300\runtime-result.json`

- The real comic prompt returned American Comic Burst, Manga Impact, and
  Halftone Slam; all A/B/C checks passed.
- The real gaming prompt returned American Comic Burst, Manga Impact, and
  CRT Glitch; all A/B/C checks passed.
- The cyber prompt returned an invalid `textLayer.lineSpacing` twice. It used
  its one repair and was then correctly rejected as `structured_output`.
  Therefore that three-prompt aggregate artifact remains `accepted=false`.

`REAL PROVIDER A/B/C VERIFIED: YES` means current credentialed requests proved
the three-direction contract and consumed the resulting graphs. It does not
mean every nondeterministic Provider request is accepted. The rejected row and
the earlier sandbox `WinError 10013` artifact remain preserved.

## Applied Motion Runtime

### Why an applied graph could appear for one frame

The old keyframe sampler treated a missing sample after the last keyframe like
an implicit default. For opacity, that could become zero after a short entrance,
so an otherwise valid applied cue appeared briefly and then disappeared.

The contract is now explicit and identical in Python LIVE and trusted TS:

```text
before first keyframe -> property default
between keyframes     -> deterministic eased interpolation
after last keyframe   -> HOLD last value
RESET                 -> only when explicitly requested by the track
```

`MotionTrack.post_behavior` defaults to `HOLD`. Cue-duration normalization
preserves entrance speed, extends the readable hold, and anchors explicit exit
keyframes to cue end. Overlong motion is proportionally clamped to the cue.

Applied time is sampled from:

```text
cue_local_ms = PlaybackClock.presentation_ms - cue.start_ms
```

Pause freezes it, seek samples the destination directly, and playback speed
follows project media time.

### Card and applied cue share one graph/compiler

AI variants are normalized to the selected cue duration before Card creation.
Select, Play Motion, Apply, persistence, LIVE, and Fidelity all retain that
same normalized graph. Card playback calls `compile_live_scene()` and restarts
a complete local cycle; the applied cue uses the same compiler.

Packaged proof:

```text
Card graph hash:          80981d7ba1bc8fd53db37584e24dad41dc1c7a6cddc9aaa57f44959bfb34c038
Applied graph hash:       80981d7ba1bc8fd53db37584e24dad41dc1c7a6cddc9aaa57f44959bfb34c038
Reopened graph hash:      80981d7ba1bc8fd53db37584e24dad41dc1c7a6cddc9aaa57f44959bfb34c038
Card/applied duration:    4400 / 4400 ms
Cue duration:             4400 ms
Distinct applied frames:  3
Playing owner:            advanced_live
Paused owner/time:        advanced_fidelity / current cue-local 2567 ms
Reopen play advance:      784 ms
Reopen playing owner:     advanced_live
```

## Remotion responsibility and parity

Remotion is the deterministic Fidelity/export renderer for the supported graph
subset: TextLayer, panel, decoration, halftone, rays, RGB split, slices,
scanlines, badge, and MotionGraph tracks. It is not the art director.

LIVE and Remotion maintain parity by consuming the same validated graph,
canonical snapshot values, duration-normalized tracks, easing vocabulary,
post-keyframe behavior, coordinate space, and single stroke contract. Pixel AA
need not be identical, but layout, colors, hierarchy, timing, motion family,
and measured stroke thickness must agree.

While video plays, animated foreground ownership remains `advanced_live` and
Fidelity completes in the background. While paused, Remotion renders the
current cue-local frame, not frame zero.

## Golden designs and performance

Artifact:
`tmp\p8b\visual-fidelity-20260827-211153\runtime-result.json`

Six golden fixtures were captured at entrance, impact, hold, and exit in both
LIVE and a real Remotion process:

```text
American Comic Burst, Manga Impact, CRT Glitch,
Streamer Pop, Achievement, Clean Editorial
```

All phases were nonblank, all animated fixtures changed pixels, glyphs were
supported, and hold layouts stayed close across LIVE/Remotion. Screenshot
review confirmed that Comic Burst uses text > burst/rays/accent hierarchy and
CRT Glitch uses a short broken-signal entrance followed by a stable readable
hold. This is automated/agent review, not a human-user acceptance claim.

Performance:

```text
Golden Card first-frame max:    51.683 ms   (<150 ms)
Packaged Card first frame:       0.391 ms   (<150 ms)
Golden LIVE composite p95:       1.581 ms   (<40 ms)
Packaged applied LIVE p95:      11.574 ms   (<40 ms)
V2 base rebind:                  1.969 ms
Fidelity:                        background; no LIVE ownership stall
```

## Formal packaged workflow

The old production `dist\2ByteASR\2ByteASR.exe` remained open in a likely
user-operated session (main PID 16444, child 50956, mpv 60500). It was not
terminated or overwritten because unsaved work may exist. The identical
production spec and PyInstaller parameters were therefore built into a staged
directory.

Accepted EXE:

```text
Path:        tmp\p8b\packaged-build-20260827-224916\dist\2ByteASR\2ByteASR.exe
Bytes:       7,809,141
MTime:       2026-08-27 22:50:34 +08:00
SHA-256:     370191FFA05CA953A10DB987ECBCD1A2F3DB474AC02C79A2DE4E8CE8CE62BDDE
Product:     2ByteASR
Description: 2ByteASR Subtitle Studio
Version:     0.2.0.0
Git SHA:     a52020134bdbd54a86c00e320137e4f285c98a8a
Dirty:       true
Source SHA:  8ad5961f341776174c5b7163fd2d21721d02ccbbfe910ad069faf6b5a2e84290
Source files:290
```

Command:

```powershell
.\.venv-main\Scripts\python.exe -B scripts\verify_p8b_runtime.py `
  --mode packaged `
  --exe .\tmp\p8b\packaged-build-20260827-224916\dist\2ByteASR\2ByteASR.exe
```

Final packaged gates:

```text
NO_FALSE_MODEL_PROMPT=true
MODEL_REGISTRY_HEALTH=true
V2_MOVE_HIDE_CONTINUOUS=true
STROKE_CONTROL_PARITY=true
ART_DIRECTION_CARDS=true
APPLIED_MOTION=true
SAVE_REOPEN=true
CHILD_PROCESS_CLEANUP=true
EXACT_PACKAGED_IDENTITY=true
USER_VERIFIED=false
accepted=true
```

Workflow and reopen residual child lists were empty. A separate path-level
`psutil` inspection after shutdown also returned no process under the staged
package. The old user-operated `dist` process tree remained untouched.

The inner workflow reports `exit_code=1` after writing `accepted=true`; this is
the bounded side-thread audit exit ordering already documented in P8A-R1. The
outer verifier accepted only after reading the completed result, successfully
launching the fresh reopen, and proving both residual-process lists empty.

## Verification summary

```text
Focused Python suite: 127 passed, 26 Qt deprecation warnings
Renderer TypeScript:  PASS
git diff --check:      PASS; existing line-ending warnings only
Source headed:         accepted=true, zero workflow/reopen residual children
Visual fidelity:       accepted=true, real Remotion process
Current real Provider: two accepted A/B/C requests; one strict rejected row
Packaged headed:       accepted=true, exact staged EXE identity
Human operation:       NOT VERIFIED
```

Primary artifacts:

- `tmp\p8b\source-runtime-20260827-224723\runtime-closure-summary.json`
- `tmp\p8b\visual-fidelity-20260827-211153\runtime-result.json`
- `tmp\p8b\real-provider-final-live-20260827-2300\runtime-result.json`
- `tmp\p8b\packaged-runtime-20260827-225119\runtime-closure-summary.json`

## Human boundary

```text
USER VERIFIED: NOT VERIFIED
```

The final human check must use the exact staged EXE identity above, or a later
production `dist` rebuild with a newly recorded identity after the existing
user session has closed. Until a person completes the workflow, this report
must not be restated as user acceptance.
