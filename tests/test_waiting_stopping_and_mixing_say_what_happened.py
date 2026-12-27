"""等待、停止與混音：停不下來的要真的停、說出來的要是真的那一步；同一份結果不重複，音量改哪條就是哪條。"""
import io
import json
import shutil
import sys
import time
from types import SimpleNamespace

import pytest

from tests import test_recognition_ends_with_the_true_outcome as ends
from tests.test_a_lock_holds_at_every_other_way_in import Page, linked_lane, project, second_track, song_lane  # noqa: F401  (fixture)
from tests.test_studio_av_placement import app  # noqa: F401  (fixture)
from tests.test_unfinished_task_shows_only_verified_parts import results_of, shard, shown, task  # noqa: F401  (fixture)
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.recognition import queue_process, task_journal
from twobyteasr.recognition.service import MediaResult, PipelineEvent, QueueResult, RunOptions


# ---- 辨識程序 --------------------------------------------------------------------------------------------

DEAF = """
import json, os, sys, time
request = json.loads(sys.stdin.readline())
print(json.dumps(dict(kind="console", value="ready")), flush=True)
time.sleep(12)
os._exit(0)
"""


def test_a_process_that_does_not_listen_is_stopped_after_a_while(tmp_path, monkeypatch):
    """按了取消、程序卡住不理：等一小段時間就要真的把它停掉，不能一直等它自己結束。"""
    monkeypatch.setattr(ends, "CHILD", DEAF)
    monkeypatch.setattr(queue_process, "time", SimpleNamespace(monotonic=lambda: time.monotonic() * 60, time=time.time))
    begun = time.monotonic()
    run = ends.Run(tmp_path, monkeypatch, [])
    assert run.record["task"]["worker_exit_code"] != 0 and time.monotonic() - begun < 11
    assert run.record["status"] == "cancelled" and [row.status for row in run.result.results] == ["cancelled"] * 2


@pytest.fixture
def worker(tmp_path, monkeypatch):
    """在這裡直接跑工作程序的主流程：給它一行請求，看它說了什麼。"""
    monkeypatch.setattr(task_journal, "task_root", lambda: tmp_path / "tasks")
    monkeypatch.setattr("faulthandler.enable", lambda **_options: None)
    monkeypatch.setattr("faulthandler.disable", lambda: None)
    cancel = tmp_path / "cancel"

    def run(work=None, raw=None, **options):
        from dataclasses import asdict
        from twobyteasr.recognition import service
        monkeypatch.setattr(service, "run_media_queue", work)
        request = dict(paths=["a.mp4"], options=asdict(RunOptions(job_id="job", **options)), cancel_path=str(cancel), startup_self_test=None)
        out = io.StringIO()
        with monkeypatch.context() as patch:
            patch.setattr(sys, "stdin", io.StringIO((raw or json.dumps(request)) + "\n"))
            patch.setattr(sys, "stdout", out)
            code = queue_process.main()
        return code, [json.loads(line) for line in out.getvalue().splitlines()]
    run.cancel, run.log = cancel, tmp_path / "tasks" / "job" / "worker-fault.log"
    return run


def test_everything_the_work_says_comes_out_as_messages(worker):
    def work(paths, options, *, event_sink, cancel_token, _startup_self_test):
        print("第一行\n")
        print("   ")
        print("有問題", file=sys.stderr)
        before = cancel_token.is_cancelled
        worker.cancel.write_text("cancelled by user", "utf-8")
        event_sink(PipelineEvent(kind="stage", timestamp="t", label=f"{before}→{cancel_token.is_cancelled}", stage_index=1, stage_total=2, payload={}))
        return QueueResult((MediaResult(paths[0], "success", srt_path="a.srt"),), 2.5, job_id=options.job_id)
    code, said = worker(work)
    assert code == 0 and [row["kind"] for row in said] == ["identity", "console", "console", "event", "result"]
    assert [(row["value"], row["level"]) for row in said[1:3]] == [("第一行", "stdout"), ("有問題", "stderr")]
    assert said[3]["value"]["label"] == "False→True", "取消檔一出現就要知道"
    assert said[4]["value"]["results"][0]["srt_path"] == "a.srt" and said[4]["value"]["elapsed_seconds"] == 2.5
    assert said[0]["value"]["role"] == "recognition-queue" and said[0]["value"]["job_id"] == "job"


