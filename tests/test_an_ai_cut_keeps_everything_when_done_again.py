"""AI 剪輯稿：編到時間軸後，畫面要是稿子寫的那樣；讀回來再編一次，時間軸不能變；給 AI 看的時間表要說實話。"""
import copy
import shutil
from pathlib import Path

import pytest

from tests.test_ai_cut import CUES, _project, app, media, sheet  # noqa: F401 - 同一組真實影音
from twobyteasr.media.media_service import GLOBAL_MEDIA_SERVICE
from twobyteasr.timeline import cut_compile as cc
from twobyteasr.timeline import cut_sheet as cs
from twobyteasr.timeline.studio_media_pool import add_video_clip

FIT_LOST = pytest.mark.xfail(strict=True, raises=AssertionError, reason="已知缺陷：read_back 沒寫回 fit，「完整顯示」再編一次變成「填滿裁切」")


@pytest.fixture(autouse=True)
def tools(monkeypatch):
    """有附帶的工具就用附帶的，沒有就用系統的。"""
    for name in ("ffmpeg", "ffprobe"):
        if not getattr(GLOBAL_MEDIA_SERVICE, f"{name}_path").is_file():
            monkeypatch.setattr(GLOBAL_MEDIA_SERVICE, f"{name}_path", Path(shutil.which(name) or pytest.skip(f"沒有 {name}")))


def rich(media, **picture):
    """每一種東西都放一點，數值都不是預設值。"""
    raw = sheet(media, music=[{"media": "vo", "from": 0, "to": "cue:5", "in": 1.0, "gain": -20}])
    raw["media"]["vo"] = str(media / "vo.wav")
    first, second, third = raw["shots"]
    del second["layers"][0]                                         # 缺檔的圖另外測
    first["picture"] = [dict({"media": "pv", "in": 1.0, "out": 2.5, "audio": "duck"}, **picture),
                        {"media": "pv", "in": 10.0, "audio": "full", "gain": 3}]
    first["layers"] += [{"kind": "image", "media": "kv", "at": 0.4, "dur": 1.2, "pos": [0.2, 0.7], "scale": 0.4, "opacity": 0.6}]
    first["sounds"] = [{"media": "vo", "at": 0.5, "in": 2.0, "dur": 0.8, "gain": -4}]
    third["picture"] = [{"media": "pv", "in": 5, "audio": "full"}, {"media": "pv", "in": 1, "out": 2, "audio": "off"}]
    return raw


def everything(project):
    """時間軸上看得到、聽得到的全部內容。"""
    paths = {asset.asset_id: asset.canonical_source or asset.display_name for asset in project.media_pool}
    gains = {clip.linked_video_clip_id: clip.gain_db for track in project.audio_tracks for clip in track.clips}
    rows = []
    for track in project.video_tracks:
        for clip in track.clips:
            layer = (clip.effects or {}).get("contentLayer") or {}
            name = layer.get("kind") or paths[clip.asset_id]
            rows.append(("畫面", track.name, clip.timeline_in_ms, clip.timeline_out_ms, clip.source_in_ms, clip.source_out_ms, name,
                         (layer.get("doc") or {}).get("text"), round(clip.playback_rate or 1, 4), round(clip.transform.opacity, 3), clip.transform.fit_mode,
                         round(clip.transform.position_x, 4), round(clip.transform.position_y, 4), round(clip.transform.scale_x, 4), gains.get(clip.id)))
    for track in project.audio_tracks:
        for clip in track.clips:
            if not clip.linked_video_clip_id:
                rows.append(("聲音", track.name, clip.timeline_in_ms, clip.timeline_out_ms, clip.source_in_ms, clip.source_out_ms, paths[clip.asset_id], clip.gain_db))
    return sorted(rows, key=repr)


@pytest.fixture
def compiled(app, media, tmp_path):
    def build(raw):
        project, path = _project(media, tmp_path)
        report = cc.compile_now(project, raw, generated_dir=tmp_path / "gen")
        return project, dict(copy.deepcopy(raw), compiled=report.compiled), report
    return build


