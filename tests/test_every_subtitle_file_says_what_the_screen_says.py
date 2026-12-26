"""匯出字幕檔：每種格式、每種語言、每種分檔方式，別的程式讀到的時間、文字、順序都和畫面上一樣；事先列出的檔名就是真正寫出的檔名。"""
import html
import json
import re
import xml.etree.ElementTree as ET
from fractions import Fraction

import pytest

from twobyteasr.exports import studio_subtitle_export as export
from twobyteasr.exports.subtitle_formats_extra import compile_fcpxml, display_name
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.subtitle_rules import subtitle_translation

ORIGINAL = [("c1", 1200, 2900, "S00", "行くぞ"), ("c2", 2900, 4417, "S01", "ちょっと<待って> & {はい}"), ("c3", 4000, 5250, "S00", "マジで\n本当に"),
            ("c4", 61_005, 62_999, "S01", "やばい"), ("c5", 3_661_001, 3_662_002, "S00", "終わり")]
TRANSLATED = {"c1": "走吧", "c2": "等一下<好>", "c3": "真的假的", "c5": "結束"}                      # c4 還沒翻


class Provider:
    provider_id, model = "fixture", "fixture"

    def structured_complete(self, messages, schema, **_):
        lines = json.loads(messages[-1]["content"])["lines"]
        return {"items": [{"id": line["id"], "translation": TRANSLATED[line["id"]]} for line in lines if line["translate"]]}


def project(rows=ORIGINAL, translated=TRANSLATED, *, shuffled=True, fps=30.0, **size):
    cues = [StudioCue(key, start, end, text, speaker_id=who) for key, start, end, who, text in rows]
    work = SubtitleProject(media=StudioMedia(path="sample.mp4", duration_ms=3_700_000, **dict(dict(width=1280, height=720), **size)),
                           cues=cues, speakers=[StudioSpeaker("S00", "主播"), StudioSpeaker("S01", "嘉賓")])
    work.validate()
    for asset in work.media_pool:
        asset.video_metadata["fps"] = fps                             # 匯入影片時量到的影格率放在這裡
    work.generation_metadata["language"] = {"code": "ja"}
    if translated:
        wanted = [key for key in translated if any(row[0] == key for row in rows)]
        subtitle_translation.apply_translation_result(work, subtitle_translation.translate(work, wanted, Provider(), target="zh-Hant"))
    if shuffled:
        work.cues.reverse()
    return work


# ---------------------------------------------------------------- 照各格式的規格自己讀

def clock(value):
    parts = [int(part) for part in re.split("[:.,]", value)]
    return ((parts[0] * 60 + parts[1]) * 60 + parts[2]) * 1000 + parts[3]


def seconds(value):
    return Fraction(value.rstrip("s")) * 1000


def read(path, kind):
    content = path.read_text(encoding="utf-8-sig")
    if kind in ("srt", "vtt"):
        blocks = [block.split("\n") for block in content.strip("\n").split("\n\n")]
        if kind == "vtt":
            assert blocks.pop(0) == ["WEBVTT"]
        assert [block[0] for block in blocks] == [str(n + 1) for n in range(len(blocks))]
        plain = (lambda text: html.unescape(text)) if kind == "vtt" else (lambda text: text)
        return [(*map(clock, block[1].split(" --> ")), plain("\n".join(block[2:]))) for block in blocks]
    if kind == "bcc":
        body = json.loads(content)["body"]
        assert [row["sid"] for row in body] == list(range(1, len(body) + 1))
        return [(round(row["from"] * 1000), round(row["to"] * 1000), row["content"]) for row in body]
    if kind == "fcpxml":
        found = []
        for title in ET.fromstring(content.split("<!DOCTYPE fcpxml>")[1]).iter("title"):
            start, length = seconds(title.get("offset")), seconds(title.get("duration"))
            found.append((float(start), float(start + length), "".join(node.text for node in title.find("text"))))
        return found
    draft = json.loads(content)
    words = {item["id"]: json.loads(item["content"])["text"] for item in draft["materials"]["texts"]}
    found = []
    for track in draft["tracks"]:
        last = 0
        for segment in track["segments"]:
            span = segment["target_timerange"]
            assert span["start"] >= last                                     # 剪映同一軌不能重疊
            last = span["start"] + span["duration"]
            found.append((span["start"] / 1000, last / 1000, words[segment["material_id"]]))
    assert draft["duration"] == max(row[1] for row in found) * 1000
    return sorted(found, key=lambda row: row[:2])


