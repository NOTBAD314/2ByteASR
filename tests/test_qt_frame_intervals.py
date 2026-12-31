"""A VFR hold can cover three nominal frames. One step must leave it."""
from fractions import Fraction
from pathlib import Path

import av
import numpy as np
import pytest

from twobyteasr.exports.mp4_frame_clock import playback_grid, regular_video_samples, sample_grid


@pytest.mark.parametrize('fps', [Fraction(24000,1001), Fraction(30000,1001), Fraction(60)])
@pytest.mark.parametrize('vfr',[True,False])
def test_sample_index_keeps_presentation_order_and_export_contract(tmp_path, fps, vfr):
    path = tmp_path / 'adjacent.mov'
    slots = [i for i in range(48) if not vfr or i%9 in (0,1,4,6,7,8)]
    with av.open(str(path), 'w', format='mov',options={'video_track_timescale':str(fps.numerator)}) as out:
        stream = out.add_stream('libx264', rate=fps)
        stream.width, stream.height, stream.pix_fmt = 80, 44, 'yuv420p'
        stream.codec_context.thread_count = 1
        stream.codec_context.time_base = 1/fps
        for k in slots:
            image = av.VideoFrame.from_ndarray(np.full((44,80,3), k, 'u1'), format='rgb24')
            image.pts, image.time_base = k, 1/fps
            for packet in stream.encode(image):
                out.mux(packet)
        for packet in stream.encode():
            out.mux(packet)
    size = path.stat().st_size
    scale, ticks = playback_grid(path)
    assert ticks.flags.writeable is False
    assert all(Fraction(int(t), scale) == i/fps for t, i in zip(ticks,slots))
    assert len(ticks) == len(slots)+1 and ticks[-1] > ticks[-2]
    assert regular_video_samples(path, size, fps, len(slots)) == (not vfr)
    assert (sample_grid(path,size,fps,len(slots),recording=True) is None) == vfr
    path.write_bytes(path.read_bytes()[:-18])
    assert playback_grid(path) is None


def test_invalid_files_are_not_guessed(tmp_path):
    blank = tmp_path / 'missing.mov'
    assert playback_grid(blank) is None
    blank.write_bytes(b'not a movie')
    assert playback_grid(blank) is None

def test_integer_seek_is_strictly_inside_and_step_uses_pts():
    from twobyteasr.studio.studio_qt_preview import _FrameGrid
    grid = _FrameGrid(60, np.array([0,1,4,6,7,8,9], 'int64'))
    assert grid.index(1/60) == 1
    assert grid.index(4/60-.00015) == 1
    assert grid.index(4/60) == 2
    assert grid.index(.15) == 5
    assert grid.parked_ms(.061) == 17
    assert grid.parked_ms(.1) == 101
    assert grid.identify(.016667) == 1
    assert grid.identify(.066666) == 2
    assert grid.identify(.05) is None
    assert grid.index(None) is None
    assert grid.index(.16) is None


def test_old_background_metadata_cannot_cross_to_another_source():
    from PySide6.QtWidgets import QApplication,QWidget
    from twobyteasr.studio.studio_qt_preview import QtEmbeddedVideoController, _FrameGrid
    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    ctrl = QtEmbeddedVideoController(parent)
    ctrl.start()
    grid = _FrameGrid(60, np.array([0,1,4,6], 'int64'))
    try:
        ctrl._load_serial = 10
        ctrl._accept_grid(9, grid)
        assert ctrl._grid is None
        ctrl._accept_grid(10, grid)
        assert ctrl._grid is grid
        ctrl._source_epoch = 8
        ctrl._seek(.051,7)
        assert ctrl._seek_target is None
        ctrl.clear_media()
        assert ctrl._grid is None
        ctrl._accept_grid(10,grid)
        assert ctrl._grid is None
    finally:
        ctrl.close()
        parent.close()
        app.processEvents()

def test_long_grid_search_keeps_integer_storage():
    from twobyteasr.studio.studio_qt_preview import _FrameGrid
    class CheckedTicks(np.ndarray):
        def searchsorted(self, value, side='left', sorter=None):
            # A float key promotes a long int64 table on every decoded frame.
            assert isinstance(value, int)
            return super().searchsorted(value,side=side,sorter=sorter)
    rate = 1_200_000
    ticks = np.arange(1_296_001, dtype=np.int64) * 20000
    grid = _FrameGrid(rate, ticks.view(CheckedTicks))
    for number in (1,539998,1295999):
        assert grid.index(number/60.) == number
        assert grid.index(number/60. - .0000005) == number-1
        assert grid.identify(round(number/60., 6)) == number


