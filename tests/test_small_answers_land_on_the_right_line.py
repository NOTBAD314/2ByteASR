"""小工具的答案要落在對的那一列：混元翻譯按編號對回字幕、不多給不亂給；字幕時間紀錄寫得出每一步改了哪幾句；同一位置反覆跳轉會停手；單一片段音量按時間排好；某一刻的畫面只準備那一刻看得到的素材。"""
import gzip
import json
import os
from types import SimpleNamespace

import pytest

from twobyteasr.exports.timeline_media import TIME_CONTRACT, export_range_graph, resolve_frame_graph, resolve_video_graph
from twobyteasr.playback.transport_coordinator import SeekLoopBreaker
from twobyteasr.projects.studio_project import AudioClip, AudioTrack
from twobyteasr.recognition.timing_ledger import TimingLedger
from twobyteasr.subtitle_rules import hymt_translation as hymt
from twobyteasr.timeline.clip_gain import chosen_sounds, clip_gains_command


# --- 混元翻譯 ---------------------------------------------------------------

class Provider:
    def __init__(self, answer):
        self.answer, self.asked = answer, []

    def complete(self, messages, **kwargs):
        self.asked.append((messages, kwargs))
        return self.answer


def ask(answer, lines, target="ja", source="zh-Hans", terms=None):
    provider = Provider(answer)
    body = dict(target=target, lines=[dict(id=f"c{index}", text=text, translate=wanted) for index, (text, wanted) in enumerate(lines)],
                language_policies=dict(source=dict(language=source), target=dict(language=target)), required_terms_by_id=terms or {})
    result = hymt.HyMTTranslator(provider).structured_complete([dict(role="system", content="x"), dict(role="user", content=json.dumps(body, ensure_ascii=False))], {}, temperature=0)
    return {row["id"]: row["translation"] for row in result["items"]}, provider.asked[0]


def test_each_numbered_answer_goes_to_its_own_caption():
    rows, (messages, kwargs) = ask("[2] 二\n[1] 一\n【3】：三\n接着的一行", [("前文", False), ("第一句", True), ("第二句", True), ("后文", False), ("第三句", True)], terms={"c1": [dict(source="第一", target="いち")]})
    assert rows == {"c1": "一", "c2": "二", "c4": "三 接着的一行"}
    sent = messages[0]["content"]
    assert len(messages) == 1 and "前文" not in sent and "后文" not in sent and "[1] 第一句\n[2] 第二句\n[3] 第三句" in sent and "第一 翻译成 いち" in sent and "日语" in sent
    assert kwargs["enable_thinking"] is False and kwargs["temperature"] == .7                      # 這個模型要照它自己的說明用，不能沿用聊天模型的設定


@pytest.mark.parametrize("answer, expected", [("[1] 一\n[1] 又一\n[2] 二", {"c1": "二"}), ("[1] 一", {"c0": "一"}), ("[0] 零\n[1] 一\n[3] 三", {"c0": "一"}), ("[1]\n[2] 二", {"c1": "二"}), ("我不翻", {}), ("", {}), (None, {})])
def test_an_answer_that_cannot_be_placed_is_left_out(answer, expected):
    assert ask(answer, [("甲", True), ("乙", True)])[0] == expected


@pytest.mark.parametrize("source, answer, expected", [("你好", "こんにちは。", "こんにちは"), ("你好。", "こんにちは。", "こんにちは。"), ("你好！", "こんにちは。", "こんにちは。"), ("你好…", "そう。", "そう。"), ("你好", "そう？", "そう？"), ("你好", "[1] そう", "そう")])
def test_one_caption_keeps_its_own_way_of_ending(source, answer, expected):
    rows, (messages, _) = ask(answer, [(source, True)])
    assert rows == {"c0": expected} and messages[0]["content"].endswith("\n\n" + source)


@pytest.mark.parametrize("code, chinese, english", [("zh-Hans", "简体中文", "Simplified Chinese"), ("zh-Hant", "繁体中文", "Traditional Chinese"), ("en", "英语", "English"), ("ja", "日语", "Japanese"), ("ko", "韩语", "Korean"), ("es", "西班牙语", "Spanish"), ("de", "德语", "German"),
                                                    ("fr", "法语", "French"), ("pt", "葡萄牙语", "Portuguese"), ("pt-BR", "葡萄牙语", "Portuguese"), ("it", "意大利语", "Italian"), ("ru", "俄语", "Russian")])
def test_the_language_is_named_the_way_the_model_knows_it(code, chinese, english):
    assert chinese in hymt.build_prompt(["x"], code) and f"into {english}." in hymt.build_prompt(["x"], code, chinese=False)
    asked = ask("x", [("x", True)], target=code, source="en")[1][0][0]["content"]
    assert (chinese in asked) is code.startswith("zh") and (english in asked) is not code.startswith("zh")


# --- 時間紀錄 ---------------------------------------------------------------

def cue(start, end, text="字", **more):
    return SimpleNamespace(start=start, end=end, text=text, **more)


