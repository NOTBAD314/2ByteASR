"""Cold and cancelled retries must not ask again for a paid or uncertain range."""
from types import SimpleNamespace
import json
import pytest

from tests.test_proofread_blocks import opened, texts
from tests.test_sentence_move_recovery import EMPTY, settle, wire, drop
from twobyteasr.glossary.terminology import GlossarySnapshot
from twobyteasr.providers import ai_journal
from twobyteasr.providers.ai_providers import AIProviderError
from twobyteasr.glossary import proofread_moves


def test_reopen_retains_exact_remaining_targets_without_sending_anything(opened, wire, monkeypatch):
    page, p = opened
    before = texts(p)
    page._snapshot = GlossarySnapshot()
    page._library_ids = page._selected_ids()
    wire.replies = [json.dumps({"moves": [drop(1)]}), "", TimeoutError(), "", ""]
    page._run(True, {"a", "b", "c", "d", "e"})
    settle(page)
    assert len(wire.posts) == 5
    assert set(page._pending_sentences) == {"b", "d", "e"} and page._uncertain_sentences == {"c"}
    assert p.studio_state['glossary_proofread_review']['rows']['a']['moves'][0]['kind'] == 'drop'
    page._clear_sentence_retry()
    page.retry_ai_button.hide()
    page._build_rows(p, start_checks=False)
    page._apply_filter()
    sheet = page._project_path
    page._project_path = sheet + ".copy"
    page._restore_sentence_retry()
    assert not page._pending_sentences and not page._uncertain_sentences
    page._project_path = sheet
    p.cues[3].start_ms += 1
    p.studio_state['locked_cue_ids'] = ['e']
    page._restore_sentence_retry()
    assert len(wire.posts) == 5 and texts(p) == before
    assert set(page._pending_sentences) == {"b"} and page._uncertain_sentences == {"c"}
    assert page.retry_ai_button.isVisibleTo(page)
    wire.replies = [EMPTY]
    monkeypatch.setattr(page, '_show_menu', lambda menu, pos: menu.actions()[0].trigger())
    page.retry_ai_button.click()
    settle(page)
    assert len(wire.posts) == 6 and len(wire.words) == 1 and texts(p) == before
    page._clear_sentence_retry()
    page._restore_sentence_retry()
    assert not page._pending_sentences and page._uncertain_sentences == {"c"}
    assert page._by_id["a"]["moves"][0]["kind"] == "drop"


@pytest.mark.parametrize("error", ["server_error","transient","read_timeout","connection"])
def test_a_new_page_does_not_replace_an_uncertain_submission_with_another(error, tmp_path, monkeypatch):
    file = tmp_path/"answers.sqlite3"
    monkeypatch.setattr(ai_journal, "path", lambda: file)
    fake = SimpleNamespace(endpoint={"provider": "custom", "model": "fixture", "url": "https://invalid.example/v1"})
    def take(keep):
        return ai_journal.take(keep,[{"role":"user","content":"合成问题"}],None,{},fake,"http",seconds=2)
    with ai_journal.asking("proofread_moves",project_id="doc",judge=False) as k:
        receipt=take(k)
        receipt.leaves()
        receipt.sent=ai_journal._unsure(error)
        receipt.failed(error)
    assert ai_journal.journal().summary()["states"]["unknown"]==1
    with pytest.raises(AIProviderError) as exc:
        with ai_journal.asking("proofread_moves",project_id="doc",judge=False) as k:
            take(k)
    assert exc.value.category=="submission_uncertain"
    with ai_journal.asking("proofread_moves",project_id="other",judge=False) as k:
        other=take(k)
        other.failed("cancelled")
    assert other.row!=receipt.row


def test_checkpoint_has_no_text_and_stale_worker_cannot_clear_newer_failure(opened, tmp_path, monkeypatch):
    from twobyteasr.glossary import sentence_review_checkpoint as cp
    # Corrupt only this case's database. The other cases exercise the real cache location.
    monkeypatch.setattr(cp, "path", lambda: tmp_path / "crash.sqlite3")
    page,p=opened
    lines=proofread_moves.request_lines(page,["a","b"])
    old=cp.SentenceRun(p,page._project_path,lines)
    old.start(1)
    old.finish()
    pending,uncertain=cp.restore(p,page._project_path,lines)
    assert pending=={"b"} and uncertain=={"a"}
    new=cp.SentenceRun(p,page._project_path,lines[1:])
    new.start(1)
    result=proofread_moves.SentenceFailures()
    result.completed.add("b")
    old.settle(result)
    new.finish()
    assert cp.restore(p,page._project_path,lines)==(set(),{"a","b"})
    raw=cp.path().read_bytes()
    assert all(line[-1].encode() not in raw for line in lines)
    assert str(page._project_path).encode() not in raw
    cp.path().write_bytes(b"broken cache")
    assert cp.restore(p,page._project_path,lines)==(set(),set())
    assert cp.path().read_bytes()==b"broken cache"


def test_changed_batch_cannot_replace_unknown_or_active_owners(opened):
    from twobyteasr.glossary import sentence_review_checkpoint as cp
    page, p = opened
    lines = proofread_moves.request_lines(page, ["a", "b", "c"])
    first = cp.SentenceRun(p, page._project_path, lines[:2])
    first.start(2)
    other = cp.SentenceRun(p, page._project_path, lines)
    assert other.blocked == {"a", "b"} and other.lines == [lines[2]]
    other.finish()
    first.finish()
    assert cp.restore(p, page._project_path, lines) == ({"c"}, {"a", "b"})
    changed = cp.SentenceRun(p, page._project_path, lines)
    assert changed.blocked == {"a", "b"} and changed.lines == [lines[2]]
    changed.finish()
    assert cp.restore(p, page._project_path, lines) == ({"c"}, {"a", "b"})


