"""The GPU compositing engine as the application uses it: loading, falling back, and matching QPainter.

Tests that draw need the built extension module (``scripts/build_native_engine.py``) and a
graphics adapter; without them they are skipped with the reason, and the tests of the switch,
of the fallbacks and of the crate layering still run.
"""

from __future__ import annotations

import json
import logging
import re
import threading
from pathlib import Path

import pytest

from twobyteasr.playback import gpu_engine, gpu_scene
from twobyteasr.playback.gpu_scene import Camera, Card, Layer, Null, Scene, Transform, flat_card

ROOT = Path(__file__).resolve().parents[1]
CRATES = ROOT / 'native' / 'twobyte_engine' / 'crates'


@pytest.fixture(autouse=True)
def fresh_decisions(monkeypatch):
    """Every test starts with nothing loaded and no switch set, and leaves it that way."""
    for name in (gpu_engine.ENVIRONMENT_SWITCH, gpu_engine.ENVIRONMENT_MODULE, gpu_engine.ENVIRONMENT_ADAPTER):
        monkeypatch.delenv(name, raising=False)
    gpu_engine.shutdown()
    yield
    gpu_engine.shutdown()


@pytest.fixture(scope='module')
def native():
    gpu_engine.shutdown()
    loaded = gpu_engine.module()
    status = gpu_engine.status()
    gpu_engine.shutdown()
    if loaded is None:
        pytest.skip(f"the engine module is not built: {status['error']}")
    return loaded


@pytest.fixture(scope='module')
def engine(native):
    try:
        return native.Engine()
    except native.EngineError as error:
        pytest.skip(f'no graphics adapter: {error}')


