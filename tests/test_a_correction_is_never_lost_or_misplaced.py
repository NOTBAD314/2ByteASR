"""改過的字、確認過的寫法、使用者按下的停止：後面的步驟不可以把它們弄丟、放錯位置或當作沒發生。"""
import copy
import json
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication

import subtitle_core as legacy
from tests.test_a_copied_caption_is_complete_and_separate import by_id, source, words
from tests.test_subtitle_translation import FakeProvider, make_project, run
from twobyteasr.exports.export_filtergraph import direct_video_layout
from twobyteasr.glossary.glossary_learning import GlossaryLearningStore
from twobyteasr.recognition import last_good_result
from twobyteasr.recognition.cue_forced_alignment import second_opinion
from twobyteasr.recognition.cue_word_alignment import align_text_to_tokens
from twobyteasr.recognition.service import CancelledError
from twobyteasr.recognition.transcript_data import SpeechSegment, SubtitleCue
from twobyteasr.subtitle_rules import subtitle_translation
from twobyteasr.timeline.frame_hold import _open_captions
from twobyteasr.timeline.studio_commands import BatchReplaceTextCommand, set_cues_timing_offset_command


@pytest.fixture(scope="module", autouse=True)
def app():
    return QApplication.instance() or QApplication([])


def shortened(p, key):
    """用詞庫的批次修正刪掉第一個字；剩下的字仍然有各自量到的時間。"""
    cue = by_id(p, key)
    BatchReplaceTextCommand(p, {key: cue.text[1:]}, glossary_ids=[]).redo()
    assert p.studio_state["term_word_overrides"][key]["alignment_provenance"] == "deletion_only"
    return by_id(p, key)


@pytest.mark.parametrize("moved", [340, -260])
def test_a_corrected_line_keeps_its_words_in_step_when_it_moves(moved):
    p = source()
    cue = shortened(p, "c5")
    heard, start = words(p, cue), cue.start_ms
    assert len(heard) > 1
    kept = copy.deepcopy(p.studio_state["term_word_overrides"])
    command = set_cues_timing_offset_command(p, ["c5"], moved)
    command.redo()
    cue = by_id(p, "c5")
    assert cue.start_ms == start + moved
    assert words(p, cue) == heard, "字幕移動多少，改過的每個字也要移動多少"
    command.undo()
    cue = by_id(p, "c5")
    assert cue.start_ms == start and words(p, cue) == heard and p.studio_state["term_word_overrides"] == kept


@pytest.mark.parametrize("corrected", [True, False], ids=["corrected by the glossary", "as recognized"])
def test_a_held_picture_moves_every_later_word(corrected):
    p = source()
    cue = shortened(p, "c5") if corrected else by_id(p, "c5")
    absolute = [(text, a + cue.start_ms, b + cue.start_ms) for text, a, b in words(p, cue)]
    at = absolute[1][1]                                        # 停在第二個字開始的地方，停兩秒
    _open_captions(p, at, 2000, ())
    cue = by_id(p, "c5")
    after = [(text, a + cue.start_ms, b + cue.start_ms) for text, a, b in words(p, cue)]
    assert after == [(text, a + 2000 * (a >= at), b + 2000 * (b > at)) for text, a, b in absolute]


def test_a_kept_translation_that_is_not_usable_is_asked_for_again(monkeypatch):
    """快取檔裡的內容壞掉（例如譯文就是原文），不可以直接拿來當譯文。"""
    monkeypatch.setattr(subtitle_translation, "_now", lambda: "2026-01-01T00:00:00+00:00")      # 每筆都記著存入的時間，跨過整秒就會不一樣
    project, cache = make_project(), {}
    run(project, FakeProvider(), cache=cache)
    good = json.dumps(cache, sort_keys=True)
    broken = next(key for key, value in cache.items() if "糟了" in json.dumps(value, ensure_ascii=False))
    kept = cache[broken]
    cache[broken] = {**kept, "text": "やばい"} if isinstance(kept, dict) else "やばい"
    again = FakeProvider()
    result = run(project, again, cache=cache)
    assert result.translations["c2"].text == "糟了" and "c2" not in result.cache_hits
    assert [line["id"] for call in again.calls for line in call["payload"]["lines"] if line["translate"]] == ["c2"]
    assert json.dumps(cache, sort_keys=True) == good


