"""The GPU view widget without a graphics card: what it asks of the engine, and how it fails.

A stand-in engine records the calls. The real engine in a real window is checked by
``scripts/verify_gpu_viewport_headed.py`` (pixels on screen, resizing, re-parenting, deletion).
"""

from __future__ import annotations

import sys
import threading
import time
import types

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtWidgets import QApplication, QLabel, QVBoxLayout, QWidget

from twobyteasr.playback import gpu_engine, gpu_scene
from twobyteasr.playback.gpu_scene import Scene
from twobyteasr.studio.gpu_viewport import GpuViewportWidget, fit_rect


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication(sys.argv[:1])


@pytest.fixture(autouse=True)
def fresh_decisions(monkeypatch):
    for name in (gpu_engine.ENVIRONMENT_SWITCH, gpu_engine.ENVIRONMENT_MODULE, gpu_engine.ENVIRONMENT_ADAPTER):
        monkeypatch.delenv(name, raising=False)
    gpu_engine.shutdown()
    yield
    gpu_engine.shutdown()


class Recorder:
    """An engine that draws a solid colour and remembers what it was asked."""

    def __init__(self, fail_on=None):
        self.calls = []
        self.fail_on = fail_on
        self.lock = threading.Lock()
        self.next_surface = 1

    def _note(self, name, *arguments):
        with self.lock:
            self.calls.append((name, *arguments))
        if name == self.fail_on:
            raise RuntimeError(f'{name} failed on purpose')

    def names(self):
        with self.lock:
            return [call[0] for call in self.calls]

    def create_surface(self, kind, window, width, height, display=0):
        self._note('create_surface', kind, window, width, height)
        self.next_surface += 1
        return self.next_surface

    def resize_surface(self, surface, width, height):
        self._note('resize_surface', surface, width, height)

    def destroy_surface(self, surface):
        self._note('destroy_surface', surface)
        return True

    def render_to_surface(self, surface, scene_json, scale=1.0):
        self._note('render_to_surface', surface, scene_json, scale)
        return {'width': 64, 'height': 36, 'layers_drawn': 0, 'runs': 0, 'missing_textures': [], 'default_camera': True, 'shown': True}

    def render_bytes(self, scene_json, scale=1.0):
        self._note('render_bytes', scene_json, scale)
        width, height = max(1, round(64 * scale)), max(1, round(36 * scale))
        report = {'width': width, 'height': height, 'layers_drawn': 0, 'runs': 0, 'missing_textures': [], 'default_camera': True}
        return report, bytes([30, 200, 60, 255]) * (width * height)      # BGRA: a green


