"""2026-12-09 (user picked draft A3): the 变换 card's left column is narrow and the key lanes wide.

2026-12-10 (user): every row is one line now (see the first test); the rest of A3 stays.

Two-line rows for 位置 / 缩放 / 不透明度 (name and ‹ ◆ › above, numbers below), one-line rows for
旋转 and the new 锚点 row that replaced the 3×3 grid; tall lanes draw the value with the playback
interpolation. The anchor row writes what the grid wrote (``transform.anchor_x / anchor_y``, 0–1)
with the picture held still, one undo step per change. Rows can be added by another module.
"""
import os
import time

import pytest
from PySide6.QtCore import QPoint
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QToolButton, QWidget

from tests.test_motion_workflow_ui import close, make_page
from twobyteasr.studio.video_motion_list import LINE_H, TALL_H

KEYS = {
    'position_x': [[0, .3, 'linear'], [3000, .7, 'ease-in'], [6000, .5, 'linear']],
    'position_y': [[0, .4, 'linear'], [3000, .6, 'ease-in'], [6000, .5, 'linear']],
    'scale_x': [[0, 1., 'linear'], [3000, 1., 'linear']],
    'scale_y': [[0, 1., 'linear'], [3000, 1., 'linear']],
    'opacity': [[0, 0., 'linear'], [500, 1., 'linear'], [5500, 1., 'linear'], [5999, 0., 'linear']],
}


def video_page(tmp_path, keys=None):
    """A page with one 6 s video clip selected, the playhead at 1 s, and its 视频 list built."""
    from twobyteasr.projects.studio_project import MediaAsset, VideoClip, VideoTrack
    from twobyteasr.timeline.studio_edit_sequence import ensure_edit_sequence, sequence_of
    app, page = make_page(tmp_path)
    ensure_edit_sequence(page.project)
    page.project.media.width, page.project.media.height = 1920, 1080
    page.project.media_pool = [MediaAsset('video', page.project.media.path, duration_ms=6000,
                                          video_metadata={'width': 1920, 'height': 1080})]
    clip = VideoClip('clip', 'video', source_out_ms=6000, timeline_out_ms=6000)
    if keys:
        clip.effects = dict(clip.effects or {}, video_keyframes={k: [list(p) for p in v] for k, v in keys.items()})
    page.project.video_tracks = [VideoTrack('V1', 'V1', [clip])]
    track = page.project.video_tracks[0]
    track.locked = False
    sequence_of(page.project).video_track_locked = False
    page.timeline.selected_video_track_id, page.timeline.selected_video_clip_id = track.id, clip.id
    deadline = time.monotonic() + 20                 # the 视频 page is built in slices
    while getattr(page, 'video_ease_editor', None) is None and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(.01)
    page.timeline.set_playhead(1000)
    page._refresh_video_transform_panel()
    page.undo_stack.clear()
    page.video_motion_list.refresh(force=True)
    return app, page


def live(page):
    return page.project.video_tracks[0].clips[0]


def lay_out(card, width):
    card.setFixedWidth(width)                        # its parent's layout would undo a resize
    card.grab()
    QApplication.processEvents()
    card.grab()


def at(widget, root):
    return widget.mapTo(root, QPoint(0, 0))


