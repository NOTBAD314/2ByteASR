"""Edits that are choices about the film teach nothing. Real commands on the real history stack. No model, no network.

Each row of EDITS is pushed the way the program pushes it. Afterwards 兔白记忆 holds no rule about a
word or a writing, says nothing about the doubted last word, and the listen samples are untouched.
"""
from types import SimpleNamespace as NS
import uuid

import pytest
import subtitle_core  # noqa: F401  (loads the package in the program's order)

from tests.test_adaptive_words import (By, TAIL, ai_split, by_hand, cut_out, desk, document, edits,  # noqa: F401  (desk: fixture)
                                       proofread, runtime, script, text, tidy)
from twobyteasr.glossary import listen_learning as learning
from twobyteasr.glossary.adaptive_intent import EDITING_ORIGINS, SAFE_ORIGINS
from twobyteasr.glossary.listen_samples import path_for_samples

LISTEN = By.LISTEN_CHECK                                      # the origin of every 智能听校 command
FIX = ("c", "打个异色血脉")                                    # 打个异色血买 → 血脉: typed by hand this is a correction
CUT = ("a", "一定很漂亮")                                      # 一定很漂亮这 → the doubted last word cut: by hand a 多字 vote


def named(make, origin):
    """The command with what it is to the memory stated on it."""
    def run(p):
        command = make(p)
        command.memory_origin = origin
        return command
    return run


def bulk(key, value, **options):
    return lambda p: edits.BatchReplaceTextCommand(p, {key: value}, needle="血买", **options)


def moved(p):
    return edits.EditCueIntervalsCommand(p, {"a": NS(start_ms=1000, end_ms=2800, speaker_id="S00")})


def ripple(p):
    from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
    from twobyteasr.timeline.studio_edit_sequence import sequence_of
    for track in p.video_tracks:
        track.locked = False
    sequence_of(p).video_track_locked = False
    return ripple_ranges_command(p, [(2500, 9000)], label="AI 粗剪")


def listen_state(p):
    from twobyteasr.studio.caption_editor import IssueDecisionsCommand
    return IssueDecisionsCommand(p, {"listen:extra_tail:a:2700:这": dict(
        status="resolved", decision="editing_choice", decision_id=uuid.uuid4().hex, learned=False)})


BOUNDARY = "boundary"                                         # how long a line the person likes; says nothing about words
EDITS = {
    # name: (the edit, kinds of rule it may leave)
    "search and replace: all at once": (bulk(*FIX), ()),
    "search and replace: the doubted last word": (bulk(*CUT), ()),
    "search and replace: one at a time": (lambda p: text(p, *FIX, By.SEARCH_REPLACE), ()),
    "search and replace: through the text-change path": (proofread("replace", *FIX), ()),
    "同音 / 近形 variants made one": (proofread("variant_unify", *FIX), ()),
    "a batch that says it is a bulk replace": (named(bulk(*FIX), "bulk_replace"), ()),
    "ripple delete (剪掉多余的)": (cut_out, ()),
    "AI rough cut that names itself": (named(ripple, "ai_cut"), ()),
    "a ripple edit that names itself": (named(ripple, "ripple_edit"), ()),
    "whole line deleted": (lambda p: edits.delete_cues_command(p, ["a"], None), ()),
    "whole line deleted, named content removal": (named(lambda p: edits.delete_cues_command(p, ["a"], None), "content_removal"), ()),
    "filler words removed by hand": (lambda p: text(p, "e", "这太好"), ()),
    "filler words removed by a tool": (named(lambda p: edits.BatchReplaceTextCommand(p, {"e": "这太好", "h": "这"}), "filler_removal"), ()),
    "translation edited": (lambda p: edits.SetCueTranslationCommand(p, "a", "very pretty"), ()),
    "translation edited, named": (named(lambda p: edits.SetCueTranslationCommand(p, "a", "very pretty"), "translation_edit"), ()),
    "position and style": (lambda p: edits.SetCueFieldsCommand(p, "a", {"transform": {"x": .2}}, "位置", None), ()),
    "style, named": (named(lambda p: edits.SetCueFieldsCommand(p, "a", {"transform": {"x": .2}}, "位置", None), "style_edit"), ()),
    "timing moved by hand": (moved, (BOUNDARY,)),
    "timing moved, named a pure timing move": (named(moved, "timing_move"), ()),
    "AI line breaking": (lambda p: ai_split(p, By.LLM), ()),
    "automatic tidy-up": (tidy, ()),
    "script corrections": (script, ()),
    "shortened by hand": (lambda p: text(p, "b", "我们先去吃饭了再"), ()),
    "rewritten for effect": (lambda p: text(p, "f", "神中神"), ()),
    "sensitive word written around": (lambda p: text(p, "d", "我要鲨了你啊"), ()),
    "a split by hand": (by_hand("split"), (BOUNDARY,)),
    # 智能听校: its text edits carry the listen origin. What they teach is decided by listen_learning.record alone.
    "listen check: an editing choice that looks exactly like a correction": (lambda p: text(p, *FIX, LISTEN), ()),
    "listen check: an editing choice that cuts the doubted last word": (lambda p: text(p, *CUT, LISTEN), ()),
    "listen check: the saved decision": (listen_state, ()),
    "a hand edit that says it is an editing choice": (named(lambda p: text(p, *FIX), "editing_choice"), ()),
    "a hand cut of the doubted word that says it is an editing choice": (named(lambda p: text(p, *CUT), "editing_choice"), ()),
}


