"""「恢復已有結果」：只用已經存下來的東西，不重新辨識；使用者後來的修改不可以被蓋掉，資料不對就停下來說明。"""
import json

import pytest

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, load_project, save_project
from twobyteasr.recognition.recognition_recovery import recover_report

SRT = ("1\n00:00:01,000 --> 00:00:02,500\n第一句\n\n"
       "2\n00:00:03,250 --> 00:00:04,000 X1:10\n第二句\n換了一行\n\n"
       "3\n01:02:03,004 --> 01:02:05,006\n第三句\n")


@pytest.fixture
def place(tmp_path):
    folder = tmp_path / "output"
    folder.mkdir()
    return folder


def project(*texts, job="job-1"):
    p = SubtitleProject(media=StudioMedia("video.mp4", duration_ms=60000),
                        cues=[StudioCue(f"c{n}", n * 3000, n * 3000 + 2000, text) for n, text in enumerate(texts)],
                        generation_metadata={"job_id": job, "translations": {"c0": "first"}})
    p.validate()
    return p


def report(place, name="report.json", *, bom=False, **row):
    path = place / name
    text = json.dumps({"job_id": "job-1", "media": {"path": "video.mp4"}, **row}, ensure_ascii=False)
    path.write_text(text, "utf-8-sig" if bom else "utf-8")
    return path


def lines(path):
    return [(cue.start_ms, cue.end_ms, cue.text) for cue in load_project(path).cues]


def test_a_project_that_still_opens_is_simply_used(place, monkeypatch, tmp_path):
    saved = save_project(project("原本的工程"), place / "done.2byteproj")
    (place / "result.srt").write_text(SRT, "utf-8")
    before = saved.read_bytes()
    monkeypatch.setattr("twobyteasr.projects.studio_project.project_library_root", lambda: tmp_path / "library")
    for outputs in ({"project": str(saved)}, {"project": "done.2byteproj", "srt": "result.srt"}):
        assert recover_report(report(place, result={"outputs": outputs})) == saved
    assert recover_report(report(place, outputs={"project": "done.2byteproj"})) == saved, "舊版報告的位置"
    assert saved.read_bytes() == before and not (tmp_path / "library").exists()


@pytest.mark.parametrize("damage", ["missing", "broken", "empty"])
def test_the_checkpoint_replaces_a_project_that_cannot_be_used(place, tmp_path, damage):
    target = place / "done.2byteproj"
    if damage == "broken":
        target.write_bytes(b"{ not a project")
    elif damage == "empty":
        save_project(project(), target)
    kept = target.read_bytes() if target.exists() else None
    save_project(project("存檔失敗前的第一句", "第二句"), place / "checkpoint.2byteproj")
    (place / "result.srt").write_text(SRT, "utf-8")
    outputs = {"project": str(target), "recovery_project": "checkpoint.2byteproj", "srt": "result.srt"}
    found = recover_report(report(place, result={"outputs": outputs}), recovery_root=tmp_path / "back")
    if damage == "empty":
        assert [text for _, _, text in lines(found)] == ["第一句", "第二句\n換了一行", "第三句"], "空的工程改用字幕檔"
    else:
        assert [text for _, _, text in lines(found)] == ["存檔失敗前的第一句", "第二句"]
        assert load_project(found).generation_metadata["translations"] == {"c0": "first"}
    assert (target.read_bytes() if target.exists() else None) == kept, "原檔保持原樣，供日後查看"
    note = load_project(found).generation_metadata["recognition_recovery"]
    assert note["source_project"] == str(target) and note["source_report"].endswith("report.json")


def test_a_checkpoint_of_another_job_is_refused(place, tmp_path):
    save_project(project("別的影片的字幕", job="job-2"), place / "checkpoint.2byteproj")
    path = report(place, result={"outputs": {"recovery_project": "checkpoint.2byteproj"}})
    with pytest.raises(ValueError, match="身份"):
        recover_report(path, recovery_root=tmp_path / "back")
    assert not (tmp_path / "back").exists()


