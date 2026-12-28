"""精華沒收進去的字幕先收著；這時說話人被忽略、併走或刪掉，返回完整錄影時字幕要跟著那個人走，不能掛在名單裡沒有的人名下。"""
import copy

import pytest
from PySide6.QtWidgets import QApplication

from tests.test_a_quick_edit_equals_the_ordinary_one import differences
from tests.test_a_speaker_set_aside_comes_back_in_place import LINES, OWN, film, give, owners, people, rows
from tests.test_captions_set_aside_follow_the_film import long_film
from tests.test_highlights_make_the_cut_they_promise import pick
from tests.test_managed_recognition_project_20261207 import opened
from twobyteasr.projects.range_speakers import KEY as RANGE_SPEAKERS, clean_range_speakers
from twobyteasr.projects.single_speaker import confirm_single_speaker_command
from twobyteasr.projects.speaker_organization import organization_command, speaker_edit_command
from twobyteasr.projects.studio_project import StudioSpeaker, load_project, save_project, speaker_record
from twobyteasr.timeline import caption_revision
from twobyteasr.timeline.studio_caption_timeline import STASH_KEY
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
from twobyteasr.timeline.studio_commands import AssignSpeakerCommand
from twobyteasr.timeline.studio_edit_commands import generate_edit_command, restore_full_sequence_command
from twobyteasr.timeline.studio_track_delete import DeleteSubtitleTracksCommand

APP = QApplication.instance() or QApplication([])
# 第一種把路人的後兩句整句留在外面，第二種從第二句中間切開，第三種路人一句都沒收進去。
CUTS = {"left out": [("h", 4000, 13_000)], "cut in half": [("h", 20_500, 48_000)], "all left out": [("h", 11_000, 16_000)]}


def done(command):
    command.redo()
    assert not getattr(command, "error", "")
    return command


def highlight(project, name):
    return done(generate_edit_command(project, [pick(*each) for each in CUTS[name]]))


def whole(project):
    return done(restore_full_sequence_command(project))


WAYS = {
    "ignore": lambda p: give(p, ("PASSER", "ignore")),
    "game": lambda p: give(p, ("PASSER", "game")),
    "merge": lambda p: give(p, ("PASSER", "merge:HOST")),
    "merged, then all ignored": lambda p: give(p, ("PASSER", "merge:HOST"), ("HOST", "ignore")),
    "card onto card": lambda p: done(speaker_edit_command(p, {"PASSER"}, target="HOST")),
    "card onto card twice": lambda p: (done(speaker_edit_command(p, {"PASSER"}, target="GUEST")),
                                       done(speaker_edit_command(p, {"GUEST"}, target="HOST")))[1],
    "batch merge": lambda p: done(organization_command(p, {"PASSER"}, "merge", "HOST")),
    "batch game": lambda p: done(organization_command(p, {"PASSER"}, "background")),
    "one lane": lambda p: done(organization_command(p, {"PASSER", "GUEST", "HOST"}, "single")),
    "one person": lambda p: done(confirm_single_speaker_command(p, target_id="HOST")),
    "batch delete": lambda p: done(organization_command(p, {"PASSER"}, "delete")),
    "delete the track": lambda p: done(DeleteSubtitleTracksCommand(p, {"PASSER"})),
}
DELETED = ("batch delete", "delete the track")


def lines(project):
    """每句字幕，連譯文一起；每一句的說話人都要在名單上。"""
    listed = people(project)
    assert all(cue.speaker_id in listed for cue in project.cues)
    return rows(project)


def snapshot(project):
    return copy.deepcopy(project.to_dict())


def changed(before, project):
    return [row for row in differences(before, project.to_dict()) if row[0] != "/updated_at"]


# ---------------------------------------------------------------- 先剪精華，再改說話人，再返回完整錄影

