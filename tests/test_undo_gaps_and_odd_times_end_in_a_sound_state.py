"""復原、空隙、壞掉的時間、停用的軌道：處理完之後的狀態必須是正常的、說得通的。"""
import copy
import math
import threading
from types import SimpleNamespace

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtTest import QTest

import subtitle_core  # noqa: F401  產品的載入順序：先它，再其他模組
from tests.test_background_export_queue import _job
from tests.test_frame_hold_20261216 import needs_ffmpeg
from tests.test_locks_hold_for_every_edit import app, linked_lane, project, second_track  # noqa: F401  (fixture)
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.timeline import studio_commands as commands


def film(count=4, **more):
    p = SubtitleProject(StudioMedia("a.mp4", duration_ms=60_000), cues=[StudioCue(f"c{n}", n * 1000, n * 1000 + 900, f"第{n}句") for n in range(count)], **more)
    p.validate()
    return p


# ---- 字幕命令 ----------------------------------------------------------------------------------------------------

def test_undoing_an_adopted_suggestion_brings_back_what_was_marked():
    """採用審核候選會把那句標成「完成」；復原後要回到原本的標記，原本沒有標記的也不留。"""
    p, stack = film(), QUndoStack()
    p.studio_state["cue_statuses"], p.studio_state["review_confirmations"] = {"c0": "doubt"}, {"c0": "昨天", "c3": "別句"}
    before = copy.deepcopy({key: p.studio_state[key] for key in ("cue_statuses", "review_confirmations")})
    shown = lambda: ({key: p.studio_state[key] for key in before}, [cue.text for cue in p.cues[:2]])
    for name in ("c0", "c1"):
        stack.push(commands.AdoptReviewCandidateCommand(p, name, "改好的", "今天"))
    assert shown() == ({"cue_statuses": {"c0": "done", "c1": "done"}, "review_confirmations": {"c0": "今天", "c1": "今天", "c3": "別句"}}, ["改好的", "改好的"])
    stack.setIndex(0)
    assert shown() == (before, ["第0句", "第1句"])


def test_a_shift_that_leaves_nothing_on_screen_is_refused():
    p = film()
    before = [(cue.start_ms, cue.end_ms) for cue in p.cues]
    for wrong in (dict(cue_ids=["c0"], offset_ms=-900), dict(cue_ids=["c3"], offset_ms=60_000), dict(cue_ids=["沒有"], offset_ms=10)):
        with pytest.raises(ValueError):
            commands.set_cues_timing_offset_command(p, **wrong)
    assert [(cue.start_ms, cue.end_ms) for cue in p.cues] == before
    commands.set_cues_timing_offset_command(p, ["c0"], -899).redo()
    assert (p.cues[0].start_ms, p.cues[0].end_ms) == (0, 1)


def test_giving_lines_to_the_speaker_they_already_have_is_not_a_step():
    from twobyteasr.projects.studio_project import StudioSpeaker
    p = film(speakers=[StudioSpeaker("S00", "甲"), StudioSpeaker("S01", "乙")])
    with pytest.raises(ValueError):
        commands.AssignSpeakerCommand(p, ["c0", "c1"], "S00")
    p.cues[1].speaker_id = "S01"
    command = commands.AssignSpeakerCommand(p, ["c0", "c1", "c2"], "S01")
    assert " 2 cues " in command.text(), "只算真的有改的那幾句"
    command.redo()
    assert [cue.speaker_id for cue in p.cues] == ["S01", "S01", "S01", "S00"]


