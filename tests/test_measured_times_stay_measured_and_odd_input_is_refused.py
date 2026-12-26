"""量好的字時間不能變成估計值，也不能和字幕走散；來源不明、超出範圍或過期的內容要拒絕，不能當成正常的用下去。"""
import copy
import json
import subprocess
from dataclasses import replace
from types import SimpleNamespace

import pytest

from tests.test_frame_hold_20261216 import film, needs_ffmpeg
from tests.test_tidying_keeps_every_word_and_its_time import downloaded
from twobyteasr.projects.studio_project import (AudioClip, AudioTrack, AVTrackGroup, MediaAsset, StudioCue, StudioMedia, SubtitleProject,
                                                VideoClip, VideoTrack)
from twobyteasr.recognition.cue_word_alignment import cue_words

ROWS = [(3000, 1500, [("we", 0), ("went", 400), ("home", 800)]), (6000, 1500, [("then", 0), ("we", 300), ("slept", 700)])]


@pytest.fixture(autouse=True)
def application():
    from PySide6.QtWidgets import QApplication
    yield QApplication.instance() or QApplication([])


# ---- 下載的字幕重新對齊之後 ---------------------------------------------------------------------------

def spoken(project):
    return [[(word.text, word.start_ms, word.end_ms) for word in cue_words(project, cue)[0]] for cue in project.cues]


@pytest.fixture
def realigned():
    """下載的字幕按過「重新对齐字词时间」：每個字的頭尾都是從聲音量到的。"""
    from twobyteasr.studio.studio_realign import RealignWordsCommand
    project = downloaded(ROWS)
    results = {}
    for cue in project.cues:
        words = [dict(text=w.text, char_start=w.char_start, char_end=w.char_end, start_ms=w.start_ms + 40, end_ms=w.end_ms - 60, evidence_ref="realign:1")
                 for w in cue_words(project, cue)[0]]
        results[cue.id] = dict(text=cue.text, words=words, status="aligned", cue_range_ms=[cue.start_ms, cue.end_ms])
    RealignWordsCommand(project, results).redo()
    assert spoken(project)[0] == [("we", 3040, 3340), ("went", 3440, 3740), ("home", 3840, 4440)]
    return project


def cut(project, action, **where):
    from twobyteasr.timeline.studio_clip_edit import clip_edit_command
    lane = project.video_tracks[0]
    clip_edit_command(project, lane.id, action, clip_id=lane.clips[0].id, **where).redo()


def test_trimming_the_film_elsewhere_does_not_turn_measured_words_into_guesses(realigned):
    from twobyteasr.recognition.word_timing_provenance import WEBSITE_ONSET, caption_word_clocks
    before = spoken(realigned)
    source = [clock for cue in realigned.cues for _word, clock in caption_word_clocks(realigned, cue)]
    assert len(source) == 6 and all(WEBSITE_ONSET not in clock for clock in source)
    cut(realigned, "trim", start=1000, end=80_000)
    assert spoken(realigned) == before
    assert [clock for cue in realigned.cues for _word, clock in caption_word_clocks(realigned, cue)] == source


@pytest.mark.xfail(strict=True, reason="已知缺陷 34：下載的字幕重新對齊後，移動影片時字幕跟著走，字的時間卻留在原地")
def test_measured_words_move_with_their_caption_when_the_film_moves(realigned):
    before = spoken(realigned)
    cut(realigned, "trim", start=1000, end=80_000)
    cut(realigned, "move", start=0)
    assert [(cue.start_ms, cue.end_ms) for cue in realigned.cues] == [(2000, 3500), (5000, 6500)]
    assert spoken(realigned) == [[(text, a - 1000, b - 1000) for text, a, b in line] for line in before]


def test_words_from_the_site_move_with_their_caption_when_the_film_moves():
    project = downloaded(ROWS)
    before = spoken(project)
    cut(project, "trim", start=1000, end=80_000)
    cut(project, "move", start=0)
    assert spoken(project) == [[(text, a - 1000, b - 1000) for text, a, b in line] for line in before]


def test_only_a_word_whose_end_the_site_really_gave_counts_as_known_to_the_end():
    from twobyteasr.recognition.word_timing_provenance import ESTIMATED_TIME, WEBSITE_END, WEBSITE_ONSET, caption_word_clocks
    project = downloaded(ROWS)
    cue = project.cues[0]
    first = project.studio_state["caption_timeline"]["instances"][cue.id]["segment_anchors"][0]
    first.update(precision="segment_interval", end_ms=3400)
    assert [(word.text, *clock) for word, clock in caption_word_clocks(project, cue)] == [
        ("we", WEBSITE_ONSET, WEBSITE_END), ("went", WEBSITE_ONSET, ESTIMATED_TIME), ("home", WEBSITE_ONSET, ESTIMATED_TIME)]


