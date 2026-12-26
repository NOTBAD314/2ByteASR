"""匯出給別的剪輯軟體（Premiere 的 XML、Resolve 的 OTIO、SRT）：反過來讀匯出檔，每個片段都要在原本的位置、放原本那段素材。"""
import json
import random
import re
from pathlib import Path
from urllib.parse import unquote
from xml.etree import ElementTree

import pytest

from twobyteasr.exports import cut_interchange
from twobyteasr.projects.studio_project import (AudioClip, AudioTrack, MediaAsset, StudioCue, StudioMedia, SubtitleProject,
                                                VideoClip, VideoTrack)

FPS = {"25": 25, "29.97": 30000 / 1001, "30": 30, "59.94": 60000 / 1001}


def asset(key, name, seconds, **video):
    return MediaAsset(asset_id=key, display_name=name, canonical_source=f"D:/素材 庫/{name}", duration_ms=seconds * 1000,
                      video_metadata={"has_video": True, "width": 1280, "height": 720, **video}, audio_metadata={"has_audio": True})


@pytest.fixture
def project():
    p = SubtitleProject(StudioMedia("D:/素材 庫/主片 & 聲音.mp4", duration_ms=60_000, width=1280, height=720), cues=[
        StudioCue("late", 3_723_004, 3_725_006, "第二句\n換行"), StudioCue("first", 1000, 2500, " 第一句 "), StudioCue("empty", 5000, 6000, "  ")])
    p.media_pool = [asset("main", "主片 & 聲音.mp4", 60), asset("other", "插入.mov", 30), asset("photo", "照片.png", 5),
                    asset("words", "標題", 5, generator="text"), asset("voice", "旁白.wav", 40, has_video=False)]
    p.video_tracks = [
        VideoTrack("V1", name="主軌", clips=[  # 故意不照時間順序存
            VideoClip("b", "other", 4000, 9000, 12_000, 17_000), VideoClip("a", "main", 2000, 10_000, 0, 8000),
            VideoClip("c", "main", 20_000, 24_000, 17_000, 21_000), VideoClip("off", "main", 0, 1000, 30_000, 31_000, enabled=False),
            VideoClip("sound only", "voice", 0, 1000, 40_000, 41_000)]),
        VideoTrack("V2", name="疊圖", z_index=1, enabled=False, clips=[
            VideoClip("p", "photo", 1000, 4000, 5000, 8000), VideoClip("t", "words", 0, 2000, 9000, 11_000)])]
    p.audio_tracks = [AudioTrack("A1", name="原聲", clips=[AudioClip("a1", "main", 2000, 10_000, 0, 8000, gain_db=-6)]),
                      AudioTrack("A2", name="旁白", muted=True, clips=[AudioClip("n", "voice", 500, 3500, 4000, 7000)])]
    p.video_tracks[1].clips[0].transform.scale_x = .5
    p.video_tracks[1].clips[0].transform.position_x = .75
    p.av_track_groups = []
    return p


STILLS = {"t": Path("layers/t.png")}
# 每條軌道：（素材檔名, 時間軸開始, 結束, 素材裡的開始）；停用的片段與只有聲音的片段不在畫面軌
PICTURE = [("主軌", True, [("主片 & 聲音.mp4", 0, 8000, 2000), ("插入.mov", 12_000, 17_000, 4000), ("主片 & 聲音.mp4", 17_000, 21_000, 20_000)]),
           ("疊圖", False, [("照片.png", 5000, 8000, 0), ("t.png", 9000, 11_000, 0)])]
SOUND = [("原聲", True, [("主片 & 聲音.mp4", 0, 8000, 2000)]), ("旁白", False, [("旁白.wav", 4000, 7000, 500)])]


def frames(ms, fps):
    return round(ms * fps / 1000)


def in_frames(tracks, fps):
    return [(name, shown, [(file, frames(a, fps), frames(b, fps), frames(source, fps)) for file, a, b, source in clips]) for name, shown, clips in tracks]


def filename(url):
    assert url.startswith("file:///") and " " not in url
    return unquote(url).rsplit("/", 1)[1]


