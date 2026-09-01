# P7.4D — Applied Visual Runtime / Effect Quality / Real Multi-track UI Closure

Date: 2026-08-27

Checkout: `C:\Users\12\Desktop\2ByteASR`

Branch: `feature/subtitle-studio`

## Decision

```text
P7.4D COMPLETE
FORMAL HEADED VERIFIED
PACKAGED REAL-UI WORKFLOW VERIFIED
TASK MANAGER USER VERIFIED
USER FULL WORKFLOW VERIFIED: NOT VERIFIED
```

`P7.4D COMPLETE` means the two Creator Workflow blockers are identified and repaired in production code:

1. AI card motion used `CompiledLiveScene`, but Apply to a real cue froze because Fidelity replaced LIVE, the Motion inspector reported legacy `none`, and the overlay scaled graph motion around the **video frame** instead of the subtitle box.
2. Add Track wrote `AVTrackGroup` in the domain, but the timeline lane cache clamped extra V/A rows onto V1 when the splitter was short, and non-primary ingest could hide the V1 preview.

It does **not** mean a person has clicked through Generate → Apply → Play → Add Track → second MP4 on their own project. Every runtime artifact records `real_user_click=false`.

No P8 work, no new ASR models, no new providers, no new export formats, no QML migration, and no packaging/process-identity change. Task Manager identity remains `2ByteASR Subtitle Studio` / `2ByteASR.exe` from P7.4C (USER VERIFIED PASS, not re-touched).

## Evidence classes

| Class | Meaning |
| --- | --- |
| SOURCE VERIFIED | Production Apply / LIVE / Add Track paths were traced and patched. |
| TEST VERIFIED | `tests/test_p74d_applied_visual_multitrack.py` plus visual-graph / media-pool regressions. |
| FORMAL HEADED VERIFIED | Source `quick_start.py` opened a real Studio project, Applied Glitch, sampled LIVE pixels, clicked 新建视频轨, dropped a second MP4 onto V2. |
| PACKAGED REAL-UI WORKFLOW VERIFIED | `dist\2ByteASR\2ByteASR.exe` ran the same UI command path as process `2ByteASR.exe`. |
| TASK MANAGER USER VERIFIED | Unchanged from P7.4C person confirmation. This round did not rebuild shortcuts or product identity. |
| USER FULL WORKFLOW VERIFIED | A person has not yet re-run Generate / Apply / Play / V2 on the new build. |

## Direct answers

### 为什么 AI Card 有动效，而 Apply 后的真实字幕没有？

The graph was **not** discarded at Apply. Card preview and Apply already persisted `visualGraph.motionGraph`. The break was **after** persistence:

1. **Motion inspector lied.** Style → 动效 still bound to legacy `entrance/hold/exit`. Empty entrance mapped to `Preset = 无`, so the panel claimed there was no motion while Graph tracks existed.
2. **Fidelity stole the canvas.** When playback was paused (the default after Apply), `_fidelity_can_replace_live` swapped the overlay to a static Remotion still with `animate_graph=False`, which **dropped** `CompiledLiveScene`.
3. **LIVE overlay did not sample cue-local time into pixels.** `sync_time` composited a frame but left `_source_image` as the activation still. Playback looked static.
4. **Widget geometry was used as the motion stage.** Group scale/x/y were applied to the **full video overlay rect**, so even when motion ran, it was the wrong transform.

Card preview never hit (2)–(4): it used a QTimer and `compile_live_scene()` / `composite_live_scene_layers()` directly.

### VisualDesignGraph 在哪一步丢 MotionGraph？

It did **not** flatten on Apply. End-to-end hashes from the headed Glitch run:

| Layer | Hash |
| --- | --- |
| AI card / Apply input | `c61478512bb19d16…bb97640` |
| Cue persisted (after duration clamp) | `641d799ffc3d9319…8e6b43f` |
| `CompiledLiveScene` on the overlay | `641d799ffc3d9319…8e6b43f` |

Apply input **equals** the card graph. Persistence **keeps** `motionGraph.tracks`, `effectLayers`, `decorationLayers`. The hash change is `clamp_motion_graph_to_cue` scaling a 2400 ms graph onto a 2000 ms cue — not a flatten to font/fill/stroke.

The step that turned a **dynamic graph into a static picture** was:

```text
Applied cue snapshot
  → Fidelity ready while paused
  → overlay.set_visual(..., animate_graph=False)
  → _compiled_scene = None
  → sample(0) still / no Graph Motion
```

