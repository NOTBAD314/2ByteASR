"""Offline replay through Studio entry points, with a real document subprocess."""
from collections import Counter
from copy import deepcopy
import json
import os
from pathlib import Path

import pytest
from PySide6.QtCore import QItemSelectionModel
from PySide6.QtWidgets import QApplication, QLabel, QTableView, QWidget

from tests.test_p8_routes import make_project, Track
from twobyteasr.projects.document_read import read_cues
from twobyteasr.projects.save_ownership import bind_studio_reader, own_loaded_project
from twobyteasr.projects.studio_project import SubtitleProject, load_project, save_project_revision
from twobyteasr.projects.studio_runtime_state import state_for
from twobyteasr.projects.studio_save import capture_manual_save
from twobyteasr.studio.document_client import DocumentClient
from twobyteasr.projects.studio_session import StudioSession
from twobyteasr.projects.unified_document import bind, release, verify_export
from twobyteasr.studio import history_drawer_ui, unified_caption_lock
from twobyteasr.studio.published_caption_edit import install_table_root
from twobyteasr.studio.studio_cue_controller import StudioCueController
from twobyteasr.studio.studio_cue_table import CueTableModel
from twobyteasr.studio.studio_shortcut_actions import ripple_delete
from twobyteasr.studio.studio_video_flow import StudioVideoFlowMixin
from twobyteasr.timeline import studio_clip_edit, native_projection
from twobyteasr.timeline.studio_commands import split_cue_command
from twobyteasr.timeline.studio_edit_sequence import sequence_of
from twobyteasr.timeline.caption_interval_tree import CaptionTree
from twobyteasr.timeline.caption_revision import current
from twobyteasr.timeline.studio_selection import ClipSelection
from twobyteasr.timeline.studio_timing import CueSelectionModel


def source(name, count=1, locked=False):
    original = make_project(name)
    # Serialize the independent synthetic input before binding another worker.
    from twobyteasr.projects.save_ownership import access
    with access(original):
        raw = original.to_dict()
    raw["studio_state"]["manual_caption_text"] = {"b": "丙丁"}
    raw["audio_tracks"].append(dict(id="A2", name="BGM", clips=[
        dict(id=f"bed{i}", asset_id="src", timeline_in_ms=12000+i*6000,
             timeline_out_ms=18000+i*6000, source_in_ms=400, source_out_ms=6400, gain_db=-9.0)
        for i in range(count)]))
    raw["audio_tracks"][0]["locked"] = locked
    p = SubtitleProject.from_dict(raw)
    own_loaded_project(p)
    bind_studio_reader(p)
    return p


class Timeline(Track):
    selected_transition_id = selected_track_header = selected_gap = None
    selected_video_clip_id = selected_segment_id = ""
    selected_video_track_id = "V1"
    _unified_selection = True

    def __init__(self, page):
        super().__init__(page)
        self.project = page.project
        self._fx_page = page
        self.selection = ClipSelection()
        self.selected_segment_ids, self.selected_audio_clip_ids = set(), set()
        self.locked_speakers = set()

    def clip_selection(self):
        return deepcopy(self.selection)

    def _publish_clip_selection(self, value):
        self.selection = value

    def set_playhead(self, value):
        self.playhead_ms = value

    def refresh_media_graph(self):
        pass

    def drop_gone_clips(self, project):
        pass


