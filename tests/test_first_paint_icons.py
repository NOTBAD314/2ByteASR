"""The icons of the editor are drawn before its first paint, not in it."""
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QSize
from PySide6.QtWidgets import QApplication, QHBoxLayout, QPushButton, QToolButton, QWidget


def test_the_first_paint_finds_every_visible_icon_drawn(monkeypatch):
    app = QApplication.instance() or QApplication([])
    from twobyteasr.design import themed_icons
    drawn = []
    real = themed_icons._CachedIconEngine.pixmap

    def pixmap(self, size, mode, state):
        if (size.width(), size.height(), mode.value, state.value) not in self._cache:
            drawn.append(size.width())
        return real(self, size, mode, state)

    monkeypatch.setattr(themed_icons._CachedIconEngine, 'pixmap', pixmap)
    page = QWidget()
    row = QHBoxLayout(page)
    buttons = [QPushButton(), QToolButton(), QToolButton(), QToolButton(), QToolButton()]
    for index, (button, name) in enumerate(zip(buttons, ('fa5s.home', 'fa5s.cog', 'fa5s.th-large', 'fa5s.play', 'fa5s.save'))):
        button.setIconSize(QSize(16 + index, 16 + index))
        themed_icons.install_themed_icon(button, name, 'primary')
        row.addWidget(button)
    buttons[2].setEnabled(False)
    buttons[3].setCheckable(True)
    buttons[3].setChecked(True)
    buttons[4].hide()
    drawn.clear()
    for _ in themed_icons.prepare_icons(page):
        pass
    assert sorted(drawn) == [16, 17, 18, 19]        # what is hidden is not drawn
    page.grab()
    assert len(drawn) == 4
    page.deleteLater()
    app.processEvents()
