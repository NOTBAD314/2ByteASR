"""2026-12-09 变换页: names never cut, and a handle between the numbers and the key tracks.

The caption's transform list has ``SplitColumns``: drag the handle, it lights on hover, stops at
its bounds, remembers the share in the user's settings, and a double-click puts it back. (The
clip's 视频 list had it too until draft A3 gave it a fixed narrow left column on 12-09:
``tests/test_transform_card_a3.py``.)
"""
import time

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, QSettings, Qt
from PySide6.QtGui import QEnterEvent, QFont, QFontMetrics, QMouseEvent
from PySide6.QtWidgets import QApplication

from tests.test_motion_workflow_ui import close, make_page
from twobyteasr.studio.video_motion_list import DIVIDER_W, KEYS_W, TRACK_MIN


def listing_of(app, page, which):
    if which == 'caption':
        return page.caption_transform_panel.motion_list
    deadline = time.monotonic() + 20                 # the 视频 page is built in slices
    while getattr(page, 'video_motion_list', None) is None and time.monotonic() < deadline:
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
    listing.resize(width, max(220, listing.sizeHint().height()))
    listing.grab()
    QApplication.processEvents()


def drag(divider, dx):
    mouse(divider, QEvent.Type.MouseButtonPress, 4)
    mouse(divider, QEvent.Type.MouseMove, 4 + dx)
    mouse(divider, QEvent.Type.MouseButtonRelease, 4)


@pytest.mark.parametrize('which', ('caption',))
def test_names_fit_and_the_divider_drags_saves_and_resets(tmp_path, which):
    app, page = make_page(tmp_path)
    try:
        listing = listing_of(app, page, which)
        listing.reset_split()
        lay_out(listing, 640)
        for row in listing.rows.values():
            font = QFont(row.label.font()); font.setWeight(QFont.Weight.DemiBold)
            room = row.head.width() - 2 - 4 - 24 - 6      # margins, the icon and the gap beside it
            assert QFontMetrics(font).horizontalAdvance(row.label.text()) <= room, row.label.text()
        assert listing.rows['opacity'].label.text() == '不透明度'
        divider = listing.divider
        track = listing.rows['opacity'].track
        assert divider.cursor().shape() == Qt.CursorShape.SplitHCursor
        assert divider.x() + DIVIDER_W == track.mapTo(listing, QPoint(0, 0)).x()   # it sits in the gap
        QApplication.sendEvent(divider, QEnterEvent(QPointF(3, 9), QPointF(3, 9), divider.mapToGlobal(QPointF(3, 9))))
        assert divider.hot
        QApplication.sendEvent(divider, QEvent(QEvent.Type.Leave))
        assert not divider.hot

        start = listing.value_w
        drag(divider, 60)
        listing.grab()
        assert listing.value_w == start + 60
        assert listing.divider.x() + DIVIDER_W == track.mapTo(listing, QPoint(0, 0)).x()
        saved = float(QSettings('2ByteASR', '2ByteASR').value(listing.split_key))
        assert saved == pytest.approx((listing.name_w + listing.value_w + KEYS_W) / listing.content_width(), abs=1e-3)
        # The share holds when the panel is resized.
        lay_out(listing, 820)
        assert abs(listing.name_w + listing.value_w + KEYS_W - saved * listing.content_width()) <= 1
        # Bounds: the numbers never narrower than they were laid out for, the tracks keep their room.
        drag(divider, -2000)
        assert listing.value_w == listing.value_least == listing.value_default
        drag(divider, 2000)
        listing.grab()
        assert listing.value_w == listing.value_bounds()[1] and track.width() >= TRACK_MIN
        # Double-click: back to the default and forgotten.
        mouse(divider, QEvent.Type.MouseButtonPress, 4)
        mouse(divider, QEvent.Type.MouseButtonRelease, 4)
        mouse(divider, QEvent.Type.MouseButtonPress, 4, double=True)
        mouse(divider, QEvent.Type.MouseButtonRelease, 4)
        assert listing.value_w == listing.value_default and listing.split_ratio is None
        assert QSettings('2ByteASR', '2ByteASR').value(listing.split_key) is None
    finally:
        close(page)


def test_a_saved_share_comes_back_in_a_new_window(tmp_path):
    key = 'studio/caption_motion_split'
    QSettings('2ByteASR', '2ByteASR').setValue(key, .62)
    app, page = make_page(tmp_path)
    try:
        listing = listing_of(app, page, 'caption')
        assert listing.split_ratio == pytest.approx(.62)
        lay_out(listing, 700)
        assert abs(listing.name_w + listing.value_w + KEYS_W - .62 * listing.content_width()) <= 1
    finally:
        QSettings('2ByteASR', '2ByteASR').remove(key)
        close(page)
