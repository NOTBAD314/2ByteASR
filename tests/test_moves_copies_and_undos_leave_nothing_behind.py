"""移動、貼上、分割後復原、補跑沒完成的部分：連動的聲音、逐字時間、選取與清單都要對，圖片或過期的結果不能蓋掉譯文。"""
import copy
import os
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QMimeData
from PySide6.QtWidgets import QApplication

from tests.test_limits_and_leftovers_are_read_correctly import context, search_provider  # noqa: F401  (fixture)
from tests.test_locks_hold_for_every_edit import app, linked_lane, project, second_track, song_lane  # noqa: F401  (fixture)
from tests.test_manual_translation_track import page  # noqa: F401  (fixture)
from tests.test_subtitle_translation import FakeProvider, make_project, run
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.subtitle_rules import subtitle_translation as st


@pytest.fixture(autouse=True)
def tidy(app):  # noqa: F811
    yield
    app.clipboard().clear()  # 離屏時留在剪貼簿的內容會讓程式結束時當掉


# ---- 移動 --------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("delta", [1500, -4000, -99_000])
def test_moving_a_selection_moves_picture_sound_and_caption_by_the_same_amount(project, delta):  # noqa: F811
    """框選畫面、它的聲音、配樂與字幕一起移：每一樣都移一樣多，長度與來源範圍不變；最前面的碰到開頭就停。"""
    from twobyteasr.timeline.studio_selection import ClipSelection, move_selection_command
    picture, sound, song = second_track(project).clips[0], linked_lane(project, second_track(project)).clips[0], song_lane(project).clips[0]
    chosen = ClipSelection(video_ids={picture.id}, audio_ids={sound.id, song.id}, cue_ids={"host"})

    def places():
        found = {clip.id: (clip.timeline_in_ms, clip.timeline_out_ms, clip.source_in_ms, clip.source_out_ms) for track in (*project.video_tracks, *project.audio_tracks) for clip in track.clips}
        return {**found, **{cue.id: (cue.start_ms, cue.end_ms, 0, 0) for cue in project.cues}}
    before = places()
    command = move_selection_command(project, chosen, delta)
    command.redo()
    moved, after = max(delta, -before[picture.id][0]), places()
    for name, (start, end, low, high) in before.items():
        by = moved if name in {picture.id, sound.id, song.id, "host"} else 0
        assert after[name] == (start + by, end + by, low, high), name
    command.undo()
    assert places() == before


def test_a_pasted_caption_still_finds_its_own_sound_after_it_is_moved():
    """貼上之後再移動：校對時要拿得到同一段聲音辨識出來的內容，和原本那句一樣。"""
    from tests.test_a_copied_caption_is_complete_and_separate import by_id, paste, source, words
    from twobyteasr.recognition.asr_source_evidence import cue_source_hypotheses
    from twobyteasr.timeline.caption_copy_command import capture_captions
    from twobyteasr.timeline.studio_commands import BatchTimingCommand
    p = source()
    _command, (made,) = paste(p, capture_captions(p, ["c5"]), 100_000)
    evidence = lambda cue: [(row["model"], row["observed_text"], row["original_start_ms"], row["original_end_ms"], row["start_ms"] - cue.start_ms, row["end_ms"] - cue.start_ms) for row in cue_source_hypotheses(p, cue)]
    heard, spoken = evidence(by_id(p, "c5")), words(p, by_id(p, "c5"))
    start, end = made.start_ms + 7000, made.end_ms + 7000
    BatchTimingCommand(p, {made.id: (start, end)}, text="移動").redo()
    made = by_id(p, made.id)
    assert (made.start_ms, made.end_ms) == (start, end) and words(p, made) == spoken and spoken
    assert {row[0] for row in heard} == {"moss", "firered"} and evidence(made) == heard


# ---- 復原 --------------------------------------------------------------------------------------------------------

def test_undoing_a_split_selects_the_caption_that_is_still_there(app, tmp_path):  # noqa: F811
    """分割後選了後半句再復原：後半句已經不存在，選取要回到整句，重做後保持在那裡。"""
    from tests.test_split_journal_20261208 import page_for, split
    from twobyteasr.projects.studio_runtime_state import state_for
    window, stack, _owner = page_for(tmp_path, "records")
    made = window.project
    command = split(made, "c20")
    stack.push(command)
    runtime = state_for(made)
    assert command.ids[0] == "c20" and len(command.ids) == 2
    runtime.selected_cue_id = command.ids[1]
    stack.undo()
    assert runtime.selected_cue_id == "c20"
    stack.redo()
    assert runtime.selected_cue_id == "c20"
    runtime.selected_cue_id = "c41"
    stack.undo()
    assert runtime.selected_cue_id == "c41", "選著別句時不動它"


# ---- 補跑沒完成的部分 ---------------------------------------------------------------------------------------------

