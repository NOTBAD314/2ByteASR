"""粘贴属性 (2026-12-16, user: 「右键选择复制，然后右键选择其它素材后能粘贴属性，类似 Premiere 那种，能选择复制哪些属性」):
only the chosen parts go over, keys keep their distance from the clip's start, everything undoes and saves."""
import copy
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject, VideoTransform
from twobyteasr.projects.studio_project_controller import load_project, save_project
from twobyteasr.timeline.clip_attributes import GROUPS, capture, paste_command, pasted
from twobyteasr.timeline.studio_media_pool import add_media_asset, add_video_clip, create_video_track, linked_audio_clip
from twobyteasr.timeline.video_keyframes import MOTION, sampled_effects, sampled_transform

APP = QApplication.instance() or QApplication([])
KEY = {'enabled': True, 'color': '#00FF00', 'similarity': .4, 'smoothness': .1, 'spillSuppression': True}


@pytest.fixture
def project(tmp_path):
    project = SubtitleProject(StudioMedia('film.mp4', duration_ms=20_000, width=64, height=48))
    project.validate()
    for name in ('one.mp4', 'two.mp4'):
        (tmp_path/name).write_bytes(b'not decoded here')
        asset = add_media_asset(project, tmp_path/name, duration_ms=10_000, audio_metadata={'has_audio': True},
                                video_metadata={'has_video': True, 'width': 64, 'height': 48})
        asset.offline = False
        track = create_video_track(project, name)
        clip = add_video_clip(project, track.id, asset.asset_id, timeline_in_ms=0)
        clip.id, clip.source_in_ms, clip.source_out_ms, clip.timeline_out_ms = name[:3], 1000, 5000, 4000
        for sound in project.audio_tracks:
            for item in sound.clips:
                if item.asset_id == asset.asset_id:
                    item.linked_video_clip_id = clip.id
    two = found(project, 'two')
    two.source_in_ms, two.source_out_ms = 3000, 7000
    project.validate()
    return project


def found(project, clip_id):
    return next(clip for track in project.video_tracks for clip in track.clips if clip.id == clip_id)


def dress(clip):
    clip.transform = VideoTransform(position_x=.3, scale_x=2., scale_y=2., opacity=.5)
    clip.effects.update({'chromaKey': dict(KEY), 'blendMode': 'screen', 'crop': {'left': .1},
                         MOTION: {'position_x': [[1000, .3, 'linear'], [3000, .7, 'linear']], 'opacity': [[1000, .5, 'linear'], [2000, 1., 'linear']]},
                         'fxStack': [{'id': 'glow_pro', 'enabled': True, 'params': {}, 'start_ms': 1500, 'end_ms': 2500,
                                      'source_keys': {}}],
                         'parentRef': {'id': 'gone'}, 'trackMatte': {'id': 'gone'}})


def test_only_what_is_not_default_is_offered(project):
    assert capture(project, 'one').groups == ()
    dress(found(project, 'one'))
    assert capture(project, 'one').groups == ('place', 'opacity', 'crop', 'key', 'effects')
    assert capture(project, 'gone') is None


def test_the_chosen_parts_go_over_and_the_rest_stays(project):
    dress(found(project, 'one'))
    two = found(project, 'two')
    two.effects['blendMode'], two.effects['colorGradeV1'] = 'multiply', {'version': 1, 'exposure': .2}
    before = copy.deepcopy(two)
    paste = paste_command(project, capture(project, 'one'), {'key'}, ['two'])
    paste.redo()
    assert two.effects['chromaKey'] == KEY and two.effects['blendMode'] == 'multiply' and two.transform == before.transform
    assert MOTION not in two.effects and 'parentRef' not in two.effects and 'trackMatte' not in two.effects
    paste.undo()
    assert two == before


