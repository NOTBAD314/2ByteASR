"""片段的時間換算：畫面、聲音、字幕、匯出都靠它決定「這一刻要看素材的哪裡」。逐毫秒和精確分數算出來的答案比對；損壞的錄影只在用到缺損部分時才不能匯出。"""
import math
import os
import random
import shutil
import subprocess
from fractions import Fraction
from types import SimpleNamespace

import av
import pytest

from twobyteasr.exports import mp4_source_ranges as ranges
from twobyteasr.projects.studio_project import VideoClip
from twobyteasr.system.platform_media import ffmpeg_tool
from twobyteasr.timeline import clip_time_mapper as mapper

RATES = [1, 2, 0.5, 1.25, 0.8, 3, 0.25, 1.1]


def clip(pick, *, rate=None):
    rate = rate or pick.choice(RATES)
    start, source, length = pick.randrange(0, 5000), pick.randrange(0, 90_000), pick.randrange(1, 900)
    return mapper.ClipTiming(start, start + length, source, source + max(1, round(length * rate)), rate, "clip", "track", "a.mp4")


@pytest.mark.parametrize("rate", RATES)
def test_every_millisecond_shows_the_right_part_of_the_source(rate):
    pick = random.Random(int(rate * 100))
    for _ in range(12):
        one, before = clip(pick, rate=rate), -1
        assert mapper.project_to_source(one, one.timeline_in_ms - 1) is None is mapper.project_to_source(one, one.timeline_out_ms)
        assert mapper.project_to_source_exact(one, Fraction(one.timeline_in_ms * 1000 - 1, 1_000_000)) is None is mapper.project_to_source_exact(one, Fraction(one.timeline_out_ms, 1000))
        for at in range(one.timeline_in_ms, one.timeline_out_ms):
            exact = one.source_in_ms + (at - one.timeline_in_ms) * Fraction(str(rate))
            found = mapper.project_to_source(one, at)
            assert one.source_in_ms <= found < one.source_out_ms and found >= before
            assert abs(found - exact) <= (Fraction(1, 2) if exact <= one.source_out_ms - 1 else 1 + Fraction(1, 2))
            assert mapper.project_to_source_exact(one, Fraction(at, 1000)) == exact / 1000
            seen = mapper.map_project_time(one, at)
            assert (seen.project_ms, seen.source_ms, seen.active, seen.source_path, seen.clip_id, seen.track_id) == (at, found, True, "a.mp4", "clip", "track")
            back = mapper.source_to_project(one, found)
            assert abs(back - at) <= math.ceil(1 / rate) + 1 and one.timeline_in_ms <= back <= one.timeline_out_ms
            before = found
        outside = mapper.map_project_time(one, one.timeline_out_ms)
        assert not outside.active and outside.source_ms == one.source_in_ms


@pytest.mark.parametrize("rate", RATES)
def test_every_part_of_the_source_is_found_on_the_timeline(rate):
    pick = random.Random(7)
    for _ in range(12):
        one = clip(pick, rate=rate)
        for source in range(one.source_in_ms, one.source_out_ms + 1):
            exact = one.timeline_in_ms + (source - one.source_in_ms) / Fraction(str(rate))
            found = mapper.source_to_project(one, source)
            if found is None:                                 # 素材取整多出來的那一點，不在時間軸上
                assert exact > one.timeline_out_ms
            else:
                assert abs(found - exact) <= Fraction(1, 2) and one.timeline_in_ms <= found <= one.timeline_out_ms
        assert mapper.source_to_project(one, one.source_in_ms) == one.timeline_in_ms
        assert mapper.source_to_project(one, one.source_in_ms - 1) is None is mapper.source_to_project(one, one.source_out_ms + 1)