def test_a_retry_does_not_land_on_a_translation_changed_meanwhile():
    from twobyteasr.recognition.processing_recovery import capture_unit, input_matches
    p = SubtitleProject(StudioMedia("a.mp4", duration_ms=60_000), cues=[StudioCue("a", 1000, 2500, "一", "S01"), StudioCue("b", 3000, 4000, "二", "S01")])
    p.validate()
    st.set_manual(p, "a", "one")
    captured = capture_unit(p, dict(capture_by_id=True, cue_ids=["a"]))
    st.set_manual(p, "b", "two")
    assert input_matches(p, captured), "別句的譯文不相干"
    st.set_manual(p, "a", "使用者剛改的")
    assert not input_matches(p, captured)


def test_a_caption_waiting_for_line_breaks_is_listed_once():
    """同一句既在斷句失敗清單、又在沒做 AI 斷句的範圍裡：只列一次，不會送兩次。"""
    from twobyteasr.recognition.processing_recovery import recover_units
    p = SubtitleProject(StudioMedia("a.mp4", duration_ms=60_000), cues=[StudioCue(name, at, at + 900, "字") for name, at in (("a", 1000), ("b", 3000), ("c", 5000))])
    p.studio_state["ai_sentence_refine"] = dict(failed_cue_ids=["b"], last_error="斷句沒過")
    p.generation_metadata.update(job_id="j", grouping_pending=[dict(batch_id="b1", source_segment_ids=[1, 2, 3])], segmentation_source_spans=dict(
        cues={name: dict(origin="local", parts=[dict(source_id=number)]) for number, name in enumerate("abc", 1)}))
    p.validate()
    units = [unit for unit in recover_units(p, {}) if unit["stage"] == "grouping"]
    assert sorted(name for unit in units for name in unit["cue_ids"]) == ["a", "b", "c"]


def test_the_last_line_is_searched_again_too(context, monkeypatch):  # noqa: F811
    from twobyteasr.glossary import domain_terms
    _owner, calls = search_provider(context, monkeypatch, lambda ids: ({"checked_ids": ids, "unchecked_ids": [], "mappings": []}, True))
    for name, value in dict(load_glossary=[], load_verified_game_terms=[], load_content_context="測試", collect_stable_moss_term_candidates=[]).items():
        monkeypatch.setattr(domain_terms, name, lambda *_args, _value=value, **_more: _value)
    from tests.test_limits_and_leftovers_are_read_correctly import cue
    result = domain_terms.retry_pending_term_verification([cue(1, "已核验"), cue(2, "失败术语"), cue(3, "也没查到")], "素材", {"verified_ids": [1]}, context[2])
    assert sorted(number for ids in calls for number in ids) == [2, 3] and result.checked_ids == {2, 3}


def test_continuing_without_a_task_record_starts_over_instead_of_failing():
    from twobyteasr.recognition import delivery_checkpoint
    assert delivery_checkpoint.load(SimpleNamespace(resume=True, retry_incomplete=False, media_index=0, task_journal=None)) is None


# ---- 譯文 --------------------------------------------------------------------------------------------------------

def test_pasting_a_picture_never_empties_a_translation(page):  # noqa: F811
    from twobyteasr.studio.studio_translation_edit import paste_translation
    st.set_manual(page.project, "171", "原本的譯文")
    page.timeline.select_translation("171")
    picture = QMimeData()
    picture.setData("application/x-picture", b"\x89PNG")
    QApplication.clipboard().setMimeData(picture)
    before = st.snapshot(page.project)
    assert not paste_translation(page)
    assert st.snapshot(page.project) == before


def test_a_suggestion_for_a_translation_edited_since_is_not_accepted():
    """AI 建議出來之後，使用者又改了那句譯文：接受建議時不能蓋掉剛改的字；沒動過的那句照常接受。"""
    p = make_project()
    st.set_manual(p, "c0", "冲啊！")
    st.set_manual(p, "c1", "等等！")
    offered = run(p, FakeProvider(), ["c0", "c1"])
    suggested = offered.suggestions["c1"].text
    st.set_manual(p, "c0", "剛剛又改過")
    st.accept_suggestions(p, offered)
    kept = st.records_of(p)
    assert kept["c0"]["text"] == "剛剛又改過" and kept["c1"]["text"] == suggested != "等等！"


@pytest.mark.parametrize("said, wrong", [
    ("他付了100美元买票", "He paid $100 (¥100) for the ticket"), ("他付了100美元买票", "He paid $100 and another $100 for the ticket"), ("他付了100美元买票", "He paid ¥100 for the ticket")])
def test_an_amount_in_a_second_currency_is_not_let_through(said, wrong):
    from twobyteasr.subtitle_rules.translation_fidelity import quantity_mismatch
    assert not quantity_mismatch(said, "He paid $100 for the ticket", "zh", "en")
    assert quantity_mismatch(said, wrong, "zh", "en")


