"""把某位說話人忽略、併入別人或標成遊戲聲，之後改回來：字幕要回到原位，時間、譯文、逐字時間、名稱與顏色都不能變。"""
import copy

import pytest
from PySide6.QtWidgets import QApplication

from tests.test_a_quick_edit_equals_the_ordinary_one import differences
from tests.test_highlights_make_the_cut_they_promise import pick
from tests.test_six_usage_fixes import _words
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, load_project, save_project
from twobyteasr.recognition.cue_word_alignment import cue_words
from twobyteasr.recognition.speaker_recovery import apply_candidate_role, apply_candidate_roles, candidate_snapshot, load_candidate_snapshot
from twobyteasr.studio.studio_chinese_script import ConvertChineseScriptCommand
from twobyteasr.subtitle_rules import subtitle_translation
from twobyteasr.timeline.studio_caption_timeline import KEY
from twobyteasr.timeline.studio_clip_edit import playhead_edit_command, ripple_ranges_command
from twobyteasr.timeline.studio_commands import SetCandidateRoleCommand, SetCueFieldsCommand, split_cue_command
from twobyteasr.timeline.studio_edit_commands import generate_edit_command
from twobyteasr.timeline.studio_edit_sequence import sequence_of, store_sequence

APP = QApplication.instance() or QApplication([])
OWN = "unconfirmed"        # 每位說話人各自一條字幕軌時的用途
LINES = [("host1", 1000, "大家好", "HOST"), ("pass1", 5000, "看这边", "PASSER"), ("host2", 12_000, "我们开始", "HOST"),
         ("pass2", 20_000, "等一下说话", "PASSER"), ("guest1", 30_000, "没问题", "GUEST"), ("pass3", 44_000, "走了再见", "PASSER")]


def film():
    """一分鐘的錄影：主播、來賓、路過的人。每句都有量過的逐字時間與人工譯文。"""
    cues = [StudioCue(key, start, start + 250 * len(text), text, speaker, original_text=text) for key, start, text, speaker in LINES]
    project = SubtitleProject(StudioMedia("D:/rec.flv", duration_ms=60_000), cues=cues, speakers=[
        StudioSpeaker("HOST", "主播"), StudioSpeaker("GUEST", "来宾", color="#33AAFF"), StudioSpeaker("PASSER", "路人", color="#FFAA33")])
    project.validate()
    project.render_settings["_cue_domain"] = "timeline"
    project.generation_metadata["language"] = {"code": "zh"}
    project.studio_state[KEY] = {"version": 1, "instances": {
        cue.id: dict(text=cue.text, words=_words(cue.text, cue.start_ms, 250), word_alignment="exact_token_text") for cue in cues}}
    project.asr_evidence = {"e": dict(text="".join(cue.text for cue in cues), start_ms=0, end_ms=60_000)}
    project.generation_metadata["speaker_recovery"] = {**candidate_snapshot(
        [dict(speaker=cue.speaker_id, start=cue.start_ms / 1000, end=cue.end_ms / 1000, text=cue.text) for cue in cues],
        source="filetrans"), "allow_raw_recovery": False}
    for cue in cues:
        subtitle_translation.set_manual(project, cue.id, f"line {cue.id}")
    sequence = sequence_of(project)
    sequence.video_track_locked = False
    for track in project.video_tracks:
        track.locked = False
    store_sequence(project, sequence)
    return project


def give(project, *changes):
    """說話人管理裡的一個動作；和介面一樣，多位一起改也只算一步。"""
    after = apply_candidate_roles(project, load_candidate_snapshot(project), changes)
    command = SetCandidateRoleCommand(project, after)
    command.redo()
    assert not command.error
    project.validate(owned=True)
    return command


