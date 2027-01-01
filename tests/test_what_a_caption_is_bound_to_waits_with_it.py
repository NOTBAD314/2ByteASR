"""精華沒收、或只收了一部分的字幕在旁邊等：它跟著哪段下載的影片、是不是手打的、有沒有鎖、掛在哪個畫面上，再剪一次或返回後都還在。

下載的影片 0–6 秒，四句：one two 0.3–1.0、three four five 1.2–2.4、six seven 2.6–3.6、eight 4.2–5.0 秒。
"""
import copy
from types import SimpleNamespace

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from tests.test_a_speaker_set_aside_comes_back_in_place import OWN, film, give, rows
from tests.test_downloaded_captions_follow_the_cut import edit
from tests.test_highlights_make_the_cut_they_promise import pick
from tests.test_link_import import bundle
from twobyteasr.caption_style import caption_parents
from twobyteasr.projects.link_import import LinkImportCommand
from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject, load_project, save_project
from twobyteasr.projects.subtitle_consistency import validate_project
from twobyteasr.recognition.cue_word_alignment import cue_words
from twobyteasr.studio.studio_chinese_script import convert_project
from twobyteasr.timeline.hand_typed import KEY as TYPED, is_typed
from twobyteasr.timeline.link_timing import cue_start_anchors
from twobyteasr.timeline.studio_caption_timeline import KEY, STASH_KEY
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
from twobyteasr.timeline.studio_commands import (
    EditCueIntervalsCommand, MutationOrigin, SetCueFieldsCommand, split_cue_command)
from twobyteasr.timeline.studio_edit_commands import generate_edit_command, restore_full_sequence_command

APP = QApplication.instance() or QApplication([])
LINES = [("one two", 300, 1000, (300, 600)), ("three four five", 1200, 2400, (1200, 1500, 2000)),
         ("six seven", 2600, 3600, (2600, 3101)), ("eight", 4200, 5000, (4200,))]


def downloaded(words=True, rate=1):
    """``words``：平台有給每個詞的起點；沒有的只有整句的時間。"""
    data = bundle()
    if not words:
        data["manifest"]["subtitles"][0]["track"]["source"] = "manual"
    lines = data["captions"]["primary"]["captions"]
    plain = lines[0]
    lines[:] = []
    for text, start, end, starts in LINES:
        at, anchors = 0, []
        for word, onset in zip(text.split(" "), starts):
            piece = word + " " if at + len(word) < len(text) else word
            anchors.append(dict(text=piece, char_start=at, char_end=at + len(piece), start_ms=onset, precision="segment_start"))
            at += len(piece)
        lines.append(dict(plain, text=text, start_ms=start, end_ms=end, anchors=anchors if words else [],
                          **({} if words else {"precision": "sentence"})))
    project = SubtitleProject(media=StudioMedia(path="/video.mp4", duration_ms=6000))
    project.validate()
    clip = project.video_tracks[0].clips[0]
    clip.playback_rate, clip.timeline_out_ms = rate, round(6000 / rate)
    LinkImportCommand(project, data, clip_id=clip.id, confirmed_media=True).redo()
    return project


def done(command):
    command.redo()
    assert not getattr(command, "error", "")
    return command


def highlight(project, *ranges):
    command = generate_edit_command(project, [pick(f"h{number}", *each) for number, each in enumerate(ranges)])
    return done(command) if command else None


def whole(project):
    command = done(restore_full_sequence_command(project))
    assert STASH_KEY not in project.studio_state and validate_project(project).ok
    return command


def one(project, text):
    return next(cue for cue in project.cues if cue.text == text)


def receipt(project, cue):
    return project.studio_state[KEY]["instances"][cue.id]


def follows(project, cue):
    """這句現在跟著錄影的哪一段；時間被人改過就不再跟著。"""
    link = receipt(project, cue).get("link_follow") or {}
    return link.get("source_interval") if link.get("timeline_interval") == [cue.start_ms, cue.end_ms] else None


def everything(project, exact=True):
    """每句的時間、文字、跟著哪一段、逐字時間與詞的起點。變速的片段換算回來，詞可能差一毫秒，這時不比詞的時間。"""
    return sorted((cue.start_ms, cue.end_ms, cue.text, follows(project, cue), receipt(project, cue).get("review"),
                   [(word.text, *((word.start_ms, word.end_ms) if exact else ())) for word in cue_words(project, cue)[0]],
                   [(row["text"], row["char_start"], *((row["start_ms"],) if exact else ())) for row in cue_start_anchors(project, cue)])
                  for cue in project.cues)