def test_claim_must_still_be_held_when_the_request_starts(opened):
    import sqlite3
    from twobyteasr.glossary import sentence_review_checkpoint as cp
    page,p = opened
    lines=proofread_moves.request_lines(page,["a","b"])
    run=cp.SentenceRun(p,page._project_path,lines)
    with sqlite3.connect(cp.path()) as db:
        db.execute("UPDATE pending SET request='replacement' WHERE request=? AND position=1",(run.run,))
    run.start(2)
    assert run.error


@pytest.mark.parametrize("kind", ["locked", "damaged", "future", "io"])
def test_unreadable_answers_never_permit_a_second_submission(kind, tmp_path, monkeypatch):
    import sqlite3
    file = tmp_path / "answers.sqlite3"
    monkeypatch.setattr(ai_journal, "path", lambda: file)
    adapter = SimpleNamespace(endpoint={"model":"unit", "url":"https://invalid.example/v1"})
    def begin():
        with ai_journal.asking("proofread_moves", project_id="doc", judge=False) as keep:
            return ai_journal.take(keep, [{"role":"user","content":"回执"}], None, {}, adapter, "http", seconds=1)
    ticket = begin()
    ticket.leaves()
    ticket.failed("server_error")
    book = ai_journal.journal()
    before = book.summary()
    assert before["states"]["unknown"] == 1
    problems = dict(locked=sqlite3.OperationalError("database is locked"),
                    damaged=sqlite3.DatabaseError("file is not a database"),
                    future=ai_journal.NewerRecord(), io=OSError("read failed"))
    def fail(*args, **kwargs):
        raise problems[kind]
    monkeypatch.setattr(book, "ask", fail)
    monkeypatch.setattr(book, "renew", lambda: pytest.fail("do not remove the existing receipt"))
    with pytest.raises(AIProviderError) as exc:
        begin()
    assert exc.value.category == "submission_uncertain"
    assert book.summary() == before


def test_an_actual_damaged_answer_database_is_not_replaced_on_first_use(tmp_path, monkeypatch):
    file = tmp_path / "answers.sqlite3"
    file.write_bytes(b"broken DB")
    monkeypatch.setattr(ai_journal, "path", lambda: file)
    adapter = SimpleNamespace(endpoint={"model":"unit", "url":"https://invalid.example/v1"})
    with pytest.raises(AIProviderError) as exc:
        with ai_journal.asking("proofread_moves", project_id="doc", judge=False) as keep:
            ai_journal.take(keep, [{"role":"user","content":"已检查"}], None, {}, adapter, "http", seconds=1)
    assert exc.value.category == "submission_uncertain"
    assert file.read_bytes() == b"broken DB"
    assert not list(tmp_path.glob("*damaged*"))


@pytest.mark.parametrize("field, value", [
    ("speaker_id", "other"), ("text", "手工改词"), ("text", ""), ("start_ms", 20), ("end_ms", 2100)])
def test_an_old_page_cannot_nominate_a_changed_line_even_if_pending_digest_matches(opened, field, value):
    from twobyteasr.glossary import sentence_review_checkpoint as cp
    page, p = opened
    lines = proofread_moves.request_lines(page, ["a","b","c"])
    run = cp.SentenceRun(p, page._project_path, lines)
    run.start(1)
    run.finish()
    setattr(p.cues[0], field, value)
    setattr(p.cues[1], field, value)
    assert cp.restore(p, page._project_path, lines) == ({"c"}, set())


def test_open_task_recovers_only_new_project_while_cancelled_worker_is_draining(opened, wire, monkeypatch, tmp_path):
    from copy import deepcopy
    from threading import Event
    from PySide6.QtTest import QTest
    from twobyteasr.glossary import sentence_review_checkpoint as cp
    from twobyteasr.projects.studio_project import save_project, load_project

    page, previous = opened
    page._snapshot = GlossarySnapshot()
    page._library_ids = page._selected_ids()
    new_path = tmp_path / "another.2byteproj"
    save_project(deepcopy(previous), new_path)
    project = load_project(new_path)
    record = cp.SentenceRun(project, new_path, proofread_moves.request_lines(page, ["b","c"]))
    record.start(1)
    record.finish()
    started, release = Event(), Event()
    def earlier():
        started.set()
        assert release.wait(8)
        return json.dumps({"moves":[drop(1)]})
    wire.replies = [earlier]
    page._run(True, {"a"})
    try:
        for _ in range(350):
            QTest.qWait(10)
            if started.is_set():
                break
        assert started.is_set()
        monkeypatch.setattr(page, "_read_snapshot_later", lambda callback: None)
        page.open_task(str(new_path), project)
        QTest.qWait(80)
        assert page._worker is not None and page._worker.token.is_cancelled
        assert page._uncertain_sentences == {"b"} and set(page._pending_sentences) == {"c"}
    finally:
        release.set()
        settle(page)
    assert len(wire.posts) == 1
    assert page._uncertain_sentences == {"b"} and set(page._pending_sentences) == {"c"}
    assert not page._by_id["a"].get("moves")
