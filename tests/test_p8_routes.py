"""Synthetic split on the actual Studio writer and an offscreen Qt model."""
import os
from copy import deepcopy
from types import SimpleNamespace as NS

import pytest
from PySide6.QtCore import Qt, QItemSelectionModel, QPersistentModelIndex, QObject, Signal
from PySide6.QtWidgets import QApplication, QWidget, QLabel, QTableView

from scripts.verify_document_matched import fixture
from twobyteasr.projects.document_read import read_cues, read_fields
from twobyteasr.projects.save_ownership import own_loaded_project, bind_studio_reader
from twobyteasr.projects.studio_project import SubtitleProject, save_project_revision, load_project
from twobyteasr.projects.unified_document import bind, release
from twobyteasr.studio.history_drawer_ui import HistoryStack
from twobyteasr.studio.published_caption_edit import install_table_root
from twobyteasr.studio.studio_cue_table import CueTableModel
from twobyteasr.timeline.caption_revision import current, editable
from twobyteasr.timeline.studio_commands import split_cue_command
from twobyteasr.timeline.studio_timing import CueSelectionModel, describe_split
from twobyteasr.projects.studio_session import StudioSession
from twobyteasr.studio.studio_cue_controller import StudioCueController
from twobyteasr.studio import unified_caption_lock
from twobyteasr.projects.studio_runtime_state import state_for


class Track(QObject):
    subtitle_lock_changed = Signal()
    edit_blocked = Signal(str)
    playhead_ms = 1500
    snap_enabled = True

    def set_subtitle_layer(self, layer):
        self.active_subtitle_layer = layer

    def set_selection_scope(self, scope):
        self.scope = scope

    def update(self):
        pass


def make_project(name="first", variant="overlap"):
    data = fixture("synthetic.mp4", 2, 3)
    data["project_id"] = name
    if name == "second":
        data["media"]["display_name"] = "other"
    instances = {}
    evidence = {}
    times = {"overlap": (1200, 1600, 2100), "later": (1700, 1800, 2100),
             "tie": (1000, 1350, 1750)}
    for row, (key, text, lo, mid, hi) in zip(data["cues"], [
            ("b", "丙丁", *times[variant]), ("a", "甲乙" if name == "first" else "天地", 1000, 1500, 2000)]):
        words = [dict(text=c, start_ms=start, end_ms=end, char_start=i, char_end=i+1,
                      evidence_ref=key) for i, (c, start, end) in enumerate(
                          [(text[0], lo, mid), (text[1], mid, hi)])]
        row.update(id=key, text=text, original_text=text, start_ms=lo, end_ms=hi,
                   evidence_refs=[key])
        evidence[key] = dict(text=text, start_ms=lo, end_ms=hi, words=words)
        instances[key] = dict(source_cue_id=key, text=text, words=words,
                              word_alignment="exact_token_text", word_base_interval=[lo, hi],
                              word_base_words=words, word_base_alignment="exact_token_text",
                              word_clock_offset_ms=0, evidence_clock_offset_ms=0)
    data["asr_evidence"] = evidence
    data["studio_state"]["caption_timeline"] = dict(version=1, instances=instances)
    data["generation_metadata"] = {"translations": {"a": "red fox", "b": "blue jay"}}
    p = SubtitleProject.from_dict(data)
    own_loaded_project(p)
    bind_studio_reader(p)
    return p


