"""Selected vs usable words in Home, the workbench and immutable run reports."""
import json
import os
from pathlib import Path
import threading
import time
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

import subtitle_core as legacy
from twobyteasr.app.completion_summary import completion_summary
from twobyteasr.app.ui import MainWindow
from twobyteasr.glossary.selection_feedback import SelectionFeedback
from twobyteasr.glossary.terminology import GlossaryLibrary, GlossarySnapshot, TermEntry
from twobyteasr.recognition.recognition_history import HistoryCard, RecognitionSummary, summarize_report
from twobyteasr.recognition.recognition_outcome import normalize_recognition_outcome


APP = QApplication.instance() or QApplication([])


def until(predicate, seconds=8):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        APP.processEvents()
        if predicate():
            return
        time.sleep(0.02)  # Allow Python glossary workers to finish between GUI events.
    assert predicate()


def capture(name, window, *widgets):
    folder = os.environ.get('EMPTY_GLOSSARY_EVIDENCE')
    if not folder:
        return
    assert APP.platformName() == 'windows'
    assert QTest.qWaitForWindowExposed(window)
    QTest.qWait(180)
    for widget in widgets:
        assert widget.isVisibleTo(window)
        assert window.rect().contains(widget.mapTo(window, widget.rect().center())), (name, widget.objectName())
        if isinstance(widget, QLabel):
            rect = widget.contentsRect()
            if widget.wordWrap():
                assert widget.heightForWidth(widget.width()) <= widget.height() + 2, (name, widget.text(), widget.size())
            else:
                assert widget.fontMetrics().horizontalAdvance(widget.text()) <= rect.width() + 2
    pixmap = window.grab()
    assert not pixmap.isNull() and pixmap.save(str(Path(folder) / (name + '.png')))


def test_summary_identifies_empty_reference_pending_missing_and_disabled():
    data = {'games': {'pending': {'mappings': [{'to': '幽影', 'review_status': 'pending'}]},
                      'hidden': {'hidden_reference_terms': ['幽影']}}}
    backend = SimpleNamespace(load_learned_term_payload=lambda: data)

    def feedback(*libraries):
        return SelectionFeedback.from_summary(GlossarySnapshot(libraries).summary(), legacy=backend)

    empty = GlossaryLibrary('empty', '空', '1')
    pending = GlossaryLibrary('pending', '待定', '1')
    reference = GlossaryLibrary('ref', '参考', '1', reference_terms=('黑塔',))
    missing = GlossaryLibrary('gone', '已删', '', found=False)
    full = GlossaryLibrary('full', '有词', '1', (TermEntry('枫丹', ('风丹',)),))
    disabled = GlossaryLibrary('off', '停用', '1', (TermEntry('黑塔', correction_enabled=False),))
    assert '0 词' in feedback(empty, empty).description()
    for library in (reference, pending):
        assert '待确认' in feedback(library).description() and feedback(library).empty == 0
    assert '不存在' in feedback(missing).description()
    hidden = feedback(GlossaryLibrary('hidden', '隐藏', '1'))
    assert hidden.empty == 0 and '已隐藏或忽略' in hidden.description()
    assert '纠错开关' in feedback(disabled).description()
    mixed = feedback(empty, full, reference, missing)
    assert (mixed.effective, mixed.empty, mixed.reference_only, mixed.missing) == (1, 1, 1, 1)
    assert '1 个空词库' in mixed.description() and not feedback(full).warns


def test_deleted_builtin_is_missing_even_with_a_stale_selection():
    from twobyteasr.glossary.terminology import snapshot_glossaries
    backend = SimpleNamespace(load_game_profiles=lambda: {'Deleted': {'identity': 'hidden', 'terms': [{'canonical': '黑塔'}]}},
                              load_learned_term_payload=lambda: {'hidden_profile_ids': ['hidden']})
    snapshot = snapshot_glossaries(backend, ['hidden'])
    assert not snapshot.canonical_terms
    info = SelectionFeedback.from_summary(snapshot.summary())
    assert info.missing == 1 and info.empty == 0 and '不存在' in info.description()


