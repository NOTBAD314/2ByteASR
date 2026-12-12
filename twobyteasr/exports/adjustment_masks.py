"""Fold a canvas-aligned adjustment over one opaque SDR source into native mask passes."""
from .export_filtergraph import _DEFAULTS, _transform


def fold_adjustment(graph):
    from pathlib import Path
    from .native_frame_windows import _stream_shape
    from ..playback.color_grading_engine import grade_spec, grade_frame
    import numpy as np

    tracks = sorted(graph.get('video_tracks', ()), key=lambda t: (t.get('z_index', 0), t['id']))
    if len(tracks) != 2 or any(len(t['clips']) != 1 for t in tracks) or graph.get('clip_transitions'):
        return graph
    base, layer = (track['clips'][0] for track in tracks)
    effects = layer.get('effects') or {}
    if not (effects.get('colorAdjustmentV1') or effects.get('fxLayer') == 'adjustment') or effects.get('affectBelow') is False:
        return graph
    rows = effects.get('object_masks', ())
    if len(rows) != 1 or rows[0]['use'] not in ('adjust', 'blur', 'mosaic'):
        return graph
    if any(effects.get(k) for k in effects.keys() - {'colorAdjustmentV1','fxLayer','object_masks','colorGradeV1','blendMode','chromaKey'}):
        return graph
    if effects.get('blendMode', 'normal') != 'normal' or (effects.get('chromaKey') or {}).get('enabled'):
        return graph
    base_fx = base.get('effects') or {}
    if (any(base_fx.get(k) for k in base_fx.keys() - {'blendMode','chromaKey'}) or
            base_fx.get('blendMode', 'normal') != 'normal' or (base_fx.get('chromaKey') or {}).get('enabled')):
        return graph
    if any(_transform(c) != _DEFAULTS or float(c.get('playback_rate',1)) != 1 for c in (layer, base)):
        return graph
    if any(base[k] != layer[k] for k in ('source_in_ms','source_out_ms','timeline_in_ms','timeline_out_ms')):
        return graph
    width, height = graph['width'], graph['height']
    asset = next((a for a in graph['media_pool'] if a['asset_id'] == base['asset_id']), None)
    if not asset:
        return graph
    path = Path(asset['canonical_source'])
    try:
        stat = path.stat()
        shape = _stream_shape(str(path), stat.st_size, stat.st_mtime_ns)
    except (OSError, ValueError, StopIteration):
        return graph
    if not shape or shape[:2] != (width, height):
        return graph
    grade = grade_spec(effects.get('colorGradeV1'))
    row = dict(rows[0])
    if row['use'] == 'adjust':
        if any(grade.get(key) for key in ('lut','hsl','saturation','vibrance','keyframes')):
            return graph
        ramp = np.tile(np.arange(256, dtype=np.uint8)[None,:,None], (1,1,3))
        row['_grade_table'] = grade_frame(ramp, grade, backend='numpy')[0].tolist()
    elif len(grade) > 1:
        return graph
    base = dict(base, effects=dict(base_fx, object_masks=[row]))
    return dict(graph, video_tracks=[dict(tracks[0], clips=[base])])


def grade_filter(table):
    channels = []
    for i, key in enumerate(('r','g','b')):
        points = ' '.join(f'{x/255:.9f}/{rgb[i]/255:.9f}' for x,rgb in enumerate(table))
        channels.append(f"{key}='{points}'")
    return 'format=gbrp16le,curves=' + ':'.join(channels) + ',format=gbrp'