@pytest.mark.parametrize("before, target", [("we said no", "so"), ("they do not", "now"), ("not today", "note")])
def test_a_correction_never_takes_away_a_no(before, target):
    """改字時把「不」改掉意思就反了，放在句尾也一樣。"""
    from twobyteasr.subtitle_rules.correction_risk import NEGATION, assess_patch
    word = next(word for word in before.split() if word in NEGATION)
    start = before.index(word)
    allowed, why = assess_patch(word, target, before, start, start + len(word), language="en", lexicon=(target,), references=(before[:start] + target + before[start + len(word):],))
    assert (allowed, why) == (False, "negation_changed")


# ---- 聲音總軌、剪輯稿、給別的軟體的檔案 -----------------------------------------------------------------------------

def test_only_a_track_that_exists_can_be_the_main_sound(project):  # noqa: F811
    from twobyteasr.timeline.studio_media_commands import AudioMasterCommand
    from twobyteasr.timeline.studio_media_pool import audio_master_mode, audio_master_track_id
    before = copy.deepcopy(project.to_dict())
    with pytest.raises(Exception):
        AudioMasterCommand(project, "沒有這條軌道")
    assert {key: value for key, value in project.to_dict().items() if key != "updated_at"} == {key: value for key, value in before.items() if key != "updated_at"}
    lane = second_track(project)
    chosen = AudioMasterCommand(project, lane.id)
    chosen.redo()
    assert (audio_master_mode(project), audio_master_track_id(project)) == ("manual", lane.id)
    everything = AudioMasterCommand(project, "", mode="mix_all")
    everything.redo()
    assert audio_master_mode(project) == "mix_all"
    everything.undo()
    assert (audio_master_mode(project), audio_master_track_id(project)) == ("manual", lane.id)


def test_titles_in_the_other_editor_are_named_after_what_they_say():
    import xml.etree.ElementTree as ET
    from twobyteasr.exports.subtitle_formats_extra import compile_fcpxml
    rows = [SimpleNamespace(start_ms=at, end_ms=at + 900, text=text, speaker_id="S1") for at, text in ((0, "第一行\n第二行"), (1000, "長" * 60))]
    titles = list(ET.fromstring(compile_fcpxml(rows, name="t", fps=25).split("<!DOCTYPE fcpxml>")[1]).iter("title"))
    assert [title.get("name") for title in titles] == ["第一行 第二行", "長" * 40]


@pytest.mark.parametrize("loud, peak, expected", [(-20., -30., (6., False)), (-60., -70., (24., True)), (50., 20., (-60., True)), (-20., -3., (2., False))])
def test_a_loudness_target_out_of_reach_is_said_to_be_so(loud, peak, expected):
    from twobyteasr.playback.project_loudness import match_gain
    result = match_gain(loud, peak)
    assert (result["gain_db"], result["range_limited"]) == expected


def test_a_mask_can_be_tracked_onward_from_beyond_its_last_key(tmp_path):
    """播放頭停在最後一個關鍵幀之後開始追蹤：照最後一個關鍵幀往下追；改了那個關鍵幀就不能用舊結果。"""
    from twobyteasr.media import mask_track_cache
    from twobyteasr.timeline.object_masks import Key, ObjectMask, Shape
    files = [tmp_path / name for name in ("film.mp4", "model.bin", "worker.py")]
    for file in files:
        file.write_bytes(b"x")
    film, model, worker = files
    made = lambda size: ObjectMask("m", (Key(0, Shape.box("rect", (.1, .1, .3, .3))), Key(1000, Shape.box("rect", (.2, .2, .4, size)), manual=False)))
    name = lambda mask, anchor: mask_track_cache.run_id(SimpleNamespace(path=str(film), max_side=720), anchor, mask, 1, 0, 5000, 40, str(model), str(worker))
    assert name(made(.5), 2000) == name(made(.5), 2000) != name(made(.6), 2000)
    assert name(made(.5), 1000) != name(made(.6), 1000) and name(made(.5), 0) == name(made(.6), 0), "從第一個開始追時，後面自動產生的會被重算"


@pytest.mark.skipif(os.name == "nt", reason="在 Windows 建立連結需要權限")
def test_leftovers_reached_through_a_link_are_left_alone(tmp_path):
    """清理殘檔時只動自己確定的位置：路徑經過連結就不刪。"""
    import json
    import socket
    from twobyteasr.exports import export_scratch as scratch
    real, notes = tmp_path / "real", tmp_path / "notes"
    real.mkdir()
    notes.mkdir()
    (tmp_path / "link").symlink_to(real, target_is_directory=True)
    gone = 2 ** 22 + 12345  # 不存在的程序
    left = {}
    for number, folder in enumerate((tmp_path / "link", real)):
        token = f"{number}" * 32
        path = folder / f".film.{token}.partial.mp4"
        path.write_bytes(b"half")
        info = path.lstat()
        left[folder.name] = path
        (notes / f"{token}.json").write_text(json.dumps(dict(output=str(folder / "film.mp4"), path=str(path), kind="partial", identity=[info.st_dev, info.st_ino], host=socket.gethostname(), pid=gone)), "utf8")
    scratch.recover(notes=notes)
    assert left["link"].exists() and not left["real"].exists()
