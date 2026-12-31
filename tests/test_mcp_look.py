"""An AI looks at the edit (2026-12-22): stills, a strip and a short checked film, asked for as a client asks for them.

The tools are called as the stdio process declares them, so an answer holds the pictures a client gets. The film is a
real one: a lossless pattern in a Studio page, drawn by the export's own painter.
"""
from __future__ import annotations

import base64
import io
import json
import math
import os
import threading
import time
from contextlib import contextmanager

import av
import numpy as np
import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QObject  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from twobyteasr.local_mcp.mcp_bridge import BridgeError  # noqa: E402

from .layer_parity import FPS, SIZE, pattern, rgb_of, write_movie  # noqa: E402
from .studio_layers import planted, add_adjustment, clip_with, opened, studio, write  # noqa: E402


def ffmpeg():
    from twobyteasr.system.platform_media import ffmpeg_tool
    path = ffmpeg_tool()
    if not path.is_file():
        pytest.skip('no FFmpeg in tools/ffmpeg')
    return path


class Tools:
    """The declared tools by name, answered by the bridge of this process; ``pictures`` keeps the last images."""

    def __init__(self, page, bridge):
        from twobyteasr.local_mcp.production_look_tools import register_look_tools
        self.page, self.bridge, self._tools, self.pictures = page, bridge, {}, []
        register_look_tools(self, self._asked)

    def tool(self, annotations):
        return lambda function: self._tools.setdefault(function.__name__, function)

    def _asked(self, method, ctx=None, **params):
        QApplication.processEvents()
        return self.bridge._production_call(method, params)

    def __call__(self, name, **args):
        answer = self._tools[name](None, **args)
        if isinstance(answer, dict):
            return answer
        assert [block.type for block in answer.content] == ['text']+['image']*(len(answer.content)-1)
        self.pictures = [base64.b64decode(block.data) for block in answer.content[1:]]
        self.sent = sum(len(getattr(block, 'data', None) or block.text) for block in answer.content)
        return json.loads(answer.content[0].text)

    def shown(self, number=0):
        from PIL import Image
        return np.asarray(Image.open(io.BytesIO(self.pictures[number])).convert('RGB')).astype(int)

    def finished(self, job, within=120):
        until = time.monotonic()+within
        while job['status'] in ('queued', 'running', 'cancelling'):
            assert time.monotonic() < until, job
            QApplication.processEvents()
            time.sleep(.01)
            job = self.bridge._production_call('get_job', dict(job_id=job['job_id']))
        return job


def settled(page):
    """Wait until the page has read what the film is made of; it writes that into the project."""
    until = time.monotonic()+20
    while page.project.media.fingerprint in ('layers', 'look'):
        assert time.monotonic() < until
        QApplication.processEvents()
        time.sleep(.01)
    for _turn in range(5):
        QApplication.processEvents()


@contextmanager
def bridged(page):
    from twobyteasr.local_mcp import mcp_common as common
    from twobyteasr.local_mcp.mcp_bridge import McpBridge
    window = QObject()
    window.studio_page = page
    bridge = McpBridge(window)
    bridge.settings = dict(common.DEFAULTS, enabled=True)       # reading only: 允许修改 is off
    bridge._page()
    try:
        yield Tools(page, bridge)
    finally:
        if getattr(bridge, '_production', None) is not None:
            bridge._production.stop('test')


@pytest.fixture
def settings(tmp_path, monkeypatch):
    from twobyteasr.local_mcp import mcp_common as common
    monkeypatch.setattr(common, 'settings_root', lambda: tmp_path/'settings')
    return tmp_path/'settings'


@pytest.fixture
def look(settings, tmp_path, monkeypatch):
    ffmpeg()
    with studio(tmp_path, monkeypatch) as page, bridged(page) as tools:
        yield tools


def refused(tools, name, **args):
    with pytest.raises(BridgeError) as error:
        tools(name, **args)
    assert error.value.code == 'bad_params'
    return str(error.value)