def read_xml(text):
    """像 Premiere 那樣讀：同一個檔案只有第一次寫完整，之後只給編號。"""
    sequence = ElementTree.fromstring(text).find("sequence")
    files = {tag.get("id"): tag for tag in sequence.iter("file") if len(tag)}

    def tracks(kind):
        found = []
        for track in sequence.find(f"media/{kind}").findall("track"):
            clips = []
            for clip in track.findall("clipitem"):
                number = lambda name: int(clip.find(name).text)
                assert number("out") - number("in") == number("end") - number("start")
                clips.append((filename(files[clip.find("file").get("id")].find("pathurl").text), number("start"), number("end"), number("in")))
            found.append((track.find("enabled").text == "TRUE", clips))
        return found
    return sequence, tracks("video"), tracks("audio")


@pytest.mark.parametrize("fps", FPS.values(), ids=FPS)
def test_premiere_gets_every_clip_at_its_place(project, fps):
    sequence, video, audio = read_xml(cut_interchange.to_xmeml(project, fps, STILLS, "我的 <剪輯>"))
    assert video == [(shown, clips) for _, shown, clips in in_frames(PICTURE, fps)]
    assert audio == [(shown, clips) for _, shown, clips in in_frames(SOUND, fps)]
    assert sequence.find("name").text == "我的 <剪輯>" and int(sequence.find("duration").text) == frames(21_000, fps)
    for rate in sequence.iter("rate"):
        assert int(rate.find("timebase").text) == round(fps) and rate.find("ntsc").text == ("TRUE" if fps % 1 else "FALSE")
    ids = [clip.get("id") for clip in sequence.iter("clipitem")]
    assert len(set(ids)) == len(ids) == 7


def test_premiere_gets_volume_size_and_position(project):
    sequence, _, _ = read_xml(cut_interchange.to_xmeml(project, 25, STILLS))
    levels = [float(value.text) for value in sequence.findall("media/audio/track/clipitem/filter/effect/parameter/value")]
    assert levels == pytest.approx([10 ** (-6 / 20), 1], abs=1e-4)
    effects = sequence.findall("media/video/track/clipitem/filter/effect")
    assert len(effects) == 1, "沒有移動過的片段不要多加效果"
    values = {p.find("parameterid").text: p.find("value") for p in effects[0].findall("parameter")}
    assert float(values["scale"].text) == 50 and float(values["center"].find("horiz").text) == .5 and float(values["center"].find("vert").text) == 0
    for change in ({"position_y": .25}, {"scale_x": 1.5}):
        picture = project.video_tracks[0].clips[1]
        picture.transform = type(picture.transform)(**change)
        assert len(read_xml(cut_interchange.to_xmeml(project, 25, STILLS))[0].findall("media/video/track/clipitem/filter")) == 2


def read_otio(document):
    """像 Resolve 那樣讀：片段一個接一個，位置由前面的長度加起來。"""
    assert document["OTIO_SCHEMA"] == "Timeline.1"
    result = {"Video": [], "Audio": []}
    for track in document["tracks"]["children"]:
        at, clips = 0, []
        for item in track["children"]:
            span = item["source_range"]
            length = span["duration"]["value"]
            assert length > 0
            if item["OTIO_SCHEMA"].startswith("Clip"):
                file = filename(item["media_references"][item["active_media_reference_key"]]["target_url"])
                clips.append((file, at, at + length, span["start_time"]["value"]))
            at += length
        result[track["kind"]].append((track["name"], track["enabled"], clips))
    return result


@pytest.mark.parametrize("fps", FPS.values(), ids=FPS)
def test_resolve_gets_every_clip_at_its_place(project, fps):
    found = read_otio(json.loads(json.dumps(cut_interchange.to_otio(project, fps, STILLS))))
    for kind, tracks in (("Video", PICTURE), ("Audio", SOUND)):
        assert [name for name, _, _ in found[kind]] == [name for name, _, _ in tracks]
        for (_, _, clips), (_, _, wanted) in zip(found[kind], in_frames(tracks, fps)):
            assert [clip[0] for clip in clips] == [clip[0] for clip in wanted]
            # 長度與間隔各自取整，累加後最多差一格
            assert all(abs(a - b) <= 1 for clip, other in zip(clips, wanted) for a, b in zip(clip[1:], other[1:]))


