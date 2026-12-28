"""跳到歷史某一步之前會先核對內容。程式自己會改的東西不算「在歷史之外改過」，真正的內容仍然算。

程式自己會改的有：重畫計數、讓位給下一位說話人而提早的收尾、打開工程時補上的譯文上下文、
移動字幕後留在逐字記錄裡的顯示區間、打開時找回的逐字時間、舊版放錯而在打開時拿掉的逐字時間，
還有只改了顯示文字、後來才寫進譯文記錄的翻譯。
"""
import copy
import itertools
import json
from types import SimpleNamespace

import pytest

from tests.test_history_returns_to_every_step import (
    BOTH, app, content, head, prepared, recording, split, there_and_back, workspace)  # noqa: F401
from tests.studio_layers import studio
from tests.test_managed_recognition_project_20261207 import opened
from tests.test_w2e_object_mask_and_tracking import await_gui
from twobyteasr.caption_style.visual_snapshot import build_visual_cue_snapshot
from twobyteasr.exports.export_issues import empty_version
from twobyteasr.exports.export_issues_ui import ConfirmEmptySourceCommand
from twobyteasr.projects import edit_journal, edit_journal_replay
from twobyteasr.projects.document_read import read_cue_by_id, read_cues
from twobyteasr.projects.studio_project import StudioCue, load_project, save_autosave_revision, save_project
from twobyteasr.projects.studio_runtime_state import state_for
from twobyteasr.rendering.advanced_preview import AdvancedPreviewIdentity, AdvancedPreviewStateMachine
from twobyteasr.rendering.caption_playback_cache import materialize_captions
from twobyteasr.subtitle_rules import subtitle_translation as translation
from twobyteasr.studio.studio_bilingual import ManualTranslationCommand
from twobyteasr.timeline import studio_caption_timeline as timeline
from twobyteasr.timeline import studio_commands as commands
from twobyteasr.timeline.caret_split import caret_split_command, plan_caret_cut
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


def everything(project):
    """連重畫計數也算在內。"""
    return content(project), counts(project)


def counts(project):
    return {cue.id: cue.appearance_generation for cue in read_cues(project)}


@BOTH
@pytest.mark.parametrize("overlaps", [False, True], ids=["", "overlaps"])
def test_a_jump_brings_the_repaint_counts_back(tmp_path, managed, overlaps):
    """跳回同一步，整份工程和當時一樣，計數也一樣。"""
    project, stack = prepared(tmp_path, managed, overlaps)
    seen = {head(project): everything(project)}
    for step in (lambda: text(project, "c3", "改過的文字"),
                 lambda: commands.SetCueFieldsCommand(project, "c3", {"appearance_override": {"font_size": 60}}, "樣式"),
                 lambda: split(project, "c10"),
                 lambda: commands.delete_cues_command(project, {"c3"}),
                 lambda: text(project, "c20", "另一句也改了")):
        stack.push(step())
        seen[head(project)] = everything(project)
    assert len({tuple(count.items()) for _, count in seen.values()}) > 3
    for node in [*seen, *reversed(seen), *list(seen)[::2]]:
        assert head(project) == node or stack.checkout(node)
        assert everything(project) == seen[node]


def test_a_jump_leaves_the_counts_of_other_captions_alone(tmp_path):
    """復原、重做讓計數往上加。之後的跳轉只放回那幾步碰過的字幕的計數。"""
    project, stack = prepared(tmp_path, False)
    start, before = head(project), counts(project)
    stack.push(text(project, "c3", "改過的文字"))
    first = head(project)
    stack.push(text(project, "c5", "另一句也改了"))
    stack.undo()
    stack.redo()
    raised = counts(project)
    assert raised["c5"] > before["c5"] + 1
    assert stack.checkout(first) and counts(project) == {**raised, "c5": before["c5"]}
    assert stack.checkout(start) and counts(project) == before


