"""Decoded equivalence on the real exporter, with independent full-render scopes."""
from __future__ import annotations

from copy import deepcopy
from fractions import Fraction
from hashlib import sha256
import json
import os
from pathlib import Path
import time

import av
import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.exports.export_checkpoints import pending_summary, segment_root
from twobyteasr.exports.smart_render import render_studio_job
from twobyteasr.exports.studio_export_ui import _StudioExportRequest
from twobyteasr.exports.studio_render import RenderSettings, run_render_job
from twobyteasr.projects.studio_project import (AudioClip, AudioTrack, MediaAsset, StudioCue,
    StudioMedia, SubtitleProject, VideoClip, save_project)
from twobyteasr.system.platform_media import ffmpeg_tool
from twobyteasr.system.processes import run_hidden_subprocess
from twobyteasr.timeline.studio_edit_sequence import sequence_of
from twobyteasr.timeline.studio_media_pool import sync_linked_av_contract
from twobyteasr.timeline.studio_transitions import set_transition


def _generate(args):
    run_hidden_subprocess([str(ffmpeg_tool()), '-v', 'error', '-nostdin', *args],
                          purpose='recovery fixture', timeout=25, capture_output=True, check=True)


def make_request(folder, case):
    asset = folder / 'recording.mp4'
    # A clean band for measuring the animated red subtitle against the native clock.
    filters = ['drawbox=x=0:y=40:w=320:h=140:c=0x204080:t=fill']
    filters.append('drawbox=x=0:y=0:w=320:h=40:c=black:t=fill')
    for bit in range(9):
        filters.append(f"drawbox=x={bit*32}:y=0:w=28:h=36:c=white:t=fill:enable='bitand(n,{2**bit})'")
    if case == 'vfr-mix':
        filters.append("select='if(lt(t,2),not(mod(n,2)),not(mod(n,3)))'")
    _generate(['-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=60:d=6',
               '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000:duration=6',
               '-vf', ','.join(filters), '-fps_mode:v', 'vfr', '-c:v', 'libx264', '-g', '59',
               '-bf', '3', '-threads', '2', '-c:a', 'aac', str(asset)])
    media = StudioMedia(str(asset), duration_ms=6000, width=320, height=180)
    p = SubtitleProject(media, cues=[StudioCue('fade', 2700, 3700, 'SEAM'),
                                    StudioCue('tail', 5200, 5800, 'TAIL')])
    p.validate()
    p.styles[0].primary_color = '#FF0000'
    p.styles[0].bold = True
    p.styles[0].font_size = 112
    clip = p.media_pool[0]
    clip.video_metadata.update(width=320, height=180, has_video=True, fps=60.)
    clip.offline = False
    seq = sequence_of(p)
    seq.video_track_locked = p.video_tracks[0].locked = False
    if case == 'vfr-mix':
        with av.open(str(asset)) as src:
            times = [f.pts*f.time_base for f in src.decode(video=0)]
        assert len(set(np.diff(times))) > 1
        p.video_tracks[0].clips = [
            VideoClip('half', clip.asset_id, 0, 1000, 0, 2000, .5),
            VideoClip('double', clip.asset_id, 1000, 5000, 2000, 4000, 2.),
            VideoClip('last', clip.asset_id, 3500, 5500, 4000, 6000)]
        sync_linked_av_contract(p)
        music = folder / 'music.wav'
        _generate(['-f', 'lavfi', '-i', 'sine=frequency=883:duration=6', str(music)])
        p.media_pool.append(MediaAsset('music', str(music), duration_ms=6000,
                            audio_metadata={'sample_rate': 44100, 'has_audio': True},
                            video_metadata={'has_video': False}))
        p.audio_tracks.append(AudioTrack('a2', 'BGM', [
            AudioClip('bgm', 'music', 0, 6000, 0, 6000, gain_db=-6)]))
        assert {c.playback_rate for c in p.video_tracks[0].clips} == {.5, 1., 2.}
    if case == 'push':
        p.video_tracks[0].clips = [VideoClip('a', clip.asset_id, 0, 3000, 0, 3000),
                                   VideoClip('b', clip.asset_id, 3000, 6000, 3000, 6000)]
        sync_linked_av_contract(p)
        set_transition(p, 'video', p.video_tracks[0].id, 'a', 'b', duration_ms=800,
                       look=dict(id='push', direction='left'))
    path = save_project(p, folder/'recording.2byteproj')
    gop, b = {'vfr-mix': (30, 3), 'push': (45, 0), 'fractional': (50, 2),
              'nvenc': (60, 3), 'fault': (36, 2)}[case]
    fps = 30000/1001 if case == 'fractional' else 30
    settings = RenderSettings(encoder='libx264', quality=18, gop=gop, b_frames=b, fps=fps,
                              width=320, height=180, audio_codec='aac', incremental=True)
    if case == 'nvenc':
        settings.encoder, settings.preset, settings.quality_mode = 'h264_nvenc', 'p4', 'cq'
    if case == 'fractional':
        settings.container = 'mov'
    target = folder / ('output.' + settings.container)
    request = _StudioExportRequest(p, target, settings, 0., 6., 6., 'full', False, True, 1,
                                   str(path), settings.encoder)
    job = request.build()
    assert not request.advanced
    text = Path(job.ass_path)
    ass = text.read_text('utf-8-sig')
    assert 'SEAM' in ass
    text.write_text(ass.replace('SEAM', r'{\fad(600,150)}SEAM'), encoding='utf-8-sig')
    job.export_context['ass_sha256'] = sha256(text.read_bytes()).hexdigest()
    return job


