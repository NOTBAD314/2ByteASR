"""Extra history coverage for the compact wire format and single-owner teardown."""
import copy
import threading
import gc
import weakref

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from tests.test_history_returns_to_every_step import app  # noqa: F401
from tests.test_history_tells_edits_from_upkeep import (
    apart_from_c7s_words, content, cut_again, head, MARK, moved, one_clock, opened, opened_now,
    prepared, read_cue_by_id, rewritten, ripple_ranges_command, save_project, shifted, split,
    text, timeline, word_receipt, workspace)
from twobyteasr.projects.edit_journal import readable
from twobyteasr.projects.compact_history import is_packed
from twobyteasr.timeline.studio_commands import SetCueTranslationCommand


def _read_before_simulation(saved):
    graph = saved["studio_state"]["editor_branch_journal_v1"]
    source = graph["nodes"][graph["head"]]["delta"]
    assert is_packed(source)
    expanded = readable(graph)["nodes"][graph["head"]]["delta"]
    graph["nodes"][graph["head"]]["delta"] = list(expanded)
    one_clock(saved)


def _old_file(path):
    # The legacy writer emitted plain records on every save, including
    # the second cut. unmarked() needs to see all the steps, not a mix
    # of visible notes and opaque compressed data.
    def expand(saved):
        graph = saved["studio_state"]["editor_branch_journal_v1"]
        decoded = readable(graph)
        for key, node in graph["nodes"].items():
            delta = decoded["nodes"][key]["delta"]
            assert not is_packed(delta)
            node["delta"] = list(delta)
    return rewritten(path, expand)


def cut_by_an_older_version(folder, monkeypatch):
    monkeypatch.setattr(timeline, "recover_caption_words", lambda *_args, **_options: 0)
    monkeypatch.setattr(timeline, "_heard_after_cut", lambda *_: ([], "no_complete_surviving_token"))
    project, stack = prepared(folder, True)
    seen = {head(project): content(project)}
    cue = read_cue_by_id(project, "c7")
    stack.push(ripple_ranges_command(project, [(cue.start_ms + 150, cue.end_ms + 600)]))
    seen[head(project)] = content(project)
    assert word_receipt(project, "c7")["words"] == []
    project = opened(rewritten(save_project(project, folder / "older.2byteproj"), _read_before_simulation))
    assert len(word_receipt(project, "c7")["words"]) == 6
    return project, workspace(project)[1], seen


@pytest.mark.parametrize("step", [lambda p: text(p, "c30", "別的一句"), lambda p: moved(p, "c7", 40), shifted, cut_again,
                                  lambda p: split(p, "c7")], ids=["another caption", "move", "shift", "cut again", "split"])
def test_words_taken_away_at_an_opening_do_not_lock_the_history(tmp_path, monkeypatch, step):
    with monkeypatch.context() as older:
        project, stack, seen = cut_by_an_older_version(tmp_path, older)
        stack.push(step(project))
        seen[head(project)] = content(project)
        stack.push(text(project, "c31", "最後一句"))
        seen[head(project)] = content(project)
        path = save_project(project, tmp_path / "saved.2byteproj")
    project, stack = opened_now(_old_file(path))
    assert not word_receipt(project, "c7")["words"]
    start, cut, later, end = seen
    for node in (later, cut, start, cut, later, end, start, later, cut, end, cut, start):
        assert stack.checkout(node)
        assert apart_from_c7s_words(content(project)) == apart_from_c7s_words(copy.deepcopy(seen[node]))
    whole = word_receipt(project, "c7")
    assert whole["words"] == seen[start]["studio_state"]["caption_timeline"]["instances"]["c7"]["words"]
    assert MARK not in whole        # 還沒剪，沒有什麼要記


@pytest.mark.parametrize("change", [
    lambda saved: saved["studio_state"]["caption_timeline"]["instances"]["c7"].update(needs_review="別的提示"),
    lambda saved: next(cue for cue in saved["cues"] if cue["id"] == "c7").update(end_ms=17030)], ids=["note", "time"])
def test_a_cut_caption_changed_elsewhere_is_still_not_overwritten(tmp_path, monkeypatch, change):
    with monkeypatch.context() as older:
        project, stack, seen = cut_by_an_older_version(tmp_path, older)
        stack.push(moved(project, "c7", 40))
        path = save_project(project, tmp_path / "saved.2byteproj")
    project, stack = opened_now(_old_file(path), change)
    kept = content(project)
    with pytest.raises(ValueError):
        stack.checkout(next(iter(seen)))
    assert content(project) == kept




def test_gc_releases_a_history_host_on_the_ui_thread(app, tmp_path):
    destroyed = []

    def exercise():
        project, stack = prepared(tmp_path, False)
        page = stack.page
        first = head(project)
        stack.push(text(project, 'c3', '歷史跳轉'))
        stack.undo()
        stack.redo()
        assert stack.checkout(first)
        for key, widget in [('page', page), ('stack', stack)]:
            widget.destroyed.connect(
                lambda *_, key=key: destroyed.append((key, threading.get_ident())), Qt.DirectConnection)
        app.processEvents()
        gc.collect()
        return weakref.ref(page), weakref.ref(stack)

    refs = exercise()
    thread = threading.Thread(target=gc.collect)
    thread.start()
    thread.join(5)
    assert not thread.is_alive()
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    gc.collect()
    assert all(ref() is None for ref in refs)
    assert sorted(destroyed) == [('page', threading.get_ident()), ('stack', threading.get_ident())]


def test_legacy_manual_empty_is_a_real_edit(tmp_path):
    project, stack = prepared(tmp_path, False)
    before = content(project)
    stack.push(SetCueTranslationCommand(project, "c12", ""))
    blank = content(project)
    record = blank["generation_metadata"]["translation_records"]["records"]["c12"]
    assert record["origin"] == "manual" and record["cleared"] and not record["text"]
    assert "c12" not in blank["generation_metadata"]["translations"]
    stack.undo()
    assert content(project) == before
    stack.redo()
    assert content(project) == blank
    from twobyteasr.projects.studio_project import load_project
    again = load_project(save_project(project, tmp_path / "blank.2byteproj"))
    assert content(again) == blank
