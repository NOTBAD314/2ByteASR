"""平常很少遇到的輸入與入口：字幕檔夾著雜訊、滑鼠側鍵、送出後才按取消、素材換成比較短的檔案、
付費辨識的熱詞格式不對、放不下的長字幕、合併單字字幕。"""
import json
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

import subtitle_core  # noqa: F401
from tests.test_locks_hold_for_every_edit import project  # noqa: F401  (fixture)
from tests.test_waveform_clicks_set_the_right_times import desk  # noqa: F401  (fixture)
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject


@pytest.fixture(scope="module", autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


# ---- 讀回字幕檔 ---------------------------------------------------------------------------------

GOOD = "1\n00:00:00,000 --> 00:00:01,000\n第一句\n\n2\n00:00:02,000 --> 00:00:03,000\n第二句\n"


@pytest.mark.parametrize("text, problems", [
    (GOOD, []),
    ("雜訊\n\n" + GOOD, [1]),                                    # 第一條之前多了東西
    (GOOD.replace("\n\n2\n", "\n\n\n\n雜訊\n\n2\n"), None),      # 兩條之間多了東西
    (GOOD.replace("2\n00:00:02", "3\n00:00:02"), [2]),           # 編號跳號
    (GOOD.replace("00:00:03,000", "00:00:02,000"), [2]),         # 結束沒有比開始晚
    (GOOD.removesuffix("\n"), [1]),                              # 檔案被截斷
    ("", []), ("只有雜訊\n", [1]),
])
def test_a_damaged_caption_file_is_never_called_fine(text, problems):
    from twobyteasr.exports.srt_codec import parse_srt
    rows, errors = parse_srt(text)
    if problems is None:                                          # 雜訊可能算進前一條的文字，但不可以當作沒事
        assert errors or rows[0].text != "第一句"
    else:
        assert [index for index, _reason in errors] == problems
    if problems == [] and text:
        assert [(row.start_ms, row.end_ms, row.text) for row in rows] == [(0, 1000, "第一句"), (2000, 3000, "第二句")]


# ---- 滑鼠 --------------------------------------------------------------------------------------

@pytest.mark.parametrize("button", [Qt.MouseButton.BackButton, Qt.MouseButton.ForwardButton, Qt.MouseButton.TaskButton])
def test_the_side_buttons_of_the_mouse_never_retime_a_caption(desk, button):  # noqa: F811
    desk.drag(1500, button=button)
    desk.drag(1500, 3600, button=button)
    assert desk.saved == [] and desk.busy == [] and desk.timeline._timing_preview == {}


# ---- 翻譯送出之後才取消 ---------------------------------------------------------------------------

def test_cancelling_while_the_model_is_answering_is_reported_as_cancelled():
    from tests.test_translation_asks_for_the_right_lines import Provider, ask
    from tests.test_translation_asks_for_the_right_lines import project as talk
    stop = []

    class Dropped(Provider):
        """第一批回來；第二批還在等的時候，使用者按了取消，連線跟著斷掉。"""

        def structured_complete(self, messages, schema, **options):
            if self.asked:
                stop.append(True)
                raise ConnectionError("連線中斷")
            return super().structured_complete(messages, schema, **options)

    result, _provider = ask(talk(*(("A", text) for text in ("行くぞ", "待って", "早くして", "もう遅い")), language="ja"), Dropped(), max_items=2, cancel_check=lambda: bool(stop))
    assert result.cancelled and set(result.translations) == {"c0", "c1"}
    assert not result.fatal_error and not result.failed, "取消不是失敗，不要叫使用者去修什麼"


# ---- 換成比較短的檔案 -----------------------------------------------------------------------------

def relinked(p, tmp_path, length):
    from twobyteasr.timeline.studio_media_commands import media_graph_command
    from twobyteasr.timeline.studio_media_pool import relink_media_asset
    asset = p.media_pool[0]
    fresh = tmp_path / "replacement.mp4"
    fresh.write_bytes(b"y")
    identity = dict(fingerprint="n", duration_ms=length, has_video=True, has_audio=True, width=1280, height=720, audio_streams=[{"ordinal": 0}])
    return media_graph_command(p, "重新連結", lambda working: relink_media_asset(working, asset.asset_id, fresh, fingerprint="n", identity=identity)), fresh


def test_scenes_the_shorter_file_does_not_have_disappear_and_come_back_with_undo(project, tmp_path):  # noqa: F811
    """主畫面切成 0–20、20–40、40–60 秒三段，換成只有 25 秒的檔案：第三段沒有畫面可放，第二段只剩 5 秒。"""
    from twobyteasr.timeline.studio_clip_edit import clip_edit_command
    from twobyteasr.timeline.studio_edit_sequence import sequence_of
    p = project
    main = p.video_tracks[0]
    for at in (20_000, 40_000):
        clip = next(c for c in main.clips if c.timeline_in_ms < at < c.timeline_out_ms)
        clip_edit_command(p, main.id, "split", clip_id=clip.id, time_ms=at).redo()
        main = p.video_tracks[0]
    clips = lambda: [(c.source_in_ms, c.source_out_ms, c.timeline_in_ms, c.timeline_out_ms) for c in p.video_tracks[0].clips]
    rows = lambda: [(s.source_in_ms, s.source_out_ms, s.timeline_in_ms, s.timeline_out_ms) for s in sequence_of(p).segments]
    before = clips(), rows(), p.media.path, p.media.duration_ms
    assert clips() == rows() and len(clips()) == 3
    command, fresh = relinked(p, tmp_path, 25_000)
    command.redo()
    assert clips() == rows() == [(0, 20_000, 0, 20_000), (20_000, 25_000, 20_000, 25_000)]
    assert (p.media.path, p.media.duration_ms, p.media.width) == (p.media_pool[0].canonical_source, 25_000, 1280)
    command.undo()
    assert (clips(), rows(), p.media.path, p.media.duration_ms) == before
    command.redo()
    assert clips() == rows() and len(clips()) == 2


# ---- 付費辨識 -----------------------------------------------------------------------------------

@pytest.mark.parametrize("words", [{"兔白": 9}, {"兔白": True}, {"": 3}, {"兔白": "3"}, ["兔白"], {f"詞{n}": 3 for n in range(2001)}])
def test_wrong_hotwords_are_refused_before_anything_is_uploaded_or_paid_for(words, tmp_path):
    from tests.test_qwen_cloud_filetrans import CloudClient, cloud_endpoint
    from twobyteasr.providers import cloud_asr_jobs as jobs
    from twobyteasr.providers.dashscope_service import DashScopeTemporaryStorage
    from twobyteasr.providers.qwen31_asr import ASRProtocolError
    client, endpoint = CloudClient(), cloud_endpoint(vocabulary=words)
    storage = DashScopeTemporaryStorage(api_url=endpoint["url"], api_key=endpoint["api_key"], model=endpoint["model"], client=client)
    with pytest.raises(ASRProtocolError):
        jobs.filetrans(np.zeros(16_000, np.float32), endpoint, tmp_path, storage, client=client, sleep=lambda _seconds: None)
    assert not client.uploads and not client.submits


# ---- 放不下的長字幕 -------------------------------------------------------------------------------

def overlong(text, start, end, *, onset=None):
    """每個字都量過時間；``onset`` 指定第幾個字的開始時間要改成多少。"""
    from twobyteasr.timeline.studio_caption_timeline import ensure_independent_captions
    step = (end - start) / len(text)
    marks = [round(start + step * n) for n in range(len(text) + 1)]
    for n, value in (onset or {}).items():
        marks[n] = value
    tokens = [dict(text=char, start_ms=marks[n], end_ms=marks[n + 1]) for n, char in enumerate(text)]
    p = SubtitleProject(StudioMedia("talk.mp4", duration_ms=60_000, width=1920, height=1080), cues=[StudioCue("a", start, end, text, speaker_id="S1")])
    p.validate()
    p.asr_evidence = {"segment:1": dict(text=text, start_ms=start, end_ms=end, final_timing_owner="FireRed",
                                        caption_arbitration=dict(acoustic_words=tokens), words=[])}
    p.cues[0].evidence_refs = ["segment:1"]
    assert ensure_independent_captions(p)
    return p


def split_to_fit(p, monkeypatch, room=8):
    """字型與畫面大小不是這裡要驗的：一行放得下 ``room`` 個字。"""
    from PySide6.QtGui import QUndoStack
    from twobyteasr.caption_style import resolved_caption_style as module
    monkeypatch.setattr(module, "resolve_caption_style", lambda _styles, _speakers, cue, *_rest: SimpleNamespace(requires_split=len(cue.text) > room))
    stack = QUndoStack()
    module.split_overlong_caption_commands(p, [cue.id for cue in p.cues] + ["不存在"], stack)
    return [(cue.start_ms, cue.end_ms, cue.text) for cue in p.cues], stack


def test_a_caption_that_does_not_fit_is_split_until_every_piece_fits(monkeypatch):
    text = "今天我們一起去看電影然後再去吃一頓很好吃的晚餐吧"
    p = overlong(text, 1000, 1000 + 100 * len(text))
    before = [(cue.start_ms, cue.end_ms, cue.text) for cue in p.cues]
    rows, stack = split_to_fit(p, monkeypatch)
    assert "".join(row[2] for row in rows) == text and all(len(row[2]) <= 8 for row in rows)
    assert rows[0][0] == 1000 and rows[-1][1] == 1000 + 100 * len(text)
    at = 0
    for start, end, piece in rows:
        assert start == 1000 + 100 * at and end == start + 100 * len(piece), "切在量到的字與字之間"
        at += len(piece)
    while stack.canUndo():
        stack.undo()
    assert [(cue.start_ms, cue.end_ms, cue.text) for cue in p.cues] == before


@pytest.mark.parametrize("onset", [{5: 1020}, {5: 1970, 6: 1980, 7: 1985, 8: 1990, 9: 1995}])
def test_a_split_that_would_leave_a_flash_is_not_made(monkeypatch, onset):
    """切點離頭或尾不到 50 毫秒：切下去會有一條閃一下就消失的字幕，寧可保留整條。"""
    if onset.get(5) == 1020:
        onset = {1: 1004, 2: 1008, 3: 1012, 4: 1016, **onset}
    p = overlong("今天我們一起去看電影", 1000, 2000, onset=onset)
    rows, stack = split_to_fit(p, monkeypatch, room=6)
    assert rows == [(1000, 2000, "今天我們一起去看電影")] and not stack.canUndo()


# ---- 單字字幕 -----------------------------------------------------------------------------------

def test_a_lone_character_joined_to_the_next_line_brings_its_start_along():
    from twobyteasr.recognition.transcript_data import SubtitleCue
    from twobyteasr.subtitle_rules.cue_cleanup import resolve_isolated_single_character_cues
    cues = [SubtitleCue(1, 0., 1., "你先走", speaker="S01"), SubtitleCue(2, 5., 5.3, "对", speaker="S01"),
            SubtitleCue(3, 5.4, 6.5, "我们走这边", speaker="S01")]
    after, resolution = resolve_isolated_single_character_cues(cues)
    assert [(row.text, row.start, row.end) for row in after] == [("你先走", 0., 1.), ("对我们走这边", 5., 6.5)]
    assert resolution["merged_ids"] == {2} and not resolution["omitted_ids"]


@pytest.mark.parametrize("end", [1.35, .95])
def test_a_lone_character_joined_to_the_line_before_is_shown_until_it_is_spoken(end):
    from twobyteasr.recognition.transcript_data import SubtitleCue
    from twobyteasr.subtitle_rules.cue_cleanup import resolve_isolated_single_character_cues
    cues = [SubtitleCue(1, 0., 1., "我们走这边", speaker="S01"), SubtitleCue(2, .9, end, "对", speaker="S01"), SubtitleCue(3, 8., 9., "到了", speaker="S01")]
    after, _resolution = resolve_isolated_single_character_cues(cues)
    assert [(row.text, row.start, row.end) for row in after] == [("我们走这边对", 0., max(1., end)), ("到了", 8., 9.)]


# ---- 送給模型的長字幕 -----------------------------------------------------------------------------

def test_short_captions_are_sent_once_next_to_a_long_one():
    from tests.test_paths_nobody_walked_before import refine_range
    from twobyteasr.subtitle_rules.sentence_refine_ranges import request_windows
    short, long = refine_range("這是一句普通的字幕", [3, 5]), refine_range("字" * 1500, list(range(9, 1499, 10)))
    windows = request_windows([short, long, short], "zh")
    assert windows[0] is short and windows[-1] is short and sum(window is short for window in windows) == 2
    assert "".join(window.cue.text for window in windows[1:-1]) == "字" * 1500


# ---- 抽卡數量 -----------------------------------------------------------------------------------

@pytest.mark.parametrize("target, hints, others, allowed", [
    ("我抽了三十抽", [("山石", "三十抽")], ["我抽了山石抽", "我抽了山石抽"], True),
    ("我抽了三十抽", [("山石", "三十抽")], ["我抽了山石抽"], False),               # 只有一份辨識支持
    ("我抽了三十抽", [("山石", "五十抽")], ["我抽了山石抽", "我抽了山石抽"], False),   # 改成提示以外的數字
    ("我抽了三十抽", [("別的", "三十抽")], ["我抽了山石抽", "我抽了山石抽"], False),   # 原句裡沒有那個詞
    ("我抽了三十抽", [], ["我抽了山石抽", "我抽了山石抽"], False),
    ("我抽了好多", [("山石", "三十抽")], ["我抽了山石抽", "我抽了山石抽"], False)])
def test_a_number_is_changed_only_when_two_recognisers_heard_it(target, hints, others, allowed):
    from twobyteasr.subtitle_rules.correction_safety import hinted_quantity_change_is_supported
    hints = [dict(heard=heard, candidate=candidate) for heard, candidate in hints]
    assert hinted_quantity_change_is_supported("我抽了山石抽", target, hints, others) is allowed


# ---- 一次改很多條字幕 -----------------------------------------------------------------------------

def talk(*rows, **state):
    p = SubtitleProject(StudioMedia("a.mp4", duration_ms=60_000), cues=[StudioCue(*row) for row in rows])
    p.validate()
    p.generation_metadata.update(state)
    return p


def test_closing_short_gaps_reaches_every_caption_whatever_order_they_are_stored_in():
    from twobyteasr.timeline.studio_commands import BridgeShortGapsCommand
    p = talk(("c", 5000, 6000, "三"), ("b", 3000, 4700, "二"), ("a", 1000, 2800, "一"))
    times = lambda: {cue.id: (cue.start_ms, cue.end_ms) for cue in p.cues}
    before = times()
    command = BridgeShortGapsCommand(p, {"a": 3000, "b": 5000})
    command.redo()
    assert times() == {"a": (1000, 3000), "b": (3000, 5000), "c": (5000, 6000)}
    command.undo()
    assert times() == before


def test_replacing_text_in_a_caption_that_is_gone_changes_nothing():
    from twobyteasr.timeline.studio_commands import BatchReplaceTextCommand
    p = talk(("a", 0, 1000, "一"), ("b", 2000, 3000, "二"))
    with pytest.raises(KeyError):
        BatchReplaceTextCommand(p, {"a": "壹", "不在了": "貳"})
    assert [cue.text for cue in p.cues] == ["一", "二"]


def test_moving_only_one_language_of_a_bilingual_caption_is_refused():
    """原文與譯文是一組：只搬其中一行會疊在一起，要請使用者選整組。"""
    from twobyteasr.caption_style.scoped_style import style_patch_command
    p = talk(("a", 0, 1000, "一"), ("b", 2000, 3000, "二"), translations={"a": "one"})
    with pytest.raises(ValueError, match="双语"):
        style_patch_command(p, ["a", "b"], {"position_x": 300.})
    assert style_patch_command(p, ["b"], {"position_x": 300.}) is not None


@pytest.mark.parametrize("selected, left, now", [("b", "acd", "c"), ("d", "abc", "c"), ("a", "bcd", "b"), ("c", "abcd", "c"), ("b", "", "")])
def test_when_the_selected_caption_disappears_its_neighbour_is_selected(selected, left, now):
    from twobyteasr.projects.studio_runtime_state import state_for
    from twobyteasr.timeline.studio_commands import ReplaceCuesCommand
    p = talk(*((name, n * 1000, n * 1000 + 900, name) for n, name in enumerate("abcd")))
    state_for(p).selected_cue_id = selected
    ReplaceCuesCommand(p, [cue for cue in p.cues if cue.id in left], "整理字幕").redo()
    assert "".join(cue.id for cue in p.cues) == left and state_for(p).selected_cue_id == now
