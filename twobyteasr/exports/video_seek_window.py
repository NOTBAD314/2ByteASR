"""Bounded packet evidence before shortening a simple MP4 decode preroll."""
import json
import math
import os
from pathlib import Path


class SeekPacketReader:
    """Reuse a bounded number of demuxers only while building one export graph."""

    def __init__(self):
        self._path = self._container = self._video = None
        self._unreadable = set()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        container = self._container
        self._path = self._container = self._video = None
        if container is not None:
            container.close()

    def evidence(self, path, seek, source):
        """Return packet clocks, or leave the original FFprobe guard in charge."""
        from fractions import Fraction
        if path in self._unreadable or str(path).startswith(('\\', '//')):
            return None  # A network read must retain the hard child-process timeout.
        try:
            import av
        except ImportError:
            return None
        try:
            if self._path != path:
                self.close()
                self._container = av.open(str(path), timeout=4)
                self._video = self._container.streams.video[0]
                self._path = path
            container, video = self._container, self._video
            if (container.start_time is None or video.start_time is None
                    or not video.time_base or not video.codec_context.name):
                return None
            base = video.time_base
            container.seek(math.floor(Fraction(str(seek)) / base), stream=video, backward=True)
            times = []
            before = after = False
            for i, packet in enumerate(container.demux(video)):
                if i >= 1024 or (packet.dts is not None and packet.dts * base > source + 1.):
                    break
                if packet.pts is not None:
                    time = float(packet.pts * base)
                    times.append(time)
                    before |= seek+.05 <= time <= source
                    after |= source <= time <= source+1.
                    if before and after:
                        return video.codec_context.name, container.start_time / av.time_base, float(video.start_time * base), times
        except (OSError, ValueError, IndexError, av.error.FFmpegError):
            self.close()
            self._unreadable.add(path)
        return None


def _probe_packets(ffmpeg, source_path, seek, source):
    from ..system.processes import run_hidden_subprocess
    probe = Path(ffmpeg).with_name('ffprobe.exe' if os.name == 'nt' else 'ffprobe')
    result = run_hidden_subprocess([str(probe), '-v', 'error', '-select_streams', 'v:0',
        '-read_intervals', f'{seek:.9f}%{source+1.:.9f}', '-show_packets',
        '-show_entries', 'format=start_time:stream=codec_name,start_time:packet=pts_time',
        '-of', 'json', str(source_path)], purpose='bounded video seek predecessor proof',
        capture_output=True, check=True, timeout=8)
    data = json.loads(result.stdout)
    stream = data['streams'][0]
    return (stream['codec_name'], float(data['format']['start_time']), float(stream['start_time']),
            [float(p['pts_time']) for p in data.get('packets', []) if 'pts_time' in p])


def _short_indexed_cut(job, path, seconds, reader):
    """Only seek into early cuts with an exact CFR index and local packet proof."""
    if (reader is None or seconds < 3 or str(path).startswith(('\\', '//'))
            or job.export_context.get('video_preroll') == 'legacy'
            or Path(path).suffix.lower() != '.mp4'):
        return False
    settings = getattr(job, 'settings', None)
    graph = getattr(job, 'direct_video_graph', None) or {}
    if (getattr(settings, 'encoder', None) != 'h264_nvenc'
            or (settings.fps or graph.get('fps')) != 60
            or len(graph.get('video_tracks', ())) != 1):
        return False
    clips = graph['video_tracks'][0].get('clips', ())
    if len(clips) < 2 or any(c.get('playback_rate', 1) != 1 for c in clips):
        return False
    from fractions import Fraction
    from .precise_clock import aligned_stamp
    stamp = Fraction(str(seconds))
    return aligned_stamp(path, stamp, Fraction(60)) == stamp



def video_seek_window(ffmpeg, job, source_path, source, *, reader=None):
    """Retain a predecessor frame; uncertain clocks/indexes keep the old path.

    Packet PTS are display timestamps for supported MP4 H.264/HEVC. A bounded
    indexed read proves a predecessor remains after the proposed input seek.
    No full-film PTS index or persisted media contract is introduced.
    """
    source = float(source)
    fallback = max(0., source - 10.)
    if Path(source_path).suffix.lower() == '.flv':
        return 0.
    if source <= 10. and not _short_indexed_cut(job, source_path, source, reader):
        return fallback
    if Path(source_path).suffix.lower() not in {'.mp4', '.mov'}:
        return fallback
    if job.export_context.get('video_preroll') == 'legacy':
        return fallback
    key = f'{source_path}\n{source:.9f}'
    cache = job.export_context.setdefault('_video_seek_windows', {})
    if key in cache:
        return cache[key]
    seek = max(0., source-1.)
    detail = dict(source_seconds=source, legacy_seek=fallback, selected_seek=fallback,
                  reason='bounded packet/clock evidence unavailable')
    try:
        result = None if reader is None else reader.evidence(source_path, seek, source)
        if source <= 10. and result is None:
            return fallback
        if result is not None:
            detail['probe'] = 'reused indexed reader'
        else:
            result = _probe_packets(ffmpeg, source_path, seek, source)
            detail['probe'] = 'bounded ffprobe'
        codec, origin, video_origin, times = result
        # FFmpeg's input seek is relative to the container start, not the
        # first picture. OBS MP4 can start audio at zero and video ~49 ms
        # later. Well after that lead, a proven display predecessor is still
        # sufficient. Nonzero container origins and ambiguous clocks fall back.
        if (codec in {'h264', 'hevc'} and abs(origin) < 1e-9
                and 0 <= video_origin <= seek and all(math.isfinite(t) for t in times)
                and any(seek+.05 <= t <= source for t in times)
                and any(source <= t <= source+1. for t in times)):
            fallback = seek
            detail.update(selected_seek=seek,
                reason='indexed video has predecessor inside one-second preroll on the container clock')
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        pass
    except Exception as error:
        # Probe timeout/process failure is optional evidence, never a reason to
        # discard the established correct export path.
        import subprocess
        if not isinstance(error, subprocess.SubprocessError):
            raise
    cache[key] = fallback
    from .export_run_log import note_export
    note_export('video_seek_window', detail)
    return fallback
