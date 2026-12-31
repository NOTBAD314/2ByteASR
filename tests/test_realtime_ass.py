"""The payload for a preview never includes save-only edit history."""
from dataclasses import replace
from multiprocessing.reduction import ForkingPickler
from types import SimpleNamespace

from tests.test_phase4_heap import app, managed, source, OLD, KEY
from twobyteasr.rendering.ass_compile_actor import _send_revision
from twobyteasr.rendering.ass_compiler import compile_ass_revision
from twobyteasr.timeline.studio_commands import delete_cues_command


def test_cut_preview_skips_indirect_journal_and_save_keeps_it(source):
    project = managed(source)
    store = project._prepared_open[4]
    runtime = project._studio_state_runtime
    runtime.subscribe(store.consume)
    delete_cues_command(project, ["7"]).redo()
    revision = replace(store.render, cues=store.render.timeline_cues)
    messages = []
    _send_revision(SimpleNamespace(send=lambda packet: messages.append(bytes(ForkingPickler.dumps(packet)))),
                   12, revision)
    assert OLD.encode() not in messages[0]
    serial, restored = ForkingPickler.loads(messages[0])
    assert serial == 12 and len(restored.cues) == 99 and restored.timeline_cues is None
    assert compile_ass_revision(restored) == compile_ass_revision(revision)
    snapshot = vars(project)["_formal_owner"].pin(project)
    saved = ForkingPickler.loads(ForkingPickler.dumps(snapshot)).to_payload()
    assert saved["studio_state"][KEY]["nodes"]["old"]["delta"][0][1] == [OLD]


def test_ripple_parent_check_skips_only_proven_empty_index(monkeypatch):
    from twobyteasr.caption_style import caption_parents as parents

    class Receipts(dict):
        def may_have_parents(self):
            return bool(self)

        def values(self):
            assert self, "Unexpected full replay of a proven-empty parent index"
            return super().values()

    receipts = Receipts()
    monkeypatch.setattr(parents, "_receipts", lambda p: receipts)
    doc = SimpleNamespace(video_tracks=[], media_pool=[])
    cmd = SimpleNamespace(video_tracks_after=lambda: [])
    assert parents.keep_children(doc, cmd, 0) is cmd
    # Unknown/positive indices still resolve the parent before permitting a cut.
    receipts["one"] = {parents.parenting.KEY: "target"}
    rig = object()
    monkeypatch.setattr(parents.parenting.Family, "of", lambda project:
                        SimpleNamespace(clips={}, rig=lambda ref: "exists"))
    monkeypatch.setattr(parents.parenting.Family, "rig", lambda family, ref: None)
    monkeypatch.setattr(parents, "KeepChildren", lambda *a: rig)
    assert parents.keep_children(doc, cmd, 0) is rig