def test_the_last_picture_can_be_held():
    one = dict(timeline_in_ms=0, timeline_out_ms=2000, source_in_ms=1000, source_out_ms=2000, playback_rate=1)
    held = dict(one, hold_tail=True)
    assert mapper.project_to_source_exact(held, Fraction(1999, 1000)) == Fraction(1999, 1000) == mapper.project_to_source_exact(held, Fraction(999, 1000))
    assert mapper.project_to_source_exact(held, Fraction(1)) == Fraction(1999, 1000) and mapper.project_to_source_exact(held, Fraction(1, 2)) == Fraction(3, 2)
    assert mapper.project_to_source_exact(one, Fraction(1)) == 2


@pytest.mark.parametrize("seed", range(6))
def test_moving_or_trimming_keeps_every_remaining_moment(seed):
    pick = random.Random(seed)
    for _ in range(60):
        one = clip(pick, rate=pick.choice([1, 2, 0.5]))
        shift = pick.randrange(0, 9000)
        moved = mapper.moved_timing(one, shift)
        cut = pick.randrange(one.timeline_in_ms, one.timeline_out_ms)
        left, right = mapper.trimmed_left(one, cut), mapper.trimmed_right(one, cut + 1)
        assert (moved.timeline_in_ms, left.timeline_in_ms, left.timeline_out_ms, right.timeline_in_ms, right.timeline_out_ms) == (shift, cut, one.timeline_out_ms, one.timeline_in_ms, cut + 1)
        for at in {one.timeline_in_ms, cut, max(one.timeline_in_ms, cut - 1), one.timeline_out_ms - 1, pick.randrange(one.timeline_in_ms, one.timeline_out_ms)}:
            shown = mapper.project_to_source(one, at)
            assert mapper.project_to_source(moved, at - one.timeline_in_ms + shift) == shown
            assert mapper.project_to_source(left, at) is None if at < cut else abs(mapper.project_to_source(left, at) - shown) <= 1
            assert mapper.project_to_source(right, at) is None if at > cut else abs(mapper.project_to_source(right, at) - shown) <= 1
        assert left.source_path == right.source_path == moved.source_path == "a.mp4"
    one = mapper.ClipTiming(1000, 2000, 5000, 6000)
    assert mapper.trimmed_left(one, 9999).timeline_in_ms == 1999 and mapper.trimmed_left(one, 9999).source_in_ms == 5999
    assert mapper.trimmed_right(one, 0).timeline_out_ms == 1001 and mapper.trimmed_right(one, 0).source_out_ms == 5001
    assert mapper.trimmed_right(one, 2500).source_out_ms == 6500                          # 往外拉長，露出更多素材
    assert mapper.trimmed_left(one, 400).source_in_ms == 4400 and mapper.moved_timing(one, -5).timeline_in_ms == 0


def test_every_kind_of_clip_gives_the_same_answer():
    values = dict(timeline_in_ms=100, timeline_out_ms=900, source_in_ms=3000, source_out_ms=4600, playback_rate=2.0)
    ways = [values, dict(values, id="x"), SimpleNamespace(**values, id="x"), mapper.ClipTiming(**values, clip_id="x"),
            VideoClip("x", "asset", source_in_ms=3000, source_out_ms=4600, timeline_in_ms=100, timeline_out_ms=900, playback_rate=2.0)]
    assert {(mapper.project_to_source(way, 333), mapper.project_to_source_exact(way, Fraction(1, 3)), mapper.source_to_project(way, 4000)) for way in ways} == {(3466, Fraction(52, 15), 600)}
    assert mapper.clip_timing_from(ways[4], track_id="t").track_id == "t" and mapper.clip_timing_from(ways[1]).clip_id == "x"
    for odd in (0, -1, None):
        assert mapper.project_to_source(dict(values, playback_rate=odd), 200) == 3100


@pytest.mark.parametrize("fps, wide", [(23.976, 42), (25, 40), (30, 33), (59.94, 17), (120, 16), (240, 16), (0, 42), (None, 42), (-5, 42)])
def test_one_picture_wide(fps, wide):
    assert mapper.frame_tolerance_ms(fps) == wide


# ---------------------------------------------------------------- 匯出會讀到素材的哪些地方

