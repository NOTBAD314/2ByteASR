# P22 Scoped Acceptance Report

Date: 2026-08-18

## Completed

- P22.6 Glossary automatic learning candidates
  - Learns only from stable, manual Studio text edits.
  - Extracts compact term replacements and rejects sentence rewrites, punctuation-heavy edits, AI-origin edits, and one-off edits.
  - Promotes a mapping after 3 occurrences; stores project, speaker, nearby context, first/last seen, count, origin, and status.
  - Supports multi-select accept into the current project glossary or current Profile glossary, plus persistent ignore.
  - Exact mappings already present in the selected glossary are filtered from the suggestion UI.
- P22.7 Project / Game Profile
  - Versioned CRUD store with create, save-as, rename, delete, update, select, and apply controls on the recognition page.
  - Stores configuration references only: plan, three ASR roles, LLM state/reference, glossaries, language, mono/bilingual, style/render presets, export format, and review threshold/strategy.
  - Restores the last selected Profile and honors a reopened project's `studio_state.profile_id`.
  - Recommendations use explicit selection, current project, same directory, glossary association, then recent use. No game-type guessing.
- P22.3 Empty State and teach-on-use
  - Studio, term library, recognition history, recent projects, and priority review now have actionable empty states.
  - One-time contextual banners cover Studio, Razor, and priority review shortcuts.
  - Settings includes `重置教学提示`.
- P22.8 Speaker Manager only
  - Displays color, name, Cue count, total duration, and default subtitle Style.
  - Supports rename, color, default Style, merge, and assigning selected Cues.
  - Speaker mutations share the Studio Undo stack and refresh the timeline, list, Style mapping, and saved project atomically.

## Not Implemented

- Representative speaker audio samples were optional and were not added; this avoids adding a second playback path without evidence it is needed.
- Command Palette, Smart Timing Align, Timeline Overview/Minimap, Scene Detection, new ASR models, new render features, and new Style features remain deferred as requested.

## Storage

- `%LOCALAPPDATA%\2ByteASR\SubtitleStudioPreview\glossary-learning.json`
  - `schema_version`
  - `candidates[]`: `id`, `original_term`, `corrected_term`, `occurrence_count`, `projects[]`, `speakers[]`, `contexts[]`, `first_seen`, `last_seen`, `origin`, `status`, plus acceptance/ignore metadata.
- `%LOCALAPPDATA%\2ByteASR\profiles.json`
  - `schema_version`, `last_selected_profile_id`
  - `profiles[]`: configuration references, directory associations, use count, and timestamps.
- `%LOCALAPPDATA%\2ByteASR\SubtitleStudioPreview\teach-hints.json`
  - `schema_version`, `seen` timestamp map.
- Accepted suggestions continue to use `%LOCALAPPDATA%\2ByteASR\learned_game_terms.json` through the existing confirmed-term API.
- `.2byteproj` remains schema version 1. Only `studio_state.profile_id` records the selected Profile preference; original ASR evidence is unchanged.

## Acceptance

- A: Three manual `那维来特 -> 那维莱特` corrections produced a pending suggestion; explicit acceptance added it to `原神` with `origin=自动学习建议（用户确认）`.
- B: `原神` Profile survived store restart with all model, glossary, style, render, export, and review references intact.
- C: Isolated new-user Studio/history/recent-project states rendered correctly; term-library empty copy is `让识别更懂你的游戏`.
- D: First display was true, second display false, and Reset restored display; a real Studio banner test covers the widget path.
- E: `S01` was renamed to `主播`, `S03` merged into `S01`, the project was saved/reloaded consistently, then Undo restored speakers, Cue references, and timeline tracks.

Structured evidence: `tmp/p22-acceptance/acceptance-report.json`

## Screenshots

- `screenshots/p22/p22-profile.png`
- `screenshots/p22/p22-glossary-learning.png`
- `screenshots/p22/p22-studio-empty-teach.png`
- `screenshots/p22/p22-history-empty.png`
- `screenshots/p22/p22-speaker-manager.png`

## Regression Tests

- New data/command acceptance: 16 passed.
- Studio project/UI/review/AI regression: 47 passed, 2 existing Qt deprecation warnings.
- Main UI/term/history/recognition regression: 47 passed.
- Final affected-path reruns after layout polish: 11 passed and 15 passed.
- Python compilation and targeted `git diff --check`: passed.

## Performance Guard

Final isolated Qt run:

- Cold Start: 1131.324 ms (guard: 3000 ms)
- Page Switch: p95 31.989 ms (guard: 100 ms)
- Studio Open: p95 13.292 ms (guard: 500 ms)
- Cue Select: p95 4.095 ms (guard: 20 ms)
- Timeline Playback update: p95 1.345 ms (guard: 20 ms)

All guards passed. No obvious performance regression was observed. Profile and glossary stores load small versioned JSON files and do not scan recognition history on startup.

Machine-readable RC snapshot: `P22_RC_BASELINE.json`.
