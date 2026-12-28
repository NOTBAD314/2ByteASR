"""移動、付費請求與重試：只動到該動的那一段，送出前先看有沒有取消，剩下的說明要對得上現在的樣子。"""
import copy
from types import SimpleNamespace

import numpy as np
import pytest

from tests.test_a_lock_holds_at_every_other_way_in import linked_lane, project, second_track, song_lane  # noqa: F401  (fixture)
from tests.test_native_asr_backends import FILETRANS, Response, Storage
from tests.test_studio_av_placement import app  # noqa: F401  (fixture)
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.providers import cloud_asr_jobs as jobs
from twobyteasr.providers.cloud_asr_jobs import ASRProtocolError
from twobyteasr.recognition.service import CancelledError


def rows(track):
    return [(clip.timeline_in_ms, clip.timeline_out_ms, clip.source_in_ms, clip.source_out_ms) for clip in track.clips]


# ---- 時間軸 ----------------------------------------------------------------------------------------------

def test_cutting_the_first_of_two_sounds_keeps_the_lane_in_order(project):  # noqa: F811
    from twobyteasr.timeline.studio_clip_edit import split_audio_command
    lane = song_lane(project)
    first = lane.clips[0]
    later = copy.deepcopy(first)
    length = first.timeline_out_ms - first.timeline_in_ms
    later.id, later.timeline_in_ms, later.timeline_out_ms = "later", first.timeline_out_ms + 500, first.timeline_out_ms + 500 + length
    lane.clips.append(later)
    a, b, at = first.timeline_in_ms, first.timeline_out_ms, first.timeline_in_ms + 1000
    split_audio_command(project, lane.id, first.id, at).redo()
    now = song_lane(project)
    assert [row[:2] for row in rows(now)] == [(a, at), (at, b), (later.timeline_in_ms, later.timeline_out_ms)] and now.clips[2].id == "later"


@pytest.mark.parametrize("locked, moved", [((), -1000), (("S2",), -2000)], ids=["nothing locked", "the first line is locked"])
def test_moving_back_stops_at_the_first_part_that_can_move(project, locked, moved):  # noqa: F811
    """一起往前拖：最前面那一段碰到開頭就停。鎖住的字幕本來就不動，不能因為它在最前面就擋住別人。"""
    from twobyteasr.timeline.studio_selection import ClipSelection, move_selection_command
    project.cues[:] = [StudioCue("one", 1000, 1800, "第一句", "S2"), StudioCue("two", 2000, 2900, "第二句", "S1")]
    picture = second_track(project).clips[0]
    length = picture.timeline_out_ms - picture.timeline_in_ms
    picture.timeline_in_ms, picture.timeline_out_ms = 9000, 9000 + length
    move_selection_command(project, ClipSelection(video_ids={picture.id}, cue_ids={"one", "two"}), -5000, locked_speakers=locked).redo()
    now = {cue.id: cue.start_ms for cue in project.cues}
    assert now == ({"one": 0, "two": 1000} if not locked else {"one": 1000, "two": 0})
    assert second_track(project).clips[0].timeline_in_ms == 9000 + moved


def test_a_locked_sound_lane_stays_when_a_selection_moves(project):  # noqa: F811
    from twobyteasr.timeline.studio_selection import ClipSelection, move_selection_command
    lane, picture = song_lane(project), second_track(project).clips[0]
    lane.locked, before = True, rows(lane)
    at = picture.timeline_in_ms
    move_selection_command(project, ClipSelection(video_ids={picture.id}, audio_ids={lane.clips[0].id}), 700).redo()
    assert rows(song_lane(project)) == before and second_track(project).clips[0].timeline_in_ms == at + 700


def test_the_measured_start_of_a_moved_word_counts_only_inside_the_line():
    """字幕整句移動後，字的起點跟著走；落在這一句外面的不能拿來當切點。"""
    from twobyteasr.timeline.link_timing import cue_start_anchors
    cue = StudioCue("c", 5000, 7000, "甲乙丙丁")
    made = SubtitleProject(StudioMedia("", duration_ms=20_000), cues=[cue])
    anchors = [dict(char_start=number, char_end=number + 1, text=letter, start_ms=start, end_ms=start + 100) for number, (letter, start) in enumerate(zip("甲乙丙丁", (900, 1000, 2900, 3000)))]
    made.studio_state["caption_timeline"] = {"instances": {"c": dict(anchor_base_text="甲乙丙丁", anchor_base_interval=[1000, 3000], segment_anchors=anchors)}}
    assert [(row["text"], row["start_ms"], row["end_ms"]) for row in cue_start_anchors(made, cue)] == [("乙", 5000, 5100), ("丙", 6900, 7000)]


