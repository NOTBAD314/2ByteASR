"""2026-12-06 cover editor fixes from the user's screenshots.

* 字体 / 字重 boxes were cut off at the right edge of the side panel (no arrow,
  no way to pick a font) and clicking the text did not open the list.
* Unsaved-cover questions were Windows message boxes, not the app's rounded ones.
* Opening 选择模板 flashed a row of empty little windows: widgets were made
  visible before they had a parent, so each one briefly became a top-level window.
"""
import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QObject, QPoint, QSettings, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox, QSizePolicy

from twobyteasr.cover.cover_document import CoverDocument


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


class _TopLevelShows(QObject):
    def __init__(self, allowed):
        super().__init__()
        self.allowed = allowed
        self.shown = []

    def eventFilter(self, watched, event):  # noqa: N802
        if event.type() == QEvent.Type.Show and getattr(watched, 'isWindow', lambda: False)() \
                and watched not in self.allowed and watched.parent() is None:
            self.shown.append(type(watched).__name__)
        return False


def _editor(app):
    from twobyteasr.cover.cover_editor import CoverEditor
    editor = CoverEditor(CoverDocument(width=1280, height=720))
    editor.resize(1024, 560)
    editor.show()
    editor.add_text()
    editor.show_side_tab('properties')
    app.processEvents()
    return editor


def _close(editor):
    editor.session.saved_signature = editor.session.document.signature()
    editor.close()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_template_picker_opens_without_flashing_top_level_windows(app, tmp_path):
    from twobyteasr.cover.cover_local_library import LocalCoverLibrary
    from twobyteasr.cover.cover_templates_ui import TemplatePicker
    watcher = _TopLevelShows(allowed=set())
    app.installEventFilter(watcher)
    try:
        picker = TemplatePicker(LocalCoverLibrary(tmp_path / 'library'),
                                QSettings(str(tmp_path / 's.ini'), QSettings.IniFormat),
                                local=True, has_frame=True,
                                frame=SimpleNamespace(source={'milliseconds': 61_000}), defer_preview=True)
        app.processEvents()
    finally:
        app.removeEventFilter(watcher)
    assert watcher.shown == []
    # The widgets that used to flash are still shown where they belong.
    assert picker.before_after.parent() is not None and not picker.before_after.isHidden()
    assert picker.replace.parent() is not None and not picker.replace.isHidden()
    picker.deleteLater()


def test_font_boxes_fill_the_panel_and_the_list_widens(app):
    editor = _editor(app)
    try:
        for combo in (editor.font_family, editor.font_weight):
            assert combo.sizePolicy().horizontalPolicy() == QSizePolicy.Policy.Ignored
            assert combo.minimumSizeHint().width() <= 60
            # The whole box, arrow included, lies inside the visible panel.
            right = combo.mapTo(editor.scroll.viewport(), QPoint(combo.width(), 0)).x()
            assert right <= editor.scroll.viewport().width()
        editor.font_family.addItem('锐字逼格青春体简2.0 超长字体名称用于测试下拉清单宽度', 'long-font')
        editor.font_family.showPopup()
        app.processEvents()
        view = editor.font_family.view()
        longest = view.fontMetrics().horizontalAdvance(editor.font_family.itemText(editor.font_family.count() - 1))
        assert view.minimumWidth() >= min(longest, int(editor.font_family.screen().availableGeometry().width() * .6))
        editor.font_family.hidePopup()
    finally:
        _close(editor)


@pytest.mark.parametrize("arrow", [False, True])
def test_click_anywhere_in_the_font_box_opens_the_list_and_typing_searches(app, arrow):
    editor = _editor(app)
    try:
        combo = editor.font_family
        edit = combo.lineEdit()
        assert not combo.view().isVisible()
        target = combo if arrow else edit
        pos = QPoint(combo.width() - 9, combo.height() // 2) if arrow else edit.rect().center()
        QTest.mousePress(target, Qt.MouseButton.LeftButton, pos=pos)
        app.processEvents()
        assert not combo.view().isVisible()
        QTest.mouseRelease(target, Qt.MouseButton.LeftButton, pos=pos)
        app.processEvents()
        assert combo.view().isVisible()
        QTest.keyClick(combo.view(), Qt.Key.Key_A)
        app.processEvents()
        assert not combo.view().isVisible()
        assert edit.text().endswith('a') or edit.text().endswith('A')
    finally:
        _close(editor)


def test_side_panel_never_clips_its_widest_row(app):
    editor = _editor(app)
    try:
        editor.splitter.setSizes([2000, 10])  # drag the panel as narrow as it goes
        app.processEvents()
        host = editor.scroll.widget()
        assert host.width() >= host.minimumSizeHint().width()
        assert editor.scroll.viewport().width() >= host.minimumSizeHint().width()
    finally:
        _close(editor)


def test_unsaved_cover_asks_in_the_rounded_window(app):
    from twobyteasr.projects.save_changes_dialog import SaveChangesDialog
    editor = _editor(app)
    seen = []

    def answer():
        dialog = QApplication.activeModalWidget()
        seen.append(dialog)
        if dialog is not None:
            dialog.button(QMessageBox.StandardButton.Cancel).click()

    try:
        QTimer.singleShot(30, answer)
        editor.close()
        assert seen and isinstance(seen[0], SaveChangesDialog)
        assert not isinstance(seen[0], QMessageBox)
        assert '封面' in seen[0].windowTitle() or '封面' in seen[0].informativeText()
        assert editor.isVisible() and editor.session.dirty
    finally:
        _close(editor)


def test_candy_message_returns_the_clicked_choice(app):
    from twobyteasr.app.candy_message import CandyChoice, ask_candy, CandyMessage

    def click():
        dialog = QApplication.activeModalWidget()
        assert isinstance(dialog, CandyMessage)
        dialog.tiles['overwrite'].click()

    QTimer.singleShot(30, click)
    value = ask_candy(None, title='确认另存为', heading='目标位置已有同名文件。要覆盖吗？', default='keep',
                      cancel_value='keep',
                      choices=[CandyChoice('overwrite', '覆盖', tone='drop'), CandyChoice('keep', '不覆盖')])
    assert value == 'overwrite'
