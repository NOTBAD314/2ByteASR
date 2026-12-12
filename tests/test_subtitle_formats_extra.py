"""WebVTT, Bilibili BCC, FCPXML and 剪映 draft exports (2026-12-09)."""
import json
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from twobyteasr.exports import studio_subtitle_export as export
from twobyteasr.exports import subtitle_formats_extra as extra
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.subtitle_rules import subtitle_translation as st

JA = ["行くぞ", "ちょっと<待って>", "やばい & すごい", "マジで"]
ZH = {"行くぞ": "走了！", "ちょっと<待って>": "等一下", "マジで": "真的假的"}


class FakeProvider:
    provider_id = "fake-provider"
    model = "fake-model"

    def structured_complete(self, messages, schema, **kwargs):
        payload = json.loads(messages[-1]["content"])
        return {"items": [{"id": line["id"], "translation": ZH[line["text"]]}
                          for line in payload["lines"] if line["translate"]]}


def make_project(cues=None):
    project = SubtitleProject(
        media=StudioMedia(path="synthetic.mp4", duration_ms=60_000, width=1280, height=720),
        cues=cues or [StudioCue(f"c{index}", index * 1000 + 33, index * 1000 + 917, text,
                                speaker_id="S01" if index % 2 else "S00")
                      for index, text in enumerate(JA)],
        speakers=[StudioSpeaker("S00", "主播"), StudioSpeaker("S01", "嘉宾")],
    )
    project.validate()
    project.generation_metadata["language"] = {"code": "ja"}
    return project


def options(*formats, mode="combined", jianying_mode="speaker"):
    return export.SubtitleExportOptions(frozenset(formats), mode, jianying_mode=jianying_mode)


def test_four_formats_write_read_back_and_publish(tmp_path):
    project = make_project()
    artifacts = export.export_subtitle_artifacts(project, tmp_path, "实况", options("vtt", "bcc", "fcpxml", "jianying"))
    paths = {artifact.format: artifact.path for artifact in artifacts}
    assert paths["vtt"].name == "实况.vtt" and paths["bcc"].name == "实况.bcc"
    assert paths["fcpxml"].name == "实况.fcpxml"
    assert paths["jianying"] == tmp_path / "实况_剪映草稿" / "draft_content.json"
    assert (tmp_path / "实况_剪映草稿" / "draft_meta_info.json").is_file()
    assert {artifact.cue_count for artifact in artifacts} == {4}
    assert not [p for p in tmp_path.iterdir() if p.name.startswith(".")]   # staging cleaned up

    vtt = paths["vtt"].read_text(encoding="utf-8")
    assert vtt.startswith("WEBVTT\n") and "00:00:01.033 --> 00:00:01.917" in vtt
    assert "ちょっと&lt;待って&gt;" in vtt and "やばい &amp; すごい" in vtt
    assert [row.text for row in extra.parse_vtt(vtt)] == JA

    bcc = json.loads(paths["bcc"].read_text(encoding="utf-8"))
    assert bcc["body"][1] == {"from": 1.033, "to": 1.917, "sid": 2, "location": 2, "content": JA[1]}
    assert bcc["lang"] == "ja"

    fcpxml = paths["fcpxml"].read_text(encoding="utf-8")
    rows, frame_ms = extra.parse_fcpxml(fcpxml)
    assert [row.text for row in rows] == JA and [row.track for row in rows] == ["1", "2", "1", "2"]
    assert all(abs(row.start_ms - cue.start_ms) <= frame_ms / 2 + 1 for row, cue in zip(rows, project.cues))
    assert 'width="1280"' in fcpxml and 'height="720"' in fcpxml

    draft = json.loads(paths["jianying"].read_text(encoding="utf-8"))
    tracks = {track["name"]: track for track in draft["tracks"]}
    assert set(tracks) == {"主播", "嘉宾"} and all(t["type"] == "text" for t in tracks.values())
    first = tracks["主播"]["segments"][0]["target_timerange"]
    assert first == {"start": 33_000, "duration": 884_000}
    assert draft["canvas_config"]["width"] == 1280 and draft["duration"] == 3_917_000
    meta = json.loads((tmp_path / "实况_剪映草稿" / "draft_meta_info.json").read_text(encoding="utf-8"))
    assert meta["draft_id"] == draft["id"] and meta["draft_name"] == "实况_剪映草稿"


