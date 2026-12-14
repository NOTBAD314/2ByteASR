"""Captions with a parent: nothing jumps when bound or released, and every renderer shows the same pose."""
import math
import re

import pytest

from twobyteasr.caption_style import caption_parents
from twobyteasr.caption_style.caption_layer_transform import resolved_values
from twobyteasr.projects.studio_project import (StudioCue, StudioMedia, SubtitleProject, VideoClip, VideoTrack,
                                                VideoTransform)
from twobyteasr.timeline import parenting
from twobyteasr.timeline.studio_caption_timeline import KEY, ensure_independent_captions

WIDTH, HEIGHT = 1920, 1080


def film(*cues, parent=None, effects=None, size=(WIDTH, HEIGHT), translations=None, state=None):
    """Captions over one picture, with a control layer called ``null`` above it."""
    project = SubtitleProject(media=StudioMedia('film.mp4', 'film.mp4', 10000, 'x', width=size[0], height=size[1]),
                              cues=list(cues) or [StudioCue('a', 1000, 3000, '跟随父级')])
    project.render_settings.update(play_res_x=size[0], play_res_y=size[1])
    project.studio_state.update(state or {})
    project.validate()
    asset = project.media_pool[0].asset_id
    project.media_pool[0].video_metadata.update(has_video=True, width=1280, height=720)
    project.video_tracks.append(VideoTrack(id='V9', name='V9', z_index=9, clips=[VideoClip(
        id='null', asset_id=asset, source_in_ms=0, source_out_ms=10000, timeline_in_ms=0, timeline_out_ms=10000,
        transform=VideoTransform(**(parent or {})),
        effects={'fxLayer': 'adjustment', 'affectBelow': False, **(effects or {})})]))
    if translations:
        project.generation_metadata['translations'] = translations
        project.studio_state['bilingual'] = {'mode': 'bilingual'}
    ensure_independent_captions(project)
    return project


def null(project):
    return next(clip for track in project.video_tracks for clip in track.clips if clip.id == 'null')


def cue_of(project, identity='a'):
    return next(cue for cue in project.cues if cue.id == identity)


def pose(project, ms, identity='a', language='original'):
    """What a viewer sees: the caption's own pose with its parents."""
    from twobyteasr.caption_style.caption_keyframes import shown
    cue = cue_of(project, identity)
    values = shown(cue, language, resolved_values(project, cue, language), ms)
    carrier = caption_parents.Carriers(project).of(identity)
    return carrier.pose(values, ms) if carrier else values


GEOMETRY = ('position_x', 'position_y', 'scale_x', 'scale_y', 'rotation')


def same(first, second, tolerance=.05):
    return all(abs(first[name]-second[name]) <= tolerance for name in GEOMETRY)


def keyed(**curves):
    return {'video_keyframes': {name: [[ms, value, 'linear'] for ms, value in points] for name, points in curves.items()}}


def positions(ass):
    """[(start ms, x, y)] of every event."""
    found = []
    for line in ass.splitlines():
        if line.startswith('Dialogue:'):
            hours, minutes, seconds = line.split(',')[1].split(':')
            x, y = re.search(r'\\pos\(([-\d.]+),([-\d.]+)\)', line).groups()
            found.append((round((int(hours)*3600+int(minutes)*60+float(seconds))*1000), float(x), float(y)))
    return found


# ---- binding

def test_binding_moves_nothing():
    project = film(parent=dict(position_x=.3, position_y=.7, rotation=25., scale_x=1.5, scale_y=1.5))
    before = pose(project, 1500)
    caption_parents.bind(project, ['a'], 'null', 1500)
    assert same(pose(project, 1500), before)
    assert cue_of(project).transform == film().cues[0].transform


def test_a_caption_moves_turns_and_grows_with_its_parent():
    project = film()
    caption_parents.bind(project, ['a'], 'null', 1500)
    before = pose(project, 1500)
    null(project).transform.position_x += .1
    null(project).transform.position_y -= .05
    moved = pose(project, 1500)
    assert (moved['position_x']-before['position_x'], moved['position_y']-before['position_y']) == pytest.approx((192, -54))
    null(project).transform = VideoTransform(rotation=90., scale_x=2., scale_y=2.)
    turned = pose(project, 1500)
    # A point right below the middle of the canvas ends left of it, twice as far away.
    assert turned['position_x'] == pytest.approx(960-2*(before['position_y']-540))
    assert turned['position_y'] == pytest.approx(540+2*(before['position_x']-960))
    assert turned['rotation'] == pytest.approx(before['rotation']+90)
    assert (turned['scale_x'], turned['scale_y']) == pytest.approx((2*before['scale_x'], 2*before['scale_y']))


