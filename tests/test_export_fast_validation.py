"""Real staged media: bounded validation must preserve the publication gate."""
from pathlib import Path

import pytest

from twobyteasr.exports.export_validation import validate_output, validation_windows
from twobyteasr.exports.export_bitrate import export_bitrate_measurements
from twobyteasr.system.platform_media import ffmpeg_tool
from twobyteasr.system.processes import run_hidden_subprocess


@pytest.fixture
def media(tmp_path):
    ffmpeg = ffmpeg_tool()
    output = tmp_path / 'staged.mp4'
    run_hidden_subprocess([str(ffmpeg), '-v', 'error', '-f', 'lavfi', '-i',
        'testsrc2=s=160x90:r=30:d=8', '-f', 'lavfi', '-i', 'sine=duration=8:sample_rate=48000',
        '-c:v', 'libx264', '-threads', '2', '-g', '30', '-c:a', 'aac', '-movflags', '+faststart', str(output)],
        purpose='validation fixture', check=True, capture_output=True, timeout=30)
    return ffmpeg, output


def test_quick_checks_real_windows_and_full_mode_still_decodes_every_frame(media, monkeypatch):
    from twobyteasr.exports import export_validation as validation
    ffmpeg, output = media
    original = validation.popen_hidden_subprocess
    commands = []
    def capture(command, **kwargs):
        commands.append(command)
        return original(command, **kwargs)
    monkeypatch.setattr(validation, 'popen_hidden_subprocess', capture)
    quick = validate_output(ffmpeg, output, duration=8, fps=30, expected_audio=True, cut_points=[3.0])
    assert quick['validation']['full_decode'] is False
    assert quick['validation']['coverage'] == 'metadata_and_bounded_samples'
    assert sum(w['decoded_video_frames'] for w in quick['validation']['windows']) < 120
    assert all('-ss' in c and c.index('-ss') < c.index('-i') and '-t' in c for c in commands)
    assert not any('select=' in item for c in commands for item in c)
    assert quick['video_bitrate']['bitrate_source'] == quick['validation']['backend'].replace('ffmpeg','ffprobe')+'.stream.bit_rate'
    full = validate_output(ffmpeg, output, duration=8, fps=30, mode='full')
    assert full['validation']['full_decode'] is True
    assert full['validation']['windows'][0]['decoded_video_frames'] == 240
    assert full['video_bitrate']['packet_count'] == 240
    assert full['video_bitrate']['average_bitrate_bps'] == pytest.approx(quick['video_bitrate']['average_bitrate_bps'], rel=.001)