def noise(width, height, seed):
    """Premultiplied BGRA bytes with clear, opaque and half-transparent areas."""
    state = (seed * 2654435761 + 12345) & 0xFFFFFFFF
    out = bytearray()
    for _y in range(height):
        for x in range(width):
            values = []
            for _ in range(4):
                state = (state * 1664525 + 1013904223) & 0xFFFFFFFF
                values.append(state >> 24)
            alpha = (0, 255)[x * 4 // width] if x * 4 // width < 2 else values[3]
            out += bytes(value * alpha // 255 for value in values[:3]) + bytes([alpha])
    return bytes(out)


def worst(a, b):
    assert len(a) == len(b)
    return max((abs(x - y) for x, y in zip(a, b)), default=0)


# ---- the scene description ------------------------------------------------------------------

def test_a_scene_written_here_is_read_by_the_engine_as_written(native):
    scene = Scene(320, 180, time_seconds=1.5, background=[0.0, 0.25, 0.5, 1.0], active_camera='cam', layers=[
        flat_card('back', 'video', 0, 0, 320, 180),
        Layer('rig', Null(), is_3d=True, transform=Transform(position=[160, 90, 0], rotation=[0, 30, 0])),
        Layer('near', Card('a', [-40, -30, 80, 60]), parent_id='rig', is_3d=True, opacity=0.5, blend='softLight',
              transform=Transform(position=[0, 0, -100], scale=[2, 2, 1], orientation=[0, 0, 0, 1])),
        Layer('far', Card('b', [-40, -30, 80, 60], uv=[0.1, 0.2, 0.9, 0.8]), parent_id='rig', is_3d=True,
              transform=Transform(position=[0, 0, 200], anchor=[1, 2, 3])),
        Layer('cam', Camera(mode='two_node', point_of_interest=[160, 90, 0], focal_length_mm=35.0, near=1.0, far=9000.0),
              parent_id='rig', is_3d=True, transform=Transform(position=[0, 0, -600])),
    ])
    text = scene.to_json()
    native.validate_scene(text)
    described = native.describe_scene(text)
    assert described['camera'] == 'cam' and described['default_camera'] is False
    assert described['runs'] == [{'kind': '2d', 'layers': ['back']}, {'kind': '3d', 'layers': ['near', 'far']}]
    assert len(described['world_matrices']) == 5
    # A child's position is in its parent's space: the rig sits at (160, 90) turned 30 degrees about Y.
    near = described['world_matrices'][2]
    assert near[12] == pytest.approx(160 - 100 * 0.5) and near[13] == pytest.approx(90) and near[14] == pytest.approx(-100 * 0.75 ** 0.5)
    assert json.loads(text)['ir_version'] == native.IR_VERSION == gpu_scene.IR_VERSION


def test_every_blend_mode_and_lens_the_application_offers_is_known_to_the_engine(native):
    from twobyteasr.playback.video_compositor import _BLEND_COMPOSITION_MODES
    assert set(gpu_scene.BLEND_MODES) == set(_BLEND_COMPOSITION_MODES)
    for mode in gpu_scene.BLEND_MODES:
        native.validate_scene(Scene(8, 8, layers=[flat_card('a', 't', 0, 0, 8, 8, blend=mode)]).to_json())
    for lens in gpu_scene.LENS_PRESETS_MM:
        native.validate_scene(Scene(8, 8, layers=[Layer('c', Camera(focal_length_mm=lens), is_3d=True)]).to_json())


@pytest.mark.parametrize('scene, message', [
    (Scene(0, 8), 'size'),
    (Scene(8, 8, layers=[flat_card('a', 't', 0, 0, 8, 8), flat_card('a', 't', 0, 0, 8, 8)]), 'a'),
    (Scene(8, 8, layers=[Layer('a', Null(), parent_id='nobody')]), 'nobody'),
    (Scene(8, 8, layers=[Layer('a', Null(), parent_id='b'), Layer('b', Null(), parent_id='a')]), 'a'),
    (Scene(8, 8, active_camera='missing'), 'missing'),
    (Scene(8, 8, layers=[flat_card('a', 't', 0, 0, 8, 8, blend='notAMode')]), 'notAMode'),
])
def test_a_scene_the_engine_cannot_draw_is_refused_with_the_reason(native, scene, message):
    with pytest.raises(native.EngineError) as caught:
        native.validate_scene(scene.to_json())
    assert message in str(caught.value)


def test_a_scene_holding_a_number_that_is_not_a_number_fails_before_it_reaches_the_engine():
    scene = Scene(8, 8, layers=[Layer('a', Null(), transform=Transform(position=[float('nan'), 0, 0]))])
    with pytest.raises(ValueError):
        scene.to_json()


def test_orientations_interpolate_along_the_shortest_arc(native):
    start, end = native.quat_from_euler(0, 0, 0), native.quat_from_euler(0, 0, 90)
    middle = native.slerp(start, end, 0.5)
    assert middle == pytest.approx(native.quat_from_euler(0, 0, 45))
    # 350 degrees is 10 degrees the other way, not most of a turn.
    short = native.slerp(start, native.quat_from_euler(0, 0, 350), 0.5)
    expected = native.quat_from_euler(0, 0, -5)
    assert short == pytest.approx(expected) or short == pytest.approx(tuple(-value for value in expected))


# ---- drawing --------------------------------------------------------------------------------

def test_every_blend_mode_matches_qpainter_to_one_step_in_255(native, engine):
    """Against what the 2D painters draw: QPainter for its own modes, ``blend_modes.draw`` (the W3C
    formulas) for the 13 Qt has not got (2026-12-10)."""
    from PySide6.QtGui import QImage, QPainter
    from twobyteasr.playback import blend_modes
    from twobyteasr.playback.video_compositor import _BLEND_COMPOSITION_MODES
    assert tuple(getattr(native, 'BLEND_MODES', ())) == blend_modes.MODES, 'an engine built before 2026-12-10: rebuild it'
    width, height = 96, 64
    under, over = noise(width, height, 1), noise(width, height, 2)
    engine.upload('under', width, height, under)
    engine.upload('over', width, height, over)
    picture = QImage.Format.Format_ARGB32_Premultiplied
    over_image = QImage(over, width, height, width * 4, picture)
    for mode, composition in _BLEND_COMPOSITION_MODES.items():
        for opacity in (1.0, 0.9, 0.5, 0.37, 0.1, 0.01):
            expected = QImage(under, width, height, width * 4, picture).copy()
            painter = QPainter(expected)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            painter.setOpacity(opacity)
            blend_modes.draw(painter, over_image.rect(), over_image, composition)
            painter.end()
            scene = Scene(width, height, layers=[flat_card('under', 'under', 0, 0, width, height),
                                                 flat_card('over', 'over', 0, 0, width, height, opacity=opacity, blend=mode)])
            report = engine.render(scene.to_json())
            assert report['layers_drawn'] == 2 and report['missing_textures'] == []
            difference = worst(engine.read(), bytes(expected.constBits()))
            assert difference <= 1, f'{mode} at opacity {opacity}: off by {difference}'


def test_a_frame_goes_straight_into_a_qimage_and_a_picture_comes_straight_from_one(engine):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QImage, QPainter
    source = QImage(40, 20, QImage.Format.Format_ARGB32_Premultiplied)
    source.fill(Qt.GlobalColor.transparent)
    painter = QPainter(source)
    painter.fillRect(4, 2, 30, 10, QColor(255, 128, 0, 200))
    painter.end()
    assert engine.upload('qt', 40, 20, source.constBits()) is True
    assert engine.upload('qt', 40, 20, source.constBits()) is False      # same content: nothing is sent again
    engine.render(Scene(40, 20, layers=[flat_card('a', 'qt', 0, 0, 40, 20)]).to_json())
    assert engine.frame_size() == (40, 20)
    target = QImage(40, 20, QImage.Format.Format_ARGB32_Premultiplied)
    target.fill(Qt.GlobalColor.white)
    engine.read_into(target.bits())
    assert target == source

    buffer = bytearray(40 * 20 * 4)
    engine.read_into(buffer)
    assert bytes(buffer) == bytes(source.constBits())
    with pytest.raises(Exception, match='read-only|writable'):
        engine.read_into(bytes(40 * 20 * 4))
    with pytest.raises(Exception, match='3200'):
        engine.read_into(bytearray(10))


def test_a_caller_who_knows_the_content_hash_need_not_produce_the_pixels(engine):
    pixels = noise(16, 16, 5)
    assert engine.has('hashed', 77) is False
    assert engine.upload('hashed', 16, 16, pixels, content_hash=77) is True
    assert engine.has('hashed', 77) is True and engine.has('hashed', 78) is False
    assert engine.upload('hashed', 16, 16, noise(16, 16, 6), content_hash=77) is False    # trusted: same hash, not re-sent
    assert engine.forget('hashed') is True and engine.forget('hashed') is False
    stats = engine.texture_stats()
    assert stats['budget_bytes'] > 0 and stats['uploads'] >= 1
    with pytest.raises(Exception, match='bgra'):
        engine.upload('x', 1, 1, bytes(4), pixel_format='argb')
    with pytest.raises(Exception, match='1024'):
        engine.upload('x', 16, 16, bytes(10))


def test_a_missing_picture_is_reported_and_the_rest_of_the_frame_is_drawn(engine):
    engine.upload('here', 4, 4, bytes([0, 0, 255, 255]) * 16)
    report = engine.render(Scene(8, 4, layers=[flat_card('a', 'here', 0, 0, 4, 4), flat_card('b', 'nowhere', 4, 0, 4, 4)]).to_json())
    assert report['layers_drawn'] == 1 and report['missing_textures'] == ['nowhere']
    frame = engine.read()
    assert frame[:4] == bytes([0, 0, 255, 255]) and frame[4 * 4:4 * 4 + 4] == bytes(4)


def test_half_and_quarter_scale_previews_have_the_size_they_say(engine):
    engine.upload('here', 4, 4, bytes([0, 0, 255, 255]) * 16)
    text = Scene(64, 36, layers=[flat_card('a', 'here', 0, 0, 64, 36)]).to_json()
    for scale, size in ((1.0, (64, 36)), (0.5, (32, 18)), (0.25, (16, 9))):
        report = engine.render(text, scale=scale)
        assert (report['width'], report['height']) == size == engine.frame_size()
        assert len(engine.read()) == size[0] * size[1] * 4


def test_rendering_does_not_hold_up_other_python_threads(engine):
    """The Qt thread must keep running while a worker renders: the engine releases the interpreter lock."""
    engine.upload('big', 512, 512, noise(512, 512, 3))
    text = Scene(1920, 1080, layers=[flat_card(f'l{index}', 'big', index * 10, 0, 1920, 1080, blend='overlay') for index in range(6)]).to_json()
    stop = threading.Event()
    ticks = [0]

    def spin():
        while not stop.is_set():
            ticks[0] += 1

    engine.render(text)
    engine.read()
    spinner = threading.Thread(target=spin)
    spinner.start()
    try:
        before = ticks[0]
        for _ in range(5):
            engine.render(text)
            engine.read()
        progressed = ticks[0] - before
    finally:
        stop.set()
        spinner.join()
    assert progressed > 1000, f'the other thread only advanced {progressed} steps during five renders'


# ---- the switch and the fallbacks -----------------------------------------------------------

def test_the_switch_defaults_to_automatic_and_can_be_turned_off(monkeypatch, tmp_path):
    from twobyteasr.storage.settings import DEFAULT_SETTINGS, load_runtime_settings, save_runtime_settings
    assert DEFAULT_SETTINGS['performance']['compositor_backend'] == 'auto'
    settings = load_runtime_settings(tmp_path)[0]
    assert settings['performance']['compositor_backend'] == 'auto'
    settings['performance']['compositor_backend'] = 'off'
    save_runtime_settings(settings, tmp_path)
    assert load_runtime_settings(tmp_path)[0]['performance']['compositor_backend'] == 'off'
    settings['performance']['compositor_backend'] = 'vulkan-please'
    saved, _path, warnings = save_runtime_settings(settings, tmp_path)
    assert saved['performance']['compositor_backend'] == 'auto'
    assert any('compositor_backend' in warning for warning in warnings)

    gpu_engine.configure('off')
    assert gpu_engine.backend_choice() == 'off' and gpu_engine.shared() is None and not gpu_engine.available()
    gpu_engine.configure('nonsense')
    assert gpu_engine.backend_choice() == 'auto'
    # The environment variable wins over the saved choice, in both directions.
    monkeypatch.setenv(gpu_engine.ENVIRONMENT_SWITCH, 'off')
    assert gpu_engine.backend_choice() == 'off' and gpu_engine.shared() is None
    gpu_engine.configure('off')
    monkeypatch.setenv(gpu_engine.ENVIRONMENT_SWITCH, 'gpu')
    assert gpu_engine.backend_choice() == 'auto'


def test_turning_the_switch_off_never_loads_the_engine(monkeypatch):
    monkeypatch.setenv(gpu_engine.ENVIRONMENT_SWITCH, '0')
    assert gpu_engine.shared() is None
    status = gpu_engine.status()
    assert status['choice'] == 'off' and status['loaded'] is False and status['engine'] is False


def test_a_missing_or_broken_engine_file_means_the_original_compositor_and_one_log_line(monkeypatch, tmp_path, caplog):
    broken = tmp_path / 'twobyte_gpu.cp310-win_amd64.pyd'
    broken.write_bytes(b'not a library')
    monkeypatch.setenv(gpu_engine.ENVIRONMENT_MODULE, str(broken))
    monkeypatch.setattr(gpu_engine, '_candidates', lambda: [broken])
    gpu_engine.configure('auto')
    with caplog.at_level(logging.WARNING, logger=gpu_engine.__name__):
        for _ in range(50):
            assert gpu_engine.shared() is None
            assert gpu_engine.available() is False
    lines = [record for record in caplog.records if 'not loaded' in record.getMessage()]
    assert len(lines) == 1, [record.getMessage() for record in caplog.records]
    status = gpu_engine.status()
    assert status['loaded'] is False and str(broken) in status['error']


def test_an_engine_built_for_another_scene_version_is_not_used(monkeypatch, caplog):
    import types
    old = types.ModuleType('twobyte_gpu')
    old.IR_VERSION = gpu_scene.IR_VERSION + 1
    old.Engine = lambda **_options: pytest.fail('an incompatible engine must not be opened')
    monkeypatch.setitem(__import__('sys').modules, 'twobyte_gpu', old)
    gpu_engine.configure('auto')
    with caplog.at_level(logging.WARNING, logger=gpu_engine.__name__):
        assert gpu_engine.shared() is None
    assert 'scene version' in gpu_engine.status()['error']


def test_an_adapter_that_cannot_be_opened_means_the_original_compositor(monkeypatch):
    import types

    def refuse(**_options):
        raise RuntimeError('no adapter here')

    fake = types.ModuleType('twobyte_gpu')
    fake.IR_VERSION = gpu_scene.IR_VERSION
    fake.Engine = refuse
    monkeypatch.setitem(__import__('sys').modules, 'twobyte_gpu', fake)
    gpu_engine.configure('auto')
    assert gpu_engine.shared() is None and gpu_engine.shared() is None
    assert 'no adapter here' in gpu_engine.status()['error']


def test_repeated_rendering_failures_switch_the_engine_off_for_the_session(monkeypatch):
    import types

    class Working:
        def __init__(self, **_options):
            pass

        def adapter(self):
            return {'name': 'test', 'backend': 'none', 'device_type': 'Cpu'}

        def texture_stats(self):
            return {}

    fake = types.ModuleType('twobyte_gpu')
    fake.IR_VERSION = gpu_scene.IR_VERSION
    fake.Engine = Working
    monkeypatch.setitem(__import__('sys').modules, 'twobyte_gpu', fake)
    gpu_engine.configure('auto')
    assert gpu_engine.shared() is not None
    # Failures with a success in between do not add up.
    gpu_engine.report_failure('lost device')
    gpu_engine.report_failure('lost device')
    gpu_engine.report_success()
    gpu_engine.report_failure('lost device')
    assert gpu_engine.shared() is not None
    gpu_engine.report_failure('lost device')
    gpu_engine.report_failure('lost device')
    assert gpu_engine.shared() is None
    assert gpu_engine.status()['disabled'] == 'lost device'


def test_the_shared_engine_really_opens_here(native):
    gpu_engine.configure('auto')
    shared = gpu_engine.shared()
    if shared is None:
        pytest.skip(f"no graphics adapter: {gpu_engine.status()['error']}")
    assert gpu_engine.shared() is shared
    status = gpu_engine.status()
    assert status['engine'] and status['adapter']['name'] and status['adapter']['max_texture_side'] >= 2048
    assert native.list_adapters()


# ---- how the engine's source is laid out ------------------------------------------------------

def crate_dependencies(name):
    text = (CRATES / name / 'Cargo.toml').read_text(encoding='utf-8')
    section = re.search(r'^\[dependencies\]\n(.*?)(?=^\[|\Z)', text, re.S | re.M)
    return {line.split('.')[0].split('=')[0].strip() for line in (section.group(1) if section else '').splitlines() if line.strip()}


def test_the_lower_crates_know_nothing_of_the_graphics_card_or_of_python():
    """Maths and the scene description stay testable anywhere; only tb-py touches Python."""
    assert crate_dependencies('tb-geom') == {'glam'}
    assert crate_dependencies('tb-scene') == {'tb-geom', 'serde', 'serde_json'}
    assert 'pyo3' not in crate_dependencies('tb-gpu')
    assert {'tb-geom', 'tb-scene', 'tb-gpu', 'pyo3'} <= crate_dependencies('tb-py')
    assert sorted(path.name for path in CRATES.iterdir() if path.is_dir()) == ['tb-geom', 'tb-gpu', 'tb-paint', 'tb-py', 'tb-scene', 'tb-text', 'tb-vector']


def test_the_scene_module_needs_neither_qt_nor_the_engine():
    for module in (gpu_scene, gpu_engine):
        source = Path(module.__file__).read_text(encoding='utf-8')
        assert 'PySide6' not in source.split('"""', 2)[2], module.__name__
