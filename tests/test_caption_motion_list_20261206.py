"""2026-12-06 (user): a caption's 视频 page uses the clip page's keyframe list.

Four rows (位置 / 缩放 / 旋转 / 不透明度) with ‹ ◆ › and a key track over the cue; the easing /
copy / paste / delete row opens only for a key picked on a track; a dragged diamond moves its key.
"""
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from tests.test_motion_workflow_ui import close, make_page
from twobyteasr.caption_style.caption_keyframes import layer


def _mouse(widget, kind, x, button=Qt.MouseButton.LeftButton):
    point = QPointF(x, widget.height() / 2)
    buttons = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseButtonRelease else button
    QApplication.sendEvent(widget, QMouseEvent(kind, point, widget.mapToGlobal(point), button, buttons,
                                               Qt.KeyboardModifier.NoModifier))


def test_caption_rows_pick_a_key_open_the_easing_and_drag_it(tmp_path):
    app, page = make_page(tmp_path)
    try:
        page.style_scope.setCurrentIndex(page.style_scope.findData('current'))
        page.context_drawer.setCurrentIndex(page.video_transform_tab_index)
        panel = page.caption_transform_panel
        page.select_cue('a')
        cue = page._cue_lookup['a']
        page.timeline.set_playhead(cue.start_ms)
        panel.refresh()
        listing, editor = panel.motion_list, panel.key_editor
        assert list(listing.rows) == ['position', 'scale', 'rotation', 'opacity']
        assert listing.rows['position'].isAncestorOf(panel.controls['position_x'])
        assert listing.rows['scale'].isAncestorOf(panel.link)
        assert panel.pad.isHidden() and editor.strip.isHidden()
        assert editor.actions.isHidden()                       # nothing picked: no easing row
        panel.key_buttons['position_x'].toggle()                # a key at the cue start …
        page.timeline.set_playhead(cue.start_ms + 400)
        panel.refresh()
        panel.key_buttons['position_x'].toggle()                # … and one 400 ms in
        def curves():   # an edit may replace the cue object
            return [point[0] for point in layer(page._cue_lookup['a'], 'original').get('keyframes', {}).get('position_x', ())]
        assert curves() == [0, 400]
        track = listing.rows['position'].track
        track.resize(400, track.height())
        listing.refresh()
        _mouse(track, QEvent.Type.MouseButtonPress, track.x_of(400))
        _mouse(track, QEvent.Type.MouseButtonRelease, track.x_of(400))
        assert listing.picked == ('position', 400) and not editor.actions.isHidden()
        assert editor.selection == {('position_x', 400), ('position_y', 400)}
        # Drag the picked diamond 200 ms later: both 位置 keys move, the pick follows.
        _mouse(track, QEvent.Type.MouseButtonPress, track.x_of(400))
        _mouse(track, QEvent.Type.MouseButtonRelease, track.x_of(600))
        assert curves() == [0, 600] and listing.picked == ('position', 600)
        # Empty track: the row closes again.
        _mouse(track, QEvent.Type.MouseButtonPress, track.x_of(300))
        _mouse(track, QEvent.Type.MouseButtonRelease, track.x_of(300))
        assert listing.picked is None and editor.actions.isHidden()
    finally:
        close(page)
