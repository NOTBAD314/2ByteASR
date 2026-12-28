"""拖曳預覽、譯文草稿、共用的系列方案、專名線索：畫面上說的要和真正會發生的一致。"""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import subtitle_core  # noqa: F401
from tests.test_an_edit_keeps_every_other_choice import preview_clip_edit
from tests.test_manual_translation_track import app, page  # noqa: F401  (fixtures)


def test_a_committed_translation_is_never_reported_as_unsaved(page):  # noqa: F811
    """譯文寫進工程後，不能顯示「未提交」；草稿也不能再被當成還沒存。"""
    from twobyteasr.studio.studio_translation_edit import TranslationTextEdit
    editor = TranslationTextEdit(page)
    try:
        editor.bind(page.project, "171", "")
        editor.setPlainText("新的譯文")
        page.save_state.setText("")
        assert editor.dirty and editor.commit() is True
        assert page.project.generation_metadata["translations"]["171"] == "新的譯文"
        assert not editor.dirty and page.save_state.text() == ""
        count = page.undo_stack.count()
        editor.commit()
        assert page.undo_stack.count() == count
    finally:
        editor.deleteLater()


@pytest.mark.parametrize("locked", [False, True])
@pytest.mark.parametrize("mode, start, end", [("move", 500, 1500), ("trim_end", 0, 700)])
def test_dragging_a_picture_whose_sound_is_locked_is_refused_already_while_dragging(locked, mode, start, end):
    from twobyteasr.projects.studio_project import AudioClip, AudioTrack, AVTrackGroup, MediaAsset, StudioMedia, SubtitleProject, VideoClip, VideoTrack
    made = SubtitleProject(StudioMedia("main.mp4", duration_ms=9000))
    made.media_pool = [MediaAsset("m", "main.mp4", duration_ms=9000, video_metadata=dict(width=64, height=36), audio_metadata=dict(has_audio=True))]
    made.video_tracks = [VideoTrack("V", "V", [VideoClip("v", "m", 0, 1000, 0, 1000)])]
    made.audio_tracks = [AudioTrack("A", "A", [AudioClip("a", "m", 0, 1000, 0, 1000, linked_video_clip_id="v", link_group_id="G")], linked_video_track_id="V", locked=locked)]
    made.av_track_groups = [AVTrackGroup("G", "V", "A")]
    drag = dict(track_id="V", source_track_id="V", target_track_id="V", clip_id="v", clip_ids=["v"], mode=mode, origin_in=0, origin_out=1000, preview_in=start, preview_out=end, new_track_index=None)
    if locked:
        with pytest.raises(ValueError, match="锁定"):
            preview_clip_edit(made, drag)
    else:
        videos, audios, _groups, _sequence = preview_clip_edit(made, drag)
        assert [(clip.timeline_in_ms, clip.timeline_out_ms) for track in (videos[0], audios[0]) for clip in track.clips] == [(start, end)] * 2
    assert (made.video_tracks[0].clips[0].timeline_in_ms, made.video_tracks[0].clips[0].timeline_out_ms) == (0, 1000)


@pytest.mark.parametrize("final, spans", [("去見骨龙", [[2, 4]]), ("今天去見骨龙", [[4, 6]]), ("去見古龙", []), ("骨龙", [[0, 2]])])
def test_a_name_that_was_missed_is_still_listed_where_it_now_stands(final, spans):
    """沒認出來的專名還在字幕裡就要繼續提醒，位置跟著改過的文字走；已經改掉就不再提醒。"""
    from twobyteasr.glossary.terminology_support import unresolved_recall_gaps
    receipt = dict(input_text="去見骨龙", recall_gaps=[dict(surface="骨龙", spans=[[2, 4]])])
    assert [row["spans"] for row in unresolved_recall_gaps(receipt, 1, final)] == ([spans] if spans else [])
    kept = dict(receipt, suspect_results=[dict(suspect_id="s1:2:4", disposition="keep", validation_state="validated_against_input_and_local_edits")])
    assert unresolved_recall_gaps(kept, 1, final) == [] and len(unresolved_recall_gaps(kept, 2, final)) == bool(spans)