def test_the_timeline_is_what_the_sheet_says(compiled, media):
    project, _side, _report = compiled(rich(media, opacity=0.5, speed=1.5))
    picture = cc.track_named(project, "画面").clips
    assert (picture[0].source_in_ms, picture[0].source_out_ms, picture[0].timeline_in_ms) == (1000, 2500, 0)
    assert picture[0].transform.opacity == 0.5 and picture[0].playback_rate == 1.5 and picture[0].timeline_out_ms == 1000
    gains = {clip.linked_video_clip_id: clip.gain_db for track in project.audio_tracks for clip in track.clips}
    assert gains[picture[0].id] == cs.DUCK_DB and gains[picture[1].id] == 3
    image = next(clip for clip in cc.track_named(project, "图片").clips if clip.timeline_in_ms == 400)
    assert (image.timeline_out_ms, image.transform.opacity, image.transform.scale_x, image.transform.position_x, image.transform.position_y) == (1600, 0.6, 0.4, 0.2, 0.7)
    sounds = {track.name: [(c.timeline_in_ms, c.timeline_out_ms, c.source_in_ms, c.gain_db) for c in track.clips if not c.linked_video_clip_id] for track in project.audio_tracks}
    assert (500, 1300, 2000, -4) in sounds[cc.AUDIO_TRACKS["sound"]]
    assert (0, 6000, 1000, -20) in sounds[cc.AUDIO_TRACKS["music"]]


def test_a_box_is_only_an_outline(compiled, media):
    project, _side, _report = compiled(rich(media))
    items = [item for track in project.video_tracks for clip in track.clips
             for item in ((clip.effects or {}).get("contentLayer") or {}).get("doc", {}).get("items", ())]
    assert len(items) == 1 and items[0]["stroke"]["on"] and not items[0]["fill"]["on"]        # 填色會蓋住被框的東西


@pytest.mark.parametrize("picture", [{}, {"speed": 1.5}, {"opacity": 0.5}, {"gain": -9}, {"audio": "full", "gain": -10}, {"audio": "off"},
                                     pytest.param({"fit": "contain"}, marks=FIT_LOST)])
def test_reading_back_and_compiling_again_changes_nothing(compiled, media, tmp_path, picture):
    project, side, _report = compiled(rich(media, **picture))
    before = everything(project)
    back = cc.read_back(project, side)
    report = cc.compile_now(project, back, generated_dir=tmp_path / "gen", previous=side)
    assert report.dropped_ms == 0
    assert everything(project) == before


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="已知缺陷：read_back 把還缺檔的圖改成指向產生出來的提示檔，之後補上檔案也不會出現")
def test_a_picture_that_is_still_missing_stays_on_the_list(compiled, media):
    project, side, report = compiled(sheet(media))
    assert ("s02", "北极熊惊讶") in report.missing
    back = cc.read_back(project, side)
    assert back["shots"][1]["layers"][0]["media"] == "bear" and set(back["media"]) == {"pv", "kv", "bear"}


def test_the_table_shows_the_shots_the_lines_and_the_narration(compiled, media):
    project, side, _report = compiled(rich(media))
    pv = next(asset for asset in project.media_pool if asset.canonical_source.endswith("pv.mp4"))
    add_video_clip(project, cc.track_named(project, "图片").id, pv.asset_id, timeline_in_ms=2500, source_in_ms=3000, source_out_ms=3500, audio_enabled=False)
    project.cues.reverse()                                          # 清單順序不影響唸稿順序
    table = cc.timeline_table(project, side)
    lines = table.splitlines()
    assert "用了 11.0 秒 / 原长 12.0 秒，2 段" in table
    head = {line.split()[1]: line for line in lines if line.startswith("## ")}
    assert list(head) == ["s01", "s02", "s03"]
    assert "00:00.000–00:04.000" in head["s01"] and head["s01"].endswith(f"「{CUES[0][3]}{CUES[1][3]}」")
    assert "00:04.000–00:06.000" in head["s02"] and head["s02"].endswith(f"「{CUES[3][3]}」")
    assert head["s03"].endswith(f"「{CUES[4][3]}」")
    first = lines[lines.index(head["s01"]):lines.index(head["s02"])]
    assert any("pv 源 00:01.000–00:02.500  原声 -16 dB" in line and "人加的" not in line for line in first)
    assert any("pv 源 00:03.000–00:03.500  原声关  [人加的]" in line for line in first)
    assert not any(cc.NARRATION_NAME in line for line in first)     # 旁白不算某一鏡的畫面


def test_the_table_works_without_a_sheet(app, media, tmp_path):
    project, _path = _project(media, tmp_path)
    table = cc.timeline_table(project)
    assert table.startswith("# 时间轴") and "字幕 5 句" in table and "用了 12.0 秒" in table and "##" not in table
