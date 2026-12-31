"""End-to-end queue, stale result and undo contracts for 剪掉多余的."""
import copy
from threading import Event

from PySide6.QtCore import QThread
from PySide6.QtWidgets import QApplication

from tests.test_cut_panel import Page, talk, wait
from twobyteasr.studio import studio_cut_flow as flow, cut_list as cuts
from twobyteasr.studio.ai_rough_cut import set_cue_cut_mark, plan_project_rough_cut
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.timeline.studio_edit_sequence import timeline_duration_ms, sequence_of
from twobyteasr.studio.rough_cut_timeline import INTERVALS
from twobyteasr.studio import studio_autocut


def many():
    p=SubtitleProject(StudioMedia("many.mp4",duration_ms=90000),cues=[
        StudioCue(str(i),1000*i,1000*i+900,"片段") for i in range(80)])
    p.validate()
    p.video_tracks[0].locked=False
    sequence_of(p).video_track_locked=False
    for i in range(2,79,6):
        set_cue_cut_mark(p,str(i),marked=True)
    return p


def test_a_long_cut_begun_by_the_ai_asks_the_locks_when_it_is_written():
    """2026-12-23: a cut of eight places is made by a worker and written seconds after 兔白's press; the user's own is not stopped."""
    from contextlib import contextmanager
    from twobyteasr.app.bunny_mcp import _hers
    from twobyteasr.timeline import ai_review_commands
    from twobyteasr.timeline.ai_review import Locked
    QApplication.instance() or QApplication([])
    page, asked, real = Page(many()), [], ai_review_commands.held
    before = timeline_duration_ms(page.project)

    @contextmanager
    def broken(project, stack):
        yield
        asked.append(stack.count())
        stack.undo()
        raise Locked("锁住了")
    ai_review_commands.held = broken
    try:
        with _hers(page):
            flow.apply(page)
        assert wait(lambda: asked) and asked == [1] and page._as_ai is None
        assert wait(lambda: page._rough_cut_request is None) and page.undo_stack.index() == 0
        assert timeline_duration_ms(page.project) == before and flow._done_here(page) is None
        flow.apply(page)                                # the user presses it
        assert wait(lambda: page.undo_stack.index() == 1) and asked == [1]
        assert timeline_duration_ms(page.project) < before
    finally:
        ai_review_commands.held = real
        flow.cancel(page)
        wait(lambda: not page._analysis_workers)
        page.close()


def test_worker_uses_one_undo_and_the_gui_owns_publication():
    app=QApplication.instance() or QApplication([])
    p=many()
    page=Page(p)
    before=timeline_duration_ms(p)
    plan=plan_project_rough_cut(p)
    assert len(plan.cut_ranges)>=8
    threads=[]
    page.undo_stack.indexChanged.connect(lambda _:threads.append(QThread.currentThread()))
    try:
        flow.apply(page)
        assert wait(lambda:page.undo_stack.count()==1)
        assert threads==[app.thread()]
        assert timeline_duration_ms(p)==before-plan.total_cut_ms
        page.undo_stack.undo()
        assert timeline_duration_ms(p)==before
        page.undo_stack.redo()
        assert timeline_duration_ms(p)==before-plan.total_cut_ms
    finally:
        flow.cancel(page)
        wait(lambda:not page._analysis_workers)
        page.close()


def test_cancel_change_lock_and_version_fence(monkeypatch):
    app=QApplication.instance() or QApplication([])
    real=studio_autocut.rough_cut_apply_command
    for action in ("cancel","lock","edit","empty_lock"):
        p=many()
        if action=="empty_lock":
            from twobyteasr.projects.studio_project import VideoTrack
            p.video_tracks.append(VideoTrack(id="V9", name="untouched", locked=False))
        page=Page(p)
        started,release=Event(),Event()
        def slow(*a,**kw):
            started.set()
            assert release.wait(3)
            return real(*a,**kw)
        monkeypatch.setattr(studio_autocut,"rough_cut_apply_command",slow)
        try:
            flow.apply(page)
            assert wait(started.is_set)
            if action=="cancel":
                flow.cancel(page)
            elif action=="empty_lock":
                p.video_tracks[-1].locked=True
            elif action=="lock":
                p.video_tracks[0].locked=True
            else:
                page.session.generation+=1
            release.set()
            assert wait(lambda:not page._analysis_workers)
            assert page.undo_stack.count()==0
            assert timeline_duration_ms(p)==90000
        finally:
            release.set()
            flow.cancel(page)
            page.close()