class Desk(QWidget, StudioVideoFlowMixin):
    _manual_selection_hold = False
    selected_cue_id = ""

    def _editing_has_focus(self):
        return False

    def _sync_multitrack_preview_at(self, *args):
        pass

    def _seek(self, seconds):
        self.timeline.set_playhead(round(seconds*1000))

    def _studio_trace(self, *args, **kwargs):
        pass

    def _schedule_autosave(self):
        pass

    def connect_project(self, project):
        self.project = project
        self.timeline = Timeline(self)
        self.save_state = QLabel(self)
        self.undo_stack = history_drawer_ui.HistoryStack(self)
        unified_caption_lock.install(self)
        self.core = bind(project)
        assert Path(self.core.client.proc.args[0]).samefile(os.environ["TWOBYTE_DOCUMENT_EXE"])
        self.session = StudioSession(project=project, undo_stack=self.undo_stack, runtime=state_for(project))
        self.session._cue_lookup = self.session.runtime.read_by_id
        self.cue_model = CueTableModel(project)
        self.cue_table = QTableView(self)
        self.cue_table.setModel(self.cue_model)
        self.selection_model = CueSelectionModel()
        self.controller = StudioCueController(self, self.session)

    def publish(self):
        root = current(self.project)
        if root is None or not install_table_root(self.cue_model, root):
            self.cue_model.refresh()
        self.session._cue_lookup = self.session.runtime.read_by_id

    def snapshot(self):
        return self.core.client.request("studio_snapshot")

    def check(self):
        self.publish()
        doc = self.snapshot()
        fields = ("id", "text", "start_ms", "end_ms", "speaker_id")
        rows = lambda seq: [tuple(getattr(x, k) for k in fields) for x in seq]
        expected = [tuple(x[k] for k in fields) for x in doc["cues"]]
        assert rows(read_cues(self.project)) == expected
        assert rows(self.cue_model.record_at(i) for i in range(self.cue_model.rowCount())) == sorted(
            expected, key=lambda x:(x[2], x[3], x[0]))
        assert self.core.head == history_drawer_ui.journal(self.project)["head"]
        verify_export(self.project)
        return doc


@pytest.fixture
def desk(monkeypatch):
    if not os.environ.get("TWOBYTE_UNIFIED_HOME") or not os.environ.get("TWOBYTE_DOCUMENT_EXE"):
        pytest.skip("requires unified_sandbox and the document worker")
    app = QApplication.instance() or QApplication([])
    assert app.platformName() == "offscreen"
    monkeypatch.setenv("TWOBYTE_UNIFIED_STUDIO", "1")
    monkeypatch.delenv("TWOBYTE_SUBTITLE_INDEX", raising=False)
    page = Desk()
    page.connect_project(source("first"))
    monkeypatch.setattr(StudioCueController, "model_changed", lambda self:self.page.publish())
    monkeypatch.setattr(StudioCueController, "_request_style_selection", lambda *args:None)
    try:
        yield page
    finally:
        release(page.project)
        page.close()


def step(page, monkeypatch, action, call):
    core = page.core
    stack = page.undo_stack
    counters, log = Counter(), []
    before = (core.client.revision, stack.index())
    with monkeypatch.context() as m:
        def watch(module, name):
            fn = getattr(module, name)
            def traced(*args, **kwargs):
                counters[name] += 1
                if name == "_snapshot":
                    counters["media_input_rows"] += sum(len(t.clips) for t in
                        (*args[0].video_tracks, *args[0].audio_tracks))
                if name == "__iter__":
                    def visit(rows):
                        for row in rows:
                            counters["tree_rows_visited"] += 1
                            yield row
                    return visit(fn(*args, **kwargs))
                return fn(*args, **kwargs)
            m.setattr(module, name, traced)
        for fn in ("clip_edit_command", "_working_copy", "_snapshot", "_copy_clip", "_copy_media_snapshot"):
            watch(studio_clip_edit, fn)
        watch(history_drawer_ui, "_capture")
        watch(CaptionTree, "__iter__")
        request = DocumentClient.request

        def trace(client, op, **kw):
            assert client is core.client
            reply = request(client, op, **kw)
            log.append([op, kw.get("command", {}).get("op"), core.client.revision,
                        core.client.transport_stats["request_bytes"], core.client.transport_stats["response_bytes"]])
            return reply
        m.setattr(DocumentClient, "request", trace)
        note = core.note
        def observe(op, **kw):
            if op == "compatibility":
                counters["fallback:"+kw["reason"]] += 1
            return note(op, **kw)
        m.setattr(core, "note", observe)
        call()
    print("ROUTE", json.dumps([action, core.head, stack.index(), log, counters]), page.save_state.text())
    assert core.client.revision == before[0]+1
    assert stack.index() == before[1]+(-1 if action == "undo" else 1)
    return page.check(), log, counters


