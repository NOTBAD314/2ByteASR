"""最後一句、最後一段、最後一個字也要算：匯出不能漏掉最後一句，衝突或鎖定只發生在最後一個時也要擋下來。
（許多測試素材只有一兩項，迴圈少跑最後一圈也不會被發現。）"""
import copy

import pytest

from tests.test_locks_hold_for_every_edit import app, linked_lane, project, second_track, song_lane  # noqa: F401  (fixture)
from twobyteasr.exports.cut_interchange import to_srt
from twobyteasr.projects.studio_project import StudioCue
from twobyteasr.recognition.word_timing_provenance import estimated_word_timing
from twobyteasr.timeline import media_clipboard
from twobyteasr.timeline.studio_commands import add_cue_command
from twobyteasr.timeline.studio_selection import ClipSelection


def everything(p):
    return copy.deepcopy(p.to_dict())


def test_the_last_caption_is_in_the_handed_over_file(project):
    project.cues.append(StudioCue("end", 30000, 31000, "最後一句", speaker_id="S1"))
    project.validate()
    blocks = [block.split("\n", 2) for block in to_srt(project).strip().split("\n\n")]
    assert [(number, text) for number, _time, text in blocks] == [("1", "主持人"), ("2", "来宾"), ("3", "最後一句")]


@pytest.mark.parametrize("name", ["host", "guest"])
def test_a_new_caption_cannot_take_the_name_of_any_other(project, name):
    before = everything(project)
    with pytest.raises(ValueError, match="duplicate"):
        add_cue_command(project, StudioCue(name, 40000, 41000, "新的", speaker_id="S1"))
    assert everything(project) == before
    add_cue_command(project, StudioCue("new", 40000, 41000, "新的", speaker_id="S1")).redo()
    assert [cue.id for cue in project.cues] == ["host", "guest", "new"]


def whole(p):
    track = second_track(p)
    return ClipSelection(video_ids={clip.id for clip in track.clips}, cue_ids={"host", "guest"})


@pytest.mark.parametrize("speaker", ["S1", "S2"])
def test_a_locked_person_among_the_copied_stops_the_paste(project, speaker):
    data = media_clipboard.capture(project, whole(project))
    assert [cue.id for cue in data.cues] == ["host", "guest"]
    before = everything(project)
    with pytest.raises(ValueError, match="锁定"):
        media_clipboard.paste_command(project, data, 30000, locked=(speaker,))
    with pytest.raises(ValueError, match="锁定"):
        media_clipboard.capture(project, whole(project), locked=(speaker,))
    assert everything(project) == before
    media_clipboard.paste_command(project, data, 30000).redo()
    assert sorted(cue.start_ms for cue in project.cues) == [11000, 21000, 31000, 41000]


@pytest.mark.parametrize("which", [0, 1])
def test_a_picture_is_not_copied_without_its_locked_sound(project, which):
    track = second_track(project)
    linked_lane(project, track).locked = True
    with pytest.raises(ValueError, match="锁定"):
        media_clipboard.capture(project, ClipSelection(video_ids={track.clips[which].id}))


def spoken(moved=None):
    """一句四個字、平均分配的時間；``moved`` 那個字的時間真的量過，不在平均的位置上。"""
    words = [dict(word=char, start=1 + n * .25, end=1.25 + n * .25) for n, char in enumerate("今天很好")]
    if moved == "start":
        words[-1]["start"] += .1
    elif moved is not None:
        words[moved]["start"] += .1
    return dict(primary_source="moss_x", words=words, caption_arbitration=dict(timing_evidence=dict(independent_acoustic=False)))


@pytest.mark.parametrize("moved, estimated", [(None, True), (1, False), (2, False), ("start", False)])
def test_evenly_spread_times_are_called_an_estimate_only_when_every_word_is(moved, estimated):
    assert estimated_word_timing(spoken(moved)) is estimated