def job(start=0, seconds=None, *, fps=30, audio="aac"):
    return SimpleNamespace(start_seconds=start, duration_seconds=seconds, settings=SimpleNamespace(fps=fps, audio_codec=audio))


def film(name):
    """素材的路徑，寫成這台電腦的樣子（Windows 上有磁碟代號和反斜線）。"""
    return os.path.normcase(os.path.abspath(f"/media/{name}.mp4"))


def timeline(pick):
    """兩軌隨機片段（同一軌不重疊）加聲音。"""
    tracks, sounds, end = [], [], 0
    for number in range(2):
        at, clips = 0, []
        for index in range(pick.randrange(1, 5)):
            at += pick.randrange(0, 400)
            one = clip(pick)
            length = one.timeline_out_ms - one.timeline_in_ms
            clips.append(dict(id=f"c{number}{index}", asset_id=pick.choice("ab"), enabled=pick.random() > 0.2, timeline_in_ms=at, timeline_out_ms=at + length, source_in_ms=one.source_in_ms,
                              source_out_ms=one.source_out_ms, playback_rate=one.playback_rate))
            sounds.append(dict(source_path=film(clips[-1]['asset_id']), stream_index=pick.randrange(2), playback_rate=one.playback_rate, stream_start_ms=pick.choice([0, one.source_in_ms + 50]),
                               **{key: clips[-1][key] for key in ("timeline_in_ms", "timeline_out_ms", "source_in_ms")}))
            at += length
            end = max(end, at)
        tracks.append(dict(id=f"v{number}", enabled=pick.random() > 0.15, clips=clips))
    pool = [dict(asset_id="a", canonical_source=film("a"), video_metadata={"has_video": True}), dict(asset_id="b", canonical_source=film("b"))]
    return dict(duration_ms=end, media_pool=pool, video_tracks=tracks, audio_mix=sounds, transitions=[])


