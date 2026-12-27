"""加入素材、貼上、切句、做靜止畫面：放不下或已經不存在的，要說清楚並且什麼都不改；放得下的剛好落在該在的位置。"""
import copy
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import numpy as np
import pytest

from tests.test_polishing_a_translation_never_loses_a_line import Editor, film as spoken, refine, texts
from tests.test_studio_av_placement import _asset, app, project  # noqa: F401  (fixture)
from twobyteasr.projects.studio_project import StudioCue
from twobyteasr.recognition.cue_word_alignment import AlignedWord
from twobyteasr.timeline.freeze_frame import freeze_asset, frame_pixels, is_freeze
from twobyteasr.timeline.media_clipboard import capture, paste_command
from twobyteasr.timeline.studio_selection import ClipSelection
from twobyteasr.timeline.source_selection import SourceSelection, plan_source_insert
from twobyteasr.timeline.studio_media_pool import add_video_clip, apply_placement, create_video_track, placement_plan
from twobyteasr.timeline.studio_timing import SplitBlocked, describe_split, word_safe_position
from twobyteasr.timeline.studio_transitions import set_transition


def everything(project):
    return copy.deepcopy((project.video_tracks, project.audio_tracks, project.av_track_groups, project.cues, project.studio_state))


# ---- 加入素材 ----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("mode", ["video", "av", "audio"])
def test_a_source_only_goes_where_that_time_is_free(project, mode):
    """拖到有東西的時間就說重疊，剛好接在前後則可以；整個過程工程不變。"""
    asset = _asset(project, "clip.mp4")
    track = create_video_track(project)
    clip = add_video_clip(project, track.id, asset, timeline_in_ms=10_000)
    sound = next(lane for lane in project.audio_tracks if any(item.linked_video_clip_id == clip.id for item in lane.clips))
    selection = SourceSelection.capture(project, asset, mode)
    targets = dict(video_target=track.id) if mode != "audio" else dict(audio_target=sound.id)
    before = everything(project)
    for start in (5001, 7000, 10_000, 12_000, 14_999):
        with pytest.raises(ValueError, match="重叠"):
            plan_source_insert(project, selection, start, **targets)
    for start in (0, 5000, 15_000):
        plan = plan_source_insert(project, selection, start, **targets)
        assert (plan["start_ms"], plan["end_ms"]) == (start, start + 5000)
        assert (plan["video_track_id"], plan["audio_track_id"]) == (("new" if mode == "audio" else track.id), ("new" if mode == "video" else sound.id))
    with pytest.raises(ValueError, match="请选择视频轨道|请选择音频轨道"):
        plan_source_insert(project, selection, 0, video_target="不在了", audio_target="不在了")
    assert everything(project) == before


# ---- 貼上片段 ----------------------------------------------------------------------------------------------------

def test_pasting_onto_a_track_that_is_gone_changes_nothing(project):
    song = _asset(project, "song.wav")
    apply_placement(project, placement_plan(project, song, timeline_in_ms=0))
    song = next(clip for lane in project.audio_tracks for clip in lane.clips if clip.asset_id == song)
    track = create_video_track(project)
    picture = add_video_clip(project, track.id, _asset(project, "clip.mp4"), timeline_in_ms=70_000)
    before = everything(project)
    with pytest.raises(ValueError, match="目标音轨已不存在"):
        paste_command(project, capture(project, ClipSelection(set(), {song.id}, set())), 100_000, target=("audio", "不在了"))
    with pytest.raises(ValueError, match="目标视频轨已不存在"):
        paste_command(project, capture(project, ClipSelection({picture.id}, set(), set())), 100_000, target=("video", "不在了"))
    assert everything(project) == before


# ---- 轉場 --------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("media", ["subtitle", "", "av"])
def test_a_transition_only_exists_between_pictures_or_sounds(project, media):
    before = everything(project)
    with pytest.raises(ValueError, match="转场仅适用于视频或音频"):
        set_transition(project, media, "V1", duration_ms=300)
    assert everything(project) == before


# ---- 切句 --------------------------------------------------------------------------------------------------------

def test_a_line_too_short_to_cut_in_two_is_not_cut():
    """兩半都至少要 50 毫秒：剛好夠的切在中間，短一點點就說太短。"""
    enough, short = StudioCue("a", 1000, 1100, "兩半"), StudioCue("b", 1000, 1050, "兩半")
    for at in (0, 1000, 1050, 1100, 9999):
        cut = describe_split(enough, at, alignment=((), "none"))
        assert (cut.split_ms, cut.left_text, cut.right_text) == (1050, "兩", "半")
        blocked = describe_split(short, at, alignment=((), "none"))
        assert isinstance(blocked, SplitBlocked) and blocked.reason == "too_short"
    alone = describe_split(StudioCue("c", 0, 5000, "字"), 2000, alignment=((), "none"))
    assert isinstance(alone, SplitBlocked) and alone.reason == "single_character"