def rows(project, *speakers):
    """每句字幕：時間、文字、說話人、譯文、逐字時間。"""
    shown = project.generation_metadata.get("translations", {})
    return [(cue.id, cue.start_ms, cue.end_ms, cue.text, cue.speaker_id, shown.get(cue.id),
             [(word.text, word.start_ms, word.end_ms) for word in cue_words(project, cue)[0]])
            for cue in project.cues if not speakers or cue.speaker_id in speakers]


def people(project):
    return {speaker.id: (speaker.name, speaker.color, speaker.style_id) for speaker in project.speakers}


def owners(project):
    return {cue.id: cue.speaker_id for cue in project.cues}


# ---------------------------------------------------------------- 改了又改回來

@pytest.mark.parametrize("reopened", [False, True], ids=["same session", "after reopening"])
@pytest.mark.parametrize("role", ["ignore", "game", "merge:HOST"])
def test_a_speaker_comes_back_exactly_as_they_were(tmp_path, role, reopened):
    project = film()
    before, who = rows(project), people(project)
    give(project, ("PASSER", role))
    assert "PASSER" not in people(project)
    kept = [row for row in before if row[4] != "PASSER"]
    assert [row for row in rows(project) if row[0] in {line[0] for line in kept}] == kept
    where = {"ignore": None, "game": "GAME_BACKGROUND", "merge:HOST": "HOST"}[role]
    assert [owners(project).get(key) for key in ("pass1", "pass2", "pass3")] == [where] * 3
    if reopened:
        project.media.path = ""
        project = load_project(save_project(project, tmp_path / "a.2byteproj"))
    give(project, ("PASSER", OWN))
    assert rows(project) == before
    assert people(project) == who                     # 遊戲聲那條軌沒有人用了，也要跟著收掉


@pytest.mark.parametrize("role", ["ignore", "game", "merge:GUEST"])
def test_every_role_change_can_be_taken_back_and_done_again(role):
    project = film()
    states = [copy.deepcopy(project.to_dict())]
    commands = []
    for step in (role, OWN, "ignore"):
        if load_candidate_snapshot(project)["roles"]["PASSER"] != step:
            commands.append(give(project, ("PASSER", step)))
            states.append(copy.deepcopy(project.to_dict()))
    for number in reversed(range(len(commands))):
        commands[number].undo()
        assert not commands[number].error and not differences(states[number], project.to_dict())
    for number, command in enumerate(commands):
        command.redo()
        assert not command.error and not differences(states[number + 1], project.to_dict())


def test_several_people_at_once_are_one_step():
    project = film()
    before = copy.deepcopy(project.to_dict())
    command = give(project, ("PASSER", "game"), ("GUEST", "merge:HOST"), ("HOST", OWN))
    assert owners(project) == {"host1": "HOST", "host2": "HOST", "guest1": "HOST",
                               "pass1": "GAME_BACKGROUND", "pass2": "GAME_BACKGROUND", "pass3": "GAME_BACKGROUND"}
    command.undo()
    assert not differences(before, project.to_dict())
    assert apply_candidate_roles(project, load_candidate_snapshot(project), [("HOST", OWN), ("GUEST", OWN)]) is None


# ---------------------------------------------------------------- 兩個人放在一起，只拿回一個

@pytest.mark.parametrize("role, together", [("game", "GAME_BACKGROUND"), ("merge:HOST", "HOST")])
def test_taking_one_person_back_leaves_the_other_where_they_are(role, together):
    project = film()
    before = rows(project)
    give(project, ("PASSER", role))
    give(project, ("GUEST", role))
    give(project, ("PASSER", OWN))
    assert rows(project, "PASSER") == [row for row in before if row[4] == "PASSER"]
    assert owners(project)["guest1"] == together and together in people(project)
    give(project, ("GUEST", OWN))
    assert rows(project) == before and set(people(project)) == {"HOST", "GUEST", "PASSER"}