@pytest.fixture
def shapes():
    """The kernel draws shape layers; without a built one the stand-in of the shape tests does."""
    from twobyteasr.playback import content_layer
    if content_layer.available():
        yield
        return
    from .test_content_layer_hooks import BoxRenderer
    content_layer.forget()
    content_layer.renderer = BoxRenderer()
    try:
        yield
    finally:
        content_layer.renderer = None
        content_layer.forget()


def add_red_shape(page):
    """A red rectangle as large as the film above everything."""
    from twobyteasr.timeline.content_shapes import KEY
    from twobyteasr.timeline.media_generators import CreateGeneratorCommand, GeneratorSpec
    before = {clip.id for track in page.project.video_tracks for clip in track.clips}
    page.undo_stack.push(CreateGeneratorCommand(
        page.project, GeneratorSpec('shape', shape='rect', width=SIZE[0], height=SIZE[1], duration_ms=1000), 0, ''))
    clip, = [clip for track in page.project.video_tracks for clip in track.clips if clip.id not in before]
    layer = json.loads(json.dumps(clip.effects[KEY]))
    item = layer['doc']['items'][0]
    item['paths'][0].update(w=SIZE[0], h=SIZE[1])
    item['fill'].update(color='#ff0000', opacity=1.)
    clip.effects = dict(clip.effects, **{KEY: layer})
    return clip


def test_the_tools_are_listed_with_the_others():
    import asyncio
    from twobyteasr.local_mcp.mcp_stdio import build_server
    from twobyteasr.local_mcp.production_look import LOOK_OPERATIONS
    tools = {tool.name: tool for tool in asyncio.run(build_server().list_tools())}
    assert LOOK_OPERATIONS == {'look_at_timeline', 'render_preview'} <= set(tools)
    assert tools['look_at_timeline'].annotations.read_only_hint
    assert set(tools['look_at_timeline'].input_schema['properties']) == {'times_s', 'start_s', 'end_s', 'count', 'width', 'captions'}
    assert set(tools['render_preview'].input_schema['properties']) == {'start_s', 'end_s', 'height'}


