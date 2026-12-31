"""Shadow mode: similar places, earlier corrections, and how often they matched. No Qt, no model files.

Every decision here is made by the test in a store of its own; none is a person's answer. What has to hold above all:
nothing of this reaches the reader that recognition uses.
"""
from contextlib import closing
import random
from types import SimpleNamespace as NS

import pytest

from tests.test_listen_learning import ctx, extra, item, keep, own_store, path, rec, runtime   # noqa: F401 - fixtures
from twobyteasr.glossary import listen_learning as learning, listen_suggestions as suggest
from twobyteasr.glossary.listen_samples import Store


def tell(record, here, n, path, **more):
    out = learning.record(record, item=here, context=ctx(n, **more), path=path)
    assert out["learned"], out
    return out


def said(path, n, start, *, text="啊这", span=(1, 2), code=None, **more):
    here = item(n=n, text=text, span=span, start=start, measured=False)
    if code:
        here["reason"] = dict(code=code, params={})
    return tell(keep(original=text, start=start), here, n, path, **more)


def invented(path, n, start, *, text="啊这", span=(1, 2), code=None, **more):
    here = item(n=n, text=text, span=span, start=start, measured=False)
    if code:
        here["reason"] = dict(code=code, params={})
    return tell(extra(original=text, replacement=text[:span[0]] + text[span[1]:], start=start), here, n, path, **more)


def fixed(path, n, start, *, text="打个异色血买", target="打个异色血脉", intent="ASR_SUBSTITUTION"):
    here = item(n=n, text=text, span=None, start=start, measured=False)
    return tell(rec("correct", intent, text, target, start=start), here, n, path, offer_terms=False)


def ask(here, path, n=9, **more):
    return learning.advise([here], ctx(n, **more), path=path)[here["id"]]


# ---- similar places -------------------------------------------------------------------------------

def test_what_was_heard_at_similar_places_is_said_in_one_sentence(path):
    here = item(n=9, measured=False)
    assert "hints" not in ask(here, path)
    invented(path, 1, 26.7)
    assert ask(here, path)["hints"] == ["类似的地方你听过 1 次：是多字"]
    invented(path, 2, 26.7), invented(path, 3, 26.7)
    assert ask(here, path)["hints"] == ["类似的地方你听过 3 次：都是多字"]
    said(path, 4, 26.7)
    found = ask(here, path)
    assert found["hints"] == ["类似的地方你听过 4 次：3 次是多字，1 次确实说了"]
    alike = found["similar"]
    assert (alike["total"], alike["extra"], alike["real"], alike["says"]) == (4, 3, 1, "extra")
    assert len(alike["examples"]) == 3 and alike["examples"][0]["original"] == "啊这" and alike["examples"][0]["said"] == "real"
    assert set(alike["examples"][0]["alike"]) == {"word", "position", "before"}
    said(path, 5, 26.7), said(path, 6, 26.7)
    assert ask(here, path)["similar"]["says"] == "mixed"          # 3 and 3: named, and nothing is suggested


def test_only_places_that_have_enough_in_common_count(path):
    here = item(n=9, text="今天说这", span=(3, 4), measured=False)
    invented(path, 1, 5., text="啊这", span=(1, 2))               # the same word at the end of a line: 3 + 2
    assert ask(here, path)["similar"]["total"] == 1
    invented(path, 1, 15., text="啊着", span=(1, 2))              # only the sound, the end of a line, nothing after: 2 + 2
    assert ask(here, path)["similar"]["total"] == 1
    invented(path, 1, 25., text="你说着", span=(2, 3))            # the sound, the end, and the word before: 2 + 2 + 1
    assert ask(here, path)["similar"]["total"] == 2
    invented(path, 1, 35., text="啊我", span=(1, 2))
    assert ask(here, path)["similar"]["total"] == 2
    other = item(n=9, text="今天说这", span=(3, 4), measured=False)
    assert "similar" not in learning.advise([other], ctx(9, language="en"), path=path)[other["id"]]


def test_the_reason_a_place_was_listed_counts_as_something_in_common(path):
    here = dict(item(n=9, text="我说着", span=(2, 3), measured=False), reason=dict(code="near_silence", params={}))
    invented(path, 1, 5., text="啊这", span=(1, 2), code="near_silence")       # sound 2, position 2, reason 1
    assert ask(here, path)["similar"]["total"] == 1
    here["reason"] = dict(code="absent_both", params={})
    assert "similar" not in ask(here, path)


