"""設定檔：很多地方同時改也不互相蓋掉、寫到一半失敗不留垃圾、壞了就換回上一份能用的並留下壞的原件；音量關鍵幀：每一刻的音量、只取一段時邊上不跳；長錄音切段：每段不超過上限、一個取樣都不漏、切在安靜處。"""
import json
import multiprocessing
import os
import threading
import time

import numpy as np
import pytest

from twobyteasr.providers.audio_request_ranges import SAMPLE_RATE, plan_ranges, quietest_cut
from twobyteasr.storage import atomic_files, studio_settings
from twobyteasr.storage.atomic_files import write_bytes_atomic, write_text_atomic
from twobyteasr.storage.studio_settings import protect_studio_settings, take_recovery_notice, update_settings
from twobyteasr.timeline.audio_keyframes import GainCurve, Keyframe


@pytest.fixture
def settings(tmp_path):
    return tmp_path / "SubtitleStudioPreview" / "settings.json"


def read(path):
    return json.loads(path.read_text("utf-8"))


# --- 設定 -------------------------------------------------------------------

def test_many_changes_at_once_all_arrive(settings):
    def add(name):
        for index in range(15):
            update_settings(settings, lambda data, key=f"{name}-{index}": data.__setitem__(key, index))
    threads = [threading.Thread(target=add, args=(name,)) for name in "甲乙丙"]
    [thread.start() for thread in threads]
    [thread.join(60) for thread in threads]
    assert read(settings) == {f"{name}-{index}": index for name in "甲乙丙" for index in range(15)}


def test_deciding_not_to_change_writes_nothing(settings):
    update_settings(settings, lambda data: data.update(a=1))
    stamp, raw = settings.stat().st_mtime_ns, settings.read_bytes()
    assert update_settings(settings, lambda data: False) is False
    assert (settings.stat().st_mtime_ns, settings.read_bytes()) == (stamp, raw)
    assert update_settings(settings, lambda data: data.update(recent_projects=["x"], recent_projects_cleared=True) or "結果") == "結果"
    assert read(settings) == dict(a=1, recent_projects=["x"])


def test_a_damaged_file_goes_back_to_the_last_good_one_and_is_kept(settings):
    update_settings(settings, lambda data: data.update(style="好的"))
    settings.write_bytes(b'{"style": "\xff')
    update_settings(settings, lambda data: data.update(new=1))
    assert read(settings) == dict(style="好的", new=1)
    kept = [path for path in settings.parent.rglob("*") if path.is_file() and path.read_bytes() == b'{"style": "\xff']
    assert len(kept) == 1 and take_recovery_notice(settings) and take_recovery_notice(settings) is None        # 只提醒一次
    settings.write_bytes(b"[1, 2]")
    seen = []
    update_settings(settings, lambda data: seen.append(dict(data)) or False)                                     # 就算這次沒要改，壞的也要先修好
    assert seen == [dict(style="好的", new=1)] and read(settings) == seen[0]


def test_a_lost_file_comes_back_from_the_separate_copy(settings):
    update_settings(settings, lambda data: data.update(style="我的"))
    raw = settings.read_bytes()
    settings.unlink()
    protect_studio_settings(settings)
    assert settings.read_bytes() == raw
    settings.unlink()
    update_settings(settings, lambda data: data.update(b=2))                                                    # 沒先修復也不會變成空的
    assert read(settings) == dict(style="我的", b=2)
    other = settings.with_name("別的.json")
    protect_studio_settings(other.with_name("沒有")) or update_settings(other, lambda data: data.update(c=3))
    assert read(other) == dict(c=3)


def hold(path, ready, done):
    with studio_settings._locked(path, True):
        ready.set()
        done.wait(30)


@pytest.mark.skipif(os.name == "nt", reason="用 fork 比較快")
def test_when_another_program_is_writing_the_optional_change_is_skipped_and_the_needed_one_waits(settings):
    update_settings(settings, lambda data: data.update(a=1))
    context = multiprocessing.get_context("fork")
    ready, done = context.Event(), context.Event()
    other = context.Process(target=hold, args=(settings, ready, done))
    other.start()
    assert ready.wait(20)
    began = time.monotonic()
    assert update_settings(settings, lambda data: data.update(b=2), required=False) is False and time.monotonic() - began < 3 and read(settings) == dict(a=1)
    timer = threading.Timer(.4, done.set)
    timer.start()
    results = []
    thread = threading.Thread(target=lambda: results.append(update_settings(settings, lambda data: data.update(c=3) or True)))
    thread.start()
    thread.join(20)
    other.join(20)
    assert results == [True] and read(settings) == dict(a=1, c=3)


