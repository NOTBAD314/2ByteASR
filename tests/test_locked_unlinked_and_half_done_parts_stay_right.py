"""鎖定的軌道、解除連結的聲音、做到一半的任務、重疊的刪除範圍：每一種都要得到使用者預期的結果。"""
import copy
from types import SimpleNamespace

import pytest

import subtitle_core as core
from tests.test_a_click_takes_the_whole_linked_clip import project as linked_project  # noqa: F401  (fixture)
from tests.test_captions_find_their_place_after_every_rearrangement import arranged, cue, film
from tests.test_unfinished_task_shows_only_verified_parts import results_of, shard, task  # noqa: F401  (fixture)
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject


@pytest.fixture(autouse=True)
def app():
    from PySide6.QtWidgets import QApplication
    yield QApplication.instance() or QApplication([])


# ---- 剪輯 ----------------------------------------------------------------------------------------------

def test_captions_on_a_locked_track_survive_a_new_arrangement():
    """換了整個片段順序：沒鎖的字幕跟著畫面走，鎖定軌道上的一條都不能少、也不能動。"""
    from twobyteasr.timeline.studio_caption_timeline import remap_captions_to_sequence
    made = film(cue("a", 1000, 3000), StudioCue("title", 1500, 4000, "標題", speaker_id="S2"), cue("b", 12_000, 14_000), StudioCue("end", 50_000, 52_000, "片尾", speaker_id="S2"))
    _skipped, dropped = remap_captions_to_sequence(made, arranged(("one", 0, 60_000, 0)), arranged(("late", 10_000, 20_000, 0), ("early", 0, 10_000, 10_000)), locked={"S2"})
    assert sorted((c.id, c.start_ms, c.end_ms) for c in made.cues) == [("a", 11_000, 13_000), ("b", 2000, 4000), ("end", 50_000, 52_000), ("title", 1500, 4000)]
    assert dropped == []


@pytest.fixture
def two_sounds(linked_project):  # noqa: F811
    from twobyteasr.projects.studio_project import MediaAsset
    linked_project.media_pool = [MediaAsset(key, "video" if key == "asset" else "audio", key, duration_ms=3000) for key in ("asset", "song")]
    return linked_project


@pytest.mark.parametrize("kind", ["picture", "first sound", "second sound"])
def test_half_of_a_film_with_two_sounds_is_refused_and_nothing_changes(two_sounds, kind):
    from twobyteasr.timeline.studio_selection import ClipSelection, delete_selection_command
    before = copy.deepcopy((two_sounds.video_tracks, two_sounds.audio_tracks))
    chosen = {"picture": ClipSelection(video_ids={"v1"}, alone=True), "first sound": ClipSelection(audio_ids={"a1"}, alone=True), "second sound": ClipSelection(audio_ids={"f1"}, alone=True)}[kind]
    with pytest.raises(ValueError, match="多音轨"):
        delete_selection_command(two_sounds, chosen)
    assert (two_sounds.video_tracks, two_sounds.audio_tracks) == before


def test_deleting_an_unlinked_sound_leaves_the_picture_as_it_is(two_sounds):
    """已經分離的聲音刪掉就只是刪掉：不能回頭把那個畫面記成「聲音已關」。"""
    from twobyteasr.timeline.studio_selection import ClipSelection, delete_selection_command
    two_sounds.audio_tracks = [track for track in two_sounds.audio_tracks if track.id != "F"]
    two_sounds.av_track_groups[0].linked = False
    before = {clip.id: clip.audio_enabled for clip in two_sounds.video_tracks[0].clips}
    command = delete_selection_command(two_sounds, ClipSelection(audio_ids={"a1"}, alone=True))
    command.redo()
    assert "a1" not in {clip.id for track in two_sounds.audio_tracks for clip in track.clips}
    assert {clip.id: clip.audio_enabled for clip in two_sounds.video_tracks[0].clips} == before


@pytest.mark.parametrize("drops, ranges", [
    ([("a", "b"), ("b", "c")], [(0, 3000)]), ([("a", "c"), ("b", "b")], [(0, 3000)]), ([("a", "a"), ("b", "b")], [(0, 2000)]),
    ([("d", "d"), ("a", "a")], [(0, 1000), (5000, 6000)]), ([("a", "gone")], [])])
def test_overlapping_cuts_of_the_narration_are_made_once(drops, ranges):
    from twobyteasr.timeline.cut_compile import drop_ranges
    made = SubtitleProject(StudioMedia("", duration_ms=9000), cues=[StudioCue(key, at, at + 1000, key) for key, at in dict(a=0, b=1000, c=2000, d=5000).items()])
    made.validate()
    sheet = dict(narration=dict(drop=[dict(cues=list(pair), why="重錄") for pair in drops]))
    assert drop_ranges(made, sheet) == ranges


def test_a_new_caption_track_comes_from_the_menu_and_can_be_undone():
    from PySide6.QtGui import QUndoStack
    from twobyteasr.timeline.studio_track_delete import add_subtitle_track
    made, stack, nothing = SubtitleProject(StudioMedia("", duration_ms=9000)), QUndoStack(), lambda *_a, **_k: None
    made.validate()
    before = [speaker.id for speaker in made.speakers]
    timeline = SimpleNamespace(selected_track_header=("video", "V1"), reindex_project=nothing, setFocus=nothing, update=nothing)
    page = SimpleNamespace(project=made, undo_stack=stack, timeline=timeline, _populate_speakers=nothing, ensure_active_subtitle_renderer=nothing)
    add_subtitle_track(page)
    added, = (speaker.id for speaker in made.speakers if speaker.id not in before)
    assert timeline.selected_track_header == ("subtitle", added) and made.studio_state["speaker_track_order"][-1] == added
    stack.undo()
    assert [speaker.id for speaker in made.speakers] == before and timeline.selected_track_header == ("video", "V1")
    add_subtitle_track(SimpleNamespace(project=None, undo_stack=None))      # 還沒打開工程時按到，不能出錯


