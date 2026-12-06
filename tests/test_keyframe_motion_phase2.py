"""2026-12-04 keyframe motion tools, Phase 2: 回弹 / 弹跳, clone, multi-select, time stretch."""
import pytest

from .test_w2e_object_mask_and_tracking import movie, studio_masks, await_gui  # noqa: F401  (fixtures)
from .test_keyframe_motion_tools import keyed_panel  # noqa: F401  (fixture)


# ---------------------------------------------------------------- physics core (no Qt)
def _transform(effects, ms, modifiers=True):
    from twobyteasr.studio.video_keyframe_editor import sampled_transform
    base = {'position_x': .5, 'position_y': .5, 'scale_x': 1., 'scale_y': 1., 'rotation': 0., 'opacity': 1.}
    return sampled_transform(base, effects, ms, modifiers=modifiers)


def test_elastic_starts_at_the_key_swings_on_and_settles():
    from twobyteasr.timeline import keyframe_modifiers as physics
    effects = {'video_keyframes': {'position_x': [[0, 0., 'linear'], [500, 1., 'linear']],
                                   'position_y': [[0, 0., 'linear'], [500, .5, 'linear']]},
               physics.KEY: {'position': physics.default('elastic')}}
    record = physics.clean(physics.default('elastic'))
    assert _transform(effects, 500)['position_x'] == pytest.approx(1.)          # continuous at the key
    assert _transform(effects, 250) == _transform(effects, 250, modifiers=False)  # moving segment untouched
    early = _transform(effects, 510)
    assert early['position_x'] == pytest.approx(1 + 2. * .01, rel=.02)           # v = 2/s, offset ≈ v·dt at first
    assert early['position_y'] == pytest.approx(.5 + 1. * .01, rel=.02)          # Y moves with X along the arrival
    swing = [_transform(effects, ms)['position_x'] for ms in range(500, 900, 5)]
    assert max(swing) > 1.02 and min(swing) < 1.                                 # overshoots, then comes back
    settled = 500 + physics.duration(record) * 1000 + 10
    assert _transform(effects, settled)['position_x'] == 1.
    assert _transform(effects, 700, modifiers=False)['position_x'] == 1.         # number boxes see the key


def test_bounce_reflects_off_the_target_and_never_passes_it():
    from twobyteasr.timeline import keyframe_modifiers as physics
    for start, end in ((0., 1.), (1., .1)):
        effects = {'video_keyframes': {'opacity': [[0, start, 'linear'], [400, end, 'linear']]},
                   physics.KEY: {'opacity': dict(physics.default('bounce'), jumps=4)}}
        after = [_transform(effects, ms)['opacity'] for ms in range(400, 1400, 4)]
        if end > start:
            assert all(value <= end + 1e-12 for value in after) and min(after) < end - .01
        else:
            assert all(value >= end - 1e-12 for value in after) and max(after) > end + .01
        assert all(0. <= value <= 1. for value in after)                          # opacity stays a valid value
        assert after[-1] == pytest.approx(end)


def test_arrival_velocity_uses_one_frame_before_the_key_and_flags_long_ease_out_tails():
    from twobyteasr.timeline import keyframe_modifiers as physics
    from twobyteasr.studio.video_keyframe_editor import sample
    eased = [[0, 0., 'ease-out'], [500, 1., 'linear']]
    velocity = physics.arrival_velocity(eased, 1, sample)
    window = physics.WINDOW_MS / 500
    assert velocity == pytest.approx(window ** 2 / .033, rel=1e-6)   # ease-out: 1-(1-f)² over the last 33 ms
    assert velocity > 0                                         # the exact slope at the key would be 0
    assert physics.weak_arrivals({'rotation': eased}, 'rotation', sample) == [500]
    assert physics.weak_arrivals({'rotation': [[0, 0., 'linear'], [500, 1., 'linear']]}, 'rotation', sample) == []
    # Only a resting key gets physics: here the value moves on after 500, so nothing changes there.
    moving = {'video_keyframes': {'rotation': [[0, 0., 'linear'], [500, 90., 'linear'], [900, 0., 'linear']]},
              physics.KEY: {'rotation': physics.default('elastic')}}
    assert _transform(moving, 600) == _transform(moving, 600, modifiers=False)
    assert _transform(moving, 960) != _transform(moving, 960, modifiers=False)
    assert physics.clean({'kind': 'elastic', 'decay': 'x', 'frequency': 1e9})['frequency'] == 8.
    assert physics.clean({'kind': 'wobble'}) is None and physics.clean({'kind': 'bounce', 'enabled': False}) is None


