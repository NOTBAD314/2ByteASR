"""Current completion geometry contract; native screenshots are audited separately."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QApplication, QToolButton, QWidget
from twobyteasr.i18n import apply_ui_language
from twobyteasr.ui import MainWindow

APP = QApplication.instance() or QApplication([])


def completion_page():
    shell = MainWindow.__new__(MainWindow)
    QWidget.__init__(shell)
    shell._completion_log_generation = 0
    page = shell._result_page()
    shell.result_task_selector.hide()
    shell.result_icon.hide()
    shell.result_review_status.hide()
    shell.result_summary.setText('识别成功 · 43 条字幕 · 存在待审核项')
    shell.open_priority_review_button.show()
    return shell, page


def test_top_alignment_shared_three_columns_and_fold_growth():
    shell, page = completion_page()
    page.resize(1240, 940)
    page.show()
    apply_ui_language(page, 'zh')
    APP.processEvents()
    viewport = page.viewport()
    assert 20 <= shell.result_summary_card.mapTo(viewport, QPoint()).y() <= 28
    assert shell.result_action_grid.columns == 3
    assert shell.result_secondary_layout is shell.result_action_grid.grid
    cards = shell.result_action_grid.cards
    buttons = shell.result_action_grid.secondary_actions
    for card, button in zip(cards, buttons):
        assert abs(card.x()-button.x()) <= 1
        assert abs(card.width()-button.width()) <= 1
    assert max(card.width() for card in cards)-min(card.width() for card in cards) <= 1
    assert buttons[0].y()-cards[0].geometry().bottom()-1 == 12
    assert len({button.height() for button in buttons}) == 1
    # The normal translation pass protects text with nonzero minimum widths.
    # Their actual common-grid rectangles must still adapt when resized.
    assert any(button.minimumWidth() > 0 for button in buttons)
    assert all(button.minimumWidth() <= button.width() <= button.maximumWidth() for button in buttons)
    original_widths = [button.width() for button in buttons]
    page.resize(1100, 940)
    APP.processEvents()
    assert shell.result_action_grid.columns == 3
    assert all(button.width() < before for button, before in zip(buttons, original_widths))
    assert all(abs(card.width()-button.width()) <= 1 for card, button in zip(cards, buttons))
    page.resize(1240, 940)
    APP.processEvents()
    assert [button.width() for button in buttons] == original_widths
    assert not shell.result_files_toggle.isChecked() and not shell.result_log_toggle.isChecked()
    before = shell.result_action_grid.mapTo(viewport, QPoint()).y()
    shell.result_files_toggle.setChecked(True)
    APP.processEvents()
    assert shell.result_action_grid.mapTo(viewport, QPoint()).y() > before
    title, arrow = shell.result_more_button.content_rects()
    assert arrow.center().y() == shell.result_more_button.height()/2
    assert title.width() > 0
    page.close()
    page.deleteLater()
    shell.deleteLater()
    APP.processEvents()


def test_narrow_page_stacks_all_operations_and_scrolls_without_horizontal_overflow():
    shell, page = completion_page()
    page.resize(580, 420)
    page.show()
    APP.processEvents()
    assert shell.result_action_grid.columns == 1
    assert page.verticalScrollBar().maximum() > 0
    assert page.horizontalScrollBar().maximum() == 0
    controls = shell.result_action_grid.cards + shell.result_action_grid.secondary_actions
    assert all(earlier.geometry().bottom() < later.geometry().top() for earlier, later in zip(controls, controls[1:]))
    assert all(control.width() <= page.viewport().width() for control in controls)
    assert len({control.x() for control in controls}) == 1
    page.close()
    page.deleteLater()
    shell.deleteLater()
    APP.processEvents()
