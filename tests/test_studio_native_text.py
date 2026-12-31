"""Direct human text commits through the isolated full Studio worker."""
from copy import deepcopy
import os

import pytest

from .test_studio_native_edges import _anchor, _checkout, _edge, _native, _open, _project


pytestmark = pytest.mark.skipif(
    not os.getenv("TWOBYTE_UNIFIED_HOME") or not os.getenv("TWOBYTE_DOCUMENT_EXE"),
    reason="requires scripts/unified_sandbox.py with a Rust worker",
)


def _command(**fields):
    return dict(dict(op="manual_text", id="cue:0", original="字幕0", text="手動修訂", epoch=0), **fields)


@pytest.mark.parametrize("manual", [None, {}, {"0": "之前確認", "1": "字幕1"}])
def test_direct_text_preserves_evidence_manual_state_and_native_undo(tmp_path, manual):
    root = _project()
    state = root["studio_state"]
    state["punctuation"] = {"edit_epoch": 7}
    if manual is not None:
        state["manual_caption_text"] = manual
    cue = root["cues"][0]
    cue.update(original_text="原聲文字", evidence_refs=["evidence"], appearance_generation=3,
               appearance_override=dict(font="保留", original={"color": "#abcdef"},
                                        text_alignment={"status": "aligned"}))
    with _open(tmp_path, root) as doc:
        first = _native(doc, "root", "edited", **_command(epoch=7))
        key, old, new = first["patch"]["rows"][0]
        assert key == "cue:0" and first["patch"]["op"] == "manual_text"
        assert old["_manual"] == (manual or {}).get("0")
        assert old["_manual_container"] is (manual is not None)
        assert new["_manual"] == "手動修訂" and new["_manual_container"]
        expected = deepcopy(root)
        expected["studio_state"].setdefault("manual_caption_text", {})["0"] = "手動修訂"
        expected["cues"][0].update(text="手動修訂", appearance_generation=4)
        expected["cues"][0]["appearance_override"].update(
            manual_punctuation_epoch=7,
            text_alignment={"text": "手動修訂", "status": "needs_alignment"})
        assert doc.request("studio_snapshot") == expected
        assert doc.request("studio_projection")["cues"] == expected["cues"]
        assert _checkout(doc, "edited", "root")["patch"]["rows"] == [[key, new, old]]
        assert doc.request("studio_snapshot") == root
        assert _checkout(doc, "root", "edited")["patch"] == first["patch"]
        second = _native(doc, "edited", "retyped", **_command(
            original="手動修訂", text="字幕0", epoch=7))
        saved = doc.request("studio_snapshot")
        assert saved["cues"][0]["appearance_generation"] == 5
        assert saved["studio_state"]["manual_caption_text"]["0"] == "字幕0"
        assert second["patch"]["rows"][0][2]["_manual"] == "字幕0"
    with _open(tmp_path, saved, "retyped") as doc:
        doc.request("studio_restore", anchor=_anchor(root), path_edges=[
            _edge("root", "edited", first), _edge("edited", "retyped", second)])
        _checkout(doc, "retyped", "edited")
        assert doc.request("studio_snapshot") == expected
        _checkout(doc, "edited", "root")
        assert doc.request("studio_snapshot") == root
        _checkout(doc, "root", "retyped")
        assert doc.request("studio_snapshot") == saved


def test_a_list_without_marks_is_no_styled_text(tmp_path):
    root = _project()
    root["cues"][0]["appearance_override"] = {"text_marks": [], "original": {"text_marks": []}}
    with _open(tmp_path, root) as doc:
        _native(doc, "root", "edited", **_command())
        cue = doc.request("studio_snapshot")["cues"][0]
        assert cue["text"] == "手動修訂" and cue["appearance_override"]["text_marks"] == []