@pytest.mark.parametrize("saved", [False, True], ids=["same session", "saved in between"])
@pytest.mark.parametrize("cut", CUTS)
@pytest.mark.parametrize("way", [way for way in WAYS if way not in DELETED])
def test_the_whole_recording_is_as_if_no_highlight_was_ever_cut(tmp_path, way, cut, saved):
    straight, project = film(), film()
    WAYS[way](straight)
    highlight(project, cut)
    WAYS[way](project)
    if saved:
        project = load_project(save_project(project, tmp_path / "a.2byteproj"))
    whole(project)
    assert lines(project) == lines(straight)
    assert set(people(project)) == set(people(straight))
    assert restore_full_sequence_command(project) is None        # 已經是完整錄影，再按一次不該多出一步


@pytest.mark.parametrize("saved", [False, True], ids=["same session", "saved in between"])
@pytest.mark.parametrize("cut, gone", [("left out", {"pass1"}), ("cut in half", {"pass3"}), ("all left out", set())], ids=CUTS)
@pytest.mark.parametrize("way", DELETED)
def test_a_deleted_speaker_returns_with_what_the_highlight_did_not_show_whole(tmp_path, way, cut, gone, saved):
    """刪掉說話人時，只有精華裡整句看得到的字幕跟著刪；沒收進去的、只露出半句的，返回完整錄影時連同說話人一起回來。"""
    project = film()
    highlight(project, cut)
    WAYS[way](project)
    if saved:
        project = load_project(save_project(project, tmp_path / "a.2byteproj"))
    whole(project)
    assert lines(project) == [row for row in lines(film()) if row[0] not in gone]
    assert people(project) == people(film())
    assert restore_full_sequence_command(project) is None


@pytest.mark.parametrize("cut", CUTS)
@pytest.mark.parametrize("way", [way for way in WAYS if way != "card onto card twice"])          # 那一種是兩步
def test_every_step_goes_back_and_forward_exactly(way, cut):
    project = film()
    states, commands = [snapshot(project)], []
    for step in (lambda p: highlight(p, cut), WAYS[way], whole):
        commands.append(step(project))
        states.append(snapshot(project))
    for _ in range(2):
        for number in reversed(range(len(commands))):
            commands[number].undo()
            assert not getattr(commands[number], "error", "") and not changed(states[number], project)
        for number, command in enumerate(commands):
            command.redo()
            assert not getattr(command, "error", "") and not changed(states[number + 1], project)


# ---------------------------------------------------------------- 這個人之後又回來

@pytest.mark.parametrize("cut", CUTS)
@pytest.mark.parametrize("role", ["ignore", "game", "merge:HOST"])
@pytest.mark.parametrize("order", ["cut role whole own", "cut role own whole", "role cut own whole", "role cut whole own"])
def test_the_speaker_gets_every_caption_back(order, role, cut):
    project = film()
    before, who = lines(project), people(project)
    commands, states = [], [snapshot(project)]
    for step in order.split():
        commands.append({"cut": lambda: highlight(project, cut), "whole": lambda: whole(project),
                         "role": lambda: give(project, ("PASSER", role)), "own": lambda: give(project, ("PASSER", OWN))}[step]())
        states.append(snapshot(project))
    assert lines(project) == before
    assert people(project) == who
    for number in reversed(range(len(commands))):
        commands[number].undo()                  # 這裡以前會被拒絕：字幕掛在名單裡沒有的人名下
        assert not getattr(commands[number], "error", "") and not changed(states[number], project)


@pytest.mark.parametrize("first, second", [("PASSER", "HOST"), ("HOST", "PASSER")])
def test_two_people_ignored_together_come_back_one_by_one(first, second):
    project = film()
    before = lines(project)
    highlight(project, "all left out")
    give(project, ("PASSER", "merge:HOST"), ("HOST", "ignore"))
    whole(project)
    assert set(owners(project).values()) == {"GUEST"}
    give(project, (first, OWN))
    give(project, (second, OWN))
    assert lines(project) == before


def test_cuts_after_the_return_reach_captions_nobody_saw_return():
    """精華 → 忽略 → 返回完整錄影 → 再剪 → 恢復：收起來的那幾句也要照後來那一刀移動。"""
    straight, project = film(), film()
    for each in (straight, project):
        highlight(each, "all left out")
    give(project, ("PASSER", "ignore"))
    for each in (straight, project):
        whole(each)
        done(ripple_ranges_command(each, [(8000, 10_000), (25_000, 28_000)]))
    give(project, ("PASSER", OWN))
    assert lines(project) == lines(straight)