def test_preview_and_export_sample_the_same_physics(studio_masks):
    from fractions import Fraction
    from twobyteasr.exports.video_export import capture_video_graph
    from twobyteasr.studio.video_keyframe_editor import MOTION, MODIFIERS, sampled_transform
    from twobyteasr.timeline.clip_time_mapper import project_to_source_exact
    page, control = studio_masks
    track, clip = control.target[:2]
    clip.effects = dict(clip.effects, **{
        MOTION: {'position_x': [[0, .2, 'linear'], [300, .7, 'linear']],
                 'position_y': [[0, .2, 'linear'], [300, .4, 'linear']],
                 'scale_x': [[0, 1., 'linear'], [400, 1.6, 'linear']],
                 'scale_y': [[0, 1., 'linear'], [400, 1.6, 'linear']]},
        MODIFIERS: {'position': {'kind': 'elastic', 'amplitude': 1.5, 'frequency': 3., 'decay': 4.},
                    'scale': {'kind': 'bounce', 'gravity': 6., 'elasticity': .6, 'jumps': 3}}})
    page._sync_video_compositor(0)
    graph = capture_video_graph(page.project)
    exported = graph['video_tracks'][0]['clips'][0]
    moved = False
    for ms in (0, 150, 300, 340, 420, 500, 610, 760, 880):
        preview = page._multitrack_preview_layers(ms)[0]['transform']
        source = project_to_source_exact(exported, Fraction(ms, 1000)) * 1000
        export = sampled_transform(exported.get('transform') or {}, exported['effects'], source)
        plain = sampled_transform(exported.get('transform') or {}, exported['effects'], source, modifiers=False)
        for key in ('position_x', 'position_y', 'scale_x', 'scale_y'):
            assert preview[key] == pytest.approx(export[key], abs=1e-9), (ms, key)
            moved |= abs(export[key] - plain[key]) > 1e-3
        assert export['scale_x'] <= 1.6 + 1e-9                     # bounce never passes the target
    assert moved


# ---------------------------------------------------------------- the 关键帧 section
def _select_row(panel, key):
    index = next(i for i, lane in enumerate(panel.rows) if lane.field and lane.field.key == key)
    panel.selector.setCurrentIndex(index)
    await_gui(lambda: panel.lane.field.key == key)
    return panel.lane


