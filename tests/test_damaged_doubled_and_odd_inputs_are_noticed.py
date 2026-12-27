"""壞掉的附件、多出來的內容、重複的軌道名、不支援的設定：要看得出來，不能安靜地吞掉或照做。"""
import gzip
import json
from types import SimpleNamespace

import numpy as np
import pytest

import subtitle_core  # noqa: F401
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject


# ---- 存檔 ------------------------------------------------------------------------------------------------

def test_an_attachment_with_the_right_length_but_other_content_is_written_again(tmp_path):
    """識別證據的附件被換成一樣長的別的內容：下次存檔要重寫正確的那份，並把舊的留著。"""
    from twobyteasr.projects.recognition_evidence_store import encoded, write_blob
    value = {"text": "字幕" * 40_000}
    first = write_blob(tmp_path, value)
    path = tmp_path / first["file"]
    raw = gzip.decompress(path.read_bytes())
    assert raw == encoded(value)
    path.write_bytes(gzip.compress(raw[:-10] + b"x" * 10))
    again = write_blob(tmp_path, value)
    assert again == first and gzip.decompress(path.read_bytes()) == raw
    assert len([item for item in tmp_path.iterdir() if ".damaged-" in item.name]) == 1


@pytest.mark.parametrize("change", [dict(version=2), dict(version=None), dict(fields=dict(unknown={}))])
def test_a_newer_kind_of_attachment_list_is_refused_instead_of_half_read(tmp_path, change):
    from twobyteasr.projects.recognition_evidence_store import bind
    made = SubtitleProject(StudioMedia("", duration_ms=900))
    before = dict(made.generation_metadata)
    with pytest.raises(ValueError, match="未知识别证据"):
        bind(made, dict(dict(version=1, fields={}), **change), tmp_path / "a.2byteproj")
    assert dict(made.generation_metadata) == before


def test_files_are_cleaned_up_only_until_they_fit_and_are_then_forgotten(tmp_path):
    from twobyteasr.storage.runtime_cache import RuntimeCacheManager
    cache = RuntimeCacheManager(disk_budget_bytes=100)
    files = {}
    for name in "abc":
        files[name] = tmp_path / name
        files[name].write_bytes(b"x" * 50)
    cache.register_artifact("a", files["a"])
    cache.register_artifact("b", files["b"])
    assert files["a"].exists() and files["b"].exists() and cache.snapshot()["artifact_bytes"] == 100
    cache.register_artifact("c", files["c"])
    assert [name for name in "abc" if files[name].exists()] == ["b", "c"]
    seen = cache.snapshot()
    assert (seen["artifact_entries"], seen["artifact_bytes"]) == (2, 100)


# ---- 匯入與匯出的字幕檔 ----------------------------------------------------------------------------------

ONE = "1\n00:00:01,000 --> 00:00:02,000\n第一句\n"


def test_words_outside_any_caption_are_reported_with_their_place():
    from twobyteasr.exports.srt_codec import parse_srt
    rows, errors = parse_srt(ONE)
    assert [(row.start_ms, row.end_ms, row.text) for row in rows] == [(1000, 2000, "第一句")] and errors == []
    rows, errors = parse_srt("多出來的說明\n\n" + ONE)
    assert [row.text for row in rows] == ["第一句"] and [index for index, _why in errors] == [1]
    rows, errors = parse_srt("只有說明，沒有字幕\n")
    assert rows == [] and [index for index, _why in errors] == [1]


def test_captions_spoken_at_once_get_tracks_with_names_of_their_own():
    """同一個人四句疊在一起、又剛好有另一個人就叫「主播 2」：每條軌道的名字都不能重複，也不能少一句。"""
    from twobyteasr.exports.subtitle_formats_extra import Row, allot_tracks
    rows = [Row(0, 1000 + n, f"第{n}句", "主播") for n in range(4)] + [Row(0, 900, "別人", "主播 2"), Row(5000, 6000, "後來", "主播")]
    tracks = allot_tracks(rows)
    names = [name for name, _lane in tracks]
    assert len(names) == len(set(names)) == 5 and {"主播", "主播 2"} <= set(names)
    assert dict(tracks)["主播 2"] == [rows[4]]
    assert sorted(row.text for _name, lane in tracks for row in lane) == sorted(row.text for row in rows)
    for _name, lane in tracks:
        assert all(left.end_ms <= right.start_ms for left, right in zip(lane, lane[1:]))


