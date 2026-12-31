"""2026-12-04 keyframe motion tools: bezier / hold easing, influence, presets, EaseCopy, anchor grid."""
import math

import pytest

from .test_w2e_object_mask_and_tracking import movie, studio_masks, await_gui  # noqa: F401  (fixtures)


# ---------------------------------------------------------------- easing core (no Qt)
def _old(fraction, curve):
    """The quadratic maths before 2026-12-04, copied here to prove old projects sample the same."""
    fraction = min(1., max(0., fraction))
    if curve == 'ease-in':
        return fraction ** 2
    if curve == 'ease-out':
        return 1 - (1 - fraction) ** 2
    if curve == 'ease-in-out':
        return 2 * fraction ** 2 if fraction < .5 else 1 - 2 * (1 - fraction) ** 2
    return fraction


def test_legacy_curves_sample_exactly_as_before_and_hold_jumps_at_the_next_key():
    from twobyteasr.timeline import easing
    from twobyteasr.timeline.object_masks import eased
    from twobyteasr.studio.video_keyframe_editor import sample
    for curve in easing.LEGACY:
        for step in range(101):
            assert eased(step / 100, curve) == _old(step / 100, curve)
    assert [easing.progress(f, 'hold') for f in (0, .5, .999, 1)] == [0, 0, 0, 1]
    points = [[100, 2., 'hold'], [500, 8., 'linear']]
    assert [sample(points, ms, 0.) for ms in (100, 300, 499, 500, 700)] == [2., 2., 2., 8., 8.]


def test_bezier_endpoints_overshoot_reverse_slope_and_validation():
    from twobyteasr.timeline import easing
    assert easing.bezier(0, 0, 1, 1) == 'linear' and easing.bezier(.2, .2, .7, .7) == 'linear'
    assert easing.bezier(.42, 0, .58, 1) == 'bezier:0.42,0,0.58,1'
    smooth = 'bezier:0.42,0,0.58,1'
    values = [easing.progress(step / 50, smooth) for step in range(51)]
    assert values[0] == 0 and values[-1] == 1 and all(b >= a for a, b in zip(values, values[1:]))
    assert easing.progress(.5, smooth) == pytest.approx(.5, abs=1e-6)
    back = dict((key, curve) for key, _label, curve in easing.PRESETS)
    assert max(easing.progress(step / 100, back['back-out']) for step in range(101)) > 1.05
    assert min(easing.progress(step / 100, back['anticipation']) for step in range(101)) < -.05
    for curve in ('ease-in', 'ease-out', 'ease-in-out', 'linear', smooth, back['back-inout'], back['expo-out']):
        rev = easing.reversed_curve(curve)
        for step in range(1, 20):
            fraction = step / 20
            assert easing.progress(fraction, rev) == pytest.approx(1 - easing.progress(1 - fraction, curve), abs=2e-5)
    for curve in ('ease-in', 'ease-out', smooth, back['back-out']):
        for fraction in (.2, .5, .8):
            numeric = (easing.progress(fraction + 1e-5, curve) - easing.progress(fraction - 1e-5, curve)) / 2e-5
            assert easing.slope(fraction, curve) == pytest.approx(numeric, rel=1e-3, abs=1e-3)
    assert easing.is_valid('hold') and easing.is_valid(smooth) and easing.is_valid('ease-out', mask=True)
    assert not easing.is_valid('hold', mask=True) and not easing.is_valid(smooth, mask=True)
    assert not easing.is_valid('bezier:1.2,0,0.5,1') and not easing.is_valid('bezier:nan,0,0.5,1')
    assert not easing.is_valid('springy') and easing.progress(.3, 'springy') == .3   # unknown: linear, never a crash
    # Influence: flat handles; the other side of the segment keeps its shape.
    assert easing.handles(easing.with_out('linear', 60))[:2] == (.6, 0.)
    assert easing.handles(easing.with_in(easing.with_out('linear', 60), 30)) == pytest.approx((.6, 0., .7, 1.))
    assert easing.with_out('linear', 0) == 'linear'
    assert easing.from_influence(33.3, 33.3) == 'bezier:0.333,0,0.667,1'


