from types import SimpleNamespace
import wave

import numpy as np
import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import (
    StudioCue, StudioMedia, SubtitleProject, AudioTrack, AudioClip, MediaAsset, save_project, load_project)
from twobyteasr.studio import highlight_story as story
from twobyteasr.studio import highlight_mix as mix
from twobyteasr.timeline.studio_edit_sequence import sequence_of, HighlightCandidate
from twobyteasr.timeline.studio_edit_commands import generate_edit_command
from twobyteasr.timeline.audio_keyframes import track_curve
from twobyteasr.playback.audio_ducking import DuckingSettings


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


def recording():
    p = SubtitleProject(media=StudioMedia(path='fixture.mp4', duration_ms=90000), cues=[
        StudioCue(str(i), i*2000, i*2000+1700, t) for i,t in enumerate(
            ['前面有陷阱', '結果掉下去了', '讀取存檔', '又來到陷阱旁', '繞過去就行'])])
    p.validate()
    return p


def test_story(app, tmp_path):
    p = recording()
    view = story.source_project(p)
    cuts = story.text_cuts(view, [4, 0, 1, 3, 3])
    assert [c.clip_range for c in cuts] == [(0, 3700), (6000, 9700)]
    assert sequence_of(p).is_identity()
    seq = sequence_of(p)
    seq.clip_candidates = cuts+[HighlightCandidate('x', '陷阱', 100, 500, status='ignored')]
    assert len(story.shortlist(p, 7400, '陷阱')) == 2
    assert len(story.shortlist(p, 4000, '陷阱')) == 1
    with pytest.raises(ValueError):
        story.shortlist(p, 3699)
    with pytest.raises(ValueError):
        story.shortlist(p, 8000, '不存在')
    stack = QUndoStack()
    stack.push(generate_edit_command(p, candidates=cuts))
    assert stack.count() == 1
    assert [(s.source_in_ms, s.source_out_ms) for s in sequence_of(p).segments] == [(0,3700),(6000,9700)]
    save_project(p, tmp_path/'edit.2byteproj')
    assert len(sequence_of(load_project(tmp_path/'edit.2byteproj')).segments) == 2
    print('editable', tmp_path/'edit.2byteproj')
    stack.undo()
    assert sequence_of(p).is_identity() and len(p.cues)==5
    stack.redo()
    assert len(sequence_of(p).segments)==2


