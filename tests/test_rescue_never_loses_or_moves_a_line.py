"""字幕救援：給使用者的檔案裡，每一句都要在、時間要對；做不到就要停下來說明，不能交出少了東西的檔案。"""
import copy
import hashlib
import json

import pytest

from twobyteasr.exports import subtitle_rescue as rescue
from twobyteasr.exports.export_consistency import SubtitleDataError
from twobyteasr.exports.srt_codec import parse_srt
from twobyteasr.projects.studio_project import (ProjectValidationError, StudioCue, StudioMedia, StudioSpeaker, SubtitleProject,
                                                save_autosave, save_project)

LINES = [("c1", 0, 900, "第一句", "S01"), ("c2", 700, 2600, "重疊的第二句\n有兩行", "S02"),
         ("c3", 3000, 3040, "很短", "S01"), ("c4", 5000, 59000, "最後一句最長", "S02")]


@pytest.fixture
def project(tmp_path):
    p = SubtitleProject(StudioMedia("talk.mp4", duration_ms=60000), cues=[StudioCue(*line) for line in LINES],
                        speakers=[StudioSpeaker("S01", "甲"), StudioSpeaker("S02", "乙")])
    p.validate()
    return p


@pytest.fixture
def source(project, tmp_path):
    from pathlib import Path
    return Path(save_project(project, tmp_path / "片子.2byteproj"))


def exported(**changes):
    rows = [dict(id=i, start_ms=start, end_ms=end, text=text, original_text=text, speaker_id=speaker)
            for i, start, end, text, speaker in LINES]
    return {"kind": "2byteasr-subtitle-export", "schema_version": 1, "cues": rows, **changes}


def lines_in(path):
    rows, errors = parse_srt(path.read_text("utf-8"))
    assert not errors
    return [(row.start_ms, row.end_ms, row.text) for row in rows]


def refused(source, out, words):
    """拒絕時要說明原因，而且沒有留下看似成功的資料夾。"""
    with pytest.raises(rescue.RescueInputError, match=words):
        rescue.rescue_subtitles(source, out)
    assert not out.exists()