def shown(work, layer=None, *, first=True, who=None):
    rows = []
    for cue in sorted(work.cues, key=lambda cue: (cue.start_ms, cue.end_ms)):
        if who and cue.speaker_id != who:
            continue
        original, translated = cue.text, TRANSLATED.get(cue.id, "")
        text = {None: original, "original": original, "translation": translated,
                "bilingual": "\n".join(part for part in ([translated, original] if first else [original, translated]) if part)}[layer]
        if text:
            rows.append((cue.start_ms, cue.end_ms, text))
    return rows


def same(found, wanted, kind, frame=1000 / 30):
    assert [row[2] for row in found] == [row[2] for row in wanted]
    near = frame / 2 + 0.6 if kind == "fcpxml" else 0
    for left, right in zip(found, wanted):
        assert abs(left[0] - right[0]) <= near and abs(left[1] - right[1]) <= near * 2


KINDS = ["srt", "vtt", "bcc", "fcpxml", "jianying"]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("layer", ["original", "translation", "bilingual"])
@pytest.mark.parametrize("first", [True, False])
def test_every_format_in_every_language(tmp_path, kind, layer, first):
    work = project()
    options = export.SubtitleExportOptions(frozenset({kind}), language_layers=(layer,), translation_first=first)
    if kind == "srt":
        done = export.export_language_layers(work, tmp_path, "實況", (layer,), translation_first=first)
        assert done.missing_translation_ids == (() if layer == "original" else ("c4",))
        paths = [item.path for item in done.artifacts]
    else:
        done = export.export_subtitle_artifacts(work, tmp_path, "實況", options)
        assert done[0].missing_translation_ids == (() if layer == "original" else ("c4",))
        paths = [item.path for item in done]
    wanted = shown(work, layer, first=first)
    assert len(paths) == 1 and done[0].cue_count == len(wanted) if kind != "srt" else len(paths) == 1
    same(read(paths[0], kind), wanted, kind)
    planned = export.planned_subtitle_files(work, None, "實況", options, (layer,))
    assert [tmp_path / item.name for item in planned] == paths and planned[0].layer == layer and planned[0].status == "new"


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("mode", ["combined", "per_speaker", "both"])
def test_every_way_of_splitting_by_speaker(tmp_path, kind, mode):
    work = project()
    options = export.SubtitleExportOptions(frozenset({kind}), mode, language_layers=("bilingual",))
    planned = [(item.name, item.speaker_id) for item in export.planned_subtitle_files(work, tmp_path, "實況", options, ("bilingual",))]
    if kind == "srt":
        done = export.export_language_layers(work, tmp_path, "實況", ("bilingual",), speaker_mode=mode).artifacts
    else:
        done = export.export_subtitle_artifacts(work, tmp_path, "實況", options)
    assert sorted(planned) == sorted((str(item.path.relative_to(tmp_path)).replace("\\", "/"), item.speaker_id) for item in done)
    assert sorted(item.speaker_id for item in done) == {"combined": [""], "per_speaker": ["S00", "S01"], "both": ["", "S00", "S01"]}[mode]
    for item in done:
        same(read(item.path, kind), shown(work, "bilingual", who=item.speaker_id), kind)
        assert display_name(item).startswith("實況") and display_name(item) == str(item.path.relative_to(tmp_path)).replace("\\", "/")