@pytest.mark.parametrize(('snapshot', 'expected'), [
    ({'effective_terms': 0}, 0), ({'effective_terms': '7'}, 7), ({}, None),
    ({'effective_terms': -4}, None), ({'effective_terms': 'unknown'}, None),
])
def test_frozen_report_card_and_previous_index(tmp_path, snapshot, expected):
    profile = dict(enabled_glossary_ids=['a', 'a', 'b'], terminology_snapshot=snapshot)
    report = dict(status='success', result={'cue_count': 3}, settings={'content_profile': profile})
    path = tmp_path / '任务报告.json'
    path.write_text(json.dumps(report), encoding='utf-8')
    summary = summarize_report(path)
    assert (summary.glossary_count, summary.glossary_effective_terms) == (2, expected)
    cached = summary.to_json()
    assert RecognitionSummary.from_json(path, cached) == summary
    cached.pop('glossary_effective_terms')
    assert RecognitionSummary.from_json(path, cached).glossary_effective_terms is None
    card = HistoryCard(summary)
    try:
        assert (card.chain_label.objectName() == 'historyStatusWarn') == (expected == 0)
        assert ('0 词未生效' in card.chain_label.full_text()) == (expected == 0)
        if expected == 7:
            assert '有效词 7 个' in card.chain_label.full_text()
        completion = completion_summary(report, normalize_recognition_outcome(report), language='en')
        warning = ('2 glossaries (0 effective terms)', 'warning')
        assert (warning in completion.chips) == (expected == 0)
    finally:
        card.close()


def test_empty_source_keeps_independent_translation_rules():
    from twobyteasr.glossary.glossary_proofread import GlossaryProofreadPage
    from twobyteasr.glossary.translation_terms import KEY
    project = SimpleNamespace(generation_metadata={KEY: dict(enabled=True, selected_ids=['places'],
        libraries=[dict(id='places', source_language='ja', target_language='en',
                        terms=[dict(source='東京', target='Tokyo')])])})
    translated = SimpleNamespace(target=SimpleNamespace(layer='translation', language='en'),
                                 source_cue_id='c1', source_language='ja')
    assert GlossaryProofreadPage._has_translation_terms(project, [translated])
    project.generation_metadata[KEY]['libraries'][0]['terms'] = []
    assert not GlossaryProofreadPage._has_translation_terms(project, [translated])
    assert not GlossaryProofreadPage._has_translation_terms(project, [])


def test_report_can_recover_explicit_count_from_its_load_event(tmp_path):
    event = dict(event='terminology_snapshot_loaded', libraries=[{'id': 'a'}, {'id': 'b'}],
                 effective_terms=0, snapshot_digest='run-snapshot')
    report = dict(events=[event], status='success', result={'cue_count': 3})
    path = tmp_path / '任务报告.json'
    path.write_text(json.dumps(report), encoding='utf-8')
    summary = summarize_report(path)
    assert (summary.glossary_count, summary.glossary_effective_terms) == (2, 0)
    completion = completion_summary(report, normalize_recognition_outcome(report))
    assert ('2 个词库（0 词未生效）', 'warning') in completion.chips
    report['settings'] = {'content_profile': {'enabled_glossary_ids': ['a'], 'terminology_snapshot': {'snapshot_digest': 'other'}}}
    path.write_text(json.dumps(report), encoding='utf-8')
    assert summarize_report(path).glossary_effective_terms is None


@pytest.fixture
def libraries(tmp_path, monkeypatch):
    from twobyteasr.app.ui import _register_bundled_fonts
    from twobyteasr.design.theme_manager import apply_application_theme
    APP.setStyle('Fusion')
    apply_application_theme(APP)
    _register_bundled_fonts()
    monkeypatch.setattr(legacy, 'LEARNED_TERMS_PATH', str(tmp_path / 'terms.json'))
    monkeypatch.setattr(legacy, 'load_game_profiles', lambda: {})
    ids = tuple(legacy.create_learned_content(name) for name in ('空库甲', '空库乙', '有词对照'))
    legacy.add_learned_mapping(ids[2], '风丹', '枫丹', origin='手动')
    return ids


def item_index(widget, identity, role=Qt.ItemDataRole.UserRole):
    return next(i for i in range(widget.count()) if widget.item(i).data(role) == identity)


