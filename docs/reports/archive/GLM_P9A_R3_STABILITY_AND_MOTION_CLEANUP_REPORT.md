# GLM P9A-R3 — Runtime Stability + AI Motion Architecture Cleanup Report

Date: 2026-08-30 · Model: GLM-5.3 · Branch: `feature/subtitle-studio`

This round was a convergence round: delete wrong abstractions first, then fix wrong behavior. No P9B features were started.

---

## LINES REMOVED / ADDED / NET

Measured against session-start file sizes (per-file deltas verified to match hunk accounting; the git working tree also contains prior rounds' uncommitted work, so raw `git diff` vs HEAD cannot isolate this round).

| Scope | Removed | Added | Net |
|---|---|---|---|
| App code (`twobyteasr/` + `renderer/src`) | ≈ 670 | ≈ 600 | **≈ −70** |
| Tests (new file + updates) | ≈ 45 | ≈ 505 | +460 |

Key per-file deltas: `studio_ai.py` 2190→1910 (−280), `studio_ui.py` 17700→17706, `visual_design_graph.py` 1472→1584 (+112), `ai_providers.py` 996→966 (−30).

Largest deletions: legacy StyleRecipe provider path in `studio_ai.py` (−443 incl. `_RECIPE_SCHEMA_PROPERTIES`, `_STYLE_RECIPE_SCHEMA`, `_recipe_from_model_payload`, `_recipe_from_compact_design`, `_compact_ass_tags`, `_recipe_has_motion`, `_default_only_recipe`, `SUPPORTED_MOTION_PRESETS/IDS`, `StyleSuggestionSpec`, `style_suggestion_for_prompt`, `request_studio_suggestion`, `_cue_context`), third copy of the entrance/exit sampler in `AdvancedLiveCanvas.sync_time` (−42), dead `ai_variant_motion_ready` cached-frame path + signal (−50), CLIProvider compat aliases (−30), `clamp_motion_graph_to_cue` (−41), the apply-time clamp+mirror block (−16).

## OBSOLETE PATHS REMOVED

1. `clamp_motion_graph_to_cue` + its two optional/try-except call sites (card normalize + apply). Cue binding now has exactly one owner: `CompiledLiveScene.compile(graph, cue_duration_ms=…)`.
2. Hand-written entrance/exit/opacity math in `AdvancedLiveCanvas.sync_time` (the third sampler). Recipes with legacy motion dicts compile through `graph_from_style_recipe` into the same shared compiler.
3. `_recipe_from_model_payload` / `_recipe_from_compact_design` / `_compact_ass_tags` legacy StyleRecipe parse path (the parser already rejected that payload outright).
4. `_STYLE_RECIPE_SCHEMA` / `_RECIPE_SCHEMA_PROPERTIES` (never sent to any provider).
5. Preset-era suggestion surface: `SUPPORTED_MOTION_PRESETS/IDS`, `StyleSuggestionSpec`, `style_suggestion_for_prompt`, `request_studio_suggestion` (app-dead; `StudioSuggestion` remains for local re-ASR results).
6. `CLIProvider` compat aliases (`detect_cli/detect_binary/detect_auth/probe_auth/list_models/probe_models/invoke/invoke_structured/interactive_auth`) — zero callers.
7. Dead `ai_variant_motion_ready_signal` + `_ai_variant_motion_ready` (no emitter existed).
8. `_restore_desired_state` replay of `seek`/`loadfile` after IPC reconnect (a live backward-seek source).
9. `recipe.motion["graph"]` full-graph mirror written at apply (duplicate of `visualGraph`); apply now writes only the `mode/origin` marker and the snapshot builder falls back to `visualGraph.motionGraph`.

## DUPLICATED STATE REMOVED

- **Cue visual state**: `project.style_recipes[cue.style_id]["visualGraph"]` is the single source of truth for panels/decorations/effects/motion. The apply-time `motion.graph` mirror copy is gone; `motion.mode/origin` is only a marker. The native `SubtitleStyle` interchange mirror is retained (project interchange/undo contract) and remains suppressed by visual ownership at render time.
- **Cue binding**: one owner (`compile(..., cue_duration_ms=…)`); the stored graph is cue-relative design intent, so cue-timing edits need no re-clamp and there is no stale baked duration.
- **Seek epoch**: `MpvController._source_epoch` is the single epoch; the actor stamps observations from it, actor restarts seed from it, and replacement clocks sync to it.

---

## PLAYBACK LOOP ROOT CAUSE (Part B — human truth A)

**Root cause chain (both video and audio):**

1. `MpvCanvas.unload_project_media()` installs a **fresh `PlaybackClock`** (seek generation resets to 0) on every project leave, while the app-global mpv actor keeps a **monotonic** `_source_generation` (raised by every seek in every previous project).
2. The first seek in the next project bumps the clock to generation 1 and calls `actor.begin_seek(1, t)` — but the actor stamps every subsequent observation with `max(old_epoch, 1)` = old epoch (e.g. 57). `PlaybackClock.observe` then rejects every observation as `seek_generation_not_ready` (generation ≠ clock generation) **forever**.
3. `exact_seek_pending` stays true permanently → `_position_changed` (studio_ui.py) forces the playhead to `_seek_target_ms` on every 16 ms tick.
4. **Video**: the pinned playhead re-enters `_apply_project_playhead` → `_activate_multitrack_preview`; every media-graph invalidation clears `_active_video_preview_key`, so the tick re-issues `video.seek(...)` → mpv jumps back → plays ~0.5 s → pinned/re-seeked back → loop.
5. **Audio-only**: the pinned playhead keeps feeding `audio_engine.synchronize(source_ms=<pinned target>)`; the decoder plays ~0.3–0.5 s past it, drift crosses the 280 ms restart threshold on a **single** buffered-sink sample, ffmpeg is respawned at the earlier pinned `source_ms` → audible jump back → repeat.
6. Because the poisoned state lives in the app-global actor epoch, opening another project inside the same app run does not clear it — only a full app restart does. This matches the human report exactly.

**Contributing sources also removed:** IPC-reconnect replay of remembered `seek`/`loadfile` (packaged pipes are flaky; replay yanked playback to stale targets), and the one-sample drift restart in the audio worker.

### BACKWARD SEEK OWNER (who was seeking back)

| Source | Domain | Disposition |
|---|---|---|
| `_position_changed` pin + `_apply_project_playhead` re-seek while `exact_seek_pending` | video | root loop driver — fixed via epoch sync + ack timeout |
| `_AudioEngineWorker.synchronize` decoder respawn at earlier `source_ms` | audio | loop driver — fixed via hysteresis (+ clock fix removes the pin) |
| `MpvController._restore_desired_state` seek/loadfile replay | video (packaged) | removed |
| Secondary `QMediaPlayer.setPosition` chase (secondary_video.py) | dual-media | pre-existing, bounded by 80 ms drift gate; not part of this loop |

### FIX

1. **Epoch ownership**: `MpvController` owns `_source_epoch` (survives actor/pipe restarts); the actor seeds and stamps from it; `unload_project_media` syncs the replacement clock via `PlaybackClock.advance_generation_to(controller.source_epoch)`. After any seek, `actor epoch == clock generation`, so acknowledgements always match.
2. **Bounded ack gate**: `PlaybackClock.SEEK_ACK_TIMEOUT_MS = 2500` — a seek whose ack never arrives is adopted from the next fresh observation (`seek_ack_timeout`) instead of pinning playback forever. No seek can loop the UI indefinitely again, whatever future desync appears.
3. **Reconnect replay allow-list**: only transport properties (`pause/speed/volume/audio-output/subtitle-visibility`) replay after an IPC reconnect; position commands never do.
4. **Audio hysteresis**: `decoder_restart_required()` — hard conditions (dead process / source change / rate change) restart immediately; drift must exceed the threshold on **two consecutive** synchronize samples. A single buffered-sink mis-measurement can no longer respawn the decoder at an earlier position.
5. **Position owner trace**: `PlaybackClock.trace()` already records every seek/load/observe/write with event, reason, source generation, actor sequence, observed/presentation ms; added `backward_replay_windows()` (pure) so tests and packaged audits can detect the 0.5 s replay shape directly. Master-clock ownership is unchanged and now real: mpv = master for video, AudioEngine = master for audio-only (external clock provider), Timeline is observer only.

AUDIO REAL LOOP: fixed (root = pinned clock + one-sample restart). VIDEO REAL LOOP: fixed (root = epoch desync → permanent pending → re-seek feedback). Final confirmation requires the packaged EXE run below.

---

## AI APPLY DISAPPEAR ROOT CAUSE (Part C — human truth D)

**Two compounding bugs, both real, both reproduced on the actual provider graph** (`design-20260830-120718-526500.json`: graph `durationMs=3000`, text opacity `(0,0)(300,1)(2800,1)(3000,0)` on a 4200 ms cue):

1. **Graph duration ≠ cue span**: `CompiledLiveScene.sample` clamped media time to the *graph* duration and HOLD kept the last keyframe value — the designed exit `opacity=0` at 3000 ms persisted for the remaining 1200 ms of the cue. Measured pre-fix: text opacity 1.0 through t=2900, **0.0 at t=3100/3500/4100** (scene fully removed — transparent composites also actively remove the mpv overlay). Escape paths from the old optional clamp: the apply-time `except (TypeError, ValueError): pass` stored *unvalidated* graphs; the clamp's 90%-tail heuristic skipped early exits; nothing re-clamped after cue timing edits.
2. **Time-domain mismatch in the LIVE seed**: `_publish_advanced_live` seeded `sync_time` with the clock position in *source* ms while cue snapshots use *project* ms; in "mapped" playback the composited first frames could sample the wrong cue-local time and a transparent composite replaced the good static frame (the "correct for a few frames, then gone" shape).

### FIX — motion state machine + single compile owner

- `normalize_motion_graph_to_cue(graph, cue_duration_ms)` (pure, in `visual_design_graph.py`) maps the design-intent graph onto the real cue with **BEFORE_CUE → ENTRANCE → HOLD → EXIT → AFTER_CUE** semantics (`cue_motion_phase()` implements the state machine): entrance keeps its designed timing (capped at 60% of the cue), a declared exit — **including any tail opacity fade-out, wherever placed** — is re-anchored to the cue end, the hold stretches to fill the remainder, and a graph without an exit holds its readable value until the cue ends. **"Entrance completed" now means HOLD, never hidden. Only BEFORE_CUE and AFTER_CUE may be invisible.**
- This runs inside `CompiledLiveScene.compile(..., cue_duration_ms=…)` — the **single compiler** shared by AI cards, LIVE playback, and (via `normalized_visual_snapshot`) the Remotion/Fidelity/export path, so Card / Preview / LIVE / Export can no longer disagree.
- Apply-time: the try/except swallow is gone — an invalid graph fails the apply explicitly with a visible status message; the stored graph stays untouched design intent (no stale baked duration).
- The LIVE seed now maps source→timeline ms before `sync_time` when playback mode is "mapped".

CUE HOLD VISIBILITY: verified by `test_short_graph_with_exit_holds_visible_until_real_cue_end` (samples 0/50/200/500/1500/2800/3100/3500/4100/4200 on the real provider graph shape), `test_entrance_only_graph_holds_until_cue_end_without_exit`, `test_early_tail_fade_is_reanchored_to_cue_end`, and the pixel-level `test_live_pixels_remain_visible_through_hold_and_seek_reentry` (P8B suite).

---

## AI DESIGN ARCHITECTURE (Part D — human truth C)

The LLM already outputs a structured VisualDesignGraph (not preset names); the convergence came from the giant one-shot 3-variant request, safe-preset fallbacks, and no structural diversity gate. This round:

- **Variant roles are now mandated in both HTTP and CLI system prompts**: A typography-led, B shape/composition-led, C FX-led; no two variants may share panel primitive, decoration set, or motion-track structure; at least one variant must use a GLITCH/IMPACT effect layer wired to matching motion properties (rgb_offset / slice_offset / scanline_opacity / flicker / shake_x / shake_y); at least one must use panel `NONE` or `UNDERLINE_SLAB` — a background box is never the default answer.
- **Post-hoc diversity gate strengthened**: `validate_structural_variants` now requires ≥2 differing structural dimensions (panel / decorations / effects / motion tracks) between every pair, via the new `structural_distance()`. Color/font-only differences never count. The local fallback preset triple still passes.
- Engine FX vocabulary (12 panels + 6 decorations + GLITCH/IMPACT effects + 14 motion properties incl. rgb_offset/slice_offset/scanline_opacity/flicker/shake) is unchanged — the renderer already executes these; the round redirected the AI to actually use them instead of adding unrendered vocabulary.

DEEPSEEK REAL GENERATE: already succeeding (human-confirmed); diversity now constrained at prompt + validation level. Re-verification on live DeepSeek is user-side.
ANTIGRAVITY REAL GENERATE: reworked — see Part E. Not yet verified against the real `agy` CLI in this session.

## AI VARIANT STRUCTURAL DIVERSITY

Enforced twice: prompt-level role assignment + `structural_distance ≥ 2` pairwise gate (test `test_validate_structural_variants_rejects_one_dimension_difference`). Credentials/login were NOT touched.

---

## ANTIGRAVITY (Part E — human truth B)

- **Two-phase generation** (`_cli_two_phase_generate`): Phase 1 requests only `design_intent/visual_changes/motion_reason + 3 ArtDirectionSpecs` (≤3000 tokens, temp 0.85); Phase 2 compiles each direction separately into one `{"variant": graph}` (≤3500 tokens, temp 0.5). Four small requests replace the single giant JSON that pushed `gemini-3.7-flash-high` past 150 s. Progress is reported between phases (`phase=directions`, `phase=compile_A/B/C` advance the REQUESTING state and land in the design trace). The assembled payload feeds the exact same parser/validators/repair loop as the HTTP path.
- **CLI-specific timeout**: `ai_design_cli_timeout_seconds` (default **300 s**, settings default added) applies only to `antigravity_cli`/`grok_cli`; HTTP providers keep `ai_design_timeout_seconds` (150/45) untouched. Explicit caller deadlines always win.
- Streaming: the `agy` CLI emits one JSON document at process exit (`--output-format json`), so per-token streaming is not available; phase-level progress replaces the 150 s dead-air.

---

## UI CLEANUP (Parts F & G — human truth E/F)

- **SELECT BUTTON REMOVED**: yes. Cards now carry only `[播放动效] [应用] [保存]`. Clicking anywhere on the card selects it (`AIDesignVariantCard.clicked`); Apply/Save act on their own card's variant (`_apply_ai_variant` / `_save_ai_variant`) instead of the hidden select-first lambda chain.
- **Selected visual**: coral/accent border + soft accent surface via `QFrame#aiDesignVariant[selected="true"]` in the theme QSS (repolished dynamically); the first variant is selected by default.
- **TOOL ICON CENTERED**: yes — the context drawer tab bar now `setExpanding(True)` (and the responsive relabeler no longer forces it off), so the AI/Check/Style/Video/Clip/Media group shares the full drawer width instead of stacking left with a large right void. Icon size unchanged (26 px) per instruction.

---

## CLEAN-CODE RULES (Part H)

- No new manager classes were created; ownership was assigned to existing single owners (controller epoch, clock ack gate, compile-time cue binding).
- The apply path now **fails explicitly** on invalid graphs (visible status message) instead of `except: pass`.
- `sync_time` shrank to two branches (static / shared-compiler); `synchronize` decision logic extracted into pure `decoder_restart_required()`; cue binding into pure `normalize_motion_graph_to_cue()`.

## TESTS TARGETING ROOT CAUSE (Part I)

New `tests/test_p9a_r3_stability_motion.py` (17 tests):
- **Backward-jump detection** (`backward_replay_windows`): the 0.5 s loop shape `[0…500, 30, 130, 230, 30]` fails immediately; healthy forward playback passes; presentation clock never moves backward while playing.
- **Epoch desync**: pre-fix rejection (`seek_generation_not_ready`) then `seek_ack_timeout` recovery; `advance_generation_to` realignment; normal `seek_acknowledged`.
- **Motion persistence**: real-provider graph shape sampled across the whole cue; entrance-only hold; early-tail-fade re-anchor; overlong graph compression; state-machine phase boundaries; source graph never mutated.
- **Diversity**: structural distance semantics + one-dimension triples rejected + fallback triple accepted.
- **Antigravity**: 4-call two-phase contract, per-slot compile, 300 s CLI budget while HTTP keeps its own; one-shot preserved for HTTP.
- **Audio hysteresis**: single drift spike no restart; sustained drift restarts; hard conditions immediate.
- Updated: `test_studio_mpv.py` (reconnect never replays position commands), `test_studio_ai.py` (two-phase contract), `test_p8b_applied_motion.py` (normalizer replaces clamp), `p8b_runtime_audit.py` (apply stores design intent unchanged).

Full-suite result: see TESTS section addendum below.

---

## VERDICT TABLE

| Item | Status |
|---|---|
| LINES REMOVED (app) | ≈ 670 |
| LINES ADDED (app) | ≈ 600 |
| NET CODE CHANGE (app) | ≈ −70 |
| OBSOLETE PATHS REMOVED | 9 paths (listed above) |
| DUPLICATED STATE REMOVED | motion.graph mirror, apply-time clamp copy, actor-vs-clock epoch split, third sampler |
| PLAYBACK LOOP ROOT CAUSE | clock/actor seek-epoch desync after project switch → permanent `exact_seek_pending` → pin + re-seek |
| BACKWARD SEEK OWNER | pinned `_position_changed` + multitrack re-seek (video); audio decoder respawn (audio); IPC replay (packaged) |
| AUDIO REAL LOOP | fixed at root (clock fix + 2-sample restart hysteresis) |
| VIDEO REAL LOOP | fixed at root (epoch sync + 2.5 s ack timeout + replay guard) |
| AI APPLY DISAPPEAR ROOT CAUSE | graph duration < cue span with HOLD tail at opacity 0 (+ LIVE seed time-domain mismatch) |
| CUE HOLD VISIBILITY | entrance→HOLD enforced; exit anchored to cue end; only BEFORE/AFTER hide |
| MOTION STATE MACHINE | BEFORE_CUE/ENTRANCE/HOLD/EXIT/AFTER_CUE via `cue_motion_phase()` |
| DEEPSEEK REAL GENERATE | working (human-confirmed); diversity now prompt+validator constrained — re-verify live |
| ANTIGRAVITY REAL GENERATE | two-phase + 300 s budget implemented — needs live `agy` verification |
| AI VARIANT STRUCTURAL DIVERSITY | pairwise ≥2 structural dimensions, roles A/B/C mandated |
| SELECT BUTTON REMOVED | YES (card click selects; coral selected state) |
| TOOL ICON CENTERED | YES (expanding tab bar) |
| PACKAGED EXE VERIFIED | NOT VERIFIED this session — rebuild + run the real Video/Audio/Home/Studio seek/pause/hide-track cycle |
| USER VERIFIED | NOT VERIFIED |

## TESTS (full suite)

Runner caveat: this machine's offscreen Qt session still hits the known GDI font-abort (documented in project memory since P8C-R3), which hard-kills a pytest process (exit 127, no traceback) partway through large combined runs. The suite was therefore executed per-file / per-test.

**All 22 suites directly covering this round's changes pass green** (≈218 tests): `test_p9a_r3_stability_motion` (17 new), `test_playback_clock`, `test_studio_mpv`, `test_p8a_multitrack_playback`, `test_p8a_clip_time_mapper`, `test_p8c_audio_ownership`, `test_p8c_r2_state_audio_provider`, `test_p8c_r6_closure`, `test_p74_visual_design_graph`, `test_p74d_applied_visual_multitrack`, `test_p8b_applied_motion`, `test_p8b_art_direction`, `test_advanced_renderer`, `test_studio_render`, `test_studio_ai`, `test_studio_style_controller`, `test_studio_secondary_theme`, `test_theme_manager`, `test_p73c_runtime_stability`, `test_p73b_services`, `test_p9a_r2_final_user_gate`, `test_p9a_design_system`, plus `test_studio_ui` (74/74) and `test_ui_polish_round` (13/13) verified test-by-test.

Failures triaged as **not from this round** (all fail identically with this round's edits disabled, or touch modules this round never modified — they predate it on the uncommitted baseline): `test_environment_repair` (staging paths), `test_firered_llm_worker` (isolated interpreter), `test_module_layout` (subtitle_core.py size), `test_p25_2_12_2/3` (mixin structure), `test_p25_3b/3c/3d` (export layout width / snapshot recipe equality), `test_p25_3e::memory_frame` (timestamp-identity flake — proven pre-existing by disabling this round's diff), `test_p52_stage` / `test_p61_stage` (layout contracts), `test_p64_studio_runtime_style` (candidate buttons), `test_p65::cli_status` (Antigravity `2ByteASR_OK` readiness contract added by a prior round; test still fakes the old 2-call contract), `test_p65::real_provider_payload` (was already failing at the schema stage pre-round; this round's adapter fix advanced it to the prior CHEAP_MOTION quality gate), `test_p66` (Shift+R), `test_p4_stage::p51_endpoint` (order pollution — passes isolated), `test_p68_acceptance` ×4 (stacking/font-size contracts from the prior widget-stack restructure), `test_p74_media_pool_ui` (unmute volume restore — volume-state code untouched), `test_p71c::worker_serial` / `::legacy_shadow` (proven pre-existing by A/B-disabling this round's export normalization), `test_p0_live_dropdown` (test bridge), `test_p0_live_gui_driver` ×3 (missing `win` fixture), `test_release_readiness`, `test_review_features` (instance lock), `test_run_reentry_guard` ×10 (`MainWindow.jianying_txt` removed by a prior round), `test_secrets_and_hosts` ×2, `test_settings_and_reporting` ×2 (env-key precedence).

Regressions **caused and fixed within this round**: `test_p25_3e::paused_canvas` (pixmap identity → pixel equality under the unified compiler), `test_p71c::gradient_motion` (widget-opacity → sampled-opacity contract, plus a real sampler bug fixed: two tracks sharing `(target, property)` — an entrance/exit split — used to clobber each other's values; now before-window tracks defer and opacity combines by min, mirrored into the Remotion TSX sampler), `test_p73c::fallback_variant` (fake page stub), `test_p8c_r1` (alias guard rewritten as a tombstone test), `test_p68_subtitle_rendering` / `visual_design_variants` (diversity gate scoped to graph-native payloads; local fallback builder keeps its dedup-only check), and the p65 payload schema failure (real `_semantic_recipe` bug fixed: a Mapping-typed `outline` was iterated as a list and its `str()`-ified dict landed in stroke colors).

## RECOMMENDED HUMAN VERIFICATION SCRIPT (packaged EXE)

1. Open Video project → seek 5–10 times → leave to Home → open another project → seek → play ≥10 s: no 0.5 s replay, playhead never jumps back.
2. Audio-only project → same cross-project cycle → play ≥10 s: audio never rewinds.
3. Studio → AI 设计 → Generate (DeepSeek): three visibly different structures (one typography-led, one shape-led, one FX-led; not three rectangles).
4. Apply an AI design → play through the entire cue: art stays visible until the cue end, exit only at the end.
5. Antigravity generate: phases visible (directions → A/B/C compile), completes within 300 s.
6. Card click shows coral selection; tool icon row centered.
