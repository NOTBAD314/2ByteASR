"""翻譯只送出該翻的句子：匯入的譯文軌與別種語言的軌不當成原文；手改過的不送出或只給建議；停止時照實說明做了多少。"""
import json

import pytest

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.subtitle_rules import subtitle_translation as st


def project(*rows, language="", tracks=None):
    """``rows``：(軌道, 文字)。"""
    p = SubtitleProject(StudioMedia("a.mp4", duration_ms=600_000), speakers=[StudioSpeaker(key, key) for key in dict.fromkeys(lane for lane, _text in rows)],
                        cues=[StudioCue(f"c{n}", n * 1000, n * 1000 + 900, text, speaker_id=lane) for n, (lane, text) in enumerate(rows)])
    p.validate()
    if language:
        p.generation_metadata["language"] = {"code": language}
    if tracks is not None:
        p.generation_metadata["subtitle_imports"] = {"tracks": tracks}
    return p


class Provider:
    provider_id, model = "p", "m"

    def __init__(self, answer=lambda key, text: f"译文{key}"):
        self.answer, self.asked, self.languages = answer, [], []

    def structured_complete(self, messages, _schema, **_options):
        lines = [line for line in json.loads(messages[-1]["content"])["lines"] if line["translate"]]
        self.asked += [line["id"] for line in lines]
        return {"items": [{"id": line["id"], "translation": self.answer(line["id"], line["text"])} for line in lines]}


def ask(p, provider=None, ids=None, **options):
    provider = provider or Provider()
    options.setdefault("target", "zh-Hans")
    return st.translate(p, ids, provider, retry_wait=lambda _seconds: True, **options), provider


def test_an_imported_translation_is_never_translated_again():
    p = project(("A", "行くぞ"), ("T", "走了"), ("A", "待って"), ("T", "等等"), language="ja",
                tracks={"T": {"role": "translation", "language": "zh"}, "A": {"role": "original", "language": "ja"}})
    result, provider = ask(p)
    assert provider.asked == ["c0", "c2"] and set(result.translations) == {"c0", "c2"}
    assert [cue.id for cue in st.translation_context_source(p).cues] == ["c0", "c2"]


def test_a_track_in_another_language_is_left_out():
    p = project(("A", "行くぞ"), ("K", "가자"), ("U", "待って"), language="ja",
                tracks={"K": {"role": "independent", "language": "ko-KR"}, "A": {"role": "original", "language": "ja-JP"}})
    assert ask(p)[1].asked == ["c0", "c2"], "沒有標示語言的軌，跟著工程的語言"


@pytest.mark.parametrize("tracks, language", [
    ({"A": {"role": "original", "language": "en-US"}, "B": {"role": "independent", "language": "ko"}}, "en"),
    ({"A": {"role": "independent", "language": "ko"}}, "ko"),
    ({"A": {"role": "translation", "language": "en"}}, ""),
    ({"A": {"role": "original", "language": "en"}, "B": {"role": "original", "language": "ko"}}, ""),
    ({"gone": {"role": "original", "language": "en"}}, ""),
    ({"A": {"role": "original", "language": "xx"}}, ""),
    ({"A": {"role": "original", "language": "en"}, "B": {"role": "original", "language": "en-GB"}}, "en"),
])
def test_the_spoken_language_is_taken_from_the_imported_track_when_unknown(tracks, language):
    p = project(("A", "Let's go"), ("B", "wait"), tracks=tracks)
    assert st.translation_source(p).language == language
    p.generation_metadata["language"] = {"code": "ja"}
    assert st.translation_source(p).language == "ja", "工程已經知道語言時以工程為準"


def test_lines_without_words_are_not_sent():
    p = project(("A", "行くぞ"), ("A", ""), ("A", "   "), ("A", "待って"), language="ja")
    assert ask(p)[1].asked == ["c0", "c3"]


def test_lines_the_user_wrote_are_kept_and_only_get_a_suggestion():
    p = project(*[("A", text) for text in ("行くぞ", "待って", "やった")], language="ja")
    st.set_manual(p, "c1", "我自己寫的")
    result, provider = ask(p, suggest_for_manual=False)
    assert provider.asked == ["c0", "c2"] and result.suggestions == {} and result.skipped_manual == ("c1",)
    result, provider = ask(p, suggest_for_manual=True)
    assert provider.asked == ["c0", "c1", "c2"] and set(result.suggestions) == {"c1"} and set(result.translations) == {"c0", "c2"}
    st.apply_translation_result(p, result)
    assert p.generation_metadata["translations"] == {"c0": "译文c0", "c1": "我自己寫的", "c2": "译文c2"}


