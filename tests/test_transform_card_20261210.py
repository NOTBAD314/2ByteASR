"""2026-12-10 user feedback on the 视频 page's 变换 card.

* Each value clears its own keys (× after ‹ ◇ ›, or the row's right-click) and keeps what the
  playhead shows; 清除全部关键帧 clears every one; 重置 became 恢复默认值, which also drops the
  keys of those values. One undo step each.
* V1 drawn by mpv itself (at rest, or with position / scale keys mpv plays) follows a drag on the
  canvas: it used to stay put under the mouse while only its box moved ("after a keyframe the
  clip cannot be moved").
* A 3D layer turns with 方向 alone: X / Y 旋转 and 旋转 show only while one is still used.
* A dragged number: ↔ over it, the pointer hidden and held at the press point while dragging,
  the text cursor only after a double click.
* 对象蒙版 only with masks, the tool in use or a selection; no line about sound on the A lanes.
"""
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication, QLabel

from tests.test_motion_workflow_ui import close
from tests.test_transform_card_a3 import KEYS, live, video_page
from twobyteasr.timeline import layer3d, space_math


def typed(box, value):
    box.setValue(value)
    box.editingFinished.emit()


def test_each_value_clears_its_own_keys_and_keeps_the_playhead_value(tmp_path):
    app, page = video_page(tmp_path, KEYS)                 # the playhead at 1 s
    try:
        rows = page.video_motion_list.rows
        position, rotation = rows['position'].keys, rows['rotation'].keys
        position.refresh(force=True)
        rotation.refresh(force=True)
        assert position.drop is not None and not position.drop.isHidden() and position.drop.isEnabled()
        assert rotation.drop.isHidden()                    # 旋转 has no keys: no ×
        assert rotation.drop.sizePolicy().retainSizeWhenHidden()     # its place is kept: one ‹ ◇ › column
        assert '保留播放头处的值' in position.drop.toolTip()
        count = page.undo_stack.count()
        position.drop.click()
        clip = live(page)
        motion = clip.effects['video_keyframes']
        assert 'position_x' not in motion and 'position_y' not in motion
        assert motion['opacity'] == KEYS['opacity'] and motion['scale_x'] == KEYS['scale_x']     # the others keep theirs
        assert clip.transform.position_x == pytest.approx(.3 + .4 / 3)       # what 1 s showed
        assert clip.transform.position_y == pytest.approx(.4 + .2 / 3)
        assert page.undo_stack.count() == count + 1 and page.undo_stack.undoText() == '清除位置关键帧'
        position.refresh(force=True)
        assert position.drop.isHidden()
        page.undo_stack.undo()
        assert live(page).effects['video_keyframes']['position_x'] == KEYS['position_x']
        # The row's right-click offers the same, and clearing all.
        rows['position'].contextMenuEvent       # exists (a QMenu; not opened in an offscreen test)
    finally:
        close(page)


def test_clear_all_and_restore_defaults_are_one_step_each(tmp_path):
    app, page = video_page(tmp_path, KEYS)
    try:
        listing = page.video_motion_list
        listing.refresh(force=True)
        assert not listing.clear_button.isHidden() and listing.clear_button.text() == '清除全部关键帧'
        count = page.undo_stack.count()
        listing.clear_button.click()
        clip = live(page)
        assert not (clip.effects or {}).get('video_keyframes')
        assert clip.transform.opacity == pytest.approx(1.) and clip.transform.position_x == pytest.approx(.3 + .4 / 3)
        assert page.undo_stack.count() == count + 1 and page.undo_stack.undoText() == '清除全部关键帧'
        listing.refresh(force=True)
        assert listing.clear_button.isHidden()             # nothing keyed: the button goes
        page.undo_stack.undo()
        clip = live(page)
        clip.transform.scale_x = clip.transform.scale_y = .5
        clip.transform.rotation, clip.transform.anchor_x = 30., .2
        clip.effects = dict(clip.effects, blendMode='multiply')
        reset = page.video_transform_reset
        assert reset.text() == '恢复默认值' and '关键帧' in reset.toolTip()
        step = page.undo_stack.index()                    # an undone step is still counted: use the index
        reset.click()
        clip = live(page)
        assert {key: getattr(clip.transform, key) for key in ('position_x', 'position_y', 'scale_x', 'scale_y', 'rotation',
                                                              'opacity', 'anchor_x', 'anchor_y')} == dict(
            position_x=.5, position_y=.5, scale_x=1., scale_y=1., rotation=0., opacity=1., anchor_x=.5, anchor_y=.5)
        assert 'video_keyframes' not in clip.effects and clip.effects.get('blendMode', 'normal') == 'normal'
        assert page.undo_stack.index() == step + 1 and page.undo_stack.undoText() == '恢复默认值'
        reset.click()                                      # already the defaults: no empty step
        assert page.undo_stack.index() == step + 1
        page.undo_stack.undo()
        clip = live(page)
        assert clip.transform.scale_x == .5 and clip.effects['blendMode'] == 'multiply'
        assert clip.effects['video_keyframes']['opacity'] == KEYS['opacity']
    finally:
        close(page)


