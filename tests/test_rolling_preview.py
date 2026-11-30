from pathlib import Path
import shutil
import subprocess

import pytest

from twobyteasr.playback.cut_preview import CutRun, PrimaryCutPreview
from twobyteasr.playback.rolling_preview import TimelineRuns, stream_primary_preview


def test_audio_slices_cross_a_cut_inside_one_video_step():
    first = CutRun('first', 100, 109, 0, 0.)
    second = CutRun('second', 200, 240, 0, 0.)
    plan = TimelineRuns(PrimaryCutPreview('V1', (first, second), 49))
    assert list(plan.audio_ranges(0, 800)) == [
        (first, 4800, 5232),
        (second, 9600, 9968),
    ]


def test_one_stream_reorders_real_pcm_and_keeps_decoding_across_the_cut(tmp_path):
    ffmpeg = shutil.which('ffmpeg')
    if ffmpeg is None:
        pytest.skip('FFmpeg required for the source and PCM readback')
    source = tmp_path / 'source.mkv'
    subprocess.run([ffmpeg, '-v','error','-f','lavfi','-i','testsrc2=s=160x90:r=60:d=1',
        '-f','lavfi','-i','sine=frequency=997:sample_rate=48000:duration=1',
        '-c:v','libx264','-g','30','-c:a','pcm_f32le','-ac','2',str(source)],check=True,timeout=12)
    runs = (CutRun(str(source), 100, 250, 0, 0.), CutRun(str(source), 300, 475, 0, 0.),
            CutRun(str(source), 50, 125, 0, 0.))
    plan = PrimaryCutPreview('V1', runs, 400)
    received = tmp_path / 'received.nut'
    reader = subprocess.Popen([ffmpeg,'-v','error','-f','nut','-i','pipe:0','-map','0','-c','copy',str(received)],
                              stdin=subprocess.PIPE)
    try:
        receipt = stream_primary_preview(plan, reader.stdin, width=160, height=90)
    finally:
        reader.stdin.close()
        code = reader.wait(timeout=12)
    assert code == 0
    assert receipt['video_frames'] == 24
    assert receipt['audio_samples'] == 19200
    assert receipt['video_switches'] == 3 and receipt['video_seeks'] == 2

    def pcm(path):
        return subprocess.check_output([ffmpeg,'-v','error','-i',str(path),'-map','0:a','-f','f32le','-'])
    original = pcm(source)
    assert pcm(received) == b''.join(original[run.start_ms*48*8:run.end_ms*48*8] for run in runs)


def test_stream_interrupts_before_opening_retired_media(tmp_path):
    plan = PrimaryCutPreview('V1', (CutRun(str(tmp_path/'retired.mkv'),0,100,None,0.),),100)
    with pytest.raises(InterruptedError):
        stream_primary_preview(plan, str(tmp_path/'incomplete.nut'), cancelled=lambda: True)


def test_preview_uses_one_tagged_matrix_for_different_sdr_sources(tmp_path):
    import av
    import numpy as np

    color = (199, 78, 49)

    def make_source(path, size, matrix, color_tag, range_name, range_tag):
        width, height = size
        rgb = np.empty((height, width, 3), dtype=np.uint8)
        rgb[:] = color
        with av.open(str(path), 'w') as container:
            video = container.add_stream('libx264', rate=30)
            video.width, video.height, video.pix_fmt = width, height, 'yuv420p'
            video.codec_context.colorspace = color_tag
            video.codec_context.color_range = range_tag
            for _ in range(9):
                frame = av.VideoFrame.from_ndarray(rgb, format='rgb24').reformat(
                    format='yuv420p', dst_colorspace=matrix,
                    src_color_range='JPEG', dst_color_range=range_name)
                container.mux(video.encode(frame))
            container.mux(video.encode(None))

    landscape = tmp_path/'wide.mkv'
    square = tmp_path/'square.mp4'
    make_source(landscape, (160, 90), 'ITU709', 1, 'MPEG', 1)
    make_source(square, (72, 72), 'ITU601', 6, 'JPEG', 2)
    plan = PrimaryCutPreview('V1', (CutRun(str(landscape), 0, 200, None, 0.),
                                   CutRun(str(square), 0, 200, None, 0.)), 400)
    out = tmp_path/'preview.nut'
    stream_primary_preview(plan, str(out), width=160, height=90)
    with av.open(str(out)) as preview:
        frames = list(preview.decode(video=0))

    assert len(frames) == 24
    for frame in (frames[4], frames[18]):
        assert frame.colorspace == 1 and frame.color_range == 1
        image = frame.reformat(format='rgb24', src_colorspace='ITU709', src_color_range='MPEG').to_ndarray()
        assert np.max(np.abs(image[45, 80].astype(int) - color)) <= 6
    assert np.max(image[5, 5]) <= 3
