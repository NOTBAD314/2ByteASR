"""What listen-check decisions teach, what they never teach, and what recognition may read back. No Qt, no model files.

Every sample here is written by the test into a store under the test's own folder. Nothing is a person's
confirmation, and the numbers in the evidence are made up for the functions' sake.
"""
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import time
from types import SimpleNamespace as NS
import uuid

import pytest

from twobyteasr.glossary import listen_intent as intent, listen_learning as learning, listen_model as model
from twobyteasr.glossary.listen_samples import Store, path_for_samples

ROOT = Path(__file__).resolve().parents[1]


def ident(n, stream=0, **more):
    return dict(sha256=f"{n:064d}", selection=dict(audio_stream=stream), path=f"C:/v{n}.mp4", **more)


def ctx(n=1, **more):
    return dict(dict(project_id=f"p{n}", media_identity=ident(n), language="zh", primary_model="qwen-x",
                     primary_version="1", streamer="", game="G"), **more)


def item(n=1, text="啊这", span=(1, 2), start=26.7, kind="extra_tail", measured=True, **evidence):
    word = text[span[0]:span[1]] if span else text
    numbers = dict(sound=dict(gain=-8.2, other=.4, heard=.001, near=.01, known_before=.6), vad=dict(voiced=.02, room=.5)) if measured else {}
    return dict(id=f"listen:{kind}:c{n}:{round(start * 1000)}:{word}", kind=kind, cue_id=f"c{n}", text=text,
                span=list(span) if span else None,
                source_range=[start, start + .2], clock="source", media=dict(identity=ident(n), lane=None),
                evidence={"primary": dict(model="qwen-x", version="1", text=text, timing_source="qwen31_native"),
                          **numbers, **evidence})


def rec(decision, edit_intent, original="啊这", replacement="啊", start=26.7, **more):
    return dict(dict(decision_id=uuid.uuid4().hex, item_id="x", cue_id="c", decision=decision, edit_intent=edit_intent,
                     original_text=original, replacement_text=replacement, source_time=[start, start + .2],
                     made_by="user", made_at="2026-12-24T00:00:00Z"), **more)


def extra(**more):
    return rec("confirm_extra", "ASR_INSERTION", **more)


def keep(**more):
    return rec("keep_spoken", "ASR_CORRECT_KEEP", **{"replacement": None, **more})


@pytest.fixture
def path(tmp_path):
    yield tmp_path / "listen.sqlite3"
    learning.shutdown()


def rows(path, usable=True):
    with Store(path) as store:
        return store.samples(usable=usable)


# ---- what is learned ------------------------------------------------------------------------------

def test_confirming_an_extra_word_makes_one_positive_sample(path):
    out = learning.record(extra(), item=item(), context=ctx(), path=path)
    assert out["learned"] and out["reason"] == "ok" and out["intent"] == "ASR_INSERTION"
    (row,) = rows(path)
    assert row["id"] == out["sample_id"] and (row["intent"], row["polarity"], row["suspect"], row["position"]) == (
        "ASR_INSERTION", 1, "这", "tail")
    assert (row["original"], row["corrected"], row["before"], row["start_ms"], row["end_ms"]) == ("啊这", "啊", "啊", 26700, 26900)
    assert row["media"] and ident(1)["sha256"] not in json.dumps(row)         # the recording's digest, never its hash or path
    assert "v1.mp4" not in json.dumps(row)
    assert row["features"]["gain"] == -8.2 and row["features"]["known"] == .6 and row["features"]["position"] == "tail"
    assert (row["model"], row["model_version"], row["language"], row["origin"]) == ("qwen-x", "1", "zh", "user")
    counts = learning.stats(path=path)
    assert (counts["confirmed_errors"], counts["confirmed_real"], counts["samples"], counts["model_samples"]) == (1, 0, 1, 1)
    assert counts["shadow"]["state"] == "not_enough_data" and counts["shadow"]["evidence"] == "none"
    reader = learning.reader(ctx(), path=path)
    assert reader.confirmed_extra(26.7, 26.9, "这") and not reader.protects(26.7, 26.9, "这")


def test_keeping_a_word_protects_that_place_and_only_that_place(path):
    assert learning.record(keep(), item=item(), context=ctx(), path=path)["learned"]
    reader = learning.reader(ctx(), path=path)
    assert reader.protects(26.7, 26.9, "这") and reader.protects(26.95, 27.1, "这")      # within 0.3 s
    assert not reader.protects(27.3, 27.5, "这") and not reader.protects(26.7, 26.9, "我")
    assert not learning.reader(ctx(1, media_identity=ident(1, stream=1)), path=path).protects(26.7, 26.9, "这")
    # The file was replaced: same name, another content. The old answer does not move over.
    replaced = dict(ident(2), path=ident(1)["path"])
    assert not learning.reader(ctx(1, media_identity=replaced), path=path).protects(26.7, 26.9, "这")
    assert not learning.reader(ctx(1, media_identity=None), path=path).protects(26.7, 26.9, "这")
    advice = learning.advise([item()], ctx(), path=path)[item()["id"]]
    assert advice["protect"] and advice["known"] == "real" and advice["rank_delta"] == -1.
    assert learning.stats(path=path)["confirmed_real"] == 1


def test_a_word_the_program_had_already_removed_can_be_kept(path):
    # The caption no longer holds the word; the item still names it and the decision puts it back.
    gone = dict(item(text="啊", span=None), id="listen:extra_tail:c1:26700:这")
    out = learning.record(keep(original="啊", replacement="啊这"), item=gone, context=ctx(), path=path)
    assert out["learned"] and rows(path)[0]["suspect"] == "这"
    assert learning.reader(ctx(), path=path).protects(26.7, 26.9, "这")


@pytest.mark.parametrize("original, replacement, stated, more, expected, pair", [
    ("白银之成", "白银之城", "ASR_SUBSTITUTION", {}, "ASR_SUBSTITUTION", ("银之成", "银之城")),
    ("白银之成", "白银之城", "TERMINOLOGY", {}, "TERMINOLOGY", ("银之成", "银之城")),
    ("打个异色血买", "打个异色血脉", "ASR_SUBSTITUTION", {}, "ASR_SUBSTITUTION", ("血买", "血脉")),
    ("扶宁娜出来了", "芙宁娜出来了", "TERMINOLOGY", {}, "TERMINOLOGY", ("扶宁娜", "芙宁娜")),
    ("这是一个副本", "这是一个服本", "ASR_SUBSTITUTION", {}, "ASR_SUBSTITUTION", ("副本", "服本")),
    ("一百五十五", "155", "NUMBER_FORMAT", {}, "NUMBER_FORMAT", None),
    ("一百五十五", "155", "ASR_SUBSTITUTION", {}, "NUMBER_FORMAT", None),          # a format is never taken for a mishearing
    ("你好，世界", "你好世界。", "TERMINOLOGY", {}, "PUNCTUATION", None),
    ("今天天气好", "今天天气真好", "ASR_DELETION", {}, "ASR_DELETION", ("天气", "天气真")),
    ("啊这", "啊", "ASR_INSERTION", {}, "ASR_INSERTION", None),                    # answered 「没说」
])
def test_a_correction_is_kept_with_its_intent(path, original, replacement, stated, more, expected, pair):
    out = learning.record(rec("correct", stated, original, replacement, **more), item=item(text=original, span=None),
                          context=dict(ctx(), offer_terms=False), path=path)
    assert out["learned"] and out["intent"] == expected
    (row,) = rows(path)
    assert row["intent"] == expected and (row["source"], row["target"]) == (pair or (None, None))
    assert row["polarity"] == (1 if expected == "ASR_INSERTION" else 0)
    counts = learning.stats(path=path)
    # Only "not said" and "said" are answers about the sound.
    assert counts["model_samples"] == (1 if expected == "ASR_INSERTION" else 0)


def test_moving_a_word_to_the_next_line_is_a_boundary_and_never_an_extra_word(path):
    move = rec("move_next", "WORD_BOUNDARY", "我和他去", "我和他", start=5., neighbour_cue_id="d",
               neighbour_original_text="吃饭", neighbour_replacement_text="去吃饭")
    out = learning.record(move, item=item(text="我和他去", span=(3, 4), start=5., kind="wrong_owner"), context=ctx(), path=path)
    assert out["learned"] and out["intent"] == "WORD_BOUNDARY"
    (row,) = rows(path)
    assert (row["suspect"], row["polarity"], row["before"], row["after"]) == ("去", -1, "我和他", "吃饭")
    counts = learning.stats(path=path)
    assert counts["confirmed_errors"] == 0 and counts["by_intent"] == {"WORD_BOUNDARY": 1}
    reader = learning.reader(ctx(), path=path)
    assert reader.protects(5., 5.2, "去") and reader.weight(dict(suffix="去", kind="final_word", context="我和他", after="吃")) == 0
    changed = dict(move, decision_id=uuid.uuid4().hex, neighbour_replacement_text="去吃了饭")
    assert learning.record(changed, item=item(text="我和他去", span=(3, 4), start=9.), context=ctx(), path=path)["reason"] == "move_changed_text"
    phrase = rec("move_prev", "WORD_BOUNDARY", "然后我们再出发", "再出发", neighbour_original_text="先吃饭", neighbour_replacement_text="先吃饭然后我们")
    assert learning.record(phrase, item=item(text="然后我们再出发", span=(0, 4), start=40.), context=ctx(), path=path)["intent"] == "SEGMENTATION"


