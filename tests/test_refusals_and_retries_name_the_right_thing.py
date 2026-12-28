"""拒絕、重試、整理的理由與範圍：該擋的要擋在動手前，該重試的才重試，說出來的要是真的那一個。"""
import json
import os
from dataclasses import dataclass, replace

import pytest

import subtitle_core as core
from tests.test_frame_hold_20261216 import film, needs_ffmpeg, project as filmed  # noqa: F401  (fixtures)
from tests.test_multilingual_terms import store  # noqa: F401  (fixture)
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject


@pytest.fixture(autouse=True)
def app():
    from PySide6.QtWidgets import QApplication
    yield QApplication.instance() or QApplication([])


# ---- 定格 ------------------------------------------------------------------------------------------------

@needs_ffmpeg
def test_holding_a_picture_is_refused_when_it_would_move_a_locked_sound_elsewhere(filmed, tmp_path):  # noqa: F811
    """插入定格會把後面全部往後推；另一條畫面軌的聲音鎖著時，要在動手前就拒絕，不能只推畫面。"""
    from twobyteasr.projects.studio_project import AudioClip, AudioTrack, AVTrackGroup, VideoClip, VideoTrack
    from twobyteasr.timeline.frame_hold import insert_hold
    asset = filmed.media_pool[0].asset_id
    filmed.video_tracks.append(VideoTrack("V9", "V9", [VideoClip("v9", asset, 0, 5000, 1000, 6000)]))
    filmed.audio_tracks.append(AudioTrack("A9", "A9", [AudioClip("a9", asset, 0, 5000, 1000, 6000, linked_video_clip_id="v9", link_group_id="G9")], linked_video_track_id="V9", locked=True))
    filmed.av_track_groups.append(AVTrackGroup("G9", "V9", "A9"))
    places = lambda: [(track.id, clip.timeline_in_ms, clip.timeline_out_ms) for track in (*filmed.video_tracks, *filmed.audio_tracks) for clip in track.clips]  # noqa: E731
    before = places()
    main = filmed.video_tracks[0]
    with pytest.raises(ValueError, match="A9.*锁定"):
        insert_hold(filmed, main.id, main.clips[0].id, 3000, directory=tmp_path)
    assert places() == before
    filmed.audio_tracks[-1].locked = False
    insert_hold(filmed, main.id, main.clips[0].id, 3000, directory=tmp_path).redo()
    assert ("A9", 1000, 3000) in places() and ("A9", 5000, 8000) in places() and ("V9", 5000, 8000) in places()


@needs_ffmpeg
def test_a_picture_that_already_stands_cannot_be_held_again(filmed, tmp_path):  # noqa: F811
    from twobyteasr.timeline.frame_hold import hold_from
    main = filmed.video_tracks[0]
    hold_from(filmed, main.id, main.clips[0].id, 0, directory=tmp_path).redo()
    clip, = main.clips
    before = repr(vars(clip))
    with pytest.raises(ValueError, match="静止"):
        hold_from(filmed, main.id, clip.id, 1000, directory=tmp_path)
    with pytest.raises(ValueError, match="不在"):
        hold_from(filmed, main.id, "gone", 1000, directory=tmp_path)
    assert repr(vars(clip)) == before


# ---- 匯出 ------------------------------------------------------------------------------------------------

class Failed(RuntimeError):
    def __init__(self, text="", log="", **evidence):
        super().__init__(text)
        self.log, self.evidence = log, evidence


FULL = "OpenEncodeSessionEx failed: out of memory (10)"


@pytest.mark.parametrize("error, retry", [
    (Failed(FULL), True), (Failed("exit 1", log=FULL), True), (Failed("exit 1", first_errors=FULL), True), (Failed("exit 1"), False),
    (InterruptedError(FULL), False), (Failed(FULL, category="output_io"), False), (Failed(FULL, category="audio_mux"), False),
    (Failed(FULL + "; No space left on device"), False), (Failed("invalid data found", first_errors=FULL), False)])
def test_only_a_full_graphics_card_is_worth_a_second_try(error, retry):
    """顯示卡同時編碼數滿了才值得換少一點再試；使用者按取消、硬碟滿、素材壞都不行，否則會一直重跑。"""
    from twobyteasr.exports.parallel_video_export import session_exhausted
    assert session_exhausted(error) is retry


@pytest.mark.skipif(os.name == "nt", reason="用一個小小的殼程式當成轉檔程式")
@pytest.mark.parametrize("body, works", [("printf x > \"$last\"", True), (": > \"$last\"", False), ("true", False), ("printf x > \"$last\"; exit 3", False)])
def test_a_sound_format_is_offered_only_when_a_real_file_came_out(tmp_path, body, works):
    from twobyteasr.exports.audio_delivery import format_capabilities
    tool = tmp_path / "ffmpeg"
    tool.write_text("#!/bin/sh\nfor last; do :; done\n" + body + "\n", "utf-8")
    tool.chmod(0o755)
    rows = format_capabilities(tool)
    assert rows and {row["available"] for row in rows.values()} == {works}


