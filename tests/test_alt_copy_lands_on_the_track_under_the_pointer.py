"""An Alt copy of captions lands on the track under the pointer; before, it always stayed on its own (2026-12-30).

Mouse events go into the real timeline widget and are committed by the page's own ``_copy_selected_clip_group``. The
page around it is a small stand-in; ``test_caption_copy_in_the_real_workbench.py`` uses the real one.
"""
import copy
import os
import random
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent, QUndoStack
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import (
    StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, load_project, save_project,
)
from twobyteasr.recognition.cue_word_alignment import cue_words
from twobyteasr.studio import caption_clipboard
from twobyteasr.studio.studio_timeline import WaveformTimeline
from twobyteasr.studio.studio_ui import SubtitleStudioPage
from twobyteasr.subtitle_rules import subtitle_translation
from twobyteasr.timeline.studio_caption_timeline import ensure_independent_captions
from twobyteasr.timeline.studio_commands import EditCueIntervalsCommand


@pytest.fixture(scope="module", autouse=True)
def app():
    instance = QApplication.instance() or QApplication([])
    yield instance
    QApplication.clipboard().clear()                # an object left there crashes Qt when the program ends
    QApplication.processEvents()


def film():
    p = SubtitleProject(
        StudioMedia("synthetic.mp4", duration_ms=20_000),
        speakers=[StudioSpeaker("S1", "甲"), StudioSpeaker("S2", "乙"), StudioSpeaker("S3", "丙")],
        cues=[StudioCue("a", 1000, 2000, "第一句", speaker_id="S1"), StudioCue("b", 2200, 3000, "第二句", speaker_id="S1"),
              StudioCue("c", 5000, 5800, "第三句", speaker_id="S1"), StudioCue("d", 1200, 2400, "乙的話", speaker_id="S2")])
    p.cues[0].transform = {"position_x": .3, "scale_x": 1.2}
    p.cues[0].appearance_override = {"font_size": 45}
    p.validate()
    ensure_independent_captions(p)
    return p


def content(p):
    """The whole project except the save time, which is kept in whole seconds."""
    payload = copy.deepcopy(p.to_dict())
    payload.pop("updated_at")
    return payload


