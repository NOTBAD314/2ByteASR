"""The 关键帧 section's card sets 摆动 (wiggle) and 循环 (loop) in one undo step each."""
import pytest

from .test_w2e_object_mask_and_tracking import movie, studio_masks, await_gui  # noqa: F401  (fixtures)
from .test_keyframe_motion_tools import keyed_panel  # noqa: F401  (fixture)
from .test_keyframe_motion_phase2 import _select_row


def _shown(card):
    return [row[0].text() for row in card.rows if row[0].isVisibleTo(card)]


def test_wiggle_needs_no_keys_and_loop_needs_two(keyed_panel):
    from twobyteasr.studio.video_keyframe_editor import MODIFIERS
    page, panel, clip = keyed_panel
    card = panel.modifier
    _select_row(panel, 'rotation')                                    # no rotation keys in this clip
    await_gui(lambda: card.isVisible() and card.title.text() == '物理 · 旋转')
    assert [button.text() for button in card.kind_buttons.values()] == ['无', '回弹', '弹跳', '摆动', '循环']
    assert card.kind_buttons['wiggle'].isEnabled()
    assert not card.kind_buttons['loop'].isEnabled() and not card.kind_buttons['elastic'].isEnabled()
    undo = page.undo_stack.index()
    card.kind_buttons['wiggle'].click()
    record = clip.effects[MODIFIERS]['rotation']
    assert record['kind'] == 'wiggle' and record['amplitude'] == 3. and page.undo_stack.index() == undo + 1
    await_gui(lambda: _shown(card) == ['幅度', '频率', '细节'], lambda: _shown(card))
    assert card.rows[0][2].text() == '3.0°' and card.rows[0][1].isEnabled()
    assert card.seed_button.isVisibleTo(card) and not card.mode_buttons['cycle'].isVisibleTo(card)
    span = range(clip.timeline_in_ms, min(clip.timeline_out_ms, clip.timeline_in_ms + 1000), 100)
    turned = [page._multitrack_preview_layers(ms)[0]['transform']['rotation'] for ms in span]
    assert max(abs(value) for value in turned) > .5, 'the picture should turn a little'
    card.seed_button.click()
    assert clip.effects[MODIFIERS]['rotation']['seed'] != 0 and page.undo_stack.index() == undo + 2
    assert card.seed_button.text().endswith(f"#{clip.effects[MODIFIERS]['rotation']['seed']}")
    card.kind_buttons[''].click()
    assert MODIFIERS not in clip.effects
    page.undo_stack.undo()
    assert clip.effects[MODIFIERS]['rotation']['kind'] == 'wiggle'

    _select_row(panel, 'scale_x')                                      # three scale keys
    await_gui(lambda: card.title.text() == '物理 · 缩放' and card.kind_buttons['loop'].isEnabled())
    card.kind_buttons['loop'].click()
    assert clip.effects[MODIFIERS]['scale'] == {'kind': 'loop', 'mode': 'cycle', 'keys': 0}
    await_gui(lambda: _shown(card) == ['段数'], lambda: _shown(card))
    assert card.rows[0][2].text() == '全部' and card.mode_buttons['cycle'].isChecked()
    assert [card.mode_buttons[mode].text() for mode in ('cycle', 'pingpong', 'continue')] == ['重复', '往返', '延续']
    undo = page.undo_stack.index()
    card.mode_buttons['pingpong'].click()
    assert clip.effects[MODIFIERS]['scale']['mode'] == 'pingpong' and page.undo_stack.index() == undo + 1
    assert clip.effects[MODIFIERS]['rotation']['kind'] == 'wiggle'      # the other group keeps its own
    # Past the last key (800 ms) the scale goes back towards 1.5 instead of holding 1.2.
    from twobyteasr.timeline.video_keyframes import sampled_transform
    assert sampled_transform({'scale_x': 1.}, clip.effects, 1000)['scale_x'] == pytest.approx(
        sampled_transform({'scale_x': 1.}, clip.effects, 600)['scale_x'])