@pytest.mark.parametrize("variant", ["overlap", "later", "tie"])
@pytest.mark.parametrize("filtered", [False, True])
def test_route(tmp_path, monkeypatch, variant, filtered):
    if not os.getenv("TWOBYTE_UNIFIED_HOME") or not os.getenv("TWOBYTE_DOCUMENT_EXE"):
        pytest.skip("requires unified_sandbox and real release Worker")
    monkeypatch.setenv("TWOBYTE_SUBTITLE_INDEX", "0")
    monkeypatch.setenv("TWOBYTE_UNIFIED_STUDIO", "1")
    monkeypatch.setenv("TWOBYTE_LIST_QUERY", "1")
    app = QApplication.instance() or QApplication([])
    p = make_project(variant=variant)
    page = QWidget()
    page.project = p
    page.timeline = Track(page)
    page.timeline.project, page.timeline._fx_page = p, page
    page.timeline.locked_speakers = set()
    page.timeline.selected_segment_ids = set()
    page.timeline.selected_audio_clip_ids = set()
    page.save_state = QLabel(page)
    page._schedule_autosave = lambda: None
    traces = []
    page._studio_trace = lambda *args, **kwargs: traces.append((args, kwargs))
    stack = page.undo_stack = HistoryStack(page)
    unified_caption_lock.install(page)
    core = bind(p)
    worker = core.client
    assert worker.proc.poll() is None
    edits = []
    request = worker.request
    queries = []

    def record(op, **kw):
        answer = request(op, **kw)
        if op in ("studio_edit", "studio_checkout"):
            edits.append((op, worker.revision, kw.get("parent"), kw.get("target")))
            print("RPC", edits[-1])
        if op == "studio_list_query":
            queries.append((kw["text"], answer["verify"]))
        return answer

    monkeypatch.setattr(worker, "request", record)
    model = CueTableModel(p)
    model.set_text_layer("bilingual", explicit=True)
    for term in ("fox", "fox", "red fox"):
        model.set_query(term)
        assert model.rowCount() == 1 and model.record_at(0).id == "a"
        model.set_query("")
    assert queries and queries[0][0] == "fox"
    print("queries", queries)
    if filtered:
        model.set_query("@S00")
        assert model.rowCount() == 2
    page.cue_model = model
    page.cue_table = QTableView(page)
    page.cue_table.setModel(model)
    page.selection_model = CueSelectionModel()
    selection = page.cue_table.selectionModel()
    selected = model.index(model.row_for_cue_id("b"), 0)
    selection.setCurrentIndex(selected, QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows)
    keep = QPersistentModelIndex(selected)

    failures, seen = [], []

    def observe(*args):
        keys = [model.record_at(i).id for i in range(model.rowCount())]
        back = [model.row_for_cue_id(key) for key in keys]
        seen.append(keys)
        print("notify", keys, back)
        if any(key not in model._cue_row_lookup for key in keys):
            failures.append(("membership", keys))
        if back != list(range(len(keys))):
            failures.append((keys, back))
    created = []

    def on_insert(parent, first, last):
        observe()
        created.append(QPersistentModelIndex(model.index(first, 0)))

    model.rowsInserted.connect(on_insert)
    model.rowsRemoved.connect(observe)
    model.layoutChanged.connect(observe)

    def check():
        s = worker.request("studio_snapshot")
        ordered = sorted(s["cues"], key=lambda r: (r["start_ms"], r["end_ms"], r["id"]))
        ids = [r["id"] for r in s["cues"]]
        visible = [model.record_at(i).id for i in range(model.rowCount())]
        print("check", core.head, ids, visible, keep.data(Qt.UserRole), s["generation_metadata"].get("translations"))
        assert [r.id for r in read_cues(p)] == ids
        for i, row in enumerate(ordered):
            shown = model.record_at(i)
            assert (shown.text, shown.start_ms, shown.end_ms) == (
                row["text"], row["start_ms"], row["end_ms"])
        assert visible == [r["id"] for r in ordered]
        assert keep.data(Qt.UserRole) == "b"
        assert model.row_for_cue_id("b") == keep.row()
        if len(ids) == 3:
            assert created[-1].data(Qt.UserRole) == ids[-1]
        elif created:
            assert not created[-1].isValid()
        plan = worker.request("playback", at=1500)
        assert plan["revision"] == worker.revision
        assert {r["id"] for r in plan["cue"]} == {
            r["id"] for r in ordered if r["start_ms"] <= 1500 < r["end_ms"]}
        assert [i.data(Qt.UserRole) for i in selection.selectedRows()] == ["b"]
        for key in ids:
            words = s['studio_state']['caption_timeline']['instances'][key]['words']
            assert current(p).row_state(key)[0]['words'] == words
            print("clock", key, [(w['text'], w['start_ms'], w['end_ms']) for w in words])
        assert dict(read_fields(p, "generation_metadata")["translations"]) == s["generation_metadata"]["translations"]
        return s
    try:
        original = check()
        assert not worker.request('studio_indexes')['enabled']
        initial_head = core.head
        assert worker.revision == 0
        cue = editable(current(p).tree.get_by_id("a"))
        preview = describe_split(cue, 1500, project=p)
        print("preview", preview)
        assert preview.measured
        assert (preview.left_text, preview.right_text, preview.split_ms) == ("甲", "乙", 1500)
        session = StudioSession(project=p, undo_stack=stack, runtime=state_for(p))
        session._cue_lookup = session.runtime.read_by_id
        controller = StudioCueController(page, session)
        monkeypatch.setattr(StudioCueController, "_request_style_selection", lambda *args: None)
        controller.table_selection_changed()
        assert session.selected_cue_id == session.runtime.selected_cue_id == "b"
        assert page.selection_model.selected_ids == ["b"]
        assert worker.revision == 0 and stack.index() == 0

        def publish():
            assert install_table_root(model, current(p))
        monkeypatch.setattr(StudioCueController, "model_changed", lambda self: publish())
        controller.split_at("a", 1500, require_measured=True)
        assert stack.index() == 1
        print("command", type(stack.command(0)).__name__, stack.command(0).kinds)
        assert stack.command(0).kinds[0].__name__ == "CaptionSplitCommand"
        split_head = core.head
        assert len(traces) == 1 and traces[0][0] == ("RazorTiming",)
        for action in (None, stack.undo, stack.redo):
            if action:
                action()
            root = current(p)
            print("projection", type(root).__name__, getattr(root, "split_ids", None),
                  getattr(root, "native_inserted", None), getattr(root, "native_removed", None))
            publish()
            s = check()
            assert s["asr_evidence"] == original["asr_evidence"]
            if action is None:
                first_split = s
            elif action == stack.undo:
                assert s == original
            else:
                assert s == first_split
        assert len(created) == 2 and seen
        assert not failures
        assert edits == [("studio_edit", 1, initial_head, split_head),
                         ("studio_checkout", 2, split_head, initial_head),
                         ("studio_checkout", 3, initial_head, split_head)]
        assert worker.revision == 3 and core.head == split_head
        split = s
        child = s["cues"][2]["id"]
        assert [(c["text"], c["start_ms"], c["end_ms"]) for c in s["cues"][1:]] == [
            ("甲", 1000, 1500), ("乙", 1500, 2000)]
        assert s["generation_metadata"]["translations"] == {"a": "red", child: "fox", "b": "blue jay"}
        for key, part in [("a", 0), (child, 1)]:
            word, = s['studio_state']['caption_timeline']['instances'][key]['words']
            expected = original["asr_evidence"]["a"]["words"][part]
            for field in ("text", "start_ms", "end_ms", "evidence_ref"):
                assert word[field] == expected[field]
        path, _ = save_project_revision(core.pin(vars(p)["_formal_owner"].pin(p)),
                                        tmp_path/"split.2byteproj", compact=True)
        other = make_project("second")
        other_core = bind(other)
        try:
            model.set_project(other)
            assert not keep.isValid() and not selection.selectedRows()
            assert model.record_at(0).text == "天地"
            saved = other_core.client.request("studio_snapshot")
            point = original["asr_evidence"]["b"]["words"][1]["start_ms"]
            stale = split_cue_command(p, "b", point, "丙", "丁")
            page.project = other
            with pytest.raises(ValueError):
                stack.push(stale)
            assert other_core.client.request("studio_snapshot") == saved
            assert other_core.client.revision == 0 and worker.revision == 3
        finally:
            release(other)
        release(p)
        page.project = p = load_project(path, apply_annotations=False)
        bind_studio_reader(p)
        core = bind(p)
        worker = core.client
        page.timeline.project = p
        page.undo_stack = stack = HistoryStack(page)
        unified_caption_lock.install(page)
        model.set_project(p)
        assert core.head == split_head
        print("reopened", core.head, worker.revision)
        assert worker.revision == 0
        assert [model.record_at(i).id for i in range(model.rowCount())] == [
            r["id"] for r in sorted(split["cues"], key=lambda x:(x["start_ms"], x["end_ms"], x["id"]))]
        reopened = worker.request("studio_snapshot")
        restored = deepcopy(reopened["generation_metadata"])
        for item in restored["translation_records"]["records"].values():
            assert item.pop("source_context_basis") == "first_observed_project_revision"
            assert item.pop("source_context_cues") == 3
            assert item.pop("source_context_identity") and item.pop("source_neighbours")
        assert restored == split["generation_metadata"]
        for field in ("cues", "asr_evidence"):
            assert reopened[field] == split[field]
        for key in ("a", "b", child):
            initial_words = split["studio_state"]["caption_timeline"]["instances"][key]["words"]
            assert reopened["studio_state"]["caption_timeline"]["instances"][key]["words"] == initial_words
            assert current(p).row_state(key)[0]["words"] == initial_words
        assert stack.checkout(initial_head)
        assert worker.revision == 1 and core.head == initial_head
        publish()
        original_order = ["b", "a"] if variant == "tie" else ["a", "b"]
        assert [model.record_at(i).id for i in range(model.rowCount())] == original_order
        assert worker.request("studio_snapshot")["cues"] == original["cues"]
        assert worker.request("studio_snapshot")["asr_evidence"] == original["asr_evidence"]
        assert worker.request("studio_snapshot")["generation_metadata"]["translations"] == {"a": "red fox", "b": "blue jay"}
        for key in ("a", "b"):
            assert current(p).row_state(key)[0]["words"] == original["asr_evidence"][key]["words"]
        # toggle receives the current state, not the requested state.
        unified_caption_lock.toggle(page.timeline, {"S00"}, locked=False)
        print("lock", worker.revision, core.head, stack.index(), page.timeline.locked_speakers)
        assert page.timeline.locked_speakers == {"S00"}
        locked = worker.request("studio_snapshot")
        assert locked["studio_state"]["locked_speakers"] == ["S00"]
        stamp = worker.revision, core.head, stack.index()
        controller = StudioCueController(page, StudioSession(project=p, undo_stack=stack, runtime=state_for(p)))
        traces.clear()
        controller.split_at("a", 1500, require_measured=True)
        assert (worker.revision, core.head, stack.index()) == stamp
        assert worker.request("studio_snapshot") == locked
        print("locked", stamp, page.save_state.text(), traces)
        assert not traces
        message = page.save_state.text()
        assert message
        page.save_state.clear()
        controller.commit_text_split("a", NS(split_ms=1500, left_text="甲", right_text="乙",
                                               position=1, kind="cut"))
        assert page.save_state.text() == message and not traces
        assert (worker.revision, core.head, stack.index()) == stamp
        assert worker.request("studio_snapshot") == locked
        # Confirm the writer rejects a bypass of the UI preflight as well.
        with pytest.raises(RuntimeError, match="locked"):
            worker.request("studio_edit", parent=core.head, target="refused",
                           delta=[[["cues", 1, "text"], ["甲乙"], ["X"]]])
        assert worker.revision == stamp[0] and worker.request("studio_snapshot") == locked
        stack.undo()
        assert not page.timeline.locked_speakers
        assert worker.revision == stamp[0]+1
        stack.redo()
        assert page.timeline.locked_speakers == {"S00"}
        assert worker.revision == stamp[0]+2
        assert not failures
        assert not page.isVisible() and app is QApplication.instance()
    finally:
        release(p)
        page.close()


