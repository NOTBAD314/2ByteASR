"""Ambiguous timing is not permission to reclassify another recording."""
from copy import deepcopy
import pytest
from tests.test_clip_speed import film
from twobyteasr.timeline.clip_speed import clip_timing_command
from twobyteasr.timeline.retime_audio import ConfirmIndependentSound


def exercise(film, name='BGM'):
    from twobyteasr.timeline.studio_media_pool import add_audio_clip, add_media_asset, create_audio_track
    p = film.project
    # Do not change the duration of the existing 60 s asset and its materialized audio clip.
    asset = add_media_asset(p, film.folder / 'bed.wav', duration_ms=13000, video_metadata={'has_video': False},
                            audio_metadata={'has_audio': True}, materialize_audio=False)
    lane = create_audio_track(p)
    lane.name = name
    item = add_audio_clip(p, lane.id, asset.asset_id, timeline_in_ms=250, source_in_ms=0, source_out_ms=2000)
    video = [('V1', c.id) for c in film.main[:2]]
    return p, item, lane, video


def test_bed_must_be_confirmed_for_this_edit_only(film):
    p, item, lane, video = exercise(film)
    key = item.id
    film.stack.push(clip_timing_command(p, [(lane.id, key)], rate=1.25, pitch_cents=-225))
    before = film.everything()
    bed = deepcopy(film.find(key))
    with pytest.raises(ConfirmIndependentSound) as error:
        clip_timing_command(p, video, duration_ms=3200)
    assert film.everything() == before
    ticket = error.value.identity
    assert ticket[:3] == (lane.id, 'BGM', key)
    film.stack.push(clip_timing_command(p, video, duration_ms=3200, confirmed_sounds={ticket}))
    assert [c.timeline_out_ms for c in film.main] == [3200, 6400, 10400]
    assert film.find(key) == bed
    film.stack.undo()
    with pytest.raises(ConfirmIndependentSound):
        clip_timing_command(p, video, rate=1.25)
    assert film.find(key) == bed
    lane = next(t for t in p.audio_tracks if t.id == lane.id)
    lane.locked = True
    with pytest.raises(ValueError, match='锁'):
        clip_timing_command(p, video, rate=1.25, confirmed_sounds={ticket})


@pytest.mark.parametrize('mutation', ['name','offset','microphone'])
def test_confirmation_is_bound_to_the_bed_and_never_unlocks_a_mic(film, mutation):
    p, sound, track, video = exercise(film)
    with pytest.raises(ConfirmIndependentSound) as error:
        clip_timing_command(p, video, rate=2)
    if mutation == 'offset':
        sound.timeline_in_ms += 10
        sound.timeline_out_ms += 10
    else:
        track.name = '麦克风' if mutation == 'microphone' else 'new'
    before = film.everything()
    with pytest.raises(ValueError, match='同步') as failure:
        clip_timing_command(p, video, rate=2, confirmed_sounds={error.value.identity})
    assert isinstance(failure.value, ConfirmIndependentSound) == (mutation != 'microphone')
    assert before == film.everything()


def test_a_second_use_of_the_same_asset_needs_its_own_confirmation(film):
    from twobyteasr.timeline.studio_media_pool import add_audio_clip, create_audio_track
    p, first, lane, video = exercise(film)
    other = create_audio_track(p)
    other.name = '另一段'
    second = add_audio_clip(p, other.id, first.asset_id, timeline_in_ms=750, source_in_ms=0, source_out_ms=1800)
    snapshot = film.everything()
    with pytest.raises(ConfirmIndependentSound) as a:
        clip_timing_command(p, video, rate=2)
    with pytest.raises(ConfirmIndependentSound) as b:
        clip_timing_command(p, video, rate=2, confirmed_sounds={a.value.identity})
    assert {a.value.identity[2], b.value.identity[2]} == {first.id, second.id}
    assert film.everything() == snapshot
    kept = deepcopy([first, second])
    film.stack.push(clip_timing_command(p, video, rate=2, confirmed_sounds={a.value.identity, b.value.identity}))
    assert [film.find(clip.id) for clip in kept] == kept
    assert film.main[1].timeline_out_ms == 4000
