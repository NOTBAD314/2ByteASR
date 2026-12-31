"""Qt editing and selection with a real document worker and no media I/O."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt, Signal
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox, QToolBar, QWidget

from twobyteasr.studio import document_window
from twobyteasr.studio.document_client import DocumentClient, executable


class SilentPlayer(QWidget):
    error = Signal(str)
    position_changed = Signal(float)
    playback_state_changed = Signal(bool)

    def close_player(self):
        pass


class EditorGuardTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not executable().is_file():
            raise unittest.SkipTest("Build rust-document or set TWOBYTE_DOCUMENT_EXE")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        source = Path(tmp.name) / "input.2byteproj"
        self.dest = source.with_name("saved.2byteproj")
        cues = [dict(id=str(i), start_ms=i*1000, end_ms=i*1000+800, text=f"Line {i}")
                for i in range(300)]
        source.write_text(json.dumps(dict(schema_version=1, media={}, cues=cues)))
        self.client = DocumentClient(source)
        self.addCleanup(self.client.close)
        with patch.object(document_window, "MpvCanvas", SilentPlayer):
            self.w = document_window.DocumentWindow(self.client)
        self.addCleanup(self.dispose)
        self.w.show()
        self.pump()

    def dispose(self):
        if not self.w.closed:
            editor = self.w.table.delegate.active
            if editor is not None:
                QTest.keyClick(editor, Qt.Key_Escape)
            with patch.object(QMessageBox, "question", return_value=QMessageBox.Discard):
                self.w.close()
        self.w.deleteLater()
        self.pump()

    def pump(self):
        for _ in range(3):
            self.app.processEvents()

    def start_edit(self, text):
        index = self.w.model.index(0, 2)
        self.w.table.setCurrentIndex(index)
        self.w.table.edit(index)
        self.pump()
        editor = self.w.table.delegate.active
        self.assertTrue(editor.hasFocus())
        editor.setText(text)
        return editor

    def wait_saved(self):
        for _ in range(100):
            if not self.w.saving:
                break
            QTest.qWait(20)
        self.assertFalse(self.w.saving)
        with DocumentClient(self.dest) as disk:
            return disk.request("get", id="cue:0")["text"]

    def test_close_submits_before_checking_for_unsaved_changes(self):
        self.start_edit("关窗前的输入")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Save) as ask, \
                patch.object(self.w, "choose", return_value=self.dest):
            self.assertFalse(self.w.close())
            ask.assert_called_once()
            self.assertEqual(self.wait_saved(), "关窗前的输入")
        self.assertTrue(self.w.closed)
        self.assertEqual(self.client.revision, 1)

    def test_toolbar_save_and_autosave_during_a_new_draft(self):
        self.start_edit("尚未按回车")
        toolbar = self.w.findChild(QToolBar)
        with patch.object(self.w, "choose", return_value=self.dest):
            QTest.mouseClick(toolbar.widgetForAction(self.w.actions_by_name["save"]), Qt.LeftButton)
        self.assertEqual(self.wait_saved(), "尚未按回车")
        self.assertTrue(self.w.commit("text", id="cue:1", text="提交第二条"))
        editor = self.start_edit("继续输入")
        self.w.autosave.timeout.emit()
        self.assertEqual(self.wait_saved(), "尚未按回车")
        self.assertIs(self.w.table.delegate.active, editor)
        self.assertEqual(editor.text(), "继续输入")
        QTest.keyClick(editor, Qt.Key_S, Qt.ControlModifier)
        self.assertEqual(self.wait_saved(), "继续输入")

    def test_rejected_input_survives_enter_save_export_and_close_until_escape(self):
        editor = self.start_edit("不要丢弃")
        with patch.object(self.client, "edit", side_effect=RuntimeError("拒绝提交")):
            QTest.keyClick(editor, Qt.Key_Return)
            self.pump()
            self.assertFalse(self.w.save(self.dest))
            self.assertFalse(self.w.perform("legacy"))
            self.assertFalse(self.w.export_movie())
            self.assertFalse(self.w.close())
            self.assertTrue(editor.isVisible())
            self.assertEqual(editor.text(), "不要丢弃")
            self.assertIn("拒绝提交", self.w.statusBar().currentMessage())
            self.assertFalse(self.dest.exists())
        QTest.keyClick(editor, Qt.Key_Escape)
        self.pump()
        self.assertIsNone(self.w.table.delegate.active)
        self.assertEqual(self.client.revision, 0)

    def test_ctrl_toggle_marquee_and_delete_agree_with_table_highlight(self):
        t = self.w.timeline
        pts = [t.rect_for(next(r for r in t.rows if r["id"] == str(i))).center() for i in (0, 1)]

        def check(*indices):
            self.pump()
            self.assertEqual(self.w.selected, {f"cue:{i}" for i in indices})
            rows = self.w.table.selectionModel().selectedRows()
            self.assertEqual({index.row() for index in rows}, set(indices))

        QTest.mousePress(t, Qt.LeftButton, Qt.NoModifier, pts[0])
        QTest.mouseMove(t, pts[1])
        QTest.mouseRelease(t, Qt.LeftButton, Qt.NoModifier, pts[1])
        check(0, 1)
        QTest.mouseClick(t, Qt.LeftButton, Qt.NoModifier, pts[1])
        check(1)
        QTest.mouseClick(t, Qt.LeftButton, Qt.ControlModifier, pts[0])
        check(0, 1)
        QTest.mouseClick(t, Qt.LeftButton, Qt.ControlModifier, pts[1])
        check(0)
        self.w.table.setFocus()
        QTest.keyClick(self.w.table, Qt.Key_Delete)
        check()
        self.assertEqual(self.w.model.row(0)["id"], "1")
        self.assertEqual(self.w.model.rowCount(), 299)

    def test_failed_page_retries_after_current_paint(self):
        self.w.table.selectRow(1)
        self.assertEqual(self.w.selected, {"cue:1"})
        with patch.object(self.client, "request", side_effect=RuntimeError("页面读取失败")) as request:
            self.assertIsNone(self.w.model.row(275))
            self.assertIsNone(self.w.model.row(276))
            self.w.cue_clicked(self.w.model.index(275, 2))
            self.assertFalse(self.w.selected)
            request.assert_called_once()
        self.pump()
        self.assertEqual(self.w.model.row(275)["id"], "275")

    def test_remove_tail_never_seeks_to_replacement_current_index(self):
        self.w.table.selectRow(299)
        self.assertEqual(self.w.selected, {"cue:299"})
        self.w.position_ms = 100
        self.assertTrue(self.w.perform("delete"))
        self.pump()
        self.assertFalse(self.w.selected)
        self.assertFalse(self.w.table.currentIndex().isValid())
        self.assertEqual(self.w.position_ms, 100)
        self.assertEqual(self.w.model.rowCount(), 299)

    def test_double_click_return_commits_once_and_reopens_in_legacy_export(self):
        index = self.w.model.index(1, 2)
        cell = self.w.table.visualRect(index).center()
        viewport = self.w.table.viewport()
        QTest.mouseClick(viewport, Qt.LeftButton, Qt.NoModifier, cell)
        QTest.mouseDClick(viewport, Qt.LeftButton, Qt.NoModifier, cell)
        self.pump()
        editor = self.w.table.delegate.active
        editor.setText("第一稿")
        QTest.keyClick(editor, Qt.Key_Return)
        self.pump()
        self.assertEqual(index.data(), "第一稿")
        self.assertEqual(self.client.revision, 1)
        self.w.table.edit(index)
        self.pump()
        self.w.table.delegate.active.setText("最终稿")
        with patch.object(self.w, "choose", return_value=self.dest):
            self.assertTrue(self.w.perform("legacy"), self.w.statusBar().currentMessage())
        with DocumentClient(self.dest) as exported:
            self.assertEqual(exported.request("get", id="cue:1")["text"], "最终稿")
        self.assertEqual(self.client.revision, 2)


if __name__ == "__main__":
    unittest.main()