def snapshot(project):
    data = copy.deepcopy(project.to_dict())
    return {name: data[name] for name in ("cues", "studio_state", "generation_metadata", "speakers", "video_tracks", "edit_sequence")}


def there_and_back(project, make):
    """做一步，確認復原與重做都回到一模一樣的狀態。"""
    before = snapshot(project)
    command = make()
    after = snapshot(project)
    command.undo()
    assert snapshot(project) == before
    command.redo()
    assert snapshot(project) == after
    return command


# ---------------------------------------------------------------- 下載的字幕

CUTS = {
    "a line cut in two": [[(900, 1600)], [(1100, 3700)]],
    "nothing in common": [[(1000, 2000)], [(4000, 6000)], [(2500, 3700), (0, 1100)]],
    "a passage played twice": [[(1100, 2500), (1100, 2500)], [(2500, 5200), (1400, 2700)]],
    "next to each other": [[(4100, 5100)], [(200, 1500), (1500, 3300)]],
    "the same again after a wider one": [[(1400, 2700)], [(0, 6000), (0, 700)], [(1400, 2700)]],
}
MATERIAL = pytest.mark.parametrize("words, rate", [(True, 1), (False, 1), (True, 1.5), (True, .5)],
                                   ids=["word starts", "whole lines", "fast", "slow"])


@MATERIAL
@pytest.mark.parametrize("cuts", CUTS.values(), ids=CUTS)
def test_downloaded_lines_are_the_same_however_many_cuts_came_before(cuts, words, rate):
    project = downloaded(words, rate)
    for ranges in cuts:
        there_and_back(project, lambda: highlight(project, *ranges))
        if rate == 1:
            first = downloaded(words)
            highlight(first, *ranges)
            assert everything(project) == everything(first)
    there_and_back(project, lambda: whole(project))
    untouched = downloaded(words)
    assert everything(project, rate == 1) == everything(untouched, rate == 1)
    assert not any("review" in receipt(project, cue) for cue in project.cues)
    for each in (project, untouched):               # 返回後片段再移動、裁切，字幕照樣跟著
        edit(each, "move", start=2000)
        edit(each, "trim", start=3500, end=7000)
    assert everything(project, rate == 1) == everything(untouched, rate == 1)


@MATERIAL
def test_a_cut_saved_and_opened_again_brings_the_lines_back_to_their_picture(tmp_path, words, rate):
    project = downloaded(words, rate)
    highlight(project, (1000, 2000))
    project = load_project(save_project(project, tmp_path / "a.2byteproj"))
    highlight(project, (4000, 6000))
    project = load_project(save_project(project, tmp_path / "b.2byteproj"))
    whole(project)
    assert everything(project, rate == 1) == everything(downloaded(words), rate == 1)


def test_a_line_moved_by_hand_stays_there_and_the_others_go_on_following():
    project = downloaded()
    highlight(project, (1100, 5200))
    cue = one(project, "six seven")
    done(EditCueIntervalsCommand(project, {cue.id: SimpleNamespace(
        start_ms=cue.start_ms + 100, end_ms=cue.end_ms, speaker_id=cue.speaker_id)}))
    there_and_back(project, lambda: whole(project))
    assert {cue.text: (cue.start_ms, cue.end_ms, follows(project, cue)) for cue in project.cues} == {
        "one two": (300, 1000, [300, 1000]), "three four five": (1200, 2400, [1200, 2400]),
        "six seven": (2700, 3600, None), "eight": (4200, 5000, [4200, 5000])}
    highlight(project, (2000, 6000))
    edit(project, "move", start=3000)
    assert (one(project, "eight").start_ms, one(project, "six seven").start_ms) == (5200, 700), "手動改過時間的不再跟著片段"


@pytest.mark.parametrize("words, middle", [
    (True, [("three", 1200, 1500, [1200, 1500]), ("five", 2000, 2400, [2000, 2400])]),
    (False, [("three four five", 1200, 2400, [1200, 2400])])], ids=["word starts", "whole lines"])
