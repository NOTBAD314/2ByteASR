"""Completion actions and stage ownership; real-sample audits are separate."""
from __future__ import annotations

import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import json
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QPoint, QTimer, Qt
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QHBoxLayout, QPushButton, QTextEdit, QVBoxLayout, QWidget

from twobyteasr.completion_widgets import CompletionActionCard, CompletionActionGrid, CompletionSecondaryBar, CompletionTaskSelector
from twobyteasr.main_ui_helpers import completion_stage_evidence, polishing_completion_details
from twobyteasr.service import MediaResult, QueueResult, RunOptions
from twobyteasr.ui import MainWindow, append_log_html_keep_left
from twobyteasr.ui_theme import theme_definition

APP = QApplication.instance() or QApplication([])


@pytest.fixture
def completion_shell(monkeypatch):
    """Exercise production terminal handlers with actual completion widgets."""
    shell = MainWindow.__new__(MainWindow)
    QWidget.__init__(shell)
    shell._run_in_progress = False
    shell._ui_language = 'zh'
    shell._active_stages = set()
    shell._progress_timer = QTimer(shell)
    shell.workflow = SimpleNamespace(set_active=lambda *args, **kwargs: None)
    shell.console_log = QTextEdit(shell)
    shell._console_lines = ['retained task log']
    shell._console_fragments = []
    monkeypatch.setattr(shell, '_release_run_state', lambda: None)
    monkeypatch.setattr(shell, '_refresh_progress_cards', lambda: None)
    monkeypatch.setattr(shell, '_switch_page', lambda *args: None)
    monkeypatch.setattr(shell, '_show_task_notification', lambda *args: None)
    page = shell._result_page()
    page.setParent(shell)
    yield shell
    shell.deleteLater()


def test_success_then_startup_failure_does_not_restore_previous_counts_or_directory(completion_shell, tmp_path):
    from twobyteasr.i18n import apply_ui_language
    from twobyteasr.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
    project_path = tmp_path/'previous.2byteproj'
    save_project(SubtitleProject(media=StudioMedia(path='previous.mp4', duration_ms=2000), cues=[
        StudioCue('cue1', 0, 1000, '第一句'), StudioCue('cue2', 1000, 2000, '第二句')]), project_path)
    report_path = tmp_path/'previous-report.json'
    report_path.write_text(json.dumps({'result': {'cue_count': 2}, 'review_severity_counts': {'review': 1}}), 'utf8')
    srt_path = tmp_path/'previous.srt'
    srt_path.write_text('retained output', 'utf8')
    shell = completion_shell
    shell._handle_result(QueueResult((MediaResult('previous.mp4', 'success', project_path=str(project_path),
        report_json_path=str(report_path), srt_path=str(srt_path)),), 1.0))
    assert '2' in shell.result_review_summary.text()
    assert shell.open_subtitle_result_button.isEnabled()

    shell._handle_unexpected_error('new worker failed to start')
    apply_ui_language(shell, 'en')
    apply_ui_language(shell, 'zh')
    assert shell.result_title.text() == '任务未能启动'
    assert shell.result_review_summary.text() == ''
    assert shell.result_task_summary.text() == ''
    assert shell._last_srt_dir == ''
    assert not shell.open_subtitle_result_button.isEnabled()
    assert not shell._last_studio_project
    assert all(not card.isEnabled() for card in shell.result_action_grid.cards)
    assert 'new worker failed to start' in shell.result_exception_summary.text()
    assert not shell.result_files_toggle.isChecked() and not shell.result_log_toggle.isChecked()


@pytest.mark.parametrize('exists', [True, False])
def test_unavailable_result_project_keeps_actionable_reason_outside_folded_details(completion_shell, tmp_path, exists):
    project_path = tmp_path/'unavailable.2byteproj'
    if exists:
        project_path.write_text('{ damaged copy', 'utf8')
    report_path = tmp_path/'retained-report.json'
    report_path.write_text(json.dumps({'result': {'cue_count': 2}}), 'utf8')
    shell = completion_shell
    shell._handle_result(QueueResult((MediaResult('actual.mp4', 'success', project_path=str(project_path),
        report_json_path=str(report_path)),), 1.0))
    assert '工程无法载入' in shell.result_task_summary.text()
    assert '恢复已有识别结果' in shell.result_task_summary.text()
    assert str(project_path) in shell.result_task_summary.toolTip()
    assert not shell.result_task_summary.isHidden()
    assert not shell._last_studio_project
    assert shell._last_recognition_report == str(report_path)
    assert all(not card.isEnabled() for card in shell.result_action_grid.cards)
    assert not shell.result_files_toggle.isChecked() and not shell.result_log_toggle.isChecked()