def record_io(monkeypatch, label, fn):
    requests = []
    request = DocumentClient.request

    def traced(client, op, **params):
        reply = request(client, op, **params)
        stats = client.transport_stats
        requests.append((op, client.revision, stats["request_bytes"], stats["response_bytes"]))
        return reply

    with monkeypatch.context() as patch:
        patch.setattr(DocumentClient, "request", traced)
        value = fn()
    print("IO", label, requests)
    if label == "save":
        assert [entry[0] for entry in requests] == ["studio_projection"]
    if label == "restore":
        assert "studio_restore" in [entry[0] for entry in requests]
    return value


def test_chain(desk, monkeypatch, tmp_path):
    page = desk
    baseline = page.check()
    assert not page.core.client.request("studio_indexes")["enabled"]
    assert [c["id"] for c in baseline["cues"]] == ["b", "a"]
    model = page.cue_model
    selection = page.cue_table.selectionModel()
    selection.setCurrentIndex(model.index(1, 0), QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows)
    record_io(monkeypatch, "select", page.controller.table_selection_changed)
    assert page.session.selected_cue_id == "b" and model.record_at(0).id == "a"
    assert page.core.client.revision == 0
    trace = {}

    def run(label, fn):
        doc, rpc, counters = step(page, monkeypatch, label, fn)
        trace[label] = rpc, counters
        assert doc["asr_evidence"] == baseline["asr_evidence"]
        assert doc["studio_state"]["manual_caption_text"]["b"] == "丙丁"
        return doc

    t = page.timeline
    page._manual_selection_hold = False
    t.playhead_ms = 2000
    cut = run("razor", lambda: page._commit_playhead_edit("split"))
    t.playhead_ms = 500
    q = run("Q", lambda: page._ripple_video_to_playhead("start"))
    t.playhead_ms = 5500
    w = run("W", lambda: page._ripple_video_to_playhead("end"))
    trimmed = run("drag", lambda: page._video_clip_trim_committed("V1", "v2", 5700, 97500))
    for doc in (cut, q, w, trimmed):
        assert doc["audio_tracks"][1] == baseline["audio_tracks"][1]
    check_pair(cut, "v0", (0, 2000, 0, 2000))
    check_pair(q, "v1", (3500, 7500, 4000, 8000))
    check_pair(w, "v1", (3500, 5500, 4000, 6000))
    check_pair(trimmed, "v2", (5700, 97500, 8200, 100000))
    t.selection = ClipSelection(video_ids={"v1"})
    deleted = run("range", lambda: ripple_delete(page))
    check_pair(deleted, "v2", (3700, 95500, 8200, 100000))
    bed = deepcopy(baseline["audio_tracks"][1])
    bed["clips"][0].update(timeline_in_ms=10000, timeline_out_ms=16000)
    assert deleted["audio_tracks"][1] == bed
    split = run("subtitle-split", lambda: page.controller.split_at("a", 1000, require_measured=True))
    child = next(x["id"] for x in split["cues"] if x["id"] not in ("a", "b"))
    for key, text, lo in (("a", "甲", 500), (child, "乙", 1000)):
        instance = split["studio_state"]["caption_timeline"]["instances"][key]
        word, = instance["words"]
        assert (word["text"], word["start_ms"], word["end_ms"], word["evidence_ref"]) == (text, lo, lo+500, "a")
        assert instance["evidence_clock_offset_ms"] == -500
    assert split["generation_metadata"]["translations"] == {"a": "red", child: "fox", "b": "blue jay"}
    merged = run("merge", lambda: page.controller.merge_pair("a", child))
    chain = [baseline, cut, q, w, trimmed, deleted, split, merged]
    assert [(c["text"], c["start_ms"], c["end_ms"]) for c in merged["cues"]] == [("甲乙", 500, 1500), ("丙丁", 700, 1600)]
    for expected in reversed(chain[:-1]):
        assert run("undo", page.undo_stack.undo) == expected
        assert trace["undo"][0][0][0] == "studio_checkout"
    for expected in chain[1:]:
        assert run("redo", page.undo_stack.redo) == expected
        assert trace["redo"][0][0][0] == "studio_checkout"
    head = page.core.head
    project = page.project

    def save():
        revision = capture_manual_save(page, project, 1)
        return save_project_revision(revision, tmp_path/"next.2byteproj", compact=True)

    path, _ = record_io(monkeypatch, "save", save)
    release(project)
    reopened = load_project(path, apply_annotations=False)
    bind_studio_reader(reopened)
    record_io(monkeypatch, "restore", lambda: page.connect_project(reopened))
    assert not page.core.unmatched
    if page.core.head != head:
        node = history_drawer_ui.journal(reopened)["nodes"][page.core.head]
        fields = {row[0][-1] for row in node["delta"]}
        print("TIDY", fields)
        assert fields <= {"source_context_basis", "source_context_cues", "source_context_identity", "source_neighbours"}
        assert node["parent"] == head
    restored = page.check()
    for key in ("cues", "asr_evidence", "video_tracks", "audio_tracks", "studio_state"):
        assert restored[key] == merged[key]
    if page.core.head != head:
        assert page.undo_stack.checkout(head)
    assert page.check() == dict(merged, updated_at=restored["updated_at"])
    next_doc = run("after-reopen", lambda: page._video_clip_trim_committed("V1", "v2", 3800, 95500))
    assert next_doc["asr_evidence"] == baseline["asr_evidence"]
    check_pair(next_doc, "v2", (3800, 95500, 8300, 100000))
    assert next_doc["audio_tracks"][1] == bed
    for action, op in [("razor", "split"), ("Q", "ripple"), ("W", "ripple"), ("range", "ripple"),
                       ("drag", "trim_start"), ("after-reopen", "trim_start")]:
        log, cost = trace[action]
        assert [x[:2] for x in log] == [["studio_native", op]]
        assert not cost["clip_edit_command"]
    for action in ("subtitle-split", "merge"):
        assert trace[action][0][0][0] == "studio_edit"


