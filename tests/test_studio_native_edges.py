"""Full Studio wire protocol, real worker, disposable projects and journals."""
import hashlib
import json
import os
import zlib
from contextlib import contextmanager
from copy import deepcopy

import pytest

from twobyteasr.studio.document_client import DocumentClient


pytestmark = pytest.mark.skipif(
    not os.getenv("TWOBYTE_UNIFIED_HOME") or not os.getenv("TWOBYTE_DOCUMENT_EXE"),
    reason="requires scripts/unified_sandbox.py and an isolated Rust worker",
)


def _project(count=4):
    cues = [dict(id=str(i), start_ms=i * 1000, end_ms=i * 1000 + 900, text=f"字幕{i}")
            for i in range(count)]
    clips = [dict(id=str(i), timeline_in_ms=i * 2000, timeline_out_ms=(i + 1) * 2000,
                  source_in_ms=i * 2000, source_out_ms=(i + 1) * 2000, asset_id="m")
             for i in range(count // 2)]
    return dict(schema_version=1, media=dict(path="video.mp4", duration_ms=count * 1000),
                studio_state=dict(caption_timeline=dict(instances={
                    "0": dict(words=[dict(start_ms=50, end_ms=130), dict(start_ms=600, end_ms=700)]),
                    "1": dict(words=[dict(start_ms=1000, end_ms=1040)], evidence_clock_offset_ms=8),
                }, source_archive={"old": "immutable"})),
                cues=cues, video_tracks=[dict(id="V1", clips=clips)],
                audio_tracks=[dict(id="A1", clips=[
                    dict(c, linked_video_clip_id=c["id"]) for c in clips])],
                av_track_groups=[dict(id="g", linked=True, video_track_id="V1", audio_track_id="A1")])


@contextmanager
def _open(tmp_path, root, head="root"):
    path = tmp_path / f"{head}.2byteproj"
    path.write_bytes(json.dumps(root).encode())
    with DocumentClient(path) as doc:
        doc.request("studio_bind", head=head)
        yield doc


def _anchor(root):
    data = json.dumps(root).encode()
    return dict(head="root", size=len(data), sha256=hashlib.sha256(data).hexdigest(),
                data=zlib.compress(data).hex())


def _native(doc, parent, target, **command):
    return doc.request("studio_native", command=command, parent=parent, target=target)


def _checkout(doc, parent, target, **fields):
    return doc.request("studio_checkout", parent=parent, target=target, **fields)


def _edge(parent, node, result):
    return dict(parent=parent, node=node, reverse=False,
                delta=[[["@studio_native"], [], [result["wire"]]]])


def test_compact_q_w_first_page_undo_and_redo(tmp_path):
    root = _project(10_000)
    with _open(tmp_path, root) as doc:
        doc.request("page", kind="cue", limit=1)
        result = _native(doc, "root", "q", op="q", id="video:0", at=400)
        patch = result["patch"]
        assert patch["translate"] == [400, -400]
        assert patch["shifted"] == 19_997 and len(patch["rows"]) == 3
        assert len(json.dumps(result)) < 5000 and result["history_bytes"] < 1000
        assert result["core_us"] > 0 and result["live_bytes"] > 0
        assert doc.request("page", kind="cue", offset=9999)[0]["start"] == 9_998_600
        assert doc.request("range", kind="video", start=1700, end=1800)[0]["id"] == "1"
        undo = _checkout(doc, "q", "root")["patch"]
        assert undo["translate"] == [0, 400] and undo["reverse"]
        assert undo["rows"] == [[key, b, a] for key, a, b in patch["rows"]]
        assert _checkout(doc, "root", "q")["patch"] == patch
        other = _native(doc, "q", "w", op="w", id="video:0", at=1000)
        assert other["patch"]["translate"] == [1600, -600]
        assert doc.request("page", kind="cue", offset=9999)[0]["start"] == 9_998_000
        back = _checkout(doc, "w", "root")
        assert len(back["patches"]) == 2
        assert doc.request("get", id="cue:9999")["start"] == 9_999_000


def test_studio_mixed_branches_reopen_and_atomic_conflicts(tmp_path):
    root = _project()
    with _open(tmp_path, root) as doc:
        cut = _native(doc, "root", "a", op="ripple", start=100, end=500)
        after = doc.request("studio_snapshot")
        assert doc.request("studio_projection")["video_tracks"] == after["video_tracks"]
        assert after["edit_sequence"]["segment_lineage"]["0-ra"] == ["0"]
        assert after["audio_tracks"][0]["clips"][1]["linked_video_clip_id"] == "0-ra"
        receipt = after["studio_state"]["caption_timeline"]["instances"]
        assert receipt["0"]["words"] == [dict(start_ms=200, end_ms=300)]
        assert receipt["1"]["evidence_clock_offset_ms"] == -392
        assert receipt["1"]["words"] == [dict(start_ms=600, end_ms=640)]
        assert dict((k, b) for k, _, b in cut["patch"]["rows"])["cue:0"]["_receipt"] == receipt["0"]
        records = [[["cues", 1, "text"], ["字幕1"], ["edited"]]]
        doc.request("studio_edit", parent="a", target="b", delta=records)
        second = _native(doc, "b", "c", op="text", id="cue:2", text="changed")
        saved = doc.request("studio_snapshot")
        assert saved["studio_state"]["manual_caption_text"] == {"2": "changed"}
        assert saved["cues"][1]["text"] == "edited"
        changed = _checkout(doc, "c", "root")["patches"]
        assert [p["op"] for p in changed] == ["text", "studio_edit", "ripple"]
        assert doc.request("studio_snapshot") == root
        branch = _native(doc, "root", "d", op="split", id="video:0", new_id="new", at=900)
        _checkout(doc, "d", "c")
        assert doc.request("studio_snapshot") == saved
        _checkout(doc, "c", "a")
        assert doc.request("studio_snapshot") == after
    path = [_edge("root", "a", cut), dict(parent="a", node="b", reverse=False, delta=records),
            _edge("b", "c", second)]
    anchor = _anchor(root)
    with _open(tmp_path, dict(saved, updated_at="new save"), "c") as doc:
        corrupt = deepcopy(path)
        corrupt[-1]["delta"][0][2][0] = second["wire"].replace("changed", "damaged")
        for candidate, edges in [(dict(anchor, sha256="0" * 64), path),
                                 (dict(anchor, data=anchor["data"][:-2]), path), (anchor, corrupt)]:
            with pytest.raises(RuntimeError, match="checksum"):
                doc.request("studio_restore", anchor=candidate, path_edges=edges)
            assert doc.request("studio_status")["edges"] == doc.revision == 0
            assert doc.request("studio_snapshot") == dict(saved, updated_at="new save")
        doc.request("studio_restore", anchor=anchor, path_edges=path)
        assert doc.revision == 0
        _checkout(doc, "c", "root")
        assert doc.request("studio_snapshot") == dict(root, updated_at="new save")
        with pytest.raises(RuntimeError, match="outside current Rust history"):
            _checkout(doc, "root", "d")
        _checkout(doc, "root", "d", route=[_edge("root", "d", branch)])
        assert doc.request("get", id="video:new")["start"] == 900
        _checkout(doc, "d", "c")
        assert doc.request("studio_snapshot") == dict(saved, updated_at="new save")


@pytest.mark.parametrize("reason", ["audio_lock", "cue_lock", "invalid_clock", "transition"])
def test_native_protected_suffix_never_published(tmp_path, reason):
    root = _project()
    state = root["studio_state"]
    if reason == "audio_lock":
        root["audio_tracks"][0]["locked"] = True
    elif reason == "cue_lock":
        state["locked_cue_ids"] = ["3"]
    elif reason == "transition":
        state["clip_transitions"] = [dict(id="effect")]
    else:
        state["caption_timeline"]["instances"]["1"]["words"][0]["start_ms"] = "bad"
    with _open(tmp_path, root) as doc:
        with pytest.raises(RuntimeError, match="locked|transition|clock"):
            _native(doc, "root", "cut", op="ripple", start=0, end=200)
        assert doc.request("studio_snapshot") == root
        assert doc.request("studio_status")["revision"] == 0


def test_native_stale_parent_duplicate_node_and_failed_checkout(tmp_path):
    root = _project()
    with _open(tmp_path, root) as doc:
        move = _native(doc, "root", "a", op="move", ids=["cue:2"], by=4)
        assert move["patch"]["rows"][0][2]["start_ms"] == 2004
        lock = _native(doc, "a", "b", op="lock", id="cue:S00", locked=True)
        assert lock["patch"]["tracks"][0][2]["locked"]
        before = doc.request("studio_snapshot")
        for parent, target in [("root", "stale"), ("b", "root"), ("b", "a"), ("b", "new")]:
            with pytest.raises(RuntimeError, match="stale|duplicate|locked"):
                _native(doc, parent, target, op="text", id="cue:0", text="bad")
        with pytest.raises(RuntimeError):
            _checkout(doc, "b", "invalid", route=[
                dict(_edge("a", "b", lock), reverse=True),
                dict(parent="a", node="invalid", reverse=False,
                     delta=[[["cues", 0, "text"], ["wrong"], ["bad"]]])])
        assert doc.revision == 2 and doc.request("studio_snapshot") == before
        assert doc.request("studio_status")["edges"] == 2
        _checkout(doc, "b", "root")
        assert doc.request("studio_snapshot") == root
