"""少見的文字、符號與數字，用一般存檔、精簡存檔（有沒有加速套件都一樣）與復原檔，讀回來都要一模一樣。"""
import json
import sys

import pytest

from twobyteasr.projects.project_read_cache import read_payload
from twobyteasr.projects.studio_project import (
    StudioCue, StudioMedia, SubtitleProject, load_project, save_autosave_revision, save_project, save_project_revision,
)
from twobyteasr.projects.studio_runtime_state import state_for
from twobyteasr.projects.studio_revisions import StudioRevisionStore
from twobyteasr.subtitle_rules import subtitle_translation as translation
from twobyteasr.timeline.studio_caption_timeline import ensure_independent_captions

ODD = ["普通字幕", "引號\"反斜線\\斜線/", "換行\n第二行\t縮排", "表情👩‍👩‍👧😀", "行分隔\u2028段分隔\u2029", "零寬\u200b\u200d字", "控制\x01\x1f\x7f", "é é ﬁ Ａ",
       "العربية עברית", "", " 前後空白 ", "\ufeff開頭", "𠮷野家", r"{\an8\fs40}<b>標籤</b>&amp;", "null", "1e-7"]
NUMBERS = {"tiny": 1e-07, "huge": 1.5e300, "long": 0.1 + 0.2, "whole": 3.0, "minus": -0.0, "large": 2 ** 53 + 1, "longer": 2 ** 70, "no": None, "yes": True}


def odd_project():
    cues = [StudioCue(f"c{n}", n * 1000, n * 1000 + 900, text, original_text=text) for n, text in enumerate(ODD)]
    cues[3].transform = {"position_x": 0.1 + 0.2, "note": "引號\"\u2028"}
    cues[5].appearance_override = {"style": {"font_size": 1e-07}}
    p = SubtitleProject(StudioMedia("片名\"👩‍👧\".mp4", duration_ms=60_000), cues=cues)
    p.generation_metadata.update(numbers=dict(NUMBERS), words={text: text for text in ODD})
    p.asr_evidence = {f"e{n}": {"text": text, "score": n / 7} for n, text in enumerate(ODD)}
    p.validate()
    ensure_independent_captions(p)
    return p


def meaning(p):
    payload = p.to_dict()
    payload.pop("updated_at")
    return payload


def way(name, p, folder):
    path = folder / "工程.2byteproj"
    if name == "direct":
        return save_project(p, path)
    state_for(p)
    revision = StudioRevisionStore(p).refresh_persistence(1, deep=True)
    if name == "recovery":
        return save_autosave_revision(revision, path)[0]
    return save_project_revision(revision, path, compact=name == "compact")[0]


@pytest.mark.parametrize("accelerated", [False, True], ids=["plain", "accelerated"])
@pytest.mark.parametrize("name", ["direct", "formal", "compact", "recovery"])
def test_everything_reads_back_the_same(tmp_path, monkeypatch, name, accelerated):
    if accelerated:
        pytest.importorskip("orjson")
    else:
        monkeypatch.setitem(sys.modules, "orjson", None)
    monkeypatch.setenv("TWOBYTEASR_DATA_ROOT", str(tmp_path / "data"))
    p = odd_project()
    before = meaning(p)
    saved = way(name, p, tmp_path)
    assert meaning(p) == before, "存檔不能改動正在編輯的工程"
    opened = load_project(saved)
    assert [cue.text for cue in opened.cues] == [cue.text for cue in p.cues]
    assert meaning(opened) == before
    numbers = opened.generation_metadata["numbers"]
    assert {key: (type(value), value) for key, value in numbers.items()} == {key: (type(value), value) for key, value in NUMBERS.items()}
    assert read_payload(saved)["generation_metadata"]["numbers"] == NUMBERS


class Reply:
    """AI 服務的回覆；第一句的表情符號斷成一半（JSON 裡寫成 ``\\ud83d``）。"""
    provider_id, model = "p", "m"

    def structured_complete(self, messages, _schema, **_options):
        asked = [line["id"] for line in json.loads(messages[-1]["content"])["lines"] if line["translate"]]
        rows = ",".join(json.dumps({"id": key, "translation": f"译文{key}"}, ensure_ascii=False) for key in asked)
        return json.loads('{"items":[' + rows.replace("译文c0", "好耶\\ud83d", 1) + "]}")


@pytest.mark.xfail(strict=True, raises=UnicodeEncodeError,
                   reason="已知缺陷：AI 回覆帶有半個表情符號時會照樣收下，之後工程每一種存檔都失敗")
@pytest.mark.parametrize("name", ["direct", "formal", "compact", "recovery"])
def test_half_an_emoji_in_an_ai_reply_never_blocks_saving(tmp_path, monkeypatch, name):
    monkeypatch.setenv("TWOBYTEASR_DATA_ROOT", str(tmp_path / "data"))
    p = SubtitleProject(StudioMedia("a.mp4", duration_ms=60_000),
                        cues=[StudioCue(f"c{n}", n * 1000, n * 1000 + 900, text) for n, text in enumerate(["やった", "行くぞ", "待って"])])
    p.generation_metadata["language"] = {"code": "ja"}
    p.validate()
    result = translation.translate(p, None, Reply(), target="zh-Hans", retry_wait=lambda _seconds: True)
    translation.apply_translation_result(p, result)
    kept = p.generation_metadata["translations"]
    assert kept["c1"] == "译文c1" and kept["c2"] == "译文c2"
    opened = load_project(way(name, p, tmp_path))
    assert [cue.text for cue in opened.cues] == ["やった", "行くぞ", "待って"]
    assert opened.generation_metadata["translations"]["c1"] == "译文c1"
