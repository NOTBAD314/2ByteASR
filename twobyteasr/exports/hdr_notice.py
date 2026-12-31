"""Warn about an HDR transfer being written to an eight-bit file. Never change the encode."""
from functools import lru_cache
import os
from pathlib import Path
import subprocess

from ..i18n import tr


def warning_text():
    return tr('HDR 素材输出为 8 位。\n未做色调映射，成片可能发灰。')


def _sources(job):
    if job.settings.output_kind != 'video' or job.settings.pixel_format not in {
        'yuv420p','yuvj420p','yuv422p','yuvj422p','yuv444p','yuvj444p','nv12','nv21',
        'rgb24','bgr24','rgba','bgra','argb','abgr','gray'}:
        return ()
    graph = job.video_graph or job.direct_video_graph or {}
    if not graph.get('video_tracks'):
        return (job.media_path,) if job.media_path else ()
    start = 1000*(job.start_seconds or 0)
    end = start + 1000*job.duration_seconds if job.duration_seconds is not None else float('inf')
    used = {clip.get('asset_id') for track in graph['video_tracks'] if track.get('enabled',True)
            for clip in track.get('clips',()) if clip.get('enabled',True)
            and clip.get('timeline_out_ms',0)>start and clip.get('timeline_in_ms',0)<end}
    return tuple(dict.fromkeys(a['canonical_source'] for a in graph.get('media_pool',())
                              if a.get('asset_id') in used and a.get('canonical_source')))


@lru_cache(maxsize=128)
def _transfer(ffprobe, path, size, mtime):
    from ..system.processes import run_hidden_subprocess
    result = run_hidden_subprocess([ffprobe, '-v','error','-select_streams','v:0','-show_entries',
                                    'stream=color_transfer','-of','default=nw=1:nk=1',path],
                                   purpose='read export source HDR transfer', capture_output=True, timeout=3)
    return result.stdout.decode('utf-8','replace').strip().lower() if result.returncode == 0 else ''


def hdr_sources(ffmpeg, job, cancelled=None):
    ffprobe = str(Path(ffmpeg).with_name('ffprobe.exe' if os.name=='nt' else 'ffprobe'))
    found = []
    for source in _sources(job):
        try:
            transfer = None
            if ((job.export_context or {}).get('delivery_mode') in ('auto', 'smart', 'lossless')
                    and Path(source).suffix.lower() in ('.mp4', '.mkv', '.flv')):
                from .precise_export import probe_streams
                try:
                    streams, _, _ = probe_streams(ffmpeg, Path(source), cancelled or (lambda: False))
                    transfer = next((s.get('color_transfer', '') for s in streams
                                     if s.get('codec_type') == 'video'), '')
                except InterruptedError:
                    raise
                except (OSError, ValueError, subprocess.SubprocessError, KeyError):
                    pass
            if transfer is None:
                stat = Path(source).stat()
                transfer = _transfer(ffprobe, source, stat.st_size, stat.st_mtime_ns)
            if transfer in ('smpte2084','arib-std-b67'):
                found.append(source)
        except InterruptedError:
            raise
        except (OSError, ValueError, subprocess.SubprocessError):
            continue
    return found
