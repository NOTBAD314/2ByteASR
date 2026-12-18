"""The divider between the numbers and the key lanes (the clip's and the caption's transform list).

2026-12-15 (user: the left side was far too wide for what it held, the lanes tiny with the divider
at its end): ``LaneSplit``. By itself the left column is as wide as its texts need. Dragged to the
left the names go first, then the numbers; icons, ‹ ◆ › and the lanes stay. The width is kept in
pixels for both lists, a double-click forgets it, and the share saved by the older caption list
(``studio/caption_motion_split``) is not read.
"""
import time

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, QSettings, Qt
from PySide6.QtGui import QEnterEvent, QMouseEvent
from PySide6.QtWidgets import QApplication

from tests.test_motion_workflow_ui import close, make_page
from twobyteasr.studio.video_motion_list import DIVIDER_W, LANE_GAP, LEFT_EXTRA, LaneSplit

KEY = LaneSplit.SPLIT_KEY


def settings():
    return QSettings('2ByteASR', '2ByteASR')


def listing_of(app, page, which):
    if which == 'caption':
        return page.caption_transform_panel.motion_list
    deadline = time.monotonic() + 20                 # the 视频 page is built in slices
    while getattr(page, 'video_ease_editor', None) is None and time.monotonic() < deadline:
        app.processEvents(); time.sleep(.01)
    return page.video_motion_list


def mouse(widget, kind, x, double=False):
    point = QPointF(x, widget.height() / 2)
    buttons = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseButtonRelease else Qt.MouseButton.LeftButton
    QApplication.sendEvent(widget, QMouseEvent(QEvent.Type.MouseButtonDblClick if double else kind, point,
                                               widget.mapToGlobal(point), Qt.MouseButton.LeftButton, buttons,
                                               Qt.KeyboardModifier.NoModifier))


def lay_out(listing, width):
    """The page is never shown here: ``grab`` sends the pending resize and lays the rows out."""
    listing.setFixedWidth(width)                     # its parent's layout would undo a resize
    listing.grab()
    QApplication.processEvents()
    listing.grab()


def drag(listing, dx):
    mouse(listing.divider, QEvent.Type.MouseButtonPress, 4)
    mouse(listing.divider, QEvent.Type.MouseMove, 4 + dx)
    mouse(listing.divider, QEvent.Type.MouseButtonRelease, 4)
    listing.grab()
    QApplication.processEvents()
    listing.grab()


def lane(listing):
    return listing.rows['position'].track


@pytest.mark.parametrize('which', ('caption', 'clip'))
def test_the_left_column_takes_what_its_texts_need_and_the_lanes_the_rest(tmp_path, which):
    settings().remove(KEY)
    app, page = make_page(tmp_path)
    try:
        listing = listing_of(app, page, which)
        # The user's panel (453 px) leaves the list 416 px: the caption's lanes were 80 px there.
        for width, least in ((416, 195), (640, 390), (720, 460)):
            lay_out(listing, width)
            assert listing.names_shown and listing.numbers_shown
            assert lane(listing).width() >= least, (width, lane(listing).width())
            for row in listing.split_rows():
                label = row.label
                assert label.fontMetrics().horizontalAdvance(label.text()) <= label.width(), label.text()
        # Wide: no wider than everything at full size. Narrow (the panel's 360 px): the lanes still lead.
        assert listing.left == listing.split_stages()[3]
        lay_out(listing, 297)
        assert listing.numbers_shown and lane(listing).width() >= 110
        assert not listing.rows['position'].box.isHidden()
    finally:
        close(page)