@pytest.mark.parametrize("kind", ["locked", "ripple off"])
@pytest.mark.parametrize("times, moves", [((11_000, 13_000), True), ((9_000, 11_000), True), ((8_000, 10_000), False)], ids=["after", "across its start", "before"])
def test_a_gap_is_not_closed_under_a_caption_that_must_stay(kind, times, moves):
    """空隙後面、或跨在空隙開頭的字幕不能動時，整個動作都不做；字幕在空隙之前就說完則沒關係。"""
    from twobyteasr.projects.studio_project import StudioSpeaker
    from twobyteasr.timeline.studio_clip_edit import clip_edit_command
    from twobyteasr.timeline.studio_media_pool import trim_video_clip_edges
    p = SubtitleProject(StudioMedia("a.mp4", duration_ms=40_000), speakers=[StudioSpeaker("S1", "甲")], cues=[StudioCue("c", *times, "一句", "S1")])
    p.validate()
    p.render_settings["_cue_domain"] = "timeline"
    lane = p.video_tracks[0]
    clip_edit_command(p, lane.id, "split", clip_id=lane.clips[0].id, time_ms=10_000).redo()
    lane = p.video_tracks[0]
    trim_video_clip_edges(p, lane.id, max(lane.clips, key=lambda clip: clip.timeline_in_ms).id, timeline_in_ms=20_000)
    for other in p.audio_tracks:
        other.clips = [clip for clip in other.clips if clip.timeline_in_ms < 10_000]
    if kind == "ripple off":
        p.studio_state["caption_ripple_disabled_speakers"] = ["S1"]
    more = dict(locked_speakers=("S1",)) if kind == "locked" else {}
    close = lambda: clip_edit_command(p, p.video_tracks[0].id, "gap", start=10_000, end=20_000, **more)
    if moves:
        with pytest.raises(ValueError, match="字幕轨"):
            close()
    else:
        close().redo()
        assert [clip.timeline_in_ms for clip in p.video_tracks[0].clips] == [0, 10_000] and (p.cues[0].start_ms, p.cues[0].end_ms) == times


# ---- 時間 --------------------------------------------------------------------------------------------------------

def test_a_line_with_a_broken_end_still_gets_a_real_one():
    """時間算壞（無限大、不是數字）而且沒有來源可查時，用還是好的那一頭。"""
    from twobyteasr.recognition.last_good_result import legal_times, repair_times
    from twobyteasr.recognition.transcript_data import SubtitleCue
    cues = [SubtitleCue(1, 3., math.nan, "結尾壞了"), SubtitleCue(2, math.nan, 5., "開頭壞了"), SubtitleCue(3, math.inf, math.inf, "都壞了"), SubtitleCue(4, 6., 7., "好的")]
    changed = repair_times(cues, 10., 25)
    assert [cue.cue_id for cue in changed] == [1, 2, 3] and all(legal_times(cue, 10.) for cue in cues)
    assert [(cue.start, pytest.approx(cue.end)) for cue in cues] == [(3., 3.04), (0., 5.), (0., .04), (6., 7.)]


@pytest.mark.parametrize("at, seconds", [(1000, 1.), (2500, 8.), (3500, 8.5), (9000, 12.)])
def test_opening_at_a_removed_place_starts_at_the_next_piece_that_is_left(at, seconds):
    """存檔時播放頭停在剪掉的地方：重新開啟要載入接下來留著的那一段開頭。"""
    from twobyteasr.timeline.studio_edit_sequence import EditSequence, VideoSegment
    from twobyteasr.timeline.studio_sequence_mapper import restore_source_seconds
    sequence = EditSequence(segments=[VideoSegment("a", "x.mp4", 0, 2000, 0, 2000), VideoSegment("b", "x.mp4", 8000, 10_000, 3000, 5000), VideoSegment("c", "x.mp4", 12_000, 13_000, 9000, 10_000)])
    assert restore_source_seconds(sequence, at) == seconds


@pytest.mark.parametrize("texts, speakers, expected", [
    (("好", "我們走"), "AA", ["好我們走"]), (("我們走", "吧"), "AA", ["我們走吧"]), (("好", "我們走"), "AB", ["好", "我們走"])], ids=["first", "last", "another speaker"])
