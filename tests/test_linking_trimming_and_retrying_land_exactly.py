"""關聯、修剪、定格、貼上、重試：結果要剛好落在使用者指定的地方，沒有指定的東西一樣都不能少。"""
import copy
import json
from types import SimpleNamespace

import pytest

import subtitle_core  # noqa: F401  （先載入舊核心，字幕規則才找得到共用設定）
from tests.test_a_copied_caption_is_complete_and_separate import by_id, paste, source
from tests.test_frame_hold_20261216 import film, needs_ffmpeg  # noqa: F401  (fixture)
from tests.test_highlights_make_the_cut_they_promise import pick, simple
from tests.test_japanese_two_line_cues import japanese, lines  # noqa: F401  (fixture)
from tests.test_locks_hold_for_every_edit import project, second_track  # noqa: F401  (fixture)
from tests.test_multilingual_terms import multilingual, store  # noqa: F401  (fixture)
from twobyteasr.glossary import multilingual_terms as concepts
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.recognition.transcript_data import SpeechSegment, SubtitleCue
from twobyteasr.timeline.studio_edit_sequence import sequence_of


@pytest.fixture(autouse=True)
def application():
    from PySide6.QtWidgets import QApplication
    yield QApplication.instance() or QApplication([])


# ---- 詞庫 ---------------------------------------------------------------------------------------------

def test_a_word_cannot_be_linked_to_itself(store):
    """「關聯」會把第二個詞條併進第一個再拿掉；選到自己就會把整個詞條弄丟。"""
    kept = concepts.save_concept(store, "test", multilingual())
    before = concepts.read_concepts(store, "test")
    with pytest.raises(ValueError, match="自身"):
        concepts.link_concepts(store, "test", kept["id"], kept["id"])
    assert concepts.read_concepts(store, "test") == before


def sidebar_record(store, name):
    from twobyteasr.glossary.term_editing import library_terms
    from twobyteasr.glossary.terminology import snapshot_glossaries
    return next(row for row in library_terms(snapshot_glossaries(store, ["test"])) if row.canonical == name)


def names_of(store):
    return [sorted(name["name"] for name in row["names"].values()) for row in concepts.read_concepts(store, "test")]


def test_deleting_one_language_from_the_sidebar_keeps_the_others(store):
    from twobyteasr.glossary.term_editing import edit_term
    concepts.save_concept(store, "test", multilingual())
    before = names_of(store)
    command = edit_term(store, sidebar_record(store, "Aria"), delete=True)
    assert [row for row in names_of(store) if "アリア" in row] == [sorted(["艾莉娅", "アリア", "艾莉亞"])]
    command.undo(store)
    assert names_of(store) == before


def test_deleting_the_only_language_from_the_sidebar_removes_the_word(store):
    from twobyteasr.glossary.term_editing import edit_term
    only = concepts.concept("單語詞", "zh-Hant", category="角色")
    concepts.save_concept(store, "test", only)
    others = [row for row in names_of(store) if row != ["單語詞"]]
    edit_term(store, sidebar_record(store, "單語詞"), delete=True)
    assert names_of(store) == others


@pytest.mark.parametrize("blank", ["", "   ", None, "兩行\n名字"])
def test_a_word_cannot_be_saved_without_a_name(store, blank):
    from twobyteasr.glossary.term_editing import edit_term
    before = store.load_learned_term_payload()
    with pytest.raises(ValueError, match="规范词"):
        edit_term(store, sidebar_record(store, "艾莉娅"), blank, ["艾丽呀"])
    assert store.load_learned_term_payload() == before


def test_a_correction_waiting_in_one_library_does_not_hide_the_same_one_in_another(tmp_path, monkeypatch):
    from twobyteasr.glossary.glossary_autosave import AUTO_ORIGIN
    from twobyteasr.glossary.glossary_learning import GlossaryLearningStore
    import subtitle_core as legacy
    monkeypatch.setattr(legacy, "LEARNED_TERMS_PATH", str(tmp_path / "terms.json"))
    row = {"from": "历史听成", "to": "历史词", "origin": AUTO_ORIGIN, "category": "角色"}
    legacy.atomic_write_json(legacy.LEARNED_TERMS_PATH, {"schema": 2, "games": {
        key: {"game": key, "library_id": key, "mappings": [dict(row)]} for key in ("first", "second")}})
    learning = GlossaryLearningStore(tmp_path / "learning.json")
    learning.sync_legacy(legacy)
    assert sorted(item["glossary_id"] for item in learning.pending()) == ["first", "second"]
    learning.sync_legacy(legacy)
    assert len(learning.pending()) == 2, "再整理一次不能重複"
    mine = next(item for item in learning.pending() if item["glossary_id"] == "first")
    learning.edit_candidate(mine["id"], "历史听成", "我改好的词", "first")
    learning.sync_legacy(legacy)
    assert sorted(item["corrected_term"] for item in learning.pending()) == ["历史词", "我改好的词"], "改好的那筆不能被舊的再加回來"


