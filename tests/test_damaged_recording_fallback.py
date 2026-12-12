"""Bad packet recovery at the Studio render-job boundary."""
from pathlib import Path
import random
import subprocess
import pytest

VIDEO, AUDIO = 256, 257         # the PIDs FFmpeg gives the two streams of a transport stream
SECONDS = 6


def clip(start, end, name='c1', effects=None):
    return dict(id=name, asset_id='a1', enabled=True, timeline_in_ms=start, timeline_out_ms=end, source_in_ms=start,
                source_out_ms=end, playback_rate=1., transform={},
                effects=effects or {'blendMode': 'normal', 'chromaKey': {'enabled': False}})


def graph(media, clips, duration):
    sound = dict(source_path=str(media), source_in_ms=0, source_out_ms=duration, timeline_in_ms=0, timeline_out_ms=duration,
                 playback_rate=1., gain_db=0., stream_index=0, fade_in_ms=0, fade_out_ms=0, volume=1., clip_id='c1',
                 track_id='A1', muted=False)
    return dict(media_pool=[dict(asset_id='a1', canonical_source=str(media), media_type='video',
                                 video_metadata=dict(has_video=True, width=320, height=180, fps=30.))],
                audio_mix=[sound], clip_transitions=[], audio_tracks=[], width=320, height=180, fps=30., duration_ms=duration,
                video_tracks=[dict(id='V1', z_index=0, enabled=True, clips=clips)])


def export(ffmpeg, media, film, output):
    """'' when the file was published, else the reason the user would read."""
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings, run_render_job
    for _ in range(3):
        job = RenderJob(str(media), '', str(output), RenderSettings(encoder='libx264', preset='ultrafast', quality=24, audio_codec='aac'),
                        duration_seconds=film['duration_ms'] / 1000, overwrite_existing=True, video_graph=film)
        try:
            run_render_job(ffmpeg, job, progress=lambda payload: None)
            return ''
        except Exception as error:
            # subprocess errors carry the whole command; what FFmpeg said is in stderr
            said = (getattr(error, 'stderr', b'') or b'').decode('utf-8', 'replace').strip().splitlines()
            reason = f'{type(error).__name__}: ' + (said[0] if said else str(error).splitlines()[0])
            if '启动较慢' not in str(error):        # the media check did not start in time on a busy machine: again
                return reason[:150]
    return reason[:150]


def test_export_damaged_recordings(tmp_path, monkeypatch):
    work = tmp_path
    ffmpeg = str(Path(__file__).resolve().parents[1] / 'tools/ffmpeg/bin/ffmpeg.exe')
    if not Path(ffmpeg).is_file(): pytest.skip('bundled FFmpeg unavailable')
    monkeypatch.setenv('TWOBYTEASR_CUDA_EFFECTS', '0')
    clean = work / 'clean.ts'
    subprocess.run([ffmpeg, '-v', 'error', '-y', '-f', 'lavfi', '-i', f'testsrc2=s=320x180:r=30:d={SECONDS}',
                    '-f', 'lavfi', '-i', f'anoisesrc=r=48000:d={SECONDS}:a=0.2', '-threads', '1', '-c:v', 'libx264',
                    '-preset', 'ultrafast', '-g', '30', '-pix_fmt', 'yuv420p', '-c:a', 'aac', str(clean)], check=True)

    def damaged(pid, name):
        chance = random.Random(5)
        data = bytearray(clean.read_bytes())
        packets = len(data) // 188
        rows = [at for at in range(int(packets * .35), int(packets * .45))
                if (data[at * 188 + 1] & 31) << 8 | data[at * 188 + 2] == pid]
        for at in chance.sample(rows, min(12, len(rows))):
            for byte in range(20, 180):
                data[at * 188 + byte] = chance.randrange(256)
        target = work / name
        target.write_bytes(data)
        return target

    picture, sound = damaged(VIDEO, 'bad-video.ts'), damaged(AUDIO, 'bad-audio.ts')
    length, middle = SECONDS * 1000 - 100, SECONDS * 500
    whole, halves = [clip(0, length)], [clip(0, middle), clip(middle, length, 'c2')]
    crop = {'crop': {'left': 0., 'right': .01, 'top': 0., 'bottom': 0.}}
    failed = 0
    for title, media, clips in (
            ('画面坏包 · 整段一个片段', picture, whole),
            ('画面坏包 · 同一文件切成两段（对照）', picture, halves),
            ('画面坏包 · 坏包之外的片段带裁切', picture, [clip(0, 5000), clip(5000, length, 'c2', crop)]),
            ('声音坏包 · 整段一个片段', sound, whole),
            ('声音坏包 · 切成两段', sound, halves)):
        reason = export(ffmpeg, media, graph(media, clips, length), work / 'out.mp4')
        assert not reason, (title, reason)
        import av
        with av.open(str(work / 'out.mp4')) as result:
            stream = result.streams.video[0]
            assert len(result.streams.audio) == 1
            assert round(float(stream.duration * stream.time_base) * 1000) >= length - 40
