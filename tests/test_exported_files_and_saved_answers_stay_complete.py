"""匯出的檔案讀回來一句不少、時間不亂；匯出佇列重開後還在；存著的答案只給真的同一件事用。"""
import json
import sys
from types import SimpleNamespace

import pytest

import subtitle_core  # noqa: F401  載入順序
from tests.test_studio_render_queue import _job
from tests.test_work_resumes_without_reusing_the_wrong_part import Machine, part, place, run  # noqa: F401  (fixture)
from twobyteasr.exports.subtitle_formats_extra import Row, allot_tracks, compile_vtt, parse_bcc, parse_vtt, verify_rows
from twobyteasr.projects.studio_project import MediaAsset, StudioCue, StudioMedia, SubtitleProject


# ---- 字幕檔 ----------------------------------------------------------------------------------------------

def test_lines_that_overlap_get_their_own_track_whatever_order_they_come_in():
    rows = [Row(5000, 6000, "丁", "甲"), Row(0, 3000, "甲", "甲"), Row(3000, 4000, "丙", "甲"), Row(1000, 2000, "乙", "甲"), Row(0, 9000, "別人", "乙")]
    tracks = allot_tracks(rows)
    assert [(name, [row.text for row in lane]) for name, lane in tracks] == [("甲", ["甲", "丙", "丁"]), ("甲 2", ["乙"]), ("乙", ["別人"])]
    for _name, lane in tracks:
        assert all(left.end_ms <= right.start_ms for left, right in zip(lane, lane[1:]))
    long_first = allot_tracks([Row(0, 9000, "長的", "甲"), Row(100, 200, "短一", "甲"), Row(300, 400, "短二", "甲")])
    assert [[row.text for row in lane] for _name, lane in long_first] == [["長的"], ["短一", "短二"]]


def test_a_web_subtitle_reads_short_times_and_keeps_a_line_that_looks_like_a_time():
    assert parse_vtt("WEBVTT\n\n00:01.000 --> 00:02.500\n沒有小時\n\n01:00:00.000 --> 01:00:01.000\n一小時") == [Row(1000, 2500, "沒有小時"), Row(3_600_000, 3_601_000, "一小時")]
    odd = "他說\n00:00:05.000 --> 00:00:06.000"
    assert [(row.start_ms, row.end_ms) for row in parse_vtt(compile_vtt([StudioCue("a", 0, 900, odd)]))] == [(0, 900)]


def test_a_file_that_differs_says_where_and_what_was_expected():
    cues = [StudioCue("a", 0, 900, "第一句"), StudioCue("b", 1000, 1900, "第二句"), StudioCue("c", 2000, 2900, "第三句")]
    rows = [Row(cue.start_ms, cue.end_ms, cue.text) for cue in cues]
    content = compile_vtt(cues)
    assert verify_rows("vtt", content, rows) == (3, [], True)
    count, wrong, readable = verify_rows("vtt", content.replace("第二句", "改掉了"), rows)
    assert (count, readable, [(row["subtitle_number"], row["field"], row["actual"], row["expected"]) for row in wrong]) == (3, True, [(2, "text", "改掉了", "第二句")])
    count, wrong, _ = verify_rows("vtt", compile_vtt(cues[:1]), rows)
    assert count == 1 and [(row["subtitle_number"], row["field"]) for row in wrong] == [(2, "count")]
    assert verify_rows("bcc", json.dumps(dict(body="不是清單")), rows)[2] is False
    with pytest.raises(ValueError, match="BCC"):
        parse_bcc(json.dumps(dict(body={"from": 0})))


def test_the_frame_rate_of_the_cut_is_used_for_the_other_editors():
    from twobyteasr.exports.studio_subtitle_export import _project_fps
    made, film = SubtitleProject(StudioMedia("", duration_ms=9000)), MediaAsset("film", "film.mp4")
    assert _project_fps(made) == 30.0
    made.media_pool = [film]
    for value, expected in ((25, 25.0), ("59.94", 59.94), ("壞的", 30.0), (0, 30.0)):
        film.video_metadata["fps"] = value                                 # 匯入影片時量到的影格率放在這裡
        assert _project_fps(made) == expected


def test_lines_without_a_translation_are_counted_once_across_files():
    from twobyteasr.exports.studio_subtitle_export import missing_translation_count
    file = lambda *ids: SimpleNamespace(missing_translation_ids=ids)
    assert missing_translation_count(SimpleNamespace(layered=file("a", "b"), artifacts=[file("b", "c"), file(), SimpleNamespace()])) == 3
    assert missing_translation_count(SimpleNamespace(layered=None, artifacts=None)) == 0
    assert missing_translation_count(SimpleNamespace(layered=file("a", "b"), artifacts=[])) == 2


