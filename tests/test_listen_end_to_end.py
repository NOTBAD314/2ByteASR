"""The workbench's listen decisions and the learning store together, with nothing standing in for either.

The decision commands belong to the workbench side of 智能听校; where they are not part of the tree these tests are skipped.
"""
import os
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

cmd = pytest.importorskip("twobyteasr.timeline.listen_commands")
lc = pytest.importorskip("twobyteasr.subtitle_rules.listen_candidates")

from tests.test_listen_commands import tail_case, text_of
from twobyteasr.glossary import listen_learning as learning


@pytest.fixture
def desk():
    own = learning.path_for_samples()
    assert Path(os.environ["TWOBYTEASR_TEST_ROOT"]).resolve() in own.resolve().parents

    def wipe():
        learning.shutdown()
        for suffix in ("", "-wal", "-shm"):
            Path(str(own) + suffix).unlink(missing_ok=True)
    wipe()
    yield
    wipe()


def counts(p):
    found = learning.stats(lc.context(p))
    return found["confirmed_errors"], found["confirmed_real"], found["samples"]


def recognition(p):
    """What a later recognition of the same recording knows about it."""
    return NS(task_language="zh", speech_coverage={}, recognition_purpose="final",
              media_identity=dict(p.generation_metadata["media_identity"]))


def test_a_decision_is_learned_once_and_undo_and_redo_carry_the_sample_with_them(desk):
    p, items, first, last = tail_case()
    assert counts(p) == (0, 0, 0)
    result = cmd.apply(p, cmd.make_record(p, first, "confirm_extra"), item=first)
    assert result.ok and result.learned["learned"] and text_of(p, "c0") == "保密协议。"
    assert counts(p) == (1, 0, 1)
    row = learning.samples(path=None)[0]
    assert (row["decision"], row["intent"], row["suspect"], row["valid"]) == ("confirm_extra", "ASR_INSERTION", "我", 1)
    result.command.undo()
    assert text_of(p, "c0") == "保密协议，我。" and counts(p) == (0, 0, 0)
    result.command.redo()
    assert counts(p) == (1, 0, 1)
    assert len(learning.samples(usable=True)) == 1               # the same decision again is still one sample

    kept = cmd.apply(p, cmd.make_record(p, last, "keep_spoken"), item=last)
    assert kept.ok and kept.learned["learned"] and counts(p) == (1, 1, 2)
    # The next recognition of this recording keeps that word, and questions nothing else because of it.
    known = learning.for_recording(recognition(p))
    assert known.protects_word(9.25, 9.5, "啊") and not known.protects_word(1.25, 1.5, "我")
    assert not known.protects_word(40., 40.25, "啊")
    other = recognition(p)
    other.media_identity["sha256"] = "cd" * 32                   # another recording that has the same words
    again = learning.for_recording(other)
    assert not (again and again.protects_word(9.25, 9.5, "啊"))


@pytest.mark.parametrize("decision", ["editing_choice", "unsure", "skip"])
def test_a_choice_about_the_film_or_no_answer_leaves_no_sample(desk, decision):
    p, items, first, _last = tail_case()
    result = cmd.apply(p, cmd.make_record(p, first, decision), item=first)
    assert result.ok and not result.learned["learned"]
    assert counts(p) == (0, 0, 0) and learning.samples() == []
    assert learning.for_recording(recognition(p)) is None or not getattr(
        learning.for_recording(recognition(p)), "samples", None)


def test_changing_the_answer_to_not_sure_stops_the_earlier_sample_and_undo_brings_it_back(desk):
    p, items, _first, last = tail_case()
    kept = cmd.apply(p, cmd.make_record(p, last, "keep_spoken"), item=last)
    assert kept.learned["learned"] and counts(p) == (0, 1, 1)
    items.refresh(p, ["c2"])
    unsure = cmd.apply(p, cmd.make_record(p, last, "unsure"), item=last)
    assert unsure.ok and not unsure.learned["learned"]
    assert counts(p) == (0, 0, 0)
    assert not learning.reader(lc.context(p)).protects(9.25, 9.5, "啊")
    unsure.command.undo()
    assert counts(p) == (0, 1, 1) and learning.reader(lc.context(p)).protects(9.25, 9.5, "啊")


