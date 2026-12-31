"""Isolated Qt review / transport tests, no player or provider."""
from types import SimpleNamespace

from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.studio.rough_cut_timeline import INTERVALS, capture
from twobyteasr.studio.rough_cut_ui import RoughCutControlBar
from twobyteasr.studio.studio_video_flow import StudioVideoFlowMixin
from twobyteasr.studio.ai_rough_cut import plan_project_rough_cut


class Page(StudioVideoFlowMixin):
    def __init__(self):
        p = self.project = SubtitleProject(StudioMedia("demo.mp4", duration_ms=90000),
                                           cues=[StudioCue("a", 2000, 4000, "口癖")])
        p.validate()
        s = capture(p)
        rows = [dict(id=f"g{i}", start_ms=5000+i*2000, end_ms=6400+i*2000,
                     decision="remove" if i%2 else "review", reason="冷场过渡", cue_id="") for i in range(40)]
        rows[0].update(status="missing")
        rows[1].update(decision="keep", protected=True)
        p.studio_state[INTERVALS] = dict(duration=s.duration, stamp=s.stamp, media_stamp=s.media_stamp,
            guards=[], gaps=[dict(r) for r in rows], records=rows+[
                dict(id="a", cue_id="a", start_ms=2000, end_ms=4000, text="口癖", reason="口癖水话", decision="review")])
        self.undo_stack = QUndoStack()
        self.timeline = SimpleNamespace(playhead_ms=1234, update=lambda: None)
        self.video = SimpleNamespace(_paused=True, set_paused=lambda v: setattr(self.video, "_paused", v))
        self.bar = RoughCutControlBar()
        self.bar.selection_requested.connect(self._change_rough_selection)
        self.bar.audition_requested.connect(self._audition_rough_row)
        self.bar.set_project(p)
        self.seeks = []

    def _rough_cut_bar(self):
        return self.bar

    def _seek(self, seconds):
        self.seeks.append(round(1000*seconds))


def test_filter_all_offscreen_undo_and_stale():
    app = QApplication.instance() or QApplication([])
    page = Page()
    view = page.bar.review
    assert len(view.model.selected) == 19
    view.filter.setCurrentIndex(0)
    # Until 12-23 全选 took the twenty unsure rows along. They wait for a person, one by one (``cut_safety``).
    view.batch(2)
    assert len(view.model.selected) == 19 and not page.undo_stack.count()
    view.model.changed.emit({"g2": True})
    assert len(view.model.selected) == 20
    assert not {"g0","g1"} & view.model.selected
    assert page.undo_stack.count() == 1
    page.undo_stack.undo()
    assert len(view.model.selected) == 19
    page.undo_stack.redo()
    view.batch(3)
    assert not plan_project_rough_cut(page.project).cut_ranges
    view.batch(6)
    assert len(view.model.selected) == 19
    view.filter.setCurrentIndex(6)
    assert len(view.model.rows) == 1
    view.batch(4)
    assert "a" in view.model.selected
    page.project.cues[0].text = "changed"
    n = page.undo_stack.count()
    view.batch(5)
    assert page.undo_stack.count() == n
    assert view.isHidden()


def test_modes_pause_restore_and_continue():
    app = QApplication.instance() or QApplication([])
    page = Page()
    view = page.bar.review
    for mode in (0, 1, 2):
        view.mode.setCurrentIndex(mode)
        view.action.emit("one")
        s = page._rough_cut_seam_session["steps"][0]
        assert page.seeks[-1] == (s.cut_start_ms if mode == 1 else s.pre_start_ms)
        assert page._rough_cut_playback_tick(88000)
        assert page._rough_cut_seam_session is not None
        page._rough_cut_playback_tick(page.seeks[-1])
        view.action.emit("pause")
        assert page.video._paused
        view.action.emit("pause")
        assert page._rough_cut_playback_tick(s.cut_start_ms) == (mode == 0)
        if mode == 0:
            page._rough_cut_playback_tick(s.cut_end_ms)
        assert page._rough_cut_playback_tick(s.cut_end_ms if mode == 1 else s.post_end_ms)
        assert page.video._paused and page.seeks[-1] == 1234
    page.video._paused = False
    page._toggle_rough_cut_seam_preview(True)
    step = page._rough_cut_seam_session["steps"][0]
    page._rough_cut_playback_tick(step.pre_start_ms)
    page._rough_cut_playback_tick(step.post_end_ms)
    assert page._rough_cut_seam_session["index"] == 1
    page._stop_rough_cut_seam_preview()
    assert page.seeks[-1] == 1234 and not page.video._paused
    assert page.undo_stack.count() == 0

    page._toggle_rough_cut_seam_preview(True)
    page.video.set_paused(True)
    page.project = None
    page._rough_cut_playback_tick(0)
    assert page._rough_cut_seam_session is None


def test_long_gap_filter_is_sorted_and_leaves_protected_rows_untouched():
    app = QApplication.instance() or QApplication([])
    page = Page()
    view = page.bar.review
    records = page.project.studio_state[INTERVALS]["records"]
    records[0]["end_ms"] += 6000
    records[1]["end_ms"] += 9000
    view.filter.setCurrentIndex(view.filter.findText("长空白 ≥ 5 秒"))
    assert [r["id"] for r in view.model.rows] == ["g1", "g0"]
    view.batch(2)
    assert page.undo_stack.count() == 0