def test_a_repeated_name_is_offered_whole_not_in_pieces():
    """全片重複出現的「飛飛藥水」只給完整的那個當線索，不拆成「飛藥」「藥水」。"""
    from twobyteasr.glossary.domain_terms import collect_stable_moss_term_candidates
    rows = [SimpleNamespace(moss_text=text, text=text, words=[], start=n, end=n + 1, speaker="S00", segment_id=n) for n, text in enumerate(("我喝飞飞药水", "买了飞飞药水", "飞飞药水没了", "给我飞飞药水"))]
    terms = [row["term"] for row in collect_stable_moss_term_candidates(rows)]
    assert "飞飞药水" in terms
    assert not [a for a in terms for b in terms if a != b and a in b]


def test_a_series_that_was_deleted_is_said_plainly(tmp_path):
    from twobyteasr.projects.series_store import SeriesStore
    store = SeriesStore(tmp_path / "series")
    with pytest.raises(ValueError, match="系列不存在"):
        store.settle("gone", [dict(kind="cast_add", payload=dict(name="主播"))])
    assert store.record_rule_outcome("gone", "rule", "規則", episode_id="e", clean_adopted=True) is None
    assert store.graduated_candidates("gone") == [] and store.set_rule_graduated("gone", "rule", True) is False


def test_a_hidden_waveform_takes_no_clicks_even_with_the_spectrum_shown(app):  # noqa: F811
    """只看頻譜、把波形收起來時，那一條還在畫面上，但「精確打軸」不能把點它當成改時間。"""
    from tests.test_waveform_clicks_set_the_right_times import Desk
    desk = Desk()
    try:
        row, = desk.timeline._audio_track_rects().values()
        spot = row.center()
        assert desk.timeline.waveform_timing.waveform_at(spot) is not None
        desk.timeline.set_spectrogram_visible(True)
        desk.timeline.set_waveform_visible(False)
        assert desk.timeline._audio_track_rects() and desk.timeline.waveform_timing.waveform_at(spot) is None
        desk.timeline.set_waveform_visible(True)
        assert desk.timeline.waveform_timing.waveform_at(spot) is not None
    finally:
        desk.timeline.close()
        desk.timeline.deleteLater()


# ---- 設定與詞庫 ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("backup, read", [(b'{"theme": "dark"}', dict(theme="dark")), (b"{broken", OSError), (None, {})])
def test_a_damaged_settings_backup_is_never_taken_for_empty_settings(tmp_path, backup, read):
    """設定檔不見、備份也壞掉時要說出來並留著原件；當成「沒有設定」就會用空的蓋過去。"""
    from twobyteasr.storage.studio_settings import _external_copy, update_settings
    path = tmp_path / "SubtitleStudioPreview" / "settings.json"
    spare = _external_copy(path)
    spare.parent.mkdir(parents=True)
    if backup is not None:
        spare.write_bytes(backup)
    if read is OSError:
        with pytest.raises(OSError, match="备份损坏"):
            update_settings(path, lambda row: row.update(size=3))
        assert not path.exists() and spare.read_bytes() == backup
    else:
        update_settings(path, lambda row: row.update(size=3))
        assert json.loads(path.read_text("utf-8")) == dict(read, size=3)


def test_a_new_word_without_any_applied_library_says_so():
    from twobyteasr.glossary.glossary_autosave import applied_terms, choose_library
    snapshot, terms = applied_terms(["", "  "])
    assert (snapshot, terms) == (None, ()) and choose_library(snapshot, "骨龍") == (None, "no_glossary", "")


# ---- 已付費但沒收尾的回覆 --------------------------------------------------------------------------------

def reply_folder(tmp_path, *, results=1, answers=1, partial=None, error=True):
    text = json.dumps(dict(candidates=[dict(name=f"方向{n}", design="厚紙層次與手寫標題的組合" + str(n)) for n in range(3)]), ensure_ascii=False)[:-1]
    folder = tmp_path / "directions"
    folder.mkdir()
    trace = tmp_path / "trace.jsonl"
    packets = [dict(type="system")] + [dict(type="assistant", message=dict(content=[dict(type="text", text=text)]))] * answers + [dict(type="result", is_error=error, subtype="error")] * results
    trace.write_text("".join(json.dumps(dict(line=json.dumps(row, ensure_ascii=False))) + "\n" for row in packets) + json.dumps(dict(line="not json")) + "\n", "utf-8")
    (folder / "invocation.json").write_text(json.dumps(dict(stream_trace_path=str(trace), provider_id="p", model="m")), "utf-8")
    (folder / "provider-partial.txt").write_text(text if partial is None else partial, "utf-8")
    return SimpleNamespace(root=tmp_path)


