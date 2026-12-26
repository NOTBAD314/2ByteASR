"""已經付費送出的、使用者挑過或改過的、以及按過復原的：下一步都要記得，不能重來、混用或漏掉。"""
import copy
import json
from types import SimpleNamespace

import numpy as np
import pytest

import subtitle_core  # noqa: F401
from tests.test_a_failed_line_can_be_retried_again import answer, studio  # noqa: F401  (fixture)
from tests.test_frame_hold_20261216 import film, needs_ffmpeg  # noqa: F401  (fixture)
from tests.test_highlights_make_the_cut_they_promise import after_new_analysis, pick, simple
from tests.test_locks_hold_for_every_edit import project  # noqa: F401  (fixture)
from twobyteasr.projects.studio_project import (AudioClip, AudioTrack, MediaAsset, StudioCue, StudioMedia, SubtitleProject, VideoClip, VideoTrack)
from twobyteasr.recognition.transcript_data import SpeechSegment, SubtitleCue, WordUnit


@pytest.fixture(autouse=True)
def application():
    from PySide6.QtWidgets import QApplication
    yield QApplication.instance() or QApplication([])


# ---- 已經付費的雲端辨識 -----------------------------------------------------------------------------

@pytest.mark.parametrize("kept", ["task.json", "result.json"])
def test_a_cloud_job_already_sent_is_continued_not_paid_again(tmp_path, kept):
    """換了一個寫法不同、但送出去完全相同的設定：送出後還在排隊的，和已經有結果的，都要接著用。"""
    from twobyteasr.providers import cloud_asr_jobs as jobs
    sound = np.zeros(16_000, dtype=np.float32)
    first = dict(model="m", protocol="dashscope_filetrans", provider="一", url="https://example.com/a", api_key="k")
    second = dict(first, provider="二")
    old = jobs.job_root(sound, first, tmp_path)
    fresh = jobs.job_root(sound, second, tmp_path, same_request=[first])
    assert fresh != old, "還沒送出過就不用接續"
    (old / "request-1").mkdir()
    jobs.save(old / "request-1" / kept, dict(task_id="x"))
    assert jobs.job_root(sound, second, tmp_path, same_request=[first]) == old
    (fresh / "request-1").mkdir()
    jobs.save(fresh / "request-1" / kept, dict(task_id="y"))
    assert jobs.job_root(sound, second, tmp_path, same_request=[first]) == fresh, "自己已經送出的優先"


def test_a_sentence_without_length_does_not_throw_away_the_paid_result():
    from twobyteasr.providers import cloud_asr_jobs as jobs

    def result(begin, end):
        return dict(transcripts=[dict(sentences=[dict(begin_time=0, end_time=900, text="你好"), dict(begin_time=begin, end_time=end, text="啊")])])
    assert jobs.validate_filetrans_result(result(1000, 1000), 2.0) == dict(clipped=0, discarded=0)
    assert jobs.validate_filetrans_result(result(0, 0), 2.0) == dict(clipped=0, discarded=0)
    for begin, end in ((1000, 900), (-10, 900), (1000, 5000)):
        with pytest.raises(jobs.ASRProtocolError):
            jobs.validate_filetrans_result(result(begin, end), 2.0)


def test_measured_words_in_another_language_are_not_kept_for_this_job(tmp_path):
    from twobyteasr.recognition import alignment_checkpoints as kept
    job = dict(text="你好", language="Chinese", window_start_ms=0, window_end_ms=1000)
    row = dict(job, status="aligned", segments=[])
    for change in (dict(language="Japanese"), dict(text="您好"), dict(window_end_ms=900), dict(status="failed")):
        kept.save_worker_checkpoint(dict(identity=job, key=kept._digest(job), root=str(tmp_path)), dict(row, **change), {})
        assert not list(tmp_path.iterdir()), change
    kept.save_worker_checkpoint(dict(identity=job, key=kept._digest(job), root=str(tmp_path)), row, {})
    assert len(list(tmp_path.iterdir())) == 1


@pytest.mark.parametrize("status", ["completed", "completed_no_change", "proposals_pending", "applied", "removed"])
def test_a_finished_step_is_not_offered_for_retry_again(status):
    from twobyteasr.recognition.processing_recovery import KEY, failure_summary, recover_units
    p = SubtitleProject(StudioMedia("a.mp4", duration_ms=60_000), cues=[StudioCue("a", 1000, 2000, "第一句"), StudioCue("b", 3000, 4000, "第二句")], generation_metadata=dict(job_id="j"))
    p.validate()
    p.studio_state["ai_sentence_refine"] = dict(failed_cue_ids=["a"])
    report = dict(job_id="j")
    unit, = recover_units(p, report)
    assert unit["retryable"] and failure_summary(p, report)["failed_tasks"] == 1
    p.generation_metadata[KEY] = dict(units={unit["key"]: dict(unit, status=status)})
    assert failure_summary(p, report)["failed_tasks"] == 0


