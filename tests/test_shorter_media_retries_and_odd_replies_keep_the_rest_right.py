"""換成比較短的影片、合併舊格式的譯文、AI 回覆夾雜雜訊、來源順序亂掉：該對的那一部分仍然要對。"""
import copy

import pytest
from PySide6.QtGui import QUndoStack

import subtitle_core  # noqa: F401  產品的載入順序：先它，再其他模組
from tests.test_a_cut_in_the_text_lands_where_it_is_heard import make
from tests.test_ai_cut import _project, media, sheet  # noqa: F401  (fixture)
from tests.test_each_syllable_lights_when_it_is_sung import SNAPSHOT, answering, chinese, segments  # noqa: F401  (fixture)
from tests.test_frame_hold_20261216 import needs_ffmpeg
from tests.test_locks_hold_for_every_edit import app  # noqa: F401  (fixture)
from tests.test_open_followup_merge import sample
from tests.test_translations_and_copies_follow_the_right_line import page  # noqa: F401  (fixture)
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.timeline.studio_edit_sequence import VideoSegment, sequence_of


# ---- 換影片 ------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("length, expected", [
    (5_000, [("a", 0, 3000, 0, 3000), ("c", 4000, 5000, 5000, 6000)]),
    (12_000, [("a", 0, 3000, 0, 3000), ("b", 6000, 8000, 3000, 5000), ("c", 4000, 12_000, 5000, 13_000)])], ids=["shorter", "longer"])
def test_each_cut_of_a_replaced_film_ends_where_the_new_film_ends(length, expected):
    """舊工程的剪輯段落和片段編號不同。換成較短的影片：超出的段落拿掉、跨過結尾的縮短；換成較長的，只有原本播到最後的那段跟著變長。"""
    from twobyteasr.timeline.studio_media_commands import media_graph_command
    from twobyteasr.timeline.studio_media_pool import relink_media_asset
    p = SubtitleProject(StudioMedia("/影片/舊.mp4", duration_ms=8000, width=640, height=360, fingerprint="first"))
    p.validate()
    asset = p.media_pool[0]
    path = asset.canonical_source
    sequence_of(p).segments = [VideoSegment("a", path, 0, 3000, 0, 3000), VideoSegment("b", path, 6000, 8000, 3000, 5000), VideoSegment("c", path, 4000, 8000, 5000, 9000)]
    shown = lambda: [(part.id, part.source_in_ms, part.source_out_ms, part.timeline_in_ms, part.timeline_out_ms) for part in sequence_of(p).segments]
    before, stack = shown(), QUndoStack()
    identity = dict(fingerprint="second", duration_ms=length, has_video=True, has_audio=False, width=640, height=360)
    stack.push(media_graph_command(p, "重新链接素材", lambda working: relink_media_asset(working, asset.asset_id, "/影片/新.mp4", fingerprint="second", identity=identity)))
    assert shown() == expected
    stack.undo()
    assert shown() == before


# ---- 譯文 --------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("ids", [("24", "25"), ("24", "25", "26")])
def test_merging_lines_of_an_old_project_joins_their_translations_in_order(ids):
    """舊工程只存譯文文字，沒有紀錄：合併後譯文要照時間接起來，復原後各自回去。"""
    from twobyteasr.timeline.studio_commands import merge_cues_command
    p = sample()
    p.generation_metadata["translations"] = {"26": "不过嘛", "25": "虚拟世代好可怕", "24": "好可怕"}
    before, stack = copy.deepcopy(p.generation_metadata["translations"]), QUndoStack()
    stack.push(merge_cues_command(p, ids))
    kept = p.generation_metadata["translations"]
    assert kept["24"].split() == ["好可怕", "虚拟世代好可怕", "不过嘛"][:len(ids)] and all(key not in kept for key in ids[1:])
    assert kept.get("26") == (None if "26" in ids else "不过嘛")
    stack.undo()
    assert p.generation_metadata["translations"] == before


def test_a_refused_retranslation_tells_the_reason_of_that_line(page):  # noqa: F811
    from twobyteasr.studio.translation_actions import _apply_single_retranslation
    from twobyteasr.subtitle_rules.subtitle_translation import TranslationResult
    page.session.generation = 3
    said = {cue.id: cue.text for cue in page.project.cues}["171"]
    refused = lambda **more: TranslationResult("zh-Hans", "m", "p", requested=("171",), failed={"171": "回覆少了數字"}, sources={"171": said}, **more)
    assert _apply_single_retranslation(page, page.project, 3, "171", refused()) is False
    assert "回覆少了數字" in page.save_state.text() and page.undo_stack.count() == 0
    assert _apply_single_retranslation(page, page.project, 3, "171", refused(fatal_error="額度用完")) is False
    assert "額度用完" in page.save_state.text()


# ---- AI 與貼上的清單 ---------------------------------------------------------------------------------------------

def test_noise_in_a_reply_does_not_lose_the_pauses_that_came_with_it(chinese):  # noqa: F811
    from twobyteasr.subtitle_rules import pause_marks as pm
    rows = segments("今天天气很好我们出去走走吧", "估计这把不能靠他了得靠那个人了")
    good = lambda row: dict(id=row["id"], text=row["text"].replace("很好我们", "很好，我们").replace("他了得", "他了，得"))
    clean = [row.text for row in pm.mark_pause_spaces(rows, SNAPSHOT, provider=answering(lambda lines: [good(row) for row in lines]))]
    assert clean == ["今天天气很好 我们出去走走吧", "估计这把不能靠他了 得靠那个人了"]
    noisy = lambda lines: ["說明文字", None, 7, dict(id=str(lines[0]["id"]), text="別的"), dict(text="沒有編號"), dict(id=True, text="真"), *[good(row) for row in lines]]
    assert [row.text for row in pm.mark_pause_spaces(rows, SNAPSHOT, provider=answering(noisy))] == clean