def test_locked_track_remains_previewable_and_shows_zero_applicable():
    app=QApplication.instance() or QApplication([])
    p=many()
    p.audio_tracks[0].locked=True
    page=Page(p)
    try:
        flow.refresh(page)
        assert not page.panel.can_apply and page.panel.play_button.isEnabled()
        assert "可应用" in page.panel.duration_note.text()
        assert "锁定" in page.panel.list_notice.words.text()
        flow.apply(page)
        assert not page.undo_stack.count()
    finally:
        page.close()


def test_aggressive_does_not_auto_select_unknown_or_paragraph():
    p=talk()
    rows=[dict(id="a",cue_id="",start_ms=5000,end_ms=9000,decision="review",protected=False,
               status="review",speech="未知",audio_type="声音未知",reason="空白")]
    data=dict(gaps=[dict(rows[0])],records=rows,stamp="x",media_stamp="y")
    from types import SimpleNamespace
    for mode in ("gaps","live"):
        cuts.take_in(p,SimpleNamespace(intervals=data,suggestions={}),cuts.Wanted(mode=mode,level="more"))
        assert p.studio_state[INTERVALS]["gaps"][0]["decision"]!="remove"
    data["paragraphs"]={}
    data["gaps"][0]["decision"]="remove"
    cuts.take_in(p,SimpleNamespace(intervals=data,suggestions={}),cuts.Wanted(level="more"))
    assert p.studio_state[INTERVALS]["gaps"][0]["decision"]!="remove"


def test_display_without_intervals_or_marks_skips_alignment(monkeypatch):
    from twobyteasr.studio import ai_rough_cut, studio_cut_flow
    from types import SimpleNamespace
    calls = []
    monkeypatch.setattr(ai_rough_cut, "plan_project_rough_cut", lambda project: calls.append(project))
    p = SimpleNamespace(studio_state={})
    assert not studio_cut_flow.display_plan(p).cut_ranges
    assert not calls
    p.studio_state[ai_rough_cut.ROUGH_CUT_MARKS_KEY] = {"x": {"keep": False}}
    studio_cut_flow.display_plan(p)
    assert calls == [p]


def test_the_lock_is_explained_and_only_a_press_opens_it():
    """5.png: 23 places, 0 seconds applicable, and no way on from there."""
    app = QApplication.instance() or QApplication([])
    p = many()
    p.video_tracks[0].locked = True
    p.audio_tracks[0].locked = True
    page = Page(p)
    try:
        flow.refresh(page)
        panel, notice = page.panel, page.panel.list_notice
        assert notice.action == "unlock" and not notice.button.isHidden() and not panel.can_apply
        for lane in (p.video_tracks[0], p.audio_tracks[0]):
            assert (lane.name or lane.id) in notice.words.text()
        flow.apply(page)                                    # nothing opens a track by itself
        assert p.video_tracks[0].locked and p.audio_tracks[0].locked and not page.undo_stack.count()
        notice.button.click()
        assert not p.video_tracks[0].locked and not p.audio_tracks[0].locked
        assert panel.can_apply and panel.apply_button.isEnabled() and page.undo_stack.count() == 1
        page.undo_stack.undo()                              # locked again, and the list says so
        assert p.video_tracks[0].locked and p.audio_tracks[0].locked
        assert not panel.can_apply and notice.action == "unlock"
    finally:
        page.close()
        app.processEvents()