def test_home_picker_and_library_draft(libraries, monkeypatch):
    a, b, full = libraries
    window = MainWindow([], legacy, object(), None)
    window.resize(1440, 960)
    window.show()
    try:
        window._return_to_settings()
        window.terms.setChecked(True)
        ready = window.recognition_role_state()
        for role in ready['roles'].values():
            role.update(status_key='已就绪', status='已就绪', tone='good')
        monkeypatch.setattr(window, 'recognition_role_state', lambda: ready)
        window.settings_scroll.ensureWidgetVisible(window.pick_glossary_button)
        QTest.mouseClick(window.pick_glossary_button, Qt.LeftButton)
        picker = window._modal_host._current_content
        until(lambda: len(picker._feedback) >= 3)
        for identity in (a, b, full):
            row = picker.list_widget.item(item_index(picker.list_widget, identity))
            assert ('空词库（0 词）' if identity != full else '有效词 1 个') in row.text()
            if identity != full:
                picker.list_widget.setCurrentItem(row)
                QTest.keyClick(picker.list_widget, Qt.Key_Space)
        assert picker.selection_note.isVisible() and set(picker.selected_ids()) == {a, b}
        capture('01-picker', window, picker.selection_note)
        from twobyteasr.i18n import apply_ui_language
        apply_ui_language(picker, 'en')
        assert '空库甲 · Empty glossary (0 terms)' == picker.list_widget.item(item_index(picker.list_widget, a)).text()
        assert 'Add entries' in picker.selection_note.text()
        apply_ui_language(picker, 'zh-Hant')
        assert picker.list_widget.item(item_index(picker.list_widget, a)).text() == '空库甲 · 空詞庫（0 詞）'
        apply_ui_language(picker, 'zh')
        button = next(btn for btn in picker.findChildren(QPushButton) if btn.text() == '确定')
        QTest.mouseClick(button, Qt.LeftButton)
        until(lambda: not window._modal_host.isVisible())
        assert '0 词' in window.term_hint.text() and '0 词' in window.term_state_label.text()
        assert window.action_status.objectName() == 'statusWarn' and '0 词' in window.action_status.text()
        assert window.terms_unlock_button.text() == '去术语库加词'
        capture('02-home', window, window.term_hint, window.term_state_label, window.action_status, window.terms_unlock_button)
        QTest.mouseClick(window.terms_unlock_button, Qt.LeftButton)
        until(lambda: window.pages.currentWidget() is window.term_library_page and window.term_library_page.page_settled())
        window._return_to_settings()
        QTest.mouseClick(window.pick_glossary_button, Qt.LeftButton)
        picker = window._modal_host._current_content
        until(lambda: full in picker._feedback)
        picker.list_widget.setCurrentRow(item_index(picker.list_widget, full))
        QTest.keyClick(picker.list_widget, Qt.Key_Space)
        picker._accept_choice()
        until(lambda: not window._modal_host.isVisible())
        assert '2 个空词库' in window.term_hint.text() and '有效词 1 个' in window.term_state_label.text()
        for identity in (a, b):
            window._remove_glossary(identity)
        assert window.action_status.objectName() == 'statusGood' and '有效词 1 个' in window.action_status.text()
        QTest.mouseClick(window.add_glossary_button, Qt.LeftButton)
        until(lambda: window.term_library_page.page_settled())
        page = window.term_library_page.library
        id_role = Qt.UserRole + 1
        page.game_list.setCurrentRow(item_index(page.game_list, a, id_role))
        until(lambda: page.use_game.isEnabled() and not page.use_game.isChecked())
        QTest.mouseClick(page.use_game, Qt.LeftButton)
        until(lambda: page.batch_warning.isVisible())
        assert '0 词' in page.batch_warning.text() and '批量映射' in page.batch_warning.text()
        row = page.game_list.itemWidget(page.game_list.currentItem())
        assert row.in_use_label.text() == '本批已选'
        capture('03-library', window, page.use_game, page.batch_warning)
        page.term_editor.setText('黑塔')
        page.term_alias_editor.setText('黑踏')
        page.game_list.setCurrentRow(item_index(page.game_list, b, id_role))
        assert page._library_key() == b and '空库甲' in page.term_parse_preview.text()
        window._return_to_settings()
        window._manage_terms()
        until(lambda: page.term_editor.isVisible())
        assert page.term_editor.text() == '黑塔' and '草稿' in page.term_parse_preview.text()
        assert '空库甲' in page.term_parse_preview.text()
        assert not legacy.learned_mappings_for_game(a)
        page.add_single_term()
        assert any(row['to'] == '黑塔' for row in legacy.learned_mappings_for_game(a))
        assert not legacy.learned_mappings_for_game(b)
    finally:
        window.close()
        APP.processEvents()