def test_a_3d_layer_turns_with_orientation_and_old_turns_show_until_cleared(tmp_path):
    from twobyteasr.studio import space_ui
    app, page = video_page(tmp_path)
    try:
        rows, listed = page.space_rows, page.video_motion_list
        shown = lambda: [row.name for row in listed.order if not row.isHidden()]
        assert shown() == ['position', 'scale', 'anchor', 'rotation', 'opacity']        # flat: 旋转 only
        assert space_ui.set_layer_3d(page, True)
        page._refresh_video_transform_panel()
        assert shown() == ['position', 'position_z', 'scale', 'anchor', 'orientation', 'opacity']
        typed(rows.facing[1], 40.)
        assert page.video_motion_card.summary.text().split(' · ')[1] == '0/40/0°'      # the header shows 方向
        # An older project: Y 旋转 keyed 0° -> 30°, the flat 旋转 at 20°.
        clip = live(page)
        stored = layer3d.cleaned(clip.effects[layer3d.KEY])
        clip.effects = dict(clip.effects, **{layer3d.KEY: layer3d.cleaned(
            {**stored, 'rotation_y': 15., 'keys': {'rotation_y': [[0, 0., 'linear'], [2000, 30., 'linear']]}})})
        clip.transform.rotation = 20.
        page._refresh_video_transform_panel()
        assert shown() == ['position', 'position_z', 'scale', 'anchor', 'orientation', 'rotation_y', 'rotation', 'opacity']
        keys = rows.keys['rotation_y']
        keys.refresh(force=True)
        keys.drop.click()                                  # 15° at 1 s stays, the keys go
        stored = layer3d.cleaned(live(page).effects[layer3d.KEY])
        assert 'rotation_y' not in (stored.get('keys') or {}) and stored['rotation_y'] == pytest.approx(15.)
        assert page.undo_stack.undoText() == '清除Y 旋转关键帧'
        assert 'rotation_y' in shown()                     # still turned: it stays until 0
        typed(rows.turn_y, 0.)
        assert 'rotation_y' not in shown()
        page.video_transform_reset.click()                 # 方向 0°, 旋转 0°: only 方向 is left
        stored = layer3d.cleaned(live(page).effects[layer3d.KEY])
        assert stored['orientation'] == pytest.approx(list(space_math.NO_TURN)) and live(page).transform.rotation == 0.
        assert stored['enabled'] and shown() == ['position', 'position_z', 'scale', 'anchor', 'orientation', 'opacity']
    finally:
        close(page)


def test_the_turn_ring_writes_orientation_not_the_old_rotations():
    """Both the old and the new value turn the picture the same way while X / Y 旋转 are 0."""
    from twobyteasr.timeline import layer3d as l3
    q = space_math.from_euler(-22., 40., 10.)
    for axis, old in (('x', dict(rx=12.)), ('y', dict(ry=12.)), ('z', dict(rotation=12.))):
        spin = {'x': (12., 0., 0.), 'y': (0., 12., 0.), 'z': (0., 0., 12.)}[axis]
        new = space_math.normalised(space_math.quaternion_product(q, space_math.from_euler(*spin)))
        before = l3.turn({'rotation': old.get('rotation', 0.), l3.SPACE: dict(z=0., rx=old.get('rx', 0.), ry=old.get('ry', 0.), q=q)})
        after = l3.turn({'rotation': 0., l3.SPACE: dict(z=0., rx=0., ry=0., q=new)})
        assert [round(v, 9) for row in before for v in (row if isinstance(row, (list, tuple)) else [row])] == pytest.approx(
            [round(v, 9) for row in after for v in (row if isinstance(row, (list, tuple)) else [row])], abs=1e-9), axis


