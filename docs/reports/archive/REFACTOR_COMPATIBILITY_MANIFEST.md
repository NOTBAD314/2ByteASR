# UI Refactor Compatibility Manifest

Baseline captured on 2026-08-21 before Stage 1 extraction.

- HEAD: `a52020134bdbd54a86c00e320137e4f285c98a8a`
- Baseline snapshot: `tmp/20260821-UI-REFACTOR-BASELINE/`
- Scope: phased behavior-preserving refactor. `ui.py` and `studio_ui.py` remain compatibility facades.

## Refactor phases

- Phase 1-4: behavior-preserving extraction and implementation relocation.
- Phase 5+: behavior-preserving internal architecture refactor. Internal state
  routing, implementation location, and collaborator structure may change when
  runtime behavior remains equivalent.

Implementation location and internal collaborator structure are not part of the
compatibility contract. Runtime import paths, object identity where required,
public behavior, settings and project compatibility, and QObject/Signal
behavior are the contract. Facade symbols may be implemented in lower modules
and re-exported unchanged.

## Studio facade: `twobyteasr.studio_ui`

The following names must remain importable from `twobyteasr.studio_ui`:

`SubtitleStudioPage`, `CueTableModel`, `WaveformTimeline`, `MpvCanvas`,
`SubtitlePositionOverlay`, `AdvancedLiveCanvas`, `FillEditorDialog`,
`MotionBrowserDialog`, `SpeakerManagerDialog`, `ScrubSpinBox`,
`ScrubDoubleSpinBox`, `render_style_sample`, `media_relink_warning`,
`ShortcutSettingsDialog`, `FontPickerDialog`, `StylePreview`, `StyleColorButton`,
`SubtitleTransformVisualOverlay`, `CueIndexDelegate`, and `STUDIO_QSS`.

Direct repository imports also cover `SubtitleStudioPage`, `MpvCanvas`,
`WaveformTimeline`, `CueTableModel`, `SubtitlePositionOverlay`,
`SpeakerManagerDialog`, `AdvancedLiveCanvas`, `FillEditorDialog`,
`MotionBrowserDialog`, `ShortcutSettingsDialog`, and `FontPickerDialog`.

## Main facade: `twobyteasr.ui`

The following names must remain importable from `twobyteasr.ui`:

`MainWindow`, `APP_QSS`, `FramelessPopupCombo`, `_ComboPopup`,
`EditableHistoryCombo`, `AnimatedButton`, `SwitchControl`, `PipelineWorker`, `ModalHost`, `SpringDialog`,
`TermLibraryDialog`, `SmartGlossaryDialog`, `SmartGlossaryWorker`, `GuidedSetupDialog`,
`MediaPickCard`, `ProgressPhaseCard`, `CompletionDialog`, `CollapsibleFrame`,
`GlossaryPickerDialog`, `_CategoryPillDelegate`, `ModelPickerPanel`,
`_app_icon`, `_register_bundled_fonts`, `_app_font`,
`populate_available_asr_choices`, `persist_ai_configuration`,
`persist_asr_configuration`, `parse_ai_game_terms`, `request_ai_game_terms`,
`term_library_game_names`, `_completion_notification_spec`,
`_media_dialog_initial_directory`, `_remember_media_directory`,
`_select_media_paths`, `_merge_media_paths`, and `run_desktop_app`.

## Extraction ownership

- `twobyteasr.main_ui_theme`: the byte-for-byte `APP_QSS` value and its visual-token imports.
- `twobyteasr.main_ui_helpers`: main UI path/media constants, media-directory
  helpers, and the pure media-path merge helper. ASR API/model choice constants
  remain in `ui.py` because existing source-level compatibility checks inspect
  that facade directly.
- `twobyteasr.main_ui_branding`: application icon helpers and the standalone
  `HeaderMascot`; `twobyteasr.ui` remains the compatibility facade.
- `twobyteasr.main_ui_glossary`: whole `TermLibraryDialog` domain, game-index
  helper, and presentation row/model/delegate; `twobyteasr.ui` remains the
  compatibility facade.
- `twobyteasr.main_ui_popup`: project-owned popup combo subsystem and its
  single private active-popup state; `twobyteasr.ui` re-exports its classes.
- `twobyteasr.main_ui_dialogs`: shared `SpringDialog` primitive;
  `twobyteasr.ui` remains the compatibility facade.
- `twobyteasr.main_ui_smart_glossary`: AI-assisted glossary dialog and worker;
  `twobyteasr.ui` remains the compatibility facade.
