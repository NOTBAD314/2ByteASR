"""One worker-owned Rust index connection. Never wait on this from paintEvent."""

import base64
import json
import os
import struct
import subprocess
from pathlib import Path

import av

BLOCK = 8192
EXE = (
    Path(os.environ.get("CARGO_TARGET_DIR", Path(__file__).parent / "target"))
    / "release"
    / ("tubai_media.exe" if os.name == "nt" else "tubai_media")
)


class Client:
    def __init__(self, root, mb=4096):
        self.proc = subprocess.Popen(
            [EXE, root, str(mb)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self.id = None

    def close(self):
        try:
            self.proc.stdin.close()
        except OSError:
            pass
        try:
            self.proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait(timeout=2)
        self.proc.stdout.close()

    def call(self, op, data=b"", **kwargs):
        line = json.dumps(dict(op=op, id=self.id, size=len(data), **kwargs)).encode()
        if len(line) >= 16384 or len(data) > 16777216:
            raise ValueError("oversize request")
        self.proc.stdin.write(line + b"\n")
        self.proc.stdin.write(data)
        self.proc.stdin.flush()
        reply = self.proc.stdout.readline()
        if not reply:
            raise OSError(
                "index unavailable, inspect cache or select a new cache folder"
            )
        answer = json.loads(reply)
        if "error" in answer:
            raise OSError(answer["error"])
        return answer["ok"]

    def get(self, key, pos=0, prev=False):
        item = self.call("prev" if prev else "get", key=key, pos=pos)
        return base64.b64decode(item["data"]) if item else None

    def put(self, key, data, pos=0):
        self.call("put", data, key=key, pos=pos)

    def view(self, start, end, pixels, track=0, channel=0):
        result = self.call(
            "view", start=start, end=end, pixels=pixels, track=track, channel=channel
        )
        return (
            result["start"],
            result["step"],
            list(struct.iter_unpack("<hhf", base64.b64decode(result["bins"]))),
        )


def stamp(path):
    s = os.stat(path)
    change = s.st_ctime_ns
    if os.name == "nt":
        # st_ctime is creation time on Windows. FileBasicInfo also exposes
        # ChangeTime, including writes followed by restoring LastWriteTime.
        import ctypes
        import msvcrt

        with open(path, "rb") as handle:
            basic = (ctypes.c_int64 * 5)()
            if ctypes.windll.kernel32.GetFileInformationByHandleEx(
                ctypes.c_void_p(msvcrt.get_osfhandle(handle.fileno())),
                0,
                ctypes.byref(basic),
                ctypes.sizeof(basic),
            ):
                change = basic[3]
    return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, change


def probe(path):
    with av.open(path if hasattr(path, "read") else str(path), timeout=(4, 4)) as f:
        streams = []
        for s in f.streams:
            c = s.codec_context
            info = {
                "index": s.index,
                "type": s.type,
                "time_base": str(s.time_base),
                "start_pts": s.start_time,
                "duration_ticks": s.duration,
                "codec": c.name if c else None,
                "decoder": bool(c and c.is_decoder),
            }
            if s.type == "audio":
                info.update(rate=s.rate, channels=s.channels, layout=s.layout.name)
            elif s.type == "video":
                info.update(
                    width=s.width,
                    height=s.height,
                    average=str(s.average_rate),
                    nominal=str(s.base_rate),
                    vfr="unknown",
                )
            streams.append(info)
        return {
            "duration_us": f.duration,
            "origin_us": f.start_time or 0,
            "streams": streams,
        }


class Media:
    def __init__(self, db, path, info=None, blocks=None):
        self.blocks = blocks
        self.db = db
        self.path = Path(path).resolve(strict=True)
        self.token = stamp(self.path)
        self.info = probe(blocks.cursor() if blocks else self.path) if info is None else info
        self.id = blocks.identify(self.info) if blocks else db.call("hash", path=str(self.path))
        self.check()
        db.id = self.id
        db.put("meta", json.dumps(self.info).encode())
        self.seeks = self.frames = 0

    def open(self):
        return av.open(self.blocks.cursor() if self.blocks else str(self.path), timeout=(4, 4))

    def check(self):
        try:
            now = stamp(self.path)
        except OSError:
            self.token = None
            self.db.id = None
            raise
        if now != self.token:
            self.db.id = None
            self.token = None
            raise OSError("source changed, reopen and verify")
        self.db.id = self.id

    def packets(self, start, stream=0, stop=lambda: False):
        self.check()
        page = start // BLOCK * BLOCK
        key = f"pts/{stream}"
        hit = self.db.get(key, page)
        if hit:
            return json.loads(hit)
        rows = []
        origin = self.info["origin_us"]
        with self.open() as f:
            s = f.streams[stream]
            if page:
                f.seek(origin + page * 1000, backward=True)
            for index, packet in enumerate(f.demux(s)):
                if index >= 65536:
                    raise ValueError("unbounded GOP")
                if stop():
                    return None
                if packet.pts is None:
                    continue
                us = round(packet.pts * s.time_base * 1000000) - origin
                if us >= (page + BLOCK + 2000) * 1000 or (
                    us >= (page + BLOCK) * 1000 and packet.is_keyframe
                ):
                    break
                if us < (page + BLOCK) * 1000 and (
                    us >= page * 1000 or packet.is_keyframe
                ):
                    rows.append((packet.pts, us, packet.is_keyframe))
                if len(rows) >= 16384:
                    raise ValueError("packet page too dense")
        self.check()
        self.db.call("packets", json.dumps(rows).encode(), pos=page, stream=stream)
        return json.loads(self.db.get(key, page))

    def audio(self, track, start, end, stop=lambda: False, repair=False):
        """Yield committed blocks. Preserve the audio stream origin separately."""
        self.check()
        key = f"done/{track}"
        first = start // BLOCK
        last = (end - 1) // BLOCK
        while first <= last:
            if stop():
                return
            if not repair and self.db.get(key, first):
                first += 1
                continue
            with self.open() as f:
                s = f.streams[track]
                channels = s.channels
                if not 1 <= channels <= 16:
                    raise ValueError("unsupported channel count")
                offset = s.start_time or 0
                if first:
                    f.seek(
                        offset + int((first * BLOCK - 1000) / 1000 / s.time_base),
                        stream=s,
                        backward=True,
                    )
                convert = av.AudioResampler(
                    format="s16", layout=s.layout.name, rate=48000
                )
                stride = channels * 2
                cursor = first * BLOCK * 48
                block = bytearray()

                def converted(s=s, convert=convert):
                    for frame in f.decode(s):
                        if stop():
                            return
                        yield from convert.resample(frame)
                    yield from convert.resample(None)

                predicted = None
                for frame in converted():
                    if stop():
                        return
                    if frame.pts is None:
                        if predicted is None and first:
                            raise ValueError("cannot resume without timestamps")
                        at = predicted or 0
                    else:
                        at = round(
                            (frame.pts * frame.time_base - offset * s.time_base) * 48000
                        )
                        if predicted is not None and abs(predicted - at) <= 48:
                            at = predicted
                    predicted = at + frame.samples
                    if predicted <= cursor:
                        continue
                    raw = memoryview(frame.planes[0]).cast("B")[
                        : frame.samples * stride
                    ]
                    while cursor < predicted:
                        if stop():
                            return
                        limit = min(predicted, (first + 1) * BLOCK * 48)
                        if at > cursor:
                            block.extend(bytes((min(at, limit) - cursor) * stride))
                            cursor = min(at, limit)
                        if limit > cursor:
                            block.extend(
                                raw[(cursor - at) * stride : (limit - at) * stride]
                            )
                            cursor = limit
                        if cursor == (first + 1) * BLOCK * 48:
                            self.check()
                            self.db.call(
                                "wave",
                                block,
                                track=track,
                                channels=channels,
                                block=first,
                            )
                            yield first
                            first += 1
                            block.clear()
                            if first > last:
                                return
                            if not repair and self.db.get(key, first):
                                break
                    else:
                        continue
                    break
                else:
                    if block and not stop():
                        self.check()
                        self.db.call(
                            "wave", block, track=track, channels=channels, block=first
                        )
                        yield first
                    return

    def thumbnails(self, plan, width, height, stream=0, stop=lambda: False):
        self.check()
        if not (1 <= width <= 640 and 1 <= height <= 360):
            raise ValueError("thumbnail bounds")
        key = f"thumb/{stream}/{width}/{height}/{plan['step']}"
        origin = self.info["origin_us"]
        container = None
        try:
            for phase in ("visible", "prefetch"):
                missing = []
                for t in plan[phase]:
                    if stop():
                        return
                    rgb = self.db.get(key, t)
                    if rgb is None:
                        missing.append(t)
                    elif phase == "visible":
                        yield t, rgb
                if not missing:
                    continue
                if container is None:
                    container = self.open()
                    s = container.streams[stream]
                    s.codec_context.thread_count = 2
                current = None
                for t in sorted(missing):
                    if stop():
                        return
                    if current is None or t - current > 2000:
                        anchor = self.db.get(f"gop/{stream}", t * 1000, prev=True)
                        tick = int((origin + t * 1000) / 1000000 / s.time_base)
                        if anchor:
                            (k,) = struct.unpack("<q", anchor)
                            if 0 <= (tick - k) * s.time_base <= 2:
                                tick = k
                        container.seek(tick, stream=s, backward=True)
                        self.seeks += 1
                        decoder = container.decode(s)
                        current = None
                    prior_frame = None
                    while current is None or current < t:
                        if stop():
                            return
                        frame = next(decoder, None)
                        if frame is None:
                            frame = prior_frame
                            break
                        self.frames += 1
                        if frame.pts is not None:
                            prior_frame = frame
                            current = round(
                                frame.pts * frame.time_base * 1000 - origin / 1000
                            )
                    if frame is None or stop():
                        break
                    rgb = frame.to_ndarray(
                        width=width, height=height, format="rgb24"
                    ).tobytes()
                    self.check()
                    if stop():
                        return
                    self.db.put(key, rgb, t)
                    if phase == "visible":
                        yield t, rgb
        finally:
            if container is not None:
                container.close()
