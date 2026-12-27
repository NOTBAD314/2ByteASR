"""What is really in a media file: container timestamps from FFprobe, content from decoded pixels.

The two are read separately on purpose. A timestamp says when something is shown; only the
code in the picture and the noise in the sound say *what* is shown.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
import json
import subprocess
import threading

import numpy as np

from . import identity
from .audio import AudioTrack
from .ff import HIDDEN, ToolError, ffmpeg, run, tool
from .timebase import as_fraction, as_rate
from .timeline import Source
from .video import VideoTrack


@dataclass
class Pictures:
    time_base: Fraction
    pts: list                            # ticks, in decoder output order
    durations: list
    kinds: list                          # I, P, B
    keys: np.ndarray                     # source key read from each picture (NONE = unreadable)
    frames: np.ndarray
    margin: np.ndarray
    luma: np.ndarray                     # mean luma, 16 is black
    text: np.ndarray                     # burnt-in caption present
    text_width: np.ndarray
    change: np.ndarray                   # mean difference from the previous picture

    def __len__(self):
        return len(self.keys)

    def seconds(self, index: int) -> Fraction:
        return self.pts[index] * self.time_base


@dataclass
class Media:
    path: str
    streams: list
    origin: Fraction                     # container start: the earliest A/V stream start
    pictures: Pictures | None = None
    packets: dict = field(default_factory=dict)      # stream index -> [(pts, dts, duration, flags)]
    notes: list = field(default_factory=list)

    def stream(self, kind: str, ordinal: int = 0):
        found = [s for s in self.streams if s['codec_type'] == kind]
        return found[ordinal] if ordinal < len(found) else None

    def source(self, key: int = 0) -> Source:
        """The file as a source for the reference model, from its real timestamps."""
        track = None
        if self.pictures is not None and len(self.pictures):
            told = (self.stream('video') or {}).get('r_frame_rate', '0/0')
            track = _track(self.pictures, self.origin, None if told.startswith('0/') or told.endswith('/0') else as_rate(told))
        sounds = []
        for item in self.streams:
            if item['codec_type'] == 'audio':
                sounds.append(audio_track(self, item))
        return Source(track, tuple(sounds), self.path, key)


def _track(pictures: Pictures, origin: Fraction, rate=None) -> VideoTrack:
    pts = sorted(pictures.pts)
    last = pictures.durations[pictures.pts.index(pts[-1])] or (pts[-1] - pts[-2] if len(pts) > 1 else 1)
    return VideoTrack(pictures.time_base, tuple(pts), pts[-1] + max(1, last), origin, rate)


def audio_track(media: Media, item) -> AudioTrack:
    base, rate = as_fraction(item['time_base']), int(item['sample_rate'])
    start = item.get('decoded_start')
    start = as_fraction(start) if start is not None else Fraction(item.get('start_pts') or 0) * base
    return AudioTrack(rate, int(item.get('decoded_samples') or 0), start - media.origin,
                      int(item.get('initial_padding') or 0), tick=base)


def headers(path) -> dict:
    return json.loads(run([tool('ffprobe'), '-v', 'error', '-show_streams', '-show_format', '-of', 'json', path]))


def _start_of(stream) -> Fraction | None:
    if stream.get('start_pts') is None or stream['codec_type'] not in ('video', 'audio') \
            or stream.get('disposition', {}).get('attached_pic'):
        return None
    return int(stream['start_pts']) * as_fraction(stream['time_base'])


def read(path, *, picture=True, sound=True, packets=True, rect=None) -> Media:
    """Decode a whole file once. ``rect`` = (x, y, w, h) of the test picture inside a larger canvas."""
    path = str(path)
    info = json.loads(run([tool('ffprobe'), '-v', 'error', '-show_streams', '-show_format', '-show_frames',
                           *(['-show_packets'] if packets else []), '-show_entries',
                           'packet=stream_index,pts,dts,duration,flags:'
                           'frame=stream_index,media_type,pts,best_effort_timestamp,duration,pkt_duration,pict_type,nb_samples',
                           '-of', 'json', path], timeout=1200))
    streams = info['streams']
    starts = [s for s in map(_start_of, streams) if s is not None]
    media = Media(path, streams, min(starts, default=Fraction(0)))
    rows, frames, heard = {}, [], {}
    for row in info.get('packets_and_frames') or (info.get('packets', []) + info.get('frames', [])):
        if row.get('type', 'frame' if 'media_type' in row else 'packet') == 'packet':
            rows.setdefault(row['stream_index'], []).append(
                (row.get('pts'), row.get('dts'), row.get('duration') or 0, row.get('flags', '')))
        elif row.get('media_type') == 'video':
            frames.append(row)
        elif row.get('media_type') == 'audio':
            first, count = heard.get(row['stream_index'], (row.get('pts'), 0))
            heard[row['stream_index']] = first, count + int(row.get('nb_samples') or 0)
    media.packets = rows
    for item in streams:
        if item['codec_type'] == 'audio' and item['index'] in heard:
            first, count = heard[item['index']]
            item['decoded_samples'] = count
            if first is not None:
                item['decoded_start'] = str(first * as_fraction(item['time_base']))
    video = media.stream('video')
    if picture and video:
        frames = [f for f in frames if f['stream_index'] == video['index']]
        media.pictures = _pixels(path, video, frames, rect, media.notes)
    return media


def _pixels(path, video, frames, rect, notes) -> Pictures:
    size = identity.WIDTH * identity.HEIGHT
    chain = (f'crop={rect[2]}:{rect[3]}:{rect[0]}:{rect[1]},' if rect else '') + \
        f'scale={identity.WIDTH}:{identity.HEIGHT}:flags=area,format=gray'
    command = [tool('ffmpeg'), '-hide_banner', '-nostdin', '-v', 'error', '-copyts', '-i', path, '-map', '0:v:0',
               '-vf', chain, '-fps_mode', 'passthrough', '-f', 'rawvideo', 'pipe:1']
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, **HIDDEN)
    messages = []
    reader = threading.Thread(target=lambda: messages.append(process.stderr.read()), daemon=True)
    reader.start()
    parts, previous = [], None
    while True:
        data = process.stdout.read(size * 256)
        if not data:
            break
        batch = np.frombuffer(data[:len(data) // size * size], np.uint8).reshape(-1, identity.HEIGHT, identity.WIDTH)
        keys, numbers, margin, luma = identity.read(batch)
        text, width = identity.captions(batch)
        small = batch[:, ::4, ::4].astype(np.int16)
        chain_ = np.concatenate([small[:1] if previous is None else previous, small])
        change = np.abs(np.diff(chain_, axis=0)).mean((1, 2))
        previous = small[-1:]
        parts.append((keys, numbers, margin, luma, text, width, change))
    code = process.wait()
    reader.join()
    text = b''.join(messages).decode('utf8', 'replace')
    if code:
        raise ToolError(command, code, text)
    if text.strip():
        notes.append('解碼訊息：' + text.strip()[:400])
    columns = [np.concatenate(c) if parts else np.zeros(0, int) for c in zip(*parts)] if parts else [np.zeros(0, int)] * 7
    count = len(columns[0])
    if count != len(frames):
        notes.append(f'FFprobe 解出 {len(frames)} 格，FFmpeg 輸出 {count} 格：兩個解碼路徑不一致')
    stamps = [f.get('pts', f.get('best_effort_timestamp')) for f in frames][:count]
    stamps += [None] * (count - len(stamps))
    if any(s is None for s in stamps):
        notes.append('有影格沒有 PTS')
        stamps = [i if s is None else s for i, s in enumerate(stamps)]
    spans = [int(f.get('duration', f.get('pkt_duration')) or 0) for f in frames][:count]
    return Pictures(as_fraction(video['time_base']), [int(s) for s in stamps], spans + [0] * (count - len(spans)),
                    [f.get('pict_type', '?') for f in frames][:count], *columns)


def samples(path, ordinal: int = 0, rate: int | None = None, channel: int = 0) -> np.ndarray:
    """Every decoded sample of one stream, as the decoder hands it over (priming removed if signalled)."""
    args = ['-i', str(path), '-map', f'0:a:{ordinal}', '-af', f'pan=mono|c0=c{channel}']
    if rate:
        args += ['-ar', str(rate)]
    return np.frombuffer(ffmpeg(*args, '-f', 'f32le', 'pipe:1', timeout=1200), np.float32).astype(np.float64)