# ---- what is never learned ------------------------------------------------------------------------

NEVER = [
    ("剪辑需要", rec("editing_choice", "CREATIVE_EDIT"), "editing_choice"),
    ("不确定", rec("unsure", "UNKNOWN", replacement=None), "unsure"),
    ("跳过", rec("skip", "SKIPPED", replacement=None), "skip"),
    ("the program's own removal", dict(extra(), made_by="program"), "not_user"),
    ("an AI suggestion", dict(extra(), made_by="ai"), "not_user"),
    ("no author", {k: v for k, v in extra().items() if k != "made_by"}, "not_user"),
    ("editing choice that claims to be an insertion", rec("editing_choice", "ASR_INSERTION"), "editing_choice"),
    ("an extra word labelled as creative", rec("confirm_extra", "CREATIVE_EDIT"), "intent_never"),
    ("a correction labelled as ripple", rec("correct", "RIPPLE_EDIT", "啊这", "啊"), "intent_never"),
    ("a correction labelled as content removal", rec("correct", "CONTENT_REMOVAL", "啊这", "啊"), "intent_never"),
    ("a correction labelled unknown", rec("correct", "UNKNOWN", "啊这", "啊"), "intent_never"),
    ("a kept word labelled as an insertion", rec("keep_spoken", "ASR_INSERTION", replacement=None), "intent_mismatch"),
    ("the caller says not eligible", dict(extra(), learning_eligibility=dict(eligible=False, reason="x")), "caller_declined"),
    ("the caller says eligible for an edit", dict(rec("editing_choice", "CREATIVE_EDIT"), learning_eligibility=dict(eligible=True)), "editing_choice"),
    ("an ordinary edit of the workbench", dict(rec("correct", "ASR_SUBSTITUTION", "白银之成", "白银之城"), source="studio_edit"), "not_listen_check"),
    ("a recommended edit while only explicit decisions count", dict(rec("correct", "ASR_SUBSTITUTION", "白银之成", "白银之城"), source="recommended"), "not_listen_check"),
    ("a correction that changed nothing", rec("correct", "ASR_SUBSTITUTION", "啊这", "啊这"), "unchanged"),
    ("an extra word whose text was rewritten", rec("confirm_extra", "ASR_INSERTION", "啊这", "哇哦"), "not_a_removal"),
    ("speaker assignment", rec("correct", "SPEAKER_ASSIGNMENT", "啊这", "啊"), "speaker"),
    ("an unknown decision", rec("delete_line", "ASR_INSERTION"), "unknown_decision"),
    ("a line with a secret", rec("correct", "ASR_SUBSTITUTION", "密码: hunter2 白银之成", "密码: hunter2 白银之城"), "unsafe_text"),
]


@pytest.mark.parametrize("name, decision, reason", NEVER, ids=[n for n, _d, _r in NEVER])
def test_these_never_become_a_sample(path, name, decision, reason):
    decision = dict(decision, decision_id=uuid.uuid4().hex)
    out = learning.record(decision, item=item(text=decision["original_text"], span=None), context=ctx(), path=path)
    assert out == dict(sample_id=None, learned=False, reason=reason, reason_text=out["reason_text"], intent=out["intent"])
    assert out["reason_text"] and not path.exists()           # nothing was even created
    assert learning.stats(path=path)["samples"] == 0
    assert not learning.eligibility(decision)["eligible"] or reason in ("unsafe_text", "not_listen_check")


def test_the_examples_classify_as_the_contract_says():
    said = lambda a, b, **k: intent.classify_correction(a, b, **k)
    assert said("啊这", "啊", spoken=False)["intent"] == "ASR_INSERTION"
    asked = said("啊这", "啊")
    assert asked["ask"] and set(asked["choices"]) == {"ASR_INSERTION", "CREATIVE_EDIT"}
    tightened = said("我我我觉得", "我觉得")
    assert tightened["intent"] == "CREATIVE_EDIT" and tightened["ask"] and tightened["reason"] == "repeat"
    assert said("我我我觉得", "我觉得", spoken=True)["intent"] == "CREATIVE_EDIT"
    assert said("嗯这个好", "这个好")["intent"] == "CREATIVE_EDIT" and said("嗯这个好", "这个好")["reason"] == "filler"
    assert said("这个东西真的非常好笑", "笑死") == dict(intent="CREATIVE_EDIT", ask=False, choices=[], reason="rewrite")
    assert said("白银之成", "白银之城", terms=["白银之城"])["intent"] == "TERMINOLOGY"
    assert said("白银之成", "白银之城", term=True)["intent"] == "TERMINOLOGY"
    assert said("白银之成", "白银之城")["intent"] == "ASR_SUBSTITUTION"
    assert said("一百五十五", "155")["intent"] == "NUMBER_FORMAT" and said("我有155块", "我有一百五十五块")["intent"] == "NUMBER_FORMAT"
    assert said("一百五十五", "156")["intent"] != "NUMBER_FORMAT"
    assert said("你好，世界", "你好世界")["intent"] == "PUNCTUATION"
    assert said("我要杀了你", "我要鲨了你")["intent"] == "CREATIVE_EDIT"
    assert said("这个好笑", "这个离谱")["intent"] == "CREATIVE_EDIT" and said("这个好笑", "这个离谱")["ask"]
    assert said("今天天气好", "今天天气真好")["intent"] == "ASR_DELETION"
    assert said("啊这", "啊这")["intent"] == "UNKNOWN"
    assert intent.classify_move("move_next", "我和他去", "我和他", "吃饭", "去吃饭") == "WORD_BOUNDARY"
    assert intent.classify_move("move_prev", "去吃饭", "吃饭", "我和他", "我和他去") == "WORD_BOUNDARY"
    assert intent.classify_move("move_next", "我和他去", "我和他", "吃饭", "走吃饭") == ""
    # The pair that looks like a correction is still a tightening when the person says so, and is then not learned.
    assert not learning.eligibility(rec("editing_choice", "CREATIVE_EDIT", "我我我觉得", "我觉得"))["eligible"]
    assert not learning.eligibility(rec("correct", "CREATIVE_EDIT", "我我我觉得", "我觉得"))["eligible"]


# ---- one sample per place -------------------------------------------------------------------------

def test_a_hundred_confirmations_of_one_place_are_one_sample(path):
    first = learning.record(extra(), item=item(), context=ctx(), path=path)
    for _ in range(100):
        again = learning.record(extra(), item=item(), context=ctx(), path=path)
        assert again["sample_id"] == first["sample_id"] and again["change"] == "same"
    counts = learning.stats(path=path)
    assert counts["samples"] == 1 and counts["confirmed_errors"] == 1 and counts["version"] == 1
    assert rows(path)[0]["confirmations"] == 101


def test_the_same_error_recognised_a_hundred_times_is_one_sample(path):
    rng = random.Random(3)
    seen = set()
    for run in range(100):
        start = 26.7 + rng.uniform(-.07, .07)                 # every recognition clocks the word a little differently
        again = item(start=start, sound=dict(gain=rng.uniform(-9, -7), heard=.001))
        again["id"], again["cue_id"] = f"listen:extra_tail:run{run}-cue:{round(start * 1000)}:这", f"run{run}-cue"
        out = learning.record(extra(start=start), item=again, context=ctx(), path=path)
        seen.add(out["sample_id"])
    assert len(seen) == 1 and learning.stats(path=path)["samples"] == 1
    (row,) = rows(path)
    assert row["confirmations"] == 100 and row["cue"] == "c"
    other = learning.record(extra(), item=item(n=2), context=ctx(2), path=path)     # another recording is another sample
    assert other["sample_id"] not in seen and learning.stats(path=path)["samples"] == 2


def test_undo_and_deciding_again(path):
    first, place = extra(), (26.7, 26.9, "这")
    learning.record(first, item=item(), context=ctx(), path=path)
    assert learning.revoke(first["decision_id"], path=path)
    assert learning.stats(path=path)["samples"] == 0 and not learning.reader(ctx(), path=path).confirmed_extra(*place)
    assert not learning.revoke(first["decision_id"], path=path) and not learning.revoke("never-made", path=path)
    assert learning.restore(first["decision_id"], path=path)                         # redo
    assert learning.reader(ctx(), path=path).confirmed_extra(*place)
    second = keep()
    learning.record(second, item=item(), context=ctx(), path=path)                   # decided again: it was said after all
    reader = learning.reader(ctx(), path=path)
    assert reader.protects(*place) and not reader.confirmed_extra(*place)
    assert learning.stats(path=path)["samples"] == 1
    third = rec("unsure", "UNKNOWN", replacement=None)
    assert not learning.record(third, item=item(), context=ctx(), path=path)["learned"]
    assert not learning.reader(ctx(), path=path).protects(*place)                    # not sure any more: no protection
    assert learning.revoke(third["decision_id"], path=path)                          # Ctrl+Z
    assert learning.reader(ctx(), path=path).protects(*place)
    assert learning.revoke(second["decision_id"], path=path)
    assert learning.reader(ctx(), path=path).confirmed_extra(*place)
    assert learning.record(dict(first), item=item(), context=ctx(), path=path)["change"] == "same"


