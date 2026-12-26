"""跳到歷史某一步之前會先核對內容。程式自己會改的東西不算「在歷史之外改過」，真正的內容仍然算。

程式自己會改的有：重畫計數、讓位給下一位說話人而提早的收尾、打開工程時補上的譯文上下文、
移動字幕後留在逐字記錄裡的顯示區間、打開時找回的逐字時間，還有只改了顯示文字、後來才寫進譯文記錄的翻譯。
"""
import copy
from types import SimpleNamespace

import pytest

from tests.test_history_returns_to_every_step import (
    BOTH, app, content, head, prepared, recording, split, there_and_back, workspace)  # noqa: F401
from tests.test_managed_recognition_project_20261207 import opened
from twobyteasr.projects import edit_journal, edit_journal_replay
from twobyteasr.projects.document_read import read_cue_by_id
from twobyteasr.projects.studio_project import load_project, save_project
from twobyteasr.subtitle_rules import subtitle_translation as translation
from twobyteasr.studio.studio_bilingual import ManualTranslationCommand
from twobyteasr.timeline import studio_commands as commands
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command

NOTE = "display_handoff"


def text(project, key, value):
    return commands.SetCueFieldsCommand(project, key, {"text": value}, "字幕")


def reopened(project, folder, managed):
    path = save_project(project, folder / "again.2byteproj")
    project = opened(path) if managed else load_project(path)
    return project, workspace(project)[1]


# ---- 重畫計數 ------------------------------------------------------------------

@BOTH
def test_a_saved_project_with_old_paint_counts_can_be_navigated(tmp_path, managed):
    """舊版存下的歷史裡就有重畫計數；復原、重做、存檔再打開之後，每一步都還到得了。"""
    project, stack = prepared(tmp_path, managed)
    seen = {head(project): content(project)}
    for value in ("改過的文字", "再改一次", "改第三次"):
        stack.push(text(project, "c3", value))
        seen[head(project)] = content(project)
        stack.undo()
        stack.redo()
    records = [record for node in edit_journal.journal_nodes(project.studio_state[edit_journal.KEY]) for record in node[1]["delta"]]
    assert any(record[0][-1] == "appearance_generation" for record in records)
    project, stack = reopened(project, tmp_path, managed)
    for node in [*seen, *reversed(seen)]:
        assert head(project) == node or stack.checkout(node)
        assert content(project) == seen[node]


@BOTH
def test_a_caption_that_was_repainted_can_still_be_taken_out_whole(tmp_path, managed):
    """切開時整句記進歷史。那一半後來改過字又復原，只有計數不同，仍然可以跳回切開之前。"""
    project, stack = prepared(tmp_path, managed)
    start, before = head(project), content(project)
    stack.push(split(project, "c10"))
    halves, after = head(project), content(project)
    right = next(cue.id for cue in project.cues if cue.id.startswith("c10-split-"))
    stack.push(text(project, right, "後半句"))
    stack.undo()
    assert content(project) == after
    assert stack.checkout(start) and content(project) == before
    assert stack.checkout(halves) and content(project) == after


def test_only_captions_that_look_different_are_painted_again(tmp_path):
    project, stack = prepared(tmp_path, False)
    start = head(project)
    stack.push(text(project, "c3", "改過的文字"))
    stack.undo()
    stack.redo()
    counts = {cue.id: cue.appearance_generation for cue in project.cues}
    stack.checkout(start)
    now = {cue.id: cue.appearance_generation for cue in project.cues}
    assert now.pop("c3") > counts.pop("c3") and now == counts


# ---- 讓位給下一位說話人 ----------------------------------------------------------

def giving_way(project):
    return [cue.id for cue in project.cues if cue.transform.get(NOTE)]


@BOTH
def test_a_jump_leaves_every_caption_that_gives_way_alone(tmp_path, managed):
    project, stack = prepared(tmp_path, managed, overlaps=True)
    there_and_back(project, stack, "text", first_undo=False)
    there_and_back(project, stack, "delete", first_undo=False)


@BOTH
def test_the_note_of_a_newly_shortened_caption_is_part_of_the_step(tmp_path, managed):
    """刪掉相距很遠的兩句，中間的字幕會重新讓位；這也要記進那一步，跳回去才會一模一樣。"""
    project, stack = prepared(tmp_path, managed, overlaps=True)
    start, before = head(project), content(project)
    stack.push(commands.delete_cues_command(project, {"c13", "c50"}))
    end, after = head(project), content(project)
    assert stack.checkout(start) and content(project) == before
    assert stack.checkout(end) and content(project) == after


