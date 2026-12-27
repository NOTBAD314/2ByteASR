"""剪出精華再返回完整錄播：被剪到的字幕要整句回來，起訖時間也要和原本一樣；在精華裡改過的地方不能被蓋掉。"""
import copy
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

from tests.test_a_speaker_set_aside_comes_back_in_place import OWN, film, give, rows
from tests.test_captions_left_out_keep_their_translation_and_recording import back_and_forth, made_by_an_older_version
from tests.test_managed_recognition_project_20261207 import opened, recognised
from tests.test_returning_to_the_whole_recording_keeps_every_caption import corrected, highlight, saved
from twobyteasr.projects.studio_project import save_project
from twobyteasr.recognition.cue_word_alignment import cue_words
from twobyteasr.subtitle_rules import subtitle_translation
from twobyteasr.timeline.studio_caption_timeline import CLOCK, KEY, STASH_KEY
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
from twobyteasr.timeline.studio_commands import (
    EditCueIntervalsCommand, SetCueFieldsCommand, delete_cues_command, split_cue_command)
from twobyteasr.timeline.studio_edit_commands import razor_video_command, restore_full_sequence_command
from twobyteasr.timeline.studio_edit_sequence import sequence_of, store_sequence
from twobyteasr.timeline.studio_media_pool import sync_primary_video_track_from_sequence

APP = QApplication.instance() or QApplication([])
UNMEASURED = "independent_caption_requires_acoustic_alignment"
ALL = (0, 60_000)


def measured():
    return film()


def unmeasured():
    """沒有逐字時間的字幕；證據時鐘與原有的複核記號也要留著。"""
    project = film()
    for number, receipt in enumerate(project.studio_state[KEY]["instances"].values()):
        receipt.update(words=[], word_alignment=UNMEASURED)
        receipt[CLOCK] = 40 + number
    project.studio_state[KEY]["instances"]["pass2"]["needs_review"] = "earlier mark"
    project.asr_evidence = {}
    return project


def quiet():
    """每句話前後都有一段沒有聲音、但字幕還在的時間。"""
    project = film()
    for cue in project.cues:
        cue.start_ms, cue.end_ms = cue.start_ms - 300, cue.end_ms + 400
    return project


KINDS = {"words": measured, "corrected": lambda: corrected("host2", "pass2", "guest1"), "no words": unmeasured, "quiet": quiet}
# host2 12.0–13.0 秒，pass2 20.0–21.25 秒，guest1 30.0–30.75 秒。
CUTS = {
    "end": [(11_000, 20_600)],
    "start": [(20_600, 32_000)],
    "both ends": [(20_300, 20_800)],
    "middle out": [(19_000, 20_300), (20_800, 22_000)],
    "between two words": [(20_500, 32_000), (4000, 20_500)],
    "pause taken out": [(19_000, 20_500), (20_510, 22_000)],
    "after the last word": [(11_000, 13_200)],
    "before the first word": [(11_850, 13_600), (29_800, 31_300)],
    "neighbours": [(11_000, 20_500), (20_500, 22_000)],
}
IN_A_ROW = {
    "narrower": ([(11_000, 20_600)], [(19_000, 20_300)]),
    "narrower from the start": ([(20_300, 32_000)], [(20_800, 31_000)]),
    "gone": ([(11_000, 20_600)], [(11_000, 14_000)]),
    "gone from the start": ([(20_600, 32_000)], [(29_000, 46_000)]),
    "wider": ([(20_300, 20_800)], [(4000, 46_000)]),
    "halves": ([(19_000, 20_300), (20_800, 22_000)], [(20_900, 22_000)]),
    "halves again": ([(20_500, 32_000), (4000, 20_500)], [(20_100, 20_800)]),
    "quiet ends": ([(11_000, 13_200)], [(11_850, 13_100)]),
    "three": ([(11_000, 21_100)], [(19_000, 20_800)], [(20_100, 20_400)]),
    "all of it": ([(11_000, 13_200), (19_000, 20_600)], [ALL]),
}


def marks(project):
    """字幕收據裡，剪輯可能留下的記號與證據時鐘。"""
    receipts = project.studio_state[KEY]["instances"]
    return {cue.id: (receipts[cue.id].get(CLOCK), receipts[cue.id].get("needs_review"), "cut_ends" in receipts[cue.id])
            for cue in project.cues}


def everything(project):
    return rows(project), marks(project), subtitle_translation.statuses(project), copy.deepcopy(
        project.studio_state.get("term_word_overrides", {}))