def unheard(here):
    return dict(here, media=dict(here["media"], verified=False))


def test_an_unheard_repeat_of_an_answer_leaves_the_heard_sample_in_force(path):
    heard, place = keep(), (26.7, 26.9, "这")
    first = learning.record(heard, item=item(), context=ctx(), path=path)
    again = keep()                                           # S once more on a row that was not played this time
    out = learning.record(again, item=unheard(item()), context=ctx(), path=path)
    assert not out["learned"] and out["reason"] == "nothing_to_learn" and out["kept_sample"] == first["sample_id"]
    assert learning.reader(ctx(), path=path).protects(*place) and learning.stats(path=path)["version"] == 1
    assert not learning.revoke(again["decision_id"], path=path)                      # its undo has nothing to take back
    assert learning.reader(ctx(), path=path).protects(*place)
    learning.configure(dict(enabled=False), path=path)
    assert learning.record(keep(), item=item(), context=ctx(), path=path)["kept_sample"] == first["sample_id"]
    learning.configure(dict(enabled=True), path=path)
    assert learning.reader(ctx(), path=path).protects(*place)
    # Another answer, or "not sure", still stops it, as before.
    other = extra()
    out = learning.record(other, item=unheard(item()), context=ctx(), path=path)
    assert not out["learned"] and "kept_sample" not in out and not learning.reader(ctx(), path=path).protects(*place)
    assert learning.revoke(other["decision_id"], path=path) and learning.reader(ctx(), path=path).protects(*place)
    learning.record(rec("unsure", "UNKNOWN", replacement=None), item=item(), context=ctx(), path=path)
    assert not learning.reader(ctx(), path=path).protects(*place)


def test_an_unheard_correction_leaves_only_the_same_writing_in_force(path):
    line = item(text="白银之成", span=None, start=60.)
    fix = lambda target: rec("correct", "ASR_SUBSTITUTION", "白银之成", target, start=60.)
    learning.record(fix("白银之城"), item=line, context=ctx(), path=path)
    assert learning.record(fix("白银之城"), item=unheard(line), context=ctx(), path=path)["kept_sample"]
    assert learning.stats(path=path)["samples"] == 1
    assert "kept_sample" not in learning.record(fix("白银之诚"), item=unheard(line), context=ctx(), path=path)
    assert learning.stats(path=path)["samples"] == 0


def test_a_sample_switched_off_stays_off_through_undo_and_redo(path):
    kept, place = keep(), (26.7, 26.9, "这")
    state = lambda: [(r["decision"], r["valid"], r["disabled"]) for r in rows(path, usable=False)]
    sample = learning.record(kept, item=item(), context=ctx(), path=path)["sample_id"]
    learning.disable_sample(sample, True, path=path)
    learning.revoke(kept["decision_id"], path=path)                                  # Ctrl+Z
    learning.record(dict(kept), item=item(), context=ctx(), path=path)               # Ctrl+Y sends the same decision again
    assert state() == [("keep_spoken", 1, 1)] and not learning.reader(ctx(), path=path).protects(*place)
    learning.revoke(kept["decision_id"], path=path)
    assert learning.restore(kept["decision_id"], path=path) and state() == [("keep_spoken", 1, 1)]
    # A new answer by ear counts; taking it back returns to the older one, which is still off.
    newer = extra()
    learning.record(newer, item=item(), context=ctx(), path=path)
    assert state() == [("confirm_extra", 1, 0)]
    learning.revoke(newer["decision_id"], path=path)
    assert state() == [("keep_spoken", 1, 1)]
    learning.record(dict(newer), item=item(), context=ctx(), path=path)
    assert state() == [("confirm_extra", 1, 0)]
    learning.disable_sample(sample, True, path=path)                                 # off with two answers behind it
    learning.revoke(newer["decision_id"], path=path)
    assert state() == [("keep_spoken", 1, 1)]
    # Only the person's own 「重新启用」 turns it on, and that holds through undo and redo too.
    learning.disable_sample(sample, False, path=path)
    learning.revoke(kept["decision_id"], path=path)
    learning.restore(kept["decision_id"], path=path)
    assert state() == [("keep_spoken", 1, 0)] and learning.reader(ctx(), path=path).protects(*place)


def test_an_editing_choice_after_a_confirmation_stops_the_sample_without_keeping_the_edit(path):
    learning.record(extra(), item=item(), context=ctx(), path=path)
    edit = rec("editing_choice", "CREATIVE_EDIT", "啊这", "绝了")
    assert not learning.record(edit, item=item(), context=ctx(), path=path)["learned"]
    assert learning.stats(path=path)["samples"] == 0
    raw = path.read_bytes() + Path(str(path) + "-wal").read_bytes() if Path(str(path) + "-wal").exists() else path.read_bytes()
    assert "绝了".encode() not in raw


def test_the_store_survives_reopening_and_a_second_process(path):
    learning.record(keep(), item=item(), context=ctx(), path=path)
    learning.shutdown()
    assert learning.reader(ctx(), path=path).protects(26.7, 26.9, "这")
    script = ("import json,sys;from twobyteasr.glossary import listen_learning as L\n"
              "a=json.loads(sys.argv[2]);out=L.record(a['record'],item=a['item'],context=a['context'],path=sys.argv[1])\n"
              "print(json.dumps([out['learned'],L.reader(a['first'],path=sys.argv[1]).protects(26.7,26.9,'这')]))")
    payload = json.dumps(dict(record=extra(), item=item(n=2), context=ctx(2), first=ctx()))
    done = subprocess.run([sys.executable, "-X", "utf8", "-c", script, str(path), payload], cwd=ROOT, capture_output=True,
                          text=True, timeout=120, env=dict(os.environ, PYTHONPATH=str(ROOT)))
    assert done.returncode == 0 and json.loads(done.stdout.strip().splitlines()[-1]) == [True, True], done.stderr[-2000:]
    # This process still holds its connection and an index from before: it sees the other process's sample.
    assert learning.stats(path=path)["samples"] == 2
    assert learning.reader(ctx(2), path=path).confirmed_extra(26.7, 26.9, "这")


def test_without_a_measurement_nothing_acoustic_is_invented(path):
    out = learning.record(extra(), item=item(measured=False), context=ctx(), path=path)
    assert out["learned"]
    (row,) = rows(path)
    assert row["features"] is None
    counts = learning.stats(path=path)
    assert counts["samples"] == 1 and counts["model_samples"] == 0
    assert intent.features_of(dict(kind="extra_tail", evidence=dict(primary=dict(model="m")))) is None
    assert intent.features_of(dict(evidence=dict(sound=dict(gain=None, heard="x")))) is None
    only = intent.features_of(dict(kind="extra_head", source_range=[1., 1.2], evidence=dict(
        second=dict(model="sensevoice", gain=-3.), words=[dict(text="a", start=.2, end=.6), dict(text="b", start=1.5, end=1.7)])))
    assert only == dict(second_gain=-3., duration=.2, pause_before=.4, pause_after=.3, position="head")
    shadow = learning.advise([item(measured=False)], ctx(), path=path)[item()["id"]]["shadow"]
    assert shadow["probability"] is None


# ---- contexts -------------------------------------------------------------------------------------

def test_a_raw_speaker_label_is_never_a_streamer(path):
    for label in ("S00", "speaker_1", "说话人 2", "spk-3"):
        learning.record(extra(start=10. + len(label)), item=item(start=10. + len(label)), context=ctx(streamer=label), path=path)
    assert {r["streamer"] for r in rows(path)} == {""}
    learning.record(extra(start=50.), item=item(start=50.), context=ctx(streamer="阿白"), path=path)
    assert "阿白" in {r["streamer"] for r in rows(path)}


