"""Real Studio transform card, synthetic two-clip sequence."""
import os
from copy import deepcopy
from pathlib import Path

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest

from tests.test_transform_card_a3 import KEYS, close, video_page
from twobyteasr.studio.tool_panel_pages import show_tool_panel


def test_motion_key_gestures(tmp_path):
    app, page = video_page(tmp_path, KEYS)
    try:
        track = page.project.video_tracks[0]
        target = deepcopy(track.clips[0])
        target.id, target.effects = 'second', {}
        from twobyteasr.projects.studio_project import VideoTrack
        page.project.video_tracks.append(VideoTrack('V2', 'V2', [target]))
        card = page.video_motion_card.parentWidget()
        card.setParent(None)
        card.resize(620, 770)
        card.show()
        card.activateWindow()
        page._video_clip_selected(track.id, track.clips[0].id)
        show_tool_panel(page, 'video')
        listing = page.video_motion_list
        QTest.qWait(350)
        listing.refresh(force=True)
        lane = listing.rows['position'].track
        scale = listing.rows['scale'].track
        gestures = listing.gestures
        assert lane.isVisible() and lane.width() > 40
        out = os.environ.get('MOTION_CAPTURE')

        def capture(name):
            if out:
                assert app.platformName() == 'windows' and card.windowHandle().isExposed()
                assert card.grab().save(str(Path(out) / (name + '.png')))

        def drag(a, b, before_release):
            QTest.mousePress(lane, Qt.LeftButton, pos=a)
            QTest.mouseMove(lane, b)
            QTest.qWait(50)
            capture(before_release)
            if before_release == 'move':
                assert gestures.live.values
            QTest.mouseRelease(lane, Qt.LeftButton, pos=b)

        ruler = listing.ruler
        QTest.mouseClick(ruler, Qt.LeftButton, pos=QPoint(round(ruler.x_of(1800)), 8))
        stamp = page.timeline.playhead_ms
        assert abs(stamp - 1800) < 100
        start = QPoint(round(lane.x_of(2000)), 1)
        QTest.mouseClick(lane, Qt.LeftButton, pos=start)
        assert stamp == page.timeline.playhead_ms
        drag(start, lane.mapFrom(listing, scale.mapTo(listing, QPoint(round(scale.x_of(4000)), scale.height() - 1))), 'box')
        assert gestures.selection == {('position', 3000), ('scale', 3000)}
        hit = QPoint(round(lane.x_of(3000)), round(lane.key_y(3000)))
        QTest.mouseClick(lane, Qt.LeftButton, Qt.ControlModifier, hit)
        assert gestures.selection == {('scale', 3000)}
        QTest.mouseClick(lane, Qt.LeftButton, Qt.ShiftModifier, hit)
        assert len(gestures.selection) == 2
        stack = page.undo_stack
        undo = stack.index()
        drag(hit, hit + QPoint(round(lane.x_of(4000) - lane.x_of(3000)), 0), 'move')
        moved = lane.times()[1]
        assert abs(moved - 4000) < 120 and scale.times()[1] == moved
        assert stamp == page.timeline.playhead_ms and stack.index() == undo + 1
        stack.undo()
        assert lane.times()[1] == scale.times()[1] == 3000
        stack.redo()
        assert lane.times()[1] == scale.times()[1] == moved
        QTest.keyClick(lane, Qt.Key_C, Qt.ControlModifier)
        assert len(page._motion_key_clipboard) == 4
        page._video_clip_selected('V2', target.id)
        page.timeline.set_playhead(1000)
        listing.refresh(force=True)
        QTest.mouseClick(lane, Qt.LeftButton, pos=start)
        QTest.keyClick(lane, Qt.Key_V, Qt.ControlModifier)
        assert scale.times() == lane.times() == [1000]
        capture('pasted')
        QTest.keyClick(lane, Qt.Key_A, Qt.ControlModifier)
        assert len(gestures.selection) == 2
        QTest.keyClick(lane, Qt.Key_Delete)
        assert scale.times() == lane.times() == []
        stack.undo()
        assert scale.times() == lane.times() == [1000]
        assert lane.owns_shortcut('Delete') and lane.owns_shortcut('Ctrl+X')
        QTest.keyClick(lane, Qt.Key_A, Qt.ControlModifier)
        QTest.keyClick(lane, Qt.Key_X, Qt.ControlModifier)
        assert scale.times() == lane.times() == []
        stack.undo()
        print(app.platformName(), card.winId(), stamp, moved, scale.times())
    finally:
        card.close()
        card.deleteLater()
        close(page)