def test_the_place_itself_imported_and_switched_off_answers_do_not_count(path, tmp_path):
    here = item(n=9, measured=False)
    own = said(path, 9, 26.7)
    assert "similar" not in ask(here, path) and ask(here, path)["known"] == "real"
    other = tmp_path / "other.sqlite3"
    invented(other, 2, 26.7), learning.export(tmp_path / "x.jsonl", path=other), learning.import_(tmp_path / "x.jsonl", path=path)
    assert "similar" not in ask(here, path)                       # somebody else's ears: not 「你听过」
    third = invented(path, 3, 26.7)
    assert ask(here, path)["similar"]["total"] == 1
    learning.disable_sample(third["sample_id"], path=path)
    assert "similar" not in ask(here, path)
    learning.delete_sample(own["sample_id"], path=path)
    assert "similar" not in ask(here, path)


def test_confirming_one_place_many_times_is_one_time(path):
    for _ in range(5):
        invented(path, 1, 26.7)
    assert ask(item(n=9, measured=False), path)["hints"] == ["类似的地方你听过 1 次：是多字"]


# ---- earlier corrections --------------------------------------------------------------------------

def test_an_earlier_correction_is_suggested_and_the_line_is_left_alone(path):
    here = item(n=9, text="再打一个血买吧", span=(5, 6), measured=False)
    fixed(path, 1, 5.), fixed(path, 2, 5.)
    before = dict(here)
    found = ask(here, path)
    assert found["hints"] == ["你之前 2 次把「血买」改成「血脉」"] and here == before
    fix = found["correction"]
    assert (fix["source"], fix["target"], fix["count"], fix["span"], fix["line"]) == ("血买", "血脉", 2, [4, 6], "再打一个血脉吧")
    assert found["rank_delta"] == suggest.CORRECTION_RANK and not found["protect"]


def test_no_correction_where_the_doubtful_word_is_another_or_it_was_corrected_two_ways(path):
    fixed(path, 1, 5.)
    assert "correction" not in ask(item(n=9, text="这血买好打吧", span=(5, 6), measured=False), path)
    here = item(n=9, text="这血买好打吧", span=(2, 3), measured=False)
    assert ask(here, path)["correction"]["target"] == "血脉"
    fixed(path, 2, 5., target="打个异色血卖")
    assert "correction" not in ask(here, path)


# ---- the switch and recognition -------------------------------------------------------------------

def test_the_switch_leaves_only_what_was_there_before(path):
    invented(path, 1, 26.7), fixed(path, 2, 5.)
    here = item(n=9, measured=False)
    assert learning.settings(path)["shadow_mode"] is True
    learning.configure(dict(shadow_mode=False), path=path)
    found = ask(here, path)
    assert not {"hints", "similar", "correction"} & set(found) and found["shadow"] is None
    assert found["rank_delta"] > 0 and found["basis"]              # what the person heard still orders the list
    with Store(path) as store:
        assert store.suggestions() == [] and store.shadow() == []
    learning.configure(dict(shadow_mode=True), path=path)
    assert ask(here, path)["hints"]


def everything(context):
    """All that recognition can ask, for many words and places."""
    known = learning.for_recording(context)
    if known is None:
        return None
    words = [dict(suffix=w, kind=k, context=c, after="", start=s, end=s + .2)
             for w in "这着我啊买" for k in ("final_word", "first_word", "inner_word") for c in ("啊", "协议", "") for s in (5., 26.7, 40., 61.)]
    return (known.readable, known.learned, known.samples.signature, known.plan.valid(),
            [(known.protects_word(w["start"], w["end"], w["suffix"]), known.review_only(w), known.weight(w), known.word_history(w["suffix"]),
              known.confirmed_extra(w["start"], w["end"], w["suffix"]), known.priority(dict(text=w["context"] + w["suffix"])),
              known.protect(dict(kind="unsupported_tail", start=w["start"], end=w["end"], suffix=w["suffix"]), None)) for w in words])


