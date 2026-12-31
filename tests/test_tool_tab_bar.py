"""Square tool track and complete labels across themes and drawer widths."""
import pytest
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import QApplication, QTabWidget, QWidget

from twobyteasr.studio.tool_tab_bar import SHORT_LABELS, ToolTabSelector


@pytest.mark.parametrize('theme', ['grape', 'warm'])
@pytest.mark.parametrize('width', [440, 280, 180])
def test_square_track_complete_labels_and_switching(monkeypatch, theme, width):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr('twobyteasr.design.theme_manager.theme_key', lambda: theme)
    drawer = QTabWidget()
    labels = ['AI设计', '样式', '动效', '视频', '剪辑助手', '素材']
    for label in labels:
        drawer.addTab(QWidget(), label)
    selector = ToolTabSelector(drawer)
    selector.resize(width, selector.height())
    selector.show()
    app.processEvents()
    try:
        image = selector.grab().toImage()
        track = image.pixelColor(image.width() // 2, 0)
        assert image.pixelColor(0, 0) == track
        assert image.pixelColor(image.width() - 1, 0) == track
        if width == 440:
            assert max(b.geometry().top() for b in selector.buttons) < min(b.geometry().bottom() for b in selector.buttons)
        for index, button in enumerate(selector.buttons):
            assert button.text() == SHORT_LABELS.get(labels[index], labels[index])
            assert button.accessibleName() == labels[index]
            assert button.width() >= QFontMetrics(button.font()).horizontalAdvance(button.text()) + 6
            assert selector.rect().contains(button.geometry())
            button.click()
            assert drawer.currentIndex() == index and button.isChecked()
        assert selector.buttons[-1].text() == '素材'
    finally:
        selector.close()
        selector.deleteLater()
        drawer.deleteLater()
        app.processEvents()


def test_order_hidden_pages_and_manage_button(monkeypatch):
    """2026-12-03 (design ③): user order, hidden pages, current hidden page still shown."""
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr('twobyteasr.design.theme_manager.theme_key', lambda: 'grape')
    drawer = QTabWidget()
    labels = ['AI设计', '样式', '动效', '视频', '剪辑助手', '素材', '蒙版', '调色', '关键帧']
    for label in labels:
        drawer.addTab(QWidget(), label)
    selector = ToolTabSelector(drawer, order=[0, 1, 2, 6, 7, 8, 3, 4, 5], hidden={4}, manage=True)
    requested = []
    selector.manageRequested.connect(lambda: requested.append(True))
    selector.resize(440, selector.height())
    selector.show()
    app.processEvents()
    try:
        visible = [b for b in selector.buttons if b.isVisible()]
        assert [b.text() for b in sorted(visible, key=lambda b: b.geometry().left())] == \
            ['AI', '样式', '动效', '蒙版', '调色', '关键帧', '视频', '素材']
        assert len({b.geometry().top() for b in visible}) == 1  # one row at 440 px
        assert selector.manage_button.geometry().left() >= max(b.geometry().right() for b in visible)
        selector.manage_button.click()
        assert requested == [True]
        drawer.setCurrentIndex(4)  # a command opens the hidden 剪辑助手 page
        app.processEvents()
        assert selector.buttons[4].isVisible() and selector.buttons[4].isChecked()
        selector.set_layout([0, 1], {1})
        assert selector.order[:2] == [0, 1] and len(selector.order) == 9
        selector.set_layout(list(range(9)), set(range(9)))
        assert len(selector.hidden) == 8  # never hide every page
    finally:
        selector.close()
        selector.deleteLater()
        drawer.deleteLater()
        app.processEvents()


def test_language_burst_remeasures_tabs_once_at_fixed_width(monkeypatch):
    app = QApplication.instance() or QApplication([])
    drawer = QTabWidget()
    for n in range(8):
        drawer.addTab(QWidget(), str(n))
    bar = ToolTabSelector(drawer)
    bar.resize(360,bar.height())
    bar.show()
    app.processEvents()
    app.processEvents()
    try:
        row = []
        old = bar.sync
        def sync():
            row.append(True)
            old()
        monkeypatch.setattr(bar,'sync',sync)
        for n in range(8):
            drawer.setTabText(n,'Motion tools '+str(n))
            bar.retranslate_ui()
        app.processEvents()
        app.processEvents()
        assert len(row)==1
        assert len({b.y() for b in bar.buttons})>1
        for button, width in zip(bar.buttons,bar._cell_widths(bar._shown())):
            assert button.width()>=width
            assert bar.rect().contains(button.geometry())
    finally:
        bar.close()
        drawer.close()