@pytest.fixture
def no_samples():
    learning.shutdown()
    for suffix in ("", "-wal", "-shm"):
        path_for_samples().with_name(path_for_samples().name + suffix).unlink(missing_ok=True)
    yield
    learning.shutdown()


@pytest.mark.parametrize("name", EDITS)
def test_an_editing_choice_teaches_nothing(desk, no_samples, name):
    make, allowed = EDITS[name]
    project = document(1)
    stack = desk.open(project)
    if make.__code__.co_argcount == 2:
        make(project, stack)
    else:
        stack.push(make(project))
    assert stack.index() == 1, "the edit itself has to happen"
    rules = desk.rules()
    assert {kind for kind, _source, _target in rules} <= set(allowed), rules
    known = desk.ask()                                         # what a later recognition would be told
    assert (known.word_history("这") if known else dict(removed=0, restored=0)) == dict(removed=0, restored=0)
    assert not known or not known.protects_word(2.7, 2.9, "这")
    assert not path_for_samples().exists() and learning.stats()["samples"] == 0
    assert learning.for_recording(runtime(1)) is known or not learning.reader(runtime(1)).active
    stack.undo()
    assert desk.rules() == {} or {kind for kind, _s, _t in desk.rules()} <= set(allowed)


def test_the_same_edits_typed_by_hand_are_still_corrections(desk, no_samples):
    """The contrast: the automatic observer has not simply gone quiet."""
    project = document(1)
    stack = desk.open(project)
    stack.push(text(project, *FIX))
    stack.push(text(project, *CUT))
    assert desk.rules() == {("homophone", "打个异色血买", "打个异色血脉"): (1, 0), **TAIL}
    assert desk.ask().word_history("这") == dict(removed=1, restored=0)


def test_every_editing_origin_is_refused_and_none_is_a_trusted_one():
    assert not EDITING_ORIGINS & SAFE_ORIGINS
    assert {"bulk_replace", "listen_check", "editing_choice", "ripple_edit", "content_removal", "ai_cut", "filler_removal",
            "translation_edit", "style_edit", "timing_move"} == set(EDITING_ORIGINS)
    from twobyteasr.studio.adaptive_capture import _describe
    project = document(1)
    for origin in sorted(EDITING_ORIGINS):
        stated = named(lambda p: text(p, *FIX), origin)(project)
        assert _describe(project, stated, {}) == [], origin
        pushed = text(project, *FIX)
        pushed.origin = origin                                 # however the command comes to carry the name
        assert _describe(project, pushed, {}) == [], origin
    assert _describe(project, text(project, *FIX), {})         # and the plain hand edit is described


def test_a_listen_decision_is_learned_once_and_only_by_its_own_record(desk, no_samples):
    """The text edit of a decision passes the automatic observer unseen; the record decides, in one place."""
    project = document(1)
    stack = desk.open(project)
    item = dict(id="listen:extra_tail:a:2700:这", kind="extra_tail", cue_id="a", text="一定很漂亮这", span=[5, 6],
                source_range=[2.7, 2.9], clock="source", media=dict(identity=project.generation_metadata["media_identity"]),
                evidence=dict(primary=dict(model="qwen-x", text="一定很漂亮这")))
    context = dict(project_id=project.project_id, media_identity=project.generation_metadata["media_identity"],
                   language="zh", primary_model="qwen-x")

    def decide(decision, intent):
        stack.push(text(project, *CUT, LISTEN))
        out = learning.record(dict(decision_id=uuid.uuid4().hex, item_id=item["id"], cue_id="a", decision=decision,
                                   edit_intent=intent, original_text="一定很漂亮这", replacement_text="一定很漂亮",
                                   source_time=[2.7, 2.9], made_by="user", made_at="t"), item=item, context=context)
        return out

    # 剪辑需要: the same text change as a confirmed extra word. Nothing anywhere.
    assert not decide("editing_choice", "CREATIVE_EDIT")["learned"]
    assert desk.rules() == {} and learning.stats()["samples"] == 0
    stack.undo()
    # 确认多字: one sample in the listen store, and still no vote in 兔白记忆 (it would be the same answer twice).
    assert decide("confirm_extra", "ASR_INSERTION")["learned"]
    assert desk.rules() == {} and learning.stats()["confirmed_errors"] == 1
    alone = desk.ask(1)                                        # the memory alone knows nothing about the word
    assert not alone or (alone.word_history("这") == dict(removed=0, restored=0) and not alone.protects_word(2.7, 2.9, "这"))
    together = learning.for_recording(runtime(1))
    assert together.confirmed_extra(2.7, 2.9, "这") and not together.protects_word(2.7, 2.9, "这")
    assert together.word_history("这") == dict(removed=1, restored=0)      # counted once