def test_both_languages_follow():
    project = film(StudioCue('a', 1000, 3000, '原文'), translations={'a': 'translation'})
    caption_parents.bind(project, ['a'], 'null', 1500)
    before = [pose(project, 1500, language=language) for language in ('original', 'translation')]
    null(project).transform.position_x += .1
    after = [pose(project, 1500, language=language) for language in ('original', 'translation')]
    assert [new['position_x']-old['position_x'] for new, old in zip(after, before)] == pytest.approx([192, 192])
    carriers = caption_parents.Carriers(project)
    assert carriers.of('a#tr').pose(before[1], 1500) == carriers.of('a').pose(before[1], 1500)


def test_a_vertical_film_uses_its_own_canvas():
    project = film(size=(1080, 1920))
    caption_parents.bind(project, ['a'], 'null', 1500)
    before = pose(project, 1500)
    null(project).transform.position_x += .1
    null(project).transform.position_y -= .1
    after = pose(project, 1500)
    assert (after['position_x']-before['position_x'], after['position_y']-before['position_y']) == pytest.approx((108, -192))


def test_the_binding_lives_in_open_project_state_and_survives_saving(tmp_path):
    from twobyteasr.projects.studio_project import PROJECT_SCHEMA_VERSION, load_project, save_project
    project = film()
    ref = caption_parents.bind(project, ['a'], 'null', 1500)['a']
    assert project.studio_state[KEY]['instances']['a'][parenting.KEY] == ref
    again = load_project(save_project(project, tmp_path/'bound.2byteproj'))
    assert again.studio_state[KEY]['instances']['a'][parenting.KEY] == ref
    assert again.schema_version == PROJECT_SCHEMA_VERSION
    assert caption_parents.ref_of(again, 'a')['clip_id'] == 'null'


@pytest.mark.parametrize('bound', [False, True])
def test_summary_checks_only_immutable_receipts_for_absence(tmp_path, bound, monkeypatch):
    from twobyteasr.projects.document_read import published_root, read_value
    from twobyteasr.projects.save_ownership import bind_studio_reader
    from twobyteasr.projects.studio_project import load_project, save_project
    from tests.test_managed_recognition_project_20261207 import recognised
    project = recognised(3)
    ensure_independent_captions(project)
    if bound:
        project.studio_state[KEY]['instances']['c12'][parenting.KEY] = {'kind': 'clip', 'clip_id': 'null'}
    fresh = load_project(save_project(project, tmp_path/'summary.2byteproj'))
    bind_studio_reader(fresh)
    root = published_root(fresh)
    assert root is not None
    rows = read_value(fresh, 'studio_state', KEY)['instances']
    if not bound:
        monkeypatch.setattr(rows, 'lookup', lambda key: pytest.fail('decoded unbound rows'))
        assert not list(caption_parents.summary_refs(fresh, ['c12']))
    else:
        ref, missing = caption_parents.summary_refs(fresh, ['c12#tr', 'c13'])
        assert ref['clip_id'] == 'null' and missing is None
    assert rows._all is None
    assert root.cut(900, 1100, ()).may_have_parents() == bound
    # A live replacement, even on the same project, cannot use the hint.
    fresh.studio_state[KEY] = {'instances': {'a': {'parentRef': {'kind': 'clip', 'clip_id': 'other'}}}}
    assert next(caption_parents.summary_refs(fresh, ['a']))['clip_id'] == 'other'


def test_words_and_text_of_a_caption_without_a_receipt_are_untouched():
    from twobyteasr.recognition.cue_word_alignment import cue_words
    project = film()
    project.studio_state[KEY]['instances'].pop('a')
    before = cue_words(project, cue_of(project))
    caption_parents.bind(project, ['a'], 'null', 1500)
    assert cue_words(project, cue_of(project)) == before
    project.validate()