def test_modifier_card_switches_physics_and_drags_into_one_undo_step(keyed_panel):
    from twobyteasr.studio.video_keyframe_editor import MODIFIERS
    page, panel, clip = keyed_panel
    card = panel.modifier
    await_gui(lambda: card.isVisible() and card.kind_buttons['elastic'].isEnabled())
    assert card.title.text() == '物理 · 缩放' and card.kind_buttons[''].isChecked()
    undo = page.undo_stack.index()
    card.kind_buttons['elastic'].click()
    assert clip.effects[MODIFIERS]['scale']['kind'] == 'elastic' and page.undo_stack.index() == undo + 1
    await_gui(lambda: card.rows[0][1].isVisible())
    assert [row[0].text() for row in card.rows] == ['幅度', '频率', '衰减']
    assert panel.physics_series(panel.lane, [850])[0][0] != pytest.approx(1.2)   # dashed preview differs
    slider = card.rows[2][1]
    slider.setSliderDown(True)
    written = clip.effects[MODIFIERS]['scale']['decay']
    dashed = []
    for value in (100, 400, 700):
        slider.setValue(value)
        await_gui(lambda: not panel.live.timer.isActive(), seconds=2)
        # Shown, not written: the picture and the dashed line follow the slider.
        assert page.undo_stack.index() == undo + 1 and clip.effects[MODIFIERS]['scale']['decay'] == written
        shown = page._multitrack_preview_layers(int(page.timeline.playhead_ms))[0]['effects']
        assert shown[MODIFIERS]['scale']['decay'] == pytest.approx(.5 + 19.5 * value / 1000)
        dashed.append(panel.physics_series(panel.lane, [850])[0][0])
    assert len({round(value, 6) for value in dashed}) == 3
    slider.setSliderDown(False)
    slider.sliderReleased.emit()
    assert page.undo_stack.index() == undo + 2                       # the whole drag is one step
    assert not page._video_effects_preview_overrides
    assert clip.effects[MODIFIERS]['scale']['decay'] == pytest.approx(.5 + 19.5 * .7)
    card.kind_buttons['bounce'].click()
    assert clip.effects[MODIFIERS]['scale']['kind'] == 'bounce'
    assert [row[0].text() for row in card.rows] == ['重力', '弹性', '次数']
    card.kind_buttons[''].click()
    assert MODIFIERS not in clip.effects
    page.undo_stack.undo()
    assert clip.effects[MODIFIERS]['scale']['kind'] == 'bounce'
    # A long ease-out tail into the resting key: the card says why nothing shows.
    keys = clip.effects['video_keyframes']
    clip.effects = dict(clip.effects, video_keyframes={key: [[ms, value, 'ease-out' if ms == 500 else curve]
                                                             for ms, value, curve in points] for key, points in keys.items()})
    panel.invalidate()
    await_gui(lambda: '几乎静止' in card.hint.text(), lambda: card.hint.text())
    _select_row(panel, 'rotation')
    assert card.title.text() == '物理 · 旋转' and not card.kind_buttons['elastic'].isEnabled()   # no keys yet


@pytest.fixture
def moving_panel(keyed_panel):
    page, panel, clip = keyed_panel
    clip.effects = dict(clip.effects, video_keyframes={
        'position_x': [[0, .2, 'ease-out'], [200, .6, 'linear'], [400, .3, 'linear']],
        'position_y': [[0, .5, 'ease-out'], [200, .4, 'linear'], [400, .45, 'linear']],
        'rotation': [[0, 0., 'linear'], [400, 45., 'linear']]})
    panel.invalidate()
    _select_row(panel, 'position_x')
    return page, panel, clip


def _keys(clip, field):
    return [tuple(point) for point in clip.effects['video_keyframes'][field]]


def test_clone_and_reverse_clone_at_the_playhead(moving_panel):
    page, panel, clip = moving_panel
    token = panel.lane.token
    panel.box_select({(token, 0), (token, 200)})
    panel.seek(500)
    await_gui(lambda: panel.ms == 500 and panel.clone_button.isEnabled())
    undo = page.undo_stack.index()
    panel.clone_button.click()
    assert page.undo_stack.index() == undo + 1
    assert _keys(clip, 'position_x')[3:] == [(500, .2, 'ease-out'), (700, .6, 'linear')]
    assert _keys(clip, 'position_y')[3:] == [(500, .5, 'ease-out'), (700, .4, 'linear')]   # Y travels along
    assert panel.selection == {(token, 500), (token, 700)}
    page.undo_stack.undo()
    panel.box_select({(token, 0), (token, 200)})
    panel.reverse_button.click()
    assert _keys(clip, 'position_x')[3:] == [(500, .6, 'ease-in'), (700, .2, 'linear')]   # way back, easing flipped
    page.undo_stack.undo()
    # Too long to fit before the clip ends: refused with a reason.
    panel.box_select({(token, 0), (token, 400)})
    panel.seek(600)
    await_gui(lambda: panel.ms == 600)
    assert not panel.clone_keys(False) and '超出片段结尾' in panel.status.text()


