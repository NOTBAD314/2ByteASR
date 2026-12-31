"""Decode Studio's MP4, with markers generated locally. Requires no device or paid service."""
from bisect import bisect_right
from fractions import Fraction
from math import ceil
import shutil
import wave

import av
import numpy as np
import pytest

from tests.test_precise_clock import frame_ids, make, stored
from tests.test_precise_delivery import job_for
from twobyteasr.exports.precise_export import inspect_plan
from twobyteasr.exports.studio_render import run_render_job


def _movie_job(source, target, fps, speed, *, mode='auto', start=0):
    length = round(ceil(6*fps)*1000/fps)
    job = job_for(source, target, [(source, 0, 2000), (source, 2000, 4000), (source, 4000, length)], mode)
    boundary = 2000 + round(2000/speed)
    clips = job.video_graph['video_tracks'][0]['clips']
    clips[1].update(playback_rate=float(speed), timeline_out_ms=boundary)
    end = boundary + length - 4000
    clips[2].update(timeline_in_ms=boundary, timeline_out_ms=end)
    job.video_graph.update(fps=float(fps), duration_ms=end, audio_mix=[])
    job.start_seconds = start/1000
    job.duration_seconds = (end-start)/1000
    job.settings.audio_codec = 'none'
    return job


def _visible_at(source, job, fps):
    with av.open(str(source)) as mux:
        times = [f.pts*f.time_base for f in mux.decode(video=0)]
    ids = frame_ids(source)
    clips = job.video_graph['video_tracks'][0]['clips']
    expected = []
    half = Fraction(1, 2)
    for i in range(ceil((Fraction(str(job.duration_seconds))*1000-half)*fps/1000)):
        t = stored(Fraction(str(job.start_seconds))*1000, fps) + 1000*i/fps
        c = next(row for row in clips if row['timeline_in_ms'] <= t+half < row['timeline_out_ms'])
        stamp = stored(c['source_in_ms'], fps) + (t - stored(c['timeline_in_ms'], fps))*Fraction(str(c['playback_rate']))
        expected.append(ids[bisect_right(times, (stamp+Fraction(54, 100))/1000)-1])
    return expected


def _pictures(path):
    with av.open(str(path)) as mux:
        return [b for _, b in sorted((p.pts, bytes(p)) for p in mux.demux(video=0) if p.size)]


@pytest.mark.parametrize('fps,speed,start', [
    (Fraction(60), 2, 133), (Fraction(60), .5, 0), (Fraction(30000, 1001), 1.25, 0),
    (Fraction(24000, 1001), 1.5, 0),
])
def test_local_retime_decodes_the_same_samples_as_full(tmp_path, fps, speed, start):
    src = tmp_path/'numbered.mp4'
    # The input's initial picture QP differs from Studio's CRF 20.
    make(src, fps, options=('-crf', '17'))
    original = _pictures(src)
    ff = shutil.which('ffmpeg')
    for mode in ('auto', 'full'):
        job = _movie_job(src, tmp_path/(mode+'.mp4'), fps, speed, mode=mode, start=start)
        expected = _visible_at(src, job, fps)
        output = run_render_job(ff, job)
        assert frame_ids(output) == expected
        with av.open(str(output)) as m:
            assert not m.streams.audio
            assert [f.pts*f.time_base*fps for f in m.decode(video=0)] == list(range(len(expected)))
        if mode == 'auto':
            stats = job.completion_metadata['packet_export']
            assert stats['strategy'] == 'SMART_RENDER'
            assert inspect_plan(ff, job, job.video_graph)['encoded_frames'] == stats['encoded_frames']
            assert 0 < stats['encoded_frames'] < len(expected)
            packets = _pictures(output)
            equal = sum(p == original[i] for p, i in zip(packets, expected))
            assert equal == stats['copied_packets'] == len(expected) - stats['encoded_frames']
            begin = stored(start, fps) + Fraction(1, 2)
            assert stats['retimed_ranges'] == [(ceil((2000-begin)*fps/1000),
                                                ceil((2000+round(2000/speed)-begin)*fps/1000), speed)]
        else:
            assert not job.completion_metadata.get('packet_export')


