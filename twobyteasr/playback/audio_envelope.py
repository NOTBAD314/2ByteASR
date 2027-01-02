"""Per-sample project-time gain envelopes for preview and final audio."""
from ..timeline.studio_transitions import transition_volume_expression


def _db_expression(curve):
    points = curve.points

    def segment(index):
        left = points[index]
        if index == len(points) - 1:
            return f'{left.db:.12g}'
        right = points[index + 1]
        if left.db == right.db or left.interpolation == 'hold':
            return f'{left.db:.12g}'
        progress = f'clip((ld(0)-{left.time_ms})/{right.time_ms-left.time_ms},0,1)'
        if left.interpolation == 'smooth':
            progress = f'(st(1,{progress});ld(1)*ld(1)*(3-2*ld(1)))'
        return f'({left.db:.12g}+({right.db-left.db:.12g})*{progress})'

    def branch(first, stop):
        if first + 1 == stop:
            return segment(first)
        middle = (first + stop) // 2
        return f'if(lt(ld(0),{points[middle].time_ms}),{branch(first, middle)},{branch(middle, stop)})'

    return branch(0, len(points))


def _filter_option(expression):
    if len(expression) < 900:
        return f"exprs='{expression}'"
    from hashlib import sha256
    from os import replace
    from pathlib import Path
    from tempfile import NamedTemporaryFile
    from ..runtime_paths import get_runtime_paths
    folder = get_runtime_paths().cache_root / 'audio-envelopes'
    data = expression.encode('ascii')
    path = folder / (sha256(data).hexdigest() + '.expr')
    if not path.is_file():
        folder.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=folder, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(data)
        try:
            replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
    from ..storage.storage_service import register_cache
    register_cache(path, 'preview', producer='audio_envelope')
    value = path.as_posix().replace(':', '\\:').replace("'", "\\'")
    return "/exprs='" + value.replace("'", "'\\''") + "'"


def envelope_filter(envelopes, *, origin_ms, end_ms=None, clock_rate=1., channels=2):
    if not envelopes:
        return ''
    rate=max(.01,float(clock_rate))
    local=[{**item,'start_ms':(item['start_ms']-origin_ms)/rate,
            'end_ms':(item['end_ms']-origin_ms)/rate} for item in envelopes if item['role'] != 'track_gain']
    expression=transition_volume_expression(local)
    if len(local) != len(envelopes):
        from ..timeline.audio_keyframes import GainCurve
        curves = [GainCurve.from_rows(item['points']).window(origin_ms, end_ms)
                  for item in envelopes if item['role'] == 'track_gain']
        summed = '+'.join(_db_expression(curve) for curve in curves if curve.points) or '0'
        clock = f'st(0,t*{1000*rate:.12g}+{origin_ms:.12g});'
        value = f'{clock}val(ch)*({expression})*pow(10,({summed})/20)'
        return f"aformat=channel_layouts={channels}c,aeval={_filter_option(value)}:c=same,"
    # aeval evaluates t for every sample; frame-evaluated volume introduced
    # audible steps at a short seam. Normalize layout before channel indexing.
    values='|'.join(f'val({index})*({expression})' for index in range(channels))
    # Without ``c`` aeval says "2 channels" and not stereo: the AAC encoder refused that, and every export with a
    # fade fell back to painting frame by frame.
    return f"aformat=channel_layouts={channels}c,aeval=exprs='{values}':c=same,"
