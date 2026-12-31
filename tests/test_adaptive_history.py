"""Offline history is opt-in, source-bound and reversible."""
import json
import threading

import pytest

from twobyteasr.glossary.adaptive_history import inspect_files, accept_history
from twobyteasr.glossary.adaptive_memory import Outdated, Store
from twobyteasr.glossary.adaptive_policy import Plan


def dump(path, doc):
    path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf8")
    return path


def cue(i, old="十亿之境", new="拾忆之境", **extras):
    return dict(id=str(i), text=new, original_text=old, start_ms=i*1000, end_ms=i*1000+900, **extras)


def project(*cues):
    return dict(project_id="editor", media={"fingerprint":"source"}, cues=list(cues),
                generation_metadata={"language":"zh", "job_id":"job", "models":{"primary_asr_backend":"local"}},
                studio_state={"manual_caption_text":{c["id"]:c["text"] for c in cues}})


def inspect(path, edited=None):
    return inspect_files(path, edited, threading.Event())


def test_preview_only_and_import_control(tmp_path):
    doc = project(cue(1, evidence_refs=["segment:1"]),
                  cue(2, "异色血买", "异色血脉"), cue(3, "我我我觉得", "我觉得"),
                  cue(4, "这个东西真的非常厉害", "神中神"), cue(5, "卧槽", "我靠"),
                  cue(6, "这个出奇异血脉可", "这个出奇异血脉"), cue(7, "这太好啦", "这太好"),
                  cue(8, speaker_id="BACKGROUND_LYRICS"), cue(9))
    doc["studio_state"]["manual_caption_text"].pop("9")
    doc["generation_metadata"]["media_identity"] = {"sha256":"1"*64}
    doc["asr_evidence"] = {"segment:1":dict(start_ms=1000, end_ms=1900, qwen_text="拾忆之境")}
    path = dump(tmp_path/"editor.2byteproj", doc)
    autosave = dump(tmp_path/"autosave.2byteproj", doc)
    snapshot = path.read_bytes()
    with Store(tmp_path/"offline.sqlite") as db:
        cfg = db.configure({"streamer":"另一个人", "game":"别的游戏"})
        result = inspect(path)
        rows = result["rows"]
        assert [r["kind"] for r in rows] == [
            "name", "homophone", "stutter", "rewrite", "sensitive", "tail", "filler", "lyrics", "unknown"]
        assert [r["cue"] for r in rows if r["eligible"]] == ["1", "2"]
        assert "Qwen" in rows[0]["reason"]
        assert db.summary()["total"] == 0
        first = accept_history(db, rows[:1], expected=cfg)
        assert first["count"] == 1
        assert not accept_history(db, inspect(autosave)["rows"][:1], expected=cfg)["count"]
        second = accept_history(db, rows, expected=cfg)
        assert second["count"] == 1 and second["batch"] != first["batch"]
        assert len(db.imports()) == 2
        for rule in db.page()[0]:
            assert rule["scope"] == {"project":"editor", "language":"zh"}
            assert rule["positive"] == 1 and not rule["direct"] and not rule["supported"]
            evidence, = db.evidence(rule["id"])
            assert evidence["origin"] == "history" and str(tmp_path) not in str(evidence)
        assert db.summary()["high"] == 0
        assert not Plan(db, dict(project="other", language="zh")).rules
        db.undo_import(second["batch"])
        assert db.page()[1] == 1
        db.undo_import(first["batch"])
        assert not db.summary()["total"] and not db.imports()
    assert path.read_bytes() == snapshot


def test_cancel_resume_and_fences(tmp_path):
    path = dump(tmp_path/"work.json", project(*(cue(i) for i in range(75))))
    stop = threading.Event()
    stop.set()
    assert inspect_files(path, None, stop)["cancelled"]

    class StopPartway:
        polls = 0

        def is_set(self):
            self.polls += 1
            return self.polls > 20

    result = inspect_files(path, None, StopPartway())
    assert result["cancelled"] and 0 < len(result["rows"]) < 75
    resumed = inspect_files(path, None, threading.Event(), result["checkpoint"])
    assert not resumed["cancelled"] and resumed["rows"] == inspect(path)["rows"]
    with Store(tmp_path/"db") as db:
        rows = resumed["rows"]
        cfg = db.settings()
        with pytest.raises(Outdated):
            accept_history(db, [rows[0], dict(rows[1], after="恶意替换")], expected=cfg)
        assert not db.imports()
        db.clear()
        with pytest.raises(Outdated):
            accept_history(db, rows, expected=cfg)
        paused = db.configure({"mode":"observe", "learn":False})
        assert not accept_history(db, rows, expected=paused)["count"]
        dump(path, project(cue(0)))
        with pytest.raises(Outdated):
            inspect_files(path, None, threading.Event(), result["checkpoint"])
        with pytest.raises(Outdated):
            accept_history(db, rows, expected=db.settings())
        assert not db.imports()