@pytest.mark.parametrize("kind", ["project", "export"])
def test_every_line_is_there_at_its_time(source, tmp_path, kind):
    if kind == "export":
        source = tmp_path / "export.json"
        source.write_text(json.dumps(exported()), "utf-8")
    out = rescue.rescue_subtitles(source, tmp_path / "out")
    wanted = [(start, end, text) for _id, start, end, text, _speaker in LINES]
    everything, = out.glob("*_全部.srt")
    assert lines_in(everything) == wanted
    manifest = json.loads((out / "rescue-manifest.json").read_text("utf-8"))
    assert manifest["status"] == "verified" and manifest["input_name"] == source.name
    assert manifest["input_sha256"] == hashlib.sha256(source.read_bytes()).hexdigest()
    assert (manifest["source_cue_count"], manifest["timeline_cue_count"], manifest["outside_current_timeline_ids"]) == (4, 4, [])
    assert sorted(entry["name"] for entry in manifest["files"]) == sorted(path.name for path in out.glob("*.srt"))
    for entry in manifest["files"]:
        mine = [line for line in LINES if entry["speaker_id"] in ("", line[4])]
        path = out / entry["name"]
        assert lines_in(path) == [(start, end, text) for _id, start, end, text, _speaker in mine]
        assert entry["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest() and entry["verification"]["path"] == entry["name"]
        assert (entry["cue_count"], entry["empty_track"]) == (len(mine), False)
        assert [(row["subtitle_number"], row["cue_id"], row["start_ms"], row["end_ms"], row["text"], row["srt_text"], row["speaker_id"])
                for row in entry["cues"]] == [(n, i, start, end, text, text, who) for n, (i, start, end, text, who) in enumerate(mine, 1)]


def test_lines_come_out_in_the_order_they_are_heard(tmp_path):
    source = tmp_path / "export.json"
    source.write_text(json.dumps(exported(cues=exported()["cues"][::-1])), "utf-8")
    out = rescue.rescue_subtitles(source, tmp_path / "out")
    assert [start for start, _end, _text in lines_in(next(out.glob("*_全部.srt")))] == [0, 700, 3000, 5000]


def test_a_file_from_before_speakers_is_rescued_whole(tmp_path):
    rows = exported()["cues"]
    for row in rows:
        del row["speaker_id"], row["original_text"]
    source = tmp_path / "export.json"
    source.write_text(json.dumps(exported(cues=rows)), "utf-8")
    out = rescue.rescue_subtitles(source, tmp_path / "out")
    wanted = [(start, end, text) for _id, start, end, text, _speaker in LINES]
    assert lines_in(next(out.glob("*_全部.srt"))) == lines_in(next(out.glob("*_S00.srt"))) == wanted


@pytest.mark.parametrize("speaker, words", [(None, "第 3 条.*说话人"), ("", "第 3 条.*说话人"), ("  ", "speaker")])
def test_an_empty_speaker_is_refused_instead_of_guessed(tmp_path, speaker, words):
    rows = exported()["cues"]
    rows[2]["speaker_id"] = speaker
    source = tmp_path / "export.json"
    source.write_text(json.dumps(exported(cues=rows)), "utf-8")
    with pytest.raises((SubtitleDataError, ProjectValidationError), match=words):
        rescue.rescue_subtitles(source, tmp_path / "out")
    assert not (tmp_path / "out").exists()


BAD_LINE = [
    (dict(id=None), "ID 无效"), (dict(id="  "), "ID 无效"), (dict(id=7), "ID 无效"), (dict(text=None), "文字"), (dict(text=["x"]), "文字"),
    (dict(id="c1"), "重复：c1"), (dict(start_ms=-1), "时间无效"), (dict(start_ms=700.0), "时间无效"), (dict(end_ms="2600"), "时间无效"),
    (dict(end_ms=2600.0), "时间无效"), (dict(start_ms=True), "时间无效"), (dict(end_ms=700), "时间无效"), (dict(end_ms=699), "时间无效"),
    ("id", "缺少 ID"), ("text", "缺少 ID"), ("start_ms", "缺少 ID"), ("end_ms", "缺少 ID"), ("the whole line", "缺少 ID"),
]


@pytest.mark.parametrize("kind", ["project", "export"])
@pytest.mark.parametrize("change, words", BAD_LINE, ids=lambda value: str(value))
def test_a_line_that_cannot_be_trusted_stops_the_rescue_and_is_named(source, tmp_path, kind, change, words):
    payload = json.loads(source.read_text("utf-8")) if kind == "project" else exported()
    if change == "the whole line":
        payload["cues"][1] = "第二句"
    elif isinstance(change, str):
        del payload["cues"][1][change]
    else:
        payload["cues"][1].update(change)
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(payload), "utf-8")
    refused(bad, tmp_path / "out", "第 2 条.*" + words)


def test_a_wrong_original_text_is_not_written_as_a_subtitle(tmp_path):
    rows = exported()["cues"]
    rows[3]["original_text"] = 5
    source = tmp_path / "export.json"
    source.write_text(json.dumps(exported(cues=rows)), "utf-8")
    refused(source, tmp_path / "out", "original_text")


@pytest.mark.parametrize("content, words", [
    (b"\xff\xfe broken", "UTF-8"), (b"{", "UTF-8"), (b"[]", "完整工程"), (b"null", "完整工程"),
    (json.dumps(exported(cues={"c1": 1})).encode(), "cues 列表"), (json.dumps(exported(schema_version=2)).encode(), "非完整工程"),
    (json.dumps(exported(kind="something else")).encode(), "非完整工程")])
def test_other_files_are_refused_with_a_reason(tmp_path, content, words):
    source = tmp_path / "other.json"
    source.write_bytes(content)
    refused(source, tmp_path / "out", words)


@pytest.mark.parametrize("missing", ["media", "cues", "project_id"])
def test_half_a_project_is_refused(source, tmp_path, missing):
    payload = json.loads(source.read_text("utf-8"))
    del payload[missing]
    source.write_text(json.dumps(payload), "utf-8")
    refused(source, tmp_path / "out", "非完整工程")


def lose_last(project):
    del project.cues[-1]


def move_last(project):
    project.cues[-1].start_ms += 40


def shorten_last(project):
    project.cues[-1].end_ms -= 40


def reword_last(project):
    project.cues[-1].text = "改過"


def rename_last(project):
    project.cues[-1].id = "c5"


@pytest.mark.parametrize("fault, words", [(lose_last, "条数不同"), (move_last, "时间不同"), (shorten_last, "时间不同"),
                                         (reword_last, "时间不同"), (rename_last, "时间不同")])
