"""全選、併字、換掉字幕後的選取、共用譯文、停止程序：少做一點點都會被看出來。"""
import json
from types import SimpleNamespace

import pytest

import subtitle_core as core
from tests.test_manual_translation_track import app, page  # noqa: F401  (fixtures)
from twobyteasr.projects.studio_project import AudioClip, AudioTrack, MediaAsset, StudioCue, StudioMedia, SubtitleProject, VideoClip, VideoTrack


def project(*texts):
    return SubtitleProject(StudioMedia("main.mp4", duration_ms=60_000), cues=[StudioCue(f"c{n}", n * 1000, n * 1000 + 900, text) for n, text in enumerate(texts)])


# ---- 選取 ------------------------------------------------------------------------------------------------

def test_select_all_on_the_translation_track_takes_the_last_line_too(page):  # noqa: F811
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    from twobyteasr.studio.studio_translation_edit import handle_key
    page.timeline.active_subtitle_layer = "translation"
    page._editing_has_focus = lambda: False
    page.timeline.translation_selected_ids = set()
    assert handle_key(page, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier))
    everything = {cue.id for cue in page.project.cues}
    assert len(everything) > 1 and page.timeline.translation_selected_ids == everything and set(page.timeline.selected_ids) == everything


@pytest.mark.parametrize("selected, left, then", [("c1", ["c0", "c2", "c3"], "c2"), ("c3", ["c0", "c1"], "c1"), ("c0", ["c1", "c2"], "c1"), ("c2", ["c0", "c2"], "c2"), ("c1", [], "")])
def test_when_the_selected_line_goes_the_one_at_its_place_is_selected(app, selected, left, then):  # noqa: F811
    """選著的那句被刪掉或換掉後，要選到同一個位置上的那句；後面沒有了就選最後一句。"""
    from twobyteasr.projects.studio_runtime_state import state_for
    from twobyteasr.timeline.studio_commands import ReplaceCuesCommand
    made = project("甲", "乙", "丙", "丁")
    state_for(made).selected_cue_id = selected
    command = ReplaceCuesCommand(made, [cue for cue in made.cues if cue.id in left], "換掉字幕")
    command.redo()
    assert [cue.id for cue in made.cues] == left and state_for(made).selected_cue_id == then
    command.undo()
    assert [cue.id for cue in made.cues] == ["c0", "c1", "c2", "c3"]


def test_replacing_text_in_a_line_that_is_gone_changes_nothing_at_all(app):  # noqa: F811
    from twobyteasr.timeline.studio_commands import BatchReplaceTextCommand
    made = project("甲", "乙")
    with pytest.raises(KeyError):
        BatchReplaceTextCommand(made, dict(c0="改過", gone="不存在"))
    assert [cue.text for cue in made.cues] == ["甲", "乙"]


# ---- 併字與比對 ------------------------------------------------------------------------------------------

def test_a_single_character_joins_its_neighbour_with_its_time():
    """孤立的一個字併進前一句或後一句時，字和它的時間都要一起帶過去。"""
    cue = lambda n, start, end, text, speaker="A": core.SubtitleCue(n, start, end, text, speaker=speaker)  # noqa: E731
    rows, *_report = core.resolve_isolated_single_character_cues([cue(1, 1.0, 1.8, "我們往前"), cue(2, 1.9, 2.3, "走")])
    assert [(row.text, row.start, row.end) for row in rows] == [("我們往前走", 1.0, 2.3)]
    rows, *_report = core.resolve_isolated_single_character_cues([cue(1, 1.0, 1.3, "快"), cue(2, 1.4, 2.6, "過來這邊")])
    assert [(row.text, row.start, row.end) for row in rows] == [("快過來這邊", 1.0, 2.6)]
    rows, *_report = core.resolve_isolated_single_character_cues([cue(1, 1.0, 1.8, "我們往前"), cue(2, 1.9, 2.3, "走", "B")])
    assert [row.text for row in rows] == ["我們往前", "走"]


def test_only_versions_that_really_agree_count_as_support():
    from twobyteasr.subtitle_rules.correction_safety import broad_consensus_support_count
    assert broad_consensus_support_count("今天打骨龙", ["今天打骨龙", "，今天打骨龙！", "完全不同的話", "", "  "]) == 2
    assert broad_consensus_support_count("", ["", "隨便"]) == 0 and broad_consensus_support_count("！？", ["！？"]) == 0
    assert broad_consensus_support_count("今天打骨龙", None) == 0


@pytest.mark.parametrize("change, usable", [({}, True), (dict(alignment_status="failed"), False), (dict(timestamp_source="estimated"), False), (dict(timestamp_reliability="guessed"), False),
                                            (dict(transcription_status="empty"), False), (dict(evidence_version="old"), False)])