# ---- 聲音 ---------------------------------------------------------------------------------------------

def test_every_sound_setting_asks_for_a_new_loudness_measurement():
    """量過的響度靠這個值判斷還能不能用：任何一個聲音設定改了都要重量，存在最後一個的也一樣。"""
    from twobyteasr.playback.audio_graph import audio_graph_signature
    settings = dict(audio_master_mode="track", audio_track_automation={"A1": [1]}, audio_stem_replacements={"A1": "人聲"})
    for last in settings:
        project = SubtitleProject(StudioMedia("a.mp4", duration_ms=9000))
        project.studio_state = {**{key: value for key, value in settings.items() if key != last}, last: settings[last]}
        before = audio_graph_signature(project)
        project.studio_state[last] = "改過"
        assert audio_graph_signature(project) != before, last
        project.studio_state[last] = settings[last]
        assert audio_graph_signature(project) == before


@pytest.mark.parametrize("start, length, seconds", [(None, None, 9), (2.5, None, 6.5), (2.5, 3., 3)])
def test_an_export_from_the_middle_keeps_the_sound_to_the_end(monkeypatch, start, length, seconds):
    from twobyteasr.exports import studio_render, video_export
    monkeypatch.setattr(studio_render, "media_has_audio", lambda *a: True)
    job = SimpleNamespace(settings=SimpleNamespace(audio_codec="aac"), video_graph=dict(duration_ms=9000), media_path="a.mp4", start_seconds=start,
                          duration_seconds=length, edit_segments=[])
    arguments = video_export._audio_arguments("ffmpeg", job)
    assert float(arguments[arguments.index("-ss") + 1]) == (start or 0) and float(arguments[arguments.index("-t") + 1]) == seconds


@needs_ffmpeg
def test_the_sound_of_a_cut_export_is_as_long_as_the_cut(tmp_path):
    from twobyteasr.exports import video_export
    source = film(tmp_path / "a.mp4", "color=red:s=64x36:r=25:d=6", "sine=frequency=440:duration=6")
    from shutil import which
    ffmpeg = which("ffmpeg")
    job = SimpleNamespace(settings=SimpleNamespace(audio_codec="aac"), video_graph=dict(duration_ms=6000), media_path=str(source), start_seconds=2., duration_seconds=None,
                          edit_segments=[])
    arguments = video_export._audio_arguments(ffmpeg, job)
    raw = subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "color=black:s=16x16:d=.1", *arguments, "-ac", "1", "-ar", "8000", "-f", "s16le", "-"],
                         capture_output=True, check=True).stdout
    assert abs(len(raw) / 2 / 8000 - 4) < .1


def sounds(*clips, **track):
    p = SubtitleProject(StudioMedia("a.mp4", duration_ms=20_000, width=640, height=360))
    p.media_pool = [MediaAsset("a", "a.mp4", "a.mp4", duration_ms=20_000,
                               video_metadata=dict(has_video=True, width=640, height=360, fps=25), audio_metadata=dict(has_audio=True))]
    p.video_tracks = [VideoTrack("V1", name="V1", clips=[VideoClip("v", "a", 0, 8000, 0, 8000)])]
    p.audio_tracks = [AudioTrack("A1", name="A1", clips=list(clips), **track)]
    p.av_track_groups = []
    return p


def test_a_sound_cannot_be_cut_where_nothing_of_it_would_be_left():
    from twobyteasr.timeline.studio_clip_edit import split_audio_command
    p = sounds(AudioClip("n", "a", 0, 100, 0, 1000, playback_rate=.1))      # 放慢到十分之一
    for at in (3, 998):
        with pytest.raises(ValueError, match="贴近"):
            split_audio_command(p, "A1", "n", at)
    split_audio_command(p, "A1", "n", 500).redo()
    assert [(c.source_in_ms, c.source_out_ms, c.timeline_in_ms, c.timeline_out_ms) for c in p.audio_tracks[0].clips] == [(0, 50, 0, 500), (50, 100, 500, 1000)]


@pytest.mark.parametrize("lane, kind", [("不在了", "manual"), ("A1", "沒有這種")])
def test_a_volume_curve_for_a_track_that_is_gone_is_refused(lane, kind):
    from twobyteasr.timeline.audio_keyframes import GainCurve, replace_curve_command
    p = sounds(AudioClip("n", "a", 0, 1000, 0, 1000))
    before = copy.deepcopy(p.studio_state)
    with pytest.raises(ValueError):
        replace_curve_command(p, lane, kind, GainCurve.from_rows([[0, -6.], [500, 0.]]))
    assert p.studio_state == before