def test_resetting_every_caption_includes_the_last_one():
    from twobyteasr.caption_style.caption_group_transform import reset_group_command
    made = SubtitleProject(StudioMedia("", duration_ms=9000), cues=[StudioCue(key, n * 1000, n * 1000 + 900, key) for n, key in enumerate("abc")])
    for row in made.cues:
        row.transform = dict(position_x=.2, scale_y=1.5, rotation=10., language_layers=dict(translation=dict(position_y=.9, opacity=.5)))
    made.validate()
    before = copy.deepcopy([row.transform for row in made.cues])
    command = reset_group_command(made)
    command.redo()
    assert [row.transform for row in made.cues] == [dict(rotation=10., language_layers=dict(translation=dict(opacity=.5)))] * 3
    command.undo()
    assert [row.transform for row in made.cues] == before


# ---- 做到一半的任務 --------------------------------------------------------------------------------------

def test_the_finished_parts_of_a_task_keep_their_translations(task, monkeypatch):  # noqa: F811
    """中斷後先看已完成的部分：每一段的譯文都要在，對到自己那一句。"""
    from tests import test_unfinished_task_shows_only_verified_parts as parts
    from twobyteasr.projects.studio_project import load_project
    running, folder = task
    texts = {0: "first part", 2: "third part"}

    def translated(value):
        if isinstance(value, dict) and "translation" in value and "index" in value:
            row = str(value["cues"][0]["cue_id"])
            value["translation"] = dict(subtitle_output=dict(mode="bilingual", translation_script="zh-Hans"), translations={row: texts[value["index"]]})
        return original(value)
    original = parts._digest
    monkeypatch.setattr(parts, "_digest", translated)
    shard(folder, running, 2, "第三段")
    shard(folder, running, 0, "第一段")
    saved = load_project(results_of(running).results[0].project_path)
    assert [(row.text, saved.generation_metadata["translations"].get(row.id)) for row in saved.cues] == [("第一段", "first part"), ("第三段", "third part")]


# ---- 聲音與字幕檔 ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("kind, asked, found, expected", [
    ("mp3", None, (96_000, 6), (48_000, 2)), ("ogg", None, (96_000, 6), (48_000, 6)), ("opus", None, (44_100, 2), (48_000, 2)),
    ("mp3", None, (44_100, 1), (44_100, 1)), ("wav", None, (96_000, 6), (96_000, 6)), ("mp3", 32_000, (44_100, 2), (32_000, 2))])
def test_an_exported_sound_uses_a_format_the_file_can_hold(tmp_path, monkeypatch, kind, asked, found, expected):
    from twobyteasr.exports import audio_delivery
    source = tmp_path / "sound.wav"
    source.touch()
    monkeypatch.setattr(audio_delivery, "_source_audio_metadata", lambda *_a: dict(streams=[dict(sample_rate=str(found[0]), channels=found[1])]))
    settings = SimpleNamespace(container=kind, audio_sample_rate=asked, audio_channels=None)
    assert audio_delivery.mix_format("ffmpeg", [dict(source_path=str(source))], settings) == expected


def test_a_file_without_any_caption_block_is_reported_not_read_as_empty():
    from twobyteasr.exports.srt_codec import parse_srt
    assert parse_srt("1\n00:00:01,000 --> 00:00:02,000\n第一句\n")[1] == [] and parse_srt("\n") == ([], [])
    for broken in ("這裡沒有任何字幕\n", "1\n00:00:01.000 -> 00:00:02.000\n箭頭寫錯\n"):
        rows, problems = parse_srt(broken)
        assert rows == [] and [number for number, _why in problems] == [1]


def test_only_text_tracks_of_a_draft_are_captions():
    """剪映草稿裡也有影片和聲音軌：核對字幕時不能把那些片段算進來。"""
    import json
    from twobyteasr.exports import subtitle_formats_extra as extra
    rows = [extra.Row(0, 800, "第一句", "字幕"), extra.Row(1000, 1800, "第二句", "字幕")]
    draft = json.loads(extra.compile_jianying(rows, name="t")[0])
    segment = copy.deepcopy(next(track for track in draft["tracks"] if track["type"] == "text")["segments"][0])
    draft["tracks"].insert(0, dict(type="video", id="v", segments=[segment]))
    assert extra.verify_rows("jianying", json.dumps(draft, ensure_ascii=False), rows) == (2, [], True)


def test_a_very_slow_sentence_keeps_every_character_in_its_own_time():
    """一句四個字拖了四十秒：一個字都不能掉，每個字從自己的時間開始，顯示時間不超過上限。"""
    from twobyteasr.subtitle_rules.segmentation_profiles import current_profile
    from twobyteasr.subtitle_rules.timing import _repair_cue_on_own_timeline
    pieces = _repair_cue_on_own_timeline(core.SubtitleCue(1, 10.0, 50.0, "慢慢地說", speaker="S01"))
    assert [(piece.start, piece.text, piece.speaker) for piece in pieces] == [(10.0, "慢", "S01"), (20.0, "慢", "S01"), (30.0, "地", "S01"), (40.0, "說", "S01")]
    assert all(piece.end - piece.start <= current_profile().max_seconds + .01 for piece in pieces)
