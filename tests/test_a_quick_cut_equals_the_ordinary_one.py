"""播放頭切一刀有一條快速做法；切出來的工程、復原與重做，必須和一般做法完全一樣，而且切開不會改變任何一刻的內容。"""
import copy
import random
from dataclasses import asdict

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from tests.test_ripple_keeps_every_moment import seen, spoken
from tests.test_studio_clip_edit import add_v2, project as long_project
from twobyteasr.projects.studio_project import StudioCue, sync_linked_av_contract
from twobyteasr.timeline.frame_hold import _open_captions
from twobyteasr.timeline.razor_splice import RazorSplice
from twobyteasr.timeline.selection_scope import SelectionMode, SelectionScope
from twobyteasr.timeline.studio_clip_edit import clip_edit_command, playhead_edit_command
from twobyteasr.timeline.studio_edit_sequence import sequence_of
from twobyteasr.timeline.studio_media_pool import add_audio_clip, add_media_asset, add_video_clip


@pytest.fixture(scope="module", autouse=True)
def app():
    return QApplication.instance() or QApplication([])


def film():
    p = long_project()
    p.media_pool[0].audio_metadata["has_audio"] = True
    p.render_settings["_cue_domain"] = "timeline"
    p.cues = [StudioCue(f"c{number}", number * 3000, number * 3000 + 2500, f"第{number}句") for number in range(8)]
    second = add_v2(p)
    over = next(track for track in p.video_tracks if track.id == second)
    third = add_media_asset(p, "third.mp4", duration_ms=20000, audio_metadata={"has_audio": True})
    add_video_clip(p, second, third.asset_id, timeline_in_ms=65000)
    over.clips[0].source_out_ms, over.clips[0].timeline_out_ms = 40000, 45000
    song = add_media_asset(p, "song.wav", duration_ms=50000, video_metadata={"has_video": False}, audio_metadata={"has_audio": True})
    lane = next(lane for lane in p.audio_tracks if lane.id not in {group.audio_track_id for group in p.av_track_groups})
    lane.clips = []
    add_audio_clip(p, lane.id, song.asset_id, timeline_in_ms=2000)
    sync_linked_av_contract(p)
    p.validate()
    return p


