"""What a real mpv shows for a plan: the preview half of the laboratory.

``record`` plays an EDL through mpv's encoder. Every picture keeps the time at which mpv would
have shown it, so nothing depends on how fast this computer is. ``scrub`` seeks to single
instants like a user dragging the playhead, and asks mpv for the picture on screen.
"""
from __future__ import annotations

from fractions import Fraction
from pathlib import Path
import json
import os
import socket
import subprocess
import tempfile
import time

import numpy as np

from . import identity, probe
from .ff import HIDDEN, ffmpeg, run, tool
from .timebase import as_fraction
from .timeline import GAP, SNAP, Plan


def unsupported(plan: Plan, containers=()) -> str:
    """Why this plan cannot be one plain EDL ('' if it can)."""
    if 'mpegts' in containers:
        return 'mpv 的 EDL 無法在 MPEG-TS 內可靠定位（產品的 EDL 預覽也不接受 .ts）'
    now = plan.start
    for clip in plan.clips:
        if clip.rate != 1:
            return '有變速片段'
        if clip.layer or clip.stream:
            return '有疊層或指定音軌'
        if clip.tl_in != now:
            return '時間軸有空白'
        now = clip.tl_out
    return ''


def write_edl(plan: Plan, sources, path, guard=0) -> Path:
    """mpv EDL v0 with the same length escape and precision that the product writes.

    mpv shows the pictures that *start* inside a segment. A point stored as 567 ms for a picture
    that starts at 566.67 ms therefore loses that picture. With ``guard`` (seconds) a point that
    is a picture edge to within half a storage step is put back on it, and every segment begins
    that much early: rounding can then no longer move a picture across a cut. The guarded form
    also adds the container's start time, because mpv reads EDL points as raw timestamps.
    """
    guard, lines = as_fraction(guard), ['# mpv EDL v0']
    for clip in plan.clips:
        item = sources[clip.source]
        file, begin = Path(item.path).resolve().as_posix(), clip.src_in
        if guard and item.video:
            edge = item.video.nearest_edge(begin)
            begin = (edge if abs(edge - begin) <= plan.quantum / 2 else begin) - guard + item.video.origin
        lines.append(f'%{len(file.encode())}%{file},{float(begin):.6f},{float(clip.tl_out - clip.tl_in):.6f}')
    path = Path(path)
    path.write_bytes(('\n'.join(lines) + '\n').encode())
    return path


def record(plan: Plan, sources, path, guard=0) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        return record_edl(write_edl(plan, sources, Path(folder) / 'plan.edl', guard), path, plan.sample_rate)


def record_edl(edl, path, sample_rate=48000) -> Path:
    """Play any EDL, also one the product wrote, into a file."""
    run([tool('mpv'), '--no-config', '--msg-level=all=error', '--hwdec=no',
         '--vf=lavfi=[scale=320:180:flags=neighbor,format=yuv420p]', f'--o={path}', '--of=matroska',
         '--ovc=ffv1', '--oac=pcm_s16le', f'--audio-samplerate={sample_rate}', '--orawts', edl], timeout=120)
    return Path(path)


def on_lattice(plan: Plan, path, settled=Fraction(3, 1000)) -> probe.Media:
    """The recording as the project's own frames: what is on screen ``settled`` seconds into each one.

    The delay forgives the recording's millisecond stamps and a common shift of the whole EDL.
    It is far below the shortest frame (8.3 ms at 120 fps), so a wrong picture stays wrong.
    """
    media = probe.read(path)
    shown = media.pictures
    order = sorted(range(len(shown)), key=lambda i: shown.pts[i])
    times, index, at = [shown.pts[i] * shown.time_base for i in order], [], 0
    for frame in range(plan.frame_count()):
        now = plan.frame_time(frame) - plan.start + settled
        while at + 1 < len(times) and times[at + 1] <= now:
            at += 1
        index.append(order[at])
    pick = np.array(index, int)
    base = 1 / plan.fps
    media.pictures = probe.Pictures(base, list(range(len(index))), [1] * len(index), [shown.kinds[i] for i in index],
                                    shown.keys[pick], shown.frames[pick], shown.margin[pick], shown.luma[pick],
                                    shown.text[pick], shown.text_width[pick], shown.change[pick])
    media.origin = Fraction(0)
    media.notes.append(f'mpv 錄製：實際顯示 {len(shown)} 個畫面，依專案影格時間取樣成 {len(index)} 格')
    return media


# ---------------------------------------------------------------- dragging the playhead

