"""Private decoder process. PyAV and Studio must not compete for the GIL."""

import json
import mmap
import subprocess
import sys
from collections import OrderedDict

import av

LIMIT = 8 * 1024 * 1024


class Reader:
    """Own one persistent verified map and a small LRU of PyAV contexts."""

    def __init__(self, exe, cache, binding):
        self.binding = binding
        self.movies = OrderedDict()
        self.frames = OrderedDict()
        self.proc = subprocess.Popen(
            [exe, "--serve"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        try:
            self.send({"binding": binding, "cache": str(cache)})
        except BaseException:
            self.close()
            raise

    def send(self, request):
        self.proc.stdin.write((json.dumps(request) + "\n").encode())
        self.proc.stdin.flush()

    def select(self, us):
        self.send({"source_us": us})
        answer = self.proc.stdout.readline()
        if not answer:
            raise OSError("source or reader unavailable")
        return json.loads(answer)

    def decode(self, us, clip_start, clip_end):
        picture = None
        try:
            picture = self._decode(us, clip_start, clip_end)
            return picture
        finally:
            # All misses break continuity, including a revoked post-decode map.
            if picture is None:
                self.frames.clear()
                for movie in self.movies.values():
                    movie.close()
                self.movies.clear()

    def _decode(self, us, clip_start, clip_end):
        row = self.select(us)
        if row["kind"] != "proxy":
            return None
        pts = row["source_pts_us"]
        if not (clip_start <= pts <= us < min(clip_end, row["until_us"])):
            return None
        path = row["video"]
        key = (path, row["seek_us"])
        if key in self.frames:
            self.frames.move_to_end(key)
            return self.frames[key], pts
        f = self.movies.pop(path, None)
        if f is None:
            f = av.open(path, timeout=(2, 2))
            f.streams.video[0].codec_context.thread_count = 1
        self.movies[path] = f
        if len(self.movies) > 8:
            self.movies.popitem(last=False)[1].close()
        s = f.streams.video[0]
        tick = row["seek_us"]
        if s.time_base.numerator != 1 or s.time_base.denominator != 1000000:
            raise ValueError("unexpected MOV time base")
        f.seek(tick, stream=s, backward=True)
        for frame in f.decode(s):
            if frame.pts is None or frame.pts > tick:
                return None
            if frame.pts < tick:
                continue
            v = frame.reformat(format="rgb24", threads=1)
            rgb = (v.width, v.height, v.planes[0].line_size, bytes(v.planes[0]))
            if self.select(us) != row:
                return None
            self.frames[key] = rgb
            while sum(len(item[3]) for item in self.frames.values()) > 48 * 1024 * 1024:
                self.frames.popitem(last=False)
            return rgb, pts
        return None

    def close(self):
        for f in self.movies.values():
            f.close()
        self.movies.clear()
        self.frames.clear()
        proc, self.proc = self.proc, None
        if proc is None:
            return
        try:
            if proc.poll() is None:
                proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=2)
        finally:
            try:
                proc.stdin.close()
            finally:
                proc.stdout.close()


def serve():
    stream = sys.stdin.buffer
    init = json.loads(stream.readline())
    with mmap.mmap(-1, LIMIT, tagname=init["tag"]) as shared:
        reader = Reader(init["exe"], init["cache"], init["binding"])
        try:
            for line in stream:
                picture = reader.decode(*json.loads(line))
                response = None
                if picture:
                    (width, height, stride, data), pts = picture
                    if len(data) <= LIMIT:
                        shared[: len(data)] = data
                        response = [width, height, stride, len(data), pts]
                print(json.dumps(response), flush=True)
        finally:
            reader.close()


if __name__ == "__main__":
    serve()