def test_what_cannot_be_bound_is_refused():
    project = film()
    project.studio_state['locked_speakers'] = [cue_of(project).speaker_id]
    with pytest.raises(ValueError, match='锁定'):
        caption_parents.bind(project, ['a'], 'null', 1500)
    project.studio_state['locked_speakers'] = []
    with pytest.raises(KeyError):
        caption_parents.bind(project, ['a'], 'gone', 1500)
    with pytest.raises(ValueError, match='蒙版'):
        caption_parents.bind(project, ['a'], 'null', 1500, mask_id='none')
    assert caption_parents.ref_of(project, 'a') is None


# ---- letting go

@pytest.mark.parametrize('turn', (0., 30.))
def test_release_keeps_the_caption_where_it_is(turn):
    project = film(StudioCue('a', 1000, 3000, '原文'), translations={'a': 'translation'})
    caption_parents.bind(project, ['a'], 'null', 1500)
    null(project).transform = VideoTransform(position_x=.6, position_y=.35, scale_x=1.3, scale_y=1.3, rotation=turn)
    before = [pose(project, 1500, language=language) for language in ('original', 'translation')]
    caption_parents.release(project, ['a'], 1500)
    assert caption_parents.ref_of(project, 'a') is None
    after = [pose(project, 1500, language=language) for language in ('original', 'translation')]
    assert same(before[0], after[0]) and same(before[1], after[1])


def test_release_of_a_caption_whose_parent_never_moved_writes_nothing():
    project = film()
    untouched = dict(cue_of(project).transform)
    caption_parents.bind(project, ['a'], 'null', 1500)
    caption_parents.release(project, ['a'], 1500)
    assert cue_of(project).transform == untouched


def test_release_takes_the_captions_own_keyframes_along():
    keys = {'position_x': [[0, 400., 'linear'], [1000, 800., 'ease-in']], 'rotation': [[0, 0., 'linear'], [1000, 40., 'linear']]}
    project = film(StudioCue('a', 1000, 3000, '原文', transform={'language_layers': {'original': {
        'position_x': 400., 'position_y': 500., 'keyframes': keys}}}))
    caption_parents.bind(project, ['a'], 'null', 1000)
    null(project).transform = VideoTransform(position_x=.6, rotation=90., scale_x=.5, scale_y=.5)
    stamps = (1000, 1400, 2000, 2600)
    before = [pose(project, ms) for ms in stamps]
    caption_parents.release(project, ['a'], 1000)
    for ms, expected in zip(stamps, before):
        got = pose(project, ms)
        # Between keys a turned path keeps its ends; the keys themselves are exact.
        if ms != 1400:
            assert same(got, expected)


def test_release_outside_the_caption_uses_its_first_moment():
    project = film(effects=keyed(position_x=((0, .5), (10000, 1.5))))
    caption_parents.bind(project, ['a'], 'null', 2500)
    before = pose(project, 1000)
    caption_parents.release(project, ['a'], 9000)
    assert same(pose(project, 1000), before)


def test_changing_parents_does_not_jump():
    project = film()
    project.video_tracks.append(VideoTrack(id='V10', name='V10', z_index=10, clips=[VideoClip(
        id='other', asset_id=project.media_pool[0].asset_id, source_in_ms=0, source_out_ms=10000, timeline_in_ms=0,
        timeline_out_ms=10000, transform=VideoTransform(rotation=10.))]))
    caption_parents.bind(project, ['a'], 'null', 1500)
    null(project).transform.position_x += .2
    before = pose(project, 1500)
    caption_parents.bind(project, ['a'], 'other', 1500)
    assert same(pose(project, 1500), before)


def test_captions_of_a_removed_parent_stay_where_they_were():
    project = film()
    caption_parents.bind(project, ['a'], 'null', 1500)
    null(project).transform.position_x += .2
    before, family = pose(project, 1500), parenting.Family.of(project)
    project.video_tracks = [track for track in project.video_tracks if track.id != 'V9']
    assert caption_parents.release_orphans(project, family, 1500) == ['a']
    assert same(pose(project, 1500), before)


# ---- one undo step

def test_bind_and_release_are_one_undo_step_each():
    from PySide6.QtGui import QUndoStack
    project, stack = film(), QUndoStack()
    plain = dict(cue_of(project).transform)
    stack.push(caption_parents.bind_command(project, ['a'], 'null', 1500))
    null(project).transform.position_x += .2
    carried = pose(project, 1500)
    stack.push(caption_parents.release_command(project, ['a'], 1500))
    assert stack.count() == 2 and same(pose(project, 1500), carried) and cue_of(project).transform != plain
    stack.undo()
    assert caption_parents.ref_of(project, 'a') and cue_of(project).transform == plain
    stack.undo()
    assert caption_parents.ref_of(project, 'a') is None
    stack.redo()
    stack.redo()
    assert caption_parents.ref_of(project, 'a') is None and same(pose(project, 1500), carried)


