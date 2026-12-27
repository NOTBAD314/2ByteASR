"""剪了一次又一次，期間有人被忽略、併走、刪掉或改給別人：回來時和從來沒收起來過一樣，一個字不少，也不重複。"""
import copy
import re
from collections import Counter

import pytest
from PySide6.QtWidgets import QApplication

from tests.test_a_quick_edit_equals_the_ordinary_one import differences
from tests.test_a_speaker_set_aside_comes_back_in_place import OWN, film, give, owners, people, rows
from tests.test_highlights_make_the_cut_they_promise import pick
from twobyteasr.projects.speaker_organization import organization_command
from twobyteasr.projects.studio_project import load_project, save_project
from twobyteasr.studio.studio_chinese_script import ConvertChineseScriptCommand
from twobyteasr.subtitle_rules import subtitle_translation
from twobyteasr.timeline.studio_caption_timeline import STASH_KEY
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
from twobyteasr.timeline.studio_commands import (
    AssignSpeakerCommand, BatchReplaceTextCommand, SetCueFieldsCommand, SetCueTranslationCommand)
from twobyteasr.timeline.studio_edit_commands import generate_edit_command, restore_full_sequence_command
from twobyteasr.timeline.studio_media_commands import media_graph_command
from twobyteasr.timeline.studio_media_pool import relink_media_asset
from twobyteasr.timeline.studio_track_delete import DeleteSubtitleTracksCommand

APP = QApplication.instance() or QApplication([])
WORDS = "term_word_overrides"
HALF, OTHER_HALF, BOTH_ENDS = [(20_500, 48_000)], [(4000, 20_500)], [(5250, 12_500), (20_750, 44_500)]


def done(command):
    command.redo()
    assert not getattr(command, "error", "")
    return command


def highlight(project, ranges):
    """已經是這一段剪輯時沒有新的一步。"""
    command = generate_edit_command(project, [pick(f"h{n}", *span) for n, span in enumerate(ranges)])
    return command and done(command)


def whole(project):
    command = restore_full_sequence_command(project)
    return command and done(command)


def shown(project):
    """剪出來的新片段每次編號都不同，只留是從哪一句來的。"""
    return sorted((re.sub(r"-part-[0-9a-f]{10}", "-part", row[0]), *row[1:]) for row in rows(project))


def heard(project):
    """每個字和它的時間；同一個字出現兩次就算兩次。"""
    return Counter((word, start) for *_row, words in rows(project) for word, start, _end in words)


def content(project):
    value = copy.deepcopy(project.to_dict())
    value.pop("updated_at", None)
    return value


# ---------------------------------------------------------------- 忽略期間又剪了幾次

@pytest.mark.parametrize("meanwhile", [[HALF], [HALF, OTHER_HALF], [OTHER_HALF, BOTH_ENDS], [BOTH_ENDS, None], [HALF, None, OTHER_HALF]],
                         ids=["once", "twice", "both ends", "and back", "back and again"])
@pytest.mark.parametrize("before", [None, HALF, BOTH_ENDS], ids=["whole", "in a cut", "in pieces"])
@pytest.mark.parametrize("saved", [False, True], ids=["same session", "saved in between"])
def test_an_ignored_speaker_returns_into_any_later_cut(tmp_path, before, meanwhile, saved):
    straight, project = film(), film()
    commands, states = [], []

    def step(make):
        state, command = content(project), make()
        if command:
            commands.append(command)
            states.append(state)
    for each in (straight, project):
        BatchReplaceTextCommand(each, {"pass2": "等一说话"}, needle="", glossary_ids=[]).redo()
        if before:
            highlight(each, before)
    step(lambda: give(project, ("PASSER", "ignore")))
    for ranges in meanwhile:
        highlight(straight, ranges) if ranges else whole(straight)
        step(lambda: highlight(project, ranges) if ranges else whole(project))
        assert "PASSER" not in people(project)
    if saved:
        project, commands, states = load_project(save_project(project, tmp_path / "a.2byteproj")), [], []
    step(lambda: give(project, ("PASSER", OWN)))
    assert shown(project) == shown(straight)
    assert (project.studio_state.get(WORDS) or {}) == (straight.studio_state.get(WORDS) or {})
    assert (project.studio_state.get("cue_statuses") or {}) == (straight.studio_state.get("cue_statuses") or {})
    if meanwhile[-1]:
        whole(straight)
        step(lambda: whole(project))
    assert shown(project) == shown(straight)
    assert STASH_KEY not in project.studio_state
    for command, state in zip(reversed(commands), reversed(states)):
        command.undo()
        assert not differences(state, content(project))