def test_one_lonely_character_joins_its_own_neighbour(texts, speakers, expected):
    from twobyteasr.recognition.transcript_data import SubtitleCue
    from twobyteasr.subtitle_rules.cue_cleanup import resolve_isolated_single_character_cues
    cues = [SubtitleCue(number + 1, number * 1., number + .9, text, speaker=speaker) for number, (text, speaker) in enumerate(zip(texts, speakers))]
    result = resolve_isolated_single_character_cues(cues)
    rows = result[0] if isinstance(result, tuple) else result
    assert [row.text for row in rows] == expected


def test_a_subtitle_file_cut_off_in_the_middle_is_noticed():
    from twobyteasr.exports.srt_codec import parse_srt
    whole = "1\n00:00:01,000 --> 00:00:02,000\n第一句\n\n2\n00:00:03,000 --> 00:00:04,000\n第二句\n"
    rows, errors = parse_srt(whole)
    assert [row.text for row in rows] == ["第一句", "第二句"] and errors == []
    assert parse_srt(whole[:-1])[1] and parse_srt(whole[:-1])[0], "最後少了換行：可能沒寫完，要說"


# ---- 畫面、聲音與匯出 --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("value", [-60.5, 24.5, math.nan, math.inf])
def test_a_project_volume_outside_the_limits_is_refused(value):
    from twobyteasr.playback.project_loudness import project_gain_command, project_gain_db
    p = film()
    with pytest.raises(ValueError):
        project_gain_command(p, value)
    for right in (-60., 24.):
        command = project_gain_command(p, right)
        command.redo()
        assert project_gain_db(p) == right
        command.undo()
        assert project_gain_db(p) == 0


def test_a_handed_over_export_is_still_listed_after_a_crash(tmp_path):
    """前景匯出交給佇列後程式當掉：重開時清單上要有這一項，不能像沒發生過。"""
    from twobyteasr.exports.studio_render_queue import RenderQueueStore, StudioRenderQueue
    path = tmp_path / "q.json"
    queue = StudioRenderQueue(tmp_path / "ffmpeg.exe", store=RenderQueueStore(path), runner=lambda *_args, **_more: None)
    handle = queue.adopt(_job(tmp_path, "front.mp4"), threading.Event())
    left = RenderQueueStore(path).load()
    assert [row.id for row in left] == [handle.id]
    handle.succeeded()
    queue.stop()


def test_a_window_that_was_closed_is_no_longer_told_about_exports(tmp_path):
    from twobyteasr.exports.studio_render_queue import RenderQueueStore, StudioRenderQueue
    queue = StudioRenderQueue(tmp_path / "ffmpeg.exe", store=RenderQueueStore(tmp_path / "q.json"), runner=lambda *_args, **_more: None)
    told = []
    closed, open_ = (lambda *_args: told.append("closed")), (lambda *_args: told.append("open"))
    queue.add_listener(closed)
    queue.add_listener(open_)
    queue.remove_listener(closed)
    queue.remove_listener(closed)
    told.clear()
    handle = queue.adopt(_job(tmp_path, "front.mp4"), threading.Event())
    handle.succeeded()
    queue.stop()
    assert "open" in told and "closed" not in told


def test_only_files_this_program_made_itself_are_swept_away(tmp_path):
    """清理過期暫存時，同一個資料夾裡別的東西做的檔案不能當成自己的。"""
    from twobyteasr.storage.storage_reclaim import known_derivative
    paths = SimpleNamespace(user_data_root=tmp_path / "data", cache_root=tmp_path / "cache")
    item = lambda path, producer="cache_shared_audio", category="audio": SimpleNamespace(path=str(path), producer=producer, category=category)
    ours = paths.cache_root / ("ab12" * 6) / "audio_16k.npy"
    assert known_derivative(paths, item(ours))
    assert not known_derivative(paths, item(ours, producer="someone_else")) and not known_derivative(paths, item(ours, category="model"))
    assert not known_derivative(paths, item(ours.with_name("歌曲.wav"))) and not known_derivative(paths, item(tmp_path / "別處" / ours.parent.name / ours.name))


