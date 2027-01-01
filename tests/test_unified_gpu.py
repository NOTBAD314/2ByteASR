"""Run against this checkout's GPU engine when present. No device is needed for other tests."""
import json

import numpy as np
import pytest

from twobyteasr.playback import gpu_engine, color_grading_engine, layer_crop
from twobyteasr.playback.render_frame_ir import VERSION, evaluate_frame


@pytest.fixture(scope='module')
def device():
    native = gpu_engine.module()
    if native is None or getattr(native, 'RENDER_FRAME_VERSION', None) != VERSION:
        pytest.skip('W8 engine not built')
    return native.Engine(**gpu_engine._engine_options())


def test_yuv_bytes_and_backpressure(device):
    frame = evaluate_frame((6, 4), 0, [dict(id='v')])
    key = frame.layers[0].layer_id
    color = json.dumps(frame.to_dict()['color'])
    for index, (fmt, level) in enumerate((('yuv420p', 16), ('nv12', 235))):
        data = bytes([level]*24 + [128]*12)
        assert device.upload_yuv(key, 6, 4, data, fmt, color)
        assert not device.upload_yuv(key, 6, 4, data, fmt, color)
        assert device.submit_frame(frame.to_json(), 100+index, pixel_format=fmt) == index+1
    with pytest.raises(gpu_engine.module().EngineError, match='full'):
        device.submit_frame(frame.to_json(), 102)
    assert device.take_frame() == (100, bytes([16]*24 + [128]*12))
    assert device.take_frame() == (101, bytes([235]*24 + [128]*12))
    assert device.take_frame() is None
    with pytest.raises(gpu_engine.module().EngineError):
        device.submit_frame(frame.to_json().replace('bt709', 'bt601'), 102)
    assert device.take_frame() is None


def test_basic_grade_and_cut_match_reference(device):
    grade = dict(temperature=.25, tint=-.22, exposure=.28, saturation=.14, vibrance=-.2,
                 whites=-.12, blacks=.2, highlights=.08, shadows=-.09, contrast=.1)
    effects = dict(crop=dict(left=6, top=20, bottom=10, feather=30), colorGradeV1=grade)
    frame = evaluate_frame((81, 50), 17, [dict(id='graded', effects=effects)], background=(0., 0., 0., 0.))
    rgba = np.random.default_rng(8).integers(0, 256, (50, 81, 4), dtype=np.uint8)
    rgba[:, :, 3] = 255
    device.upload(frame.layers[0].layer_id, 81, 50, rgba.tobytes(), pixel_format='rgba')
    pixels = bytearray(rgba.nbytes)
    device.render_frame_into(frame.to_json(), pixels)
    shown = np.frombuffer(pixels, np.uint8).reshape(rgba.shape)
    corrected = color_grading_engine.evaluate(rgba[:, :, :3].astype('f4')/255, grade)
    alpha = layer_crop.cut_alpha(rgba[:, :, 3].copy(), layer_crop.of(effects))
    np.testing.assert_allclose(shown[:, :, 3], alpha, rtol=0, atol=1)
    np.testing.assert_allclose(shown[:, :, 2::-1], corrected*alpha[:, :, None], rtol=0, atol=1.5)
    device.submit_frame(frame.to_json(), 42)
    assert device.take_frame() == (42, pixels)
    assert device.take_frame() is None


def test_missing_or_deferred_input_cannot_emit_partial_frame(device):
    row = dict(id='not-uploaded')
    with pytest.raises(gpu_engine.module().EngineError):
        device.submit_frame(evaluate_frame((8, 8), 0, [row]).to_json(), 0)
    frame = evaluate_frame((8, 8), 0, [dict(row, effects={'future': True})])
    device.upload(frame.layers[0].layer_id, 8, 8, bytes(8*8*4))
    with pytest.raises(gpu_engine.module().EngineError, match='unsupported frame input'):
        device.submit_frame(frame.to_json(), 0)
    assert device.take_frame() is None


def test_unified_space_outlines_use_the_drawn_card(device):
    from twobyteasr.playback import space_composer
    row = dict(clip_id='card', effects=dict(layer3d={'enabled': True}))
    frame = evaluate_frame((200, 100), 0, [row])
    device.upload(frame.layers[0].layer_id, 2, 2, bytes([0, 0, 200, 255])*4)
    pixels = bytearray(200*100*4)
    device.render_frame_into(frame.to_json(), pixels)
    assert pixels[2] == 200
    outlines = space_composer.Composer('test').frame(100, 50, opaque=True)
    outlines.unified_outlines(frame, [row])
    assert outlines.anchors['card'] == (100., 50., 0.)
    assert outlines.outlines['card'].boundingRect().getRect() == pytest.approx((0, 0, 100, 50))


def test_two_readers_get_different_frames_and_never_an_early_empty(device):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    frame = evaluate_frame((960, 540), 0, [])
    for index in (17, 18):
        device.submit_frame(frame.to_json(), index)
    start = Barrier(2, timeout=5)

    def read():
        start.wait()
        item = device.take_frame()
        assert item is not None and len(item[1]) == 960*540*4
        return item[0]
    with ThreadPoolExecutor(max_workers=2) as pool:
        reads = [pool.submit(read) for _ in range(2)]
        assert sorted(f.result(timeout=6) for f in reads) == [17, 18]
    assert device.take_frame() is None