def test_a_retry_answer_is_refused_after_another_project_was_opened(studio):  # noqa: F811
    from twobyteasr.app.stage_retry_commit import commit_unit_result
    p = studio.session.project
    before, on_disk = copy.deepcopy(p.to_dict()), studio.project_path.read_bytes()
    unit = dict(key="grouping:1", stage="grouping", project_id="先前打開的工程", cue_ids=["a"], capture_by_id=True)
    with pytest.raises(ValueError, match="切换"):
        commit_unit_result(studio, {"job_id": "task-1"}, answer(p, unit, done=["a"], failed=[]))
    assert p.to_dict() == before and studio.project_path.read_bytes() == on_disk and not studio.session.undo_stack.count()


# ---- 名詞 ----------------------------------------------------------------------------------------

def test_longer_names_are_corrected_before_the_shorter_ones_inside_them():
    from twobyteasr.glossary.domain_terms import apply_global_domain_term_mappings
    rows = [SpeechSegment(1, 0, 2, "今州成外面有今州成主", 1.0, [], speaker="S01")]
    pairs = [dict({"from": "今州成", "to": "今州城"}, source_ids=[1], apply_all=True), dict({"from": "今州成主", "to": "今汐"}, source_ids=[1], apply_all=True)]
    for order in (pairs, pairs[::-1]):
        text = apply_global_domain_term_mappings(copy.deepcopy(rows), order)[0].text
        assert text == "今州城外面有今汐"


@pytest.mark.parametrize("line, term", [("千古洑流\t武器", "千古洑流"), ("千古洑流\t武器\t", "千古洑流"), ("千古洑流\t武器\t千古伏流", "千古洑流")])
def test_a_table_row_without_the_optional_column_is_still_read(line, term):
    from twobyteasr.glossary.smart_glossary import parse_ai_glossary_tsv
    row, = parse_ai_glossary_tsv(line)
    assert row.term == term and list(row.aliases) == (["千古伏流"] if "伏" in line else [])
    assert parse_ai_glossary_tsv("只有一欄") == []


def test_a_heading_of_eight_characters_still_names_its_group():
    from twobyteasr.glossary.glossary_words import read_words
    for heading, kind in (("五星角色名称列表", "角色"), ("五星角色的名称列表", "其他")):          # 八個字；九個字就當成句子
        found = {word.target: word.category for word in read_words(f"{heading}：\n千古洑流\n苍鳞千嶂").words}
        assert (found["千古洑流"], found["苍鳞千嶂"]) == (kind, kind)


# ---- 斷句位置 -------------------------------------------------------------------------------------

def test_a_cut_uses_word_times_only_when_the_words_are_found_once():
    """同一句話在這段裡說了兩次：不知道是哪一次，就不能拿第一次的時間來用。"""
    from twobyteasr.subtitle_rules.subtitle_fidelity import aligned_boundary_time

    def spoken(text):
        return SpeechSegment(1, 0.0, len(text) * .5, text, 1.0, [WordUnit(at * .5, at * .5 + .4, char, .9) for at, char in enumerate(text)], speaker="S01")

    def lines(start, end):
        rows = [SubtitleCue(1, start, start + 1, "快跑"), SubtitleCue(2, start + 1, end, "啊大家")]
        for row in rows:
            row.speaker = "S01"
        return rows
    once = spoken("好了快跑啊大家")
    assert aligned_boundary_time(*lines(1, 3.5), 2, [once], []) == pytest.approx(1.95)
    twice = spoken("快跑啊大家快跑啊大家")
    assert aligned_boundary_time(*lines(2.5, 5), 2, [twice], []) is None


def test_a_cut_inside_a_word_moves_to_the_nearest_space():
    from twobyteasr.timeline.studio_timing import word_safe_position
    text = "we really   should leave now"
    assert [word_safe_position(text, at) for at in (4, 8, 13, 26)] == [2, 9, 9, 24]
    assert [word_safe_position(text, at) for at in (9, 10, 12)] == [9, 10, 12], "切在空格旁邊就照原樣"
    assert word_safe_position("我們go now 走", 2) == 2, "中文字和英文字之間本來就能切"
    assert word_safe_position("我們走 now", 2) == 2 and word_safe_position("我們go走", 4) == 4 and word_safe_position("我們go走", 2) == 2
    assert word_safe_position("oneword", 3) == 3


