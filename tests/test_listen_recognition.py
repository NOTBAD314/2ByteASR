"""The listen samples inside the real sentence-edge check of a recognition. No model: the second listener is a stand-in."""
import inspect
import os
from pathlib import Path
import uuid

import pytest

from tests.test_adaptive_acoustics import legacy, runtime
from tests.test_recording_foreground import bed
from tests.test_recording_phase_two import _tail_case
from twobyteasr.glossary import adaptive_acoustics as acoustic, adaptive_policy as policy, listen_learning as learning
from twobyteasr.recognition import recording_foreground as fg

# Whether recognition already asks listen_learning (the two import lines in recording_foreground.py).
WIRED = "listen_learning import for_recording" in inspect.getsource(fg)


@pytest.fixture
def desk(tmp_path, monkeypatch):
    """No 兔白记忆 at all, an empty sample store in this run's own data folder, and the two-line change applied."""
    monkeypatch.setattr(policy, "path_for_memory", lambda: tmp_path / "memory.sqlite3")
    own = learning.path_for_samples()
    assert Path(os.environ["TWOBYTEASR_TEST_ROOT"]).resolve() in own.resolve().parents

    def wipe():
        learning.shutdown()
        for suffix in ("", "-wal", "-shm"):
            Path(str(own) + suffix).unlink(missing_ok=True)
    wipe()
    if not WIRED:
        # Until recording_foreground imports for_recording from listen_learning, that one change is made here.
        memory = acoustic.for_recording
        monkeypatch.setattr(acoustic, "for_recording", lambda context: learning.for_recording(context, memory=memory))
    monkeypatch.setattr(fg, "_evidence", lambda *a, **kw: {"contrast_db": 28})
    yield
    wipe()


def check():
    payload, _, measured = _tail_case()
    fg.audit_recording(payload, measured, bed(), runtime(9), legacy(), single_lane=True, cancel=lambda: None)
    assert payload["segments"] == payload["references"]
    return payload["segments"][0]["text"]


def decide(decision, intent, replacement, n=9, start=2.):
    ident = {"sha256": str(n), "selection": {"audio_stream": 0}}
    item = dict(id=f"listen:extra_tail:c:{round(start * 1000)}:落", kind="extra_tail", cue_id="c", text="活动到此结束落", span=[6, 7],
                source_range=[start, start + .4], clock="source", media=dict(identity=ident), evidence={})
    record = dict(decision_id=uuid.uuid4().hex, item_id=item["id"], cue_id="c", decision=decision, edit_intent=intent,
                  original_text="活动到此结束落", replacement_text=replacement, source_time=[start, start + .4],
                  made_by="user", made_at="t")
    assert learning.record(record, item=item, context=dict(project_id="p", media_identity=ident, language="zh"))["learned"]
    return record


def test_a_word_the_person_heard_is_kept_and_the_switch_takes_that_back(desk):
    assert check() == "活动到此结束"                             # as today: the unsupported last word is removed
    kept = decide("keep_spoken", "ASR_CORRECT_KEEP", None)
    assert check() == "活动到此结束落"                           # heard and confirmed at this place: never removed again
    learning.configure(dict(enabled=False))
    assert check() == "活动到此结束"                             # one setting: exactly the old behaviour
    learning.configure(dict(enabled=True))
    assert check() == "活动到此结束落"
    assert learning.revoke(kept["decision_id"])                 # Ctrl+Z in the workbench
    assert check() == "活动到此结束"


def test_an_answer_about_another_recording_or_another_place_changes_nothing_here(desk):
    decide("keep_spoken", "ASR_CORRECT_KEEP", None, n=8)        # the same words in another recording
    assert check() == "活动到此结束"
    decide("keep_spoken", "ASR_CORRECT_KEEP", None, start=40.)  # the same recording, half a minute later
    assert check() == "活动到此结束"


def test_a_confirmed_extra_word_never_removes_anything_by_itself(desk, monkeypatch):
    for n in (1, 2, 3):
        decide("confirm_extra", "ASR_INSERTION", "活动到此结束", n=n)
    # The acoustic evidence does not support a removal here; three confirmations elsewhere must not replace it.
    monkeypatch.setattr(fg, "_evidence", lambda *a, **kw: {"contrast_db": 2})
    payload, _, _measured = _tail_case()
    fg.audit_recording(payload, [], bed(), runtime(9), legacy(), single_lane=True, cancel=lambda: None)
    assert payload["segments"][0]["text"] == "活动到此结束落"
    known = learning.for_recording(runtime(9))
    assert known.word_history("落")["removed"] >= 2 and not known.protects_word(2., 2.4, "落")
