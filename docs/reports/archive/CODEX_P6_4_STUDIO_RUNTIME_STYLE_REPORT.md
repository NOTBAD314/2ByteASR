# CODEX P6.4 Studio Runtime / Style Report

Date: 2026-08-24  
Repository: `C:\Users\12\Desktop\2ByteASR`  
Scope: P6.4 only; Export redesign was not started.  
Overall acceptance: **PARTIAL**

The formal `.venv-main\Scripts\pythonw.exe quick_start.py` P6.4 Runtime flow and Google Antigravity connection are accepted. Overall P6.4 remains `PARTIAL` because Grok Account OAuth is installed but not authenticated, and the API providers without credentials have not received live external acceptance. Source presence, focused tests, formal Runtime state, screenshots, and external-provider acceptance are reported separately.

## 1. Actual modified files

The checkout is a long-lived dirty tree with overlapping earlier phases. There is no clean P6.4 checkpoint, so an exact phase-only line-count diff cannot be derived honestly. The auditable P6.4 ownership/direct-change inventory is:

- `twobyteasr/ui.py`: atomic page switching; responsive homepage Provider settings; service/protocol UI; CLI detection, login, and test actions.
- `twobyteasr/ai_providers.py`: transport-aware Provider status, dynamic CLI model parsing, hidden CLI execution, Antigravity and Grok Account adapters.
- `twobyteasr/studio_workspace.py`: responsive Studio workspace, Empty Studio, zero-cue recognition entry, Tool Panel layout, non-native Transform interaction layer.
- `twobyteasr/studio_ui.py`: Runtime orchestration, media/ASR return flow, Fill Editor, recipe application/writeback, Transform synchronization, and candidate-add repair.
- `twobyteasr/studio_theme.py`: semantic Empty Studio/narrow-panel styling.
- `twobyteasr/studio_highlight_ui.py`: compact Clip Assistant and visible candidate actions.
- `twobyteasr/color_picker.py`: square SV picker, compact numeric controls, synchronized color state.
- `twobyteasr/studio_ai.py`: AI visual-design suggestions and variants.
- `twobyteasr/style_recipe.py`: validated `StyleRecipe`, `VisualStyleRecipe`, `MotionRecipe`, `ASSRecipe`, fill routing, and executable-code rejection.
- `twobyteasr/style_library.py`, `twobyteasr/style_presets.py`: Style Library UI and atomic user/AI preset persistence.
- `twobyteasr/ass_compiler.py`: safe ASS override compilation into the existing libass path.
- `twobyteasr/studio_project.py`: project recipe validation and same-project recognition output preservation.
- `twobyteasr/p64_runtime_audit.py`: environment-gated formal Runtime, screenshot, matrix, Provider, and visible-window acceptance driver.
- `tests/test_p64_studio_runtime_style.py`: P6.4 focused behavioral contracts, including visible geometry rather than object existence alone.
- `scripts/prepare_p64_runtime_fixture.py`: formal real-media fixture preparation.

No reset, checkout, clean, stash, deletion of untracked Studio Runtime files, batch formatting, or commit was performed.

## 2. Formal Runtime reproduction

Accepted full run: `tmp/p64-runtime/formal-full-20260824-r10/`.

- Entry: `.venv-main\Scripts\pythonw.exe quick_start.py`.
- Logical window: 1400 x 850; DPR 1.75; physical capture 2450 x 1488.
- Real FLV: 7,298,261 ms, 2560 x 1440.
- Result: `accepted=true`, `formal_runtime_checks_accepted=true`, `errors=[]`.
- Empty Studio, Provider, Color Picker, candidates, AI recipe/writeback, Transform, and stress conditions all passed their explicit Runtime checks.

Accepted final cold-start matrix: `tmp/p64-runtime/formal-startup-matrix-20260824-r4/`.

| Requested logical size | Captured physical pixels | Exact logical/physical | Cue H-scroll | Candidate H-scroll |
| --- | ---: | --- | ---: | ---: |
| 1366 x 768 | 2391 x 1344 | yes / yes | 0 | 0 |
| 1600 x 900 | 2800 x 1575 | yes / yes | 0 | 0 |
| 1920 x 1080 | 3360 x 1890 | yes / yes | 0 | 0 |
| 2560 x 1440 | 4480 x 2520 | yes / yes | 0 | 0 |
| 1400 x 850 | 2450 x 1488 | yes / yes | 0 | 0 |

