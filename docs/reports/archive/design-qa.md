# 2ByteASR Runtime Recovery UI Design QA

## Evidence

- Full source visual truth: `C:\Users\12\AppData\Local\Temp\codex-clipboard-b598ae09-4e47-4f26-accc-b7c839a564b5e71.png`
- Focused active-card source: `C:\Users\12\AppData\Local\Temp\codex-clipboard-1561d967-1c8e-42d6-b9d2-4de5925b5e71.png`
- Failure-state source: `C:\Users\12\AppData\Local\Temp\codex-clipboard-f29facee-e4e2-44ba-bcdc-45ab7ed8657d.png`
- Rendered implementation: `C:\Users\12\Desktop\2ByteASR\tmp\2byteasr-progress-recovery.png`
- Full same-input comparison: `C:\Users\12\Desktop\2ByteASR\tmp\2byteasr-progress-recovery-compare.png`
- Focused active-card comparison: `C:\Users\12\Desktop\2ByteASR\tmp\2byteasr-active-card-compare.png`
- Viewport/state: Windows desktop client, 1180 × 840 logical client area at active display density; one media item, stage 8/11 active, recovery capability visible in task dynamics.
- Full source pixels: 2067 × 1523. Implementation pixels: 2065 × 1470.
- Focused source pixels: 501 × 259. Focused implementation crop was proportionally fitted into the same 501 × 259 slot.
- Density normalization: full captures were proportionally fitted into two 1024 × 754 slots on one 2048 × 754 canvas; no content region was cropped. The focused comparison uses a 1002 × 259 side-by-side canvas.

## Findings

- No actionable P0/P1/P2 issue remains.
- Fonts and typography: Microsoft YaHei UI and the existing brand/stage/status hierarchy remain unchanged. Titles, phase metadata, recovery copy, timer, and console output are legible without clipping at the supported minimum window.
- Spacing and layout rhythm: hero, progress bar, four phase cards, current stage, rounded task cards, full log, and persistent cancel action retain the established grid. Removing the external Python console restores the intended unobstructed composition.
- Colors and visual tokens: the active phase now follows a closed `ivory → amber → ivory` 1800 ms keyframe loop with `InOutSine` easing. The start and end colors are identical, eliminating the visible yellow-to-white snap while retaining the source's green/amber semantic system.
- Image quality and asset fidelity: the supplied raster icon remains sharp and confined to the application/header slot. QtAwesome supplies all workflow and recovery icons; no emoji, placeholder, CSS drawing, or custom SVG was introduced.
- Copy and content: task dynamics includes a concise `自愈` state explaining that abnormal grouping falls back to source reconstruction and revalidation. The full diagnostic console remains available without launching a second visible window.
- Interaction and state: active phase pulse, running dots, determinate progress glide, precise elapsed timer, hover elevation, press feedback, cancellation, and structured recovery events all preserve explicit text states for readability.
- Accessibility: state is communicated by text and icon as well as color. Contrast remains sufficient on ivory, amber, green, and charcoal surfaces; keyboard and focus behavior is unchanged.

## Full-view Comparison Evidence

- `2byteasr-progress-recovery-compare.png` places the obstructed source capture and the revised implementation in one image. The left side shows `.venv-moss\Scripts\python.exe` covering the task and log regions; the right side shows the same progress layout fully visible with the process output integrated into the existing log panel.
- The implementation keeps the requested structure, radii, palette, percentage hierarchy, and persistent cancel action. The only large composition difference is the intentional removal of the stray process window.

## Focused Region Comparison Evidence

- `2byteasr-active-card-compare.png` shows the supplied active local-recognition card and the rendered active correction card at comparable scale. Radius, border weight, icon ring, title/subtitle/state hierarchy, and amber midpoint fill are consistent.
- Motion cannot be proven by one bitmap, so the visual comparison is supplemented by an automated keyframe assertion: positions 0 and 1 use the same color, position 0.5 uses the amber highlight, and the animation is running.

## Comparison History

1. Source evidence contained two P1 runtime usability issues: a visible MOSS Python console obscured most of the application, and the active card snapped from amber directly back to white at the animation loop boundary.
2. The subprocess launcher was centralized behind Windows `CREATE_NO_WINDOW` plus hidden startup information and applied to MOSS, FFmpeg/FFprobe, taskkill, and optional FireRed review processes. A real `.venv-moss` child-process probe reported zero visible top-level windows.
3. The pulse was changed from a one-way repeating animation to a closed three-keyframe 1800 ms loop. Automated motion tests verify equal start/end colors and a distinct midpoint.
4. Post-fix visual evidence shows the full application unobstructed and the active card at its amber midpoint. No actionable P0/P1/P2 issue remains.

