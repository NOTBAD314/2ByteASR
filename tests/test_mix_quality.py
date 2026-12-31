"""Positive and negative controls for mix risks and speaker attribution."""
import numpy as np
import pytest

from twobyteasr.studio.mix_quality import diagnose, spans, suggest_role
from twobyteasr.studio.mix_quality_scan import Measurement, Snapshot, integrated, summarize
from twobyteasr.projects.studio_project import AudioTrack, StudioMedia, SubtitleProject


def tone(ms=4000, amp=.1, freq=240):
    t = np.arange(ms*48) / 48000
    x = np.sin(2*np.pi*freq*t) * amp
    return np.column_stack([x, x]).astype('f')


def report(roles, *, speech=(), cuts=(), protected=None, **tracks):
    mix = sum(tracks.values())
    duration = len(mix)//48
    snap = Snapshot('test', duration, (), {}, {key: key for key in tracks}, protected or {}, speech, cuts)
    data = summarize(mix, 0, len(mix), bus=True)
    channels = {key: summarize(v, 0, len(v)) for key, v in tracks.items()}
    measured = Measurement(snap, data, channels, integrated(data.weighted),
                           float(20*np.log10(max(data.tp.max(), .00001))), {}, ())
    return diagnose(measured, roles)


def test_clean_control_and_unassigned_lane():
    plain = report({}, main=tone())
    assert plain.notices and not plain.risks and not plain.speakers and plain.margin_db is None
    assert plain.roles == {'main': 'other'}
    p = SubtitleProject(media=StudioMedia(path='fixture.wav', duration_ms=2500))
    for name, role in [('旁白', 'voice'), ('BGM', 'music'), ('游戏', 'game'), ('音效', 'effect'), ('原声', 'other')]:
        assert suggest_role(p, AudioTrack('track', name)) == role
    clean = report({'guest':'voice', 'music':'music'}, guest=tone(amp=.15), music=tone(amp=.025, freq=515))
    assert not clean.risks and clean.margin_db > 14


def test_bed_speaker_and_cut():
    roles = dict(voice='voice', bgm='music', fx='effect', game='game')
    chat = tone(5000, .025)
    chat[120000:] *= 16
    example = report(roles, speech=((0,2500,'林'), (2500,5000,'安')), cuts=(('voice',2500),),
                     voice=chat, bgm=tone(5000,.12,113), game=tone(5000,.06,91), fx=tone(5000,.02,661))
    risk = {r.kind:r for r in example.risks}
    assert {'mask','speaker_low','speaker_high','cut'} <= risk.keys()
    assert risk['mask'].start == 0 and risk['mask'].end == 2500
    assert set(risk['mask'].lanes) == set(roles)
    assert risk['cut'].start < 2500 < risk['cut'].end
    assert '林' in risk['speaker_low'].title and '安' in risk['speaker_high'].title
    assert all(r.reason and r.advice and r.lanes and 0 <= r.start < r.end <= 5000 for r in example.risks)


def test_short_effect_never_triggers_prolonged_mask_or_false_speaker():
    effect = np.zeros((192000,2), dtype='f')
    effect[96000:98400] = tone(50, .64)
    result = report(dict(a='voice', b='effect'), a=tone(amp=.12), b=effect)
    assert 'mask' not in {r.kind for r in result.risks}
    assert len(result.speakers)==1


def test_overlapping_turns_excluded_and_isolated_lanes_not_relabeled_from_subtitles():
    speech = ((0,2600,'左'),(1400,4000,'右'))
    single = report(dict(both='voice'), speech=speech, both=tone())
    assert [s.spans for s in single.speakers] == [((0,1400),), ((2600,4000),)]
    assert '同时说话' in ' '.join(single.notices)
    double = report(dict(a='voice',b='voice'), speech=speech, a=tone(), b=tone(amp=.02))
    assert {s.name for s in double.speakers} == {'a','b'}
    assert {r.kind for r in double.risks} >= {'speaker_low','speaker_high'}


