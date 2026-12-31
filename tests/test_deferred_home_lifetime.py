"""Life of the Home page first built while a Studio project is suspended."""

import copy

import pytest
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication, QWidget
from shiboken6 import isValid

from twobyteasr import i18n, i18n_widgets
from twobyteasr.app import ui_recognition as cards


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def deferred(app, monkeypatch):
    import subtitle_core as legacy
    from twobyteasr.app import ui

    settings = copy.deepcopy(legacy.RUNTIME_SETTINGS)
    settings.setdefault("ui", {})["language"] = "en"
    monkeypatch.setattr(legacy, "RUNTIME_SETTINGS", settings)
    monkeypatch.setattr(i18n, "_CURRENT_LANGUAGE_CACHE", None)
    monkeypatch.setattr(i18n, "load_runtime_settings", lambda: (settings, None, []))
    monkeypatch.setattr(i18n, "save_runtime_settings", lambda _settings: None)
    window = ui.MainWindow([], legacy, object(), None, startup_page="project_file")
    assert window._recognition_page_deferred
    try:
        yield window
    finally:
        if isValid(window):
            window.close()
            window.deleteLater()
            QCoreApplication.sendPostedEvents(window, QEvent.Type.DeferredDelete)


def test_first_home_translates_only_its_subtree_until_a_real_change(deferred, monkeypatch):
    from twobyteasr.app import ui

    win = deferred
    targets, broadcasts, headers = [], [], []
    layout_header = win._refresh_header_density

    def header():
        headers.append(win._ui_language)
        layout_header()

    monkeypatch.setattr(win, "_refresh_header_density", header)
    bind, refresh = ui.apply_ui_language, i18n_widgets.refresh_application

    def apply(root, *args, **kwargs):
        targets.append(root)
        return bind(root, *args, **kwargs)

    def broadcast(language, **kwargs):
        broadcasts.append(language)
        return refresh(language, **kwargs)

    monkeypatch.setattr(ui, "apply_ui_language", apply)
    monkeypatch.setattr(i18n_widgets, "refresh_application", broadcast)
    win._ensure_recognition_page()
    owner = win.settings_scroll.widget()
    win._ensure_recognition_page()
    assert owner is win.settings_page_widget is win.settings_scroll.widget()
    assert headers and headers[-1] == "en"
    assert win.app_settings_button.accessibleName() == i18n.translate("设置", "en")
    assert not broadcasts and win not in targets
    assert targets.count(win.settings_scroll) == 1
    assert win.settings_scroll.property("_2b_language_applied") == "en"
    assert win.recognition_plan.cards["primary"].role_label.text() == i18n.translate("主力转写", "en")
    assert win.studio_entry_open.text() == i18n.translate("进入工程库", "en")
    # The page was already bound. Switching to it should only apply pending zoom changes.
    win._prepare_page_presentation(win.settings_scroll)
    assert targets.count(win.settings_scroll) == 1
    i18n.save_language("zh-Hant")
    assert broadcasts == ["zh-Hant"] and win in targets
    assert win.language_combo.currentData() == win.settings_scroll.property("_2b_language_applied") == "zh-Hant"
    assert win.studio_entry_open.text() == i18n.translate("进入工程库", "zh-Hant")


def test_saved_language_changed_while_deferred(deferred):
    deferred.legacy.RUNTIME_SETTINGS["ui"]["language"] = "zh-Hant"
    deferred._ensure_recognition_page()
    assert deferred._ui_language == deferred.language_combo.currentData() == "zh-Hant"
    assert deferred.settings_scroll.property("_2b_language_applied") == "zh-Hant"
    assert deferred.recognition_plan.cards["primary"].role_label.text() == i18n.translate("主力转写", "zh-Hant")


def test_hidden_home_controls_die_with_the_window_even_if_python_still_refers_to_them(deferred):
    win = deferred
    win._ensure_recognition_page()
    kept = [win.asr_panel, win.profile_recommendation, win.recognition_plan_hint,
            win.recognition_summary, win.run_summary, win.run_next_action, win.recognition_action]
    assert all(w.isHidden() for w in kept)
    win.close()
    win.deleteLater()
    QCoreApplication.sendPostedEvents(win, QEvent.Type.DeferredDelete)
    assert not isValid(win)
    assert not [type(w).__name__ for w in kept if isValid(w)]


def test_hidden_service_combos_popups_and_shell_labels_follow_their_owner(deferred):
    win = deferred
    win._ensure_recognition_page()
    fields = [win.header_status, win.window_title_bar.title,
              *(card.subtitle_label for card in win.phase_cards)]
    popups = []
    for editor in (win.group_editor, win.polish_editor):
        fields.extend([editor.provider_label, editor.provider, editor.transport])
        popups.extend([editor.provider._popup, editor.transport._popup])
        assert editor.provider.currentIndex() >= 0 and editor.transport.currentIndex() >= 0
    assert all(not obj.isVisible() for obj in fields + popups)
    win.close()
    win.deleteLater()
    QCoreApplication.sendPostedEvents(win, QEvent.Type.DeferredDelete)
    assert not isValid(win)
    assert not [type(obj).__name__ for obj in fields + popups if isValid(obj)]