def test_one_broken_line_in_the_learning_file_does_not_lose_the_others(tmp_path):
    from twobyteasr.glossary.glossary_learning import GlossaryLearningStore
    good = dict(id="good", original_term="听成", corrected_term="规范词", status="pending", glossary_id="first")
    (tmp_path / "learning.json").write_text(json.dumps({"candidates": ["壞掉", None, good]}), "utf8")
    assert [item["id"] for item in GlossaryLearningStore(tmp_path / "learning.json").pending()] == ["good"]


# ---- 剪輯 ---------------------------------------------------------------------------------------------

def test_both_edges_of_a_clip_go_exactly_where_they_were_put(project):
    from twobyteasr.timeline.studio_media_pool import trim_video_clip_edges
    clip = second_track(project).clips[0]
    assert (clip.timeline_in_ms, clip.timeline_out_ms, clip.source_in_ms, clip.source_out_ms) == (10_000, 15_000, 0, 5000)
    trim_video_clip_edges(project, second_track(project).id, clip.id, timeline_in_ms=11_000, timeline_out_ms=14_000)
    assert (clip.timeline_in_ms, clip.timeline_out_ms, clip.source_in_ms, clip.source_out_ms) == (11_000, 14_000, 1000, 4000)


def test_the_whole_recording_comes_back_with_the_list_of_highlights(tmp_path):
    from twobyteasr.timeline.studio_edit_commands import generate_edit_command, replace_candidates_command, restore_full_sequence_command
    made = simple(tmp_path)
    found = [pick("a", 1000, 5000), pick("b", 9000, 12_000, status="suggested")]
    for item in found:
        item.source_path = made.media.path
    replace_candidates_command(made, found).redo()
    generate_edit_command(made, [found[0]]).redo()
    listed = copy.deepcopy(sequence_of(made).clip_candidates)
    assert {item.id for item in listed} == {"a", "b"}
    restore_full_sequence_command(made).redo()
    assert sequence_of(made).is_linear_source() and sequence_of(made).clip_candidates == listed


def test_an_older_project_also_keeps_its_highlights_and_marks_when_the_whole_recording_comes_back():
    """字幕還跟著原始錄影走的舊工程，走的是另一條路。"""
    from twobyteasr.timeline.studio_caption_timeline import independent_captions
    from twobyteasr.timeline.studio_edit_commands import delete_video_segments_command, replace_candidates_command, razor_video_command, restore_full_sequence_command
    from twobyteasr.timeline.studio_edit_sequence import TimelineMarker
    made = SubtitleProject(StudioMedia("a.mp4", duration_ms=60_000), cues=[StudioCue("a", 1000, 2000, "前"), StudioCue("b", 40_000, 41_000, "後")])
    made.validate()
    assert not independent_captions(made)
    replace_candidates_command(made, [pick("a", 1000, 5000), pick("b", 9000, 12_000, status="suggested")]).redo()
    sequence_of(made).markers = [TimelineMarker(id="m", time_ms=3000)]
    razor_video_command(made, 30_000).redo()
    delete_video_segments_command(made, [sequence_of(made).segments[1].id]).redo()
    listed = copy.deepcopy(sequence_of(made).clip_candidates)
    assert not sequence_of(made).is_linear_source() and len(listed) == 2
    command = restore_full_sequence_command(made)
    command.redo()
    now = sequence_of(made)
    assert now.is_linear_source() and now.clip_candidates == listed and [mark.id for mark in now.markers] == ["m"]
    assert [cue.text for cue in made.cues] == ["前", "後"]


@pytest.fixture
def brightening(film):
    """片段從時間軸 1 秒開始，曝光在片段的頭 4 秒內由 0 升到 2（掛上帶關鍵幀的 Premiere 預設就會這樣）。"""
    from twobyteasr.timeline.studio_media_pool import trim_video_clip_edges
    made = SubtitleProject(StudioMedia(str(film), duration_ms=6000, width=64, height=36), speakers=[StudioSpeaker("S1")],
                           cues=[StudioCue("a", 0, 500, "前面", "S1")])
    made.validate()
    asset = made.media_pool[0]
    asset.offline, asset.audio_metadata = False, {"has_audio": False}
    made.render_settings["_cue_domain"] = "timeline"
    clip = made.video_tracks[0].clips[0]
    trim_video_clip_edges(made, made.video_tracks[0].id, clip.id, timeline_in_ms=1000)
    clip.effects["colorGradeV1"] = {"version": 1, "keyframes": {"exposure": [[0, 0], [4000, 2]]}}
    return made