@pytest.mark.parametrize("bom", [False, True])
def test_subtitles_are_rebuilt_from_the_text_file(place, tmp_path, bom):
    (place / "result.srt").write_text(SRT.replace("\n", "\r\n") if bom else SRT, "utf-8-sig" if bom else "utf-8", newline="")
    path = report(place, bom=bom, result={"outputs": {"srt": "result.srt"}})
    found = recover_report(path, recovery_root=tmp_path / "back")
    assert [(a, b, text.replace("\r", "")) for a, b, text in lines(found)] == [
        (1000, 2500, "第一句"), (3250, 4000, "第二句\n換了一行"), (3723004, 3725006, "第三句")]
    assert load_project(found).media.path.endswith("video.mp4")


@pytest.mark.parametrize("srt, media", [
    ("1\n00:00:02,000 --> 00:00:01,000\n倒著的時間\n", "video.mp4"), ("1\n00:00:01,000 --> 00:00:01,000\n沒有長度\n", "video.mp4"),
    ("1\n00:00:01,000 --> 00:00:02,000\n\n2\n00:00:02,000 --> 00:00:03,000\n有字\n", "video.mp4"), ("沒有任何時間\n", "video.mp4"),
    ("", "video.mp4"), ("1\nxx --> 00:00:02,000\n壞掉的時間\n", "video.mp4"), (SRT, ""), (None, "video.mp4"),
], ids=["backwards", "no length", "no text", "no times", "empty", "bad time", "unknown media", "no file"])
def test_unusable_records_stop_with_a_reason_and_leave_everything(place, tmp_path, srt, media):
    if srt is not None:
        (place / "result.srt").write_text(srt, "utf-8")
    path = report(place, media={"path": media}, result={"outputs": {"srt": "result.srt"}})
    before = {item.name: item.read_bytes() for item in place.iterdir()}
    with pytest.raises(ValueError):
        recover_report(path, recovery_root=tmp_path / "back")
    assert {item.name: item.read_bytes() for item in place.iterdir()} == before and not (tmp_path / "back").exists()


def test_recovering_again_keeps_what_was_edited_since(place, tmp_path):
    (place / "result.srt").write_text(SRT, "utf-8")
    path = report(place, result={"outputs": {"srt": "result.srt"}})
    found = recover_report(path, recovery_root=tmp_path / "back")
    edited = load_project(found)
    edited.cues[0].text = "我後來改的"
    save_project(edited, found)
    (place / "result.srt").write_text(SRT.replace("第三句", "別的內容"), "utf-8")
    assert recover_report(path, recovery_root=tmp_path / "back") == found
    assert [text for _, _, text in lines(found)] == ["我後來改的", "第二句\n換了一行", "第三句"]
    other = recover_report(report(place, "other.json", result={"outputs": {"srt": "result.srt"}}, title="另一次"), recovery_root=tmp_path / "back")
    assert other != found and lines(other)[2][2] == "別的內容", "不同的報告各自恢復，不共用檔案"


def test_a_short_write_is_noticed(place, tmp_path, monkeypatch):
    (place / "result.srt").write_text(SRT, "utf-8")
    def lossy(value, target, **options):
        value.cues = value.cues[:-1]
        written = save_project(value, target, **options)
        value.cues = [*value.cues, StudioCue("lost", 9_000_000, 9_001_000, "不見的一句")]
        return written
    monkeypatch.setattr("twobyteasr.projects.studio_project.save_project", lossy)
    with pytest.raises(ValueError, match="校验"):
        recover_report(report(place, result={"outputs": {"srt": "result.srt"}}), recovery_root=tmp_path / "back")


def test_without_a_chosen_place_it_goes_into_the_project_library(place, tmp_path, monkeypatch):
    monkeypatch.setattr("twobyteasr.projects.studio_project.project_library_root", lambda: tmp_path / "library")
    save_project(project(), place / "done.2byteproj")  # 開得起來、但一句字幕都沒有
    (place / "result.srt").write_text(SRT, "utf-8")
    found = recover_report(report(place, result={"outputs": {"project": "done.2byteproj", "srt": "result.srt"}}))
    assert found.is_relative_to(tmp_path / "library" / "Recovered") and len(lines(found)) == 3


def test_a_recovered_project_damaged_later_is_reported_and_not_replaced(place, tmp_path):
    (place / "result.srt").write_text(SRT, "utf-8")
    path = report(place, result={"outputs": {"srt": "result.srt"}})
    found = recover_report(path, recovery_root=tmp_path / "back")
    found.write_bytes(b"{ half written")
    with pytest.raises(ValueError):
        recover_report(path, recovery_root=tmp_path / "back")
    assert found.read_bytes() == b"{ half written"
