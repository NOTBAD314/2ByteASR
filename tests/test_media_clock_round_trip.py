"""Exercise the actual media metadata and raster routes with nontrivial source clocks."""
from pathlib import Path
import json
import subprocess
import pytest

def seconds_of(ffmpeg, media, stream=''):
    command = [str(Path(ffmpeg).with_name('ffprobe.exe')), '-v', 'error', '-of', 'json']
    command += ['-select_streams', stream, '-show_entries', 'stream=duration'] if stream else ['-show_entries', 'format=duration']
    found = json.loads(subprocess.run([*command, str(media)], capture_output=True, check=True).stdout)
    return float((found['streams'][0] if stream else found['format'])['duration'])


def export(ffmpeg, media, blend, output):
    """(reason it failed or '', seconds of picture written, seconds of the timeline)."""
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings, run_render_job
    from twobyteasr.media.media_ingest import ingest_media
    result = ingest_media(media, generation=0, project_token='example')
    assert not result.error, result.error
    length = result.duration_ms
    clip = dict(id='c1', asset_id='a1', enabled=True, timeline_in_ms=0, timeline_out_ms=length, source_in_ms=0,
                source_out_ms=length, playback_rate=1., transform={}, effects={'blendMode': blend, 'chromaKey': {'enabled': False}})
    film = dict(media_pool=[dict(asset_id='a1', canonical_source=str(media), media_type='video',
                                 video_metadata=dict(has_video=True, width=320, height=180, fps=30.))],
                audio_mix=[], clip_transitions=[], audio_tracks=[], width=320, height=180, fps=30., duration_ms=length,
                video_tracks=[dict(id='V1', z_index=0, enabled=True, clips=[clip])])
    for _ in range(3):
        job = RenderJob(str(media), '', str(output), RenderSettings(encoder='libx264', preset='ultrafast', quality=24, audio_codec='none'),
                        duration_seconds=length / 1000, overwrite_existing=True, video_graph=film)
        try:
            run_render_job(ffmpeg, job, progress=lambda payload: None)
            return '', seconds_of(ffmpeg, output, 'v:0'), length / 1000
        except Exception as error:
            reason = str(error).splitlines()[0][:170]
            if '启动较慢' not in str(error):        # the media check did not start in time on a busy machine: again
                break
    return reason, 0., length / 1000


def test_media_clock_round_trip(tmp_path, monkeypatch):
    work = tmp_path
    ffmpeg = str(Path(__file__).resolve().parents[1] / 'tools/ffmpeg/bin/ffmpeg.exe')
    if not Path(ffmpeg).is_file(): pytest.skip('bundled FFmpeg unavailable')
    monkeypatch.setenv('TWOBYTEASR_CUDA_EFFECTS','0')

    def make(*arguments):
        subprocess.run([ffmpeg, '-v', 'error', '-y', '-nostdin', *map(str, arguments)], check=True)

    def pattern(seconds):
        return ['-f', 'lavfi', '-i', f'testsrc2=s=320x180:r=30:d={seconds}']

    def tone(seconds):
        return ['-f', 'lavfi', '-i', f'sine=f=440:r=48000:d={seconds}']
    encode = ['-threads', '1', '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', '-c:a', 'aac']
    film, cut = work / 'film.mp4', work / 'lossless-cut.mp4'
    make(*pattern(5), *tone(5), *encode, '-bf', '2', '-g', '60', film)
    make('-ss', '1.3', '-i', film, '-t', '2', '-c', 'copy', cut)
    tail = work / 'sound-0.6s-longer.mp4'
    make(*pattern(2), *tone(2.6), *encode, tail)
    late = work / 'picture-0.5s-late.mp4'
    make(*tone(2.5), '-itsoffset', '0.5', *pattern(2), '-map', '1:v', '-map', '0:a', *encode, late)
    part, joined = work / 'part.ts', work / 'two-recordings.ts'
    make('-i', film, '-t', '2', '-c', 'copy', '-bsf:v', 'h264_mp4toannexb', part)
    joined.write_bytes(part.read_bytes() * 2)

    failed = 0
    for title, media in (('无损剪切的 MP4（edit list）', cut), ('声音比画面长 0.6 秒', tail),
                         ('画面比声音晚 0.5 秒开始', late), ('两段 TS 直接拼接', joined)):
        for route, blend in (('加混合模式', 'lighten'), ('不加效果（对照）', 'normal')):
            reason, written, wanted = export(ffmpeg, media, blend, work / 'out.mp4')
            assert not reason, (title, route, reason)
            assert abs(written-wanted) < .1
            if media == joined:
                assert 4 <= wanted < 4.4, "both source segments must be present on the imported timeline"
                import av
                with av.open(str(work / 'out.mp4')) as container:
                    frames = list(container.decode(video=0))
                assert len(frames) >= 120
                # The second recording must contain moving footage, not a frozen final frame.
                assert frames[80].to_ndarray().tobytes() != frames[90].to_ndarray().tobytes()
