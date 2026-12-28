"""Captions that libass draws keep their colours and their clock in every export (2026-12-28).

FFmpeg 9 follows "YCbCr Matrix: TV.709" on RGB and full-range pictures too, so white came out as 236 beside a
gradient caption, in saved pictures and on full-range footage. And a film part that began inside a caption
started its fade, movement or keyframes over. Real exports with the shipped FFmpeg, read back frame by frame."""
import subprocess
from types import SimpleNamespace

import numpy as np
import pytest

from twobyteasr.caption_style.effect_dsl import validate_effect
from twobyteasr.exports import studio_render
from twobyteasr.exports.studio_render import RenderJob, RenderSettings, build_render_command, run_render_job
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, SubtitleStyle
from twobyteasr.recognition.onscreen_text import OnscreenItem, cue_fields
from twobyteasr.rendering.advanced_renderer import AdvancedRendererBackend
from twobyteasr.rendering.ass_compiler import compile_ass
from twobyteasr.system.platform_media import ffmpeg_tool
from twobyteasr.system.processes import run_hidden_subprocess
from tests.test_onscreen_plate_with_animation_20261227 import EFFECTS

WIDTH, HEIGHT, FPS, LENGTH = 320, 180, 25, 4000
GREY = (128, 128, 128)
# Plates are plain areas of a caption's own colour: no font decides what is read here.
PLATES = {'#112233': (.05, .1, .4, .2), '#FFFFFF': (.55, .1, .4, .2)}
GRADIENT = dict(name='g', engine='remotion', motion=dict(mode='none'), colors=dict(fill=dict(type='linear-gradient', stops=[
    dict(position=0, color='#FFFF0000'), dict(position=1, color='#FFFFFF00')])))
SOURCES = dict(video=['-pix_fmt', 'yuv420p', '-c:v', 'libx264'],
               full=['-vf', 'scale=out_range=pc,format=yuvj420p', '-color_range', 'pc', '-c:v', 'libx264'],
               rgb=['-pix_fmt', 'bgr24', '-c:v', 'libx264rgb'])


@pytest.fixture(scope='module')
def ffmpeg():
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    if not ffmpeg_tool().is_file():
        pytest.skip('bundled ffmpeg required')      # 6.1.1 of Ubuntu has neither the fault nor "-/filter_complex"
    yield str(ffmpeg_tool())
    del app


@pytest.fixture(scope='module')
def film(ffmpeg, tmp_path_factory):
    folder, made = tmp_path_factory.mktemp('films'), {}

    def make(source='video'):
        if source not in made:
            path = made[source] = folder/f'{source}.mp4'
            run_hidden_subprocess([ffmpeg, '-v', 'error', '-f', 'lavfi', '-i', f'color=c=0x808080:s={WIDTH}x{HEIGHT}:r={FPS}:d={LENGTH/1000}',
                                   *SOURCES[source], '-preset', 'ultrafast', '-qp', '4', str(path)],
                                  purpose='grey film', check=True, timeout=60)
        return made[source]
    return make


def project(path, *cues, gradient=False, moving=False):
    if gradient:
        cues = *cues, StudioCue('gradient', 200, 3800, 'GRADIENT', style_id='g', transform=dict(position_x=160, position_y=165))
    made = SubtitleProject(StudioMedia(str(path), duration_ms=LENGTH, width=WIDTH, height=HEIGHT), cues=list(cues))
    made.render_settings.update(play_res_x=WIDTH, play_res_y=HEIGHT)
    made.styles.append(SubtitleStyle('g', 'Gradient', font_size=20.))
    made.style_recipes['g'] = dict(GRADIENT, motion=dict(mode='explicit', entrance=dict(type='fade', duration_ms=300),
                                                         hold=dict(type='none'), exit=dict(type='none'))) if moving else GRADIENT
    made.effects['in_and_out'] = validate_effect(dict(entry=dict(type='fade', duration=1200), exit=dict(type='slide', duration=600)))
    made.studio_state['auto_subtitle_stacking'] = False
    made.validate()
    return made


def signs():
    for number, (colour, box) in enumerate(PLATES.items()):
        fields, looks = cue_fields(OnscreenItem('i', 200, 3800, box, 200), WIDTH, HEIGHT, 'median', colour)
        yield StudioCue(f'sign{number}', 200, 3800, 'i', effect_id='none', transform=fields, appearance_override=looks)


