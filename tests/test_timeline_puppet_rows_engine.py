"""The rows under a puppet clip with the real engine: the line that comes is the chain's own swing, and it comes again
after a change. Everything else about the rows is in ``test_timeline_puppet_rows`` with a stand-in.

Skipped where the app's own Node (tools/node) is missing."""
from __future__ import annotations

import os
import time

import numpy as np
import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from twobyteasr.puppet import rig, store  # noqa: E402
from twobyteasr.puppet.clip_binding import KEY  # noqa: E402
from twobyteasr.studio import puppet_bake, puppet_session  # noqa: E402
from twobyteasr.studio.puppet_commands import set_puppet_command  # noqa: E402

from .puppet_fakes import quiet_hooks  # noqa: E402,F401
from .test_puppet_bake_parity import CLIPS, TURNS, one_data_folder  # noqa: E402,F401
from .test_puppet_engine_parity import pack  # noqa: E402,F401
from .test_puppet_follow import SIDE, document  # noqa: E402
from .test_puppet_project import page  # noqa: E402,F401
from .test_puppet_rig_parity import pattern, png  # noqa: E402
from .test_puppet_session import settle  # noqa: E402
from .test_timeline_static_damage import _picture  # noqa: E402


def click(timeline, at):
    for kind, held in ((QEvent.Type.MouseButtonPress, Qt.MouseButton.LeftButton), (QEvent.Type.MouseButtonRelease, Qt.MouseButton.NoButton)):
        QApplication.sendEvent(timeline, QMouseEvent(kind, QPointF(at), QPointF(timeline.mapToGlobal(at.toPoint())),
                                                     Qt.MouseButton.LeftButton, held, Qt.KeyboardModifier.NoModifier))
    settle()


def waited(found, within=60):
    """What ``found`` gives once it gives something, with the GUI thread turning."""
    deadline = time.monotonic() + within
    while (got := found()) is None:
        assert time.monotonic() < deadline, 'it did not come'
        QApplication.processEvents()
        time.sleep(.02)
    return got


def test_the_line_is_the_chains_own_swing_and_follows_a_change(page):  # noqa: F811
    y, x = np.mgrid[0:SIDE, 0:SIDE]
    texture = store.put_texture(png(pattern(SIDE, SIDE, np.where(np.hypot(x - SIDE / 2, y - SIDE / 2) < SIDE * .47, 255, 0))))
    track = page.project.video_tracks[1]
    record = {'id': 'p', 'doc': store.put_document(document(texture=texture, **CLIPS['no wind'])), 'fps': 25., 'keys': dict(TURNS)}
    page.undo_stack.push(set_puppet_command(page.project, track.id, track.clips[0].id, record, '做成木偶'))
    page.resize(1520, 1200)
    settle()
    page._apply_default_timeline_height()
    timeline = page.timeline
    timeline.set_visible_window(0, 1000)
    _picture(timeline, 1.)
    track = page.project.video_tracks[1]
    clip, rows = track.clips[0], timeline.puppet_rows
    click(timeline, rows.arrow(track, clip).center())
    assert rows.open == {track.id: clip.id}
    chain = next(part for part, _rect in rows.rows(track.id) if part.kind == 'chain')

    def there():
        """The curve of what the clip has now, and drawn."""
        _picture(timeline, 1.)
        curve = rows.curves[clip.id, chain.id]
        return curve if curve.values is not None and curve.have == curve.asked else None
    curve = waited(there)
    first, last = puppet_bake.shown_frames(page.project, track, clip, 25.)
    straight = []
    puppet_bake.sway(clip.effects, chain.id, first, last, straight.append, owner='the test')
    assert len(curve.values) == last - first + 1 and np.array_equal(curve.values, np.asarray(waited(lambda: straight[0] if straight else None)))
    assert curve.peak > 1, 'its root is moved by keys: it swings'
    points = rows.line(clip, curve, 25., SIDE)
    assert len(points) > 10 and max(abs(point.y()) for point in points) == pytest.approx(6, abs=.01)

    before = curve.values
    session = puppet_session.of(page)
    assert session.edit('硬一点', lambda doc, rec: (rig.with_preset(doc, chain.id, 'ahoge'), rec))
    settle()
    _picture(timeline, 1.)
    assert rows.curves[clip.id, chain.id].values is not None, 'the old line stays until the new one is there'
    after = waited(there).values
    assert not np.array_equal(before, after) and KEY in clip.effects