def back(project):
    command = restore_full_sequence_command(project)
    command.redo()
    assert STASH_KEY not in project.studio_state
    return command


def one(project, key):
    return next(cue for cue in project.cues if cue.id == key)


def times(project, key):
    cue = one(project, key)
    return cue.start_ms, cue.end_ms


def edit(project, key, **changes):
    SetCueFieldsCommand(project, key, changes, "改字幕").redo()


def move(project, key, start_ms, end_ms):
    EditCueIntervalsCommand(project, {key: SimpleNamespace(
        start_ms=start_ms, end_ms=end_ms, speaker_id=one(project, key).speaker_id)}).redo()


# ---------------------------------------------------------------- 整句回來

@pytest.mark.parametrize("reopened", [False, True], ids=["same session", "saved in between"])
@pytest.mark.parametrize("ranges", CUTS.values(), ids=CUTS)
@pytest.mark.parametrize("kind", KINDS.values(), ids=KINDS)
def test_a_caption_a_highlight_cut_comes_back_as_it_was(tmp_path, kind, ranges, reopened):
    project = kind()
    before = everything(project)
    highlight(project, ranges)
    if reopened:
        project = saved(project, tmp_path / "cut.2byteproj")
    back(project)
    assert everything(project) == before


@pytest.mark.parametrize("reopened", [False, True], ids=["same session", "saved in between"])
@pytest.mark.parametrize("cuts", IN_A_ROW.values(), ids=IN_A_ROW)
@pytest.mark.parametrize("kind", KINDS.values(), ids=KINDS)
def test_several_highlights_in_a_row_take_nothing_away(tmp_path, kind, cuts, reopened):
    project = kind()
    before = everything(project)
    for number, ranges in enumerate(cuts):
        highlight(project, ranges)
        if reopened:
            project = saved(project, tmp_path / f"cut {number}.2byteproj")
    back(project)
    assert everything(project) == before


@pytest.mark.parametrize("cuts", [IN_A_ROW["narrower"], IN_A_ROW["gone from the start"], IN_A_ROW["halves"]],
                         ids=["narrower", "gone", "halves"])
def test_two_highlights_made_by_an_older_version_are_put_right_too(cuts):
    project = film()
    texts = [row[:5] + row[6:] for row in rows(project)]
    for ranges in cuts:
        highlight(project, ranges)
    back(made_by_an_older_version(project))
    assert [row[:5] + row[6:] for row in rows(project)] == texts


@pytest.mark.parametrize("cuts", [[CUTS["end"]], [CUTS["after the last word"]], [CUTS["between two words"]],
                                  IN_A_ROW["narrower"], IN_A_ROW["quiet ends"]],
                         ids=["end", "after the last word", "between two words", "narrower", "quiet ends"])
@pytest.mark.parametrize("kind", KINDS.values(), ids=KINDS)
def test_every_step_goes_back_and_forward_exactly(kind, cuts):
    project = kind()
    states, commands = [copy.deepcopy(project.to_dict())], []
    for ranges in cuts:
        commands.append(highlight(project, ranges))
        states.append(copy.deepcopy(project.to_dict()))
    commands.append(back(project))
    states.append(copy.deepcopy(project.to_dict()))
    back_and_forth(project, states, commands)


def test_the_ends_are_back_as_soon_as_the_film_there_is():
    """不必返回完整錄播：後一次精華把那一段收回來，字幕就有原本的長度。"""
    project = quiet()
    highlight(project, [(11_850, 13_200)])
    assert times(project, "host2") == (150, 1150)
    highlight(project, [(11_000, 14_000)])
    assert times(project, "host2") == (700, 2400)


def test_the_length_comes_back_when_the_film_was_pulled_out_by_hand():
    """影片已經拉回完整長度，只有字幕還短著：返回完整錄播仍要把它補回來。"""
    project = quiet()
    before = everything(project)
    highlight(project, [(0, 13_200)])
    sequence = sequence_of(project)
    sequence.segments[0].source_out_ms = sequence.segments[0].timeline_out_ms = 60_000
    store_sequence(project, sequence)
    sync_primary_video_track_from_sequence(project, sequence)
    project.studio_state.pop(STASH_KEY)
    back(project)
    assert rows(project) == [row for row in before[0] if row[1] < 13_000]
    assert restore_full_sequence_command(project) is None


# ---------------------------------------------------------------- 影片只切開、沒剪掉

@pytest.mark.parametrize("ranges", [[ALL], [(11_000, 32_000)], [(11_000, 13_200), (20_300, 22_000)]],
                         ids=["whole", "inside", "through captions"])
