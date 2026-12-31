"""Blend modes, fades and effects on one part of the frame, by an AI (2026-12-23).

Where a test speaks of the picture it is the one the export draws: what should change is compared with the formula, and
everything else must be the same byte for byte.
"""
import asyncio

import numpy as np
import pytest

from twobyteasr.playback import blend_modes, layer_crop
from twobyteasr.timeline import edit_ledger as el
from twobyteasr.timeline.edit_ledger_commands import withdraw_command
from twobyteasr.timeline.studio_media_pool import create_video_track
from twobyteasr.timeline.studio_transitions import KEY as TRANSITIONS, set_transition, transition_gain, transition_windows

from .layer_parity import rgb_of
from .test_mcp_effects import SIZE, desk, movie, still  # noqa: F401  (fixtures)

WIDE, HIGH = SIZE


def corner(desk, tmp_path, **values):
    """A picture a quarter of the frame large, in the middle; its clip id and the pixels it covers."""
    clip_id = still(desk, tmp_path/'dot.png', SIZE, scale_x=.5, scale_y=.5, **values)
    area = np.zeros((HIGH, WIDE), bool)
    area[HIGH//4:HIGH*3//4, WIDE//4:WIDE*3//4] = True
    return clip_id, area


def fades(desk):
    """``{(media, edge): length}`` of the fades in the project."""
    return {(row['media'], row['edge']): row['duration_ms'] for row in desk.project.studio_state.get(TRANSITIONS) or ()}


def taken_back(desk, done):
    """The edit taken back on its own, as the 「AI 剪辑」 window does it."""
    command, result = withdraw_command(desk.project, [done['edit_id']])
    assert result == {'taken': [done['edit_id']], 'kept': []}
    desk.stack.push(command)


# ---------------------------------------------------------------- blend modes

def test_a_blend_mode_changes_the_layer_and_nothing_else(desk, tmp_path):
    film = desk.picture(1000)
    clip_id, area = corner(desk, tmp_path)
    plain, count = desk.picture(1000), desk.stack.count()
    done = desk('set_blend_mode', clip_id=clip_id, mode='screen', why='光斑只留亮的地方')
    seen = desk.picture(1000)
    assert np.array_equal(seen[~area], film[~area])
    expected = 255 - (255. - film)*(255 - plain)/255
    assert np.abs(seen - expected)[area].max() <= 2 and np.abs(seen - plain)[area].mean() > 10
    assert (done['mode'], done['name']) == ('screen', '滤色') and 'note' not in done
    row, = desk.rows()
    assert (row['what'], row['why'], row['start_ms'], row['end_ms']) == ('混合方式：滤色', '光斑只留亮的地方', 0, 3000)
    assert desk.stack.count() == count + 1
    desk.stack.undo()
    assert np.array_equal(desk.picture(1000), plain) and desk.rows() == []
    desk.stack.redo()
    taken_back(desk, done)
    assert np.array_equal(desk.picture(1000), plain)


@pytest.mark.parametrize('said, mode', [('滤色', 'screen'), ('濾色', 'screen'), ('Soft Light', 'softLight'), ('colordodge', 'colorDodge'),
                                        ('正片疊底', 'multiply'), ('线性减淡', 'addition'), ('linear-burn', 'linearBurn')])
def test_a_mode_is_known_by_id_and_by_its_chinese_name(desk, tmp_path, said, mode):
    clip_id, _area = corner(desk, tmp_path)
    assert desk('set_blend_mode', clip_id=clip_id, mode=said)['mode'] == mode
    assert desk.clip(clip_id).effects['blendMode'] == mode


def test_every_mode_of_the_window_is_accepted(desk, tmp_path):
    clip_id, _area = corner(desk, tmp_path)
    for mode in (*blend_modes.MODES[1:], 'normal'):
        assert desk('set_blend_mode', clip_id=clip_id, mode=mode)['name'] == blend_modes.LABELS[mode]
    assert desk.clip(clip_id).effects['blendMode'] == 'normal'


def test_an_unknown_mode_is_refused_with_the_list_and_never_read_as_normal(desk, tmp_path):
    clip_id, _area = corner(desk, tmp_path)
    desk('set_blend_mode', clip_id=clip_id, mode='multiply')
    said = desk.refused('set_blend_mode', clip_id=clip_id, mode='dissolve')
    assert all(name in said for name in (*blend_modes.MODES, *blend_modes.LABELS.values()))
    assert desk.clip(clip_id).effects['blendMode'] == 'multiply'
    assert '已经是' in desk.refused('set_blend_mode', clip_id=clip_id, mode='正片叠底')


def test_a_blend_mode_that_would_not_show_is_refused(desk, tmp_path):
    from twobyteasr.timeline import clip_matte
    clip_id, _area = corner(desk, tmp_path)
    layer = desk('create_adjustment_layer', start_s=1, end_s=2)
    assert '调整图层' in desk.refused('set_blend_mode', clip_id=layer['clip_id'], mode='screen')
    null = desk('create_adjustment_layer', start_s=1, end_s=2, affect_below=False)
    assert '控制图层' in desk.refused('set_blend_mode', clip_id=null['clip_id'], mode='screen')
    desk.by_hand(lambda working: clip_matte.put(working, desk.main.clips[0].id, clip_id))
    assert '遮罩' in desk.refused('set_blend_mode', clip_id=clip_id, mode='screen')
    assert '找不到' in desk.refused('set_blend_mode', clip_id='nobody', mode='screen')
    desk.by_hand(lambda working: setattr(working.video_tracks[0], 'locked', True))
    assert '锁定' in desk.refused('set_blend_mode', clip_id=desk.main.clips[0].id, mode='screen')


def test_a_layer_over_nothing_is_told_what_it_blends_with(desk, tmp_path):
    done = desk('set_blend_mode', clip_id=desk.main.clips[0].id, mode='multiply')
    assert '0 秒' in done['note'] and '背景' in done['note']
    assert desk.picture(1000).max() == 0                                             # black, as it said
    late = still(desk, tmp_path/'late.png', SIZE, start_ms=10_000)                   # the film ends at 12 s, this at 13 s
    assert '12 秒' in desk('set_blend_mode', clip_id=late, mode='screen')['note']


def test_a_mode_a_person_chose_stays_unless_asked(desk, tmp_path):
    clip_id, _area = corner(desk, tmp_path)
    desk.by_hand(lambda working: working.video_tracks[-1].clips[0].effects.update(blendMode='overlay'))
    said = desk.refused('set_blend_mode', clip_id=clip_id, mode='screen')
    assert '用户' in said and '叠加' in said and 'asked' in said
    done = desk('set_blend_mode', clip_id=clip_id, mode='screen', asked=True)
    desk('run_edit_plan', steps=[{'tool': 'set_blend_mode', 'args': dict(clip_id=clip_id, mode=mode)}
                                 for mode in ('multiply', 'addition')])              # its own it may change, also a moment later
    desk.stack.undo()
    desk.by_hand(lambda working: working.video_tracks[-1].clips[0].effects.update(blendMode='normal'))
    said = desk.refused('set_blend_mode', clip_id=clip_id, mode='addition')          # the person set the AI's back
    assert '用户' in said and '正常' in said
    desk.stack.undo()
    taken_back(desk, done)
    assert desk.clip(clip_id).effects['blendMode'] == 'overlay'
    assert '撤掉过' in desk.refused('set_blend_mode', clip_id=clip_id, mode='screen')


# ---------------------------------------------------------------- fades

def test_a_picture_fades_over_what_is_below_it(desk, tmp_path):
    film = desk.picture(200)
    clip_id, area = corner(desk, tmp_path)
    full, later = desk.picture(200), desk.picture(1500)
    done = desk('set_fade', clip_id=clip_id, in_s=.4, out_s=1, why='轻轻进来')
    half = desk.picture(200)
    assert np.array_equal(half[~area], film[~area]) and np.abs(half - (film + full)/2)[area].max() <= 2
    assert np.array_equal(desk.picture(1500), later)
    assert fades(desk) == {('video', 'in'): 400, ('video', 'out'): 1000}
    assert (done['in_s'], done['out_s'], done['what']) == (.4, 1., 'picture') and 'note' not in done
    row, = desk.rows()
    assert (row['what'], row['start_ms'], row['end_ms']) == ('画面淡入 0.4 秒、画面淡出 1 秒', 0, 3000)
    taken_back(desk, done)
    assert fades(desk) == {} and np.array_equal(desk.picture(200), full)
    desk.stack.undo(), desk.stack.undo()
    assert fades(desk) == {} and desk.rows() == []


def test_the_recording_fades_with_its_sound(desk):
    whole, clip = desk.picture(11_500), desk.main.clips[0]
    done = desk('set_fade', clip_id=clip.id, out_s=1)
    assert fades(desk) == {('video', 'out'): 1000, ('audio', 'out'): 1000} and done['what'] == 'both'
    assert np.abs(desk.picture(11_500) - whole/2).max() <= 2
    windows = transition_windows(desk.project, 'audio')
    heard, = (windows[lane.id, sound.id]['envelopes'] for lane in desk.project.audio_tracks for sound in lane.clips)
    assert [transition_gain(heard, at) for at in (10_900, 11_500, 12_000)] == pytest.approx([1, .7071, 0], abs=.001)
    assert (desk.rows()[0]['what'], desk.rows()[0]['start_ms'], desk.rows()[0]['end_ms']) == ('淡出 1 秒', 11_000, 12_000)
    desk('set_fade', clip_id=clip.id, out_s=0, what='sound')
    assert fades(desk) == {('video', 'out'): 1000} and desk.rows()[-1]['what'] == '拿掉声音淡出'
    desk('set_fade', clip_id=clip.id, in_s=.5, what='sound')
    assert fades(desk) == {('video', 'out'): 1000, ('audio', 'in'): 500}
    sound = desk.project.audio_tracks[0].clips[0].id
    assert desk('set_fade', clip_id=sound, out_s=.25)['what'] == 'sound' and fades(desk)['audio', 'out'] == 250


def test_a_fade_that_does_not_fit_says_how_long_it_is(desk, tmp_path):
    clip_id = still(desk, tmp_path/'short.png', SIZE, start_ms=1000, length_ms=1000)
    done = desk('set_fade', clip_id=clip_id, in_s=1.5, out_s=.5)
    assert fades(desk) == {('video', 'in'): 750, ('video', 'out'): 250}
    assert (done['in_s'], done['out_s']) == (.75, .25) and '1 秒' in done['note'] and '0.75 秒' in done['note']
    assert '淡出 0.25 秒' in desk.refused('set_fade', clip_id=clip_id, out_s=.6)      # the other one stays: no more room
    desk('set_fade', clip_id=clip_id, in_s=1, out_s=0)
    assert fades(desk) == {('video', 'in'): 1000}
    assert '淡入' in desk.refused('set_fade', clip_id=clip_id, out_s=.5)             # there is no room left at all


def test_what_a_fade_cannot_do_is_said(desk, tmp_path):
    clip_id, _area = corner(desk, tmp_path)
    assert 'in_s' in desk.refused('set_fade', clip_id=clip_id)
    assert '没有声音' in desk.refused('set_fade', clip_id=clip_id, in_s=1, what='sound')
    assert 'picture' in desk.refused('set_fade', clip_id=clip_id, in_s=1, what='video')
    assert '没有' in desk.refused('set_fade', clip_id=clip_id, in_s=0)
    assert '找不到' in desk.refused('set_fade', clip_id='nobody', in_s=1)
    desk.by_hand(lambda working: setattr(working.audio_tracks[0], 'locked', True))
    main = desk.main.clips[0].id
    assert '锁定' in desk.refused('set_fade', clip_id=main, in_s=1) and '锁定' in desk.refused(
        'set_fade', clip_id=desk.project.audio_tracks[0].clips[0].id, in_s=1)
    assert desk('set_fade', clip_id=main, in_s=1, what='picture')['what'] == 'picture'


def test_a_fade_at_a_cut_says_that_it_is_not_a_dissolve(desk):
    desk.cut((5, 7))
    left, right = [clip.id for clip in desk.main.clips]
    done = desk('set_fade', clip_id=right, in_s=.5, what='picture')
    assert 'add_transition' in done['note']
    desk('add_transition', at_s=5, look='impact_push', asked=True)
    said = desk.refused('set_fade', clip_id=left, out_s=.5)
    assert '5 秒' in said and '推镜' in said


def test_a_persons_fade_is_not_replaced(desk, tmp_path):
    clip_id, _area = corner(desk, tmp_path)
    desk.by_hand(lambda working: set_transition(working, 'video', working.video_tracks[-1].id, right_clip_id=clip_id, edge='in',
                                                duration_ms=800))
    for seconds in (.3, 0):
        said = desk.refused('set_fade', clip_id=clip_id, in_s=seconds)
        assert '用户' in said and '淡入 0.8 秒' in said and 'asked' in said
    desk('set_fade', clip_id=clip_id, out_s=.3)                                      # the other end is free
    desk('set_fade', clip_id=clip_id, out_s=.6)                                      # and its own it may change
    done = desk('set_fade', clip_id=clip_id, in_s=.3, asked=True)
    assert fades(desk) == {('video', 'in'): 300, ('video', 'out'): 600}
    taken_back(desk, done)
    assert fades(desk) == {('video', 'in'): 800, ('video', 'out'): 600}


def test_a_fade_a_person_took_back_does_not_return(desk, tmp_path):
    clip_id, _area = corner(desk, tmp_path)
    taken_back(desk, desk('set_fade', clip_id=clip_id, in_s=.5))
    assert '撤掉过' in desk.refused('set_fade', clip_id=clip_id, in_s=.4)
    desk('set_fade', clip_id=clip_id, out_s=.5)                                      # the other end was not meant
    desk('set_fade', clip_id=desk.main.clips[0].id, in_s=.5)                         # nor another picture
    desk('set_fade', clip_id=clip_id, in_s=.4, asked=True)


def test_blend_and_fade_in_one_plan(desk, tmp_path):
    clip_id, _area = corner(desk, tmp_path)
    count = desk.stack.count()
    desk('run_edit_plan', steps=[
        {'tool': 'set_blend_mode', 'args': dict(clip_id=clip_id, mode='滤色')},
        {'tool': 'set_fade', 'args': dict(clip_id='@1', in_s=.2)},
        {'tool': 'set_fade', 'args': dict(clip_id='@1', in_s=.3, out_s=.3)}])
    assert desk.stack.count() == count + 1 and len(desk.rows()) == 3
    assert fades(desk) == {('video', 'in'): 300, ('video', 'out'): 300}


# ---------------------------------------------------------------- an effect on one part of the frame

def grid():
    """The middle of every pixel, 0–1 across and down."""
    return np.meshgrid((np.arange(WIDE) + .5)/WIDE, (np.arange(HIGH) + .5)/HIGH)


@pytest.mark.parametrize('outside', [False, True])
def test_an_effect_works_only_inside_or_only_outside_its_region(desk, outside):
    """A spotlight is darkness outside a circle; the picture inside it is not touched at all."""
    plain, (x, y) = desk.picture(1500), grid()
    region = dict(shape='ellipse', x=.6, y=.4, w=.3, h=.5, outside=outside, feather=0)
    done = desk('add_effect', effect='solid_color', start_s=1, end_s=2, params={'color': '#000000', 'mix': .5}, region=region)
    seen, inside = desk.picture(1500), ((x - .6)/.15)**2 + ((y - .4)/.25)**2 <= 1
    changed = ~inside if outside else inside
    assert np.array_equal(seen[~changed], plain[~changed])
    assert np.abs(seen - plain/2)[changed].max() <= 2
    assert done['region'] == region
    what = desk.rows()[0]['what']
    assert what == ('纯色色块 1 秒，只盖圈外' if outside else '纯色色块 1 秒，只盖中间一块')
    taken_back(desk, done)
    assert np.array_equal(desk.picture(1500), plain)


def test_a_mosaic_covers_the_named_box_and_nothing_else(desk):
    plain = desk.picture(1500)
    desk('add_effect', effect='mosaic', start_s=1, end_s=2, region=dict(shape='rect', x=.25, y=.25, w=.3, h=.3, feather=0))
    seen, area = desk.picture(1500), np.zeros((HIGH, WIDE), bool)
    area[round(.1*HIGH):round(.4*HIGH), round(.1*WIDE):round(.4*WIDE)] = True
    assert np.array_equal(seen[~area], plain[~area]) and np.abs(seen - plain)[area].mean() > 3


def test_a_soft_edge_is_only_at_the_edge(desk):
    plain, (x, _y) = desk.picture(1500), grid()
    desk('add_effect', effect='solid_color', start_s=1, end_s=2, params={'color': '#000000'},
         region=dict(shape='rect', x=.25, y=.5, w=.5, h=1, feather=.5))
    seen = desk.picture(1500)
    left = 1 - seen[HIGH//2, :, 0]/np.maximum(1, plain[HIGH//2, :, 0])
    assert left[:WIDE//4].min() > .99 and left[-WIDE//4:].max() < .01                # all of it, and none of it
    assert .4 < left[WIDE//2] < .6 and .05 < left[WIDE//2 + 6] < .45                 # half at the edge itself


def test_the_film_takes_the_softness_in_its_own_pixels(desk):
    """The export's edge, pixel for pixel: the mask at the film's size, nothing scaled."""
    from PIL import Image

    from twobyteasr.timeline.object_masks import ObjectMask
    plain = desk.picture(1500).astype(np.uint8)
    done = desk('add_effect', effect='solid_color', start_s=1, end_s=2, params={'color': '#000000'},
                region=dict(x=.4, y=.5, w=.4, h=.5, feather=.8))
    mask = ObjectMask.from_dict(desk.clip(done['clip_id']).effects['object_masks'][0])
    expected = Image.fromarray(plain)
    expected.paste((0, 0, 0), mask=Image.fromarray(mask.alpha(1500, SIZE)))
    assert np.abs(desk.picture(1500) - np.asarray(expected).astype(int)).max() <= 1


def test_a_smaller_canvas_that_knows_the_film_has_the_same_soft_edge():
    from PySide6.QtGui import QImage

    from twobyteasr.playback.masked_picture import adjustment_result
    from twobyteasr.timeline.object_masks import Key, ObjectMask, Shape
    records = [ObjectMask('m', (Key(0, Shape.box('rect', (0, 0, .5, 1))),), use='adjust', feather=24).to_dict()]

    def soft(height, **film):
        """How wide the edge is, as a part of the height."""
        white, black = (QImage(height*2, height, QImage.Format_RGBA8888) for _ in range(2))
        white.fill(0xffffffff), black.fill(0xff000000)
        line = rgb_of(adjustment_result(white, black, records, 0, **film))[height//2, :, 0]
        return ((line > 25) & (line < 230)).sum()/height
    film = soft(1080)
    assert soft(1080, frame_height=1080) == film and soft(270) > 3*film              # what the monitor shows without it
    assert [soft(height, frame_height=1080) for height in (270, 540)] == pytest.approx([film]*2, abs=.01)


@pytest.mark.parametrize('size', [.08, .4])
def test_what_a_region_hides_stays_hidden_however_soft_it_is(desk, size):
    """A soft edge as wide as a small face would let the face through."""
    plain = desk.picture(1500)
    desk('add_effect', effect='solid_color', start_s=1, end_s=2, params={'color': '#000000'},
         region=dict(x=.5, y=.5, w=size*HIGH/WIDE, h=size, feather=1))
    left = desk.picture(1500)[HIGH//2, WIDE//2].sum()/plain[HIGH//2, WIDE//2].sum()
    assert left < .02


def test_a_region_fades_like_the_whole_effect(desk):
    plain, (x, y) = desk.picture(1250), grid()
    desk('add_effect', effect='solid_color', start_s=1, end_s=3, params={'color': '#000000', 'mix': .8}, fade_in_s=.5,
         region=dict(x=.5, y=.5, w=.4, h=.4, outside=True, feather=0))
    inside = ((x - .5)/.2)**2 + ((y - .5)/.2)**2 <= 1
    seen = desk.picture(1250)
    assert np.array_equal(seen[inside], plain[inside]) and np.abs(seen - plain*.6)[~inside].max() <= 3


def test_two_places_may_have_the_same_effect(desk):
    """Two faces are two mosaics; the same face twice is one too many."""
    faces = [dict(shape='ellipse', x=x, y=.4, w=.2, h=.3) for x in (.3, .55)]
    first = desk('add_effect', effect='mosaic', start_s=1, end_s=2, region=faces[0])
    desk('add_effect', effect='mosaic', start_s=1, end_s=2, region=faces[1])
    said = desk.refused('add_effect', effect='mosaic', start_s=1, end_s=2, region=dict(faces[0], x=.32, w=.22))
    assert first['edit_id'] in said
    assert '马赛克' in desk.refused('add_effect', effect='mosaic', start_s=1, end_s=2)          # over the whole frame: both again
    desk('add_effect', effect='gaussian_blur', start_s=1, end_s=2, region=dict(faces[0], outside=True))
    assert '高斯模糊' in desk.refused('add_effect', effect='gaussian_blur', start_s=1, end_s=2, region=dict(faces[1], outside=True))
    desk('add_effect', effect='gaussian_blur', start_s=1, end_s=2, region=dict(faces[0], w=.15, h=.2))   # what the first left clear


def test_a_wrong_region_is_refused_with_the_right_one(desk):
    def said(region, **more):
        return desk.refused('add_effect', effect='mosaic', start_s=1, end_s=2, region=region, **more)
    good = dict(x=.5, y=.5, w=.2, h=.2)
    assert 'clip_id' in said(good, clip_id=desk.main.clips[0].id)
    assert 'radius' in said(dict(good, radius=.2)) and 'feather' in said(dict(good, radius=.2))
    assert 'w' in said(dict(x=.5, y=.5)) and 'w' in said(dict(good, w=0)) and 'x' in said(dict(good, x=640))
    assert 'ellipse' in said(dict(good, shape='circle')) and 'outside' in said(dict(good, outside='yes'))
    assert 'feather' in said(dict(good, feather=20)) and 'region' in said('left')


# ---------------------------------------------------------------- a crop with a shape

def test_a_crop_can_be_round_or_a_hole(desk, tmp_path):
    film = desk.picture(1000)
    clip_id = still(desk, tmp_path/'full.png', SIZE)
    full, (x, y) = desk.picture(1000), grid()
    edges = dict(left=25, right=25, top=20, bottom=20)
    inside = ((x - .5)/.25)**2 + ((y - .5)/.3)**2
    done = desk('set_clip_crop', clip_id=clip_id, shape='ellipse', **edges)
    seen = desk.picture(1000)
    assert np.array_equal(seen[inside < .9], full[inside < .9]) and np.array_equal(seen[inside > 1.1], film[inside > 1.1])
    assert done['crop']['shape'] == 'ellipse' and desk.rows()[-1]['what'] == '裁剪画面'
    desk('set_clip_crop', clip_id=clip_id, invert=True)                              # the edges and the shape stay
    seen = desk.picture(1000)
    assert np.array_equal(seen[inside < .9], film[inside < .9]) and np.array_equal(seen[inside > 1.1], full[inside > 1.1])
    crop = desk('set_clip_crop', clip_id=clip_id, shape='rect', invert=False)['crop']
    assert crop == dict(layer_crop.DEFAULT, **{name: float(value) for name, value in edges.items()})


def test_a_crop_that_does_nothing_or_takes_all_is_refused(desk, tmp_path):
    clip_id = still(desk, tmp_path/'full.png', SIZE)
    assert 'ellipse' in desk.refused('set_clip_crop', clip_id=clip_id, shape='star')
    assert '挖掉' in desk.refused('set_clip_crop', clip_id=clip_id, invert=True)
    layer = desk('create_adjustment_layer', start_s=1, end_s=2)
    assert 'region' in desk.refused('set_clip_crop', clip_id=layer['clip_id'], left=10)
    path = [[.2, .2, .2, .2, .2, .2], [.8, .2, .8, .2, .8, .2], [.5, .8, .5, .8, .5, .8]]
    desk.by_hand(lambda working: next(clip for track in working.video_tracks for clip in track.clips if clip.id == clip_id).effects.update(
        crop=dict(layer_crop.DEFAULT, shape='pen', path=path)))
    assert '钢笔' in desk.refused('set_clip_crop', clip_id=clip_id, left=10)          # the path has its own edges
    assert desk('set_clip_crop', clip_id=clip_id, feather=10)['crop']['path'] == path
    crop = desk('set_clip_crop', clip_id=clip_id, shape='rect')['crop']
    assert 'path' not in crop and crop['left'] == pytest.approx(20)


# ---------------------------------------------------------------- reading

def test_the_layers_tell_blend_region_and_fades(desk, tmp_path):
    from twobyteasr.local_mcp.production_layers import inspect
    clip_id, _area = corner(desk, tmp_path)
    desk('set_blend_mode', clip_id=clip_id, mode='screen')
    desk('set_fade', clip_id=clip_id, in_s=.5, out_s=.25)
    made = desk('add_effect', effect='mosaic', start_s=1, end_s=2, region=dict(shape='rect', x=.25, y=.5, w=.3, h=.4, outside=True))
    desk.cut((8, 9))
    desk.by_hand(lambda working: set_transition(working, 'video', working.video_tracks[0].id, *[
        clip.id for clip in working.video_tracks[0].clips]))
    found = inspect(desk.project)
    layers = {layer['clip_id']: layer for track in found['video_tracks'] for layer in track['clips']}
    assert (layers[clip_id]['blend'], layers[desk.main.clips[0].id]['blend']) == ('screen', 'normal')
    mask, = layers[made['clip_id']]['masks']
    assert (mask['use'], mask['kind'], mask['outside']) == ('adjust', 'rect', True)
    assert [mask[name] for name in 'xywh'] == pytest.approx([.25, .5, .3, .4])
    left, right = [clip.id for clip in desk.main.clips]
    assert [(row['name'], row['edge'], row['left_clip_id'], row['right_clip_id']) for row in found['transitions']
            if row['media'] == 'video'] == [('淡入', 'in', '', clip_id), ('淡出', 'out', clip_id, ''), ('叠化', 'seam', left, right)]


def test_the_layers_of_one_stretch_of_the_film(desk, tmp_path):
    early = still(desk, tmp_path/'early.png', SIZE, start_ms=0, length_ms=1000)
    late = still(desk, tmp_path/'late.png', SIZE, start_ms=6000, length_ms=1000)
    for clip_id in (early, late):
        desk('set_fade', clip_id=clip_id, in_s=.2)
    whole = desk('inspect_timeline_layers')
    assert len(whole['captions']) == whole['captions_total'] == 5 and len(whole['transitions']) == 2
    part = desk('inspect_timeline_layers', start_s=5.6, end_s=8)
    assert [[clip['clip_id'] for clip in track['clips']] for track in part['video_tracks']] == [[desk.main.clips[0].id], [], [late]]
    assert [cue['text'] for cue in part['captions']] == ['第 3 句'] and part['captions_total'] == 1
    assert [row['right_clip_id'] for row in part['transitions']] == [late]
    assert [clip['clip_id'] for clip in desk('inspect_timeline_layers', start_s=6.5)['video_tracks'][2]['clips']] == [late]
    assert desk('inspect_timeline_layers', end_s=1)['captions_total'] == 1
    assert 'end_s' in desk.refused('inspect_timeline_layers', start_s=3, end_s=2)
    assert desk('inspect_timeline_layers') == whole


def test_the_tools_are_declared():
    from twobyteasr.local_mcp.mcp_stdio import build_server
    from twobyteasr.local_mcp.production import OPERATIONS
    tools = {tool.name: tool for tool in asyncio.run(build_server().list_tools())}
    assert {'set_blend_mode', 'set_fade'} <= set(tools) and {'set_blend_mode', 'set_fade'} <= OPERATIONS
    for name, own in (('set_blend_mode', {'clip_id', 'mode'}), ('set_fade', {'clip_id', 'in_s', 'out_s', 'what'}),
                      ('add_effect', {'region'})):
        assert own | {'project_id', 'revision', 'why', 'asked'} <= set(tools[name].input_schema['properties'])
        assert not tools[name].annotations.read_only_hint
    assert {'shape', 'invert'} <= set(tools['set_clip_crop'].input_schema['properties'])
    assert {'start_s', 'end_s'} <= set(tools['inspect_timeline_layers'].input_schema['properties'])
    for mode in blend_modes.MODES:
        assert mode in tools['set_blend_mode'].description
