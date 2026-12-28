"""移動、定格、轉場、重試：跟著一起變的部分要同步，沒完成的提醒要在真的完成後才消失。"""
import copy

import pytest

import subtitle_core  # noqa: F401
from tests.test_frame_hold_20261216 import film, needs_ffmpeg, project as filmed  # noqa: F401  (fixtures)
from twobyteasr.projects.studio_project import MediaAsset, StudioCue, StudioMedia, SubtitleProject


@pytest.fixture(autouse=True)
def app():
    from PySide6.QtWidgets import QApplication
    yield QApplication.instance() or QApplication([])


# ---- 畫面 ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("direction, wide, tall", [("vertical", False, True), ("horizontal", True, False)])
def test_a_stretch_transition_pulls_in_the_direction_that_was_chosen(direction, wide, tall):
    from twobyteasr.timeline.studio_transitions import normalize_look, transition_effect
    look = normalize_look(dict(id="stretch", direction=direction, intensity=1.))
    rows = [dict(start_ms=0, end_ms=1000, role="out", curve="look", look=look, transition_id="t")]
    drawn = transition_effect(rows, 400)
    assert (drawn["sx"] > 1.05, drawn["sy"] > 1.05, drawn["blur_x"] > 0, drawn["blur_y"] > 0) == (wide, tall, wide, tall)
    start = transition_effect(rows, 0)
    assert (start["sx"], start["sy"], start["opacity"]) == (1., 1., 1.)


@needs_ffmpeg
def test_a_held_picture_keeps_every_effect_as_it_looked(filmed, tmp_path):  # noqa: F811
    """定格那一刻：每個效果停在當下的樣子（強度、開關、參數都在），不再隨時間變。"""
    from twobyteasr.timeline.frame_hold import insert_hold
    from twobyteasr.timeline.video_keyframes import CATALOG, sampled_effects
    name, preset = next((key, item) for key, item in CATALOG.items() if item.parameters and all(hasattr(field, "minimum") and field.minimum != field.maximum for field in item.parameters))
    field = preset.parameters[0]
    clip = filmed.video_tracks[0].clips[0]
    clip.effects = dict(fxStack=[dict(source_keys={field.key: [[0, field.minimum, "linear"], [4000, field.maximum, "linear"]]}, start_ms=0, end_ms=6000, id=name, params={}, enabled=True)])
    wanted = {key: value for key, value in sampled_effects(clip.effects, 2000)["fxStack"][0].items() if key not in ("source_keys", "start_ms", "end_ms")}
    assert wanted["params"][field.key] not in (field.minimum, field.maximum) and wanted["enabled"] is True
    command = insert_hold(filmed, filmed.video_tracks[0].id, clip.id, 2000, directory=tmp_path / "held")
    command.redo()
    held, = (item for item in filmed.video_tracks[0].clips if item.timeline_in_ms == 2000)
    assert held.effects["fxStack"] == [wanted]


# ---- 下載的字幕 ------------------------------------------------------------------------------------------

def test_a_punctuation_mark_in_downloaded_captions_is_not_a_word():
    from twobyteasr.timeline.link_timing import onset_words
    text = "So — here we go"
    marks = [(0, 2, 1000), (3, 4, 1300), (5, 9, 1600), (10, 12, 2000), (13, 15, 2400)]
    anchors = [dict(char_start=a, char_end=b, start_ms=at) for a, b, at in marks]
    words = onset_words(text, anchors, 1000, 3000, "e")
    assert [(row["text"], row["start_ms"], row["end_ms"]) for row in words] == [("So", 1000, 1600), ("here", 1600, 2000), ("we", 2000, 2400), ("go", 2400, 3000)]


@pytest.mark.parametrize("moved", [-500, 0, 2500])
def test_the_parts_of_a_downloaded_caption_move_with_it(moved):
    """整條字幕移動後，下載來的每一小段起點和終點都要一起移，不能只移一邊。"""
    from twobyteasr.timeline.link_timing import cue_start_anchors
    cue = StudioCue("a", 1000 + moved, 3000 + moved, "one two")
    made = SubtitleProject(StudioMedia("", duration_ms=9000), cues=[cue])
    rows = [dict(char_start=0, char_end=3, text="one", start_ms=1000, end_ms=1900, precision="segment_interval"), dict(char_start=4, char_end=7, text="two", start_ms=2000, end_ms=2900, precision="segment_interval")]
    made.studio_state["caption_timeline"] = dict(version=1, instances=dict(a=dict(anchor_base_text="one two", anchor_base_interval=[1000, 3000], segment_anchors=rows)))
    assert [(row["start_ms"], row["end_ms"]) for row in cue_start_anchors(made, cue)] == [(1000 + moved, 1900 + moved), (2000 + moved, 2900 + moved)]


