"""Real encode/decode round trip through the Studio export routes."""
import subprocess
from pathlib import Path
import pytest

MILLISECONDS = 400
NAMES = {0: '无', 1: 'bt709', 2: '无', 5: 'bt470bg', 6: 'smpte170m', 9: 'bt2020nc'}
WEIGHTS = {5: (.299, .114), 6: (.299, .114), 9: (.2627, .0593)}       # every other tag: BT.709


def decoded(path, *, planes=False, last=False):
    """((r, g, b), matrix tag, primaries tag, transfer tag, range tag) of the first (last) frame, 1/4 in from the corner."""
    import av
    with av.open(str(path)) as container:
        frames = container.decode(video=0)
        frame = list(frames)[-1] if last else next(frames)
        assert frame.format.name == 'yuv420p', frame.format.name
        samples = []
        for plane, part in zip(frame.planes, (4, 8, 8)):
            samples.append(bytes(plane)[frame.height // part * plane.line_size + frame.width // part])
        if planes:
            return tuple(samples), int(frame.colorspace)
        matrix = (1 if frame.height >= 720 else 6) if frame.colorspace == 2 else int(frame.colorspace)
        kr, kb = WEIGHTS.get(matrix, (.2126, .0722))
        tags = tuple(int(value) for value in (frame.colorspace, frame.color_primaries, frame.color_trc, frame.color_range))
    y, u, v = (samples[0] - 16) / 219, (samples[1] - 128) / 224, (samples[2] - 128) / 224
    red, blue = y + 2 * (1 - kr) * v, y + 2 * (1 - kb) * u
    green = (y - kr * red - kb * blue) / (1 - kr - kb)
    return tuple(round(255 * min(1., max(0., value))) for value in (red, green, blue)), *tags


def test_export_colour_round_trip(tmp_path, monkeypatch):
    work = tmp_path
    ffmpeg = str(Path(__file__).resolve().parents[1] / 'tools/ffmpeg/bin/ffmpeg.exe')
    if not Path(ffmpeg).is_file(): pytest.skip('bundled FFmpeg unavailable')
    monkeypatch.setenv('TWOBYTEASR_CUDA_EFFECTS', '0')

    def patch(colour, name, matrix="bt709", tagged=True, height=720):
        path = work / name
        tags = ['-color_range', 'tv', '-colorspace', matrix, '-color_primaries', 'bt709', '-color_trc', 'bt709']
        subprocess.run([ffmpeg, '-v', 'error', '-y', '-f', 'lavfi', '-i', f'color=c={colour}:s=1280x{height}:r=30:d=0.5', '-vf',
                        f'scale=out_color_matrix={matrix}:out_range=tv,format=yuv420p,'
                        f'setparams=range=tv:color_primaries=bt709:color_trc=bt709:colorspace={matrix}' if tagged else 'format=yuv420p,geq=lum=122:cb=99:cr=76',
                        '-threads', '1', '-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '10', *(tags if tagged else []), str(path)], check=True)
        return path
    green, red = patch('0x20A040', 'green.mp4'), patch('0xC03020', 'red.mp4')
    matroska = work / 'green.mkv'
    subprocess.run([ffmpeg, '-v', 'error', '-y', '-i', str(green), '-c', 'copy', str(matroska)], check=True)

    from twobyteasr.exports.studio_render import RenderJob, RenderSettings, run_render_job

    def film(rows):
        """rows: (file, start, end, effects), one track each."""
        files = sorted({str(path) for path, *_ in rows})
        clips = [dict(id=f'c{number}', asset_id=f'a{files.index(str(path))}', enabled=True, timeline_in_ms=start, timeline_out_ms=end,
                      source_in_ms=0, source_out_ms=end - start, playback_rate=1., transform={}, effects=effects)
                 for number, (path, start, end, effects) in enumerate(rows)]
        return dict(media_pool=[dict(asset_id=f'a{number}', canonical_source=path, media_type='video',
                                     video_metadata=dict(has_video=True, width=1280, height=720, fps=30.))
                                for number, path in enumerate(files)],
                    audio_mix=[], clip_transitions=[], audio_tracks=[], width=1280, height=720, fps=30., duration_ms=MILLISECONDS,
                    video_tracks=[dict(id=f'V{number + 1}', z_index=number, enabled=True, clips=[clip])
                                  for number, clip in enumerate(clips)])

    def export(graph):
        output = work / 'out.mp4'
        for attempt in range(3):
            job = RenderJob(str(green), '', str(output), RenderSettings(encoder='libx264', preset='ultrafast', quality=14, audio_codec='none'),
                            duration_seconds=MILLISECONDS / 1000, overwrite_existing=True, video_graph=graph)
            try:
                run_render_job(ffmpeg, job, progress=lambda payload: None)
                return output
            except Exception as error:
                # the media check did not start in time on a busy machine: again
                if '启动较慢' not in str(error) or attempt == 2:
                    raise

    plain, blend = {'blendMode': 'normal'}, {'blendMode': 'lighten'}
    crop = {'crop': {'left': 0., 'right': .01, 'top': 0., 'bottom': 0.}}
    half = MILLISECONDS // 2
    standard = patch('0x20A040', 'standard.mp4', 'smpte170m')
    unmarked = patch('0x20A040', 'unmarked.mp4', tagged=False)
    sd = patch('0x20A040', 'unmarked-sd.mp4', tagged=False, height=576)
    from shutil import copyfile
    sd_copy = Path(copyfile(sd, work / 'second-sd.mp4'))
    for title, rows in (
            ('BT.601', [(standard, 0, MILLISECONDS, blend)]),
            ('未标记 HD', [(unmarked, 0, MILLISECONDS, blend)]),
            ('未标记 SD', [(sd, 0, MILLISECONDS, blend)]),
            ('未标记 SD 两段', [(sd, 0, half, blend), (sd_copy, half, MILLISECONDS, blend)]),
            ('不加效果（对照）', [(green, 0, MILLISECONDS, plain)]),
            ('效果路线 · 一个 MP4（对照）', [(green, 0, MILLISECONDS, crop)]),
            ('逐帧合成路线（混合模式）', [(green, 0, MILLISECONDS, blend)]),
            ('效果路线 · 两个素材', [(green, 0, half, crop), (red, half, MILLISECONDS, crop)]),
            ('效果路线 · 一个 MKV', [(matroska, 0, MILLISECONDS, crop)])):
        graph = film(rows)
        if rows[0][0] == sd:
            graph['height'] = 576
            for asset in graph['media_pool']:
                asset['video_metadata']['height'] = 576
        result = export(graph)
        colour, matrix, primaries, transfer, levels = decoded(result)
        source = rows[0][0]
        wanted, *_ = decoded(source)  # explicit SDR matrix; libswscale defaults untagged HD to 601
        assert matrix in (1,5,6) and levels == 1, (title, matrix, levels)
        if source in (unmarked, sd):
            original, source_tag = decoded(source, planes=True)
            encoded, output_tag = decoded(result, planes=True)
            assert source_tag == 2 and original == (122,99,76)
            assert output_tag in ((1,) if source == unmarked else (5,6))
            assert max(abs(a-b) for a,b in zip(original, encoded)) <= 2, (title, original, encoded)
            # Exercise Studio's paused preview compositor on the same source and effect.
            from .layer_parity import paused
            preview = paused(graph, 0)
            centre = preview[preview.shape[0]//2, preview.shape[1]//2,:3].astype(int)
            assert max(abs(a-b) for a,b in zip(centre, wanted)) <= 2, (title, centre, wanted)
            print(title, 'YUV', original, encoded, 'preview RGB', tuple(centre), 'encoded RGB', colour)
        assert max(abs(a - b) for a,b in zip(colour, wanted)) <= 2, (title, colour, wanted)

    # 2026-12-12: painted frames for a part of the film only. They were laid on the rest of it, and where that
    # carried no tags FFmpeg turned them from BT.709 to what it takes untagged pictures for: darker, and a jump.
    for title, source in (('未标记 HD', unmarked), ('未标记 SD', sd), ('BT.709（对照）', green), ('BT.601（对照）', standard)):
        graph = film([(source, 0, MILLISECONDS, plain), (source, 0, half, dict(blend, crop=dict(left=.6, right=0., top=0., bottom=0.)))])
        if source == sd:
            graph['height'] = 576
            graph['media_pool'][0]['video_metadata']['height'] = 576
        result = export(graph)
        original, _tag = decoded(source, planes=True)
        for part, last in (('painted', False), ('plain', True)):
            encoded, _tag = decoded(result, planes=True, last=last)
            print(title, part, original, encoded)
            assert max(abs(a-b) for a, b in zip(original, encoded)) <= 2, (title, part, original, encoded)
