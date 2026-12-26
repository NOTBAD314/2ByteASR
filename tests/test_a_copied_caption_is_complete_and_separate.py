"""複製貼上的字幕：內容、譯文、逐字時間、樣式一樣都不少，只是換了時間；之後改哪一邊都不影響另一邊，復原後不留痕跡。"""
import copy
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication

from tests.test_managed_recognition_project_20261207 import recognised
from twobyteasr.projects.studio_project import StudioMedia, StudioSpeaker, SubtitleProject, load_project, save_project
from twobyteasr.recognition.cue_word_alignment import cue_words
from twobyteasr.timeline.caption_copy_command import PasteCaptionsCommand, capture_captions
from twobyteasr.timeline.studio_caption_timeline import ensure_independent_captions
from twobyteasr.timeline.studio_commands import SetCueFieldsCommand


@pytest.fixture(scope="module", autouse=True)
def app():
    return QApplication.instance() or QApplication([])


def source():
    p = recognised(13, 24)
    for cue, following in zip(p.cues, p.cues[1:]):  # 彼此不重疊，時間不會被自動錯開
        cue.end_ms = min(cue.end_ms, following.start_ms - 40)
        cue.transform.pop("display_handoff", None)
    p.cues[3].transform = {"position_x": .3, "scale_x": 1.2}
    p.cues[5].appearance_override = {"font_size": 45}
    p.validate()
    ensure_independent_captions(p)  # 工作室打開任何工程時都會先做這一步
    return p


def everything(p):
    payload = copy.deepcopy(p.to_dict())
    payload.pop("updated_at")
    payload["generation_metadata"].pop("speaker_names", None)  # 名稱登記簿只增不減；名字本身在 speakers 裡比對
    return payload


def by_id(p, key):
    return next(cue for cue in p.cues if cue.id == key)


def words(p, cue):
    return [(w.text, w.start_ms - cue.start_ms, w.end_ms - cue.start_ms) for w in cue_words(p, cue)[0]]


PICKED = ["c3", "c5", "c6"]


def paste(p, payload, at):
    command = PasteCaptionsCommand(p, payload, at)
    command.redo()
    assert command.outcome == {"applied": True, "error": None}
    return command, sorted((cue for cue in p.cues if cue.id in command.ids), key=lambda cue: cue.start_ms)


@pytest.mark.parametrize("at", [0, 7300, 30_000, 200_000], ids=["very start", "between", "among others", "after the end"])
def test_a_copy_is_the_same_caption_at_another_time(at):
    p = source()
    before, originals = everything(p), [copy.deepcopy(by_id(p, key)) for key in PICKED]
    spoken = [words(p, cue) for cue in originals]
    assert all(spoken)
    command, copies = paste(p, capture_captions(p, reversed(PICKED)), at)
    assert len(copies) == 3 and not {cue.id for cue in copies} & {cue["id"] for cue in before["cues"]}
    moved = at - originals[0].start_ms
    translations = p.generation_metadata["translations"]
    for old, new, heard in zip(originals, copies, spoken):
        assert (new.start_ms, new.end_ms) == (old.start_ms + moved, old.end_ms + moved)
        assert (new.text, new.speaker_id, new.style_id, new.transform, new.appearance_override) == (
            old.text, old.speaker_id, old.style_id, old.transform, old.appearance_override)
        assert translations[new.id] == translations[old.id] == before["generation_metadata"]["translations"][old.id]
        assert words(p, new) == heard, "逐字時間要跟著一起搬"
        assert by_id(p, old.id) == old
    assert [cue.start_ms for cue in p.cues] == sorted(cue.start_ms for cue in p.cues)
    after = everything(p)
    p.validate()
    command.undo()
    assert everything(p) == before, "復原後不可留下任何殘餘記錄"
    command.redo()
    assert everything(p) == after


