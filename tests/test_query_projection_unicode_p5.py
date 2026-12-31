"""Uncased text must not fan out to a Python match for every emoji."""
from copy import deepcopy
from types import SimpleNamespace as NS

import pytest

from tests.test_query_projection_p5 import hits, movie, query, worker


def test_uncased_display_symbols_match_python_casefold(tmp_path, monkeypatch):
    spans = [(0x2300, 0x23ff), (0x2600, 0x27bf), (0x1f1e6, 0x1f1ff),
             (0x1f300, 0x1faff), (0xff10, 0xff19), (0xfe0e, 0xfe0f), (0xff66, 0xff9f)]
    glyphs = "\u200d\u20e3" + "".join(chr(i) for lo, hi in spans for i in range(lo, hi+1))
    assert all(c == c.lower() == c.casefold() for c in glyphs)
    chunks = [glyphs[i:i+60] for i in range(0, len(glyphs), 60)]
    data = movie(len(chunks))
    for row, chunk in zip(data["cues"], chunks):
        row["text"] = row["original_text"] = f"玩家{chunk} ０１２３ 👩🏽‍💻"
    ordered = sorted(data["cues"], key=lambda r: (r["start_ms"], r["end_ms"], r["id"]))
    with worker(tmp_path, monkeypatch, data) as client:
        for term in ("玩家", "⚽", "🎮", "０１２３", "👩🏽‍💻", "⌚", "ｶﾀ", "no such phrase"):
            got = query(client, "root", term, "bilingual", literal_display=True)
            want = sum(1 << i for i, row in enumerate(ordered) if term in row["text"].casefold())
            assert hits(got) == want
            assert got["verify"] == []


@pytest.mark.parametrize("indexed", [True, False])
def test_variation_after_stripped_punctuation_still_uses_display_rules(
        tmp_path, monkeypatch, indexed):
    from PySide6.QtWidgets import QApplication
    from twobyteasr.projects import unified_document
    from twobyteasr.projects.save_ownership import own_loaded_project, bind_studio_reader
    from twobyteasr.projects.studio_project import SubtitleProject, StudioCue
    from twobyteasr.studio.studio_cue_table import CueTableModel

    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv("TWOBYTE_LIST_QUERY", "1")
    monkeypatch.setenv("TWOBYTE_UNIFIED_STUDIO", "1")
    texts = ["a!\ufe0fb", "🎮警告", "有\ufe0f字", "１\ufe0f\u20e3", "Straße", "👩🏽‍💻", "！\ufe0e", "サポート"]
    data = movie(len(texts))
    data.pop('asr_evidence')
    data["studio_state"]["caption_timeline"] = dict(version=1, instances={})
    for row, text in zip(data["cues"], texts):
        row.pop("evidence_refs")
        row["text"] = row["original_text"] = text
    project = SubtitleProject.from_dict(deepcopy(data))
    own_loaded_project(project)
    bind_studio_reader(project)
    ordered = sorted([StudioCue(**row) for row in data["cues"]],
                     key=lambda x: (x.start_ms, x.end_ms, x.id))
    with worker(tmp_path, monkeypatch, data, indexed) as client:
        owner = NS(head="root", client=client, broken=False, _suspect=False)
        monkeypatch.setattr(unified_document, "attached", lambda _: owner)
        model = CueTableModel(project)
        model.set_text_layer("original", explicit=True)
        reply = query(client, "root", "\ufe0f", literal_display=True)
        assert {ordered[i].text for i in reply["verify"]} == {"a!\ufe0fb", "！\ufe0e", "Straße"}
        for term in ("\ufe0f", "\ufe0e", "a b", "SS", "STRASSE", "１\ufe0f\u20e3", "👩🏽‍💻", "🎮警告"):
            model.query = term
            expected = [r.id for r in ordered if model.matches_query(r)]
            model.set_query(term)
            assert [model.record_at(i).id for i in range(model.rowCount())] == expected
    assert app is QApplication.instance()
