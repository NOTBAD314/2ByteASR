"""2026-12-09 (user): a card dragged to the timeline should land where the pointer is, not at the
playhead, and the drag should carry a picture so it is clear something is being dragged.

Drags from 本工程素材 already landed at the pointer (``source_timeline_drop``); the ones from
本机素材库 and from a pinned picture went to the playhead whatever the pointer was over.
"""
from __future__ import annotations

import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PIL import Image
from PySide6.QtCore import QMimeData, QPoint, Qt
from PySide6.QtGui import QDrag, QDragEnterEvent, QDragMoveEvent, QDropEvent, QPixmap, QUndoStack
from PySide6.QtWidgets import QApplication, QWidget

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.studio import asset_vault_ui
from twobyteasr.studio.drag_ghost import WIDTH, dress, ghost
from twobyteasr.timeline.studio_media_pool import create_video_track


@pytest.fixture(scope="module", autouse=True)
def app():
    return QApplication.instance() or QApplication([])


def project(tmp_path):
    (tmp_path / "main.mp4").write_bytes(b"x")
    Image.new("RGBA", (64, 64), "#ff00ff").save(tmp_path / "mark.png")
    result = SubtitleProject(media=StudioMedia(path=str(tmp_path / "main.mp4"), display_name="main.mp4",
                                               duration_ms=30_000, fingerprint="main", width=1920, height=1080),
                             cues=[StudioCue("cue", 0, 1_000, "你好")])
    result.validate()
    create_video_track(result)
    create_video_track(result)
    return result


class Panel:
    def __init__(self):
        self.asked = []

    def import_paths(self, paths, **how):
        self.asked.append((list(paths), how))


class Page(QWidget):
    def __init__(self, project):
        super().__init__()
        from twobyteasr.studio.studio_timeline import WaveformTimeline
        self.project = project
        self.timeline = WaveformTimeline(self)
        self.timeline.resize(1200, 560)
        self.timeline.set_project(project)
        self.timeline.set_visible_window(0, 30_000)
        self.timeline.set_playhead(420)
        self.timeline.snap_enabled = False
        self.media_pool_panel = Panel()
        self.drop = asset_vault_ui.VaultDrop(self, self.timeline)


