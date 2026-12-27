"""逐字動畫照原稿量好的字詞時間走；標點設定只是不顯示「？」「！」，不能讓整句的逐字動畫不見。"""
import re

import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.caption_style.visual_snapshot import build_visual_cue_snapshot
from twobyteasr.exports.export_timeline import export_project_snapshot
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.rendering.ass_compiler import compile_ass
from twobyteasr.studio.studio_punctuation import SetPunctuationStyleCommand
from twobyteasr.timeline.studio_caption_timeline import ensure_independent_captions

APP = QApplication.instance() or QApplication([])
STILL = {"entry": {"type": "none"}, "exit": {"type": "none"}}


def spoken(line, mode, names):
    """每個字都有量到的時間的一句。"""
    letters = [letter for letter in line if letter.isalnum()]
    project = SubtitleProject(StudioMedia("D:/rec.flv", duration_ms=9000), cues=[StudioCue("a", 0, 4000, line, "S0")],
                              speakers=[StudioSpeaker("S0", "小明")],
                              effects={"none": STILL, "sing": {**STILL, "word_highlight": {"type": "karaoke_highlight", "color": "#FFD166"}}})
    project.asr_evidence = {"heard": {"start_ms": 0, "end_ms": 4000, "text": line, "words": [
        {"text": letter, "start_ms": 100 + rank * 300, "end_ms": 300 + rank * 300 + rank % 2 * 50} for rank, letter in enumerate(letters)]}}
    project.cues[0].evidence_refs, project.cues[0].effect_id = ["heard"], "sing"
    project.validate()
    ensure_independent_captions(project)
    SetPunctuationStyleCommand(project, mode).redo()
    project.studio_state["show_speaker_names"] = names
    return project


def moments(project):
    """工作室畫面上每個字亮起來的時間，還有兩種匯出各有幾次變色。"""
    plan = build_visual_cue_snapshot(project, "a").word_animation
    changes = [len(re.findall(r"\\t\(", compile_ass(copy))) for copy in (project, export_project_snapshot(project))]
    return [(re.sub(r"\W", "", span["spoken"]), span["start_ms"], span["end_ms"]) for span in plan["spans"]], changes


@pytest.mark.parametrize("names", [False, True])
@pytest.mark.parametrize("mode, line", [("original", "你还好吗？走吧"), ("none", "「你还好吗」，走吧！"), ("add", "你还好吗？走吧"), ("original", "你还好吗 走吧")])
def test_every_measured_word_keeps_its_moment(mode, line, names):
    spans, changes = moments(spoken(line, mode, names))
    assert spans == [(letter, 100 + rank * 300, 300 + rank * 300 + rank % 2 * 50) for rank, letter in enumerate("你还好吗走吧")]
    assert changes[0] == changes[1] > 0


def test_a_really_edited_line_still_waits_for_new_times():
    project = spoken("你还好吗？走吧", "original", False)
    project.cues[0].text = "你还好吗？回家吧"
    assert moments(project) == ([], [0, 0])