def test_either_side_can_be_changed_without_the_other(tmp_path):
    p = source()
    payload = capture_captions(p, PICKED)
    _, copies = paste(p, payload, 100_000)
    _, again = paste(p, payload, 120_000)
    assert len({cue.id for cue in [*copies, *again]}) == 6, "同一份內容可以貼很多次"
    SetCueFieldsCommand(p, copies[0].id, {"text": "只改副本"}, "字幕").redo()
    SetCueFieldsCommand(p, "c5", {"text": "只改原本"}, "字幕").redo()
    copies[1].transform["position_x"] = .9
    payload["rows"][2]["cue"]["text"] = "剪貼簿後來被改"
    texts = [by_id(p, cue.id).text for cue in again]
    assert texts == [payload["rows"][0]["cue"]["text"], payload["rows"][1]["cue"]["text"], by_id(p, "c6").text]
    assert by_id(p, "c3").text != "只改副本" and by_id(p, copies[1].id).text != "只改原本"
    assert "position_x" not in by_id(p, "c5").transform and "position_x" not in by_id(p, again[1].id).transform
    path = save_project(p, tmp_path / "copies.2byteproj")
    reopened = load_project(path)
    assert [(c.id, c.start_ms, c.text) for c in reopened.cues] == [(c.id, c.start_ms, c.text) for c in p.cues]
    assert reopened.generation_metadata["translations"] == p.generation_metadata["translations"]


def other_project():
    """另一支影片：有同名但不同樣子的樣式，也有同編號但不同人的說話人。"""
    p = SubtitleProject(StudioMedia("other.mp4", duration_ms=90_000), speakers=[StudioSpeaker("S00", "主持人")])
    p.validate()
    ensure_independent_captions(p)
    return p


def test_a_caption_brings_its_look_and_speaker_to_another_project():
    p = source()
    p.styles[0].font_size = 77
    p.style_recipes[p.styles[0].id] = {"name": "自訂"}
    payload = capture_captions(p, ["c3", "c5"])  # 兩位說話人各一句
    assert {row["cue"]["speaker_id"] for row in payload["rows"]} == {"S00", "S01"}
    target = other_project()
    own = [copy.deepcopy(style) for style in target.styles]
    before = everything(target)
    command, copies = paste(target, payload, 1000)
    looks = {style.id: style for style in target.styles}
    for cue in copies:
        assert looks[cue.style_id].font_size == 77 and target.style_recipes[cue.style_id]["name"] == "自訂"
        assert cue.evidence_refs == [], "聲音證據屬於原本那支影片"
    assert [looks[style.id] for style in own] == own, "目的地原本的同名樣式不變"
    assert len(target.styles) == len(own) + 1, "同一個樣式只帶一份"
    names = {speaker.id: speaker.name for speaker in target.speakers}
    assert names["S00"] == "主持人" and names[copies[1].speaker_id] == "B"
    assert [words(target, cue) for cue in copies] == [words(p, by_id(p, key)) for key in ("c3", "c5")]
    target.validate()
    command.undo()
    assert everything(target) == before


def test_text_that_looks_like_an_id_stays_text():
    """字幕內容剛好等於某句的編號：換新編號時不可以連文字一起換掉。"""
    p = source()
    SetCueFieldsCommand(p, "c5", {"text": "c5"}, "字幕").redo()
    payload = capture_captions(p, ["c5", "c6"])
    payload["rows"][0]["record"]["text"] = "c6"
    payload["rows"][0]["cue"]["original_text"] = "c5"
    _, copies = paste(p, payload, 100_000)
    record = p.generation_metadata["translation_records"]["records"][copies[0].id]
    assert copies[0].text == "c5" and copies[0].original_text == "c5"
    assert record["text"] == "c6" and record["source_text"] == payload["rows"][0]["record"]["source_text"]
    assert p.generation_metadata["translations"][copies[0].id] == "c6"


@pytest.mark.parametrize("payload", [{}, {"version": 1, "rows": []}, {"version": 2, "rows": [{}]}], ids=["empty", "nothing picked", "newer format"])
def test_an_unusable_clipboard_changes_nothing(payload):
    p = source()
    before = everything(p)
    with pytest.raises(ValueError):
        PasteCaptionsCommand(p, payload, 0)
    assert everything(p) == before