@pytest.mark.parametrize("text_choice", [False, True])
def test_locked_split_never_reports_a_success(monkeypatch, text_choice):
    if not os.getenv("TWOBYTE_UNIFIED_HOME") or not os.getenv("TWOBYTE_DOCUMENT_EXE"):
        pytest.skip("requires unified_sandbox and real release Worker")
    monkeypatch.setenv("TWOBYTE_UNIFIED_STUDIO", "1")
    app = QApplication.instance() or QApplication([])
    page = QWidget()
    p = page.project = make_project()
    page.timeline = Track(page)
    page.timeline.project, page.timeline._fx_page = p, page
    page.timeline.locked_speakers = set()
    page.save_state = QLabel(page)
    page._schedule_autosave = lambda: None
    stack = page.undo_stack = HistoryStack(page)
    unified_caption_lock.install(page)
    core = bind(p)
    calls = []
    page._studio_trace = lambda *args, **kwargs: calls.append(args)
    try:
        controller = StudioCueController(page, StudioSession(project=p, undo_stack=stack, runtime=state_for(p)))
        unified_caption_lock.toggle(page.timeline, {"S00"}, locked=False)
        assert page.timeline.locked_speakers == {"S00"}
        before = core.client.request("studio_snapshot")
        assert before["studio_state"]["locked_speakers"] == ["S00"]
        identity = core.head, core.client.revision, stack.index()
        if text_choice:
            controller.commit_text_split("a", NS(split_ms=1500, left_text="甲", right_text="乙",
                                                  position=1, kind="cut"))
        else:
            controller.split_at("a", 1500, require_measured=True)
        print("locked split", text_choice, identity, page.save_state.text(), calls)
        assert identity == (core.head, core.client.revision, stack.index())
        assert core.client.request("studio_snapshot") == before
        assert not calls
        assert page.save_state.text()
        assert app is QApplication.instance()
    finally:
        release(p)
        page.close()