def caption(start=1000, end=3000, note=None):
    return {"id": "a", "start_ms": start, "end_ms": end, "text": "字", "speaker_id": "S00", "transform": {NOTE: note} if note else {}}


def note(start, base, shown, **more):
    return {"version": "editorial-handoff-v1", "base_display_interval_ms": [start, base],
            "display_interval_ms": [start, shown], "adjustment_ms": shown - base, "successor_id": "b", **more}


def recorded(before, after):
    out = []
    edit_journal.changes({"cues": [before]}, {"cues": [after]}, [], out)
    return out


FULL, SHORT = caption(), caption(end=2900, note=note(1000, 3000, 2900))
LONGER, LONGER_SHORT = caption(end=3500), caption(end=3400, note=note(1000, 3500, 3400))
MOVED_SHORT = caption(start=1200, end=3100, note=note(1200, 3200, 3100))


@pytest.mark.parametrize("now, step, result", [
    # 沒有差別：和記錄的一模一樣。
    (SHORT, (SHORT, FULL), FULL),
    (FULL, (FULL, SHORT), SHORT),
    # 記錄時讓位，現在沒有讓位，反過來也一樣。
    (FULL, (SHORT, LONGER), LONGER),
    (SHORT, (FULL, LONGER), LONGER),
    (SHORT, (FULL, LONGER_SHORT), LONGER_SHORT),
    # 前後都讓位時只記下改變的幾項；字幕自己的收尾仍然看得出來。
    (FULL, (SHORT, LONGER_SHORT), LONGER),
    (FULL, (SHORT, MOVED_SHORT), caption(start=1200, end=3200)),
])
def test_a_different_way_of_giving_way_is_not_an_edit(now, step, result):
    data = {"cues": [copy.deepcopy(now)]}
    edit_journal_replay.replay_step(data, recorded(*step), False)
    assert data["cues"] == [result]
    data = {"cues": [copy.deepcopy(now)]}
    edit_journal_replay.replay_step(data, recorded(*step[::-1]), True)
    assert data["cues"] == [result]


@pytest.mark.parametrize("now", [caption(end=2900), caption(end=2850, note=note(1000, 2950, 2850)), caption(end=3100)])
@pytest.mark.parametrize("then", [FULL, SHORT])
def test_a_caption_whose_own_end_was_changed_elsewhere_is_not_overwritten(now, then):
    if now["end_ms"] == then["end_ms"]:
        now = {**now, "end_ms": 2899}
    data = {"cues": [copy.deepcopy(now)]}
    with pytest.raises(ValueError):
        edit_journal_replay.replay_step(data, recorded(then, LONGER), False)
    with pytest.raises(ValueError):
        edit_journal_replay.replay_step(data, [[["cues"], [then], [], 0]], False)
    assert data == {"cues": [now]}


# ---- 譯文的上下文 ---------------------------------------------------------------

CONTEXT = edit_journal_replay.CONTEXT


def records(project):
    return translation.records_of(project)


def test_a_merge_says_what_its_translation_was_read_next_to(tmp_path):
    project, stack = prepared(tmp_path, False)
    stack.push(commands.merge_cues_command(project, ["c24", "c27"]))
    record = records(project)["c24"]
    source = translation.translation_context_source(project)
    assert record["source_context_identity"] == translation.context_identity(source, "c24", 3)
    assert translation.statuses(project)["c24"] in (translation.DONE, translation.MANUAL)
    stack.push(text(project, "c25", "旁邊那句改了"))
    assert translation.statuses(project)["c24"] == translation.NEEDS_UPDATE


def test_opening_a_project_leaves_translations_that_wait_for_an_update_alone(tmp_path):
    project, stack = prepared(tmp_path, False)
    stack.push(split(project, "c10"))
    before = copy.deepcopy(records(project))
    halves = [key for key, record in before.items() if record.get("split_estimate")]
    assert len(halves) == 2
    translation.prepare_context_dependencies(project)
    assert {key: records(project)[key] for key in halves} == {key: before[key] for key in halves}
    assert all(records(project)[key].get("source_context_identity") for key in before if key not in halves)


@BOTH
@pytest.mark.parametrize("name", ["split", "merge"])
def test_a_context_filled_in_by_an_older_version_does_not_lock_the_history(tmp_path, monkeypatch, name, managed):
    """舊版切開、合併寫下的譯文沒有上下文，打開時才補進工程；歷史裡的那一份仍然沒有。"""
    project, stack = prepared(tmp_path, managed)
    start, before = head(project), content(project)
    with monkeypatch.context() as older:
        older.setattr(translation, "_observed_context", lambda *_: {})
        stack.push(split(project, "c10") if name == "split" else commands.merge_cues_command(project, ["c24", "c27"]))
    end, touched = head(project), "c10" if name == "split" else "c24"
    source = translation.translation_context_source(project)
    for key in [key for key in records(project) if key.startswith(touched)]:
        assert "source_context_identity" not in records(project)[key]
        records(project)[key].update(translation._observed_context(source, key))
    project, stack = reopened(project, tmp_path, managed)
    assert stack.checkout(start) and content(project) == before
    assert stack.checkout(end)
    assert stack.checkout(start) and content(project) == before