def test_corrected_words_move_with_a_caption_nobody_saw_return():
    """字幕收著時也帶著校正過的逐字時間；忽略期間返回又再剪一刀，這份時間要一起移動。"""
    straight, project = film(), film()
    for each in (straight, project):
        each.studio_state["term_word_overrides"] = {"pass3": dict(text="走了再见", alignment_provenance="case_only", words=[
            dict(text=letter, start_ms=44_000 + 250 * n, end_ms=44_250 + 250 * n) for n, letter in enumerate("走了再见")])}
        highlight(each, "left out")
    give(project, ("PASSER", "ignore"))
    for each in (straight, project):
        whole(each)
        done(ripple_ranges_command(each, [(8000, 10_000)]))
    give(project, ("PASSER", OWN))
    assert lines(project) == lines(straight)


def test_a_merged_speaker_ignored_out_of_the_game_sound():
    """路人併入來賓 → 剪精華 → 來賓改成遊戲聲 → 忽略路人：收著的那幾句是路人的，不能留在遊戲聲裡。"""
    project = film()
    give(project, ("PASSER", "merge:GUEST"))
    highlight(project, "left out")
    give(project, ("GUEST", "game"), ("PASSER", "ignore"))
    whole(project)
    assert owners(project) == {"host1": "HOST", "host2": "HOST", "guest1": "GAME_BACKGROUND"}
    give(project, ("PASSER", OWN))
    assert {key for key, who in owners(project).items() if who == "PASSER"} == {"pass1", "pass2", "pass3"}
    lines(project)


def test_a_second_highlight_while_away():
    """連著剪兩次精華，返回時只拿得回第一次剩下的半句：從來沒人被忽略時也是這樣，這裡只比兩邊相同。"""
    straight, project = film(), film()
    highlight(straight, "cut in half")
    highlight(project, "cut in half")
    give(project, ("PASSER", "ignore"))
    for each in (straight, project):
        done(generate_edit_command(each, [pick("again", 30_000, 45_000)]))
        whole(each)
    give(project, ("PASSER", OWN))
    assert lines(project) == lines(straight)


def test_half_a_caption_given_to_someone_else_does_not_leave_the_words_twice():
    """精華切剩的半句改給來賓，路人被忽略後返回完整錄影，再恢復路人：整句只能有一份，而且是來賓的。"""
    straight, project = film(), film()
    for each in (straight, project):
        highlight(each, "cut in half")
        half = next(cue for cue in each.cues if cue.speaker_id == "PASSER" and cue.text != "走了再见")
        done(AssignSpeakerCommand(each, [half.id], "GUEST"))
    give(project, ("PASSER", "ignore"))
    for each in (straight, project):
        whole(each)
    give(project, ("PASSER", OWN))
    assert lines(project) == lines(straight) == [
        (*row[:4], "GUEST", *row[5:]) if row[0] == "pass2" else row for row in lines(film())]


# ---------------------------------------------------------------- 名單裡的人不能太早收掉

def test_the_game_sound_track_stays_for_captions_still_to_come():
    project = film()
    highlight(project, "left out")
    give(project, ("PASSER", "game"), ("HOST", "game"))
    done(ripple_ranges_command(project, [(0, 3000)]))                    # 路人留在片裡的那句也剪掉
    give(project, ("HOST", OWN))
    assert "GAME_BACKGROUND" in people(project)
    whole(project)
    assert {key for key, who in owners(project).items() if who == "GAME_BACKGROUND"} >= {"pass2", "pass3"}
    lines(project)


def test_someone_found_in_a_range_is_not_cleaned_away_while_their_captions_wait():
    project = film()
    project.speakers.append(StudioSpeaker("range-1", "局部识别"))
    project.generation_metadata[RANGE_SPEAKERS] = {"range-1": speaker_record(project.speakers[-1])}
    done(AssignSpeakerCommand(project, ["pass2"], "range-1"))
    highlight(project, "left out")
    assert clean_range_speakers(project) == ()
    whole(project)
    assert owners(project)["pass2"] == "range-1"
    lines(project)


