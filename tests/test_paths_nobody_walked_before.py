"""以前完全沒有測試走過的產品路徑：匯出寫不進去時要停下來、錯誤的匯出範圍要擋下、
編輯被拒絕時專案不變、刪除之後選到旁邊那一條、過長的字幕分窗後一個字都不少。"""
import copy
import math
import threading
import time
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

import subtitle_core  # noqa: F401  先載入相容介面，之後的匯入順序才成立
from twobyteasr.projects.studio_project import AudioClip, AudioTrack, StudioCue, StudioMedia, SubtitleProject


@pytest.fixture(scope="module", autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


def project(*cues, duration=60_000):
    made = SubtitleProject(media=StudioMedia(path="talk.mp4", duration_ms=duration), cues=list(cues))
    made.validate()
    made.render_settings["_cue_domain"] = "timeline"
    return made


def three():
    return project(*(StudioCue(name, i * 3000, i * 3000 + 2000, f"第{name}句", speaker_id="S1")
                     for i, name in enumerate("abcd")))


# ---- 匯出 -------------------------------------------------------------------------------------

def export_job(tmp_path, **values):
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings
    graph = dict(media_pool=[], video_tracks=[dict(id="V1", clips=[])], width=64, height=36, fps=10, duration_ms=2000)
    return RenderJob("", "", str(tmp_path / "out.mkv"),
                     RenderSettings(width=64, height=36, fps=10, audio_codec="none"),
                     **dict(dict(duration_seconds=2, video_graph=graph), **values))


def compose(job, sink):
    from twobyteasr.exports import video_export
    return video_export._compose_frames(job, video_export._composition_plan("ffmpeg", job, indexes={}), sink, preview=False)


def test_every_picture_of_the_range_is_handed_over_once(tmp_path):
    sizes = []
    compose(export_job(tmp_path), lambda data: sizes.append(len(bytes(data))))
    assert sizes == [64 * 36 * 4] * 20


def test_a_full_disk_stops_the_export_instead_of_dropping_pictures(tmp_path):
    """編碼器或硬碟收不下影格時，不可以安靜地少寫幾格還說完成。"""
    written = []

    def full(data):
        if len(written) == 3:
            raise OSError(28, "No space left on device")
        written.append(len(data))

    with pytest.raises(OSError, match="No space left"):
        compose(export_job(tmp_path), full)
    assert len(written) == 3
    assert not [t for t in threading.enumerate() if t.name == "studio-compose-writer" and t.is_alive()]


@pytest.mark.parametrize("field, value", [
    ("start_seconds", math.nan), ("start_seconds", math.inf), ("start_seconds", -0.5), ("start_seconds", "開頭"),
    ("duration_seconds", math.nan), ("duration_seconds", math.inf), ("duration_seconds", 0), ("duration_seconds", -1),
])
def test_an_impossible_export_range_is_refused_before_anything_runs(tmp_path, field, value):
    from twobyteasr.exports.studio_render import validate_export_config
    with pytest.raises(ValueError, match=field):
        validate_export_config(export_job(tmp_path, **{field: value}))


@pytest.mark.parametrize("values", [dict(start_seconds=None, duration_seconds=None),
                                    dict(start_seconds=0, duration_seconds=.04), dict(start_seconds=3.5)])
def test_a_whole_film_and_a_single_picture_are_valid_ranges(tmp_path, values):
    from twobyteasr.exports.studio_render import validate_export_config
    validate_export_config(export_job(tmp_path, **values))


# ---- 音訊片段 ---------------------------------------------------------------------------------

def with_sound(*clips, locked=False):
    made = project()
    for clip in clips:
        clip.asset_id = made.media_pool[0].asset_id
    made.audio_tracks.append(AudioTrack("A9", "音效", clips=list(clips), locked=locked))
    return made


def sound(name="fx", source=(0, 4000), at=(1000, 5000)):
    return AudioClip(name, "asset", source[0], source[1], at[0], at[1])


def lane(made, name="A9"):
    return next(t for t in made.audio_tracks if t.id == name)


def test_a_slowed_sound_is_not_cut_where_no_sound_would_be_left():
    """慢放的音效：時間軸上看得到的位置，來源可能連一毫秒都分不出來。"""
    from twobyteasr.timeline.studio_clip_edit import split_audio_command
    made = with_sound(sound(source=(0, 10), at=(0, 1000)))
    before = copy.deepcopy(made.audio_tracks)
    for point in (10, 990):
        with pytest.raises(ValueError, match="切点过于贴近片段边界"):
            split_audio_command(made, "A9", "fx", point)
    assert made.audio_tracks == before


@pytest.mark.parametrize("point", [1000, 5000, 400, 6000])
def test_a_sound_is_not_cut_at_or_outside_its_own_edges(point):
    from twobyteasr.timeline.studio_clip_edit import split_audio_command
    made = with_sound(sound())
    with pytest.raises(ValueError, match="切点必须位于音频片段内部"):
        split_audio_command(made, "A9", "fx", point)


def test_a_volume_curve_only_goes_to_a_track_that_exists_and_is_open():
    from twobyteasr.timeline.audio_keyframes import GainCurve, replace_curve_command, track_curve
    curve = GainCurve.from_rows([(0, 0.), (1000, -6., "smooth")])
    made = with_sound(sound())
    state = copy.deepcopy(made.studio_state)
    for track, kind in (("A77", "manual"), ("A9", "不存在的包络")):
        with pytest.raises(ValueError, match="找不到要编辑的音轨或包络"):
            replace_curve_command(made, track, kind, curve)
    assert made.studio_state == state
    lane(made).locked = True
    with pytest.raises(ValueError, match="解锁"):
        replace_curve_command(made, "A9", "manual", curve)
    lane(made).locked = False
    command = replace_curve_command(made, "A9", "manual", curve)
    command.redo()
    assert len(track_curve(made, "A9").points) == 2
    command.undo()
    assert not track_curve(made, "A9").points


def test_a_sound_lane_is_free_only_where_nothing_plays():
    from twobyteasr.timeline.studio_media_pool import audio_lane_is_free
    made = with_sound(sound(at=(1000, 5000)))
    free = lambda a, b, name="A9": audio_lane_is_free(made, name, a, b)
    assert free(0, 1000) and free(5000, 6000)                    # 剛好接著不算重疊
    assert not free(0, 1001) and not free(4999, 6000) and not free(2000, 3000) and not free(0, 9000)
    assert not free(0, 1000, "沒有這一軌")
    lane(made).locked = True
    assert not free(0, 1000)
    lane(made).locked = False
    lane(made).stream_ordinal = 0                                # 影片自帶的聲音軌不收外來音檔
    assert not free(0, 1000)


# ---- 字幕編輯 ---------------------------------------------------------------------------------

def test_a_batch_replacement_refuses_a_caption_that_is_gone():
    from twobyteasr.timeline.studio_commands import BatchReplaceTextCommand
    made = three()
    with pytest.raises(KeyError):
        BatchReplaceTextCommand(made, {"a": "改過", "已經刪掉的": "改過"})
    assert [c.text for c in made.cues] == ["第a句", "第b句", "第c句", "第d句"]


def test_a_damaged_translation_table_does_not_block_typing_a_translation():
    from twobyteasr.timeline.studio_commands import SetCueTranslationCommand
    made = three()
    made.generation_metadata["translations"] = ["損壞"]
    command = SetCueTranslationCommand(made, "b", "Second")
    command.redo()
    assert made.generation_metadata["translations"] == {"b": "Second"}
    command.undo()
    assert not made.generation_metadata["translations"].get("b")


@pytest.mark.parametrize("gone, then", [("a", "b"), ("b", "c"), ("d", "c")])
def test_after_a_replacement_the_neighbour_is_selected(gone, then):
    """選取的那一條消失後，選取要留在原位置的下一條；最後一條消失就選新的最後一條。"""
    from twobyteasr.projects.studio_runtime_state import state_for
    from twobyteasr.timeline.studio_commands import ReplaceCuesCommand
    made = three()
    state_for(made).selected_cue_id = gone
    ReplaceCuesCommand(made, [c for c in made.cues if c.id != gone], "整理字幕").redo()
    assert state_for(made).selected_cue_id == then


def test_moving_one_language_of_a_bilingual_caption_is_refused():
    from twobyteasr.caption_style.scoped_style import style_patch_command
    made = three()
    made.generation_metadata["translations"] = {"b": "Second"}
    styles = copy.deepcopy(made.styles)
    for layer in ("original", "translation"):
        with pytest.raises(ValueError):
            style_patch_command(made, ["b"], {"position_x": .3}, layer=layer)
    assert made.styles == styles and [c.style_id for c in made.cues] == [c.style_id for c in three().cues]
    assert style_patch_command(made, ["b"], {"position_x": .3}, layer="group") is not None
    assert style_patch_command(made, ["a"], {"position_x": .3}, layer="original") is not None


def test_a_selection_of_rows_becomes_exactly_those_rows():
    from twobyteasr.timeline.selection_scope import SelectionScope
    from twobyteasr.timeline.studio_timing import CueSelectionModel
    ids = list("abcdef")
    model = CueSelectionModel()
    assert model.materialize(ids) == []
    model.set_scope(SelectionScope.row_range(1, 3, active_id="b"))
    assert model.materialize(ids) == ["b", "c", "d"] and model.selected_count() == 3
    model.set_scope(SelectionScope.all(6))
    assert model.materialize(ids) == ids
    model.set_scope(SelectionScope.explicit(["e", "a"]))
    assert model.materialize(ids) == ["a", "e"] and model.selected_count() == 2


# ---- 文字 -------------------------------------------------------------------------------------

def refine_range(text, legal):
    from twobyteasr.subtitle_rules.sentence_refine_ranges import RefineRange
    cue = StudioCue("long", 0, 60_000, text, speaker_id="S1")
    return RefineRange(cue, [cue], {f"p{i}": i for i in legal}, "long", 0)


def test_a_very_long_caption_is_sent_in_windows_that_lose_nothing():
    from twobyteasr.subtitle_rules.sentence_refine_ranges import request_windows
    text = "".join(chr(0x4E00 + i % 500) for i in range(3000))
    legal = list(range(9, 2999, 10))
    unit = refine_range(text, legal)
    windows = request_windows([unit], "zh")
    assert len(windows) >= 3
    assert "".join(w.cue.text for w in windows) == text
    assert all(len(w.cue.text) <= 1200 for w in windows)
    assert [w.char_start for w in windows] == [sum(len(x.cue.text) for x in windows[:i]) for i in range(len(windows))]
    assert {w.owner_id for w in windows} == {"long"} and len({w.cue.id for w in windows}) == len(windows)
    inner = {name: w.char_start + index for w in windows for name, index in w.candidates.items()}
    edges = {w.char_start - 1 for w in windows[1:]}
    assert inner == {f"p{i}": i for i in legal if i not in edges}
    assert unit.cue.text == text and unit.candidates == {f"p{i}": i for i in legal}


def test_a_long_caption_without_a_legal_edge_stays_whole():
    from twobyteasr.subtitle_rules.sentence_refine_ranges import request_windows
    unit = refine_range("字" * 2500, [10, 2490])
    assert request_windows([unit], "zh") == [unit]


def test_a_name_that_only_sounds_similar_is_offered_and_others_are_not():
    from twobyteasr.subtitle_rules.correction_safety import nearby_glossary_candidates
    names = ["洛克王国", "！？", "", "星穹铁道"]
    assert nearby_glossary_candidates("今天玩洛克忘国", names) == ["洛克王国"]
    assert nearby_glossary_candidates("今天天气很好", names) == []
    assert nearby_glossary_candidates("……", names) == []


# ---- 背景工作讓路 ------------------------------------------------------------------------------

def test_a_waiting_background_job_starts_only_after_playback_stops():
    from twobyteasr.system.resource_governor import ResourceGovernor, ResourceKind
    governor = ResourceGovernor(background_limit=1)
    order, inside = [], threading.Event()
    busy = governor.lease(ResourceKind.EXPORT)
    assert busy.__enter__() is True

    def draw():
        with governor.lease(ResourceKind.WAVEFORM) as allowed:
            order.append(("wave", allowed, governor.snapshot().playback))
            inside.set()

    worker = threading.Thread(target=draw, daemon=True)
    worker.start()                      # 等前一個背景工作
    time.sleep(.15)
    governor.set_playback(True)         # 等待途中開始播放
    busy.__exit__(None, None, None)
    assert not inside.wait(.4)          # 有空位了，但正在播放：仍要讓路
    governor.set_playback(False)
    assert inside.wait(5)
    worker.join(5)
    assert order == [("wave", True, False)]
    assert not any(governor.snapshot().active.values())
