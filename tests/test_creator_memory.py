"""Offline rehearsal of creator consent with real Studio commands."""
from dataclasses import replace

import pytest
from PySide6.QtGui import QUndoStack

from twobyteasr.glossary.creator_memory import CreatorMemory, Choice
from twobyteasr.glossary.adaptive_memory import Outdated
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.timeline.studio_commands import SetCueFieldsCommand


def episode(key="ep2"):
    return SubtitleProject(project_id=key, media=StudioMedia(path=key+".mp4", duration_ms=6000),
                           cues=[StudioCue("a", 0, 900, "小林來了，小林"),
                                 StudioCue("b", 1000, 1800, "小林好"),
                                 StudioCue("c", 2000, 2900, "小林")])


NAME = Choice("name", "小林", "曉琳", "ep1", "a", "series", "訪談", "guestA")
LIVE = dict(series="訪談", people={("a", 0): "guestA", ("a", 5): "guestB",
                                ("b", 0): "guestA"}, glossary=())


def remember(db, item=NAME, origin="user_edit", decision="remember"):
    return db.record(item, origin=origin, decision=decision)


def test_rehearsal(tmp_path):
    source = episode("ep1")
    cmd = SetCueFieldsCommand(source, "a", {"text": "曉琳來了，小林"}, "改名")
    cmd.redo()
    db = CreatorMemory(tmp_path)
    assert not db.enabled
    db.set_enabled(True)
    key = db.learn_edit(cmd, "a", (0, 2), kind="name", person="guestA",
                        series="訪談", decision="remember")
    print("人工改名", source.cues[0].text, key)
    db = CreatorMemory(tmp_path)
    p = episode()
    before = [c.text for c in p.cues]
    batch = db.preview(p, **LIVE)
    assert len(batch.rows) == 3
    assert [c.text for c in p.cues] == before
    for row in batch.rows:
        print(row.hit.cue_id, row.hit.span, row.hit.reason, row.hit.evidence, row.conflicts)
        assert not row.hit.default_selected
    ids = [r.hit.proposal_id for r in batch.rows if not r.conflicts]
    assert len(ids) == 2
    stack = QUndoStack()
    db.confirm(p, stack, batch, ids, confirmed=True, **LIVE)
    print("本人確認", [c.text for c in p.cues])
    assert [c.text for c in p.cues] == ["曉琳來了，小林", "曉琳好", "小林"]
    assert stack.count() == 1
    stack.undo()
    assert [c.text for c in p.cues] == before
    assert db.forget(key)
    assert not CreatorMemory(tmp_path).preview(p, **LIVE).rows
    print("撤销", before, "忘記後重開 0 筆")
    with pytest.raises(Outdated):
        db.confirm(p, stack, batch, ids, confirmed=True, **LIVE)


@pytest.fixture
def db(tmp_path):
    memory = CreatorMemory(tmp_path)
    memory.set_enabled(True)
    return memory


@pytest.mark.parametrize("origin,decision", [
    ("user_edit", "reject"), ("user_edit", "once"), ("user_edit", "accepted"),
    ("llm", "remember"), ("model_adoption", "remember"), ("ai_cut", "remember"),
    ("user_term", "remember"), ("search_replace", "remember"), ("history", "remember")
])
def test_no_implicit_consent(db, origin, decision):
    assert remember(db, origin=origin, decision=decision) is None
    assert not db.inventory()


def test_person_and_scope(db):
    remember(db)
    p = episode()
    assert not db.preview(p, glossary=(), series="其他").rows
    assert not db.preview(p, glossary=()).rows
    remember(db, replace(NAME, person="guestB", target="筱琳"))
    rows = db.preview(p, **LIVE).rows
    assert [r.hit.replacement for r in rows if not r.conflicts] == ["曉琳", "筱琳", "曉琳"]
    assert all(r.conflicts for r in rows if r.hit.cue_id == "c")
    with pytest.raises(ValueError):
        remember(db, replace(NAME, person="S01"))


