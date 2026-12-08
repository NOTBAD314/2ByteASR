"""2026-12-03 (design ③ M-Panels): the 关键帧 page and the three 动效 segments."""
from .test_w2e_object_mask_and_tracking import movie, studio_masks, await_gui, drag  # noqa: F401  (fixtures)


def _keys(clip, field='scale_x'):
    return [point[0] for point in clip.effects.get('video_keyframes', {}).get(field, ())]


def test_keyframe_page_edits_the_inspector_model(studio_masks):
    from twobyteasr.studio.keyframe_panel_page import lane_heading
    from twobyteasr.studio.tool_panel_pages import show_tool_panel
    page, control = studio_masks
    track, clip = control.target[:2]
    clip.effects = dict(clip.effects, video_keyframes={'scale_x': [[100, 1., 'linear'], [500, 1.5, 'linear']]})
    # Opening the mask tool already selected this clip (before these keys existed); count it as new.
    page.keyframe_page._auto_clip = None
    page._video_clip_selected(track.id, clip.id)
    show_tool_panel(page, 'keyframes')
    panel = page.keyframe_page
    await_gui(lambda: panel.isVisible() and panel.rows and panel.lane is not None, lambda: panel.rows)
    # Opens on the first keyed property; rows are grouped under 变换.
    assert panel.lane.field.key == 'scale_x' and '变换' in {lane_heading(lane)[0] for lane in panel.rows}
    assert hasattr(page, 'video_keyframe_editor')  # the inspector view is still there
    panel.seek(300); await_gui(lambda: panel.ms == 300, lambda: panel.ms)
    panel.prev.click(); await_gui(lambda: panel.ms == 100, lambda: panel.ms)
    panel.next.click(); await_gui(lambda: panel.ms == 500, lambda: panel.ms)
    # Add a key at the playhead, undo it.
    panel.seek(300); await_gui(lambda: panel.ms == 300)
    assert panel.diamond.text().endswith('添加关键帧')
    panel.diamond.click()
    assert _keys(clip) == [100, 300, 500] and panel.diamond.text().endswith('删除关键帧')
    page.undo_stack.undo(); await_gui(lambda: _keys(clip) == [100, 500], lambda: _keys(clip))
    # Easing segments act on the key under the playhead.
    panel.seek(100); await_gui(lambda: panel.ms == 100)
    assert all(button.isEnabled() for button in panel.ease_buttons)
    panel.ease_buttons[3].click()
    assert clip.effects['video_keyframes']['scale_x'][0][2] == 'ease-in-out'
    # Copy a key, paste it later on the same property; delete it again.
    panel.seek(500); await_gui(lambda: panel.ms == 500)
    panel.copy_button.click()
    panel.seek(700); await_gui(lambda: panel.ms == 700)
    assert panel.paste_button.isEnabled()
    panel.paste_button.click()
    assert _keys(clip) == [100, 500, 700] and clip.effects['video_keyframes']['scale_x'][-1][1] == 1.5
    panel.delete_button.click(); assert _keys(clip) == [100, 500]
    # Only keyed properties.
    panel.keyed_button.setChecked(True)
    await_gui(lambda: panel.rows and all(lane.points for lane in panel.rows), lambda: panel.rows)


def test_motion_page_segments_filter_effects_and_transitions(studio_masks):
    from twobyteasr.playback.video_effects_catalog import CATALOG
    from twobyteasr.studio.effects_library_ui import ROLE, open_library
    from twobyteasr.studio.tool_panel_pages import show_effects_library
    page, _control = studio_masks
    library = show_effects_library(page)
    motion = page.motion_page
    assert [button.text() for button in motion.segments] == ['字幕动效', '画面效果', '过渡']

    def kinds():
        return {CATALOG[library.cards.item(row).data(ROLE)].kind for row in range(library.cards.count())}
    assert motion.segments[1].isChecked() and kinds() == {'effect'}
    motion.segments[2].click(); assert kinds() == {'transition'}
    motion.segments[0].click(); assert motion.stack.currentIndex() == 0
    # A query for a transition opens the 过渡 segment.
    open_library(page, 'impact_push')
    assert motion.segments[2].isChecked() and library.cards.count() >= 1 and kinds() == {'transition'}


def test_mask_page_list_eye_slider_and_track_bar(studio_masks):
    from dataclasses import replace
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from twobyteasr.timeline.object_masks import EFFECT_KEY, Key
    page, control = studio_masks
    panel = control.panel
    assert panel.selector.isHidden() and not panel.mask_rows
    control.set_tool('rect')                    # the default tool is AI 框选 since 2026-12-04
    drag(control, (22, 22), (56, 48))
    first = control.current()
    control.new_mask(); drag(control, (80, 30), (120, 70))
    second = control.current()
    await_gui(lambda: list(panel.mask_rows) == [first.id, second.id], lambda: list(panel.mask_rows))
    assert panel.mask_rows[second.id].property('selected') and not panel.mask_rows[first.id].property('selected')
    # A click on a row selects that mask.
    QTest.mouseClick(panel.mask_rows[first.id], Qt.LeftButton)
    assert control.selected == first.id and panel.mask_rows[first.id].property('selected')
    # The eye hides it from the preview only; the project keeps it.
    panel.mask_rows[first.id].eye.click()
    assert first.id in control.scene.hidden_masks
    assert all(first.id not in [item['id'] for item in (layer.get('effects') or {}).get(EFFECT_KEY) or ()]
               for layer in control.scene._layers)
    assert [item['id'] for item in control.target[1].effects[EFFECT_KEY]] == [first.id, second.id]
    panel.mask_rows[first.id].eye.click()
    assert first.id not in control.scene.hidden_masks
    # Dragging the feather slider writes one undo step on release.
    start, slider = page.undo_stack.index(), panel.sliders['feather']
    slider.setSliderDown(True)
    for value in (3, 6, 9):
        slider.setValue(value)
    assert page.undo_stack.index() == start and panel.controls['feather'].value() == 9
    slider.setSliderDown(False); slider.sliderReleased.emit()
    assert page.undo_stack.index() == start + 1 and control.current().feather == 9
    # Tracked span: automatic keys show as 已追 … 秒 on the mask's card and fill the bar (2026-12-08 draft C:
    # a chip on the chosen card, a line of small words on the others).
    mask = control.current()
    tracked = replace(mask, keys=(*mask.keys, Key(mask.keys[0].ms + 400, mask.keys[0].shape, False)), end_ms=900)
    control._write(tracked, 'test')

    def tracked_words():
        row, label = panel.mask_rows[mask.id], type(panel.status)
        return (row.findChild(label, 'maskChipTracked') or row.findChild(label, 'maskRowDetail')).text()
    await_gui(lambda: '已追 0.4' in tracked_words(), tracked_words)
    assert panel.track_bar.fraction()[1] > panel.track_bar.fraction()[0]
    # The trash button deletes that row's mask (undoable).
    panel.mask_rows[second.id].trash.click()
    await_gui(lambda: list(panel.mask_rows) == [first.id], lambda: list(panel.mask_rows))
    page.undo_stack.undo()
    await_gui(lambda: list(panel.mask_rows) == [first.id, second.id], lambda: list(panel.mask_rows))