# ---- 按下去之後的結果 --------------------------------------------------------------------------------------------

def test_deleting_the_picture_leaves_every_caption_where_it_was():
    """原片前面剪掉一段、字幕跟著提前之後，刪掉整條畫面軌：字幕要留在現在看到的位置，復原後也一樣。"""
    from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
    from twobyteasr.timeline.studio_edit_sequence import projected_cues
    from twobyteasr.timeline.studio_track_delete import DeleteTrackCommand
    p, stack = film(4), QUndoStack()
    p.video_tracks[0].locked = False
    stack.push(ripple_ranges_command(p, [(0, 1000)]))
    shown = lambda: [(cue.start_ms, cue.end_ms, cue.text) for cue in projected_cues(p)]
    before = shown()
    assert before == [(0, 900, "第1句"), (1000, 1900, "第2句"), (2000, 2900, "第3句")]
    command = DeleteTrackCommand(p, "video", p.video_tracks[0].id)
    command.redo()
    assert p.video_tracks == [] and shown() == before
    command.undo()
    assert len(p.video_tracks) == 1 and shown() == before


def test_joining_short_gaps_keeps_its_list_of_decisions_and_undo_takes_it_away():
    from twobyteasr.timeline.studio_commands import BridgeShortGapsCommand
    p, stack = film(3), QUndoStack()
    decisions = [dict(cue_id="c0", successor_id="c1", bridged=True, after=1000), dict(cue_id="c1", bridged=False, reason="locked")]
    stack.push(BridgeShortGapsCommand(p, {"c0": 1000}, audit=decisions))
    assert p.generation_metadata["display_handoff_audit"] == decisions and p.cues[0].end_ms == 1000
    second = [dict(cue_id="c1", successor_id="c2", bridged=True, after=2000)]
    stack.push(BridgeShortGapsCommand(p, {"c1": 2000}, audit=second))
    assert p.generation_metadata["display_handoff_audit"] == second
    stack.undo()
    assert p.generation_metadata["display_handoff_audit"] == decisions and p.cues[1].end_ms == 1900
    stack.undo()
    assert "display_handoff_audit" not in p.generation_metadata and p.cues[0].end_ms == 900


def test_tidying_up_empty_people_reports_success_and_comes_back():
    from twobyteasr.projects.range_speakers import register_range_speakers
    from twobyteasr.projects.studio_project import StudioSpeaker
    from twobyteasr.timeline.speaker_cleanup import CleanRangeSpeakersCommand
    p, stack = film(1, speakers=[StudioSpeaker("S00", "甲")]), QUndoStack()
    extra = StudioSpeaker("R01", "局部 1")
    p.speakers.append(extra)
    register_range_speakers(p, [extra])
    names = lambda: [speaker.id for speaker in p.speakers]
    command = CleanRangeSpeakersCommand(p)
    outcome = command.outcome
    stack.push(command)
    assert names() == ["S00"] and outcome["applied"] and not outcome["error"]
    stack.undo()
    assert names() == ["S00", "R01"]
    stack.redo()
    assert names() == ["S00"] and stack.count() == 1


@pytest.mark.parametrize("ranges", [[], [(500, 500)]])
def test_closing_up_nothing_is_refused(ranges):
    from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
    with pytest.raises(ValueError):
        ripple_ranges_command(film(), ranges)


def test_deleting_only_locked_captions_says_why_nothing_happens():
    from twobyteasr.timeline.studio_selection import ClipSelection, delete_selection_command
    p = film()
    with pytest.raises(ValueError, match="没有可删除"):
        delete_selection_command(p, ClipSelection(cue_ids={"c0", "c1"}), locked_speakers=("S00",))
    assert len(p.cues) == 4


