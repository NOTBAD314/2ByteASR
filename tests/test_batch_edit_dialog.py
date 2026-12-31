"""Drive the existing Studio button, the plan controls and delayed confirmations."""
from time import monotonic
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QUndoStack
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (QApplication, QDialogButtonBox, QMessageBox, QPlainTextEdit, QWidget)

from twobyteasr.projects.document_read import read_records_only
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
from twobyteasr.studio.batch_edit_dialog import BatchEditDialog, _ms
from twobyteasr.studio.batch_edit_store import SchemeStore
from twobyteasr.studio.studio_ui import SubtitleStudioPage


def wait(predicate, seconds=7):
    end = monotonic() + seconds
    while not predicate() and monotonic() < end:
        QTest.qWait(8)
    assert predicate()


def project(tmp_path, n=6):
    return SubtitleProject(media=StudioMedia(path=str(tmp_path / 'none.mp4'), duration_ms=n * 2000),
                           cues=[StudioCue(f'c{i}', 2000*i, 2000*i+1500, f'A B {i}',
                                           original_text=f'A B {i}') for i in range(n)])


@pytest.fixture
def form(tmp_path):
    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    parent.session = SimpleNamespace(project=project(tmp_path), undo_stack=QUndoStack())
    parent.selected_cue_ids = lambda: ['c1', 'c2']
    parent._changed = lambda: None
    dialog = BatchEditDialog(parent, store=SchemeStore(tmp_path / 'rules.json'))
    dialog.show()
    app.processEvents()
    yield dialog
    from shiboken6 import isValid
    if isValid(dialog):
        dialog.reject()
    parent.close()
    parent.deleteLater()
    app.processEvents()


def paste(dialog, body='A\tB\nB\tC'):
    def write():
        popup = QApplication.activeModalWidget()
        if popup:
            popup.findChild(QPlainTextEdit).setPlainText(body)
            popup.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok).click()

    QTimer.singleShot(20, write)
    dialog.paste.click()


def confirm(yes):
    popup = QApplication.activeModalWidget()
    if popup:
        role = QMessageBox.ButtonRole.AcceptRole if yes else QMessageBox.ButtonRole.RejectRole
        next(b for b in popup.buttons() if popup.buttonRole(b) == role).click()


def test_dialog_rule_editing_store_and_exclusion(form):
    paste(form)
    assert form.rules.rowCount() == 2
    form.mode.setCurrentIndex(1)
    form.name.setText('双规则')
    form.save_button.click()
    form.copy_button.click()
    assert form.name.text() == '双规则 副本'
    form.rule_table.selectRow(0)
    form.down.click()
    assert form.rules.rules[0].find == 'B'
    form.save_button.click()
    assert form.plans.count() == 3
    form.plans.setCurrentIndex(1)
    form.plans.activated.emit(1)
    assert form.rules.rules[0].find == 'A'
    form.test_button.click()
    wait(lambda: not form.timer.isActive())
    assert form.run.complete and form.run.changed == 6 and not form.apply_button.isEnabled()
    form.preview_button.click()
    wait(lambda: form.apply_button.isEnabled())
    assert form.comparison.rowCount() == 6 and 'C C' in form.run.rows[0].result.after
    form.comparison.setData(form.comparison.index(0, 0), Qt.CheckState.Unchecked, Qt.ItemDataRole.CheckStateRole)
    assert form.run.accepted == 5
    form.rules.setData(form.rules.index(1, 0), Qt.CheckState.Unchecked, Qt.ItemDataRole.CheckStateRole)
    assert not form.apply_button.isEnabled() and form.comparison.rowCount() == 0
    form.only_selection.setChecked(True)
    form.rule_table.selectRow(0)
    form.solo.click()
    wait(lambda: form.apply_button.isEnabled())
    assert form.run.accepted == 2 and form.run.rows[0].result.after == 'B B 1'
    form.start.setText('2.010')
    assert not form.apply_button.isEnabled()


def test_cancel_and_late_confirmation_recheck(form):
    paste(form)
    form.preview_button.click()
    form.stop_button.click()
    QTest.qWait(60)
    assert form.comparison.rowCount() == 0 and not form.apply_button.isEnabled()
    form.preview_button.click()
    wait(lambda: form.apply_button.isEnabled())
    QTimer.singleShot(20, lambda: confirm(False))
    form.apply_button.click()
    assert form.page.session.undo_stack.count() == 0 and form.apply_button.isEnabled()

    def during_confirmation():
        form.project.cues[1].text = 'retain'
        confirm(True)

    QTimer.singleShot(20, during_confirmation)
    form.apply_button.click()
    assert not form.apply_button.isEnabled() and form.page.session.undo_stack.count() == 0
    assert form.project.cues[1].text == 'retain' and '重新预览' in form.notice.text()