def test_a_stopped_run_keeps_what_was_done_and_says_so():
    p = project(*[("A", text) for text in ("行くぞ", "待って", "やった", "まずい", "ありがとう")], language="ja")
    st.set_manual(p, "c1", "我自己寫的")
    provider = Provider()
    result, _ = ask(p, provider, max_items=2, suggest_for_manual=False, cancel_check=lambda: len(provider.asked) >= 2)
    assert set(result.translations) == {"c0", "c2"} and result.cancelled
    summary = result.summary()
    assert {key: summary[key] for key in ("requested", "succeeded", "skipped_manual", "pending", "failed", "cancelled", "requests", "cache_hits", "suggestions")} == dict(
        requested=5, succeeded=2, skipped_manual=1, pending=2, failed=0, cancelled=True, requests=1, cache_hits=0, suggestions=0)
    assert set(result.pending) == {"c3", "c4"}


def test_an_answer_is_reused_only_for_the_same_question():
    rows = [("A", text) for text in ("行くぞ", "待って", "やった")]
    cache = {}
    first, _ = ask(project(*rows, language="ja"), cache=cache)
    assert first.summary()["cache_hits"] == 0
    again, provider = ask(project(*rows, language="ja"), cache=cache)
    assert provider.asked == [] and again.summary()["cache_hits"] == 3 and {k: v.text for k, v in again.translations.items()} == {k: v.text for k, v in first.translations.items()}
    for change in (dict(target="zh-Hant"), dict(style_prompt="口語一點"), dict(glossary_pairs=[("行く", "出發")])):
        assert "c0" in ask(project(*rows, language="ja"), cache=dict(cache), **change)[1].asked, change
    other = project(("A", "行くぞ"), ("A", "待ってくれ"), ("A", "やった"), language="ja")
    assert "c1" in ask(other, cache=dict(cache))[1].asked


def test_words_from_the_glossary_can_be_written_in_any_known_form():
    wanted = (("ボス", "头目"), ("回復", "回血"))
    for pairs in ({"ボス": "头目", "回復": "回血"}, [("回復", "回血"), ("ボス", " 头目 ")], [{"ja": "ボス", "zh": "头目"}, {"source": "回復", "target": "回血"}],
                  [{"term": "ボス", "translation": "头目"}, {"ja": "回復", "zh": "回血"}, ("只有一個",), 5, ("", "空"), ("空", None)]):
        assert st.normalize_glossary(pairs) == wanted


@pytest.mark.parametrize("target, source, output, fine", [
    ("en", "快跑", "Run!", True), ("en", "快跑", "快跑", False), ("en", "我喜欢原神这个游戏", "I love 原神", True), ("en", "快跑，它来了", "Run, 它来了", False),
    ("ko", "快跑", "뛰어", True), ("ko", "快跑", "快跑吧", False), ("ko", "快跑", "뛰어吧快点儿", False), ("ko", "GG", "GG", True),
    ("ru", "快跑", "Беги", True), ("ru", "快跑", "Run", False), ("ru", "I play Minecraft every day", "Я играю в Minecraft каждый день", True),
    ("ru", "GG WP", "gg", True), ("ru", "I play it every single day", "every day", False),
    ("fr", "快跑", "Cours !", True), ("fr", "快跑，它来了", "Cours, 它来了", False), ("fr", "快跑", "Беги", False),
    ("ja", "快跑", "逃げろ", True), ("ja", "快跑", "뛰어", False), ("ja", "注意", "注意", True), ("ja", "这个头目实在是太强了", "这个头目真的非常强大", False),
])
def test_an_answer_in_the_wrong_language_is_not_accepted(target, source, output, fine):
    language = "zh" if any("\u4e00" <= char <= "\u9fff" for char in source) else "en"
    p = project(("A", source), language=language)
    result, _ = ask(p, Provider(lambda _key, _text: output), target=target)
    assert (result.translations and result.translations["c0"].text == output) if fine else (not result.translations and "c0" in result.failed)
