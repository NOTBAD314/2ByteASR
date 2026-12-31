"""Document Core receipts should not republish or thaw an entire Qt model."""
from types import SimpleNamespace

from PySide6.QtCore import QPersistentModelIndex, Qt
from PySide6.QtWidgets import QApplication

from scripts.verify_document_matched import fixture
from twobyteasr.projects.save_ownership import bind_studio_reader, own_loaded_project
from twobyteasr.projects.studio_project import SubtitleProject
from twobyteasr.studio import published_caption_edit as publication
from twobyteasr.studio.studio_cue_table import CueTableModel
from twobyteasr.studio.timeline_media_lanes import _visible_effects
from twobyteasr.timeline import native_intervals
from twobyteasr.timeline.caption_revision import current
from twobyteasr.timeline.native_projection import _caption_view

APP = QApplication.instance() or QApplication([])


def test_ripple_and_undo_keep_indexes_and_do_not_materialize_rows(monkeypatch):
    monkeypatch.setenv("TWOBYTE_UNIFIED_STUDIO", "1")
    project = SubtitleProject.from_dict(fixture("missing.mp4", 10000, 100))
    own_loaded_project(project)
    bind_studio_reader(project)
    model = CueTableModel(project)
    base = current(project)
    assert model._view_cues.tree is base.tree
    kept = QPersistentModelIndex(model.index(9999, 3))
    gone = QPersistentModelIndex(model.index(4, 3))
    changes = []
    model.modelReset.connect(lambda: changes.append("reset"))
    model.layoutChanged.connect(lambda *_: changes.append("layout"))
    model.rowsInserted.connect(lambda _, a, b: changes.append(("insert", a, b)))
    model.rowsRemoved.connect(lambda _, a, b: changes.append(("remove", a, b)))
    model.dataChanged.connect(lambda a, b, *_: changes.append(("changed", a.row(), b.row())))
    row = base.tree.at_rank(4)
    old = dict(row.to_dict(), _track=row.speaker_id, _receipt=base.row_state(row.id)[0])
    width = base.tree.at_rank(5).start_ms - row.start_ms
    pivot = row.start_ms + width
    view = SimpleNamespace(project=project, _native_caption=object())
    monkeypatch.setenv("TWOBYTE_TIMELINE_DLL", "unused")

    def no_full_pass(*args):
        raise AssertionError("unnecessary caption materialization")

    monkeypatch.setattr(type(base.tree), "__iter__", no_full_pass)
    monkeypatch.setattr(publication, "editable", no_full_pass)
    monkeypatch.setattr(native_intervals.RustTimeline, "from_env", no_full_pass)
    root = base
    for reverse in (False, True, False):
        prior = root
        direction = (row.start_ms, width) if reverse else (pivot, -width)
        patch = (None, old) if reverse else (old, None)
        root, _ = _caption_view(prior, {row.id: patch}, direction)
        native_intervals.publish(view, root.tree, prior.tree)
        assert view._native_caption is None
        assert publication.install_table_root(model, root)
        assert not gone.isValid() and kept.isValid() and kept.data(Qt.UserRole) == "c9999"
        assert kept.row() == (9999 if reverse else 9998)
        assert changes == [("insert" if reverse else "remove", 4, 4),
                           ("changed", 5 if reverse else 4, kept.row())]
        changes.clear()
        for n in range(0, model.rowCount(), 127):
            assert model.index(n, 1).data()
            assert model.index(n, 3).data() == f"Line {n if reverse or n < 4 else n + 1}"
        assert len(model._view_cues.pages) <= 8
        assert model.record_at(4).start_ms == row.start_ms
        assert next(root.tree.query_range(row.start_ms, row.start_ms + 1)).id == ("c4" if reverse else "c5")


def test_no_structural_notification_for_uniform_shift(monkeypatch):
    monkeypatch.setenv("TWOBYTE_UNIFIED_STUDIO", "1")
    project = SubtitleProject.from_dict(fixture("missing.mp4", 50, 3))
    own_loaded_project(project)
    bind_studio_reader(project)
    model = CueTableModel(project)
    original = current(project)
    shifted, _ = _caption_view(original, {}, (2000, -2000))
    notifications = []
    model.layoutChanged.connect(lambda *_: notifications.append("layout"))
    model.dataChanged.connect(lambda a, b, *_: notifications.append((a.row(), b.row())))
    assert publication.install_table_root(model, shifted)
    assert model.record_at(0).start_ms == 58000
    assert notifications == [(0, 49)]
    assert publication._native_ripple_row(shifted.tree, shifted) is None


def test_primary_effects_follow_visible_clip_ids_even_on_a_drag():
    class IndexedOnly(list):
        def __iter__(self):
            raise AssertionError("offscreen effects visited")

    clips = IndexedOnly(SimpleNamespace(id=str(i), timeline_in_ms=i * 20,
                                       timeline_out_ms=i * 20 + 19, effects={"test": i})
                        for i in range(5000))
    assert _visible_effects(clips, clips[3333:3335]) == {"3333": {"test": 3333}, "3334": {"test": 3334}}
    moved = SimpleNamespace(id="3334", timeline_in_ms=0, timeline_out_ms=19)
    assert _visible_effects(clips[:], [moved])["3334"] == {"test": 3334}