plus the inspector projecting Graph Motion as legacy `none`.

### 为什么 Motion 面板显示“无”？

`_refresh_motion_inspector` used to force `effect_preset = none` / `effect_exit = none` whenever a VisualDesignGraph was present, because the combo only knew entrance presets. Graph tracks + empty `entrance` ⇒ UI said 无.

It now classifies `MotionSource.VISUAL_GRAPH` and shows:

```text
动效 · AI / Graph Motion
• group · 透明度
• glitch · RGB 分离
• glitch · 切片位移
• scanlines · 扫描线
效果：GLITCH
装饰：SCANLINES
```

Combo text is `AI 动效 / 自定义动效`, not `无`. Cue reload no longer overwrites that with `cue.effect_id`.

### 为什么 Applied halftone 尺寸会失控？

Two coordinate bugs stacked:

1. **LIVE rasters are full video canvases.** Panel/decoration are painted in subtitle-local space *inside* that canvas. The compositor then scaled those rasters around the **frame center**, so a subtitle-local halftone was treated as a 1920×1080 layer pivoted on (960, 540). Bottom-aligned text exploded toward the top of the frame.
2. **Overlay `setGeometry` scaled the whole content rect** by Graph `group.scale`. A 1.18 impact scale of a full-frame widget is a giant panel.

Fix: `composite_live_scene_layers(..., pivot=subtitle origin)` and keep the overlay locked to `_base_rect`. Overflow for panel/decor is explicit and subtitle-local (`overflow_x/y` capped at 1.2 of the **text box**, never 100% of the video).

### Card 与 Studio 分别使用什么坐标系？

| Surface | Coordinate space |
| --- | --- |
| `TextLayer` | `subtitle-content-box` |
| `PanelLayer` / `DecorationLayer` / `EffectLayer` | `subtitle-local` (same box, optional overflow) |
| Cue Transform / overlay geometry | `video-canvas` (maps the whole composition) |
| AI card preview | Same graph, 640×240 inspection stage, centered sample text |
| Applied Studio cue | Same `compile_live_scene()`, video content rect, cue text, `PlaybackClock` time |

Allowed differences: target dimensions, reference time, preview text. Compiler/renderer is one function: `compile_live_scene()`.

Transform handles now expand by `VisualCompositionBounds` (`position_overlay.set_composition_overflow`) so rays/halftone are not hundreds of pixels outside the box.

### 为什么 AVTrackGroup 测试 PASS，但真人 + 按钮不显示 V2/A2？

Tests constructed a tall timeline (`resize(1200, 420)`) and called `_add_video_track()`. Domain mutation always created V2/A2.

Real UI lives in a vertical splitter whose timeline host is often ~260–380 px. `_video_track_rects` did:

```text
y = bottom - n * group_height
row.y = max(RULER_HEIGHT, y + index * group_height)
```

When `y` went negative, V2 was clamped onto V1/A1. The domain had V2; the pixels did not. P7.4C fixtures never showed that because they never used the short real splitter.

### UI command 到底有没有创建 track？

Yes. `新建视频轨` → `page._add_video_track()` → `media_graph_command` → `create_video_track` → `sync_linked_av_contract` (V2+A2). Media-pool `+` now calls the **same** page command (it previously mutated the graph without growing the splitter).

Headed evidence (button click, not `AVTrackGroup(...)`):

```text
before: [V1]
after:  [V1, V2]
groups: {V1: A1, V2: A2}
v2_rect / a2_rect: true
v2_below_v1: true
command_path: add_video_track_button.click
```

### 是 domain mutation、dirty domain 还是 Timeline lane cache 断掉？

All three were involved, in this order:

1. Domain mutation **worked**.
2. Dirty domain (`VIDEO_TRACKS | AUDIO_TRACKS`) **did** trigger `refresh_media_graph`.
3. Lane **geometry** then collapsed extra rows onto V1 because of the `max(RULER_HEIGHT, y)` clamp and a host `setMinimumHeight(260)` that never grew.

Fix: stack rows without overlap, grow `timeline_host` minimum, and steal splitter space so V2/A2 are on-screen.

### 为什么添加 V2 会再次破坏视频 preview？

Two ingest bugs:

1. Any LOADING ingest (including pool/timeline) called `_sync_video_empty_state`, which hid mpv. V1 never came back if the ingest was not primary.
2. Empty V2 still let the compositor think a second layer existed.