Each matrix row is a separate formal cold start with `capture_mode=startup_geometry`. The same-process `r3` diagnostic matrix is invalid for acceptance because it accidentally used the Runtime-resize branch on this 168-DPI monitor.

## 3. Layout clipping root cause

The Tool Panel combined fixed/minimum content widths, one-line property rows, and widgets whose size hints propagated through a 320-420 px panel. The cue list also retained columns/actions that did not fit its narrow viewport. Empty Studio had a second problem: the same selector gave both labels large padding and a dashed border, inflating each label and clipping the lower help copy inside the drop zone.

The current layout uses resizable scroll content with minimum width 0, horizontal scroll disabled, compact stacked/form rows, responsive cue columns, a 2 x 2 review-action grid at narrow width, and a scale-to-fit preview. Empty Studio now has one dashed drop-zone frame, a wrapped title, import action, and a separate compact format note. The final screenshot and geometry checks prove all four Empty controls are inside the drop-zone rectangle. Candidate cards keep all four actions in their visible card rectangle. The five-size cold-start matrix reports zero critical horizontal scroll.

## 4. Page flicker root cause

Page changes previously mixed stacked-widget selection, header visibility changes, recursive language application, style/layout work, and intermediate paints. Walking the resident page tree on every switch produced a 50-140 ms stall in the affected path and allowed old/intermediate surfaces to paint.

`MainWindow._switch_page()` now polishes the target, commits `setCurrentWidget()`, and activates relevant layouts while updates are disabled, then re-enables updates and requests one repaint. `_page_changed()` translates each resident page only when its language marker is stale. The formal run switched Home, Workshop, and Studio 20 times with `page_switch_state_mismatches=0` and updates enabled after every transition. This is formal state/timing and screenshot evidence; no high-frame-rate video recording was made, so the report does not claim frame-by-frame video proof.

## 5. Child process flash root cause

The original P6.2 root cause was scattered direct child launches, especially FFmpeg thumbnail work that bypassed Windows hidden-process flags. P6.4 also exposed an insufficient acceptance boundary: interaction objects could exist without proving every Razor/T/Lock/Candidate path under stress. Candidate “加入剪辑” additionally had a Runtime `NameError`, which is fixed.

Current Studio/Provider/advanced-preview child work routes through the canonical hidden helpers (`CREATE_NO_WINDOW` plus `STARTF_USESHOWWINDOW / SW_HIDE` on Windows). The final stress run did not reproduce the reported flash: all 10 T, 10 Razor, 10 Lock, 5 Candidate Preview, and 5 Candidate Add operations completed, and the 10 ms top-level window monitor found zero visible FFmpeg/FFprobe/cmd/PowerShell windows.

## 6. Color Picker redesign

The previous tall dialog treated the SV plane as flexible vertical content, separated gradient controls from the picker, and spent space on oversized current/previous blocks and wide inputs. The new Fill Editor follows a compact Premiere-style hierarchy:

- mode, gradient bar, stop controls, then SV/hue/numeric body;
- height-for-width SV plane with a 300 x 300 minimum;
- small current/previous swatch and compact HSB/RGB/HSL/YUV/HEX controls;
- synchronized stop selection, selected color, alpha, and numeric values;
- no detached oversized preview blocks.

Formal evidence: SV is 424 x 424 (`ratio=1.0`); gradient bar top is 9, stop controls top is 65, picker top is 191, so both gradient controls are above and adjacent to the picker.

## 7. Provider UI architecture

`EndpointEditor` exposes distinct services: DeepSeek API, OpenAI API, Gemini API, Google Antigravity, Grok Account, xAI API, Custom OpenAI-Compatible, plus retained Bailian compatibility. API and CLI settings are separate stacked pages.

API mode owns Provider name, Base URL, scoped API key, model, protocol, JSON Mode, and Structured Output. Protocol choices are Auto, Responses API, Chat Completions, and OpenAI-compatible Chat; stream stays disabled because the current structured subtitle path is non-streaming. OpenAI defaults to `https://api.openai.com/v1` and the existing provider abstraction supplies the final route.

CLI mode owns installation status, account status, model, Detect CLI, official Login, installation guidance, and Test Connection. It does not read or store OAuth tokens. `ProviderConnectionTester` retains validated models; `EndpointEditor` refreshes the model combo, preserves a still-valid selection, and falls back to the first real model when saved state is invalid. Theme refresh applies semantic surface/input/text/control tokens to the actual embedded Runtime widgets.