def test_empty_queue_clears_previous_subtitle_directory_action(completion_shell):
    shell = completion_shell
    shell._last_srt_dir = 'previous-output'
    shell.open_subtitle_result_button.setEnabled(True)
    shell._handle_result(QueueResult((), 0.0))
    assert shell._last_srt_dir == ''
    assert not shell.open_subtitle_result_button.isEnabled()


def test_web_failure_is_not_text_polishing_failure():
    report = {'result': {'cue_count': 32}, 'polishing_summary': {
        'success_batches': 2, 'success_cues': 31, 'fallback_cues': 0},
        'terminology_summary': {'status': 'failed', 'verified_count': 0,
        'unverified_count': 31, 'failure_categories': {'unsupported_search': 31}}}
    evidence = completion_stage_evidence(report)
    assert evidence['retry_stages'] == ('terminology',)
    assert not evidence['polish_incomplete']
    assert evidence['search_unsupported']
    lines, retry = polishing_completion_details(report)
    assert retry and '未核验 31' in '\n'.join(lines)
    assert any('输入记录' in line and '32' in line for line in lines)
    assert any('原任务配置与词库快照' in line for line in lines)


@pytest.mark.parametrize('key', ['warm', 'grape', 'charcoal'])
def test_three_cards_share_theme_accent_and_reflow(key, monkeypatch):
    import twobyteasr.completion_widgets as controls
    monkeypatch.setattr(controls, 'theme_key', lambda: key)
    cards = [CompletionActionCard(title, '用途说明', 'fa5s.film')
             for title in ('导出字幕', '打开字幕工作台', '压制字幕视频')]
    grid = CompletionActionGrid(cards)
    grid.resize(1100, 124)
    grid.show()
    APP.processEvents()
    assert grid.columns == 3
    assert len({card.width() for card in cards}) <= 2
    assert {card.height() for card in cards} == {124}
    for card in cards:
        monkeypatch.setattr(card, 'underMouse', lambda: False)
        image = card.grab().toImage()
        assert image.pixelColor(card.width()-25, card.height()-25) == QColor(theme_definition(key).accent)
    grid.resize(700, 400)
    APP.processEvents()
    assert grid.columns == 1
    assert all(card.width() <= grid.width() for card in cards)
    assert cards[0].geometry().bottom() < cards[1].geometry().top()
    grid.close()


def test_full_card_keyboard_and_reentrant_activation_guard():
    card = CompletionActionCard('导出字幕', '保存字幕文件', 'fa5s.file-export')
    shell = MainWindow.__new__(MainWindow)
    QWidget.__init__(shell)
    calls = []
    def invoke():
        calls.append('export')
        shell._completion_action('export', invoke)
    card.clicked.connect(lambda: shell._completion_action('export', invoke))
    card.show()
    card.setFocus()
    APP.processEvents()
    QTest.keyClick(card, Qt.Key.Key_Space)
    QTest.mouseClick(card, Qt.MouseButton.LeftButton)
    assert calls == ['export']
    shell._completion_action('studio', lambda: calls.append('studio'))
    assert calls == ['export', 'studio']
    card.close()
    shell.deleteLater()