## Primary Interactions and Runtime Checks

- Structured recovery events render as rounded `自愈` task cards with a shield icon.
- The original 659.23-second failing audio was rerun with recognition caches. Three fuzzy overlapping MOSS duplicates were removed, strict per-speaker text conservation passed, 240 cues were written, and the task completed successfully in 27 seconds.
- Automatic source reconstruction remains available for future text-conservation failures; it revalidates rather than bypassing safety checks.
- The hidden MOSS subprocess probe found `VISIBLE_TOP_LEVEL_WINDOWS []`.
- 76 automated regression tests pass.

## Follow-up Polish

- P3: a future reduced-motion preference could replace the pulse with a static amber active state. Current motion is subtle, slow, and never the sole status signal.

final result: passed

---

## 2026-08-11 Model Icons, Ratings, And Downloadable Candidates

### Evidence

- Timeline render: `C:\Users\12\Desktop\2ByteASR\assets\screenshots\ui-concepts\model-workshop-icons-timeline.png`
- Review render: `C:\Users\12\Desktop\2ByteASR\assets\screenshots\ui-concepts\model-workshop-icons-review.png`
- Viewport/state: 1440 x 960, production PySide6 model workshop, timeline and review tabs.
- Capability references: official Qwen3-ASR, FireRedASR2S, FunASR, faster-whisper, and Whisper model documentation.
- Downloader reference: read-only inspection of the locally installed LazyTyper executable, manifests, and download logs.

### Findings

- Every model card now uses a distinct, license-safe QtAwesome pictogram on a restrained color tile; no third-party application artwork was copied.
- Accuracy and speed use compact five-step dot scales with text labels and explanatory tooltips. They are product-selection guidance, not presented as cross-hardware benchmark results.
- Timeline choices now include FireRedASR2-AED, Paraformer Large, Whisper large-v3-turbo, and Qwen3-ForcedAligner 0.6B. Review choices now include Qwen3-ASR 1.7B, SenseVoice Small, Whisper large-v3-turbo, and Fun-ASR Nano 2512.
- Adapter-pending candidates are downloadable but remain explicitly labelled “接入中” after installation; they cannot silently replace a working runtime backend.
- Card density remains readable at four items per viewport. The pictograms and rating badges improve scanability without introducing a dark SaaS-market visual language.
- The downloader now mirrors the useful reliability principles observed locally in LazyTyper: concurrent source probing, fastest-source selection, ranged chunks, resumable partial files, automatic source fallback, and SHA-256 verification.
- Visual inspection found no clipping, cold-gray regression, excessive shadow, or competing visual emphasis in either tab.

final result: passed

---

## 2026-08-11 Term AI Builder, API Market And Download Sources

### Evidence

- API model-market render: `C:\Users\12\Desktop\2ByteASR\assets\screenshots\ui-model-workshop-api.png`
- Independent term-library render: `C:\Users\12\Desktop\2ByteASR\assets\screenshots\ui-term-library-ai.png`
- Source-aware downloader render: `C:\Users\12\Desktop\2ByteASR\assets\screenshots\ui-model-download-sources.png`
- States: 1440 x 960 API filter with Qwen selected; 980 x 690 term manager with one independent game selected; 760 x 520 pre-download source selection.

### Findings

- No actionable P0/P1/P2 issue remains in the three changed views.
- The current-game marker is derived from the game selected on the recognition page; browsing another game's library now restores the explicit “用于本批字幕” action instead of leaking a stale selected state.
- The term manager explains canonical hints and explicit wrong-to-right mappings in plain language. New games expose one-step “添加并 AI 建词”; existing games retain an explicit rerun action. Search-produced terms are labelled as AI candidates and remain evidence-gated rather than unconditional replacements.
- The redundant workshop “下载与更新” navigation item is removed. The global header remains the single update entry.
- The API role contains functional DashScope Qwen, Groq Whisper, OpenAI Transcribe, and custom OpenAI-compatible presets. SenseVoice Small, Paraformer Large, and local Whisper are visible but honestly disabled as not yet wired into the runtime.
- Model downloads no longer start before the user can choose a source. Auto, ModelScope, HF domestic mirror, and HF official are visible, mutually exclusive, and forwarded to the PowerShell downloader; the persistent log and retry flow remain intact.
- The established warm-neutral surfaces, muted sage state color, round controls, restrained borders, and three-column proportions remain consistent. No clipping or black native-popup artifacts are visible.
- Targeted tests passed (27), followed by the complete suite (214).

