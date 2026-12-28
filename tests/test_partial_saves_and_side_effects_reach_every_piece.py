"""只存「改過的部分」、只換「有問題的字」、只複製「選到的屬性」：該動的每一塊都要動到，不該動的不能被連累。"""
import copy
import time
from types import SimpleNamespace

import pytest

import subtitle_core  # noqa: F401
from tests.test_clip_attributes_20261216 import found as clip_of, project as two_clips  # noqa: F401  (fixture)
from tests.test_every_later_change_reaches_the_file import COMMANDS, Studio, content, original  # noqa: F401  (fixture)
from tests.test_every_project_field_survives_saving import lost
from twobyteasr.glossary.terminology import GlossaryLibrary, GlossarySnapshot, TermEntry, TermResolver
from tests.test_waveform_shows_sound_where_it_is import FFMPEG, recording
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_autosave_revision, save_project


# ---- 自動保存只寫差異 --------------------------------------------------------------------------------------

class Keeper(Studio):
    """像工作室一樣連續自動保存到同一個復原檔：第一次整份，之後只寫改過的部分。"""

    def recover(self, folder):
        self.saves += 1
        path, _ = save_autosave_revision(self.store.refresh_persistence(self.saves), folder / "studio.2byteproj", base=folder / "recovery")
        self.files = sorted(item.name for item in path.parent.iterdir())
        return path


@pytest.mark.parametrize("name", [name for name in COMMANDS if name != "復原"] + ["每一種都做一次"])
def test_a_crash_after_a_small_change_loses_nothing(original, tmp_path, name):  # noqa: F811
    """當掉之後從復原檔打開：剪輯、音量、字幕，最後一次自動保存之前改的都要在。"""
    studio = Keeper(original)
    studio.recover(tmp_path)
    whole = len(studio.files)
    for step in ([step for step in COMMANDS if step != "復原"] if name.startswith("每一種") else [name]):
        COMMANDS[step](studio, 6)
        path = studio.recover(tmp_path)
        assert len(studio.files) == whole + 1, "小改動只另外寫一個差異檔"
        assert lost(content(save_project(copy.deepcopy(studio.project), tmp_path / "whole.2byteproj")), content(path)) == [], step


# ---- 專名更正 --------------------------------------------------------------------------------------------

def test_two_corrections_that_would_chain_do_not_cancel_a_third():
    """「甲乙」各自換好以後剛好又變成另一個錯字：這兩個先不換，但同一句裡不相干的更正要照做。"""
    resolver = TermResolver(GlossarySnapshot((GlossaryLibrary("game", "遊戲", "1", terms=(
        TermEntry("火球術", ("火求術",)), TermEntry("冰", ("兵",)), TermEntry("牆", ("強",)), TermEntry("寒冰牆壁", ("冰牆",)))),)))
    assert resolver.resolve("火求術").text == "火球術"
    result = resolver.resolve("火求術打中兵強")
    assert result.text.startswith("火球術打中"), "不相干的更正不能一起取消"
    assert resolver.resolve(result.text).text == result.text, "再跑一次不會又變"


# ---- 任務紀錄 --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("count", [1, 2])
def test_a_finished_task_leads_to_its_project(tmp_path, count):
    """任務完成後，歷史紀錄裡的「打開工程」要找得到檔案；只處理一支影片時也一樣。"""
    from twobyteasr.recognition.service import MediaResult, RunOptions
    from twobyteasr.recognition.task_journal import TaskJournal, read_record
    films = [str(tmp_path / f"{number}.mp4") for number in range(count)]
    journal = TaskJournal(f"finish{count}", tmp_path / "tasks").create(films, RunOptions(job_id=f"finish{count}")).acquire()
    journal.finish([MediaResult(film, "success", job_id=f"finish{count}", project_path=str(tmp_path / f"{number}.2byteproj")) for number, film in enumerate(films)])
    journal.close()
    assert read_record(journal.path)["result"]["outputs"]["project"] == str(tmp_path / f"{count - 1}.2byteproj")


# ---- 複製屬性與語言確認 ------------------------------------------------------------------------------------

def test_the_turning_point_of_a_clip_is_copied_with_its_place(two_clips):  # noqa: F811
    from twobyteasr.timeline.clip_attributes import capture, paste_command
    one, two = clip_of(two_clips, "one"), clip_of(two_clips, "two")
    for name, value in (("anchor_x", .2), ("anchor_y", .9), ("rotation", 30.)):
        setattr(one.transform, name, value)
    paste_command(two_clips, capture(two_clips, "one"), {"place"}, ["two"]).redo()
    assert (two.transform.anchor_x, two.transform.anchor_y, two.transform.rotation) == (.2, .9, 30.)
    one.transform = type(one.transform)(anchor_y=.8)
    assert capture(two_clips, "one").groups == ("place",), "只改了錨點也算改過位置"


def test_confirming_one_mixed_part_leaves_the_others_open():
    from twobyteasr.timeline.language_review_commands import ConfirmMixedLanguageCommand
    regions = [dict(id=key, status="observation", reason=reason, start_sample=0, end_sample=16_000)
               for key, reason in (("o1", "language_guard_pending"), ("o2", "language_guard_pending"), ("o3", "silence"))]
    made = SubtitleProject(StudioMedia("a.wav", duration_ms=1000))
    made.generation_metadata["transcript_acceptance"] = {"observed_ranges": copy.deepcopy(regions)}

    def confirmed():
        return [row["id"] for row in made.generation_metadata["transcript_acceptance"]["observed_ranges"] if row.get("confirmed_mixed_language")]
    ConfirmMixedLanguageCommand(made, "o3").redo()
    assert confirmed() == [], "這一段不是在問語言"
    ConfirmMixedLanguageCommand(made, "o2").redo()
    assert confirmed() == ["o2"]