def test_two_streamers_and_two_models_weigh_differently(path):
    word = dict(suffix="这", kind="final_word", context="啊", after="")
    for n in (1, 2, 3):
        learning.record(extra(), item=item(n=n), context=ctx(n, streamer="阿白"), path=path)
    seen = lambda **c: learning.reader(ctx(9, **c), path=path).history(word)["removed"]
    # Until the streamer switch is on, a name changes nothing.
    assert seen(streamer="阿白") == seen(streamer="小黑") == seen()
    learning.configure(dict(use_streamer=True), path=path)
    same, other, unknown = seen(streamer="阿白"), seen(streamer="小黑"), seen()
    assert same > unknown > other > 0 and round(other / same, 2) == .3 and round(unknown / same, 2) == .6
    assert learning.reader(ctx(9, streamer="阿白"), path=path).weight(word) == 3
    assert learning.reader(ctx(9, streamer="小黑"), path=path).weight(word) == 1
    assert learning.reader(ctx(9), path=path).weight(word) == 2
    model_other = seen(streamer="阿白", primary_model="mosi")
    version_other = seen(streamer="阿白", primary_version="2")
    game_other = seen(streamer="阿白", game="另一个游戏")
    assert round(model_other / same, 2) == .5 and round(version_other / same, 2) == .8 and round(game_other / same, 2) == .7
    assert seen(streamer="阿白", language="ja") == 0           # another language learns nothing from these
    sample = dict(language="zh", streamer="阿白", game="G", model="qwen-x", model_version="1")
    weigh = lambda c, **o: learning.scope_weight(sample, dict(language="zh", **c), dict(use_streamer=True, **o))
    assert weigh(dict(streamer="阿白", game="G", model="qwen-x", model_version="1")) == 1.
    assert weigh(dict(streamer="阿白", game="G", model="qwen-x", model_version="")) == .9
    assert weigh(dict(streamer="", game="", model="")) == round(.6 * .85 * .7, 4)


def test_recalibrating_halves_old_answers_and_a_rollback_takes_it_back(path):
    word = dict(suffix="这", kind="final_word", context="啊", after="")
    for n in (1, 2):
        learning.record(extra(), item=item(n=n), context=ctx(n), path=path)
    before = learning.reader(ctx(9), path=path).history(word)["removed"]
    version = learning.recalibrate(ctx(9), path=path)
    assert round(learning.reader(ctx(9), path=path).history(word)["removed"] / before, 2) == .5
    assert learning.reader(ctx(9, primary_model="mosi"), path=path).history(word)["removed"] == round(before * .5, 3)   # other model: untouched by it
    learning.record(extra(), item=item(n=3), context=ctx(3), path=path)              # a new answer counts in full
    assert learning.reader(ctx(9), path=path).history(word)["removed"] > before * .5 + .4
    learning.rollback(version - 1, path=path)
    assert learning.reader(ctx(9), path=path).history(word)["removed"] == before


def test_the_same_words_with_different_truth_take_no_side(path):
    # 啊这: really said in two recordings, made up in two others.
    for n, decision in ((1, keep()), (2, keep()), (3, extra()), (4, extra())):
        learning.record(decision, item=item(n=n), context=ctx(n), path=path)
    here = item(n=9)
    advice = learning.advise([here], ctx(9), path=path)[here["id"]]
    assert advice["rank_delta"] == 0. and not advice["protect"] and "conflict" in advice["codes"]
    assert len(advice["basis"]) == 3 and advice["known"] is None
    reader = learning.reader(ctx(9), path=path)
    word = dict(suffix="这", kind="final_word", context="啊", after="")
    assert reader.weight(word) == 0 and reader.review_only(word)        # a person decides: neither removed nor trusted
    assert not reader.protects(26.7, 26.9, "这") and not reader.confirmed_extra(26.7, 26.9, "这")
    # In the recordings themselves each place keeps its own answer.
    assert learning.reader(ctx(1), path=path).protects(26.7, 26.9, "这")
    assert learning.reader(ctx(3), path=path).confirmed_extra(26.7, 26.9, "这")
    assert (learning.stats(path=path)["confirmed_errors"], learning.stats(path=path)["confirmed_real"]) == (2, 2)
    # One more "made up" tips it, but only a little.
    learning.record(extra(), item=item(n=5), context=ctx(5), path=path)
    tipped = learning.advise([here], ctx(9), path=path)[here["id"]]
    assert 0 < tipped["rank_delta"] < .2


def test_similar_confirmed_words_move_the_order_and_a_kept_pattern_is_protected(path):
    for n in (1, 2, 3):
        learning.record(extra(), item=item(n=n), context=ctx(n), path=path)
        learning.record(keep(start=40.), item=item(n=n, text="好的吧", span=(2, 3), start=40.), context=ctx(n), path=path)
    same, other_word, same_sound, kept = (item(n=9), item(n=9, text="啊我", start=30.), item(n=9, text="啊着", start=33.),
                                          item(n=9, text="好的吧", span=(2, 3), start=44.))
    advice = learning.advise([same, other_word, same_sound, kept], ctx(9), path=path)
    assert advice[same["id"]]["rank_delta"] > advice[same_sound["id"]]["rank_delta"] > 0     # 着 only sounds like 这
    assert advice[other_word["id"]] == dict(rank_delta=0., protect=False, basis=[], shadow=advice[other_word["id"]]["shadow"],
                                            known=None, codes=[])
    assert advice[kept["id"]]["rank_delta"] < 0 and advice[kept["id"]]["protect"]             # the pattern, in another recording
    assert not advice[same["id"]]["protect"]
    reader = learning.reader(ctx(9), path=path)
    assert reader.review_only(dict(suffix="吧", kind="final_word", context="好的", after=""))
    assert not reader.protects(44., 44.2, "吧")               # listed for a person, not vetoed outright
    assert reader.weight(dict(suffix="这", kind="final_word", context="啊", after="")) >= 1
    assert reader.weight(dict(suffix="这", kind="final_word", context="啊", after="", start=1., end=1.2)) >= 1


# ---- off, clear, rollback, export -----------------------------------------------------------------

def test_with_the_feature_off_nothing_is_read_and_nothing_new_is_learned(path):
    kept, here = keep(), item()
    learning.record(kept, item=here, context=ctx(), path=path)
    for n in (2, 3):
        learning.record(extra(start=50.), item=item(n=n, start=50.), context=ctx(n), path=path)
    assert learning.reader(ctx(), path=path).protects(26.7, 26.9, "这")
    learning.configure(dict(enabled=False), path=path)
    assert not learning.enabled(path)
    reader = learning.reader(ctx(), path=path)
    assert not reader.active and not reader.protects(26.7, 26.9, "这") and reader.signature == ""
    assert reader.weight(dict(suffix="这", kind="final_word", context="啊", after="")) == 0
    assert not reader.review_only(dict(suffix="这", kind="final_word")) and reader.corrections("白银之成") == []
    assert learning.advise([here], ctx(), path=path) == {here["id"]: dict(rank_delta=0., protect=False, basis=[], shadow=None, known=None, codes=[])}
    out = learning.record(extra(start=70.), item=item(start=70.), context=ctx(), path=path)
    assert not out["learned"] and out["reason"] == "off" and learning.stats(path=path)["samples"] == 3
    learning.configure(dict(enabled=True), path=path)         # one switch, and it is all back
    assert learning.reader(ctx(), path=path).protects(26.7, 26.9, "这")


def test_clear_rollback_and_undoing_the_newest_learning(path):
    for n in (1, 2, 3):
        learning.record(extra(), item=item(n=n), context=ctx(n, streamer="阿白" if n < 3 else "小黑"), path=path)
    assert [v["action"] for v in learning.recent(path=path)] == ["add", "add", "add"]
    assert learning.undo_recent(path=path) == 4 and learning.stats(path=path)["samples"] == 2
    assert learning.rollback(1, path=path) == 5 and learning.stats(path=path)["samples"] == 1
    assert learning.rollback(3, path=path) == 6 and learning.stats(path=path)["samples"] == 3     # as it was before both
    assert learning.rollback(1, path=path) == 7 and learning.stats(path=path)["samples"] == 1
    for n in (2, 3):
        learning.record(extra(), item=item(n=n), context=ctx(n, streamer="阿白" if n < 3 else "小黑"), path=path)
    assert learning.clear(dict(streamer="小黑"), path=path) == 1 and learning.stats(path=path)["samples"] == 2
    sample = learning.samples(path=path)[0]["id"]
    assert learning.disable_sample(sample, path=path) and learning.stats(path=path)["samples"] == 1
    assert learning.delete_sample(sample, path=path) and len(learning.samples(path=path)) == 1
    assert learning.clear(path=path) == 1
    assert learning.stats(path=path)["samples"] == 0 and learning.samples(path=path) == []
    assert learning.undo_recent(path=path) is None            # a cleared store has nothing to bring back
    assert not learning.reader(ctx(1), path=path).active


def test_undoing_the_newest_learning_takes_back_answers_only(path):
    state = lambda: sorted((r["start_ms"], r["decision"], r["valid"], r["disabled"]) for r in rows(path, usable=False))
    a, b = keep(), extra(start=40.)
    learning.record(a, item=item(), context=ctx(), path=path)
    second = learning.record(b, item=item(start=40.), context=ctx(), path=path)["sample_id"]
    # Undone in the project: the button goes on to the answer before it and never brings this one back.
    learning.revoke(b["decision_id"], path=path)
    assert learning.undo_recent(path=path) and not rows(path)
    assert not learning.can_undo(path) and learning.undo_recent(path=path) is None and not rows(path)
    version = learning.stats(path=path)["version"]
    assert learning.undo_recent(path=path) is None and learning.stats(path=path)["version"] == version
    # Switched off: the button does not switch it on.
    learning.record(keep(), item=item(), context=ctx(), path=path)
    learning.record(extra(start=40.), item=item(start=40.), context=ctx(), path=path)
    learning.disable_sample(second, True, path=path)
    assert learning.undo_recent(path=path) and state() == [(26700, "keep_spoken", 1, 0), (40000, "confirm_extra", 0, 1)]
    # Deleted: the button does not say it undid that.
    learning.delete_sample(second, path=path)
    first = rows(path)[0]["id"]
    learning.delete_sample(first, path=path)
    assert not learning.can_undo(path) and learning.undo_recent(path=path) is None