class Desk:
    route = "event"

    def __init__(self, p, *selected, layer="original"):
        self.project, self.typing, self.notices = p, False, []
        t = self.timeline = WaveformTimeline()
        t.resize(1200, 620)
        t.set_project(p)
        t.set_visible_window(0, 12_000)
        t.snap_enabled = False
        self.undo_stack = QUndoStack()
        self.save_state = SimpleNamespace(setText=self.notices.append)
        t.edit_blocked.connect(self.notices.append)
        t.group_copy_committed.connect(lambda chosen, delta: SubtitleStudioPage._copy_selected_clip_group(self, chosen, delta))
        t.timing_edit_committed.connect(lambda values: self.undo_stack.push(EditCueIntervalsCommand(p, values)))
        self._shortcut_lookup, self._command_callbacks = {"Ctrl+V": "paste_link"}, {"paste_link": lambda: None}
        self._review_mode, self.passed_on = False, []
        if layer == "translation":
            t.set_bilingual(True)
            for n, key in enumerate(selected):
                t.select_translation(key, extend=n > 0, toggle=False)
        elif selected:
            t.set_selected_ids(list(selected), selected[0])

    _changed = staticmethod(lambda *_a, **_k: None)

    def _editing_has_focus(self):
        return self.typing

    def selected_cue_ids(self):
        return list(self.timeline.selected_ids)

    @property
    def selected_cue_id(self):
        return self.timeline.selected_id

    _focus_owns_key = staticmethod(SubtitleStudioPage._focus_owns_key)
    _dispatch_shortcut_sequence = SubtitleStudioPage._dispatch_shortcut_sequence

    def _run_shortcut_callback(self, command, _sequence, _callback):
        self.passed_on.append(command)              # where the workbench asks the other Ctrl+V commands
        return True

    def row(self, speaker):
        rects, translation = self.timeline._track_layout()[:2]
        return (translation if speaker == "translation" else rects[speaker]).center().y()

    def spot(self, milliseconds, speaker):
        return QPointF(self.timeline._time_to_x(milliseconds), self.row(speaker))

    def send(self, kind, point, modifiers):
        held = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseButtonRelease else Qt.MouseButton.LeftButton
        button = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseMove else Qt.MouseButton.LeftButton
        where = QPointF(self.timeline.mapToGlobal(point.toPoint()))
        QApplication.sendEvent(self.timeline, QMouseEvent(kind, point, where, button, held, modifiers))

    def drag(self, start, end, modifiers=Qt.KeyboardModifier.AltModifier, *, release=True):
        self.send(QEvent.Type.MouseButtonPress, start, modifiers)
        for part in (.25, .5, .75, 1):
            self.send(QEvent.Type.MouseMove, start + QPointF((end.x() - start.x()) * part, (end.y() - start.y()) * part), modifiers)
        self.timeline._flush_timing_preview()
        if release:
            self.send(QEvent.Type.MouseButtonRelease, end, modifiers)

    def key(self, letter):
        """Ctrl+C or Ctrl+V: as a Qt event, or through the dispatcher that Windows' native keys end in."""
        if self.route == "dispatcher":
            return SubtitleStudioPage._dispatch_shortcut_key(self, "Ctrl+" + letter, native=True)
        event = QKeyEvent(QEvent.Type.KeyPress, getattr(Qt.Key, "Key_" + letter), Qt.KeyboardModifier.ControlModifier)
        return caption_clipboard.handle_key(self, event)

    def close(self):
        self.timeline.close()
        self.timeline._thumbnails.thread.join(2)
        self.timeline.deleteLater()                 # left until the program ends, PySide crashes
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.fixture
def desk():
    opened = []

    def build(*selected, p=None, **options):
        opened.append(Desk(p or film(), *selected, **options))
        return opened[-1]
    yield build
    for item in opened:
        item.close()


def added(p, before):
    old = {cue["id"] for cue in before["cues"]}
    return sorted((cue for cue in p.cues if cue.id not in old), key=lambda cue: (cue.start_ms, cue.speaker_id))


def words(p, cue):
    return [(w.text, w.start_ms - cue.start_ms, w.end_ms - cue.start_ms) for w in cue_words(p, cue)[0]]


# ------------------------------------------------------------------ where it lands

@pytest.mark.parametrize("target", ["S2", "S3"])
@pytest.mark.parametrize("later", [0, 6000], ids=["same time", "later"])
@pytest.mark.parametrize("picked", [("a",), ("a", "b"), ("a", "c")], ids=["one", "neighbours", "scattered"])
def test_captions_of_one_track_are_copied_to_the_track_under_the_pointer(desk, picked, later, target):
    d = desk(*picked)
    p, before = d.project, content(d.project)
    d.drag(d.spot(1500, "S1"), d.spot(1500 + later, target))
    copies = added(p, before)
    assert [cue.speaker_id for cue in copies] == [target] * len(picked)
    sources = [cue for cue in p.cues if cue.id in picked]
    moved = copies[0].start_ms - sources[0].start_ms
    assert abs(moved - later) <= 15                               # one pixel is about 10 ms
    for old, new in zip(sources, copies):
        assert (new.start_ms - old.start_ms, new.end_ms - old.end_ms) == (moved, moved)
        assert (new.text, new.style_id, new.transform, new.appearance_override) == (
            old.text, old.style_id, old.transform, old.appearance_override)
    assert len({cue.id for cue in p.cues}) == len(before["cues"]) + len(picked)
    assert [cue for cue in content(p)["cues"] if cue["id"] in {c["id"] for c in before["cues"]}] == before["cues"]
    assert d.timeline.clip_selection().cue_ids == {cue.id for cue in copies}


