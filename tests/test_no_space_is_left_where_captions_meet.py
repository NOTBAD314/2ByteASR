"""兩句字幕交界處的空白不屬於任何一句；句子裡面的空白照原樣留著。"""
from types import SimpleNamespace

import pytest

import subtitle_core  # noqa: F401  initialize the legacy facade first
from twobyteasr.providers.asr_provider_snapshot import restore_source_text, validate_grouped_text


def rows(*texts):
    return [SimpleNamespace(text=text, speaker="S01") for text in texts]


@pytest.mark.parametrize("space", [" ", "  ", "\u3000", "\u00a0", "\u200b", " \u200b\u3000"])
@pytest.mark.parametrize("cut", ["left", "right", "both", "neither"])
def test_wherever_the_space_was_put_it_goes(space, cut):
    left, right = "这里怎么办", "我们还能挠三下"
    source = rows(left + space + right)
    cues = rows(left + (space if cut in ("left", "both") else ""), (space if cut in ("right", "both") else "") + right)
    assert restore_source_text(source, cues)
    assert [cue.text for cue in cues] == [left, right]
    assert validate_grouped_text(source, cues)


def test_spaces_inside_a_caption_and_between_words_stay():
    source = rows("no way  we can win this", " 今天 来看 这个")
    cues = rows("no way  we ", "can win this ", " 今天 来看 这个 ")
    assert restore_source_text(source, cues)
    assert [cue.text for cue in cues] == ["no way  we", "can win this", "今天 来看 这个"]


def test_captions_that_are_right_already_stay_as_they_are():
    source = rows("你好，“世界” 再见")
    cues = rows("你好，", "“世界” 再见")
    assert restore_source_text(source, cues)
    assert [cue.text for cue in cues] == ["你好，", "“世界” 再见"]


def test_text_that_is_not_the_source_is_still_refused_and_left_alone():
    cues = rows("这里怎么办 ", "我们不能挠三下")
    assert not restore_source_text(rows("这里怎么办 我们还能挠三下"), cues)
    assert [cue.text for cue in cues] == ["这里怎么办 ", "我们不能挠三下"]