def test_a_late_picture_of_another_branch_is_not_shown_for_the_same_count(tmp_path):
    """兩條分支上的同一句可以有一樣的計數。預覽看的是畫面內容，不會把另一條分支的畫面拿來用。"""
    project, stack = prepared(tmp_path, False)
    start, state, pictures = head(project), AdvancedPreviewStateMachine(), {}
    for size in (60, 80):
        stack.push(commands.SetCueFieldsCommand(project, "c3", {"appearance_override": {"font_size": size}}, "樣式"))
        picture = AdvancedPreviewIdentity.from_snapshot(build_visual_cue_snapshot(project, "c3"), width=640, height=360, motion_time_ms=300)
        pictures[head(project)] = picture, state.select(picture, cache_hit=False)
        stack.checkout(start)
    (first, asked), (second, _) = pictures.values()
    assert first.appearance_generation == second.appearance_generation
    assert first.snapshot_hash != second.snapshot_hash and first.request_key != second.request_key
    assert not state.publish_ready(first, state.generation, "first.png")
    # Back on the first branch the picture is asked for again. The old answer still does not count.
    stack.checkout(next(iter(pictures)))
    again = AdvancedPreviewIdentity.from_snapshot(build_visual_cue_snapshot(project, "c3"), width=640, height=360, motion_time_ms=300)
    assert (again.snapshot_hash, again.appearance_generation) == (first.snapshot_hash, first.appearance_generation)
    generation = state.select(again, cache_hit=False)
    assert generation > asked and not state.publish_ready(first, generation, "first.png")
    assert state.publish_ready(again, generation, "again.png")


# ---- 跳轉之後的畫面與自動存檔 ----------------------------------------------------

def looks(cues):
    return {cue.id: (cue.text, cue.start_ms, cue.end_ms, dict(cue.appearance_override)) for cue in cues}


@BOTH
def test_the_canvas_and_the_autosave_have_the_captions_of_the_step(tmp_path, managed):
    """兩者讀的都是剪輯頁手上的那份快照。跳轉之後，那份快照不能還是跳轉之前的字幕。"""
    project = recording(False)
    if managed:
        project = opened(save_project(project, tmp_path / "work.2byteproj"))
    page, stack = workspace(project)
    seen, shown, untouched = {head(project): content(project)}, None, set()
    for step in (lambda: text(project, "c3", "改過的文字"),
                 lambda: commands.SetCueFieldsCommand(project, "c5", {"appearance_override": {"font_size": 60}}, "樣式"),
                 lambda: commands.delete_cues_command(project, {"c7"})):
        stack.push(step())
        seen[head(project)] = content(project)
    for number, node in enumerate([*seen, *reversed(seen)]):
        assert head(project) == node or stack.checkout(node)
        captions = looks(read_cues(project))
        render = page._revision_store.materialize_render()
        shown, _, _ = materialize_captions(render, shown)
        assert looks(shown.project.cues) == captions
        untouched.update(id(cue) for cue in render.timeline_cues or render.cues if cue.id == "c20")
        revision = page._revision_store.refresh_persistence(number + 1)
        file, _ = save_autosave_revision(revision, tmp_path / "work.2byteproj", tmp_path / "autosaves")
        recovered = load_project(file)
        assert head(recovered) == node and looks(recovered.cues) == captions
    assert len(untouched) == 1      # a caption no step has touched is not prepared again


def test_the_whole_studio_page_shows_the_step(tmp_path, monkeypatch):
    """字幕列表、編輯框與時間軸都換成那一步的字幕，選取的那一列也還在。"""
    with studio(tmp_path, monkeypatch, cues=[StudioCue(f"c{n}", n * 1500, n * 1500 + 1200, f"第{n}句") for n in range(8)]) as page:
        project, stack = page.project, page.undo_stack
        painted = set()
        page.cue_model.dataChanged.connect(lambda first, last, *_: painted.update(range(first.row(), last.row() + 1)))
        page.select_cue("c4")
        steps = {head(project): looks(read_cues(project))}
        for step in (lambda: text(project, "c4", "改過的文字"),
                     lambda: commands.SetCueFieldsCommand(project, "c2", {"start_ms": 3200, "end_ms": 4000}, "時間"),
                     lambda: commands.delete_cues_command(project, {"c6"})):
            stack.push(step())
            steps[head(project)] = looks(read_cues(project))

        def shown():
            rows = [page.cue_model.cue_at(row) for row in range(page.cue_model.rowCount())]
            return looks(rows), looks(page.timeline._timeline_cue_by_id.values()), page.subtitle_edit_input.toPlainText()

        for node in (*reversed(steps), *steps):
            if head(project) == node:
                continue
            painted.clear()
            earlier = steps[head(project)]
            assert stack.checkout(node)
            expected = steps[node], steps[node], steps[node]["c4"][0]
            await_gui(lambda: shown() == expected, shown)
            row = page.cue_model.row_for_cue_id
            assert {row(key) for key in earlier.keys() & steps[node].keys() if earlier[key] != steps[node][key]} <= painted
            assert page.cue_table.currentIndex().row() == row("c4")