def cut_graph(path):
    clips = [dict(id=name, asset_id='film', timeline_in_ms=begin, timeline_out_ms=end, source_in_ms=source,
                  source_out_ms=source+end-begin, playback_rate=1, enabled=True)
             for name, begin, end, source in (('A', 0, 2000, 0), ('B', 2000, LENGTH-400, 2400))]
    return dict(width=WIDTH, height=HEIGHT, fps=float(FPS), duration_ms=LENGTH-400, audio_mix=[], clip_transitions=[],
                media_pool=[dict(asset_id='film', canonical_source=str(path),
                                 video_metadata=dict(has_video=True, width=WIDTH, height=HEIGHT, fps=float(FPS)))],
                video_tracks=[dict(id='V1', enabled=True, z_index=0, clips=clips)])


def job_for(path, output, *, start=0, end=LENGTH-400, graph=None, captions=''):
    return RenderJob(str(path), captions, str(output), RenderSettings(
        encoder='libx264', preset='ultrafast', quality_mode='cq', quality=4, width=WIDTH, height=HEIGHT, fps=float(FPS),
        audio_codec='none'), start_seconds=start/1000, duration_seconds=(end-start)/1000, video_graph=graph)


def pictures(ffmpeg, path):
    raw = run_hidden_subprocess([ffmpeg, '-v', 'error', '-i', str(path), '-vf', 'scale=out_range=pc,format=rgb24', '-f', 'rawvideo', '-'],
                                purpose='read exported pictures', capture_output=True, check=True, timeout=60).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, HEIGHT, WIDTH, 3).astype(int)


def assert_colours(picture, tolerance):
    for colour, (x, y, width, height) in PLATES.items():
        wanted = [int(colour[at:at+2], 16) for at in (1, 3, 5)]
        for at in (.1, .9):     # both ends of the plate, clear of its letter
            seen = picture[round((y+height/2)*HEIGHT), round((x+width*at)*WIDTH)]
            assert abs(seen-wanted).max() <= tolerance, (colour, seen.tolist())
    assert abs(picture[90, 160]-GREY).max() <= 3        # the film itself


# -- colours ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize('source, gradient, cut', [
    ('video', True, False), ('video', True, True), ('full', True, False), ('rgb', True, False),
    ('video', False, False), ('full', False, False), ('full', False, True), ('rgb', False, False)])
def test_a_film_shows_the_colours_that_were_chosen(ffmpeg, film, tmp_path, source, gradient, cut):
    path = film(source)
    made = project(path, *signs(), gradient=gradient)
    job = job_for(path, tmp_path/'out.mp4', graph=cut_graph(path) if cut else None)
    if gradient:
        AdvancedRendererBackend().render(made, ffmpeg, job)
    else:
        (tmp_path/'captions.ass').write_text(compile_ass(made), 'utf-8-sig')
        job.ass_path = str(tmp_path/'captions.ass')
        run_render_job(ffmpeg, job)
    shown = pictures(ffmpeg, job.output_path)
    assert len(shown) == 90
    for number in (20, 70):     # one on each side of the cut
        assert_colours(shown[number], 5)


@pytest.mark.parametrize('gradient', [False, True])
def test_a_saved_picture_shows_the_colours_that_were_chosen(ffmpeg, film, tmp_path, gradient):
    from PIL import Image
    from twobyteasr.exports.frame_export import save_project_frame
    empty = dict(width=WIDTH, height=HEIGHT, media_pool=[], video_tracks=[])
    save_project_frame(project(film(), *signs(), gradient=gradient), empty, 1000, str(tmp_path), 'still', ffmpeg=ffmpeg)
    with Image.open(next(tmp_path.glob('still*.png'))) as image:
        picture = np.asarray(image.convert('RGB')).astype(int)
    picture[90, 160] = GREY     # no film here
    assert_colours(picture, 1)