def test_a_cut_after_every_word_has_begun_is_refused_and_one_before_the_last_is_not():
    """切點在最後一個字開口之後，右邊就沒有字了；在它開口之前，右邊就是那個字。"""
    cue = StudioCue("a", 0, 3000, "一二三")
    words = tuple(AlignedWord(text, index, index + 1, index * 1000, index * 1000 + 600, "e") for index, text in enumerate("一二三"))
    cut = lambda at: describe_split(cue, at, alignment=(words, "measured"))
    assert (cut(1700).left_text, cut(1700).right_text, cut(1700).split_ms) == ("一二", "三", 1700)
    assert (cut(2000).left_text, cut(2000).right_text) == ("一二", "三")
    for at in (2001, 2500, 2950):
        assert isinstance(cut(at), SplitBlocked) and cut(at).reason == "after_last_word_onset"
    single = describe_split(StudioCue("b", 0, 3000, "hello"), 1500, alignment=((AlignedWord("hello", 0, 5, 100, 2000, "e"),), "measured"))
    assert isinstance(single, SplitBlocked) and single.reason == "after_last_word_onset"


def test_a_cut_through_a_sound_moves_to_its_end_when_both_halves_still_fit():
    """切在字的聲音中間時移到那個字唸完；右半因此剛好只剩 50 毫秒仍可以，再少就留在原處。"""
    for onset, expected in ((950, 950), (951, 500)):
        words = (AlignedWord("一", 0, 1, 0, onset, "e"), AlignedWord("二", 1, 2, onset, 1000, "e"))
        cut = describe_split(StudioCue("a", 0, 1000, "一二"), 500, alignment=(words, "measured"))
        assert (cut.split_ms, cut.left_text, cut.right_text) == (expected, "一", "二")


@pytest.mark.parametrize("text, asked, expected", [
    ("hello brave world", 7, 5), ("hello brave world", 10, 11), ("hello brave world", 5, 5), ("hello brave world", 6, 6), ("你好世界", 2, 2),
    ("說 hello 嗎", 4, 1), ("hello   world", 3, 5), ("unbroken", 3, 3), ("one two", 0, 0), ("one two", 7, 7), (" lead word", 3, 5),
    ("hello你好 world", 5, 5), ("one two ", 7, 7)])
def test_an_estimated_cut_never_lands_inside_a_word(text, asked, expected):
    assert word_safe_position(text, asked) == expected
    left, right = text[:expected], text[expected:]
    assert left + right == text


# ---- 靜止畫面 ----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("shape", [(0, 8, 4), (8, 0, 4), (8, 8, 3), (8, 8), (8193, 2, 4), (2, 8193, 4)])
def test_an_unusable_picture_is_refused_and_leaves_no_file(tmp_path, shape):
    with pytest.raises(ValueError, match="静止帧的画面无效"):
        freeze_asset(np.zeros(shape, np.uint8), directory=tmp_path)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("shape", [(9, 7, 4), (16, 8192, 4), (2, 2, 4)])
def test_a_frozen_picture_shows_exactly_those_pixels(tmp_path, shape):
    """靜止畫面存成檔案再讀出來，每個像素都一樣（奇數邊去掉一格）；相同的畫面只存一份，不留半成品。"""
    pixels = np.random.default_rng(3).integers(0, 256, shape, np.uint8)
    pixels[..., 3] = 255
    first, second = (freeze_asset(pixels, source_name="片.mp4", source_ms=61_250, directory=tmp_path) for _ in range(2))
    kept = pixels[:shape[0] & ~1, :shape[1] & ~1]
    assert np.array_equal(frame_pixels(first.canonical_source, 0)[0], kept)
    assert first.canonical_source == second.canonical_source and first.asset_id != second.asset_id and len(list(tmp_path.iterdir())) == 1
    assert is_freeze(first) and "01:01.250" in first.display_name and (first.video_metadata["width"], first.video_metadata["height"]) == kept.shape[1::-1]


def test_a_frozen_picture_that_cannot_be_kept_leaves_nothing_behind(tmp_path, monkeypatch):
    def full(*_args):
        raise OSError("磁碟滿了")
    monkeypatch.setattr("twobyteasr.timeline.freeze_frame.os.replace", full)
    with pytest.raises(OSError, match="磁碟滿了"):
        freeze_asset(np.full((8, 8, 4), 255, np.uint8), directory=tmp_path)
    assert not list(tmp_path.iterdir())


# ---- 上次潤色過的譯文 --------------------------------------------------------------------------------------------

def test_a_spoiled_saved_polish_is_not_shown():
    """記著的潤色結果壞掉了（變成空白、數字不對），就重新潤色，不能直接拿來用。"""
    cache = {}
    refine(spoken(6), Editor(), cache=cache)
    saved = [key for key in cache if key.startswith("refine:")]
    assert len(saved) == 6
    for number, key in enumerate(saved):
        cache[key] = {**cache[key], "text": "   " if number % 2 else "润色99999"}
    again = Editor()
    assert texts(refine(spoken(6), again, cache=cache)) == {number: f"润色{number}" if number % 2 else f"直译{number}" for number in range(6)}
    assert sorted(again.number(row) for body in again.of("reflect") for row in body["items"]) == list(range(6))