@pytest.mark.parametrize("scripts", [["zh-Hant"], ["zh-Hant", "zh-Hans"]], ids=["there", "there and back"])
def test_captions_left_out_before_and_after_ignoring_are_in_the_script_of_the_film(scripts):
    """有的字幕忽略前就收在剪輯外，有的是忽略之後才剪掉：都只轉一次，逐字時間與譯文狀態也要跟上。"""
    straight, project = film(), film()
    for each in (straight, project):
        highlight(each, HALF)
    give(project, ("PASSER", "ignore"))
    for each in (straight, project):
        highlight(each, OTHER_HALF)
        for script in scripts:
            done(ConvertChineseScriptCommand(each, script))
        highlight(each, BOTH_ENDS)
    give(project, ("PASSER", OWN))
    assert shown(project) == shown(straight)
    for each in (straight, project):
        whole(each)
    assert shown(project) == shown(straight)
    assert subtitle_translation.statuses(project) == subtitle_translation.statuses(straight)


def test_a_change_made_in_the_cut_before_ignoring_is_kept_by_the_next_one():
    straight, project = film(), film()
    for each in (straight, project):
        highlight(each, HALF)
        half = next(cue.id for cue in each.cues if cue.text == "下说话")
        done(SetCueFieldsCommand(each, half, {"text": "下再说"}, "字幕"))
    give(project, ("PASSER", "ignore"))
    for each in (straight, project):
        highlight(each, [(19_000, 48_000)])
    give(project, ("PASSER", OWN))
    assert shown(project) == shown(straight)
    assert "等一下再说" in {cue.text for cue in project.cues}


def test_two_people_merged_and_ignored_come_back_one_by_one_from_a_later_cut():
    straight, project = film(), film()
    for each in (straight, project):
        highlight(each, HALF)
    give(project, ("PASSER", "merge:GUEST"), ("GUEST", "ignore"))
    for each in (straight, project):
        highlight(each, BOTH_ENDS)
    give(project, ("PASSER", OWN))
    assert rows(project, "PASSER") and "GUEST" not in people(project)
    give(project, ("GUEST", OWN))
    assert shown(project) == shown(straight)
    whole(project)
    assert rows(project) == rows(film())


# ---------------------------------------------------------------- 一句的兩半在不同人手上

@pytest.mark.parametrize("back_in", [True, False], ids=["back in the cut", "back in the whole film"])
@pytest.mark.parametrize("ignored", ["PASSER", "GUEST"])
@pytest.mark.parametrize("later", [[(19_000, 30_000)], [(29_000, 32_000)], None], ids=["same line", "another line", "no other cut"])
def test_no_word_is_lost_or_doubled_when_the_halves_belong_to_two_people(ignored, later, back_in):
    """精華把一句切成前後兩段，後半句給了來賓，其中一人被忽略：他的那一半還在，不能當成刪掉，也不能多一份。"""
    project = film()
    everything = heard(project)
    highlight(project, [(19_000, 20_500), (20_750, 22_000)])
    assert [cue.text for cue in project.cues] == ["等一", "说话"]
    done(AssignSpeakerCommand(project, [project.cues[1].id], "GUEST"))
    give(project, (ignored, "ignore"))
    if later:
        highlight(project, later)
    if back_in:
        give(project, (ignored, OWN))
        assert max(heard(project).values(), default=1) == 1
    whole(project)
    if not back_in:
        give(project, (ignored, OWN))
    assert heard(project) == everything


def test_a_half_that_keeps_the_name_of_the_caption_is_not_left_behind():
    """留在剪輯裡的半句沿用整句的編號，改給主播後主播被忽略：整句回來時編號不能相撞，那半句才拿得回來。"""
    project = film()
    everything = heard(project)
    highlight(project, [(21_000, 36_000)])
    assert project.cues[0].id == "pass2" and project.cues[0].text == "话"
    done(AssignSpeakerCommand(project, ["pass2"], "HOST"))
    give(project, ("HOST", "ignore"))
    highlight(project, [(29_000, 32_000)])
    whole(project)
    give(project, ("HOST", OWN))
    assert heard(project) == everything


# ---------------------------------------------------------------- 刪掉的字幕軌

@pytest.mark.parametrize("how", ["track", "batch"])
@pytest.mark.parametrize("role, owner", [(None, "PASSER"), ("game", "GAME_BACKGROUND"), ("merge:HOST", "HOST"), ("ignore", None)])
def test_a_deleted_speaker_returns_with_the_captions_that_were_not_shown(how, role, owner):
    """刪字幕軌時只看得到 pass1：刪掉的是它；當時不在片裡的兩句，照這個人後來的用途回來。"""
    project = film()
    highlight(project, [(4000, 13_000)])
    done(DeleteSubtitleTracksCommand(project, {"PASSER"}) if how == "track" else organization_command(project, {"PASSER"}, "delete"))
    if role:
        give(project, ("PASSER", role))
    highlight(project, HALF)
    assert "PASSER" not in people(project)                      # 新的剪輯不會讓刪掉的人回來
    before = content(project)
    command = whole(project)
    now = owners(project)
    assert "pass1" not in now
    assert {now.get("pass2"), now.get("pass3")} == {owner}
    assert restore_full_sequence_command(project) is None
    command.undo()
    assert not differences(before, content(project))