def test_shown_lines_come_in_the_order_they_are_said():
    from twobyteasr.exports.studio_subtitle_export import _display_text_cues
    made = SubtitleProject(StudioMedia("", duration_ms=9000), cues=[StudioCue("late", 5000, 5500, "第三句"), StudioCue("long", 0, 8000, "第一句"), StudioCue("short", 100, 900, "第二句")])
    made.generation_metadata["translations"] = {"late": dict(text="three"), "long": dict(text="one"), "short": dict(text="two")}
    for layer in ("translation", "bilingual"):
        assert [cue.id for cue in _display_text_cues(made, view=list(made.cues), layer=layer)] == ["long", "short", "late"]


# ---- 救援 ------------------------------------------------------------------------------------------------

def test_an_exported_list_out_of_order_is_rescued_in_order_with_its_full_length(tmp_path):
    from twobyteasr.exports.subtitle_rescue import read_rescue_input, rescue_subtitles
    rows = [dict(id="b", text="後一句", start_ms=5000, end_ms=6000), dict(id="a", text="前一句，很長", start_ms=0, end_ms=8000), dict(id="c", text="同時開始但先結束", start_ms=0, end_ms=700)]
    source = tmp_path / "字幕.json"
    source.write_text(json.dumps(dict(kind="2byteasr-subtitle-export", schema_version=1, cues=rows), ensure_ascii=False), "utf-8")
    assert read_rescue_input(source)[0].media.duration_ms == 8000
    text = next(rescue_subtitles(source, tmp_path / "出").glob("*_全部.srt")).read_text("utf-8-sig")
    assert [text.index(word) for word in ("同時開始但先結束", "前一句，很長", "後一句")] == sorted(text.index(row["text"]) for row in rows)


# ---- 匯出佇列 --------------------------------------------------------------------------------------------

def test_a_retried_export_is_still_waiting_after_a_restart(tmp_path, monkeypatch):
    from twobyteasr.exports.studio_render_queue import QueuedRenderJob, RenderQueueStore, StudioRenderQueue
    store = RenderQueueStore(tmp_path / "queue.json")
    store.save([QueuedRenderJob(_job(tmp_path, f"{name}.mp4"), id=name, status=status) for name, status in (("壞了", "Failed"), ("好了", "Completed"), ("停了", "Cancelled"))])
    queue = StudioRenderQueue("ffmpeg", store=store)
    monkeypatch.setattr(queue, "_ensure_worker_locked", lambda: None)   # 只看有沒有寫下來，不真的匯出
    told = []
    monkeypatch.setattr(queue, "_notify", lambda: told.append({job.id: job.status for job in store.load(recover=False)}))
    assert queue.retry("壞了") and told[-1]["壞了"] == "Queued", "畫面更新的時候，檔案裡已經是等待中"
    assert not queue.retry("好了") and len(told) == 1
    assert queue.remove("停了") and told[-1] == {"壞了": "Queued", "好了": told[-1]["好了"]} and len(told) == 2
    assert not queue.remove("壞了") and len(told) == 2


def test_a_queue_file_of_another_version_is_refused_and_left_alone(tmp_path):
    from twobyteasr.exports.studio_render_queue import QueuedRenderJob, RenderQueueStore
    store = RenderQueueStore(tmp_path / "queue.json")
    store.save([QueuedRenderJob(_job(tmp_path), status="Queued")])
    payload = json.loads(store.path.read_text("utf-8-sig"))
    payload["schema_version"] = 99
    store.path.write_text(json.dumps(payload), "utf-8")
    kept = store.path.read_bytes()
    with pytest.raises(RuntimeError, match="queue"):
        store.load()
    assert store.path.read_bytes() == kept


def test_a_sound_export_tells_how_far_it_is():
    from twobyteasr.exports.audio_delivery import run_audio_process
    told = []
    run_audio_process([sys.executable, "-c", "import time\nfor n in (1, 2, 3):\n print(f'out_time_ms={n}000000\\nspeed={n}x\\nprogress=continue', flush=True); time.sleep(.15)"],
                      progress=lambda row: told.append((row["out_time_ms"], row["speed"], row["duration_seconds"])), duration=3)
    assert told and told == sorted(told) and all(speed == f"{int(at) // 1_000_000}x" and total == "3" for at, speed, total in told)


# ---- 存著的答案 ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("change", [lambda rows: rows[:-1], lambda rows: rows + [dict(rows[0])], lambda rows: [dict(rows[0], id="別的"), *rows[1:]], lambda rows: []],
                         ids=["one missing", "one twice", "someone else's", "nothing"])
def test_an_answer_that_does_not_match_the_question_is_not_kept(place, change):  # noqa: F811
    jobs = [part(1, 1000, 2000), part(2, 3000, 4000, "明日は")]
    with pytest.raises(ValueError, match="缺失或重复"):
        run(jobs, Machine(change))
    good = Machine()
    result = run(jobs, good)
    assert good.asked == [["1", "2"]] and [row["text"] for row in result["results"]] == ["今日は", "明日は"]