@pytest.mark.parametrize("name", ["segments", "results"])
def test_saved_listening_is_reused_only_when_every_piece_was_measured(name, change, usable):
    from twobyteasr.recognition.firered_checkpoints import VERSION, reusable_result
    good = dict(evidence_version=VERSION, transcription_status="success", alignment_status="aligned", timestamp_source="ctc_forced_alignment", timestamp_reliability="measured")
    assert reusable_result({name: [good, dict(good, **change)]}) is usable
    assert not reusable_result({name: []}) and not reusable_result({}) and not reusable_result(None)


# ---- 共用的譯文快取 --------------------------------------------------------------------------------------

def test_saving_translations_keeps_what_another_window_just_saved(tmp_path, monkeypatch):
    from twobyteasr.recognition.task_journal import FileLease
    from twobyteasr.subtitle_rules import recognition_translation as shared
    monkeypatch.setattr(shared, "cache_path", lambda: tmp_path / "cache" / "t.json")
    shared.save_cache(dict(a="甲"))
    shared.save_cache(dict(b="乙"))
    assert shared.load_cache() == dict(a="甲", b="乙")
    monkeypatch.setattr("time.sleep", lambda _seconds: None)
    busy = FileLease(tmp_path / "cache" / "t.lock")
    busy.acquire()
    try:
        with pytest.raises(OSError, match="busy"):
            shared.save_cache(dict(c="丙"))
        assert shared.load_cache() == dict(a="甲", b="乙")
    finally:
        busy.close()
    shared.save_cache(dict(c="丙"))
    assert shared.load_cache() == dict(a="甲", b="乙", c="丙")


def test_saving_translations_waits_a_moment_for_another_window(tmp_path, monkeypatch):
    from twobyteasr.recognition.task_journal import FileLease
    from twobyteasr.subtitle_rules import recognition_translation as shared
    monkeypatch.setattr(shared, "cache_path", lambda: tmp_path / "t.json")
    busy, waited = FileLease(tmp_path / "t.lock"), []
    busy.acquire()

    def sleep(seconds):
        waited.append(seconds)
        if len(waited) == 3:
            busy.close()
    monkeypatch.setattr("time.sleep", sleep)
    shared.save_cache(dict(a="甲"))
    assert shared.load_cache() == dict(a="甲") and len(waited) == 3


# ---- 時間軸 ----------------------------------------------------------------------------------------------

def test_captions_that_follow_a_clip_on_another_track_come_in_time_order():
    from twobyteasr.timeline.studio_edit_sequence import caption_projection_sequence
    made = project("甲")
    made.media_pool = [MediaAsset("m", "main.mp4", duration_ms=60_000)]
    made.video_tracks = [VideoTrack("V1", "V1", [VideoClip("late", "m", 10_000, 12_000, 5000, 7000)]), VideoTrack("V2", "V2", [VideoClip("early", "m", 0, 2000, 1000, 3000), VideoClip("free", "m", 4000, 5000, 3000, 4000)])]
    from twobyteasr.timeline.studio_edit_sequence import EditSequence, VideoSegment, store_sequence
    store_sequence(made, EditSequence(segments=[VideoSegment("late", "main.mp4", 10_000, 12_000, 5000, 7000)]))
    made.studio_state["caption_bound_clip_ids"] = ["early"]
    assert [(row.id, row.timeline_in_ms) for row in caption_projection_sequence(made).segments] == [("early", 1000), ("late", 5000)]


def test_a_locked_picture_track_keeps_its_effects():
    from twobyteasr.timeline.studio_media_pool import set_clip_effect_keys
    made = project()
    made.video_tracks = [VideoTrack("V", "V", [VideoClip("v", "m", 0, 1000, 0, 1000, effects=dict(blendMode="screen"))], locked=True)]
    clip = made.video_tracks[0].clips[0]
    before = dict(clip.effects)
    with pytest.raises(ValueError, match="锁定"):
        set_clip_effect_keys(made, "V", "v", dict(blendMode=None, note=1))
    assert clip.effects == before
    made.video_tracks[0].locked = False
    set_clip_effect_keys(made, "V", "v", dict(blendMode=None, note=1))
    assert "blendMode" not in clip.effects and clip.effects["note"] == 1


def test_a_cut_too_close_to_the_edge_of_a_slowed_sound_is_refused():
    """放慢很多的聲音，切點換算回原素材已經貼著片段開頭：要拒絕，不能切出一段沒有聲音的空片段。"""
    from twobyteasr.timeline.studio_clip_edit import split_audio_command
    made = project()
    made.media_pool = [MediaAsset("s", "s.wav", duration_ms=5000, audio_metadata=dict(has_audio=True))]
    made.audio_tracks = [AudioTrack("A", "A", [AudioClip("a", "s", 0, 100, 0, 1000, playback_rate=.1)])]
    with pytest.raises(ValueError, match="贴近"):
        split_audio_command(made, "A", "a", 3)
    split_audio_command(made, "A", "a", 500).redo()
    assert [(clip.source_in_ms, clip.source_out_ms, clip.timeline_in_ms, clip.timeline_out_ms) for clip in made.audio_tracks[0].clips] == [(0, 50, 0, 500), (50, 100, 500, 1000)]


