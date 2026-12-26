"""選了哪些東西，刪除、移動、複製就只動那些；其他片段、聲音與字幕一點都不變。

把畫面片段（連同它的聲音）、獨立配樂、兩位說話人的字幕任意組合起來選取，逐一驗證。
"""
from itertools import chain, combinations

import pytest
from PySide6.QtWidgets import QApplication

from tests.test_locks_hold_for_every_edit import linked_lane, project, second_track, song_lane  # noqa: F401  (fixture)
from twobyteasr.timeline.studio_selection import (
    ClipSelection, copy_selection_command, delete_selection_command, move_selection_command)

ITEMS = ("first clip", "second clip", "song", "host", "guest")
PICKS = [set(pick) for pick in chain.from_iterable(combinations(ITEMS, size) for size in range(1, 6))]


@pytest.fixture(scope="module", autouse=True)
def app():
    return QApplication.instance() or QApplication([])


def parts(p):
    """{名稱: 這個東西包含的每個片段與字幕編號}。"""
    clips, sounds = second_track(p).clips, linked_lane(p, second_track(p)).clips
    pair = [{clip.id, next(sound.id for sound in sounds if sound.linked_video_clip_id == clip.id)} for clip in clips]
    return {"first clip": pair[0], "second clip": pair[1], "song": {song_lane(p).clips[0].id}, "host": {"host"}, "guest": {"guest"}}


def contents(p):
    """{編號: (在哪條軌道, 開始, 結束, 內容)}。"""
    found = {}
    for track in (*p.video_tracks, *p.audio_tracks):
        for clip in track.clips:
            found[clip.id] = (track.id, clip.timeline_in_ms, clip.timeline_out_ms,
                              (clip.asset_id, clip.source_in_ms, clip.source_out_ms))
    for cue in p.cues:
        found[cue.id] = (cue.speaker_id, cue.start_ms, cue.end_ms, cue.text)
    return found


def shifted(row, delta):
    return row[0], row[1] + delta, row[2] + delta, row[3]


def select(p, pick):
    """使用者點選畫面片段時只點到畫面；連動的聲音要由產品自己帶上。"""
    clips = second_track(p).clips
    return ClipSelection(
        video_ids={clips[n].id for n, name in enumerate(ITEMS[:2]) if name in pick},
        audio_ids={song_lane(p).clips[0].id} if "song" in pick else set(),
        cue_ids=pick & {"host", "guest"})


def run(p, command):
    before = contents(p)
    command.redo()
    after = contents(p)
    command.undo()
    assert contents(p) == before
    return after


@pytest.mark.parametrize("pick", PICKS, ids="+".join)
def test_delete_move_and_copy(project, pick):
    before = contents(project)
    chosen = set().union(*(parts(project)[name] for name in pick))

    after = run(project, delete_selection_command(project, select(project, pick)))
    assert after == {key: row for key, row in before.items() if key not in chosen}

    after = run(project, move_selection_command(project, select(project, pick), 1500))
    assert after == {key: shifted(row, 1500) if key in chosen else row for key, row in before.items()}

    after = run(project, copy_selection_command(project, select(project, pick), 30000))
    assert {key: after.get(key) for key in before} == before
    copies = sorted(repr(row) for key, row in after.items() if key not in before)
    assert copies == sorted(repr(shifted(before[key], 30000)) for key in chosen)


@pytest.mark.parametrize("pick", PICKS, ids="+".join)
def test_locked_song_and_guest_are_left_out(project, pick):
    lane = song_lane(project)
    lane.locked = True
    before = contents(project)
    free = set().union(*(parts(project)[name] for name in pick - {"song", "guest"}))
    actions = (lambda: delete_selection_command(project, select(project, pick), locked_speakers={"S2"}),
               lambda: move_selection_command(project, select(project, pick), 1500, locked_speakers={"S2"}),
               lambda: copy_selection_command(project, select(project, pick), 30000, locked_speakers={"S2"}))
    if not free:
        for action in actions:
            with pytest.raises(ValueError):
                action()
        assert contents(project) == before
        return
    deleted, moved, copied = (run(project, action()) for action in actions)
    assert deleted == {key: row for key, row in before.items() if key not in free}
    assert moved == {key: shifted(row, 1500) if key in free else row for key, row in before.items()}
    assert {key: copied.get(key) for key in before} == before
    assert sorted(repr(row) for key, row in copied.items() if key not in before) == sorted(
        repr(shifted(before[key], 30000)) for key in free)
