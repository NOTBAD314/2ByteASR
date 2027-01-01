"""剪精華、重剪、回到整段錄影：經過 Rust 寫入程式的工程，每一步都要和一般工程一模一樣，存檔、重開、復原、重做也是。

兩張桌子收到同樣的動作：左邊是一般編輯器，右邊的每一步都由 Rust 寫入程式收下。短片走一般路徑，長片的字幕由
``CaptionRevision`` 保管（少於 64 句時產品不用它）。
"""
import copy
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

from tests import test_captions_set_aside_follow_the_film as away
from tests.test_a_speaker_set_aside_comes_back_in_place import OWN, film
from tests.test_highlights_make_the_cut_they_promise import pick
from tests.test_managed_recognition_project_20261207 import recognised
from tests.writer_desk import Desk, needs_writer, same
from twobyteasr.projects.single_speaker import confirm_single_speaker_command
from twobyteasr.projects.speaker_organization import organization_command, speaker_edit_command
from twobyteasr.recognition.speaker_recovery import apply_candidate_roles, candidate_snapshot, load_candidate_snapshot
from twobyteasr.studio.native_intent import NativeCursor
from twobyteasr.studio.studio_chinese_script import ConvertChineseScriptCommand
from twobyteasr.timeline.clip_speed import clip_speed_command
from twobyteasr.timeline.set_aside_captions import KEY as NOTED, STASH_KEY as STASH
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
from twobyteasr.timeline.studio_commands import (
    SetCandidateRoleCommand, SetCueFieldsCommand, SetCueTranslationCommand, delete_cues_command, split_cue_command,
)
from twobyteasr.timeline.studio_edit_commands import generate_edit_command, restore_full_sequence_command

APP = QApplication.instance() or QApplication([])
still_picture = away.still_picture


@pytest.fixture(autouse=True)
def writer():
    needs_writer()


def long_film():
    """120 句、兩個人，譯文有人工的也有 AI 的。"""
    project = recognised(5, 120)
    project.generation_metadata["language"] = {"code": "zh"}
    project.generation_metadata["speaker_recovery"] = {**candidate_snapshot(
        [dict(speaker=cue.speaker_id, start=cue.start_ms / 1000, end=cue.end_ms / 1000, text=cue.text) for cue in project.cues],
        source="filetrans"), "allow_raw_recovery": False}
    return project


FILMS = {"short": film, "long": long_film}
# 每部片：常常被忽略的人、留下的人、兩段精華（第一段切在這個人的一句話中間）、要改的那一句、一個停格的位置
PLACES = {"short": dict(away="PASSER", stays="HOST", first=[(20_500, 48_000)], again=[(4000, 13_500), (20_000, 32_000)], line=3, at=16_000),
          "long": dict(away="S01", stays="S00", first=[(5000, 61_000)], again=[(21_000, 30_500), (80_200, 160_000)], line=9, at=40_000)}


def role(name, where):
    return lambda p, at: SetCandidateRoleCommand(p, apply_candidate_roles(p, load_candidate_snapshot(p), [(at[name], where)]))


def line(p, at):
    """第幾句：兩張桌子上新切出來的字幕編號不同，所以用時間順序找。"""
    return sorted(p.cues, key=lambda cue: (cue.start_ms, cue.end_ms, cue.text))[min(at["line"], len(p.cues)) - 1]


