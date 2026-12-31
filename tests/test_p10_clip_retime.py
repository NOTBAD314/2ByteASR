"""Studio retime integration tests. Use the real project, selection and command types."""
from copy import deepcopy

import pytest
from tests.test_clip_speed import film

from twobyteasr.timeline.clip_speed import clip_timing_command


def test_caption_motion_returns_to_source_after_quantization_and_reopen(film):
    from twobyteasr.projects.studio_project import load_project, save_project
    from twobyteasr.caption_style.caption_keyframes import shown
    project = film.project
    key = film.main[1].id
    cue = project.cues[2]
    original = {'language_layers': {
        'original': {'keyframes': {'opacity': [[0, .2, 'linear'], [401, .9, 'hold'], [1500, .8, 'linear']]}},
        'translation': {'keyframes': {'position_x': [[0, 0., 'linear'], [991, 32., 'linear']]}}}}
    cue.transform = deepcopy(original)
    before = deepcopy(project.asr_evidence)
    cmd = clip_timing_command(project, [('V1', key)], rate=2)
    assert cue.transform == original
    film.stack.push(cmd)
    current = project.cues[2]
    rows = current.transform['language_layers']
    assert rows['original']['keyframes']['opacity'] == [[0, .2, 'linear'], [200, .9, 'hold'], [750, .8, 'linear']]
    assert rows['translation']['keyframes']['position_x'][1][0] == 496
    assert shown(current, 'original', {}, 4200)['opacity'] == pytest.approx(.9)
    assert project.asr_evidence == before
    film.stack.undo()
    assert project.cues[2].transform == original
    film.stack.redo()
    reopened = load_project(save_project(project, film.folder/'keys.2byteproj'))
    clip_timing_command(reopened, [('V1', key)], rate=1).redo()
    assert reopened.cues[2].transform == original


def test_caption_motion_key_collision_rejects_entire_batch(film):
    project = film.project
    project.cues[0].transform = {'language_layers': {'original': {'keyframes': {
        'opacity': [[100, .2, 'linear'], [101, .9, 'hold']]}}}}
    before = film.everything(), film.stack.index()
    with pytest.raises(ValueError, match='重合'):
        clip_timing_command(project, [('V1', c.id) for c in film.main], rate=4)
    assert (film.everything(), film.stack.index()) == before


@pytest.mark.parametrize('ripple', [True, False])
def test_confirmed_independent_lane_gain_keys_retime_but_duck_uses_picture(film, ripple):
    key = film.put('音乐.mp3', 200, 4200, 'voice')
    after = film.put('音乐.mp3', 5000, 6000, 'voice')
    p = film.project
    lane = next(t for t in p.audio_tracks if t.name == 'voice')
    duck = [[930, -2., 'hold'], [1077, -1., 'linear']]
    bank = {lane.id: {'manual': [[400, 0., 'linear'], [800, -6., 'hold'], [5100, -2., 'linear']],
                      'duck': deepcopy(duck)}}
    p.studio_state['audio_keyframes'] = deepcopy(bank)
    video = deepcopy(p.video_tracks)
    film.stack.push(clip_timing_command(p, [(lane.id, key)], rate=2, ripple=ripple, follow_envelopes=True))
    row = p.studio_state['audio_keyframes'][lane.id]
    assert row['duck'] == duck
    assert [300, 0., 'linear'] in row['manual']
    assert [500, -6., 'hold'] in row['manual']
    assert [3100 if ripple else 5100, -2., 'linear'] in row['manual']
    assert film.find(after).timeline_in_ms == (3000 if ripple else 5000)
    assert p.video_tracks == video
    film.stack.undo()
    assert p.studio_state['audio_keyframes'] == bank
    assert film.when(key) == (200, 4200)


def test_ambiguous_manual_envelope_at_cut_refuses_without_changing_clips(film):
    key = film.put('音乐.mp3', 0, 4000, 'music')
    film.put('音乐.mp3', 4000, 6000, 'music')
    p = film.project
    lane = next(t for t in p.audio_tracks if t.name == 'music')
    p.studio_state['audio_keyframes'] = {lane.id: {'manual': [[4000, -3., 'linear']]}}
    before = film.everything()
    with pytest.raises(ValueError, match='包络'):
        clip_timing_command(p, [(lane.id, key)], rate=2, ripple=False, follow_envelopes=True)
    assert film.everything() == before


@pytest.mark.parametrize('speed,monitor', [(8, 1.5), (.125, .5), (1.5, .75)])
def test_transport_times_clip_speed_does_not_change_edited_natural_pitch(speed, monitor):
    from twobyteasr.playback.audio_engine import build_audio_decode_command, build_audio_mix_command
    from twobyteasr.playback.clip_pitch import KEY
    fx = {KEY: {'mode': 'natural', 'formant': False, 'cents': 0}}
    one = build_audio_decode_command('ffmpeg', 'input.wav', source_ms=0, rate=speed * monitor,
                                     transport_rate=monitor, effects=fx)
    row = dict(clip_id='a', source_ms=0, source_path='input.wav', playback_rate=speed, effects=fx)
    mix = build_audio_mix_command('ffmpeg', [row, dict(row, clip_id='b')], transport_rate=monitor)
    assert f'asetrate={int(48000*speed)}' in one[one.index('-af')+1]
    assert f'asetrate={int(48000*speed)}' in mix[mix.index('-filter_complex')+1]


def test_real_search_destinations_and_preview_transport_are_different(film):
    from twobyteasr.app.feature_search import entries, search
    from twobyteasr.studio.palette_places import PLACES
    from twobyteasr.studio.palette_aliases import aliases
    assert len([x for x in PLACES if x.id == 'clip_retime']) == 1
    for text in ('片段变速', '片段變速', '变调', '半音', '音分', '音高', '目标时长', 'retime'):
        assert search(entries(object()), text)[0].key == 'clip_retime'
        assert text.lower() in {word.lower() for word in aliases('place:clip_retime')}
