# CODEX P6.3 Theme / Highlight / Provider Report

Date: 2026-08-23  
Repository: `C:\Users\12\Desktop\2ByteASR`  
Scope: P6.3 only. P6.2 media-ingest behavior was regression-tested and left intact. No reset, checkout, clean, stash, deletion of untracked Studio modules, batch formatting, or commit was performed.

Acceptance is mixed: the P6.3 implementation is substantially present and connected to Runtime; the formal `quick_start.py` click-through and external subscription-provider calls are **NOT ACCEPTED**. This report uses source call paths, focused tests, a headed QWidget harness, real XML, and the existing P6.2 real-dependency harness. It does not treat static presence as formal GUI acceptance.

## 1. Actual modified files

The worktree is a long-lived dirty tree with overlapping prior phases, so an exact phase-only diff cannot be derived honestly. The files directly owning the P6.3 behavior are:

- `twobyteasr/theme_manager.py`: global theme selection, semantic application QSS, read-only-settings fallback, dialog/input propagation, and refresh dispatch.
- `twobyteasr/ui_theme.py`, `twobyteasr/main_ui_theme.py`, `twobyteasr/qss_retheme.py`: four `ThemeDefinition` values and tokenized QSS retheming.
- `twobyteasr/model_workshop.py`: Workshop semantic surfaces and theme-aware detail/cards.
- `twobyteasr/ui.py`, `twobyteasr/ui_recognition.py`: homepage hierarchy, compact/large recognition cards, media helper styling, Term Library page styling, and theme refresh hooks.
- `twobyteasr/studio_theme.py`, `twobyteasr/studio_workspace.py`: Studio Tool Panel/theme propagation and removal of the stale persisted-Slate override.
- `twobyteasr/timeline_theme.py`: painted Timeline palettes for Warm, Plum, Lavender, and Slate.
- `twobyteasr/studio_danmaku.py`, `twobyteasr/studio_highlight_analyzer.py`, `twobyteasr/studio_highlight_ui.py`, `twobyteasr/studio_edit_sequence.py`: local danmaku scoring, two-pass candidate pipeline, candidate schema/UI, source auto-detection, overlap merge, and worker cancellation.
- `twobyteasr/ai_providers.py`: `AIProvider`, `AITransport`, OpenAI-compatible HTTP, Antigravity CLI, and Grok CLI adapters.
- `tests/test_p63_theme_highlight_providers.py`, `tests/test_theme_manager.py`, `tests/test_timeline_theme.py`: focused P6.3 contracts.
- `tmp/p63-runtime/verify_p63_headed.py`, `tmp/p63-runtime/headed-result.json`, and the 24 PNG captures: headed evidence only, not formal-entry acceptance.

The broader untracked `twobyteasr/studio*.py` set remains live Runtime source and was not deleted or cleaned.

## 2. Theme propagation root cause

Before P6.3, the global theme only covered part of the MainWindow. Workshop, AI settings, Term Library/Manage Batch Libraries, and several Studio surfaces retained local Warm/Plum literals. A particularly visible mixed-theme path was the embedded Highlight panel: `apply_secondary_surface_theme(page.highlight_panel)` captured persisted Slate QSS when the panel was constructed, then remained attached while the application theme changed.

The current path is:

```text
quick_start.py
  -> run_desktop_app
  -> MainWindow
  -> apply_application_theme(app, key)
       -> QPalette + app QSS + tokenized secondary/studio QSS
       -> refresh_theme_palette() on existing MainWindow/pages/widgets
```

`ThemeDefinition` supplies semantic app/surface/input/border/text/accent/status/control/timeline tokens. `timeline_palette()` now resolves through the canonical `theme_key()` rather than a stale stylesheet guard. On this Windows session HKCU QSettings was readable but not writable; `theme_manager` now keeps a process-local selection only for that exact settings backend, while writable INI settings still round-trip normally.

Theme-specific local hardcoded geometry was also removed where it changed layout: the global semantic sheet no longer imposes minimum button/card heights, and the recognition card owns its Python height profiles. This fixed the order-dependent homepage regressions without changing P6.2 behavior.

Status: **IMPLEMENTED for the tested widget/page paths; formal four-theme quick_start acceptance NOT ACCEPTED.**

## 3. Recognition hierarchy before / after

Before, the homepage spent attention on header/update/current-plan helper text and outline buttons. The three model cards were visually close in weight, and the primary card could lose its intended prominence.

After:

- `识别方案` is the right-column anchor.
- `主力转写 / MOSS` is the primary card with accent-soft surface and stronger border.
- `字幕时间轴 / FireRedASR2-AED` is secondary.
- `文字复核 / Qwen3-ASR` is tertiary.
- Current plan and target selectors are compact and above the cards.
- The model-name slot is exactly two current-font line spacings, so long names remain readable without vertical clipping or per-theme drift.
- Compact/normal/large/extra-large profiles are bounded by available card height and width; primary weight remains 12:10:10 while all cards retain shared row alignment.

