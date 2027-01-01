"""精華只剪短了時間、文字還是整句的字幕：在精華裡移過的頭尾要留著，切開之後兩頭也要回到原本的長度。"""
import copy
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

from tests.test_a_quick_edit_equals_the_ordinary_one import differences
from tests.test_a_speaker_set_aside_comes_back_in_place import OWN, film, give, rows
from tests.test_highlights_make_the_cut_they_promise import pick
from twobyteasr.projects.studio_project import load_project, save_project
from twobyteasr.timeline.studio_caption_timeline import KEY, STASH_KEY
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
from twobyteasr.timeline.studio_commands import (
    AssignSpeakerCommand, EditCueIntervalsCommand, delete_cues_command, merge_cues_command, split_cue_command)
from twobyteasr.timeline.studio_edit_commands import generate_edit_command, restore_full_sequence_command

APP = QApplication.instance() or QApplication([])


def quiet():
    """每句話前後都有一段沒有聲音、但字幕還在的時間：我们开始 說在 12.0–13.0 秒，字幕是 11.7–13.4 秒。"""
    project = film()
    for cue in project.cues:
        cue.start_ms, cue.end_ms = cue.start_ms - 300, cue.end_ms + 400
    return project


def unmeasured():
    """沒有逐字時間的字幕，從哪裡剪開都留著整句的文字：等一下说话 是 20.0–21.25 秒。"""
    project = film()
    for receipt in project.studio_state[KEY]["instances"].values():
        receipt.update(words=[], word_alignment="independent_caption_requires_acoustic_alignment")
    project.asr_evidence = {}
    return project


# 錄影、哪一句、精華收了哪一段，以及這一段從哪裡開始。
END = {"quiet": (quiet, "host2", (11_000, 13_200)), "no words": (unmeasured, "pass2", (19_000, 20_600))}
START = {"quiet": (quiet, "host2", (11_850, 16_000)), "no words": (unmeasured, "pass2", (20_600, 24_000))}
WIDER = [(4000, 6000), (10_000, 24_000)]


def cases(table):
    return pytest.mark.parametrize("make, key, kept", table.values(), ids=table)


def done(command):
    command.redo()
    assert not getattr(command, "error", "")
    return command


def highlight(project, *ranges):
    return done(generate_edit_command(project, [pick(f"h{number}", *each) for number, each in enumerate(ranges)]))


def whole(project):
    command = done(restore_full_sequence_command(project))
    assert STASH_KEY not in project.studio_state
    return command


def one(project, key):
    return next(cue for cue in project.cues if cue.id == key)


def times(project, key):
    cue = one(project, key)
    return cue.start_ms, cue.end_ms


def move(project, key, start_ms, end_ms):
    return done(EditCueIntervalsCommand(project, {key: SimpleNamespace(
        start_ms=start_ms, end_ms=end_ms, speaker_id=one(project, key).speaker_id)}))


def split(project, key, at_ms):
    text = one(project, key).text
    return done(split_cue_command(project, key, at_ms, text[:2], text[2:]))


def spoken(project):
    """每句字幕，不看切開時隨機取的編號。"""
    return [row[1:] for row in rows(project)]


def in_the_cut(kept):
    """錄影裡的時間在精華裡是幾點。"""
    return lambda time: time - kept[0]


# ---------------------------------------------------------------- 用手移過的頭尾

@pytest.mark.parametrize("saved", [False, True], ids=["same session", "saved in between"])
@cases(END)
def test_an_end_moved_by_hand_stays_where_it_was_put(tmp_path, make, key, kept, saved):
    plain, project = make(), make()
    highlight(project, kept)
    start, end = times(project, key)
    assert end + kept[0] < times(plain, key)[1]            # 精華把尾巴剪短了
    move(project, key, start, end - 200)
    move(plain, key, times(plain, key)[0], end + kept[0] - 200)
    if saved:
        project = load_project(save_project(project, tmp_path / "a.2byteproj"))
    whole(project)
    assert spoken(project) == spoken(plain)


@cases(START)
def test_a_start_moved_by_hand_stays_where_it_was_put(make, key, kept):
    plain, project = make(), make()
    highlight(project, kept)
    start, end = times(project, key)
    assert start + kept[0] > times(plain, key)[0]
    move(project, key, start + 100, end)
    move(plain, key, start + kept[0] + 100, times(plain, key)[1])
    whole(project)
    assert spoken(project) == spoken(plain)


@cases(END)
def test_an_end_pulled_out_a_little_does_not_make_the_caption_shorter(make, key, kept):
    """在精華裡拉長一點，返回之後不能反而比原本還短；拉得比原本還長，就照拉的。"""
    for more, less in ((100, True), (1500, False)):
        project = make()
        before = times(project, key)
        highlight(project, kept)
        start, end = times(project, key)
        move(project, key, start, end + more)
        whole(project)
        assert times(project, key) == (before[0], before[1] if less else end + kept[0] + more)