def test_invalid_rule_points_at_actual_row_and_escapes_markup(form):
    paste(form, 'A\t<b>ok &<img src=x>')
    form.kind.setCurrentIndex(form.kind.findData('regex'))
    form.find.setText('(')
    form.add.click()
    form.preview_button.click()
    wait(lambda: not form.timer.isActive())
    assert form.rules.invalid == 2 and form.rule_table.currentIndex().row() == 1
    assert '第 2 条' in form.notice.text() and '正则' in form.notice.text()
    form.remove.click()
    form.preview_button.click()
    wait(lambda: form.apply_button.isEnabled())
    assert '<img src=x>' in form.detail.toPlainText()
    assert '<img src=x>' not in form.detail.toHtml()
    form.display.setCurrentIndex(2)
    assert form.comparison.rowCount() == 0
    form.display.setCurrentIndex(0)
    form.uncheck_all.click()
    assert not form.apply_button.isEnabled()
    form.check_all.click()
    assert form.apply_button.isEnabled()


def test_studio_entry_real_stack_and_project_retirement(tmp_path):
    app = QApplication.instance() or QApplication([])
    path = save_project(project(tmp_path), tmp_path / 'live.2byteproj')
    page = SubtitleStudioPage()
    try:
        page.resize(1320, 780)
        page.show()
        app.processEvents()
        page.open_project(path)
        wait(lambda: page.session.project is not None and hasattr(page, 'studio_find_replace_button'))
        page.studio_find_replace_button.click()
        wait(lambda: page._find_dialog and page._find_dialog.isVisible())
        dialog = page._find_dialog
        dialog.batch_button.click()
        batch = dialog._batch_edit
        assert batch and batch.isVisible()
        paste(batch)
        batch.preview_button.click()
        wait(lambda: not batch.timer.isActive())
        assert batch.apply_button.isEnabled(), batch.notice.text()
        QTimer.singleShot(25, lambda: confirm(True))
        batch.apply_button.click()
        assert batch.applied == 6, batch.notice.text()
        stack = page.session.undo_stack
        assert [c.text for c in read_records_only(page.project)] == [f'B C {i}' for i in range(6)]
        stack.undo()
        assert [c.text for c in read_records_only(page.project)] == [f'A B {i}' for i in range(6)]
        stack.redo()
        assert [c.text for c in read_records_only(page.project)] == [f'B C {i}' for i in range(6)]
        page.studio_find_replace_button.click()
        dialog.batch_button.click()
        retired = dialog._batch_edit
        retired.kind.setCurrentIndex(retired.kind.findData('space'))
        retired.add.click()
        retired.preview_button.click()
        job = retired.run
        dialog.retire_project()
        job.worker.join(1)
        assert dialog._batch_edit is None and not job.worker.is_alive() and not job.can_apply
    finally:
        page.close_page()
        page.close()
        page.deleteLater()
        app.processEvents()


def test_scope_clock_supports_long_transcripts():
    assert _ms('102:01:13.3', 0) == 367273300
    assert _ms('1:03,007', 0) == 63007
    assert _ms('9.1', 0) == 9100
    assert _ms('', None) is None
    with pytest.raises(ValueError):
        _ms('40:63', 0)
    with pytest.raises(ValueError):
        _ms('-2', 0)


def test_unsubmitted_inputs_cannot_save_old_values_or_keep_preview_authority(form):
    paste(form)
    form.name.setText('草稿')
    form.preview_button.click()
    wait(lambda: form.apply_button.isEnabled())
    form.find.setText('新的')
    assert not form.apply_button.isEnabled()
    form.save_button.click()
    assert not form.store.read()
    form.find.clear()
    form._edit(form.rules.index(0, 2))
    form.replace.setText('新结果')
    form.save_button.click()
    assert not form.store.read()
    form.add.click()
    form.save_button.click()
    assert form.store.read()['草稿'].rules[0].replace == '新结果'


def test_project_switch_during_confirmation_cancels_nested_dialog(form, tmp_path):
    from shiboken6 import isValid

    page = form.page
    first = page.session.project
    paste(form)
    form.preview_button.click()
    wait(lambda: form.apply_button.isEnabled())

    def replace():
        page.session.project = project(tmp_path)
        form._watch()

    QTimer.singleShot(20, replace)
    form.apply_button.click()
    assert not isValid(form) or not form.isVisible()
    assert page.session.undo_stack.count() == 0
    assert page.session.project is not first
    assert page.session.project.cues[0].text == first.cues[0].text == 'A B 0'


