"""Drag-preview press cost scales with prepared rasters, not with the selection.

2026-10-10 performance round 2: a multi-cue press built a style snapshot for
every dragged cue (~1.5 ms each) only to look them up in a cache that holds a
few prepared frames. Closing a project also kept those rasters (~64 MB).
"""
import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject
from PySide6.QtWidgets import QApplication

from twobyteasr.studio import studio_timing_preview as module


class _Snapshot:
    def __init__(self, cue_id, token="v1"):
        self.cue_id = cue_id
        self.token = token

    def stable_hash(self):
        return f"{self.cue_id}:{self.token}"


class _Pixmap:
    def width(self):
        return 100

    def height(self):
        return 10


class _Page(QObject):
    def __init__(self, cue_count):
        super().__init__()
        cues = [SimpleNamespace(id=f"c{i}", start_ms=i * 1000, end_ms=i * 1000 + 900) for i in range(cue_count)]
        self.project = SimpleNamespace(cues=cues)
        self.timeline = SimpleNamespace(playhead_ms=-1)
        self.video = SimpleNamespace(_paused=True)
        self._close_requested = True  # no follow-up warm work in these tests
        self.advanced_cue_overlay = SimpleNamespace(_snapshot=None, _source=None, _compiled_scene=None)
        self._advanced_live_inflight_key = ""
        timer = SimpleNamespace(stop=lambda: None)
        self._visual_update_timer = timer
        self._initial_preview_timer = timer

    def _advanced_preview_size(self):
        return 320, 180


def _preview(monkeypatch, cue_count):
    QApplication.instance() or QApplication([])
    built = []

    def build(project, cue_id, **_kwargs):
        built.append(cue_id)
        return _Snapshot(cue_id)
    monkeypatch.setattr(module, "build_visual_cue_snapshot", build)
    monkeypatch.setattr(module.CueTimingPreview, "present", lambda self: None)
    preview = module.CueTimingPreview(_Page(cue_count))
    return preview, built


def test_press_builds_snapshots_only_for_prepared_cues(monkeypatch):
    preview, built = _preview(monkeypatch, 300)
    entry = (_Pixmap(), _Snapshot("c5"), None)
    preview._cache[entry[1].stable_hash()] = entry
    preview.start({f"c{i}": object() for i in range(300)})
    assert built == ["c5"]
    assert preview.frames == {"c5": entry}


def test_stale_prepared_raster_is_not_used(monkeypatch):
    preview, built = _preview(monkeypatch, 3)
    preview._cache["c1:old"] = (_Pixmap(), _Snapshot("c1", "old"), None)
    preview.start({"c0": object(), "c1": object()})
    assert built == ["c1"]
    assert preview.frames == {}


def test_release_drops_rasters_and_fences_late_warm_results(monkeypatch):
    preview, _built = _preview(monkeypatch, 3)
    entry = (_Pixmap(), _Snapshot("c1"), None)
    preview._cache[entry[1].stable_hash()] = entry
    preview._cache_bytes = 4000
    generation = preview._warm_generation
    preview.release()
    assert preview._cache == {} and preview._cache_bytes == 0
    preview._ready(generation, "c2", (object(), None), _Snapshot("c2"))
    assert preview._cache == {}


def test_hidden_page_does_not_prepare_or_resume_warm_work(monkeypatch):
    preview,built=_preview(monkeypatch,3)
    page=preview.page;page._close_requested=False;page.isVisible=lambda:False
    preview.request_warm();assert not preview._warm_timer.isActive()
    preview._warm_ids=['c1'];preview._warm_next()
    assert not built and preview._warm_ids==[]


def test_scrolling_postpones_preparation_then_uses_the_current_selection(monkeypatch):
    preview, built = _preview(monkeypatch, 3)
    page = preview.page
    page._close_requested = False
    page.cue_table = SimpleNamespace(_last_scroll_at=module.perf_counter())
    page.timeline._timeline_cue_by_id = {c.id: c for c in page.project.cues}
    page.timeline._cues_intersecting = lambda *args: []
    page.timeline.selected_ids = set()
    page.selected_cue_id = 'c0'
    preview._warm_ids = ['c0']
    preview._warm_next()
    assert not built and preview._warm_timer.isActive()
    preview._warm_timer.stop()
    page.selected_cue_id = 'c1'
    page.cue_table._last_scroll_at -= 1
    preview._cache["c1:v1"] = (_Pixmap(), _Snapshot("c1"), None)
    preview._warm()
    assert built == ['c1']
    preview.release()
    generation=preview._warm_generation
    preview.suspend_warm()
    assert preview._warm_generation==generation+1
    preview._ready(generation, "c2", (object(), None), _Snapshot("c2"))
    assert preview._cache == {}


def test_borrowed_export_canvas_is_not_warmed_as_a_studio_preview(monkeypatch):
    preview,built=_preview(monkeypatch,3)
    page=preview.page;page._close_requested=False;page.export_workspace=object()
    preview.request_warm();assert not preview._warm_timer.isActive()
    preview._warm_ids=['c1'];preview._warm_next()
    assert not built and preview._warm_ids==[]


def test_typing_replaces_pending_neighbours_without_rebuilding_their_styles(monkeypatch):
    preview, built = _preview(monkeypatch, 3)
    page = preview.page
    page._close_requested = False
    page.timeline._timeline_cue_by_id = {c.id: c for c in page.project.cues}
    page.timeline._cues_intersecting = lambda *args: []
    page.timeline.selected_ids = set()
    page.selected_cue_id = 'c0'
    preview._warm_ids = ['c0']
    page._last_editor_input = module.perf_counter()
    preview._warm_next()
    preview._warm()
    assert not built and preview._warm_timer.isActive()
    preview._warm_timer.stop()
    page.selected_cue_id = 'c1'
    page._last_editor_input -= 1.
    preview._cache["c1:v1"] = (_Pixmap(), _Snapshot("c1"), None)
    preview._warm()
    assert built == ['c1']
    preview.release()
