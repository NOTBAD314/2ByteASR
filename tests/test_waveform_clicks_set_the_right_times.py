"""「精確打軸」：直接在波形上點、拖，設定字幕的開始與結束。用真的時間軸和真的滑鼠事件。"""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import (AudioClip, AudioTrack, MediaAsset, StudioCue, StudioMedia, StudioSpeaker, SubtitleProject,
                                                VideoClip, VideoTrack)

LEFT, RIGHT, MIDDLE = Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton, Qt.MouseButton.MiddleButton
PRESS, MOVE, RELEASE = QMouseEvent.Type.MouseButtonPress, QMouseEvent.Type.MouseMove, QMouseEvent.Type.MouseButtonRelease


class Desk:
    """一條時間軸，選著 2000–3000 毫秒那一句。"""

    def __init__(self):
        from twobyteasr.studio.studio_ui import WaveformTimeline
        self.timeline = WaveformTimeline()
        self.timeline.resize(1400, 560)
        self.project = SubtitleProject(StudioMedia("a.mp4", duration_ms=6000), speakers=[StudioSpeaker("S01", "主播")], cues=[
            StudioCue("a", 0, 1200, "前一句", speaker_id="S01"), StudioCue("b", 2000, 3000, "這一句", speaker_id="S01"),
            StudioCue("c", 4000, 5000, "後一句", speaker_id="S01")])
        self.project.media_pool = [MediaAsset("m", "a.mp4", duration_ms=6000)]
        self.project.video_tracks = [VideoTrack("V1", "V1", clips=[VideoClip("v", "m", 0, 6000, 0, 6000)])]
        self.project.audio_tracks = [AudioTrack("A1", "A1", clips=[AudioClip("s", "m", 0, 6000, 0, 6000)])]
        self.timeline.set_project(self.project)
        self.timeline.set_visible_window(0, 6000)
        self.timeline.selected_id, self.timeline.selected_ids = "b", {"b"}
        self.timeline.waveform_timing.enabled = True
        self.saved, self.sought, self.busy = [], [], []
        self.timeline.timing_edit_committed.connect(lambda edits: self.saved.append(
            {key: (row.start_ms, row.end_ms, row.speaker_id) for key, row in edits.items()}))
        self.timeline.seek_requested.connect(self.sought.append)
        self.timeline.interaction_changed.connect(self.busy.append)
        self.pixel = 1 + 6000 / (self.timeline._time_to_x(6000) - self.timeline._time_to_x(0))

    def mouse(self, kind, ms, button=LEFT, keys=Qt.KeyboardModifier.NoModifier, inside=True):
        rows = list(self.timeline._audio_track_rects().values()) or [self.timeline._track_layout()[2]]
        y = rows[0].center().y() if inside else 2
        point = QPointF(self.timeline._time_to_x(ms), y)
        event = QMouseEvent(kind, point, point, button if kind != MOVE else Qt.MouseButton.NoButton, button if kind != RELEASE else Qt.MouseButton.NoButton, keys)
        {PRESS: self.timeline.mousePressEvent, MOVE: self.timeline.mouseMoveEvent, RELEASE: self.timeline.mouseReleaseEvent}[kind](event)

    def drag(self, *times, button=LEFT):
        self.mouse(PRESS, times[0], button)
        for ms in times[1:]:
            self.mouse(MOVE, ms, button)
        self.mouse(RELEASE, times[-1], button)

    def got(self, start, end):
        row, = self.saved
        (left, right, speaker), = row.values()
        return list(row) == ["b"] and speaker == "S01" and abs(left - start) <= self.pixel and abs(right - end) <= self.pixel


@pytest.fixture
def desk():
    app = QApplication.instance() or QApplication([])
    yield Desk()
    app.processEvents()


def test_a_left_click_sets_the_start_and_a_right_click_sets_the_end(desk):
    desk.drag(1500)
    assert desk.got(1500, 3000) and [tuple(row.values())[0][1] for row in desk.saved] == [3000], "只改開始，結束一毫秒都不動"
    desk.saved.clear()
    desk.drag(3600, button=RIGHT)
    assert desk.got(2000, 3600) and desk.saved[0]["b"][0] == 2000
    assert (desk.project.cues[1].start_ms, desk.project.cues[1].end_ms) == (2000, 3000), "真正修改要經過可復原的編輯，不是直接改字幕"
    assert desk.timeline._timing_preview == {} and desk.busy == [True, False] * 2