def test_earlier_log_position_survives_new_output():
    edit = QTextEdit()
    edit.resize(400, 140)
    edit.show()
    for i in range(200):
        append_log_html_keep_left(edit, f'旧日志 {i}')
    APP.processEvents()
    bar = edit.verticalScrollBar()
    bar.setValue(bar.maximum() // 3)
    previous = bar.value()
    append_log_html_keep_left(edit, '新的完整日志')
    APP.processEvents()
    assert bar.value() == previous
    assert '新的完整日志' in edit.toPlainText()
    edit.close()


def test_retry_uses_frozen_options_without_reading_home_settings(monkeypatch):
    shell = MainWindow.__new__(MainWindow)
    QWidget.__init__(shell)
    shell._run_in_progress = False
    shell.media_paths = ['actual-media.mp4']
    class Button:
        def setEnabled(self, value): pass
    shell.start_button = Button()
    frozen = RunOptions(glossary_snapshot_json='{"case":"BerLIN"}',
                        settings_snapshot_json='{"model":"saved"}')
    shell._retry_run_options = frozen
    seen = []
    monkeypatch.setattr(shell, '_launch_pipeline_worker', seen.append)
    shell._start_run()
    assert seen == [frozen]
    assert shell._retry_run_options is None
    shell.deleteLater()


def test_export_dialog_preserves_dotted_media_stem():
    from twobyteasr.completion_export import CompletionExportDialog
    from twobyteasr.studio_project import SubtitleProject, StudioMedia
    project = SubtitleProject(media=StudioMedia(path='', duration_ms=0))
    dialog = CompletionExportDialog(project, '比赛.42250669220.456-467')
    assert dialog.name.text() == '比赛.42250669220.456-467'
    dialog.deleteLater()


def test_task_selector_paints_middle_ellipsis_without_changing_selection():
    selector = CompletionTaskSelector()
    complete = '【无畏契约上海全球冠军赛】9月27日_JDG_vs_FUT.图一_亚海悬城.42250669220.456-467.mp4'
    selector.addItem(complete)
    selector.setItemData(0, complete, Qt.ItemDataRole.ToolTipRole)
    selector.setToolTip(complete)
    selector.resize(280, 40)
    selector.show()
    APP.processEvents()
    painted = selector._elided_style_option().currentText
    assert '…' in painted and painted != complete
    assert painted.endswith('.mp4')
    assert selector.currentText() == complete
    assert selector.itemData(0, Qt.ItemDataRole.ToolTipRole) == complete
    assert selector.toolTip() == complete
    selector.close()


@pytest.mark.parametrize('side_widths', [(350, 90), (90, 350)])
def test_secondary_middle_actions_stay_under_middle_card_with_unequal_sides(side_widths):
    page = QWidget()
    layout = QVBoxLayout(page)
    cards = [CompletionActionCard(title, '用途说明', 'fa5s.film')
             for title in ('导出字幕', '打开字幕工作台', '压制字幕视频')]
    grid = CompletionActionGrid(cards)
    layout.addWidget(grid)
    groups = [QHBoxLayout() for _ in range(3)]
    left, repolish, more, home = [QPushButton(title) for title in ('审核', '按当前词库重新校对…', '更多操作', '返回主菜单')]
    left.setFixedWidth(side_widths[0])
    home.setFixedWidth(side_widths[1])
    repolish.setFixedWidth(220)
    more.setFixedWidth(80)
    groups[0].addWidget(left)
    groups[0].addStretch(1)
    groups[1].addWidget(repolish)
    groups[1].addWidget(more)
    groups[2].addStretch(1)
    groups[2].addWidget(home)
    bar = CompletionSecondaryBar(*groups)
    layout.addWidget(bar)
    layout.addStretch(1)
    page.resize(1320, 700)
    page.show()
    APP.processEvents()

    def x(widget):
        return widget.mapTo(page, QPoint()).x()

    def assert_centered():
        actual = (x(repolish) + x(more) + more.width()) / 2
        expected = x(cards[1]) + cards[1].width() / 2
        assert abs(actual - expected) <= 1
        assert abs(x(home) + home.width() - x(bar) - bar.width()) <= 1

    assert bar.wide and grid.columns == 3
    assert_centered()
    page.resize(740, 700)
    APP.processEvents()
    assert not bar.wide and grid.columns == 1
    assert_centered()
    assert left.mapTo(page, QPoint()).y() < repolish.mapTo(page, QPoint()).y() < home.mapTo(page, QPoint()).y()
    page.resize(1320, 700)
    APP.processEvents()
    assert bar.wide and grid.columns == 3
    assert_centered()
    page.close()