# ---- structure edits

def pushed(command):
    command.redo()
    return command


def test_both_halves_of_a_split_caption_follow():
    from twobyteasr.timeline.studio_commands import split_cue_command
    project = film(StudioCue('a', 1000, 3000, '前半后半'), StudioCue('b', 4000, 5000, '没有绑定'))
    caption_parents.bind(project, ['a'], 'null', 1500)
    command = pushed(split_cue_command(project, 'a', 2000, '前半', '后半'))
    halves = [cue.id for cue in project.cues if cue.id != 'b']
    assert len(halves) == 2 and all(caption_parents.ref_of(project, identity) for identity in halves)
    assert caption_parents.ref_of(project, 'b') is None
    command.undo()
    assert [cue.id for cue in project.cues] == ['a', 'b'] and caption_parents.ref_of(project, 'a')


def test_a_merged_caption_follows_the_first():
    from twobyteasr.timeline.studio_commands import merge_cues_command
    project = film(StudioCue('a', 1000, 2000, '前半'), StudioCue('b', 2000, 3000, '后半'))
    caption_parents.bind(project, ['a'], 'null', 1500)
    pushed(merge_cues_command(project, ['a', 'b']))
    assert len(project.cues) == 1 and caption_parents.ref_of(project, project.cues[0].id)


def test_a_caption_moved_by_a_ripple_still_follows():
    from twobyteasr.timeline.studio_caption_timeline import ripple_caption_range
    project = film()
    caption_parents.bind(project, ['a'], 'null', 1500)
    ripple_caption_range(project, 0, 500)
    assert cue_of(project).start_ms == 500 and caption_parents.ref_of(project, 'a')


def test_a_copied_caption_follows_too():
    from twobyteasr.timeline.caption_copy_command import PasteCaptionsCommand, capture_captions
    project = film()
    caption_parents.bind(project, ['a'], 'null', 1500)
    pushed(PasteCaptionsCommand(project, capture_captions(project, ['a']), 5000))
    copied = next(cue for cue in project.cues if cue.id != 'a')
    assert caption_parents.ref_of(project, copied.id) == caption_parents.ref_of(project, 'a')


# ---- tracked objects

def test_a_caption_follows_a_tracked_object():
    from .test_parenting import mask
    project = film(effects={})
    base = project.video_tracks[0].clips[0]
    base.effects = {'object_masks': [mask([(0, (.1, .4, .3, .6)), (2000, (.3, .4, .5, .6))])]}
    caption_parents.bind(project, ['a'], base.id, 1000, mask_id='m', follow_size=False)
    before, later = pose(project, 1000), pose(project, 2000)
    assert later['position_x']-before['position_x'] == pytest.approx(.1*WIDTH, abs=1.)
    assert later['position_y'] == pytest.approx(before['position_y'], abs=.5)


# ---- export

def test_the_subtitle_file_shows_the_carried_pose():
    from twobyteasr.rendering.ass_compiler import compile_ass
    project = film()
    plain = positions(compile_ass(project, frame_rate=25))
    caption_parents.bind(project, ['a'], 'null', 1500)
    assert positions(compile_ass(project, frame_rate=25)) == plain
    null(project).transform = VideoTransform(position_x=.6, position_y=.45, rotation=30., scale_x=1.5, scale_y=1.5)
    ass = compile_ass(project, frame_rate=25)
    events = positions(ass)
    assert len(events) == 1         # a parent that stands still needs no event per frame
    expected = pose(project, 1500)
    assert re.search(r'\\fscx150\D', ass) and re.search(r'\\fscy150\D', ass) and re.search(r'\\frz-30\D', ass)
    assert math.dist(events[0][1:], (expected['position_x'], expected['position_y'])) < 60     # ink anchor, not the pivot


