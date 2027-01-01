"""Isolated Qt review / transport tests, no player or provider."""
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.studio.rough_cut_timeline import INTERVALS, capture
from twobyteasr.studio import cut_list as cuts, studio_cut_flow as flow
from twobyteasr.studio.cut_panel import LEAVE, SUGGESTED, TAKE
from tests.test_cut_panel import Page as CutPage
from twobyteasr.studio.ai_rough_cut import plan_project_rough_cut


class Page(CutPage):
    def __init__(self):
        p = SubtitleProject(StudioMedia("demo.mp4", duration_ms=90000),
                                           cues=[StudioCue("a", 2000, 4000, "口癖")])
        p.validate()
        s = capture(p)
        rows = [dict(id=f"g{i}", start_ms=5000+i*2000, end_ms=6400+i*2000,
                     decision="remove" if i%2 else "review", reason="冷场过渡", cue_id="") for i in range(40)]
        for row in rows:
            row.update(status="ok", source="pause", audio_type="近静音", speech="无")
        rows[0].update(status="missing")
        rows[1].update(decision="keep", protected=True)
        p.studio_state[INTERVALS] = dict(duration=s.duration, stamp=s.stamp, media_stamp=s.media_stamp,
            guards=[], gaps=[dict(r) for r in rows], records=rows+[
                dict(id="a", cue_id="a", source="model", status="ok", start_ms=2000, end_ms=4000, text="口癖", reason="口癖水话", decision="review")])
        self.seeks = []
        super().__init__(p)
        self.timeline.playhead_ms = 1234
        flow.refresh(self)

    def selected(self):
        return {r.key for r in cuts.rows_of(self.project) if r.cut}

    def _seek(self, seconds):
        self.seeks.append(round(1000*seconds))


def test_filter_all_offscreen_undo_and_stale():
    app = QApplication.instance() or QApplication([])
    page = Page()
    view = page.panel
    assert len(page.selected()) == 19 and len(view.list.rows) > 20
    view.batch(SUGGESTED)
    assert len(page.selected()) == 19 and not page.undo_stack.count()
    view.list.decided.emit(next(r for r in view.list.rows if r.key == 'g2'), True)
    assert len(page.selected()) == 20
    assert not {"g0", "g1"} & page.selected()
    assert page.undo_stack.count() == 1
    page.undo_stack.undo()
    assert len(page.selected()) == 19
    page.undo_stack.redo()
    view.batch(LEAVE)
    assert not plan_project_rough_cut(page.project).cut_ranges
    view.batch(SUGGESTED)
    assert len(page.selected()) == 19
    view.show_kind(cuts.FILLER)
    assert len(view.list.rows) == 1
    view.batch(TAKE)
    assert "a" in page.selected()
    page.project.cues[0].text = "changed"
    n = page.undo_stack.count()
    flow.refresh(page)
    view.batch(LEAVE)
    assert page.undo_stack.count() == n
    assert not view.list.rows
    page.close()


def test_modes_pause_restore_and_continue():
    app = QApplication.instance() or QApplication([])
    page = Page()
    view = page.panel
    for mode, name in enumerate(('after', 'content', 'before')):
        row = next(r for r in view.list.rows if r.cut)
        view.list.listen.emit(row, name)
        s = page._rough_cut_seam_session["steps"][0]
        assert page.seeks[-1] == (s.cut_start_ms if mode == 1 else s.pre_start_ms)
        assert page._rough_cut_playback_tick(88000)
        assert page._rough_cut_seam_session is not None
        page._rough_cut_playback_tick(page.seeks[-1])
        page.video.set_paused(not page.video._paused)
        assert page.video._paused
        page.video.set_paused(not page.video._paused)
        assert page._rough_cut_playback_tick(s.cut_start_ms) == (mode == 0)
        if mode == 0:
            page._rough_cut_playback_tick(s.cut_end_ms)
        assert page._rough_cut_playback_tick(s.cut_end_ms if mode == 1 else s.post_end_ms)
        assert page.video._paused and page.seeks[-1] == 1234
    page.video._paused = False
    view.play_button.click()
    step = page._rough_cut_seam_session["steps"][0]
    page._rough_cut_playback_tick(step.pre_start_ms)
    # Confirm the seek across this seam before the next step can advance.
    if step.cut_end_ms < step.post_end_ms:
        assert page._rough_cut_playback_tick(step.cut_start_ms)
        assert page.seeks[-1] == step.cut_end_ms
        page._rough_cut_playback_tick(step.cut_end_ms)
    page._rough_cut_playback_tick(step.post_end_ms)
    assert page._rough_cut_seam_session["index"] == 1
    page._stop_rough_cut_seam_preview()
    assert page.seeks[-1] == 1234 and not page.video._paused
    assert page.undo_stack.count() == 0

    view.play_button.click()
    page.video.set_paused(True)
    page.project = None
    page._rough_cut_playback_tick(0)
    assert page._rough_cut_seam_session is None
    page.close()


def test_long_gap_filter_is_sorted_and_leaves_protected_rows_untouched():
    app = QApplication.instance() or QApplication([])
    page = Page()
    records = page.project.studio_state[INTERVALS]["records"]
    for index, extra in ((0, 6000), (1, 9000), (3, 5100), (5, 5900)):
        records[index]["end_ms"] += extra
    flow.refresh(page)
    view = page.panel
    view.show_kind(cuts.PAUSE)
    view.order.setCurrentIndex(1)
    assert [row.key for row in view.list.rows if row.length_ms >= 5000] == ["g5", "g3"]
    assert not {"g0", "g1"} & {r.key for r in view.list.rows}
    view.batch(SUGGESTED)
    assert not page.undo_stack.count()
    before = page.project.studio_state[INTERVALS]["gaps"][:2]
    view.batch(TAKE)
    assert page.project.studio_state[INTERVALS]["gaps"][:2] == before
    assert not {"g0", "g1"} & page.selected()
    page.close()