@pytest.mark.parametrize('side', ['out', 'in'])
def test_linear_influence_starts_at_the_keys_without_moving_the_other_handle(side):
    from twobyteasr.timeline import easing
    edit = easing.with_out if side == 'out' else easing.with_in
    assert (easing.out_influence('linear'), easing.in_influence('linear')) == (0, 0)
    assert easing.handles('linear') == easing.LINEAR_HANDLES == (1 / 3, 1 / 3, 2 / 3, 2 / 3)
    for percent in range(1, 6):
        curve = edit('linear', percent)
        expected = (percent / 100, 0, 1, 1) if side == 'out' else (0, 0, 1 - percent / 100, 1)
        assert easing.handles(curve) == pytest.approx(expected)
        previous = edit('linear', percent - 1)
        assert max(abs(easing.progress(x, curve) - easing.progress(x, previous))
                   for x in (i / 100 for i in range(101))) < .005
    assert edit(curve, 0) == 'linear'
    edge = 'bezier:0.4,0.2,1,0.8' if side == 'out' else 'bezier:0,0.2,0.6,0.8'
    assert edit(edge, 0) == 'linear'
    assert easing.handles(easing.with_out_handle('linear', .4, .2))[2:] == (0.6667, 0.6667)
    assert easing.handles(easing.with_in_handle('linear', .6, .8))[:2] == (0.3333, 0.3333)


# ---------------------------------------------------------------- model and storage
def test_new_curves_and_physics_keys_survive_save_and_reopen(studio_masks, tmp_path):
    from twobyteasr.projects.studio_project_controller import load_project, save_project
    from twobyteasr.studio.video_keyframe_editor import MOTION, edit_command, lanes_for, merge_axes
    page, control = studio_masks
    track, clip = control.target[:2]
    clip.effects = dict(clip.effects, **{MOTION: {'scale_x': [[100, 1., 'linear'], [500, 1.5, 'linear']]}})
    lane = next(row for row in merge_axes(lanes_for(clip)) if row.field and row.field.key == 'scale_x')
    command = edit_command(page.project, track, clip, lane, label='curves',
                           points=[(100, 1., 'bezier:0.16,1,0.3,1'), (500, 1.5, 'hold')])
    assert command is not None
    page.undo_stack.push(command)
    assert clip.effects[MOTION]['scale_y'][0][2] == 'bezier:0.16,1,0.3,1'   # both axes share the curve
    clip.effects = dict(clip.effects, video_keyframe_modifiers={'scale': {'type': 'elastic', 'amplitude': 1.}})
    saved = load_project(save_project(page.project, tmp_path / 'curves.2byteproj')).video_tracks[0].clips[0]
    assert saved.effects[MOTION] == clip.effects[MOTION]
    assert saved.effects['video_keyframe_modifiers'] == {'scale': {'type': 'elastic', 'amplitude': 1.}}
    assert edit_command(page.project, track, clip, lane, label='bad', points=[(100, 1., 'wobble')]) is None


def test_preview_and_export_sample_the_same_bezier_and_hold_curves(studio_masks):
    from fractions import Fraction
    from twobyteasr.exports.video_export import capture_video_graph
    from twobyteasr.studio.video_keyframe_editor import MOTION, sampled_transform
    from twobyteasr.timeline.clip_time_mapper import project_to_source_exact
    page, control = studio_masks
    track, clip = control.target[:2]
    clip.effects = dict(clip.effects, **{MOTION: {
        'position_x': [[0, .2, 'bezier:0.34,1.56,0.64,1'], [400, .7, 'hold'], [700, .4, 'linear']],
        'rotation': [[0, 0., 'bezier:0.7,0,0.84,0'], [800, 90., 'linear']]}})
    page._sync_video_compositor(0)
    graph = capture_video_graph(page.project)
    exported = graph['video_tracks'][0]['clips'][0]
    for ms in (0, 120, 250, 399, 400, 650, 700, 820):
        preview = page._multitrack_preview_layers(ms)[0]['transform']
        source = project_to_source_exact(exported, Fraction(ms, 1000)) * 1000
        export = sampled_transform(exported.get('transform') or {}, exported['effects'], source)
        for key in ('position_x', 'rotation'):
            assert preview[key] == pytest.approx(export[key], abs=1e-9), (ms, key)
    assert page._multitrack_preview_layers(250)[0]['transform']['position_x'] > .7   # Back overshoots past the key
    assert page._multitrack_preview_layers(650)[0]['transform']['position_x'] == pytest.approx(.7)  # held


