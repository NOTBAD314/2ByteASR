"""One bounded, duplex control session and one continuous project A/V transport."""
from __future__ import annotations

from contextlib import ExitStack
from collections import deque
from dataclasses import replace
from fractions import Fraction
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import base64
import secrets
import socket
import sys
import threading
import time

from .rolling_prefetch import DecoderPair, Graph, Schedule
from .rolling_preview import SAMPLE_RATE


class Control:
    def __init__(self, request):
        self.condition = threading.Condition()
        self.latest = None
        self.serial = int(request["serial"])
        self.project = str(request["project_id"])
        self.paused = self.closed = False
        self.rate = float(request.get("speed", 1.))
        self.ack = self.held = 0
        self.credit = self.played = int(request["start_ms"])*48
        self.guard = threading.Lock()

    def emit(self, status, **data):
        with self.guard:
            print(json.dumps(dict(status=status, **data)), flush=True)

    def read(self, commands):
        try:
            for command in commands:
                with self.condition:
                    kind = command["command"]
                    if kind == "stop":
                        break
                    if kind == "edit":
                        if str(command["project_id"]) != self.project or command["serial"] <= self.serial:
                            continue
                        self.serial = command["serial"]
                        self.latest = command
                    elif kind == "transport":
                        self.paused = bool(command["paused"])
                        self.rate = min(8., max(.125, float(command["speed"])))
                    elif kind == "held":
                        self.held = max(self.held, int(command["serial"]))
                    elif kind == "clock" and command["serial"] == self.serial:
                        self.credit = max(self.credit, int(command["sample"]))
                        self.played = max(self.played, int(command.get("played", self.credit)))
                    elif kind == "accepted":
                        self.ack = max(self.ack, int(command["serial"]))
                    self.condition.notify_all()
        finally:
            with self.condition:
                self.closed = True
                self.condition.notify_all()