def spin(condition, seconds=5.0):
    """Runs the Qt event loop until ``condition()`` holds; says whether it did."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        if condition():
            return True
        time.sleep(0.005)
    return False


def shown(widget):
    host = QWidget()
    layout = QVBoxLayout(host)
    layout.addWidget(widget)
    host.resize(320, 200)
    host.show()
    return host


def test_the_frame_is_fitted_into_the_view_with_bars_where_the_shapes_differ():
    assert fit_rect(1920, 1080, 960, 540) == (0.0, 0.0, 960.0, 540.0)
    assert fit_rect(1920, 1080, 1000, 1000) == (0.0, 218.75, 1000.0, 562.5)
    assert fit_rect(1000, 1000, 3000, 1000) == (1000.0, 0.0, 1000.0, 1000.0)
    assert fit_rect(0, 1080, 100, 100) == (0.0, 0.0, 0.0, 0.0)
    assert fit_rect(1920, 1080, 0, 0) == (0.0, 0.0, 0.0, 0.0)


def test_frames_read_back_from_the_engine_are_painted_by_qt(app):
    engine = Recorder()
    view = GpuViewportWidget(engine=engine, mode='readback')
    reports = []
    view.frameShown.connect(reports.append)
    host = shown(view)
    view.show_scene(Scene(64, 36))
    assert spin(lambda: view.frames_shown() >= 1), view.failure()
    assert view.mode() == 'readback' and view.failure() == ''
    assert 'create_surface' not in engine.names()
    assert reports and reports[0]['width'] <= 64
    picture = view.grab().toImage()
    middle = picture.pixelColor(picture.width() // 2, picture.height() // 2)
    assert (middle.red(), middle.green(), middle.blue()) == (60, 200, 30)
    host.close()


def test_a_view_smaller_than_the_composition_asks_for_no_more_pixels_than_it_can_show(app):
    engine = Recorder()
    view = GpuViewportWidget(engine=engine, mode='readback')
    host = shown(view)
    view.show_scene(Scene(3840, 2160))
    assert spin(lambda: 'render_bytes' in engine.names())
    scale = next(call[2] for call in engine.calls if call[0] == 'render_bytes')
    assert 0 < scale <= view.width() * view.devicePixelRatioF() / 3840 + 1e-9
    host.close()


def test_only_the_newest_scene_is_drawn_when_scenes_arrive_faster_than_frames(app):
    engine = Recorder()
    view = GpuViewportWidget(engine=engine, mode='readback')
    host = shown(view)
    for index in range(200):
        view.show_scene(Scene(64, 36, time_seconds=float(index)))
    assert spin(lambda: any(call[0] == 'render_bytes' and '"time_seconds":199.0' in call[1] for call in engine.calls))
    drawn = [call for call in engine.calls if call[0] == 'render_bytes']
    assert len(drawn) < 200
    host.close()


def test_a_window_surface_is_created_resized_and_released_before_the_window_goes(app):
    engine = Recorder()
    view = GpuViewportWidget(engine=engine, mode='surface')
    host = shown(view)
    view.show_scene(Scene(64, 36))
    assert spin(lambda: view.frames_shown() >= 1), view.failure()
    assert view.mode() == 'surface' and view.paintEngine() is None
    created = next(call for call in engine.calls if call[0] == 'create_surface')
    assert view._target.parent() is view.windowHandle()
    assert created[2] == int(view._target.winId()) and created[3] > 0 and created[4] > 0

    host.resize(500, 320)
    assert spin(lambda: 'resize_surface' in engine.names())

    view.hide()                                   # returns only once the worker has let go of the window
    assert engine.names().count('destroy_surface') == 1
    before = len(engine.calls)
    view.show_scene(Scene(64, 36, time_seconds=9.0))
    spin(lambda: False, 0.15)
    assert not any(call[0] == 'render_to_surface' for call in engine.calls[before:])

    view.show()                                   # and draws the newest scene when it comes back
    assert spin(lambda: engine.names().count('create_surface') == 2)
    assert spin(lambda: any(call[0] == 'render_to_surface' and '"time_seconds":9.0' in call[2] for call in engine.calls))
    host.close()
    assert spin(lambda: engine.names().count('destroy_surface') == 2)


def test_deleting_the_parent_of_a_visible_view_releases_its_surface_first(app):
    engine = Recorder()
    view = GpuViewportWidget(engine=engine, mode='surface')
    host = shown(view)
    view.show_scene(Scene(64, 36))
    assert spin(lambda: view.frames_shown() >= 1)
    host.deleteLater()
    # processEvents() alone leaves deferred deletions for an event loop that is not running here.
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
    assert 'destroy_surface' in engine.names(), 'the surface must be gone by the time the window is'


@pytest.mark.parametrize('mode, call', [('surface', 'create_surface'), ('surface', 'render_to_surface'), ('readback', 'render_bytes')])
def test_an_engine_failure_becomes_a_line_of_text_in_the_view(app, mode, call):
    engine = Recorder(fail_on=call)
    view = GpuViewportWidget(engine=engine, mode=mode)
    reasons = []
    view.unavailable.connect(reasons.append)
    host = shown(view)
    view.show_scene(Scene(64, 36))
    assert spin(lambda: bool(reasons))
    notice = view.findChild(QLabel, 'gpuViewportNotice')
    assert notice.isVisible() and 'failed on purpose' in notice.text() and view.failure() == reasons[0]
    assert not view.testAttribute(Qt.WidgetAttribute.WA_PaintOnScreen)      # Qt paints the notice
    # Later scenes are ignored quietly rather than retried against a failing engine.
    before = len(engine.calls)
    view.show_scene(Scene(64, 36))
    spin(lambda: False, 0.1)
    assert [call for call in engine.calls[before:] if call[0].startswith('render')] == []
    host.close()


def test_with_the_switch_off_the_view_says_so_and_loads_nothing(app, monkeypatch):
    monkeypatch.setenv(gpu_engine.ENVIRONMENT_SWITCH, 'off')
    view = GpuViewportWidget()
    reasons = []
    view.unavailable.connect(reasons.append)
    host = shown(view)
    view.show_scene(Scene(64, 36))
    assert spin(lambda: bool(reasons))
    assert gpu_engine.status()['loaded'] is False
    host.close()


def test_whether_windows_can_be_presented_to_is_tried_once_on_a_throwaway_engine(monkeypatch):
    opened = []

    class Probe(Recorder):
        def __init__(self, **options):
            super().__init__(fail_on=Probe.fail_on)
            opened.append(self)

        def take_driver_errors(self):
            return []

        def adapter(self):
            return {'name': 'test', 'backend': 'none', 'device_type': 'Cpu'}

    fake = types.ModuleType('twobyte_gpu')
    fake.IR_VERSION = gpu_scene.IR_VERSION
    fake.Engine = Probe
    monkeypatch.setitem(sys.modules, 'twobyte_gpu', fake)

    Probe.fail_on = 'render_to_surface'           # a driver that loses the device when shown a window
    gpu_engine.configure('auto')
    shared = gpu_engine.shared()
    assert gpu_engine.presents_to_windows('win32', 1234) is False
    assert gpu_engine.presents_to_windows('win32', 1234) is False
    assert len(opened) == 2 and opened[1] is not shared, 'the probe must not run on the shared engine'
    assert shared.calls == [] and gpu_engine.shared() is shared
    assert gpu_engine.status()['presents_to_windows'] is False

    gpu_engine.shutdown()
    opened.clear()
    Probe.fail_on = None
    gpu_engine.configure('auto')
    assert gpu_engine.presents_to_windows('win32', 1234) is True
    assert [call[0] for call in opened[0].calls] == ['create_surface', 'render_to_surface', 'destroy_surface']


@pytest.mark.parametrize('stop', ['hide', 'close', 'delete_parent'])
@pytest.mark.parametrize('stall', ['create', 'render', 'destroy'])
def test_delayed_native_work_keeps_original_window_until_worker_returns(app, monkeypatch, stop, stall):
    import shiboken6
    from twobyteasr.studio import gpu_viewport

    entered = threading.Event()
    finish = threading.Event()

    class Delayed(Recorder):
        def create_surface(self, *args, **kwargs):
            if stall == 'create':
                entered.set()
                assert finish.wait(5)
            return super().create_surface(*args, **kwargs)

        def render_to_surface(self, *args, **kwargs):
            if stall == 'render':
                entered.set()
                assert finish.wait(5)
            return super().render_to_surface(*args, **kwargs)

        def destroy_surface(self, surface):
            if stall == 'destroy':
                entered.set()
                assert finish.wait(5)
            return super().destroy_surface(surface)

    monkeypatch.setattr(gpu_viewport, 'RELEASE_SECONDS', 0.05)
    engine = Delayed()
    view = GpuViewportWidget(engine=engine, mode='surface')
    host = shown(view)
    view.show_scene(Scene(64, 36))
    try:
        assert spin(lambda: entered.is_set() if stall != 'destroy' else view.frames_shown() > 0)
        target, thread = view._target, view._thread
        original = int(target.winId())
        before = time.monotonic()
        if stop == 'hide':
            view.hide()
            view.show()
            assert view.failure()
        elif stop == 'close':
            view.close()
        host.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        assert time.monotonic() - before < 1
        assert not shiboken6.isValid(host)
        assert entered.is_set() and thread.is_alive()
        assert shiboken6.isValid(target) and int(target.winId()) == original
        assert target.parent() is None and not target.isVisible()
        assert 'destroy_surface' not in engine.names()
    finally:
        finish.set()
    assert spin(lambda: not thread.is_alive() and not gpu_viewport._retiring)
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
    assert not shiboken6.isValid(target)
    assert engine.names().count('create_surface') == engine.names().count('destroy_surface') == 1