@needs_ffmpeg
def test_an_inserted_freeze_keeps_the_colour_of_that_moment(brightening, tmp_path):
    from twobyteasr.timeline.frame_hold import insert_hold
    track = brightening.video_tracks[0]
    insert_hold(brightening, track.id, track.clips[0].id, 3000, hold_ms=1000, directory=tmp_path).redo()
    frozen = next(clip for clip in brightening.video_tracks[0].clips if clip.timeline_in_ms == 3000)
    assert "keyframes" not in frozen.effects["colorGradeV1"] and frozen.effects["colorGradeV1"]["exposure"] == pytest.approx(1.0)


@needs_ffmpeg
@pytest.mark.xfail(strict=True, reason="調色關鍵幀從片段開頭算起；切開後右半段沒有跟著換算，亮度從頭再來一次")
def test_cutting_a_clip_does_not_change_its_picture(brightening, tmp_path):
    from PySide6.QtGui import QImage
    from tests.test_freeze_frame_20261208 import FFMPEG
    from twobyteasr.exports.frame_export import save_project_frame
    from twobyteasr.exports.video_export import capture_video_graph
    from twobyteasr.timeline.studio_clip_edit import clip_edit_command

    def brightness(name, at):
        folder = tmp_path / f"{name}{at}"
        folder.mkdir()
        save_project_frame(brightening, capture_video_graph(brightening), at, folder, "frame", subtitles=False, ffmpeg=str(FFMPEG))
        return QImage(str(next(folder.iterdir()))).pixelColor(30, 18).red()
    track = brightening.video_tracks[0]
    before = [brightness("before", at) for at in (1500, 2500, 3000)]
    assert before == sorted(set(before)) and before[-1] < 255, "曝光一路變亮，還沒有全白"
    clip_edit_command(brightening, track.id, "split", clip_id=track.clips[0].id, time_ms=2000).redo()
    assert len(brightening.video_tracks[0].clips) == 2
    assert [brightness("after", at) for at in (1500, 2500, 3000)] == before


def test_opening_after_the_last_clip_shows_the_end_and_not_the_start():
    """上次停在最後一段之後：重新打開時停在最後一段，不能把毫秒當成秒、也不能跑回很前面。"""
    from twobyteasr.timeline.studio_edit_sequence import EditSequence, VideoSegment
    from twobyteasr.timeline.studio_sequence_mapper import restore_source_seconds
    cut = EditSequence(source_path="a.mp4", source_duration_ms=60_000, segments=[
        VideoSegment("a", "a.mp4", 1000, 5000, 0, 4000), VideoSegment("b", "a.mp4", 9000, 12_000, 4000, 7000)])
    assert restore_source_seconds(cut, 2000) == 3.0 and restore_source_seconds(cut, 6000) == 11.0
    assert 9.0 <= restore_source_seconds(cut, 20_000) <= 12.0
    apart = EditSequence(source_path="a.mp4", source_duration_ms=60_000, segments=[
        VideoSegment("a", "a.mp4", 1000, 5000, 0, 4000), VideoSegment("b", "a.mp4", 9000, 12_000, 6000, 9000)])
    assert restore_source_seconds(apart, 4500) == 9.0, "停在兩段中間的空白：接著要播的是下一段的開頭"
    empty = EditSequence(source_path="a.mp4", source_duration_ms=60_000, segments=[], empty_timeline=True)
    if not empty.is_linear_source():
        assert restore_source_seconds(empty, 20_000) == 20.0


# ---- 複製貼上與譯文 ------------------------------------------------------------------------------------

