"""使用者把譯文清空，就是「這句不要譯文」；之後怎麼拆、怎麼合，晚到的 AI 譯文都不能再填回去。

拆開過的字幕合併回來時，每一段譯文也只能出現一次。
"""
import copy
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication

from tests.test_history_returns_to_every_step import content, head, workspace
from tests.test_managed_recognition_project_20261207 import opened
from twobyteasr.projects.studio_project import (
    MediaAsset, StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, VideoClip, VideoTrack, save_project)
from twobyteasr.studio.studio_bilingual import set_manual_translation
from twobyteasr.subtitle_rules import subtitle_translation as translation
from twobyteasr.timeline.sentence_refine_command import RefineCuesCommand
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
from twobyteasr.timeline.studio_commands import merge_cues_command, split_cue_command

HOUR = 3_600_000


@pytest.fixture(scope="module", autouse=True)
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture(params=[True, False], ids=["opened from a file", "never saved"])
def film(request, tmp_path):
    """``film('第一句', …)``：每句兩秒，已放在時間軸上。"""
    def make(*texts):
        project = SubtitleProject(
            media=StudioMedia("/film/a.mp4", duration_ms=HOUR),
            media_pool=[MediaAsset("m", "/film/a.mp4", duration_ms=HOUR, audio_metadata={"has_audio": True})],
            cues=[StudioCue(f"c{n}", n * 2000, n * 2000 + 1800, text, speaker_id="s") for n, text in enumerate(texts)],
            speakers=[StudioSpeaker("s", "甲")], render_settings={"_cue_domain": "timeline"})
        project.video_tracks = [VideoTrack("V1", "V1", [VideoClip("v", "m", 0, 60000, 0, 60000)])]
        project.validate()
        if request.param:
            project = opened(save_project(project, tmp_path / "work.2byteproj"))
        page, stack = workspace(project)
        page.undo_stack = stack
        page.session = page
        return page
    return make


def shown(page):
    """每一句畫面上的譯文，照時間順序。"""
    view = content(page.project)["generation_metadata"].get("translations") or {}
    return [str(view.get(cue.id) or "") for cue in page.project.cues]


def machine_answers(page, text="machine"):
    """每一句都收到一份剛翻好的 AI 譯文。"""
    project = page.project
    source = translation.translation_source(project)
    texts = {cue.id: cue.text for cue in project.cues}
    result = translation.TranslationResult(
        source.target_at_start, "lab", "lab", project_instance=source.project_instance, project_id=source.project_id,
        content_revisions=dict(source.content_revisions), revisions=dict(source.revisions),
        baseline_records=dict(source.records), target_at_start=source.target_at_start, requested=tuple(texts), sources=texts)
    for key, line in texts.items():
        result.translations[key] = translation.TranslatedItem(key, text, line, translation.source_sha(line), "")
    translation.apply_translation_result(project, result)


def refine(project):
    """AI 斷句：同一句重新分成兩句，前半也拿到新的編號。"""
    first = copy.deepcopy(project.cues[0])
    left, right = copy.deepcopy(first), copy.deepcopy(first)
    left.id, left.text, left.end_ms = "left", "甲乙", 900
    right.id, right.text, right.start_ms = "right", "丙丁", 900
    return RefineCuesCommand(project, [(0, 1, [left, right])])


DIVIDED = {
    "split": lambda p: split_cue_command(p, "c0", 900, "甲乙", "丙丁"),
    "sentence refinement": refine,
}