@BOTH
def test_a_jump_leaves_the_captions_that_are_empty_on_purpose_confirmed(tmp_path, managed):
    """「這句是故意留空的」是使用者的決定。跳轉不會拿掉它，不論跳過的步驟和那句有沒有關係。"""
    project = recording(False)
    confirmed = {key: {"input_version": "x", "disposition": "intentional_empty"} for key in ("c5", "c7")}
    project.studio_state["intentional_empty_sources"] = copy.deepcopy(confirmed)
    if managed:
        project = opened(save_project(project, tmp_path / "work.2byteproj"))
    stack = workspace(project)[1]
    steps = [head(project)]
    for command in (text(project, "c3", "改過的文字"), commands.delete_cues_command(project, {"c20"})):
        stack.push(command)
        steps.append(head(project))
    for place in (0, 1, 2, 0, 2, 1):
        assert stack.checkout(steps[place])
        assert project.studio_state["intentional_empty_sources"] == confirmed


@BOTH
@pytest.mark.parametrize("then", ["edit", "edit and undo", "delete"])
def test_a_confirmation_that_an_edit_took_away_does_not_lock_the_history(tmp_path, managed, then):
    """先確認一句是故意留空的，之後又改了它：程式會拿掉確認，歷史裡沒有記。每一步仍然到得了。"""
    project, stack = prepared(tmp_path, managed)
    stack.push(text(project, "c5", ""))
    seen = {head(project): content(project)}
    stack.push(ConfirmEmptySourceCommand(project, "c5"))
    confirmed = head(project)
    seen[confirmed] = content(project)
    stack.push(commands.delete_cues_command(project, {"c5"}) if then == "delete" else text(project, "c5", "其實有說話"))
    seen[head(project)] = content(project)
    if then == "edit and undo":
        stack.undo()
    assert "c5" not in project.studio_state["intentional_empty_sources"]

    def captions(payload):
        payload = copy.deepcopy(payload)
        payload["studio_state"].pop("intentional_empty_sources", None)
        return payload
    for node in (*seen, *reversed(seen), confirmed):
        assert head(project) == node or stack.checkout(node)
        assert captions(content(project)) == captions(seen[node])
    # Taken forward again, the step confirms the caption again, and an export goes by it.
    assert stack.checkout(next(iter(seen))) and stack.checkout(confirmed)
    assert (project.studio_state["intentional_empty_sources"]["c5"]["input_version"]
            == empty_version(project, read_cue_by_id(project, "c5")))


def test_another_confirmation_than_the_one_in_the_history_is_not_overwritten(tmp_path):
    project, stack = prepared(tmp_path, False)
    stack.push(text(project, "c5", ""))
    before = head(project)
    stack.push(ConfirmEmptySourceCommand(project, "c5"))
    project.studio_state["intentional_empty_sources"]["c5"]["input_version"] = "another"
    with pytest.raises(ValueError):
        stack.checkout(before)
    assert project.studio_state["intentional_empty_sources"]["c5"]["input_version"] == "another"


@BOTH
@pytest.mark.parametrize("step, touched", [
    (lambda project: text(project, "c3", "改過的文字"), {"c3"}),
    (lambda project: commands.SetCueTranslationCommand(project, "c3", "another line"), {"c3"}),
    (lambda project: commands.delete_cues_command(project, {"c3", "c5"}), {"c3", "c5"}),
], ids=["text", "translation", "delete"])
def test_only_translations_under_way_for_the_captions_of_the_steps_are_out_of_date(tmp_path, managed, step, touched):
    """翻譯進行到一半時跳轉：只有那幾步動到的字幕，送回來的譯文才算過期。"""
    project, stack = prepared(tmp_path, managed)
    stack.push(text(project, "c20", "先做一次別的編輯"))
    start = head(project)
    stack.push(step(project))
    edited = head(project)
    for node in (start, edited, start):
        asked = dict(state_for(project).content_revisions)
        assert stack.checkout(node)
        now = state_for(project).content_revisions
        assert {key for key in {*asked, *now} if asked.get(key, 0) != now.get(key, 0)} == touched