## 8. Antigravity actual status

Google Antigravity is **ACCEPTED** in the formal `r10` run:

- CLI installed and OAuth session reported available.
- `agy models` returned 14 real model IDs, including tab-separated display-name output handled by the parser.
- selected model: `gemini-3.7-flash-high`.
- minimal request: `Return exactly: 2ByteASR_OK`.
- exact verified response: `2ByteASR_OK`.
- UI status: `连接正常 · 返回 2ByteASR_OK`.

Grok Account OAuth is **NOT ACCEPTED**. A final non-login validation reports `available=true`, `authenticated=false`, `CLI 已安装，尚未登录`, and zero models. No login flow was launched. OpenAI, Gemini, DeepSeek, xAI, and Custom Provider UI/protocols exist, but live external API calls are **NOT ACCEPTED** without credentials.

## 9. Studio ASR flow

When cue count is zero, the subtitle list now displays `暂无字幕`, `识别字幕`, and `导入 SRT / ASS` instead of forcing the user back to Home. Recognition opens a compact sheet with the current recognition roles/presets and offers either `使用当前识别方案` or `返回字幕识别主页配置`.

Returning to Home carries the current `media_path`, project path/ID, and a Studio-origin marker. Recognition output targets the same `.2byteproj`; `create_studio_outputs()` preserves project ID, styles, style recipes, render settings, Studio state, edit sequence, and history while replacing recognition cues/evidence. The focused same-project test proves the original project ID/style/tool-tab survive recognition output. This phase validates the flow and persistence boundary, not a new ASR Runtime model implementation.

## 10. AI StyleRecipe schema

AI Subtitle Design is one user-visible entry. AI output crosses a JSON-only contract rather than Python, JavaScript, React, Remotion source, or raw ASS. The validated layers are:

- `VisualStyleRecipe`: name, engine requirement, typography, fill, up to four strokes, glow, shadow, background, decorations, `MotionRecipe`, and `ASSRecipe`.
- `StyleRecipe`: renderer-neutral typography/layout/colors/outline/background/motion/word-highlight/effects/ASS storage.
- `MotionRecipe`: entrance, hold, exit, and bounded JSON keyframes.
- `ASSRecipe`: safe tag objects only.

Forbidden code/source/script keys, non-JSON values, excessive nesting/list sizes, invalid colors/ranges, and unknown top-level fields are rejected. The formal deterministic fixture is deliberately non-default: KaiTi 60, warm-white-to-coral gradient, two strokes, coral glow, bounce entrance, paper hold, fade exit, and safe ASS tags. Apply wrote the same font, fill, strokes, glow, and motion back into ordinary Style UI controls.

## 11. ASS render architecture

`ASSRecipe` accepts only structured, validated tags: `bord`, `shad`, `blur`, `c`, `3c`, `4c`, `fscx`, `fscy`, `frz`, `move`, `pos`, `fad`, `fade`, `t`, `clip`, `k`, `kf`, and `ko`. Values and tuple lengths are bounded; nested transforms may contain only safe child tags; raw ASS/code fields are rejected.

`ASSRecipe.to_override()` compiles these objects into libass-compatible override text. `ass_compiler.compile_ass()` validates the stored `StyleRecipe`, obtains the safe override, and emits it through the existing ASS event path. Native/simple recipes stay on the existing native/libass path; recipes requiring gradients, multi-layer visuals, decorations, or complex motion route to the advanced renderer while retaining readable Native/ASS fallback behavior. No arbitrary script execution was added.

## 12. Advanced Style migration

The visible Tool Panel is now `AI 设计 / 检查 / 样式 / 剪辑助手`; the duplicate user-facing Advanced Style card is hidden. The Style panel exposes Preview, Preset/Style Library, Text, Appearance, and Motion, while AI visual generation lives only under `AI 字幕设计`.

Compatibility code and stored `style_recipes` remain intentionally present. Existing recipe payloads validate on project load/save, `VisualStyleRecipe.from_style_recipe()` maps stored recipes into the unified editor model, and renderer routing still honors native versus advanced requirements. Applying an AI or saved recipe updates ordinary controls and persists the canonical recipe instead of hiding state in a renderer-only black box. Style Library persists complete style + motion + ASS payloads with built-in/custom/AI source metadata, favorite state, rename/delete behavior, and atomic replacement. Motion Library remains motion-specific.

## 13. Runtime screenshots

Accepted `r10` screenshots:

1. `01-empty-studio.png`: complete drop zone and zero-cue recognition actions.
2. `02-home-ai-settings.png`: themed formal Provider UI and Antigravity status.
3. `03-real-studio-style.png`: real FLV, cue list, video, Tool Panel, and Timeline.
4. `04-fill-editor.png`: square SV picker and gradient controls above it.
5. `05-clip-candidates.png`: larger candidate area with all four visible actions.
6. `06-ai-design-fixture.png`: structured non-default AI design fixture.
7. `07-style-ui-synced.png`: AI recipe values written back to ordinary Style UI.
8. `08-transform-overlay.png`: native video plus visible selection border/eight handles at 175% DPR.
9. `09-stress-complete.png`: post-stress formal Studio state.

Transform capture uses `PrintWindow+Qt-overlay`: the real main HWND (including native mpv) is captured with `PrintWindow`, the transparent Qt Tool overlay is captured from its actual Runtime widget, and the two real process-owned layers are composited by DPR/global HWND coordinates. The recorded overlay alpha bounds are non-empty. This avoids desktop-focus contamination without synthesizing UI state.

Earlier `r7`/`r9` desktop screen-bound Transform images are **invalid diagnostic captures** because they could capture another foreground window; they are not acceptance evidence. `r10` supersedes them. Matrix screenshots are under `tmp/p64-runtime/formal-startup-matrix-20260824-r4/<size>/screenshots/`.

## 14. Console-window instrumentation

Evidence: `tmp/p64-runtime/formal-full-20260824-r10/child-processes.jsonl` and `runtime-result-full.json`.

- 31 recorded child launches; every record has `hidden=true`.
- Binaries: `agy.EXE`, `ffmpeg.exe`, `mpv.exe`, `nvidia-smi`, and `remotion.cmd`.
- Purposes include FFmpeg capability/encoder/thumbnail/waveform, mpv preview, Antigravity version/models/request, and advanced cue preview stills.
- Five non-zero records are capability/encoder rejection or controlled preview shutdown records, not visible-console findings.
- Stress operations: 10 T, 10 Razor, 10 Lock, 5 Candidate Preview, 5 Candidate Add; every operation status is `ok`.
- Visible monitored process windows: 0; monitor error: empty; `stress_accepted=true`.

The monitor sampled relevant top-level windows every 10 ms during stress. This is formal observed evidence for this run, not a claim that future uninstrumented code can never regress.

## 15. Tests

Current post-fix verification:

- P6.4 focused: **14 passed**.
- P6.3 + P6.4 focused: **22 passed**.
- `py_compile` for the final P6.4 UI/audit/test files: passed.
- `git diff --check` for P6.4 ownership files: passed; only the existing `studio_ui.py` CRLF normalization warning remains.
- Formal full Runtime `r10`: accepted.
- Formal final five-size cold-start matrix `r4`: 5/5 accepted.

An earlier broad combined regression checkpoint in this phase finished **166 passed, 1 failed, 28 warnings**. The single failure is the known stale assertion `tests/test_studio_architecture.py::test_workspace_builder_retains_page_fields_and_qt_parent_hierarchy`, which ignores the already-present `studioVideoOverlayHost` wrapper. That broad suite was not rerun after the final narrow Empty/candidate/audit hardening; the affected P6.3/P6.4 focused suites and formal Runtime were rerun after those changes. The stale assertion was not rewritten to make the phase appear green.

## 16. Remaining issues

1. Overall P6.4 remains **PARTIAL** because Grok Account OAuth is **NOT ACCEPTED** (`CLI 已安装，尚未登录`). No login was initiated.
2. OpenAI, Gemini, DeepSeek, xAI, and Custom Provider have UI/protocol/source coverage but no live credentialed external acceptance in this phase.
3. Page switching has formal state/timing evidence and still screenshots, but no high-frame-rate video recording.
4. The stale Studio architecture parent-chain test remains red and should be reconciled in a separately scoped test-maintenance pass.
5. Exact phase-only diff statistics remain unavailable because the repository has no clean P6.4 checkpoint and contains overlapping dirty/untracked Runtime work.
6. Final Windows process sweep at `2026-08-24T11:12:00+08:00`: **0 processes** across `2ByteASR`, `python`, `pythonw`, `mpv`, `ffmpeg`, `ffprobe`, `agy`, and `grok`; no formal Runtime/provider child was left running.

P6.4 stops here. Export redesign and unrelated ASR Runtime model work were not started.