def test_a3_layout_narrow_left_column_wide_lanes_and_no_grid(tmp_path):
    """2026-12-10 (user: unbalanced, numbers far from names, sizes mixed, busy): every row is one
    line — icon, name, the numbers in one column right after the longest name, ‹ ◇ › × in one
    column — at one text size, numbers without the dotted line, the hint as a tooltip.
    2026-12-15: the left column takes the width its texts need (``LaneSplit``); in the narrowest
    panel the icons stand for the names (``tests/test_motion_list_split.py``)."""
    from twobyteasr.studio.video_motion_list import KEYS_COLUMN, TEXT_PX
    app, page = video_page(tmp_path, KEYS)
    try:
        from twobyteasr.studio import keyframe_tools
        listing, card = page.video_motion_list, page.video_motion_card
        assert not hasattr(keyframe_tools, 'AnchorGrid') and not hasattr(page, 'video_anchor_grid')
        assert not [child for child in card.findChildren(QWidget) if child.objectName() == 'videoAnchorGrid']
        assert [name for name, row in listing.rows.items() if not row.isHidden()] == ['position', 'scale', 'rotation', 'opacity']     # a flat clip: the 3D rows stay hidden
        assert [row.name for row in listing.order if not row.isHidden()] == ['position', 'scale', 'anchor', 'rotation', 'opacity']
        assert listing.anchor_row.box.numbers == [page.video_anchor_x, page.video_anchor_y]
        assert not [label for label in listing.findChildren(QLabel) if '按住数字' in label.text()]   # no hint line
        assert '按住数字' in listing.corner.toolTip() and '按住数字' in listing.rows['position'].label.toolTip()
        for width, share in ((420, .4), (340, .35)):
            lay_out(card, width)
            shown = [row for row in listing.order if not row.isHidden()]      # a flat clip: no 3D rows
            tops = [at(row, card).y() for row in shown]
            assert tops == sorted(tops) and len(set(tops)) == len(tops), tops
            for row in shown:
                assert row.head.width() == listing.left
                assert row.track.width() >= share * card.width(), (width, row.name, row.track.width())
                assert row.track.height() == row.height() == LINE_H == TALL_H
                assert not row.tall
                label_mid = at(row.icon, card).y() + row.icon.height() / 2
                for spin in row.box.numbers:      # on the name's line, after the name, inside the left column
                    assert at(spin, row).x() >= 0 and at(spin, row).x() + spin.width() <= listing.left + 1, row.name
                    assert abs(at(spin, card).y() + spin.height() / 2 - label_mid) <= 3, row.name
                    assert not listing.names_shown or at(spin, card).x() >= at(row.label, card).x() + row.label.width()
                assert row.label.font().pixelSize() == row.box.font_px == TEXT_PX, row.name
            # One column for the first numbers, one for the second (位置 / 缩放 / 锚点).
            firsts = [at(row.box.numbers[0], card).x() for row in shown]
            assert max(firsts) - min(firsts) <= 1, firsts
            rows = listing.rows
            seconds = [at(row.box.numbers[1], card).x() for row in (rows['position'], rows['scale'], listing.anchor_row)]
            assert max(seconds) - min(seconds) <= 1, seconds
            # ‹ ◇ › in one column; 锚点 (no keys) keeps the room so its numbers keep the columns.
            diamonds = [at(row.keys.diamond, card).x() for row in shown if row is not listing.anchor_row]
            assert max(diamonds) - min(diamonds) <= 1, diamonds
            assert not listing.anchor_row.findChildren(QToolButton)
            assert listing.anchor_row.box.width() == rows['rotation'].box.width()
            assert listing.anchor_row.track.width() == rows['rotation'].track.width()
            assert KEYS_COLUMN == 9 + 18 + 9 + 12
            chip = page.video_blend_chip
            assert at(chip, card).x() >= at(rows['opacity'].box.numbers[0], card).x() + 30
            assert at(chip, card).x() + chip.width() <= at(rows['opacity'].keys, card).x()
            # The link sits in 缩放's name cell, before the numbers' column.
            link = rows['scale'].beside[0]
            assert at(link, card).x() + link.width() <= at(rows['scale'].box.numbers[0], card).x()
        # Long values (loaded with the signals blocked, as a clip's values are) get smaller, not cut.
        # (1000.0 is whole in the app's own font; the wider fallback font here gets 350.0.)
        page._set_video_transform_controls(dict(rotation=-180., anchor_x=.3742, anchor_y=.6258, scale_x=3.5, scale_y=3.5))
        for _ in range(3):
            card.grab()
            QApplication.processEvents()
        for spin in (page.video_rotation, page.video_anchor_x, page.video_anchor_y, page.video_scale_x):
            line = spin.lineEdit()
            assert QFontMetrics(line.font()).horizontalAdvance(line.text()) <= spin.width() - 4, (spin.text(), spin.width())
            assert line.font().pixelSize() >= 10
        assert page.video_rotation.text() == '-180.0°' and page.video_anchor_x.text() == '37.42'
        assert page.video_pixel_position.pixels[0].lineEdit().font().pixelSize() == 13   # short values keep their size
        page._set_video_transform_controls(dict(rotation=0., anchor_x=.5, anchor_y=.5, scale_x=1., scale_y=1.))
        for _ in range(3):
            card.grab()
            QApplication.processEvents()
        assert page.video_rotation.lineEdit().font().pixelSize() == 13
        need = page.video_anchor_x.fontMetrics().horizontalAdvance('100')
        assert page.video_anchor_x.width() >= need + 4
        if os.getenv('TRANSFORM_CARD_SHOTS'):
            card.grab().save(os.path.join(os.getenv('TRANSFORM_CARD_SHOTS'), 'offscreen-340.png'))
    finally:
        close(page)