def test_the_same_answer_given_again_without_listening_leaves_the_heard_sample_in_force(desk):
    """With the real store: S after listening, then S again on a row that was not played this time."""
    p, items, _first, last = tail_case()
    heard = cmd.apply(p, cmd.make_record(p, last, "keep_spoken", sound_checked=True), item=last)
    assert heard.learned["learned"] and counts(p) == (0, 1, 1)
    items.refresh(p, ["c2"])
    again = cmd.apply(p, cmd.make_record(p, last, "keep_spoken", sound_checked=False), item=last)
    assert again.ok and again.learned.get("reason") == "kept_earlier", again.learned
    assert counts(p) == (0, 1, 1), "the sample made by ear is still the one in force"
    assert learning.reader(lc.context(p)).protects(9.25, 9.5, "啊")
    again.command.undo()
    assert counts(p) == (0, 1, 1) and learning.reader(lc.context(p)).protects(9.25, 9.5, "啊")
    again.command.redo()
    assert counts(p) == (0, 1, 1)
    heard_row = [row for row in learning.samples(usable=True)]
    assert len(heard_row) == 1 and heard_row[0]["decision"] == "keep_spoken"


def test_the_other_answer_given_without_listening_is_not_learned_and_stops_the_old_sample(desk):
    p, items, _first, last = tail_case()
    heard = cmd.apply(p, cmd.make_record(p, last, "keep_spoken", sound_checked=True), item=last)
    assert heard.learned["learned"] and counts(p) == (0, 1, 1)
    items.refresh(p, ["c2"])
    other = cmd.apply(p, cmd.make_record(p, last, "confirm_extra", sound_checked=False), item=last)
    assert other.ok and not other.learned["learned"]
    assert counts(p) == (0, 0, 0), "nothing says 'spoken' about a word the caption no longer has"
    other.command.undo()
    assert counts(p) == (0, 1, 1) and learning.reader(lc.context(p)).protects(9.25, 9.5, "啊")


def test_what_the_page_took_back_or_deleted_is_not_learned_again_by_the_projects_undo_and_redo(desk):
    p, items, first, last = tail_case()
    taken = cmd.apply(p, cmd.make_record(p, first, "confirm_extra"), item=first)
    assert counts(p) == (1, 0, 1) and learning.undo_recent()
    for _ in range(2):
        taken.command.undo()
        assert text_of(p, "c0") == "保密协议，我。" and counts(p) == (0, 0, 0)
        taken.command.redo()                                     # the caption follows the project, the learning stays taken back
        assert text_of(p, "c0") == "保密协议。" and counts(p) == (0, 0, 0)
    kept = cmd.apply(p, cmd.make_record(p, last, "keep_spoken"), item=last)
    assert counts(p) == (0, 1, 1)
    assert learning.delete_sample(learning.samples(usable=True)[0]["id"])
    kept.command.undo(), kept.command.redo()
    assert counts(p) == (0, 0, 0) and not learning.for_recording(recognition(p))


@pytest.mark.parametrize("reopened", [False, True])
def test_undoing_the_second_answer_with_learning_off_brings_the_first_one_back(desk, reopened):
    p, items, _first, last = tail_case()
    assert cmd.apply(p, cmd.make_record(p, last, "keep_spoken"), item=last).learned["learned"]
    items.refresh(p, ["c2"])
    second = cmd.apply(p, cmd.make_record(p, last, "confirm_extra"), item=last)
    assert counts(p) == (1, 0, 1)
    if reopened:                                                 # the program was closed in between
        vars(p).pop("_listen_records", None)
        learning.shutdown()
    learning.configure(dict(enabled=False))
    second.command.undo()
    learning.configure(dict(enabled=True))
    assert counts(p) == (0, 1, 1) and learning.reader(lc.context(p)).protects(9.25, 9.5, "啊")