def picture(p):
    """整個工程的媒體部分；新片段的編號每次不同，所以改用出現順序代替。"""
    names = {}

    def plain(value):
        if isinstance(value, dict):
            return {plain(key): plain(item) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [plain(item) for item in value]
        if isinstance(value, str) and (value.startswith("clip-") or value.startswith("audio-")):
            return names.setdefault(value, f"#{len(names)}")
        return value
    sequence = sequence_of(p)
    return plain([[asdict(track) for track in p.video_tracks], [asdict(track) for track in p.audio_tracks], [asdict(segment) for segment in sequence.segments], sequence.segment_lineage,
                  [asdict(group) for group in p.av_track_groups], [asdict(cue) for cue in p.cues]])


def cut(p, at, *, ordinary=False, page=None):
    with pytest.MonkeyPatch.context() as patch:
        if ordinary:
            patch.setattr(RazorSplice, "prepare_many", classmethod(lambda *_args: None))
        return playhead_edit_command(p, "split", at, page=page)


@pytest.mark.parametrize("points", [(7000,), (7000, 9000, 8000), (5001, 44999), (1000, 3599999), (70000, 6000, 65001), (1, 2, 3)], ids=str)
def test_every_cut_gives_the_same_project(points):
    quick, ordinary = film(), film()
    for at in points:
        content = {moment: (list(seen(quick, moment).values()), spoken(quick, moment)) for moment in (0, at - 1, at, at + 1, at + 700, 30000, 66000)}
        command = cut(quick, at)
        assert isinstance(command, RazorSplice), at
        command.redo()
        other = cut(ordinary, at, ordinary=True)
        assert not isinstance(other, RazorSplice)
        other.redo()
        assert content == {moment: (list(seen(quick, moment).values()), spoken(quick, moment)) for moment in content}, at
        rows = lambda p: [[(clip.source_in_ms, clip.source_out_ms, clip.timeline_in_ms, clip.timeline_out_ms, getattr(clip, "effects", None), clip.enabled) for clip in track.clips] for track in (*p.video_tracks, *p.audio_tracks)]
        assert rows(quick) == rows(ordinary), at
        assert [(s.source_in_ms, s.source_out_ms, s.timeline_in_ms, s.timeline_out_ms) for s in sequence_of(quick).segments] == [(s.source_in_ms, s.source_out_ms, s.timeline_in_ms, s.timeline_out_ms) for s in sequence_of(ordinary).segments]
        links = lambda p: [[next(track.clips.index(clip) for track in p.video_tracks for clip in track.clips if clip.id == sound.linked_video_clip_id) for sound in lane.clips if sound.linked_video_clip_id] for lane in p.audio_tracks]
        assert links(quick) == links(ordinary), at
        quick.validate()
    assert all(len({clip.id for clip in track.clips}) == len(track.clips) for track in quick.video_tracks)


def test_cuts_can_be_taken_back_and_made_again_in_any_order():
    p, stack, states = film(), QUndoStack(), []
    states.append(copy.deepcopy([p.video_tracks, p.audio_tracks, sequence_of(p).segments, sequence_of(p).segment_lineage]))
    for at in (7000, 9000, 6000, 66000):
        stack.push(cut(p, at))
        states.append(copy.deepcopy([p.video_tracks, p.audio_tracks, sequence_of(p).segments, sequence_of(p).segment_lineage]))
    order = random.Random(3)
    for _ in range(25):
        stack.setIndex(order.randint(0, 4))
        assert [p.video_tracks, p.audio_tracks, sequence_of(p).segments, sequence_of(p).segment_lineage] == states[stack.index()]


def test_each_part_remembers_where_it_was_cut_from():
    p = film()
    first = p.video_tracks[0].clips[0].id
    for at in (7000, 9000, 8000):
        cut(p, at).redo()
    a, b, c, d = [clip.id for clip in p.video_tracks[0].clips]
    family = sequence_of(p).segment_lineage
    assert a == first and family[b] == [first] and family[d] == [b, first] and family[c] == [b, first]
    ordinary = film()
    for at in (7000, 9000, 8000):
        cut(ordinary, at, ordinary=True).redo()
    ids = {clip.id: number for number, clip in enumerate(ordinary.video_tracks[0].clips)}
    mine = {clip.id: number for number, clip in enumerate(p.video_tracks[0].clips)}
    assert {ids[key]: [ids[value] for value in values] for key, values in sequence_of(ordinary).segment_lineage.items() if key in ids} == {mine[key]: [mine[value] for value in values] for key, values in family.items() if key in mine}


def faster(p):
    clip = p.video_tracks[1].clips[0]
    clip.playback_rate, clip.source_out_ms = 2.0, clip.source_in_ms + (clip.timeline_out_ms - clip.timeline_in_ms) * 2
    sync_linked_av_contract(p)


def old_format(p):
    p.render_settings.pop("_cue_domain")


def apart(p):
    from twobyteasr.timeline.studio_media_pool import detach_clip_audio
    detach_clip_audio(p, p.video_tracks[1].id, p.video_tracks[1].clips[0].id)


@pytest.mark.parametrize("prepare", [faster, old_format, apart], ids=["another speed", "old project", "sound set free"])
def test_when_the_quick_way_does_not_fit_the_ordinary_one_is_used(prepare):
    p = film()
    prepare(p)
    before = {moment: (list(seen(p, moment).values()), spoken(p, moment)) for moment in (0, 6999, 7000, 7001, 12000, 30000)}
    command = cut(p, 7000)
    assert not isinstance(command, RazorSplice)
    counts = [len(track.clips) for track in p.video_tracks]
    command.redo()
    assert [len(track.clips) for track in p.video_tracks] == [count + 1 for count in counts]
    for moment, (pictures, words) in before.items():
        now = list(seen(p, moment).values())
        assert [(asset, pytest.approx(at, abs=1)) for asset, at in now] == pictures and spoken(p, moment) == words, moment
    command.undo()
    assert [len(track.clips) for track in p.video_tracks] == counts


def test_locked_tracks_and_edges_are_not_cut():
    p = film()
    p.video_tracks[1].locked = True
    cut(p, 7000).redo()
    assert [len(track.clips) for track in p.video_tracks] == [2, 2]
    with pytest.raises(ValueError):
        cut(p, 7000)                                                                          # 剛好在接縫上
    with pytest.raises(ValueError):
        cut(p, 0)
    with pytest.raises(ValueError):
        clip_edit_command(p, p.video_tracks[1].id, "split", clip_id=p.video_tracks[1].clips[0].id, time_ms=20000)


def test_a_cut_prepared_for_another_state_is_refused():
    p = film()
    late = cut(p, 7000)
    cut(p, 9000).redo()
    before = picture(p)
    with pytest.raises(ValueError):
        late.redo()
    assert picture(p) == before


# ---------------------------------------------------------------- 插入定格：字幕與每個字的時間

def test_words_after_the_held_moment_move_and_the_one_being_said_stays_longer():
    p = long_project()
    p.render_settings["_cue_domain"] = "timeline"
    words = [dict(text="前", start_ms=1000, end_ms=1400), dict(text="中", start_ms=1400, end_ms=1900), dict(text="後", start_ms=1900, end_ms=2300)]
    p.cues = [StudioCue("over", 0, 900, "已經說完"), StudioCue("edge", 500, 1500, "剛好說完"), StudioCue("now", 1000, 2300, "前中後"), StudioCue("next", 1500, 2600, "剛好開始"), StudioCue("held", 1200, 2000, "關閉波紋", speaker_id="S9")]
    p.validate()
    p.studio_state["term_word_overrides"] = {"now": dict(text="前中後", words=copy.deepcopy(words), alignment_provenance="manual")}
    _open_captions(p, 1500, 2000, {"S9"})
    times = {cue.id: (cue.start_ms, cue.end_ms) for cue in p.cues}
    assert times == {"over": (0, 900), "edge": (500, 1500), "now": (1000, 4300), "next": (3500, 4600), "held": (1200, 2000)}
    moved = p.studio_state["term_word_overrides"]["now"]["words"]
    assert [(word["start_ms"], word["end_ms"]) for word in moved] == [(1000, 1400), (1400, 3900), (3900, 4300)]


# ---------------------------------------------------------------- 選取範圍

def test_every_kind_of_selection_names_the_same_captions():
    names = [f"c{number}" for number in range(6)]
    everything = SelectionScope.all(6, "c2")
    assert everything.count() == 6 and everything.materialize(names) == names and everything.contains("anything") and everything.active_id == "c2"
    some = SelectionScope.row_range(4, 2, active_id="c3")
    assert (some.row_start, some.row_end, some.count()) == (2, 4, 3) and some.materialize(iter(names)) == ["c2", "c3", "c4"]
    assert [some.contains("x", row=row) for row in range(6)] == [False, False, True, True, True, False] and not some.contains("c3")
    one = SelectionScope.row_range(0, 0)
    assert one.count() == 1 and one.materialize(names) == ["c0"] and one.contains("c0", row=0)
    chosen = SelectionScope.explicit(["c5", "", "c1", "c5"], "c1")
    assert chosen.count() == 2 and chosen.active_id == "c1" and chosen.materialize(names) == ["c1", "c5"] and chosen.contains("c5") and not chosen.contains("c0") and not chosen.contains("")
    assert SelectionScope.explicit(["c5", "c1"], "c9").active_id == "c5" and SelectionScope.explicit(["c5"]).with_active("c0").active_id == "c0"
    for nothing in (SelectionScope.empty(), SelectionScope.explicit([]), SelectionScope.explicit(["", ""], "c1")):
        assert nothing.mode is SelectionMode.EMPTY and nothing.count() == 0 and nothing.materialize(names) == [] and not nothing.contains("c1", row=0) and nothing.active_id == ""
    assert SelectionScope.all(-3).count() == 0
