"""Real FFmpeg worker, no user media or user settings."""
from fractions import Fraction
from pathlib import Path
import shutil
import threading

import av
import pytest
from tests.test_packet_merge import sample, hashes
from tests.test_precise_clock import frame_ids, make
from tests.test_precise_delivery import job_for
from twobyteasr.exports.precise_clock import quantize
from twobyteasr.exports.precise_export import inspect_plan
from twobyteasr.exports.studio_render import run_render_job


def test_project_61_subframe_and_original_abutment():
    parts = [('a', 0, 4158.183), ('b', 4199.283, 8544.817)]
    def frames(positions):
        return [(round(a*60), round(b*60)) for _, a,b in quantize(parts, 60, placements_ms=positions)]
    # 4199.283 s is picture 251957, begun a third of a millisecond later; the closed gap does not change that.
    assert frames([0,4158187]) == [(0,249491), (251957,512690)]
    # Ended at 8503.717 s, the edge of frame 510223: the piece is one picture shorter.
    assert frames([0,4158183]) == [(0,249491), (251957,512689)]
    with pytest.raises(ValueError, match='空隙'):
        frames([0,4158210])


def test_gap_matches_full_render(tmp_path):
    src = tmp_path/'numbered.mp4'
    make(src, Fraction(60))
    out = []
    for mode in ['smart','full']:
        job = job_for(src, tmp_path/f'{mode}.mp4', [(src,0,2183), (src,2283,5800)], mode)
        graph = job.video_graph
        graph.update(fps=60, audio_mix=[], duration_ms=5704)
        graph['video_tracks'][0]['clips'][1].update(timeline_in_ms=2187, timeline_out_ms=5704)
        job.duration_seconds = 5.704
        job.settings.audio_codec = 'none'
        result = run_render_job(shutil.which('ffmpeg'), job)
        if mode == 'smart':
            assert job.completion_metadata['packet_export']['encoded_frames']
        out.append(frame_ids(result))
    assert out[0] == out[1]
    assert out[0][131] == 137     # 2283 ms is where picture 137 (2283.333 ms) was cut


def test_streamed_copy_payloads_and_timestamps_match_disk(sample, tmp_path):
    movies = []
    for staged in (True, False):
        job = job_for(sample, tmp_path/f'{staged}.mp4', [(sample,200,2500),(sample,3200,6400)])
        job.export_context['staged_packets'] = staged
        plan = inspect_plan(shutil.which('ffmpeg'), job, job.video_graph)
        assert plan['temporary_video'] is staged
        movies.append(run_render_job(shutil.which('ffmpeg'), job))
        stats = job.completion_metadata['packet_export']
        assert stats['temporary_video'] is staged
        assert stats['audio_plan'] == 'AUDIO_NATIVE_FILTER'
    # The same multithreaded libx264 edge can differ on two disk runs.
    # Verify compressed identity on every copied packet and every AAC packet.
    # Compare the re-encoded edge pictures directly against their source.
    import numpy as np
    def pictures(path):
        with av.open(str(path)) as mux:
            return [f.to_ndarray(format='gray').astype(np.int16) for f in mux.decode(video=0)]
    source = pictures(sample)
    expected = source[6:75] + source[96:]
    original_packets = hashes(sample)
    for movie in movies:
        packets = hashes(movie)
        assert packets[24:54] == original_packets[30:60]
        assert packets[93:] == original_packets[120:]
        for i, (actual, wanted) in enumerate(zip(pictures(movie), expected, strict=True)):
            if 24 <= i < 54 or i >= 93:
                assert np.array_equal(actual, wanted)
            else:
                assert np.abs(actual-wanted).mean() < 4
    assert hashes(movies[0], 'audio') == hashes(movies[1], 'audio')
    for kind in ('video', 'audio'):
        times = []
        for movie in movies:
            with av.open(str(movie)) as mux:
                times.append([(p.pts*p.time_base,p.dts*p.time_base) for p in
                              mux.demux(getattr(mux.streams, kind)[0]) if p.size])
        assert times[0] == times[1]


def test_cancel_pipe_stops_producer(sample, tmp_path):
    job = job_for(sample, tmp_path/'stop.mp4', [(sample,200,2500),(sample,3200,6400)])
    stop = threading.Event()
    def observe(payload):
        if payload.get('message') == '正在处理剪切边界':
            stop.set()
    with pytest.raises(InterruptedError):
        run_render_job(shutil.which('ffmpeg'), job, progress=observe, cancelled=stop.is_set)
    assert not Path(job.output_path).exists()
    assert not list(tmp_path.glob('*.partial.mp4'))
    assert not any(t.name.startswith(('studio-cut','streaming-process-stdin')) for t in threading.enumerate())


def test_secondary_preview_does_not_round_future_picture_forward(tmp_path):
    from tests.test_video_decode_pipe import QApplication, SecondaryVideoSource, wait_for
    app = QApplication.instance() or QApplication([])
    media = tmp_path / 'cut-preview.mp4'
    make(media, Fraction(60))
    source = SecondaryVideoSource()
    try:
        source.prepare(str(media))
        source.request_frame(2283, paused=True, seek=True)
        wait_for(lambda: source.pts_ms == 2267 and not source.image.isNull())
        source.request_frame(2284, paused=True, seek=True)
        wait_for(lambda: source.pts_ms == 2283 and not source.image.isNull())
    finally:
        source.release()
        app.processEvents()


def test_cut_audio_preserves_timestamp_hole(tmp_path):
    import numpy as np
    from tests.test_whole_remux import ff
    src = tmp_path/'gap.mp4'
    ff('-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=30:d=5',
       '-f', 'lavfi', '-i', 'sine=r=48000:d=5', '-af', 'aselect=not(between(t\\,1\\,2))',
       '-c:v', 'libx264', '-g', '30', '-sc_threshold', '0', '-c:a', 'aac', src)
    job = job_for(src, tmp_path/'out.mp4', [(src, 200, 4700)], gain=-6)
    target = run_render_job(shutil.which('ffmpeg'), job)
    assert job.completion_metadata['packet_export']['streamed_video']
    with av.open(str(target)) as mux:
        audio = np.concatenate([f.to_ndarray()[0] for f in mux.decode(audio=0)])
        assert np.max(abs(audio[48000:76800])) < .005
        assert .05 < np.max(abs(audio[192000:211200])) < .085


@pytest.mark.parametrize('fault', ['disk', 'changed'])
def test_no_retry_after_dangerous_native_failure(sample, tmp_path, monkeypatch, fault):
    import errno
    from twobyteasr.exports import whole_remux
    src = tmp_path/'scratch-input.mp4'
    shutil.copyfile(sample, src)
    job = job_for(src, tmp_path/'stop.mp4', [(src,0,6400)])
    def broken(*args):
        if fault == 'disk':
            raise OSError(errno.ENOSPC, 'disk full')
        with src.open('ab') as stream:
            stream.write(b'x')
        raise ValueError('changed input')
    monkeypatch.setattr(whole_remux, 'try_whole', broken)
    with pytest.raises(OSError if fault == 'disk' else RuntimeError):
        run_render_job(shutil.which('ffmpeg'), job)
    assert not Path(job.output_path).exists()
    assert not job.export_context.get('packet_fallback')