def test_undoing_the_newest_learning_returns_to_the_answer_before_it(path):
    a, b, place = keep(), extra(), (26.7, 26.9, "这")
    learning.record(a, item=item(), context=ctx(), path=path)
    learning.record(extra(start=40.), item=item(start=40.), context=ctx(), path=path)
    learning.record(b, item=item(), context=ctx(), path=path)
    for _ in range(3):                                       # the same answer again belongs to the step that first gave it
        learning.record(extra(), item=item(), context=ctx(), path=path)
    assert learning.reader(ctx(), path=path).confirmed_extra(*place)
    assert learning.undo_recent(path=path) and learning.reader(ctx(), path=path).protects(*place)
    assert learning.undo_recent(path=path) and learning.stats(path=path)["samples"] == 1      # the word at 40 s
    learning.record(rec("unsure", "UNKNOWN", replacement=None), item=item(), context=ctx(), path=path)
    assert not learning.can_undo(path)                       # what counts no more is no learning to take back
    learning.record(keep(start=80.), item=item(start=80.), context=ctx(), path=path)
    for _ in range(2):                                       # one answer given twice and switched off both times
        sample = learning.record(keep(start=70.), item=item(start=70.), context=ctx(), path=path)["sample_id"]
        learning.disable_sample(sample, True, path=path)
    assert learning.undo_recent(path=path)                   # said to be undone: the list shows it
    assert {(r["start_ms"], r["valid"]) for r in rows(path, usable=False)} >= {(70000, 0), (80000, 1)}


def test_export_then_import_gives_the_same_answers(path, tmp_path):
    learning.record(keep(), item=item(), context=ctx(), path=path)
    learning.record(rec("correct", "ASR_SUBSTITUTION", "白银之成", "白银之城", start=60.), item=item(text="白银之成", span=None, start=60.),
                    context=ctx(), path=path)
    file, other = tmp_path / "out.jsonl", tmp_path / "other.sqlite3"
    assert learning.export(file, path=path) == 2
    assert ident(1)["sha256"] not in file.read_text("utf-8") and "v1.mp4" not in file.read_text("utf-8")
    result = learning.import_(file, path=other)
    assert (result["added"], result["skipped"]) == (2, 0)
    assert learning.reader(ctx(), path=other).protects(26.7, 26.9, "这")
    assert learning.reader(ctx(), path=other).corrections("这是白银之成的故事")[0]["replacement"] == "银之城"
    assert {r["origin"] for r in rows(other)} == {"import"}
    assert learning.stats(path=other)["confirmed_real"] == learning.stats(path=path)["confirmed_real"] == 1
    # A line no decision could have made is not let in through the file.
    lines = file.read_text("utf-8").splitlines()
    bad = json.loads(lines[1])
    forged = [dict(bad, intent="CREATIVE_EDIT"), dict(bad, decision="keep_spoken", intent="ASR_INSERTION"),
              dict(bad, origin="synthetic", start_ms=99000, end_ms=99200)]
    file.write_text("\n".join([lines[0]] + [json.dumps(x, ensure_ascii=False) for x in forged]) + "\n", "utf-8")
    third = tmp_path / "third.sqlite3"
    assert learning.import_(file, path=third)["added"] == 0 and learning.stats(path=third)["samples"] == 0
    with pytest.raises(FileNotFoundError):
        learning.export(tmp_path / "none.jsonl", path=tmp_path / "absent.sqlite3")


def handed(path, tmp_path, **changes):
    """A file with the one sample of a store, as somebody else might send it."""
    file = tmp_path / f"{uuid.uuid4().hex}.jsonl"
    learning.export(file, path=path)
    head, line = file.read_text("utf-8").splitlines()
    file.write_text(head + "\n" + json.dumps(dict(json.loads(line), **changes), ensure_ascii=False) + "\n", "utf-8")
    return file


def test_an_imported_answer_never_replaces_the_persons_own(path, tmp_path):
    own, place = keep(), (26.7, 26.9, "这")
    sample = learning.record(own, item=item(), context=ctx(), path=path)["sample_id"]
    said = lambda: [(r["decision"], r["origin"], r["valid"], r["disabled"]) for r in rows(path, usable=False)]
    file = handed(path, tmp_path, decision="confirm_extra", intent="ASR_INSERTION", corrected="啊", updated=int(time.time()) + 60)
    result = learning.import_(file, path=path)
    assert (result["added"], result["replaced"], result["skipped"], result["kept_own"]) == (0, 0, 0, 1)
    assert said() == [("keep_spoken", "user", 1, 0)] and learning.reader(ctx(), path=path).protects(*place)
    learning.disable_sample(sample, True, path=path)         # switched off here is an answer too
    assert learning.import_(file, path=path)["kept_own"] == 1 and said() == [("keep_spoken", "user", 1, 1)]
    learning.disable_sample(sample, False, path=path)
    unsure = rec("unsure", "UNKNOWN", replacement=None)
    learning.record(unsure, item=item(), context=ctx(), path=path)
    assert learning.import_(file, path=path)["kept_own"] == 1 and not rows(path)
    # Taken back here: the file may fill the place, and the redo of the own answer still wins.
    learning.revoke(unsure["decision_id"], path=path), learning.revoke(own["decision_id"], path=path)
    assert learning.import_(file, path=path)["replaced"] == 1 and said() == [("confirm_extra", "import", 1, 0)]
    with Store(path) as store:
        assert [r[0] for r in store.db.execute("SELECT made_by FROM decisions ORDER BY seq")] == ["user", "user", "import"]
    learning.restore(own["decision_id"], path=path)
    assert said() == [("keep_spoken", "user", 1, 0)]
    learning.revoke(own["decision_id"], path=path)
    assert said() == [("confirm_extra", "import", 1, 0)]
    assert learning.undo_recent(path=path) and not rows(path)                        # the import goes, the undone answer stays undone


def test_an_import_is_taken_back_as_a_whole_and_leaves_the_own_answers(path, tmp_path):
    other = tmp_path / "other.sqlite3"
    for start in (26.7, 40., 60.):
        learning.record(extra(start=start), item=item(start=start), context=ctx(), path=other)
    file = tmp_path / "three.jsonl"
    learning.export(file, path=other)
    learning.record(keep(), item=item(), context=ctx(), path=path)
    result = learning.import_(file, path=path)
    assert (result["added"], result["kept_own"]) == (2, 1)
    learning.disable_sample([r["id"] for r in rows(path) if r["start_ms"] == 40000][0], True, path=path)
    head, *lines = file.read_text("utf-8").splitlines()
    later = tmp_path / "later.jsonl"                         # a newer file does not switch it on again
    later.write_text("\n".join([head, *(json.dumps(dict(json.loads(x), updated=int(time.time()) + 60)) for x in lines
                                         if json.loads(x)["start_ms"] == 40000)]) + "\n", "utf-8")
    assert learning.import_(later, path=path)["kept_own"] == 1 and len(rows(path)) == 2
    # Two files at one place, switched off: taking the newer file back does not switch the older one on.
    two, moment = tmp_path / "two.sqlite3", int(time.time())
    head, *lines = file.read_text("utf-8").splitlines()
    for updated in (moment - 60, moment + 60):
        later.write_text(head + "\n" + json.dumps(dict(json.loads(lines[0]), updated=updated)) + "\n", "utf-8")
        assert sum(learning.import_(later, path=two)[k] for k in ("added", "replaced")) == 1
    learning.disable_sample(rows(two)[0]["id"], True, path=two)
    learning.undo_recent(path=two)
    assert rows(two) == []
    mine = learning.record(extra(start=60.), item=item(start=60.), context=ctx(), path=path)       # heard here as well: now their own
    assert mine["change"] == "replaced" and learning.undo_recent(path=path)          # first the own answer ...
    assert [(r["start_ms"], r["origin"]) for r in rows(path)] == [(60000, "import"), (26700, "user")]
    assert learning.undo_recent(path=path)                                           # ... then the whole file
    left = {(r["start_ms"], r["decision"], r["origin"]) for r in rows(path)}
    assert left == {(26700, "keep_spoken", "user")}
    assert not [r for r in rows(path, usable=False) if r["origin"] == "import"]
    # Importing a file again is asking for it again, also after a deletion.
    assert learning.import_(file, path=path)["added"] >= 1