class Player:
    """A paused mpv driven over its JSON channel (a socket, or a named pipe on Windows)."""

    def __init__(self, target, extra=()):
        self.folder = tempfile.TemporaryDirectory()
        name = f'mtlab-{os.getpid()}-{time.monotonic_ns()}'
        self.address = rf'\\.\pipe\{name}' if os.name == 'nt' else str(Path(self.folder.name) / 'mpv.sock')
        self.process = subprocess.Popen(
            [tool('mpv'), '--no-config', '--pause', '--idle=yes', '--force-window=no', '--vo=null', '--ao=null', '--hwdec=no',
             '--msg-level=all=error', '--hr-seek=yes', f'--input-ipc-server={self.address}', *extra, str(target)],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **HIDDEN)
        self.channel, self.waiting, self.number = self._connect(), [], 0

    def _connect(self):
        until = time.monotonic() + 15
        while time.monotonic() < until:
            try:
                if os.name == 'nt':
                    return open(self.address, 'r+b', buffering=0)
                link = socket.socket(socket.AF_UNIX)
                link.settimeout(20)
                link.connect(self.address)
                return link.makefile('rwb', buffering=0)
            except OSError:
                if self.process.poll() is not None:
                    raise RuntimeError(f'mpv 啟動後立即結束（代碼 {self.process.returncode}）') from None
                time.sleep(.05)
        raise TimeoutError('mpv 沒有開啟控制通道')

    def _line(self) -> dict:
        data = b''
        while not data.endswith(b'\n'):
            piece = self.channel.readline()
            if not piece:
                raise RuntimeError('mpv 已關閉控制通道')
            data += piece
        return json.loads(data)

    def ask(self, *command):
        self.number += 1
        self.channel.write(json.dumps(dict(command=command, request_id=self.number)).encode() + b'\n')
        while True:
            row = self._line()
            if row.get('request_id') == self.number and 'error' in row:
                if row['error'] != 'success':
                    raise RuntimeError(f'mpv {command[0]}: {row["error"]}')
                return row.get('data')
            self.waiting.append(row)

    def wait_for(self, event: str):
        for i, row in enumerate(self.waiting):              # events that arrived during a question
            if row.get('event') == event:
                del self.waiting[:i + 1]
                return
        while self._line().get('event') != event:
            pass

    def ready(self):
        """Wait for the first picture. Its event may have passed before the channel was open."""
        until = time.monotonic() + 20
        while time.monotonic() < until:
            try:
                if self.ask('get_property', 'video-params') and self.ask('get_property', 'time-pos') is not None:
                    return
            except RuntimeError:
                pass                                         # "property unavailable" until the file is open
            time.sleep(.02)
        raise TimeoutError('mpv 20 秒內沒有顯示第一個畫面')

    def picture_at(self, seconds, path):
        """Seek exactly and save the picture on screen. Returns mpv's own idea of its time."""
        self.waiting = [row for row in self.waiting if row.get('event') != 'playback-restart']
        self.ask('seek', float(seconds), 'absolute+exact')
        self.wait_for('playback-restart')
        until = time.monotonic() + 5                         # the first event may still belong to opening the file
        while time.monotonic() < until and (self.ask('get_property', 'seeking') or
                                            abs(self.ask('get_property', 'time-pos') - float(seconds)) > .3):
            time.sleep(.005)
        self.ask('screenshot-to-file', str(path), 'video')
        return self.ask('get_property', 'time-pos')

    def close(self):
        try:
            self.ask('quit')
        except (OSError, RuntimeError, ValueError):
            pass
        try:
            self.process.wait(10)
        except subprocess.TimeoutExpired:
            self.process.kill()
        self.channel.close()
        self.folder.cleanup()


def scrub(plan: Plan, sources, folder, frames=None, rule: str = SNAP, aim=Fraction(0), guard=0) -> list:
    """Seek to the given project frames and compare what is shown. ``aim``: part of a frame added to the target.

    Returns ``[(frame, asked seconds, expected (key, frame), seen (key, frame), mpv time)]``.
    """
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    wanted, frames = plan.pictures(sources, rule), list(frames if frames is not None else range(plan.frame_count()))
    with tempfile.TemporaryDirectory(dir=folder) as space:
        player = Player(write_edl(plan, sources, Path(space) / 'plan.edl', guard))
        try:
            player.ready()
            asked = [plan.frame_time(f) - plan.start + aim / plan.fps for f in frames]
            times = [player.picture_at(t, Path(space) / f'{i:05}.png') for i, t in enumerate(asked)]
        finally:
            player.close()
        raw = ffmpeg('-start_number', '0', '-i', Path(space) / '%05d.png', '-vf', 'scale=320:180:flags=area,format=gray',
                     '-fps_mode', 'passthrough', '-f', 'rawvideo', 'pipe:1')
    batch = np.frombuffer(raw, np.uint8).reshape(-1, identity.HEIGHT, identity.WIDTH)
    keys, numbers, *_ = identity.read(batch)
    out = []
    for f, t, key, number, mine in zip(frames, asked, keys, numbers, times):
        owner, frame = wanted[f]
        expected = (0, 0) if frame == GAP else (sources[plan.clips[owner].source].key, frame)
        out.append((f, float(t), expected, (int(key), int(number)), mine))
    return out
