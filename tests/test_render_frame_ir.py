"""W8. The scene envelope is identical across consumers and detached from project records."""
from copy import deepcopy
from dataclasses import FrozenInstanceError, replace
from fractions import Fraction
import json

import pytest

from twobyteasr.playback import gpu_engine, gpu_scene
from twobyteasr.playback.render_frame_ir import ColorSpec, VERSION, evaluate_frame
from twobyteasr.timeline.video_keyframes import sampled_transform


def clip():
    return dict(track_id='V2', id='shape:1', asset_id='movie', source_w=640, source_h=360,
                source_in_ms=200, source_out_ms=1200, timeline_in_ms=100, timeline_out_ms=1100,
                transform=dict(scale_y=.5, position_x=.45, rotation=12., opacity=.8),
                envelopes=[dict(start_ms=100, end_ms=600, role='in', curve='linear')],
                effects=dict(blendMode='screen', crop=dict(top=5, left=20, feather=25),
                             video_keyframes={'scale_x': [[200, .5, 'linear'], [1200, 1., 'linear']]},
                             colorGradeV1={'keyframes': {'contrast': [[0, .2], [1000, .6]]}}))


def test_three_consumers_one_exact_time_with_fades_keyframes_and_tiles():
    export = clip()
    preview = dict(export, clip_id=export['id'], render_source=deepcopy(export),
                   transform=sampled_transform(export['transform'], export['effects'], 450),
                   source_ms=450, primary_media=False)
    preview['transform']['opacity'] *= .5
    playing = dict(preview, path='proxy', generation=47, decode_epoch=9, source_ms=451,
                   transform=dict(preview['transform'], scale_x=.3))
    stamp = Fraction(701, 2)
    frames = [evaluate_frame((640, 360), stamp, [row], captions=[(42, 281, 270, 50)])
              for row in (preview, playing, export)]
    assert frames[0] == frames[1] == frames[2]
    assert len(set(frame.to_json() for frame in frames)) == 1
    frame = frames[0]
    video, caption = frame.layers
    assert frame.time_us == 350500 and video.source_us == 450500
    assert video.opacity == pytest.approx(.4008)
    assert video.rect[2] == pytest.approx(640*.62525)
    assert video.crop.bounds == (.2, .05, 1., 1.) and video.crop.feather == .25
    assert dict(video.grade)['contrast'] == pytest.approx(.3002)
    assert video.blend == 'screen' and caption.kind == 'caption'
    assert caption.rect == (42, 281, 270, 50)
    assert evaluate_frame((10, 10), 1100, [export]).layers == ()


def test_snapshot_detaches_animated_records_and_reports_unimplemented_operators():
    row = clip()
    row['effects'].update(object_masks=[{'id': 'fixed'}, {'id': 'move', 'keys': [[0, 1], [20, 2]]}],
                          looksV1={'tools': {'grain': {'strength': .1}}}, futurePass=True)
    frame = evaluate_frame((720, 480), 240, [row], color=ColorSpec('bt601', 'full', 'center'))
    before = frame.to_json()
    row['effects']['object_masks'][1]['keys'][1][0] = 600
    row['effects']['looksV1']['tools'].clear()
    row['effects']['crop'].clear()
    assert frame.to_json() == before
    data = json.loads(before)['inputs'][0]
    assert data['masks'][1]['keys'][1] == [20, 2]
    assert 'grain' in data['looks']['tools']
    assert set(data['deferred']) == {'futurePass', 'looksV1', 'object_masks'}
    with pytest.raises(FrozenInstanceError):
        frame.layers[0].position = (1., 2., 3.)
    with pytest.raises(TypeError):
        frame.layers[0].rect[0] = 0


def test_transform_in_space_and_transition_on_flat_card():
    spatial = clip()
    spatial['effects']['layer3d'] = dict(enabled=True, position_z=1.25, rotation_y=44)
    flat = dict(clip(), track_id='V3', envelopes=[dict(start_ms=100, end_ms=600, role='out', curve='look',
                                                       look=dict(id='push', direction='left', intensity=.5))])
    high, moved = evaluate_frame((640, 360), 350, [spatial, flat]).layers
    assert high.is_3d and high.position[2] == 450 and high.rotation[1] == 44
    assert moved.carry[12] == pytest.approx(-320) and moved.transition.blur[0] > 0
    assert not moved.is_3d and not moved.deferred


def test_rejects_duplicate_id_invalid_colors_and_bad_version():
    with pytest.raises(ValueError, match='duplicate'):
        evaluate_frame((100, 100), 200, [clip(), clip()])
    with pytest.raises(ValueError):
        ColorSpec('bt2020')
    with pytest.raises(ValueError):
        replace(evaluate_frame((16, 9), 0, []), version=VERSION+1)


def test_native_contract_and_all_blend_modes():
    native = gpu_engine.module()
    if native is None or not hasattr(native, 'validate_render_frame'):
        pytest.skip('build the W8 extension to check both sides of this protocol')
    assert native.RENDER_FRAME_VERSION == VERSION
    assert len(gpu_scene.BLEND_MODES) == 26
    rows = [dict(clip(), id=str(i), effects={**clip()['effects'], 'blendMode': name})
            for i, name in enumerate(gpu_scene.BLEND_MODES)]
    frame = evaluate_frame((320, 180), 500, rows, captions=[(5, 12, 100, 24)])
    native.validate_render_frame(frame.to_json())
    for bad in [dict(version=2), dict(inputs=[]), dict(extra=True)]:
        with pytest.raises(native.EngineError):
            native.validate_render_frame(json.dumps(dict(frame.to_dict(), **bad)))