@pytest.mark.parametrize("first", ["HOST", "GUEST"])
def test_people_ignored_together_come_back_in_either_order(first):
    """來賓併入主播，再把主播忽略：兩個人的字幕都收起來了；先拿回哪一個，都不會重複或少一句。"""
    project = film()
    before = rows(project)
    give(project, ("GUEST", "merge:HOST"))
    give(project, ("HOST", "ignore"))
    assert set(owners(project).values()) == {"PASSER"}
    for label in (first, "HOST" if first == "GUEST" else "GUEST"):
        give(project, (label, OWN))
    assert rows(project) == before


def test_words_corrected_while_together_stay_corrected_after_parting():
    project = film()
    give(project, ("PASSER", "merge:HOST"))
    SetCueFieldsCommand(project, "pass2", {"text": "等一下再说"}, "改字").redo()
    give(project, ("PASSER", OWN))
    assert {cue.id: cue.text for cue in project.cues}["pass2"] == "等一下再说" and owners(project)["pass2"] == "PASSER"


def test_a_caption_given_to_someone_else_by_hand_stays_with_them():
    project = film()
    next(cue for cue in project.cues if cue.id == "pass1").speaker_id = "GUEST"
    give(project, ("PASSER", "ignore"))
    assert owners(project)["pass1"] == "GUEST" and "pass2" not in owners(project)
    give(project, ("PASSER", OWN))
    assert owners(project) == {**{key: speaker for key, _, _, speaker in LINES}, "pass1": "GUEST"}


@pytest.mark.parametrize("label, role", [("PASSER", "merge:PASSER"), ("PASSER", "merge:NOBODY"), ("PASSER", "someone"), ("NOBODY", "ignore"),
                                         ("HOST", "merge:GUEST"), ("PASSER", "merge:GUEST")])
def test_a_role_that_makes_no_sense_is_refused(label, role):
    """來賓已併入主播：主播不能再併回來賓，別人也不能併進已經沒有自己字幕軌的來賓。"""
    project = film()
    give(project, ("GUEST", "merge:HOST"))
    before = copy.deepcopy(project.to_dict())
    with pytest.raises(ValueError):
        apply_candidate_role(project, load_candidate_snapshot(project), label, role)
    assert project.to_dict() == before


# ---------------------------------------------------------------- 收起來的期間做了別的事

@pytest.mark.parametrize("edit", [
    lambda project: playhead_edit_command(project, "ripple_start", 5000),
    lambda project: ripple_ranges_command(project, [(8000, 10_000), (25_000, 28_000)]),
    lambda project: generate_edit_command(project, [pick("h", 4000, 28_000)]),
    lambda project: ConvertChineseScriptCommand(project, "zh-Hant")], ids=["trim the start", "cut two ranges", "highlight", "traditional"])
@pytest.mark.parametrize("role", [
    pytest.param("ignore", marks=pytest.mark.xfail(strict=True, raises=AssertionError, reason=(
        "忽略某位說話人之後剪了片（或轉了繁體），再恢復這個人：收起來的字幕沒有跟著動，回來時停在剪之前的時間"))),
    "game", "merge:HOST"])
def test_edits_made_meanwhile_reach_the_person_set_aside(role, edit):
    straight = film()
    edit(straight).redo()
    project = film()
    give(project, ("PASSER", role))
    edit(project).redo()
    give(project, ("PASSER", OWN))
    assert rows(project) == rows(straight)


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="併入別人之後切開的字幕，分回來時後半句還留在別人名下")
@pytest.mark.parametrize("role", ["game", "merge:HOST"])
def test_a_caption_split_while_together_parts_as_a_whole(role):
    project = film()
    give(project, ("PASSER", role))
    split_cue_command(project, "pass2", 20_500, "等一", "下说话").redo()
    give(project, ("PASSER", OWN))
    assert [(cue.text, cue.speaker_id) for cue in project.cues if 20_000 <= cue.start_ms < 22_000] == [("等一", "PASSER"), ("下说话", "PASSER")]