def test_a_moving_parent_is_sampled_on_the_films_frames():
    from twobyteasr.rendering.ass_compiler import compile_ass
    project = film(effects=keyed(position_x=((0, .5), (10000, 1.5))))
    start = positions(compile_ass(project, frame_rate=25))[0]
    caption_parents.bind(project, ['a'], 'null', 1000)
    events = positions(compile_ass(project, frame_rate=25))
    assert len(events) == 50
    for ms, x, y in events:
        assert x-start[1] == pytest.approx((ms-1000)/10000*WIDTH, abs=.5) and y == pytest.approx(start[2], abs=.01)


def test_the_projects_own_keyframes_and_the_parent_add_up():
    from twobyteasr.rendering.ass_compiler import compile_ass
    keys = {'position_y': [[0, 500., 'linear'], [1000, 600., 'linear']]}
    project = film(StudioCue('a', 1000, 2000, '原文', transform={'language_layers': {'original': {
        'position_x': 400., 'position_y': 500., 'keyframes': keys}}}), effects=keyed(position_x=((0, .5), (10000, 1.5))))
    caption_parents.bind(project, ['a'], 'null', 1000)
    events = positions(compile_ass(project, frame_rate=25))
    assert events[-1][1]-events[0][1] == pytest.approx(.096*WIDTH, abs=.6)
    assert events[-1][2]-events[0][2] == pytest.approx(96, abs=.6)


def test_the_browser_renderer_gets_the_carried_pose(monkeypatch):
    from twobyteasr.rendering.advanced_renderer import compile_composition_data
    project = film(StudioCue('a', 1000, 3000, '跟随父级', style_id='web'),
                   effects=keyed(position_x=((0, .5), (10000, 1.5)), rotation=((0, 0.), (10000, 100.))))
    project.style_recipes['web'] = dict(name='Web', engine='remotion', motion=dict(mode='none'))
    assert 'poses' not in compile_composition_data(project, width=960, height=540, fps=25, start_seconds=0., duration_seconds=5.)['cues'][0]
    caption_parents.bind(project, ['a'], 'null', 1000)
    for start in (0., 1.4):
        row = compile_composition_data(project, width=960, height=540, fps=25, start_seconds=start, duration_seconds=2.)['cues'][0]
        for index in (0, 7, len(row['poses'])-1):
            ms = start*1000+(row['poseFirst']+index)*40
            expected, own = pose(project, ms), resolved_values(project, cue_of(project), 'original')
            dx, dy, rotation, wide, high, opacity = row['poses'][index]
            assert (dx, dy) == pytest.approx(((expected['position_x']-own['position_x'])/2,
                                              (expected['position_y']-own['position_y'])/2), abs=.01)
            assert rotation == pytest.approx((ms-1000)/100, abs=.01)
            assert (wide, high, opacity) == pytest.approx((1., 1., 1.))


def test_a_segment_of_the_film_keeps_the_parents_clock():
    from twobyteasr.rendering.advanced_renderer import _native_segment_project
    from twobyteasr.rendering.ass_compiler import compile_ass
    project = film(effects=keyed(position_x=((0, .5), (10000, 1.5))))
    caption_parents.bind(project, ['a'], 'null', 1000)
    whole = {ms: x for ms, x, _y in positions(compile_ass(project, frame_rate=25))}
    segment = positions(compile_ass(_native_segment_project(project, 800, 2400), frame_rate=25))
    assert len(segment) == 35
    assert all(x == pytest.approx(whole[ms+800], abs=.01) for ms, x, _y in segment)


def test_only_a_moving_parent_costs_the_still_route():
    from twobyteasr.exports.mixed_caption_export import hold_candidate
    from twobyteasr.exports.static_caption_contract import shared_static_cue
    project = film()
    assert shared_static_cue(project, cue_of(project))
    caption_parents.bind(project, ['a'], 'null', 1000)
    null(project).transform.position_x += .1
    assert shared_static_cue(project, cue_of(project))
    null(project).effects.update(keyed(position_x=((0, .5), (10000, 1.5))))
    assert not shared_static_cue(project, cue_of(project)) and not hold_candidate(project, cue_of(project))


def test_large_subtitle_files_do_not_lose_the_parent():
    from twobyteasr.exports.ass_projection_batch import prepare_large_scope
    cues = [StudioCue(f'c{number}', number*100, number*100+90, '字') for number in range(3300)]
    project = film(*cues)
    project._export_caption_metrics = None
    caption_parents.bind(project, ['c5'], 'null', 500)
    assert prepare_large_scope(project, project.cues) is None