def test_dragging_v1_that_mpv_draws_sends_a_new_composition(tmp_path, monkeypatch):
    from twobyteasr.playback.video_compositor import VideoCompositionScene
    scene = SimpleNamespace(_base_layer={'clip_id': 'clip'}, _composes_base=False)
    assert VideoCompositionScene.mpv_shows(scene, 'clip') and not VideoCompositionScene.mpv_shows(scene, 'other')
    scene._composes_base = True                            # painted here: the box drag repaints it already
    assert not VideoCompositionScene.mpv_shows(scene, 'clip')
    app, page = video_page(tmp_path, KEYS)
    try:
        synced, children = [], []
        monkeypatch.setattr(page, '_sync_video_compositor', lambda ms, **_kw: synced.append(ms))
        monkeypatch.setattr(page, '_redraw_children', lambda clip_id: children.append(clip_id))
        track, clip = page.project.video_tracks[0], live(page)
        values = dict(vars(clip.transform), position_x=.62)
        monkeypatch.setattr(page.video_compositor, 'mpv_shows', lambda clip_id: clip_id == clip.id)
        page._video_transform_previewed(track.id, clip.id, values)
        assert synced == [1000] and not children           # mpv gets the dragged values now
        assert page._video_transform_preview_overrides[clip.id]['position_x'] == .62
        monkeypatch.setattr(page.video_compositor, 'mpv_shows', lambda clip_id: False)
        page._video_transform_previewed(track.id, clip.id, values)
        assert synced == [1000] and children == [clip.id]  # a painted layer: the cheap path as before
    finally:
        close(page)


class _Pointer:
    """QCursor for the scrub tests: ``works`` False is a system that ignores setPos (remote desktop,
    a VM's mouse integration); ``at`` is where the real pointer is (the last event's point)."""

    def __init__(self, works):
        self.works, self.at, self.moves = works, QPoint(), []

    def setPos(self, point):
        self.moves.append(QPoint(point))
        if self.works:
            self.at = QPoint(point)

    def pos(self):
        return QPoint(self.at)


def test_a_dragged_number_hides_and_holds_the_pointer_and_types_after_a_double_click(monkeypatch):
    from twobyteasr.studio import studio_widgets
    from twobyteasr.studio.studio_widgets import ScrubDoubleSpinBox
    app = QApplication.instance() or QApplication([])
    pointer = _Pointer(works=True)
    moved = pointer.moves
    monkeypatch.setattr(studio_widgets, 'QCursor', pointer)
    spin = ScrubDoubleSpinBox()
    spin.setRange(-100, 100)
    spin.setSingleStep(1)
    spin.show()
    app.processEvents()
    edit = spin.lineEdit()
    origin = QPointF(edit.rect().center())
    press_at = edit.mapToGlobal(origin.toPoint())

    def send(kind, point, button=Qt.MouseButton.LeftButton, buttons=Qt.MouseButton.LeftButton):
        pointer.at = edit.mapToGlobal(point.toPoint())
        QApplication.sendEvent(edit, QMouseEvent(kind, point, QPointF(edit.mapToGlobal(point.toPoint())),
                                                 button, buttons, Qt.KeyboardModifier.NoModifier))
    try:
        assert edit.cursor().shape() == Qt.CursorShape.SizeHorCursor        # ↔ over the number
        send(QEvent.Type.MouseButtonPress, origin)
        send(QEvent.Type.MouseMove, origin + QPointF(12, 0))
        assert spin.value() == 3.
        assert QApplication.overrideCursor() is not None and QApplication.overrideCursor().shape() == Qt.CursorShape.BlankCursor
        assert moved and moved[-1] == press_at                             # held where the drag began
        send(QEvent.Type.MouseMove, origin + QPointF(8, 0))                # the next move counts from there
        assert spin.value() == 5.
        send(QEvent.Type.MouseMove, origin)                                # the pointer put back: no change
        assert spin.value() == 5.
        send(QEvent.Type.MouseButtonRelease, origin, buttons=Qt.MouseButton.NoButton)
        assert QApplication.overrideCursor() is None                       # shown again, at the press point
        assert edit.cursor().shape() == Qt.CursorShape.SizeHorCursor        # still ↔ after a drag
        send(QEvent.Type.MouseButtonDblClick, origin)
        assert edit.cursor().shape() == Qt.CursorShape.IBeamCursor          # typing: the text cursor
        send(QEvent.Type.MouseButtonPress, origin)
        send(QEvent.Type.MouseMove, origin + QPointF(30, 0))               # selecting text, not dragging
        assert spin.value() == 5. and QApplication.overrideCursor() is None
        send(QEvent.Type.MouseButtonRelease, origin, buttons=Qt.MouseButton.NoButton)
        spin.editingFinished.emit()
        assert edit.cursor().shape() == Qt.CursorShape.SizeHorCursor
    finally:
        while QApplication.overrideCursor() is not None:
            QApplication.restoreOverrideCursor()
        spin.close()
        spin.deleteLater()
        app.processEvents()