def perform(job, *, stop_at=0, observe=None):
    start = time.perf_counter()
    commands, commits, copies, enc_times = [], [], [], {}
    audio = []
    def trace(name, data):
        if name == 'parallel_video_command':
            cmd = data['command']
            assert cmd[cmd.index('-bf')+1] == str(job.settings.b_frames)
            assert cmd[cmd.index('-g')+1] == str(job.settings.gop)
            if cmd[cmd.index('-c:v')+1] == 'libx264':
                assert cmd.count('-x264-params') == 1
                assert cmd[cmd.index('-x264-params')+1] == 'cpu-independent=1'
                assert cmd[cmd.index('-crf')+1] == str(job.settings.quality)
            else:
                assert '-x264-params' not in cmd
            commands.append(data['segment'])
            enc_times[data['segment']] = time.perf_counter()
        if name == 'parallel_audio_command':
            audio.append(name)
        if name == 'delta_packet_copy':
            copies.append(data['segment'])
        if name == 'segment_committed':
            commits.append(data['segment'])
            if data['segment'] in commands:
                enc_times[data['segment']] = time.perf_counter() - enc_times[data['segment']]
            if observe:
                observe(data)
            if len(commits) == stop_at:
                raise InterruptedError('injected encoder stop')
    try:
        render_studio_job(ffmpeg_tool(), job, run_render_job, trace=trace)
    except InterruptedError as exc:
        assert stop_at and 'injected' in str(exc)
    else:
        assert not stop_at, job.completion_metadata.get('delta')
    result = dict(wall_s=time.perf_counter()-start, commands=commands, commits=commits, copies=copies,
                  audio_commands=len(audio), encode_and_check_s=sum(enc_times.values()),
                  delta=job.completion_metadata.get('delta'))
    print('attempt', result, flush=True)
    return result


def decoded(path):
    stamps, hashes, red, ids = [], [], [], []
    with av.open(str(path)) as mux:
        duration = mux.duration
        stream = mux.streams.video[0]
        for frame in mux.decode(video=0):
            stamps.append(frame.pts*frame.time_base)
            pixels = frame.to_ndarray()
            hashes.append(sha256(pixels.tobytes()).hexdigest())
            ids.append(sum(1 << i for i in range(9) if pixels[16,i*32+14] > 128))
            rgb = frame.to_ndarray(format='rgb24')[48:, :, :].astype('int16')
            red.append(int(np.maximum(rgb[:, :, 0]-rgb[:, :, 2], 0).sum()))
        codec = stream.codec_context.name
    with av.open(str(path)) as mux:
        pcm, audio_stamps = [], []
        for frame in mux.decode(audio=0):
            audio_stamps.append((str(frame.pts*frame.time_base), frame.samples))
            pcm.append(frame.to_ndarray())
        audio = np.concatenate(pcm, axis=1)
        sample_rate = mux.streams.audio[0].rate
    with av.open(str(path)) as mux:
        packets = [p for p in mux.demux(audio=0) if p.size]
        first = str(packets[0].pts*packets[0].time_base)
        end = str((packets[-1].pts+packets[-1].duration)*packets[-1].time_base)
    with av.open(str(path)) as mux:
        dts = [p.dts*p.time_base for p in mux.demux(video=0) if p.size]
        assert all(a < b for a, b in zip(dts, dts[1:]))
    return (dict(duration_us=duration, codec=codec, pts=list(map(str, stamps)), dts=list(map(str, dts)),
                 video=hashes, ids=ids, red=red, audio_pts=audio_stamps, audio_sha256=sha256(audio.tobytes()).hexdigest(),
                 samples=audio.shape[1], rate=sample_rate, first_aac_pts=first, end_aac=end), audio)