@pytest.mark.parametrize("role, left_out", [
    ("game", {"pass2": "GAME_BACKGROUND", "pass3": "GAME_BACKGROUND"}), ("ignore", {}), ("merge:HOST", {"pass2": "HOST", "pass3": "HOST"}),
], ids=["game", "ignore", "merge:HOST"])
def test_captions_left_out_go_where_their_deleted_speaker_is_set_to_later(role, left_out):
    """精華裡看得到的那句跟著字幕軌刪掉；沒收進去的兩句還在，照說話人後來的用途回來。"""
    project = film()
    highlight(project, "left out")
    done(DeleteSubtitleTracksCommand(project, {"PASSER"}))
    give(project, ("PASSER", role))
    whole(project)
    assert {key: who for key, who in owners(project).items() if key.startswith("pass")} == left_out
    lines(project)


def test_putting_others_back_keeps_the_game_sound_track_that_captions_wait_for():
    project = film()
    highlight(project, "all left out")
    give(project, ("PASSER", "game"))
    done(organization_command(project, {"GAME_BACKGROUND"}, "restore"))
    whole(project)
    assert {key for key, who in owners(project).items() if who == "GAME_BACKGROUND"} == {"pass1", "pass2", "pass3"}
    lines(project)


@pytest.mark.parametrize("other", ["GUEST", "HOST"])
def test_after_everyone_is_one_person_others_can_still_change(other):
    """先標成遊戲聲、剪精華，再確認全片同一個人：之後改別人的用途，不能讓收著的字幕失去歸屬。"""
    project = film()
    give(project, ("PASSER", "game"))
    highlight(project, "left out")
    done(confirm_single_speaker_command(project, target_id="HOST"))
    give(project, (other, "game" if other == "GUEST" else "unconfirmed"))
    whole(project)
    assert {"pass2", "pass3"} <= set(owners(project))
    lines(project)


# 名單上改了好幾步，每一步之間精華都還沒還原。結果都要和從沒剪過精華一樣。
STEPS = {
    "ignored, then everyone is one person": [
        lambda p: give(p, ("PASSER", "ignore")),
        lambda p: done(confirm_single_speaker_command(p, target_id="GUEST"))],
    "a card merge ignored, then the first one has a track again": [
        lambda p: done(speaker_edit_command(p, {"PASSER"}, target="HOST")),
        lambda p: give(p, ("HOST", "ignore")),
        lambda p: give(p, ("GUEST", "merge:PASSER"))],
    "a merge into game sound, then its first track is put back": [
        lambda p: done(organization_command(p, {"GUEST"}, "single")),
        lambda p: give(p, ("PASSER", "merge:GUEST"), ("GUEST", "game")),
        lambda p: done(organization_command(p, {"SUBTITLES"}, "restore"))],
    "put back while the role still says ignored": [
        lambda p: done(organization_command(p, {"PASSER"}, "background")),
        lambda p: give(p, ("PASSER", "ignore")),
        lambda p: done(organization_command(p, {"GAME_BACKGROUND"}, "restore")),
        lambda p: give(p, ("PASSER", "game"), ("HOST", "ignore"))],
}


@pytest.mark.parametrize("cut", CUTS)
@pytest.mark.parametrize("steps", STEPS)
def test_several_changes_in_a_row_end_where_they_would_without_a_highlight(steps, cut):
    straight, project = film(), film()
    before = snapshot(project)
    commands = [highlight(project, cut)]
    for step in STEPS[steps]:
        step(straight)
        commands.append(step(project))
    commands.append(whole(project))
    assert owners(project) == owners(straight)
    assert lines(project) == lines(straight)
    for command in reversed([command for command in commands if command is not None]):
        command.undo()
        assert not getattr(command, "error", "")
    assert not changed(before, project)