def test_karaoke_marks_that_do_not_fit_are_pulled_in_without_crossing():
    from twobyteasr.subtitle_rules.karaoke_timing import MIN_UNIT_MS, _clean
    marks = _clean([0, 900, 980, 990, 1500], 1000)
    assert marks[0] == 0 and marks[-1] == 1000 and all(b - a >= MIN_UNIT_MS for a, b in zip(marks, marks[1:]))
    assert _clean([0, 300, 600, 1000], 1000) == [0, 300, 600, 1000]


def test_setting_a_key_twice_at_one_moment_keeps_only_the_last():
    from twobyteasr.caption_style.caption_keyframes import FIELDS, put
    name, curves = sorted(FIELDS)[0], {}
    for stamp, value in ((500, 1.0), (0, .5), (500, .25)):
        put(curves, name, stamp, value)
    assert [point[:2] for point in curves[name]] == [[0, .5], [500, .25]]
    kept = copy.deepcopy(curves)
    for bad in ((name, float("nan")), (name, float("inf")), ("沒有這一項", 1.0)):
        with pytest.raises(ValueError):
            put(curves, bad[0], 0, bad[1])
    assert curves == kept


# ---- 鎖定、重新連結素材 -------------------------------------------------------------------------

def two_films(rate=1.0):
    p = SubtitleProject(StudioMedia("a.mp4", duration_ms=20_000, width=640, height=360))
    p.media_pool = [MediaAsset(name, f"{name}.mp4", f"{name}.mp4", duration_ms=20_000, video_metadata=dict(has_video=True, width=640, height=360, fps=25)) for name in "ab"]
    p.video_tracks = [VideoTrack("V1", name="V1", clips=[VideoClip("一", "a", 0, 8000, 0, round(8000 / rate), playback_rate=rate), VideoClip("二", "b", 0, 8000, 20_000, 28_000)])]
    p.audio_tracks, p.av_track_groups = [], []
    return p


@pytest.mark.parametrize("rate", [1.0, 2.0, .5])
def test_a_shorter_replacement_only_shortens_its_own_clips(tmp_path, rate):
    from twobyteasr.timeline.studio_media_pool import relink_media_asset
    p = two_films(rate)
    relink_media_asset(p, "a", tmp_path / "short.mp4", identity=dict(fingerprint="n", duration_ms=5000, width=640, height=360, fps=25, has_video=True))
    first, second = p.video_tracks[0].clips
    assert (first.source_out_ms, first.timeline_out_ms - first.timeline_in_ms) == (5000, round(5000 / rate)), "速度不變，長度照速度換算"
    assert (second.source_in_ms, second.source_out_ms, second.timeline_in_ms, second.timeline_out_ms) == (0, 8000, 20_000, 28_000)


def test_a_clip_on_a_locked_track_is_not_trimmed_and_nothing_is_pasted_there():
    from twobyteasr.timeline.media_clipboard import capture, paste_command
    from twobyteasr.timeline.studio_media_pool import trim_video_clip
    from twobyteasr.timeline.studio_selection import ClipSelection
    p = two_films()
    p.video_tracks.append(VideoTrack("V2", name="V2", clips=[VideoClip("三", "b", 0, 1000, 0, 1000)], locked=True))
    p.validate()
    before = copy.deepcopy(p.video_tracks)
    with pytest.raises(ValueError):
        trim_video_clip(p, "V2", "三", source_in_ms=100, source_out_ms=900)
    data = capture(p, ClipSelection(video_ids={"二"}))
    with pytest.raises(ValueError, match="锁定"):
        paste_command(p, data, 40_000, target=("video", "V2")).redo()
    assert p.video_tracks == before


@pytest.mark.parametrize("kind", ["caption inside", "locked caption after", "caption before"])
def test_an_empty_stretch_is_closed_only_when_no_caption_would_be_lost(kind):
    from twobyteasr.timeline.studio_ripple_target import resolve
    p = two_films()
    span = {"caption inside": (12_000, 13_000), "locked caption after": (30_000, 31_000), "caption before": (1000, 2000)}[kind]
    p.cues = [StudioCue("句", *span, "一句", "S01")]
    p.render_settings["_cue_domain"] = "timeline"
    p.validate()
    if kind == "caption before":
        for locked in ((), ("S01",)):
            target = resolve(p, 15_000, False, locked_speakers=locked)
            assert (target.start, target.end, target.gap) == (15_000, 20_000, True)
            assert resolve(p, 15_000, True, locked_speakers=locked).start == 8000
        return
    locked = ("S01",) if kind.startswith("locked") else ()
    for point, before in ((9000, False), (15_000, True)):
        with pytest.raises(ValueError, match="字幕"):
            resolve(p, point, before, locked_speakers=locked)