def translated(**context):
    return {"generation_metadata": {"translation_records": {"records": {"a": {"text": "line", **context}}}}}


def context(identity, basis):
    return dict(zip(CONTEXT, (identity, 3, basis)))


OBSERVED, EDITED = context("x", translation.OBSERVED_CONTEXT), context("y", "manual_edit_revision")


@pytest.mark.parametrize("now, then, later, result", [
    ({}, OBSERVED, EDITED, EDITED),                 # 歷史裡補過，現在還沒補
    (OBSERVED, {}, EDITED, EDITED),                 # 現在補過，歷史裡沒有
    (context("z", translation.OBSERVED_CONTEXT), OBSERVED, EDITED, EDITED),     # 兩次補的不同
    (EDITED, EDITED, OBSERVED, OBSERVED),
    ({}, OBSERVED, context("x", "manual_edit_revision"), {}),   # 記錄裡看不出是哪個上下文：留給下次打開時補
])
def test_a_filled_in_context_gives_way_to_the_recorded_one(now, then, later, result):
    out = []
    edit_journal.changes(translated(**then), translated(**later), [], out)
    data = translated(**now)
    edit_journal_replay.replay_step(data, out, False)
    assert data == translated(**result)


@pytest.mark.parametrize("now", [context("z", "manual_edit_revision"), context("z", "request_snapshot")])
def test_a_context_from_a_real_edit_is_not_overwritten(now):
    out = []
    edit_journal.changes(translated(**OBSERVED), translated(**EDITED), [], out)
    with pytest.raises(ValueError):
        edit_journal_replay.replay_step(translated(**now), out, False)


# ---- 逐字記錄裡的顯示區間 ----------------------------------------------------------

def receipt(**more):
    return {"studio_state": {"caption_timeline": {"instances": {"a": {"words": [1], **more}}}}}


@pytest.mark.parametrize("now, then", [
    ({"display_interval": [0, 9], "word_clock_offset_ms": 0}, {}), ({}, {"display_interval": [0, 9], "word_clock_offset_ms": 0}),
    ({"display_interval": [0, 8]}, {"display_interval": [0, 9]}), ({"word_clock_offset_ms": 0}, {"display_interval": [0, 9]})])
def test_where_a_moved_caption_was_last_shown_is_not_an_edit(now, then):
    out, later = [], {"display_interval": [5, 14], "word_clock_offset_ms": 5}
    edit_journal.changes(receipt(**then), receipt(**later), [], out)
    data = receipt(**now)
    edit_journal_replay.replay_step(data, out, False)
    words = data["studio_state"]["caption_timeline"]["instances"]["a"]
    assert words.pop("display_interval", [5, 14]) == [5, 14]       # 沒有任何地方讀它，沒有就不補
    assert words == {"words": [1], "word_clock_offset_ms": 5}
    whole = [[["studio_state", "caption_timeline", "instances", "a"], [receipt(**then)["studio_state"]["caption_timeline"]["instances"]["a"]], []]]
    data = receipt(**now)
    edit_journal_replay.replay_step(data, whole, False)
    assert data["studio_state"]["caption_timeline"]["instances"] == {}


def test_words_that_really_moved_are_not_overwritten():
    out = []
    edit_journal.changes(receipt(), receipt(word_clock_offset_ms=5), [], out)
    with pytest.raises(ValueError):
        edit_journal_replay.replay_step(receipt(word_clock_offset_ms=3), out, False)
    with pytest.raises(ValueError):
        edit_journal_replay.replay_step(receipt(words=[2]), [[["studio_state", "caption_timeline", "instances", "a"], [{"words": [1]}], []]], False)


# ---- 打開時找回的逐字時間 ----------------------------------------------------------

def word_receipt(project, key):
    return content(project)["studio_state"]["caption_timeline"]["instances"][key]


def moved(project, key, by):
    cue = read_cue_by_id(project, key)
    return commands.EditCueIntervalsCommand(project, {key: SimpleNamespace(
        start_ms=cue.start_ms + by, end_ms=cue.end_ms + by, speaker_id=cue.speaker_id)})


