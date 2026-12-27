"""對好 K 軸的歌詞：匯出視窗說會寫成卡拉 OK 標籤的那幾句，檔案裡每一句都要有，字與時間都對；標點設定只影響顯示，不能讓整句的 K 軸不見。"""
import re

import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.exports.studio_subtitle_export import SubtitleExportOptions, export_subtitle_artifacts
from twobyteasr.exports.subtitle_text_options import SubtitleTextOptions
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.studio.studio_punctuation import SetPunctuationStyleCommand
from twobyteasr.subtitle_rules import karaoke_timing

APP = QApplication.instance() or QApplication([])
LYRICS = {"plain": "今天一起唱歌", "comma": "你好，朋友", "question": "你还好吗？走吧", "cheer": "走吧！", "english": "Oh yeah! come on"}
LOST = {"original": {"question", "cheer", "english"}, "add": {"plain", "comma", "question", "english"}, "none": {"comma", "question", "cheer", "english"}}
DROPPED = pytest.mark.xfail(strict=True, raises=AssertionError, reason=(
    "匯出時照標點設定改過顯示文字，就當成「對好之後改過字」而不寫 K 軸；匯出視窗卻說這一句會寫"))


def song(line):
    """一句兩秒的歌詞，每個字的時間故意不一樣長。"""
    project = SubtitleProject(StudioMedia("D:/song.mp4", duration_ms=9000), cues=[StudioCue("a", 1000, 3000, line)])
    project.validate()
    spans = karaoke_timing.split_units(line, "char")
    weights = [rank % 3 + 1 for rank in range(len(spans))]
    stops = [100 + round(1900 * sum(weights[:rank]) / sum(weights) / 10) * 10 for rank in range(len(spans) + 1)]
    cue = project.cues[0]
    cue.transform = {**(cue.transform or {}), karaoke_timing.KEY: karaoke_timing.make_timing(line, 2000, "char", spans, stops, "manual")}
    assert karaoke_timing.status(cue) == "ok"
    return project, [line[a:b] for a, b in spans], [(after - before) // 10 for before, after in zip(stops, stops[1:])]


def letters(text):
    return re.sub(r"[\W_]", "", text)


@pytest.mark.parametrize("mode, name", [pytest.param(mode, name, marks=[DROPPED] if name in LOST[mode] else []) for mode in LOST for name in LYRICS])
def test_a_line_the_window_promises_is_really_written(tmp_path, mode, name):
    project, units, lengths = song(LYRICS[name])
    SetPunctuationStyleCommand(project, mode).redo()
    window = SubtitleTextOptions(project)
    assert "1" in window.karaoke_hint.text() and window._karaoke_ready == 1                       # 「1 条字幕有 K 轴，会写成……」
    artifact, = export_subtitle_artifacts(project, tmp_path, "song", SubtitleExportOptions(formats=frozenset({"ass"}), karaoke_tag="kf"))
    line, = [row for row in artifact.path.read_text("utf-8-sig").splitlines() if row.startswith("Dialogue:")]
    sung = [(length, letters(text)) for tag, length, text in karaoke_timing.ass_karaoke_units(line) if tag == "kf"]
    assert sung == [(length, letters(text)) for length, text in zip(lengths, units)]