def test_the_volume_board_says_how_many_tracks_it_will_change(project):  # noqa: F811
    from tests.test_a_lock_holds_at_every_other_way_in import Page
    from twobyteasr.timeline.track_gain_mixer import TrackGainMixer
    lane = linked_lane(project, second_track(project)).id
    first, second = [track.id for track in project.audio_tracks if not track.locked][:2]
    project.studio_state["audio_track_gain_db"] = {second: -4.}
    mixer = TrackGainMixer(Page(project), project, lane)
    mixer.timer.stop()
    shown = lambda: (mixer.changed_label.text(), mixer.apply_button.text(), [mixer.strips[key].spin.property("edited") for key in (first, second)])
    assert shown()[:2] == ("", "应用")
    mixer.strips[first].fader.setValue(-6.)
    assert shown() == ("改了 1 条轨道", "应用", [True, False])
    mixer.strips[second].fader.setValue(3.)
    assert shown() == ("改了 2 条轨道", "应用 2 条", [True, True])
    mixer.strips[first].fader.setValue(0.)
    assert shown() == ("改了 1 条轨道", "应用", [False, True])
    mixer.strips[second].fader.setValue(-4.)
    assert shown() == ("", "应用", [False, False]), "回到打開時的音量就不算改過"
    mixer.show()
    mixer.reject()
    for _ in range(100):                                        # 關閉有淡出動畫
        if not mixer.isVisible():
            break
        QTest.qWait(50)
    assert mixer.result() == 0 and not mixer.isVisible()


def test_a_second_text_change_waits_for_the_first_and_says_so():
    from twobyteasr.caption_style.bulk_transform_preparation import queue_command
    said, done = [], []
    page = SimpleNamespace(_bulk_transform_busy=True, _show_studio_hint=said.append)
    assert queue_command(page, ["c0"], "zh", {"scale_x": 2}, completed=done.append) is False
    assert len(said) == 1 and said[0] and done == []


def test_fast_play_without_a_picture_does_nothing(app):  # noqa: F811
    from PySide6.QtWidgets import QWidget
    from twobyteasr.timeline.timeline_markers import Shuttle
    page, errors = QWidget(), []
    page.project, page.video = None, SimpleNamespace(controller=None, set_paused=lambda _on: pytest.fail("沒有畫面可以播"))
    page._show_video_error = errors.append
    shuttle = Shuttle(page)
    assert shuttle.run(1) is False
    page.project = film()
    assert shuttle.run(1) is False and errors == []

    def broken(_on):
        raise RuntimeError("播放器沒有回應")

    page.video, page._apply_transport_rate = SimpleNamespace(controller=object(), set_paused=broken), lambda *_a, **_k: None
    assert shuttle.run(1) is False and errors == ["播放器沒有回應"]
    page.close()


# ---- 服務的回覆、詞條與匯出 --------------------------------------------------------------------------------------

@pytest.mark.parametrize("text, expected", [
    ("譯文如下：\n[1] 你好\n接著說\n[2] 再見", {1: "你好 接著說", 2: "再見"}),
    ("[1] 你好\n[1] 您好\n[2] 再見", {2: "再見"}),
    ("[1] 你好\n[5] 多的\n[2]", {1: "你好"})], ids=["with a heading", "number twice", "extra and empty"])
def test_a_numbered_reply_is_read_line_by_line(text, expected):
    from twobyteasr.subtitle_rules.hymt_translation import parse_lines
    assert parse_lines(text, 2) == expected


def test_the_same_word_found_twice_keeps_both_pages():
    """兩個網頁都查到同一個詞：合併成一條，兩個出處都要留著讓人核對。"""
    from twobyteasr.glossary.smart_glossary import GlossaryCandidate, dedupe_candidates
    first, second = (GlossaryCandidate(term="星見雅", category="角色", aliases=(alias,), source=source, source_url=url, confidence=sure, status=status)
                     for alias, source, url, sure, status in (("雅", "wiki", "https://a.example/1", .4, "candidate"), ("星见雅", "官网", "https://b.example/2", .9, "confirmed")))
    merged, = dedupe_candidates([first, second])
    assert merged.source_url.split("; ") == ["https://a.example/1", "https://b.example/2"]
    assert set(merged.aliases) == {"雅", "星见雅"} and merged.confidence == .9 and set(merged.source.split("/")) == {"wiki", "官网"}