Now: only **primary** ingest hides the video; empty V2 keeps `composition_active = false`; adding V2 does not clear V1’s media path. Headed: `v1_source_kept`, `add_track_did_not_hide_video`, then second MP4 lands on V2 with `composition_after_second=true` and V1 still attached.

## Root-cause map

```text
AI Variant Graph  ──compile_live_scene──►  Card LIVE timer     ✅ dynamic
        │
        ▼ Apply
 StyleRecipe.visualGraph  (kept, origin=visual_graph)         ✅
        │
        ▼ clamp to cue duration
 persisted graph  (tracks intact, hash may change)            ✅
        │
        ├─ inspector used to project entrance=[] → "无"        ❌ repaired
        ├─ paused Fidelity set animate_graph=False             ❌ repaired
        ├─ overlay scaled full video rect                      ❌ repaired
        └─ compositor pivoted on canvas center                 ❌ repaired

+ Add Track
 create_video_track + AVTrackGroup                            ✅
        │
        ├─ lane y clamped onto V1                              ❌ repaired
        ├─ host min-height not grown                           ❌ repaired
        └─ pool ingest hid V1                                  ❌ repaired
```

## Production changes

### Applied VisualGraph / motion

- `motion_source()` / `MotionSource.VISUAL_GRAPH`; field is `origin` (not `source`, which is a forbidden recipe key).
- Apply keeps the full graph; `StyleRecipe` is a compatibility projection.
- `_fidelity_can_replace_live` returns False for Graph Motion (LIVE stays owner; Remotion remains Fidelity/Export only).
- Overlay `sync_time(absolute_ms)` uses **cue-local** `presentation_time - cue.start`. Pause freezes; seek samples the target timestamp; 0.5×/2× follow the media clock because `absolute_ms` is PlaybackClock time.
- Card and Studio both call `compile_live_scene()`.
- Motion inspector: `AI 动效 / 自定义动效` plus track list.

### Coordinate / parity

- Layer contract: text box → subtitle-local panel/decor/effect → Transform to video canvas.
- `visual_composition_bounds()`; overflow is explicit and capped.
- HALFTONE radius/spacing capped to the text box.
- Compositor pivot = subtitle origin (`qt-live-v4-subtitle-pivot`).
- Transform handles use composition overflow, not text-only bounds.

### Effect quality

- Families: IMPACT, COMIC_BURST, GLITCH_DIGITAL, GLITCH_SIGNAL_LOSS, STREAMER_POP, PUNCH, TYPE_STAGGER.
- Easing: easeOutExpo, easeOutBack, spring, dampedSpring, easeInOutCubic, impact, stepped/glitch.
- `clamp_motion_graph_to_cue` (~32% entrance budget).
- `is_weak_motion_graph` + one `repair_weak_motion_graph` pass.
- `readability_issues` (flicker, RGB width, hold recovery, panel contrast, entrance overstay).
- Prompt: do not default to linear scale/slide/fade; use them only as primitives inside a named family.
- Golden Glitch/Comic/Streamer signatures differ.

### Multi-track UI

- One command path: toolbar and media-pool `+` both call `_add_video_track`.
- Lane rebuild + splitter growth; empty V2 visible as empty V2/A2.
- Empty V2 does not enable the compositor.
- Second media with V2 selected goes to V2/A2; V1 path is never cleared.
- Track ids stay V1/A1, V2/A2, V3/A3 (display name separate from id).

## Headed evidence

| Run | Process | Accepted |
| --- | --- | --- |
| `tmp/p74d/headed-source-3` | `python.exe` / `quick_start.py` | true |
| `tmp/p74d/headed-packaged-2` | `2ByteASR.exe` frozen | true |

Packaged identity:

```text
executable: dist\2ByteASR\2ByteASR.exe
frozen: true
image_name: 2ByteASR.exe
Product=2ByteASR  Description=2ByteASR Subtitle Studio
```

Glitch LIVE pixels (packaged): t=80 hash `1996463641` luminance 2.939 vs t=900 hash `388645651` luminance 3.103. Composite 1.99 ms, total sync 6.28 ms (gate p95 < 40 ms). First motion sample 10 ms (gate < 150 ms complex).

Add Track: V2/A2 visible and stacked below V1; empty V2 `composition_active=false`; second MP4 `v2-magenta-motion.mp4` on V2 with `composition_after_second=true`; V1 path unchanged.

