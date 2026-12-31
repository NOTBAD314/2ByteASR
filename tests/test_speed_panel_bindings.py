"""A pending speed draft must not retarget or change other audio components."""
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

from tests.test_clip_speed import film
from tests.test_lead08_edges import commit, reject, sound, state, voices
from twobyteasr.studio.clip_speed_panel import ClipSpeedCard
from twobyteasr.studio.studio_timeline import WaveformTimeline
from twobyteasr.timeline.clip_speed import audio_timing_supported, clip_timing_command
from twobyteasr.timeline.studio_selection import ClipSelection


def effect(film):
    key = sound(film, 0, 420)
    lane = next(t for t in film.project.audio_tracks if any(c.id == key for c in t.clips))
    asset = next(a for a in film.project.media_pool if a.asset_id == film.find(key).asset_id)
    return [(lane.id, key)], asset


@pytest.mark.parametrize('change', ['missing', 'silent', 'lost', 'duplicate', 'unprobed-second'])
def test_invalid_independent_stream(film, change):
    p = film.project
    selection, asset = effect(film)
    clip = film.find(selection[0][1])
    if change == 'missing':
        p.media_pool.remove(asset)
    elif change == 'silent':
        asset.audio_metadata['has_audio'] = False
    else:
        clip.stream_index = 1
        if change != 'unprobed-second':
            asset.audio_metadata['streams'] = [dict(ordinal=0, index=3)]
            if change == 'duplicate':
                asset.audio_metadata['streams'].extend([dict(ordinal=1, index=i) for i in (5, 7)])
    old = state(film)
    assert not audio_timing_supported(p, selection)
    assert state(film) == old
    reject(film, lambda: clip_timing_command(p, selection, rate=2))


@pytest.mark.parametrize('option', [dict(rate=2), dict(pitch_cents=-125), dict(duration_ms=210)])
@pytest.mark.parametrize('change', ['lost', 'silent', 'missing-child', 'deleted-primary', 'pending'])
def test_sound_cannot_rematerialize_other_streams(film, change, option):
    p = film.project
    selection, _ = effect(film)
    primary, _, follower = voices(p)
    metadata = p.media_pool[0].audio_metadata
    if change == 'lost':
        metadata['streams'].pop()
    elif change == 'silent':
        metadata['has_audio'] = False
    elif change == 'missing-child':
        follower.clips.pop()
    elif change == 'deleted-primary':
        p.audio_tracks.remove(primary)
    else:
        metadata.pop('stream_lanes_for')
    reject(film, lambda: clip_timing_command(p, selection, **option))


@pytest.mark.parametrize('change', ['relink', 'fingerprint', 'stream', 'video-lane', 'video-stream', 'video-source'])
def test_pending_draft_is_bound_to_source(film, change):
    p = film.project
    selection, asset = effect(film)
    lanes = voices(p)
    asset.audio_metadata['streams'] = [dict(ordinal=0, index=2)]
    timeline = WaveformTimeline()
    timeline.thumbnail_requests_enabled = False
    timeline.set_project(p)
    choice = (ClipSelection(video_ids={film.main[1].id}) if change.startswith('video')
              else ClipSelection(audio_ids={selection[0][1]}))
    timeline._publish_clip_selection(choice)
    card = ClipSpeedCard(SimpleNamespace(project=p, timeline=timeline, undo_stack=film.stack))
    try:
        card.set_expanded(True)
        card.presets[2.].click()
        assert card.apply_button.isEnabled(), card.status.text()
        if change == 'relink':
            asset.canonical_source = str(film.folder / 'different.wav')
        elif change == 'fingerprint':
            asset.fingerprint = 'replacement'
        elif change == 'stream':
            asset.audio_metadata['streams'][0]['index'] = 5
        elif change == 'video-lane':
            p.audio_tracks.remove(lanes[-1])
        elif change == 'video-stream':
            p.media_pool[0].audio_metadata['streams'][1]['index'] = 9
        else:
            p.media_pool[0].canonical_source = str(film.folder / 'different.mp4')
        old = state(film)
        card.apply_button.click()
        QApplication.processEvents()
        assert state(film) == old
        assert not card.apply_button.isEnabled() and float(card.rate.text()) == 1
    finally:
        card.close()
        timeline.close()


def test_valid_short_sound_after_deliberate_follower_removal(film):
    p = film.project
    selection, asset = effect(film)
    lanes = voices(p)
    p.audio_tracks.remove(lanes[-1])
    asset.audio_metadata['streams'] = [dict(ordinal=0, index=2), dict(ordinal=1, index=5)]
    film.find(selection[0][1]).stream_index = 1
    assert audio_timing_supported(p, selection)
    old = state(film)
    commit(film, lambda: clip_timing_command(p, selection, rate=2))
    assert film.when(selection[0][1]) == (0, 210)
    assert p.media_pool == old[0]
    assert [t for t in p.audio_tracks if t.id != selection[0][0]] == [
        t for t in old[1] if t.id != selection[0][0]]
