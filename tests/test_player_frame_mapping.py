"""Parent mapping teardown, with no player, GPU or renderer process."""
import mmap
import struct
import sys
import time
from types import SimpleNamespace

import pytest

from twobyteasr.playback.owned_frames import Frames, SIZE
from twobyteasr.playback.studio_mpv import MpvController


@pytest.mark.skipif(sys.platform != "win32", reason="Windows named shared memory")
@pytest.mark.parametrize('state', ['before-child', 'exited', 'async'])
def test_controller_releases_both_slots_while_older_references_remain(tmp_path, state):
    path = tmp_path / 'not-executed.dat'
    path.touch()
    owner = MpvController(path)
    frames = owner.owned_frames = Frames()
    # A second view has the child's lifetime. It must remain fenced even
    # when a delayed edit completion tries to reopen the parent slot.
    peer = mmap.mmap(-1, SIZE, tagname=frames.name)
    try:
        assert frames.begin() == 1
        assert len(peer) == 4096 + 2 * 1920 * 1080 * 4
        assert struct.unpack_from('<Q', peer, 48)[0] == 1
        if state != 'before-child':
            owner._process = SimpleNamespace(poll=lambda: 0)
        if state == 'async':
            owner.close_soon()
            deadline = time.monotonic() + 1.0
            while not frames.data.closed and time.monotonic() < deadline:
                time.sleep(.005)
        else:
            owner.close()
        assert frames.data.closed
        assert owner.owned_frames is None
        owner.close()
        frames.retain(False)
        with pytest.raises(RuntimeError):
            frames.begin()
        assert struct.unpack_from('<Q', peer, 80)[0] == 1
    finally:
        peer.close()
        frames.data.close()