@pytest.mark.parametrize("bad", [None, "id text start_ms end_ms", ["id", "text", "start_ms", "end_ms"], dict(id="b", text="x", start_ms=0)])
def test_a_rescue_file_with_a_broken_row_names_the_row(tmp_path, bad):
    from twobyteasr.exports.subtitle_rescue import RescueInputError, read_rescue_input
    path = tmp_path / "字幕.json"
    good = dict(id="a", text="一", start_ms=0, end_ms=900)
    path.write_text(json.dumps(dict(kind="2byteasr-subtitle-export", schema_version=1, cues=[good, bad])), "utf-8")
    with pytest.raises(RescueInputError, match="第 2 条"):
        read_rescue_input(path)
    path.write_text(json.dumps(dict(kind="2byteasr-subtitle-export", schema_version=1, cues=[good])), "utf-8")
    assert [cue.text for cue in read_rescue_input(path)[0].cues] == ["一"]


# ---- 存檔 ------------------------------------------------------------------------------------------------

def test_two_saves_are_the_same_only_when_nothing_was_written_between():
    from twobyteasr.projects.persistence_queue import same_content

    @dataclass(frozen=True)
    class Saved:
        content: object
        content_token: object = None
        generation: int = 0
        updated_at: str = ""
    content, token = ["一"], object()
    first = Saved(content, token, 1, "早")
    assert same_content(first, first) and same_content(first, replace(first, generation=2, updated_at="晚"))
    assert not same_content(first, replace(first, content_token=object())) and not same_content(first, replace(first, content=["一"]))
    assert not same_content(first, replace(first, content_token=None))
    assert same_content(Saved(["一"], None, 1), Saved(["一"], None, 2)) and not same_content(Saved(["一"]), Saved(["二"]))


# ---- 字幕 ------------------------------------------------------------------------------------------------

def test_a_suggestion_that_leaves_one_english_word_alone_is_not_taken():
    from twobyteasr.subtitle_rules.language_rules import language_scope
    from twobyteasr.subtitle_rules.sentence_refine import validate_action
    text = "Maybe we should go left and grab the shield"
    ask = lambda *cuts: dict(cue_id="1", action="split", split_after_chars=[text.index(word) + len(word) - 1 for word in cuts])  # noqa: E731
    with language_scope("en"):
        assert validate_action(text, ask("left")).split_after_chars == [text.index("left") + 3]
        assert validate_action(text, ask("Maybe")) is None
        assert validate_action(text, ask("the")) is None
        assert validate_action(text, ask("left", "and")) is None


def test_short_japanese_lines_join_in_the_order_they_were_said():
    """送進來的順序亂了也一樣：先說的在前面，時間從第一句開始到最後一句結束。"""
    from twobyteasr.subtitle_rules.cue_cleanup import merge_short_japanese_cues
    from twobyteasr.subtitle_rules.language_rules import language_scope
    rows = [core.SubtitleCue(2, 1.9, 2.8, "行きます"), core.SubtitleCue(1, 1.0, 1.8, "今から")]
    with language_scope("ja"):
        joined = merge_short_japanese_cues(rows)
    assert [(row.text, row.start, row.end) for row in joined] == [("今から行きます", 1.0, 2.8)]


@pytest.mark.parametrize("first, last, wanted", [(5100, 5250, (5100, None)), (5250, 9000, None), (5100, 9000, (5100, None))])
def test_fixing_a_line_by_its_sound_never_leaves_it_too_short_to_read(monkeypatch, first, last, wanted):
    """依聲音修軸時，某一邊差太多就不動；只動一邊會讓字幕短到看不清，就整條不動。"""
    from types import SimpleNamespace
    from twobyteasr.timeline import studio_timing
    cue = StudioCue("a", 5000, 5300, "短句")
    made = SubtitleProject(StudioMedia("", duration_ms=20_000), cues=[cue])
    monkeypatch.setattr(studio_timing, "measured_words", lambda _project, _cue: ((SimpleNamespace(start_ms=first, end_ms=last),), "measured"))
    found = studio_timing.recommend_cue_alignment(made, cue)
    if wanted is None:
        assert found is None
    else:
        start = cue.start_ms if found.recommended_start is None else found.recommended_start
        end = cue.end_ms if found.recommended_end is None else found.recommended_end
        assert start == wanted[0] and end - start >= 80


def test_a_wrong_name_in_the_translation_is_named_as_it_stands_there(store):  # noqa: F811
    from tests.test_multilingual_terms import m, policy, t
    for name, wrong in (("Aria", ["Alyria", "Arya"]), ("Bone Dragon", ["Skeleton Dragon"])):
        concept = m.concept(name, "en")
        concept["names"]["en"]["mistranslations"] = wrong
        m.save_concept(store, "test", concept)
    rows = m.target_candidates(t.freeze(policy(store)), "en", "Arya met the Skeleton Dragon")
    assert {row["name"]: row["wrong_in_text"] for row in rows} == {"Aria": ["Arya"], "Bone Dragon": ["Skeleton Dragon"]}