def test_bad_rule_and_cancellation_preserve_explicit_exclusions(form):
    paste(form)
    form.preview_button.click()
    wait(lambda: form.apply_button.isEnabled())
    form.comparison.setData(form.comparison.index(0, 0), Qt.CheckState.Unchecked, Qt.ItemDataRole.CheckStateRole)
    form.kind.setCurrentIndex(form.kind.findData('regex'))
    form.find.setText('(')
    form.add.click()
    form.preview_button.click()
    wait(lambda: not form.timer.isActive())
    assert form.rules.invalid == 3
    form.remove.click()
    form.preview_button.click()
    form.stop_button.click()
    form.preview_button.click()
    wait(lambda: form.apply_button.isEnabled())
    assert form.run.excluded == {0}
    assert form.run.accepted == 5


def test_handoff_never_expands_original_scope_or_translated_track(form):
    page = form.page
    page.session.selected_cue_id = 'c3'
    targets = SimpleNamespace(mode_value=lambda: 'both',
                              track=SimpleNamespace(currentData=lambda: 'translation-records:ja',
                                                    currentText=lambda: '日本語'))
    form.inherit_targets(targets, 'current')
    from twobyteasr.studio.subtitle_text_targets import TextTarget
    from twobyteasr.studio.batch_edit_source import Line

    def matches(key, lang):
        target = (TextTarget(key, 'translation', lang, 'translation-records:' + lang, 'translation')
                  if lang else TextTarget(key, 'original', 'zh', 'S00'))
        return form._scope().matches(Line(target, 'text', 6000, 7500, 'S00', 'pending'))

    assert matches('c3', '') and matches('c3', 'ja')
    assert not matches('c2', '') and not matches('c3', 'en')
    targets.mode_value = lambda: 'translation'
    form.inherit_targets(targets, 'all')
    assert matches('c1', 'ja') and not matches('c1', 'en') and not matches('c1', '')
    targets.mode_value = lambda: 'original'
    page.session.selected_cue_id = 'missing'
    form.inherit_targets(targets, 'speaker')
    with pytest.raises(ValueError):
        form._scope()


def test_timeout_message_survives_preview_teardown_and_no_partial_adoption(form):
    form.project.cues[3].text = form.project.cues[3].original_text = 'a' * 30000 + '!'
    form.kind.setCurrentIndex(form.kind.findData('regex'))
    form.find.setText('^(a+)+$')
    form.replace.setText('X')
    form.add.click()
    form.preview_button.click()
    wait(lambda: not form.timer.isActive())
    assert form.rules.invalid == 1 and '超时' in form.notice.text()
    assert not form.apply_button.isEnabled() and not form.comparison.rowCount()
    assert not form.page.session.undo_stack.count()


def test_reenter_find_with_narrow_scope_retires_old_whole_project_preview(form):
    from twobyteasr.studio.studio_find_replace import FindReplaceDialog
    paste(form)
    form.preview_button.click()
    wait(lambda: form.apply_button.isEnabled())
    assert form.run.accepted == 6
    page = form.page
    targets = SimpleNamespace(mode_value=lambda: 'original', track=SimpleNamespace(currentData=lambda: ''))
    find = SimpleNamespace(_page=page, _batch_edit=form, _return_focus=None,
                           text_targets=targets, _current_scope=lambda: 'selected', reject=lambda: None)
    FindReplaceDialog._open_batch_edit(find)
    assert form.only_selection.isChecked() and not form.apply_button.isEnabled() and form.run is None
    form.preview_button.click()
    wait(lambda: form.apply_button.isEnabled())
    assert {c.line.target.cue_id for c in form.run.selected()} == {'c1', 'c2'}


def test_open_only_lists_filter_choices_and_never_traverses_unowned_evidence(tmp_path, monkeypatch):
    from twobyteasr.studio import batch_edit_source

    app = QApplication.instance() or QApplication([])
    page = QWidget()
    page.session = SimpleNamespace(project=project(tmp_path), undo_stack=QUndoStack())
    seen = []
    identity = batch_edit_source._source_identity

    def record(*args):
        seen.append(True)
        return identity(*args)

    monkeypatch.setattr(batch_edit_source, '_source_identity', record)
    dialog = BatchEditDialog(page, store=SchemeStore(tmp_path/'rules.json'))
    try:
        dialog.show()
        app.processEvents()
        assert not seen and not dialog.apply_button.isEnabled()
        paste(dialog)
        dialog.preview_button.click()
        wait(lambda: not dialog.timer.isActive())
        assert seen == [True] and dialog.run.can_apply
    finally:
        dialog.reject()
        page.close()
        page.deleteLater()
        app.processEvents()