def test_only_a_lock_ends_typed_words(tmp_path):
    """Any other reason sends them to the ordinary command ("unsupported")."""
    root = _project()
    root["cues"][0]["appearance_override"] = {"text_marks": [{"start": 0, "end": 1}]}
    with _open(tmp_path, root) as doc:
        with pytest.raises(RuntimeError, match="^unsupported"):
            _native(doc, "root", "bad", **_command())
        root["studio_state"]["locked_cue_ids"] = ["0"]
    (tmp_path / "locked").mkdir()
    with _open(tmp_path / "locked", root) as doc:
        with pytest.raises(RuntimeError, match="^locked "):
            _native(doc, "root", "bad", **_command())


def test_manual_container_keeps_other_cues_and_effective_timeline_id(tmp_path):
    root = _project()
    root["render_settings"] = {"_cue_domain": "timeline"}
    root["cues"][1]["id"] = "0#part"
    with _open(tmp_path, root) as doc:
        _native(doc, "root", "a", **_command())
        second = _native(doc, "a", "b", **_command(id="cue:0#part", original="字幕1", text="第二句"))
        assert second["patch"]["rows"][0][1]["_manual_container"]
        assert doc.request("studio_snapshot")["studio_state"]["manual_caption_text"] == {
            "0": "手動修訂", "0#part": "第二句"}
        old = _checkout(doc, "b", "a")["patch"]["rows"][0][2]
        assert old["_manual"] is None and old["_manual_container"]
        _checkout(doc, "a", "root")
        assert doc.request("studio_snapshot") == root


def test_manual_text_rejects_stale_or_ambiguous_commands_atomically(tmp_path):
    root = _project()
    cases = [dict(original="過時"), dict(epoch=1), dict(epoch=-1), dict(epoch=False),
             dict(text="字幕0"), dict(text=" "), dict(text="x\x00"), dict(text=None),
             dict(origin="llm"), dict(appearance_override={}), dict(id="audio:0")]
    with _open(tmp_path, root) as doc:
        for fields in cases:
            with pytest.raises(RuntimeError):
                _native(doc, "root", "bad", **_command(**fields))
        assert doc.revision == 0 and doc.request("studio_snapshot") == root


@pytest.mark.parametrize("cue,state,metadata", [
    ({}, {"locked_speakers": ["S00"]}, {}),
    ({}, {"locked_cue_ids": ["0"]}, {}),
    ({}, {"term_word_overrides": {"0": {"text": "術語"}}}, {}),
    ({}, {"manual_caption_text": {"0": 123}}, {}),
    ({}, {"punctuation": {"edit_epoch": "bad"}}, {}),
    ({}, {}, {"translations": {"0": "translation"}}),
    ({}, {}, {"translation_records": {"records": {"0": {"status": "failed"}}}}),
    ({}, {}, {"translation_records": []}),
    ({"id": "0#tr"}, {}, {}),
    ({"id": "0#source"}, {}, {}),
    ({"transform": {"_language_materialized": "translation"}}, {}, {}),
    ({"appearance_override": {"translation_group": "group"}}, {}, {}),
    ({"appearance_override": {"text_marks": [{"start": 0, "end": 1}]}}, {}, {}),
    ({"appearance_override": {"original": {"text_marks": [{"start": 0, "end": 1}]}}}, {}, {}),
    ({"appearance_override": {"text_marks": {}}}, {}, {}),
    ({"appearance_override": []}, {}, {}),
    ({"appearance_generation": -1}, {}, {}),
    ({"appearance_generation": 2**64-1}, {}, {}),
])
def test_manual_text_protected_and_malformed_metadata(tmp_path, cue, state, metadata):
    root = _project()
    root["cues"][0].update(cue)
    root["studio_state"].update(state)
    root["generation_metadata"] = metadata
    with _open(tmp_path, root) as doc:
        with pytest.raises(RuntimeError):
            _native(doc, "root", "bad", **_command(id="cue:" + root["cues"][0]["id"]))
        assert doc.revision == 0 and doc.request("studio_snapshot") == root