@pytest.mark.parametrize("seed", range(8))
def test_recognition_reads_the_same_with_shadow_mode_on_and_off(own_store, seed):
    rng = random.Random(seed)
    for _ in range(rng.randrange(1, 60)):
        n, start = rng.randrange(1, 5), rng.choice((5., 26.7, 40., 61.))
        text, span = rng.choice((("啊这", (1, 2)), ("协议我", (2, 3)), ("说着", (1, 2)), ("好啊", (1, 2))))
        rng.choice((said, invented))(None, n, start, text=text, span=span)
        if rng.random() < .3:
            fixed(None, n, start + 2)
    listed = [item(n=rng.randrange(1, 6), text=t, span=s, start=rng.choice((5., 26.7, 40., 61., 80.)))
              for t, s in (("啊这", (1, 2)), ("协议我", (2, 3)), ("说着", (1, 2)), ("一个血买", (3, 4)))]
    seen = {}
    for mode in (False, True, False, True):
        learning.configure(dict(shadow_mode=mode))
        fresh = [everything(runtime(n)) for n in range(1, 7)]
        for n in range(1, 6):
            advice = learning.advise(listed, ctx(n))                # the list is open: suggestions are made and logged
            assert mode or not any("hints" in entry for entry in advice.values())
        assert [everything(runtime(n)) for n in range(1, 7)] == fresh
        seen.setdefault("first", fresh)
        assert [_unsigned(r) for r in fresh] == [_unsigned(r) for r in seen["first"]]
    with closing(learning._open()) as store:
        assert seed or store.suggestions() is not None


def _unsigned(read):
    """The signature follows every saved setting, as it did before; the answers themselves must be equal."""
    return None if read is None else read[:2] + read[3:]


def test_the_edited_recording_is_the_same_with_shadow_mode_on_and_off(own_store, monkeypatch):
    """Through recording_foreground itself: a word both listeners miss, with a store full of answers and suggestions."""
    from tests import test_tail_evidence_two_listeners as two
    from twobyteasr.glossary import adaptive_acoustics
    from twobyteasr.recognition import recording_foreground, speech_coverage as coverage
    text, words = "我觉得这个他很好看", two.spoken("我觉得这个他很好看", 10.)
    rows = [two.online(text, 10., words=words), two.NEXT]
    heard = [w for i, w in enumerate(words) if i != 5] + two.AFTER
    grid = two.measured(heard)
    monkeypatch.setattr(adaptive_acoustics, "for_recording", lambda context: None)
    monkeypatch.setattr(two.tails, "second_listener", lambda: (lambda _p, _s: two.frames(heard, shift=.06)))

    def run():
        legacy = NS(FIRERED_ASR_BACKEND="local", USE_FIRERED_BOUNDARY_REFINEMENT=True, add_review_item=lambda *a, **k: None,
                    record_run_event=lambda *a, **k: None)
        context = runtime(1)
        context.speech_coverage = coverage.make_state([dict(start=0., end=two.SECONDS, detector="firered_vad")], rows, duration=two.SECONDS)
        payload = dict(segments=list(rows), references=list(rows))
        result = dict(metadata=dict(sound_frames=[dict(two.kept_sound(heard, shift=two.evidence.SHIFT), offset=0., duration=two.SECONDS)]))
        recording_foreground.audit_recording(payload, grid, two.sound(), context, legacy, single_lane=True, cancel=lambda: None, sound=result)
        return [r["text"] for r in payload["segments"]], [(w["verdict"], w["reason"], w["auto"]) for w in context.speech_coverage["final_words"]]

    here = item(n=1, text=text, span=(5, 6), start=11.)
    plain = run()
    assert plain[0][0] == "我觉得这个很好看"
    # Many answers 「是多字」 for this word elsewhere, and a correction of the line: suggestions exist, the result does not move.
    for n in (2, 3, 4, 5):
        invented(None, n, 11., text=text, span=(5, 6))
        fixed(None, n, 30., text="这个他", target="这个它")
    results = {}
    for mode in (True, False):
        learning.configure(dict(shadow_mode=mode))
        entry = learning.advise([here], ctx(1))[here["id"]]
        assert bool(entry.get("hints")) == mode
        results[mode] = run()
    assert results[True] == results[False] == plain
    # 「确实有说」 at this place holds the word back, with the mode on and off alike: the only thing a sample can do.
    said(None, 1, words[5]["start"], text=text, span=(5, 6))
    for mode in (True, False):
        learning.configure(dict(shadow_mode=mode))
        learning.advise([here], ctx(1))
        results[mode] = run()
    assert results[True] == results[False] and results[True][0][0] == text