def test_box_select_across_properties_then_stretch_move_ease_paste_and_delete(moving_panel):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    page, panel, clip = moving_panel
    strip = panel.strip
    rows = strip.lane_rows()
    indices = [i for i, lane in enumerate(panel.rows) if lane.field and lane.field.key in ('position_x', 'rotation')]
    top = min(rows[i][0] for i in indices) + 3
    bottom = max(rows[i][0] + rows[i][1] for i in indices) - 3
    # From an empty spot right of the last keys, drag left over both rows.
    left, right = int(strip.coordinate(0)) - 3, int(strip.coordinate(400)) + 14
    QTest.mousePress(strip, Qt.LeftButton, pos=QPoint(right, top))
    QTest.mouseMove(strip, QPoint((left + right) // 2, (top + bottom) // 2))
    QTest.mouseMove(strip, QPoint(left, bottom))
    QTest.mouseRelease(strip, Qt.LeftButton, pos=QPoint(left, bottom))
    picked = panel.selected_keys()
    assert sorted(len(v) for v in picked.values()) == [2, 3], picked        # 位置 3 keys + 旋转 2 keys
    assert strip.selection_span()[:2] == (0, 400)
    # Stretch: drag the right bracket end from 400 to 600 → every selected time × 1.5.
    undo = page.undo_stack.index()
    assert panel.stretch_selection('right', 0, 400, 600)
    assert page.undo_stack.index() == undo + 1
    assert [p[0] for p in _keys(clip, 'position_x')] == [0, 300, 600]
    assert [p[0] for p in _keys(clip, 'position_y')] == [0, 300, 600]
    assert _keys(clip, 'rotation') == [(0, 0., 'linear'), (600, 45., 'linear')]
    assert [p[1] for p in _keys(clip, 'position_y')] == [.5, .4, .45]          # values travel with their times
    # Moving past the clip end or onto another key is refused.
    assert not panel.shift_selection(400) and '超出片段' in panel.status.text()
    assert panel.shift_selection(100)
    assert [p[0] for p in _keys(clip, 'position_x')] == [100, 400, 700]
    page.undo_stack.undo()
    page.undo_stack.undo()
    assert [p[0] for p in _keys(clip, 'position_x')] == [0, 200, 400]
    # Ease paste onto every selected key.
    token = panel.lane.token
    panel.selection = set()
    panel.seek(0)
    await_gui(lambda: panel.ms == 0 and panel.ease_copy_button.isEnabled())
    panel.ease_copy_button.click()
    panel.box_select({(token, 200), (token, 400)})
    panel.seek(200)
    await_gui(lambda: panel.ease_paste_button.isEnabled())
    assert panel.paste_ease()
    assert [p[2] for p in _keys(clip, 'position_x')][1:] == ['ease-out', 'ease-out']
    assert [p[2] for p in _keys(clip, 'position_y')] == [p[2] for p in _keys(clip, 'position_x')]
    # Delete the whole selection in one step.
    undo = page.undo_stack.index()
    panel.delete_key()
    assert [p[0] for p in _keys(clip, 'position_x')] == [0] and page.undo_stack.index() == undo + 1


def test_dragging_a_selected_diamond_moves_the_whole_selection(moving_panel):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    page, panel, clip = moving_panel
    strip = panel.strip
    lane = panel.lane
    rotation = next(item for item in panel.rows if item.field and item.field.key == 'rotation')
    panel.box_select({(lane.token, 200), (rotation.token, 400)})
    index = panel.rows.index(lane)
    mid = strip.lane_rows()[index][0] + strip.row_height // 2
    start = QPoint(int(strip.coordinate(200)), mid)
    end = QPoint(int(strip.coordinate(300)), mid)
    QTest.mousePress(strip, Qt.LeftButton, pos=start)
    QTest.mouseMove(strip, end)
    QTest.mouseRelease(strip, Qt.LeftButton, pos=end)
    delta = strip.stamp(end.x()) - 200
    assert delta > 50
    assert [p[0] for p in _keys(clip, 'position_x')] == [0, 200 + delta, 400]
    assert [p[0] for p in _keys(clip, 'rotation')] == [0, 400 + delta]
    # Ctrl-click toggles a diamond in and out of the selection.
    QTest.mouseClick(strip, Qt.LeftButton, Qt.ControlModifier, QPoint(int(strip.coordinate(0)), mid))
    assert (lane.token, 0) in panel.selection
    QTest.mouseClick(strip, Qt.LeftButton, Qt.ControlModifier, QPoint(int(strip.coordinate(0)), mid))
    assert (lane.token, 0) not in panel.selection