@pytest.mark.parametrize('sign', [1, -1])
def test_audio_route(app, tmp_path, sign):
    from twobyteasr.media.vocal_studio_bridge import JobControl
    from twobyteasr.media.vocal_separation_service import render_lane
    from twobyteasr.playback.audio_graph import capture_audio_graph
    from twobyteasr.timeline.audio_keyframes import replace_curve_command, GainCurve, Keyframe

    def write(path, pcm):
        with wave.open(str(path), 'wb') as stream:
            stream.setparams((2, 2, 16000, 0, 'NONE', 'not compressed'))
            stream.writeframes((pcm.clip(-1,1)*32767).astype('<i2').tobytes())

    t = np.arange(32000)/16000
    voice = (.06*np.sin(2*np.pi*270*t))*((t>=.4)&(t<1.2))
    voice[12000:12020] = sign*.8
    bed = .52*np.sin(2*np.pi*85*t)
    for name, x in [('v', voice), ('b', bed)]:
        write(tmp_path/(name+'.wav'), np.column_stack([x,x]))
    p = SubtitleProject(media=StudioMedia(path=str(tmp_path/'v.wav'), duration_ms=2000))
    p.validate()
    p.video_tracks[0].locked = sequence_of(p).video_track_locked = False
    p.audio_tracks[0].locked = False
    p.media_pool.append(MediaAsset('bed', str(tmp_path/'b.wav'), duration_ms=2000,
                                   audio_metadata={'has_audio': True}))
    p.audio_tracks.append(AudioTrack('BGM','背景',[AudioClip('b','bed',0,2000,0,2000)]))
    p.studio_state['audio_master_mode'] = 'mix_all'
    manual = GainCurve((Keyframe(0, -1.),))
    replace_curve_command(p, 'BGM', 'manual', manual).redo()

    def render(tag):
        work = tmp_path/tag
        work.mkdir()
        layers = capture_audio_graph(p)['segments']
        path, _ = render_lane(layers, 0, 2000, work, JobControl(timeout=15), dialogue=True)
        out = np.fromfile(path, '<f4').reshape(-1, 2)
        write(tmp_path/(tag+'.wav'), out)
        return out

    before = render('before')
    stack = QUndoStack()
    def job(op, success):
        success(op(JobControl(timeout=20)))
    dialog = SimpleNamespace(project=p, page=SimpleNamespace(undo_stack=stack, project=p),
        duration=lambda:2000, dialogue=SimpleNamespace(currentData=lambda:'A1'),
        target=SimpleNamespace(currentData=lambda:'BGM'), start_job=job, say=print,
        kind=SimpleNamespace(setCurrentIndex=lambda i:None,findData=lambda s:1),
        smart_mix=SimpleNamespace(setText=lambda s:None), reload_editor=lambda:None)
    mix.start(dialog, DuckingSettings(), tmp_path)
    after = render('after')
    curve = track_curve(p, 'BGM', 'duck')
    print('peaks', np.max(abs(before)), np.max(abs(after)), 'duck', curve.at(600)-curve.at(0),
          'voice gain',track_curve(p,'A1','duck').at(0), 'output',tmp_path)
    assert curve.at(600)-curve.at(0) == pytest.approx(-14)
    assert curve.at(1900) == pytest.approx(curve.at(0))
    assert np.max(abs(after)) <= 10**(-1.5/20)+.0001
    if sign < 0:  # constructive addition is the overload case
        assert np.max(abs(before)) > 1 and np.max(abs(before)) > np.max(abs(after))
    else:  # cancellation in the dry mix is not a peak limiter
        assert np.max(abs(before)) < .6
    assert track_curve(p,'A1','duck').at(0)==pytest.approx(6.)
    assert curve.at(750) < curve.at(600) and curve.at(900)==curve.at(600)
    assert stack.count()==1 and track_curve(p, 'BGM')==manual
    stack.undo()
    assert np.array_equal(render('undo'), before)
    stack.redo()
    assert track_curve(p,'BGM','duck')==curve
    mix.start(dialog, DuckingSettings(), tmp_path)
    assert not track_curve(p,'A1','duck').points and not track_curve(p,'BGM','duck').points
    assert track_curve(p,'BGM')==manual
    stack.undo()
    assert track_curve(p,'BGM','duck')==curve
    assert mix.current(dialog.page, p)
    stack.redo()
    assert not mix.current(dialog.page, p)


def test_reject_conflicts(app):
    p = recording()
    p.audio_tracks[0].locked = True
    stack = QUndoStack()
    with pytest.raises(ValueError):
        mix.commit(p, stack, {'A1':mix.GainCurve((mix.Keyframe(0,-5.),))})
    assert not stack.count()
    with pytest.raises(ValueError):
        mix.measure(np.array([np.nan], dtype='f'), 16000, DuckingSettings(), True)


def test_cached_waveform():
    from twobyteasr.studio.highlight_signals import read_peaks, waveform_snapshot, bursts
    from twobyteasr.playback.waveform_cache import WaveformCache
    from collections import OrderedDict
    p = recording()
    cache = WaveformCache.__new__(WaveformCache)
    cache.metadata = SimpleNamespace(source_path=p.media.path, incomplete=False, audio_stream=0,
        sample_timeline_origin_ms=250, levels=[SimpleNamespace(milliseconds_per_frame=100.,
            frames=900, file='data')])
    cache._maps = {'data': np.zeros((900, 2))}
    cache._maps['data'][30:36, 0] = -.9
    cache._tiles = OrderedDict()
    cache.stats = dict(points=0, misses=0, hits=0)
    snap = waveform_snapshot(cache)
    snap._maps = cache._maps.copy()
    peaks, error = read_peaks(snap, p, lambda *a:None)
    assert not error and bursts(peaks)==[3250] and not cache._tiles
    cache.metadata.incomplete = True
    assert not read_peaks(cache, p, lambda *a:None)[0]
