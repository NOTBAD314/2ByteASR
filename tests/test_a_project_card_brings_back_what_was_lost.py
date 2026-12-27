"""專案庫打開一個不完整的舊工程時（字幕沒存進去、素材長寬是 0），要從它自己留下的檔案找回來；完整的工程不能被舊資料蓋掉。"""
import os

import pytest

from twobyteasr.projects.studio_project import (StudioCue, StudioMedia, SubtitleProject, SubtitleStyle, film_size,
                                                library_project_snapshot, load_project, repair_project_library_metadata,
                                                save_autosave, save_project)


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr("twobyteasr.projects.studio_project.studio_data_root", lambda base=None: tmp_path / "data")
    (tmp_path / "work" / "preview").mkdir(parents=True)
    (tmp_path / "work" / "autosave").mkdir()  # 工程自己的資料夾裡放復原檔
    (tmp_path / "work" / "film.mp4").write_bytes(b"x")
    return tmp_path / "work"


def saved(folder, cues=(), **media):
    project = SubtitleProject(media=StudioMedia(str(folder / "film.mp4"), "film.mp4", **media), cues=list(cues),
                              styles=[SubtitleStyle("default", "Default"), SubtitleStyle("loud", "大聲")])
    return save_project(project, folder / "work.2byteproj")


def preview(folder, name, lines, age):
    """預覽時留下的字幕檔；``age`` 越大越舊。"""
    path = folder / "preview" / f"{name}.ass"
    clock = lambda ms: f"0:{ms // 60000:02}:{ms // 1000 % 60:02}.{ms // 10 % 100:02}"
    path.write_text("[Events]\n" + "".join(f"Dialogue: 0,{clock(a)},{clock(b)},{style},{who},0,0,0,,{text}\n" for a, b, style, who, text in lines), "utf-8-sig")
    os.utime(path, (2_000_000_000 - age, 2_000_000_000 - age))
    return path


def many(count, word):
    return [(n * 1000, n * 1000 + 800, "default", "S01", f"{word} {n}") for n in range(count)]


def test_missing_captions_come_back_exactly(folder):
    path = saved(folder, duration_ms=60_000)
    preview(folder, "only", [(1000, 2340, "loud", "來賓", "第一句，有逗號"), (61_500, 62_000, "gone", "", "第二句"), (3000, 3000, "loud", "x", "沒有長度")], 0)
    project, summary, changed = library_project_snapshot(path, dict(cue_count=2))
    assert [(c.start_ms, c.end_ms, c.text, c.original_text, c.style_id, c.speaker_id) for c in project.cues] == [
        (1000, 2340, "第一句，有逗號", "第一句，有逗號", "loud", "來賓"), (61_500, 62_000, "第二句", "第二句", "default", "S00")]
    assert len({c.id for c in project.cues}) == 2 and changed and summary["cue_count"] == 2


def test_the_copy_with_the_recorded_number_of_lines_wins_newest_first(folder):
    path = saved(folder)
    preview(folder, "newest", many(9, "最新但數量不對"), 0)
    preview(folder, "right", many(4, "數量對的"), 10)
    preview(folder, "older", many(4, "更舊的"), 20)
    texts = lambda count: [c.text for c in library_project_snapshot(path, dict(cue_count=count))[0].cues]
    assert texts(4) == [f"數量對的 {n}" for n in range(4)]
    assert texts(7) == [f"最新但數量不對 {n}" for n in range(9)], "沒有數量相符的，就拿最多句的"
    preview(folder, "also nine", many(9, "一樣多但較舊"), 30)
    assert texts(7)[0] == "最新但數量不對 0"
    preview(folder, "empty", [], -5)
    assert texts(7)[0] == "最新但數量不對 0", "空的檔案不能把別的比下去"


def test_nothing_is_invented_when_nothing_was_ever_there(folder):
    path = saved(folder)
    preview(folder, "p", many(3, "別的東西"), 0)
    assert library_project_snapshot(path, {})[0].cues == []
    (folder / "user.ass").write_text("Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,使用者自己的檔案\n", "utf-8")
    for one in (folder / "preview").iterdir():
        one.unlink()
    project, summary, _ = library_project_snapshot(path, dict(cue_count=5))
    assert project.cues == [] and summary["cue_count"] == 5


