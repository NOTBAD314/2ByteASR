"""Every widget sheet that asks for weight 600+ gets the bundled Heavy face (2026-12-14)."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from twobyteasr.design.typography import install_emphasis_hook


def _app():
    return QApplication.instance() or QApplication([])


def test_bold_widget_sheets_get_heavy_and_own_fonts_stay():
    _app()
    install_emphasis_hook()
    install_emphasis_hook()                       # twice is harmless
    label = QLabel("章节向导")
    label.setStyleSheet("color: #fff; font-size: 15px; font-weight: 800;")
    assert "Source Han Sans SC Heavy" in label.styleSheet()
    button = QPushButton("分章")
    button.setStyleSheet("QPushButton { font-weight: 700; } QPushButton:hover { color: red; }")
    assert "Source Han Sans SC Heavy" in button.styleSheet()
    plain = QLabel("正文")
    plain.setStyleSheet("color: #ccc; font-size: 13px;")
    assert plain.styleSheet() == "color: #ccc; font-size: 13px;"
    mono = QLabel("00:01.4")
    mono.setFont(QFont("Consolas"))
    mono.setStyleSheet("font-weight: 700;")
    assert mono.styleSheet() == "font-weight: 700;"