def split(p, at):
    cue = line(p, at)
    return split_cue_command(p, cue.id, (cue.start_ms + cue.end_ms) // 2, cue.text[:2], cue.text[2:])


def highlight(name):
    return lambda p, at: generate_edit_command(p, [pick(f"h{number}", *span) for number, span in enumerate(at[name])])


STEPS = {
    "highlight": highlight("first"), "another highlight": highlight("again"),
    "whole again": lambda p, at: restore_full_sequence_command(p),
    "ignored": role("away", "ignore"), "back": role("away", OWN),
    "host ignored": role("stays", "ignore"), "host back": role("stays", OWN),
    "text": lambda p, at: SetCueFieldsCommand(p, line(p, at).id, {"text": line(p, at).text + "啊"}, "改字"),
    "translation": lambda p, at: SetCueTranslationCommand(p, line(p, at).id, "typed by hand"),
    "deleted": lambda p, at: delete_cues_command(p, [line(p, at).id]),
    "split": split,
    "traditional": lambda p, at: ConvertChineseScriptCommand(p, "zh-Hant"),
    "simplified": lambda p, at: ConvertChineseScriptCommand(p, "zh-Hans"),
    "cut": lambda p, at: ripple_ranges_command(p, [(6000, 7000), (at["at"], at["at"] + 2200)]),
    "hold": lambda p, at: away.hold(at["at"])(p),
    "faster": lambda p, at: clip_speed_command(p, p.video_tracks[0].id, p.video_tracks[0].clips[0].id, 1.5),
    "merged": lambda p, at: speaker_edit_command(p, {at["away"]}, target=at["stays"]),
    "to background": lambda p, at: organization_command(p, {at["away"]}, "background"),
    "given back": lambda p, at: organization_command(p, {"GAME_BACKGROUND"}, "restore"),
    "one person": lambda p, at: confirm_single_speaker_command(p, target_id=at["stays"]),
}
ROWS = [
    ("highlight", "whole again"),
    ("highlight", "text", "translation", "another highlight", "whole again"),
    ("text", "highlight", "split", "another highlight", "translation", "whole again"),
    ("highlight", "deleted", "another highlight", "whole again"),
    ("highlight", "traditional", "another highlight", "whole again", "simplified"),
    ("traditional", "highlight", "simplified", "whole again"),
    ("ignored", "cut", "back"),
    ("ignored", "hold", "traditional", "cut", "back"),
    ("ignored", "highlight", "back", "whole again"),
    ("highlight", "ignored", "whole again", "back"),
    ("highlight", "ignored", "another highlight", "traditional", "whole again", "back"),
    ("highlight", "ignored", "back", "whole again"),
    ("ignored", "host ignored", "cut", "back", "cut", "host back"),
    ("highlight", "merged", "whole again"),
    ("highlight", "to background", "another highlight", "whole again", "given back"),
    ("highlight", "one person", "whole again"),
    ("ignored", "faster", "back"),
    ("cut", "ignored", "faster", "cut", "back"),
]


LONG = ROWS[1:3] + ROWS[7:8] + ROWS[10:12] + ROWS[14:15] + ROWS[17:]       # 長片每一步都慢，挑走得最遠的幾串


def desks(tmp_path, project):
    data = copy.deepcopy(project.to_dict())
    return Desk(data, tmp_path / "plain.2byteproj", rust=False), Desk(data, tmp_path / "rust.2byteproj", rust=True)


def meant(desk):
    """每張桌子自己編的片段編號也寫在剪輯記錄裡，那不算差別；``display_interval`` 是沒有規則會看的痕跡。"""
    said = desk.meaning()
    for entry in (said.get("studio_state", {}).get(STASH) or {}).get("entries", ()):
        entry.get("receipt", {}).pop("display_interval", None)
    for edit in (said.get("studio_state", {}).get(NOTED) or {}).get("edits", ()):
        for side in ("before", "after"):
            for segment in edit.get(side, {}).get("segments", ()):
                segment.pop("id", None)
    return said


@pytest.mark.parametrize("kind,row", [*(("short", row) for row in ROWS), *(("long", row) for row in LONG)],
                         ids=lambda value: value if isinstance(value, str) else ", ".join(value))
def test_every_step_with_the_writer_is_the_step_without(tmp_path, kind, row):
    at = PLACES[kind]
    plain, rust = desks(tmp_path, FILMS[kind]())
    try:
        states = [rust.meaning()]
        for number, name in enumerate(row):
            for desk in (plain, rust):
                desk.push(lambda p: STEPS[name](p, at))
                assert desk.stack.index() == number + 1, name
            states.append(rust.meaning())
            same(rust.writer(), states[-1], f"{name}: the writer -> the window")
            same(meant(plain), meant(rust), f"{name}: plain -> with the writer")
            rust.copies_agree(name)
        for note in ("undo", "redo", "undo after saving", "redo after saving"):
            if note == "undo after saving":
                rust.save()
            back = note.startswith("undo")
            for number in reversed(range(len(row))) if back else range(1, len(row) + 1):
                (rust.stack.undo if back else rust.stack.redo)()
                seen = rust.meaning()
                same(states[number], seen, f"{note} {number}")
                same(rust.writer(), seen, f"{note} {number}: the writer -> the window")
        for desk in (plain, rust):
            desk.save(generation=2)
            desk.reopen()
        same(meant(plain), meant(rust), "reopened: plain -> with the writer")
        same(rust.writer(), rust.meaning(), "reopened: the writer -> the window")
        same(states[-1]["cues"], rust.meaning()["cues"], "reopened: as it was saved")
        rust.save(generation=3)
    finally:
        plain.close()
        rust.close()


def test_an_ignored_speaker_survives_a_restart_between_every_step(tmp_path):
    """忽略 → 存檔重開 → 剪精華 → 存檔重開 → 回到整段 → 存檔重開 → 恢復：和從來沒有忽略過一樣。"""
    at = PLACES["long"]
    plain, rust = desks(tmp_path, long_film())
    try:
        for name in ("highlight", "traditional", "cut", "whole again"):
            plain.push(lambda p: STEPS[name](p, at))
        for generation, name in enumerate(("ignored", "highlight", "traditional", "cut", "whole again"), 1):
            rust.push(lambda p: STEPS[name](p, at))
            rust.save(generation=generation)
            rust.reopen()
        rust.push(lambda p: STEPS["back"](p, at))
        # 只比回來的這位：旁邊那位的字幕在這位不在時不再提早收尾，和剪片無關。
        ours, theirs = ([row for row in desk.meaning()["cues"] if row["speaker_id"] == at["away"]] for desk in (plain, rust))
        names = [[row.pop("id") for row in side] for side in (ours, theirs)]
        assert ours and len(names[0]) == len(names[1])
        same(ours, theirs, "never ignored -> ignored through everything")
        assert NOTED not in rust.fields()["studio_state"]
        rust.save(generation=9)
    finally:
        plain.close()
        rust.close()


KEYS = {
    "one cut": [("cut", 60_000, 61_000)],
    "cuts one after the other": [("cut", 6000, 7000), ("cut", 40_000, 42_200), ("cut", 6000, 6500)],
    "Q and W": [("split", 8200), ("ripple_start", 9000), ("split", 62_000), ("ripple_end", 60_500)],
    "through what he says": [("cut", 12_300, 13_100), ("split", 30_000), ("ripple_start", 31_000)],
    "before and after a highlight": [("cut", 60_000, 61_000), "highlight", ("cut", 9000, 10_000), "whole again", ("cut", 70_000, 71_000)],
    "with the whole film converted": [("cut", 60_000, 61_000), "traditional", ("cut", 30_000, 31_000)],
}


def unknown_to_this_writer(desk):
    """日常 2027-01-01 07:31 之前的寫入程式不認得這份記錄：它拒絕，剪輯改走一般路徑。"""
    return "cannot take this field along" in Path(desk.session.log).read_text("utf-8")


@pytest.mark.parametrize("row", KEYS.values(), ids=KEYS.keys())
def test_a_cut_made_by_the_writer_itself_reaches_the_speaker_who_is_away(tmp_path, row):
    """剛存過檔的長片，Q、W 和剪一刀由 Rust 直接做完，不經過一般指令。被忽略的人回來時，這幾刀也要算。"""
    at = PLACES["long"]
    plain, rust = desks(tmp_path, long_film())
    try:
        rust.save()
        rust.reopen()
        made, states = [], [rust.meaning()]
        for step in ("ignored", *row, "back"):
            for desk in (plain, rust):
                if isinstance(step, str):
                    desk.push(lambda p: STEPS[step](p, at))
                elif step[0] == "cut":
                    desk.cut(*step[1:])
                else:
                    desk.key(*step)
            if not isinstance(step, str) and step[0] != "split":
                made.append(isinstance(rust.stack.command(rust.stack.count() - 1), NativeCursor))
            states.append(rust.meaning())
            same(rust.writer(), states[-1], f"{step}: the writer -> the window")
            same(meant(plain), meant(rust), f"{step}: plain -> with the writer")
            rust.rest()
        assert all(made) or unknown_to_this_writer(rust)
        assert NOTED not in rust.fields()["studio_state"]
        for note in ("undo", "redo", "undo after saving", "redo after saving"):
            if note == "undo after saving":
                rust.save(generation=2)
                rust.reopen()
                if not rust.stack.count():
                    break
            back = note.startswith("undo")
            for number in reversed(range(len(states) - 1)) if back else range(1, len(states)):
                (rust.stack.undo if back else rust.stack.redo)()
                seen = rust.meaning()
                same(states[number], seen, f"{note} {number}")
                same(rust.writer(), seen, f"{note} {number}: the writer -> the window")
    finally:
        plain.close()
        rust.close()
