"""Independent sounds on a picture lane must not move another clip's linked sound."""
from copy import deepcopy
import pytest
from tests.test_clip_speed import film
from twobyteasr.timeline.studio_media_pool import detach_clip_audio
from twobyteasr.timeline.clip_speed import audio_timing_supported, clip_timing_command
from twobyteasr.playback.clip_pitch import KEY


def split_sound(film, index):
    ids = []
    key = film.main[index].id
    film.by_hand(lambda w: ids.append(detach_clip_audio(w, 'V1', key).id))
    return [(film.project.audio_tracks[0].id, ids[0])]


@pytest.mark.parametrize('index', [0, 1, 2])
def test_edit_only_detached_instance_in_original_lane(film, index):
    p = film.project
    targets = split_sound(film, index)
    lane, key = targets[0]
    assert audio_timing_supported(p, targets)
    other = lambda: deepcopy((p.video_tracks, p.cues, p.av_track_groups, [c for t in p.audio_tracks for c in t.clips if c.id != key]))
    untouched = other()
    start, end = film.when(key)
    film.stack.push(clip_timing_command(p, targets, rate=2, pitch_cents=275, ripple=False))
    assert film.when(key) == (start, start+2000)
    assert film.find(key).effects[KEY]['cents'] == 275
    assert other() == untouched
    film.stack.undo()
    assert film.when(key) == (start, end) and KEY not in film.find(key).effects
    film.stack.redo()
    assert film.when(key) == (start, start+2000) and other() == untouched
    film.stack.push(clip_timing_command(p, targets, rate=1, ripple=False))
    assert film.when(key) == (start, end) and other() == untouched


def test_mixed_lane_refuses_overwrite_or_ripple_into_a_link_without_history(film):
    p = film.project
    targets = split_sound(film, 0)
    before = film.everything(), film.stack.index()
    for rate, ripple, reason in [(2, True, '波纹会移动'), (.5, False, '毫秒会重叠'), (.75, True, '波纹会移动')]:
        with pytest.raises(ValueError, match=reason):
            clip_timing_command(p, targets, rate=rate, ripple=ripple)
        assert (film.everything(), film.stack.index()) == before


def test_free_tail_can_ripple_within_one_lane(film):
    p = film.project
    first = split_sound(film, 1)
    second = split_sound(film, 2)
    picture = deepcopy(p.video_tracks)
    film.stack.push(clip_timing_command(p, first, rate=2, ripple=True))
    assert film.when(first[0][1]) == (4000, 6000)
    assert film.when(second[0][1]) == (6000, 10000)
    assert p.video_tracks == picture


@pytest.mark.parametrize('guard', ['audio', 'picture', 'still-linked', 'missing-owner', 'wrong-pair'])
def test_no_new_admission_of_locks_or_ambiguous_sources(film, guard):
    p = film.project
    targets = split_sound(film, 0)
    if guard == 'audio':
        p.audio_tracks[0].locked = True
    elif guard == 'picture':
        p.video_tracks[0].locked = True
    elif guard == 'still-linked':
        targets.append((targets[0][0],next(c.id for c in p.audio_tracks[0].clips if c.linked_video_clip_id)))
    elif guard == 'missing-owner':
        p.av_track_groups.clear()
    else:
        p.audio_tracks[0].linked_video_track_id = 'V9'
    assert not audio_timing_supported(p, targets)
    with pytest.raises(ValueError):
        clip_timing_command(p, targets, rate=2, ripple=False)