def test_a_paid_reply_that_only_lacks_its_last_bracket_is_used_again(tmp_path):
    from twobyteasr.recognition.structured_failure import recover_saved_directions
    value, receipt = recover_saved_directions(reply_folder(tmp_path))
    assert [row["name"] for row in value["candidates"]] == ["方向0", "方向1", "方向2"]
    assert receipt["original_request_succeeded"] is False and (receipt["provider"], receipt["model"], receipt["terminal"]["type"]) == ("p", "m", "result")
    kept = json.loads((tmp_path / "directions" / "local-direction-recovery.json").read_text("utf-8"))
    assert kept["directions"] == value and kept["provenance"] == receipt


@pytest.mark.parametrize("odd", [dict(results=0), dict(results=2), dict(answers=0), dict(answers=2), dict(error=False), dict(partial="別的稿子")])
def test_a_reply_that_may_be_incomplete_is_not_patched_up(tmp_path, odd):
    from twobyteasr.recognition.structured_failure import recover_saved_directions
    with pytest.raises(ValueError):
        recover_saved_directions(reply_folder(tmp_path, **odd))
    assert not (tmp_path / "directions" / "local-direction-recovery.json").exists()


# ---- 匯出與存檔 ------------------------------------------------------------------------------------------

def test_a_layer_that_could_not_be_drawn_is_not_handed_over_as_an_empty_picture(tmp_path, monkeypatch):
    """給別的剪輯軟體的圖層要畫得出來才算有；畫不出來時不能交一張透明的空圖。"""
    from twobyteasr.exports.cut_interchange import render_stills
    from twobyteasr.playback import content_layer
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject, VideoClip, VideoTrack
    made = SubtitleProject(StudioMedia("", duration_ms=9000, width=64, height=36))
    made.video_tracks = [VideoTrack("V", "V", [VideoClip("good", "g", 500, 2000, 0, 1500), VideoClip("bad", "g", 0, 1000, 2000, 3000), VideoClip("film", "g", 0, 1000, 4000, 5000)])]
    for key, clip in zip(("good", "bad"), made.video_tracks[0].clips):
        clip.effects = dict(contentLayer=dict(kind="text", name=key))
    asked = []

    def draw(image, effects, source_ms, **options):
        asked.append((effects["contentLayer"]["name"], source_ms, options["purpose"], image.width(), image.height()))
        if effects["contentLayer"]["name"] == "bad":
            return image
        drawn = image.copy()
        drawn.fill(0xff00ff00)
        return drawn
    monkeypatch.setattr(content_layer, "layer_picture", draw)
    stills = render_stills(made, tmp_path / "layers")
    assert asked == [("good", 500, "export", 64, 36), ("bad", 0, "export", 64, 36)]
    assert set(stills) == {"good"} and Path(stills["good"]).is_file() and [path.name for path in (tmp_path / "layers").iterdir()] == ["good.png"]


def test_saving_really_writes_even_when_no_automatic_save_was_ever_set_up(app, tmp_path):  # noqa: F811
    from PySide6.QtWidgets import QWidget
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, load_project
    from twobyteasr.projects.studio_save import capture_manual_save, persist_with_progress
    made = SubtitleProject(StudioMedia("", duration_ms=9000), cues=[StudioCue("a", 0, 900, "一句")])
    window = QWidget()
    try:
        saved = persist_with_progress(window, capture_manual_save(window, made, 1), tmp_path / "kept.2byteproj")
        assert [cue.text for cue in load_project(saved).cues] == ["一句"]
    finally:
        window.deleteLater()


# ---- 量到的時間 ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("end, kept", [(3000, True), (2999, True), (3001, False)])
def test_a_measured_end_at_the_very_edge_of_what_was_listened_to_counts(end, kept):
    """量到的句尾剛好落在聽到的那段錄音最後一刻，仍然算量到；超出去的不算。"""
    from twobyteasr.recognition.cue_forced_alignment import split_run_row
    point = lambda value: dict(value_ms=value, basis="unit")  # noqa: E731
    row = dict(text="你好", segments=[], actual_measurement_range_ms=[1000, 3000], word_units=[], char_units=[], measurement=dict(accepted=dict(start=point(1000), end=point(end)), state="complete"))
    run = dict(members=[dict(start_ms=1000, end_ms=3000)], spans=[(0, 2)], window_start_ms=1000, window_end_ms=3000)
    part, = split_run_row(row, run)
    accepted = part["measurement"]["accepted"]
    assert accepted["start"]["value_ms"] == 1000 and accepted["end"]["value_ms"] == (end if kept else None)
    assert part["measurement"]["state"] == ("complete" if kept else "partial")