def test_recognition_does_not_know_the_module_that_makes_the_suggestions():
    import ast
    from pathlib import Path
    package = Path(learning.__file__).resolve().parents[1]
    for source in (package / "recognition").glob("*.py"):
        assert "listen_suggestions" not in source.read_text("utf-8"), source.name
    tree = ast.parse(Path(learning.__file__).read_text("utf-8"))
    users = {node.name for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.ClassDef))
             and "listen_suggestions" in ast.dump(node)}
    assert users == {"advise", "stats", "agreement"}


# ---- what was suggested and what was then decided -------------------------------------------------

def counts(path, kind="similar"):
    found = learning.agreement(path=path)[kind]
    return tuple(found[k] for k in ("made", "answered", "agreed", "disagreed", "other"))


def test_a_suggestion_is_compared_with_the_answer_that_followed(path):
    invented(path, 1, 26.7), invented(path, 2, 26.7)
    here = item(n=9, measured=False)
    for _ in range(3):
        ask(here, path)                                           # the list is built again and again: one suggestion
    assert counts(path) == (1, 0, 0, 0, 0)
    first = extra()
    tell(first, here, 9, path)
    assert counts(path) == (1, 1, 1, 0, 0) and learning.stats(path=path)["suggestions"] == learning.agreement(path=path)
    ask(here, path)                                               # answered: what was said before the answer stays
    assert counts(path) == (1, 1, 1, 0, 0)
    learning.revoke(first["decision_id"], path=path)
    assert counts(path) == (1, 0, 0, 0, 0)                        # an answer taken back is none
    learning.restore(first["decision_id"], path=path)
    assert counts(path) == (1, 1, 1, 0, 0)
    tell(keep(), here, 9, path)
    assert counts(path) == (1, 1, 0, 1, 0)                        # the answer that stands is the one that counts
    tell(rec("correct", "ASR_SUBSTITUTION", "啊这", "啊那"), here, 9, path)
    assert counts(path) == (1, 0, 0, 0, 1)                        # another question was answered


def test_answers_that_point_both_ways_or_one_answer_alone_are_no_suggestion(path):
    here = item(n=9, measured=False)
    invented(path, 1, 26.7), ask(here, path)
    assert counts(path)[0] == 0
    said(path, 2, 26.7), ask(here, path)
    assert counts(path)[0] == 0
    invented(path, 3, 26.7), invented(path, 4, 26.7), ask(here, path)
    assert counts(path)[0] == 1
    said(path, 5, 26.7), ask(here, path)
    assert counts(path)[0] == 0                                   # nothing is suggested any more, so nothing is counted


def test_a_correction_is_compared_with_what_was_then_written(path):
    fixed(path, 1, 5.), fixed(path, 2, 5.)
    same, other = item(n=9, text="这个血买", span=(3, 4), start=50., measured=False), item(n=9, text="那个血买", span=(3, 4), start=70., measured=False)
    learning.advise([same, other], ctx(9), path=path)
    assert counts(path, "correction") == (2, 0, 0, 0, 0)
    tell(rec("correct", "ASR_SUBSTITUTION", "这个血买", "这个血脉", start=50.), same, 9, path)
    assert counts(path, "correction") == (2, 1, 1, 0, 0)
    tell(rec("correct", "ASR_SUBSTITUTION", "那个血买", "那个雪麦", start=70.), other, 9, path)
    assert counts(path, "correction") == (2, 2, 1, 1, 0)


def test_deleting_or_clearing_takes_the_quoted_text_out_of_the_suggestions(path):
    one, two = fixed(path, 1, 5.), fixed(path, 2, 5.)
    here = item(n=9, text="这个血买", span=(3, 4), start=50., measured=False)
    ask(here, path)
    assert counts(path, "correction")[0] == 1
    learning.delete_sample(one["sample_id"], path=path)
    assert counts(path, "correction")[0] == 0
    ask(here, path)
    assert counts(path, "correction")[0] == 1
    learning.clear(path=path)
    assert counts(path, "correction")[0] == 0 and two
    assert "血脉".encode() not in path.read_bytes()


def test_the_bookkeeping_is_neither_a_learning_step_nor_a_change_for_recognition(path):
    invented(path, 1, 26.7), invented(path, 2, 26.7)
    before = learning.signature(ctx(9), path=path), learning.stats(path=path)["version"]
    ask(item(n=9, measured=False), path)
    assert (learning.signature(ctx(9), path=path), learning.stats(path=path)["version"]) == before