def test_a_sentence_pasted_as_an_alias_is_not_an_alias():
    """別名欄裡貼進一整句說明：太長的不當別名，同一格其他的照收。"""
    from twobyteasr.glossary.smart_glossary import parse_ai_glossary_tsv
    row, = parse_ai_glossary_tsv("迪卢克\t角色\t迪鲁克|" + "长" * 40 + "|" + "很" * 41 + "|迪卢克")
    assert row.aliases == ("迪鲁克", "长" * 40)


# ---- 字幕與聲音 --------------------------------------------------------------------------------------------------

def test_a_place_too_close_to_the_edge_still_offers_the_place_before_it():
    """可靠的切點離結尾太近而切不成：要提供前面那個切得成的位置，不是只說不行。"""
    from twobyteasr.timeline.text_split import plan_text_split
    plan = plan_text_split(*make(grades=[(2, "independent", ""), (5, "independent", "")]), 5, min_duration_ms=695)
    assert plan.split_ms is None
    project, cue = make(grades=[(4, "independent", ""), (5, "independent", "")])
    plan = plan_text_split(project, cue, 5, min_duration_ms=695)
    assert plan.split_ms is None and [(choice.kind, choice.position, choice.split_ms) for choice in plan.choices if choice.kind == "cut"] == [("cut", 4, 2000)]


def test_a_line_that_is_too_long_is_rebuilt_from_its_sources_in_time_order():
    """辨識結果送進來的順序不保證：修過長的字幕時要照時間接，文字才對得上，也才拿得回量到的時間。"""
    from twobyteasr.recognition.transcript_data import SpeechSegment, SubtitleCue
    from twobyteasr.subtitle_rules.timing import repair_overlong_cues_from_source
    parts = [("今天我們要去", 0., 2.), ("遠一點的地方", 2.4, 4.4), ("看看大海", 7., 9.)]
    sources = [SpeechSegment(number, start, end, text, .9, []) for number, (text, start, end) in enumerate(parts)]
    whole = SubtitleCue(1, 0., 9., "".join(text for text, *_ in parts))
    made = repair_overlong_cues_from_source([copy.copy(whole)], [sources[2], sources[0], sources[1]])
    assert [(row.text, row.start, row.end) for row in made] == parts


def test_cut_places_are_graded_the_same_however_the_words_arrive():
    from twobyteasr.recognition.boundary_grades import grade_caption
    piece = lambda at, start, end: dict(char_start=at, char_end=at + 2, start_ms=start, end_ms=end, start_basis="model", end_basis="model")
    first = [piece(0, 1000, 1400), piece(2, 1400, 1900), piece(4, 2100, 2600)]
    second = [piece(0, 1010, 1390), piece(2, 1410, 1890), piece(4, 2110, 2590)]
    ordered = grade_caption("今天我們出門", first, second)
    assert [row["pos"] for row in ordered if row["grade"] == "independent"] == [0, 2, 4, 6]
    assert grade_caption("今天我們出門", first[::-1], [second[1], second[2], second[0]]) == ordered


def test_two_sources_without_a_fingerprint_are_still_two_sources():
    """重新辨識一條音軌只取代那條的字幕；素材沒有指紋時也要分得出是哪一個。"""
    from twobyteasr.timeline.audio_stream_lanes import source_key
    one, other = dict(fingerprint="", asset_id="a1", ordinal=0, stream_index=1), dict(fingerprint="", asset_id="a2", ordinal=0, stream_index=1)
    assert source_key(one) != source_key(other) and source_key(one) == source_key(dict(one))


@pytest.mark.parametrize("flag, polished, grouped", [("", False, False), ("force_refresh_api_cache", True, True), ("force_refresh_polish_cache", True, False), ("force_refresh_group_cache", False, True)])
def test_asking_for_a_fresh_result_asks_again_for_the_right_steps(flag, polished, grouped):
    from twobyteasr.recognition.cache import api_stage_force_refresh
    from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
    with activate_runtime_context(RuntimeContext(**({flag: True} if flag else {})), legacy=subtitle_core):
        assert (api_stage_force_refresh("polished"), api_stage_force_refresh("grouped"), api_stage_force_refresh("local")) == (polished, grouped, False)


# ---- 樣式與剪輯稿 ------------------------------------------------------------------------------------------------

def test_a_glow_turned_off_and_on_again_is_as_strong_as_before():
    from tests.test_changing_many_captions_look_changes_only_that import recipe_of
    from twobyteasr.caption_style.style_field_patch import style_fields_command
    p = SubtitleProject(StudioMedia("a.mp4", duration_ms=9000), cues=[StudioCue("a", 0, 1000, "一句")])
    p.validate()
    for patch in ({"enabled": True, "radius": 14, "opacity": .35}, {"enabled": False}, {"enabled": True}):
        style_fields_command(p, ["a"], {}, glow_patch=patch).redo()
    glow = recipe_of(p, "a").effects["glow"]
    assert glow["enabled"] and glow["opacity"] == pytest.approx(.35) and glow["radius"] == 14


@needs_ffmpeg
def test_the_preview_of_a_cut_sheet_tells_why_each_shot_is_there(app, media, tmp_path):  # noqa: F811
    from twobyteasr.timeline import cut_compile as cc
    project, _path = _project(media, tmp_path)
    shown = cc.preview(project, sheet(media))
    assert [(row[0], row[3]) for row in shown.shots] == [("s01", "开场"), ("s02", ""), ("s03", "")]
    assert "开场" in shown.table() and [cue.id for cue in project.cues] == ["1", "2", "3", "4", "5"]
