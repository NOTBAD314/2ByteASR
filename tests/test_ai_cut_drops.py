"""Cutting the narration beside sounds and clips a person worked on, and a sheet that is refused (2026-12-22)."""
import copy

import pytest

from twobyteasr.projects.studio_project import AudioClip, AudioTrack, MediaAsset
from twobyteasr.timeline import cut_compile as cc, cut_sheet as cs
from twobyteasr.timeline.studio_media_commands import media_graph_command
from twobyteasr.timeline.studio_media_pool import detach_clip_audio

from .test_ai_cut import app, media  # noqa: F401  (fixtures)
from .test_ai_cut_update import Desk
from .test_edit_ledger import film  # noqa: F401  (fixture)

STEMS = 'audio_stem_replacements'


@pytest.fixture
def desk(film):  # noqa: F811
    project, stack, path = film
    found = Desk(project, path)
    found.stack = stack
    yield found
    stack.clear()


def titled(*cues, at='0:00.5', length=1.):
    """A sheet with one title and the named captions cut out of the narration."""
    return {'format': cs.FORMAT, 'fps': 30, 'size': [320, 180], 'media': {},
            'narration': {'drop': [{'cues': [cue, cue], 'why': '废话'} for cue in cues]},
            'shots': [{'id': 's01', 'reason': '全片', 'layers': [{'id': 'l1', 'kind': 'title', 'text': '标题', 'at': at, 'dur': length}]}]}


def pieces(track):
    return [(clip.timeline_in_ms, clip.timeline_out_ms, clip.source_in_ms, clip.source_out_ms) for clip in track.clips]


def test_separated_voices_are_cut_with_the_picture(desk, media):  # noqa: F811
    def separate(working):          # as ``bind_stems_command`` leaves it
        lanes = []
        for name in ('人声', '伴奏'):
            asset = MediaAsset(f'asset-{name}', str(media/'vo.wav'), name + '.wav', duration_ms=20_000,
                               video_metadata={'has_video': False},
                               audio_metadata={'has_audio': True, 'sample_rate': 48000, 'channels': 2, 'stem_role': name})
            working.media_pool.append(asset)
            working.audio_tracks.append(AudioTrack(f'lane-{name}', name, [AudioClip(f'clip-{name}', asset.asset_id, 0, 20_000, 0, 20_000)],
                                                   z_index=len(working.audio_tracks)))
            lanes.append(f'lane-{name}')
        working.studio_state[STEMS] = [{'source': working.audio_tracks[0].id, 'lanes': lanes, 'start': 0, 'end': 20_000}]
    desk.stack.push(media_graph_command(desk.project, '落入独立音轨', separate))
    before = desk.graph()
    desk.apply(titled('2'))
    picture = pieces(desk.project.video_tracks[0])
    assert len(picture) == 2 and picture[0][1] < 20_000
    lanes = [track for track in desk.project.audio_tracks if track.name in ('人声', '伴奏')]
    assert [pieces(track) for track in lanes] == [picture, picture]
    assert desk.project.studio_state[STEMS][0]['end'] == picture[-1][1]
    desk.apply(titled('6'))         # the pieces of the first cut are not something a person added
    assert [pieces(track) for track in lanes] and all(
        pieces(track) == pieces(desk.project.video_tracks[0]) for track in desk.project.audio_tracks if track.name in ('人声', '伴奏'))
    desk.stack.undo()
    desk.stack.undo()
    assert desk.graph() == before and desk.project.studio_state[STEMS][0]['end'] == 20_000


def test_the_recordings_sound_moved_a_little_is_cut_with_the_picture(desk):
    main = desk.project.video_tracks[0]
    desk.stack.push(media_graph_command(desk.project, '分离音频', lambda working: detach_clip_audio(
        working, working.video_tracks[0].id, main.clips[0].id)))

    def earlier(working):
        sound = next(clip for track in working.audio_tracks for clip in track.clips)
        sound.source_in_ms, sound.timeline_out_ms = 120, sound.timeline_out_ms - 120
    desk.stack.push(media_graph_command(desk.project, '挪声音', earlier))
    desk.apply(titled('2'))
    sounds = [clip for track in desk.project.audio_tracks for clip in track.clips]
    assert len(sounds) == 2
    for sound, picture in zip(sorted(sounds, key=lambda clip: clip.timeline_in_ms), desk.project.video_tracks[0].clips):
        assert (sound.timeline_in_ms, sound.source_in_ms) == (picture.timeline_in_ms, picture.source_in_ms + 120)


def test_a_title_a_person_moved_is_not_cut_short_without_a_word(desk):
    desk.apply(titled())
    desk.hand('s01/layer/l1', lambda clip: (setattr(clip, 'timeline_in_ms', 3400), setattr(clip, 'timeline_out_ms', 4400)))
    before = desk.graph()
    with pytest.raises(cs.CutSheetError, match='「标题」.*人改过的，会被切掉一截'):
        desk.apply(titled('2'))
    assert desk.graph() == before
    desk.stack.undo()               # where the AI put it, it is laid out again
    desk.hand('s01/layer/l1', lambda clip: setattr(clip.transform, 'opacity', .5))
    desk.apply(titled('2', at='0:03.4'))
    assert desk.clip('s01/layer/l1').transform.opacity == .5


def test_new_footage_under_a_separated_sound_is_mentioned(app, media, tmp_path):  # noqa: F811
    from .test_ai_cut import _project
    from .test_ai_cut_update import PICTURE, film_sheet, shot
    desk = Desk(*_project(media, tmp_path))
    desk.apply(film_sheet(media))
    picture = desk.clip(PICTURE).id
    track = desk.track_of(picture).id
    desk.stack.push(media_graph_command(desk.project, '分离音频', lambda working: detach_clip_audio(working, track, picture)))
    changed = film_sheet(media)
    shot(changed, 's01')['picture'][0]['in'] = 3
    said = [line for line in desk.apply(changed).review if '原声' in line]
    assert desk.clip(PICTURE).source_in_ms == 3000 and len(said) == 1 and '那段声音还是原来的' in said[0]
    desk.stack.clear()


def test_a_refused_sheet_leaves_what_was_undone_to_be_redone(desk):
    desk.apply(titled())
    desk.hand('s01/layer/l1', lambda clip: (setattr(clip, 'timeline_in_ms', 3400), setattr(clip, 'timeline_out_ms', 4400)))
    desk.hand('s01/layer/l1', lambda clip: setattr(clip.transform, 'opacity', .5))
    desk.stack.undo()
    count = desk.stack.count()
    nowhere = titled()
    nowhere['shots'][0]['at'] = 'cue:nowhere'
    for refused in (titled('2'), nowhere):
        with pytest.raises(cs.CutSheetError):
            desk.apply(copy.deepcopy(refused))
        assert desk.stack.canRedo() and desk.stack.count() == count
    desk.stack.redo()
    assert desk.clip('s01/layer/l1').transform.opacity == .5