def test_vfr_holds_visible_predecessor_and_never_claims_copy(tmp_path):
    fps = Fraction(30)
    source = tmp_path/'irregular.mp4'
    make(source, fps, options=('-vf', r'select=not(eq(mod(n\,5)\,2)),setsar=1,format=yuv420p',
                               '-fps_mode', 'passthrough'))
    job = _movie_job(source, tmp_path/'out.mp4', fps, 1.5)
    result = run_render_job(shutil.which('ffmpeg'), job)
    assert not job.completion_metadata.get('packet_export')
    assert frame_ids(result) == _visible_at(source, job, fps)


def test_retime_rejects_unmodified_stream_requests(tmp_path):
    source = tmp_path/'source.mp4'
    make(source, Fraction(60))
    for lossless in (True, False):
        target = tmp_path/'blocked.mp4'
        job = _movie_job(source, target, Fraction(60), 2, mode='lossless' if lossless else 'auto')
        job.export_context['preserve_audio_streams'] = not lossless
        with pytest.raises(ValueError, match='无损|独立'):
            run_render_job(shutil.which('ffmpeg'), job)
        assert not target.exists()


def _sine(path, hz, peaks):
    t = np.arange(4*48000)/48000
    amp = np.full(t.shape, 2200.)
    for sec in peaks:
        i = round(sec*48000)
        amp[i-1440:i+1440] += 11000*np.hanning(2880)
    with wave.open(str(path), 'wb') as w:
        w.setparams((1, 2, 48000, 0, 'NONE', 'PCM'))
        w.writeframes((amp*np.sin(2*np.pi*hz*t)).astype('<i2').tobytes())


def test_streamed_mix_is_clip_local_and_sample_bounded(tmp_path):
    from PySide6.QtWidgets import QApplication
    from twobyteasr.exports.export_request import ExportRequest
    from twobyteasr.exports.export_timeline import export_project_snapshot
    from twobyteasr.exports.studio_render import RenderSettings
    from twobyteasr.exports.smart_render import render_studio_job
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
    from twobyteasr.timeline.clip_speed import clip_timing_command
    from twobyteasr.timeline.studio_clip_edit import clip_edit_command
    from twobyteasr.timeline.studio_media_pool import add_audio_clip, add_media_asset, create_audio_track

    app = QApplication.instance() or QApplication([])
    src = tmp_path/'silent.mp4'
    make(src, Fraction(60), options=('-crf', '17'))
    project = SubtitleProject(StudioMedia(str(src), duration_ms=6000, width=320, height=180))
    project.validate()
    project.media_pool[0].video_metadata.update(fps=60, has_video=True, width=320, height=180)
    project.media_pool[0].audio_metadata.update(has_audio=False)
    for t in (2000, 4000):
        clip = project.video_tracks[0].clips[-1]
        clip_edit_command(project, 'V1', 'split', clip_id=clip.id, time_ms=t).redo()
    clip_timing_command(project, [('V1', project.video_tracks[0].clips[1].id)], rate=2).redo()
    for hz, marks in [(250, [.52, 3.12]), (1000, [.4, 1.6])]:
        path = tmp_path/f'{hz}.wav'
        _sine(path, hz, marks)
        asset = add_media_asset(project, path, duration_ms=4000, materialize_audio=False,
                                video_metadata={'has_video': False},
                                audio_metadata={'has_audio': True, 'channels': 1, 'sample_rate': 48000})
        track = create_audio_track(project)
        clip = add_audio_clip(project, track.id, asset.asset_id, timeline_in_ms=0)
        if hz == 1000:
            clip_timing_command(project, [(track.id, clip.id)], rate=2, pitch_cents=-225).redo()
    job = ExportRequest(export_project_snapshot(project), tmp_path/'mixed.mp4', RenderSettings(encoder='libx264'),
                        0., 5., 5., 'auto', False, False, 1, '', 'auto').build()
    result = render_studio_job(shutil.which('ffmpeg'), job, run_render_job, advanced=False)
    stats = job.completion_metadata['packet_export']
    assert stats['encoded_frames'] == 60 and stats['copied_packets'] == 240
    assert stats['streamed_video'] and stats['audio'] == 'mix'
    with av.open(str(result)) as movie:
        audio = movie.streams.audio[0]
        assert audio.rate == 48000 and audio.start_time == 0
        assert audio.duration*audio.time_base == 5
        pcm = np.concatenate([f.to_ndarray()[0] for f in movie.decode(audio=0)])[:240000]
    assert len(pcm) == 240000
    spec = np.abs(np.fft.rfft(pcm[4800:52800]*np.hanning(48000)))
    assert abs(np.argmax(spec[200:300])+200-250) <= 1
    assert abs(np.argmax(spec[800:1100])+800-1000*2**(-225/1200)) < 1
    assert min(spec[250], spec[878]) > 100
    assert max(abs(pcm[4*48000+2048:])) < .005
    # Voice is over at 2 s. The original BGM pulse still belongs at 3.12 s.
    assert abs(np.argmax(abs(pcm[3*48000:]))/48-120) < 4
    app.processEvents()