Headed Warm evidence is `tmp/p63-runtime/warm-main.png`; the same capture exists for Plum, Lavender, and Slate. Focused responsive-card and information-architecture tests pass in the final run.

## 4. Highlight algorithm before / after

Before, the UI label implied `livestream-clip-finder` integration, but the effective behavior was largely prompt text and/or subtitle-density intuition. Overlapping ranges could remain separate and local fallback candidates were indistinguishable.

After, the Runtime algorithm is two-pass:

1. Parse XML through `studio_danmaku.parse_danmaku_xml`.
2. Use 10-30 second windows; recordings at least 45 minutes use 30 seconds.
3. Aggregate raw/effective counts, filter promotional/fixed phrases, calculate a nearby-window baseline and density spike, count funny/chaos reactions, keywords, and representative comments.
4. Recall only high-spike windows. Subtitle text is aligned only to those windows; subtitle density is not a score.
5. Optionally send the bounded candidate payload to an AI provider for structured ranking.
6. Parse structured fields, backfill local evidence, and merge overlapping candidates using overlap NMS.
7. Fall back to honest local titles/reasons when AI is unavailable.

The local score is deliberately differentiated; it is not a list of `100 / 100 / 100`. Candidate cards show grade, score, time range, title, evidence reason, and Preview/Add/Ignore/Details actions. The details schema carries hook, danmaku evidence, subtitle evidence, edit direction, subtitle emphasis, risk notes, and category.

## 5. Skill integration call path

The actual skill read for this phase was:

`C:\Users\12\.codex\skills\livestream-clip-finder\SKILL.md`

and its referenced script:

`C:\Users\12\.codex\skills\livestream-clip-finder\scripts\analyze_danmaku.py`

The UI/runtime call path is:

```text
HighlightAssistantPanel._analyze
  -> SubtitleStudioPage._analyze_highlights
  -> HighlightAnalyzeWorker.run (QThread)
  -> analyze_highlights
       -> HighlightSkillAdapter.discover
       -> parse_danmaku_xml
       -> discover_local_candidates
            -> aggregate_danmaku / local_spike_windows
       -> rank_candidates_with_llm (only recalled windows)
       -> parse_highlight_payload
       -> merge_overlapping_candidates
```

The skill file is not modified. `HighlightSkillAdapter` discovers and records the skill path/prompt context, while the scoring itself is implemented in Runtime rather than pretending that putting the entire Markdown file into a prompt is an algorithm integration.

The standalone skill script was also run against the real XML with UTF-8 output. Its raw top windows include a `02:01:30-02:02:00` sign-off spike; the Runtime analyzer additionally filters fixed promotional/sign-off phrases before ranking, so its product candidate ranking is intentionally different from the raw script list.

## 6. Candidate scoring example

Real XML:

`H:\record\Bilibili\Bilibili\企鹅带带北极熊\2026-08-23 19-50-33 狗熊：世界任务最后一部分.xml`

Runtime headed result (`tmp/p63-runtime/headed-result.json`):

| Field | Top candidate |
|---|---|
| Range | `00:07:00-00:07:30` |
| Score | `96` |
| Effective/raw | `8/15` |
| Nearby baseline | `4.0` |
| Density spike | `2.0x` |
| Funny reactions | `18` |
| Surprise/chaos | `10` |
| Filtered fixed/promotional | `7` |
| Local title | `搞笑反应高峰 · 如何呢` |

The other recalled candidates were scored `80`, `78`, and `72`, demonstrating score separation. The headed candidate card visibly showed the score, range, title, density/reaction reason, and Preview/Add actions in both Warm and Slate captures. This is evidence of the local pass and UI; the harness explicitly reports `AI 排序未完成` and did not call an external AI service.

Status: **IMPLEMENTED local Runtime pass; AI rank path present but external AI result NOT ACCEPTED.**

## 7. Provider architecture

`twobyteasr/ai_providers.py` defines:

- `AIProvider`: `validate`, `complete`, and `structured_complete` contract.
- `AITransport.OPENAI_COMPATIBLE`, `ANTIGRAVITY_CLI`, and `GROK_CLI`.
- `OpenAICompatibleProvider`: retains the existing DeepSeek/custom HTTP behavior through the existing endpoint/key configuration.
- `AntigravityCLIProvider`: official `agy` executable discovery, hidden subprocess, JSON output, optional `--json-schema`, timeout, stderr/non-zero/auth handling.
- `GrokCLIProvider`: official `grok` discovery, hidden headless request, JSON output, timeout, stderr/non-zero/auth handling.
- `ProviderConnectionTester`: runs validation in a `QThread`, so CLI model/auth checks are not performed on the Qt GUI thread.

Highlight ranking and AI Cleanup obtain a provider through `provider_for_stage`; grouping retains the existing OpenAI-compatible path and selects the abstraction for non-HTTP transports. CLI cancellation is pollable and terminates the child process tree. HTTP `requests.post` cancellation is **not** hard cancellation and is not reported as such.

Status: **IMPLEMENTED as an abstraction/factory and connected to existing workflows; subscription provider runtime acceptance remains NOT ACCEPTED.**