def send(page, kind, point, path, fmt=asset_vault_ui.VAULT_MIME):
    mime = QMimeData()
    mime.setData(fmt, str(path).encode("utf8"))
    event = kind(QPoint(*point), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
                 Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(page.timeline, event)
    return event.isAccepted()      # not the event: pytest printing a dead drag event crashes Qt


def test_the_ghost_is_a_small_copy_of_the_card_and_sits_beside_the_pointer(tmp_path):
    card = QPixmap(400, 260)
    card.fill(Qt.GlobalColor.magenta)
    small = ghost(card)
    assert small.width() == WIDTH and small.height() == round(260 * WIDTH / 400)
    # See-through, so the lane under it stays readable.
    assert 150 < small.toImage().pixelColor(WIDTH // 2, small.height() // 2).alpha() < 255
    owner = QWidget()
    carried = QDrag(owner)
    carried.setMimeData(QMimeData())
    dress(carried, card)
    assert carried.pixmap().width() == WIDTH and carried.hotSpot() == QPoint(10, 10)
    # Nothing to show is not an error.
    empty = QDrag(owner)
    empty.setMimeData(QMimeData())
    dress(empty, QPixmap())
    assert empty.pixmap().isNull()


def test_a_file_dropped_from_the_local_library_lands_at_the_pointer_on_that_track(tmp_path):
    page = Page(project(tmp_path))
    timeline = page.timeline
    top = page.project.video_tracks[2].id
    row = timeline._video_track_rects()[top]
    x = round(timeline._time_to_x(12_000))
    point = (x, round(row.center().y()))
    assert send(page, QDragEnterEvent, point, tmp_path / "mark.png")
    send(page, QDragMoveEvent, point, tmp_path / "mark.png")
    # While over the timeline a line shows where it will start.
    assert page.drop.line.isVisibleTo(timeline) and abs(page.drop.line.at - 12_000) < 60
    assert page.drop.line.track == top
    dropped = send(page, QDropEvent, point, tmp_path / "mark.png")
    assert dropped and not page.drop.line.isVisibleTo(timeline)
    (paths, how), = page.media_pool_panel.asked
    assert paths == [str(tmp_path / "mark.png")]
    assert abs(how["insert_at"] - 12_000) < 60 and how["insert_track"] == top and how["dropped"] is True
    assert how["pip"] is False


def test_a_drop_on_a_track_name_still_goes_to_the_playhead(tmp_path):
    page = Page(project(tmp_path))
    timeline = page.timeline
    row = timeline._video_track_rects()[page.project.video_tracks[1].id]
    for kind in (QDragEnterEvent, QDropEvent):      # Qt drops only on a widget the drag has entered
        send(page, kind, (40, round(row.center().y())), tmp_path / "mark.png", asset_vault_ui.PIN_MIME)
    (_paths, how), = page.media_pool_panel.asked
    assert how == dict(insert_at=int(timeline.playhead_ms), pip=True)


def test_the_time_snaps_to_a_clip_edge_like_other_drops(tmp_path):
    page = Page(project(tmp_path))
    timeline = page.timeline
    timeline.snap_enabled = True
    row = timeline._video_track_rects()[page.project.video_tracks[1].id]
    # 30 s is the end of the main video; 5 px short of it is within the 8 px snap.
    point = (round(timeline._time_to_x(30_000)) - 5, round(row.center().y()))
    for kind in (QDragEnterEvent, QDropEvent):
        send(page, kind, point, tmp_path / "mark.png")
    assert page.media_pool_panel.asked[0][1]["insert_at"] == 30_000


def test_the_insert_uses_the_track_that_was_under_the_pointer(tmp_path):
    work = project(tmp_path)
    top = work.video_tracks[2].id
    stack = QUndoStack()
    stack.push(asset_vault_ui.VaultInsert(work, str(tmp_path / "mark.png"), {"fingerprint": "mark"}, 12_000,
                                          False, top))
    clip, = work.video_tracks[2].clips
    assert clip.timeline_in_ms == 12_000 and not work.video_tracks[1].clips
    stack.undo()
    assert not work.video_tracks[2].clips
    # No track given: as before, the lowest free track above the main video.
    stack.push(asset_vault_ui.VaultInsert(work, str(tmp_path / "mark.png"), {"fingerprint": "mark"}, 12_000))
    assert work.video_tracks[1].clips and not work.video_tracks[2].clips


def test_a_card_in_the_pool_can_be_dragged_in_both_layouts_and_carries_its_picture(tmp_path, monkeypatch):
    """Qt switches dragging off when a list's items are made to stay put; the pool did that after
    switching it on, so in the app no card could be dragged at all (seen in the real window)."""
    from PySide6.QtCore import QObject, QPointF, Signal
    from PySide6.QtGui import QMouseEvent
    from twobyteasr.studio import media_pool_view
    from twobyteasr.timeline.source_selection import SOURCE_MIME
    from twobyteasr.timeline.studio_media_pool import add_media_asset

    class Waves(QObject):
        ready = Signal(str, object)

    work = project(tmp_path)
    add_media_asset(work, tmp_path / "mark.png", fingerprint="mark", duration_ms=5_000,
                    video_metadata={"has_video": True, "width": 64, "height": 64},
                    audio_metadata={"has_audio": False}, materialize_audio=False)
    page = QWidget()
    page.project = work
    view = media_pool_view.MediaPoolView(page, Waves(page), page)
    model = media_pool_view.MediaPoolModel(view)
    view.setModel(model)
    model.refresh(work)
    page.media_pool_panel = SimpleNamespace(model=model)      # the card painter asks it which assets are used
    view.resize(420, 400)
    page.resize(420, 400)
    page.show()
    carried = []

    def keep(drag, *_actions):
        carried.append((drag.mimeData().hasFormat(SOURCE_MIME), drag.pixmap().width()))
        return Qt.DropAction.CopyAction

    monkeypatch.setattr(QDrag, "exec", keep)
    try:
        for thumbnails in (True, False):
            view.set_presentation(thumbnails, 150)
            assert view.dragEnabled()
            card = view.visualRect(model.index(1, 0))
            press = QPointF(card.left() + 12, card.center().y())
            port = view.viewport()

            def mouse(kind, point, button, held):
                QApplication.sendEvent(port, QMouseEvent(kind, point, QPointF(port.mapToGlobal(point.toPoint())),
                                                         button, held, Qt.KeyboardModifier.NoModifier))

            mouse(QMouseEvent.Type.MouseButtonPress, press, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)
            for step in (4, 12, 30, 60):
                mouse(QMouseEvent.Type.MouseMove, press + QPointF(step, step / 2), Qt.MouseButton.NoButton,
                      Qt.MouseButton.LeftButton)
            mouse(QMouseEvent.Type.MouseButtonRelease, press + QPointF(60, 30), Qt.MouseButton.LeftButton,
                  Qt.MouseButton.NoButton)
            assert carried and carried[-1] == (True, WIDTH), (thumbnails, carried)
            carried.clear()
    finally:
        view.shutdown()
        page.close()