def _render(request, target, ctl):
    import av
    from .rolling_raw import RawMux
    graph = Graph.from_message(request)
    schedule = Schedule(graph)
    fps = int(request["fps"])
    width = int(request.get("width", 640))
    height = int(request.get("height", 360))
    if fps <= 0 or SAMPLE_RATE%fps or width < 2 or height < 2 or width%2 or height%2:
        raise ValueError("Invalid preview cadence or geometry")
    step = SAMPLE_RATE//fps
    cursor = int(request["start_ms"])*48
    serial = ctl.serial
    transport = 0
    first = None
    edited = None
    prime = 0
    switched = 0
    anchor = time.monotonic()
    anchor_sample = 0
    parked = False
    rate = ctl.rate
    own_pcm = request.get("pcm_owner") == "application"
    signature = None
    direct = False
    edit_at = 0.
    bootstrapping = True
    pictures = deque()
    published = 0
    startup_pictures = 0
    started = anchor
    with ExitStack() as stack:
        pair = DecoderPair(width, height, step)
        stack.callback(pair.close)
        if own_pcm or not graph.spec.audible:
            mux = RawMux.live_video(target,width,height,fps)
        else:
            out = stack.enter_context(av.open(target,"w",format="matroska",buffer_size=262144,
                options={"live":"1","cluster_time_limit":"1","write_crc32":"0","flush_packets":"1","max_interleave_delta":"1"}))
            mux = RawMux(out,width,height,fps,True)
        def present(picture, when, *, prime_picture=False):
            sent=mux.picture(picture,when,step,repeat=prime_picture or not own_pcm)
            if sent and request.get("audit"):
                ctl.emit("picture", revision=picture.revision, project=picture.project_id, media=picture.media_id,
                    stream=picture.stream_id, pts=picture.source_pts, base=str(picture.time_base),
                    project_sample=picture.project_sample, transport=when)

        while not ctl.closed:
            with ctl.condition:
                command, ctl.latest = ctl.latest, None
            if command is not None:
                updated = Schedule(Graph.from_message(command))
                serial = command["serial"]
                point = min(int(command.get("point_sample", int(command["point"])*48)), updated.stops[-1])
                # A remote edit can only reuse already committed bytes when
                # every source range and gain in that prefix is still identical.
                local = command["fence"] or schedule.first_difference(updated, point, cursor) is not None
                schedule = updated
                graph = schedule.graph
                if local:
                    # Audio has already irrevocably granted the prefix before
                    # point. Publish its last valid pictures, never an old one
                    # at/after point. The remaining prefetched pictures retract.
                    frontier = cursor-(transport-published)
                    if own_pcm and command.get("allow_fast") and frontier <= point:
                        while pictures and pictures[0][0].project_sample < point and frontier < point:
                            previous, when, stop = pictures[0]
                            if frontier+(stop-when) > point:
                                break
                            pictures.popleft()
                            present(previous, when)
                            frontier += stop-when
                            published = stop
                    direct = bool(own_pcm and command.get("allow_fast") and frontier == point)
                    pictures.clear()
                    transport = published
                    pair.retarget(schedule, point)
                    cursor = point
                    edited = (transport, point)
                    prime = 1 if direct else 5
                    parked = False
                    signature = None
                    ctl.credit = ctl.played = point
                    edit_at = time.monotonic()
                    if not direct:
                        ctl.emit("fenced", serial=serial, transport_sample=transport, project_sample=point)
                else:
                    pictures = deque((replace(p, revision=graph.revision), when, stop) for p, when, stop in pictures)
                    ctl.emit("adopted", serial=serial, project_sample=cursor)
            if edited and prime == 0 and ctl.ack < serial:
                with ctl.condition:
                    if ctl.latest is None and ctl.ack < serial and not ctl.closed:
                        ctl.condition.wait(.02)
                parked = True
                continue
            if edited and prime == 0:
                edited = None
                parked = True
            if ctl.paused and not prime:
                with ctl.condition:
                    if ctl.latest is None and ctl.paused and not ctl.closed:
                        ctl.condition.wait(.02)
                parked = True
                continue
            if own_pcm:
                while pictures:
                    with ctl.condition:
                        due = pictures[0][0].project_sample < ctl.played
                        bootstrap = bootstrapping and startup_pictures < 12
                        if ctl.latest is not None or ctl.closed or not (due or bootstrap):
                            break
                        front, when, published = pictures.popleft()
                    # One reserved packet may finish. Never block revision
                    # reception behind a slow or suspended network consumer.
                    present(front,when,prime_picture=bootstrapping)
                    startup_pictures += 1
            if cursor >= schedule.stops[-1]:
                if edited and prime:
                    ctl.emit("ready", serial=serial, transport_sample=edited[0], project_sample=edited[1], end=True)
                    prime = 0
                    continue
                if pictures:
                    with ctl.condition:
                        ctl.condition.wait(.005)
                    continue
                ctl.emit("end", serial=serial, transport_sample=transport, project_sample=cursor)
                break
            if rate != ctl.rate or parked:
                rate = ctl.rate
                anchor = time.monotonic()
                anchor_sample = transport
                parked = False
            due = anchor+(transport-anchor_sample)/SAMPLE_RATE/rate
            delay = due-time.monotonic()
            if own_pcm and not prime:
                with ctl.condition:
                    if ctl.credit > request["start_ms"]*48:
                        bootstrapping = False
                    lead = 12 if bootstrapping else 4
                    if cursor >= ctl.credit+lead*step and ctl.latest is None and not ctl.closed:
                        ctl.condition.wait(.015)
                        continue
            if not own_pcm and delay > 0 and not prime:
                with ctl.condition:
                    if ctl.latest is None and not ctl.closed:
                        ctl.condition.wait(min(delay, .025))
                continue
            def superseded():
                return ctl.closed or ctl.serial != serial
            waiting = []
            def missed():
                waiting.append(cursor)
                ctl.emit("deadline_miss", serial=serial, project_sample=cursor)
            try:
                block = pair.block(schedule, cursor, superseded, missed)
            except (InterruptedError, OSError, ValueError, RuntimeError):
                if superseded():
                    continue
                raise
            with ctl.condition:
                if edited and not direct and transport == edited[0]:
                    ctl.condition.wait_for(lambda:ctl.held >= serial or superseded(), timeout=1.)
                    if ctl.held < serial and not superseded():
                        ctl.emit("hold", serial=serial, reason="player did not confirm the edit fence")
                        ctl.paused = True
                        ctl.condition.wait_for(lambda:ctl.held >= serial or superseded())
                        continue
                if superseded() or (ctl.paused and not prime):
                    continue
            pic = block.picture
            if pic.revision != graph.revision or any(s.revision != graph.revision for s in block.audio):
                raise RuntimeError("stale project media")
            next_transport = transport+block.end-cursor
            if not own_pcm or prime:
                present(pic,transport,prime_picture=bool(prime))
                published = next_transport
            else:
                pictures.append((pic, transport, next_transport))
            pcm = mux.sound(block, transport)
            if own_pcm:
                ctl.emit("pcm", serial=serial, revision=pic.revision, project_sample=cursor,
                         sample_count=len(pcm), data=base64.b64encode(pcm).decode("ascii"))
            if edited and not direct and transport == edited[0]:
                signature = mux.signature()
            if request.get("audit"):
                ctl.emit("decoded", serial=serial, revision=pic.revision, project=pic.project_id, media=pic.media_id,
                    stream=pic.stream_id, pts=pic.source_pts, base=str(pic.time_base), transport=transport,
                    project_sample=cursor, audio=[(s.revision, s.sample_index, s.source_sample, s.count) for s in block.audio])
            transport += block.end-cursor
            cursor = block.end
            if waiting:
                ctl.emit("deadline_ready", serial=serial, project_sample=waiting[0])
            if first is None:
                first = (time.monotonic()-started)*1000
            if prime:
                prime -= 1
                if not prime:
                    switched += 1
                    if time.monotonic()-edit_at > 1/fps:
                        ctl.emit("deadline_miss", serial=serial, project_sample=edited[1], reason="edit preroll")
                    ctl.emit("spliced" if direct else "ready", serial=serial, transport_sample=edited[0],
                             project_sample=edited[1], signature=signature)
        return dict(codec="rawvideo/I420-bt709", first_ms=first, splices=switched, warm_cuts=pair.warm_cuts, prefetches=pair.prefetches,
                    deadline_misses=pair.misses, wait_ms=pair.wait_ms)