def test_a_word_deleted_from_the_cut_stays_deleted_and_the_rest_follows(words, middle):
    """在精華裡刪掉 four（錄影的 1.5–2.0 秒）再把後半段移開：返回後每一句都在說它的畫面上。"""
    project = downloaded(words)
    highlight(project, (1000, 5200))
    there_and_back(project, lambda: done(ripple_ranges_command(project, [(500, 1000)])))
    edit(project, "move", clip=1, start=6000)
    there_and_back(project, lambda: whole(project))
    assert [(cue.text, cue.start_ms, cue.end_ms, follows(project, cue)) for cue in project.cues] == [
        ("one two", 300, 1000, [300, 1000]), *middle, ("six seven", 2600, 3600, [2600, 3600]), ("eight", 4200, 5000, [4200, 5000])]


def test_a_corrected_line_goes_on_following_its_picture():
    project = downloaded()
    highlight(project, (1100, 2050))
    half = one(project, "three four")
    done(SetCueFieldsCommand(project, half.id, {"text": "three fore"}, "改字"))
    highlight(project, (1100, 5200))
    whole(project)
    cue = one(project, "three fore five")
    assert (cue.start_ms, cue.end_ms, follows(project, cue)) == (1200, 2400, [1200, 2400])
    edit(project, "move", start=1000)
    assert (one(project, "three fore five").start_ms, one(project, "eight").start_ms) == (2200, 5200)


@pytest.mark.parametrize("words", [True, False], ids=["word starts", "whole lines"])
def test_downloaded_lines_of_a_speaker_who_was_ignored_during_the_cuts(words):
    from twobyteasr.recognition.speaker_recovery import candidate_snapshot
    project = downloaded(words)
    name = project.cues[0].speaker_id
    project.generation_metadata["speaker_recovery"] = {**candidate_snapshot(
        [dict(speaker=name, start=cue.start_ms / 1000, end=cue.end_ms / 1000, text=cue.text) for cue in project.cues],
        source="filetrans"), "allow_raw_recovery": False}
    straight = copy.deepcopy(project)
    highlight(project, (1000, 2000))
    give(project, (name, "ignore"))
    highlight(project, (1400, 6000))
    done(restore_full_sequence_command(project))
    assert not project.cues
    give(project, (name, OWN))
    assert STASH_KEY not in project.studio_state
    assert [(cue.text, cue.start_ms, cue.end_ms) for cue in project.cues] == [
        (cue.text, cue.start_ms, cue.end_ms) for cue in straight.cues]
    edit(project, "move", start=1000)
    assert [cue.start_ms for cue in project.cues] == [cue.start_ms + 1000 for cue in straight.cues]


def test_lines_an_older_version_put_aside_follow_their_picture_again():
    """2026-12-28 的版本把暫存的字幕記在剪之前的時間上，跟著哪一段也記在那個時間上。"""
    project = downloaded()
    first = copy.deepcopy(project)
    highlight(project, (1000, 2000))
    cues = {cue.id: cue for cue in first.cues}
    stash = project.studio_state[STASH_KEY]
    for entry in stash["entries"]:
        cue = cues[entry["cue"]["id"]]
        entry["cue"].update(start_ms=cue.start_ms + 700, end_ms=cue.end_ms + 700)      # 那時片段從 0.7 秒開始
        row = entry["receipt"] = copy.deepcopy(first.studio_state[KEY]["instances"][cue.id])
        row["link_follow"]["timeline_interval"] = [cue.start_ms + 700, cue.end_ms + 700]
        for word in row["words"]:
            word["start_ms"] += 700; word["end_ms"] += 700
        row.update(word_base_interval=[cue.start_ms + 700, cue.end_ms + 700], word_base_words=copy.deepcopy(row["words"]),
                   anchor_base_interval=[cue.start_ms + 700, cue.end_ms + 700])
        for start in row["segment_anchors"]:
            start["start_ms"] += 700
        entry["anchor"].pop("clips", None), entry["anchor"].pop("asset_id", None), entry.pop("shown"), entry.pop("typed", None)
    stash.pop("speakers", None), stash.pop("scripts", None)
    whole(project)
    assert everything(project) == everything(first)


# ---------------------------------------------------------------- 手打的字

def type_into(project, key, text):
    return done(SetCueFieldsCommand(project, key, {"text": text}, "改字"))


def protected(project):
    manual = project.studio_state.get(TYPED)
    assert all(manual[cue.id] == cue.text for cue in project.cues if is_typed(manual, cue.id))
    return {cue.text for cue in project.cues if is_typed(manual, cue.id)}


def text_of(project, key):
    return next(cue.text for cue in project.cues if cue.id == key)