def test_tall_lanes_draw_the_playback_value_and_flat_values_lie_flat(tmp_path):
    from twobyteasr.timeline.video_keyframes import sampled_transform
    app, page = video_page(tmp_path, KEYS)
    try:
        listing = page.video_motion_list
        lay_out(page.video_motion_card, 420)
        clip = live(page)
        track = listing.rows['position'].track
        samples, low, high = track.value_line()
        assert (low, high) == (.3, .7)
        assert samples[0][0] == 0 and samples[-1][0] == 6000 and len(samples) >= (track.width() - 12) // 2
        for ms, value in samples[::7]:
            assert value == pytest.approx(sampled_transform(vars(clip.transform), clip.effects, ms, modifiers=False)['position_x'])
        # The easing is the playback's: linear up to 3 s, then 缓入 (quadratic) from .7 to .5.
        assert track.value_at(1500) == pytest.approx(.5)
        assert track.value_at(4500) == pytest.approx(.7 - .2 * .5 ** 2)
        assert track.y_of(.7, low, high) == pytest.approx(track.PAD)
        assert track.y_of(.3, low, high) == pytest.approx(track.height() - track.PAD)
        assert track.y_of(.5, low, high) == pytest.approx(track.height() / 2)
        # 缩放 keyed at 100% twice: a flat line through the middle.
        scale = listing.rows['scale'].track
        samples, low, high = scale.value_line()
        assert {round(scale.y_of(value, low, high), 6) for _ms, value in samples} == {scale.height() / 2}
        # A one-line row draws no value line; the opacity line follows its own keys.
        assert listing.rows['rotation'].track.value_line() is None
        opacity = listing.rows['opacity'].track
        assert opacity.value_at(250) == pytest.approx(.5) and opacity.value_line()[1:] == (0., 1.)
        # A key changed by an edit shows at once (the line is cached on the keys themselves).
        clip.effects['video_keyframes']['position_x'][1][1] = .9
        assert track.value_line()[2] == .9
    finally:
        close(page)


def test_anchor_row_writes_the_grid_value_with_the_picture_still_one_step_each(tmp_path):
    app, page = video_page(tmp_path)
    try:
        clip = live(page)
        assert page.video_anchor_x.text() == '50' == page.video_anchor_y.text()
        start = page.undo_stack.index()
        page.video_anchor_x.setValue(25)                  # typing / dragging: nothing moves yet
        assert clip.id not in page._video_transform_preview_overrides
        assert live(page).transform.anchor_x == .5
        page.video_anchor_x.editingFinished.emit()        # Enter / focus out
        moved = live(page).transform
        assert (moved.anchor_x, moved.anchor_y) == (.25, .5) and page.undo_stack.index() == start + 1
        assert moved.position_x == pytest.approx(.5 - .25 * (1920 / 1920))   # the picture held still
        assert page.undo_stack.undoText() == '移动锚点（画面不动）'
        page.video_anchor_x.editingFinished.emit()        # focus leaves again without an edit
        assert page.undo_stack.index() == start + 1
        page.video_anchor_y.setValue(75)
        page.video_anchor_y.scrubFinished.emit()          # the end of a drag
        assert live(page).transform.anchor_y == .75 and page.undo_stack.index() == start + 2
        assert page.video_anchor_y.text() == '75'
        page.video_anchor_y.setValue(33.33)
        page.video_anchor_y.editingFinished.emit()
        assert live(page).transform.anchor_y == pytest.approx(.3333) and page.video_anchor_y.text() == '33.33'
        page.undo_stack.undo()
        page.undo_stack.undo()
        assert live(page).transform.anchor_y == .5 and page.video_anchor_y.value() == 50
        page.undo_stack.undo()
        assert (live(page).transform.anchor_x, live(page).transform.position_x) == (.5, .5)
    finally:
        close(page)