def test_words_found_at_an_opening_do_not_lock_the_steps_before_it(tmp_path):
    """剪掉一句的大半之後，剩下的部分沒有完整的字；打開工程時又從識別結果找回來。"""
    project, stack = prepared(tmp_path, True)
    seen = {head(project): content(project)}
    cue = read_cue_by_id(project, "c7")
    for command in (lambda: ripple_ranges_command(project, [(cue.start_ms + 150, cue.end_ms + 600)]), lambda: moved(project, "c7", 40)):
        stack.push(command())
        seen[head(project)] = content(project)
        assert not word_receipt(project, "c7")["words"]
    project, stack = reopened(project, tmp_path, True)
    assert word_receipt(project, "c7")["words"] and word_receipt(project, "c7")["word_recovery"]
    start, cut, later = seen
    for node in (cut, start, later, start, cut):
        assert stack.checkout(node) and content(project) == seen[node]


def test_a_step_made_with_found_words_gets_them_back(tmp_path):
    project, stack = prepared(tmp_path, True)
    start, before = head(project), content(project)
    cue = read_cue_by_id(project, "c7")
    stack.push(ripple_ranges_command(project, [(cue.start_ms + 150, cue.end_ms + 600)]))
    project, stack = reopened(project, tmp_path, True)
    stack.push(moved(project, "c7", 40))
    end, after = head(project), content(project)
    assert after["studio_state"]["caption_timeline"]["instances"]["c7"]["words"]
    assert stack.checkout(start) and content(project) == before
    assert stack.checkout(end) and content(project) == after


def test_words_changed_elsewhere_are_not_taken_for_found_ones(tmp_path):
    project, stack = prepared(tmp_path, False)
    start = head(project)
    stack.push(moved(project, "c7", 40))
    stack.push(ripple_ranges_command(project, [(read_cue_by_id(project, "c7").start_ms + 150, read_cue_by_id(project, "c7").end_ms + 600)]))
    held = project.studio_state["caption_timeline"]["instances"]["c7"]
    held["words"], held["word_alignment"] = [dict(text="今天", char_start=0, char_end=2, start_ms=1, end_ms=2, evidence_ref="segment:7")], "exact_token_text"
    kept = content(project)
    with pytest.raises(ValueError):
        stack.checkout(start)
    assert content(project) == kept


# ---- 只改了顯示文字的翻譯 ----------------------------------------------------------

@pytest.mark.parametrize("name", ["delete", "split", "by hand"])
def test_a_translation_adopted_by_its_record_later_does_not_lock_the_history(tmp_path, name):
    """助手改譯文時只寫顯示的那一份；打開譯文視窗或工程時，譯文記錄才跟上。"""
    project, stack = prepared(tmp_path, False)
    stack.push(commands.SetCueTranslationCommand(project, "c12", "a better line"))
    written, before = head(project), content(project)
    stack.push({"delete": lambda: commands.delete_cues_command(project, {"c12"}), "split": lambda: split(project, "c12"),
                "by hand": lambda: ManualTranslationCommand(project, read_cue_by_id(project, "c12"), "mine")}[name]())
    end, after = head(project), content(project)
    stack.checkout(written)
    translation.migrate(project)
    assert records(project)["c12"]["text"] == "a better line"
    assert stack.checkout(end) and content(project) == after
    assert stack.checkout(written)
    assert content(project)["generation_metadata"]["translations"] == before["generation_metadata"]["translations"]


@pytest.mark.parametrize("name", ["set_manual", "command"])
def test_a_translation_written_by_hand_elsewhere_is_not_overwritten(tmp_path, name):
    project, stack = prepared(tmp_path, False)
    start = head(project)
    stack.push(commands.delete_cues_command(project, {"c12"}))
    end = head(project)
    stack.checkout(start)
    if name == "set_manual":
        translation.set_manual(project, "c12", "mine")
    else:
        ManualTranslationCommand(project, read_cue_by_id(project, "c12"), "mine").redo()
    kept = content(project)
    with pytest.raises(ValueError):
        stack.checkout(end)
    assert content(project) == kept


def test_the_log_of_translation_runs_does_not_hold_a_step_back():
    """最近五十次的紀錄滿了以後，多寫一次就整份往前移；它不是內容。"""
    log = [{"at": str(n)} for n in range(6)]
    data = {"generation_metadata": {"translation_records": {"history": log[1:6]}}, "effects": {"a": 1}}
    step = [[[*edit_journal_replay.TRANSLATIONS, "history", n], [log[n - 1]], [log[n]]] for n in range(1, 5)]
    edit_journal_replay.replay_step(data, [*step, [["effects", "a"], [1], [2]]], False)
    assert data["generation_metadata"]["translation_records"]["history"] == log[1:6] and data["effects"] == {"a": 2}
