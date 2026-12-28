"""標點設定、公式、講者名稱只改畫面上的字：標色與 K 軸要跟著原本的字走，預覽、即時畫面、匯出三邊一樣。"""
import re

import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.caption_style.bilingual_layout import project_display_cues
from twobyteasr.caption_style.visual_snapshot import build_visual_cue_snapshot
from twobyteasr.exports.ass_projection_batch import _prepare
from twobyteasr.exports.export_timeline import export_project_snapshot
from twobyteasr.exports.studio_subtitle_export import SubtitleExportOptions, export_subtitle_artifacts
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.projects.studio_revisions import StudioRevisionStore
from twobyteasr.rendering.ass_compiler import compile_ass, compile_ass_revision
from twobyteasr.rendering.caption_playback_cache import materialize_caption_project
from twobyteasr.studio.studio_punctuation import SetPunctuationStyleCommand
from twobyteasr.subtitle_rules import karaoke_timing
from twobyteasr.subtitle_rules.punctuation_style import style_cues, style_cues_for_state, style_text
from twobyteasr.subtitle_rules.subtitle_translation import records_of, set_manual

APP = QApplication.instance() or QApplication([])
RED = "#ff0000"


def film(line, mode, *, math=False, names=False):
    project = SubtitleProject(StudioMedia("D:/rec.flv", duration_ms=9000), cues=[StudioCue("a", 0, 2000, line, "S0")],
                              speakers=[StudioSpeaker("S0", "小明")])
    project.validate()
    SetPunctuationStyleCommand(project, mode).redo()
    project.studio_state.update(math_formulas=math, show_speaker_names=names)
    return project


def mark(line, word, nth=0):
    at = [found.start() for found in re.finditer(re.escape(word), line)][nth]
    return [dict(start=at, end=at + len(word), color=RED)]


def red_in_ass(ass):
    texts = [line.split(",", 9)[9] for line in ass.splitlines() if line.startswith("Dialogue:")]
    return "".join("".join(re.findall(r"\\1c&H0000ff&[^}]*\}([^{]*)", text)) for text in texts).replace("\\h", " ")


def red_everywhere(project):
    """同一句在四個地方塗紅的字：匯出、即時畫面、燒錄用的複本、預覽。"""
    preview = materialize_caption_project(StudioRevisionStore(project).render)
    drawn = [build_visual_cue_snapshot(preview, cue.id) for cue in preview.cues]
    return [red_in_ass(compile_ass(project)), red_in_ass(compile_ass_revision(StudioRevisionStore(project).render)),
            red_in_ass(compile_ass(export_project_snapshot(project))),
            "".join(shot.text[row["start"]:row["end"]] for shot in drawn for row in shot.text_marks or () if row.get("color") == RED)]


@pytest.mark.parametrize("mode, line, word, nth, shown, options", [
    ("original", "重点？！重点", "重点", 1, "重点", {}),                       # 同一個詞出現兩次，只有後面那個標了
    ("none", "重点，重点！", "重点", 0, "重点", {}),
    ("original", "真的？！好", "？！", 0, "", {}),                            # 只標了被拿掉的標點：沒有字可以塗
    ("original", "真的？！重点", "的？！重", 0, "的 重", {}),                  # 標色跨過被拿掉的標點
    ("none", "加，$x^2$重点", "重点", 0, "重点", dict(math=True)),             # 前面的公式變短
    ("none", "加，$x^2$重点", "$x^2$", 0, "x²", dict(math=True)),             # 標的就是公式
    ("none", "加，$x^2$重点", "x^", 0, "x²", dict(math=True)),                # 公式只能整個塗
    ("original", "真的？！重点", "重点", 0, "重点", dict(names=True))])        # 前面還多了「小明：」
def test_the_color_stays_on_its_word(mode, line, word, nth, shown, options):
    project = film(line, mode, **options)
    project.cues[0].appearance_override = {"text_marks": mark(line, word, nth)}
    assert red_everywhere(project) == [shown] * 4


@pytest.mark.parametrize("shared", [False, True])                               # True：切開的字幕共用一句譯文
@pytest.mark.parametrize("layout, names", [("bilingual", False), ("bilingual", True), ("translation", False)])
@pytest.mark.parametrize("mode, line", [("original", "?! Hit the KEY now"), ("none", "“Well, well!” Hit the KEY")])
def test_the_translation_keeps_its_color_too(mode, line, layout, names, shared):
    project = film("你好 朋友", mode, names=names)
    set_manual(project, "a", line)
    records_of(project)["a"]["origin"] = "ai"
    project.cues[0].appearance_override = {"translation": {"text_marks": mark(line, "KEY")}}
    if shared:
        project.cues[0].appearance_override["translation_group"] = {
            "id": "a", "original_source": "你好 朋友", "original_translation": line, "text": line}
    project.studio_state["bilingual"] = {"mode": layout}
    assert red_everywhere(project) == ["KEY"] * 4