@pytest.mark.parametrize("change", ["off", "cycle", "delete", "locked", "text", "person", "glossary", "project"])
def test_stale_batch_is_atomic(db, change):
    remember(db)
    p, stack = episode(), QUndoStack()
    batch = db.preview(p, **LIVE)
    ids = [r.hit.proposal_id for r in batch.rows[:2]]
    live = LIVE.copy()
    if change in ("off", "cycle"):
        db.set_enabled(False)
        reopened = CreatorMemory(db.path.parent)
        assert not reopened.enabled and not reopened.preview(p, **LIVE).rows
        assert remember(reopened, replace(NAME, target="筱琳")) is None
        if change == "cycle":
            reopened.set_enabled(True)
    elif change == "delete":
        db.path.unlink()
    elif change == "locked":
        live["locked_ids"] = ["b"]
    elif change == "text":
        p.cues[1].text += "！"
    elif change == "person":
        live["people"] = {}
    elif change == "glossary":
        live["glossary"] = [("小林", "筱琳")]
    else:
        p.project_id = "ep3"
    with pytest.raises(Outdated):
        db.confirm(p, stack, batch, ids, confirmed=True, **live)
    assert not stack.count() and p.cues[0].text == "小林來了，小林"


def test_reject_partial_and_conflict(db):
    key = remember(db)
    assert key == remember(db)
    p, stack = episode(), QUndoStack()
    batch = db.preview(p, **LIVE)
    first = [batch.rows[0].hit.proposal_id]
    assert not db.confirm(p, stack, batch, first, confirmed=False, **LIVE)
    assert not db.confirm(p, stack, batch, [], confirmed=True, **LIVE)
    with pytest.raises(Outdated):
        db.confirm(p, stack, batch, first + [batch.rows[-1].hit.proposal_id], confirmed=True, **LIVE)
    assert stack.count() == 0 and len(db.inventory()) == 1
    mistake = remember(db, replace(NAME, target="筱琳"))
    assert all(r.conflicts for r in db.preview(p, **LIVE).rows)
    assert db.forget(mistake)
    batch = db.preview(p, **LIVE)
    db.confirm(p, stack, batch, [batch.rows[0].hit.proposal_id], confirmed=True, **LIVE)
    assert p.cues[1].text == "小林好"
    assert len(db.inventory()) == 1
    stack.undo()
    stack.redo()
    assert p.cues[0].text == "曉琳來了，小林"


def test_term_limits_and_project_only(db):
    term = Choice("correction", "So", "Go", "ep2", "a")
    remember(db, term)
    p = episode()
    p.cues[0].text = "Somebody So So"
    assert [r.hit.span for r in db.preview(p, glossary=()).rows] == [(9, 11), (12, 14)]
    p.project_id = "other"
    assert not db.preview(p, glossary=()).rows
    for unsafe in ("https://example.com", "C:/private", "abc\ndef"):
        with pytest.raises(ValueError):
            remember(db, replace(term, target=unsafe))


def test_preferences(db):
    from twobyteasr.caption_style.style_presets import BUILTIN_PRESETS
    from twobyteasr.exports.export_presets import PRODUCT_PRESETS

    available = {"style": {k: v.name for k, v in BUILTIN_PRESETS.items()},
                 "export": {r["id"]: r["label"] for r in PRODUCT_PRESETS},
                 "cut": {"keep": "保留", "remove": "移除", "trim": "縮短"}}
    p = episode()
    slots = {"cut": ("停頓", "trim"), "style": ("對白", "game"), "export": ("長片", "high")}
    live = dict(series="訪談", current={(k, s): "" for k, (s, _) in slots.items()}, available=available)
    for kind, (source, target) in slots.items():
        item = Choice(kind, source, target, "ep1", "evt", "series", "訪談")
        assert not remember(db, item, origin="ai_cut")
        assert not remember(db, item, origin="manual_"+kind, decision="once")
        assert remember(db, item, origin="manual_"+kind)
    assert not db.preview(p, **LIVE).rows
    assert not db.preferences(p, **dict(live, series="別集"))
    rows = db.preferences(p, **live)
    assert len(rows) == 3
    for row in rows:
        print(row.reason, row.choice.evidence, row.label)
        assert db.accept_preference(p, row, confirmed=False, **live) is None
        assert db.accept_preference(p, row, confirmed=True, **live) == row.choice.target
    assert not p.render_settings.get("preset_id") and p.cues[0].style_id == "default"
    live["protected"] = {("cut", "停頓")}
    available["style"].pop("game")
    remember(db, replace(rows[2].choice, target="fast"), origin="manual_export")
    assert all(r.conflicts for r in db.preferences(p, **live))
    for row in rows:
        with pytest.raises(Outdated):
            db.accept_preference(p, row, confirmed=True, **live)
    db.set_enabled(False)
    assert not db.preferences(p, **live)


