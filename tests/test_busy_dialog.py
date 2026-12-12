"""2026-12-09 (user): 「正在生成嵌套画面…」 was a plain Windows dialog. ``BusyDialog`` stands in for
``QProgressDialog`` with the product's rounded window; the places that wait use it unchanged."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from twobyteasr.app.busy_dialog import BusyDialog


@pytest.fixture(scope="module", autouse=True)
def app():
    return QApplication.instance() or QApplication([])


def test_it_is_the_products_window_and_shows_how_far_the_work_is():
    owner = QWidget()
    box = BusyDialog("正在生成嵌套画面…", "取消", 0, 100, owner)
    box.setWindowTitle("嵌套序列")
    assert box.windowFlags() & Qt.WindowType.FramelessWindowHint
    assert box.shell.title_label.text() == "嵌套序列" and box.labelText() == "正在生成嵌套画面…"
    assert box.cancel_button.text() == "取消" and not box.isVisible()
    box.setMinimumDuration(0)
    box.setValue(37)
    assert box.isVisible() and box.percent.text() == "37%" and box.value() == 37
    box.setValue(100)                       # done: it goes away by itself, as QProgressDialog does
    assert not box.isVisible() and not box.wasCanceled()
    box.close()


def test_the_button_escape_and_the_cross_all_mean_cancel_once():
    owner = QWidget()
    for press in ("button", "escape", "cross"):
        box = BusyDialog("下载中", "取消", 0, 0, owner)
        heard = []
        box.canceled.connect(lambda: heard.append(1))
        box.show()
        assert box.percent.isHidden()       # 0–0: only "something is going on"
        if press == "button":
            QTest.mouseClick(box.cancel_button, Qt.MouseButton.LeftButton)
        elif press == "escape":
            QTest.keyClick(box, Qt.Key.Key_Escape)
        else:
            QTest.mouseClick(box.shell.close_button, Qt.MouseButton.LeftButton)
        assert heard == [1] and box.wasCanceled() and not box.isVisible(), press
        box.cancel()
        assert heard == [1]
        box.close()


def test_a_short_wait_never_shows_it_and_keeping_it_open_at_the_end_is_possible():
    owner = QWidget()
    quick = BusyDialog("很快", "取消", 0, 10, owner)
    quick.setMinimumDuration(400)
    for step in range(11):
        quick.setValue(step)
    QTest.qWait(450)
    assert not quick.isVisible()            # finished before the 400 ms were over
    kept = BusyDialog("留着", "取消", 0, 10, owner)
    kept.setAutoClose(False)
    kept.setMinimumDuration(0)
    kept.setValue(10)
    assert kept.isVisible() and kept.percent.text() == "100%"
    kept.close()
    waiting = BusyDialog("等着", "取消", 0, 10, owner)
    waiting.setMinimumDuration(60)
    QTest.qWait(150)
    assert waiting.isVisible()              # shows by itself once the wait has lasted that long
    waiting.close()
