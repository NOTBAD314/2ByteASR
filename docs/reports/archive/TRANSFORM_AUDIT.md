# 2ByteASR P25.2.6 — Transform Root Cause Audit (Evidence-First)

Date: 2026-08-19
Status: Evidence phase active. NO geometry "fix" patches applied yet.

## Guiding Principle (from user)
> Do not continue "guess then patch". First obtain enough evidence to prove exactly which layer is wrong.

We have implemented:
- Full **Render Truth Probe** (project / effective_style / ass / mpv / overlay / correspondence)
- **Visual Identity Test** (huge green marker + Ctrl+Shift+D)
- Auto JSONL logging to tmp/studio_debug/
- Standalone repro: python -m twobyteasr.studio_debug_probe --dump
- Early dw/dh emission after load

## Observed Symptom (from screenshots + user report)
- Real rendered subtitle glyph appears left / lower-center of frame.
- Transform Box appears on the far right, unrelated location.
- Error is hundreds of logical pixels, not a few px glyph metric error.
- Reproduces across different videos and new recognition projects.

## Code Audit Findings (key relevant paths)

### Overlay does NOT read rendered ASS / libass layout
- `SubtitlePositionOverlay` (studio_ui.py:1230) owns:
  - position_x/y (PlayRes coords)
  - _rendered_text_rect() using QFont + QTextLayout (approximates glyph box)
- It receives position via set_video_position() from style inspector or canvas drag.
- It never parses the *emitted* ASS Dialogue line for that cue, nor any \\pos/\\move that was injected.

### ASS compilation can inject absolute position AFTER style
- ass_compiler.py: _style_position_override + compile_effect_override
- effect_dsl.py: compile_position_motion_segments can emit \\pos or \\move
- The Dialogue event that actually reaches libass may have its own coordinate that the overlay never saw.

### Two different calculations of "where the text is"
1. Renderer path: Cue -> Style -> compile_ass(...) -> .ass file -> mpv/libass -> visible glyphs
2. Overlay path: Cue -> _selected_style_source() -> style.position_x/y or margin-derived -> set_video_position -> Qt rect

If (1) and (2) diverge, box and glyph separate.

### Video content rect timing
- MpvCanvas gets dw/dh from "video-out-params" in _reconcile_position (lazy, first time only).
- Added early _emit_initial_video_size(80ms) after load.
- Overlay mapper (studio_geometry.py) computes letterbox content rect from (video_w/h, play_res).
- If the first real dw/dh is not yet known when the first cue is selected, scale is wrong.

### Subtitle track ownership
- studio_mpv.py: --sid=no, --sub-auto=no at start.
- set_subtitle_file does sub-remove of previous studio sid + sub-add "select".
- Still possible: video-internal subs, stale sidecar .ass, previous external track staying active.
- The visual glyph the user sees may not be coming from the preview .ass at all.

### Cue <-> Dialogue correspondence was never proven before
- Old tests only checked math (PlayRes -> preview rect).
- Never proved: "the green text the user sees on screen is the Dialogue line for *this* cue id".

## Transform Hypothesis Tree (ranked by likelihood given current code)

H1. **Wrong event is being rendered (most likely for "hundreds of pixels")**
   - mpv is showing a different track / stale .ass / internal sub.
   - Probe symptom: correspondence warning "NO ASS EVENT FOUND CONTAINING THIS CUE TEXT", or mpv sub-text != cue text, or sid points elsewhere.

H2. **Overlay position source != emitted ASS position**
   - Canvas drag or inspector writes a canvas- style with position.
   - But the compiled ASS for that cue also receives effect \\pos/\\move or _style_position_override.
   - Overlay uses the style's position; renderer uses the final event tags.
   - Probe symptom: overlay.ass_anchor differs from the \\pos in the matching Dialogue line.

H3. **PlayRes / video content rect scale is stale or uses wrong video dimensions**
   - media.width/height (container) vs actual decoded dw/dh after letterbox/panscan.
   - First cue selection happens before video-out-params dw/dh is known.
   - Probe symptom: overlay.video_content_rect far from actual visible subtitle area; scale_x/y wrong.

H4. **Alignment + margin fallback vs explicit pos drift**
   - When position_x/y is None, inspector derives from margins + alignment.
   - If the style stored on the cue has explicit pos from a previous drag, but a different style object is active, or the override clears it.
   - Probe symptom: project.cue_position vs effective_style.position vs actual Dialogue.

H5. **Qt glyph approximation vs real libass glyph position (smaller effect)**
   - ASS_VISIBLE_EM_FACTOR, outline/shadow outset, fscx/fscy inside tags, baseline differences.
   - This explains a few pixels to maybe 20-30, not hundreds. Lower priority.

## Proof / Exclusion Strategy (already implemented)

For any failing case:
1. Set TWOBYTEASR_DEBUG_SUBTITLES=1
2. Open real recognition project -> Studio -> select the misaligned cue.
3. tmp/studio_debug/ will contain probe_*.json (auto on select).
4. Or run: python -m twobyteasr.studio_debug_probe --dump
5. Or press Ctrl+Shift+D (with env) to enable Visual Identity Test:
   - Screen shows huge bright green "__2BYTE_DEBUG_CUE_xx__" at distinctive location.
   - Drag the Transform Box.
   - If box moves but green text does not (or text moves but box does not): glyph != overlay binding → not a geometry math bug.
6. Look at probe:
   - correspondence.ass_events_containing_text — does it list the Dialogue that should be visible?
   - mpv.sid + track-list + sub-text
   - overlay.ass_anchor vs video_content_rect + scale
   - ass.preview_path — is it the file that was sub-add'ed?

## Why Previous Fixes "Passed" but Desktop Still Failed

- All prior work proved: "if we feed PlayRes (x,y) into mapper, the rect math is correct."
- None proved: "the glyph the user is looking at was produced by the same ASS event whose (x,y) we fed."
- Synthetic tests (hand-crafted cues, mock mpv, FFmpeg ASS frames) do not exercise:
  - Real mpv track loading + possible internal/sidecar subs
  - Real dw/dh arrival timing after loadfile
  - Effect DSL injecting \\pos/\\move after style position
  - Scoped/canvas style copies created by live editing

## What We Must NOT Do Yet

- Do not adjust numbers in SubtitleCoordinateMapper or overlay paint.
- Do not add more "if this then that" branches until a real probe log + identity test result shows which hypothesis is true.

## Next Steps (this session)

1. (Done) Probe + Visual Identity Test + dump command.
2. Review Candidate UX redesign (cards, why-check, diff, auto-skip, shortcuts visible).
3. VisualStyleRecipe expansion + real Linear Gradient + engine split.
4. AI Design to emit parameterized MotionRecipe + full visual attributes.
5. After user provides probe output from real videos, attack the proven root cause.

## Reproduction Commands (user can run on their machine)

    set TWOBYTEASR_DEBUG_SUBTITLES=1
    # then open any real project in Studio, select bad cue
    # check tmp\studio_debug\probe_*.json

    # or headless dump attempt (while Studio window is open):
    python -m twobyteasr.studio_debug_probe --dump

    # toggle visual identity marker while a cue is selected:
    Ctrl+Shift+D   (requires env var)

## Acceptance for Transform (per user spec)

- Re-identify two different real videos.
- Open Studio, pick 10 random cues.
- Box and glyph stay in sync after font size, position, scale, font changes.
- If still unprovable in headless, the repro command + probe output must be delivered.

---

This document will be updated with actual probe findings once provided.