- `twobyteasr.ui_widgets`: reusable Main UI widgets including
  `AnimatedButton` and `SwitchControl`; `twobyteasr.ui` remains the
  compatibility facade.
- `twobyteasr.studio_theme`: existing Studio theme helpers plus Studio visual constants and `STUDIO_QSS`.
- `twobyteasr.studio_helpers`: pure time/media identity/style preview helpers.
- `twobyteasr.studio_widgets`: reusable scrub spin boxes; `twobyteasr.studio_ui` re-exports them.
- `twobyteasr.studio_shortcuts`: Studio shortcut command metadata; `studio_theme` and `studio_ui` retain compatibility exports.
- `twobyteasr.studio_hub`: pure behavior mixin for Project Hub presentation
  and preferences; `SubtitleStudioPage` remains the QWidget/QObject, state,
  signal, thread, and project lifecycle owner.
- `twobyteasr.studio_review_ui`: pure behavior mixin for the first Review UI
  presentation/filter/navigation slice; `SubtitleStudioPage` remains the
  QWidget/QObject, review state, signal, timer, worker, and mutation owner.
- `twobyteasr.studio_workspace`: transient, non-QObject construction
  collaborator. It constructs the Studio workspace in the legacy order while
  assigning widgets directly to `SubtitleStudioPage`; the page retains all Qt
  object ownership and widget access contracts.
- `twobyteasr.studio_session`: canonical, non-QObject owner of the first core
  Studio state slice: project, project path, cue selection, cue lookup, and the
  Undo stack reference. `SubtitleStudioPage` compatibility properties delegate
  legacy field access to this single source of truth. The page remains the Qt
  parent of the QUndoStack.

These modules do not import either facade, so the extraction direction is
one-way and does not introduce runtime circular imports.

Private mutable implementation globals are not facade compatibility API.
In particular, popup behavior is the contract; its active-popup registry is
owned privately by `twobyteasr.main_ui_popup`.

## Dependency map

```text
twobyteasr.ui
  -> main_ui_helpers       (path/media constants and helpers)
  -> main_ui_theme         (APP_QSS)
  -> main_ui_branding      (application icon and HeaderMascot)
  -> main_ui_glossary      (whole Term Library dialog domain and presentation helpers)
  -> main_ui_popup         (popup combo subsystem and private active state)
  -> main_ui_dialogs       (shared SpringDialog primitive)
  -> main_ui_smart_glossary (SmartGlossary dialog and worker domain)
  -> ui_widgets            (reusable Main UI widgets)
  -> ui_theme, ui_navigation, studio_ui, and existing service/UI modules

twobyteasr.studio_ui
  -> studio_helpers        (pure formatting/media/style helpers)
  -> studio_hub            (Project Hub presentation/preferences behavior)
  -> studio_review_ui      (Review presentation/filter/navigation behavior)
  -> studio_session        (canonical core Studio state references)
  -> studio_workspace      (transient workspace construction collaborator)
  -> studio_theme          (Studio constants and STUDIO_QSS)
  -> existing project/mpv/timeline/review/render modules

main_ui_theme      -> typography, ui_theme
main_ui_helpers    -> Python stdlib, QtCore, QtWidgets
main_ui_branding   -> main_ui_helpers, ui_theme, QtCore, QtGui, QtWidgets
main_ui_glossary   -> i18n, main_ui_branding, ui_theme, QtCore, QtGui, QtWidgets
main_ui_popup      -> main_ui_branding, QtCore, QtGui, QtWidgets
main_ui_dialogs    -> i18n, main_ui_theme, ui_theme, QtCore, QtGui, QtWidgets
main_ui_smart_glossary -> i18n, llm_config, main_ui_branding, main_ui_popup,
                          smart_glossary, ui_theme, ui_widgets, QtCore, QtWidgets
ui_widgets         -> ui_theme, QtCore, QtGui, QtWidgets
studio_theme       -> ui_theme, QtCore, QtGui, QtWidgets
studio_helpers     -> Python stdlib, QtCore, QtGui
studio_widgets     -> QtCore, QtGui, QtWidgets
studio_shortcuts   -> Python stdlib only
```

## Deliberately unchanged

`SubtitleStudioPage`, `MainWindow`, mpv/native event paths, timeline/transform
widgets, workers, timers, modal ownership, project persistence, Undo/Redo,
style/review/export behavior, settings keys, schemas, duplicate definitions,
and existing dead code remain in place.
