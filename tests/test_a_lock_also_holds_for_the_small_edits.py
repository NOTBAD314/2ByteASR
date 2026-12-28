"""鎖定要連小動作也擋得住：刪掉或停用一個片段、改效果、停格；波紋刪除時鎖住的人不只字幕留著，他的譯文也要留著；
使用者鎖住時間的字幕，不能為了讓下一句提早開始而被縮短。"""
import copy
import os
from dataclasses import asdict

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pytest
import subtitle_core  # noqa: F401  時間規則要先由這裡載入

from tests.test_locks_hold_for_every_edit import LOCKS, app, linked_lane, project, second_track  # noqa: F401  (fixture)
from tests.test_managed_recognition_project_20261207 import opened, recognised
from twobyteasr.projects.studio_project import save_project
from twobyteasr.recognition.transcript_data import SubtitleCue
from twobyteasr.subtitle_rules.timing import pull_late_starts_to_vad_onsets
from twobyteasr.timeline.frame_hold import hold_from
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
from twobyteasr.timeline.studio_media_pool import remove_video_clip, set_video_clip_effects, set_video_clip_enabled

SMALL = {
    "delete": lambda p, track, clip: remove_video_clip(p, track, clip),
    "switch off": lambda p, track, clip: set_video_clip_enabled(p, track, clip, False),
    "effects": lambda p, track, clip: set_video_clip_effects(p, track, clip, {"blendMode": "screen"}),
}


def content(p):
    return copy.deepcopy([asdict(track) for track in (*p.video_tracks, *p.audio_tracks)])


@pytest.mark.parametrize("name", SMALL)
def test_a_clip_on_a_locked_track_is_not_touched(project, name):
    track, clip = second_track(project).id, second_track(project).clips[0].id
    free = copy.deepcopy(project)
    before = content(free)
    SMALL[name](free, track, clip)
    assert content(free) != before, "沒鎖的時候真的會改"
    second_track(project).locked = True
    before = content(project)
    with pytest.raises(ValueError, match="lock|锁定"):
        SMALL[name](project, track, clip)
    assert content(project) == before


@pytest.mark.parametrize("lock", ["second picture", "second sound"])
def test_a_locked_clip_is_not_frozen(project, lock):
    LOCKS[lock](project)
    before = content(project)
    with pytest.raises(ValueError, match="锁定"):
        hold_from(project, second_track(project).id, second_track(project).clips[0].id, 12000)
    assert content(project) == before


def said(p):
    """每一句的譯文；用複本讀，不改變工程的編輯方式。"""
    return {key: record["text"] for key, record in dict(copy.copy(p).generation_metadata)["translation_records"]["records"].items()}


def test_a_locked_persons_translations_stay_when_everyone_elses_part_is_cut(tmp_path):
    """波紋刪除整句的範圍：鎖住的人留在原地，他的譯文也要在；沒鎖的人那句連同譯文一起離開。"""
    path = save_project(recognised(7), tmp_path / "p.2byteproj")
    for locked in ("S01", "S00"):
        p = opened(path)
        p.studio_state["locked_speakers"] = [locked]                      # 時間軸上鎖軌道時，工程裡也會記下來
        rows = {cue.id: cue for cue in copy.copy(p).cues}
        middle = [cue for cue in rows.values() if cue.speaker_id == locked and 30_000 < cue.start_ms < 200_000][3]
        a, b = middle.start_ms - 3000, middle.end_ms + 3000
        inside = {key for key, cue in rows.items() if a <= cue.start_ms and cue.end_ms <= b}
        stays, goes = {key for key in inside if rows[key].speaker_id == locked}, {key for key in inside if rows[key].speaker_id != locked}
        assert stays and goes
        before = {key: said(p)[key] for key in inside}
        assert all(before.values())
        command = ripple_ranges_command(p, [(a, b)], locked_speakers=(locked,))
        assert command.caption_roots is not None, "大工程走的是快速的那條路"
        command.redo()
        for turn in range(2):
            now = {cue.id: cue for cue in copy.copy(p).cues}
            assert {(now[key].start_ms, now[key].end_ms) for key in stays} == {(rows[key].start_ms, rows[key].end_ms) for key in stays}
            assert {key: said(p)[key] for key in stays} == {key: before[key] for key in stays}
            assert not goes & now.keys() and not goes & said(p).keys()
            again = opened(save_project(p, tmp_path / f"{locked}-{turn}.2byteproj"))
            assert {key: said(again)[key] for key in stays} == {key: before[key] for key in stays}
            command.undo()
            assert {key: said(p)[key] for key in inside} == before
            command.redo()


@pytest.mark.parametrize("locked", [False, True])
def test_a_caption_with_a_locked_time_is_not_shortened_for_the_next_one(locked):
    first = SubtitleCue(1, .2, 1.39, "上一句", timing_locked=locked)
    late = SubtitleCue(2, 1.4, 2.5, "這一句")
    late.start_timing_basis = "source_segment"
    pull_late_starts_to_vad_onsets([first, late], [dict(start=1., end=2.6, detector="firered_vad", speech_verified=True)], 60)
    if locked:
        assert (first.start, first.end, late.start) == (.2, 1.39, 1.4)
    else:
        assert first.end == late.start < 1.39, "沒鎖的時候，前一句讓出來"
