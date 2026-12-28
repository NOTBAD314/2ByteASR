"""2026-12-27: every CPU export route shows the cut on the same frame.

Cuts are stored in whole milliseconds. Frame 2 at 30 fps starts at 66.667 ms and is stored as 67,
so ``ceil`` put the cut on frame 3: the export showed one picture that had been cut away, and one
picture too many at the end. The rule chosen on 2026-12-26: a cut within half a millisecond of a
frame edge is that edge. Real exports of numbered pictures below; libx264, so no graphics card.
"""
from copy import deepcopy
from fractions import Fraction
import math
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from twobyteasr.exports.studio_render import RenderJob, RenderSettings, run_render_job
from twobyteasr.system.platform_media import ffmpeg_tool
from twobyteasr.system.processes import run_hidden_subprocess

SIZE = 64
RATES = [Fraction(24000, 1001), 24, 25, Fraction(30000, 1001), 30, 50, Fraction(60000, 1001), 60, 120]
GRADE = dict(colorGradeV1=dict(version=1, temperature=.25))
CORNER = dict(id='m', feather=0, expand=0, invert=False, start_ms=367, end_ms=467)


def shape(kind, *coords):
    return [dict(ms=367, manual=True, ease='linear', shape=dict(kind=kind, coords=list(coords)))]


COVER = dict(CORNER, use='cover', keys=shape('rect', 0, 0, .17, .17))
ROUND = dict(CORNER, use='cover', keys=shape('ellipse', -.1, -.1, .3, .3))
BOX = dict(id='r', enabled=True, start_ms=367, end_ms=467, kind='solid', color='#ffffff',
           keyframes=[dict(t=367, x=0, y=0, w=.17, h=.17)])
ROUTES = dict(plain={}, grade=GRADE, blend=dict(blendMode='screen'), cover=dict(object_masks=[COVER]),
              round=dict(object_masks=[ROUND]), box=dict(redactions=[BOX]),
              box_blend=dict(redactions=[BOX], blendMode='screen'))


@pytest.fixture(scope='module')
def ffmpeg():
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    if not ffmpeg_tool().is_file():
        pytest.skip('bundled ffmpeg required')      # 6.1.1 of Ubuntu drops painted frames, before this change too
    yield Path(ffmpeg_tool())
    del app