@cases(END)
def test_a_caption_moved_as_a_whole_keeps_its_length(make, key, kept):
    project = make()
    before = times(project, key)
    highlight(project, kept)
    start, end = times(project, key)
    move(project, key, start - 150, end - 150)
    whole(project)
    assert times(project, key) == (before[0] - 150, before[1] - 150)


@cases(END)
def test_the_next_highlight_shows_the_end_that_was_moved(make, key, kept):
    """不必先返回完整錄播：下一次精華收得更多，也用移過的結尾；再返回還是一樣。"""
    plain, project = make(), make()
    highlight(project, kept)
    start, end = times(project, key)
    move(project, key, start, end - 200)
    move(plain, key, times(plain, key)[0], end + kept[0] - 200)
    for each in (project, plain):
        highlight(each, *WIDER)
    assert spoken(project) == spoken(plain)
    for each in (project, plain):
        whole(each)
    assert spoken(project) == spoken(plain)


def test_an_end_in_the_middle_of_the_words_is_still_only_the_cuts():
    """只看得到前半句時，尾巴是精華剪出來的：移動它，不代表整句要在那裡結束。"""
    project = film()
    highlight(project, (19_000, 20_600))
    start, end = times(project, "pass2")
    assert one(project, "pass2").text == "等一"
    move(project, "pass2", start, end - 100)
    whole(project)
    assert times(project, "pass2") == (20_000, 21_250) and one(project, "pass2").text == "等一下说话"


# ---------------------------------------------------------------- 切開之後

@pytest.mark.parametrize("saved", [False, True], ids=["same session", "saved in between"])
@pytest.mark.parametrize("make, key, kept", [*END.values(), *START.values()],
                         ids=[f"{name}, {side}" for side, table in (("end", END), ("start", START)) for name in table])
def test_the_halves_of_a_split_have_the_ends_of_the_caption(tmp_path, make, key, kept, saved):
    plain, project = make(), make()
    at = 12_500 if key == "host2" else 20_300 if kept in END["no words"] else 20_900
    highlight(project, kept)
    split(project, key, in_the_cut(kept)(at))
    split(plain, key, at)
    if saved:
        project = load_project(save_project(project, tmp_path / "a.2byteproj"))
    whole(project)
    assert spoken(project) == spoken(plain)
    assert restore_full_sequence_command(project) is None


@cases(END)
def test_the_next_highlight_shows_the_halves_with_their_ends(make, key, kept):
    plain, project = make(), make()
    at = 12_500 if key == "host2" else 20_300
    highlight(project, kept)
    split(project, key, in_the_cut(kept)(at))
    split(plain, key, at)
    for each in (project, plain):
        highlight(each, *WIDER)
    assert spoken(project) == spoken(plain)
    for each in (project, plain):
        highlight(each, kept)
    assert spoken(project) == spoken(plain)
    for each in (project, plain):
        whole(each)
    assert spoken(project) == spoken(plain)


@cases(END)
def test_what_was_done_to_a_half_stays(make, key, kept):
    """後半句移過結尾，就照移的；整個刪掉，前半句不會因此變長。"""
    at = in_the_cut(kept)(12_500 if key == "host2" else 20_300)
    project = make()
    highlight(project, kept)
    split(project, key, at)
    second = next(cue for cue in project.cues if cue.id.startswith(key + "-"))
    move(project, second.id, second.start_ms, second.end_ms - 100)
    end = second.end_ms
    whole(project)
    assert times(project, second.id) == (at + kept[0], end + kept[0])

    project = make()
    start = times(project, key)[0]
    highlight(project, kept)
    split(project, key, at)
    done(delete_cues_command(project, [next(cue.id for cue in project.cues if cue.id.startswith(key + "-"))]))
    whole(project)
    assert [times(project, cue.id) for cue in project.cues if cue.id.startswith(key)] == [(start, at + kept[0])]


@cases(END)
def test_a_half_given_to_someone_else_has_the_end_too(make, key, kept):
    plain, project = make(), make()
    at = 12_500 if key == "host2" else 20_300
    highlight(project, kept)
    split(project, key, in_the_cut(kept)(at))
    split(plain, key, at)
    for each in (project, plain):
        done(AssignSpeakerCommand(each, [next(cue.id for cue in each.cues if cue.id.startswith(key + "-"))], "GUEST"))
    whole(project)
    assert spoken(project) == spoken(plain)