@pytest.mark.parametrize("way", DIVIDED)
def test_both_halves_of_a_cleared_caption_stay_without_translation(film, way):
    page = film("甲乙丙丁", "戊己")
    assert set_manual_translation(page, "c0", "first") and set_manual_translation(page, "c0", "")
    start, before = head(page.project), content(page.project)
    page.undo_stack.push(DIVIDED[way](page.project))
    end, after = head(page.project), content(page.project)
    assert [cue.text for cue in page.project.cues] == ["甲乙", "丙丁", "戊己"] and shown(page) == ["", "", ""]
    page.undo_stack.undo()
    assert content(page.project) == before
    page.undo_stack.redo()
    assert content(page.project) == after
    assert page.undo_stack.checkout(start) and content(page.project) == before
    assert page.undo_stack.checkout(end) and content(page.project) == after
    machine_answers(page)
    assert shown(page) == ["", "", "machine"]


def test_a_cleared_caption_cut_in_the_middle_stays_without_translation(film):
    page = film("甲乙丙丁", "戊己")
    assert set_manual_translation(page, "c0", "first") and set_manual_translation(page, "c0", "")
    page.undo_stack.push(ripple_ranges_command(page.project, [(700, 1100)], locked_speakers=set()))
    machine_answers(page)
    assert {text for cue, text in zip(page.project.cues, shown(page)) if cue.text != "戊己"} == {""}
    assert shown(page)[-1] == "machine"


def test_cleared_halves_joined_again_stay_without_translation(film):
    page = film("甲乙丙丁", "戊己")
    assert set_manual_translation(page, "c0", "first") and set_manual_translation(page, "c0", "")
    page.undo_stack.push(DIVIDED["split"](page.project))
    page.undo_stack.push(merge_cues_command(page.project, [cue.id for cue in page.project.cues[:2]]))
    machine_answers(page)
    assert [cue.text for cue in page.project.cues] == ["甲乙丙丁", "戊己"] and shown(page) == ["", "machine"]


def test_a_caption_that_never_had_a_translation_still_gets_one_after_a_split(film):
    page = film("甲乙丙丁", "戊己")
    page.undo_stack.push(DIVIDED["split"](page.project))
    machine_answers(page)
    assert shown(page) == ["machine"] * 3


def letters(texts):
    return "".join("".join(texts).split())


def test_joining_some_of_the_pieces_repeats_no_part_of_the_translation(film):
    page = film("甲乙丙丁。")
    assert set_manual_translation(page, "c0", "one two. three")
    page.undo_stack.push(split_cue_command(page.project, "c0", 1500, "甲乙丙丁", "。"))
    page.undo_stack.push(split_cue_command(page.project, "c0", 700, "甲乙", "丙丁"))
    pieces = shown(page)
    assert pieces[2] and letters(pieces) == "onetwo.three"
    page.undo_stack.push(merge_cues_command(page.project, [cue.id for cue in page.project.cues[:2]]))
    assert letters(shown(page)) == letters(pieces)


def test_joining_pieces_leaves_out_what_another_caption_has_taken(film):
    """標點那一段連同它的譯文已經併進下一句。"""
    page = film("甲乙！", "丙丁")
    assert set_manual_translation(page, "c0", "one two, three")
    page.undo_stack.push(split_cue_command(page.project, "c0", 1500, "甲乙", "！"))
    mark = page.project.cues[1].id
    assert shown(page)[1]
    page.undo_stack.push(merge_cues_command(page.project, [mark, "c1"]))
    page.undo_stack.push(split_cue_command(page.project, "c0", 700, "甲", "乙"))
    before = letters(shown(page))
    page.undo_stack.push(merge_cues_command(page.project, ["c0", page.project.cues[1].id]))
    assert letters(shown(page)) == before


@pytest.mark.parametrize("text", ["甲乙丙丁。", "甲乙 丙丁"])
def test_joining_every_piece_gives_the_whole_translation_back(film, text):
    page = film(text)
    assert set_manual_translation(page, "c0", "one two. three")
    page.undo_stack.push(split_cue_command(page.project, "c0", 900, text[:2], text[2:].strip()))
    assert "" not in shown(page)
    page.undo_stack.push(merge_cues_command(page.project, [cue.id for cue in page.project.cues]))
    assert shown(page) == ["one two. three"]
