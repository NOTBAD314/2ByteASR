"""字幕裡單獨標了顏色的字：畫面與匯出會照標點設定拿掉或補上標點，標色仍要在同一個字上，不能跑到旁邊。"""
import re

import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.projects.studio_revisions import StudioRevisionStore
from twobyteasr.rendering.ass_compiler import compile_ass, compile_ass_revision
from twobyteasr.studio.studio_punctuation import SetPunctuationStyleCommand, WritePunctuationCommand, permanent_changes
from twobyteasr.subtitle_rules.subtitle_translation import records_of, set_manual

APP = QApplication.instance() or QApplication([])
WORD = "重点"
LINES = ["你好 重点", "「重点」来了", "他说：“重点”！", "好……重点来了", "（笑）重点", "「真的」重点来了", "什么？ 重点", "真的？！重点来了", "哈哈！！！重点", "Really?! 重点 now"]
MOVED = {"original": LINES[6:], "add": ["什么？ 重点", "Really?! 重点 now"], "none": LINES[1:]}                  # 標點拿掉或補上之後，字的位置會變的句子
SHIFTED = pytest.mark.xfail(strict=True, raises=AssertionError, reason=(
    "照標點設定改寫顯示文字時，沒有一起移動標色的位置：前面少了或多了標點，顏色就跑到旁邊的字（「真的？！重点来了」變成「点来」是紅的）"))


def film(line):
    at = line.index(WORD)
    project = SubtitleProject(StudioMedia("D:/rec.flv", duration_ms=9000), cues=[StudioCue("a", 0, 2000, line)])
    project.validate()
    project.cues[0].appearance_override = {"text_marks": [dict(start=at, end=at + len(WORD), color="#ff0000")]}
    return project


def red(ass):
    """字幕檔裡真的塗成紅色的字。"""
    text = "".join(line.split(",", 9)[9] for line in ass.splitlines() if line.startswith("Dialogue:"))
    return "".join(re.findall(r"\\1c&H0000ff&[^}]*\}([^{]*)", text)).replace("\\h", " ")


@pytest.mark.parametrize("mode, line", [pytest.param(mode, line, marks=[SHIFTED] if line in MOVED[mode] else [])
                                        for mode in MOVED for line in LINES])
def test_the_color_stays_on_its_word(mode, line):
    project = film(line)
    SetPunctuationStyleCommand(project, mode).redo()
    assert red(compile_ass(project)) == WORD
    assert red(compile_ass_revision(StudioRevisionStore(project).render)) == WORD


@pytest.mark.parametrize("mode", MOVED)
@pytest.mark.parametrize("line", LINES)
def test_writing_the_punctuation_into_the_text_moves_the_color_along(mode, line):
    project = film(line)
    changes = permanent_changes(project, mode)
    command = WritePunctuationCommand(project, changes) if changes else None
    if command:
        command.redo()
    cue = project.cues[0]
    assert [cue.text[mark["start"]:mark["end"]] for mark in cue.appearance_override["text_marks"]] == [WORD]
    if command:
        command.undo()
        assert project.cues[0].text == line and project.cues[0].appearance_override == film(line).cues[0].appearance_override


@pytest.mark.parametrize("mode, translated", [
    ("add", "Hit the KEY now"), ("none", "Hit the KEY now"),
    pytest.param("none", "Well, well! Hit the KEY now", marks=SHIFTED), pytest.param("original", "Really?! Hit the KEY now", marks=SHIFTED)])
def test_a_marked_word_in_the_translation_too(mode, translated):
    project = film("你好 重点")
    set_manual(project, "a", translated)
    records_of(project)["a"]["origin"] = "ai"                                                      # 手打的譯文照原樣，AI 的才照標點設定
    at = translated.index("KEY")
    project.cues[0].appearance_override = {"translation": {"text_marks": [dict(start=at, end=at + 3, color="#ff0000")]}}
    project.studio_state["bilingual"] = {"mode": "bilingual"}
    SetPunctuationStyleCommand(project, mode).redo()
    assert red(compile_ass(project)) == "KEY"