@pytest.mark.parametrize('case', ['vfr-mix', 'push', 'fractional', 'nvenc'])
def test_interrupted_delivery_matches_every_frame_and_sample(tmp_path, case):
    app = QApplication.instance() or QApplication([])
    job = make_request(tmp_path, case)
    settings = job.settings
    reference = deepcopy(job)
    reference.export_context['output_collection_id'] = 'reference'
    reference.output_path = str(tmp_path / ('reference.' + settings.container))
    stop = 1 if case == 'push' else 2
    partial = perform(job, stop_at=stop)
    assert not Path(job.output_path).exists()
    progress = pending_summary(job)
    assert progress['completed_segments'] == stop
    resume = perform(job)
    full = perform(reference)
    assert sorted(resume['copies']) == list(range(stop))
    assert sorted(resume['commands']) == list(range(stop, progress['total_segments']))
    assert not full['copies'] and sorted(full['commands']) == list(range(progress['total_segments']))
    assert resume['audio_commands'] == 1-progress['audio_ready']
    left, snd = decoded(job.output_path)
    right, ref = decoded(reference.output_path)
    assert left == right and np.array_equal(snd, ref)
    rate = Fraction(str(settings.fps)).limit_denominator(100100)
    assert left['pts'] == [str(Fraction(i)/rate) for i in range(180)]
    assert abs(left['duration_us'] - 6000000) <= 10000
    assert Fraction(left['first_aac_pts']) <= 0
    assert abs(float(Fraction(left['end_aac'])) - 6) < .025
    assert left['audio_pts'][0][0] == '0'
    if case == 'push':
        assert (45, 135) in resume['delta']['encoded']
    if case == 'vfr-mix':
        # Source barcode at 60 Hz. VFR holds for 2 or 3 ticks, and cuts
        # must start in the right clip, even when two windows share a file.
        expected = [i if i < 60 else 60+4*(i-60) if i < 120 else 210+2*(i-120) for i in range(180)]
        differences = [a-b for a,b in zip(left['ids'], expected)]
        print('VFR mapping', left['ids'][::10], 'errors', min(differences), max(differences))
        assert max(map(abs, differences)) <= 3
        # Audio is mixed once across all retime boundaries. Check both tones
        # in the final 1x range, away from packet padding.
        sr = left['rate']
        fft = abs(np.fft.rfft(snd[0, sr*4:sr*5]))
        for hz in (440, 883):
            assert max(fft[hz-3:hz+4]) > 30 * np.median(fft[200:1200])
    if case == 'nvenc':
        assert left['ids'] == list(range(0, 360, 2))
    red = left['red']
    assert max(red[80:110]) > 3000
    assert red[80] < red[90] < red[100] and red[113] < red[100] // 8
    assert red[161] > 3000 and red[176] < red[161] // 8
    evidence = dict(case=case, gop=settings.gop, b_frames=settings.b_frames, fps=str(rate),
                    interrupted=partial, progress=progress, resume=resume, full=full,
                    video_pts_diff=0, video_pixel_diff=0, sample_diff=0, audio_pts_diff=0,
                    resumed_decoded=left, full_decoded=right)
    (tmp_path / ('n14-' + case + '.json')).write_text(json.dumps(evidence, ensure_ascii=False), 'utf8')
    print('compared', case, len(left['pts']), left['samples'], left['duration_us'],
          'red', red[80], red[90], red[100], red[113], 'audio', left['first_aac_pts'], left['end_aac'], flush=True)