# ---- 多音軌與快取 ----------------------------------------------------------------------------------------

def test_a_remembered_track_choice_belongs_to_its_file():
    from twobyteasr.timeline.audio_stream_lanes import source_key
    lanes = [dict(fingerprint="", asset_id="film-a", ordinal=1, stream_index=2), dict(fingerprint="", asset_id="film-b", ordinal=1, stream_index=2),
             dict(fingerprint="print", asset_id="film-a", ordinal=1, stream_index=2), dict(fingerprint="", asset_id="film-a", ordinal=0, stream_index=2)]
    assert len({source_key(lane) for lane in lanes}) == 4


def test_a_changed_vocabulary_is_not_answered_from_the_old_cache(monkeypatch):
    """詞庫改過後，之前用舊詞庫校對的結果不能再拿來用；詞庫沒變就可以。"""
    from twobyteasr.recognition import cache
    from twobyteasr.recognition.run_context import RuntimeContext
    import subtitle_core as legacy

    def signature(word):
        context = RuntimeContext()
        context.enable_domain_terms = True
        context.glossary_snapshot = GlossarySnapshot((GlossaryLibrary("game", "遊戲", "1", terms=(TermEntry(word),)),))
        monkeypatch.setattr(cache, "get_runtime_context", lambda: context)
        monkeypatch.setattr(legacy, "get_runtime_context", lambda: context, raising=False)
        return cache.cache_stage_signature("polished")
    assert signature("火球術") == signature("火球術") != signature("火焰術")


@pytest.mark.skipif(not FFMPEG, reason="需要 ffmpeg")
def test_a_waveform_cut_short_on_disk_is_drawn_again(tmp_path):
    """波形檔被截短（磁碟滿、同步到一半）：要重新產生，不能把半條波形當成整支影片。"""
    from twobyteasr.playback.waveform_cache import WaveformCache, generate_waveform_cache_incremental
    sound = recording(tmp_path / "talk.wav", 12, {2000: .25, 9500: .8})
    folder = generate_waveform_cache_incremental(sound, FFMPEG, cache_root=tmp_path / "cache")
    level = max(folder.glob("lod*.f32"), key=lambda file: file.stat().st_size)
    whole = level.read_bytes()
    level.write_bytes(whole[:len(whole) // 2])
    again = generate_waveform_cache_incremental(sound, FFMPEG, cache_root=tmp_path / "cache")
    assert (again / level.name).read_bytes() == whole
    found, pairs = WaveformCache(again).read_window(9000, 11_000, 400)
    assert float(pairs[:, 1].max()) > .7


# ---- 播放與位置 ------------------------------------------------------------------------------------------

def test_the_playing_time_never_steps_back_by_itself():
    from twobyteasr.playback.playback_clock import PlaybackClock
    clock = PlaybackClock(now=0.0)
    clock.force_position(4000.0, paused=False, now=0.0, reason="fixture")
    assert clock.sample_presentation(elapsed_ms=300).presentation_media_ms == 4300.0
    assert clock.sample_presentation(elapsed_ms=250).presentation_media_ms == 4300.0, "量到的時間晚了一點，畫面上的時間不倒退"
    assert clock.sample_presentation(elapsed_ms=400).presentation_media_ms == 4400.0
    clock.force_position(1000.0, paused=False, now=0.0, reason="使用者跳回去")
    assert clock.sample_presentation(elapsed_ms=0).presentation_media_ms == 1000.0


def test_a_caption_can_turn_around_its_very_edge():
    from twobyteasr.caption_style.caption_layer_transform import transform_command
    made = SubtitleProject(StudioMedia("", duration_ms=9000), cues=[StudioCue("a", 0, 1000, "一句")])
    made.validate()
    for edge in (0, 1):
        transform_command(made, ["a"], "original", {"anchor_x": edge}).redo()
        assert made.cues[0].transform["language_layers"]["original"]["anchor_x"] == edge
    for outside in (-.01, 1.01):
        with pytest.raises(ValueError):
            transform_command(made, ["a"], "original", {"anchor_x": outside})


def test_a_sound_track_that_was_separated_answers_for_itself():
    """聲音和畫面已經解除連結：選這條音軌來辨識時，不能跑去聽原本那條畫面的聲音。"""
    from twobyteasr.playback.audio_graph import audio_lane_ids
    group = lambda sound, linked: SimpleNamespace(audio_track_id=sound, video_track_id="V1", linked=linked)
    made = SimpleNamespace(audio_tracks=[SimpleNamespace(id="A1"), SimpleNamespace(id="A2")], av_track_groups=[group("A1", True), group("A2", False)])
    assert audio_lane_ids(made) == [("A1", "V1"), ("A2", "A2")]


# ---- 上網查證 --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("stop", ["cancel", "deadline"])
def test_reading_a_web_page_stops_when_asked_or_when_time_is_up(stop):
    from twobyteasr.glossary.domain_terms import _bounded_response_text
    read = []

    def pieces(**_options):
        for number in range(5):
            read.append(number)
            yield b"page"
    page = SimpleNamespace(headers={}, encoding="utf-8", iter_content=pieces)
    assert _bounded_response_text(page) == "page" * 5
    read.clear()
    with pytest.raises(TimeoutError):
        _bounded_response_text(page, **(dict(cancel_check=lambda: len(read) > 1) if stop == "cancel" else dict(deadline=time.monotonic() - 1)))
    assert len(read) == (2 if stop == "cancel" else 1)


@pytest.mark.parametrize("before", [None, {}, {"verified_ids": None}])
def test_nothing_to_check_again_is_not_an_error(before):
    from twobyteasr.glossary.domain_terms import retry_pending_term_verification
    assert retry_pending_term_verification([], "片名", before).status == "not_run"
