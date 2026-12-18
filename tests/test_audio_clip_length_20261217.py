"""2026-12-17 (user): the length of a sound clip can be dragged; Q / W with a sound chosen change that
sound and leave the video track alone; F opens the source of a sound on any A track; a right click on a
sound offers 人声分离; the yellow volume line shows only on the A row under the pointer."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from tests.test_studio_source_monitor_ui import page as workbench  # noqa: F401 - fixture
from twobyteasr.studio import timeline_track_gain
from twobyteasr.timeline import audio_clip_trim
from twobyteasr.timeline.source_selection import SourceInsertCommand, SourceSelection


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def sounds(workbench):
    """A lane of its own with two pieces of song.wav: 4-7 s (source 1-4 s) and 9-11 s (source 0-2 s)."""
    page, project = workbench, workbench.project
    song = next(a for a in project.media_pool if a.display_name == "song.wav")
    known = {t.id for t in project.audio_tracks}
    page.undo_stack.push(SourceInsertCommand(project, SourceSelection(song.asset_id, 1000, 4000, "audio"), 4000, "new", "new"))
    lane = next(t.id for t in project.audio_tracks if t.id not in known)
    page.undo_stack.push(SourceInsertCommand(project, SourceSelection(song.asset_id, 0, 2000, "audio"), 9000, "new", lane))
    timeline = page.timeline
    timeline.set_waveform_visible(True)
    timeline.set_visible_window(0, 20_000)
    timeline.snap_enabled = False
    timeline.refresh_media_graph()
    QApplication.processEvents()
    clips = sorted(next(t for t in project.audio_tracks if t.id == lane).clips, key=lambda c: c.timeline_in_ms)
    assert [(c.timeline_in_ms, c.timeline_out_ms) for c in clips] == [(4000, 7000), (9000, 11000)]
    return page, lane, [c.id for c in clips], song


def _clip(page, key):
    return audio_clip_trim.find(page.project, key)[1]


def _ends(page, key):
    clip = _clip(page, key)
    return clip.timeline_in_ms, clip.timeline_out_ms, clip.source_in_ms, clip.source_out_ms


def _pictures(page):
    return [(t.id, c.id, c.timeline_in_ms, c.timeline_out_ms, c.source_in_ms) for t in page.project.video_tracks for c in t.clips]


def _mouse(widget, kind, point, buttons=Qt.MouseButton.NoButton):
    point = QPointF(point)
    button = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseMove else Qt.MouseButton.LeftButton
    QApplication.sendEvent(widget, QMouseEvent(kind, point, QPointF(widget.mapToGlobal(point.toPoint())),
                                               button, buttons, Qt.KeyboardModifier.NoModifier))
    QApplication.processEvents()


def _drag(page, lane, from_ms, to_ms, nudge=0):
    timeline = page.timeline
    row = timeline._audio_track_rects()[lane]
    y = row.bottom() - 8
    start, end = QPointF(timeline._time_to_x(from_ms) + nudge, y), QPointF(timeline._time_to_x(to_ms) + nudge, y)
    _mouse(timeline, QEvent.Type.MouseMove, start)
    edge = timeline._media_edge_hover
    _mouse(timeline, QEvent.Type.MouseButtonPress, start, Qt.MouseButton.LeftButton)
    for step in range(1, 5):
        _mouse(timeline, QEvent.Type.MouseMove, start + (end - start) * step / 4, Qt.MouseButton.LeftButton)
    _mouse(timeline, QEvent.Type.MouseButtonRelease, end)
    return edge


def test_dragging_an_end_changes_only_that_sound(app, sounds):
    page, lane, (first, second), _song = sounds
    pictures, steps = _pictures(page), page.undo_stack.index()
    edge = _drag(page, lane, 7000, 6000, nudge=-3)
    assert edge == (lane, first, "trim_right")
    start, end, source_in, source_out = _ends(page, first)
    assert start == 4000 and abs(end - 6000) <= 60 and source_in == 1000 and abs(source_out - 3000) <= 60
    # Longer again, past where it ended before: up to the clip beside it, never over it.
    _drag(page, lane, end, 8000, nudge=-3)
    assert abs(_ends(page, first)[1] - 8000) <= 60
    _drag(page, lane, 4000, 4500, nudge=3)
    start, _end, source_in, _out = _ends(page, first)
    assert abs(start - 4500) <= 60 and abs(source_in - 1500) <= 60
    assert _ends(page, second) == (9000, 11000, 0, 2000) and _pictures(page) == pictures
    assert page.undo_stack.index() == steps + 3
    for _ in range(3):
        page.undo_stack.undo()
    assert _ends(page, first) == (4000, 7000, 1000, 4000)


def test_the_middle_of_a_sound_still_moves_it(app, sounds):
    page, lane, (first, _second), _song = sounds
    _drag(page, lane, 5500, 6000)
    start, end, source_in, source_out = _ends(page, first)
    assert abs(start - 4500) <= 60 and end - start == 3000 and (source_in, source_out) == (1000, 4000)


def test_a_sound_stops_at_its_material(app, sounds):
    page, lane, (first, second), _song = sounds
    _drag(page, lane, 4000, 1000, nudge=3)
    assert _ends(page, first)[0] == 3000 and _ends(page, first)[2] == 0       # its first second was cut away: that is all
    with pytest.raises(ValueError):
        audio_clip_trim.trim_command(page.project, {first: (4000, 9500)})     # over the next clip
    assert _ends(page, second)[0] == 9000


def test_q_and_w_set_the_ends_of_a_chosen_sound_and_never_cut_the_video(app, sounds):
    page, lane, (first, second), _song = sounds
    pictures = _pictures(page)
    timeline = page.timeline
    _mouse_at = QPointF(timeline._time_to_x(5500), timeline._audio_track_rects()[lane].bottom() - 8)
    _mouse(timeline, QEvent.Type.MouseButtonPress, _mouse_at, Qt.MouseButton.LeftButton)
    _mouse(timeline, QEvent.Type.MouseButtonRelease, _mouse_at)
    assert timeline.selected_audio_clip_ids == {first}
    timeline.playhead_ms = 5000
    page._dispatch_shortcut_sequence("Q")
    assert _ends(page, first) == (5000, 7000, 2000, 4000)
    timeline.playhead_ms = 6200
    page._dispatch_shortcut_sequence("W")
    assert _ends(page, first) == (5000, 6200, 2000, 3200)
    # Longer too: the playhead outside the clip pulls the end out to it ...
    timeline.playhead_ms = 8000
    page._dispatch_shortcut_sequence("W")
    assert _ends(page, first) == (5000, 8000, 2000, 5000)
    # ... as far as the next clip lets it.
    timeline.playhead_ms = 10_000
    page._dispatch_shortcut_sequence("W")
    assert _ends(page, first)[1] == 9000 and _ends(page, second) == (9000, 11000, 0, 2000)
    assert _pictures(page) == pictures
    page.undo_stack.undo()
    assert _ends(page, first) == (5000, 8000, 2000, 5000)


def test_sound_linked_to_a_picture_is_trimmed_with_it(app, sounds):
    page, _lane, _clips, _song = sounds
    timeline, project = page.timeline, page.project
    pair = next(((t, c) for t in project.audio_tracks for c in t.clips if audio_clip_trim.owner(project, c.id)), None)
    if pair is None:
        pytest.skip("the fixture project has no linked sound")
    track, clip = pair
    lane_v, picture = audio_clip_trim.owner(project, clip.id)
    row = timeline._audio_track_rects()[track.id]
    timeline.set_visible_window(max(0, clip.timeline_out_ms - 10_000), 20_000)
    x = timeline._time_to_x(clip.timeline_out_ms) - 3
    assert timeline._media_edge_at(QPointF(x, row.bottom() - 8).toPoint()) == (lane_v.id, picture.id, "trim_right")
    with pytest.raises(ValueError):
        audio_clip_trim.trim_command(project, {clip.id: (clip.timeline_in_ms, clip.timeline_out_ms - 500)})


def test_f_opens_the_source_of_a_sound(app, sounds, monkeypatch):
    page, _lane, (first, _second), song = sounds
    monkeypatch.setattr(page.source_monitor, "_load_current", lambda: None)
    from twobyteasr.timeline.studio_selection import ClipSelection
    page.timeline._publish_clip_selection(ClipSelection(audio_ids={first}))
    page.timeline.playhead_ms = 5000
    assert page._match_frame()
    monitor = page.source_monitor
    assert monitor.asset.asset_id == song.asset_id and monitor.view_kind() == "audio"
    assert monitor.range_ms() == (1000, 4000) and abs(monitor.position_ms - 2000) <= 50


def test_right_click_on_a_sound_offers_separation(app, sounds, monkeypatch):
    page, lane, (first, _second), _song = sounds
    from types import SimpleNamespace
    from twobyteasr.design import studio_theme
    from twobyteasr.studio import vocal_separation_ui
    from twobyteasr.timeline.studio_selection import ClipSelection
    from twobyteasr.timeline.studio_track_delete import track_menu
    page.timeline._publish_clip_selection(ClipSelection(audio_ids={first}))
    seen, opened = {}, []

    class Menu:
        def addAction(self, text, run=None):
            seen[text] = run
            return SimpleNamespace(setEnabled=lambda _on: None)

        def addSeparator(self): pass

        def exec(self, _at):
            next(run for text, run in seen.items() if text.startswith("人声分离"))()
    monkeypatch.setattr(studio_theme, "create_studio_menu", lambda _page: Menu())
    monkeypatch.setattr(vocal_separation_ui, "open_panel", lambda page, tab, **values: opened.append((tab, values)))
    track_menu(page, "audio", lane, None)
    assert any(text.startswith("查看源素材") for text in seen) and any(text.startswith("BGM") for text in seen)
    assert opened == [(0, {"track_id": lane, "clip_ids": {first}})]


def test_the_volume_line_shows_on_the_row_under_the_pointer_only(app, sounds):
    page, lane, _clips, _song = sounds
    timeline = page.timeline
    QApplication.sendEvent(timeline, QEvent(QEvent.Type.Leave))
    row = timeline._audio_track_rects()[lane]

    def yellow():
        image = timeline.grab().toImage()
        ratio = image.width() / timeline.width()
        y = timeline_track_gain.geometry(timeline, lane, row).center().y()
        xs = range(round(timeline._time_to_x(4500)), round(timeline._time_to_x(6500)), 7)
        found = 0
        for x in xs:
            for dy in (-1, 0, 1):
                color = image.pixelColor(round(x * ratio), round((y + dy) * ratio))
                if abs(color.red() - 0xe6) < 24 and abs(color.green() - 0xbf) < 24 and abs(color.blue() - 0x7b) < 30:
                    found += 1
                    break
        return found / len(xs)
    assert yellow() == 0
    _mouse(timeline, QEvent.Type.MouseMove, QPointF(timeline._time_to_x(5500), row.bottom() - 8))
    assert yellow() > .8
    QApplication.sendEvent(timeline, QEvent(QEvent.Type.Leave))
    assert yellow() == 0