## 8. Antigravity auth/runtime evidence

`where agy`/PowerShell command discovery found no installed `agy` executable. No login was initiated, no browser cookie or OAuth token was read, and no credential was stored.

Required truthful status: **ANTIGRAVITY RUNTIME NOT ACCEPTED**.

The adapter is code-present only: it would invoke the official CLI session and pass a JSON schema, but this machine provided no real CLI to execute.

## 9. Grok OAuth/runtime evidence

`C:\Users\12\.grok\bin\grok.exe` is installed. `grok models` returned:

`You are not authenticated.`

The command also warned that no auth credentials were available for the CLI proxy. No `grok login` flow was started and no OAuth token, refresh token, or cookie was read or stored.

Required truthful status: **GROK OAUTH RUNTIME NOT ACCEPTED**.

The adapter is code-present only. It does not claim that a SuperGrok subscription is equivalent to an xAI API key.

## 10. Tests

Final focused/combined command:

```text
python -m pytest -q \
  tests/test_p63_theme_highlight_providers.py \
  tests/test_theme_manager.py tests/test_timeline_theme.py \
  tests/test_studio_secondary_theme.py tests/test_ui_design_system.py \
  tests/test_ui_information_architecture.py tests/test_ui_motion.py \
  tests/test_ui_polish_round.py tests/test_home_responsive_cards.py \
  tests/test_p1_library_layout.py tests/test_model_workshop.py \
  tests/test_p62_media_ingest.py
```

Result: **117 passed, 1 failed, 2 warnings**.

The one failure is the pre-existing `test_header_mascot_tracks_header_height_and_reaches_divider`: observed `85`, expected `96`. It reproduces independently and was not caused or repaired in P6.3. The warnings are the existing QColor deprecation plus repeated offscreen `ProgressPhaseCard` stylesheet parse warnings from the broader dirty UI tree; the latter is a remaining issue, not hidden by this report.

Additional evidence:

- P6.2 real-dependency runtime: `tmp/p62-runtime/runtime-result.json`.
- P6.2 child process log: `tmp/p62-runtime/child-processes-harness.jsonl`; 18 records, all `hidden=true`, `visible_window_count=0`.
- P6.2 result retained async loading, media READY, waveform READY, unique XML binding, lock/Razor, Undo/Redo, save/reopen, and thumbnails.
- P6.3 headed harness: `tmp/p63-runtime/headed-result.json`; 24 captures across four themes.
- `py_compile`/`compileall`: passed.
- `git diff --check`: passed; output only reports pre-existing CRLF normalization warnings.

## 11. Headed screenshots

Evidence level is explicitly:

`headed QWidget.grab harness; not formal quick_start.py screenshots`

The harness saved Main, Workshop, Term Library, Project Library, Studio, and Studio Candidates for each of:

- `tmp/p63-runtime/warm-*.png`
- `tmp/p63-runtime/plum-*.png`
- `tmp/p63-runtime/lavender-*.png`
- `tmp/p63-runtime/slate-*.png`

Observed in the captures:

- Workshop detail/cards follow dark themes instead of reverting to white Warm surfaces.
- Slate media helper and controls remain readable.
- Model names fit their two-line slots.
- Studio Clip Assistant has no horizontal candidate overflow; the actions fit a narrow panel.
- Candidate card displays `强烈推荐 96`, `07:00-07:30`, `搞笑反应高峰 · 如何呢`, density/reaction evidence, and actions.
- Global Studio `剪辑助手` entry is hidden while an active Studio project is open.
- Auto source status is `字幕 + 弹幕` for the XML-plus-subtitle fixture.

These are headed harness captures, not proof that the formal user entry flow was clicked successfully.

## 12. Remaining issues

1. **Formal entry NOT ACCEPTED.** `.venv-main\\Scripts\\pythonw.exe quick_start.py` cold-start logs show successful imports and a responsive application process in prior attempts, but Computer Use could not activate the frameless Qt window (`SetIsBorderRequired failed: 不支持此接口 (0x80004002)`). Therefore the required real click path `主页 -> 工程库 -> 新建空工程 -> 导入媒体 -> Studio` and the formal Warm/Plum screenshot matrix remain unaccepted.
2. **Antigravity NOT ACCEPTED** because `agy` is not installed.
3. **Grok OAuth NOT ACCEPTED** because the installed CLI is unauthenticated.
4. The headed harness intentionally used local fallback and did not claim an external AI-ranked candidate.
5. `ProgressPhaseCard` emits stylesheet parse warnings in the broader dirty UI path and should be isolated in a later cleanup pass.
6. The Mascot header baseline remains red (`85 != 96`) and is outside P6.3 scope.
7. `QWidget.grab()` does not capture the native mpv child surface; the P6.2 screenshot therefore proves Timeline/waveform state, not a native video-frame pixel acceptance.
8. The standalone skill script can rank raw sign-off/promotional spikes unless its caller applies the product-level fixed-message filtering; the integrated Runtime does apply that filtering and records it in evidence.

P6.3 stops here. No Full Studio ASR or Export redesign was started.