def test_existing_project_decisions_and_locks(db):
    from twobyteasr.glossary.project_entity_confirmations import confirmation_receipt

    remember(db)
    p = episode()
    old = db.preview(p, **LIVE)
    p.generation_metadata["glossary_review_jobs"] = [confirmation_receipt(p, "小林", "筱琳", ["a"])]
    assert all("与本工程的人名确认冲突" in r.conflicts for r in db.preview(p, **LIVE).rows)
    p.generation_metadata.clear()
    p.studio_state["locked_cue_ids"] = ["b"]
    assert all(r.hit.cue_id != "b" for r in db.preview(p, **LIVE).rows)
    p.studio_state["locked_speakers"] = ["S00"]
    assert not db.preview(p, **LIVE).rows
    with pytest.raises(Outdated):
        db.confirm(episode(), QUndoStack(), old, [old.rows[0].hit.proposal_id], confirmed=True, **LIVE)


def test_save_reopen_and_forget_without_changing_document(db, tmp_path):
    from twobyteasr.projects.studio_project import save_project, load_project

    key = remember(db)
    p = episode()
    path = tmp_path / "sample.2byteproj"
    save_project(p, path)
    before = path.read_bytes()
    reopened = load_project(path)
    batch = CreatorMemory(db.path.parent).preview(reopened, **LIVE)
    assert len(batch.rows) == 3 and key.encode() not in before
    db.forget(key)
    assert path.read_bytes() == before and not db.preview(reopened, **LIVE).rows
    assert not db.inventory()


def test_same_spelling_in_multiple_sources_has_one_action(db):
    remember(db)
    remember(db, replace(NAME, project="ep0", event="b"))
    p = episode()
    batch = db.preview(p, **LIVE)
    selected = [r.hit.proposal_id for r in batch.rows if not r.conflicts]
    assert len(selected) == 2
    assert "ep0" in batch.rows[0].hit.evidence and "ep1" in batch.rows[0].hit.evidence
    stack = QUndoStack()
    assert db.confirm(p, stack, batch, selected, confirmed=True, **LIVE)
    assert stack.count() == 1


def test_generic_correction_cannot_bypass_person_check(db):
    remember(db)
    remember(db, replace(NAME, kind="correction", person=""))
    p = episode()
    rows = db.preview(p, **LIVE).rows
    assert all(r.hit.span != (5, 7) or r.conflicts for r in rows)
    assert all(r.conflicts for r in rows if r.hit.cue_id == "c")


def test_manual_command_must_still_be_committed(db):
    p = episode()
    cmd = SetCueFieldsCommand(p, "b", {"text": "曉琳好"}, "修改")
    cmd.redo()
    cmd.undo()
    with pytest.raises(Outdated):
        db.learn_edit(cmd, "b", (0, 2), kind="name", person="guestA", decision="remember")
    assert db.inventory() == ()


def test_longer_canonical_does_not_repeat(db):
    remember(db, Choice("correction", "兔白", "兔白君", "ep2", "a"))
    p = episode()
    p.cues[0].text = "兔白君說兔白"
    rows = db.preview(p, glossary=()).rows
    assert [r.hit.span for r in rows] == [(4, 6)]


def test_storage_minimizes_data_and_honors_disabled_forget(db):
    uid = "0123456789014abc8abc012345678901"
    key = remember(db, replace(NAME, project=uid))
    assert uid in db.inventory()[0][1].evidence
    db.set_enabled(False)
    assert db.forget(key)
    assert "曉琳".encode() not in db.path.read_bytes()
    assert not db.enabled and not db.inventory()


def test_live_library_conflict_and_manual_choice(db):
    from twobyteasr.studio.studio_text_tools import glossary_pairs
    from unittest.mock import patch

    remember(db)
    p = episode()
    data = {"aliases": [{"alias": "小林", "canonical": "筱琳"}]}
    with patch("subtitle_core.enabled_glossary_adjudication_evidence", return_value=data):
        live = dict(LIVE, glossary=glossary_pairs(p))
    batch = db.preview(p, **live)
    assert batch.rows and all("词库冲突 · 筱琳" in row.conflicts for row in batch.rows)
    with pytest.raises(Outdated):
        db.confirm(p, QUndoStack(), batch, [batch.rows[0].hit.proposal_id], confirmed=True, **live)
