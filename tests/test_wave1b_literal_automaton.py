from dataclasses import replace
import random

import pytest

from twobyteasr.glossary.literal_automaton import LiteralAutomaton
from twobyteasr.glossary.terminology import GlossaryLibrary, GlossarySnapshot, TermEntry, TermResolver, _regex_spellings
from twobyteasr.recognition.content_scene import ContentScene


@pytest.mark.parametrize("native", [False, True])
def test_ascii_boundaries_longest_valid_fallback_and_original_offsets(native):
    keys = {"a","aa","中","中a","中ab","xy_","中a1","s","ss","k","i","é","😀a","a.1"}
    rng = random.Random(48191)
    corpus = ["AaA中ab_CD 中a1z 中a.1 中ab 中a中", "K À SS ß İ ı é É _AA_ 😀A_ 😀a!"]
    corpus.extend("".join(rng.choice(list(sorted(keys))+[" ","!","_","ß","😀"]) for _ in range(48))
                  for _ in range(100))
    reference, index = _regex_spellings(keys), LiteralAutomaton(keys,native=native)
    for text in corpus:
        assert [m.span() for m in index.finditer(text)] == [m.span() for m in reference.finditer(text)]


def test_resolution_pins_version_and_preserves_guards_and_ids():
    first = GlossaryLibrary("foo","foo","1",(
        TermEntry("亚索",("牙索","共同"),concept_id="id-y"),
        TermEntry("陆",("六",)),TermEntry("不该替换",("待定",),confirmed=False),
        TermEntry("高亮",("只强调",),correction_enabled=False,emphasis_enabled=True),
        TermEntry("黑龙",("黑龍",)),TermEntry("役所",("やくしょ",))),
        reference_terms=("隐藏参考",))
    other = GlossaryLibrary("bar","bar","1",(TermEntry("另一个",("共同",)),))
    snapshot=GlossarySnapshot((first,other))
    resolver=TermResolver(snapshot,script="zh-Hant")
    old=TermResolver(snapshot,script="zh-Hant")
    old._pattern=_regex_spellings(set(old._rules)|set(old._conflicts))
    texts=["牙索打黑龍，增加六层。共同 待定 只强调 隐藏参考 やくしょ","牙索，六！"]
    for scene in (None,ContentScene(domain="other",domain_ids=("bar",),source="user_selected")):
        assert resolver.resolve_batch(texts,scene=scene) == tuple(old.resolve(s,scene=scene) for s in texts)
    assert any(hit.reason=="quantity_in_context" for hit in resolver.resolve(texts[0]).skipped)
    assert any("id-y" in hit["term_ids"] for hit in resolver.identified_hits(resolver.resolve(texts[1])))
    newer=TermResolver(GlossarySnapshot((replace(first,revision="2",terms=(TermEntry("新",("牙索",)),)),)))
    assert newer.resolve("牙索").text=="新" and resolver.resolve("牙索").text!="新"


def test_identified_hits_only_name_the_winning_claimants():
    library = GlossaryLibrary("game", "Game", "v1", (
        TermEntry("哨兵", ("甲名", "通称"), concept_id="g1"),
        TermEntry("哨兵", ("乙名", "通称"), concept_id="g2"),
        TermEntry("哨兵", ("甲名",), priority=10, concept_id="lower-priority"),
    ))
    guest = GlossaryLibrary("other", "Other", "v1", (
        TermEntry("哨兵", ("通称",), concept_id="external"),
    ))
    resolver = TermResolver(GlossarySnapshot((library, guest)))
    result = resolver.identified_hits(resolver.resolve("甲名、乙名、通称"))
    assert [(r["source"], r["term_ids"]) for r in result] == [
        ("甲名", ["g1"]), ("乙名", ["g2"]), ("通称", ["external", "g1", "g2"]),
    ]