@BOTH
def test_a_project_recovered_after_a_jump_goes_on_through_its_history(tmp_path, managed):
    """跳轉之後程式當掉，從自動存檔復原：內容和歷史位置要對得上，每一步都還到得了。"""
    project = recording(False)
    if managed:
        project = opened(save_project(project, tmp_path / "work.2byteproj"))
    page, stack = workspace(project)
    seen = [head(project)]
    for value in ("改過的文字", "再改一次"):
        stack.push(text(project, "c3", value))
        seen.append(head(project))
    words = ["", "改過的文字", "再改一次"]
    words[0] = next(cue.text for cue in recording(False).cues if cue.id == "c3")
    assert stack.checkout(seen[1])
    file, _ = save_autosave_revision(page._revision_store.refresh_persistence(1), tmp_path / "work.2byteproj", tmp_path / "autosaves")
    recovered = load_project(file)
    stack = workspace(recovered)[1]
    for place in (0, 2, 1, 0):
        assert stack.checkout(seen[place]) and read_cue_by_id(recovered, "c3").text == words[place]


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


def undone_after_a_ripple(tmp_path):
    """剪掉一段再復原，後面讓位的字幕回到原長、沒有註記。剪掉那一步的紀錄也沒提到註記。

    復原會這樣留下字幕，舊檔案裡也存著，所以這裡直接擺成那個樣子。"""
    project, stack = prepared(tmp_path, True, True)
    seen = {head(project): content(project)}
    stack.push(ripple_ranges_command(project, [(15000, 17500)]))
    ripple = head(project)
    seen[ripple] = content(project)
    assert "c16" in giving_way(project)
    stack.undo()
    for cue in (read_cue_by_id(project, key) for key in giving_way(project)):
        if cue.start_ms > 17500:
            cue.end_ms = cue.transform.pop(NOTE)["base_display_interval_ms"][1]
    assert "c16" not in giving_way(project)
    return project, stack, seen, ripple


def test_a_ripple_that_was_undone_can_be_reached_again(tmp_path):
    project, stack, seen, ripple = undone_after_a_ripple(tmp_path)
    stack.push(text(project, "c37", "後來改的字"))
    for node in [ripple, *seen, ripple]:
        assert head(project) == node or stack.checkout(node)
        assert content(project) == seen[node]


@pytest.mark.parametrize("key, field, value", [
    ("c16", "end_ms", 41200),       # 拉長到超過讓位的上限
    ("c17", "text", "嗯"),           # 對短短的一聲附和不讓位
    ("c17", "speaker_id", None),    # 同一個人接著說，也不讓位
], ids=["end", "text", "speaker"])
def test_a_caption_that_would_not_give_way_is_not_shortened(tmp_path, key, field, value):
    """按現在的內容不會讓位，就是有人在別處改過，不能照紀錄縮短。"""
    project, stack, _, ripple = undone_after_a_ripple(tmp_path)
    stack.push(text(project, "c37", "後來改的字"))
    setattr(read_cue_by_id(project, key), field, value or read_cue_by_id(project, "c16").speaker_id)
    kept = content(project)
    with pytest.raises(ValueError):
        stack.checkout(ripple)
    assert content(project) == kept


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


def split_at_the_cursor(project, key):
    cue = read_cue_by_id(project, key)
    return caret_split_command(project, cue, cue.text, plan_caret_cut(project, cue, cue.text, 6))


@BOTH
@pytest.mark.parametrize("typed", [True, False], ids=["typed first", "only split"])
def test_a_split_at_the_cursor_keeps_the_context_of_its_translation(tmp_path, managed, typed):
    """在游標處切開只改寫原來的譯文紀錄。跳回去之後，看前後文有沒有變的依據要還在。"""
    project, stack = prepared(tmp_path, managed)
    if typed:
        stack.push(text(project, "c10", "今天我們瞧瞧這個遊戲真的"))
    whole, before = head(project), content(project)
    stack.push(split_at_the_cursor(project, "c10"))
    halves, after = head(project), content(project)
    assert all((CONTEXT[0] in records(project)[key]) == managed for key in records(project) if key.startswith("c10"))
    assert stack.checkout(whole) and content(project) == before
    assert stack.checkout(halves) and content(project) == after
    project, stack = reopened(project, tmp_path, managed)
    assert stack.checkout(whole) and records(project)["c10"] == before["generation_metadata"]["translation_records"]["records"]["c10"]