@pytest.mark.parametrize("points", [(20_500,), (20_600,), (13_200,), (11_850, 12_500, 20_100, 30_400)],
                         ids=["between words", "in a word", "after the words", "many"])
@pytest.mark.parametrize("kind", KINDS.values(), ids=KINDS)
def test_a_split_in_the_film_does_not_split_the_captions(kind, points, ranges):
    project, plain = kind(), kind()
    before = everything(project)
    for point in points:
        razor_video_command(project, point).redo()
    if ranges != [ALL]:
        highlight(project, ranges)
        highlight(plain, ranges)
        assert [row[1:] for row in rows(project)] == [row[1:] for row in rows(plain)]
        back(project)
    else:
        highlight(project, [(10_000, 50_000)])
        razor_video_command(project, 10_500).redo()              # 精華裡再切開 pass2
        back(project)
    assert everything(project) == before


# ---------------------------------------------------------------- 在精華裡改過的不能被蓋掉

SHORTENED = {"no words": (unmeasured, "pass2", [(11_000, 20_600)], (20_000, 21_250)),
             "quiet": (quiet, "host2", [(11_000, 13_200)], (11_700, 13_400))}


@pytest.fixture(params=SHORTENED.values(), ids=SHORTENED)
def shortened(request):
    """一句文字完整、但尾端被剪短的字幕。"""
    kind, key, ranges, whole = request.param
    project = kind()
    highlight(project, ranges)
    cue = one(project, key)
    assert cue.end_ms - cue.start_ms < whole[1] - whole[0]
    return project, key, whole


def test_a_new_text_stays_and_the_length_comes_back(shortened):
    project, key, whole = shortened
    edit(project, key, text="改过的字")
    back(project)
    assert one(project, key).text == "改过的字" and times(project, key) == whole


def test_a_new_translation_and_speaker_stay(shortened):
    project, key, whole = shortened
    subtitle_translation.set_manual(project, key, "mine")
    edit(project, key, speaker_id="GUEST")
    back(project)
    assert next(row[4:6] for row in rows(project) if row[0] == key) == ("GUEST", "mine") and times(project, key) == whole


def test_an_end_moved_by_hand_stays_there(shortened):
    project, key, whole = shortened
    start, end = times(project, key)
    move(project, key, start, end - 200)
    back(project)
    trimmed = 20_600 if key == "pass2" else 13_000
    assert times(project, key) == (whole[0], trimmed - 200)


def test_a_caption_moved_as_a_whole_keeps_its_place(shortened):
    project, key, whole = shortened
    start, end = times(project, key)
    move(project, key, start - 500, end - 500)
    back(project)
    assert times(project, key) == (start - 500 + 11_000, end - 500 + 11_000)


def test_a_deleted_caption_stays_deleted(shortened):
    project, key, _whole = shortened
    delete_cues_command(project, [key]).redo()
    back(project)
    assert key not in {cue.id for cue in project.cues}


def test_the_halves_of_a_split_share_the_length(shortened):
    project, key, whole = shortened
    cue = one(project, key)
    middle, half = (cue.start_ms + cue.end_ms) // 2, len(cue.text) // 2
    parts = split_cue_command(project, key, middle, cue.text[:half], cue.text[half:])
    text = cue.text
    parts.redo()
    back(project)
    pieces = [cue for cue in project.cues if cue.id.startswith(key)]
    assert (pieces[0].start_ms, pieces[-1].end_ms) == whole and pieces[0].end_ms <= pieces[1].start_ms
    assert "".join(cue.text for cue in pieces) == text


def test_a_deletion_elsewhere_in_the_highlight_does_not_matter(shortened):
    project, key, whole = shortened
    ripple_ranges_command(project, [(100, 400)]).redo()
    back(project)
    assert times(project, key) == whole


