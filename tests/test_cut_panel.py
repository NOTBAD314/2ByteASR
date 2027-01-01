"""剪掉多余的 in the edit assistant: three pages, one list, one cut, one undo (2026-12-22)."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import time

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QUndoStack
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from twobyteasr.projects.studio_project import (
    AVTrackGroup, StudioCue, StudioMedia, SubtitleProject, VideoClip, VideoTrack,
)
from twobyteasr.studio import cut_list as cuts
from twobyteasr.studio import studio_cut_flow as flow
from twobyteasr.studio.ai_rough_cut import plan_project_rough_cut, set_cue_cut_mark
from twobyteasr.studio.cut_list_view import CutList, row_words
from twobyteasr.studio.cut_panel import ASK, DONE, FINDING, LIST, TUNE, CutPanel
from twobyteasr.studio.studio_highlight_ui import HighlightAssistantPanel
from twobyteasr.studio.studio_video_flow import StudioVideoFlowMixin
from twobyteasr.timeline.studio_edit_sequence import timeline_duration_ms

APP = QApplication.instance() or QApplication([])
TALK = [("今天我们接着打 呃", 1000, 2500), ("今天我们接着打这个王", 2700, 5000), ("嗯 那个 就是", 9000, 10000),
        ("他一出手就躲", 10200, 12500), ("前面的路已经封了", 13000, 15000), ("好我们走", 21000, 23000)]
ANSWERS = {"c0": ("remove", "重录废稿 · 后面重说了"), "c2": ("remove", "口癖水话"), "c3": ("review", "口癖水话 · 可能是强调")}


def talk():
    media = StudioMedia("talk.mp4", duration_ms=30000)
    return SubtitleProject(media, cues=[StudioCue(f"c{i}", a, b, text) for i, (text, a, b) in enumerate(TALK)])


class _Timeline(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.selected_segment_ids = set()
        self.selected_video_clip_id = self.selected_segment_id = ""
        self.graph_refreshes = 0

    def refresh_media_graph(self):
        self.graph_refreshes += 1

    def drop_gone_clips(self, project):
        from twobyteasr.studio.timeline_selection import TimelineSelectionMixin
        self.selected_audio_clip_ids = set()
        TimelineSelectionMixin.drop_gone_clips(self, project)

    def set_playhead(self, ms):
        self.playhead_ms = ms

    waveform_caches, playhead_ms, _rough_ranges, _rough_audition = {}, 700, (), None


class _Video:
    _paused = True

    def set_paused(self, paused):
        self._paused = paused


class _Session:
    generation = 1


class Page(StudioVideoFlowMixin, QWidget):
    """As much of the workbench as the panel touches."""

    def __init__(self, project):
        super().__init__()
        self.project, self.session, self.undo_stack = project, _Session(), QUndoStack(self)
        self.timeline, self.video, self.runtime_settings = _Timeline(self), _Video(), {}
        self.sought, self.settings_opened = [], 0
        self._highlight_surface = HighlightAssistantPanel(self, deferred=True)
        self._highlight_surface.resize(419, 536)
        flow.connect(self, self._highlight_surface)
        self.show()
        self._highlight_surface.set_project_status(project)
        self.panel = self._highlight_surface.cut_panel

    def _seek(self, seconds, **_):
        self.sought.append(round(seconds * 1000))

    def _open_ai_provider_settings(self):
        self.settings_opened += 1

    def _sequence_changed(self, *_a, **_k):
        self._highlight_surface.set_project_status(self.project)


def answers(messages):
    import json
    rows = json.loads(messages[-1]["content"])["candidates"]
    return {"decisions": [dict(candidate_id=r["candidate_id"], importance=.2, context_required=False,
                               decision=ANSWERS.get(r["cue_id"], ("keep", ""))[0],
                               reason=ANSWERS.get(r["cue_id"], ("", ""))[1] or "完整") for r in rows]}


def wait(until, seconds=8):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not until():
        APP.processEvents()
        time.sleep(.005)
    APP.processEvents()
    return until()


@pytest.fixture
def page(monkeypatch):
    from twobyteasr.studio import ai_rough_cut
    asked = dict(model=answers, hold=0, wanted=[])

    def ask(snapshot, **options):
        options.pop("runtime_settings", None)
        return ai_rough_cut.analyze_cues_with_ai(snapshot, provider=asked["model"], runtime_settings={}, **options)

    def listen(project, work, *, request=None, **options):
        asked["wanted"].append(options)
        end = time.monotonic() + asked["hold"]
        while time.monotonic() < end and not request.is_cancelled:
            time.sleep(.005)
        return dict(mode="smart", duration_ms=30000, voices=[], candidates=[
            dict(start_ms=5200, end_ms=8800, pause_ms=4000, review=False, audio_type="近静音", reason="没有持续人声"),
            dict(start_ms=15200, end_ms=20800, pause_ms=6000, review=True, audio_type="疑似背景音乐", reason="有音乐")])

    search = cuts.search
    monkeypatch.setattr(cuts, "search", lambda *a, **k: search(*a, ask=ask, listen=listen, **k))
    monkeypatch.setattr(cuts, "voice_check_ready", lambda: True)
    monkeypatch.setattr(ai_rough_cut, "has_text_ai_key", lambda settings: not settings.get("no_key"))
    page = Page(talk())
    page.asked = asked
    yield page
    flow.cancel(page)
    wait(lambda: not getattr(page, "_rough_cut_worker", None))
    page.close()


def find(page):
    page.panel.find_button.click()
    assert page.panel.pages.currentIndex() == FINDING
    assert wait(lambda: page.panel.pages.currentIndex() != FINDING)


def kinds(page):
    return [(row.kind, row.cut, row.unsure) for row in page.panel.list.rows]


def test_pick_find_cut_and_put_back(page):
    panel = page.panel
    assert panel.pages.currentIndex() == ASK
    find(page)
    assert panel.pages.currentIndex() == LIST
    assert kinds(page) == [("redo", True, False), ("pause", True, False), ("filler", True, False),
                           ("filler", False, True), ("pause", False, True)]
    assert panel.list_title.text() == "找到 5 处"
    assert panel.apply_button.text().startswith("剪掉 3 处，短 ") and page.undo_stack.count() == 1
    before = timeline_duration_ms(page.project)
    away = plan_project_rough_cut(page.project).total_cut_ms
    panel.apply_button.click()
    assert panel.pages.currentIndex() == DONE and timeline_duration_ms(page.project) == before - away
    assert "0:30 变成 0:2" in panel.done_note.text()
    panel.put_back_button.click()
    assert timeline_duration_ms(page.project) == before and panel.pages.currentIndex() == LIST
    assert len(panel.list.rows) == 5
    page.undo_stack.redo()
    assert panel.pages.currentIndex() == DONE
    page.undo_stack.undo()
    page.undo_stack.undo()          # the search itself
    assert panel.pages.currentIndex() == ASK and not panel.list.rows


def test_another_edit_after_the_cut_takes_the_put_back_button_away(page):
    find(page)
    page.panel.apply_button.click()
    page.undo_stack.undo()
    page.panel.list.decided.emit(page.panel.list.rows[0], False)        # the same place in the history, another step
    assert page.panel.pages.currentIndex() == LIST and not flow._done_here(page)


def test_one_row_and_one_kind_are_one_step_each(page):
    find(page)
    panel, steps = page.panel, page.undo_stack.count()
    panel.list.decided.emit(panel.list.rows[1], False)
    assert not panel.list.rows[1].cut and page.undo_stack.count() == steps + 1
    panel.chips.chips["redo"].click()                   # shows this kind alone; the two buttons take or leave it
    assert [row.kind for row in panel.list.rows] == ["redo"] and page.undo_stack.count() == steps + 1
    panel.scope_buttons["leave"].click()
    assert not panel.list.rows[0].cut and page.undo_stack.count() == steps + 2
    panel.scope_buttons["take"].click()
    assert panel.list.rows[0].cut
    panel.chips.chips["redo"].click()
    page.undo_stack.undo()
    page.undo_stack.undo()
    page.undo_stack.undo()
    assert [row.cut for row in panel.list.rows[:3]] == [True] * 3


def test_the_levels_set_the_numbers_and_the_numbers_win(page):
    panel = page.panel
    panel.level.buttons["more"].click()
    assert "0.7" in panel.level_note.text() and panel.wanted().padding_s == .15
    panel.tune_button.click()
    assert panel.pages.currentIndex() == TUNE
    panel.tune.minimum.spin.setValue(2.5)
    panel.tune.done.click()
    assert "2.5" in panel.level_note.text() and panel.wanted().minimum_s == 2.5
    for kind in ("pause", "redo", "filler"):
        panel.kinds[kind].click()
    assert not panel.find_button.isEnabled()


def test_every_setting_of_the_two_old_panels_reaches_the_search(page):
    tune = page.panel.tune
    tune.mode.setCurrentIndex(tune.mode.findData("host"))
    tune.set_host({"cue_ids": ["c1"]}, "c1")
    tune.padding.spin.setValue(.35)
    find(page)
    heard = page.asked["wanted"][-1]
    assert (heard["mode"], heard["padding_s"], heard["minimum_s"]) == ("host", .35, 1.0)
    assert heard["host_reference"] == {"cue_ids": ["c1"]} and heard["locked_auditions"]


def test_host_reference_belongs_to_tune_even_before_highlights_are_built(page, monkeypatch):
    from PySide6.QtWidgets import QComboBox, QDialog, QListWidget
    from twobyteasr.recognition import speakers
    monkeypatch.setattr(speakers, "load_host_voiceprint_registry", lambda: {"hosts": []})
    panel = page.panel
    panel.tune.mode.setCurrentIndex(panel.tune.mode.findData("host"))
    accepted = []

    def choose(dialog):
        source = dialog.findChild(QComboBox)
        items = dialog.findChild(QListWidget)
        if not accepted:
            source.setCurrentIndex(1)
            for index in range(2):
                items.item(index).setCheckState(Qt.Checked)
                accepted.append(items.item(index).data(Qt.UserRole)[0])
            return QDialog.Accepted
        assert source.currentIndex() == 1 and items.item(0).checkState() == Qt.Checked
        source.setCurrentIndex(0)
        return QDialog.Rejected

    monkeypatch.setattr(QDialog, "exec", choose)
    panel.tune.host_button.click()
    panel.tune.host_button.click()
    assert len(accepted) == 2 and panel.tune.host == {"cue_ids": accepted}
    assert not page._highlight_surface.controls_ready
    find(page)
    assert page.asked["wanted"][-1]["host_reference"] == {"cue_ids": accepted}
    panel.set_project(talk())
    assert not panel.tune.host


def test_context_menu_speaker_uses_the_clicked_voice_and_can_be_undone():
    from PySide6.QtWidgets import QMenu
    from twobyteasr.studio.rough_cut_timeline import INTERVALS
    from twobyteasr.studio.ai_rough_cut import active_cut_cue_ids
    project = talk()
    for n, cue in enumerate(project.cues):
        cue.speaker_id = 'S02' if n in (1, 4) else 'S01'
    page = Page(project)
    try:
        menu = QMenu(page)
        page._append_rough_cut_context_actions(menu, 'c1')
        next(action for action in menu.actions() if '剪此说话人' in action.text()).trigger()
        data = project.studio_state[INTERVALS]
        assert set(data['background_ids']) == {'c1', 'c4'}
        # c1 follows an unfinished sentence. The speaker shortcut cannot
        # bypass the protection for a possible reaction.
        assert next(r for r in data['records'] if r['cue_id'] == 'c1')['protected']
        assert set(active_cut_cue_ids(project)) == {'c4'}
        assert page.undo_stack.count() == 1
        page.undo_stack.undo()
        assert not active_cut_cue_ids(project)
    finally:
        page.close()
        page.deleteLater()


def test_no_key_says_so_and_still_finds_the_pauses(page):
    page.runtime_settings = {"no_key": True}
    flow.refresh(page)
    panel = page.panel
    assert panel.ask_notice.isVisible() and panel.ask_notice.button.text() == "去填密钥"
    panel.ask_notice.button.click()
    assert page.settings_opened == 1
    panel.kinds["redo"].click(), panel.kinds["filler"].click()
    assert not panel.ask_notice.isVisible()
    panel.kinds["redo"].click()
    find(page)
    assert {kind for kind, _c, _u in kinds(page)} == {"pause"} and "密钥" in panel.list_notice.words.text()


def test_cancel_brings_nothing_and_an_edit_meanwhile_is_said(page):
    page.asked["hold"] = 5
    panel = page.panel
    panel.find_button.click()
    panel.cancel_button.click()
    assert panel.pages.currentIndex() == ASK and page.undo_stack.count() == 0
    assert wait(lambda: not getattr(page, "_rough_cut_worker", None))
    assert panel.pages.currentIndex() == ASK and not panel.list.rows
    page.asked["hold"] = .15
    panel.find_button.click()
    from twobyteasr.projects.studio_runtime_state import state_for
    state_for(page.project).revision += 1
    assert wait(lambda: panel.pages.currentIndex() == ASK)
    assert "改过" in panel.ask_notice.words.text() and page.undo_stack.count() == 0


def test_failed_sentences_can_be_asked_once_more(page):
    page.asked["model"] = lambda messages: 1 / 0
    find(page)
    panel = page.panel
    assert {kind for kind, _c, _u in kinds(page)} == {"pause"}
    assert panel.list_notice.button.text() == "再问一次"
    page.asked["model"] = answers
    panel.list_notice.button.click()
    assert wait(lambda: panel.pages.currentIndex() == LIST)
    assert len(panel.list.rows) == 5 and not panel.list_notice.isVisible()


def test_nothing_to_cut_is_said_and_not_an_empty_list(page):
    for kind in ("pause", "redo"):
        page.panel.kinds[kind].click()
    page.asked["model"] = lambda messages: {"decisions": [
        dict(d, decision="keep", reason="完整") for d in answers(messages)["decisions"]]}
    find(page)
    assert page.panel.pages.currentIndex() == DONE and page.panel.done_title.text() == "没找到要剪的"
    assert not page.panel.put_back_button.isVisible()
    page.panel.once_more_button.click()
    assert page.panel.pages.currentIndex() == ASK


def test_going_back_to_the_list_without_looking_again(page):
    find(page)
    panel = page.panel
    panel.again_button.click()
    assert panel.pages.currentIndex() == ASK and panel.back_button.isVisible()
    panel.back_button.click()
    assert panel.pages.currentIndex() == LIST and len(panel.list.rows) == 5


def test_dropping_the_list_cuts_nothing_and_can_be_undone(page):
    find(page)
    page.panel.drop_button.click()
    assert page.panel.pages.currentIndex() == ASK and not page.panel.list.rows
    assert timeline_duration_ms(page.project) == 30000 and not plan_project_rough_cut(page.project).cut_ranges
    page.undo_stack.undo()
    assert page.panel.pages.currentIndex() == LIST and len(page.panel.list.rows) == 5


def test_the_edit_history_gets_the_same_records_without_copying_the_film(page):
    from twobyteasr.studio import history_drawer_ui as history
    from twobyteasr.studio.studio_rough_cut_marks import edit_marks
    page.project.validate()          # as a project that was opened from a file
    pushed = []
    page.undo_stack.push = pushed.append
    snapshot = cuts.capture(page.project, page.panel.wanted(), ())
    found = cuts.search(snapshot, page.project, page.panel.wanted(), "")
    steps = ((cuts.take_in, found.result, page.panel.wanted()), (cuts.set_kind, "pause", False),
             (cuts.decide, {"cue:c1": True, "cue:c0": False}))
    for step in steps:
        edit_marks(page, page.project, *step)
        before = history._capture(page.project)
        pushed[-1].redo()
        told = pushed[-1].journal_delta(page.project, history._changes)
        whole = history._diff(before, history._capture(page.project))
        order = lambda record: repr(record[0])
        assert told and sorted(told, key=order) == sorted(whole, key=order)


def test_a_changed_film_asks_for_a_new_search(page):
    find(page)
    page.project.cues[1].end_ms += 300
    page._highlight_surface.set_project_status(page.project)
    assert page.panel.pages.currentIndex() == ASK and "对不上" in page.panel.ask_notice.words.text()


def test_sentences_drawn_through_in_the_caption_list_can_be_cut_here(page):
    from twobyteasr.studio.studio_rough_cut_marks import edit_marks
    edit_marks(page, page.project, set_cue_cut_mark, "c1", marked=True)
    panel = page.panel
    assert panel.pages.currentIndex() == LIST and panel.list_title.text() == "划掉了 1 句"
    panel.list.decided.emit(panel.list.rows[0], False)
    assert len(panel.list.rows) == 1 and not panel.list.rows[0].cut and not panel.apply_button.isEnabled()
    panel.list.decided.emit(panel.list.rows[0], True)
    panel.apply_button.click()
    assert panel.pages.currentIndex() == DONE and [cue.id for cue in page.project.cues].count("c1") == 0 or \
        timeline_duration_ms(page.project) < 30000


def test_listening_to_one_row_and_to_all(page):
    find(page)
    panel, rows = page.panel, page.panel.list.rows
    panel.list.listen.emit(rows[0], "after")
    session = page._rough_cut_seam_session
    assert len(session["steps"]) == 1 and session["mode"] == 0 and panel.list.playing == rows[0].key
    assert not page.video._paused
    panel.list.listen.emit(rows[3], "before")
    session = page._rough_cut_seam_session
    assert session["mode"] == 2 and session["origin"] == 700
    assert (session["steps"][0].cut_start_ms, session["steps"][0].cut_end_ms) == (rows[3].start_ms, rows[3].end_ms)
    panel.stop.emit()
    assert page.video._paused and page.sought[-1] == 700 and not panel.list.playing
    panel.play_button.click()
    assert panel.playing_all and panel.play_button.text() == "停下"
    # The 200 ms between the detected pause and the filler is an unlisted
    # keep. Audition the exact applied cuts, never bridge that interval.
    steps = page._rough_cut_seam_session["steps"]
    heard = [(step.cut_start_ms, step.cut_end_ms) for step in steps]
    assert heard == list(plan_project_rough_cut(page.project).cut_ranges)
    assert heard == [(1000, 2500), (5200, 8800), (9000, 10000)]
    assert steps[1].post_end_ms == 9000 and steps[2].pre_start_ms == 8800
    page._start_rough_step(1)
    assert panel.list.playing == rows[1].key and panel.list.current == 1
    panel.list.decided.emit(rows[1], False)             # hearing it and keeping it does not stop the rest
    assert panel.playing_all
    panel.play_button.click()
    assert not panel.playing_all and page._rough_cut_seam_session is None


def test_closing_the_project_ends_the_search(page):
    from twobyteasr.studio.studio_analysis_request import cancel_analysis
    page.asked["hold"] = 5
    page.panel.find_button.click()
    cancel_analysis(page)
    page.project = talk()
    page._highlight_surface.set_project_status(page.project)
    assert page.panel.pages.currentIndex() == ASK and not page.panel.list.rows
    assert wait(lambda: not getattr(page, "_rough_cut_worker", None))


def test_the_list_answers_the_mouse_and_the_keyboard():
    view, said = CutList(), []
    view.resize(391, 330)
    view.decided.connect(lambda row, cut: said.append((row.key, cut)))
    view.listen.connect(lambda row, mode: said.append((row.key, mode)))
    rows = [cuts.Row(f"r{i}", cuts.PAUSE if i % 2 else cuts.REDO, i * 5000, i * 5000 + 3000, "" if i % 2 else "说坏的一句",
                     cut=i < 6, unsure=i > 7, total_ms=3400, members=(f"g{i}",) if i % 2 else (f"cue:r{i}",))
            for i in range(10)]
    view.set_rows(rows)
    view.show()
    APP.processEvents()

    def press(index, name):
        QTest.mouseClick(view.viewport(), Qt.LeftButton, Qt.NoModifier, view._parts(index)[name].center().toPoint())

    press(0, "cut")
    assert not said                                     # it was already 剪
    press(0, "keep")
    assert said == [("r0", False)] and not view.rows[0].cut         # and is seen at once
    press(1, "play")
    assert said[-1] == ("r1", "after") and view.current == 1
    press(1, "before")
    assert said[-1] == ("r1", "before")
    QTest.keyClick(view, Qt.Key.Key_Down)
    QTest.keyClick(view, Qt.Key.Key_Return)
    assert view.current == 2 and said[-1] == ("r2", False)
    assert view.owns_shortcut("Space") and not view.owns_shortcut("Left") and not view.owns_shortcut("Delete")
    QTest.keyClick(view, Qt.Key.Key_End)
    assert view.current == 9 and view._rect(9).bottom() <= view.viewport().height()
    view.set_rows(rows[:9])
    assert view.current == -1
    view.look_at(4)
    top = view._rect(4).top()
    view.set_rows(rows[1:])
    assert view.current == 3 and view._rect(3).top() == pytest.approx(top, abs=1)
    view.close()


def test_what_a_row_says():
    pause = cuts.Row("p", cuts.PAUSE, 0, 2600, cut=True, total_ms=3000)
    assert row_words(pause) == ("没人说话 3.0 秒", "剪到剩 0.4 秒")
    music = cuts.Row("p", cuts.PAUSE, 0, 2600, unsure=True, sound="疑似背景音乐", total_ms=3000)
    assert row_words(music)[1] == "有音乐，听一下"
    unsure = cuts.Row("c", cuts.REDO, 0, 900, "他说 他说", unsure=True, why="重录废稿 · 可能是强调", members=("cue:c",))
    assert row_words(unsure) == ("他说 他说", "可能是强调")
    assert row_words(cuts.Row("c", cuts.FILLER, 0, 900, "嗯", unsure=True, why="口癖水话", members=("cue:c",)))[1] == "口头禅，0.9 秒"


def test_a_long_film_stays_quick():
    view = CutList()
    view.resize(391, 330)
    view.set_rows([cuts.Row(f"r{i}", cuts.PAUSE, i * 1000, i * 1000 + 700, cut=True, total_ms=900, members=(f"g{i}",))
                   for i in range(5000)])
    view.show()
    APP.processEvents()
    view.look_at(2500)
    start = time.perf_counter()
    for step in range(20):
        view.verticalScrollBar().setValue(step * 9000)
        view.viewport().repaint()
    assert (time.perf_counter() - start) / 20 < .03
    view.close()


def test_the_panel_by_itself_is_built_without_a_page():
    panel = CutPanel()
    panel.show()
    APP.processEvents()
    assert panel.pages.currentIndex() == ASK and not panel.find_button.isEnabled()
    panel.close()