def test_a_still_shows_the_composited_picture(look, shapes):
    source = pattern(12)[SIZE[1]//2, SIZE[0]//2]
    answer = look('look_at_timeline', times_s=[.5], captions=False)
    assert np.abs(look.shown()[SIZE[1]//2, SIZE[0]//2]-source).max() < 12       # the film as it is
    add_red_shape(look.page)
    answer = look('look_at_timeline', times_s=[.5])
    centre = look.shown()[SIZE[1]//2, SIZE[0]//2]
    assert centre[0] > 220 and centre[1:].max() < 40 and not (source[0] > 220 and source[1:].max() < 40)
    assert answer['pictures'] == [dict(time_s=.5, black=False, black_edges={})]
    assert answer['project_id'] == look.page.project.project_id and answer['revision'] == look.bridge.revision
    planted(look.page)


def test_a_still_is_what_the_frame_export_draws_with_captions_on_it(look, tmp_path):
    """Effects of an adjustment layer and the captions over them, pixel by pixel as 保存当前帧 writes it."""
    from PySide6.QtGui import QImage
    from twobyteasr.exports import timeline_stills
    from twobyteasr.exports.export_timeline import export_project_snapshot
    from twobyteasr.exports.frame_export import save_project_frame
    from twobyteasr.exports.video_export import capture_video_graph
    from twobyteasr.projects.project_snapshot import document_snapshot
    project = look.page.project
    _track, layer = add_adjustment(look.page)
    write(look.page, lambda working: vars(clip_with(working, layer.id)).update(effects=dict(layer.effects, fxStack=[
        dict(instance='blur', id='gaussian_blur', params=dict(amount=.7), keyframes={})])))
    saved = {}
    for captions in (True, False):
        saved[captions] = rgb_of(QImage(save_project_frame(
            export_project_snapshot(project), capture_video_graph(project), 520, tmp_path, 'direct', subtitles=captions,
            ffmpeg=ffmpeg())['path']))
        still, = timeline_stills.stills(document_snapshot(project), [520], width=SIZE[0], captions=captions,
                                        cancelled=lambda: False)
        assert np.array_equal(rgb_of(still.image), saved[captions])
    assert np.abs(saved[True]-saved[False]).max() > 100                          # there is a caption
    assert np.abs(saved[False]-pattern(13)).max() > 20                           # and there is a blur


def test_a_strip_is_one_picture_with_times(look):
    answer = look('look_at_timeline', start_s=0, end_s=1, count=6, width=600)
    assert len(look.pictures) == 1 and look.shown().shape[1] <= 600
    times = [cell['time_s'] for cell in answer['pictures']]
    assert len(times) == 6 and times == sorted(set(times)) and times[0] == 0 and times[-1] < 1
    whole, columns = look.shown(), answer['columns']
    high, wide = whole.shape[0]//(6//columns), whole.shape[1]//columns
    for number in range(6):                                                      # every cell has its label in the corner
        corner = whole[(number//columns)*high+6:, (number % columns)*wide+4:][:14, :30]
        assert corner.min() < 60 and corner.max() > 200
    assert np.abs(whole[:high-8, :wide-8]-whole[-high+8:, -wide+8:]).max() > 20 or columns == 6


def test_limits(look):
    assert '12' in refused(look, 'look_at_timeline', times_s=[number/20 for number in range(13)])
    assert '12' in refused(look, 'look_at_timeline', start_s=0, end_s=1, count=13)
    assert '1280' in refused(look, 'look_at_timeline', times_s=[.5], width=1281)
    assert '30' in refused(look, 'render_preview', start_s=0, end_s=31)
    assert '1 秒' in refused(look, 'look_at_timeline', times_s=[1.5])                # the film is one second long
    refused(look, 'look_at_timeline')
    refused(look, 'look_at_timeline', times_s=[.5], start_s=0, end_s=1)
    refused(look, 'look_at_timeline', start_s=.8, end_s=.2)
    refused(look, 'render_preview', start_s=.8, end_s=.2)


def test_looking_changes_nothing(look):
    project, stack = look.page.project, look.page.undo_stack
    settled(look.page)
    before = json.dumps(project.to_dict(), ensure_ascii=False, sort_keys=True, default=str)
    state = look.bridge.revision, stack.count(), stack.index()
    assert not look.bridge.settings['allow_edits']
    look('look_at_timeline', times_s=[.2, .6])
    look('look_at_timeline', start_s=0, end_s=1, count=4)
    job = look.finished(look('render_preview', start_s=0, end_s=1, height=270))
    assert job['status'] == 'completed', job['error']
    assert (look.bridge.revision, stack.count(), stack.index()) == state
    assert json.dumps(project.to_dict(), ensure_ascii=False, sort_keys=True, default=str) == before


def test_the_notice_appears_once(look, settings):
    status = look.page.save_state
    settled(look.page)
    status.setText('已保存')
    refused(look, 'look_at_timeline', times_s=[99])
    assert status.text() == '已保存'                                                # nothing was sent
    look('look_at_timeline', times_s=[.5])
    assert 'AI 服务' in status.text()
    status.setText('已保存')
    look('look_at_timeline', times_s=[.5])
    with bridged(look.page) as later:                                            # the app was started again
        later('look_at_timeline', times_s=[.5])
    assert status.text() == '已保存'


def test_twelve_busy_pictures_stay_under_what_a_client_takes(settings, tmp_path, monkeypatch):
    ffmpeg()
    noise = np.random.default_rng(7).integers(0, 255, (25, SIZE[1], SIZE[0], 3), np.uint8)
    with studio(tmp_path, monkeypatch, picture=lambda index: noise[index]) as page, bridged(page) as tools:
        answer = tools('look_at_timeline', times_s=[number/13 for number in range(12)], width=1280)
        assert len(tools.pictures) == len(answer['pictures']) == 12
        assert tools.sent < 1_500_000


def test_two_stills_at_a_time(look, monkeypatch):
    from twobyteasr.exports import frame_export
    drawing, most, real, lock = [0], [0], frame_export.save_project_frame, threading.Lock()

    def counted(*args, **values):
        with lock:
            drawing[0] += 1
            most[0] = max(most[0], drawing[0])
        try:
            return real(*args, **values)
        finally:
            with lock:
                drawing[0] -= 1
    monkeypatch.setattr(frame_export, 'save_project_frame', counted)
    answer = look('look_at_timeline', times_s=[number/10 for number in range(8)])
    assert [cell['time_s'] for cell in answer['pictures']] == [number/10 for number in range(8)]
    assert most[0] == 2


def test_a_dark_scene_has_no_black_edge():
    from twobyteasr.exports.timeline_stills import black_of
    dim = np.linspace(5, 40, 100)[:, None].repeat(160, 1).astype(np.uint8)          # darkened from the top: 5, 5, 5, 6, 6 …
    assert black_of(dim) == (False, {})
    dim[:, :8] = 0
    assert black_of(dim) == (False, {'left': 5.})


def test_black_pictures_and_edges_are_told(look):
    project = look.page.project
    clip = project.video_tracks[0].clips[0]
    clip.transform.scale_x = clip.transform.scale_y = .8
    answer = look('look_at_timeline', times_s=[.5])                              # the caption lies on the lower edge
    edges = answer['pictures'][0]['black_edges']
    assert set(edges) == {'left', 'right', 'top', 'bottom'} and all(abs(value-10) < .5 for value in edges.values())
    clip.transform.opacity = 0.
    assert look('look_at_timeline', times_s=[.5])['pictures'] == [dict(time_s=.5, black=True, black_edges={})]
    planted(look.page)


def test_old_files_go_after_three_days_but_only_our_own(look, settings):
    folder = settings/'mcp'/'look'
    folder.mkdir(parents=True)
    old, recent, foreign = folder/f'{"a"*32}-0.jpg', folder/f'{"b"*32}.mp4', folder/'我的笔记.txt'
    for path, days in ((old, 4), (recent, 2), (foreign, 40)):
        path.write_bytes(b'x')
        os.utime(path, (time.time()-days*86400,)*2)
    look('look_at_timeline', times_s=[.5])
    assert not old.exists() and recent.exists() and foreign.exists()


# ---------------------------------------------------------------- the short film

SECONDS = 3
REPEATED = 20, 21, 50                    # frames that show the picture before them again


def tone(path):
    """Quiet, with half a second at -12 dBFS from 1.2 s on."""
    import wave
    rate = 48_000
    at = np.arange(SECONDS*rate)/rate
    level = np.where((at >= 1.2) & (at < 1.7), 10**(-12/20), 10**(-40/20))
    samples = np.round(level*np.sin(2*math.pi*1000*at)*32767).astype('<i2')
    with wave.open(str(path), 'wb') as output:
        output.setnchannels(2)
        output.setsampwidth(2)
        output.setframerate(rate)
        output.writeframes(np.repeat(samples, 2).tobytes())
    return path


def moving(index):
    """The pattern with a grid that runs to the right, so that every frame differs from the one before."""
    order = [number for number in range(SECONDS*FPS)]
    for number in REPEATED:
        order[number] = order[number-1]
    return np.roll(np.tile(pattern(0)[:, ::3], (1, 3, 1)), order[index]*9, axis=1)


@pytest.fixture
def film(settings, tmp_path, monkeypatch):
    """Three seconds of picture and sound at 80 % of the canvas; three of its frames are repeats."""
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
    from twobyteasr.projects.studio_project_controller import save_project
    from twobyteasr.system.processes import run_hidden_subprocess
    QApplication.instance() or QApplication([])
    picture = write_movie(tmp_path/'picture.mkv', frames=SECONDS*FPS, picture=moving)
    movie, sound = tmp_path/'film.mkv', tone(tmp_path/'tone.wav')
    run_hidden_subprocess([str(ffmpeg()), '-v', 'error', '-i', str(picture), '-i', str(sound), '-c:v', 'copy', '-c:a', 'pcm_s16le',
                           str(movie)], check=True, timeout=30, purpose='look fixture')
    project = SubtitleProject(media=StudioMedia(str(movie), movie.name, SECONDS*1000, 'look', width=SIZE[0], height=SIZE[1]),
                              cues=[StudioCue('cue', 0, 900, '看画面')])
    project.validate()
    project.media_pool[0].video_metadata.update(has_video=True, width=SIZE[0], height=SIZE[1], fps=FPS)
    project.media_pool[0].audio_metadata.update(has_audio=True)
    clip = project.video_tracks[0].clips[0]
    clip.transform.scale_x = clip.transform.scale_y = .8
    path = save_project(project, tmp_path/'look.2byteproj')
    with opened(path, monkeypatch) as page, bridged(page) as tools:
        tools.sound = sound
        yield tools


def test_the_film_reports_repeats_edges_and_loudness(film):
    from twobyteasr.media.sound_levels import loudest
    job = film.finished(film('render_preview', start_s=0, end_s=SECONDS, height=270))
    assert job['status'] == 'completed', job['error']
    found = job['result']
    with av.open(found['path']) as container:
        frames = [frame.to_ndarray(format='rgb24') for frame in container.decode(video=0)]
    assert found['frames'] == len(frames) == SECONDS*FPS and frames[0].shape[:2] == (270, 480)
    assert found['repeated'] == [number/FPS for number in REPEATED]
    assert found['longest_repeat_s'] == 2/FPS
    assert found['black_edges'] == [[0., float(SECONDS)]] and found['black'] == []
    level, _at = loudest(film.sound, ffmpeg=ffmpeg())
    assert abs(found['loudest_db']-level) < .5 and abs(found['peak_db']+12) < 1


def test_a_part_of_the_film_is_told_in_timeline_seconds(film):
    job = film.finished(film('render_preview', start_s=1.4, end_s=2.4, height=270))
    assert job['status'] == 'completed', job['error']
    found = job['result']
    assert found['frames'] == FPS and found['repeated'] == [2.] and found['black_edges'] == [[1.4, 2.4]]


def test_a_cancelled_film_leaves_nothing(film, settings):
    job = film('render_preview', start_s=0, end_s=SECONDS)
    film.bridge._production_call('cancel_job', dict(job_id=job['job_id']))
    job = film.finished(job)
    assert job['status'] == 'cancelled'
    assert [path for path in (settings/'mcp'/'look').rglob('*') if path.is_file()] == []


def changes(*pictures):
    """How much every frame differs from the one before, when picture ``n`` is held for ``pictures[n]`` frames."""
    return [value for held in pictures for value in [6.]+[0.]*(held-1)][1:]


def test_only_a_hold_that_stands_out_is_a_repeat():
    from twobyteasr.exports.timeline_stills import repeats
    assert repeats(changes(*[1]*40, 2, *[1]*40), 60) == [(40, 1)]
    assert repeats(changes(*[2]*60), 60) == []                                   # 30 pictures a second in a film of 60
    assert repeats(changes(*[2, 3]*40), 60) == []                                # 24 of them
    assert repeats(changes(*[2]*30, 5, *[2]*30), 60) == [(60, 4)]
    assert repeats([0.]*200, 60) == []                                           # a photo: nothing moves
    assert repeats(changes(*[1]*60, 120, *[1]*60), 60) == [(60, 119)]            # a card, or a freeze
    assert repeats([.2]*60+[0.]*3+[.2]*60, 60) == []                             # hardly anything moves
    assert repeats([.2]*60+[9., 9., 9., 0., 0., 9., 9., 9.]+[.2]*60, 60) == [(63, 2)]      # one short hit in a quiet scene
    assert repeats(changes(*[60]*5), 60) == []                                   # photos one after another