def test_taking_back_one_edit_leaves_what_the_other_edits_taught(tmp_path):
    store = GlossaryLearningStore(tmp_path / "learning.json")
    for token in ("第一次", "第二次"):
        store.record_manual_edit("星见鸦很强", "星见雅很强", token=token)
    assert store.revert_evidence_tokens(["第一次"]) == ["第一次"]
    kept, = store.pending()
    assert (kept["original_term"], kept["corrected_term"], kept["occurrence_count"]) == ("星见鸦", "星见雅", 1)
    assert store.revert_evidence_tokens(["第二次"]) == ["第二次"] and store.pending() == []


def test_a_spelling_added_in_another_window_is_seen_before_the_next_one_is_saved(tmp_path, monkeypatch):
    """程式記得詞庫裡有哪些寫法；詞庫檔在別處改過之後，不可以再用舊的記憶判斷有沒有衝突。"""
    from twobyteasr.glossary import mapping_transaction
    monkeypatch.setattr(legacy, "LEARNED_TERMS_PATH", str(tmp_path / "terms.json"))
    monkeypatch.setattr(legacy, "load_game_profiles", lambda: {})
    library = legacy.create_learned_content("测试", create_new=True)
    save = lambda wrong, right: mapping_transaction.commit(legacy, library, [{"from": wrong, "to": right}])
    other = tmp_path / "terms.json"
    before = other.read_bytes()
    assert save("星见鸦", "星见雅") == 1
    added = json.loads(other.read_text(encoding="utf-8"))
    other.write_bytes(before)                                  # 先回到沒有這個寫法的樣子，讓程式記得「沒有」
    with pytest.raises(ValueError):
        mapping_transaction.commit(legacy, library, [{"from": "星见鸦", "to": "星见雅"}, {"from": "", "to": "x"}])
    other.write_text(json.dumps(added, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ValueError, match="冲突"):
        save("星见鸦", "另一个人")


def test_lines_kept_after_a_failed_last_step_are_in_time_order():
    def broken():
        raise ValueError("整理时间失败")
    lines = [SubtitleCue(1, 0.0, 9.0, "一直说到最后", speaker="S00"), SubtitleCue(2, 1.0, 2.0, "中间插一句", speaker="S01"),
             SubtitleCue(3, 3.0, 4.0, "再插一句", speaker="S01")]
    heard = [SpeechSegment(cue.cue_id, cue.start, cue.end, cue.text, 0.9, [], speaker=cue.speaker) for cue in lines]
    kept = last_good_result.finalized(broken, [lines[1], lines[2], lines[0]], heard, legacy, audio_seconds=10.0)
    assert [(cue.cue_id, cue.text) for cue in kept] == [(1, "一直说到最后"), (2, "中间插一句"), (3, "再插一句")]


def test_stopping_during_the_second_check_stops_the_task():
    with pytest.raises(CancelledError):
        second_opinion("聲音.wav", [], {}, legacy, attempt=("cancelled", CancelledError("使用者按了停止")))


def test_a_phrase_said_twice_is_not_given_the_time_of_either():
    """同一句話在前後一樣近的地方各說了一次：無法確定是哪一次，就不能隨便挑一個時間。"""
    heard = [(1000, 1500, "加油", "a"), (4500, 5000, "加油", "b")]
    assert align_text_to_tokens("加油", heard, (1000, 5000)) == ((), "ambiguous_repeated_text")
    found, _ = align_text_to_tokens("加油", heard, (900, 1600))
    assert [(word.start_ms, word.end_ms) for word in found] == [(1000, 1500)]


def test_pictures_on_two_tracks_are_exported_in_the_order_they_are_seen():
    clip = lambda name, start, end: dict(id=name, asset_id="a", timeline_in_ms=start, timeline_out_ms=end, source_in_ms=start, source_out_ms=end)
    graph = dict(audio_mix=[], media_pool=[dict(asset_id="a", canonical_source="影片.mp4", video_metadata=dict(has_video=True, width=1920, height=1080))],
                 video_tracks=[dict(id="V1", z_index=0, clips=[clip("第二段", 1000, 2000), clip("第四段", 3000, 4000)]),
                               dict(id="V2", z_index=1, clips=[clip("第一段", 0, 1000), clip("第三段", 2000, 3000)])])
    layout = direct_video_layout(graph)
    assert [row["id"] for row in layout["base"]] == ["第一段", "第二段", "第三段", "第四段"] and layout["layers"] == []
