"""畫面重新排列、搬到別的軌、或回到完整錄影之後，字幕、播放位置與精彩片段的檢視範圍都要對到正確的時間。"""
import pytest
from PySide6.QtWidgets import QApplication

import subtitle_core  # noqa: F401
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.timeline.studio_edit_sequence import (
    EditSequence, HighlightCandidate, VideoSegment, caption_projection_sequence, map_timing_to_source, sequence_of,
    source_cue_id_of)


@pytest.fixture(scope="module", autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


def film(*cues):
    made = SubtitleProject(media=StudioMedia(path="talk.mp4", duration_ms=60_000), cues=list(cues))
    made.validate()
    return made


def arranged(*rows):
    """rows：(名字, 來源起, 來源迄, 時間軸起)"""
    return EditSequence(source_path="talk.mp4", segments=[
        VideoSegment(name, "talk.mp4", a, b, at, at + b - a) for name, a, b, at in rows])


def cue(name, start, end, text="整句保留"):
    return StudioCue(name, start, end, text, speaker_id="S1")


# ---- 沒有逐字時間的字幕：整條搬、只出現一次 --------------------------------------------------------

def remap(project, before, after):
    from twobyteasr.timeline.studio_caption_timeline import remap_captions_to_sequence
    _skipped, dropped = remap_captions_to_sequence(project, before, after)
    return [(c.id, c.start_ms, c.end_ms, c.text) for c in project.cues], [row["cue"]["id"] for row in dropped]


def marked(project, name):
    from twobyteasr.timeline.studio_caption_timeline import KEY
    return "requires_manual_text_review" in str(project.studio_state[KEY]["instances"].get(name, {}))


def test_a_caption_without_word_times_appears_once_after_the_scenes_swap():
    made = film(cue("a", 1000, 3000), cue("b", 12_000, 14_000), cue("c", 25_000, 27_000))
    before = arranged(("one", 0, 30_000, 0))
    after = arranged(("late", 10_000, 20_000, 0), ("early", 0, 10_000, 10_000))
    kept, dropped = remap(made, before, after)
    assert kept == [("b", 2000, 4000, "整句保留"), ("a", 11_000, 13_000, "整句保留")]
    assert dropped == ["c"]


def test_a_caption_whose_picture_is_used_twice_is_not_doubled():
    made = film(cue("a", 1000, 3000))
    before = arranged(("one", 0, 30_000, 0))
    after = arranged(("first", 0, 5000, 0), ("again", 0, 5000, 5000))
    kept, dropped = remap(made, before, after)
    assert kept == [("a", 1000, 3000, "整句保留")] and not dropped and not marked(made, "a")


def test_a_caption_cut_through_the_middle_is_kept_once_for_a_person_to_check():
    made = film(cue("a", 1000, 3000))
    before = arranged(("one", 0, 30_000, 0))
    after = arranged(("head", 0, 2000, 0), ("tail", 2500, 9000, 2000))
    kept, dropped = remap(made, before, after)
    assert kept == [("a", 1000, 2000, "整句保留")] and not dropped and marked(made, "a")


# ---- 有逐字時間：剪到字的中間要提醒 ----------------------------------------------------------------

def spoken():
    from twobyteasr.timeline.studio_caption_timeline import ensure_independent_captions
    made = film(cue("a", 1000, 4000, "甲乙丙"))
    tokens = [dict(text=t, start_ms=1000 + i * 1000, end_ms=2000 + i * 1000) for i, t in enumerate("甲乙丙")]
    made.asr_evidence = {"segment:1": dict(text="甲乙丙", start_ms=1000, end_ms=4000, final_timing_owner="FireRed",
                                           caption_arbitration=dict(acoustic_words=tokens), words=[])}
    made.cues[0].evidence_refs = ["segment:1"]
    assert ensure_independent_captions(made)
    return made


@pytest.mark.parametrize("tail, text, warned", [
    ((3000, 9000), "甲乙丙", False),            # 只拿掉空隙以外、字的邊界上下刀
    ((3400, 9000), "甲乙", True),               # 「丙」被切成兩半
])
def test_a_cut_through_a_word_is_marked_and_a_cut_between_words_is_not(tail, text, warned):
    from twobyteasr.timeline.studio_caption_timeline import KEY
    made = spoken()
    before = arranged(("one", 0, 30_000, 0))
    after = arranged(("head", 0, 3000, 0), ("tail", *tail, 3000))
    kept, _dropped = remap(made, before, after)
    assert "".join(row[3] for row in kept) == text
    marks = [str(row) for row in made.studio_state[KEY]["instances"].values()]
    assert any("word_crosses_generated_cut" in row for row in marks) is warned


# ---- 播放位置 ---------------------------------------------------------------------------------

def test_reopening_in_a_gap_shows_the_first_picture_of_what_comes_next():
    from twobyteasr.timeline.studio_sequence_mapper import restore_source_seconds
    sequence = arranged(("a", 0, 5000, 0), ("b", 20_000, 30_000, 8000), ("c", 40_000, 45_000, 18_000))
    assert restore_source_seconds(sequence, 2500) == 2.5
    assert restore_source_seconds(sequence, 9000) == 21.
    assert restore_source_seconds(sequence, 6000) == 20.          # 空白處
    assert restore_source_seconds(sequence, 90_000) == 45.        # 片尾之後：停在最後


# ---- 舊工程：字幕存的是原片時間 ----------------------------------------------------------------------

def one_scene(*cues):
    """原片 10–15 秒那一段放在時間軸最前面；沒有開啟獨立字幕時間。"""
    made = film(*cues)
    clip = made.video_tracks[0].clips[0]
    clip.source_in_ms, clip.source_out_ms, clip.timeline_in_ms, clip.timeline_out_ms = 10_000, 15_000, 0, 5000
    made.validate()
    assert [(s.source_in_ms, s.source_out_ms, s.timeline_in_ms) for s in sequence_of(made).segments] == [(10_000, 15_000, 0)]
    return made


@pytest.mark.parametrize("start, end, wanted", [
    (0, 1000, (10_000, 11_000)),               # 從那一段的第一格開始
    (500, 2500, (10_500, 12_500)),
    (4000, 5000, (14_000, 15_000)),            # 到那一段的最後一格為止
])
def test_retiming_a_caption_writes_the_original_time_of_its_scene(start, end, wanted):
    made = one_scene(cue("a", 10_000 + start, 10_000 + end))
    assert map_timing_to_source(made, made.cues[0], start, end) == wanted


def test_a_caption_reaching_outside_its_scene_is_not_half_rewritten():
    made = one_scene(cue("a", 9000, 12_000))
    assert map_timing_to_source(made, made.cues[0], 0, 1000) is None


def test_in_an_old_project_only_the_clip_that_was_moved_up_brings_its_captions():
    """舊工程記著哪些片段是從主畫面搬上去的：搬上去的帶著字幕，後來疊上去的素材不會長出字幕，
    搬回主畫面的也不會出現兩次。"""
    from twobyteasr.timeline.studio_edit_sequence import projected_cues
    from twobyteasr.timeline.studio_media_pool import add_video_clip, create_video_track
    made = one_scene(cue("a", 12_000, 13_000), cue("b", 42_000, 44_000))
    upper = create_video_track(made)
    put = lambda at, start, end: add_video_clip(made, upper.id, made.media_pool[0].asset_id, timeline_in_ms=at,
                                                source_in_ms=start, source_out_ms=end)
    moved = put(100_000, 40_000, 50_000)
    put(200_000, 10_000, 15_000)
    shown = lambda: [(source_cue_id_of(c.id), c.start_ms, c.end_ms) for c in projected_cues(made)]
    assert shown() == [("a", 2000, 3000)]
    main = made.video_tracks[0].clips[0]
    made.studio_state["caption_bound_clip_ids"] = [moved.id, main.id]
    assert shown() == [("a", 2000, 3000), ("b", 102_000, 104_000)]
    assert [s.timeline_in_ms for s in caption_projection_sequence(made).segments] == [0, 100_000]


# ---- 精彩片段：看的範圍 ------------------------------------------------------------------------------

def highlight(**values):
    return HighlightCandidate("h", "片段", 20_000, 30_000, **dict(dict(range_status="unconfirmed", context_in_ms=5000, context_out_ms=60_000), **values))


@pytest.mark.parametrize("values, wanted", [
    (dict(range_status="suggested"), (20_000, 30_000)),                                             # 已有剪輯範圍
    (dict(subtitle_evidence=["一句話"]), (20_000, 30_000)),                                          # 有字幕佐證：看那一段
    (dict(subtitle_evidence=["一句話"], origin="manual"), (5000, 60_000)),
    (dict(danmaku_evidence=["哈哈"], evidence=[dict(kind="danmaku", text="哈哈", start_ms=t) for t in (25_000, 40_000)]),
     (13_000, 46_000)),                                                                             # 從反應往前看 12 秒、往後 6 秒
    (dict(danmaku_evidence=["哈哈"], evidence=[dict(kind="danmaku", text="哈哈", start_ms=t) for t in (6000, 58_000)]),
     (5000, 60_000)),                                                                               # 不超出上下文
    (dict(danmaku_evidence=["哈哈"], evidence=[dict(kind="danmaku", text="哈哈", start_ms=25_000)]), (5000, 60_000)),
    (dict(danmaku_signal=dict(peak_in_ms=30_000)), (10_000, 70_000 - 10_000)),
    ({}, (5000, 60_000)),
])
def test_what_is_shown_for_a_highlight_without_a_confirmed_cut(values, wanted):
    assert highlight(**values).view_range == wanted


# ---- 波形 ------------------------------------------------------------------------------------------

def test_while_the_sound_is_still_loading_the_lightest_complete_picture_is_drawn(tmp_path):
    """整段還沒解碼完時，用已經蓋住整段的最粗那一層，不去讀大量細的資料。"""
    import json
    import numpy as np
    from twobyteasr.playback.waveform_cache import WaveformCache
    root = tmp_path / "wave"
    root.mkdir()
    levels = []
    for number, frames, step in ((0, 1000, 16.), (1, 2000, 50.), (2, 200, 500.)):
        np.zeros((frames, 2), "float32").tofile(root / f"{number}.f32")
        levels.append(dict(level=number, frames=frames, milliseconds_per_frame=step, file=f"{number}.f32"))
    (root / "metadata.json").write_text(json.dumps(dict(
        schema_version=1, source_path="x.flv", source_size=1, source_mtime_ns=1, sample_rate=16000, window_samples=256,
        duration_ms=100_000, coverage_end_ms=16_000, levels=levels, incomplete=True)), encoding="utf-8")
    cache = WaveformCache(root)
    assert cache.choose_level(20_000, 21_000, 100).file == "2.f32"   # 需要最細的，但那裡還沒解碼到
    assert cache.choose_level(0, 1000, 100).file == "0.f32"


# ---- 詞庫 ------------------------------------------------------------------------------------------

def test_deleting_nothing_from_a_glossary_does_not_touch_the_file(tmp_path, monkeypatch):
    import subtitle_core as legacy
    from twobyteasr.glossary import multilingual_terms as terms
    path = tmp_path / "terms.json"
    monkeypatch.setattr(legacy, "LEARNED_TERMS_PATH", str(path))
    legacy.atomic_write_json(str(path), {"schema": 2, "games": {"test": {"game": "測試", "library_id": "test", "mappings": []}}})
    first = terms.save_concept(legacy, "test", terms.concept("艾莉娅", "zh-Hans"))
    second = terms.save_concept(legacy, "test", terms.concept("洛克", "zh-Hans"))
    before = path.read_bytes()
    assert terms.delete_concepts(legacy, "test", []) == 0
    assert path.read_bytes() == before
    assert terms.delete_concepts(legacy, "test", [first["id"], first["id"], "沒有這個"]) == 1
    assert [row["id"] for row in terms.read_concepts(legacy, "test")] == [second["id"]]


def test_each_wrong_translation_is_corrected_with_its_own_name(tmp_path, monkeypatch):
    import subtitle_core as legacy
    from twobyteasr.glossary import multilingual_terms as terms
    path = tmp_path / "terms.json"
    monkeypatch.setattr(legacy, "LEARNED_TERMS_PATH", str(path))
    legacy.atomic_write_json(str(path), {"schema": 2, "games": {"test": {"game": "測試", "library_id": "test", "mappings": []}}})
    for source, right, wrong in (("艾莉娅", "Aria", "Alyria"), ("洛克", "Rocco", "Rockie"), ("米娜", "Mina", "Meena")):
        row = terms.concept(source, "zh-Hans")
        row["names"]["en"] = terms.name_record(right, mistranslations=[wrong])
        terms.save_concept(legacy, "test", row)
    policy = terms.hydrate_policy(dict(enabled=True, concept_library_ids=["test"]), legacy)
    fix = lambda text, source: sorted((r["source"], r["target"]) for r in terms.target_rules(policy, "en", text, source, "zh"))
    assert fix("Rockie met Meena", "洛克遇见米娜") == [("Meena", "Mina"), ("Rockie", "Rocco")]
    assert fix("Alyria left", "艾莉娅走了") == [("Alyria", "Aria")]
    assert fix("Meena left", "米娜走了") == [("Meena", "Mina")]


# ---- 校對 ------------------------------------------------------------------------------------------

def test_an_empty_reference_never_counts_as_agreeing():
    from twobyteasr.subtitle_rules.correction_safety import reference_differences_are_compatible
    for left, right in (("", "今天去玩"), ("今天去玩", ""), ("。。。", "今天去玩"), ("", "")):
        assert reference_differences_are_compatible(left, right) is False
    assert reference_differences_are_compatible("今天去玩", "今天，去玩。") is True