def test_a_pasted_caption_remembers_where_its_sound_really_is():
    """貼到別處的字幕改字之後，要從原本聽到的字詞重新對時間：對照用的時鐘要跟著一起搬。"""
    from twobyteasr.recognition.cue_word_alignment import cue_words
    from twobyteasr.timeline.studio_caption_timeline import KEY
    p = source()
    picked = by_id(p, "c5")
    heard = [(w.text, w.start_ms - picked.start_ms) for w in cue_words(p, picked)[0]]
    p.studio_state[KEY]["instances"]["c5"]["evidence_clock_offset_ms"] = 0
    from twobyteasr.timeline.caption_copy_command import capture_captions
    for at in (100_000, 0):
        command, (new,) = paste(p, capture_captions(p, ["c5"]), at)
        receipt = p.studio_state[KEY]["instances"][new.id]
        assert receipt["evidence_clock_offset_ms"] == new.start_ms - picked.start_ms
        receipt.update(words=[], word_alignment="missing")
        assert [(w.text, w.start_ms - new.start_ms) for w in cue_words(p, new)[0]] == heard
        command.undo()


def test_a_pasted_translation_keeps_who_wrote_it_and_what_it_said_before():
    from twobyteasr.subtitle_rules import subtitle_translation as st
    from twobyteasr.timeline.caption_copy_command import capture_captions
    p = source()
    st.set_manual(p, "c5", "我自己寫的")
    kept = {key: copy.deepcopy(p.generation_metadata[st.RECORDS_KEY]["records"][key]) for key in ("c3", "c5")}
    assert (kept["c3"]["origin"], kept["c5"]["origin"]) == ("ai", "manual") and kept["c5"]["previous"]
    _command, new = paste(p, capture_captions(p, ["c3", "c5"]), 100_000)
    records = p.generation_metadata[st.RECORDS_KEY]["records"]
    for cue, old in zip(new, ("c3", "c5")):
        for field in ("text", "origin", "source_text", "previous", "model"):
            assert records[cue.id].get(field) == kept[old].get(field), (old, field)


def test_clearing_reaches_the_last_caption_and_refuses_when_nothing_was_chosen():
    from tests.test_caption_translation_delete import page_for
    from tests.test_subtitle_edit_integrity import project as small
    from twobyteasr.studio.studio_translation_edit import clear_translation
    p = small(); p.validate()
    last = p.cues[-1]
    last.appearance_override = {"translation_group": {"id": "g", "text": "整組的譯文"}}
    page = page_for(p)
    page.timeline.translation_selected_ids = {last.id}
    assert clear_translation(page) and page.undo_stack.count() == 1, "最後一條的譯文也要能清空"
    page.timeline.translation_selected_ids = set()
    assert clear_translation(page) is False and page.undo_stack.count() == 1


def test_a_full_translation_cache_forgets_only_the_oldest(tmp_path, monkeypatch):
    from twobyteasr.subtitle_rules import recognition_translation as module
    monkeypatch.setattr(module, "cache_path", lambda: tmp_path / "cache.json")
    monkeypatch.setattr(module, "CACHE_LIMIT", 5)
    module.save_cache({f"舊{n}": str(n) for n in range(5)})
    assert len(module.load_cache()) == 5
    module.save_cache({"新1": "a", "新2": "b"})
    assert list(module.load_cache()) == ["舊2", "舊3", "舊4", "新1", "新2"]


# ---- 字幕時間 -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("previous_start, moves", [(8.0, True), (10.19, True), (10.21, False)])
def test_a_late_start_never_squeezes_the_line_before_it_away(previous_start, moves):
    """後一句晚了一點可以往前挪，但前一句會因此短到看不清時就不能挪。"""
    from twobyteasr.subtitle_rules.timing import pull_late_starts_to_vad_onsets
    late = SubtitleCue(2, 10.6, 12.4, "後一句")
    late.start_timing_basis = "source_segment"
    before = SubtitleCue(1, previous_start, 10.6, "前一句")
    region = dict(start=10.4, end=12.5, detector="firered_vad", speech_verified=True)
    pull_late_starts_to_vad_onsets([before, late], [region], 60)
    assert (late.start, before.end) == (pytest.approx(10.55 if moves else 10.6),) * 2


@pytest.mark.parametrize("locked", [None, 0, 1])
def test_a_japanese_line_whose_time_was_fixed_is_not_joined(japanese, locked):
    from twobyteasr.subtitle_rules.cue_cleanup import merge_japanese_sentence_cues
    rows = lines((0.0, 1.6, "S00", "前はねみんなに隠してこっそり"), (1.6, 2.4, "S00", "書いてたんだよ"))
    if locked is not None:
        rows[locked].timing_locked = True
    joined = merge_japanese_sentence_cues(rows)
    assert len(joined) == (1 if locked is None else 2)