@BOTH
def test_halves_that_were_joined_again_keep_the_context_of_their_translation(tmp_path, monkeypatch, managed):
    """切開又併回來，文字和原句一樣，前後文也就一樣，紀錄裡看不到有變。"""
    clock = itertools.count()
    monkeypatch.setattr(translation, "_now", lambda: f"2027-01-01T00:00:{next(clock):02}+00:00")
    project, stack = prepared(tmp_path, managed)
    seen = {head(project): content(project)}
    stack.push(split_at_the_cursor(project, "c10"))
    seen[head(project)] = content(project)
    stack.push(commands.merge_cues_command(project, sorted(cue.id for cue in project.cues if cue.id.startswith("c10"))))
    seen[head(project)] = content(project)
    whole, halves, joined = seen
    for node in (halves, whole, joined, whole, halves, joined):
        assert stack.checkout(node) and content(project) == seen[node]


@pytest.mark.parametrize("copied, result", [({}, {}), (None, None)], ids=["had none", "had one"])
def test_the_other_half_says_whether_there_was_a_context(copied, result):
    """打開時才補上的前後文，切開那一步的另一半會說明當時還沒有。"""
    given = OBSERVED if copied is None else copied
    def project(*halves):
        return {"generation_metadata": {"translation_records": {"records": {
            key: {"text": words, "updated_at": "then", **more} for key, words, more in halves}}}}
    out = []
    edit_journal.changes(project(("a", "whole", given)), project(("a", "wh", given), ("b", "ole", given)), [], out)
    data = project(("a", "wh", OBSERVED), ("b", "ole", OBSERVED))
    edit_journal_replay.replay_step(data, out, True)
    assert data == project(("a", "whole", OBSERVED if result is None else result))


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


def rewritten(path, change):
    """同一個工程檔，內容改成舊版會寫下的樣子。"""
    saved = json.loads(path.read_text(encoding="utf-8"))
    change(saved)
    path.write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")
    return path


def without_words(folder, monkeypatch):
    """更早的版本存下的工程：c7 的逐字時間是空的，識別結果還在（見 ``recover_caption_words``）。那一版打開時也不會去找。"""
    def empty(saved):
        saved["studio_state"]["caption_timeline"]["instances"]["c7"].update({key: "text_changed_or_inside_multi_character_token" for key in (
            "word_alignment", "word_base_alignment")}, words=[], word_base_words=[])
    monkeypatch.setattr(timeline, "recover_caption_words", lambda *_args, **_options: 0)
    project = opened(rewritten(save_project(prepared(folder, True)[0], folder / "older.2byteproj"), empty))
    return project, workspace(project)[1]


def test_words_found_at_an_opening_do_not_lock_the_steps_before_it(tmp_path, monkeypatch):
    """舊版沒有逐字時間的一句，移動過兩次；打開工程時才從識別結果找回來。"""
    with monkeypatch.context() as older:
        project, stack = without_words(tmp_path, older)
        seen = {head(project): content(project)}
        for by in (-30, 40):
            stack.push(moved(project, "c7", by))
            seen[head(project)] = content(project)
            assert not word_receipt(project, "c7")["words"]
    project, stack = reopened(project, tmp_path, True)
    assert word_receipt(project, "c7")["words"] and word_receipt(project, "c7")["word_recovery"]
    start, cut, later = seen
    for node in (cut, start, later, start, cut):
        assert stack.checkout(node) and content(project) == seen[node]


def test_a_step_made_with_found_words_gets_them_back(tmp_path, monkeypatch):
    with monkeypatch.context() as older:
        project, stack = without_words(tmp_path, older)
        start, before = head(project), content(project)
        stack.push(moved(project, "c7", -30))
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


# ---- 舊版放錯、打開時拿掉的逐字時間 ------------------------------------------------