@pytest.mark.parametrize("peak, shown", [(100_000, (80_000, 140_000)), (5000, (0, 45_000)), (590_000, (570_000, 600_000)), (None, (0, 600_000)), ("5000", (0, 600_000))])
def test_a_busy_chat_shows_the_minute_around_its_peak(peak, shown):
    from twobyteasr.timeline.studio_edit_sequence import HighlightCandidate
    found = HighlightCandidate("h", "片段", 90_000, 95_000, range_status="unconfirmed")
    found.context_in_ms, found.context_out_ms, found.danmaku_signal = 0, 600_000, dict(peak_in_ms=peak)
    assert found.view_range == shown


def test_a_cut_says_where_the_word_before_it_ended():
    from twobyteasr.timeline.studio_timing import describe_split
    word = lambda start, a, b: SimpleNamespace(start_ms=a, end_ms=b, char_start=start, char_end=start + 1, text="")
    words = (word(0, 0, 400), word(1, 500, 900), word(2, 1500, 1900))
    cut = describe_split(StudioCue("c", 0, 2000, "甲乙丙"), 1200, alignment=(words, "measured_words"))
    assert (cut.left_text, cut.right_text, cut.left_word_end_ms, cut.right_word_start_ms, cut.split_ms) == ("甲乙", "丙", 900, 1500, 1200)


def test_only_one_side_is_visible_at_the_very_middle_of_a_flash():
    from twobyteasr.timeline.studio_transitions import _look_sample
    for look in (dict(id="flash", intensity=1.), dict(id="glitch", intensity=1.)):
        for u in (0., .49, .5, .51, 1.):
            shown = [_look_sample(look, role, u, "t", 40)["opacity"] for role in ("out", "in")]
            assert shown == ([1., 0.] if u < .5 else [0., 1.])


def test_removing_the_main_track_passes_the_lock_of_the_next_one_on(project):  # noqa: F811
    from twobyteasr.timeline.studio_edit_sequence import sequence_of
    from twobyteasr.timeline.studio_media_pool import primary_video_track_id
    from twobyteasr.timeline.studio_track_delete import DeleteTrackCommand
    for locked in (True, False):
        made = copy.deepcopy(project)
        heir = second_track(made)
        heir.locked = locked
        DeleteTrackCommand(made, "video", made.video_tracks[0].id).redo()
        assert primary_video_track_id(made) == heir.id and sequence_of(made).video_track_locked is locked


# ---- 雲端辨識 --------------------------------------------------------------------------------------------

def test_a_part_cancelled_just_before_sending_is_not_paid_for(tmp_path, monkeypatch):
    """準備好要送出時才按取消：不能送，也不能留下「已送出、結果不明」的記號。"""
    from twobyteasr.providers import qwen31_asr
    stop, sent = [], []

    def flash(_audio, endpoint, check):
        stop.append(1)                                      # 壓縮音訊的這段時間裡按了取消
        endpoint["_before_chunk_post"]()
        sent.append(1)
        return {"text": "你好", "segments": [{"start": 0., "end": 1., "text": "你好"}], "words": []}

    def check():
        if stop:
            raise CancelledError()
    monkeypatch.setattr(qwen31_asr, "flash", flash)
    endpoint = dict(model=jobs.FLASH, provider="qwen31_flash", url="https://dashscope.aliyuncs.com/x", api_key="k", speaker_source="single")
    with pytest.raises(CancelledError):
        jobs.transcribe_chunks(np.zeros(32000, dtype="float32"), endpoint, tmp_path, check=check)
    assert not sent and not list(tmp_path.rglob("*.pending"))
    stop.clear()
    monkeypatch.setattr(qwen31_asr, "flash", lambda _audio, endpoint, check: (endpoint["_before_chunk_post"](), sent.append(1), {"text": "你好", "segments": [{"start": 0., "end": 1., "text": "你好"}], "words": []})[2])
    assert jobs.transcribe_chunks(np.zeros(32000, dtype="float32"), endpoint, tmp_path, check=check) and sent == [1]


REGION = dict(model=FILETRANS, protocol="dashscope_filetrans", provider="qwen31_filetrans", url="https://dashscope.aliyuncs.com/api/v1/services/audio/asr/transcription", api_key="test")