def test_a_failure_says_why_and_keeps_the_details_for_later(worker):
    def work(*_arguments, **_options):
        raise ValueError("模型檔案不完整")
    code, said = worker(work)
    assert code == 1 and said[-1] == dict(kind="error", value="ValueError: 模型檔案不完整")
    assert "模型檔案不完整" in worker.log.read_text("utf-8") and "Traceback" in worker.log.read_text("utf-8")


@pytest.mark.parametrize("raw, options, reason", [("不是 JSON", {}, "JSONDecodeError"), (None, dict(settings_snapshot_json="{}"), "快照")])
def test_a_request_that_cannot_be_used_is_refused_in_words(worker, raw, options, reason):
    """設定快照來不及套用時（流程已經載入）要拒絕，不能用錯的設定繼續跑。"""
    from twobyteasr.storage import settings
    before = settings.load_runtime_settings
    code, said = worker(lambda *_arguments, **_options: pytest.fail("不該開始"), raw=raw, **options)
    assert code == 2 and [row["kind"] for row in said] == ["error"] and reason in said[0]["value"]
    assert settings.load_runtime_settings is before


def test_a_part_saved_in_two_places_is_shown_once(task, tmp_path):  # noqa: F811
    running, folder = task
    shard(folder, running, 0, "第一段")
    shard(folder, running, 1, "第二段")
    second = tmp_path / "again"
    shutil.copytree(folder, second / "ready-shards")
    running.event("task_cache_prepared", {"cache_dir": str(second), "identity": {}})
    assert shown(results_of(running)) == [(0, 2000, "第一段"), (10000, 12000, "第二段")]


# ---- 響度與快取 ------------------------------------------------------------------------------------------

def test_measuring_loudness_shows_how_far_it_really_is(monkeypatch):
    from twobyteasr.exports import audio_export
    from twobyteasr.playback import project_loudness
    from twobyteasr.system import processes
    speak = ("import sys,time\nfor value in (2, 5, 4, 8):\n    print(f'out_time_us={value}000000', flush=True); time.sleep(.3)\n"
             "sys.stderr.write('Summary:\\n I: -14.2 LUFS\\n Threshold: -24.0 LUFS\\n True peak:\\n Peak: -1.5 dBFS\\n')")
    monkeypatch.setattr(audio_export, "compile_audio_mix", lambda *_arguments, **_options: ([], [], "[a]"))
    monkeypatch.setattr(processes, "popen_hidden_subprocess", lambda command, purpose, **options: __import__("subprocess").Popen([sys.executable, "-c", speak], **options))
    seen = []
    project_loudness.analyze_baseline("ffmpeg", dict(duration=10., sample_rate=48000, channels=2, layers=[]), progress=seen.append)
    assert seen == sorted(seen) and {.2, .5} <= set(seen), "只往前，而且跟著真正量到的時間"


def test_the_shared_translations_keep_the_newest_when_there_are_too_many(tmp_path, monkeypatch):
    from twobyteasr.subtitle_rules import recognition_translation as shared
    monkeypatch.setattr(shared, "cache_path", lambda: tmp_path / "t.json")
    monkeypatch.setattr(shared, "CACHE_LIMIT", 3)
    shared.save_cache(dict(a="1", b="2", c="3"))
    assert shared.load_cache() == dict(a="1", b="2", c="3")
    shared.save_cache(dict(d="4", e="5"))
    assert shared.load_cache() == dict(c="3", d="4", e="5")


# ---- 精翻 ------------------------------------------------------------------------------------------------

def test_polished_lines_are_taken_even_under_the_other_name(monkeypatch):
    from tests.test_polishing_a_translation_never_loses_a_line import Editor, film, refine, texts
    named = Editor(lambda step, body: {"items": [{"id": row["id"], "text": f"潤色{Editor.number(row)}"} for row in body["items"]]} if step == "polish" else None)
    assert texts(refine(film(4), named)) == {0: "直译0", 1: "潤色1", 2: "直译2", 3: "潤色3"}


def test_nothing_more_is_asked_when_every_line_is_already_good():
    from tests.test_polishing_a_translation_never_loses_a_line import Editor, film, refine, texts
    content = Editor(lambda step, body: {"items": [{"id": row["id"], "issues": []} for row in body["items"]]} if step == "reflect" else None)
    result = refine(film(4), content)
    assert content.of("polish") == [] and result.refine.requests == 1 and texts(result) == {number: f"直译{number}" for number in range(4)}


# ---- 音量 ------------------------------------------------------------------------------------------------