def test_a_volume_line_needs_a_track_that_exists():
    from twobyteasr.timeline.audio_keyframes import GainCurve, replace_curve_command
    made = project()
    made.audio_tracks = [AudioTrack("A", "A", [])]
    before = json.dumps(made.studio_state, sort_keys=True, default=str)
    for lane, kind in (("gone", "manual"), ("A", "其他")):
        with pytest.raises(ValueError):
            replace_curve_command(made, lane, kind, GainCurve.from_rows(()))
    assert json.dumps(made.studio_state, sort_keys=True, default=str) == before


def test_the_list_of_missing_footage_says_when_there_is_more():
    from twobyteasr.timeline.cut_compile import Report
    names = [f"素材{n:02}" for n in range(13)]
    text = Report(shots=2, clips=3, end_ms=4000, missing=[(1, name) for name in names]).summary()
    assert "13 项" in text and names[11] in text and names[12] not in text and "…" in text
    text = Report(shots=2, clips=3, end_ms=4000, missing=[(1, name) for name in names[:12]]).summary()
    assert "12 项" in text and names[11] in text and "…" not in text


# ---- 分段與停止 ------------------------------------------------------------------------------------------

def test_a_long_line_is_asked_in_pieces_and_a_short_one_exactly_once():
    from twobyteasr.subtitle_rules.sentence_refine_ranges import RefineRange, request_windows
    long = StudioCue("long", 0, 9000, "我們今天去打骨龍，" * 6)
    short = StudioCue("short", 9000, 9900, "好的")
    units = [RefineRange(cue, [cue], {str(n): n for n in range(len(cue.text) - 1)}, cue.id, 0) for cue in (short, long)]
    windows = request_windows(units, "zh", max_chars=20)
    assert windows[0] is units[0] and len(windows) > 2 and [row.owner_id for row in windows].count("short") == 1
    pieces = windows[1:]
    assert "".join(row.cue.text for row in pieces) == long.text and all(len(row.cue.text) <= 20 for row in pieces)
    for row in pieces:
        assert long.text[row.char_start:row.char_start + len(row.cue.text)] == row.cue.text
        assert all(0 <= index < len(row.cue.text) - 1 for index in row.candidates.values())


@pytest.mark.parametrize("running", [True, False])
def test_a_borrowed_worker_is_asked_to_stop_and_never_killed(running):
    """共用的常駐程序：只取消這次工作，不能把整個程序砍掉；已經結束的就不再打擾。"""
    from twobyteasr.system.processes import stop_process_tree
    asked = []

    class Shared:
        pid = -1

        def poll(self):
            return None if running else 0

        def cancel_request(self):
            asked.append("cancel")

        def kill(self):
            asked.append("kill")
    assert stop_process_tree(Shared()) is True and asked == (["cancel"] if running else [])


def test_settings_from_a_newer_version_are_read_with_a_warning(tmp_path):
    from twobyteasr.storage.settings import load_runtime_settings, project_settings_path
    path = project_settings_path(tmp_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    for version, warned in ((1, False), (99, True)):
        path.write_text(json.dumps(dict(schema_version=version)), "utf-8")
        _settings, source, warnings = load_runtime_settings(tmp_path)
        assert source == str(path) and any("schema_version" in text for text in warnings) is warned


# ---- 每個字的時間從哪來 ----------------------------------------------------------------------------------

@pytest.mark.parametrize("precision, end", [("segment_interval", "website_end"), ("word", None)])
def test_the_end_of_a_downloaded_word_counts_as_given_only_when_the_site_gave_it(monkeypatch, precision, end):
    from twobyteasr.recognition import cue_word_alignment, word_timing_provenance as origin
    words = [SimpleNamespace(text="hi", start_ms=0, end_ms=400, evidence_ref="r")]
    monkeypatch.setattr(cue_word_alignment, "cue_words", lambda *a, **k: (words, cue_word_alignment.DOWNLOADED_WORD_ONSETS))
    made = project("hi")
    from twobyteasr.timeline.studio_caption_timeline import KEY
    made.studio_state[KEY] = dict(version=1, instances=dict(c0=dict(segment_anchors=[dict(start_ms=0, end_ms=400, precision=precision)])))
    (word, clock), = origin.caption_word_clocks(made, made.cues[0])
    assert word is words[0] and clock.start == origin.WEBSITE_ONSET and (clock.end == origin.WEBSITE_END) is (end is not None)