class Cloud:
    def __init__(self, status):
        self.status, self.posted = status, 0

    def post(self, *_arguments, **_options):
        self.posted += 1
        return Response(dict(output=dict(task_id="x")))

    def get(self, *_arguments, **_options):
        return Response(dict(output=self.status))


@pytest.mark.parametrize("length", [0, 1])
def test_an_empty_sound_is_never_sent(tmp_path, length):
    cloud = Cloud(dict(task_status="FAILED"))
    with pytest.raises(ASRProtocolError) as refused:
        jobs.filetrans(np.zeros(length), REGION, tmp_path, Storage(), client=cloud, sleep=lambda _seconds: None)
    assert (refused.value.category == "input_limit" and not cloud.posted) if not length else cloud.posted == 1


@pytest.mark.parametrize("detail", [dict(message="audio format unsupported"), dict(code="InvalidFile.Format"), dict(code="InvalidFile.Format", message="audio format unsupported")])
def test_a_failed_task_passes_on_whatever_reason_it_gave(tmp_path, detail):
    with pytest.raises(ASRProtocolError) as failed:
        jobs.filetrans(np.zeros(32000), REGION, tmp_path, Storage(), client=Cloud(dict(task_status="FAILED", **detail)), sleep=lambda _seconds: None)
    assert failed.value.category == "remote_terminal" and getattr(failed.value, "problem", None) is not None and "远端识别任务失败" in str(failed.value)


@pytest.mark.parametrize("url", ["", "https://relay.example.com/v1"])
def test_a_word_list_is_not_checked_at_an_unknown_address(tmp_path, url):
    cloud = Cloud({})
    with pytest.raises(ASRProtocolError) as refused:
        jobs.verify_compiled_vocabulary(dict(url=url, model="m", vocabulary_id="v"), {}, cloud, {}, tmp_path)
    assert refused.value.category == "vocabulary_model_mismatch" and not cloud.posted


# ---- 重試時送出的文字 ------------------------------------------------------------------------------------

@pytest.mark.parametrize("language, texts, sent", [
    ("en", ["we are", "going home"], "we are going home"), ("zh", ["我們要", "回家了"], "我們要回家了"),
    ("en", ["", "going home"], "going home"), ("en", ["we are", ""], "we are"), ("", ["we are all", "going home now"], "we are all going home now")])
def test_lines_retried_together_are_joined_the_way_the_language_is_written(language, texts, sent):
    from twobyteasr.recognition.processing_recovery import capture_unit
    made = SubtitleProject(StudioMedia("", duration_ms=9000), cues=[StudioCue(f"c{number}", number * 1000, number * 1000 + 900, text) for number, text in enumerate(texts)])
    if language:
        made.generation_metadata["language"] = {"code": language}
    taken = capture_unit(made, dict(capture_by_id=True, cue_ids=["c0", "c1"]))
    assert taken["text"] == sent
    assert all(sent[row["offset"]:row["offset"] + len(row["text"])] == row["text"] for row in taken["cues" if "cues" in taken else "parts"])


@pytest.mark.parametrize("failed, listed", [(0, False), (3, True), (None, False)])
def test_an_old_report_without_the_failed_lines_says_to_choose_them(failed, listed):
    from twobyteasr.recognition.processing_recovery import recover_units
    made = SubtitleProject(StudioMedia("", duration_ms=9000), cues=[StudioCue("a", 0, 900, "一句")])
    report = dict(job_id="j", events=[dict(event="subtitle_translation", failed=9), dict(event="subtitle_translation", failed=failed)])
    units = [unit for unit in recover_units(made, report) if unit["stage"] == "translation"]
    assert [unit["cue_ids"] for unit in units] == ([[]] if listed else [])


# ---- 字幕顯示時間 ----------------------------------------------------------------------------------------

def test_a_line_without_words_is_left_as_it_is():
    from twobyteasr.recognition.transcript_data import SubtitleCue
    from twobyteasr.subtitle_rules.timing import bridge_short_display_gaps, repair_overlong_cues_from_source
    dots = SubtitleCue(1, 1., 16., "……", speaker="S00")
    assert [(row.start, row.end, row.text) for row in repair_overlong_cues_from_source([dots], [])] == [(1., 16., "……")]
    long, short = SubtitleCue(1, 0., 5., "長的一句", speaker="A"), SubtitleCue(2, 1., 1.8, "短句", speaker="B")
    after = SubtitleCue(3, 2., 3., "接著說", speaker="B")
    bridge_short_display_gaps([after, long, short], 9., 30)
    assert (short.end, long.end, after.start, after.end) == (2., 5., 2., 3.)