def check_pair(doc, key, expected):
    video, = [r for r in doc["video_tracks"][0]["clips"] if r["id"] == key]
    audio, = [r for r in doc["audio_tracks"][0]["clips"] if r["linked_video_clip_id"] == key]
    for row in (video, audio):
        assert tuple(row[k] for k in ("timeline_in_ms", "timeline_out_ms", "source_in_ms", "source_out_ms")) == expected


def test_equivalence(desk, monkeypatch):
    page = desk
    legacy = source("first")
    original = page.check()
    for op, start, end in [("trim_start", 100, 4000), ("trim_end", 100, 3900), ("timing", 200, 3800)]:
        studio_clip_edit.clip_edit_command(legacy, "V1", "trim", clip_id="v0", start=start, end=end).redo()
        doc, log, cost = step(page, monkeypatch, op, lambda: page._video_clip_trim_committed("V1", "v0", start, end))
        assert page.project.video_tracks == legacy.video_tracks
        assert page.project.audio_tracks == legacy.audio_tracks
        assert page.project.av_track_groups == legacy.av_track_groups
        assert sequence_of(page.project) == sequence_of(legacy)
        for field in ("studio_state", "asr_evidence", "cues", "generation_metadata"):
            assert doc[field] == original[field]
        assert log[0][:2] == ["studio_native", op] and not cost["_copy_clip"]