@pytest.mark.parametrize("seed", range(40))
def test_the_list_holds_exactly_the_pictures_that_will_be_read(seed):
    pick = random.Random(seed)
    graph, fps = timeline(pick), pick.choice([24, 30, Fraction(30000, 1001), 60])
    start = pick.choice([0, 0.35, 1.2])
    one = job(start, pick.choice([None, 0.4, 2.5]), fps=str(fps))
    end = Fraction(str(start)) + Fraction(str(one.duration_seconds)) if one.duration_seconds else Fraction(graph["duration_ms"], 1000)
    wanted, number = {}, 0
    while (at := Fraction(str(start)) + number / Fraction(fps)) < end:                       # 一格一格照匯出的方式走
        for track in graph["video_tracks"]:
            for item in track["clips"] if track["enabled"] else ():
                if item["enabled"] and item["timeline_in_ms"] <= at * 1000 < item["timeline_out_ms"]:
                    source = Fraction(item["source_in_ms"], 1000) + (at - Fraction(item["timeline_in_ms"], 1000)) * Fraction(str(item["playback_rate"]))
                    wanted.setdefault(film(item['asset_id']), []).append(source)
        number += 1
    found = {}
    for path, streams in ranges.source_ranges(graph, one).items():
        for (kind, ordinal), rows in streams.items():
            if kind == "video":
                assert ordinal == 0
                for low, high, step in rows:
                    assert (high - low) % step == 0
                    found.setdefault(path, []).extend(low + step * index for index in range((high - low) // step + 1))
    assert {path: sorted(rows) for path, rows in found.items()} == {path: sorted(rows) for path, rows in wanted.items()}


@pytest.mark.parametrize("seed", range(20))
def test_the_list_holds_exactly_the_sound_that_will_be_read(seed):
    pick = random.Random(100 + seed)
    graph, start, length = timeline(pick), pick.choice([0, 0.35]), pick.choice([None, 0.9])
    end = Fraction(str(start)) + Fraction(str(length)) if length else Fraction(graph["duration_ms"], 1000)
    wanted = {}
    for item in graph["audio_mix"]:
        a, b = max(Fraction(str(start)), Fraction(item["timeline_in_ms"], 1000)), min(end, Fraction(item["timeline_out_ms"], 1000))
        if a < b:
            place = lambda at: Fraction(item["source_in_ms"], 1000) + (at - Fraction(item["timeline_in_ms"], 1000)) * Fraction(str(item["playback_rate"]))
            low, high = max(place(a), Fraction(item["stream_start_ms"], 1000)), place(b)
            if low < high:
                wanted.setdefault(item["source_path"], {}).setdefault(("audio", item["stream_index"]), []).append((low, high, None))
    found = ranges.source_ranges(graph, job(start, length))
    assert {path: {key: rows for key, rows in streams.items() if key[0] == "audio"} for path, streams in found.items() if any(key[0] == "audio" for key in streams)} == wanted
    assert not [key for streams in ranges.source_ranges(graph, job(start, length, audio="none")).values() for key in streams if key[0] == "audio"]


@pytest.mark.parametrize("seed", range(5))
def test_whether_what_is_left_is_enough(seed):
    """缺了幾段的檔案：把要用到的每一格都對一次，答案要一樣。"""
    pick = random.Random(seed)
    for _ in range(400):
        spans, at = [(None, Fraction(pick.randrange(0, 60), 10))], None
        at = spans[0][1]
        for _again in range(pick.randrange(3)):
            low = at + Fraction(pick.randrange(1, 20), 10)
            at = low + Fraction(pick.randrange(1, 20), 10)
            spans.append((low, at))
        low, step = Fraction(pick.randrange(0, 100), 10), Fraction(pick.randrange(1, 30), 10)
        high = low + step * pick.randrange(0, 8)
        samples = [low + step * index for index in range((high - low) // step + 1)]
        whole = all(any((a is None or a <= sample) and sample < b for a, b in spans) for sample in samples)
        assert ranges._covered(spans, low, high, step) is whole
        if high > low:
            assert ranges._covered(spans, low, high, None) is any((a is None or a <= low) and high <= b for a, b in spans)


def test_a_recording_that_stopped_early_can_be_used_up_to_where_it_ends(tmp_path):
    whole = tmp_path / "錄影.mp4"
    tool = str(ffmpeg_tool()) if ffmpeg_tool().is_file() else shutil.which("ffmpeg")
    if not tool:
        pytest.skip("這台電腦沒有 ffmpeg")
    subprocess.run([tool, "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=160x90:r=30:d=8", "-f", "lavfi", "-i", "sine=duration=8", "-c:v", "libx264", "-g", "30", "-movflags", "+faststart", str(whole)], check=True, timeout=60)
    data = whole.read_bytes()
    size = int(len(data) * 0.6)
    with av.open(str(whole)) as mux:
        video = mux.streams.video[0]
        lost = min(float(item.pts * video.time_base) for item in mux.demux(video) if item.size and item.pos + item.size > size)
    assert not ranges.truncated_recording(whole)
    whole.write_bytes(data[:size])
    assert ranges.truncated_recording(whole) and 3 < lost < 7

    def usable(start, seconds, *, shift=0, rate=1, audio="none"):
        graph = dict(duration_ms=8000, media_pool=[dict(asset_id="a", canonical_source=str(whole))], transitions=[], audio_mix=[], video_tracks=[dict(id="v", enabled=True, clips=[
            dict(id="c", asset_id="a", timeline_in_ms=0, timeline_out_ms=8000, source_in_ms=shift, source_out_ms=shift + 8000 * rate, playback_rate=rate)])])
        return not ranges.truncation_check(graph, job(start, seconds, audio=audio))(str(whole))
    assert usable(0, 1) and usable(0, lost - 0.01) and usable(lost - 1, 0.95)
    assert not usable(0, lost + 0.05) and not usable(7, 0.5) and not usable(0, None)
    assert not usable(lost - 1, 0.95, shift=500) and usable(0, lost / 2 - 0.05, rate=2) and not usable(0, lost / 2 + 0.1, rate=2)
    other = tmp_path / "別的.mkv"
    other.write_bytes(b"x")
    assert not ranges.truncated_recording(other)
