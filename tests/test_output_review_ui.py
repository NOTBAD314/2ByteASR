"""Use production workspace methods. Canvas, clock and receipts here are test doubles."""
from time import monotonic, sleep
from types import SimpleNamespace

from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication, QComboBox, QLineEdit, QStackedWidget, QVBoxLayout, QWidget
import pytest

from twobyteasr.exports import output_delivery, output_review, output_review_ui
from twobyteasr.exports.studio_export_ui import StudioExportWorkspace
from twobyteasr.exports.studio_render import RenderSettings
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject

APP = QApplication.instance() or QApplication([])


def wait_for(fn):
    end = monotonic()+10
    while not fn():
        APP.processEvents()
        sleep(.005)
        assert monotonic() < end


class Canvas(QWidget):
    def set_paused(self, paused):
        self.paused = paused


class Page(QWidget):
    def __init__(self, p):
        super().__init__()
        self.project = p
        self.video = Canvas(self)
        self.timeline = SimpleNamespace(playhead_ms=4321)
        self.seeks, self.plays = [], []
        self.activity = []
        self._resource_governor = SimpleNamespace(set_review=self.activity.append)

    def _seek(self, seconds):
        self.timeline.playhead_ms = round(seconds * 1000)
        self.seeks.append(self.timeline.playhead_ms)

    def _toggle_playback(self):
        self.video.set_paused(False)
        self.plays.append(self.timeline.playhead_ms)


class Workspace(StudioExportWorkspace):
    """Skip hardware enumeration and borrow the same methods as the live workspace."""
    def __init__(self, page, folder):
        QWidget.__init__(self, page)
        self.project, self._version_page, self._preview_widget = page.project, page, page.video
        self.project_path = folder / "test.2byteproj"
        self.directory = QLineEdit(str(folder))
        self.pages = QStackedWidget()
        self.setup_page = QWidget()
        self.preview_host_layout = QVBoxLayout(self.setup_page)
        self.preview_host_layout.addWidget(page.video)
        self.pages.addWidget(self.setup_page)
        self.parallel_segments = QComboBox()
        self.delivery_mode = QComboBox()
        self.delivery_mode.addItem("full", "full")
        self.ffmpeg = "ffmpeg"
        QVBoxLayout(self).addWidget(self.pages)

    @property
    def in_ms(self):
        return 0

    @property
    def out_ms(self):
        return 18000

    def _render_settings(self, *, commit=True):
        return RenderSettings(width=640, height=360)

    def _requires_encoding(self):
        return True

    def _show_failure(self, message):
        raise AssertionError(message)


@pytest.fixture
def entry(tmp_path, monkeypatch):
    path = tmp_path / "source.raw"
    path.write_bytes(b"source")
    project = SubtitleProject(StudioMedia(str(path), duration_ms=18000, width=640, height=360),
                              cues=[StudioCue("a", 4800, 5200, "main")],
                              speakers=[StudioSpeaker("S00", "Narrator")])
    project.validate()
    monkeypatch.setattr(output_delivery, "get_render_queue", lambda *a, **kw: None)
    page = Page(project)
    workspace = Workspace(page, tmp_path)
    panel = workspace.open_outputs()
    k = panel.book.accept_ranges([(0, 5000), (10000, 15000), (0, 5000)])
    target = tmp_path / (k + "-trial") / "film.mp4"
    target.parent.mkdir()
    target.write_bytes(b"synthetic fixture")
    proof = output_review.published(panel.book, k, target, "id", "sha256:" + "a" * 64,
                                    output_review.capture(panel.book, k))
    panel.book._record(k, "done", [], review=proof, output=str(target), job_id="id")
    panel._refresh()
    panel.text.setText("revision")
    panel.buttons["采用勘误"].click()
    assert panel.book.project(k).cues[0].text == "revision"
    yield page, workspace, panel, target
    workspace._close_output_review()
    wait_for(lambda: not output_review_ui._readers)
    page.deleteLater()
    APP.sendPostedEvents(None, QEvent.DeferredDelete)


def open_view(w, panel):
    panel.buttons["只看这次改动"].click()
    v = w._output_review
    wait_for(lambda: v.reader is None)
    assert w.pages.currentWidget() is v
    return v


def test_entry_join_continuous_ack_cancel_return(entry):
    page, w, panel, path = entry
    v = open_view(w, panel)
    assert v.items.count() == 2 and "字幕" in v.items.item(0).text()
    assert "剪前" in v.detail.text() and "剪后" in v.detail.text()
    v.all.click()
    assert v.running and v.confirm.isEnabled() is False
    for ms in (5000, 11500, 5000):
        v._tick()
        page.timeline.playhead_ms = ms
        v._tick()
    assert not v.running and page.plays == [3300, 10000, 3300]
    assert page.video.paused and page.seeks[-1] == 4321
    assert not v.plan.confirmed and page.activity == [True, False]
    v.items.setCurrentRow(0)
    v.confirm.click()
    assert v.items.currentRow() == 1 and len(v.plan.confirmed) == 1
    v.all.click()
    assert page.plays[-1] == 3300
    v.cancel.click()
    v._tick()
    assert len(page.plays) == 4 and page.seeks[-1] == 4321
    v.mode.setCurrentIndex(1)
    wait_for(lambda: v.reader is None)
    assert v.plan.mode == "film" and not v.plan.confirmed and v.plan.path == str(path)
    assert v.items.count() == 1 and "全量" in v.items.item(0).text()
    assert page.project.cues[0].text == "main"
    w._back()
    assert w._output_review is None and w.preview_host_layout.indexOf(page.video) == 0
    assert open_view(w, panel).items.item(0).text().startswith("已确认")
    w._output_review.back.click()
    assert w._output_review is None


def test_project_switch_never_seeks_new_page(entry):
    page, w, panel, _ = entry
    v = open_view(w, panel)
    v.one.click()
    points = page.seeks.copy()
    page.project = SubtitleProject(StudioMedia("new"))
    v._tick()
    assert not v.running and v.plan is None and page.seeks == points
    assert not v.confirm.isEnabled() and "切换" in v.note.text()
    v.back.click()
    assert page.seeks == points


def test_missing_film_and_edit_guard(entry):
    page, w, panel, target = entry
    panel.text.setText("unsaved")
    panel.buttons["只看这次改动"].click()
    assert not getattr(w, "_output_review", None)
    assert panel.text.text() == "unsaved"
    panel.text.clear()
    target.unlink()
    v = open_view(w, panel)
    assert v.items.count() == 1 and "全量" in v.note.text()
    assert not v.confirm.isEnabled() and v.one.isEnabled()
    v.mode.setCurrentIndex(1)
    wait_for(lambda: v.reader is None)
    assert not v.plan.path and not v.one.isEnabled() and not v.all.isEnabled()
    assert not page.seeks


def test_cancel_scan_drops_late_reply(entry, monkeypatch):
    from threading import Event
    page, w, panel, _ = entry
    real, release = panel.book.review_plan, Event()
    def late(key, mode, cancelled):
        assert release.wait(4)
        return real(key, mode)
    monkeypatch.setattr(panel.book, "review_plan", late)
    panel.buttons["只看这次改动"].click()
    view = w._output_review
    view.cancel.click()
    release.set()
    wait_for(lambda: not output_review_ui._readers)
    assert not view.plan and "已取消" in view.note.text()
    view.reload.click()
    wait_for(lambda: view.reader is None)
    assert view.plan.trusted and view.items.count() == 2