def test_keys_keep_their_distance_from_the_start(project, tmp_path):
    dress(found(project, 'one'))
    stack = QUndoStack()
    stack.push(paste_command(project, capture(project, 'one'), {'place', 'effects'}, ['two']))
    save_project(project, tmp_path/'p.2byteproj')
    for holder in (project, load_project(tmp_path/'p.2byteproj')):
        one, two = found(holder, 'one'), found(holder, 'two')
        for after_start in (0, 700, 1600, 3000):
            place = [sampled_transform(vars(c.transform), c.effects, c.source_in_ms + after_start)['position_x'] for c in (one, two)]
            assert place[0] == pytest.approx(place[1])
            glow = [len(sampled_effects(c.effects, c.source_in_ms + after_start)['fxStack']) for c in (one, two)]
            assert glow[0] == glow[1] == int(500 <= after_start < 1500)
        assert 'opacity' not in two.effects[MOTION] and two.transform.opacity == 1.


def test_an_attribute_that_was_chosen_replaces_what_was_there(project):
    """``one`` has no motion keys: choosing 位置 takes the other clip's away, as Premiere does."""
    one, two = found(project, 'one'), found(project, 'two')
    one.transform.position_x = .2
    two.effects[MOTION] = {'position_x': [[3000, .9, 'linear'], [4000, .1, 'linear']], 'opacity': [[3000, .5, 'linear'], [4000, 1., 'linear']]}
    transform, effects = pasted(capture(project, 'one'), {'place'}, two)
    assert transform.position_x == .2 and set(effects[MOTION]) == {'opacity'}


def test_volume_goes_to_the_linked_sound(project):
    tracks = {c.id: t.id for t in project.video_tracks for c in t.clips}
    sounds = {name: linked_audio_clip(project, tracks[name], name) for name in ('one', 'two')}
    sounds['one'].gain_db = -7.5
    copied = capture(project, 'one')
    assert copied.groups == ('volume',)
    paste = paste_command(project, copied, {'volume'}, ['two'])
    paste.redo()
    assert sounds['two'].gain_db == -7.5
    paste.undo()
    assert sounds['two'].gain_db == 0.


def test_locked_rows_and_empty_choices_say_so(project):
    dress(found(project, 'one'))
    copied = capture(project, 'one')
    with pytest.raises(ValueError, match='至少'):
        paste_command(project, copied, set(), ['two'])
    with pytest.raises(ValueError, match='先选中'):
        paste_command(project, copied, {'key'}, ['gone'])
    next(t for t in project.video_tracks if any(c.id == 'two' for c in t.clips)).locked = True
    with pytest.raises(ValueError, match='锁定'):
        paste_command(project, copied, {'key'}, ['two'])


def test_every_effect_the_program_knows_is_copied_or_left_on_purpose():
    """A new effect key has to be put into a group or into this list."""
    from twobyteasr.timeline.picture_padding import EFFECTS
    own = {'parentRef', 'trackMatte', 'matteSource', 'puppet', 'contentLayer', 'nestedSequence', 'camera3d', 'fxLayer', 'colorAdjustmentV1',
           'adjustmentTransform', 'affectBelow', 'adjustBelow', 'cropEditing', 'cropDraft', MOTION, 'video_keyframe_modifiers'}
    assert set(EFFECTS) - {name for group in GROUPS for name in group[3]} == own


def test_the_command_list_copies_the_chosen_sound(project):
    """QA 2026-12-26: it asked for a name the timeline does not have and always said to choose a clip first."""
    from types import SimpleNamespace
    from twobyteasr.studio.clipboard_history import copy_clip
    from twobyteasr.studio.studio_source_monitor import selection_from_mime
    sound = next(clip for track in project.audio_tracks for clip in track.clips if clip.linked_video_clip_id == 'two')
    said = []
    page = SimpleNamespace(project=project, _selected_video_clip=lambda: (None, None), _show_studio_hint=said.append,
                           timeline=SimpleNamespace(selected_audio_clip_ids=set()))
    assert not copy_clip(page) and said
    page.timeline.selected_audio_clip_ids = {sound.id}
    assert copy_clip(page)
    held = selection_from_mime(project, QApplication.clipboard().mimeData())
    assert (held.asset_id, held.source_in_ms, held.source_out_ms, held.mode) == (
        sound.asset_id, sound.source_in_ms, sound.source_out_ms, 'audio')
    QApplication.clipboard().clear()
