"""Numbered BT.709 pictures and audio ticks for W8 acceptance. Uses no user media."""
from __future__ import annotations

from fractions import Fraction
from pathlib import Path

import av
import numpy as np
from PySide6.QtGui import QImage

from ..exports import cut_frames
from ..exports.export_request import ExportRequest
from ..exports.studio_render import RenderSettings
from ..projects.studio_project import StudioCue, StudioMedia, SubtitleProject, VideoClip, VideoTrack, VideoTransform
from ..system.processes import run_hidden_subprocess
from ..timeline.studio_transitions import set_transition

SIZE = 320, 180
RATE = 30
COUNT = 45
DURATION = 1500
PULSES = (200, 700, 1200)


def make_source(ffmpeg, directory):
    """Non-repeating binary frame ID at the top, registration marks and moving RGB edges."""
    path = directory / 'numbered.mp4'
    w, h = SIZE
    y, x = np.mgrid[:h, :w]
    stack = []
    for i in range(COUNT):
        rgb = np.stack((38+x//3, 58+y//2, 88+(x+y)//7), axis=-1).astype('u1')
        rgb[92:120, 15+i*5:50+i*5] = (207, 99, 47)
        rgb[59:89, 46:72] = (44, 173, 131)
        rgb[34:132, 290:294] = (186, 208, 244)
        for bit in range(6):
            rgb[4:24, bit*32+4:bit*32+32] = 225 if (i >> bit) & 1 else 27
        stack.append(rgb)
    tone = np.zeros(48000*DURATION//1000, '<i2')
    for ms in PULSES:
        index = ms*48
        tone[index:index+1440] = 15000*np.sin(2*np.pi*960*np.arange(1440)/48000)
    pcm = directory / 'ticks.pcm'
    pcm.write_bytes(tone.tobytes())
    run_hidden_subprocess([str(ffmpeg), '-nostdin', '-v', 'error', '-f', 'rawvideo', '-s', f'{w}x{h}',
                           '-pix_fmt', 'rgb24', '-r', str(RATE), '-i', 'pipe:0', '-f', 's16le', '-ar', '48000',
                           '-ac', '1', '-i', str(pcm), '-c:a', 'aac', '-ac', '2', '-c:v', 'libx264', '-crf', '0',
                           '-pix_fmt', 'yuv420p', '-vf', 'scale=out_color_matrix=bt709:out_range=tv',
                           '-colorspace', 'bt709', '-color_range', 'tv', '-color_primaries', 'bt709',
                           '-color_trc', 'bt709', '-threads', '2', '-g', '15', str(path)], input=np.stack(stack).tobytes(),
                          check=True, capture_output=True, timeout=30, purpose='W8 numbered synthetic film')
    return path


def fixture_project(path):
    w, h = SIZE
    project = SubtitleProject(StudioMedia(str(path), duration_ms=DURATION, width=w, height=h))
    project.validate()
    asset = project.media_pool[0]
    asset.video_metadata.update(has_video=True, fps=RATE, width=w, height=h)
    asset.audio_metadata.update(has_audio=True, sample_rate=48000, channels=2)
    project.cues = [StudioCue('still-caption', 300, 1200, 'W8  逐帧校验')]
    # A real two-sided seam on V2. The lower track keeps its absolute
    # picture numbers visible even while both upper pictures are in flight.
    top = VideoTrack('V2', 'Upper', z_index=2)
    for n, (a, b, source) in enumerate(((0, 733, 50), (733, 1500, 400))):
        keys = [[0, .55, 'linear'], [750, .76, 'linear'], [1500, .52, 'linear']]
        effects = dict(blendMode=('screen', 'multiply')[n], crop=dict(left=9, right=14, top=14, bottom=9, feather=10),
                       video_keyframes=dict(scale_x=keys, scale_y=keys))
        top.clips.append(VideoClip(f'inset{n}', asset.asset_id, source, source+b-a, a, b,
                                   audio_enabled=False, effects=effects,
                                   transform=VideoTransform(position_x=(.34, .61)[n], position_y=.53, opacity=.86)))
    project.video_tracks.append(top)
    project.validate()
    set_transition(project, 'video', 'V2', 'inset0', 'inset1', duration_ms=300)
    project.validate()
    return project


def request(project, output, *, pixel_format='yuv444p', quality=0, encoder='libx264', start=0., duration=1.5):
    settings = RenderSettings(encoder=encoder, preset='p4' if encoder.endswith('_nvenc') else 'ultrafast',
                              quality=quality, pixel_format=pixel_format, width=SIZE[0], height=SIZE[1],
                              fps=RATE, audio_codec='aac', audio_sample_rate=48000)
    return ExportRequest(project, output, settings, start, duration, duration, 'auto',
                         False, True, 1, '', encoder).build()


def rgb(image):
    converted = image.convertToFormat(QImage.Format_RGBA8888)
    return np.frombuffer(converted.constBits(), np.uint8).reshape(image.height(), image.width(), 4)[:, :, :3].copy()


def decoded(path):
    """Independent decode. Preserve the declared BT.709 matrix and exact PTS."""
    from ..playback.video_decode_worker import display_bgra
    pictures = []
    with av.open(str(path)) as movie:
        stream = movie.streams.video[0]
        tags = stream.codec_context.colorspace, stream.codec_context.color_range
        for i, frame in enumerate(movie.decode(video=0)):
            if frame.pts * frame.time_base != Fraction(i, RATE):
                raise AssertionError(f'video PTS at {i} = {frame.pts * frame.time_base}')
            w, h, data = display_bgra(frame, 1., SIZE)
            pictures.append(np.frombuffer(data, np.uint8).reshape(h, w, 4)[:, :, 2::-1].copy())
    with av.open(str(path)) as movie:
        stream = movie.streams.audio[0]
        sound_duration = float(stream.duration * stream.time_base)
        samples = []
        for block in movie.decode(audio=0):
            if block.pts * block.time_base != Fraction(sum(len(part) for part in samples), 48000):
                raise AssertionError('audio PTS gap')
            samples.append(block.to_ndarray()[0])
        waveform = np.abs(np.concatenate(samples))
        peaks = np.where(waveform > .10)[0]
        pulses = peaks[np.r_[True, np.diff(peaks) > 2400]] / 48 if len(peaks) else []
    return np.stack(pictures), dict(tags=tags, audio_duration=sound_duration, pulses_ms=list(pulses))


def frame_numbers(pictures):
    cells = [pictures[:, 8:19, 10+i*32:26+i*32].mean((1, 2, 3)) for i in range(6)]
    return ((np.stack(cells, 1) > 125) << np.arange(6)).sum(1).tolist()


def preview_frames(ffmpeg, project, scene, indices=range(COUNT)):
    """Seek through the real Studio layer resolver, widget and follower subprocesses."""
    from types import SimpleNamespace
    from time import monotonic
    from PySide6.QtTest import QTest
    from ..playback.unified_captions import from_revision
    from ..projects.studio_revisions import StudioRevisionStore
    from ..playback import space_composer
    from ..studio.studio_video_flow import StudioVideoFlowMixin
    from ..studio.video_keyframe_editor import bind_video_clock
    if space_composer._engine(True) is None:
        raise RuntimeError('GPU adapter unavailable')
    page = SimpleNamespace(project=project, _video_transform_preview_overrides={}, _video_effects_preview_overrides={},
                           _preview_media_path=lambda path: path, _overlay_playback_path=lambda path, **options: path,
                           _past_verified_source_end=lambda *args: False, _explicit_project_seek=False)
    page._multitrack_preview_layers = lambda ms: StudioVideoFlowMixin._multitrack_preview_layers(page, ms)
    bind_video_clock(page)
    track = from_revision(ffmpeg, StudioRevisionStore(project).render, SIZE, RATE, COUNT, lambda: False)
    scene.resize(*SIZE)
    for i in indices:
        ms = round(i*1000/RATE)
        rows = page._multitrack_preview_layers(ms)
        scene.set_composition(rows, paused=True, rate=1., audio_master_track_id='', base_track_id=rows[0]['track_id'],
                              volume=0., project_ms=ms, caption_track=track)
        deadline = monotonic()+10
        while True:
            QTest.qWait(5)
            scene._render_composition()
            if scene._unified_route == ('pause', 'wgpu'):
                break
            if monotonic() > deadline:
                raise AssertionError((i, scene._unified_route, scene.telemetry()[-3:]))
        yield i, scene._rendered_frames[0].copy(), scene._unified_frame


def replay(worker, scene, ready):
    """Deliver the live decoder's exact buffers to the off-GUI production worker."""
    worker.configure(None)
    rows, frames = [], []
    for layer in scene._layers:
        frame = scene._players[layer['clip_id']].last_frame
        rows.append(dict(layer, path=frame.path, generation=frame.generation, decode_epoch=frame.epoch))
        frames.append(frame)
    ready.clear()
    worker.configure(dict(size=SIZE, display_rect=(0, 0, *SIZE), base=True, project_ms=scene._project_ms,
                          layers=rows, render_fps=RATE, unified_stack=True, caption_track=scene._caption_track))
    for row, frame in zip(rows, frames):
        worker.receive(row['clip_id'], frame)
    if not ready.wait(4):
        raise AssertionError((scene._project_ms, getattr(worker, '_unified_route', None)))


def release_scene(scene):
    scene.clear()
    scene.close()
    scene.deleteLater()