# ---------------------------------------------------------------- the 关键帧 section
@pytest.fixture
def keyed_panel(studio_masks, tmp_path, monkeypatch):
    from twobyteasr.studio import keyframe_tools
    from twobyteasr.studio.tool_panel_pages import show_tool_panel
    monkeypatch.setattr(keyframe_tools, '_preset_path', lambda: tmp_path / 'presets.json')
    page, control = studio_masks
    track, clip = control.target[:2]
    clip.effects = dict(clip.effects, video_keyframes={
        'scale_x': [[100, 1., 'linear'], [500, 1.5, 'linear'], [800, 1.2, 'ease-in']],
        'scale_y': [[100, 1., 'linear'], [500, 1.5, 'linear'], [800, 1.2, 'ease-in']]})
    # Opening the mask tool already selected this clip (before these keys existed); count it as new.
    page.keyframe_page._auto_clip = None
    page._video_clip_selected(track.id, clip.id)
    panel = show_tool_panel(page, 'keyframes')
    await_gui(lambda: panel.isVisible() and panel.lane is not None and panel.lane.field.key == 'scale_x',
              lambda: panel.lane)
    return page, panel, clip


def _curves(clip, field='scale_x'):
    return [point[2] for point in clip.effects['video_keyframes'][field]]


def test_influence_sliders_drag_into_one_undo_step_and_alt_moves_both(keyed_panel, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    from twobyteasr.timeline import easing
    page, panel, clip = keyed_panel
    panel.seek(500)
    await_gui(lambda: panel.ms == 500)
    out, into = panel.influence.sliders['out'], panel.influence.sliders['in']
    assert out.isEnabled() and into.isEnabled() and out.value() == 0 and panel.influence.labels['out'].text() == '0%'
    undo = page.undo_stack.index()
    out.setSliderDown(True)
    for value in (20, 45, 60):
        out.setValue(value)
        await_gui(lambda: not panel.live.timer.isActive(), seconds=2)
        # Shown, not written: the graph and the picture follow, the project waits for the release.
        assert page.undo_stack.index() == undo and _curves(clip)[1] == 'linear'
        shown = page._multitrack_preview_layers(int(page.timeline.playhead_ms))[0]['effects']
        assert easing.handles(shown['video_keyframes']['scale_x'][1][2])[:2] == (value / 100, 0.)
        assert easing.handles(panel.curve.shown_points(panel.lane)[1][2])[:2] == (value / 100, 0.)
    out.setSliderDown(False)
    out.sliderReleased.emit()
    assert page.undo_stack.index() == undo + 1                      # one step for the whole drag
    assert not page._video_effects_preview_overrides and panel.curve.pending is None
    assert easing.handles(_curves(clip)[1])[:2] == (.6, 0.)
    assert _curves(clip, 'scale_y') == _curves(clip)                 # 缩放 X and Y stay in step
    assert [point[1] for point in clip.effects['video_keyframes']['scale_x']] == [1., 1.5, 1.2]  # values untouched
    page.undo_stack.undo()
    assert _curves(clip)[1] == 'linear'
    await_gui(lambda: panel.lane.points[1][2] == 'linear' and out.value() == 0)  # the panel follows an undo a moment later
    # Alt: both sides together. 入 of the key at 500 is the segment that starts at 100.
    with monkeypatch.context() as alt:
        alt.setattr(QApplication, 'keyboardModifiers', staticmethod(lambda: Qt.AltModifier))
        into.setValue(40)
    assert easing.in_influence(_curves(clip)[0]) == 40 and easing.handles(_curves(clip)[1])[:2] == (.4, 0.)
    # The first key has no 入, the last no 出.
    panel.seek(100)
    await_gui(lambda: panel.ms == 100)
    assert out.isEnabled() and not into.isEnabled()
    panel.seek(800)
    await_gui(lambda: panel.ms == 800)
    assert into.isEnabled() and not out.isEnabled()


def test_hold_presets_and_custom_presets(keyed_panel):
    from twobyteasr.studio.keyframe_tools import load_custom_presets
    from twobyteasr.timeline import easing
    page, panel, clip = keyed_panel
    panel.seek(500)
    await_gui(lambda: panel.ms == 500)
    hold = panel.ease_buttons[-1]
    assert hold.text() == '定格' and hold.isEnabled()
    hold.click()
    assert _curves(clip)[1] == 'hold' and hold.isChecked()
    assert page._multitrack_preview_layers(700)[0]['transform']['scale_x'] == pytest.approx(1.5)
    assert not panel.influence.sliders['out'].isEnabled()           # a hold has no ease to shape
    drawer = panel.open_presets()
    assert len(drawer.tiles) == len(easing.PRESETS) and not drawer.save_button.isEnabled()
    drawer.tiles['Back 过冲'].click()
    back = dict((label, curve) for _k, label, curve in easing.PRESETS)['Back 过冲']
    assert _curves(clip)[1] == back and panel.preset_button.isChecked() and panel.preset_button.text() == 'Back ▾'
    assert not any(button.isChecked() for button in panel.ease_buttons)
    assert panel.save_preset() == '自订 1' and load_custom_presets() == [('自订 1', back)]
    assert panel.save_preset() == '自订 1'                         # the same curve is not stored twice
    drawer = panel.open_presets()
    assert '自订 1' in drawer.tiles
    drawer.close()


def test_ease_copy_keeps_time_and_value(keyed_panel):
    from twobyteasr.timeline import easing
    page, panel, clip = keyed_panel
    keys = clip.effects['video_keyframes']
    keys['scale_x'][0][2] = keys['scale_y'][0][2] = 'bezier:0.5,0,0.2,1'     # 入 of the key at 500
    keys['scale_x'][1][2] = keys['scale_y'][1][2] = 'bezier:0.7,0,0.84,0'    # 出 of the key at 500
    clip.effects = dict(clip.effects, video_keyframes={key: [list(p) for p in value] for key, value in keys.items()})
    panel.seek(500)
    await_gui(lambda: panel.ms == 500 and panel.ease_copy_button.isEnabled())
    assert not panel.ease_paste_button.isEnabled()
    panel.ease_copy_button.click()
    panel.seek(800)
    await_gui(lambda: panel.ms == 800 and panel.ease_paste_button.isEnabled())
    before = [(p[0], p[1]) for p in clip.effects['video_keyframes']['scale_x']]
    panel.ease_paste_button.click()
    after = clip.effects['video_keyframes']['scale_x']
    assert [(p[0], p[1]) for p in after] == before
    assert after[2][2] == 'bezier:0.7,0,0.84,0'
    assert easing.handles(after[1][2])[2:] == (.2, 1.)                # the arrival at 800 takes the copied 入
    assert _curves(clip, 'scale_y') == _curves(clip)
    page.undo_stack.undo()
    assert clip.effects['video_keyframes']['scale_x'][2][2] == 'ease-in'


def test_compact_toolbar_has_icons_and_tooltips(keyed_panel):
    page, panel, _clip = keyed_panel
    for kind, button in panel.tool_buttons.items():
        assert not button.icon().isNull() and button.toolTip(), kind
        assert button.width() <= 36
    assert panel.copy_button is panel.tool_buttons['copy'] and panel.delete_button is panel.tool_buttons['delete']


# ---------------------------------------------------------------- anchor grid
def _corners(page, clip, ms):
    from twobyteasr.playback.video_compositor import layer_geometry
    from twobyteasr.studio.anchor_compensation import source_size
    from twobyteasr.studio.video_keyframe_editor import sampled_transform
    canvas = (page.project.media.width, page.project.media.height)
    transform = sampled_transform(vars(clip.transform), clip.effects, ms)
    local, matrix = layer_geometry(*canvas, {'transform': transform}, *source_size(page, clip))
    return [matrix.map(point) for point in (local.topLeft(), local.bottomRight())]


def test_anchor_row_moves_the_anchor_and_keeps_the_picture_still(studio_masks):
    from twobyteasr.studio.tool_panel_pages import show_tool_panel
    page, control = studio_masks
    track, clip = control.target[:2]
    clip.transform.scale_x = clip.transform.scale_y = .6
    clip.transform.rotation = 30.
    clip.effects = dict(clip.effects, video_keyframes={
        'position_x': [[0, .3, 'linear'], [600, .7, 'bezier:0.16,1,0.3,1']],
        'position_y': [[0, .4, 'linear'], [600, .6, 'bezier:0.16,1,0.3,1']]})
    page._video_clip_selected(track.id, clip.id)
    show_tool_panel(page, 'video')
    row = page.video_motion_list.anchor_row
    await_gui(lambda: row.isVisible() and page.video_anchor_x.isEnabled())
    # 2026-12-09 (A3): 锚点 is a row under 缩放, X and Y in percent; the 3×3 grid is gone.
    assert row.box.numbers == [page.video_anchor_x, page.video_anchor_y]
    assert not hasattr(page, 'video_anchor_grid')
    def live():
        return page._selected_video_clip()[1]
    before = {ms: _corners(page, clip, ms) for ms in (0, 300, 600)}
    undo = page.undo_stack.index()
    for box in (page.video_anchor_x, page.video_anchor_y):                      # to the top-left corner
        box.setValue(0)
        box.editingFinished.emit()
    assert (live().transform.anchor_x, live().transform.anchor_y) == (0., 0.)
    assert page.undo_stack.index() == undo + 2                                 # one step per number
    for ms, corners in before.items():
        for was, now in zip(corners, _corners(page, live(), ms)):
            assert math.hypot(was.x() - now.x(), was.y() - now.y()) < 1e-6, ms
    assert [p[2] for p in live().effects['video_keyframes']['position_x']] == ['linear', 'bezier:0.16,1,0.3,1']
    assert page.video_anchor_x.text() == '0' == page.video_anchor_y.text()
    page.undo_stack.undo()
    page.undo_stack.undo()
    assert (live().transform.anchor_x, live().transform.anchor_y) == (.5, .5)
    assert live().effects['video_keyframes']['position_x'][0][1] == .3
    assert page.video_anchor_x.value() == 50 == page.video_anchor_y.value()


def test_anchor_change_with_animated_rotation_holds_the_playhead_frame(studio_masks):
    from twobyteasr.studio.anchor_compensation import apply_anchor
    page, control = studio_masks
    track, clip = control.target[:2]
    clip.effects = dict(clip.effects, video_keyframes={'rotation': [[0, 0., 'linear'], [800, 90., 'linear']]})
    page._video_clip_selected(track.id, clip.id)
    page._seek(.4, cut_jump=True)
    page.timeline.set_playhead(400)
    hints = []
    page._show_studio_hint = hints.append
    before = _corners(page, clip, 400)
    assert apply_anchor(page, 1., 1.)
    for was, now in zip(before, _corners(page, page._selected_video_clip()[1], 400)):
        assert math.hypot(was.x() - now.x(), was.y() - now.y()) < 1e-6
    assert hints and '轻微位移' in hints[0]
