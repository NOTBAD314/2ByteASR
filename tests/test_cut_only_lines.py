"""An hour with twenty minutes of the streamer's captions left, and a panel that took five minutes out and then
stood still (2026-12-31): 只留主播说话, 全部剪掉, and a cut that always comes to an end."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import random

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from tests.test_cut_panel import APP, Page, find, page, talk, wait  # noqa: F401 - ``page`` is the fixture
from tests.test_unified_cut_flow import many
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.studio import cut_list as cuts
from twobyteasr.studio import studio_cut_flow as flow
from twobyteasr.studio.ai_rough_cut import get_rough_cut_marks, plan_project_rough_cut, set_cue_cut_mark
from twobyteasr.studio.cut_panel import ASK, DONE, LIST, CutPanel
from twobyteasr.studio.rough_cut_timeline import INTERVALS
from twobyteasr.timeline.studio_edit_sequence import sequence_of, timeline_duration_ms

HOUR = 3_600_000


def hour(lines=604, speakers=("S00",)):
    """About twenty minutes of talk spread over an hour."""
    dice, at, cues = random.Random(3), 4000, []
    step = (HOUR - 10_000) // lines
    for i in range(lines):
        begin = at + i * step + dice.randint(0, 1500)
        cues.append(StudioCue(f"c{i}", begin, begin + dice.randint(700, 3200), f"第 {i} 句", speakers[i % len(speakers)]))
    project = SubtitleProject(StudioMedia("hour.mp4", duration_ms=HOUR), cues=cues)
    project.validate()
    project.video_tracks[0].locked = False
    sequence_of(project).video_track_locked = False
    return project


def only(project):
    data = cuts.only_lines(cuts.capture(project, cuts.Wanted()), get_rough_cut_marks(project), project.studio_state.get(INTERVALS))
    if data:
        cuts.take_only_lines(project, data)
    return data


def promised(project):
    return cuts.only_lines_left(cuts.capture(project, cuts.Wanted()), get_rough_cut_marks(project),
                                project.studio_state.get(INTERVALS))


def test_an_hour_becomes_what_the_streamer_says_and_no_line_is_touched():
    project = hour()
    left, people = promised(project)
    assert only(project)
    plan = plan_project_rough_cut(project)
    said = sum(cue.end_ms - cue.start_ms for cue in project.cues)
    assert people == 1 and HOUR - plan.total_cut_ms == left
    assert said < left < said + 604 * (cuts.BEFORE_MS + cuts.AFTER_MS + cuts.WORTH_MS) and left < HOUR * .55
    for cue in project.cues:
        assert not any(a < cue.end_ms + cuts.AFTER_MS and b > cue.start_ms - cuts.BEFORE_MS for a, b in plan.cut_ranges)
    rows = cuts.rows_of(project)
    assert {row.kind for row in rows} == {cuts.BLANK} and all(row.cut and not row.waits for row in rows)


def short(*lines, duration=30000):
    project = SubtitleProject(StudioMedia("a.mp4", duration_ms=duration), cues=[
        StudioCue(f"c{i}", a, b, f"第 {i} 句") for i, (a, b) in enumerate(lines)])
    project.validate()
    project.video_tracks[0].locked = False
    return project


def test_close_sentences_stay_joined_and_the_ends_go():
    project = short((5000, 6000), (6900, 8000), (12000, 13000))
    only(project)
    assert plan_project_rough_cut(project).cut_ranges == [(0, 4700), (8400, 11700), (13400, 30000)]


def test_what_a_person_marked_stays_and_a_locked_line_holds_everything_before_it():
    from twobyteasr.timeline.studio_edit_sequence import TimelineMarker
    project = short((5000, 6000), (12000, 13000))
    sequence_of(project).markers.append(TimelineMarker(id="m", time_ms=20000))
    assert only(project)
    assert not any(a < 21500 and b > 18500 for a, b in plan_project_rough_cut(project).cut_ranges)
    project = short((5000, 6000), (12000, 13000))
    project.studio_state["locked_cue_ids"] = ["c1"]
    assert only(project) and plan_project_rough_cut(project).cut_ranges == [(13400, 30000)]
    project = short((0, 30000))
    assert only(project) is None


def test_a_line_that_is_ticked_to_go_takes_the_silence_around_it_along():
    project = short((5000, 6000), (9000, 10000), (15000, 16000))
    set_cue_cut_mark(project, "c1", marked=True)
    left, _people = promised(project)
    only(project)
    plan = plan_project_rough_cut(project)
    assert (6400, 14700) in plan.cut_ranges and 30000 - plan.total_cut_ms == left
    row = next(row for row in cuts.rows_of(project) if row.key == "c1")
    cuts.decide(project, dict.fromkeys(row.members, False))                 # after all: it stays, with room to breathe
    assert not any(a < 10000 and b > 9000 for a, b in plan_project_rough_cut(project).cut_ranges)


def test_the_next_search_is_as_careful_as_before(page):
    find(page)
    before = {row.key: row.cut for row in page.panel.list.rows}
    page.panel.only_lines.emit()
    assert {row.kind for row in page.panel.list.rows} >= {cuts.BLANK}
    find(page)
    assert {row.key: row.cut for row in page.panel.list.rows} == before


def test_one_press_one_step_and_the_length_is_said_first(page):
    panel, steps = page.panel, page.undo_stack.count()
    notice = panel.only_notice
    assert notice.isVisible() and notice.button.text() == "只留主播说话" and "0:30 变成约" in notice.words.text()
    notice.button.click()
    assert page.undo_stack.count() == steps + 1 and panel.pages.currentIndex() == LIST and panel.can_apply
    left = 30000 - plan_project_rough_cut(page.project).total_cut_ms
    assert timeline_duration_ms(page.project) == 30000                      # nothing is cut yet
    assert not panel.only_here.isVisible() and str(round(left / 1000)) in panel.duration_note.text()
    page.undo_stack.undo()
    assert panel.pages.currentIndex() == ASK and not page.project.studio_state.get(INTERVALS)


def test_it_is_not_pressed_on_a_film_with_many_people():
    panel = CutPanel()
    panel.offer_only_lines(1_400_000, HOUR, 1, cut_ms=358_000)
    assert not panel.only_here.isHidden() and "23:20" in panel.only_here.text()
    panel.offer_only_lines(1_400_000, HOUR, 5, cut_ms=358_000)
    assert panel.only_here.isHidden() and panel.only_notice.button.text() == "只留有字幕的"
    panel.offer_only_lines(HOUR - 5000, HOUR, 1)
    assert panel.only_notice.isHidden()
    panel.close()


# ---------------------------------------------------------------- 批量
def test_everything_can_be_cut_at_once_and_only_when_asked_for(page):
    find(page)
    panel, steps = page.panel, page.undo_stack.count()
    waiting = [row.key for row in panel.list.rows if row.waits and not row.cut]
    assert waiting
    panel._open_batch()
    said = [action.text() for action in panel.batch_menu.actions() if action.text()]
    panel.batch_menu.close()
    assert said == [f"对全部 {len(panel.list.rows)} 处", "全部剪掉", "选中建议", "反选建议", "全部保留"]
    panel.batch("suggested")
    assert not any(row.cut for row in panel.list.rows if row.key in waiting) and str(len(waiting)) in panel.left_note.text()
    steps = page.undo_stack.count()
    panel.batch("take")
    assert all(row.cut for row in panel.list.rows) and page.undo_stack.count() == steps + 1
    assert str(len(waiting)) in panel.left_note.text() and "一起勾上" in panel.left_note.text()
    assert not any(row.confirmed for row in panel.list.rows)                # nobody looked at them one by one
    assert str(len(panel.list.rows)) in panel.apply_button.text()
    page.undo_stack.undo()
    assert not any(row.cut for row in panel.list.rows if row.key in waiting)
    page.undo_stack.redo()
    find(page)                                                              # the next search asks again
    assert not any(row.cut for row in panel.list.rows if row.key in waiting)


def test_a_kind_is_shown_alone_and_taken_or_left_as_a_whole(page):
    find(page)
    panel = page.panel
    chip = panel.chips.chips["filler"]
    others = {row.key: row.cut for row in panel.list.rows if row.kind != "filler"}
    assert not panel.scope.isVisible()
    chip.click()
    assert panel.scope.isVisible() and {row.kind for row in panel.list.rows} == {"filler"} and len(panel.list.rows) == 2
    panel._open_batch()
    assert "口头禅" in panel.batch_menu.actions()[0].text() and not panel.batch_menu.actions()[0].isEnabled()
    panel.batch_menu.close()
    panel.scope_buttons["take"].click()
    assert all(row.cut for row in panel.list.rows) and not panel.scope_buttons["take"].isEnabled()
    panel.scope_buttons["leave"].click()
    assert not any(row.cut for row in panel.list.rows) and len(panel.list.rows) == 2
    panel.scope_buttons[""].click()
    assert not panel.scope.isVisible() and {row.key: row.cut for row in panel.list.rows if row.kind != "filler"} == others


# ---------------------------------------------------------------- a cut comes to an end
def cutting(page):
    return wait(lambda: page._rough_cut_request is None and not page._analysis_workers)


def test_the_list_that_was_cut_does_not_come_back():
    """9.webp: 「再找一次」, 「回到清单」, and there it was: the old 703 places, 「正在剪…」 for ever, 剪 and 留 dead."""
    page = Page(many())
    try:
        flow.refresh(page)
        panel = page.panel
        flow.apply(page)
        assert cutting(page) and panel.pages.currentIndex() == DONE
        panel.once_more_button.click()
        assert panel.pages.currentIndex() == ASK and not panel.back_button.isVisible()
        panel._back_to_list()
        assert panel.pages.currentIndex() != LIST and not panel.list.rows and "正在剪" not in panel.apply_button.text()
        page.undo_stack.undo()                          # put back, the list is there again and can be cut
        panel.asking = False
        flow.refresh(page)
        assert panel.pages.currentIndex() == LIST and panel.list.rows and panel.apply_button.isEnabled()
    finally:
        flow.cancel(page)
        page.close()


def test_a_film_that_plays_can_be_cut_and_plays_on():
    page = Page(many())
    video, real = page.video, page.video.set_paused
    asked = []

    def set_paused(paused):
        asked.append(paused)
        real(paused)
        if paused:
            page.timeline.playhead_ms = 70_140          # a player stops a moment after it is asked to
    video.set_paused, video._paused, page.timeline.playhead_ms = set_paused, False, 70_000
    try:
        flow.refresh(page)
        gone = sum(max(0, min(70_140, b) - a) for a, b in plan_project_rough_cut(page.project).cut_ranges)
        before = timeline_duration_ms(page.project)
        flow.apply(page)
        page.timeline.playhead_ms = 70_140
        assert cutting(page)
        assert page.panel.pages.currentIndex() == DONE and timeline_duration_ms(page.project) < before
        assert asked == [True, False] and not video._paused
        assert page.timeline.playhead_ms == 70_140 - gone                   # the same picture as before
    finally:
        flow.cancel(page)
        page.close()


@pytest.mark.parametrize("error", [RuntimeError("引擎没有回答"), AttributeError("x"), OSError("")])
def test_a_cut_that_fails_says_why_and_gives_the_buttons_back(monkeypatch, error):
    page = Page(many())
    try:
        flow.refresh(page)
        before, panel = timeline_duration_ms(page.project), page.panel

        def refuse(*_a, **_k):
            raise error
        monkeypatch.setattr(flow, "_commit_cut", refuse)
        flow.apply(page)
        assert cutting(page)
        assert panel.pages.currentIndex() == LIST and panel.apply_button.isEnabled() and "正在剪" not in panel.apply_button.text()
        assert not panel.list_notice.isHidden() and (str(error) or "没有剪成") in panel.list_notice.words.text()
        assert timeline_duration_ms(page.project) == before
    finally:
        flow.cancel(page)
        page.close()


def test_a_press_the_project_does_not_take_does_not_stay_on_the_row(page, monkeypatch):
    find(page)
    panel = page.panel
    row = panel.list.rows[0]
    monkeypatch.setattr(flow, "edit_marks", lambda *_a, **_k: 0)
    spot = panel.list._parts(0)["keep" if row.cut else "cut"].center().toPoint()
    QTest.mouseClick(panel.list.viewport(), Qt.LeftButton, Qt.NoModifier, spot)
    assert panel.list.rows[0].cut == row.cut


# ---------------------------------------------------------------- the rows
def test_every_row_of_a_long_list_answers_and_says_it_on_two_lines():
    from twobyteasr.studio.cut_list_view import CutList
    kinds = [cuts.MUSIC, cuts.EMPTY, cuts.PAUSE, cuts.REDO, cuts.FILLER, cuts.IDLE, cuts.VOICE, cuts.ASK, cuts.BLANK]
    rows = [cuts.Row(f"r{i}", kinds[i % len(kinds)], i * 4000, i * 4000 + 2500, unsure=i % 9 in (6, 7), total_ms=3000,
                     why="可能有人在说话", sound="疑似背景人声", members=(f"r{i}",),
                     cuts=((i * 4000 + 300, i * 4000 + 2200),) if i % 9 in (0, 1, 7, 8) else ()) for i in range(850)]
    view, said = CutList(), []
    view.resize(391, 330)
    view.decided.connect(lambda row, cut: said.append((row.key, cut)))
    view.set_rows(rows)
    view.show()
    APP.processEvents()
    for index in range(len(rows)):
        view.ensure_visible(index)
        for name in ("cut", "keep"):
            QTest.mouseClick(view.viewport(), Qt.LeftButton, Qt.NoModifier, view._parts(index)[name].center().toPoint())
    assert said == [(f"r{i}", cut) for i in range(850) for cut in (True, False)]
    assert view._rect(1).height() >= 56 and view._rect(2).top() >= view._rect(1).bottom()
    view.close()