@pytest.mark.parametrize("managed", [True, False], ids=["fast editing", "ordinary editing"])
def test_a_long_project_keeps_the_length_through_edits(tmp_path, managed):
    """快速編輯路徑上的刪除與切分，也要帶著原本的起訖時間。"""
    project = opened(save_project(recognised(5, 90), tmp_path / "a.2byteproj"), managed=managed)
    cue = next(cue for cue in project.cues if cue.start_ms > 60_000 and not cue.transform.get("display_handoff"))
    key, whole = cue.id, (cue.start_ms, cue.end_ms)
    highlight(project, [(whole[0] - 20_000, whole[1] - 10)])
    receipt = project.studio_state[KEY]["instances"][key]
    assert receipt["cut_ends"]["ends"][1][0] == whole[1] and one(project, key).text
    ripple_ranges_command(project, [(3000, 3400)]).redo()
    cue = one(project, key)
    split_cue_command(project, key, (cue.start_ms + cue.end_ms) // 2, cue.text[:4], cue.text[4:]).redo()
    back(project)
    pieces = [cue for cue in project.cues if cue.id.startswith(key + "-") or cue.id == key]
    assert (pieces[0].start_ms, pieces[-1].end_ms) == whole and len(pieces) == 2


CHANGES = {
    "text": lambda project, key: edit(project, key, text="改了"),
    "speaker": lambda project, key: edit(project, key, speaker_id="GUEST"),
    "translation": lambda project, key: subtitle_translation.set_manual(project, key, "mine"),
    "time": lambda project, key: move(project, key, times(project, key)[0] + 100, times(project, key)[1]),
}


@pytest.mark.parametrize("change", CHANGES.values(), ids=CHANGES)
def test_the_two_halves_of_a_caption_stay_apart_once_one_was_changed(change):
    """整句的字都還在、只是分成兩句：動過其中一句，就照改過的樣子留下。"""
    project = film()
    highlight(project, CUTS["between two words"])
    part = next(cue.id for cue in project.cues if cue.id.startswith("pass2-part-"))
    change(project, part)
    mine = next(row for row in rows(project) if row[0] == part)
    back(project)
    assert {cue.id for cue in project.cues} >= {"pass2", part}
    here = next(row for row in rows(project) if row[0] == part)
    assert here[3:6] == mine[3:6] and here[2] - here[1] == mine[2] - mine[1]


def test_a_deleted_half_stays_deleted():
    project = film()
    highlight(project, CUTS["between two words"])
    part = next(cue.id for cue in project.cues if cue.id.startswith("pass2-part-"))
    text = one(project, "pass2").text
    delete_cues_command(project, [part]).redo()
    back(project)
    assert part not in {cue.id for cue in project.cues} and one(project, "pass2").text == text


# ---------------------------------------------------------------- 說話人在中途被忽略

@pytest.mark.parametrize("away", ["before the highlights", "between them", "after them"])
@pytest.mark.parametrize("cuts", [[CUTS["end"]], [CUTS["after the last word"]], [CUTS["between two words"]], *IN_A_ROW.values()],
                         ids=["end", "after the last word", "between two words", *IN_A_ROW])
@pytest.mark.parametrize("home", ["before the return", "after the return"])
@pytest.mark.parametrize("kind", KINDS.values(), ids=KINDS)
def test_an_ignored_speaker_gets_whole_captions_back(kind, home, cuts, away):
    project, plain = kind(), kind()
    people = ("HOST", "PASSER")
    for person in people:                   # 之後的比較只看剪輯，不看來回忽略本身留下的東西
        give(plain, (person, "ignore"))
        give(plain, (person, OWN))
    leave = {"before the highlights": 0, "between them": 1, "after them": len(cuts)}[away]
    for number in range(len(cuts) + 1):
        if number == leave:
            give(project, *((person, "ignore") for person in people))
        if number < len(cuts):
            highlight(project, cuts[number])
    steps = [lambda: give(project, *((person, OWN) for person in people)),
             lambda: restore_full_sequence_command(project).redo()]
    for step in steps if home == "before the return" else reversed(steps):
        step()
    assert STASH_KEY not in project.studio_state
    assert everything(project) == everything(plain)


# ---------------------------------------------------------------- 精華本身

def test_the_message_counts_only_captions_that_lost_text():
    """分成兩句、或只是短了一點的字幕，不算在「不在保留區間」裡。"""
    project = quiet()
    assert highlight(project, [(20_500, 60_000), (0, 13_200), (13_200, 20_500)]).left_out_captions == 0


@pytest.mark.parametrize("ranges", CUTS.values(), ids=CUTS)
def test_the_words_in_the_highlight_lie_inside_their_captions(ranges):
    project = quiet()
    highlight(project, ranges)
    for cue in project.cues:
        words = cue_words(project, cue)[0]
        assert "".join(word.text for word in words) == cue.text
        assert cue.start_ms <= words[0].start_ms and words[-1].end_ms <= cue.end_ms


def test_a_repeated_piece_of_film_does_not_double_the_caption_afterwards():
    """同一段錄影在精華裡出現兩次，字幕也有兩份；返回後只剩原本那一句。"""
    project = film()
    before = everything(project)
    highlight(project, [(19_000, 22_000), (19_500, 20_500)])
    back(project)
    assert everything(project) == before
