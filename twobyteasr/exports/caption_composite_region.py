"""Keep RGB caption blending local without subsampling subtitle alpha/chroma."""
import json
from pathlib import Path


EXACT_GRAPH = 'sws_flags=bicubic+accurate_rnd+full_chroma_int;'


def exact_graph(graph):
    """The same graph with FFmpeg's exact conversions wherever it passes through RGB; every other graph as it was.

    A mask, a shape, an opacity or a large caption is put on in RGB, and FFmpeg adds the step there and the step back by
    itself. Its fast way rounds down: the film came out 0.7 luma levels darker, and as much again for every such layer."""
    through_rgb = any(word in graph for word in ('format=gbr', 'format=rgb', 'format=argb', 'format=bgra', 'format=auto'))
    return EXACT_GRAPH + graph if through_rgb and not graph.startswith('sws_flags=') else graph


def append_region_overlay(filters, base, pixels, *, bounds, width, height,
                          pixel_format, tag, eof_action='repeat', enable='', full_canvas=False):
    """Blend straight RGBA inside an even, padded video region.

    Large/global layers and 10-bit outputs retain full-canvas negotiation.
    Only the completed opaque video patch is converted to 4:2:0.
    """
    output = f'[{tag}out]'
    x, y, right, bottom = bounds
    rx, ry = max(0, (x-8)//2*2), max(0, (y-8)//2*2)
    rright, rbottom = min(width, (right+9)//2*2), min(height, (bottom+9)//2*2)
    rw, rh = rright-rx, rbottom-ry
    condition = f':{enable}' if enable else ''
    if (pixel_format != 'yuv420p' or min(rw, rh) <= 0 or width % 2 or height % 2
            or rw*rh > width*height*.35):
        px, py = (0, 0) if full_canvas else (x, y)
        filters.append(f'{base}{pixels}overlay=x={px}:y={py}:format=auto:eof_action={eof_action}{condition}{output}')
        return output
    # The format is said before the split: otherwise FFmpeg settles it from the area's rgba and turns the whole picture to RGB and back.
    # FFmpeg's fast way to RGB rounds down, one to two levels darker, so the area asks for the exact one (seen 2026-12-25).
    filters.append(f'{base}format=yuv420p,split=2[{tag}main][{tag}area]')
    filters.append(f'[{tag}area]crop={rw}:{rh}:{rx}:{ry},scale=flags=accurate_rnd+full_chroma_int+full_chroma_inp,format=rgba[{tag}rgb]')
    if full_canvas:
        filters.append(f'{pixels}crop={rw}:{rh}:{rx}:{ry}[{tag}pixels]')
        pixels, px, py = f'[{tag}pixels]', 0, 0
    else:
        px, py = x-rx, y-ry
    filters.append(f'[{tag}rgb]{pixels}overlay=x={px}:y={py}:format=auto:eof_action={eof_action}{condition}[{tag}painted]')
    filters.append(f'[{tag}painted]format=yuv420p[{tag}patch]')
    filters.append(f'[{tag}main][{tag}patch]overlay=x={rx}:y={ry}:format=yuv420:eof_action=pass{condition}{output}')
    return output


def merge_moving_overlays(segments, folder, ffmpeg, *, width, height, fps, regions=None):
    """All animated caption windows as one concat input, transparent between them.

    Returns (first_frame, last_frame, list_path), or None when a window is not
    canvas-sized QuickTime RLE (older ProRes caches keep separate inputs).
    One transparent RLE clip of the longest gap fills every gap via
    ``outpoint`` half a frame early; the composite re-stamps frames by number
    (``overlay_pts_shift``), so each window lands on its own output frames.
    When every window has alpha bounds, their union is the merged bounds.
    """
    import av
    from fractions import Fraction
    from pathlib import Path
    from ..system.processes import run_hidden_subprocess
    segments = sorted((int(a), int(b), Path(path)) for a, b, path in segments)
    folder = Path(folder)
    for _, _, path in segments:
        try:
            with av.open(str(path)) as container:
                stream = container.streams.video[0]
                if stream.codec_context.name != 'qtrle' or (stream.width, stream.height) != (width, height):
                    return None
        except (OSError, ValueError, IndexError, av.error.FFmpegError):
            return None
        if path.parent.resolve() != folder.resolve():
            return None
    gaps = [b[0] - a[1] - 1 for a, b in zip(segments, segments[1:])]
    if any(gap < 0 for gap in gaps):
        return None
    rate = Fraction(str(fps)).limit_denominator(100100)
    gap_clip = folder / 'moving-gap.mov'
    if max(gaps, default=0) > 0:
        run_hidden_subprocess([str(ffmpeg), '-hide_banner', '-loglevel', 'error', '-y', '-nostdin',
            '-f', 'lavfi', '-i', f'color=c=black@0.0:s={width}x{height}:r={rate},format=argb',
            '-frames:v', str(max(gaps)), '-c:v', 'qtrle', '-pix_fmt', 'argb', '-video_track_timescale', '90000',
            str(gap_clip)], purpose='transparent caption gap', check=True, capture_output=True, timeout=600)
    lines = ['ffconcat version 1.0']
    for index, (_, _, path) in enumerate(segments):
        lines.append(f"file '{path.name}'")
        if index < len(gaps) and gaps[index] > 0:
            lines += [f"file '{gap_clip.name}'", f'outpoint {float((gaps[index] - Fraction(1, 2))/rate):.9f}']
    target = folder / 'moving-overlays.ffconcat'
    target.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    if regions is not None:
        boxes = [regions.get(str(path)) for _, _, path in segments]
        if all(boxes):
            regions[str(target)] = [min(b[0] for b in boxes), min(b[1] for b in boxes),
                                    max(b[2] for b in boxes), max(b[3] for b in boxes)]
    return segments[0][0], segments[-1][1], target


def moving_alpha_bounds(path, *, width, height, frames, cached=None, cancelled=None):
    """Union every decoded alpha sample, including faint 10/12-bit glows.

    Short mixed windows only. The verified MOV digest owns cached bounds;
    text/font/style/canvas/motion/runtime already own that MOV's cache key.
    """
    if frames > 300: return None
    checksum = sidecar = None
    if cached:
        cached = Path(cached)
        sidecar = cached.with_suffix('.roi.json')
        try:
            checksum = cached.with_suffix('.sha256').read_text('ascii').strip()
            data = json.loads(sidecar.read_text('utf8'))
            if not isinstance(data,dict): raise ValueError('invalid alpha bounds cache')
            box=data.get('bounds')
            valid=(box is None or (isinstance(box,list) and len(box)==4 and all(isinstance(v,int) for v in box)
                and 0<=box[0]<box[2]<=width and 0<=box[1]<box[3]<=height))
            if (data.get('version') == 1 and data.get('sha256') == checksum
                    and data.get('canvas') == [width, height] and data.get('frames') == frames and valid):
                return box
        except (OSError, ValueError): pass
    import av
    import numpy as np
    # Packed RGB overlays (QuickTime RLE ARGB since 2026-11-19): alpha byte index.
    packed_alpha = {'argb': 0, 'abgr': 0, 'rgba': 3, 'bgra': 3}
    result, count = None, 0
    with av.open(str(path)) as container:
        container.streams.video[0].codec_context.thread_count = 2
        for frame in container.decode(video=0):
            if cancelled and cancelled(): raise InterruptedError('render cancelled')
            count += 1
            if count > frames or frame.width != width or frame.height != height: return None
            name = frame.format.name
            if name in packed_alpha:
                plane = frame.planes[0]
                alpha = np.ndarray((height, width), dtype=np.uint8, buffer=plane,
                    offset=packed_alpha[name], strides=(plane.line_size, 4))
            else:
                if len(frame.planes) != 4 or not name.startswith('yuva444p'): return None
                bits = frame.format.components[3].bits
                if bits > 8 and not name.endswith('le'): return None
                dtype = np.dtype('<u2') if bits > 8 else np.dtype('u1')
                plane = frame.planes[3]
                alpha = np.ndarray((height, width), dtype=dtype, buffer=plane,
                    strides=(plane.line_size, dtype.itemsize))
            rows = np.flatnonzero(np.any(alpha, axis=1))
            if not rows.size: continue
            columns = np.flatnonzero(np.any(alpha[rows[0]:rows[-1]+1], axis=0))
            box = [int(columns[0]), int(rows[0]), int(columns[-1])+1, int(rows[-1])+1]
            result = box if result is None else [min(result[0],box[0]), min(result[1],box[1]),
                max(result[2],box[2]), max(result[3],box[3])]
    if count != frames: return None
    if sidecar and checksum:
        staged = None
        try:
            import os, uuid
            staged = sidecar.with_name(sidecar.name+'.'+uuid.uuid4().hex+'.tmp')
            staged.write_text(json.dumps(dict(version=1,sha256=checksum,canvas=[width,height],frames=frames,bounds=result)), 'utf8')
            os.replace(staged, sidecar)
        except OSError: pass
        finally:
            if staged is not None: staged.unlink(missing_ok=True)
    return result