def test_speakers_are_not_asked_for_on_a_recording_that_is_too_long(monkeypatch, tmp_path):
    """官方限制：這個模型分辨說話人最長 2 小時。超過時要在上傳（收費）之前就說。"""
    import numpy as np
    from dataclasses import replace
    from twobyteasr.providers import cloud_asr_jobs, qwen31_asr
    from twobyteasr.providers.cloud_asr_jobs import ASRProtocolError
    real = qwen31_asr.filetrans_spec
    monkeypatch.setattr(qwen31_asr, "filetrans_spec", lambda model: replace(real(model), diarization_max_hours=1 / 3600))
    sent = []
    storage = SimpleNamespace(**{name: lambda *_a, **_k: sent.append(name) for name in ("put", "upload", "delete")})
    client = SimpleNamespace(post=lambda *_a, **_k: sent.append("post"), get=lambda *_a, **_k: sent.append("get"))
    endpoint = dict(model=qwen31_asr.FILETRANS, protocol="dashscope_filetrans", provider="qwen31_filetrans", api_key="fake", speaker_source="filetrans",
                    url="https://dashscope.aliyuncs.com/api/v1/services/audio/asr/transcription")
    with pytest.raises(ASRProtocolError, match="说话人"):
        cloud_asr_jobs.filetrans(np.zeros(16_001), endpoint, tmp_path, storage, client=client, sleep=lambda _s: None)
    assert sent == []


def test_part_of_a_film_can_be_exported_when_a_channel_has_no_points():
    from twobyteasr.exports.effect_range import reduce_clip
    clip = {"playback_rate": 1, "transform": {"opacity": .5}, "effects": {"video_keyframes": {"opacity": [], "scale_x": [[0, 1], [1000, 2], [4000, 3]]}}}
    assert reduce_clip(clip, dict(timeline_in_ms=0, timeline_out_ms=5000, source_in_ms=0), 1000, 2000)
    assert clip["effects"]["video_keyframes"] == {"scale_x": [[1000, 2], [4000, 3]]} and clip["transform"] == {"opacity": .5}


@needs_ffmpeg
def test_a_replaced_sound_file_is_measured_again(tmp_path):
    """量過音量之後素材被換掉：不能沿用舊的結果，不然會套錯增益。"""
    from tests.test_freeze_frame_20261208 import FFMPEG, run_hidden_subprocess
    from twobyteasr.playback.project_loudness import analyze_baseline, freeze_baseline
    source = tmp_path / "tone.wav"

    def make(seconds):
        run_hidden_subprocess([str(FFMPEG), "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=frequency=997:sample_rate=48000:duration={seconds}", "-ac", "2", str(source)],
                              purpose="loudness test sound", check=True, timeout=30)

    make(4)
    p = SubtitleProject(StudioMedia(str(source), duration_ms=4000))
    p.validate()
    for asset in p.media_pool:
        asset.offline, asset.audio_metadata = False, {"has_audio": True, "sample_rate": 48_000, "channels": 2}
    key, _data = freeze_baseline(p, FFMPEG)
    assert freeze_baseline(p, FFMPEG)[0] == key
    make(5)
    changed, data = freeze_baseline(p, FFMPEG)
    assert changed != key
    with pytest.raises(InterruptedError):
        analyze_baseline(FFMPEG, data, cancelled=lambda: True)
    asked = []
    with pytest.raises(InterruptedError):
        analyze_baseline(FFMPEG, data, cancelled=lambda: asked.append(1) or len(asked) > 1)