def test_a_complete_project_is_never_replaced_by_older_or_richer_leftovers(folder):
    kept = [StudioCue("a", 0, 900, "使用者的字")]
    path = saved(folder, kept, duration_ms=60_000, width=1280, height=720)
    preview(folder, "p", many(30, "預覽"), 0)
    recovery = SubtitleProject(media=StudioMedia(str(folder / "film.mp4"), duration_ms=60_000), cues=[StudioCue(f"r{n}", n * 1000, n * 1000 + 500, "復原檔") for n in range(20)])
    os.utime(save_autosave(recovery, path), (2_000_000_000, 2_000_000_000))
    project, _summary, _changed = library_project_snapshot(path, dict(cue_count=30))
    assert [c.text for c in project.cues] == ["使用者的字"] and (project.media.width, project.media.height) == (1280, 720)


@pytest.mark.parametrize("newer", [True, False])
def test_an_unsaved_recovery_copy_is_used_only_when_it_is_newer(folder, newer):
    path = saved(folder)
    recovery = SubtitleProject(media=StudioMedia(str(folder / "film.mp4"), duration_ms=5000, width=1920, height=1080), cues=[StudioCue("r", 0, 900, "復原檔")])
    copy = save_autosave(recovery, path)
    os.utime(path, (1_900_000_000, 1_900_000_000))
    for one in copy.parent.iterdir():
        os.utime(one, (1_900_000_000 + (50 if newer else -50),) * 2)
    project, summary, changed = library_project_snapshot(path, {})
    assert [c.text for c in project.cues] == (["復原檔"] if newer else [])
    assert (summary["width"], summary["height"], summary["duration_ms"]) == ((1920, 1080, 5000) if newer else (0, 0, 0)) and changed is newer


def test_a_repair_is_written_to_the_project_file(folder):
    path = saved(folder)
    preview(folder, "p", many(3, "預覽"), 0)
    _project, summary, changed = repair_project_library_metadata(path, dict(cue_count=3), media_metadata=dict(duration_ms=9000, width=640, height=360))
    again = load_project(path)
    assert changed and [c.text for c in again.cues] == ["預覽 0", "預覽 1", "預覽 2"]
    assert (again.media.duration_ms, again.media.width, again.media.height) == (9000, 640, 360) == (summary["duration_ms"], summary["width"], summary["height"])


def test_the_film_that_still_exists_is_preferred(folder):
    project = SubtitleProject(media=StudioMedia(str(folder / "moved away.mp4"), "moved away.mp4"), studio_state=dict(source_media=str(folder / "film.mp4")))
    path = save_project(project, folder / "work.2byteproj")
    assert library_project_snapshot(path)[0].media.path == str(folder / "film.mp4")
    (folder / "film.mp4").unlink()
    assert library_project_snapshot(path)[0].media.path == str(folder / "moved away.mp4"), "都不在時保留原本的，使用者才能重新找到它"
    (folder / "recent.mp4").write_bytes(b"x")
    assert library_project_snapshot(path, dict(source_media=str(folder / "recent.mp4")))[0].media.path == str(folder / "recent.mp4")


def test_a_puppet_gives_its_picture_size_and_everything_else_its_own():
    size = dict(width=900, height=1200)
    assert film_size(None) == film_size({}) == (0, 0) and film_size(size) == (900, 1200)
    assert film_size(dict(size, puppet=dict(picture=[800, 1000]))) == (800, 1000) == film_size(dict(size, puppet=dict(picture=(800, 1000))))
    for damaged in (None, "x", {}, dict(picture=None), dict(picture=[800]), dict(picture=[800, 1000, 3]), dict(picture=[0, 5]), dict(picture=[5, 0]),
                    dict(picture=[-1, 5]), dict(picture=["800", "1000"]), dict(picture=[True, 5]), dict(picture=[800.0, 1000])):
        assert film_size(dict(size, puppet=damaged)) == (900, 1200), damaged
