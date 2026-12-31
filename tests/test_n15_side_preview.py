"""A library hit can stand alone. A second highlight range belongs to its original project."""
from types import SimpleNamespace

import pytest
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget
from tests.test_recording_find import QUERY, movie, project
from twobyteasr.studio.highlight_workflow import open_source_preview
from twobyteasr.studio.recording_find import Index, from_project
from twobyteasr.studio.studio_video_canvas import MpvCanvas


@pytest.fixture
def view(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    page = QWidget()
    src = tmp_path / "source.mkv"
    movie(src)
    index = Index()
    index.refresh([from_project("search", "film", project(str(src)))])
    hit, = index.search(QUERY).hits
    calls = []

    def load(self, source, **kw):
        calls.append(("load", source))
        self._startup_state = "MEDIA_OPENING"

    monkeypatch.setattr(MpvCanvas, "load", load)
    monkeypatch.setattr(MpvCanvas, "set_paused", lambda self, paused: calls.append(("paused", paused)))
    monkeypatch.setattr(MpvCanvas, "seek", lambda self, seconds: calls.append(("seek", seconds)))
    try:
        yield page, hit, src, calls
    finally:
        dialog = getattr(page, "_highlight_source_view", None)
        if dialog:
            dialog.canvas.controller = None
            dialog.close()
        page.close()
        app.processEvents()


def ready(page, calls):
    canvas = page._highlight_source_view.canvas
    canvas.controller = SimpleNamespace(post_set_audio_enabled=lambda value: calls.append(("sound", value)))
    canvas._startup_state = "READY"
    QTest.qWait(130)
    return canvas


@pytest.mark.parametrize("change", ["same-name", "new-owner", "wrong-candidate"])
def test_stale_side_preview_does_not_start(view, change):
    page, hit, src, calls = view
    candidate = hit.candidate()
    if change == 'wrong-candidate':
        candidate.source_path = str(src) + ".other"
    open_source_preview(page, candidate, hit.start, hit.end, play=True, search_hit=hit)
    QTest.qWait(60)
    if change == 'same-name':
        src.write_bytes(b"different recording")
    elif change == 'new-owner':
        page.project = project(str(src))
    else:
        assert not calls
    ready(page, calls)
    assert not any(action in ('seek', 'sound') or (action == 'paused' and not value)
                   for action, value in calls)


@pytest.mark.parametrize("operation", ["follow", "switch", "no-owner"])
def test_follow_requires_a_current_project(view, operation):
    page, hit, src, calls = view
    if operation != "no-owner":
        page.project = project(str(src))
    open_source_preview(page, hit.candidate(), hit.start, hit.end, play=True, temporary=True, follow=(5500, 6300))
    QTest.qWait(60)
    if operation == "no-owner":
        assert not calls
        return
    canvas = ready(page, calls)
    assert calls[-2:] == [("sound", True), ("paused", False)]
    if operation == "switch":
        page.project = project(str(src))
    calls.clear()
    canvas._paused = False
    canvas.position_changed.emit(hit.end / 1000)
    QTest.qWait(40)
    assert calls == ([("paused", True), ("seek", 5.5), ("paused", False)]
                     if operation == "follow" else [("paused", True)])


@pytest.mark.parametrize("kind", ["hidden", "controller", "replaced-film"])
def test_late_follow_cannot_arm_the_wrong_viewer(view, kind):
    page, hit, src, calls = view
    page.project = project(str(src))
    open_source_preview(page, hit.candidate(), hit.start, hit.end, play=True, temporary=True, follow=(5500, 6300))
    QTest.qWait(60)
    dialog = page._highlight_source_view
    canvas = dialog.canvas
    canvas.controller = SimpleNamespace(post_set_audio_enabled=lambda value: calls.append(("sound", value)))
    QTest.qWait(90)
    assert calls == [("load", str(src))]
    if kind == "hidden":
        dialog.hide()
        # The canvas must pause synchronously on hide. Check the hide
        # event on its own before testing that late readiness does nothing.
        assert calls.pop() == ("paused", True)
    elif kind == "controller":
        canvas.controller = SimpleNamespace(post_set_audio_enabled=lambda value: calls.append(("wrong", value)))
    else:
        src.write_bytes(b"other take")
    canvas._startup_state = "READY"
    QTest.qWait(130)
    assert calls == [("load", str(src))]
    canvas._paused = False
    canvas.position_changed.emit(hit.end / 1000)
    assert not any(action in ("sound", "wrong", "seek") or (action == "paused" and not value)
                   for action, value in calls)

