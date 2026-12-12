"""Reduce clip effects on a private export graph, in canonical source milliseconds."""
from bisect import bisect_right, bisect_left
from fractions import Fraction


def reduce_clip(clip, span, begin, end):
    effects = clip.get('effects') or {}
    if not effects.keys() & {'object_masks', 'video_keyframes', 'fxStack'}:
        return True
    rate = Fraction(str(clip.get('playback_rate') or 1))
    t0 = span['timeline_in_ms']
    s0 = span['source_in_ms']
    low = s0 + (max(begin, t0) - t0) * rate
    high = s0 + (min(end, span['timeline_out_ms']) - t0) * rate

    def overlaps(record):
        return record.get('start_ms', 0) < high and record.get('end_ms', float('inf')) > low

    for name in ('object_masks', 'fxStack'):
        kept = []
        for row in effects.pop(name, ()):
            if name == 'fxStack' and not row.get('enabled', True):
                continue
            if not overlaps(row):
                # An extracted layer multiplies its alpha by this mask.
                if name == 'object_masks' and row.get('use') in ('adjust', 'blur', 'mosaic') and (
                        effects.get('colorAdjustmentV1') or effects.get('fxLayer') == 'adjustment'):
                    kept.append(row)  # A binding outside its interval suppresses the adjustment.
                    continue
                if name == 'object_masks' and row.get('use') == 'cutout':
                    return False
                continue
            if name == 'fxStack' and ('start_ms' in row or 'end_ms' in row):
                row = dict(row, start_ms=max(low, row.get('start_ms', 0)),
                           end_ms=min(high, row.get('end_ms', high)))
                row.update(start_ms=float(row['start_ms']), end_ms=float(row['end_ms']))
            kept.append(row)
        if kept:
            effects[name] = kept
    shutter = (effects.get('adjustmentTransform') or {}).get('shutter_angle')
    motion = {}
    for channel, points in effects.pop('video_keyframes', {}).items():
        if not points:
            continue
        if effects.get('video_keyframe_modifiers') or shutter:
            # A modifier also samples the incoming segment's velocity; an open
            # shutter reaches half a frame past either end of the range.
            motion[channel] = points
            continue
        # Keep both interpolation neighbours, including a right key on Out.
        first = max(0, bisect_right(points, low, key=lambda p: p[0]) - 1)
        last = min(len(points), bisect_left(points, high, key=lambda p: p[0]) + 1)
        segment = points[first:last]
        if any(p[1] != segment[0][1] for p in segment):
            motion[channel] = segment
        else:
            clip['transform'] = dict(clip.get('transform') or {}, **{channel:segment[0][1]})
    if motion:
        effects['video_keyframes'] = motion
    return True