def test_multiple_rows_and_permutation_have_consistent_temporary_indexes():
    """Observe even the transition tables, before reading a single staged slot."""
    from twobyteasr.projects.studio_project import StudioCue
    from twobyteasr.projects.studio_revisions import RenderCueDTO
    from twobyteasr.timeline.caption_interval_tree import CaptionTree

    app = QApplication.instance() or QApplication([])
    model = CueTableModel(make_project())
    def root(keys):
        return NS(tree=CaptionTree.capture(
            RenderCueDTO.capture(StudioCue(key, i*100, i*100+70, "synthetic"))
            for i, key in enumerate(keys)), parent=None)
    before, after = root("abcd"), root("ydbaxzc")
    assert install_table_root(model, before, initial=True)
    kept = QPersistentModelIndex(model.index(1, 0))
    seen = []
    def observe(*args):
        count = model.rowCount()
        rows = [model.record_at(i).id for i in range(count)]
        seen.append((rows, [model.row_for_cue_id(k) for k in rows],
                     list(model._cue_row_lookup), model.row_for_cue_id("absent")))
    model.rowsInserted.connect(observe)
    model.layoutChanged.connect(observe)
    model.rowsRemoved.connect(observe)
    assert install_table_root(model, after)
    assert kept.row() == 2 and kept.data(Qt.UserRole) == "b"
    assert install_table_root(model, before)
    assert kept.row() == 1 and kept.data(Qt.UserRole) == "b"
    assert len(seen) == 4
    for rows, ranks, keys, missing in seen:
        assert len(set(rows)) == len(rows)
        assert rows == keys and ranks == list(range(len(rows))) and missing == -1
    assert app is QApplication.instance()