def test_clipping_pop_burst_silence_and_phase_loss():
    pcm = tone(12000)
    pcm[60000:60004] = 1.
    pcm[96000:105600] *= 7
    pcm[144000:192000, 1] = .0001
    pcm[240000:336000, 1] *= -1
    pcm[384000:552000] = 0
    result = report({}, source=pcm)
    indexed = {r.kind:r for r in result.risks}
    assert {'clip','pop','burst','side','mono','silent'} <= indexed.keys()
    for key, time in dict(clip=1250, pop=1250, burst=2000, side=3350, mono=5400, silent=10200).items():
        assert any(r.kind == key and r.start <= time < r.end for r in result.risks)
    assert indexed['silent'].end-indexed['silent'].start == 3500
    assert 'mono' not in {r.kind for r in result.risks if r.start < 4000}
    assert 'silent' not in {r.kind for r in result.risks if r.start < 8000}


def test_true_peak_only_and_finite_thresholds():
    t = np.arange(96000) / 48000
    x = 1.12*np.sin(2*np.pi*12000*t+np.pi/4)
    result = report({}, source=np.column_stack([x,x]).astype('f'))
    assert {r.kind for r in result.risks} == {'peak'}
    assert result.measured.mix.peak.max() < .8
    with pytest.raises(ValueError):
        diagnose(result.measured, dict(source='typo'))
    assert not list(spans([True,False,True], minimum=3, bridge=1))
    assert list(spans([True,False,True], minimum=2, bridge=1)) == [(0,3)]


def test_voice_cancellation_is_not_hidden_by_a_loud_mono_bed():
    v = tone(amp=.12)
    v[:, 1] *= -1
    r = report({'speech_track':'voice','m':'music'}, speech_track=v, m=tone(amp=.45, freq=300))
    assert any(risk.kind=='mono' and risk.lanes==('speech_track',) for risk in r.risks)


def test_sharp_onset_after_silence_but_not_a_normal_opening():
    quiet = np.zeros((192000,2), dtype='f')
    quiet[96000:100800] = tone(100, .81)
    assert any(r.kind == 'burst' for r in report({}, signal=quiet).risks)
    ordinary = tone(amp=.15)
    ordinary[:96000] = 0
    assert not any(r.kind == 'burst' for r in report({}, signal=ordinary).risks)


def test_switching_tracks_is_a_real_cut_but_a_continuing_bed_is_not():
    from twobyteasr.studio.mix_quality_scan import _cuts
    from twobyteasr.studio.mix_quality_plan import PRESETS, plan
    def row(key, start, end):
        return dict(audio_track_id=key, audio_clip_id=key+'-clip', timeline_in_ms=start,
                    timeline_out_ms=end, audio_envelopes=[])
    rows = [row('a',0,2000),row('b',2000,4000),row('bed',0,2000),row('bed',2000,4000)]
    cuts = tuple(_cuts(rows))
    assert cuts == (('a',2000),('b',2000))
    a,b = tone(amp=.04),tone(amp=.26)
    a[96000:] = 0
    b[:96000] = 0
    r = report(dict(a='voice',b='voice',bed='music'), cuts=cuts, a=a,b=b,bed=tone(amp=.015))
    assert [risk.lanes for risk in r.risks if risk.kind=='cut'] == [('a','b')]
    assert plan(r,PRESETS['访谈']).fades == cuts
    rows[1]['audio_envelopes'] = [dict(role='in', start_ms=2000, end_ms=2050)]
    assert not list(_cuts(rows))


def test_one_short_edge_is_heard_through_a_bed_without_flagging_repeated_fast_slopes():
    event = np.zeros((96000, 2), dtype='f')
    event[48000:48035] = .99999
    voice = tone(2000,.29,424)
    music = tone(2000,.17,131)
    r = report({'v':'voice','m':'music','fx':'effect'}, v=voice, m=music, fx=event)
    edges = [item for item in r.risks if item.kind=='pop']
    assert [(item.start, item.end, item.lanes) for item in edges] == [(1000, 1020, ('fx',))]
    assert any(item.kind=='clip' for item in r.risks)
    # Large consecutive sample differences are normal for a clean, sustained tone.
    steady = report({}, high=tone(2000,.75,9500))
    assert not any(item.kind=='pop' for item in steady.risks)
    # A nonzero first sample is not proof of a click before the file starts.
    offset = report({}, high=np.full((48000,2),.6,dtype='f'))
    assert not any(item.kind=='pop' for item in offset.risks)
