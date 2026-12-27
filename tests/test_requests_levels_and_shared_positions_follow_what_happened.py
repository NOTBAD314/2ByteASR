"""送出去的分段、量到的聲音、整組一起動的字幕、搬過來的設定：結果要跟真正發生的事一致。"""
import json
import subprocess
import sys
import threading
import time
from concurrent.futures import CancelledError
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

import subtitle_core  # noqa: F401  載入順序
from tests.test_caption_global_transform import move, project as two_captions  # noqa: F401  (fixture)
from tests.test_frame_hold_20261216 import needs_ffmpeg


# ---- 分段送出 --------------------------------------------------------------------------------------------

def refused(after=0.):
    error = RuntimeError("服務忙碌")
    error.retryable, error.retry_after = True, after
    return error


def send(load, count=6, workers=4, consume=None, check=lambda: None):
    from twobyteasr.providers.adaptive_chunks import dispatch
    got, limits = [], []
    dispatch(enumerate("甲乙丙丁戊己"[:count]), workers, load, consume or got.append, check, lambda: None, lambda cap, reason: limits.append((cap, reason)))
    return got, limits


def test_a_refused_part_is_asked_again_and_only_that_part():
    asked, lock = [], threading.Lock()

    def load(job, check):
        with lock:
            asked.append(job[0])
            again = asked.count(job[0])
        if job[0] == 2 and again < 3:
            return job[0], None, "failed", refused()
        return job[0], job[1], "received", None

    got, _limits = send(load)
    assert sorted((index, text, state) for index, text, state, _error in got) == [(n, letter, "received") for n, letter in enumerate("甲乙丙丁戊己")]
    assert sorted(asked) == [0, 1, 2, 2, 2, 3, 4, 5]


@pytest.mark.parametrize("wait, asks", [(0., 3), (121., 1), (float("inf"), 1)], ids=["three times at most", "too long to wait", "never"])
def test_a_part_that_keeps_being_refused_is_reported_and_nothing_new_is_sent(wait, asks):
    asked = []

    def load(job, check):
        asked.append(job[0])
        return job[0], None, "failed", refused(wait)

    got, _limits = send(load, count=3, workers=1)
    assert asked == [0] * asks and [(index, state) for index, _payload, state, _error in got] == [(0, "failed")]


def test_a_service_that_answers_steadily_is_given_more_at_a_time(monkeypatch):
    """每段都花一樣久：同時送出的數量要一路加到上限，不能被當成變慢了。"""
    from twobyteasr.providers import adaptive_chunks
    main, own = threading.current_thread(), threading.local()

    def clock():                                        # 送出的那幾條執行緒裡，每段剛好花 0.2 秒
        if threading.current_thread() is main:
            return time.monotonic()
        own.now = getattr(own, "now", 0.) + .2
        return own.now

    monkeypatch.setattr(adaptive_chunks, "time", SimpleNamespace(monotonic=clock, sleep=time.sleep))
    got, limits = send(lambda job, check: (job[0], job[1], "received", None))
    assert len(got) == 6 and limits == [(3, "success"), (4, "success")]


def test_the_parts_still_running_are_told_to_stop_when_a_result_cannot_be_kept():
    running, ended = threading.Event(), []
    done = threading.Event()

    def load(job, check):
        if job[0] == 0:
            running.wait(5)
            return job[0], "好了", "received", None
        running.set()
        try:
            for _ in range(200):
                check()
                time.sleep(.02)
            ended.append("一直跑到最後")
        except CancelledError:
            ended.append("停下")
        done.set()
        return job[0], None, "received", None

    def full(_completion):
        raise OSError("磁碟滿了")

    with pytest.raises(OSError, match="磁碟滿了"):
        send(load, count=2, workers=2, consume=full)
    assert done.wait(10) and ended == ["停下"]


@pytest.mark.parametrize("limits, batches", [((3, 9999), ["甲", "乙", "最后一个愿力|冲击就结束", "丁"]), ((9, 9999), ["甲|乙|最后一个愿力|冲击就结束|丁"])])
def test_a_known_word_is_not_cut_between_two_requests(limits, batches):
    from twobyteasr.subtitle_rules.correction import split_items_for_api
    rows = [SimpleNamespace(text=text) for text in ("甲", "乙", "最后一个愿力", "冲击就结束", "丁")]
    made = [[row.text for row in batch] for batch in split_items_for_api(rows, max_cues=limits[0], max_chars=limits[1])]
    assert [text for batch in made for text in batch] == [row.text for row in rows]
    together, = [batch for batch in made if "最后一个愿力" in batch]
    assert "冲击就结束" in together


# ---- 聲音 ------------------------------------------------------------------------------------------------