def test_an_export_leaves_out_what_was_taken_back_and_says_what_is_switched_off(path, tmp_path):
    a, b = keep(), extra(start=50.)
    sample = learning.record(a, item=item(), context=ctx(), path=path)["sample_id"]
    learning.record(b, item=item(start=50.), context=ctx(), path=path)
    learning.revoke(b["decision_id"], path=path)
    learning.disable_sample(sample, True, path=path)
    file, other = tmp_path / "out.jsonl", tmp_path / "other.sqlite3"
    assert learning.export(file, path=path) == 1
    (line,) = file.read_text("utf-8").splitlines()[1:]
    assert json.loads(line)["decision"] == "keep_spoken" and json.loads(line)["disabled"] == 1
    assert learning.import_(file, path=other)["added"] == 1 and rows(other) == [] and len(rows(other, usable=False)) == 1
    taken_back = handed(path, tmp_path, valid=0)             # a file of an earlier version may still hold such a line
    assert learning.import_(taken_back, path=tmp_path / "third.sqlite3")["skipped"] == 1


@pytest.mark.parametrize("bad", [
    dict(confirmations="many"), dict(confirmations=0), dict(confirmations=2 ** 70), dict(updated="zzz"), dict(updated=-5),
    dict(updated=int(time.time() * 1000)), dict(created=1.5), dict(polarity=7), dict(polarity="1"), dict(reliability="high"),
    dict(reliability=float("nan")), dict(start_ms=26700.5), dict(start_ms=30000), dict(end_ms=-1), dict(stream=-1), dict(stream=True),
    dict(disabled="no"), dict(valid=2), dict(features="not a dict"), dict(features=[1, 2]), dict(features=dict(gain=float("inf"))),
    dict(features=dict(gain=None)), dict(others="x"), dict(scope=[1]), dict(kind=["a"]), dict(model=dict(a=1)), dict(cue="c" * 300)],
    ids=lambda bad: "-".join(f"{k}={str(v)[:12]}" for k, v in bad.items()))
def test_an_imported_line_with_a_value_no_store_writes_is_skipped(path, tmp_path, bad):
    learning.record(keep(), item=item(), context=ctx(), path=path)
    other = tmp_path / "other.sqlite3"
    assert learning.import_(handed(path, tmp_path), path=tmp_path / "good.sqlite3")["added"] == 1
    result = learning.import_(handed(path, tmp_path, **bad), path=other)
    assert (result["added"], result["replaced"], result["skipped"]) == (0, 0, 1) and rows(other, usable=False) == []
    assert learning.record(keep(), item=item(), context=ctx(), path=other)["learned"]        # the place can still be learned


def test_imported_answers_do_not_feed_the_shadow_model(path, tmp_path):
    practice, file = tmp_path / "practice.sqlite3", tmp_path / "practice.jsonl"
    learning.seed_synthetic(practice, list(made_up(60, 3)))
    learning.export(file, path=practice)
    head, *lines = file.read_text("utf-8").splitlines()
    file.write_text("\n".join([head, *(json.dumps(dict(json.loads(x), origin="user")) for x in lines)]) + "\n", "utf-8")
    learning.record(extra(), item=item(), context=ctx(), path=path)
    assert learning.import_(file, path=path)["added"] == 60 and learning.stats(path=path)["samples"] == 61
    assert learning.model_report(path)["samples"] == 1 and learning.model_report(path)["state"] == "not_enough_data"
    assert learning.stats(path=path)["model_samples"] == 1 and learning.compare_models(path)["samples"] == 1


def test_clearing_and_deleting_leave_no_text_in_the_files(path):
    word = "灯塔水母不会老去"

    def holds():
        return [suffix for suffix in ("", "-wal") if Path(str(path) + suffix).exists()
                and word.encode() in Path(str(path) + suffix).read_bytes()]
    line = dict(original=word + "这")
    for remove in (lambda sample: learning.delete_sample(sample, path=path), lambda _: learning.clear(path=path),
                   lambda _: learning.clear(dict(project="p1"), path=path)):
        sample = learning.record(keep(**line), item=item(text=word + "这", span=(8, 9)), context=ctx(), path=path)["sample_id"]
        assert holds()
        assert remove(sample) and holds() == []              # the program still has the file open


# ---- suggestions ----------------------------------------------------------------------------------

def test_confirmed_writings_come_back_as_suggestions_and_are_never_applied(path):
    fix = lambda n, target="白银之城", stated="TERMINOLOGY": learning.record(
        rec("correct", stated, "去白银之成看看", f"去{target}看看", start=60.), item=item(n=n, text="去白银之成看看", span=None, start=60.),
        context=dict(ctx(n), offer_terms=False), path=path)
    fix(1)
    reader = learning.reader(ctx(9), path=path)
    (found,) = reader.corrections("今天去白银之成玩")
    assert found["span"] == [4, 7] and found["replacement"] == "银之城" and found["intent"] == "TERMINOLOGY"
    assert found["recordings"] == 1 and found["auto"] is False and found["basis"]
    assert reader.corrections("白银之成和白银之成") == [] and reader.corrections("别的话") == []     # twice: not a unique place
    assert learning.reader(ctx(9, language="ja"), path=path).corrections("今天去白银之成玩") == []
    fix(2), fix(3)
    assert learning.reader(ctx(9), path=path).corrections("今天去白银之成玩")[0]["recordings"] == 3
    learning.configure(dict(auto_apply=True), path=path)
    assert learning.reader(ctx(9), path=path).corrections("今天去白银之成玩")[0]["auto"] is False      # 只给建议 still on
    learning.configure(dict(suggestions_only=False), path=path)
    # Three recordings and both switches set by the person: marked for a caller that applies. Nothing here applies it.
    assert learning.reader(ctx(9), path=path).corrections("今天去白银之成玩")[0]["auto"] is True
    learning.configure(dict(use_streamer=True), path=path)
    other = learning.reader(ctx(9, streamer="小黑"), path=path).corrections("今天去白银之成玩")[0]
    assert other["auto"] is False and other["weight"] == 1.8       # confirmed for nobody in particular: not sure enough for her
    fix(4, target="白银之诚", stated="ASR_SUBSTITUTION")       # the same writing corrected another way: no side
    assert learning.reader(ctx(9), path=path).corrections("今天去白银之成玩") == []


def test_a_confirmed_term_is_offered_to_the_glossary_review_list_and_taken_back_on_undo(path):
    from twobyteasr.glossary.glossary_learning import GlossaryLearningStore

    def evidence():                       # the review list of this test run's own data folder
        return {(c["original_term"], c["corrected_term"]): set(c["evidences"])
                for c in GlossaryLearningStore().load()["candidates"] if c.get("evidences")}
    before = evidence()
    term = rec("correct", "TERMINOLOGY", "打个异色血买", "打个异色血脉", start=60.)
    learning.record(term, item=item(text="打个异色血买", span=None, start=60.), context=ctx(), path=path)
    token = "listen-" + term["decision_id"][:24]
    assert evidence()[("血买", "血脉")] - before.get(("血买", "血脉"), set()) == {token}
    learning.record(dict(term), item=item(text="打个异色血买", span=None, start=60.), context=ctx(), path=path)   # sent twice
    assert evidence()[("血买", "血脉")] - before.get(("血买", "血脉"), set()) == {token}
    assert learning.revoke(term["decision_id"], path=path)
    assert evidence() == before
    quiet = rec("correct", "ASR_SUBSTITUTION", "打个异色血买", "打个异色血脉", start=60.)
    learning.record(quiet, item=item(text="打个异色血买", span=None, start=60.), context=ctx(), path=path)
    assert evidence() == before                                # only a term goes to the glossary's list
    silent = rec("correct", "TERMINOLOGY", "打个异色血买", "打个异色血脉", start=90.)
    learning.record(silent, item=item(text="打个异色血买", span=None, start=90.), context=dict(ctx(), offer_terms=False), path=path)
    assert evidence() == before                                # the caller already sent this edit itself


# ---- settings and sound ---------------------------------------------------------------------------

def test_settings_have_the_stated_defaults_and_refuse_nonsense(path):
    assert learning.settings(path) == learning.DEFAULTS and not path.exists()
    assert learning.DEFAULTS == dict(enabled=True, explicit_only=True, recommend_from_edits=False, use_streamer=False,
                                     auto_apply=False, suggestions_only=True, keep_audio=False, auto_advance=True,
                                     auto_play=True, loop=False, repeat_pause=.6, pad_before=.8, pad_after=.6, rate=1.,
                                     prefer_vocals=False, shadow_mode=True)
    changed = learning.configure(dict(rate=.75, pad_before=1.2, loop=True), path=path)
    assert (changed["rate"], changed["pad_before"], changed["loop"]) == (.75, 1.2, True)
    learning.shutdown()
    assert learning.settings(path)["rate"] == .75
    for bad in (dict(rate=.9), dict(enabled="yes"), dict(pad_after=-1), dict(pad_after=9), dict(unknown=True), dict(loop=1)):
        with pytest.raises(ValueError):
            learning.configure(bad, path=path)
    assert learning.settings(path) == changed
    assert learning.recommend("白银之成", "白银之城", path=path) is None
    learning.configure(dict(recommend_from_edits=True), path=path)
    assert learning.recommend("白银之成", "白银之城", path=path)["intent"] == "ASR_SUBSTITUTION"
    assert learning.recommend("这个东西真的非常好笑", "笑死", path=path) is None
    assert learning.stats(path=path)["samples"] == 0           # a recommendation is an offer, not a sample
    learning.configure(dict(explicit_only=False), path=path)
    accepted = dict(rec("correct", "ASR_SUBSTITUTION", "白银之成", "白银之城"), source="recommended")
    assert learning.record(accepted, item=item(text="白银之成", span=None), context=ctx(), path=path)["learned"]