def timed(project, split="char"):
    cue = project.cues[0]
    spans = karaoke_timing.split_units(cue.text, split)
    stops = [round(2000 * rank / len(spans) / 10) * 10 for rank in range(len(spans) + 1)]
    cue.transform = {**(cue.transform or {}), karaoke_timing.KEY: karaoke_timing.make_timing(cue.text, 2000, split, spans, stops, "manual")}
    return [cue.text[a:b] for a, b in spans], stops


def sung(project, folder):
    artifact, = export_subtitle_artifacts(project, folder, "song", SubtitleExportOptions(formats=frozenset({"ass"}), karaoke_tag="kf"))
    line, = [row for row in artifact.path.read_text("utf-8-sig").splitlines() if row.startswith("Dialogue:")]
    return [(length, re.sub(r"[\s，。！？!?]", "", text)) for tag, length, text in karaoke_timing.ass_karaoke_units(line) if tag == "kf"]


@pytest.mark.parametrize("names", [False, True])
@pytest.mark.parametrize("line", ["今天一起唱歌", "你还好吗？走吧"])
def test_the_name_in_front_does_not_cost_the_karaoke_tags(tmp_path, line, names):
    project = film(line, "original", names=names)
    units, stops = timed(project)
    assert sung(project, tmp_path) == [((b - a) // 10, re.sub(r"\W", "", unit)) for unit, a, b in zip(units, stops, stops[1:])]


def test_a_converted_formula_is_sung_as_one(tmp_path):
    project = film("加$x^2$好", "original", math=True)
    units, stops = timed(project)
    assert units == ["加$", "x^", "2$", "好"]
    assert sung(project, tmp_path) == [(stops[1] // 10, "加"), ((stops[3] - stops[1]) // 10, "x²"), ((stops[4] - stops[3]) // 10, "好")]


def test_words_changed_after_timing_still_get_no_tags(tmp_path):
    project = film("你还好吗？走吧", "original")
    timed(project)
    project.cues[0].text = "你还好吗？回家吧"
    assert karaoke_timing.status(style_cues(project, project.cues)[0]) == "text_changed"
    assert sung(project, tmp_path) == []


def test_only_a_line_that_reads_differently_is_copied():
    project = film("你好 朋友", "original")
    project.cues[0].appearance_override = {"text_marks": mark("你好 朋友", "朋友")}
    timed(project)
    project.cues.append(StudioCue("b", 3000, 4000, "真的？！重点", "S0", appearance_override={"text_marks": mark("真的？！重点", "重点")}))
    same, moved = style_cues(project, project.cues)
    assert same is project.cues[0]
    assert moved.appearance_override["text_marks"] == [dict(start=3, end=5, color=RED)]
    assert project.cues[1].text == "真的？！重点" and project.cues[1].appearance_override["text_marks"] == mark("真的？！重点", "重点")
    again, = style_cues(project, [moved])                                       # 匯出會照標點設定走兩次
    assert again is moved


def test_the_frozen_rows_of_the_live_picture_carry_the_same():
    project = film("真的？！重点", "original")
    project.cues[0].appearance_override = {"text_marks": mark("真的？！重点", "重点")}
    timed(project)
    plain, = style_cues(project, project.cues)
    frozen, = style_cues_for_state(project.studio_state, StudioRevisionStore(project).render.cues, metadata=project.generation_metadata)
    fields = frozen.to_dict()
    assert (fields["text"], fields["appearance_override"], fields["transform"]) == (plain.text, plain.appearance_override, plain.transform)
    assert plain.transform["karaoke"]["text"] == plain.text


def test_where_a_piece_of_the_text_went():
    styled = style_text("他说：“重点”！好", "none")
    assert styled.text[slice(*styled.shown_range(4, 6))] == "重点"
    assert styled.shown_range(6, 8) is None


def test_the_helpers_of_a_large_export_take_rows_already_shown():
    """三千多句以上由旁邊的程序排版；拿到的是已經照標點設定處理過的字幕。"""
    project = film("真的？！重点", "original")
    project.cues[0].appearance_override = {"text_marks": mark("真的？！重点", "重点")}
    project.render_settings["_cue_domain"] = "timeline"
    config = dict(media=vars(project.media), styles=[vars(style) for style in project.styles],
                  speakers=[vars(speaker) for speaker in project.speakers], effects=project.effects, recipes=project.style_recipes,
                  metadata=project.generation_metadata, state=project.studio_state, settings=project.render_settings, rate=None)
    _, ((fields, _, events),), _ = _prepare((config, [vars(cue) for cue in style_cues(project, project.cues)]))
    assert red_in_ass("\n".join(events)) == "重点"
    assert fields["text"] == project_display_cues(project)[0].text