def test_the_record_says_which_lines_each_step_moved_and_why(tmp_path):
    ledger = TimingLedger()
    ledger.checkpoint("剛排好", [cue(0, 1.2, "一"), cue(1.5, 2.0004, "二"), cue(3, 4, "三")], reason="開始")
    ledger.checkpoint("貼到停頓", [cue(0, 1.2, "一"), cue(1.4, 2.0, "二"), cue(3, 4.1, "三")], reason="停頓", receipts=[dict(id=2)])
    ledger.checkpoint("合併", [cue(0, 2, "一二")])
    word = dict(text="一二", segments=[dict(start_ms=100, end_ms=900, start_basis="model", end_basis="x"), dict(start_ms=900, end_ms=1800, start_basis="y", end_basis="model")], boundaries=[dict(pos=0, grade="A"), dict(pos=1, grade="C"), dict(pos=2, grade="B")])
    ledger.acoustic([cue(9, 10), cue(0, 2, "一二", forced_alignment=word)])
    path = ledger.save(tmp_path / "還沒有的夾" / "timing-evidence", job_id="0123456789", model="m")
    saved = json.loads(gzip.decompress(open(path, "rb").read()))
    first, second, third, last = saved["stages"]
    assert saved["job_id"] == "0123456789" and saved["model"] == "m" and first == dict(stage="剛排好", reason="開始", cues=3, snapshot=[[1, 0, 1200, "一"], [2, 1500, 2000, "二"], [3, 3000, 4000, "三"]])
    assert second == dict(stage="貼到停頓", reason="停頓", cues=3, changed=2, receipts=[dict(id=2)], changes=[dict(cue=2, text="二", before=[1500, 2000], after=[1400, 2000]), dict(cue=3, text="三", before=[3000, 4000], after=[3000, 4100])])
    assert third["snapshot"] == [[1, 0, 2000, "一二"]] and "changes" not in third
    assert last["rows"] == [dict(cue=2, display=[0, 2000], acoustic=[100, 1800], basis=["model", "model"], grades=["A", "B"])]
    assert TimingLedger().save(tmp_path) is None and ledger.save("") is None


def test_a_record_that_cannot_be_written_does_not_stop_recognition(tmp_path, monkeypatch):
    ledger = TimingLedger()
    ledger.checkpoint("一", [cue(0, 1)])

    def full(*_):
        raise OSError(28, "磁碟滿了")
    monkeypatch.setattr("twobyteasr.recognition.timing_ledger.os.replace", full)
    assert ledger.save(tmp_path / "夾") is None and list((tmp_path / "夾").iterdir()) == []


@pytest.mark.xfail(os.name != "nt", strict=True, raises=NotADirectoryError, reason="產品缺陷：紀錄的夾子位置被一個檔案占住時，收拾暫存檔那一步自己又出錯，錯誤傳到外面（Windows 不會）")
def test_a_record_whose_folder_is_taken_by_a_file_does_not_stop_recognition(tmp_path):
    ledger = TimingLedger()
    ledger.checkpoint("一", [cue(0, 1)])
    (tmp_path / "檔").write_text("x")
    assert ledger.save(tmp_path / "檔") is None


# --- 反覆跳轉 ---------------------------------------------------------------

def test_jumping_to_the_same_spot_again_and_again_stops():
    now = [0.]
    breaker = SeekLoopBreaker(window_s=.5, limit=3, tolerance_ms=40, clock=lambda: now[0])
    assert [breaker.allow(1000), breaker.allow(1040), breaker.allow(1020), breaker.allow(1001)] == [True, True, False, False] and breaker.tripped == 2
    assert breaker.allow(5000) and breaker.allow(1061)                                               # 使用者跳去別處不受影響；1061 只離其中一次夠近
    now[0] = .5
    assert not breaker.allow(1000)                                                                   # 剛好半秒還算
    now[0] = .501
    assert breaker.allow(1000) and breaker.allow(1000) and not breaker.allow(1000)
    breaker.reset()
    assert breaker.allow(1000)


# --- 單一片段音量 -----------------------------------------------------------

def sound(name, start, video="", gain=0.):
    return AudioClip(id=name, asset_id="a", timeline_in_ms=start, timeline_out_ms=start + 1000, source_in_ms=0, source_out_ms=1000, linked_video_clip_id=video, gain_db=gain)


def test_the_sounds_of_the_chosen_clips_come_in_time_order():
    project = SimpleNamespace(audio_tracks=[AudioTrack("A2", "二", clips=[sound("晚", 5000, "v2", -3), sound("早", 0, "v1")]), AudioTrack("A1", "一", clips=[sound("同時", 0, "v1", 2), sound("中", 2000), sound("沒選", 100)])])
    names = lambda *args, **more: [(row.track_id, row.clip_id, row.gain_db, row.start_ms, row.end_ms) for row in chosen_sounds(project, *args, **more)]
    assert names(["v1", "v2"], ["中"]) == [("A1", "同時", 2., 0, 1000), ("A2", "早", 0., 0, 1000), ("A1", "中", 0., 2000, 3000), ("A2", "晚", -3., 5000, 6000)]
    assert [row[1] for row in names(["v1"], lane_id="A2")] == ["早"] and [row[1] for row in names(["v1"], lane_id="別的")] == ["同時", "早"] and names() == [] and names([""]) == []


