"""Moving captions drawn in their own process: the same pixels, at the right time, and back to the app when it fails."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import sys
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from twobyteasr.caption_style.effect_dsl import validate_effect
from twobyteasr.caption_style.style_recipe import RecipeRoute
from twobyteasr.caption_style.visual_snapshot import build_visual_cue_snapshot
from twobyteasr.design.font_warmup import register_bundled_fonts
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.rendering import caption_motion_process as motion
from twobyteasr.rendering.caption_pixel_cache import device_rect, placed_rect
from twobyteasr.rendering.caption_playback_cache import PreparedCaption
from twobyteasr.rendering.caption_scene import CaptionScene, SceneRasterizer

SIZE = 640, 360
LETTERS = dict(entry=dict(type='char_wave'), exit=dict(type='char_drop_out'), loop=dict(type='loop_wave'))
windows = pytest.mark.skipif(sys.platform != 'win32', reason='the process is used on Windows only')


@pytest.fixture(scope='module', autouse=True)
def app():
    value = QApplication.instance() or QApplication([])
    register_bundled_fonts()            # as the app does at its start, and the process at its own
    yield value


def captions(text='画面和字幕一起走', effect=LETTERS):
    project = SubtitleProject(StudioMedia('none.mp4', duration_ms=9000, width=1920, height=1080),
                              cues=[StudioCue('c', 1000, 3000, text, 'S00', effect_id='m')])
    project.effects['m'] = validate_effect(dict(effect, motion_override=True))
    project.validate()
    snapshot = build_visual_cue_snapshot(project, 'c', width=1920, height=1080)
    return (('c', PreparedCaption(snapshot, snapshot.stable_hash(), RecipeRoute('native', ()))),)


class Owner:
    """Stands in for CaptionScene: copies what it gets and gives the file back."""

    def __init__(self, session):
        self.session, self.frames, self.errors, self.some = session, [], [], threading.Event()

    def motion_frame(self, frame):
        data = np.fromfile(self.session.path(frame), np.uint8, frame.width*frame.height*4)
        self.frames.append((frame, data.reshape(frame.height, frame.width, 4)))
        self.session.free(frame, time.perf_counter())
        self.some.set()
        return True

    def motion_failed(self, scene, error):
        self.errors.append((scene, error))
        self.some.set()


@pytest.fixture
def session(monkeypatch):
    monkeypatch.setenv('TWOBYTEASR_CAPTION_PROCESS', '1')
    value = motion.CaptionMotionSession()
    assert value.wait(), value.error
    yield value
    value.close()


def play(session, owner, folder, items, ms=1200., seconds=.4, rate=1., fps=60., window=(1000, 2999)):
    """Like the GUI: say what is on screen, then what time it is. Media time starts with the first picture."""
    session.warm(items, SIZE, stacking=True)
    scene = session.show(owner, folder, items, SIZE, stacking=True, fps=fps, window=window)
    owner.some.clear()
    end = time.monotonic() + 10
    while not owner.some.wait(.02) and time.monotonic() < end:
        session.move(scene, ms, time.perf_counter(), 0.)
    owner.began = began = time.perf_counter()
    session.move(scene, ms, began, rate)
    while time.perf_counter() - began < seconds + .25:
        time.sleep(.01)
        if time.perf_counter() - began < seconds:       # the GUI goes on saying what time it is
            session.move(scene, ms + (time.perf_counter()-began)*1000*rate, time.perf_counter(), rate)
    session.stop(scene)
    return scene


@windows
def test_the_process_draws_the_same_pixels_as_the_app(session, tmp_path):
    items, owner = captions(), Owner(session)
    play(session, owner, tmp_path/'caption-scenes', items)
    assert not owner.errors and len(owner.frames) > 8
    painter = SceneRasterizer()
    for frame, pixels in owner.frames[:: max(1, len(owner.frames)//5)]:
        image, _ = painter.frame(items, frame.ms, *SIZE, measure_cue_geometry=False)
        assert image.format() == QImage.Format_ARGB32_Premultiplied
        whole = np.ndarray((SIZE[1], SIZE[0], 4), np.uint8, buffer=image.constBits())
        box = slice(frame.y, frame.y+frame.height), slice(frame.x, frame.x+frame.width)
        assert np.array_equal(whole[box], pixels), frame.ms
        assert np.count_nonzero(whole[..., 3]) == frame.alpha_nonzero == np.count_nonzero(pixels[..., 3])


@windows
def test_frames_keep_the_film_time_and_never_go_back(session, tmp_path):
    items, owner = captions(), Owner(session)
    play(session, owner, tmp_path/'caption-scenes', items, ms=1200., seconds=.5)
    times = [frame.ms for frame, _ in owner.frames]
    assert times == sorted(set(times)), 'every frame once, in order'
    assert all(abs(ms*60/1000 - round(ms*60/1000)) < 1e-6 for ms in times), 'on the project frame grid'
    late = [1200 + (frame.started-owner.began)*1000 - frame.ms for frame, _ in owner.frames[3:20]]
    assert max(late) < 60, late


@windows
def test_a_motion_stops_at_the_end_of_its_caption_and_without_news(session, tmp_path):
    items, owner = captions(), Owner(session)
    play(session, owner, tmp_path/'caption-scenes', items, ms=2900., seconds=.3)
    assert max(frame.ms for frame, _ in owner.frames) <= 2999
    owner.frames.clear()
    play(session, owner, tmp_path/'caption-scenes', items, seconds=0.)
    owner.frames.clear()
    scene = session.show(owner, tmp_path/'caption-scenes', items, SIZE, stacking=True, fps=60., window=(1000, 2999))
    session.move(scene, 1200., time.perf_counter(), 1.)
    time.sleep(.7)                      # the GUI thread is stuck: go on for a moment, then wait
    last = max(frame.ms for frame, _ in owner.frames)
    assert 1200 + motion.HOLD_S*1000 - 60 <= last <= 1200 + motion.HOLD_S*1000 + 1


@windows
def test_another_scene_or_a_stop_ends_the_old_frames(session, tmp_path):
    first, second, owner = captions(), captions('第二句'), Owner(session)
    folder = tmp_path/'caption-scenes'
    one = play(session, owner, folder, first, seconds=.1)
    two = play(session, owner, folder, second, seconds=.1)
    scenes = [frame.scene for frame, _ in owner.frames]
    assert scenes == sorted(scenes) and set(scenes) == {one, two}
    count = len(owner.frames)
    time.sleep(.15)
    assert len(owner.frames) == count


@windows
def test_a_caption_it_cannot_draw_goes_back_to_the_app(session, tmp_path):
    from dataclasses import replace
    (key, prepared), = captions()
    broken = replace(prepared, snapshot=replace(prepared.snapshot, font_size='large'), snapshot_hash='broken')
    owner, folder = Owner(session), tmp_path/'caption-scenes'
    scene = session.show(owner, folder, ((key, broken),), SIZE, stacking=True, fps=60., window=(1000, 2999))
    session.move(scene, 1200., time.perf_counter(), 1.)
    assert owner.some.wait(5)
    assert owner.errors and owner.errors[0][0] == scene and owner.errors[0][1]
    assert session.state == 'ready', 'the process itself goes on'
    play(session, owner, folder, captions(), seconds=.1)
    assert owner.frames


@windows
def test_a_process_that_dies_is_reported_and_its_files_can_be_removed(session, tmp_path):
    owner, folder = Owner(session), tmp_path/'caption-scenes'
    scene = session.show(owner, folder, captions(), SIZE, stacking=True, fps=60., window=(1000, 2999))
    session.move(scene, 1200., time.perf_counter(), 1.)
    assert owner.some.wait(5)
    owner.some.clear()
    session.process.kill()
    end = time.monotonic() + 5
    while not owner.errors and time.monotonic() < end:
        time.sleep(.02)
    assert owner.errors == [(scene, 'the caption process ended')]
    assert not session.ready() and session.state == 'failed'
    for path in folder.glob('*.rgba'):
        path.unlink()


@windows
def test_a_closing_scene_leaves_no_files(session, tmp_path):
    owner, folder = Owner(session), tmp_path/'caption-scenes'
    play(session, owner, folder, captions(), seconds=.1)
    assert len(list(folder.glob('*.rgba'))) == motion.SLOTS
    session.leave(owner)
    end = time.monotonic() + 3
    while list(folder.glob('*.rgba')) and time.monotonic() < end:
        time.sleep(.02)
    assert not list(folder.glob('*.rgba'))


def test_which_frame_is_due():
    due = lambda now, lead=0., ms=1000., rate=1., window=(0, 9000): motion.due((ms, 50., rate), lead, now, 50., window)[0]
    assert due(50.) == 50 and due(50.021) == 51
    assert due(50., lead=.04) == 52, 'the frame that will be on screen when this one is ready'
    assert due(50.1, rate=2.) == 60
    assert due(58.) == 50 + int(motion.HOLD_S*50), 'no further than HOLD_S after the last news'
    assert due(50.2, window=(0, 1060)) == 53
    _, following = motion.due((1000., 50., 1.), 0., 50.005, 50., (0, 9000))
    assert following == pytest.approx(.015)


def test_where_cropped_pixels_go():
    from PySide6.QtCore import QRect
    target = device_rect(QRect(10, 20, 400, 200), 1.5)
    assert target == (15, 30, 600, 300)
    pixels = dict(bounds=(100, 50, 20, 10), source_width=200, source_height=100)
    assert placed_rect(pixels, target) == (315, 180, 60, 30)


def test_what_the_app_draws_itself():
    (key, prepared), = captions()
    from dataclasses import replace
    draws = CaptionScene._process_draws
    assert draws(((key, prepared),))
    assert not draws(())
    for change in (dict(web=object()), dict(follow=object()), dict(interaction_transform={'x': 1}), dict(preview_error='x')):
        assert not draws(((key, replace(prepared, **change)),)), change
    assert not draws(((key, None),))


def test_a_late_picture_of_the_process_is_not_shown():
    """Paused, another scene, a withdrawn layer: the file goes back unused."""
    posted = []
    video = SimpleNamespace(_web_live_epoch=3, _paused=False, _media_attached=True, _clock_only=False,
                            post_caption_frame=lambda *a, **k: posted.append(k) or True)
    moving = SimpleNamespace(number=7, size=SIZE, token='t', epoch=3, target=(0, 0, 640, 360), cue_id='c', rows=[], shown=False)
    scene = SimpleNamespace(_moving=moving, closed=False, page=SimpleNamespace(video=video), still_current=lambda token: token == 't')
    frame = motion.MotionFrame(7, 0, 1200., 0., 0., 1, 2, 3, 4, 5, 1.)
    show = lambda: CaptionScene.motion_frame(scene, frame)
    original = motion.shared
    motion.shared = lambda: SimpleNamespace(path=lambda f: 'file')
    try:
        assert show() and posted[-1]['valid_when']()
        for name, value in (('_paused', True), ('_web_live_epoch', 4), ('_media_attached', False)):
            before = getattr(video, name)
            setattr(video, name, value)
            assert not posted[-1]['valid_when']() and not show(), name
            setattr(video, name, before)
        scene._moving = SimpleNamespace(number=8)
        assert not posted[-1]['valid_when']() and not show()
    finally:
        motion.shared = original
    assert len(posted) == 1


def test_news_from_the_reading_thread_reaches_the_scene(monkeypatch):
    """Posted from another thread, delivered by Qt: nothing may travel on the event object itself."""
    from PySide6.QtCore import QObject

    class Page(QObject):
        project = video = None
    page = Page()
    page.project = SimpleNamespace(cues=())
    page.video = SimpleNamespace()
    scene, seen = CaptionScene(page), []
    monkeypatch.setattr(CaptionScene, '_motion_event', lambda self, *news: seen.append(news))
    thread = threading.Thread(target=lambda: [scene._tell_motion('moving', {'n': n}, '') for n in range(3)])
    thread.start()
    thread.join()
    import gc
    gc.collect()
    QApplication.processEvents()
    scene.close()
    scene._tell_motion('moving', None, 'late')
    QApplication.processEvents()
    assert seen == [('moving', {'n': n}, '') for n in range(3)]


def test_both_caption_routes_hand_mpv_the_same_rectangle(tmp_path):
    """CaptionScene.accept (drawn here) and post_caption_frame (drawn by the process) over the same canvas."""
    from PySide6.QtCore import QRect
    from twobyteasr.rendering.caption_pixel_cache import prepared_pixels
    from twobyteasr.studio.canvas_overlays import CanvasOverlaysMixin
    posted = []

    class Canvas(CanvasOverlaysMixin):
        ADVANCED_OVERLAY_ID, TRANSFORM_OVERLAY_ID = 4, 5
        controller = SimpleNamespace(running=True, post_raw_overlay=lambda *a, **k: posted.append((a, k)) or True)
        _subtitle_raster_publisher = None
        _media_attached, _clock_only, _paused, _web_live_epoch = True, False, False, 0

        def __init__(self): self._active_compositor_overlays, self._compositor_overlay_contexts = set(), {}
        def _studio_page(self): return SimpleNamespace()
        def devicePixelRatioF(self): return 1.5
    canvas = Canvas()
    image = QImage(*SIZE, QImage.Format_ARGB32_Premultiplied)
    image.fill(0)
    for x in range(100, 180):
        for y in range(300, 320):
            image.setPixel(x, y, 0xffffffff)
    pixels, rect = prepared_pixels(image, None, 0., tmp_path/'caption-scenes'), QRect(10, 20, 400, 225)
    assert canvas.publish_compositor_overlay(4, image, rect, prepared_pixels=pixels, context=dict(caller='CaptionScene'))
    assert canvas.post_caption_frame(pixels.raw_path, pixels.raw_geometry, device_rect(rect, 1.5), cue_id='',
                                     valid_when=None, on_applied=None)
    (_, first), (_, second) = posted
    keys = 'x', 'y', 'width', 'height', 'stride', 'display_width', 'display_height', 'coalesce_key'
    assert [first[k] for k in keys] == [second[k] for k in keys]
    assert (first['x'], first['y'], first['display_width'], first['display_height']) == (109, 312, 75, 19)