# 等一下说话 在 20.0–21.25 秒，每個字 0.25 秒。
HALF = (18_000, 20_750)


@pytest.mark.parametrize("cuts", [[(0, 9_000)], [HALF], [HALF, (19_000, 23_000)], [(19_000, 23_000), HALF, (0, 9_000)]],
                         ids=["left out", "cut in two", "cut in two, then whole", "three cuts"])
def test_typed_text_is_still_typed_after_the_cuts(cuts):
    project = film()
    type_into(project, "pass2", "等一会说话")
    for ranges in cuts:
        there_and_back(project, lambda: highlight(project, ranges))
        assert protected(project) == {cue.text for cue in project.cues if cue.id.startswith("pass2")}
    there_and_back(project, lambda: whole(project))
    assert protected(project) == {"等一会说话"} == {text_of(project, "pass2")}
    done(SetCueFieldsCommand(project, "pass2", {"text": "重新识别"}, "重新识别", origin=MutationOrigin.ASR))
    assert text_of(project, "pass2") == "等一会说话"


@pytest.mark.parametrize("cuts", [[], [(0, 9_000)], [(19_000, 23_000)]], ids=["back at once", "left out", "shown whole"])
def test_a_half_corrected_in_the_cut_makes_the_whole_line_typed(cuts):
    project = film()
    highlight(project, HALF)
    type_into(project, "pass2", "等两下")
    for ranges in cuts:
        there_and_back(project, lambda: highlight(project, ranges))
        assert protected(project) == {cue.text for cue in project.cues if cue.id.startswith("pass2")}
    whole(project)
    assert protected(project) == {"等两下说话"} == {text_of(project, "pass2")}


def test_only_the_half_that_was_typed_counts_as_typed():
    """精華裡的半句被切開又改過，自己站著；返回時補回來的另外半句還是自動識別的。"""
    project = film()
    highlight(project, HALF)
    done(split_cue_command(project, "pass2", 2_250, "等", "一下"))
    second = next(cue for cue in project.cues if cue.text == "一下")
    type_into(project, second.id, "一会")
    there_and_back(project, lambda: whole(project))
    assert [cue.text for cue in project.cues if cue.speaker_id == "PASSER" and 19_000 < cue.start_ms < 22_000] == ["等", "一会", "说话"]
    assert protected(project) == {"一会"}


# ---------------------------------------------------------------- 鎖定

def page_of(project):
    page = SimpleNamespace(project=project, undo_stack=QUndoStack(), timeline=SimpleNamespace(locked_speakers=set()))
    page._show_studio_hint = lambda _text: None
    return page


@pytest.mark.parametrize("lock, kept", [({"locked_cue_ids": ["pass2"]}, {"pass2"}), ({"locked_speakers": ["PASSER"]}, {"pass1", "pass2", "pass3"})],
                         ids=["caption", "track"])
@pytest.mark.parametrize("opened", [False, True], ids=["still locked", "unlocked again"])
def test_a_locked_line_outside_the_cut_keeps_its_script(lock, kept, opened):
    texts = {"pass1": "看这边", "pass2": "等一下说话", "pass3": "走了再见"}
    script = {"pass1": "看這邊", "pass2": "等一下說話", "pass3": "走了再見"}
    project = film()
    highlight(project, (11_000, 13_500))
    project.studio_state.update(copy.deepcopy(lock))
    page = page_of(project)
    before = snapshot(project)
    assert convert_project(page, "zh-Hant")
    after = snapshot(project)
    page.undo_stack.undo()
    assert snapshot(project) == before
    page.undo_stack.redo()
    assert snapshot(project) == after
    if not opened:
        # Rust rejects a new row on a locked destination. The protected
        # original waits unchanged until it can be restored in a second step.
        done(restore_full_sequence_command(project))
        assert validate_project(project).ok
        assert kept.isdisjoint(cue.id for cue in project.cues)
        waiting = project.studio_state[STASH_KEY]["entries"]
        assert {e["cue"]["id"]: e["cue"]["text"] for e in waiting} == {k: texts[k] for k in kept}
        assert restore_full_sequence_command(project) is None
    for key in lock:
        project.studio_state.pop(key)
    whole(project)
    here = {cue.id: cue.text for cue in project.cues}
    assert {key: here[key] for key in texts} == {key: texts[key] if key in kept else script[key] for key in texts}
    assert here["host1"] == "大家好"