def test_a_clip_that_is_gone_cannot_be_changed():
    project = SimpleNamespace(audio_tracks=[AudioTrack("A1", "一", clips=[sound("甲", 0)])], video_tracks=[], av_track_groups=[], studio_state={})
    with pytest.raises(ValueError, match="不在"):
        clip_gains_command(project, {("A1", "甲"): 3, ("A1", "乙"): 3})


# --- 某一刻的畫面 -----------------------------------------------------------

class Prepared:
    def __init__(self, optimized=None):
        self.asked, self.optimized, self.errors = [], optimized or {}, {"/x/c.flv": "壞檔"}

    def prepare_timeline_source(self, source, **_):
        self.asked.append(source)
        return dict(path=source.replace("/x/", "/p/") if not source.endswith(".flv") else source)

    def wait_optimized(self, path, cancelled=None):
        return self.optimized.get(path, path)


def graph():
    def clip(name, asset, start, end, **more):
        return dict(id=name, asset_id=asset, timeline_in_ms=start, timeline_out_ms=end, source_in_ms=0, source_out_ms=end - start, enabled=True, **more)
    return dict(media_pool=[dict(asset_id=key, canonical_source=f"/x/{key}.{kind}", video_metadata=dict(has_video=key != "s")) for key, kind in (("a", "mp4"), ("b", "mp4"), ("c", "flv"), ("s", "wav"))],
                video_tracks=[dict(id="V1", enabled=True, clips=[clip("一", "a", 0, 1000), clip("二", "b", 1000, 2000), clip("關", "c", 0, 2000) | dict(enabled=False)]), dict(id="V2", enabled=False, clips=[clip("藏", "c", 0, 2000)]), dict(id="V3", enabled=True, clips=[clip("聲", "s", 0, 2000)])],
                audio_mix=[dict(source_path="/x/c.flv", timeline_in_ms=0, timeline_out_ms=2000)])


@pytest.mark.parametrize("at, clip, source", [(0, "一", "/x/a.mp4"), (999, "一", "/x/a.mp4"), (1000, "二", "/x/b.mp4"), (1999, "二", "/x/b.mp4"), (2000, None, None)])
def test_one_moment_needs_only_what_is_seen_then(at, clip, source):
    cache, given = Prepared(), graph()
    ready = resolve_frame_graph(given, at, "ffmpeg", cache=cache)
    assert [row["id"] for track in ready["video_tracks"] for row in track["clips"]] == ([clip] if clip else []) and cache.asked == ([source] if source else []) and ready["audio_mix"] == [] and given == graph()
    if clip:
        used = next(asset for asset in ready["media_pool"] if asset["original_source_path" if "original_source_path" in asset else "asset_id"] == source)
        assert used["canonical_source"] == source.replace("/x/", "/p/")


def test_a_whole_film_prepares_each_source_once_and_never_the_hidden_ones():
    cache = Prepared()
    ready = resolve_video_graph(graph(), "ffmpeg", cache=cache)
    assert sorted(cache.asked) == ["/x/a.mp4", "/x/b.mp4", "/x/c.flv", "/x/s.wav"] and ready["media_time_contract"] == TIME_CONTRACT and resolve_video_graph(ready, "ffmpeg", cache=cache) is ready and len(cache.asked) == 4
    assert {asset["asset_id"]: asset["canonical_source"] for asset in ready["media_pool"]} == dict(a="/p/a.mp4", b="/p/b.mp4", c="/x/c.flv", s="/p/s.wav")


def test_a_recording_that_cannot_be_searched_is_replaced_or_refused():
    given = graph()
    given["video_tracks"][1]["enabled"] = True
    ready = resolve_video_graph(given, "ffmpeg", cache=Prepared({"/x/c.flv": "/fast/c.mkv"}), seekable=True)
    assert next(asset for asset in ready["media_pool"] if asset["asset_id"] == "c")["canonical_source"] == "/fast/c.mkv" and ready["audio_mix"][0]["source_path"] == "/fast/c.mkv"
    with pytest.raises(RuntimeError, match="壞檔"):
        resolve_video_graph(given, "ffmpeg", cache=Prepared(), seekable=True)
    with pytest.raises(InterruptedError):
        resolve_video_graph(given, "ffmpeg", cache=Prepared({"/x/c.flv": "/fast/c.mkv"}), seekable=True, cancelled=lambda: True)


def test_a_range_keeps_only_what_is_inside_it():
    given = graph()
    names = lambda *args: [row["id"] for track in export_range_graph(given, *args)["video_tracks"] for row in track["clips"]]
    assert names(0, 1) == ["一", "聲"] and names(1, 1) == ["二", "聲"] and names(.999, .001) == ["一", "聲"] and names(.5) == ["一", "二", "聲"] and names(2, 1) == [] and export_range_graph(given, 2, 1)["audio_mix"] == [] and given == graph()