@pytest.mark.parametrize('which', ('caption', 'clip'))
def test_the_divider_drags_to_icons_and_lanes_saves_and_resets(tmp_path, which):
    settings().remove(KEY)
    app, page = make_page(tmp_path)
    try:
        listing = listing_of(app, page, which)
        lay_out(listing, 416)
        bare, numbers, names, full = listing.split_stages()
        assert bare < numbers < names < full
        divider, start, rows = listing.divider, listing.left, listing.split_rows()
        assert divider.cursor().shape() == Qt.CursorShape.SplitHCursor
        middle = lane(listing).mapTo(listing, QPoint(0, 0)).x() - LANE_GAP / 2
        assert divider.x() + DIVIDER_W / 2 == middle                      # on the gap before the lanes
        QApplication.sendEvent(divider, QEnterEvent(QPointF(3, 9), QPointF(3, 9), divider.mapToGlobal(QPointF(3, 9))))
        assert divider.hot
        QApplication.sendEvent(divider, QEvent(QEvent.Type.Leave))
        assert not divider.hot

        # The names go, the numbers stay; the icon says the name.
        drag(listing, numbers - start + 3)
        assert listing.left == numbers + 3 and listing.numbers_shown and not listing.names_shown
        assert all(row.label.isHidden() and not row.box.isHidden() for row in rows)
        assert listing.rows['opacity'].icon.toolTip() == '不透明度'
        assert settings().value(KEY, type=int) == listing.left
        # All the way: icons, ‹ ◆ › and lanes on more than three quarters of the list.
        drag(listing, -2000)
        assert listing.left == bare and not listing.numbers_shown
        assert all(row.box.isHidden() for row in rows)
        assert lane(listing).width() >= .75 * listing.width()
        # A wider panel gives its width to the lanes.
        wide = lane(listing).width()
        lay_out(listing, 600)
        assert listing.left == bare and lane(listing).width() == wide + 600 - 416
        # To the right: no farther than its texts plus a little, and never over most of the list.
        drag(listing, 2000)
        assert listing.left == full + LEFT_EXTRA and listing.names_shown and listing.numbers_shown
        lay_out(listing, 416)
        assert listing.left <= .6 * 416 and lane(listing).width() >= 150
        # Double-click: back to the default and forgotten.
        mouse(divider, QEvent.Type.MouseButtonPress, 4)
        mouse(divider, QEvent.Type.MouseButtonRelease, 4)
        mouse(divider, QEvent.Type.MouseButtonPress, 4, double=True)
        mouse(divider, QEvent.Type.MouseButtonRelease, 4)
        assert listing.left == start and settings().value(KEY) is None
    finally:
        settings().remove(KEY)
        close(page)


def test_both_lists_share_a_saved_width_and_the_old_share_is_not_read(tmp_path):
    settings().setValue('studio/caption_motion_split', .9)
    settings().remove(KEY)
    app, page = make_page(tmp_path)
    try:
        for which in ('caption', 'clip'):
            listing = listing_of(app, page, which)
            listing._read_saved()
            lay_out(listing, 416)
            assert listing.left == listing.default_left() < 220
        settings().setValue(KEY, listing_of(app, page, 'caption').split_stages()[1])
        for which in ('caption', 'clip'):
            listing = listing_of(app, page, which)
            listing._read_saved()                          # what showing the list does
            listing.apply_split()
            assert listing.numbers_shown and not listing.names_shown
        for broken in ('', 'x', -5, 10 ** 9):
            settings().setValue(KEY, broken)
            listing._read_saved()
            listing.apply_split()
            assert listing.split_stages()[0] <= listing.left <= listing.left_most()
    finally:
        settings().remove(KEY)
        settings().remove('studio/caption_motion_split')
        close(page)


def test_a_long_translated_name_is_shortened_before_the_lanes_suffer(tmp_path):
    settings().remove(KEY)
    app, page = make_page(tmp_path)
    try:
        listing = listing_of(app, page, 'caption')
        label = listing.rows['opacity'].label
        label.setText('Прозрачность слоя субтитров')
        listing.apply_split()
        lay_out(listing, 416)
        assert listing.names_shown and lane(listing).width() >= 185
        assert label.text() == 'Прозрачность слоя субтитров'           # shown with …, kept whole
        assert label.width() < label.fontMetrics().horizontalAdvance(label.text())
        box = listing.rows['opacity'].box
        assert label.mapTo(listing, QPoint(label.width(), 0)).x() <= box.mapTo(listing, QPoint(0, 0)).x()
    finally:
        close(page)