@pytest.mark.xfail(strict=True, reason="產品缺陷：OTIO 沒有寫出「隱藏的軌道」和「靜音的音軌」，在 Resolve 裡會全部顯示、全部有聲音；說明檔也沒提")
def test_resolve_keeps_hidden_and_muted_tracks_off(project):
    found = read_otio(cut_interchange.to_otio(project, 25, STILLS))
    assert [shown for _, shown, _ in found["Video"]] == [True, False] and [shown for _, shown, _ in found["Audio"]] == [True, False]


def many_cuts(count):
    """一支剪得很碎的片子：切點是整數毫秒，不一定落在格線上（產品允許）。聲音整條不剪。"""
    pick = random.Random(3)
    p = SubtitleProject(StudioMedia("D:/a.mp4", duration_ms=9_000_000))
    p.media_pool, at, source, clips = [asset("main", "a.mp4", 9000)], 0, 0, []
    for number in range(count):
        length = pick.randint(400, 6000)
        clips.append(VideoClip(f"v{number}", "main", source, source + length, at, at + length))
        at, source = at + length, source + length + pick.randint(0, 900)
    p.video_tracks, p.audio_tracks = [VideoTrack("V1", "V1", clips=clips)], [AudioTrack("A1", "A1", clips=[AudioClip("a", "main", 0, at, 0, at)])]
    return p, clips


def furthest(found, clips, fps):
    return max(abs(clip[1] - frames(row.timeline_in_ms, fps)) for clip, row in zip(found, clips))


def test_premiere_stays_in_sync_through_hundreds_of_cuts():
    project, clips = many_cuts(300)
    assert furthest(read_xml(cut_interchange.to_xmeml(project, FPS["29.97"], {}))[1][0][1], clips, FPS["29.97"]) == 0


@pytest.mark.xfail(strict=True, reason="產品缺陷：OTIO 的每段長度各自取整，誤差一路累積；剪了 300 刀後畫面會偏 5–11 格，和聲音對不上")
def test_resolve_stays_in_sync_through_hundreds_of_cuts():
    project, clips = many_cuts(300)
    assert furthest(read_otio(cut_interchange.to_otio(project, FPS["29.97"], {}))["Video"][0][2], clips, FPS["29.97"]) <= 1


def test_subtitles_are_in_order_with_exact_times(project):
    blocks = [block.split("\n", 2) for block in cut_interchange.to_srt(project).strip().split("\n\n")]
    assert blocks == [["1", "00:00:01,000 --> 00:00:02,500", "第一句"], ["2", "01:02:03,004 --> 01:02:05,006", "第二句\n換行"]]


def test_everything_that_could_not_be_carried_over_is_written_down(project, tmp_path, monkeypatch):
    project.video_tracks[0].clips[0].playback_rate = 2.0
    project.video_tracks[0].clips[1].effects["chromaKey"] = {"enabled": True}
    monkeypatch.setattr(cut_interchange, "render_stills", lambda project, folder: {})
    result = cut_interchange.export_all(project, tmp_path / "交換", fps=25, name="成品", missing=["片頭", "片頭"])
    notes = Path(result["notes"]).read_text("utf-8")
    assert re.search(r"主軌 12\.00s：插入\.mov 变速 2×", notes) and re.search(r"主軌 0\.00s：主片 & 聲音\.mp4 的抠像", notes)
    assert re.search(r"疊圖 9\.00s：標題（画不出来，没导出）", notes) and notes.count("片頭") == 1 and len(result["lost"]) == 3
    assert {Path(result[key]).name for key in ("otio", "xml", "srt")} == {"成品.otio", "成品.xml", "成品.srt"}
    video = read_xml(Path(result["xml"]).read_text("utf-8"))[1]
    assert [clip[0] for clip in video[1][1]] == ["照片.png"], "畫不出來的圖層不可以變成別的東西"
    assert read_otio(json.loads(Path(result["otio"]).read_text("utf-8")))["Video"][0][2][0][0] == "主片 & 聲音.mp4"


@pytest.mark.parametrize("path, url", [("D:/素材 庫/a#1.mp4", "file:///D:/%E7%B4%A0%E6%9D%90%20%E5%BA%AB/a%231.mp4"), (r"\\伺服器\共用\b.mp4", "file://%E4%BC%BA%E6%9C%8D%E5%99%A8/%E5%85%B1%E7%94%A8/b.mp4"), ("/home/a b.mov", "file:///home/a%20b.mov")])
def test_paths_become_links_other_programs_can_open(path, url):
    assert cut_interchange.file_url(path) == url