@pytest.mark.parametrize('action', ['pause_at_edge', 'pause_during_seek', 'late_grid', 'already_correct', 'resumed'])
def test_exact_pause_and_metadata_arrival_order(action):
    from unittest.mock import Mock
    from PySide6.QtWidgets import QApplication, QWidget
    from PySide6.QtGui import QImage
    from PySide6.QtMultimedia import QMediaPlayer
    from twobyteasr.studio.studio_qt_preview import QtEmbeddedVideoController, _FrameGrid
    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    actor = QtEmbeddedVideoController(parent)
    actor.start()
    qt = actor.player
    grid = _FrameGrid(25, np.arange(51, dtype=np.int64))
    source = Mock()
    source.playbackState.return_value = QMediaPlayer.PausedState
    source.position.return_value = 1000
    actor.player = source
    actor._load_serial = 4
    actor._loaded = True
    try:
        if action.startswith('pause'):
            actor._grid = grid
            actor._first_frame = True
            actor._desired_paused = False
            if action == 'pause_at_edge':
                assert actor.post_set_paused(True, position_seconds=1.)
                app.processEvents()
            else:
                actor.seek(1.)
                actor.set_paused(True)
            source.setPosition.assert_called_with(1001)
        else:
            actor._indexing = True
            actor.seek(1.)
            source.setPosition.assert_called_with(1000)
            image = QImage(8, 8, QImage.Format_RGB32)
            image.fill(0)
            frame = Mock()
            frame.toImage.return_value = image
            at = 1000000 if action == 'already_correct' else 960000
            frame.startTime.return_value = at
            frame.endTime.return_value = at+40000
            actor._frame(frame)
            assert not actor._seek_pending
            if action == 'resumed':
                actor.set_paused(False)
                actor.set_paused(True)
            source.setPosition.reset_mock()
            actor._accept_grid(4,grid)
            if action == 'late_grid':
                source.setPosition.assert_called_once_with(1001)
                assert actor._seek_pending
            else:
                source.setPosition.assert_not_called()
                if action == 'already_correct':
                    assert actor.observed_property('video-frame-info')['end'] == 1.04
    finally:
        actor.player = qt
        actor.close()
        parent.close()
        app.processEvents()


def test_track_with_tail_edit_does_not_offer_unplayed_pictures(tmp_path):
    # Keep every encoded sample and change just the movie edit list.
    from struct import pack_into, unpack_from
    path = tmp_path/'shortened.mov'
    with av.open(str(path),'w',format='mov',options={'movie_timescale':'1000'}) as out:
        video = out.add_stream('libx264', rate=25)
        video.width, video.height, video.pix_fmt = 80, 44, 'yuv420p'
        video.codec_context.thread_count = 1
        for k in range(50):
            fr = av.VideoFrame.from_ndarray(np.full((44,80,3), k, 'u1'),format='rgb24')
            fr.time_base, fr.pts = Fraction(1,25), k
            for packet in video.encode(fr):
                out.mux(packet)
        for packet in video.encode():
            out.mux(packet)
    scale, grid = playback_grid(path)
    assert len(grid)==51
    data = bytearray(path.read_bytes())
    start = data.index(b'elst')+4
    assert unpack_from('>II',data,start)==(0,1)
    assert unpack_from('>I',data,start+8)==(2000,)
    pack_into('>I',data,start+8,1000)
    path.write_bytes(data)
    scale, edited = playback_grid(path)
    assert len(edited)==26 and int(edited[-1])==scale
    assert Fraction(int(edited[-2]),scale)==Fraction(24,25)
    # Rewriting the length to 1.011 s cannot be represented at the track's
    # 12,800 Hz base. Preserve the 1.000 s picture for exactly 11 ms.
    pack_into('>I',data,start+8,1011)
    path.write_bytes(data)
    units, non_integral = playback_grid(path)
    assert len(non_integral)==27
    assert Fraction(int(non_integral[-2]),units)==1
    assert Fraction(int(non_integral[-1]),units)==Fraction(1011,1000)


@pytest.mark.parametrize('outcome', ['correct', 'prior', 'unavailable', 'new_seek', 'play'])
def test_nonzero_preroll_has_no_unverified_flash(outcome):
    from unittest.mock import Mock
    import time
    from PySide6.QtWidgets import QApplication, QWidget
    from PySide6.QtGui import QImage
    from PySide6.QtMultimedia import QMediaPlayer
    from twobyteasr.studio.studio_qt_preview import QtEmbeddedVideoController, _FrameGrid
    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    actor = QtEmbeddedVideoController(parent)
    actor.start()
    qt = actor.player
    player = actor.player = Mock()
    player.playbackState.return_value = QMediaPlayer.PausedState
    player.position.return_value = 1000
    actor._loaded = True
    actor._indexing = True
    actor._load_serial = 6
    actor._grid_grace_until = time.monotonic()+1
    table = _FrameGrid(25, np.arange(51, dtype=np.int64))
    image = QImage(8, 8, QImage.Format_RGB32)
    image.fill(0x003355)
    def send(pts):
        picture = Mock()
        picture.toImage.return_value = image
        picture.startTime.return_value = pts
        picture.endTime.return_value = pts + 40000
        actor._frame(picture)
    try:
        actor.seek(1.)
        send(960000 if outcome=='prior' else 1000000)
        assert actor.surface.frame.isNull() and actor._seek_pending
        delayed = actor._unverified_frame[0]
        if outcome=='new_seek':
            actor.seek(1.2)
            actor._release_candidate(delayed)
            assert actor.surface.frame.isNull() and actor._seek_pending
            send(1200000)
        if outcome=='play':
            actor.set_paused(False)
            actor._release_candidate(delayed)
            assert actor.surface.frame.isNull()
            send(1040000)
        actor._accept_grid(6, None if outcome=='unavailable' else table)
        if outcome=='prior':
            assert actor.surface.frame.isNull() and actor._seek_pending
            player.setPosition.assert_called_with(1001)
            send(1000000)
        assert not actor._seek_pending and not actor.surface.frame.isNull()
        assert actor.observed_property('video-frame-info')['pts']=={'play':1.04, 'new_seek':1.2}.get(outcome,1.)
        count=actor._frame_sequence
        actor._release_candidate(delayed)
        assert actor._frame_sequence==count
    finally:
        actor.player = qt
        actor.close()
        parent.close()
        app.processEvents()
