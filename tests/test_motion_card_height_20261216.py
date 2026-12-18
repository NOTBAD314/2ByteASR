"""字幕动效: the chosen card keeps its own height when it is styled again.

User (2026-12-16, with a picture): the first card of the grid, the chosen 「无」, sat too low, was cut
off and had no name. Once the 链接下载 window was opened, every button is styled again as it is shown
or chosen (``theme_manager._follow_checked_emphasis``); that gave the card the app's button height,
and the grid then centred the short card in its row. It stayed so until the panel's width changed.
"""
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtTest import QTest

from tests.test_motion_workflow_ui import close, make_page


def _wait(app, condition, rounds=300):
    for _ in range(rounds):
        app.processEvents()
        if condition():
            return True
        QTest.qWait(10)
    return condition()


def _open(tmp_path):
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from twobyteasr.design.theme_manager import apply_theme
    apply_theme('grape', app)
    app, page = make_page(tmp_path)
    page.resize(1600, 900)
    page.show()
    widget = page.motion_inspector
    while widget is not page:                    # the workspace waits for a video; the panel does not
        if widget.isHidden():
            widget.show()
        widget = widget.parentWidget()
    from twobyteasr.studio.tool_panel_pages import show_tool_panel
    show_tool_panel(page, 'motion')
    inspector = page.motion_inspector
    assert _wait(app, lambda: len([1 for stage, _ in inspector._cards if stage == 'entry']) == 40 and inspector.isVisible())
    return app, page, inspector


def _row(inspector, *keys):
    """(top, height) of each card and whether its picture and name fit inside it."""
    from twobyteasr.design import card_grid
    cards = [inspector._cards['entry', key] for key in keys]
    return [(card.y(), card.height(), card.preview.geometry().bottom() + card_grid.NAME_GAP + card_grid.NAME_HEIGHT <= card.height())
            for card in cards]


def test_the_chosen_card_stays_in_line_with_its_row(tmp_path):
    from twobyteasr.design import typography
    known = set(typography.CHECKED_EMPHASIS)
    app, page, inspector = _open(tmp_path)
    try:
        before = _row(inspector, 'none', 'soft_fade', 'float_up')
        assert len(set(before)) == 1 and before[0][2], before
        from PySide6.QtWidgets import QWidget
        from twobyteasr.app.link_download_widgets import apply_link_sheet
        window = QWidget()
        apply_link_sheet(window)                     # what opening 链接下载 does
        assert 'QPushButton' in typography.CHECKED_EMPHASIS
        page.motion_page.show_segment(1)
        page.motion_page.show_segment(0)
        for key in ('soft_fade', 'none'):
            inspector.choose('entry', key)
            assert _wait(app, lambda: inspector._cards['entry', key].isChecked())
            QTest.qWait(60)
            assert _row(inspector, 'none', 'soft_fade', 'float_up') == before, key
    finally:
        typography.CHECKED_EMPHASIS.clear()
        typography.CHECKED_EMPHASIS.update(known)
        close(page)


def test_a_card_styled_again_keeps_its_height_and_still_follows_the_width(tmp_path):
    app, page, inspector = _open(tmp_path)
    try:
        card, peer = inspector._cards['entry', 'none'], inspector._cards['entry', 'soft_fade']
        height = card.height()
        card.style().unpolish(card)
        card.style().polish(card)
        card.updateGeometry()
        QTest.qWait(60)
        assert card.height() == peer.height() == height and card.y() == peer.y()
        card.fit_width(card.width() + 60)                # a wider panel: the card grows with its picture
        assert card.height() > height
    finally:
        close(page)