def test_one_undo_one_redo_and_the_same_after_saving_and_opening(desk, tmp_path):
    d = desk("a", "c")
    p, before = d.project, content(d.project)
    d.drag(d.spot(1500, "S1"), d.spot(7500, "S3"))
    after = content(p)
    assert d.undo_stack.count() == 1 and len(added(p, before)) == 2
    d.undo_stack.undo()
    assert content(p) == before
    d.undo_stack.redo()
    assert content(p) == after
    reopened = load_project(save_project(p, tmp_path / "copied.2byteproj"))
    assert [(c.id, c.speaker_id, c.start_ms, c.end_ms, c.text, c.transform) for c in reopened.cues] == [
        (c.id, c.speaker_id, c.start_ms, c.end_ms, c.text, c.transform) for c in p.cues]
    assert {c.speaker_id for c in added(reopened, before)} == {"S3"}


def test_captions_of_several_tracks_keep_their_distance(desk):
    d = desk("a", "d")
    before = content(d.project)
    d.drag(d.spot(1500, "S1"), d.spot(8500, "S2"))
    assert [(cue.text, cue.speaker_id) for cue in added(d.project, before)] == [("第一句", "S2"), ("乙的話", "S3")]


def test_a_copy_that_would_leave_the_tracks_is_refused_whole(desk):
    d = desk("a", "d")
    before = content(d.project)
    d.drag(d.spot(1500, "S1"), d.spot(8500, "S3"))
    assert content(d.project) == before and d.undo_stack.count() == 0
    assert d.notices and d.notices[-1]


def test_words_and_the_translation_come_along_to_the_other_track(desk):
    from tests.test_managed_recognition_project_20261207 import recognised
    p = recognised(13, 24)
    for cue, following in zip(p.cues, p.cues[1:]):
        cue.end_ms = min(cue.end_ms, following.start_ms - 40)
        cue.transform.pop("display_handoff", None)
    p.validate()
    ensure_independent_captions(p)
    source = p.cues[0]
    other = next(s.id for s in p.speakers if s.id != source.speaker_id)
    heard, translation = words(p, source), p.generation_metadata["translations"][source.id]
    d = desk(source.id, p=p)
    before = content(p)
    middle = (source.start_ms + source.end_ms) // 2
    d.drag(d.spot(middle, source.speaker_id), d.spot(middle + 700, other))
    (new,) = added(p, before)
    assert heard and words(p, new) == heard
    assert new.speaker_id == other and p.generation_metadata["translations"][new.id] == translation


def unlisted():
    """Captions typed on an empty project: they have a track, but the speaker list is empty."""
    p = SubtitleProject(StudioMedia("synthetic.mp4", duration_ms=20_000), cues=[
        StudioCue("a", 1000, 2000, "第一句", speaker_id="S1"), StudioCue("d", 1200, 2400, "乙的話", speaker_id="S2")])
    p.validate()
    ensure_independent_captions(p)
    return p


@pytest.mark.parametrize("end", ["S1", "S2"])
def test_a_track_missing_from_the_speaker_list_is_still_a_track(desk, end):
    d = desk("a", p=unlisted())
    before = content(d.project)
    d.drag(d.spot(1500, "S1"), d.spot(7500, end))
    assert [cue.speaker_id for cue in added(d.project, before)] == [end] and d.project.speakers == []
    d.undo_stack.undo()
    assert content(d.project) == before


def test_paste_makes_no_new_track_for_an_unlisted_speaker(desk):
    d = desk("a", p=unlisted())
    before = content(d.project)
    assert d.key("C")
    d.timeline.playhead_ms = 9000
    assert d.key("V")
    assert [cue.speaker_id for cue in added(d.project, before)] == ["S1"] and d.project.speakers == []


# ------------------------------------------------------------------ translations

def translated():
    p = film()
    subtitle_translation.set_manual(p, "a", "译文甲")
    subtitle_translation.set_manual(p, "b", "译文乙")
    return p


