"""Search projection regressions on published, immutable caption trees."""
from dataclasses import replace
from types import SimpleNamespace as NS
from weakref import ref

import pytest
from PySide6.QtCore import QPersistentModelIndex
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import StudioCue
from twobyteasr.projects.studio_revisions import RenderCueDTO
from twobyteasr.studio import caption_list_provider as provider
from twobyteasr.studio.published_caption_edit import TableRows, install_table_root
from twobyteasr.studio.studio_cue_table import CueTableModel
from twobyteasr.timeline.caption_interval_tree import CaptionTree


def revision(words, parent=None, changed=()):
    rows = [RenderCueDTO.capture(StudioCue(str(i), i*100, i*100+80, word))
            for i, word in enumerate(words)]
    return NS(tree=CaptionTree.capture(rows), parent=parent, splice_ids=frozenset(changed))


@pytest.fixture
def model(monkeypatch):
    app = QApplication.instance() or QApplication([])
    root = revision(["yes", "no", "third"])
    m = CueTableModel()
    m.project = NS(_caption_revision=root)
    m.matches_query = lambda row: "yes" in row.text
    monkeypatch.setenv("TWOBYTE_LIST_QUERY", "1")
    monkeypatch.setattr(provider, "published_root", lambda project: project._caption_revision)
    monkeypatch.setattr(provider, "_scan", lambda *_: None)
    m.set_query("yes")
    assert m.rowCount() == 1 and m.record_at(0).id == "0"
    yield m
    assert app is QApplication.instance()


def test_skipped_edit_then_same_rank_notification_requires_new_membership(model):
    previous = model.project._caption_revision
    skipped = revision(["no", "yes", "third"], previous, {"0", "1"})
    now = revision(["no", "yes", "third edited"], skipped, {"2"})
    old = QPersistentModelIndex(model.index(0, 3))
    for new, want in [(now, "1"), (previous, "0"), (now, "1")]:
        model.project._caption_revision = new
        assert install_table_root(model, new, ids={"2"})
        assert [model.record_at(i).id for i in range(model.rowCount())] == [want]
        assert model.row_for_cue_id(want) == 0
        assert not old.isValid()


def test_adjacent_notification_must_cover_changed_ids(model):
    before = model.project._caption_revision
    now = revision(["no", "yes", "third edited"], before, {"0", "1", "2"})
    model.project._caption_revision = now
    assert install_table_root(model, now, ids={"2"})
    assert model.rowCount() == 1 and model.record_at(0).id == "1"


def test_late_root_after_project_switch_cannot_replace_same_ids(model):
    retired = model.project._caption_revision
    current = revision(["no", "yes", "third"])
    model.project = NS(_caption_revision=current)
    model.set_query("yes")
    assert model.record_at(0).id == "1"
    assert not install_table_root(model, retired, ids={"0", "1"})
    assert model.record_at(0).id == "1" and model._filtered_root.root is current


def test_clear_drops_retired_search_pages_but_preserves_normal_pages(model):
    old = model.project._caption_revision
    updated = revision(["yes edited", "no", "third"], old, {"0"})
    model.project._caption_revision = updated
    assert install_table_root(model, updated, ids={"0"})
    page = ref(model._view_cues)
    mask = ref(model._filtered_root.tree)
    model.set_query("")
    assert model._filtered_root is None and model._view_cues.tree is updated.tree
    assert page() is None and mask() is None
    unfiltered = model._view_cues
    model.set_query("yes")
    model.set_query("")
    assert model._view_cues is unfiltered


def test_adjacent_field_patch_must_not_rescan_unchanged_rows(model, monkeypatch):
    before = model.project._caption_revision
    updated = revision(["yes again", "no", "third"], before, {"0"})
    model.project._caption_revision = updated
    monkeypatch.setattr(provider, "_local_mask", lambda *_: pytest.fail("unexpected full scan"))
    assert install_table_root(model, updated, ids={"0"})
    assert model.record_at(0).text == "yes again"
    model.project._caption_revision = before
    assert install_table_root(model, before, ids={"0"})
    assert model.record_at(0).text == "yes"