def test_many_beds(desk, monkeypatch):
    release(desk.project)
    desk.connect_project(source("first", count=512))
    original = desk.check()
    bed = desk.project.audio_tracks[1]
    change, rpc, cost = step(desk, monkeypatch, "many", lambda: desk._video_clip_trim_committed("V1", "v0", 100, 4000))
    assert change["audio_tracks"][1] == original["audio_tracks"][1]
    assert step(desk, monkeypatch, "undo", desk.undo_stack.undo)[0] == original
    assert step(desk, monkeypatch, "redo", desk.undo_stack.redo)[0] == change
    assert desk.project.audio_tracks[1] is bed
    assert rpc[0][:2] == ["studio_native", "trim_start"] and not cost["_copy_clip"]


def stamp(page):
    model = page.cue_model
    stack = page.undo_stack
    return (page.core.head, page.core.client.revision, stack.count(), stack.index(),
            deepcopy(history_drawer_ui.journal(page.project)), page.snapshot(),
            [(model.record_at(i).id, model.record_at(i).text) for i in range(model.rowCount())])


def test_rejection(desk, monkeypatch):
    page = desk
    worker = page.core.client
    unified_caption_lock.toggle(page.timeline, {"S00"}, locked=False)
    assert page.timeline.locked_speakers == {"S00"}
    before = stamp(page)
    page.controller.split_at("a", 1500, require_measured=True)
    assert stamp(page) == before
    with pytest.raises(RuntimeError, match="locked"):
        worker.request("studio_edit", parent=page.core.head, target="refused",
                       delta=[[["cues", 1, "text"], ["甲乙"], ["X"]]])
    assert stamp(page) == before
    page.undo_stack.undo()
    assert not page.timeline.locked_speakers
    old = page.project
    foreign = split_cue_command(old, "b", 1600, "丙", "丁")
    try:
        page.connect_project(source("second", locked=True))
        assert page.cue_model.record_at(0).text == "天地"
        saved = stamp(page)
        with pytest.raises(ValueError):
            page.undo_stack.push(foreign)
        assert stamp(page) == saved
        page._video_clip_trim_committed("V1", "v0", 100, 4000)
        assert stamp(page) == saved
        assert worker.revision == before[1]+1 and page.core.client.revision == 0
        assert page.snapshot()["audio_tracks"][0]["locked"]
        with pytest.raises(RuntimeError, match="locked"):
            page.core.client.request("studio_native", parent=page.core.head, target="refused-native",
                                     command=dict(op="trim_start", id="video:v0", at=100))
        assert stamp(page) == saved
        print("REJECT", before[:4], saved[:4], page.save_state.text())
        result = step(page, monkeypatch, "retry", lambda: page.controller.split_at("a", 1500, require_measured=True))[0]
        assert [row["text"] for row in result["cues"]] == ["丙丁", "天", "地"]
    finally:
        release(old)


def test_unsafe_routes(desk, monkeypatch):
    p = desk.project
    bg = p.audio_tracks[1]
    reason = native_projection.unsupported_reason
    trim = dict(op="trim_start", id="video:v0", at=200)
    assert reason(p, dict(trim, at=-1)) == "extension or empty trim"
    assert reason(p, dict(op="move", ids=["video:v0"], by=100000)) == "independent audio"
    for item, key, value, expected in (
        (bg, "locked", True, "locked media"),
        (bg, "stream_ordinal", 1, "ambiguous secondary audio"),
        (bg.clips[0], "linked_video_clip_id", "v0", "ambiguous secondary audio"),
        (bg.clips[0], "link_group_id", "group", "ambiguous secondary audio"),
        (bg, "clips", bg.clips*2, "noncanonical secondary audio"),
        (p.audio_tracks[0].clips[0], "source_in_ms", 1, "unaligned sound"),
        (p.av_track_groups[0], "linked", False, "detached audio"),
    ):
        with monkeypatch.context() as patch:
            patch.setattr(item, key, value)
            assert reason(p, trim) == expected
    assert desk.core.client.revision == 0