@pytest.mark.parametrize("pressed_at", [
    1100,
    pytest.param(1500, marks=pytest.mark.xfail(strict=True, reason="known limit, not changed here: where two lines overlap on the "
                                                                   "translation row, no drag begins")),
], ids=["on one line only", "where two lines overlap"])
def test_a_translation_dropped_on_a_speaker_track_lands_there(desk, pressed_at):
    p = translated()
    d = desk("a", "b", p=p, layer="translation")
    before = content(p)
    d.drag(d.spot(pressed_at, "translation"), d.spot(pressed_at + 6000, "S2"))
    copies = added(p, before)
    assert [(cue.text, cue.speaker_id) for cue in copies] == [("译文甲", "S2"), ("译文乙", "S2")]
    assert [s.id for s in p.speakers] == ["S1", "S2", "S3"]
    d.undo_stack.undo()
    assert content(p) == before


def test_a_translation_dropped_on_its_own_row_still_makes_its_own_track(desk):
    p = translated()
    d = desk("a", p=p, layer="translation")
    before = content(p)
    d.drag(d.spot(1500, "translation"), d.spot(7500, "translation"))
    (new,) = added(p, before)
    assert new.text == "译文甲" and new.speaker_id not in {"S1", "S2", "S3"} and len(p.speakers) == 4


# ------------------------------------------------------------------ refused and cancelled

@pytest.mark.parametrize("picked, end", [(("a",), "S2"), (("a", "c"), "S2"), (("a", "d"), "S2")],
                         ids=["one", "scattered", "one of two tracks"])
def test_a_locked_track_takes_no_copy(desk, picked, end):
    d = desk(*picked)
    d.timeline.locked_speakers = {"S2"} if len(set(picked) & {"d"}) == 0 else {"S3"}
    before = content(d.project)
    d.drag(d.spot(1500, "S1"), d.spot(7500, end))
    assert content(d.project) == before and d.undo_stack.count() == 0
    assert any("锁定" in str(text) or "鎖定" in str(text) for text in d.notices)


def test_leaving_the_locked_track_again_copies_as_usual(desk):
    d = desk("a")
    d.timeline.locked_speakers = {"S2"}
    before = content(d.project)
    d.drag(d.spot(1500, "S1"), d.spot(7500, "S2"), release=False)
    d.send(QEvent.Type.MouseMove, d.spot(7500, "S3"), Qt.KeyboardModifier.AltModifier)
    d.send(QEvent.Type.MouseButtonRelease, d.spot(7500, "S3"), Qt.KeyboardModifier.AltModifier)
    assert [cue.speaker_id for cue in added(d.project, before)] == ["S3"]


def test_escape_creates_nothing_and_the_next_copy_works(desk):
    d = desk("a", "b")
    before = content(d.project)
    d.drag(d.spot(1500, "S1"), d.spot(7500, "S2"), release=False)
    assert content(d.project) == before, "nothing changes before the button is let go"
    assert d.timeline.cancel_selection_gesture()
    d.send(QEvent.Type.MouseButtonRelease, d.spot(7500, "S2"), Qt.KeyboardModifier.AltModifier)
    assert content(d.project) == before and d.undo_stack.count() == 0
    d.drag(d.spot(1500, "S1"), d.spot(7500, "S2"))
    assert [cue.speaker_id for cue in added(d.project, before)] == ["S2", "S2"]


def test_an_alt_click_without_a_drag_copies_nothing(desk):
    d = desk("a")
    before = content(d.project)
    d.drag(d.spot(1500, "S1"), d.spot(1500, "S1"))
    assert content(d.project) == before and d.undo_stack.count() == 0


# ------------------------------------------------------------------ as before

def test_an_alt_drag_along_its_own_track_is_as_before(desk):
    d = desk("a", "b")
    before = content(d.project)
    d.drag(d.spot(1500, "S1"), d.spot(8500, "S1"))
    assert [cue.speaker_id for cue in added(d.project, before)] == ["S1", "S1"]