@needs_ffmpeg
@pytest.mark.parametrize("rate", [1., 2., .5])
def test_a_fade_takes_the_same_part_of_the_picture_at_every_speed(rate):
    """片段 2 秒長、前 1 秒淡入。播放速度改了，淡入仍然在畫面走完那 1 秒時結束。"""
    from twobyteasr.playback.audio_envelope import envelope_filter
    from twobyteasr.system.platform_media import ffmpeg_tool
    fade = [dict(role="in", curve="linear", start_ms=5000, end_ms=6000)]
    chain = envelope_filter(fade, origin_ms=5000, clock_rate=rate, channels=1)
    out = subprocess.run([str(ffmpeg_tool()), "-v", "error", "-f", "lavfi", "-i", f"aevalsrc=0.5:s=8000:d={2 / rate}", "-af", chain + "anull", "-f", "f32le", "-ac", "1", "-"], capture_output=True, check=True).stdout
    sound = np.frombuffer(out, "<f4")
    at = lambda picture: float(sound[int(picture / rate * 8000)])
    assert [at(second) for second in (.25, .5, .75, 1.25, 1.75)] == pytest.approx([.125, .25, .375, .5, .5], abs=.003)


@pytest.mark.parametrize("rate, start", [(0, 0), (-1, 0), (48000.5, 0), (48000, -1)])
def test_sound_with_an_impossible_rate_is_refused(rate, start):
    from twobyteasr.playback.audio_ducking import ducking_curve
    with pytest.raises(ValueError, match="采样率"):
        ducking_curve(np.full(4800, .5, "float32"), rate, start_ms=start)
    assert ducking_curve(np.full(4800, .5, "float32"), 48000).points


@pytest.mark.parametrize("printed", ["Summary:\n I: -14.2 LUFS\n", "Summary:\n True peak:\n Peak: -1.5 dBFS\n", ""], ids=["no peak", "no loudness", "nothing"])
def test_a_loudness_report_with_a_part_missing_is_said_plainly(monkeypatch, printed):
    from twobyteasr.exports import audio_export
    from twobyteasr.playback import project_loudness
    from twobyteasr.system import processes
    monkeypatch.setattr(audio_export, "compile_audio_mix", lambda *_arguments, **_options: ([], [], "[a]"))
    monkeypatch.setattr(processes, "popen_hidden_subprocess", lambda command, purpose, **options: subprocess.Popen([sys.executable, "-c", f"import sys; sys.stderr.write({printed!r})"], **options))
    with pytest.raises(ValueError, match="响度"):
        project_loudness.analyze_baseline("ffmpeg", dict(duration=10., sample_rate=48000, channels=2, layers=[]))


@pytest.mark.parametrize("value, allowed", [(-60, True), (24, True), (-60.1, False), (24.1, False), (float("nan"), False), (float("inf"), False)])
def test_the_total_level_stays_inside_its_limits(two_captions, value, allowed):  # noqa: F811
    from twobyteasr.playback.project_loudness import project_gain_command, project_gain_db
    if allowed:
        project_gain_command(two_captions, value).redo()
        assert project_gain_db(two_captions) == value
    else:
        with pytest.raises(ValueError, match="增益"):
            project_gain_command(two_captions, value)
        assert project_gain_db(two_captions) == 0


def test_a_waveform_that_stopped_half_way_goes_on_from_the_last_counted_place(tmp_path):
    """上次多寫進檔案、但還沒記下的那一小截要丟掉，否則後面的波形全部往後移。"""
    from twobyteasr.playback.waveform_cache import _LivePyramid
    pairs = np.column_stack((-np.arange(1, 65) / 100, np.arange(1, 65) / 100)).astype("float32")
    whole, half = tmp_path / "一次做完", tmp_path / "中斷過"
    for folder in (whole, half):
        folder.mkdir()
    once = _LivePyramid(whole, 10.)
    once.extend(pairs), once.finish(), once.close()
    first = _LivePyramid(half, 10.)
    first.extend(pairs[:40]), first.flush()
    noted = first.levels()
    first.close()
    with (half / "lod0.f32").open("ab") as stream:
        stream.write(np.full((5, 2), 9, "float32").tobytes())
    again = _LivePyramid(half, 10., resume_levels=noted)
    again.extend(pairs[40:]), again.finish(), again.close()
    assert again.levels() == once.levels()
    for level in once.levels():
        assert (half / level.file).read_bytes() == (whole / level.file).read_bytes(), level.file