def test_all_formats_at_once_and_an_export_twice(tmp_path):
    work = project()
    options = export.SubtitleExportOptions(frozenset({*KINDS, "ass", "txt", "json"}), "both")
    for turn in range(2):
        planned = export.planned_subtitle_files(work, tmp_path, "實況", options)
        assert {item.status for item in planned} == {"replace" if turn else "new"}
        done = export.export_subtitle_artifacts(work, tmp_path, "實況", options)
        assert len(done) == 24 and {item.format for item in done} == options.formats
        for item in done:
            if item.format in KINDS:
                same(read(item.path, item.format), shown(work, who=item.speaker_id), item.format)
        for path in tmp_path.rglob("*"):
            assert not path.name.startswith(".")
    for layer in ("original", "bilingual"):                              # 語言分層檔不覆蓋舊檔，整組改用新編號
        first = export.export_language_layers(work, tmp_path, "分層", (layer,)).artifacts[0].path
        kept = first.read_bytes()
        planned = export.planned_subtitle_files(work, tmp_path, "分層", export.SubtitleExportOptions(), (layer,))
        assert [item.status for item in planned] == ["renamed"]
        again = export.export_language_layers(work, tmp_path, "分層", (layer,)).artifacts[0].path
        assert again.name == planned[0].name != first.name and first.read_bytes() == kept == again.read_bytes()


@pytest.mark.parametrize("wrong", [dict(formats=frozenset()), dict(formats=frozenset({"srt", "doc"})), dict(formats=frozenset({"doc"})), dict(speaker_mode="all"), dict(jianying_mode="x"),
                                   dict(karaoke_tag="kx"), dict(language_layers=("french",)), dict(punctuation_mode="many")])
def test_an_unknown_choice_is_refused_before_anything_is_written(tmp_path, wrong):
    with pytest.raises(ValueError):
        export.export_subtitle_artifacts(project(), tmp_path / "out", "實況", export.SubtitleExportOptions(**wrong))
    assert not (tmp_path / "out").exists()


# ---------------------------------------------------------------- 給 Final Cut／剪映

def described(path):
    """(寬, 高, 影格率)：匯入的軟體會照這個建立專案。"""
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".json":
        draft = json.loads(text)
        return draft["canvas_config"]["width"], draft["canvas_config"]["height"], draft["fps"]
    form = ET.fromstring(text.split("<!DOCTYPE fcpxml>")[1]).find("resources/format")
    return int(form.get("width")), int(form.get("height")), 1000 / float(seconds(form.get("frameDuration")))


FPS = pytest.mark.xfail(strict=True, reason="已知缺陷：交給 Final Cut／剪映的檔案影格率一律寫成 30，沒有讀素材真正的影格率")


@pytest.mark.parametrize("fps", [30, *(pytest.param(rate, marks=FPS) for rate in (23.976, 25, 60))])
@pytest.mark.parametrize("kind", ["fcpxml", "jianying"])
def test_the_editor_gets_the_size_and_speed_of_the_video(tmp_path, fps, kind):
    work = project(fps=fps, width=1080, height=1920)
    path = export.export_subtitle_artifacts(work, tmp_path, "直式", export.SubtitleExportOptions(frozenset({kind})))[0].path
    assert described(path) == (1080, 1920, pytest.approx(fps, abs=0.001))