def test_jianying_bilingual_tracks_and_overlap_lanes(tmp_path):
    project = make_project()
    result = st.translate(project, ["c0", "c1", "c3"], FakeProvider(), target="zh-Hans")
    st.apply_translation_result(project, result)
    artifacts = export.export_subtitle_artifacts(project, tmp_path, "双语", options("jianying", jianying_mode="bilingual"))
    draft = json.loads(artifacts[0].path.read_text(encoding="utf-8"))
    texts = {m["id"]: json.loads(m["content"])["text"] for m in draft["materials"]["texts"]}
    tracks = {t["name"]: [texts[s["material_id"]] for s in t["segments"]] for t in draft["tracks"]}
    assert tracks["译文"] == ["走了", "等一下", "真的假的"]     # punctuation style applies
    assert len(tracks["原文"]) == 4 and artifacts[0].cue_count == 7

    overlapping = make_project([StudioCue("a", 0, 2000, "一", speaker_id="S00"),
                                StudioCue("b", 1000, 3000, "二", speaker_id="S00"),
                                StudioCue("c", 2500, 4000, "三", speaker_id="S00")])
    rows = extra.speaker_rows(overlapping, overlapping.cues)
    lanes = extra.allot_tracks(rows)
    assert [(name, [r.text for r in lane]) for name, lane in lanes] == [("主播", ["一", "三"]), ("主播 2", ["二"])]


def test_per_speaker_files_and_planned_names(tmp_path):
    project = make_project()
    planned = export.planned_subtitle_files(project, tmp_path, "实况", options("vtt", "jianying", mode="per_speaker"))
    names = sorted(item.name for item in planned)
    assert names == sorted(["实况_主播.vtt", "实况_嘉宾.vtt", "实况_主播_剪映草稿/draft_content.json",
                            "实况_嘉宾_剪映草稿/draft_content.json"])
    artifacts = export.export_subtitle_artifacts(project, tmp_path, "实况", options("vtt", mode="per_speaker"))
    texts = {a.path.name: [r.text for r in extra.parse_vtt(a.path.read_text(encoding="utf-8"))] for a in artifacts}
    assert texts == {"实况_主播.vtt": [JA[0], JA[2]], "实况_嘉宾.vtt": [JA[1], JA[3]]}


def test_vtt_blank_line_and_fcpxml_frame_rates():
    cue = StudioCue("x", 0, 1500, "上\n\n下")
    assert extra.parse_vtt(extra.compile_vtt([cue]))[0].text == "上\n \n下"
    for fps in (23.976, 24, 25, 29.97, 30):
        content = extra.compile_fcpxml([StudioCue("y", 1001, 2002, "字", speaker_id="S00")], name="t", fps=fps)
        count, mismatches, ok = extra.verify_rows("fcpxml", content, [extra.Row(1001, 2002, "字")])
        assert ok and count == 1 and not mismatches, fps
    assert extra.frame_rate(29.97)[1:] == (1001, 30000)


def test_read_back_catches_damage_and_keeps_old_files(tmp_path, monkeypatch):
    project = make_project()
    count, mismatches, ok = extra.verify_rows("bcc", extra.compile_bcc(project.cues).replace("マジで", "マジ"),
                                              [extra.Row(c.start_ms, c.end_ms, c.text) for c in project.cues])
    assert ok and mismatches[0]["field"] == "text" and mismatches[0]["subtitle_number"] == 4
    assert extra.verify_rows("jianying", "{not json", [])[2] is False

    (tmp_path / "实况.vtt").write_text("old", encoding="utf-8")
    monkeypatch.setattr(extra, "compile_vtt", lambda cues: "WEBVTT\n\n1\n00:00:00.000 --> 00:00:01.000\n错\n")
    with pytest.raises(export.SubtitleVerificationError):
        export.export_subtitle_artifacts(project, tmp_path, "实况", options("vtt"))
    assert (tmp_path / "实况.vtt").read_text(encoding="utf-8") == "old"