def test_keyframe_buttons_still_add_and_remove_keys(tmp_path):
    app, page = video_page(tmp_path, KEYS)
    try:
        rotation = page.video_motion_list.rows['rotation']
        rotation.keys.refresh(force=True)         # the page is never shown: no clock refreshes it
        start = page.undo_stack.index()
        rotation.keys.diamond.click()
        assert [p[0] for p in live(page).effects['video_keyframes']['rotation']] == [1000]
        assert page.undo_stack.index() == start + 1
        page.video_motion_list.refresh(force=True)
        assert rotation.track.times() == [1000]
        rotation.keys.refresh(force=True)
        rotation.keys.diamond.click()
        assert 'rotation' not in live(page).effects['video_keyframes']
    finally:
        close(page)


class _Keys(QWidget):
    """A ‹ ◆ › that writes nowhere: what another module would pass for keys kept elsewhere."""

    def __init__(self):
        super().__init__()
        row = QHBoxLayout(self)
        self.prev, self.diamond, self.next = (QToolButton(self) for _ in range(3))
        for button in (self.prev, self.diamond, self.next):
            row.addWidget(button)
        self.refreshed = 0

    def refresh(self, *_args):
        self.refreshed += 1


class _Data:
    def times(self, clip):
        return [500, 2500]

    def points(self, clip):
        return [[500, 0., 'linear'], [2500, 90., 'linear']]

    def value_at(self, clip, ms):
        return max(0., min(90., (ms - 500) * 90 / 2000))


def test_another_module_can_add_one_and_three_number_rows(tmp_path):
    from twobyteasr.studio.studio_widgets import ScrubDoubleSpinBox
    from twobyteasr.studio.video_motion_list import style_number
    app, page = video_page(tmp_path)
    try:
        listing, card = page.video_motion_list, page.video_motion_card
        boxes = [ScrubDoubleSpinBox() for _ in range(4)]
        for box in boxes:
            box.setRange(-360, 360)
            style_number(box, 'rotation')
        single = listing.add_row('depth', '位置 Z', boxes[:1], _Keys(), kind='position', data=_Data(), wash='#6CC5C0')
        triple = listing.add_row('turn', '方向', boxes[1:], _Keys(), kind='rotation', data=_Data(), wash='#6CC5C0')
        lay_out(card, 420)
        assert not single.tall and not triple.tall and triple.curve and not single.curve      # one line each
        assert listing.order[-1] is triple and triple.track.last
        assert not listing.rows['opacity'].track.last
        lefts = [at(box, triple).x() for box in boxes[1:]]
        assert lefts == sorted(lefts)
        for first, second in zip(boxes[1:], boxes[2:]):
            assert at(first, triple).x() + first.width() <= at(second, triple).x()
        assert at(boxes[-1], triple).x() + boxes[-1].width() <= listing.left + 1
        assert 'background: #' in single.styleSheet()                  # the faint wash
        assert triple.track.times() == [500, 2500] and triple.track.value_line()[1:] == (0., 90.)
        picked = []
        listing.key_picked.connect(lambda *args: picked.append(args))
        triple.track.pressed(QPoint(round(triple.track.x_of(500)), 10))
        assert not picked                     # the easing editor is for video_keyframes rows only
        assert single.keys.clock_owner is listing and triple.keys.clock_owner is listing
    finally:
        close(page)
