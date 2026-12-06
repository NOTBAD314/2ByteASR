import itertools
import random

import subtitle_core as legacy
from twobyteasr.recognition.alternate_match import alignment_cleaner, alternate_matcher


def test_scores_and_earliest_ties_match_reference():
    rng = random.Random(461)
    match = alternate_matcher(legacy)
    words = ["".join(items) for size in range(1,5) for items in itertools.product("甲乙",repeat=size)]
    pairs = list(itertools.product(words,repeat=2))
    pairs.extend(("".join(rng.choices("重复字風风分芬A12!日",k=rng.randrange(12))),
                  "".join(rng.choices("重复字風风分芬A12!日",k=rng.randrange(18)))) for _ in range(140))
    pairs.extend([("开始行动"*14, "动开始行动"*12), ("tide","diet"), ("AA_11","A1A1"), ("", "？")])
    for left,right in pairs:
        assert match(left,right) == legacy.best_alternate_window(left,right)


def test_cleaning_preserves_punctuation_and_non_string_inputs():
    clean = alignment_cleaner(legacy)
    for value in ("开始行动","重重", " a ! 1.2 ", "隐·影", "Ａ，ア", None, ["甲"]):
        assert clean(value) == legacy.clean_subtitle_text(value)


def test_overlapping_polyphonic_words_use_the_reference_phrase_segmentation():
    from twobyteasr.recognition.alternate_match import pronunciation_for_pass
    sound = pronunciation_for_pass(legacy.phonetic_text)
    for text in ("重庆银行的行长重新排队","音乐里快乐的长乐人","朝阳区长大了","重重行行","開門行動",
                 "一重1️⃣和A-11","日々の行動","ü Ü","ＡＡ"):
        for i in range(len(text)):
            for end in range(i+1,len(text)+1):
                window=text[i:end]
                assert sound(window)==legacy.phonetic_text(window)