def serve(request, commands):
    # Complete native-library initialization before blocking a Windows pipe
    # reader. Some C runtimes enumerate their descriptors at import time.
    import av, numpy
    ctl = Control(request)
    token = "/"+secrets.token_hex(24)
    accepted = False
    class Connection(BaseHTTPRequestHandler):
        def setup(self):
            self.request.settimeout(3)
            super().setup()
        def log_message(self, *args):
            pass
        def do_GET(self):
            nonlocal accepted
            if self.path != token or accepted:
                self.send_error(404)
                return
            accepted = True
            self.connection.settimeout(3)
            self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            self.connection.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 65536)
            self.send_response(200)
            self.send_header("Content-Type", "video/x-matroska")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                ctl.emit("completed", **_render(request, self.wfile, ctl))
            except (BrokenPipeError, ConnectionResetError):
                if not ctl.closed:
                    ctl.emit("failed", reason="preview consumer disconnected")
            except Exception as error:
                ctl.emit("failed", reason=f"{type(error).__name__}: {error}")
    with HTTPServer(("127.0.0.1", 0), Connection) as server:
        server.timeout = .15
        ctl.emit("listening", url=f"http://127.0.0.1:{server.server_port}{token}")
        threading.Thread(target=ctl.read, args=(commands,), daemon=True, name="rolling-edit-control").start()
        until = time.monotonic()+12
        while not accepted and not ctl.closed and time.monotonic() < until:
            server.handle_request()
        if not accepted and not ctl.closed:
            ctl.emit("failed", reason="preview consumer did not attach")
    return 0


def control_messages(stream):
    """One bounded reader for the opening request and all later commands."""
    import os
    try:
        fd=stream.fileno()
    except (AttributeError,OSError):
        yield from (json.loads(line) for line in stream)
        return
    pending=bytearray()
    while True:
        chunk=os.read(fd,65536)
        if not chunk:
            if pending.strip():raise ValueError("incomplete preview control message")
            return
        pending.extend(chunk)
        while True:
            end=pending.find(b"\n")
            if end<0:break
            line=bytes(pending[:end]);del pending[:end+1]
            yield json.loads(line)
        if len(pending)>32*1024*1024:raise ValueError("oversize preview graph")


def main():
    commands=control_messages(sys.stdin)
    request=next(commands)
    if request.get("protocol")!="rolling-revisions-v1":
        raise ValueError("unsupported rolling worker protocol")
    return serve(request,commands)