def test_burn_and_ass_change_words_on_the_preview_frame(tmp_path):
    from PySide6.QtWidgets import QApplication
    from twobyteasr.caption_style.motion_application import motion_command
    from twobyteasr.caption_style.word_animation import build_word_animation, word_state
    from twobyteasr.exports.export_request import ExportRequest
    from twobyteasr.exports.export_timeline import export_project_snapshot
    from twobyteasr.exports.studio_render import RenderSettings
    from twobyteasr.exports.studio_subtitle_export import SubtitleExportOptions, export_subtitle_artifacts
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject, StudioCue
    from twobyteasr.timeline.clip_speed import clip_timing_command

    app = QApplication.instance() or QApplication([])
    src = tmp_path/'words.mp4'
    make(src, Fraction(60), options=('-vf', 'drawbox=x=0:y=90:w=320:h=90:color=black:t=fill,setsar=1,format=yuv420p'))
    cue = StudioCue('cue', 800, 2800, '甲乙', evidence_refs=['original'])
    project = SubtitleProject(StudioMedia(str(src), duration_ms=6000, width=320, height=180),
                              cues=[cue], asr_evidence={'original': {'words': [
                                  dict(text='甲', start_ms=800, end_ms=1800),
                                  dict(text='乙', start_ms=1800, end_ms=2800)]}})
    project.validate()
    project.media_pool[0].video_metadata.update(fps=60, has_video=True, width=320, height=180)
    project.media_pool[0].audio_metadata.update(has_audio=False)
    motion_command(project, ['cue'], words={'type': 'word_reveal'}).redo()
    clip_timing_command(project, [('V1', project.video_tracks[0].clips[0].id)], rate=2).redo()
    cue = project.cues[0]
    assert (cue.start_ms, cue.end_ms) == (400, 1400)
    plan = build_word_animation(project, cue)
    assert word_state(plan, 499) == (2, 0) and word_state(plan, 500) == (2, 2)
    export_subtitle_artifacts(project, tmp_path, 'timing', SubtitleExportOptions(frozenset({'srt', 'ass'})))
    assert '00:00:00,400 --> 00:00:01,400' in (tmp_path/'timing.srt').read_text('utf-8-sig')
    job = ExportRequest(export_project_snapshot(project), tmp_path/'words-out.mp4',
                        RenderSettings(encoder='libx264', audio_codec='none'), 0., 3., 3.,
                        'auto', False, False, 1, '', 'auto').build()
    path = run_render_job(shutil.which('ffmpeg'), job)
    with av.open(str(path)) as movie:
        right = [int((f.to_ndarray(format='gray')[100:, 160:] > 132).sum()) for f in movie.decode(video=0)]
    assert right[53] < 7 < right[54] and right[83] > 7 > right[84]
    assert r'\t(499,500,\alpha&H00&)' in (tmp_path/'timing.ass').read_text('utf-8-sig')
    assert build_word_animation(project, cue) == plan
    app.processEvents()