final result: passed

---

## 2026-08-11 Model Workshop Production Balance Refinement

### Evidence

- Current-combination reference: `C:\Users\12\AppData\Local\Temp\codex-clipboard-97b26f27-4191-488d-8a0f-c1daaa79fa6e.png`
- Rendered PySide6 implementation: `C:\Users\12\Desktop\2ByteASR\assets\screenshots\ui-concepts\model-workshop-pyside-v2.png`
- State: 1440 x 960, model workshop, primary-transcription tab active, MOSS selected.

### Findings

- The workshop-local Logo and `2ByteASR` wordmark were removed; the global application header is now the single brand identity.
- The left combination card now matches the reference hierarchy: title and recommendation badge, divider, then three role/model/status rows. Status remains understandable without relying on color alone.
- Column proportions were rebalanced from 220 / flexible / 330 px to 230 / flexible / 390 px, with a 450 px center minimum. The detail panel now has enough width to act as the third primary column without crowding the model list at the supported minimum window size.
- The same warm-neutral tokens, borders, radii, typography hierarchy, and restrained green accents remain consistent across all three columns.
- The reference and implementation were reviewed together. No visible clipping, duplicated branding, broken padding, or actionable P0/P1/P2 mismatch remains.
- Targeted UI/model-workshop tests passed (17), followed by the complete test suite (206).

final result: passed

---

## 2026-08-11 Model Workshop Production PySide6 Migration

### Evidence

- Selected visual truth: `C:\Users\12\Desktop\2ByteASR\assets\screenshots\ui-concepts\model-workshop-final.png`
- Production implementation: `C:\Users\12\Desktop\2ByteASR\assets\screenshots\ui-concepts\model-workshop-pyside.png`
- Existing-workbench entry state: `C:\Users\12\Desktop\2ByteASR\assets\screenshots\ui-settings-with-workshop.png`
- Same-input comparison: `C:\Users\12\Desktop\2ByteASR\tmp\model-workshop-pyside-comparison.jpg`
- Comparison page: `C:\Users\12\Desktop\2ByteASR\tmp\model-workshop-pyside-comparison.html`
- Source pixels: 1440 x 1024. Production pixels: 1440 x 960. Both captures use device scale factor 1.
- State: desktop, Chinese, primary-transcription role active, MOSS selected, installed/configured model state read from the project.
- Density normalization: the full source and implementation are aspect-fitted side by side into equal-width regions on a 1440 x 900 comparison viewport. The 64 px height difference is expected because the production application retains its global workbench header.

### Findings

- No actionable P0/P1/P2 issue remains.
- Fonts and typography: the existing Source Han Sans UI stack remains the production baseline. Display sizes follow the accepted mock, while the global and workshop wordmarks use a separately enlarged `2` so the first character no longer appears optically smaller. Model names, metadata, buttons, and descriptions remain readable without clipping.
- Spacing and layout rhythm: production preserves the three-column structure, role filters, search, model cards, current-combination summary, and full-height detail panel. The Qt page uses its existing global header rather than duplicating the prototype's standalone top bar; this is an intentional product constraint.
- Colors and visual tokens: scoped QSS maps the approved warm-white, cream, almond, warm-border, and sage-green tokens. Green remains limited to selected navigation, active roles, installed/configured badges, progress bars, and primary actions.
- Image quality and asset fidelity: both the global header and workshop sidebar use the supplied transparent `2byteasr` raster logo at native-compatible square sizes with smooth scaling. QtAwesome provides UI icons; no inline SVG, emoji, CSS drawing, or placeholder asset was added.
- Copy and content: production cards represent the backends currently supported by the real pipeline. Whisper is explicitly disabled and marked `规划中`, so the interface does not imply nonexistent runtime support.
- Interaction and state: role tabs and search filter actual model cards; card selection updates the detail panel; FireRed and Qwen choices call the existing validated settings persistence; model downloads run inside a persistent QProcess dialog; MOSS automatically includes its VAD and speaker dependencies; API configuration returns to the existing secure-key form.
- Packaging and regression: setup includes all `twobyteasr/*.py`; portable/lite recursively copy the package; hotfix explicitly includes `model_workshop.py` and the logo. The full automated suite passes: 206 tests.
- Accessibility: state is communicated by label and border as well as color; native Qt controls keep keyboard focus behavior; disabled/planned actions are explicit.