def test_changed_stream_is_detached_before_view_refresh(monkeypatch):
    from types import SimpleNamespace
    from PySide6.QtWidgets import QApplication, QWidget
    from twobyteasr.studio.studio_rolling_preview import StudioRollingPreview
    from threading import Event

    app = QApplication.instance() or QApplication([])
    page = QWidget()
    page.timeline = SimpleNamespace(playhead_ms=820)
    seen = []
    page.video = SimpleNamespace(
        playback_intended=True, set_paused=lambda paused: seen.append(("pause", paused)),
        controller=SimpleNamespace(post_set_audio_enabled=lambda value: seen.append(("audio", value))),
        enter_timeline_gap=lambda point, end: seen.append(("detach", point, end)),
    )
    page._studio_trace = lambda event, **detail: seen.append((event, detail))
    rolling = StudioRollingPreview(page)
    old_plan = SimpleNamespace(project_identity=31, duration_ms=1000, revision=1)
    next_plan = SimpleNamespace(project_identity=31, duration_ms=500, revision=2)
    rolling.session = dict(plan=old_plan, spec="old", cancelled=Event(), process=None)
    rolling.bound = (old_plan, "old", "url")
    session = rolling.session
    rolling.requested = (next_plan, "old")
    monkeypatch.setattr(rolling, "refresh", lambda project: None)
    assert not rolling.fence_edited_graph(object())
    assert rolling.session is session and not seen
    rolling.requested = (next_plan, "new")
    assert rolling.fence_edited_graph(object())
    assert session["cancelled"].is_set()
    assert rolling.session is None and rolling.bound is None
    assert seen[:3] == [("pause", True), ("audio", False), ("detach", 500, 500)]
    rolling._receive(session, {"status": "listening", "url": "obsolete"})
    assert len(seen) == 4
def test_origin_pcm_read_uses_verified_ranges_and_samples(tmp_path):
    from threading import Event
    import numpy as np
    from twobyteasr.playback.rolling_audio_cache import prepare_audio, retained_audio_ranges, PreparedAudioReader

    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg:
        pytest.skip('fixture encoder unavailable')
    media=tmp_path/'sound.mkv'
    subprocess.run([ffmpeg,'-v','error','-f','lavfi','-i','color=size=160x90:rate=60:duration=2',
                    '-f','lavfi','-i','anoisesrc=sample_rate=48000:duration=2:seed=15',
                    '-c:v','libx264','-c:a','aac','-ac','2',str(media)],check=True)
    path=str(media)
    runs=(CutRun(path,400,700,0,0.),CutRun(path,600,800,0,0.),CutRun(path,100,200,0,0.))
    spec=PrimaryCutPreview('V1',runs,600)
    ranges=retained_audio_ranges(spec,0)
    assert ranges==((path,0,100,200),(path,0,400,800))
    prepared=prepare_audio(ranges,Event())
    try:
        rendered=tmp_path/'rendered.nut'
        result=stream_primary_preview(spec,str(rendered),width=160,height=90,prepared_audio=prepared.spans)
        assert result['origin_pcm_samples']==600*48
        def pcm(file):
            return subprocess.check_output([ffmpeg,'-v','error','-i',str(file),'-map','0:a:0',
                                            '-ac','2','-ar','48000','-f','f32le','-'])
        reference=pcm(media)
        assert pcm(rendered)==b''.join(reference[r.start_ms*384:r.end_ms*384] for r in runs)
        reader=PreparedAudioReader(prepared.spans)
        try:
            assert reader.read((path,0),0,48) is None
            block=reader.read((path,0),4800,4848)
            block.fill(0)
            assert np.any(reader.read((path,0),4800,4848))
            reader.close()
            media.touch()
            assert reader.read((path,0),4800,4848) is None
        finally:
            reader.close()
    finally:
        prepared.directory.cleanup()


def test_retired_audio_job_never_publishes_over_new_window(monkeypatch):
    from threading import Event
    import time
    from twobyteasr.playback import rolling_audio_cache as cache
    first=PrimaryCutPreview('V1',(CutRun('one',0,1000,0,0),),1000)
    next_plan=PrimaryCutPreview('V1',(CutRun('two',0,1000,0,0),),1000)
    entered,release,second=Event(),Event(),Event()
    def prepare(ranges,cancelled):
        if ranges[0][0]=='one':
            entered.set()
            assert release.wait(3)
        else:
            second.set()
        return ranges[0][0]
    monkeypatch.setattr(cache,'prepare_audio',prepare)
    owner=cache.RollingAudioPreparation()
    try:
        owner.request(first,0)
        assert entered.wait(3)
        owner.request(next_plan,0)
        assert owner.acquire() is None
        release.set()
        assert second.wait(3)
        deadline=time.perf_counter()+3
        while owner.acquire() is None and time.perf_counter()<deadline:
            time.sleep(.005)
        assert owner.acquire()=='two'
    finally:
        release.set()
        owner.close()


def test_long_pcm_window_is_bounded_and_reused_for_nearby_seeks():
    from twobyteasr.playback.rolling_audio_cache import retained_audio_ranges
    run=CutRun('audio',200,1200,0,0)
    spec=PrimaryCutPreview('V1',(run,),1000)
    first=retained_audio_ranges(spec,210,budget=38400)
    assert first==retained_audio_ranges(spec,230,budget=38400)
    assert first==(('audio',0,400,500),)