def test_a_plain_drag_still_moves_and_copies_nothing(desk):
    d = desk("a")
    d.drag(d.spot(1500, "S1"), d.spot(7500, "S3"), Qt.KeyboardModifier.NoModifier)
    moved = next(cue for cue in d.project.cues if cue.id == "a")
    assert len(d.project.cues) == 4 and moved.speaker_id == "S3" and abs(moved.start_ms - 7000) <= 15


# ------------------------------------------------------------------ Ctrl+C／Ctrl+V

@pytest.fixture(params=["event", "dispatcher"])
def route(request, monkeypatch):
    monkeypatch.setattr(Desk, "route", request.param)
    return request.param


@pytest.mark.parametrize("picked", [("a",), ("a", "b"), ("a", "c", "d")], ids=["one", "neighbours", "two tracks"])
def test_copy_move_the_playhead_and_paste(desk, route, picked):
    d = desk(*picked)
    p, before = d.project, content(d.project)
    assert d.key("C")
    d.timeline.playhead_ms = 9000
    assert d.key("V")
    copies = added(p, before)
    sources = sorted((cue for cue in p.cues if cue.id in picked), key=lambda cue: cue.start_ms)
    assert [(c.text, c.speaker_id, c.start_ms) for c in copies] == [
        (s.text, s.speaker_id, 9000 + s.start_ms - sources[0].start_ms) for s in sources]
    assert d.undo_stack.count() == 1
    d.undo_stack.undo()
    assert content(p) == before


@pytest.mark.parametrize("state", ["typing", "ime"])
def test_text_editing_and_the_input_method_keep_their_keys(desk, route, state):
    d = desk("a")
    assert d.key("C")
    before = content(d.project)
    if state == "typing":
        d.typing = True
    else:
        d._studio_ime_composing = True
    assert not d.key("C") and not d.key("V")
    assert content(d.project) == before


def test_paste_does_not_write_into_a_locked_track(desk, route):
    d = desk("a")
    assert d.key("C")
    d.timeline.locked_speakers = {"S1"}
    d.timeline.playhead_ms = 9000
    before = content(d.project)
    assert d.key("V")
    assert content(d.project) == before and d.undo_stack.count() == 0
    assert any("锁定" in str(text) or "鎖定" in str(text) for text in d.notices)


# ------------------------------------------------------------------ random drags

@pytest.mark.parametrize("seed", range(40))
def test_any_copy_is_exact_or_changes_nothing(desk, seed):
    rng = random.Random(seed)
    picked = rng.sample(["a", "b", "c", "d"], rng.randint(1, 4))
    d = desk(*picked)
    p, before = d.project, content(d.project)
    pressed = next(cue for cue in p.cues if cue.id == picked[0])
    locked = set(rng.sample(["S1", "S2", "S3"], rng.randint(0, 1))) - {pressed.speaker_id}
    d.timeline.locked_speakers = locked
    end = rng.choice(["S1", "S2", "S3"])
    middle = (pressed.start_ms + pressed.end_ms) // 2
    delta = rng.choice([0, 1500, 6000])
    rows = ["S1", "S2", "S3"]
    own = {cue.id: rows.index(cue.speaker_id) for cue in p.cues if cue.id in picked}
    shift = rows.index(end) - own[picked[0]]
    wanted = {key: rows.index(end) if len(set(own.values())) == 1 else place + shift for key, place in own.items()}
    fits = all(0 <= place < 3 and rows[place] not in locked for place in wanted.values())
    d.drag(d.spot(middle, pressed.speaker_id), d.spot(middle + delta, end))
    copies = added(p, before)
    if not fits or (shift == 0 and delta == 0):
        assert content(p) == before and d.undo_stack.count() == 0
        return
    moved = {cue.text: cue.start_ms for cue in copies}
    old = {cue.id: cue for cue in p.cues if cue.id in picked}
    assert {cue.text: cue.speaker_id for cue in copies} == {old[key].text: rows[place] for key, place in wanted.items()}
    assert len({moved[cue.text] - cue.start_ms for cue in old.values()}) == 1
    d.undo_stack.undo()
    assert content(p) == before