### Full-view Comparison Evidence

- `model-workshop-pyside-comparison.jpg` places the accepted visual target and production Qt render in one input. It confirms the same warm-neutral family, selected-model treatment, model-card radius, left navigation hierarchy, and distinct almond detail panel.
- The production view is denser vertically because role tabs now perform their intended filtering instead of showing every role simultaneously. This preserves the approved information architecture while making the filter behavior real.

### Focused Region Comparison Evidence

- A separate crop was not required. Both 1440-wide originals were opened at full resolution before the combined comparison; Logo/wordmark, first selected model card, tab/search controls, progress bars, and right-side actions are legible in those originals. The combined input is used for composition and palette judgment, while the originals provide the typography and border-level inspection.

### Comparison History

1. The first production render exposed a gray Qt scroll viewport and a clipped workshop wordmark.
2. The scroll host was given the content-surface token, and the wordmark spacing/font sizes were corrected while keeping the enlarged `2` and supplied Logo.
3. The revised production render and same-input comparison show no remaining P0/P1/P2 mismatch.

### Follow-up Polish

- P3: translated workshop copy can be added when the English/Japanese model-market vocabulary is finalized; current Chinese production copy is complete.

final result: passed

---

## 2026-08-11 Model Workshop Visual Migration

### Evidence

- Functional-layout source: `C:\Users\12\AppData\Local\Temp\codex-clipboard-fe6d30f3-f72a-49c6-99be-e46a5ff2645f.png`
- Legacy visual-language source: `C:\Users\12\AppData\Local\Temp\codex-clipboard-4fde9c2e-e698-48f0-907b-cdb5e70d4835.png`
- Rendered implementation: `C:\Users\12\Desktop\2ByteASR\assets\screenshots\ui-concepts\model-workshop-final.png`
- Same-input comparison: `C:\Users\12\Desktop\2ByteASR\tmp\model-workshop-comparison.png`
- Prototype source: `C:\Users\12\Desktop\2ByteASR\assets\screenshots\ui-concepts\taste-handcrafted-v2.html`
- Viewport/state: 1440 x 1024 CSS pixels, desktop model workshop, primary-transcription filter active, MOSS selected.
- Pixel dimensions: functional source 1440 x 1024; legacy source 2048 x 1509; implementation 1440 x 1024; comparison canvas 2048 x 1500.
- Density normalization: functional source and implementation were compared 1:1 at 1440 x 1024. The legacy source was aspect-fitted only as a palette, radius, border, and spacing reference because it represents a different page structure.

### Findings

- No actionable P0/P1/P2 mismatch remains.
- Fonts and typography: the serif display treatment stays limited to the brand, page title, model names, and detail title; navigation, metadata, buttons, filters, and descriptions remain in a readable Chinese UI sans stack. The 16 px base size and 21-24 px model/detail hierarchy preserve the larger, more comfortable scale approved in the preceding iteration.
- Spacing and layout rhythm: the three-column structure, role tabs, search, model list, current-combination summary, and full-height detail column are unchanged. Model entries now use independent 16 px rounded surfaces with 12 px vertical separation, while the list remains independently scrollable.
- Colors and visual tokens: the implementation uses a single token set: `#F8F6F0` page, `#F2F1EA` sidebar, `#FBFAF6` content, `#FFFEFA` cards, `#F6F0E4` detail, `#DDD6C8` borders, `#D4B783` warm hover border, `#577D4D` accent, `#E4EBDD` selected navigation, `#28261F` text, and `#6F6B61` secondary text. Green is limited to active state, badges, installed/quality metadata, progress bars, and the primary action.
- Image quality and asset fidelity: no new illustration, mascot, botanical decoration, generated asset, or visible paper texture was added. Existing interface icons remain sharp and consistent; the bookmark was reduced and desaturated so it no longer competes with the model title.
- Copy and content: every visible function from the functional source remains: navigation, current combination, tabs, search, five model choices, online API, install/configure actions, detail metrics, compatibility information, and primary/secondary actions.
- Interaction and states: role filtering reports 5 primary models and 1 timeline model; searching `Qwen` reports 2 matching models; selecting FireRed updates the detail title and leaves exactly one selected model. Browser console warning/error log is empty.
- Accessibility: active navigation, selected model, and installed state are communicated with text and border treatment as well as color. Focusable native controls remain keyboard reachable; the search field has a visible green focus border.