def test_a_locked_translation_track_keeps_the_translations_of_lines_outside_the_cut():
    from twobyteasr.subtitle_rules import subtitle_translation
    project = film()
    for cue in project.cues:
        subtitle_translation.set_manual(project, cue.id, "这个说话的人")
    highlight(project, (11_000, 13_500))
    project.studio_state["locked_speakers"] = ["translation"]
    assert convert_project(page_of(project), "zh-Hant")
    whole(project)
    assert {row[5] for row in rows(project)} == {"这个说话的人"} and text_of(project, "pass2") == "等一下說話"


# ---------------------------------------------------------------- 掛在畫面上

def parent(project, key):
    return caption_parents.ref_of(project, key)


def playing(project, key):
    """這句顯示時，主畫面上的片段。"""
    cue = next(cue for cue in project.cues if cue.id == key)
    return next(clip.id for clip in project.video_tracks[0].clips if clip.timeline_in_ms <= cue.start_ms < clip.timeline_out_ms)


@pytest.mark.parametrize("cuts", [[HALF], [(0, 9_000)], [(0, 9_000), HALF], [(5_000, 9_000), (19_000, 23_000)]],
                         ids=["cut in two", "left out", "left out, then cut", "second piece"])
def test_a_line_carried_by_the_picture_is_carried_again_after_the_return(cuts):
    project = film()
    caption_parents.bind_command(project, ["pass2"], project.video_tracks[0].clips[0].id, 20_500).redo()
    was = parent(project, "pass2")
    for ranges in ([cuts] if cuts[-1] == (19_000, 23_000) else [[each] for each in cuts]):
        there_and_back(project, lambda: highlight(project, *ranges))
        if any(cue.id == "pass2" for cue in project.cues):
            assert parent(project, "pass2") == dict(was, clip_id=playing(project, "pass2"))
    there_and_back(project, lambda: whole(project))
    assert parent(project, "pass2") == dict(was, clip_id=playing(project, "pass2"))


def test_what_was_bound_or_let_go_during_the_cut_stays_so():
    project = film()
    caption_parents.bind_command(project, ["pass2"], project.video_tracks[0].clips[0].id, 20_500).redo()
    highlight(project, (11_000, 12_750), HALF)
    caption_parents.release_command(project, ["pass2"], 3_000).redo()
    caption_parents.bind_command(project, ["host2"], playing(project, "host2"), 1_200).redo()
    whole(project)
    assert parent(project, "pass2") is None and parent(project, "host2")["clip_id"] == playing(project, "host2")


# ---------------------------------------------------------------- 關鍵影格

def unmeasured():
    """沒有逐字時間：從哪裡剪開都留著整句的文字。"""
    project = film()
    for row in project.studio_state[KEY]["instances"].values():
        row.update(words=[], word_alignment="independent_caption_requires_acoustic_alignment")
    project.asr_evidence = {}
    return project


@pytest.mark.parametrize("make", [film, unmeasured], ids=["words", "no words"])
@pytest.mark.parametrize("kept, gone", [((20_500, 23_000), (200, 700)), ((20_500, 23_000), (0, 300)), ((20_500, 23_000), (800, 1_300)),
                                        ((18_000, 20_700), (1_250, 1_500)), ((19_000, 23_000), (0, 300))],
                         ids=["out of its start", "its first moment", "after it", "before it", "before a whole one"])
def test_a_part_deleted_from_the_cut_does_not_move_the_keyframes_of_the_whole_line(make, kept, gone):
    """精華剪短的字幕，畫面再被刪掉一段時，關鍵影格跟著挪；返回後整句還是原本的關鍵影格。"""
    project = make()
    cue = next(cue for cue in project.cues if cue.id == "pass2")
    keys = {"position_x": [[0, 100., "linear"], [1200, 700., "linear"]]}
    cue.transform = {"language_layers": {"original": {"keyframes": copy.deepcopy(keys)}}}
    highlight(project, kept)
    there_and_back(project, lambda: done(ripple_ranges_command(project, [gone])))
    for ranges in ((19_000, 20_750), None):
        there_and_back(project, lambda: highlight(project, ranges) if ranges else whole(project))
    back = next(cue for cue in project.cues if cue.id == "pass2")
    assert (back.text, back.start_ms, back.end_ms) == ("等一下说话", 20_000, 21_250)
    assert back.transform["language_layers"]["original"]["keyframes"] == keys