def test_damaged_part_disk_full_and_old_delivery(tmp_path, monkeypatch):
    """Real segments survive both a cache write failure and a damaged receipt."""
    from twobyteasr.exports import export_checkpoints
    app = QApplication.instance() or QApplication([])
    job = make_request(tmp_path, 'fault')
    destination = Path(job.output_path)
    clean = deepcopy(job)
    clean.export_context['output_collection_id'] = 'independent'
    clean.output_path = str(tmp_path/'clean.mp4')
    reference = perform(clean)
    # Use a previously validated deliverable, not a dummy sentinel.
    destination.write_bytes(Path(clean.output_path).read_bytes())
    old = destination.stat().st_mtime_ns, sha256(destination.read_bytes()).hexdigest()
    job.overwrite_existing = True
    root = segment_root(job)
    free = export_checkpoints.shutil.disk_usage
    blocked = []
    def simulated(folder):
        real = free(folder)
        if blocked and Path(folder).is_relative_to(root):
            return real._replace(free=1)
        return real
    def next_disk_error(row):
        if row['completed_segments'] == 3:
            blocked.append(True)
    with monkeypatch.context() as m:
        m.setattr(export_checkpoints.shutil, 'disk_usage', simulated)
        with pytest.raises(OSError, match='空间不足'):
            perform(job, observe=next_disk_error)
    assert blocked
    assert old == (destination.stat().st_mtime_ns, sha256(destination.read_bytes()).hexdigest())
    progress = pending_summary(job)
    assert progress['completed_segments'] == 3
    work = next((root/'pending').glob('*/plan.json')).parent
    piece = work/'0.bin'
    before = piece.stat()
    data = bytearray(piece.read_bytes())
    data[len(data)//2] ^= 1
    piece.write_bytes(data)
    os.utime(piece, ns=(before.st_atime_ns, before.st_mtime_ns))
    (work/'2.json').write_bytes(b'[')
    # An unreceipted complete-looking file must never count.
    (work/'3.bin').write_bytes((work/'1.bin').read_bytes())
    remaining = pending_summary(job)
    assert remaining['completed_segments'] == 1
    resume = perform(job)
    assert resume['commands'] == [0, 2, 3, 4] and resume['copies'] == [1]
    assert not work.exists()
    recovered, samples = decoded(destination)
    expected, ref = decoded(clean.output_path)
    assert recovered == expected and np.array_equal(samples, ref)
    (tmp_path/'n14-damage.json').write_text(json.dumps(dict(
        disk_full_after=progress, after_corruption=remaining, preserved_until_success=old,
        resume=resume, full=reference, recovered=recovered, original=expected),
        ensure_ascii=False), 'utf8')


def test_encoder_error_after_commits_then_edit_and_retry(tmp_path, monkeypatch):
    from twobyteasr.exports.export_failure import ExportFailure
    from twobyteasr.rendering import advanced_renderer
    app = QApplication.instance() or QApplication([])
    job = make_request(tmp_path, 'fault')
    original = advanced_renderer._run_streaming_process
    seen = []
    def inject(command, **kwargs):
        if kwargs['purpose'] == 'ffmpeg studio render':
            seen.append(command[-1])
            if len(seen) == 5:
                command = list(command)
                command.insert(1, '-missing_n14_encoder_parameter')
        return original(command, **kwargs)
    with monkeypatch.context() as m:
        m.setattr(advanced_renderer, '_run_streaming_process', inject)
        with pytest.raises(ExportFailure) as exc:
            perform(job)
    assert exc.value.evidence.get('returncode')
    assert len(seen) == 5 and not Path(job.output_path).exists()
    assert pending_summary(job)['completed_segments'] == 4
    # A deliberate new request for the same project has a different request
    # identity. Only the fade in [2.7,3.7) changes, crossing frame 108.
    updated = deepcopy(job)
    updated.output_path = str(tmp_path/'new.mp4')
    change = tmp_path/'new.ass'
    change.write_bytes(Path(job.ass_path).read_bytes().replace(b'SEAM', b'EDITED'))
    updated.ass_path = str(change)
    updated.export_context.update(job_id='new-job', ass_sha256=sha256(change.read_bytes()).hexdigest())
    ref = deepcopy(updated)
    ref.output_path = str(tmp_path/'reference.mp4')
    ref.export_context['output_collection_id'] = 'cold-edited'
    resumed = perform(updated)
    assert resumed['copies'] == [0, 1] and resumed['commands'] == [2, 3, 4]
    assert perform(ref)['commands'] == list(range(5))
    actual, samples = decoded(updated.output_path)
    expected, baseline = decoded(ref.output_path)
    assert actual == expected and np.array_equal(samples, baseline)
    assert not Path(job.output_path).exists()
    print('encoder exit', exc.value.evidence['returncode'], 'reused', resumed['copies'], flush=True)


def test_editing_transition_look_keeps_nonoverlapping_runs(tmp_path):
    app = QApplication.instance() or QApplication([])
    job = make_request(tmp_path, 'push')
    edit = deepcopy(job)
    edit.output_path = str(tmp_path/'changed.mp4')
    edit.export_context['job_id'] = 'edited'
    row, = [r for r in edit.video_graph['clip_transitions'] if r['media']=='video']
    assert row['look']['direction']=='left'
    row['look']['direction'] = 'right'
    ref = deepcopy(edit)
    ref.export_context['output_collection_id'] = 'independent-look'
    ref.output_path = str(tmp_path/'reference.mp4')
    assert perform(job)['commands'] == [0,1,2]
    change = perform(edit)
    assert change['copies'] == [0,2] and change['commands'] == [1]
    assert perform(ref)['commands'] == [0,1,2]
    before, _ = decoded(job.output_path)
    after, samples = decoded(edit.output_path)
    expected, reference = decoded(ref.output_path)
    different = [i for i,(old,new) in enumerate(zip(before['video'], after['video'])) if old != new]
    assert different and min(different)>=45 and max(different)<135
    assert after == expected and np.array_equal(samples, reference)


def test_checkpointed_split_preserves_each_decoded_frame_across_a_cut(tmp_path):
    """Two streams and a cut inside the second GOP exposed varying x264 decisions."""
    from PySide6.QtGui import QUndoStack
    from twobyteasr.media.audio_streams import probe_audio_streams
    from twobyteasr.projects.studio_project import hydrate_media_contract, load_project
    from twobyteasr.timeline.studio_clip_edit import playhead_edit_command

    app = QApplication.instance() or QApplication([])
    source = tmp_path / 'dual.mp4'
    _generate(['-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=30:d=8',
               '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000:duration=8',
               '-f', 'lavfi', '-i', 'sine=frequency=997:sample_rate=48000:duration=8',
               '-map', '0:v:0', '-map', '1:a:0', '-map', '2:a:0', '-c:v', 'libx264',
               '-g', '59', '-threads', '2', '-c:a', 'aac', '-b:a', '192k', str(source)])
    meta = run_hidden_subprocess([str(ffmpeg_tool('ffprobe')), '-v', 'error', '-show_streams',
                                  '-of', 'json', str(source)], purpose='dual track probe',
                                 check=True, capture_output=True, timeout=12)
    streams = probe_audio_streams(json.loads(meta.stdout)['streams'], container_start_ms=0)
    assert [s['ordinal'] for s in streams] == [0, 1]
    project = SubtitleProject(StudioMedia(str(source)))
    hydrate_media_contract(project, dict(source_path=str(source), duration_ms=8000, has_video=True,
                           has_audio=True, width=320, height=180, fps=30., sample_rate=48000,
                           channels=1, audio_streams=streams), source_path=source)
    project.validate()
    project.studio_state['audio_master_mode'] = 'mix_all'
    project.render_settings['_cue_domain'] = 'timeline'
    sequence_of(project).video_track_locked = project.video_tracks[0].locked = False
    for track in project.audio_tracks:
        track.locked = track.muted = False
    project.audio_tracks[1].clips[0].gain_db = -6.5
    stack = QUndoStack()
    stack.push(playhead_edit_command(project, 'split', 3000))
    stack.push(playhead_edit_command(project, 'ripple_start', 5000))
    # This regression concerns the frozen export, independent of the editor's undo state.
    project.cues = [StudioCue('cut', 2600, 3600, 'CUT')]
    path = save_project(project, tmp_path / 'dual.2byteproj')
    stack.clear()
    opts = RenderSettings(encoder='libx264', quality=18, fps=30, gop=60, b_frames=3,
                          width=320, height=180, audio_codec='aac', incremental=True)
    job = _StudioExportRequest(load_project(path), tmp_path / 'resumed.mp4', opts, 0., 6., 6.,
                               'full', False, True, 1, str(path), 'libx264').build()
    assert {s['stream_index'] for s in job.video_graph['audio_mix']} == {0, 1}
    full = deepcopy(job)
    full.output_path = str(tmp_path / 'fresh.mp4')
    full.export_context['output_collection_id'] = 'fresh-two-streams'
    perform(job, stop_at=1)
    result = perform(job)
    assert result['copies'] == [0] and result['commands'] == [1, 2]
    assert perform(full)['commands'] == [0, 1, 2]
    resumed, a = decoded(job.output_path)
    fresh, b = decoded(full.output_path)
    assert len(resumed['video']) == 180 and resumed == fresh and np.array_equal(a, b)