def test_cue_identity_and_source_clock(tmp_path):
    raw = project(*(cue(i, new="十亿之境") for i in range(1, 7)))
    edited = project(cue(1), cue(2), cue(3), cue(4), cue(5), cue(8))
    raw["edit_sequence"] = {"segments":[dict(timeline_in_ms=0, timeline_out_ms=10000,
                                             source_in_ms=500, source_out_ms=10500)]}
    edited["edit_sequence"] = {"segments":[dict(timeline_in_ms=0, timeline_out_ms=9700,
                                                source_in_ms=800, source_out_ms=10500)]}
    for c in edited["cues"]:
        c["start_ms"] -= 300
        c["end_ms"] -= 300
    edited["cues"][1]["end_ms"] += 2
    edited["cues"][2]["original_text"] = "其他"
    edited["cues"][3]["evidence_refs"] = ["segment:5"]
    edited["cues"][4]["speaker_id"] = "different"
    a = dump(tmp_path/"a", raw)
    b = dump(tmp_path/"b", edited)
    result = inspect(a, b)
    assert [r["cue"] for r in result["rows"] if r["eligible"]] == ["1"]
    assert result["rows"][0]["source_clock"] == (1500, 2400)
    with Store(tmp_path/"db") as db:
        assert accept_history(db, result["rows"], expected=db.settings())["count"] == 1
        rule = db.page()[0][0]
        assert not rule["positive"]  # Short fingerprint only.
        event, = db.evidence(rule["id"])
        assert (event["start_ms"], event["end_ms"]) == (1500, 2400)
    edited["generation_metadata"]["media_identity"] = {"selection":{"audio_stream":1}}
    with pytest.raises(ValueError):
        inspect(a, dump(b, edited))
    edited["generation_metadata"].pop("media_identity")
    edited["media"]["fingerprint"] = "other"
    with pytest.raises(ValueError):
        inspect(a, dump(b, edited))
    edited["media"]["fingerprint"] = "source"
    edited["cues"].append(cue(1))
    with pytest.raises(ValueError):
        inspect(a, dump(b, edited))


def test_journal_head_excludes_undone_and_structural_edits(tmp_path):
    original = [cue(i, new="十亿之境") for i in range(1, 5)]
    doc = project(cue(1), cue(2), cue(3), cue(5), cue(4))

    def node(label, parent, *delta):
        return dict(parent=parent, label=label, delta=delta)

    def change(i):
        return [["cues", i, "text"], ["十亿之境"], ["拾忆之境"]]

    graph = dict(head="hand", nodes={
        "base":node("识别字幕", "root", [["cues"], [], original, 0]),
        "split":node("Split subtitle", "base", change(2), [["cues"], [], [cue(5)], 3]),
        "auto":node("AI 校对", "split", change(1)),
        "undone":node("编辑原文", "auto", change(4)),
        "hand":node("编辑原文", "auto", change(0))})
    doc["studio_state"]["editor_branch_journal_v1"] = graph
    report = dict(job_id="job", result={"cue_count":4}, media=doc["media"])
    path = dump(tmp_path/"edit", doc)
    pair = inspect(dump(tmp_path/"report", report), path)
    assert pair["summary"]["当前分支"] == 4 and pair["summary"]["历史节点"] == 5
    for result in [pair, inspect(path)]:
        assert [r["cue"] for r in result["rows"] if r["eligible"]] == ["1"]
        assert result["summary"]["切割"] == 1
    report["job_id"] = "other"
    with pytest.raises(ValueError):
        inspect(dump(tmp_path/"report", report), path)
    graph["nodes"]["auto"]["parent"] = "hand"
    with pytest.raises(ValueError):
        inspect(dump(path, doc))


def test_large_preview_cancel_and_resume_no_payload_retained(tmp_path):
    import multiprocessing

    doc = project(cue(1))
    doc["irrelevant"] = "x" * (4 * 1024**2)
    path = dump(tmp_path/"large.2byteproj", doc)

    class AfterStart:
        started = False

        def is_set(self):
            prior = self.started
            self.started = True
            return prior

    partial = inspect_files(path, None, AfterStart())
    assert partial["cancelled"]
    resumed = inspect_files(path, None, threading.Event(), partial["checkpoint"])
    assert not resumed["cancelled"] and resumed["summary"]["可勾选"] == 1
    assert "irrelevant" not in repr(resumed) and len(repr(resumed)) < 5000
    assert not any(c.name == "adaptive-history-reader" for c in multiprocessing.active_children())


def test_conflicting_scope_missing_source_and_hidden_tracks(tmp_path):
    doc = project(cue(1, speaker_id="muted"), cue(2), cue(3, old=" " * 300+"十亿之境"))
    doc["speakers"] = [{"id":"muted", "hidden":True}]
    doc["generation_metadata"].pop("models")
    path = dump(tmp_path/"unknown-source", doc)
    rows = inspect(path)["rows"]
    assert [r["cue"] for r in rows if r["eligible"]] == ["2"]
    with Store(tmp_path/"isolated") as db:
        cfg = db.configure({"model_only":True})
        with pytest.raises(ValueError, match="模型标识"):
            accept_history(db, rows, expected=cfg)
        assert not db.imports()
    doc.pop("media")
    assert not inspect(dump(path, doc))["summary"]["可勾选"]