@pytest.mark.parametrize("code, share, drawn", [(0, 1., True), (1, 1., False), (0, .5, False)], ids=["complete", "failed", "too short"])
def test_a_rough_outline_is_only_drawn_from_a_complete_answer(tmp_path, monkeypatch, code, share, drawn):
    from twobyteasr.playback import waveform_cache
    tool, film = tmp_path / "ffmpeg", tmp_path / "film.mp4"
    tool.write_bytes(b"x"), film.write_bytes(b"x")

    def answer(command, **_options):
        windows = command.count("-i")
        seconds, rate = float(command[command.index("-t") + 1]), int(command[command.index("-ar") + 1])
        return SimpleNamespace(returncode=code, stdout=np.full(int(windows * seconds * rate * share), 8192, "<i2").tobytes())

    monkeypatch.setattr(waveform_cache, "run_hidden_subprocess", answer)
    made = waveform_cache.generate_outline_from_media(film, duration_ms=3_600_000, ffmpeg_path=tool)
    assert (made is not None) is drawn
    if drawn:
        assert np.allclose(made, .25)
    assert waveform_cache.generate_outline_from_media(tmp_path / "不見了.mp4", duration_ms=3_600_000, ffmpeg_path=tool) is None


# ---- 整組字幕 --------------------------------------------------------------------------------------------

def test_making_all_captions_larger_leaves_the_edited_one_where_it_is(two_captions):  # noqa: F811
    from twobyteasr.caption_style.caption_group_transform import KEY, GroupTransformCommand, shared_after
    from twobyteasr.caption_style.caption_layer_transform import resolved_values
    made, first = two_captions, two_captions.cues[0]
    made.studio_state[KEY] = dict(dx=40., dy=-30., sx=1.2, sy=1.2)
    move(made, first, "original", dict(position_x=500, position_y=400))
    before = resolved_values(made, first, "original")
    GroupTransformCommand(made, shared_after(made, first, "original", dict(scale_x=before["scale_x"] * 1.5))).redo()
    after = resolved_values(made, first, "original")
    assert after["scale_x"] == pytest.approx(before["scale_x"] * 1.5)
    assert (after["position_x"], after["position_y"]) == pytest.approx((500, 400))


def test_every_line_keeps_its_own_offset_when_one_place_is_used_for_all(two_captions):  # noqa: F811
    from twobyteasr.caption_style.caption_group_transform import apply_all_command
    from twobyteasr.caption_style.caption_layer_transform import resolved_values
    first, later = two_captions.cues
    first.transform = dict(initial_layout=dict(version=1, position_x=100., position_y=20.))
    later.transform = dict(initial_layout=dict(version=1, position_x=130., position_y=-40.))
    move(two_captions, first, "original", dict(position_x=500, position_y=400))
    apply_all_command(two_captions, first).redo()
    one, other = (resolved_values(two_captions, cue, "original") for cue in (first, later))
    assert (one["position_x"], one["position_y"]) == pytest.approx((500, 400))
    assert (other["position_x"], other["position_y"]) == pytest.approx((530, 340)), "兩句原本差多少，套用後仍然差多少"


# ---- 設定與紀錄 ------------------------------------------------------------------------------------------

def test_settings_next_to_the_old_program_are_carried_over(tmp_path, monkeypatch):
    """打包好的舊版把設定放在程式旁邊；新版第一次開啟要搬過來，不能從零開始。"""
    from twobyteasr.storage import settings
    old, new = tmp_path / "舊程式", tmp_path / "資料"
    old.mkdir()
    (old / settings.SETTINGS_FILENAME).write_text(json.dumps(dict(schema_version=1, models=dict(polish_model="我選的"))), "utf-8")
    monkeypatch.delenv("TWOBYTEASR_TEST_ROOT", raising=False)
    monkeypatch.setattr(settings, "stable_settings_root", lambda: new)
    monkeypatch.setattr(settings, "__file__", str(tmp_path / "空的" / "a" / "b" / "settings.py"))
    target = new / settings.SETTINGS_FILENAME
    settings._migrate_settings_into_stable_root(target)
    assert not target.exists(), "不是打包好的程式，執行檔旁邊的東西和它無關"
    monkeypatch.setattr(settings.sys, "frozen", True, raising=False)
    monkeypatch.setattr(settings.sys, "executable", str(old / "2ByteASR.exe"))
    settings._migrate_settings_into_stable_root(target)
    assert json.loads(target.read_text("utf-8"))["models"]["polish_model"] == "我選的" and (old / settings.SETTINGS_FILENAME).is_file()


def test_two_halves_of_one_translated_line_are_worked_on_together():
    from tests.test_translations_and_copies_follow_the_right_line import st
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
    made = SubtitleProject(StudioMedia("", duration_ms=9000), cues=[StudioCue("a", 0, 2000, "前半句后半句"), StudioCue("b", 3000, 4000, "别的")])
    st.set_manual(made, "a", "whole line")
    st.set_manual(made, "b", "other")
    made.cues[:1] = [StudioCue("a", 0, 1000, "前半句"), StudioCue("a-split-0000beef", 1000, 2000, "后半句")]
    rows = st.split_merge_candidates(made)
    assert {row["cue_id"]: (row["kind"], row["group"]) for row in rows} == {name: ("split", ["a", "a-split-0000beef"]) for name in ("a", "a-split-0000beef")}