@pytest.mark.parametrize("grab, drop, expected", [(2000, 1700, (1700, 3000)), (3000, 3500, (2000, 3500)), (2000, 2600, (2600, 3000)), (3000, 2300, (2000, 2300))])
def test_an_edge_can_be_dragged(desk, grab, drop, expected):
    desk.drag(grab, (grab + drop) // 2, drop)
    assert desk.got(*expected)


@pytest.mark.parametrize("path, expected", [((1400, 1800, 2600), (1400, 2600)), ((2600, 1800, 1400), (1400, 2600))])
def test_dragging_across_the_sound_marks_the_whole_line(desk, path, expected):
    desk.drag(*path)
    assert desk.got(*expected)


def test_the_new_place_is_shown_while_dragging_and_escape_puts_it_back(desk):
    desk.mouse(PRESS, 3000)
    desk.mouse(MOVE, 3500)
    shown = desk.timeline._timing_preview["b"]
    assert shown.start_ms == 2000 and abs(shown.end_ms - 3500) <= desk.pixel and desk.saved == []
    desk.timeline.keyPressEvent(QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
    desk.mouse(RELEASE, 3500)
    assert desk.saved == [] and desk.timeline._timing_preview == {} and desk.busy == [True, False]


@pytest.mark.parametrize("grab, drop, expected", [(2000, 3400, (2950, 3000)), (3000, 1500, (2000, 2050))])
def test_a_line_never_becomes_shorter_than_fifty_milliseconds(desk, grab, drop, expected):
    desk.drag(grab, drop)
    assert desk.saved == [{"b": (*expected, "S01")}]


def test_right_clicking_before_the_line_keeps_a_usable_length(desk):
    desk.drag(1000, button=RIGHT)
    assert desk.saved == [{"b": (2000, 2050, "S01")}]


def test_times_stay_inside_the_video(desk):
    desk.drag(3000, 5900, 9000)
    assert desk.got(2000, 6000) and desk.saved[0]["b"][1] <= 6000


def test_a_tiny_shake_on_an_edge_is_not_a_drag(desk):
    desk.mouse(PRESS, 2000)
    desk.mouse(MOVE, 2000 + desk.pixel)
    assert desk.timeline._timing_preview == {}


def test_the_middle_button_only_moves_the_playhead(desk):
    desk.drag(3600, button=MIDDLE)
    assert desk.saved == [] and len(desk.sought) == 1 and abs(desk.sought[0] * 1000 - 3600) <= desk.pixel


def nothing_saved_after(desk, *, keys=Qt.KeyboardModifier.NoModifier, inside=True, button=RIGHT):
    desk.mouse(PRESS, 3600, button, keys, inside)
    desk.mouse(RELEASE, 3600, button, keys, inside)
    return desk.saved == [] and desk.timeline._timing_preview == {}


def test_locked_unselected_or_several_lines_are_never_retimed(desk):
    desk.timeline.locked_speakers = {"S01"}
    assert nothing_saved_after(desk)
    desk.timeline.locked_speakers = set()
    desk.timeline.selected_ids = {"b", "c"}
    assert nothing_saved_after(desk)
    desk.timeline.selected_id, desk.timeline.selected_ids = "", set()
    assert nothing_saved_after(desk)


def test_it_only_works_when_turned_on_and_on_the_waveform(desk):
    assert nothing_saved_after(desk, inside=False)
    desk.timeline.waveform_timing.enabled = False
    assert nothing_saved_after(desk)
    desk.timeline.waveform_timing.enabled = True
    desk.timeline.set_waveform_visible(False)
    assert nothing_saved_after(desk)


def test_a_line_locked_or_changed_during_the_drag_is_left_alone(desk):
    desk.mouse(PRESS, 3600, RIGHT)
    desk.timeline.locked_speakers = {"S01"}
    desk.mouse(RELEASE, 3600, RIGHT)
    assert desk.saved == []
    desk.timeline.locked_speakers = set()
    desk.mouse(PRESS, 3600, RIGHT)
    desk.timeline.selected_id, desk.timeline.selected_ids = "c", {"c"}
    desk.mouse(RELEASE, 3600, RIGHT)
    assert desk.saved == []


def test_releasing_another_button_does_not_finish_the_drag(desk):
    desk.mouse(PRESS, 3000)
    desk.mouse(MOVE, 3500)
    desk.mouse(RELEASE, 3500, RIGHT)
    assert desk.saved == [] and "b" in desk.timeline._timing_preview
    desk.mouse(RELEASE, 3500)
    assert desk.got(2000, 3500)


def test_nothing_is_recorded_when_the_time_did_not_change(desk):
    desk.timeline.waveform_timing.enabled = True
    exact = desk.timeline._bounded_time_ms(desk.timeline._x_to_time(desk.timeline._time_to_x(3000)))
    desk.project.cues[1].end_ms = desk.timeline._timeline_cue_by_id["b"].end_ms = exact
    desk.drag(3000, button=RIGHT)
    assert desk.saved == []