### Full-view Comparison Evidence

- `model-workshop-comparison.png` places the functional source, rendered implementation, and legacy visual-language source in one canvas. It confirms that the implementation retains the functional source's three tracks and information density while replacing the split sage/yellow treatment with one warm-neutral family.
- The detail panel remains immediately recognizable through its slightly deeper almond surface and warm border, without a strong yellow parchment effect.

### Focused Region Comparison Evidence

- A separate crop was not required: the 1440 x 1024 implementation capture preserves legible model-row, search, tab, sidebar-card, bookmark, progress-bar, and button details, and those regions are visible together on the 2048 px comparison canvas.

### Comparison History

1. Pre-QA implementation work replaced the large sage sidebar, dotted parchment texture, saturated bookmark, continuous administrative table, cold gray borders, and broad selected fill with unified warm design tokens and rounded model surfaces.
2. The first formal same-state comparison found no remaining P0/P1/P2 issue, so no post-comparison corrective loop was necessary.

### Follow-up Polish

- P3: when this visual baseline is migrated into the production PySide6 page, use the existing QtAwesome icon set and map the CSS tokens into scoped QSS constants rather than reproducing inline icon paths.
- P3: production keyboard focus rings should use the same muted green without changing component geometry.

final result: passed

---

## 2026-08-02 Drag-and-drop Entry and Windows Identity

### Evidence

- Selected visual source: `C:\Users\12\AppData\Local\Temp\codex-clipboard-2192b8f4-64b2-4520-9157-971790664109.png`
- Empty-workbench implementation capture: `C:\Users\12\Desktop\2ByteASR\artifacts\ui-empty.png`
- Brand source: `C:\Users\12\Desktop\2ByteASR\assets\2byteasr-icon.jpg`
- Windows icon bundle: `C:\Users\12\Desktop\2ByteASR\assets\2byteasr.ico`

### Findings

- The new empty state reuses the established ivory/parchment surfaces, 12–14 px radii, green primary action, QtAwesome icons, and existing header hierarchy. No new visual system was introduced.
- The media row now becomes the explicit drop target, with a dashed warm border when empty and a green drag-over state. It also retains a conventional “选择素材” action, so drag-and-drop is not the only discovery path.
- The Start action is disabled until at least one supported local media file is present. The header status changes between “等待素材” and the selected file count, so readiness is not communicated by color alone.
- A multi-resolution ICO is generated from the supplied square mascot image. The application sets both the Qt window icon and a stable Windows AppUserModelID before QApplication construction, preventing the taskbar from inheriting Python's generic identity.
- The original file-picker-first flow remains unchanged through `sdewa.bat`; `2ByteASR.bat` is the additive fast entry and can also accept files dropped directly onto the launcher.
- Empty-workbench construction, drag acceptance, disabled Start state, icon availability, compilation, startup preflight, and the full 77-test suite passed.

final result: passed

---

## 2026-08-11 Workshop Return And Independent Term Library

### Evidence

- Recognition-page source: `C:\Users\12\AppData\Local\Temp\codex-clipboard-da82ae5b-bc5c-4ece-85e7-2d5a6b6decc5.png`
- Workshop return implementation: `C:\Users\12\Desktop\2ByteASR\assets\screenshots\ui-concepts\model-workshop-return-button.png`
- Term-library implementation: `C:\Users\12\Desktop\2ByteASR\assets\screenshots\ui-concepts\term-library-overview.png`

### Findings

- The recognition page and model workshop now form an explicit two-way path: the existing top-right model-workshop entry is mirrored by a prominent green “返回字幕识别” action in the same header location.
- The term library no longer requires a game to be selected on the recognition page. Its left column indexes built-in profiles, game profiles, history, and learned-only games with identity deduplication; the right column immediately shows the selected game's learned mappings and read-only built-in vocabulary.
- Search, game switching, single-term addition, batch import, deletion, new-game creation, and “用于本批字幕” are visible and operational in the primary flow.
- Closing the term library from the workshop restores the workshop navigation selection instead of leaving “术语库” highlighted.
- Surfaces, borders, radii, typography, icons, and green emphasis use the existing warm-neutral design system. No clipping, dead end, or actionable P0/P1/P2 visual issue remains in the 980 × 690 term-library render or 1440 × 960 workshop render.
- Targeted UI tests passed (19), followed by the complete suite (208).

final result: passed