@pytest.mark.parametrize("bits", [(1 << 1000)-1, ((1 << 27)-1) << 248, (1 << 999) | (1 << 4)],
                         ids=["dense", "boundary", "sparse"])
def test_rank_page_uses_one_lookup_per_run_and_preserves_ties(bits, monkeypatch):
    monkeypatch.setenv("TWOBYTE_QUERY_RUNS", "1")
    rows = [StudioCue(str(i), i//5*100, i//5*100+(150 if i%7 else 200),
                      "yes", "a" if i%2 else "b") for i in range(1000)]
    expected = sorted(rows, key=lambda r: (r.start_ms, r.end_ms, r.id))
    hits = [row.id for i, row in enumerate(expected) if bits & (1 << i)]
    tree = CaptionTree.capture(reversed(rows))
    mask = provider.RankMask(tree, bits)
    calls = []
    original = CaptionTree.at_rank

    def count(self, i):
        calls.append(i)
        return original(self, i)
    monkeypatch.setattr(CaptionTree, "at_rank", count)
    page = TableRows(mask)
    assert [page.record(i).id for i in range(len(hits))] == hits
    assert len(calls) <= max(2, (len(hits)+23)//24)
    assert len(page.pages) <= 8



@pytest.mark.parametrize("query", ["yes", ""])
def test_same_bits_reordered_source_remaps_persistent_hits(model, query):
    # Membership by rank is 011 on both sides. IDs exchange their ranks
    # while an unrelated row is the only field in the newest notification.
    start = revision(["yes zero", "yes one", "third"])
    model.project._caption_revision = start
    model.set_query(query)
    kept = QPersistentModelIndex(model.index(0, 3))
    swapped = [RenderCueDTO.capture(StudioCue(key, i*100, i*100+80, word))
               for i, (key, word) in enumerate([("1", "yes one"), ("0", "yes zero"), ("2", "last")])]
    now = NS(tree=CaptionTree.capture(swapped), parent=None)
    model.project._caption_revision = now
    assert install_table_root(model, now, ids={"2"})
    assert model.record_at(0).id == "1"
    assert kept.isValid() and kept.row() == 1 and model.record_at(kept.row()).id == "0"


def test_suspended_filter_cannot_publish_after_reentrant_predicate(model):
    before = model.project._caption_revision
    now = revision(["no", "no", "third"], before, {"0"})
    model.project._caption_revision = now
    def change_search(_row):
        model.set_query("")
        return True
    model.matches_query = change_search
    assert not install_table_root(model, now, ids={"0"})
    assert not model.query and model._filtered_root is None
    assert model._view_cues.tree is now.tree and model.rowCount() == 3


def test_cleared_list_rejects_late_filtered_root_for_another_project(model):
    old = model.project._caption_revision
    current = revision(["other", "yes", "third"])
    model.project = NS(_caption_revision=current)
    model.set_query("")
    assert not install_table_root(model, old, ids={"0"})
    assert model._view_cues.tree is current.tree and model.record_at(0).text == "other"


def test_sibling_typing_reuses_only_covered_fields(model, monkeypatch):
    parent = model.project._caption_revision
    first = revision(["yes!", "no", "third"], parent, {"0"})
    second = revision(["yes!!", "no", "third"], parent, {"0"})
    monkeypatch.setattr(provider, "_local_mask", lambda *_: pytest.fail("rescanned between keystrokes"))
    for root in (first, second, parent):
        model.project._caption_revision = root
        assert install_table_root(model, root, ids={"0"})
        assert model.record_at(0).text == root.tree.get_by_id("0").text


def test_sparse_gaps_and_ties_never_decode_an_unselected_run(monkeypatch):
    rows = [StudioCue(str(i), 100, 101+i%4, "word", str(i%3)) for i in range(620)]
    tree = CaptionTree.capture(rows)
    bits = sum(1 << i for i in (13, 14, 254, 255, 256, 523, 616, 617, 618, 619))
    mask = provider.RankMask(tree, bits)
    monkeypatch.setenv("TWOBYTE_QUERY_RUNS", "0")
    expected = [row.id for row in mask]
    monkeypatch.setenv("TWOBYTE_QUERY_RUNS", "1")
    for i in range(len(expected)+1):
        for size in (0, 1, 2, 3, 24):
            assert [r.id for r in mask.page_records(i, size)] == expected[i:i+size]


@pytest.mark.parametrize("indexed,custom,expected", [
    (None, None, 12), ("0", None, 12), ("1", "0", 12), ("1", None, 1), ("0", "1", 1)])
def test_rank_stream_switch_follows_existing_index_opt_in(monkeypatch, indexed, custom, expected):
    for key, value in (("TWOBYTE_SUBTITLE_INDEX", indexed), ("TWOBYTE_QUERY_RUNS", custom)):
        if value is None:
            monkeypatch.delenv(key, raising=False)
        else:
            monkeypatch.setenv(key, value)
    root = revision(["row"] * 12)
    mask = provider.RankMask(root.tree, (1 << 12)-1)
    actual = CaptionTree.at_rank
    calls = []
    def rank(tree, index):
        calls.append(index)
        return actual(tree, index)
    monkeypatch.setattr(CaptionTree, "at_rank", rank)
    assert [r.id for r in mask] == [str(i) for i in range(12)]
    assert len(calls) == expected


def test_unknown_metadata_shape_rechecks_all_results(model):
    before = model.project._caption_revision
    after = revision(["yes", "yes", "third"], before, {"2"})
    after.metadata_patch = object()
    model.project._caption_revision = after
    assert install_table_root(model, after, ids={"2"})
    assert [model.record_at(i).id for i in range(model.rowCount())] == ["0", "1"]


def test_stale_query_object_cannot_move_unrelated_pages(model):
    retired = model._filtered_root
    unrelated = revision(["no", "yes", "third"])
    model._view_cues = TableRows(provider.RankMask(unrelated.tree, 2))
    model.project._caption_revision = unrelated
    assert not install_table_root(model, unrelated, ids={"0", "1"})
    assert retired.root is not unrelated
    model.set_query("yes")
    assert model.record_at(0).id == "1"


def test_review_anchor_change_during_display_check_drops_the_partial_result(model):
    previous = model.project._caption_revision
    after = revision(["yes edited", "no", "third"], previous, {"0"})
    model.project._caption_revision = after
    def interrupted(_):
        model.review_anchor_id = "2"
        return True
    model.matches_query = interrupted
    assert not install_table_root(model, after, ids={"0"})
    assert model._filtered_root.root is previous


@pytest.mark.parametrize("retired", ["borrowed", "closed"])
def test_retired_project_does_not_accept_late_rows_after_clear(model, retired):
    model.set_query("")
    shown = model._view_cues
    late = revision(["retired", "late", "third"])
    if retired == "borrowed":
        # Once a caller borrows the complete list it becomes authoritative.
        model.project.cues = [StudioCue("0", 0, 80, "borrowed")]
    else:
        model.project = None
    assert not install_table_root(model, late, ids={"0", "1"})
    assert model._view_cues is shown


def test_missing_ancestor_after_clear_invalidates_displaced_selection(model):
    model.set_query("")
    old = QPersistentModelIndex(model.index(1, 3))
    seen = []
    model.dataChanged.connect(lambda a, b, *args: seen.append((a.row(), b.row())))
    updated = revision(["yes", "different", "third"])
    items = [replace(row, id="new") if row.id == "1" else row for row in updated.tree]
    now = NS(tree=CaptionTree.capture(items), parent=None)
    model.project._caption_revision = now
    assert install_table_root(model, now, ids={"2"})
    assert model.record_at(1).id == "new" and not old.isValid()
    assert seen == [(2, 2)]


def test_move_review_anchor_keeps_only_the_new_exception(model):
    assert model.rowCount() == 1
    for new, ids in [("1", ["0", "1"]), ("2", ["0", "2"]), ("", ["0"])]:
        model.move_review_anchor(new)
        assert [model.record_at(i).id for i in range(model.rowCount())] == ids
