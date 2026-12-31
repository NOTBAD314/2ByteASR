"""Writes pictures the program drew into one video file, on a thread of its own (2026-12-23, out of ``nested_render``).

``FilmWriter`` takes B, G, R, A with straight alpha. FFV1 keeps every pixel and the alpha; ``opaque`` is H.264 at a
quality where the difference cannot be seen, tagged BT.709 like camera footage, for pictures nothing shows through.

Matroska keeps whole milliseconds. They are rounded down here: a reader asks for the last picture at or before its own
time, and picture 2 of 30 a second, rounded up to 67 ms, would come too late for 66.67.
"""
from __future__ import annotations

import queue
import threading
from fractions import Fraction

MILLISECOND = Fraction(1, 1000)
OPAQUE = dict(preset="ultrafast", crf="13", **{"x264-params": "colorprim=bt709:transfer=bt709:colormatrix=bt709"})
LOSSLESS = dict(level="3", slices="12", slicecrc="0")     # slices: decoded in parallel


class FilmWriter:
    """``write`` every picture in order, then ``finish``. ``stop`` always, in a ``finally``."""

    def __init__(self, target, width, height, fps, *, opaque=False, name="film-encode"):
        self.target, self.width, self.height, self.fps, self.opaque = str(target), int(width), int(height), fps, opaque
        self.count = 0
        self._waiting = queue.Queue(maxsize=6)        # pictures the encoder has not taken yet (8 MB each at 1080p)
        self._failure = []
        self._stop = threading.Event()
        self._worker = threading.Thread(target=self._encode, name=name, daemon=True)
        self._worker.start()

    def _encode(self):
        import av
        from av.video.reformatter import ColorRange, Colorspace
        try:
            with av.open(self.target, mode="w", format="matroska") as container:
                stream = container.add_stream("libx264" if self.opaque else "ffv1", rate=self.fps)
                stream.width, stream.height = self.width, self.height
                stream.codec_context.time_base = MILLISECOND
                stream.pix_fmt = "yuv420p" if self.opaque else "bgra"
                stream.options = dict(OPAQUE if self.opaque else LOSSLESS)
                while True:
                    frame = self._waiting.get()
                    if frame is None or self._stop.is_set():
                        break
                    if self.opaque:
                        frame = frame.reformat(format="yuv420p", dst_colorspace=Colorspace.ITU709,
                                               dst_color_range=ColorRange.MPEG)
                    for packet in stream.encode(frame):
                        container.mux(packet)
                if not self._stop.is_set():
                    for packet in stream.encode():
                        container.mux(packet)
        except BaseException as error:  # noqa: BLE001 - handed to the drawing thread
            self._failure.append(error)
            self._stop.set()

    def _hand(self, frame):
        while not self._stop.is_set():
            try:
                self._waiting.put(frame, timeout=.1)
                return
            except queue.Full:
                continue

    def write(self, pixels):
        """``pixels``: height x width x 4. It is copied, so the painter may use its canvas again."""
        import av
        frame = av.VideoFrame.from_ndarray(pixels, format="bgra")
        frame.pts, frame.time_base = int(self.count * 1000 / Fraction(self.fps)), MILLISECOND
        self.count += 1
        self._hand(frame)
        if self._failure:
            raise self._failure[0]

    def finish(self):
        self._hand(None)
        self._worker.join()
        if self._failure:
            raise self._failure[0]

    def stop(self):
        self._stop.set()
        while self._worker.is_alive():            # let a blocked encoder see the stop
            try:
                self._waiting.get_nowait()
            except queue.Empty:
                pass
            try:
                self._waiting.put_nowait(None)
            except queue.Full:
                pass
            self._worker.join(.05)