# ---- 復原 ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("known", [False, True])
def test_undoing_an_adopted_suggestion_puts_the_review_mark_back(known):
    from twobyteasr.timeline.studio_commands import AdoptReviewCandidateCommand
    p = SubtitleProject(StudioMedia("a.mp4", duration_ms=60_000), cues=[StudioCue("a", 1000, 2000, "原句"), StudioCue("b", 3000, 4000, "別句")])
    p.validate()
    p.studio_state.update(cue_statuses={"b": "done", **({"a": "review"} if known else {})}, review_confirmations={"b": "昨天", **({"a": "上週"} if known else {})})
    before = copy.deepcopy(p.studio_state)
    command = AdoptReviewCandidateCommand(p, "a", "改好的句子", "今天")
    command.redo()
    assert p.cues[0].text == "改好的句子" and p.studio_state["cue_statuses"] == {"a": "done", "b": "done"} and p.studio_state["review_confirmations"]["a"] == "今天"
    command.undo()
    assert p.cues[0].text == "原句" and {key: p.studio_state[key] for key in ("cue_statuses", "review_confirmations")} == {key: before[key] for key in ("cue_statuses", "review_confirmations")}


def test_a_stretch_marked_as_silent_is_remembered_with_its_times_and_can_be_undone():
    from twobyteasr.recognition.speech_coverage import KEY
    from twobyteasr.timeline.speech_gap_commands import ConfirmNoSpeechCommand
    p = SubtitleProject(StudioMedia("a.mp4", duration_ms=60_000), generation_metadata={KEY: dict(identity="i", duration=60.0, gaps=[dict(id="g1", start=1.0, end=2.5), dict(id="g2", start=5.0, end=9.0)])})
    before = copy.deepcopy(p.generation_metadata[KEY])
    command = ConfirmNoSpeechCommand(p, ["g2"])
    command.redo()
    decided = p.generation_metadata[KEY]["decisions"]
    assert list(decided) == ["g2"] and (decided["g2"]["start"], decided["g2"]["end"], decided["g2"]["status"]) == (5.0, 9.0, "non_speech")
    command.undo()
    assert p.generation_metadata[KEY] == before


def test_a_choice_made_before_a_new_analysis_stays_on_the_same_highlight(tmp_path):
    """新的分析把同一段抓得比較長；先前「不要」的決定要延續，不能又變成建議。"""
    p = simple(tmp_path)
    found, _command = after_new_analysis(p, [pick("舊", 100_000, 110_000, status="ignored")],
                                         [pick("新", 104_000, 130_000, status="suggested"), pick("別", 109_500, 130_000, status="suggested")])
    assert {key: (row.status, row.source_in_ms, row.source_out_ms) for key, row in found.items()} == {
        "舊": ("ignored", 104_000, 130_000), "別": ("suggested", 109_500, 130_000)}


# ---- 匯出與量測 -----------------------------------------------------------------------------------

@needs_ffmpeg
def test_a_sound_file_with_another_rate_or_channel_count_is_not_accepted(film, tmp_path):  # noqa: F811
    import subprocess
    from shutil import which
    from twobyteasr.exports.audio_delivery import validate_audio_output
    ffmpeg, made = which("ffmpeg"), tmp_path / "a.wav"
    subprocess.run([ffmpeg, "-v", "error", "-y", "-i", str(film), "-vn", "-ar", "44100", "-ac", "2", str(made)], check=True)
    job = SimpleNamespace(settings=SimpleNamespace(container="wav"), duration_seconds=6.0)
    validate_audio_output(ffmpeg, made, job, rate=44_100, channels=2)
    for rate, channels in ((48_000, 2), (44_100, 1)):
        with pytest.raises(RuntimeError, match="采样率或声道"):
            validate_audio_output(ffmpeg, made, job, rate=rate, channels=channels)


def test_a_finished_export_that_was_removed_does_not_come_back(tmp_path):
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings
    from twobyteasr.exports.studio_render_queue import QueuedRenderJob, RenderQueueStore, StudioRenderQueue
    store = RenderQueueStore(tmp_path / "queue.json")
    rows = [QueuedRenderJob(job=RenderJob("a.mp4", "", str(tmp_path / f"{n}.mp4"), RenderSettings())) for n in range(3)]
    for row in rows:
        row.status, row.created_at = "Completed", "2026-01-02T03:04:05"
    store.save(rows)
    queue = StudioRenderQueue(tmp_path / "ffmpeg", store=store, runner=lambda *_a, **_k: None)
    assert queue.remove(rows[1].id) is True and queue.remove("沒有這一筆") is False
    again = StudioRenderQueue(tmp_path / "ffmpeg", store=RenderQueueStore(tmp_path / "queue.json"), runner=lambda *_a, **_k: None)
    assert [row.id for row in again.jobs()] == [rows[0].id, rows[2].id] and {row.created_at for row in again.jobs()} == {"2026-01-02T03:04:05"}