@pytest.fixture(scope='module')
def film(ffmpeg, tmp_path_factory):
    """Pictures that carry their number: left half number % 8, right half number // 8."""
    folder, made = tmp_path_factory.mktemp('films'), {}

    def make(fps='30', suffix='.mp4'):
        if (fps, suffix) not in made:
            pictures = np.zeros((60, SIZE, SIZE), np.uint8)
            for number, picture in enumerate(pictures):
                picture[:, :SIZE//2], picture[:, SIZE//2:] = 60 + number % 8*24, 60 + number//8*24
            path = made[fps, suffix] = folder/f'{len(made)}{suffix}'
            run_hidden_subprocess([str(ffmpeg), '-v', 'error', '-f', 'rawvideo', '-pix_fmt', 'gray', '-s', f'{SIZE}x{SIZE}',
                '-r', fps, '-i', '-', '-c:v', 'libx264', '-preset', 'ultrafast', '-qp', '0', '-pix_fmt', 'yuv420p', str(path)],
                input=pictures.tobytes(), purpose='numbered film', check=True, timeout=30)
        return made[fps, suffix]
    return make


def clip(name, begin, end, source, *, rate=1, **more):
    more = deepcopy(more)       # like a captured project, no two clips share their settings
    return dict(id=name, asset_id='film', timeline_in_ms=begin, timeline_out_ms=end, source_in_ms=source,
                source_out_ms=source + round((end-begin)*rate), playback_rate=rate, enabled=True, **more)


def cut(effects=None):
    """Pictures 0 1 | 11 12 13: the film without its pictures 2 to 10."""
    return [clip('A', 0, 67, 0), clip('B', 67, 167, 367, effects=effects or {})]


@pytest.fixture
def export(ffmpeg, tmp_path):
    def run(path, clips, milliseconds, *, fps=30, source_fps=30, start=0, captions='', context=None):
        graph = dict(width=SIZE, height=SIZE, fps=float(fps), duration_ms=clips[-1]['timeline_out_ms'], audio_mix=[], clip_transitions=[],
                     media_pool=[dict(asset_id='film', canonical_source=str(path),
                                      video_metadata=dict(has_video=True, width=SIZE, height=SIZE, fps=float(source_fps)))],
                     video_tracks=[dict(id='V1', enabled=True, z_index=0, clips=clips)])
        output = tmp_path/f'{len(list(tmp_path.iterdir()))}.mp4'
        job = RenderJob(str(path), captions, str(output), RenderSettings(encoder='libx264', preset='ultrafast', quality_mode='cq',
                        quality=4, width=SIZE, height=SIZE, fps=float(fps), audio_codec='none'), start_seconds=start,
                        duration_seconds=milliseconds/1000, video_graph=graph, export_context=dict(context or {}))
        run_render_job(ffmpeg, job)
        raw = run_hidden_subprocess([str(ffmpeg), '-v', 'error', '-i', str(output), '-f', 'rawvideo', '-pix_fmt', 'yuv444p', '-'],
                                    purpose='read exported pictures', capture_output=True, check=True, timeout=30).stdout
        pictures = np.frombuffer(raw, np.uint8).reshape(-1, 3, SIZE, SIZE).astype(float)
        luma = (pictures[:, 0]-16)*255/219
        left, right = np.median(luma[:, 20:44, 6:26], (1, 2)), np.median(luma[:, 20:44, 38:58], (1, 2))
        return SimpleNamespace(
            job=job, numbers=[round((a-60)/24) + 8*round((b-60)/24) for a, b in zip(left, right)],
            marked=(abs(luma[:, 1:5, 1:5].mean((1, 2))-left) > 12).tolist(),
            warm=(abs(pictures[:, 2, 20:44, 6:26].mean((1, 2))-128) > 1.5).tolist())
    return run


@pytest.mark.parametrize('route', ROUTES)
def test_the_cut_shows_no_removed_picture_and_its_effect_starts_with_it(film, export, route):
    result = export(film(), cut(ROUTES[route]), 167)
    assert result.numbers == [0, 1, 11, 12, 13]
    behind_the_cut = [False, False, True, True, True]
    if route == 'grade':
        assert result.warm == behind_the_cut
    elif route not in ('plain', 'blend'):
        assert result.marked == behind_the_cut


@pytest.mark.parametrize('route', ['plain', 'grade', 'blend'])
def test_a_one_frame_caption_is_on_its_frame(film, export, tmp_path, route):
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, SubtitleStyle
    from twobyteasr.rendering.ass_compiler import compile_ass
    project = SubtitleProject(media=StudioMedia(str(film()), duration_ms=2000, width=SIZE, height=SIZE),
                              styles=[SubtitleStyle('s', 'S')], cues=[StudioCue('c', 67, 100, 'I', style_id='s')])
    lines = compile_ass(project).splitlines()
    # The compiled line with its own times; a filled corner in place of letters, which no font can change.
    lines = [line.rsplit(',,', 1)[0] + r',,{\an7\pos(0,0)\p1\bord0\shad0\fscx100\fscy100\1c&HFFFFFF&}m 0 0 l 400 0 400 300 0 300'
             if line.startswith('Dialogue:') else line for line in lines]
    captions = tmp_path/'captions.ass'
    captions.write_text('\n'.join(lines), 'utf-8-sig')
    result = export(film(), cut(ROUTES[route]), 167, captions=str(captions))
    assert result.numbers == [0, 1, 11, 12, 13]
    assert result.marked == [False, False, True, False, False]


@pytest.mark.parametrize('route', ['plain', 'grade', 'blend', 'cover', 'box'])
def test_a_gap_shorter_than_a_frame_neither_shows_a_removed_picture_nor_an_uncovered_one(film, export, route):
    clips = [clip('A', 0, 67, 0), clip('B', 77, 177, 367, effects=ROUTES[route])]
    result = export(film(), clips, 177)
    assert result.numbers[:4] == [0, 1, 11, 12]
    if route in ('cover', 'box'):
        assert result.marked[:4] == [False, False, True, True]


@pytest.mark.parametrize('route', ['plain', 'grade', 'blend'])
def test_a_range_that_starts_on_the_cut_starts_behind_it(film, export, route):
    assert export(film(), cut(ROUTES[route]), 100, start=.067).numbers == [11, 12, 13]


@pytest.mark.parametrize('source,suffix,fps', [('24000/1001', '.mp4', 30), ('60', '.mp4', 30), ('30000/1001', '.mp4', Fraction(30000, 1001)),
                                               ('25', '.mov', 25), ('30', '.mkv', 30)])
@pytest.mark.parametrize('route', ['plain', 'blend'])
def test_the_first_picture_is_the_one_that_was_cut_on(film, export, source, suffix, fps, route):
    rate, clips, at = Fraction(source), [], 0
    for number, first in enumerate((3, 20, 7, 31, 14)):
        begin, at = at, at+3
        clips.append(clip(f'c{number}', round(begin*1000/fps), round(at*1000/fps), round(first*1000/rate),
                          effects=ROUTES[route]))
    result = export(film(source, suffix), clips, clips[-1]['timeline_out_ms'], fps=fps, source_fps=rate)
    assert result.numbers == [first + math.floor(step*rate/fps + Fraction(1, 1000))
                              for first in (3, 20, 7, 31, 14) for step in range(3)]


def test_parallel_parts_show_what_one_worker_shows(film, export, monkeypatch):
    import psutil
    monkeypatch.setattr('os.cpu_count', lambda: 16)
    monkeypatch.setattr(psutil, 'virtual_memory', lambda: SimpleNamespace(available=12*1024**3, total=32*1024**3))
    clips = [clip('A', 0, 67, 0, effects=GRADE), clip('B', 67, 400, 367, rate=1.5, effects=GRADE), clip('C', 400, 500, 1167, effects=GRADE)]
    alone = export(film(), clips, 500)
    parts = export(film(), clips, 500, context=dict(parallel_segments=2))
    assert parts.job.completion_metadata['parallel_selection']['segments'] == 2
    assert parts.numbers == alone.numbers == [0, 1, 11, 12, 14, 15, 17, 18, 20, 21, 23, 24, 35, 36, 37]
    assert all(alone.warm) and all(parts.warm)


def test_a_slow_clip_does_not_end_in_silence(ffmpeg, tmp_path):
    from twobyteasr.exports.audio_export import compile_audio_mix
    sound = tmp_path/'tone.wav'
    run_hidden_subprocess([str(ffmpeg), '-v', 'error', '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000:duration=4', str(sound)],
                          purpose='tone', check=True, timeout=30)
    layer = dict(source_path=str(sound), timeline_in_ms=0, timeline_out_ms=1000, source_in_ms=1000, source_out_ms=1250,
                 playback_rate=.25, gain_db=0)
    job = SimpleNamespace(start_seconds=0, duration_seconds=1., video_graph={}, export_context={}, settings=RenderSettings())
    inputs, filters, label = compile_audio_mix(ffmpeg, job, [layer], input_offset=0, audio_only=True, audio_verified=True)
    raw = run_hidden_subprocess([str(ffmpeg), '-v', 'error', *inputs, '-filter_complex', ';'.join(filters), '-map', label, '-ac', '1', '-ar', '48000',
                                 '-f', 'f32le', '-'], purpose='slow tone', capture_output=True, check=True, timeout=30).stdout
    samples = np.frombuffer(raw, np.float32)
    assert abs(len(samples)-48000) <= 1
    loud = lambda part: float(np.sqrt(np.mean(part**2)))
    assert loud(samples[-480:]) > .5*loud(samples[20000:28000])      # the last 10 ms


@pytest.mark.parametrize('fps', RATES)
def test_every_stored_frame_edge_is_that_frame(fps):
    from twobyteasr.exports.cut_frames import frame_count, frame_index
    fps = Fraction(fps)
    for first in (0, 7, 1000):
        for number in range(1, 5000, 7):
            stored = round((first+number)*1000/fps)
            assert frame_index(stored, first/fps, fps) == number
            assert frame_count(round(number*1000/fps)/1000, fps) == number


def test_a_cut_inside_a_frame_stays_where_it_is():
    from twobyteasr.exports.cut_frames import frame_index
    # Frame 2 at 30 fps starts at 66.667 ms.
    assert [frame_index(ms, 0, Fraction(30)) for ms in (66, 67, 68, 80, 99, 100, 101)] == [2, 2, 3, 3, 3, 3, 4]


@pytest.mark.parametrize('burned', [False, True])
@pytest.mark.parametrize('workers', [1, 2])
def test_drawn_captions_and_burned_ones_beside_them_are_on_their_frames(ffmpeg, tmp_path, monkeypatch, burned, workers):
    from twobyteasr.exports import static_caption_fallback
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, SubtitleStyle
    from twobyteasr.rendering.advanced_renderer import AdvancedRendererBackend
    from twobyteasr.rendering.ass_compiler import compile_ass
    source = tmp_path/'grey.mp4'
    run_hidden_subprocess([str(ffmpeg), '-v', 'error', '-f', 'lavfi', '-i', 'color=c=0x808080:s=320x180:r=30:d=2', '-c:v', 'libx264',
                           '-pix_fmt', 'yuv420p', str(source)], purpose='grey film', check=True, timeout=30)
    red = dict(type='linear-gradient', angle=0, stops=[dict(position=0, color='#FFFF0000'), dict(position=1, color='#FFFF0000')])
    project = SubtitleProject(media=StudioMedia(str(source), duration_ms=2000, width=320, height=180),
        styles=[SubtitleStyle('drawn', 'D', font_size=300, font_weight=700), SubtitleStyle('plain', 'P', font_size=300, primary_color='#FF0000')],
        cues=[StudioCue('a', 67, 100, 'III', style_id='drawn'), StudioCue('b', 133, 167, 'III', style_id='plain' if burned else 'drawn')])
    project.style_recipes['drawn'] = dict(name='D', engine='remotion', motion=dict(mode='none'), colors=dict(fill=red))
    project.validate()
    captions = tmp_path/'captions.ass'
    captions.write_text(compile_ass(project), 'utf-8-sig')
    graph = dict(width=320, height=180, fps=30, duration_ms=267, audio_mix=[], clip_transitions=[],
                 media_pool=[dict(asset_id='film', canonical_source=str(source), video_metadata=dict(has_video=True, width=320, height=180, fps=30.))],
                 video_tracks=[dict(id='V1', enabled=True, z_index=0, clips=[clip('A', 0, 67, 0), clip('B', 67, 267, 367)])])
    monkeypatch.setattr(static_caption_fallback, 'parallel_workers', lambda *args, **kwargs: workers)
    job = RenderJob(str(source), str(captions), str(tmp_path/'captioned.mp4'), RenderSettings(encoder='libx264', preset='ultrafast',
                    quality_mode='cq', quality=8, width=320, height=180, fps=30., audio_codec='none'), start_seconds=0,
                    duration_seconds=.267, video_graph=graph)
    AdvancedRendererBackend().render(project, ffmpeg, job)
    assert workers == 1 or job.completion_metadata['parallel_selection']['segments'] == 2
    raw = run_hidden_subprocess([str(ffmpeg), '-v', 'error', '-i', job.output_path, '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'],
                                purpose='read captioned pictures', capture_output=True, check=True, timeout=30).stdout
    pictures = np.frombuffer(raw, np.uint8).reshape(-1, 180, 320, 3).astype(int)
    reddish = ((pictures[..., 0]-pictures[..., 1]) > 60).sum((1, 2)) > 20
    assert reddish.tolist() == [False, False, True, False, True, False, False, False]


def test_a_drawn_caption_starts_on_the_frame_of_its_cut(tmp_path):
    from PIL import Image
    from twobyteasr.exports.static_caption_timeline import build_caption_timeline
    picture = tmp_path/'caption.png'
    Image.new('RGBA', (8, 8), (255, 255, 255, 255)).save(picture)
    layer = dict(path=picture, start=.067, end=.1, bounds=(0, 0, 8, 8))
    made = build_caption_timeline([layer], tmp_path, fps=30, duration=.2)
    assert [(first, last) for first, last, *_ in made['entries']] == [(0, 2), (2, 3), (3, 6)]
