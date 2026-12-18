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


def test_a_linked_project_stays_linked_without_the_switch_until_the_scope_leaves_all(tmp_path):
    """2026-12-15 (user): the hint, 重设变换, 全局联动 and 套用至全部字幕 left the card. A project whose
    positions were linked before keeps moving as one, and 应用到 on the 样式 page ends it."""
    from PySide6.QtWidgets import QCheckBox, QPushButton
    from twobyteasr.caption_style.caption_group_transform import LINK_KEY
    from twobyteasr.caption_style.caption_layer_transform import resolved_values
    app, page = make_page(tmp_path)
    try:
        panel = page.caption_transform_panel
        assert not panel.findChildren(QCheckBox)
        assert [button.text() for button in panel.findChildren(QPushButton)
                if not panel.key_editor.isAncestorOf(button) and button.text() and '变换' in button.text()] == []
        where = lambda cue, language='original': resolved_values(page.project, page._cue_lookup[cue], language)['position_x']  # noqa: E731
        page.project.studio_state[LINK_KEY] = True
        for selector, value in ((page.style_scope, 'all'), (page.style_layer, 'group')):
            selector.setCurrentIndex(selector.findData(value))
        panel.refresh()
        assert panel.linked() and '3' in panel.target.text()             # 全工程原文与译文 · 3 条字幕
        before = {cue: where(cue) for cue in 'abc'}
        step = page.undo_stack.index()
        panel.apply({'position_x': before['a'] + 60})
        assert page.undo_stack.index() == step + 1
        assert all(abs(where(cue) - before[cue] - 60) < .01 for cue in 'abc')
        page.undo_stack.undo()
        assert {cue: where(cue) for cue in 'abc'} == before and panel.linked()
        page.style_scope.setCurrentIndex(page.style_scope.findData('current'))
        assert not panel.linked() and page.project.studio_state[LINK_KEY] is False
        step = page.undo_stack.index()
        page.select_cue('a')
        panel.apply({'position_x': before['a'] + 60})
        assert page.undo_stack.index() == step + 1
        assert abs(where('a') - before['a'] - 60) < .01 and where('b') == before['b'] and where('c') == before['c']
    finally:
        close(page)
