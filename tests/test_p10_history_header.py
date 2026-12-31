"""Prevent the recognition history title, selectors and search controls from colliding."""
from PySide6.QtCore import QRect, Qt
from PySide6.QtWidgets import QApplication, QLabel, QStackedWidget, QPushButton
from PySide6.QtTest import QTest

from twobyteasr.design import theme_manager
from twobyteasr.design.typography import application_font
from twobyteasr.recognition.recognition_history import RecognitionHistoryPage


def test_history_page_at_stacked_widths(tmp_path):
    app = QApplication.instance() or QApplication([])
    theme_manager.apply_application_theme(app, 'grape')
    app.setFont(application_font())
    folder = tmp_path / 'generated-reports'
    folder.mkdir()
    host = QStackedWidget()
    page = RecognitionHistoryPage(folder, index_path=tmp_path / 'index.json')
    host.addWidget(page)
    host.setFixedSize(1032, 826)
    host.show()
    try:
        title = page.findChild(QLabel, "historyTitle")
        online = page.findChild(QPushButton, "historyOnlineDownloads")
        tools = page.findChildren(QPushButton, "historyToolButton")
        commands = list(page.view_buttons.values()) + [page.search, online, *tools]
        first = page.view_buttons["media"]
        for width in (1032, 1104, 2146, 1032):
            host.setFixedSize(width, 826)
            for _ in range(6):
                app.processEvents()
            assert page.width() == width
            boxes = []
            for button in (title, *commands):
                assert button.isVisible()
                center = button.mapTo(page, button.rect().center())
                hit = page.childAt(center)
                if button is not title:
                    assert hit == button or hit and button.isAncestorOf(hit), (width, button, hit)
                rect = QRect(button.mapTo(page, button.rect().topLeft()), button.size())
                assert page.rect().contains(rect)
                assert not any(rect.intersects(r) for r in boxes), (width, rect, boxes)
                boxes.append(rect)
            assert title.width() >= title.fontMetrics().horizontalAdvance(title.text())
            assert page.search.width() >= page.search.fontMetrics().horizontalAdvance(page.search.placeholderText())
            first_y = first.mapTo(page, first.rect().center()).y()
            query_y = page.search.mapTo(page, page.search.rect().center()).y()
            if width < 1200:
                assert query_y > first_y + first.height()
            else:
                assert abs(query_y - first_y) < 4
            for key in ("time", "media"):
                QTest.mouseClick(page.view_buttons[key], Qt.LeftButton)
                app.processEvents()
                assert page._view == key
                assert page.view_buttons[key].isChecked()
    finally:
        host.close()
        host.deleteLater()
        app.processEvents()