# ---------------------------------------------------------------- 譯文與舊工程

def test_a_corrected_translation_survives_being_ignored():
    """助手改過的譯文只寫在顯示用的那份裡；忽略期間別句的譯文一動，那份會重新整理。"""
    project = film()
    done(SetCueTranslationCommand(project, "pass2", "just a second"))
    give(project, ("PASSER", "ignore"))
    subtitle_translation.set_manual(project, "host1", "hello everyone")
    give(project, ("PASSER", OWN))
    assert project.generation_metadata["translations"]["pass2"] == "just a second"
    project = film()
    done(SetCueTranslationCommand(project, "pass2", "just a second"))
    before = content(project)
    command = give(project, ("PASSER", "ignore"))
    command.undo()
    assert not differences(before, content(project))


@pytest.mark.parametrize("ranges", [HALF, OTHER_HALF, BOTH_ENDS], ids=["half", "other half", "both ends"])
def test_a_project_cut_by_an_older_version_can_be_cut_again(ranges):
    """以前剪精華時，校正後的逐字時間留在原處；再剪一次，每句的字都要落在自己的時間裡。"""
    straight, project = film(), film()
    for each in (straight, project):
        BatchReplaceTextCommand(each, {"pass2": "等一说话", "host2": "我开始"}, needle="", glossary_ids=[]).redo()
    old = copy.deepcopy(project.studio_state[WORDS])
    for each in (straight, project):
        highlight(each, [(4000, 32_000)])
    project.studio_state[WORDS] = old
    for entry in project.studio_state.get(STASH_KEY, {}).get("entries", ()):
        entry.pop("override", None)
    for each in (straight, project):
        highlight(each, ranges)
    assert [row[1:5] + row[6:] for row in shown(project)] == [row[1:5] + row[6:] for row in shown(straight)]
    for each in (straight, project):
        whole(each)
    assert [row[1:5] + row[6:] for row in shown(project)] == [row[1:5] + row[6:] for row in shown(straight)]


@pytest.mark.parametrize("role", ["game", "merge:HOST"])
def test_someone_merged_by_an_older_version_during_a_cut_can_still_be_split_off(role):
    """以前在剪輯期間合併說話人，收著的字幕沒有記到這個人名下，工程就這樣存了檔。"""
    project = film()
    before = rows(project)
    highlight(project, [(11_000, 13_000)])
    left_out = project.studio_state.pop(STASH_KEY)
    give(project, ("PASSER", role))
    project.studio_state[STASH_KEY] = left_out
    whole(project)
    assert "PASSER" not in people(project)
    give(project, ("PASSER", OWN))
    assert rows(project) == before


def test_a_track_that_stays_put_keeps_its_captions_while_ignored():
    from twobyteasr.timeline.studio_caption_timeline import set_caption_ripple_command
    straight, project = film(), film()
    for each in (straight, project):
        highlight(each, HALF)
        done(set_caption_ripple_command(each, "PASSER", False))
    give(project, ("PASSER", "ignore"))
    for each in (straight, project):
        highlight(each, OTHER_HALF)
        done(ripple_ranges_command(each, [(1000, 2000)]))
        whole(each)
    give(project, ("PASSER", OWN))
    assert shown(project) == shown(straight)


# ---------------------------------------------------------------- 錄影檔在兩次剪輯之間搬了家

@pytest.mark.parametrize("ignored", [False, True], ids=["everyone there", "somebody ignored"])
@pytest.mark.parametrize("later", [OTHER_HALF, BOTH_ENDS, None], ids=["other half", "both ends", "whole"])
def test_a_recording_moved_between_two_cuts_changes_nothing(ignored, later):
    """第一次沒收進去的字幕，檔案重新連結之後的下一次剪輯也要認得回來。"""
    straight, project = film(), film()
    for each in (straight, project):
        highlight(each, HALF)
    if ignored:
        give(project, ("PASSER", "ignore"))
    done(media_graph_command(project, "重新链接素材", lambda draft: relink_media_asset(
        draft, project.media_pool[0].asset_id, "E:/moved/rec.flv")))
    for each in (straight, project):
        highlight(each, later) if later else whole(each)
    if ignored:
        give(project, ("PASSER", OWN))
    assert shown(project) == shown(straight)
    for each in (straight, project):
        whole(each)
    assert shown(project) == shown(straight) == shown(film())
    assert STASH_KEY not in project.studio_state