def test_a_loader_that_changes_a_line_is_noticed(source, tmp_path, monkeypatch, fault, words):
    """讀工程的程式若有錯（舊版本轉換、清理），救援不能把錯的結果當成使用者的稿件。"""
    real = SubtitleProject.from_dict

    def faulty(payload):
        project = real(payload)
        fault(project)
        return project
    monkeypatch.setattr(rescue.SubtitleProject, "from_dict", staticmethod(faulty))
    refused(source, tmp_path / "out", words)


@pytest.mark.parametrize("lost", ["media_pool", "video_tracks", "audio_tracks"])
def test_an_autosave_that_loses_media_while_loading_is_noticed(project, tmp_path, monkeypatch, lost):
    """軌道不見了，字幕對應到的時間就會錯。"""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    from pathlib import Path
    source = Path(save_autosave(project, tmp_path / "片子.2byteproj"))
    if not getattr(project, lost):
        payload = json.loads(source.read_text("utf-8"))
        assert not payload[lost], "這個工程沒有這類軌道"
    rescue.rescue_subtitles(source, tmp_path / "fine")
    real = SubtitleProject.from_dict

    def faulty(payload):
        loaded = real(payload)
        rows = getattr(loaded, lost)
        setattr(loaded, lost, rows[:-1] if rows else [copy.deepcopy(loaded.media_pool[0])])
        return loaded
    monkeypatch.setattr(rescue.SubtitleProject, "from_dict", staticmethod(faulty))
    refused(source, tmp_path / "out", "轨道校验失败")


def test_speakers_whose_names_look_alike_get_their_own_files(tmp_path):
    rows = exported()["cues"]
    for row, speaker in zip(rows, ("A/B", "A:B", "a?b", "其他")):
        row["speaker_id"] = speaker
    source = tmp_path / "export.json"
    source.write_text(json.dumps(exported(cues=rows)), "utf-8")
    out = rescue.rescue_subtitles(source, tmp_path / "out")
    manifest = json.loads((out / "rescue-manifest.json").read_text("utf-8"))
    names = {entry["speaker_id"]: entry["name"] for entry in manifest["files"]}
    assert len({name.casefold() for name in names.values()}) == 5, "Windows 不分大小寫"
    for (_id, start, end, text, _speaker), speaker in zip(LINES, ("A/B", "A:B", "a?b", "其他")):
        assert lines_in(out / names[speaker]) == [(start, end, text)]


def test_rescuing_again_in_the_same_second_keeps_the_earlier_files(source, tmp_path, monkeypatch):
    from datetime import datetime

    class Stopped(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 1, 2, 3, 4, 5)
    monkeypatch.setattr(rescue, "datetime", Stopped)
    made = [rescue.rescue_subtitles(source, tmp_path / "out") for _ in range(3)]
    assert [path.name for path in made] == [f"片子_字幕救援_20260102_030405{again}" for again in ("", " (2)", " (3)")]
    assert all(len(list(path.glob("*.srt"))) == 3 for path in made)


def test_the_user_is_told_what_is_unusual(project, tmp_path):
    from pathlib import Path
    project.speakers[1].hidden = True
    out = rescue.rescue_subtitles(Path(save_project(project, tmp_path / "hidden.2byteproj")), tmp_path / "out")
    told = json.loads((out / "rescue-manifest.json").read_text("utf-8"))
    assert told["hidden_speakers_included"] == ["S02"] and any("隐藏" in note and "S02" in note for note in told["notes"])
    source = tmp_path / "export.json"
    source.write_text(json.dumps(exported()), "utf-8")
    out = rescue.rescue_subtitles(source, tmp_path / "out")
    told = json.loads((out / "rescue-manifest.json").read_text("utf-8"))
    assert any("之后未保存" in note for note in told["notes"]) and not any("隐藏" in note for note in told["notes"])


def test_a_file_that_came_out_wrong_is_not_handed_over(source, tmp_path, monkeypatch):
    real = rescue.compile_srt
    monkeypatch.setattr(rescue, "compile_srt", lambda cues: real(cues[:-1]))
    with pytest.raises(rescue.RescueExportError) as caught:
        rescue.rescue_subtitles(source, tmp_path / "out")
    folder = caught.value.directory
    assert caught.value.published == [] and [path.name for path in folder.iterdir()] == ["rescue-failure.json"]
    report = json.loads((folder / "rescue-failure.json").read_text("utf-8"))
    assert report["status"] == "failed" and report["error"] and report["details"] and len(report["not_published"]) == 5