# ---- 重試之後 --------------------------------------------------------------------------------------------

def test_a_step_done_again_also_settles_the_task_it_belongs_to(tmp_path, monkeypatch):
    """在工作台補做完失敗的步驟：任務清單裡的那個任務也要變成完成，報告要是補完後的樣子。"""
    from types import SimpleNamespace
    from PySide6.QtGui import QUndoStack
    from tests.test_stage_recovery import fixture
    from twobyteasr.app.stage_retry_commit import commit_unit_result
    from twobyteasr.projects.studio_project import save_project
    from twobyteasr.recognition.processing_recovery import recover_units
    from twobyteasr.recognition.service import RunOptions
    from twobyteasr.recognition.task_journal import TaskJournal, read_record
    monkeypatch.setenv("TWOBYTEASR_DATA_ROOT", str(tmp_path / "data"))
    made, report = fixture()
    made.generation_metadata["job_id"] = report["job_id"] = "job1"
    path = save_project(made, tmp_path / "live.2byteproj")
    media = tmp_path / "source.wav"
    media.write_bytes(b"sound")
    journal = TaskJournal("job1").create([str(media)], RunOptions(job_id="job1")).acquire()
    journal.record["status"] = "partial"
    journal.record["result"].update(outputs=dict(project=str(path)))
    journal._save()
    journal.close()
    unit = dict(recover_units(made, report)[0], status="completed_no_change")
    studio = SimpleNamespace(session=SimpleNamespace(project=made, undo_stack=QUndoStack()), project_path=None)
    with pytest.raises(ValueError, match="保存路径"):
        commit_unit_result(studio, report, unit)
    assert "processing_recovery" not in made.generation_metadata and read_record(TaskJournal("job1").path)["status"] == "partial"
    studio.project_path = path
    commit_unit_result(studio, report, unit)
    saved = read_record(TaskJournal("job1").path)
    assert saved["status"] == "completed" and [row["status"] for row in saved["task"]["optional_attempts"]] == ["completed_no_change"]
    with open(saved["task"]["optional_report"], encoding="utf-8") as stream:
        assert json.load(stream)["job_id"] == "job1"


# ---- 播放與聲音 ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("found, usable", [(("ready.mkv", "proxy", None), True), (("ready.mkv", "indexed", True), True), (("ready.mkv", "indexed", False), False), (("ready.mkv", "indexed", None), False)])
def test_a_recording_whose_clock_is_not_checked_yet_is_not_played(monkeypatch, found, usable):
    """錄播檔的時間還沒核對過（或核對出來有缺口）就不能拿來播，否則字幕會慢慢對不上。"""
    from types import SimpleNamespace
    from twobyteasr.playback import project_edl
    path, kind, identity = found
    clock = iter(range(100))
    monkeypatch.setattr(project_edl.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(project_edl.time, "sleep", lambda _seconds: None)
    cache = SimpleNamespace(playback_source=lambda _source: (path, kind), sync_map=lambda _source: None if identity is None else SimpleNamespace(is_identity=identity))
    if usable:
        assert project_edl._recording_source("live.flv", cache, lambda: False, 5) == path
    else:
        with pytest.raises(TimeoutError):
            project_edl._recording_source("live.flv", cache, lambda: False, 5)


def test_a_pause_late_in_a_long_recording_is_found_where_it_is():
    """量聲音是一分鐘一分鐘接起來的，每段多一格就會越後面越偏；第六分鐘的停頓也要在原位。"""
    import numpy as np
    from twobyteasr.recognition.boundary_grades import SpeechBand
    rate, minutes, start, end = 16_000, 6, 350_000, 350_600
    pick = np.random.default_rng(3)
    sound = (pick.standard_normal(rate * 60 * minutes) * 6000).astype(np.int16)
    sound[start * rate // 1000:end * rate // 1000] = 0
    band = SpeechBand(sound, rate)
    assert band.db.size * band.hop_ms <= 60_000 * minutes
    found = band.pause(start, end)
    assert found is not None and abs(found[0] - start) <= 30 and abs(found[1] - end) <= 30


def test_names_on_a_wiki_page_are_taken_from_its_links_too():
    from twobyteasr.glossary.smart_glossary import StructuredWikiSource
    page = "<h2>角色</h2><p><a href='/a'>艾莉亞</a>與<a href='/b'>骨龍</a></p><ul><li>派蒙</li></ul><table><tr><td>風之翼</td><td>說明文字</td></tr></table>"
    terms = [row.term for row in StructuredWikiSource().collect("遊戲", page)]
    assert {"艾莉亞", "骨龍", "派蒙", "風之翼"} <= set(terms) and "說明文字" not in terms and len(terms) == len(set(terms))