def test_someone_ignored_can_still_come_back_after_everyone_is_one_person():
    """確認「全片同一個人」說的是名單上的人；先前忽略的人不在其中，之後仍要能恢復，而且時間要對。"""
    project = film()
    give(project, ("PASSER", "ignore"))
    done(confirm_single_speaker_command(project, target_id="HOST"))
    assert set(people(project)) == {"HOST"}
    done(ripple_ranges_command(project, [(2500, 3500)]))
    give(project, ("PASSER", OWN))
    assert {cue.id: (cue.start_ms, cue.speaker_id) for cue in project.cues} == {
        "host1": (1000, "HOST"), "pass1": (4000, "PASSER"), "host2": (11_000, "HOST"),
        "pass2": (19_000, "PASSER"), "guest1": (29_000, "HOST"), "pass3": (43_000, "PASSER")}


def test_a_merge_taken_apart_in_the_board_is_over():
    """合併後用「恢復原歸屬」拆開，再忽略：收著的字幕要跟著被忽略的人，不能又回到當初併入的人那裡。"""
    project = film()
    done(speaker_edit_command(project, {"PASSER"}, target="HOST"))
    done(organization_command(project, {"HOST"}, "restore"))
    assert owners(project) == {key: who for key, _start, _text, who in LINES}
    highlight(project, "left out")
    give(project, ("PASSER", "ignore"))
    whole(project)
    assert "PASSER" not in people(project)
    assert not {"pass1", "pass2", "pass3"} & set(owners(project))


def test_a_card_merge_taken_apart_takes_the_waiting_captions_along():
    project = film()
    before = lines(project)
    highlight(project, "left out")
    done(speaker_edit_command(project, {"PASSER"}, target="HOST"))
    whole(project)
    done(organization_command(project, {"HOST"}, "restore"))
    assert lines(project) == before


@pytest.mark.parametrize("action", ["merge", "background"])
def test_a_batch_put_back_takes_the_waiting_captions_along(action):
    project = film()
    before = lines(project)
    highlight(project, "left out")
    done(organization_command(project, {"PASSER"}, action, "HOST" if action == "merge" else None))
    done(organization_command(project, {"HOST" if action == "merge" else "GAME_BACKGROUND"}, "restore"))
    whole(project)
    assert lines(project) == before


@pytest.mark.parametrize("action", ["background", "single", "identity_delete"])
def test_a_batch_decision_in_a_project_from_before_this_was_fixed(action):
    """以前批量整理不會動到收著的字幕，存檔裡還是原來的人；返回完整錄影時照當時的決定歸位。"""
    straight, project = film(), film()
    highlight(project, "left out")
    everyone = {"PASSER"} if action == "background" else {"PASSER", "GUEST", "HOST"}
    for each in (straight, project):
        done(organization_command(each, everyone, action))
    names = {key: who for key, _start, _text, who in LINES}
    for entry in project.studio_state[STASH_KEY]["entries"]:
        entry["cue"]["speaker_id"] = names[entry["cue"]["id"]]
    whole(project)
    assert lines(project) == lines(straight)


# ---------------------------------------------------------------- 長片

def test_a_long_project_reopened_with_someone_ignored(tmp_path):
    project = long_film(tmp_path / "a.2byteproj")
    before = lines(project)
    done(generate_edit_command(project, [pick("h", 0, 300_000)]))
    give(project, ("S01", "ignore"))
    project = opened(save_project(project, tmp_path / "b.2byteproj"))
    away = snapshot(opened(tmp_path / "b.2byteproj"))
    done(ripple_ranges_command(project, [(20_000, 23_000)])).undo()
    assert caption_revision.available(project) is not None               # 有字幕收著，剪片仍走快速路徑
    command = whole(project)
    assert {cue.speaker_id for cue in project.cues} == {"S00"}
    command.undo()
    assert not changed(away, project)
    command.redo()
    project = opened(save_project(project, tmp_path / "c.2byteproj"))
    give(project, ("S01", OWN))
    # 只比回來的這位：旁邊那位的字幕在這位不在時不再提早收尾，和剪片無關。
    back = [row for row in lines(project) if row[4] == "S01"]
    assert back and back == [row for row in before if row[4] == "S01"]
