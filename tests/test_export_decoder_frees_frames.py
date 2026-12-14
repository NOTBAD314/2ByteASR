"""Pictures the export decoder hands on are freed while the export runs (2026-12-13).

PyAV 17 ties a frame whose side data was read (the display matrix) to its side-data container in a reference cycle.
Only Python's cycle collector frees such a frame, and frames on their way through the painters reach the oldest
generation, which is seldom collected: a 4K export decoded on the CPU grew past 16 GB.
"""
import gc
from fractions import Fraction

import av
import pytest

from twobyteasr.exports import effect_stream


def _film(path, frames=48):
    with av.open(str(path), 'w') as out:
        stream = out.add_stream('mpeg4', rate=24)
        stream.width, stream.height, stream.pix_fmt = 320, 240, 'yuv420p'
        for index in range(frames):
            picture = av.VideoFrame(320, 240, 'yuv420p')
            for plane in picture.planes:
                plane.update(bytes([index * 5 % 256]) * plane.buffer_size)
            picture.pts = index
            for packet in stream.encode(picture):
                out.mux(packet)
        for packet in stream.encode():
            out.mux(packet)


def _frames_alive():
    return sum(1 for item in gc.get_objects() if type(item) is av.VideoFrame)


def test_read_pictures_do_not_wait_for_the_oldest_generation(tmp_path, monkeypatch):
    film = tmp_path / 'film.mp4'
    _film(film)
    monkeypatch.setattr(effect_stream, '_UNCOLLECTED_BYTES', 320 * 240 * 4)     # collect every few pictures
    gc.collect()
    before = _frames_alive()
    gc.disable()        # as when the oldest generation is not due: only the decoder's own collections run
    try:
        decoder = effect_stream.WindowDecoder(str(film), None, 'cpu')
        try:
            for index in range(48):
                pixels, _receipt = decoder.read(Fraction(index, 24), context={'timeline_frame_index': index})
                del pixels, _receipt
        finally:
            decoder.close()
        left = _frames_alive() - before
    finally:
        gc.enable()
        gc.collect()
    assert left <= 8, f'{left} decoded pictures still held after 48 reads'