def test_proofread_empty_and_context_only_then_add_and_match(libraries, tmp_path, monkeypatch):
    from twobyteasr.glossary.glossary_proofread import GlossaryProofreadPage, _ReviewThread
    from twobyteasr.glossary.studio_glossary_service import GlossaryReviewPreview
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
    from twobyteasr.studio.studio_text_tools import TextOccurrence

    a, b, full = libraries
    project = SubtitleProject(media=StudioMedia(path='', duration_ms=1000), cues=[StudioCue('c', 0, 1000, '我到风丹了')])
    project.glossary_ids = [a, b]
    path = tmp_path / '校对.2byteproj'
    save_project(project, path)
    page = GlossaryProofreadPage(SimpleNamespace(studio_page=None))
    page.resize(1440, 900)
    page.show()
    runs = []
    start = _ReviewThread.start

    def record_start(worker):
        runs.append(worker.use_ai)
        return start(worker)

    monkeypatch.setattr(_ReviewThread, 'start', record_start)
    release = threading.Event()

    def ai(*args, **kwargs):
        assert release.wait(6)
        hit = TextOccurrence('c', 0, '风丹', '丰丹', (2, 4), source='ai_accepted')
        return GlossaryReviewPreview((hit,), {'successful_cues': 1, 'checked_cues': 1})

    try:
        page.open_task(str(path), project)
        until(lambda: not page.checks_running())
        assert page.scope_add.isVisible() and '空的（0 词）' in page.scope_text.text()
        assert not runs
        page.source_terms_enabled.click()
        assert page.scope_add.isHidden() and '已关闭' in page.scope_text.text()
        page.source_terms_enabled.click()
        until(lambda: page.scope_add.isVisible() and not page.checks_running())
        stack_size = page._stack.count()
        QTest.mouseClick(page.local_button, Qt.LeftButton)
        assert not runs and page._stack.count() == stack_size and '已跳过本地匹配' in page.status_label.text()
        capture('04-proofread-empty', page, page.scope_text, page.scope_add)
        QTest.mouseClick(page.scope_add, Qt.LeftButton)
        assert page.term_input.hasFocus()
        page.resize(960, 800)
        until(lambda: page.sidebar_button.isVisible())
        focused = []

        def check_sidebar():
            dialog = APP.activeModalWidget()
            focused.append(page.term_input.hasFocus() and page.term_input.isVisibleTo(dialog))
            dialog.accept()

        QTimer.singleShot(180, check_sidebar)
        QTest.mouseClick(page.scope_add, Qt.LeftButton)
        assert focused == [True]
        page.resize(1440, 900)
        page.ai_stand_in = ai
        QTest.mouseClick(page.ai_button, Qt.LeftButton)
        until(lambda: page._worker is not None)
        assert '上下文推测' in page.status_label.text()
        release.set()
        until(lambda: not page.checks_running())
        assert runs == [True] and '没有词库规则命中' in page.status_label.text()
        assert any(issue['kind'] == 'ai' and not issue['provenance']['library_ids'] for issue in page._rows[0]['issues'])
        capture('05-proofread-ai', page, page.scope_text, page.status_label)
        page.target_combo.setCurrentIndex(page.target_combo.findData(a))
        page.term_input.setPlainText('风丹 → 枫丹')
        QTest.mouseClick(page.add_button, Qt.LeftButton)
        until(lambda: not page.scope_add.isVisible())
        QTest.mouseClick(page.local_button, Qt.LeftButton)
        until(lambda: not page.checks_running())
        assert False in runs and any(i['kind'] == 'term' and i['replacement'] == '枫丹' for i in page._rows[0]['issues'])
        assert '空的（0 词）' not in page.scope_text.text()
        capture('06-proofread-match', page, page.scope_text, page.local_button)
    finally:
        release.set()
        page.shutdown()
        page.close()
        APP.processEvents()