@pytest.mark.parametrize("ordinal, follows", [(0, True), (2, True), (-1, False)])
def test_the_films_own_sound_is_still_trimmed_with_its_picture_when_unlinked(ordinal, follows):
    """影片自己的音軌（第一條也算）跟著畫面修；放進來的獨立聲音才單獨修。"""
    from twobyteasr.timeline.audio_clip_trim import owner
    p = sounds(AudioClip("n", "a", 0, 8000, 0, 8000, linked_video_clip_id="v", link_group_id="g"), stream_ordinal=ordinal)
    p.av_track_groups = [AVTrackGroup("g", "V1", "A1", linked=False)]
    found = owner(p, "n")
    assert (found and found[1].id) == ("v" if follows else None)


# ---- 拒絕 ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("value", [float("nan"), float("inf")])
@pytest.mark.parametrize("name", ["start_seconds", "duration_seconds"])
def test_an_export_range_that_is_not_a_number_is_refused(name, value):
    from twobyteasr.exports.studio_render import validate_export_config
    job = SimpleNamespace(settings=SimpleNamespace(validate=lambda: None), start_seconds=0., duration_seconds=3.)
    validate_export_config(job)
    setattr(job, name, value)
    with pytest.raises(ValueError, match="finite"):
        validate_export_config(job)


@pytest.mark.parametrize("text", ["대한민국大韓民國國會議事堂", "大韓民國國會議事堂 갑니다"])
def test_a_korean_line_that_comes_back_unchanged_is_not_a_translation(text):
    from twobyteasr.subtitle_rules.subtitle_translation import validate_translation
    assert validate_translation(text, text, "zh-CN", "ko") == "echo_source"
    assert validate_translation(text, "大韩民国国会议事堂", "zh-CN", "ko") is None


@pytest.mark.parametrize("change", [dict(version=2), dict(fields=dict(someday={}))])
def test_recognition_evidence_of_an_unknown_version_is_refused_not_dropped(tmp_path, change):
    from twobyteasr.projects.recognition_evidence_store import bind
    project = SubtitleProject(StudioMedia("a.mp4", duration_ms=9000))
    bind(project, dict(version=1, fields={}), tmp_path / "a.2byteproj")
    with pytest.raises(ValueError):
        bind(project, dict(dict(version=1, fields={}), **change), tmp_path / "a.2byteproj")


def aligned(**change):
    from twobyteasr.recognition.firered_checkpoints import VERSION
    return dict(dict(evidence_version=VERSION, transcription_status="success", alignment_status="aligned", timestamp_source="ctc_forced_alignment",
                     timestamp_reliability="measured", text="好"), **change)


@pytest.mark.parametrize("key", ["segments", "results"])
def test_only_results_whose_every_line_was_measured_are_reused(key):
    from twobyteasr.recognition.firered_checkpoints import reusable_result
    assert reusable_result({key: [aligned(), aligned()]}) is True
    for bad in (dict(alignment_status="estimated"), dict(timestamp_reliability="estimated"), dict(evidence_version="舊的"), dict(transcription_status="failed")):
        assert not reusable_result({key: [aligned(), aligned(**bad)]}), bad
    assert not reusable_result({key: []}) and not reusable_result(None)


def test_settings_from_another_version_say_so(tmp_path):
    from twobyteasr.storage.settings import load_runtime_settings, project_settings_path, save_runtime_settings
    settings, _path, warnings = load_runtime_settings(tmp_path)
    save_runtime_settings(settings, tmp_path)
    assert load_runtime_settings(tmp_path)[2] == []
    path = project_settings_path(tmp_path)
    path.write_text(json.dumps(dict(json.loads(path.read_text("utf-8")), schema_version=99)), "utf-8")
    again, _path, warnings = load_runtime_settings(tmp_path)
    assert again == settings and any("schema_version" in line for line in warnings)


def test_a_seek_is_not_done_because_an_older_one_finished():
    """連續跳兩次到差不多的位置：第一次跳完的回報不能當成第二次已經跳到。"""
    from twobyteasr.playback.playback_clock import PlaybackClock
    clock = PlaybackClock(now=0.)
    clock.begin_seek(1000, now=1.)
    clock.begin_seek(1010, now=1.1)
    seen = dict(actor_sequence=1, playback_rate=1., paused=True, seeking=False, seek_completed=True)
    old = clock.observe(1000, source_generation=1, observed_monotonic_ts=1.2, now=1.2, **seen)
    assert old[1] is False
    new = clock.observe(1010, source_generation=2, observed_monotonic_ts=1.3, now=1.3, **dict(seen, actor_sequence=2))
    assert new[1] is True


# ---- 詞庫 ---------------------------------------------------------------------------------------------

