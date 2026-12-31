"""Clip pitch follows the audible source instance through ownership changes."""
import pytest
from tests.test_clip_speed import film
from tests.test_clip_speed_panel import setup
from twobyteasr.timeline.clip_speed import clip_timing_command
from twobyteasr.timeline.studio_media_pool import detach_clip_audio, linked_audio_clip
from twobyteasr.playback.audio_graph import capture_audio_graph
from twobyteasr.playback.clip_pitch import KEY
from twobyteasr.exports.audio_export import capture_audio_mix, require_export_timing


def on_air(p, clip_id):
    for asset in p.media_pool:
        asset.offline = False
    graph = capture_audio_graph(p)
    live = next(row for row in graph['segments'] if row['clip_id'] == clip_id)
    file = next(row for row in capture_audio_mix(p) if row['clip_id'] == clip_id)
    require_export_timing(p, graph['segments'], 0, 12000)
    assert file.get(KEY) == live.get(KEY)
    return live.get('effects', {}).get(KEY), file.get(KEY)


def test_a_linked_component_cannot_override_the_audible_owner_on_export(film):
    p = film.project
    video = film.main[0]
    linked = linked_audio_clip(p, 'V1', video.id)
    assert linked
    linked.effects[KEY] = dict(mode='custom', cents=470, formant=False)
    video.effects[KEY] = dict(mode='custom', cents=-225, formant=False)
    preview, render = on_air(p, video.id)
    assert render == preview == video.effects[KEY]
    assert render is not video.effects[KEY]
    del video.effects[KEY]
    assert on_air(p, video.id) == (None, None)


@pytest.mark.parametrize('cents', [-225, 0])
def test_detach_carries_the_effect_heard_before_separation_without_sharing(film, cents):
    from twobyteasr.projects.studio_project import load_project, save_project
    p = film.project
    key = film.main[0].id
    film.stack.push(clip_timing_command(p, [('V1', key)], rate=1.25, pitch_cents=cents, preserve_pitch=bool(cents)))
    fx = dict(film.main[0].effects[KEY])
    detached = []
    film.by_hand(lambda w: detached.append(detach_clip_audio(w, 'V1', key).id))
    own = film.find(detached[0])
    assert own.effects[KEY] == fx and own.effects[KEY] is not film.main[0].effects[KEY]
    assert own.playback_rate == 1.25 and own.timeline_out_ms == 3200
    assert on_air(p, own.id) == (fx, fx)
    film.stack.undo()
    assert linked_audio_clip(p, 'V1', key) and film.main[0].effects[KEY] == fx
    film.stack.redo()
    reopened = load_project(save_project(p, film.folder/'detached.2byteproj'))
    assert on_air(reopened, detached[0]) == (fx, fx)


@pytest.mark.parametrize('mode', ['custom', 'preserve', 'natural'])
def test_nominal_formant_at_zero_shift_never_blocks_normal_output(film, mode):
    key = film.main[0].id
    film.main[0].effects[KEY] = dict(mode=mode, cents=0, formant=True)
    assert on_air(film.project, key)[1] is None


def test_formant_requires_a_real_pitch_change(setup):
    card, page, calls = setup
    card.pitch.setCurrentIndex(card.pitch.findData('custom'))
    card.semitones.setValue(2)
    card.formant.setChecked(True)
    card.semitones.setValue(0)
    assert not card.apply_button.isEnabled() and not card.formant.isEnabled()
    card.presets[1.5].click()
    card.apply_button.click()
    assert calls[-1][1]['formant'] is False
    card.pitch.setCurrentIndex(card.pitch.findData('preserve'))
    assert card.formant.isHidden()


def test_bad_cents_are_not_silently_dropped_as_neutral(film):
    key = film.main[0].id
    film.main[0].effects[KEY] = dict(mode='preserve', cents=35, formant=False)
    with pytest.raises(ValueError, match='custom'):
        on_air(film.project, key)