def test_the_same_place_from_two_projects_of_one_recording(desk):
    p, _items, _first, last = tail_case()
    q, _others, _one, again = tail_case()
    assert p.project_id != q.project_id
    mine = cmd.apply(p, cmd.make_record(p, last, "keep_spoken"), item=last)
    theirs = cmd.apply(q, cmd.make_record(q, again, "keep_spoken"), item=again)
    assert counts(p)[:3] == (0, 1, 1) and learning.samples()[0]["confirmations"] == 2
    mine.command.undo()
    assert counts(p) == (0, 1, 1)                                # the other project still says so
    theirs.command.undo()
    assert counts(p) == (0, 0, 0)
    mine.command.redo()
    assert counts(p) == (0, 1, 1) and len(learning.samples(usable=True)) == 1


def test_a_word_on_the_second_audio_track_is_kept_for_that_track(desk):
    """Captions recognised track by track: what was heard on track 2 protects a run over track 2, and no other one."""
    p, _items, _first, last = tail_case()
    path = p.generation_metadata["media_identity"]["path"]
    p.studio_state["speaker_audio_sources"] = dict(S01=dict(lane_id="A2", ordinal=1, source_path=path, source_key="k2"))
    assert lc.context(p)["audio_lanes"] == dict(A2=dict(stream=1))
    last["media"] = dict(last["media"], lane="A2")
    kept = cmd.apply(p, cmd.make_record(p, last, "keep_spoken"), item=last)
    assert kept.learned["learned"]
    second, whole = recognition(p), recognition(p)
    # As recognition_input.capture_recognition_snapshot hands it over: the one source, and which of its tracks is heard.
    second.recognition_snapshot = dict(audio_source=dict(lane_id="A2", ordinal=1), project_id=str(p.project_id),
                                       sources={path: dict(p.generation_metadata["media_identity"])},
                                       project=dict(generation_metadata=dict(p.generation_metadata)))
    assert learning.for_recording(second).protects_word(9.25, 9.5, "啊")
    known = learning.for_recording(whole)
    assert not known or not known.protects_word(9.25, 9.5, "啊")
    kept.command.undo()
    known = learning.for_recording(second)
    assert not known or not known.protects_word(9.25, 9.5, "啊")


def test_a_track_from_another_file_belongs_to_that_file(desk):
    p, _items, _first, last = tail_case()
    p.studio_state["speaker_audio_sources"] = dict(S01=dict(lane_id="A3", ordinal=0, source_path="D:/rec/mic.wav"))
    last["media"] = dict(last["media"], lane="A3")
    assert lc.context(p)["audio_lanes"] == dict(A3=dict(stream=0, media_identity=None))
    kept = cmd.apply(p, cmd.make_record(p, last, "keep_spoken"), item=last)
    known = learning.for_recording(recognition(p))
    assert kept.ok and (not known or not known.protects_word(9.25, 9.5, "啊"))      # nothing is known of that file: the project's own
    p.generation_metadata["input_source_identities"] = {"D:/rec/mic.wav": dict(path="D:/rec/mic.wav", size=3, mtime_ns=4, sha256="ef" * 32)}
    kept.command.undo(), learning.clear()
    kept = cmd.apply(p, cmd.make_record(p, last, "keep_spoken"), item=last)
    mic = recognition(p)
    mic.media_identity = dict(p.generation_metadata["input_source_identities"]["D:/rec/mic.wav"])
    assert kept.ok and learning.for_recording(mic).protects_word(9.25, 9.5, "啊")


def test_suggestions_reach_the_list_and_change_neither_the_line_nor_its_state(desk):
    p, _items, first, _last = tail_case()
    other = recognition(p).media_identity
    other["sha256"] = "cd" * 32
    here = dict(first, media=dict(first["media"], identity=other), id="elsewhere")
    record = cmd.make_record(p, first, "confirm_extra")
    learning.record(record, item=here, context=dict(lc.context(p), media_identity=other))
    listed = {mode: None for mode in (False, True)}
    for mode in listed:
        learning.configure(dict(shadow_mode=mode))
        listed[mode] = {i["id"]: i for i in lc.build(p, advise=learning.advise).items}
    on, off = listed[True][first["id"]], listed[False][first["id"]]
    assert on["evidence"]["learned"]["hints"] == ["类似的地方你听过 1 次：是多字"] and "hints" not in off["evidence"]["learned"]
    keys = ("state", "text", "span", "decision", "auto", "suggestion")
    assert {k: on.get(k) for k in keys} == {k: off.get(k) for k in keys} and text_of(p, "c0") == "保密协议，我。"
