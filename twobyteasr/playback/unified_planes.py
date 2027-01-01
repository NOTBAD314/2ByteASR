"""Packed 4:2:0 planes for wgpu. This module can also run in the isolated decoder."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import json
import subprocess


@dataclass(frozen=True, slots=True)
class Planes:
    layout: str
    pixels: bytes


def stream_metadata(path):
    """One bounded probe off the GUI. PyAV's hardware surface hides the
    original pixel format, and not all builds expose chroma_location."""
    from ..system.cache_identity import file_revision
    try:
        return _probe(str(path), file_revision(path, allow_scan=False))
    except InterruptedError:
        raise
    except (OSError, ValueError, IndexError, KeyError, subprocess.SubprocessError):
        return {}


@lru_cache(maxsize=32)
def _probe(path, revision):
    from ..system.platform_media import ffmpeg_tool
    from ..system.processes import run_hidden_subprocess
    result = run_hidden_subprocess([str(ffmpeg_tool('ffprobe')), '-v', 'error', '-select_streams', 'v:0',
        '-show_entries', 'stream=pix_fmt,chroma_location', '-of', 'json', path],
        purpose='unified source chroma siting', capture_output=True, check=True, timeout=3)
    return json.loads(result.stdout)['streams'][0]


def location(metadata):
    """Do not guess the phase of untagged 4:2:0 planes."""
    if not metadata.get('pix_fmt'):
        return None
    return metadata.get('chroma_location') if metadata.get('pix_fmt') in ('nv12', 'yuv420p', 'yuvj420p') else 'left'


def pack(frame, sar, *, coded=''):
    """Keep coded luma/chroma samples until both routes can use the same WGSL.

    A display transform, anamorphic picture, alpha or high bit depth needs
    the existing display converter. Hardware download may lose colour tags,
    so callers take the matrix and range from the original frame.
    """
    from .video_decode_worker import display_matrix
    if sar != 1 or display_matrix(frame) is not None:
        return None
    fmt = frame.format.name
    if fmt in ('cuda', 'd3d11', 'videotoolbox_vld', 'vaapi'):
        # Download native 8-bit surfaces only. Reformatting a 10-bit picture
        # as NV12 here would change its quantisation without the user's choice.
        if coded not in ('nv12', 'yuv420p', 'yuvj420p'):
            return None
        frame = frame.reformat(format='nv12', threads=2)
        fmt = frame.format.name
    if fmt not in ('nv12', 'yuv420p', 'yuvj420p'):
        return None
    width, height = frame.width, frame.height
    cw, ch = (width+1)//2, (height+1)//2
    sizes = [(width, height)] + ([(cw*2, ch)] if fmt == 'nv12' else [(cw, ch), (cw, ch)])
    if len(frame.planes) != len(sizes):
        return None
    # Skip decoder stride padding. Never load NumPy/OpenBLAS in the
    # process-isolated follower while its stdin reader is blocking.
    parts = []
    for plane, (w, h) in zip(frame.planes, sizes):
        if plane.line_size < w or plane.buffer_size < (h-1)*plane.line_size + w:
            return None
        raw = memoryview(plane)
        if plane.line_size == w:
            parts.append(raw[:w*h])
        else:
            parts.extend(raw[y*plane.line_size:y*plane.line_size+w] for y in range(h))
    return Planes('nv12' if fmt == 'nv12' else 'yuv420p', b''.join(parts))