def test_numbers_are_checked_by_time_and_not_by_the_order_of_the_list():
    from twobyteasr.subtitle_rules.number_fidelity import cues_read_source_numbers
    text = ["一共三百二十块", "后来又给了十五块", "最后剩下七块"]
    segments = [SpeechSegment(segment_id=n, start=n * 3., end=n * 3. + 2.5, text=line, confidence=.9, words=[], speaker="S00") for n, line in enumerate(text)]
    cues = [SubtitleCue(n + 1, n * 3., n * 3. + 2.5, line) for n, line in enumerate(text)]
    assert cues_read_source_numbers(segments, cues)
    assert cues_read_source_numbers(segments, [cues[2], cues[0], cues[1]])
    wrong = [cues[0], SubtitleCue(2, 3., 5.5, "后来又给了五十块"), cues[2]]
    assert not cues_read_source_numbers(segments, wrong)


def test_two_people_talking_at_once_is_judged_at_the_right_time_late_in_a_recording():
    """很長的錄影裡，用秒記錄的時間換算差一點點就會差好幾秒，把同時說話當成沒有重疊。"""
    from twobyteasr.subtitle_rules.display_timing import _evidence_points
    p = SubtitleProject(StudioMedia("a.mp4", duration_ms=8_000_000), cues=[StudioCue("a", 7_200_000, 7_202_000, "甲", speaker_id="A", evidence_refs=["e"])])
    p.asr_evidence = {"e": {"spans": [{"start": 7200.0, "end": 7201.5}, {"start_ms": 7_201_600, "end_ms": 7_202_000}]}}
    assert _evidence_points(p, p.cues[0], ("spans",)) == [(7_200_000, 7_201_500), (7_201_600, 7_202_000)]


@pytest.mark.parametrize("probe, expected", [
    ({"streams": [{"codec_type": "video", "start_time": "1.400"}, {"codec_type": "audio", "start_time": "1.480"}]}, 80.0),
    ({"streams": [{"codec_type": "audio", "start_time": "1.480"}, {"codec_type": "video", "start_time": "1.400"}]}, 80.0),
    ({"streams": [{"codec_type": "video", "start_time": "N/A"}, {"codec_type": "audio", "start_time": "1.480"}]}, 0.0),
    ({"format": {"start_time": "1.400"}, "streams": [{"codec_type": "audio", "start_time": "1.480"}]}, 80.0),
])
def test_a_waveform_starts_where_its_sound_starts_even_without_a_file_start(tmp_path, monkeypatch, probe, expected):
    from twobyteasr.playback import waveform_cache as module
    (tmp_path / "ffprobe").write_bytes(b"")
    monkeypatch.setattr(module, "run_hidden_subprocess", lambda *a, **k: SimpleNamespace(returncode=0, stdout=json.dumps(probe)))
    assert module.probe_stream_origin_ms(tmp_path / "a.ts", tmp_path / "ffmpeg") == expected


# ---- 重試之後的紀錄 ------------------------------------------------------------------------------------

@pytest.mark.parametrize("before, left, after", [("partial", 0, "completed"), ("partial", 2, "partial"), ("completed", 1, "partial"), ("running", 0, "running")])
def test_a_finished_retry_updates_the_task_it_belongs_to(tmp_path, monkeypatch, before, left, after):
    from twobyteasr.recognition.service import RunOptions
    from twobyteasr.recognition import processing_recovery, task_journal
    monkeypatch.setattr(task_journal, "task_root", lambda: tmp_path / "tasks")
    job = "c" * 32
    made = task_journal.TaskJournal(job).create([], RunOptions(job_id=job))
    made.record["status"] = before
    made.record["result"] = {"outputs": {"project": str(tmp_path / "p.2byteproj")}}
    made._save()
    p = SubtitleProject(StudioMedia("a.mp4", duration_ms=60_000), cues=[StudioCue("a", 0, 1000, "字")])
    p.generation_metadata["job_id"] = job
    monkeypatch.setattr(processing_recovery, "failure_summary", lambda *_: dict(units=[], failed_tasks=left, retryable_tasks=0, affected_cues=0, pending_proposals=0))
    task_journal.record_optional_result(p, {}, dict(stage="polish", key="k", status="done"), tmp_path / "p.2byteproj")
    kept = task_journal.read_record(made.path)
    assert kept["status"] == after and [row["unit_key"] for row in kept["task"]["optional_attempts"]] == ["k"]
    task_journal.record_optional_result(p, {}, dict(stage="polish", key="k2", status="done"), tmp_path / "other.2byteproj")
    assert len(task_journal.read_record(made.path)["task"]["optional_attempts"]) == 1, "別的工程的重試不能算到這個任務"