def test_razor_cuts_do_not_fragment_the_unchanged_gops(tmp_path):
    src = tmp_path/'several-cuts.mp4'
    fps = Fraction(60)
    make(src, fps)
    job = _movie_job(src, tmp_path/'continuous.mp4', fps, 2)
    rows = job.video_graph['video_tracks'][0]['clips']
    clips = []
    for row in rows:
        if row['playback_rate'] != 1:
            clips.append(row)
            continue
        for a,b in zip([0,390,790,1180,1570], [390,790,1180,1570,2000]):
            clips.append(dict(row, id=f'razor-{len(clips)}',
                              timeline_in_ms=row['timeline_in_ms']+a,
                              timeline_out_ms=row['timeline_in_ms']+b,
                              source_in_ms=row['source_in_ms']+a, source_out_ms=row['source_in_ms']+b))
    rows[:] = clips
    target = run_render_job(shutil.which('ffmpeg'), job)
    assert frame_ids(target) == _visible_at(src, job, fps)
    packet = job.completion_metadata['packet_export']
    assert packet['copied_packets'] == 240 and packet['encoded_frames'] == 60
    assert packet['seam_frames'] == [0,120,180]


def test_adjacent_edits_keep_jumps_repeats_and_different_sources():
    from twobyteasr.exports.precise_clock import quantize_edits
    parts = [('a', 0, .5), ('a', 1, 1.5), ('a', 1, 1.5), ('b', 1.5, 2),
             ('b', 2, 3), ('b', 3, 3.5)]
    timing = [(Fraction(1, 2), Fraction(2 if i == 4 else 1)) for i in range(len(parts))]
    actual, retimes = quantize_edits(parts, Fraction(60), timing=timing)
    assert actual[:4] == parts[:4] and actual[-1] == parts[-1]
    assert list(retimes) == [4] and retimes[4].count == 30


def test_off_grid_range_does_not_reuse_zero_based_ass_phase(tmp_path):
    from PySide6.QtWidgets import QApplication
    from twobyteasr.exports.export_request import ExportRequest
    from twobyteasr.exports.export_timeline import export_project_snapshot
    from twobyteasr.exports.studio_render import RenderSettings
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject, StudioCue
    from twobyteasr.timeline.clip_speed import clip_timing_command
    from twobyteasr.timeline.studio_clip_edit import clip_edit_command

    app = QApplication.instance() or QApplication([])
    src = tmp_path/'ntsc.mp4'
    fps = Fraction(30000, 1001)
    make(src, fps, options=('-vf', 'drawbox=x=0:y=90:w=320:h=90:color=black:t=fill,setsar=1,format=yuv420p'))
    project = SubtitleProject(StudioMedia(str(src), duration_ms=6006, width=320, height=180),
                              cues=[StudioCue('range', 2400, 3400, 'AB')])
    project.validate()
    project.media_pool[0].video_metadata.update(fps=float(fps), has_video=True, width=320, height=180)
    project.media_pool[0].audio_metadata.update(has_audio=False)
    for t in (2000, 4000):
        clip = project.video_tracks[0].clips[-1]
        clip_edit_command(project, 'V1', 'split', clip_id=clip.id, time_ms=t).redo()
    clip_timing_command(project, [('V1', project.video_tracks[0].clips[1].id)], rate=1.25).redo()
    assert (project.cues[0].start_ms, project.cues[0].end_ms) == (2320, 3120)
    view = export_project_snapshot(project, start_ms=22, end_ms=4022)
    job = ExportRequest(view, tmp_path/'excerpt.mp4', RenderSettings(encoder='libx264', audio_codec='none'),
                        .022, 4., 4., 'auto', False, False, 1, '', 'auto').build()
    path = run_render_job(shutil.which('ffmpeg'), job)
    with av.open(str(path)) as mux:
        seen = [i for i,f in enumerate(mux.decode(video=0)) if (f.to_ndarray(format='gray')[100:] > 132).sum() > 7]
    # 22 + 69*1001/30 = 2324.3 ms, before the zero-based ASS header at 2330.
    assert seen == [i for i in range(120) if 2320 <= 22+i*1000/fps < 3120]
    app.processEvents()