def test_faststart_table_does_not_hide_truncated_payload(media):
    ffmpeg, output = media
    data = output.read_bytes()
    output.write_bytes(data[:len(data)//2])
    with pytest.raises(RuntimeError) as caught:
        validate_output(ffmpeg, output, duration=8, fps=30)
    assert '检查' in str(caught.value) or '验证' in str(caught.value)


def test_missing_audio_and_pre_cancel_are_failures(media, tmp_path):
    ffmpeg, output = media
    silent = tmp_path / 'silent.mp4'
    run_hidden_subprocess([str(ffmpeg), '-v', 'error', '-i', str(output), '-an', '-c:v', 'copy', str(silent)],
        purpose='missing audio fixture', check=True, capture_output=True, timeout=20)
    with pytest.raises(RuntimeError, match='音频'):
        validate_output(ffmpeg, silent, duration=8, expected_audio=True)
    with pytest.raises(InterruptedError):
        validate_output(ffmpeg, output, cancelled=lambda: True)
    assert not list(tmp_path.glob('*.validation.*'))


def test_ordinary_mux_metadata_skips_all_packet_walks(monkeypatch, tmp_path):
    from twobyteasr.exports import export_bitrate
    def forbidden(*args, **kwargs):
        pytest.fail('MP4 streams with duration+bit_rate must not trigger a full packet scan')
    monkeypatch.setattr(export_bitrate, 'measure_packets', forbidden)
    data = dict(streams=[dict(index=0, codec_type='video', duration='60', bit_rate='10000000'),
                         dict(index=1, codec_type='audio', duration='60', bit_rate='192000')],
                format=dict(bit_rate='11000000'))
    result = export_bitrate_measurements('ffmpeg', tmp_path / 'unused.mp4', data)
    assert result['video_bitrate']['average_bitrate_bps'] == 10_000_000
    assert result['audio_bitrate'][0]['average_bitrate_bps'] == 192_000


def test_sampling_work_is_bounded_for_many_cuts_and_includes_both_sides():
    windows = validation_windows(3600, 60, range(1, 3600))
    assert len(windows) <= 24
    assert sum(b-a for a, b in windows) < 7
    assert windows[0][0] == 0 and windows[-1][1] == 3600
    simple = validation_windows(10, 30, [3])
    assert any(a < 3 < b for a, b in simple)


@pytest.mark.parametrize('force_raster', [False, 'blend', 'crop'])
def test_direct_route_fails_on_corrupt_source_before_tail_padding_can_hide_it(media, tmp_path, force_raster):
    from PySide6.QtWidgets import QApplication
    from twobyteasr.projects.studio_project import SubtitleProject, StudioMedia
    from twobyteasr.exports.export_timeline import write_export_ass
    from twobyteasr.exports.video_export import capture_video_graph
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings, run_render_job
    app = QApplication.instance() or QApplication([])
    ffmpeg, source = media
    project = SubtitleProject(media=StudioMedia(str(source), duration_ms=8000, width=160, height=90))
    project.validate()
    ass = tmp_path/'subtitles.ass'; write_export_ass(project, ass)
    job = RenderJob(str(source), str(ass), str(tmp_path/'not-published.mp4'),
        RenderSettings(encoder='libx264', preset='ultrafast', fps=30, width=160, height=90),
        duration_seconds=8, video_graph=capture_video_graph(project))
    if force_raster:
        effects = job.video_graph['video_tracks'][0]['clips'][0].setdefault('effects', {})
        if force_raster == 'crop':
            effects['crop'] = dict(left=0, right=.01, top=0, bottom=0)
        else:
            effects['blendMode'] = 'lighten'
    original = source.read_bytes()
    source.write_bytes(original[:len(original)//2])
    with pytest.raises(RuntimeError):run_render_job(ffmpeg, job)
    assert not Path(job.output_path).exists()
    if force_raster:
        assert '截断' in job.export_context['failure']['message']
    else:
        assert job.export_context['failure']['stage'] == 'encode'
        assert job.export_context['failure']['returncode'] != 0


def test_last_packet_truncation_is_rejected_even_when_quick_window_has_a_frame(media):
    ffmpeg,path=media
    with path.open('r+b') as f:
        f.seek(-16,2)
        f.truncate()
    with pytest.raises(RuntimeError,match='检查|验证'):
        validate_output(ffmpeg,path,duration=8,fps=30,expected_audio=True)


def test_quick_check_rejects_damaged_sample_payload_with_intact_tables(media):
    import av
    ffmpeg,path=media
    with av.open(str(path)) as mux:
        packet=next(p for p in mux.demux(mux.streams.video[0]) if p.size and p.is_keyframe)
        offset,size=packet.pos,packet.size
    with path.open('r+b') as f:
        f.seek(offset)
        f.write(bytes(size))
    with pytest.raises((RuntimeError,ValueError),match='检查|验证'):
        validate_output(ffmpeg,path,duration=8,fps=30,expected_audio=True)


def test_video_only_gop_sampling_rejects_a_corrupt_middle_keyframe(media,tmp_path):
    import av
    ffmpeg,source=media
    path=tmp_path/'middle.mp4'
    run_hidden_subprocess([str(ffmpeg),'-v','error','-i',str(source),'-map','0:v','-c','copy',
                           '-movflags','+faststart',str(path)],purpose='video-only corrupt sample fixture',
                          check=True,capture_output=True,timeout=15)
    with av.open(str(path)) as mux:
        p=next(p for p in mux.demux(video=0) if p.is_keyframe and p.pts*p.time_base==4)
        offset,size=p.pos,p.size
    with path.open('r+b') as f:
        f.seek(offset)
        f.write(bytes(size))
    with pytest.raises(RuntimeError,match='检查|验证'):
        validate_output(ffmpeg,path,duration=8,fps=30,expected_audio=False)


def test_whole_index_checks_interior_extents_and_decode_order():
    from types import SimpleNamespace
    from twobyteasr.exports.av_validation import _checked_index
    class Streams(list):
        @property
        def video(self):return self[:1]
    def stream(index,extents):
        entries=[SimpleNamespace(pos=pos,size=size,timestamp=stamp,is_keyframe=i==0)
                 for i,(pos,size,stamp) in enumerate(extents)]
        return SimpleNamespace(frames=len(entries),index=index,index_entries=entries)
    streams=Streams([stream(0,[(20,4,0),(40,4,1)]),stream(1,[(10,5,0),(24,5,1)])])
    mux=SimpleNamespace(streams=streams)
    assert _checked_index(mux,50,None)==([0],4)
    streams[1].index_entries[0].pos=21
    with pytest.raises(RuntimeError,match='重叠'):_checked_index(mux,50,None)
    streams[1].index_entries[0].pos=10
    streams[0].index_entries[1].timestamp=0
    with pytest.raises(RuntimeError,match='时间戳'):_checked_index(mux,50,None)


def test_the_receipt_names_the_format_not_the_decoder(tmp_path):
    """压制完成页 showed "LIBDAV1D" for an AV1 film and "MP3FLOAT" for an MP3 (2026-12-12)."""
    from twobyteasr.exports.av_validation import read_metadata
    output = tmp_path / 'av1.mp4'
    run_hidden_subprocess([str(ffmpeg_tool()), '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=160x90:r=24:d=1',
        '-f', 'lavfi', '-i', 'sine=duration=1:sample_rate=48000', '-c:v', 'libsvtav1', '-preset', '10',
        '-pix_fmt', 'yuv420p', '-c:a', 'libmp3lame', str(output)],
        purpose='validation fixture', check=True, capture_output=True, timeout=60)
    streams = read_metadata(output)['streams']
    assert [row['codec_name'] for row in streams] == ['av1', 'mp3']


def test_reordered_mp4_uses_exact_indexed_anchors(media):
    import av
    ffmpeg, path = media
    with av.open(str(path)) as source:
        video = source.streams.video[0]
        assert video.codec_context.has_b_frames
        anchors = {p.dts: float(p.pts * p.time_base)
                   for p in source.demux(video) if p.is_keyframe and p.size}
    checked = validate_output(ffmpeg, path, duration=8, fps=30, expected_audio=True)
    validation = checked['validation']
    assert validation['sample_method'] == 'covering_keyframe_and_successor'
    assert len(validation['windows']) == 5
    for row in validation['windows']:
        assert row['decoded_video_frames'] >= 2
        assert row['first_video_seconds'] == anchors[row['anchor_dts']]
        assert row['first_video_seconds'] <= row['start_seconds']
    assert len({row['anchor_dts'] for row in validation['windows']}) >= 4


def test_empty_forward_seek_falls_back_to_window_decode(media, monkeypatch):
    from twobyteasr.exports import av_validation
    original = av_validation.decode_indexed_anchors
    class EmptyForward:
        empty = False
        def __init__(self, mux):
            self.mux = mux
        def __getattr__(self, name):
            return getattr(self.mux, name)
        def seek(self, *args, **kw):
            self.empty = not kw['backward']
            return self.mux.seek(*args, **kw)
        def demux(self, stream):
            return iter(()) if self.empty else self.mux.demux(stream)
    monkeypatch.setattr(av_validation, 'decode_indexed_anchors',
                        lambda mux, *args: original(EmptyForward(mux), *args))
    ffmpeg, path = media
    result = validate_output(ffmpeg, path, duration=8, fps=30, expected_audio=True)
    assert result['validation']['sample_method'] == 'interval_decode'