# ---- 聲音 ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("mapping, audio, origin", [(dict(audio_start_ms=40., sample_timeline_origin_ms=100.), 3040., 3100.), (dict(audio_start_ms=40.), 3040., 3040.), ({}, 3000., 3000.)])
def test_the_waveform_of_a_later_dub_starts_where_the_dub_starts(tmp_path, mapping, audio, origin):
    """檔案裡第二條配音從第 3 秒才開始：波形也要從第 3 秒畫起，原本量到的偏移要保留。"""
    from twobyteasr.timeline.audio_stream_lanes import stream_time_mapping
    path = str(tmp_path / "a.mkv")
    made = SubtitleProject(StudioMedia(path, duration_ms=9000))
    streams = [dict(index=1, ordinal=0, start_ms=0.), dict(index=2, ordinal=1, start_ms=3000.)]
    made.media_pool = [MediaAsset("m", path, duration_ms=9000, audio_metadata=dict(has_audio=True, streams=streams))]
    made.studio_state["media_time_mapping"] = dict(mapping)
    assert stream_time_mapping(made, path, 0) == mapping
    moved = stream_time_mapping(made, path, 1)
    assert (moved["audio_start_ms"], moved["sample_timeline_origin_ms"]) == (audio, origin)


def test_a_hidden_waveform_takes_no_clicks():
    """把波形收起來之後，「精確打軸」不能再把點在那個位置的滑鼠當成改時間。"""
    from tests.test_waveform_clicks_set_the_right_times import Desk
    desk = Desk()
    try:
        desk.drag(2200, 2600)
        assert desk.saved
        desk.saved.clear()
        rows = [row.center() for row in desk.timeline._audio_track_rects().values()] or [desk.timeline._track_layout()[2].center()]
        assert desk.timeline.waveform_timing.waveform_at(rows[0]) is not None
        desk.timeline.set_waveform_visible(False)
        assert desk.timeline.waveform_timing.waveform_at(rows[0]) is None
    finally:
        desk.timeline.close()
        desk.timeline.deleteLater()


# ---- 沒完成的工作 ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("stamp, found", [(0.05, True), (0.049, True), (0.051, False), (0., True)])
def test_an_old_failure_is_matched_only_right_where_it_happened(stamp, found):
    """舊報告只留文字和時間：相差五十毫秒以內才算同一句，差更多就說找不到，不能亂猜。"""
    from tests.test_stage_recovery import fixture
    from twobyteasr.recognition.processing_recovery import recover_units
    made, report = fixture()
    report["polishing_summary"].update(fallback_ids=[69, 70], fallback_cues=2)
    report["review_items"][0]["timestamp"] = stamp
    unit = next(row for row in recover_units(made, report) if row["original_ids"] == [69])
    assert (unit["status"], unit["retryable"], unit["cue_ids"]) == (("failed", True, ["split-a", "split-b"]) if found else ("blocked", False, []))


def test_a_caption_elsewhere_that_shares_the_recording_is_not_part_of_the_failure():
    """同一段錄音證據也被別處的字幕引用：重試只碰失敗那段時間裡的字幕。"""
    from tests.test_stage_recovery import fixture
    from twobyteasr.recognition.processing_recovery import recover_units
    made, report = fixture()
    made.cues.append(StudioCue("later", 5000, 6000, "後面重播的一句", evidence_refs=["segment:67"]))
    unit = recover_units(made, report)[0]
    assert unit["cue_ids"] == ["split-a", "split-b"] and "後面重播" not in unit["input"]["text"]


@pytest.mark.parametrize("finished", [False, True])
def test_the_translation_reminder_goes_only_when_the_translation_is_done(finished):
    from tests.test_stage_recovery import fixture
    from twobyteasr.recognition.processing_recovery import effective_report, recover_units
    from twobyteasr.subtitle_rules.subtitle_translation import TranslationResult, apply_translation_result
    made, report = fixture()
    apply_translation_result(made, TranslationResult("en", "m", "p", sources={"success": made.cues[2].text}, failed={"success": "timeout"}))
    report["review_items"].append(dict(category="翻译未全部完成", text="1 條未翻譯", cue_id=None))
    report["events"] = [dict(event="subtitle_translation", failed=1)]
    unit = next(row for row in recover_units(made, report) if row["stage"] == "translation")
    if finished:
        made.generation_metadata["processing_recovery"] = dict(version=1, units={unit["key"]: dict(unit, status="completed")})
    before = copy.deepcopy(report)
    shown = effective_report(made, report)
    assert report == before
    assert [event["failed"] for event in shown["events"] if event["event"] == "subtitle_translation"] == [0 if finished else 1]


def test_a_caption_deleted_while_someone_still_holds_it_stays_deleted(tmp_path):
    from tests import test_caption_reclaim_20261207 as reclaim
    from tests.test_managed_recognition_project_20261207 import opened, recognised
    from twobyteasr.projects.studio_project import save_project
    from twobyteasr.projects.studio_revisions import StudioRevisionStore
    from twobyteasr.projects.studio_runtime_state import state_for
    from twobyteasr.timeline.studio_commands import delete_cues_command
    from PySide6.QtGui import QUndoStack
    made = opened(save_project(recognised(3), tmp_path / "held.2byteproj"), True)
    vars(made)["_test_store"] = StudioRevisionStore(made)
    state_for(made).subscribe(vars(made)["_test_store"].consume)
    held = next(row for row in made.cues if row.id == "c15")
    assert reclaim.take(made) == "taken"
    stack = QUndoStack()
    stack.push(delete_cues_command(made, {"c15"}))
    rows = {row.id for row in made.cues}
    assert "c15" not in rows and "c14" in rows and held.id == "c15"
    stack.undo()
    assert "c15" in {row.id for row in made.cues}