def test_the_mixer_shows_and_plays_the_track_that_was_changed(project):  # noqa: F811
    from twobyteasr.timeline.track_gain_mixer import TrackGainMixer
    lane = second_track(project)
    first, last = song_lane(project), linked_lane(project, lane)
    first.locked = True
    page = Page(project)
    mixer = TrackGainMixer(page, project, last.id)
    mixer.timer.stop()
    free = [key for key, strip in mixer.strips.items() if not strip.locked]
    calm, shut = mixer.strips[last.id].words.text(), mixer.strips[first.id].words.text()
    assert "锁" in shut and "锁" not in calm
    mixer.strips[last.id].spin.setValue(-9.)
    assert page.heard[-1] == {last.id: -9.}, "一改就聽得到"
    assert mixer.strips[last.id].fader.value() == -9. and mixer.strips[last.id].words.text() != calm
    assert mixer.strips[first.id].words.text() == shut and len(free) > 1
    for key in (*free, first.id):
        mixer.choose(key)
        assert [name for name, strip in mixer.strips.items() if strip.current] == [key if key in free else free[-1]]


@pytest.mark.parametrize("kind", ["", "manuel", None])
def test_an_unknown_kind_of_volume_line_is_refused(project, kind):  # noqa: F811
    from twobyteasr.timeline.audio_keyframes import GainCurve, KEY, replace_curve_command, track_curve
    lane = song_lane(project).id
    with pytest.raises(ValueError):
        track_curve(project, lane, kind)
    with pytest.raises(ValueError):
        replace_curve_command(project, lane, kind, GainCurve.from_rows([dict(time_ms=0, db=-6.)]))
    assert KEY not in project.studio_state


# ---- 字幕時間 --------------------------------------------------------------------------------------------

def test_fixing_only_the_end_of_a_line_counts_as_a_change(monkeypatch):
    from twobyteasr.timeline import studio_timing
    rows = [StudioCue("a", 1000, 3000, "只有結尾不準"), StudioCue("b", 4000, 6000, "剛好"), StudioCue("c", 7000, 9000, "只有開頭不準")]
    made = SubtitleProject(StudioMedia("", duration_ms=20_000), cues=rows)
    heard = dict(a=(1000, 2280), b=(4000, 5880), c=(7300, 8880))
    monkeypatch.setattr(studio_timing, "measured_words", lambda _project, cue: ((SimpleNamespace(start_ms=heard[cue.id][0], end_ms=heard[cue.id][1]),), "measured"))
    report = studio_timing.recommend_many(made)
    found = {row.cue_id: (row.recommended_start, row.recommended_end, row.current_start, row.current_end) for row in report.recommendations}
    assert found == dict(a=(None, 2400, 1000, 3000), b=(None, None, 4000, 6000), c=(7300, None, 7000, 9000))
    assert report.applied_count == 2 and not report.skipped


def test_lines_of_one_track_can_always_be_joined_and_others_only_in_turn():
    from twobyteasr.timeline.studio_timing import merge_neighbor_allowed
    anchor = StudioCue("a", 1000, 3000, "一", "S1")
    assert merge_neighbor_allowed(anchor, StudioCue("b", 2500, 4000, "同軌重疊", "S1"))
    assert merge_neighbor_allowed(anchor, StudioCue("c", 3000, 4000, "輪流說", "S2"))
    assert not merge_neighbor_allowed(anchor, StudioCue("d", 2500, 4000, "同時說", "S2"))


def test_a_cut_can_stick_to_both_sides_of_a_pause_between_words():
    from twobyteasr.timeline.studio_timing import word_boundary_times
    words = [SimpleNamespace(start_ms=start, end_ms=end) for start, end in ((0, 300), (300, 700), (900, 1200), (1500, 1800))]
    assert sorted(word_boundary_times(words)) == [(300, 1), (700, 2), (900, 2), (1200, 3), (1500, 3)]


def test_a_guessed_cut_between_a_latin_and_a_chinese_letter_stays_there():
    from twobyteasr.timeline.studio_timing import word_safe_position
    text = "go left中文 ok"
    assert word_safe_position(text, 7) == 7 and word_safe_position(text, 5) == 2 and word_safe_position("中文字", 1) == 1


def test_the_last_syllable_ends_when_its_word_ends():
    from twobyteasr.subtitle_rules import karaoke_timing as kt
    text = "hello you"
    marks, source = kt.measure(text, kt.split_units(text), 2000, [kt.WordTime(0, 9, 100, 900)])
    assert source == "words" and marks == [100, 600, 900]