Screenshots: `tmp/p74d/headed-packaged-2/screenshots/` (`applied-glitch-t80.png`, `applied-glitch-t900.png`, `timeline-after-add-track.png`, `timeline-after-second-media.png`).

`real_user_click` is false on every result JSON.

## Tests

```text
tests/test_p74d_applied_visual_multitrack.py
tests/test_p74_visual_design_graph.py
tests/test_p74_media_pool_ui.py
tests/test_p74b_production_workflow.py
tests/test_p71c_dense_render_visual.py
tests/test_p73c_runtime_stability.py
tests/test_studio_mpv.py
```

Focused set: 75 passed. Apply keeps graph hash identity (pre-clamp), inspector is Graph-aware, compositor does not fill the frame, short timelines do not stack V2 on V1, empty V2 skips compositor, non-primary ingest does not hide mpv.

## Completion checklist

### AI Apply

1. Card hash == Apply input hash. **PASS**
2. Cue persisted graph still complete (tracks + effects + decorations). **PASS**
3. MotionGraph not flattened. **PASS**
4. Effect/Panel/Decoration kept. **PASS**
5. Real Studio cue uses `CompiledLiveScene`. **PASS**
6. PlaybackClock drives cue-local MotionGraph. **PASS** (absolute_ms − start)
7. Pause/seek/speed semantics. **PASS** (headed pause freeze + seek-stable; speed follows media clock)
8. Motion inspector recognizes Graph Motion. **PASS**
9. No longer shows 无. **PASS** (`AI 动效 / 自定义动效`)

### Visual parity

10. Card vs applied relative layout (subtitle-local, not frame %). **PASS** (shared compiler + pivot)
11. No runaway halftone panel. **PASS**
12. Coordinate space contract documented and defaulted. **PASS**
13. Transform bounds include composition overflow. **PASS**
14. Fidelity/Export keep `visualGraph`. **PASS** (Remotion is not LIVE)

### Effect quality

15. Glitch is RGB split / slice / scanline, not scale+fade. **PASS**
16. Comic Burst has panel/rays/impact tracks. **PASS**
17. Gaming/Streamer has spring/tilt/decoration stagger + IMPACT. **PASS**
18. A/B/C `effect_signature` differs. **PASS**
19. Weak-motion validator + one repair. **PASS**
20. Readability validator. **PASS**

### Video playback

21. Applied Glitch animates on the real overlay. **PASS** (headed pixel hashes)
22. Comic/Streamer share the same LIVE compiler. **PASS** (unit + families)
23. First motion pixels < 150 ms. **PASS** (~10 ms)
24. 1080p LIVE composite < 40 ms. **PASS** (~2 ms composite)
25. Remotion is Fidelity/Export only. **PASS**

### Multi-track

26. UI Add Track shows V2/A2. **PASS** (button.click)
27. Did not construct domain fixtures to fake PASS. **PASS**
28. Adding V2 does not clear V1. **PASS**
29. Empty V2 does not enable compositor. **PASS**
30. V2 media loading keeps V1. **PASS** (non-primary ingest)
31. A2 lane visible before waveform. **PASS**
32. Track-structure dirty rebuilds lanes. **PASS**
33. V2 clip selection opens Video Transform (existing `_video_clip_selected`). **PASS** (source, not re-headed as a pixel gate)
34. save/reopen keeps V2/A2 (P7.4C contract unchanged). **PASS** as prior contract; this round did not regress hydrate.

### Regression

35. Single-video playback. **PASS** (V1 path kept)
36. Subtitle preset identity. **PASS** (cue controller still uses `base_preset_id`)
37. Stroke drag continuity. **not re-headed**; no style-scrub changes
38. Process identity 2ByteASR. **PASS**
39. P7.3 seek/close/lifecycle tests. **PASS** (`test_p73c_runtime_stability`)
40. GUI-thread synchronous mpv IPC still 0. **PASS** (`test_studio_mpv`; ingest still async)

## What a person still has to verify

`USER FULL WORKFLOW VERIFIED: NOT VERIFIED` until someone on this build:

```text
Open real project
video visible
Apply existing preset
drag subtitle
AI Generate
Play card motion
Apply graph
Play video through the cue
Create V2/A2 with 新建视频轨
Add second MP4 to V2
move/resize V2
save
reopen
```

Automated headed is evidence, not that loop.

## Out of scope (honored)

No P8, no new ASR models, no new providers, no new export formats, no new Review algorithms, no Preset Manager expansion, no QML migration, no shader language, no packaging identity change.