def test_a_very_large_broken_answer_is_not_repaired():
    from twobyteasr.recognition.structured_failure import recover_terminal_closure
    schema = dict(type="object", properties=dict(text=dict(type="string")), required=["text"])
    value, receipt = recover_terminal_closure('{"text": "少了一個括號"', schema)
    assert value == dict(text="少了一個括號") and receipt["insertion"]["text"] == "}"
    with pytest.raises(ValueError, match="边界"):
        recover_terminal_closure('{"text": "' + "長" * 400_000 + '"', schema)
    with pytest.raises(ValueError, match="无法唯一"):
        recover_terminal_closure('{"text": "斷在字裡', schema)


def test_a_damaged_picture_packet_is_never_taken_for_a_clean_start():
    from twobyteasr.exports.smart_gop import _packet_idr
    start, other = b"\x65\x88", b"\x41\x9a"
    pack = lambda *parts: b"".join(len(row).to_bytes(4, "big") + row for row in parts)
    assert _packet_idr(pack(start), 4) and _packet_idr(pack(b"\x06", start), 4) and _packet_idr(pack(b"\x65"), 4)
    assert not _packet_idr(pack(other), 4) and not _packet_idr(b"", 4) and not _packet_idr(b"\0\0", 4)
    assert not _packet_idr(b"\0\0\0\0" + start, 4), "長度是 0"
    assert not _packet_idr(b"\0\0\0\x09" + start, 4), "說好的長度比實際多"


# ---- 只匯出一段時的效果 ----------------------------------------------------------------------------------

def test_an_effect_keeps_only_the_part_inside_the_exported_range():
    from twobyteasr.exports.effect_range import reduce_clip
    span = dict(timeline_in_ms=10_000, timeline_out_ms=20_000, source_in_ms=1000)
    fx = lambda name, start, end, **more: dict(type=name, start_ms=start, end_ms=end, **more)
    clip = dict(playback_rate=1.5, effects=dict(fxStack=[fx("跨進來", 0, 5000), fx("整段在前", 0, 2000), fx("整段在後", 9000, 9500), fx("關掉的", 0, 9000, enabled=False), dict(type="一直有")]))
    assert reduce_clip(clip, span, 12_000, 14_000) is True          # 素材 1000 + 2000×1.5 = 4000 到 7000
    assert [(row["type"], row.get("start_ms"), row.get("end_ms")) for row in clip["effects"]["fxStack"]] == [("跨進來", 4000.0, 5000.0), ("一直有", None, None)]
    json.dumps(clip)


@pytest.mark.parametrize("extra, kept", [({}, [[2000, 1], [4000, 2], [6000, 3], [8000, 4]]), (dict(video_keyframe_modifiers={"scale": "elastic"}), None), (dict(adjustmentTransform=dict(shutter_angle=180)), None)])
def test_movement_keeps_what_it_needs_from_outside_the_range(extra, kept):
    from twobyteasr.exports.effect_range import reduce_clip
    points = [[0, 0], [2000, 1], [4000, 2], [6000, 3], [8000, 4], [9000, 5]]
    clip = dict(effects=dict(video_keyframes=dict(scale=points, still=[[0, 7], [9000, 7]]), **extra))
    reduce_clip(clip, dict(timeline_in_ms=0, timeline_out_ms=10_000, source_in_ms=0), 3000, 7000)
    assert clip["effects"]["video_keyframes"]["scale"] == (points if kept is None else kept)
    if kept is not None:
        assert "still" not in clip["effects"]["video_keyframes"] and clip["transform"] == dict(still=7)


# ---- 給別的剪輯軟體 --------------------------------------------------------------------------------------

def test_a_plain_list_for_other_editors_is_in_spoken_order():
    from twobyteasr.exports.cut_interchange import to_srt
    made = SubtitleProject(StudioMedia("", duration_ms=9000), cues=[StudioCue("long", 0, 8000, "先開始"), StudioCue("b", 1000, 2000, "後開始先結束"), StudioCue("e", 2000, 3000, "  ")])
    assert to_srt(made) == "1\n00:00:00,000 --> 00:00:08,000\n先開始\n\n2\n00:00:01,000 --> 00:00:02,000\n後開始先結束\n\n"


def test_a_picture_moved_up_or_down_is_told_to_the_other_editor():
    from tests.test_other_editors_get_the_same_cut import STILLS, asset, read_xml
    from twobyteasr.exports import cut_interchange
    from twobyteasr.projects.studio_project import VideoClip, VideoTrack
    made = SubtitleProject(StudioMedia("D:/主片.mp4", duration_ms=9000, width=1280, height=720))
    made.media_pool = [asset("main", "主片.mp4", 9)]
    made.video_tracks = [VideoTrack("V1", name="主軌", clips=[VideoClip(name, "main", 0, 1000, at, at + 1000) for name, at in (("不動", 0), ("往下", 1000), ("放大", 2000))])]
    made.video_tracks[0].clips[1].transform.position_y = .502
    made.video_tracks[0].clips[2].transform.scale_x = 1.01
    clips = read_xml(cut_interchange.to_xmeml(made, 25, STILLS))[0].findall("media/video/track/clipitem")
    assert [clip.find("filter") is not None for clip in clips] == [False, True, True]
    assert clips[1].find("filter//vert").text == "0.0040"