@pytest.mark.parametrize('source', SOURCES)
def test_only_footage_that_washes_captions_is_converted(ffmpeg, film, tmp_path, source):
    (tmp_path/'captions.ass').write_text(compile_ass(project(film(source), *signs())), 'utf-8-sig')
    job = job_for(film(source), tmp_path/'out.mp4', captions=str(tmp_path/'captions.ass'))
    command = build_render_command(ffmpeg, job, selected_encoder='libx264')
    chain = command[command.index('-vf')+1]
    assert chain.startswith('ass=' if source == 'video' else studio_render.CAPTION_PICTURE+',ass=')
    job.ass_path = ''
    command = build_render_command(ffmpeg, job, selected_encoder='libx264')
    assert command[command.index('-vf')+1].startswith('null')


@pytest.mark.parametrize('answer', [subprocess.TimeoutExpired('ffprobe', 20), OSError('gone'), '', '{"streams": []}'])
def test_a_probe_without_an_answer_changes_nothing(tmp_path, monkeypatch, answer):
    def probe(command, **_kwargs):
        if isinstance(answer, Exception):
            raise answer
        return SimpleNamespace(stdout=answer)
    monkeypatch.setattr(studio_render, '_run_probe', probe)
    for name in ('ffmpeg', 'ffprobe', 'ffprobe.exe', 'film.mp4', 'captions.ass'):
        (tmp_path/name).write_bytes(b'x')
    job = job_for(tmp_path/'film.mp4', tmp_path/'out.mp4', captions=str(tmp_path/'captions.ass'))
    command = build_render_command(tmp_path/'ffmpeg', job, selected_encoder='libx264')
    assert command[command.index('-vf')+1].startswith('ass=')


# -- the clock ----------------------------------------------------------------------------------------------

def lively():
    path = dict(position_x=[[0, 60, 'linear'], [2800, 260, 'linear']])
    return [StudioCue('keys', 400, 3400, 'MOVES', effect_id='none',
                      transform=dict(position_x=60, position_y=50, language_layers=dict(original=dict(keyframes=path)))),
            StudioCue('fade', 400, 3400, 'FADES', effect_id='in_and_out', transform=dict(position_x=160, position_y=110))]


@pytest.mark.parametrize('route', ['still', 'cut', 'two_processes', 'moving', 'moving_cut'])
def test_a_part_of_a_film_goes_on_with_its_captions(ffmpeg, film, tmp_path, monkeypatch, route):
    backend = AdvancedRendererBackend()
    if route.startswith('moving') and not backend.status().available:
        pytest.skip('caption renderer required')
    if route == 'two_processes':
        from twobyteasr.exports import static_caption_fallback
        monkeypatch.setattr(static_caption_fallback, 'parallel_workers', lambda job: 2)
    graph = cut_graph(film()) if route in ('cut', 'two_processes', 'moving_cut') else None

    def export(name, start, end):
        job = job_for(film(), tmp_path/f'{name}.mp4', start=start, end=end, graph=graph)
        backend.render(project(film(), *lively(), gradient=True, moving=route.startswith('moving')), ffmpeg, job)
        if route == 'two_processes':
            assert job.completion_metadata['parallel_segments'] == 2
        return pictures(ffmpeg, job.output_path)
    whole, part = export('whole', 0, LENGTH-400), export('part', 1200, 3200)
    assert len(part) == 50
    different = lambda a, b: int((abs(a-b).max(axis=2) > 40).sum())
    assert different(whole[30], whole[79]) > 200            # the captions do move in between
    # The end of the part cuts through the caption that slides out: it must not hurry either.
    assert [different(part[number], whole[30+number]) for number in range(50)] == pytest.approx([0]*50, abs=12)


@pytest.mark.parametrize('effect', EFFECTS)
def test_a_part_burns_the_events_of_the_whole_film(effect):
    from twobyteasr.rendering.advanced_renderer import native_captions
    made = project('film.mp4', *lively(), StudioCue('later', 3500, 3900, 'LATER'))
    made.effects['in_and_out'] = validate_effect(EFFECTS[effect])
    whole = [line for line in compile_ass(made).splitlines() if 'LATER' not in line and 'later' not in line]
    part = compile_ass(native_captions(made, 1200, 3200)).splitlines()
    dialogue = lambda lines: [line for line in lines if line.startswith('Dialogue:')]
    assert len(dialogue(part)) > 2 and dialogue(part) == dialogue(whole)