def test_failed_home_build_keeps_placeholder_and_can_retry(deferred, monkeypatch):
    win = deferred
    initial = win.settings_scroll.widget()
    partial = QWidget()

    def fail():
        win.settings_page_widget = partial
        raise RuntimeError("incomplete Home")

    with monkeypatch.context() as patch:
        patch.setattr(win, "_settings_page", fail)
        with pytest.raises(RuntimeError, match="incomplete Home"):
            win._ensure_recognition_page()
    assert win._recognition_page_deferred and win.settings_scroll.widget() is initial
    QCoreApplication.sendPostedEvents(partial, QEvent.Type.DeferredDelete)
    assert not isValid(partial)
    win._ensure_recognition_page()
    assert win.settings_scroll.widget() is win.settings_page_widget
    assert win.settings_page_widget is not initial


def test_late_failure_discards_owned_forms_and_their_pending_restore(deferred, monkeypatch):
    win = deferred
    initial = win.settings_scroll.widget()
    incomplete = []
    restores = []

    def fail(_card):
        incomplete.extend([win.settings_page_widget, win.asr_panel, win.ai_panel,
                           win.advanced_disclosure, win.advanced_panel, win.recognition_plan,
                           win.pairing, win.home_content, win.pick_glossary_button,
                           win.group_editor.provider, win.polish_editor.transport, win.group_editor.provider_label])
        raise RuntimeError("last Home step")

    def restored(*_):
        restores.append(getattr(win, "settings_page_widget", None))

    monkeypatch.setattr(win, "_try_restore_asr_models_from_cache", restored)
    with monkeypatch.context() as patch:
        patch.setattr(win, "_connect_ai_block", fail)
        with pytest.raises(RuntimeError, match="last Home step"):
            win._ensure_recognition_page()
    assert win._recognition_page_deferred and win.settings_scroll.widget() is initial
    assert not hasattr(win, "recognition_plan")
    assert not any(k in vars(win) for k in ("home_frames", "_tile_panels", "_ai_duty_notes", "setting_tiles"))
    restores.clear()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.MetaCall)
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert (restores, [type(w).__name__ for w in incomplete if isValid(w)]) == ([], [])
    win._ensure_recognition_page()
    restores.clear()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.MetaCall)
    assert restores == [win.settings_page_widget]
    assert win.settings_scroll.widget() is win.settings_page_widget


def test_picker_borrows_the_hidden_footer_and_can_show_it(deferred):
    from twobyteasr.app.home_content_tiles import ContentPicker

    win = deferred
    win._ensure_recognition_page()
    footer = win.pick_glossary_button
    assert win.settings_page_widget.isAncestorOf(footer) and footer.isHidden()
    picker = ContentPicker(win, footer=footer)
    assert footer.parentWidget() is picker.sheet
    assert footer.isVisibleTo(picker.sheet)


def test_navigation_away_cancels_old_home_refresh_even_if_home_returns(deferred):
    from twobyteasr.app import ui

    win = deferred
    win._ensure_recognition_page()
    owner = win.settings_scroll
    win.pages.setCurrentWidget(owner)
    calls = []
    win._after_page_motion(owner, lambda: calls.append("stale"))
    # Either landing elsewhere or coming right back supersedes the first callback.
    other = win.pages.widget(1)
    assert other is not owner
    ui.MainWindow._switch_page(win, other)
    ui.MainWindow._switch_page(win, owner)
    win._after_page_motion(owner, lambda: calls.append("current"))
    QCoreApplication.sendPostedEvents(None, QEvent.Type.MetaCall)
    assert calls == ["current"]


def _expected_size(plan):
    row = plan.cards.values()
    room = min(card.name_room() for card in row)
    largest = cards.NAME_PX * min(card.scale() for card in row)
    return min(cards.fitted_size(name, largest, cards.LEAST_NAME_PX, room)
               for name in (*plan._other_names, *(card.model_label.text() for card in row)))


def test_name_measurement_is_local_to_the_current_names_and_geometry(app, monkeypatch):
    from twobyteasr.design import interface_zoom

    plan = cards.RecognitionPlanWidget()
    try:
        plan.resize(1080, 190)
        plan.place_cards()
        plan.set_other_names(["Qwen3-ASR", "MOSS-Transcribe-Diarize", "Qwen3-ASR"])
        card = plan.cards["primary"]
        card.set_state("FireRedASR2-AED", "本地", "已就绪", "good")
        measure = cards.fitted_size
        calls = []

        def count(*args, **kwargs):
            calls.append(args[0])
            return measure(*args, **kwargs)

        monkeypatch.setattr(cards, "fitted_size", count)
        card.set_state("FireRedASR2-AED", "本地", "未配置", "warn", "安装模型")
        assert not calls
        assert not card.recovery.isHidden() and card.status_badge.isHidden()
        for change in (lambda: card.set_state("Another model", "本地", "已就绪", "good"),
                       lambda: plan.set_other_names(["模型甲", "Very long model name / 3.0"]),
                       lambda: plan.cards["review"].resize(240, 122),
                       lambda: monkeypatch.setitem(interface_zoom._state, "percent", 125),
                       lambda: monkeypatch.setattr(cards, "current_language", lambda: "ja"),
                       lambda: app.fontDatabaseChanged.emit()):
            calls.clear()
            change()
            plan.fit_names()
            assert calls
            assert {c.model_label.text_size for c in plan.cards.values()} == {_expected_size(plan)}
            calls.clear()
            plan.fit_names()
            assert not calls
    finally:
        plan.deleteLater()
        QCoreApplication.sendPostedEvents(plan, QEvent.Type.DeferredDelete)