def test_a_pointer_the_system_does_not_put_back_still_moves_the_value_linearly(monkeypatch):
    """Remote desktop, a VM's mouse integration, some pen drivers ignore setPos: counting every move
    from the press point again made the value run away (4+5+...+10 for ten 1 px moves)."""
    from twobyteasr.studio import studio_widgets
    from twobyteasr.studio.studio_widgets import ScrubDoubleSpinBox
    app = QApplication.instance() or QApplication([])
    pointer = _Pointer(works=False)
    monkeypatch.setattr(studio_widgets, 'QCursor', pointer)
    spin = ScrubDoubleSpinBox()
    spin.setRange(-1000, 1000)
    spin.setSingleStep(4)                                  # 1 px = 1 at the normal speed (step / 4)
    spin.show()
    app.processEvents()
    edit = spin.lineEdit()
    origin = QPointF(edit.rect().center())

    def send(kind, point, buttons=Qt.MouseButton.LeftButton):
        pointer.at = edit.mapToGlobal(point.toPoint())     # the pointer really is there: not put back
        QApplication.sendEvent(edit, QMouseEvent(kind, point, QPointF(pointer.at), Qt.MouseButton.LeftButton,
                                                 buttons, Qt.KeyboardModifier.NoModifier))
    try:
        send(QEvent.Type.MouseButtonPress, origin)
        for step in range(1, 11):                          # ten drags of +1 px each
            send(QEvent.Type.MouseMove, origin + QPointF(step, 0))
        assert spin.value() == 10.                         # 10 px, not 4+5+...+10 = 49
        assert len(pointer.moves) == 1                     # tried once, then only hidden
        assert QApplication.overrideCursor() is not None and QApplication.overrideCursor().shape() == Qt.CursorShape.BlankCursor
        for step in range(9, 4, -1):                       # back 5 px: 5 down
            send(QEvent.Type.MouseMove, origin + QPointF(step, 0))
        assert spin.value() == 5.
        send(QEvent.Type.MouseButtonRelease, origin + QPointF(5, 0), buttons=Qt.MouseButton.NoButton)
        assert QApplication.overrideCursor() is None
        send(QEvent.Type.MouseButtonPress, origin)         # the next drag tries putting back again
        send(QEvent.Type.MouseMove, origin + QPointF(6, 0))
        assert spin.value() == 11. and len(pointer.moves) == 2
        send(QEvent.Type.MouseButtonRelease, origin + QPointF(6, 0), buttons=Qt.MouseButton.NoButton)
    finally:
        while QApplication.overrideCursor() is not None:
            QApplication.restoreOverrideCursor()
        spin.close()
        spin.deleteLater()
        app.processEvents()

def test_the_mask_card_shows_only_when_it_has_something_to_do(tmp_path):
    from twobyteasr.studio.object_mask_ui import mask_card_wanted, sync_mask_card
    with_masks = SimpleNamespace(project=object(), object_masks=None,
                                 _selected_video_clip=lambda: (None, SimpleNamespace(effects={'object_masks': [{'id': 'm'}]})))
    assert mask_card_wanted(with_masks)
    app, page = video_page(tmp_path)
    try:
        card = page.video_mask_card
        page._refresh_video_transform_panel()
        assert card.isHidden()                             # no masks, the tool not in use, no selection
        controller = getattr(page.video, 'object_masks', None)       # the timeline's object mask tool
        if controller is None:                             # this light page has no mask tool: its state only
            controller = page.object_masks = SimpleNamespace(opened=False, canvas=None)
        controller.opened = True
        sync_mask_card(page)
        assert not card.isHidden()
        controller.opened = False
        sync_mask_card(page)
        assert card.isHidden()
        assert not [label for label in page.findChildren(QLabel) if '声音开关' in label.text()]
    finally:
        close(page)