@pytest.mark.parametrize("fps", [23.976, 24, 25, 29.97, 30, 50, 59.94, 60])
def test_final_cut_titles_sit_on_whole_frames(fps):
    cues = [StudioCue(key, start, end, text, speaker_id=who) for key, start, end, who, text in ORIGINAL]
    root = ET.fromstring(compile_fcpxml(cues, name="整格", fps=fps, width=1080, height=1920, lanes={"S00": 1, "S01": 2}).split("<!DOCTYPE fcpxml>")[1])
    frame = seconds(root.find("resources/format").get("frameDuration"))
    assert 1000 / float(frame) == pytest.approx(fps, abs=0.001)
    titles = list(root.iter("title"))
    for title, cue in zip(titles, cues, strict=True):
        start, length = seconds(title.get("offset")), seconds(title.get("duration"))
        assert (start / frame).denominator == (length / frame).denominator == 1 and length >= frame
        assert abs(start - cue.start_ms) <= frame / 2 and abs(length - (cue.end_ms - cue.start_ms)) <= frame / 2
        assert title.get("ref") in {item.get("id") for item in root.find("resources")}
        assert {node.get("ref") for node in title.find("text")} == {node.get("id") for node in title.iter("text-style-def")}
        assert title.get("lane") == ("1" if cue.speaker_id == "S00" else "2")
    whole = seconds(root.find(".//gap").get("duration"))
    assert abs(float(whole) - 3_662_002) <= float(frame) and seconds(root.find(".//sequence").get("duration")) == whole


@pytest.mark.parametrize("kind", ["fcpxml", "jianying"])
def test_overlapping_lines_of_one_person_can_be_imported(tmp_path, kind):
    rows = [("a", 0, 5000, "S00", "一"), ("b", 1000, 2000, "S00", "二"), ("c", 1500, 3000, "S00", "三"), ("d", 2000, 6000, "S00", "四"), ("e", 5000, 7000, "S00", "五")]
    path = export.export_subtitle_artifacts(project(rows, None), tmp_path, "重疊", export.SubtitleExportOptions(frozenset({kind})))[0].path
    same(read(path, kind), [(start, end, text) for _, start, end, _, text in rows], kind)


def test_a_track_name_already_taken_is_not_mixed_up(tmp_path):
    rows = [("a", 0, 5000, "S00", "一"), ("b", 1000, 2000, "S00", "二"), ("c", 1500, 3000, "S01", "三")]
    work = project(rows, None)
    work.speakers[1].name = "主播 2"
    path = export.export_subtitle_artifacts(work, tmp_path, "同名", export.SubtitleExportOptions(frozenset({"jianying"})))[0].path
    draft = json.loads(path.read_text(encoding="utf-8"))
    names = [track["name"] for track in draft["tracks"]]
    assert len(set(names)) == 3 and names[:2] == ["主播", "主播 3"] and names[2] == "主播 2"


@pytest.mark.xfail(strict=True, reason="已知缺陷：FCPXML 把開始和長度各自取整，前後相接的字幕會重疊一格或空一格")
def test_final_cut_shows_one_line_right_after_the_other(tmp_path):
    rows, start = [], 0
    for number in range(60):                                            # 一個人連續講話：上一句結束就是下一句開始
        end = start + 400 + number * 13
        rows.append((f"c{number}", start, end, "S00", f"第{number}句"))
        start = end
    path = export.export_subtitle_artifacts(project(rows, None), tmp_path, "連續", export.SubtitleExportOptions(frozenset({"fcpxml"})))[0].path
    found = read(path, "fcpxml")
    assert [round((right[0] - left[1]) * 30 / 1000) for left, right in zip(found, found[1:])] == [0] * 59


# ---------------------------------------------------------------- 少見的文字

@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("text", ["--> 箭頭", "1\n00:00:01,000 --> 00:00:02,000", "WEBVTT", "NOTE 註解", "&amp; &nbsp; <b>粗</b>", "]]> <CDATA[", "\U0001f600\u200d\U0001f3ae", "\u2028分隔", "A\u0085B"])
def test_unusual_text_arrives_as_it_is(tmp_path, kind, text):
    if kind == "srt" and "-->" in text and "\n" in text:
        pytest.skip("SRT 沒有跳脫字元，這種內容本來就分不出來")
    work = project([("c1", 1000, 2000, "S00", text), ("c2", 2000, 3000, "S00", "下一句")], None)
    path = export.export_subtitle_artifacts(work, tmp_path, "字", export.SubtitleExportOptions(frozenset({kind})))[0].path
    same(read(path, kind), [(1000, 2000, work.cues[-1].text), (2000, 3000, "下一句")], kind)