MARK, C7 = "evidence_clock_spliced", ["studio_state", "caption_timeline", "instances", "c7"]


def unmarked(value):
    """2026-12-26 以前的版本不會記下哪一句被剪穿過。"""
    if isinstance(value, dict):
        return {key: unmarked(part) for key, part in value.items() if key != MARK}
    if isinstance(value, list):
        return [unmarked(part) for part in value if not (isinstance(part, list) and part and isinstance(part[0], list) and MARK in part[0])]
    return value


def one_clock(saved):
    """那些版本再打開時，把被剪穿的整句字用同一個時鐘放回去。"""
    state = saved["studio_state"] = unmarked(saved["studio_state"])
    row, journal = state["caption_timeline"]["instances"]["c7"], state["editor_branch_journal_v1"]
    whole = next(record[1] for record in journal["nodes"][journal["head"]]["delta"] if record[0] == [*C7, "words"])
    row.update({"evidence_clock_offset_ms": 0, "words": copy.deepcopy(whole), "word_base_words": copy.deepcopy(whole)},
               word_alignment="exact_token_text", word_base_alignment="exact_token_text", word_recovery=dict(
                   source="project_asr_evidence", clock_offset_ms=0, previous_alignment="no_complete_surviving_token"))


def cut_by_an_older_version(folder, monkeypatch):
    monkeypatch.setattr(timeline, "recover_caption_words", lambda *_args, **_options: 0)
    monkeypatch.setattr(timeline, "_heard_after_cut", lambda *_: ([], "no_complete_surviving_token"))
    project, stack = prepared(folder, True)
    seen = {head(project): content(project)}
    cue = read_cue_by_id(project, "c7")
    stack.push(ripple_ranges_command(project, [(cue.start_ms + 150, cue.end_ms + 600)]))
    seen[head(project)] = content(project)
    assert word_receipt(project, "c7")["words"] == []
    project = opened(rewritten(save_project(project, folder / "older.2byteproj"), one_clock))
    assert len(word_receipt(project, "c7")["words"]) == 6
    return project, workspace(project)[1], seen


def opened_now(path, change=lambda saved: None):
    """舊版存下的工程（可以再在歷史之外改一處），用這一版打開。"""
    def older(saved):
        saved["studio_state"] = unmarked(saved["studio_state"])
        change(saved)
    project = opened(rewritten(path, older))
    return project, workspace(project)[1]


def shifted(project):
    at = read_cue_by_id(project, "c3").start_ms
    return ripple_ranges_command(project, [(at - 250, at - 50)])


def cut_again(project):
    at = read_cue_by_id(project, "c7").start_ms
    return ripple_ranges_command(project, [(at + 60, at + 110)])


def apart_from_c7s_words(payload):
    """c7 和切開後的另一半，逐字記錄只比文字、來源和待檢查的提示：字已經拿掉，放在哪裡就沒有意義。"""
    receipts = payload["studio_state"]["caption_timeline"]["instances"]
    for key in [key for key in receipts if key == "c7" or key.startswith("c7-")]:
        receipts[key] = {name: receipts[key].get(name) for name in (
            "text", "source_cue_id", "source_start_ms", "source_end_ms", "evidence_refs", "needs_review")}
    return payload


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
    project, stack = opened_now(path)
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
    project, stack = opened_now(path, change)
    kept = content(project)
    with pytest.raises(ValueError):
        stack.checkout(next(iter(seen)))
    assert content(project) == kept


@pytest.mark.parametrize("now", [dict(word_alignment="exact_token_text"), dict(word_alignment="exact_token_text", needs_review="別的提示"),
                                 dict(word_alignment="no_complete_surviving_token", words=[2])])
def test_words_missing_for_another_reason_are_not_stepped_over(now):
    """只有剪穿過、又被打開時拿掉的才算；別的句子少了字、或放著別的字，照舊擋下。"""
    out, then = [], dict(word_alignment="exact_token_text", needs_review=now.get("needs_review", ""))
    edit_journal.changes(receipt(**then), receipt(**{**then, "words": [3]}), [], out)
    data = receipt(**{"words": [], "needs_review": "", **now})
    with pytest.raises((ValueError, IndexError)):       # 歷史面板把兩種都當成「不能跳」
        edit_journal_replay.replay_step(data, out, False)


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