def test_a_long_stretch_opens_with_its_ways_to_cut_and_the_unsure_chip_ticks_nothing():
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from twobyteasr.studio.cut_list_view import CutList, row_words
    from twobyteasr.studio.cut_panel import CutPanel
    app = QApplication.instance() or QApplication([])
    rows = [cuts.Row("m", cuts.MUSIC, 2012317, 2033433, why="只有配乐，没人说话", sound="疑似背景音乐", total_ms=21116,
                     members=("m",), cuts=((2013517, 2032233),), shape="ends", seconds=3),
            cuts.Row("q", cuts.ASK, 2100000, 2110000, unsure=True, why="可能有人在说话", total_ms=10000,
                     members=("q",), cuts=((2101200, 2108800),), shape="ends", seconds=3)]
    assert row_words(rows[0]) == ("33:32 纯音乐 21.1 秒", "可剪 18.7 秒 · 只有配乐，没人说话")
    view, said = CutList(), []
    view.resize(391, 330)
    view.reshaped.connect(lambda *what: said.append(what))
    view.set_rows(rows)
    view.show()
    view.look_at(0, tell=False)
    app.processEvents()
    parts = view._parts(0)
    assert parts["keep"].top() < parts["as keep"].top()         # 留 is one thing, 留 3 秒 another
    for name in ("as whole", "as ends", "as middle", "as keep", "fewer", "longer"):
        assert view._rect(0).contains(parts[name]) and parts[name].right() <= view.viewport().width()
        QTest.mouseClick(view.viewport(), Qt.LeftButton, Qt.NoModifier, parts[name].center().toPoint())
    assert said == [("m", "whole", 3), ("m", "ends", 3), ("m", "middle", 3), ("m", "keep", 3), ("m", "keep", 2), ("m", "keep", 4)]
    view.close()
    panel, pressed = CutPanel(), []
    for signal in (panel.kind_set, panel.decided_many, panel.decided_all):
        signal.connect(lambda *what: pressed.append(what))
    panel.show_rows(rows, cut_ms=0)
    panel.chips.chips["ask"].click()                            # looks at them, and nothing more
    assert not pressed and [row.key for row in panel.list.rows] == ["q"] and not panel.chips.chips["ask"].isChecked()
    panel.chips.chips["music"].click()
    assert not pressed and [row.key for row in panel.list.rows] == ["m"]
    panel.close()


def test_a_press_on_a_kind_or_on_all_says_how_many_wait_for_a_person():
    from twobyteasr.studio.cut_panel import CutPanel
    app = QApplication.instance() or QApplication([])
    whole = dict(total_ms=20000, cuts=((1200, 18800),), shape="ends", seconds=3)
    rows = [cuts.Row("a", cuts.MUSIC, 0, 20000, members=("a",), limit="auto", why="只有配乐，没人说话", **whole),
            cuts.Row("b", cuts.MUSIC, 30000, 50000, members=("b",), limit="confirm", why="画面没看过，先不勾", **whole),
            cuts.Row("c", cuts.MUSIC, 60000, 80000, members=("c",), limit="confirm", why="听不准有没有人", **whole)]
    panel, many, one = CutPanel(), [], []
    panel.decided_many.connect(many.append)
    panel.decided.connect(one.append)
    panel.show_rows(rows, cut_ms=0)
    assert panel.left_note.isHidden()
    panel.chips.chips["music"].click()
    panel.batch("suggested")
    assert many.pop() == {"a": True} and not panel.left_note.isHidden() and "2" in panel.left_note.text()
    panel.list.decided.emit(rows[1], True)
    assert one == [{"b": True}] and panel.left_note.isHidden()
    panel.batch("invert")
    assert many.pop() == {"a": True} and "2" in panel.left_note.text()
    panel.close()
    app.processEvents()


def test_unlocking_opens_just_the_tracks_it_named():
    """A track that is locked but not in the way stays locked; one that got in the way since is named first."""
    from twobyteasr.timeline.studio_clip_edit import video_track_locked
    app = QApplication.instance() or QApplication([])
    p = many()
    p.video_tracks[0].locked = True
    empty = copy.deepcopy(p.audio_tracks[0])
    empty.id, empty.name, empty.clips, empty.locked = "A9", "旁白", [], True
    p.audio_tracks.append(empty)
    page = Page(p)
    try:
        flow.refresh(page)
        notice = page.panel.list_notice
        assert "旁白" not in notice.words.text() and (p.video_tracks[0].name or p.video_tracks[0].id) in notice.button.toolTip()
        p.audio_tracks[0].locked = True                     # behind the list's back
        notice.button.click()
        assert p.audio_tracks[0].locked and video_track_locked(p, p.video_tracks[0])
        assert (p.audio_tracks[0].name or p.audio_tracks[0].id) in notice.words.text()
        notice.button.click()
        assert not p.audio_tracks[0].locked and not p.video_tracks[0].locked and p.audio_tracks[-1].locked
    finally:
        page.close()
        app.processEvents()
