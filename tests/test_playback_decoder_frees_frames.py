"""Pictures the playback decoder has shown are freed at once, not by the cycle collector (2026-12-14).

PyAV 17 caches the side-data container on a frame whose ``side_data`` was read, and the container points back at
the frame: such a frame is freed only by Python's cycle collector, whose oldest generation seldom runs. The
follower decoder reads every shown picture's display matrix; playing a 4K60 video on V2 grew it from 0.4 GB to
2 GB in 50 seconds (``scripts/verify_playback_memory_headed.py``). ``display_matrix`` reads it without the cache.
"""
import gc
from fractions import Fraction
from types import SimpleNamespace

import av
import pytest

from twobyteasr.playback.video_decode_worker import display_bgra


def _film(path, frames=24, rotation=None):
    with av.open(str(path), 'w') as out:
        stream = out.add_stream('mpeg4', rate=24)
        stream.width, stream.height, stream.pix_fmt = 320, 240, 'yuv420p'
        if rotation is not None:
            stream.set_display_rotation(rotation, hflip=True)
        for index in range(frames):
            picture = av.VideoFrame(320, 240, 'yuv420p')
            for plane in picture.planes:
                plane.update(bytes([index * 9 % 256]) * plane.buffer_size)
            picture.pts = index
            for packet in stream.encode(picture):
                out.mux(packet)
        for packet in stream.encode():
            out.mux(packet)
    return path


def _frames_alive():
    return sum(1 for item in gc.get_objects() if type(item) is av.VideoFrame)


def _left_after(path, use):
    """Decode every frame and hand it to ``use`` with the cycle collector off; frames still alive after."""
    gc.collect()
    before = _frames_alive()
    gc.disable()
    try:
        with av.open(str(path)) as container:
            for frame in container.decode(video=0):
                use(frame)
            frame = None
        return _frames_alive() - before
    finally:
        gc.enable()
        gc.collect()


@pytest.mark.parametrize('rotation', [None, 90])
def test_shown_pictures_do_not_wait_for_the_cycle_collector(tmp_path, rotation):
    film = _film(tmp_path / 'film.mp4', rotation=rotation)
    assert _left_after(film, lambda frame: display_bgra(frame, 1., (160, 120))) == 0


def test_rolling_preview_scaling_frees_its_pictures(tmp_path):
    from av.video.reformatter import VideoReformatter
    from twobyteasr.playback.rolling_preview import VideoCursor
    film = _film(tmp_path / 'film.mp4')
    cursor = SimpleNamespace(sar=1, reformatter=VideoReformatter())
    assert _left_after(film, lambda frame: VideoCursor._scale(cursor, frame, 160, 120)) == 0


def test_display_matrix_is_what_side_data_says(tmp_path):
    import struct
    from twobyteasr.playback.video_decode_worker import display_matrix
    for rotation in (None, 90):
        with av.open(str(_film(tmp_path / f'film-{rotation}.mp4', frames=2, rotation=rotation))) as container:
            frame = next(container.decode(video=0))
            cached = frame.side_data.get('DISPLAYMATRIX')
            assert display_matrix(frame) == (struct.unpack('=9i', bytes(cached)) if cached is not None else None)
            assert (display_matrix(frame) is None) == (rotation is None)