@pytest.mark.parametrize("order", ["back before the return", "back after the return", "another highlight meanwhile"])
@pytest.mark.parametrize("change", ["moved", "split"])
@cases(END)
def test_a_speaker_who_was_ignored_meanwhile_comes_back_with_the_same_ends(make, key, kept, change, order):
    plain, project = make(), make()
    person, at = one(project, key).speaker_id, 12_500 if key == "host2" else 20_300
    highlight(project, kept)
    if change == "split":
        split(project, key, in_the_cut(kept)(at))
        split(plain, key, at)
    else:
        start, end = times(project, key)
        move(project, key, start, end - 200)
        move(plain, key, times(plain, key)[0], end + kept[0] - 200)
    give(project, (person, "ignore"))
    if order == "another highlight meanwhile":
        highlight(project, *WIDER)
    if order == "back before the return":
        give(project, (person, OWN))
    done(restore_full_sequence_command(project))
    if order != "back before the return":
        give(project, (person, OWN))
    assert spoken(project) == spoken(plain)
    assert STASH_KEY not in project.studio_state


def test_a_caption_joined_with_the_next_one_has_its_end():
    """併成一句的字幕，頭是第一句的，尾是第二句的。"""
    project = quiet()
    for cue in project.cues:
        cue.speaker_id = "HOST"
    plain = copy.deepcopy(project)
    highlight(project, (4900, 13_200))
    for each in (project, plain):
        done(merge_cues_command(each, ["pass1", "host2"]))
        assert len(each.cues) == (1 if each is project else 5)
    whole(project)
    assert spoken(project) == spoken(plain)


def test_two_pieces_of_a_caption_joined_again_have_both_its_ends():
    """精華拿掉中間的「开」、頭尾也剪短；剩下兩段併成一句之後返回，字都在，頭和尾是原本的。"""
    project = quiet()
    highlight(project, (11_850, 12_500), (12_750, 13_200))
    assert [cue.text for cue in project.cues] == ["我们", "始"]
    done(merge_cues_command(project, [cue.id for cue in project.cues]))
    assert len(project.cues) == 1
    whole(project)
    here = [cue for cue in project.cues if 11_000 < cue.start_ms < 14_000]
    assert "".join(cue.text for cue in here) == "我们开始"
    assert (here[0].start_ms, here[-1].end_ms) == (11_700, 13_400)


def test_words_that_lie_before_their_caption_do_not_stop_the_return():
    """切得比說話還晚，後半句的字就在字幕開始之前：精華剪到這種字幕，仍要能返回，一個字也不少。"""
    project = quiet()
    highlight(project, (18_290, 21_290))
    text = one(project, "pass2").text
    done(split_cue_command(project, "pass2", 21_140 - 18_290, text[:3], text[3:]))
    move(project, "pass2", 20_540 - 18_290, 21_140 - 18_290)
    highlight(project, (11_850, 21_140))
    done(split_cue_command(project, "pass2", 20_960 - 11_850, text[:2], text[2:3]))
    whole(project)
    assert sorted("".join(cue.text for cue in project.cues if cue.id.startswith("pass2"))) == sorted(text)
    assert all(cue.start_ms < cue.end_ms for cue in project.cues)


@cases(END)
def test_a_deletion_elsewhere_in_the_highlight_does_not_matter(make, key, kept):
    plain, project = make(), make()
    at = 12_500 if key == "host2" else 20_300
    highlight(project, kept)
    done(ripple_ranges_command(project, [(100, 300)]))
    split(project, key, in_the_cut(kept)(at) - 200)
    split(plain, key, at)
    whole(project)
    assert spoken(project) == spoken(plain)


@pytest.mark.parametrize("change", ["moved", "split"])
@cases(END)
def test_every_step_goes_back_and_forward_exactly(make, key, kept, change):
    project = make()
    states, commands = [copy.deepcopy(project.to_dict())], []

    def step(action):
        commands.append(action())
        states.append(copy.deepcopy(project.to_dict()))
    step(lambda: highlight(project, kept))
    start, end = times(project, key)
    step(lambda: move(project, key, start, end - 200) if change == "moved" else split(project, key, (start + end) // 2))
    step(lambda: highlight(project, *WIDER))
    step(lambda: whole(project))
    first = 2 if change == "moved" else 0           # 只復原移動字幕這一步，沒有剪精華時也會留下幾個算出來的欄位
    for _ in range(2):
        for number in reversed(range(first, len(commands))):
            commands[number].undo()
            assert [row for row in differences(states[number], project.to_dict()) if row[0] != "/updated_at"] == []
        for number, command in list(enumerate(commands))[first:]:
            command.redo()
            assert [row for row in differences(states[number + 1], project.to_dict()) if row[0] != "/updated_at"] == []