def test_a_conflict_is_shown_on_the_card_of_the_library_being_looked_at():
    from twobyteasr.glossary.terminology import GlossaryLibrary, TermEntry, conflict_card_targets
    libraries = [GlossaryLibrary("g1", "一", "1", (TermEntry("星见雅", ("星见鸭",)), TermEntry("安比", ("安必",)))),
                 GlossaryLibrary("g2", "二", "1", (TermEntry("星见丫", ("星见鸭",)), TermEntry("安碧", ("安必",))))]
    conflicts = [dict(key="星见鸭", library_ids=["g1", "g2"], targets=["星见雅", "星见丫"])]
    assert conflict_card_targets(libraries, conflicts, "g1") == ["星见雅"]
    assert conflict_card_targets(libraries, conflicts, "g2") == ["星见丫"]
    assert conflict_card_targets(libraries, conflicts, "g3") == []


@pytest.mark.parametrize("row, unsure", [
    (dict(confirmed=True, origin="舊版自動"), True), (dict(confirmed=True), True), (dict(confirmed=True, origin="手动"), False),
    (dict(confirmed=True, origin="从别处导入（用户确认）"), False), (dict(origin="舊版自動"), False),
    (dict(confirmed=True, origin="舊版自動", confirmation_action="kept"), False), (dict(confirmed=True, origin="舊版自動", review_status="pending"), False)])
def test_words_nobody_confirmed_are_offered_for_a_second_look(row, unsure):
    from twobyteasr.glossary.learning_review import suspected_legacy
    assert suspected_legacy(row) is unsure


# ---- 其他 ---------------------------------------------------------------------------------------------

def test_wider_letter_spacing_makes_a_line_too_long():
    from twobyteasr.caption_style.resolved_caption_style import fit_single_line
    width = lambda spacing, text="ABCD", scale=1.: fit_single_line(text, "", False, 40., spacing, 100_000, scale)[3]
    assert width(10) == pytest.approx(width(0) + 30) and width(10, scale=2.) == pytest.approx(width(0, scale=2.) + 60) and width(10, "A") == width(0, "A")
    assert fit_single_line("ABCD", "", False, 40., 10, width(0) + 29, 1.)[4] is True and fit_single_line("ABCD", "", False, 40., 10, width(0) + 31, 1.)[4] is False


def test_stopping_a_shared_worker_cancels_the_request_and_leaves_the_worker_alive():
    """常駐的辨識程序很久才載入一次：取消只取消這一件，程序本身要留著。"""
    from twobyteasr.recognition.resident_worker import RequestProcess
    from twobyteasr.system.processes import stop_process_tree

    class Worker:
        pid = 1

        def kill(self):
            raise AssertionError("程序不能被結束")
    request = RequestProcess(Worker(), merged=False)
    cancel = RequestProcess.cancel_request
    done = []

    class Request(RequestProcess):
        def cancel_request(self):
            done.append(1)
            self.finish(-1)
            cancel(self)
    request.__class__ = Request
    assert stop_process_tree(request) is True and done == [1] and request.cancelled.is_set() and request.poll() == -1
    assert stop_process_tree(request) is True and done == [1], "已經結束的不用再取消"


def test_a_layer_that_cannot_be_drawn_is_reported_not_exported_empty(tmp_path):
    from twobyteasr.exports.cut_interchange import render_stills
    p = sounds()
    p.video_tracks[0].clips[0].effects = {"contentLayer": {"kind": "將來才有的"}}
    assert render_stills(p, tmp_path / "layers") == {} and list((tmp_path / "layers").iterdir()) == []


def test_a_suggestion_follows_a_renamed_speaker_but_not_an_edited_line():
    """AI 還在想的時候換了說話人名字：建議照用；同時又改了時間：不能套在改過的字幕上。"""
    from twobyteasr.subtitle_rules.sentence_refine import CueRefineAction
    from twobyteasr.subtitle_rules.sentence_refine_ranges import input_version, make_ranges, rebind_speaker_only
    p = SubtitleProject(StudioMedia("a.mp4", duration_ms=9000), cues=[StudioCue("a", 1000, 3000, "我们先去公园，然后回家", "S01")])
    p.validate()
    unit, = make_ranges(p.cues, p, "zh")
    expected = input_version(p.cues, p)
    p.generation_metadata["speaker_organization"] = dict(current_speaker_ids={"S01": "S02"})
    keep = CueRefineAction(cue_id=unit.cue.id, action="keep")
    renamed = [replace(p.cues[0], speaker_id="S02")]
    p.cues = renamed
    assert rebind_speaker_only(unit, renamed, p, expected, keep).originals[0].speaker_id == "S02"
    moved = [replace(renamed[0], start_ms=1300)]
    p.cues = moved
    assert rebind_speaker_only(unit, moved, p, expected, keep) is None