def test_short_sound_is_kept_only_when_asked_and_removed_when_switched_off(path):
    sample = learning.record(extra(), item=item(), context=ctx(), path=path)["sample_id"]
    assert not learning.attach_audio(sample, b"\0" * 3200, seconds=.1, path=path)     # off by default
    assert learning.stats(path=path)["audio"] == dict(clips=0, bytes=0)
    learning.configure(dict(keep_audio=True), path=path)
    assert learning.attach_audio(sample, b"\0" * 3200, seconds=.1, path=path)
    assert not learning.attach_audio(sample, b"\0" * (256 * 1024 + 1), path=path)
    assert learning.stats(path=path)["audio"] == dict(clips=1, bytes=3200)
    learning.configure(dict(keep_audio=False), path=path)
    assert learning.stats(path=path)["audio"] == dict(clips=0, bytes=0)
    assert rows(path)[0]["media"] and rows(path)[0]["start_ms"] == 26700              # the reference to the source stays


# ---- the shadow model -----------------------------------------------------------------------------

def made_up(count, media, seed=5):
    """Clearly made-up measured answers for function tests: invented words are quiet, spoken ones are heard."""
    rng = random.Random(seed)
    for i in range(count):
        invented = i % 5 < 2
        yield dict(intent="ASR_INSERTION" if invented else "ASR_CORRECT_KEEP", media=f"{i % media:064d}", project=f"p{i % media}",
                   start_ms=1000 + i * 700, end_ms=1200 + i * 700, suspect="这我他不就"[i // 5 % 5], position="tail", kind="extra_tail",
                   item=f"listen:extra_tail:c:{i}", model="qwen-x", model_version="1",
                   features=dict(gain=rng.gauss(-7 if invented else 1, 3), heard=rng.random() * (.02 if invented else .6),
                                 near=rng.random() * (.1 if invented else .7), voiced=rng.random() * (.15 if invented else .4),
                                 position="tail", primary_model="qwen-x"))


def test_below_the_minimum_the_shadow_model_says_so_and_does_nothing(tmp_path, path):
    practice = tmp_path / "practice.sqlite3"
    learning.seed_synthetic(practice, list(made_up(39, 3)))
    here = item(n=77)
    advice = learning.advise([here], ctx(77), path=practice)[here["id"]]
    assert advice["shadow"]["state"] == "not_enough_data" and advice["shadow"]["probability"] is None
    assert advice["shadow"]["need_samples"] == 40 and advice["shadow"]["need_media"] == 2 and advice["shadow"]["synthetic"]
    assert not any(code.startswith("shadow") for code in advice["codes"]) and learning.shadow_log(path=practice) == []
    one_recording = tmp_path / "one.sqlite3"
    learning.seed_synthetic(one_recording, list(made_up(200, 1)))                     # plenty, but one recording only
    assert learning.model_report(one_recording)["state"] == "not_enough_data"
    assert learning.compare_models(one_recording)["state"] == "not_enough_data"
    one_side = tmp_path / "one-side.sqlite3"
    learning.seed_synthetic(one_side, [r for r in made_up(400, 4) if r["intent"] == "ASR_CORRECT_KEEP"])
    assert learning.model_report(one_side)["state"] == "not_enough_data"


def test_the_shadow_model_only_orders_and_is_logged_with_the_item(tmp_path):
    practice = tmp_path / "practice.sqlite3"
    assert learning.seed_synthetic(practice, list(made_up(300, 6))) == 300
    report = learning.model_report(practice)
    assert report["state"] == "ready" and report["synthetic"] and report["media"] == 6 and report["samples"] == 300
    held = report["validation"]
    assert held["folds"] == 5 and held["tested"] == 300 and held["logistic"]["brier"] < held["prior"]["brier"]
    quiet = item(n=77, text="好的这", span=(2, 3), start=3., sound=dict(gain=-9., heard=.001, near=.01), vad=dict(voiced=.02))
    heard = item(n=77, text="好的我", span=(2, 3), start=8., sound=dict(gain=2., heard=.5, near=.6), vad=dict(voiced=.35))
    advice = learning.advise([quiet, heard], ctx(77), path=practice)
    low, high = advice[heard["id"]]["shadow"]["probability"], advice[quiet["id"]]["shadow"]["probability"]
    assert high > .8 > .2 > low
    assert advice[quiet["id"]]["shadow"]["verdict"] == "likely_extra" and advice[quiet["id"]]["shadow"]["synthetic"]
    assert advice[quiet["id"]]["rank_delta"] > advice[heard["id"]]["rank_delta"]
    assert not advice[quiet["id"]]["protect"] and not advice[heard["id"]]["protect"] and advice[quiet["id"]]["known"] is None
    log = {r["item"]: r for r in learning.shadow_log(path=practice)}
    assert log[quiet["id"]]["probability"] == high and log[quiet["id"]]["outcome"] is None
    learning.advise([quiet, heard], ctx(77), path=practice)
    assert len(learning.shadow_log(path=practice)) == 2       # once per item and fit
    # The reader recognition uses has no model in it at all.
    reader = learning.reader(ctx(77), path=practice)
    assert not reader.protects(3., 3.2, "这") and not hasattr(reader, "predict")
    assert learning.stats(path=practice)["synthetic"] and learning.stats(path=practice)["shadow"]["evidence"] == "none"


def test_the_shadow_model_lets_go_of_answers_that_no_longer_count(path, tmp_path):
    def report(expected):
        found = learning.model_report(path)
        assert found["samples"] == expected
        return found
    made = [(extra if r["intent"] == "ASR_INSERTION" else keep, 1 + i % 3, i) for i, r in enumerate(made_up(60, 3))]
    decisions = []
    for make, n, i in made:                                  # made up by this test, in its own store
        decision, start = make(start=10. + i), 10. + i
        learning.record(decision, item=item(n=n, start=start), context=ctx(n), path=path)
        decisions.append(decision)
    here, before = item(n=77), report(60)
    learning.disable_sample(rows(path)[0]["id"], True, path=path)
    assert learning.stats(path=path)["shadow"]["state"] == before["state"]           # the page does not fall back to "no data"
    learning.advise([here], ctx(77), path=path)
    assert report(59)["version"] > before["version"]
    learning.revoke(decisions[3]["decision_id"], path=path)
    after = report(58)
    make, n, i = made[5]                                     # an invented word is now heard: same count, another label
    flipped = keep(start=10. + i) if make is extra else extra(start=10. + i)
    learning.record(flipped, item=item(n=n, start=10. + i), context=ctx(n), path=path)
    assert abs(report(58)["invented"] - after["invented"]) == 1
    learning.record(extra(start=200.), item=item(n=1, start=200.), context=ctx(1), path=path)
    assert learning.model_report(path)["samples"] == 58      # one more answer alone is no reason to fit again


def test_validation_holds_out_whole_recordings_and_compares_honestly():
    groups = ["a"] * 30 + ["b"] * 20 + ["c"] * 10 + [""] * 5 + ["d"] * 7 + ["e"] * 3 + ["f"] * 2 + ["g"]
    parts = model.folds(groups)
    assert len(parts) == 5
    tested = []
    for train, test in parts:
        assert not {groups[i] for i in train} & {groups[i] for i in test}             # no recording on both sides
        tested += test
    assert sorted(tested) == [i for i, g in enumerate(groups) if g]                   # each known recording tested once
    rows_ = [dict(r, sound=r["suspect"]) for r in made_up(300, 6)]
    report = model.compare(rows_)
    assert report["state"] == "compared" and report["tested"] == 300
    assert report["logistic"]["brier"] < report["pattern"]["brier"] and report["logistic"]["auc"] > .9
    assert report["boosting"]["available"] is False or "brier" in report["boosting"]
    # Numbers that say nothing: the regression must not look better than the plain share, and is then not used.
    rng = random.Random(1)
    noise = [dict(r, features=dict(gain=rng.gauss(0, 3), heard=rng.random(), position="tail")) for r in rows_]
    fitted = model.fit(noise)
    assert fitted["state"] == "not_better" and model.predict(fitted, dict(gain=-9.)) is None
    assert model.predict(model.fit(rows_), dict(position="tail")) is None             # nothing measured: no number


def test_synthetic_practice_data_cannot_reach_real_samples(tmp_path, path):
    learning.record(extra(), item=item(), context=ctx(), path=path)
    with pytest.raises(ValueError):
        learning.seed_synthetic(path, list(made_up(5, 2)))    # a store with real samples
    with pytest.raises(ValueError):
        learning.seed_synthetic(path_for_samples(), list(made_up(5, 2)))              # the person's own store
    practice, file = tmp_path / "practice.sqlite3", tmp_path / "practice.jsonl"
    learning.seed_synthetic(practice, list(made_up(50, 2)))
    assert learning.export(file, path=practice) == 50
    assert learning.import_(file, path=path)["added"] == 0 and learning.stats(path=path)["samples"] == 1
    assert not learning.stats(path=path)["synthetic"]


def test_a_later_decision_is_kept_beside_what_the_shadow_model_had_said(tmp_path):
    practice = tmp_path / "practice.sqlite3"
    learning.seed_synthetic(practice, list(made_up(300, 6)))
    quiet = item(n=77, text="好的这", span=(2, 3), start=3., sound=dict(gain=-9., heard=.001, near=.01), vad=dict(voiced=.02))
    learning.advise([quiet], ctx(77), path=practice)
    with Store(practice) as store:
        fields = dict(place=store.shadow()[0]["place"], decision="confirm_extra", intent="ASR_INSERTION", polarity=1,
                      media="x", start_ms=3000, end_ms=3200, suspect="这", sound="zhe", language="zh", origin="synthetic")
        store.put(fields, dict(id="later", decision="confirm_extra", intent="ASR_INSERTION", made_by="synthetic"))
    learning.shutdown()
    assert learning.shadow_log(path=practice)[0]["outcome"] == "extra"
    ledger = learning.stats(path=practice)["shadow"]
    assert (ledger["predicted"], ledger["answered"], ledger["agreed"]) == (1, 1, 1) and ledger["evidence"] == "none"


# ---- recognition's side ---------------------------------------------------------------------------

def runtime(n, **more):
    return NS(task_language="zh", requested_language="zh", speech_coverage={}, recognition_purpose="final", job_id=f"task-{n}",
              asr_settings_snapshot=dict(models=dict(primary_asr_backend="api", qwen_asr_api_model="qwen-x")),
              media_identity=ident(n), **more)


@pytest.fixture
def own_store():
    """The store where the program itself looks, inside this test run's private data root."""
    target = path_for_samples()
    real = os.path.normcase(os.path.expandvars(r"%USERPROFILE%\AppData\Local\2ByteASR"))
    assert os.environ.get("TWOBYTEASR_TEST_ROOT") and not os.path.normcase(str(target)).startswith(real)
    assert Path(os.environ["TWOBYTEASR_TEST_ROOT"]).resolve() in target.resolve().parents

    def wipe():
        learning.shutdown()
        for suffix in ("", "-wal", "-shm"):
            Path(str(target) + suffix).unlink(missing_ok=True)
    wipe()
    yield target
    wipe()


def test_recognition_gets_memory_and_samples_behind_one_face(own_store):
    from twobyteasr.glossary import adaptive_acoustics
    assert learning.for_recording(runtime(1)) is None          # nothing learned anywhere: exactly as before
    assert adaptive_acoustics.for_recording(runtime(1)) is None
    api = dict(ctx(), primary_model="qwen-x")
    learning.record(keep(), item=item(), context=api)
    for n in (2, 3, 4):
        learning.record(extra(start=50.), item=item(n=n, text="协议我", span=(2, 3), start=50.), context=ctx(n))
    known = learning.for_recording(runtime(1))
    assert known.readable and known.plan.valid()
    assert known.protects_word(26.7, 26.9, "这") and not known.protects_word(26.7, 26.9, "我")
    assert known.protect(dict(kind="unsupported_tail", start=26.7, end=26.9, suffix="这"), None)
    assert not known.protect(dict(kind="unsupported_tail", start=80., end=80.2, suffix="这"), None)
    assert known.priority(dict(text="啊这")) == 0
    assert known.word_history("我") == dict(removed=2, restored=0) and known.word_history("这")["removed"] == 0
    assert known.weight(dict(suffix="我", kind="final_word", context="协议", after="", start=9., end=9.2)) == 2
    assert learning.for_recording(runtime(1, shard_id="s1")) is None
    assert learning.for_recording(runtime(5)).protects_word(26.7, 26.9, "这") is False          # another recording
    learning.configure(dict(enabled=False))
    assert not known.plan.valid()                              # switched off while a task runs: the task lets go of it
    assert learning.for_recording(runtime(1)) is None          # and the next one gets exactly what it got before


def test_a_store_that_cannot_be_read_keeps_every_word(own_store):
    own_store.parent.mkdir(parents=True, exist_ok=True)
    own_store.write_bytes(b"this is not a database" * 50)
    known = learning.for_recording(runtime(1))
    assert not known.readable and known.protects_word(1., 1.2, "这") and known.word_history("这") == dict(removed=0, restored=0)
    out = learning.record(extra(), item=item(), context=ctx())
    assert not out["learned"] and out["reason"] == "unreadable"
    assert learning.stats()["readable"] is False and learning.settings() == learning.DEFAULTS
    assert learning.advise([item()], ctx())[item()["id"]]["rank_delta"] == 0.


@pytest.mark.parametrize("damage", ["UPDATE samples SET features='{bad'", "UPDATE meta SET value='{' WHERE key='version'",
                                    "INSERT OR REPLACE INTO meta VALUES('settings','{')",
                                    "INSERT OR REPLACE INTO meta VALUES('baselines','[1]')",
                                    "UPDATE samples SET start_ms='soon'"])
def test_a_damaged_value_in_the_store_keeps_every_word(own_store, damage):
    learning.record(keep(), item=item(), context=ctx())
    learning.shutdown()
    with Store(own_store) as store:
        store.db.execute(damage)
    known = learning.for_recording(runtime(1))
    assert not known.readable and known.protects_word(1., 1.2, "我") and known.review_only(dict(suffix="我", kind="final_word"))
    assert known.plan.valid() and learning.advise([item()], ctx())[item()["id"]]["rank_delta"] == 0.
    learning.settings(), learning.stats(), learning.can_undo()                       # the page can still ask all of these


def test_the_signature_changes_only_when_recognition_could_change(path):
    assert learning.signature(ctx(), path=path) == ""
    learning.record(keep(), item=item(), context=ctx(), path=path)
    first = learning.signature(ctx(), path=path)
    assert first and learning.signature(ctx(), path=path) == first
    learning.record(extra(start=50.), item=item(start=50.), context=ctx(), path=path)
    assert learning.signature(ctx(), path=path) != first
    learning.configure(dict(enabled=False), path=path)
    assert learning.signature(ctx(), path=path) == ""


# ---- size and speed -------------------------------------------------------------------------------

def test_five_thousand_samples_stay_fast(tmp_path, path):
    rng = random.Random(7)
    words = "这我他不就那你啊了的是在有也都还很吧呢吗"
    taken, items = [], []
    for i in range(5000):
        n, word, invented = i % 25, words[i % len(words)], rng.random() < .4
        start = 10 + (i // 25) * 3.7
        here = item(n=n, text="今天我们来看看" + word, span=(7, 8), start=start,
                    sound=dict(gain=rng.gauss(-8 if invented else 1, 3), heard=rng.random() * (.01 if invented else .6)))
        here["id"] = f"listen:extra_tail:c{i}:{round(start * 1000)}:{word}"
        decision = extra(original=here["text"], replacement=here["text"][:-1], start=start) if invented else keep(original=here["text"], start=start)
        began = time.perf_counter()
        assert learning.record(decision, item=here, context=ctx(n), path=path)["learned"]
        taken.append(time.perf_counter() - began)
        items.append(here)
    taken.sort()
    began = time.perf_counter()
    advice = learning.advise(items[:2000], ctx(0), path=path)
    first = time.perf_counter() - began
    began = time.perf_counter()
    learning.advise(items[:2000], ctx(0), path=path)
    again = time.perf_counter() - began
    began = time.perf_counter()
    reader = learning.reader(ctx(0), path=path)
    for here in items[:2000]:
        reader.protects(here["source_range"][0], here["source_range"][1], here["text"][-1])
        reader.weight(dict(suffix=here["text"][-1], kind="final_word", context="来看看", after=""))
    read = time.perf_counter() - began
    counts = learning.stats(path=path)
    measured = dict(samples=counts["samples"], record_median_ms=round(taken[2500] * 1000, 2), record_p95_ms=round(taken[4750] * 1000, 2),
                    record_max_ms=round(taken[-1] * 1000, 1), advise_2000_first_ms=round(first * 1000), advise_2000_again_ms=round(again * 1000),
                    reader_2000_words_ms=round(read * 1000), file_bytes=counts["bytes"])
    out = os.environ.get("LISTEN_LEARNING_TIMINGS")
    if out:
        Path(out).write_text(json.dumps(measured), "utf-8")
    print(measured)
    assert counts["samples"] == 5000 and len(advice) == 2000
    assert taken[2500] < .05 and taken[4750] < .25            # a decision is not felt
    assert first < 8. and again < 4. and read < 4.
    assert counts["bytes"] < 40 * 1024 * 1024