def test_many_caption_tracks_stay_inside_the_picture_from_top_to_bottom():
    from twobyteasr.exports.subtitle_formats_extra import Row, compile_jianying
    for count in (1, 2, 14):
        content, _meta = compile_jianying([Row(0, 1000, "字", f"軌{n:02}") for n in range(count)], name="成品")
        tracks = [track for track in json.loads(content)["tracks"] if track["type"] == "text"]
        heights = [track["segments"][0]["clip"]["transform"]["y"] for track in tracks]
        assert len(heights) == count and heights == sorted(heights, reverse=True) and heights[-1] == -0.8
        assert all(-.95 <= height <= .95 for height in heights) and (count == 1 or heights[-2] > heights[-1])


# ---- 樣式 ------------------------------------------------------------------------------------------------

def bilingual():
    made = SubtitleProject(StudioMedia("", duration_ms=9000), cues=[StudioCue("a", 0, 900, "原句"), StudioCue("b", 1000, 1900, "只有原文")])
    made.validate()
    made.generation_metadata["translations"] = dict(a="translated")
    return made


@pytest.mark.parametrize("layer", ["original", "translation"])
def test_moving_one_language_of_a_pair_alone_is_refused(layer):
    """雙語字幕的位置要兩行一起動；只動一行會疊在一起，所以要說明而不是照做。"""
    from twobyteasr.caption_style.scoped_style import GEOMETRY, style_patch_command
    field = sorted(GEOMETRY)[0]
    made = bilingual()
    value = getattr(made.styles[0], field)
    with pytest.raises(ValueError, match="整组"):
        style_patch_command(made, ["a", "b"], {field: value}, layer=layer)
    style_patch_command(made, ["a"], {"font_size": 40}, layer=layer).redo()
    with pytest.raises(ValueError, match="layer"):
        style_patch_command(made, ["a"], {"font_size": 41}, layer="第三層")


# ---- 送出去之前 ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("words", [dict(詞=6), dict(詞=0), dict(詞=True), {"": 2}, {f"w{n}": 1 for n in range(2001)}, ["詞"]])
def test_a_hot_word_list_the_service_refuses_is_stopped_before_anything_is_sent(tmp_path, words):
    from tests.test_no_cuda_cloud_asr import FILETRANS, Storage, qwen3_endpoint
    from twobyteasr.providers.cloud_asr_jobs import ASRProtocolError, filetrans
    sent = []
    client = SimpleNamespace(post=lambda url, **kw: sent.append(url), get=lambda url, **kw: sent.append(url))
    with pytest.raises(ASRProtocolError, match="热词") as caught:
        filetrans(np.zeros(16000), dict(qwen3_endpoint(), model=FILETRANS, vocabulary=words), tmp_path, Storage(), client=client)
    assert sent == [] and not list(tmp_path.rglob("task.json"))
    assert "input_limit" in str(vars(caught.value)) + str(caught.value.args)


def test_a_word_pack_with_empty_rows_offers_only_real_names(tmp_path):
    from twobyteasr.glossary.smart_glossary import BuiltinGlossarySource
    (tmp_path / "a.json").write_text(json.dumps(dict(category="character", entries=[dict(name="骨龍"), dict(name="  "), dict(name=None), "散落的字", dict(name="艾莉亞 ")]), ensure_ascii=False), "utf-8")
    source = BuiltinGlossarySource(dict(profiles=dict(遊戲=dict(lexicons=["a.json", "missing.json"]))), tmp_path)
    found = source.collect("遊戲")
    assert [(row.term, row.category, row.source) for row in found] == [("骨龍", "character", "builtin"), ("艾莉亞", "character", "builtin")]