@pytest.mark.parametrize("write, old, new", [(write_text_atomic, "舊", "新\n的"), (write_bytes_atomic, b"old", b"new")])
def test_a_write_that_fails_leaves_the_old_file_and_no_leftovers(tmp_path, monkeypatch, write, old, new):
    path = tmp_path / "夾" / "檔"
    write(path, old)
    before = path.read_bytes()

    def broken(*_):
        raise OSError("磁碟拔掉了")
    with monkeypatch.context() as patch:
        patch.setattr(atomic_files.os, "replace", broken)
        with pytest.raises(OSError):
            write(path, new)
    assert path.read_bytes() == before and os.listdir(path.parent) == ["檔"]
    write(path, new)
    assert path.read_bytes() == (new if isinstance(new, bytes) else new.encode("utf8")) and os.listdir(path.parent) == ["檔"]


# --- 音量關鍵幀 -------------------------------------------------------------

POINTS = (Keyframe(100, 0.), Keyframe(300, -20., "smooth"), Keyframe(700, 4., "hold"), Keyframe(900, -6.))


def test_the_volume_at_every_moment():
    curve = GainCurve(POINTS)
    assert [curve.at(ms) for ms in (0, 100, 200, 300, 500, 699.999, 700, 899, 900, 5000)] == pytest.approx([0, 0, -10, -20, -8, 4, 4, 4, -6, -6], abs=1e-3)
    assert curve.at(400) == pytest.approx(-20 + 24 * .15625) and GainCurve().at(5) == 0. and GainCurve.from_rows(curve.rows()) == curve


@pytest.mark.parametrize("start, end", [(0, 50), (0, 100), (0, 101), (100, 300), (250, 650), (299, 301), (300, 700), (650, None), (900, None), (2000, 3000), (0, None)])
def test_a_part_of_the_curve_sounds_like_the_whole_one_there(start, end):
    curve = GainCurve(POINTS)
    part = curve.window(start, end)
    for ms in range(start, 3100 if end is None else end):
        assert part.at(ms) == curve.at(ms)
    assert len(curve.window(300, 700).points) == 2


@pytest.mark.parametrize("points", [((100, 0.), (100, 1.)), ((200, 0.), (100, 1.)), ((-1, 0.),), ((1.5, 0.),), ((1, float("nan")),), ((1, 1000.),), ((1, 0., "跳"),)])
def test_an_impossible_curve_is_refused(points):
    with pytest.raises(ValueError):
        GainCurve.from_rows(points)


# --- 長錄音切段 -------------------------------------------------------------

def speech(seconds, pauses, seed=1):
    sound = np.random.default_rng(seed).normal(0, .1, int(seconds * SAMPLE_RATE)).astype(np.float32)
    for start, end in pauses:
        sound[int(start * SAMPLE_RATE):int(end * SAMPLE_RATE)] *= .001
    return sound


def test_a_short_recording_is_sent_whole():
    sound = speech(10, [])
    assert plan_ranges(sound, single_seconds=10, max_seconds=5, search_seconds=1) == [(0, len(sound))] and len(plan_ranges(np.append(sound, 0), single_seconds=10, max_seconds=5, search_seconds=1)) == 3


@pytest.mark.parametrize("seconds, longest, search", [(61, 20, 4), (200, 30, 8), (45, 40, 3), (90, 30, 30)])
def test_the_parts_cover_everything_once_and_break_in_the_quiet(seconds, longest, search):
    pauses = [(at + .1, at + 1.3) for at in np.arange(3, seconds - 2, 4.5)]
    sound = speech(seconds, pauses)
    parts = plan_ranges(sound, single_seconds=20, max_seconds=longest, search_seconds=search)
    assert parts[0][0] == 0 and parts[-1][1] == len(sound) and all(a[1] == b[0] for a, b in zip(parts, parts[1:])) and all(start < end for start, end in parts) and len(parts) > 1
    part = seconds / len(parts)
    for start, end in parts[:-1]:
        if min(search, part / 4) >= 4.5:
            assert any(first <= end / SAMPLE_RATE <= last for first, last in pauses)
        assert (end - start) / SAMPLE_RATE <= longest + min(search, part / 4) + .2


def test_equally_quiet_places_give_the_one_nearest_to_the_middle():
    silent = np.zeros(20 * SAMPLE_RATE, np.float32)
    assert quietest_cut(silent, 5 * SAMPLE_RATE, 15 * SAMPLE_RATE, 10 * SAMPLE_RATE) == 10 * SAMPLE_RATE and quietest_cut(silent, 0, SAMPLE_RATE // 2, 123) == 123
    sound = speech(20, [(6, 7), (12.4, 13.4)])
    sound[int(12.4 * SAMPLE_RATE):int(13.4 * SAMPLE_RATE)] = 0
    assert quietest_cut(sound, 5 * SAMPLE_RATE, 15 * SAMPLE_RATE, 8 * SAMPLE_RATE) / SAMPLE_RATE == pytest.approx(12.9, abs=.11)
