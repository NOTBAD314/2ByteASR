"""Every way a listen-check decision is learned, against every way it is taken back or switched off. No Qt, no model files.

All decisions here are made by the tests, in a store under the test run's own folder; none is a person's answer.
"""
from contextlib import closing
import json
import os
from pathlib import Path
import random
import sqlite3
from types import SimpleNamespace as NS

import pytest

from tests.test_listen_learning import ctx, extra, ident, item, keep, rec, runtime
from twobyteasr.glossary import listen_learning as learning, listen_samples as samples
from twobyteasr.glossary.glossary_learning import GlossaryLearningStore
from twobyteasr.glossary.listen_samples import Store, path_for_samples

LINE, SPAN = "打个异色血买", (5, 6)


@pytest.fixture
def path(tmp_path):
    yield tmp_path / "listen.sqlite3"
    learning.shutdown()


@pytest.fixture
def own_store():
    target = path_for_samples()
    assert Path(os.environ["TWOBYTEASR_TEST_ROOT"]).resolve() in target.resolve().parents

    def wipe():
        learning.shutdown()
        for left in target.parent.glob("listen-samples*") if target.parent.is_dir() else ():
            left.unlink()
    wipe()
    yield target
    wipe()


@pytest.fixture(autouse=True)
def empty_review_list():
    """The glossary's review list of this test run, not a person's."""
    target = Path(GlossaryLearningStore().path)
    assert Path(os.environ["TWOBYTEASR_TEST_ROOT"]).resolve() in target.resolve().parents
    target.unlink(missing_ok=True)
    yield
    target.unlink(missing_ok=True)


def terms():
    """Tokens of listen-check terms that stand in the glossary's review list of this test run."""
    return {token for entry in GlossaryLearningStore().load()["candidates"] for token in entry.get("evidences") or ()
            if token.startswith("listen-")}


def place(at):
    return 10. + 7 * at


def heard(at, *, project="p1", verified=True, n=1):
    here = item(n=n, text=LINE, span=SPAN, start=place(at))
    here["media"]["verified"] = verified
    here["reason"] = dict(code="near_silence", params={})
    return here, ctx(n, project_id=project)


def make(answer, at):
    start = place(at)
    if answer == "extra":
        return extra(original=LINE, replacement=LINE[:5], start=start)
    if answer == "keep":
        return keep(original=LINE, start=start)
    if answer == "term":
        return rec("correct", "TERMINOLOGY", LINE, LINE[:5] + "脉", start=start)
    if answer == "fix":
        return rec("correct", "ASR_SUBSTITUTION", LINE, LINE[:5] + "麦", start=start)
    return rec("unsure", "UNKNOWN", LINE, None, start=start)


def tell(record, at, path, **more):
    here, context = heard(at, **more)
    return learning.record(record, item=here, context=context, path=path)


def in_force(path):
    """{place: (answer, switched off)} of the samples the list shows as learned."""
    names = {("confirm_extra", "ASR_INSERTION"): "extra", ("keep_spoken", "ASR_CORRECT_KEEP"): "keep",
             ("correct", "TERMINOLOGY"): "term", ("correct", "ASR_SUBSTITUTION"): "fix"}
    return {round((row["start_ms"] / 1000 - 10) / 7): (names[row["decision"], row["intent"]], bool(row["disabled"]))
            for row in learning.samples(2000, path=path) if row["valid"]}


def agrees(path):
    """The rules that hold after every step, read from the tables themselves."""
    with closing(learning._open(path)) as store:
        db = store.db
        places = [r[0] for r in db.execute("SELECT dedupe FROM samples UNION SELECT dedupe FROM decisions")]
        for dedupe in places:
            live = db.execute("SELECT * FROM samples WHERE dedupe=? AND died IS NULL", (dedupe,)).fetchall()
            top = db.execute("""SELECT * FROM decisions WHERE dedupe=? AND state='active'
                                ORDER BY made_by IS 'import', seq DESC LIMIT 1""", (dedupe,)).fetchone()
            assert len(live) <= 1
            if top is not None and top["learned"]:
                assert live and live[0]["valid"] and live[0]["decision_id"] == top["id"], "a decision in force without its sample"
                assert live[0]["disabled"] == top["off"]
            else:
                assert not live or not live[0]["valid"], "a sample in force without its decision"
        assert not db.execute("SELECT 1 FROM audio WHERE sample NOT IN (SELECT id FROM samples)").fetchall()


def speaks(path, on=True):
    """What the lists count is what the reader of recognition says, place by place."""
    now, reader, counts = in_force(path), learning.reader(ctx(), path=path), learning.stats(path=path)
    for at in range(8):
        answer, off = now.get(at, (None, False))
        span = place(at), place(at) + .2, "买"
        assert reader.protects(*span) == (on and answer == "keep" and not off), at
        assert reader.confirmed_extra(*span) == (on and answer == "extra" and not off), at
    counting = [answer for answer, off in now.values() if not off]
    assert (counts["confirmed_errors"], counts["confirmed_real"], counts["samples"]) == (
        counting.count("extra"), counting.count("keep"), len(counting))


# ---- the table ------------------------------------------------------------------------------------

def _twice(path, record):
    tell(make("keep", 0), 0, path, project="p2")
    tell(record, 0, path)


CREATED = {
    "first answer": lambda path, record: tell(record, 0, path),
    "same answer again": _twice,
}


@pytest.mark.parametrize("created", CREATED)
def test_undo_and_redo_in_the_project(path, created):
    record = make("keep", 0)
    CREATED[created](path, record)
    before = in_force(path), learning.samples(path=path)[0]["confirmations"]
    for _ in range(3):
        assert learning.revoke(record["decision_id"], path=path)
        assert in_force(path) == ({0: ("keep", False)} if created == "same answer again" else {})
        assert not learning.revoke(record["decision_id"], path=path)
        speaks(path), agrees(path)
        assert tell(dict(record), 0, path)["learned"]           # the project's redo sends the same record again
        tell(dict(record), 0, path)                             # and once more: nothing is counted twice
        assert (in_force(path), learning.samples(path=path)[0]["confirmations"]) == before
        speaks(path), agrees(path)


@pytest.mark.parametrize("answer", ["extra", "keep", "term", "fix"])
def test_what_the_button_took_back_stays_back_through_undo_and_redo(path, answer):
    record = make(answer, 0)
    tell(record, 0, path)
    assert learning.undo_recent(path=path)
    for _ in range(2):
        learning.revoke(record["decision_id"], path=path)
        assert not learning.restore(record["decision_id"], path=path)
        again = tell(dict(record), 0, path)
        assert not again["learned"] and again["reason"] == "taken_back" and again["reason_text"]
        assert in_force(path) == {} and not learning.can_undo(path)
        agrees(path)
    learning.shutdown()                                         # and after the program was closed
    assert not tell(dict(record), 0, path)["learned"]
    assert tell(make(answer, 0), 0, path)["learned"]             # a new answer is a new one
    assert in_force(path) == {0: (answer, False)}


@pytest.mark.parametrize("how", ["delete", "clear", "clear project"])
def test_what_was_deleted_does_not_come_back_with_a_redo(path, how):
    record, other = make("keep", 0), make("extra", 1)
    sample = tell(record, 0, path)["sample_id"]
    tell(other, 1, path, project="p2")
    if how == "delete":
        assert learning.delete_sample(sample, path=path)
    else:
        assert learning.clear(None if how == "clear" else dict(project="p1"), path=path) == (2 if how == "clear" else 1)
    rest = {} if how == "clear" else {1: ("extra", False)}
    learning.revoke(record["decision_id"], path=path)
    assert not learning.restore(record["decision_id"], path=path)
    assert tell(dict(record), 0, path)["reason"] == "taken_back" and in_force(path) == rest
    speaks(path), agrees(path)
    assert tell(make("keep", 0), 0, path)["learned"] and in_force(path) == {0: ("keep", False), **rest}


def test_clearing_one_project_keeps_what_another_one_answered_at_the_same_place(path):
    first, second = make("keep", 0), make("extra", 0)
    tell(first, 0, path, project="p1"), tell(second, 0, path, project="p2")
    assert learning.clear(dict(project="p1"), path=path) == 0 and in_force(path) == {0: ("extra", False)}
    learning.revoke(second["decision_id"], path=path)
    assert in_force(path) == {}                                 # the first one's answer is gone, not waiting below
    agrees(path)
    learning.clear(path=path)
    tell(make("keep", 0), 0, path, project="p1"), tell(make("extra", 0), 0, path, project="p2")
    assert learning.clear(dict(project="p2"), path=path) == 1 and in_force(path) == {0: ("keep", False)}
    speaks(path), agrees(path)
    tell(make("keep", 1), 1, path, project="p1"), tell(make("keep", 1), 1, path, project="p2")     # the same answer twice
    learning.clear(dict(project="p2"), path=path)
    assert in_force(path) == {0: ("keep", False), 1: ("keep", False)}
    with Store(path) as store:
        assert not store.db.execute("SELECT 1 FROM samples WHERE project='p2'").fetchall()
        assert not store.db.execute("SELECT 1 FROM decisions WHERE project='p2' OR payload LIKE '%\"p2\"%'").fetchall()


def test_an_undone_or_switched_off_place_answered_from_two_projects(path):
    one, two = make("keep", 0), make("keep", 0)
    tell(one, 0, path, project="p1"), tell(two, 0, path, project="p2")
    assert len(learning.samples(path=path)) == 1 and learning.samples(path=path)[0]["confirmations"] == 2
    learning.revoke(two["decision_id"], path=path)              # the second project takes its answer back
    assert in_force(path) == {0: ("keep", False)} and learning.samples(path=path)[0]["confirmations"] == 1
    tell(dict(two), 0, path, project="p2")
    learning.revoke(one["decision_id"], path=path)              # now the first one does
    assert in_force(path) == {0: ("keep", False)}
    learning.disable_sample(learning.samples(path=path)[0]["id"], path=path)
    tell(dict(one), 0, path, project="p1")                      # its redo does not switch the sample on
    assert in_force(path) == {0: ("keep", True)}
    speaks(path), agrees(path)
    other = make("extra", 0)
    tell(other, 0, path, project="p1")
    assert in_force(path) == {0: ("extra", False)}              # a new answer, given after the switch
    learning.revoke(other["decision_id"], path=path)
    assert in_force(path) == {0: ("keep", True)}


@pytest.mark.parametrize("answer", ["keep", "extra"])
def test_a_decision_made_again_while_the_feature_is_off(path, answer):
    under, record = make("keep" if answer == "extra" else "extra", 0), make(answer, 0)
    tell(under, 0, path), tell(record, 0, path)
    learning.revoke(record["decision_id"], path=path)
    learning.configure(dict(enabled=False), path=path)
    off = tell(dict(record), 0, path)
    assert not off["learned"] and off["reason"] == "off"
    speaks(path, on=False), agrees(path)
    assert in_force(path) == {}                                 # neither: the caption now says otherwise than the older answer
    learning.configure(dict(enabled=True), path=path)
    speaks(path)
    learning.revoke(record["decision_id"], path=path)
    assert in_force(path) == {0: ("keep" if answer == "extra" else "extra", False)}
    assert tell(dict(record), 0, path)["learned"] and in_force(path) == {0: (answer, False)}
    speaks(path), agrees(path)


def test_a_decision_first_made_while_the_feature_was_off_is_learned_by_a_redo_that_may(path):
    tell(make("keep", 0), 0, path)
    record = make("extra", 0)
    learning.configure(dict(enabled=False), path=path)
    tell(record, 0, path)
    learning.revoke(record["decision_id"], path=path)
    learning.configure(dict(enabled=True), path=path)
    out = tell(dict(record), 0, path)
    assert out["learned"] and in_force(path) == {0: ("extra", False)}       # what it answers is what is in force
    agrees(path)


def test_trying_an_answer_and_undoing_it_many_times_keeps_the_one_below(path):
    tell(make("keep", 0), 0, path)
    for _ in range(samples.DECISIONS_KEPT + 4):
        other = make("extra", 0)
        tell(other, 0, path)
        learning.revoke(other["decision_id"], path=path)
        assert in_force(path) == {0: ("keep", False)}
    agrees(path)


def test_a_rollback_returns_to_the_answers_of_that_version_and_back(path):
    seen, version = {}, lambda: learning.stats(path=path)["version"]
    one, two = make("keep", 0), make("extra", 0)

    def note():
        seen[version()] = in_force(path)
        agrees(path)
    tell(one, 0, path), note()
    learning.revoke(one["decision_id"], path=path), note()
    learning.restore(one["decision_id"], path=path), note()
    tell(two, 0, path), note()
    learning.disable_sample(learning.samples(path=path)[0]["id"], path=path), note()
    learning.undo_recent(path=path), note()
    tell(make("term", 1), 1, path), note()
    for back in (2, 3, 5, 7, 4, 1, 6):
        learning.rollback(back, path=path)
        assert in_force(path) == seen[back], back
        speaks(path), agrees(path)
    learning.rollback(1, path=path)
    assert tell(dict(two), 0, path)["reason"] == "taken_back"    # it came later than what was returned to
    assert in_force(path) == {0: ("keep", False)}


def test_an_import_twice_and_of_the_own_export(path, tmp_path):
    mine, theirs, other = tmp_path / "mine.jsonl", tmp_path / "theirs.jsonl", tmp_path / "other.sqlite3"
    tell(make("extra", 0), 0, other), tell(make("keep", 1), 1, other), learning.export(theirs, path=other)
    record = make("keep", 0)
    tell(record, 0, path), learning.export(mine, path=path)
    own = learning.import_(mine, path=path)
    assert (own["added"], own["replaced"], own["kept_own"]) == (0, 0, 1) and in_force(path) == {0: ("keep", False)}
    first = learning.import_(theirs, path=path)
    again = learning.import_(theirs, path=path)
    assert (first["added"], first["kept_own"], again["added"], again["replaced"]) == (1, 1, 0, 0)
    assert all(row["confirmations"] == 1 for row in learning.samples(path=path))
    speaks(path), agrees(path)
    learning.undo_recent(path=path)                              # the import, as a whole
    assert in_force(path) == {0: ("keep", False)}
    learning.revoke(record["decision_id"], path=path)
    learning.import_(theirs, path=path)                          # an undone answer is none: the file's stands
    assert in_force(path) == {0: ("extra", False), 1: ("keep", False)}
    tell(dict(record), 0, path)                                  # until it is redone
    assert in_force(path) == {0: ("keep", False), 1: ("keep", False)}
    speaks(path), agrees(path)


def test_an_undone_import_leaves_the_own_answer_and_its_term(path, tmp_path):
    before, theirs, other = terms(), tmp_path / "theirs.jsonl", tmp_path / "other.sqlite3"
    tell(make("fix", 0), 0, other), learning.export(theirs, path=other)
    record = make("term", 0)
    tell(record, 0, path)
    learning.revoke(record["decision_id"], path=path)
    learning.import_(theirs, path=path)
    assert in_force(path) == {0: ("fix", False)} and terms() == before
    learning.undo_recent(path=path)
    assert in_force(path) == {} and learning.restore(record["decision_id"], path=path)
    assert in_force(path) == {0: ("term", False)} and len(terms() - before) == 1
    learning.clear(path=path)


def test_the_kept_sound_goes_with_its_sample(path):
    learning.configure(dict(keep_audio=True), path=path)
    clips = lambda: learning.stats(path=path)["audio"]["clips"]
    record = make("keep", 0)
    sample = tell(record, 0, path)["sample_id"]
    assert learning.attach_audio(sample, b"\0" * 64, path=path) and clips() == 1
    learning.revoke(record["decision_id"], path=path), learning.restore(record["decision_id"], path=path)
    learning.disable_sample(sample, path=path)
    assert clips() == 1                                         # still the same place, and it can come back
    learning.delete_sample(sample, path=path)
    assert clips() == 0
    for remove in (lambda: learning.clear(path=path), lambda: learning.clear(dict(project="p1"), path=path),
                   lambda: learning.configure(dict(keep_audio=False), path=path)):
        learning.configure(dict(keep_audio=True), path=path)
        learning.attach_audio(tell(make("keep", 0), 0, path)["sample_id"], b"\0" * 64, path=path)
        assert clips() == 1
        remove()
        assert clips() == 0
        agrees(path)


def test_a_term_stands_in_the_review_list_exactly_while_its_sample_counts(path):
    before = terms()
    mine = lambda: len(terms() - before)
    record = make("term", 0)
    sample = tell(record, 0, path)["sample_id"]
    assert mine() == 1
    learning.revoke(record["decision_id"], path=path)
    assert mine() == 0
    learning.restore(record["decision_id"], path=path)
    assert mine() == 1
    learning.disable_sample(sample, path=path)
    assert mine() == 0
    learning.disable_sample(sample, False, path=path)
    assert mine() == 1
    version = learning.stats(path=path)["version"]
    tell(make("fix", 0), 0, path)                               # answered otherwise
    assert mine() == 0
    learning.rollback(version, path=path)
    assert mine() == 1
    learning.undo_recent(path=path)
    assert mine() == 0
    learning.rollback(version, path=path)
    assert mine() == 1
    learning.rollback(0, path=path)
    assert mine() == 0
    for remove in (lambda key: learning.delete_sample(key, path=path), lambda key: learning.clear(path=path),
                   lambda key: learning.clear(dict(project="p1"), path=path)):
        key = tell(make("term", 0), 0, path)["sample_id"]
        assert mine() == 1
        remove(key)
        assert mine() == 0
        with Store(path) as store:
            assert store.offers() == []


def test_a_term_the_person_accepted_stays_accepted(path):
    tell(make("term", 0), 0, path)
    glossary = GlossaryLearningStore()
    entry = next(c for c in glossary.load()["candidates"] if any(t.startswith("listen-") for t in c["evidences"]))
    assert glossary.accept([entry["id"]], "G", add_mapping=lambda *a, **k: True) == 1
    learning.clear(path=path)
    left = next(c for c in glossary.load()["candidates"] if c["id"] == entry["id"])
    assert left["status"] == "accepted" and not left["evidences"]


# ---- any order at all -----------------------------------------------------------------------------

class Expected:
    """The same rules written a second time, simply: per place a pile of decisions, newest in force on top."""

    def __init__(self):
        self.piles, self.gone, self.step, self.on = {}, set(), 0, True

    def top(self, at):
        live = [d for d in self.piles.get(at, ()) if d["state"] == "active"]
        own = [d for d in live if not d["file"]]
        return (own or live or [None])[-1]

    def now(self, at):
        top = self.top(at)
        return (top["answer"], top["off"]) if top and top["learned"] else None

    def shown(self):
        return {at: self.now(at) for at in self.piles if self.now(at)}

    def said(self):
        """An own answer over the same one from a file is something to take back too."""
        return {at: (answer, self.top(at)["file"]) for at, answer in self.shown().items()}

    def find(self, key):
        return next(((at, d) for at, pile in self.piles.items() for d in pile if d["id"] == key), (None, None))

    def tell(self, key, answer, at, heard, file=False, step=None):
        may = file or answer != "unsure" and heard and self.on
        _, known = self.find(key)
        now = self.now(at)
        if not may:
            if answer != "unsure" and now and now[0] == answer:
                return
            if known and known["state"] == "active":
                return
            if known and not known["learned"]:
                known["state"] = "active" if known["state"] == "revoked" else known["state"]
                return
            if known and known["state"] != "revoked":
                return
            if known:
                self.piles[at].remove(known)
                now = self.now(at)
            if now:
                self.add(at, key, answer, False, file, self.next())
            return
        if key in self.gone or known and known["state"] == "withdrawn":
            return
        if known and known["learned"]:
            known["state"] = "active"
            return
        if known:
            self.piles[at].remove(known)
        top, now = self.top(at), self.now(at)
        same = now == (answer, False) and top["file"] == file
        self.add(at, key, answer, True, file, top["step"] if same else step or self.next())

    def next(self):
        self.step += 1
        return self.step

    def add(self, at, key, answer, learned, file, step):
        self.piles.setdefault(at, []).append(dict(id=key, answer=answer, learned=learned, file=file, step=step, state="active", off=False))

    def undo_recent(self):
        while True:
            tops = [self.top(at)["step"] for at in self.piles if self.now(at)]
            if not tops:
                return
            before, step = self.said(), max(tops)
            for pile in self.piles.values():
                for d in list(pile):
                    if d["step"] == step and d["learned"] and d["state"] == "active":
                        pile.remove(d) if d["file"] else d.update(state="withdrawn")
            if self.said() != before:
                return

    def erase(self, at):
        self.gone.update(d["id"] for d in self.piles.pop(at, ()) if not d["file"])


@pytest.mark.parametrize("seed", range(6))
def test_any_sequence_of_answers_and_take_backs_keeps_the_rules(path, tmp_path, seed):
    """No rollback here: that is a jump in time and has the test below."""
    rng, expected, made, presses = random.Random(seed), Expected(), [], {}
    theirs, other = tmp_path / "theirs.jsonl", tmp_path / "other.sqlite3"
    for at, answer in enumerate(("extra", "keep", "fix", "term")):
        tell(make(answer, at), at, other)
    learning.export(theirs, path=other)
    before = terms()                                            # the other computer's own offer is not ours
    ids = lambda: {round((r["start_ms"] / 1000 - 10) / 7): r["id"] for r in learning.samples(500, path=path)}
    for turn in range(260):
        what = rng.choices(("new", "undo", "redo", "restore", "button", "switch", "delete", "clear", "import", "feature", "reopen"),
                           (30, 16, 12, 5, 6, 10, 3, .5, 2, 4, 2))[0]
        if what == "new":
            at, answer = rng.randrange(6), rng.choice(("extra", "keep", "keep", "term", "fix", "unsure"))
            record, heard_it = make(answer, at), rng.random() < .85
            made.append((record, answer, at, heard_it))
            tell(record, at, path, verified=heard_it, project=rng.choice(("p1", "p2")))
            expected.tell(record["decision_id"], answer, at, heard_it)
            presses[at, answer] = presses.get((at, answer), 0) + 1
        elif what in ("undo", "redo", "restore") and made:
            record, answer, at, heard_it = rng.choice(made[-12:])
            key = record["decision_id"]
            _, known = expected.find(key)
            if what == "undo":
                learning.revoke(key, path=path)
                if known and known["state"] == "active":
                    known["state"] = "revoked"
            elif what == "redo":
                tell(dict(record), at, path, verified=heard_it)
                expected.tell(key, answer, at, heard_it)
            else:
                learning.restore(key, path=path)
                if known and known["state"] == "revoked":
                    known["state"] = "active"
        elif what == "button":
            assert learning.can_undo(path) == bool(expected.shown())
            learning.undo_recent(path=path)
            expected.undo_recent()
        elif what in ("switch", "delete") and ids():
            at, key = rng.choice(sorted(ids().items()))
            if what == "delete":
                assert learning.delete_sample(key, path=path)
                expected.erase(at)
            else:
                off = rng.random() < .6
                if learning.disable_sample(key, off, path=path):        # the switch covers every answer the place has
                    for d in expected.piles.get(at, ()):
                        d["off"] = off
        elif what == "clear":
            learning.clear(path=path)
            for at in list(expected.piles):
                expected.erase(at)
        elif what == "import":
            off = switched_off(path)
            learning.import_(theirs, path=path)
            step = expected.next()
            for at, answer in enumerate(("extra", "keep", "fix", "term")):
                pile = expected.piles.get(at, ())
                if not any(d["state"] == "active" for d in pile) and at not in off:
                    expected.tell(f"file{turn}-{at}", answer, at, True, file=True, step=step)
        elif what == "feature":
            expected.on = rng.random() < .7
            learning.configure(dict(enabled=expected.on), path=path)
        elif what == "reopen":
            learning.shutdown()
        assert in_force(path) == expected.shown(), (seed, turn, what)
        agrees(path)
        speaks(path, expected.on)
        rows = {round((r["start_ms"] / 1000 - 10) / 7): r for r in learning.samples(500, usable=True, path=path)}
        assert all(1 <= r["confirmations"] <= presses.get((at, expected.now(at)[0]), 1) for at, r in rows.items()), (seed, turn)
        listed = {at for _r, _a, at, _h in made if "listen-" + _r["decision_id"][:24] in terms() - before}
        assert listed == {at for at, (answer, off) in expected.shown().items() if answer == "term" and not off
                          and not expected.top(at)["file"]}, (seed, turn, what)
    learning.clear(path=path)
    assert terms() == before


def switched_off(path):
    """Places whose undone sample was switched off here: a file does not switch it on."""
    return {round((r["start_ms"] / 1000 - 10) / 7) for r in learning.samples(500, path=path) if r["disabled"]}


@pytest.mark.parametrize("seed", range(4))
def test_a_rollback_among_any_other_steps_returns_to_what_was_shown_then(path, tmp_path, seed):
    rng, made, shown, erased = random.Random(100 + seed), [], {0: {}}, {}
    theirs, other = tmp_path / "theirs.jsonl", tmp_path / "other.sqlite3"
    for at, answer in enumerate(("extra", "keep", "fix")):
        tell(make(answer, at), at, other)
    learning.export(theirs, path=other)
    ids = lambda: {round((r["start_ms"] / 1000 - 10) / 7): r["id"] for r in learning.samples(500, path=path)}
    version, back, lowest = lambda: learning.stats(path=path)["version"], 0, 0
    for turn in range(220):
        what = rng.choices(("new", "undo", "redo", "button", "switch", "delete", "clear", "import", "back"),
                           (30, 14, 12, 6, 10, 2, .4, 2, 12))[0]
        if what == "new":
            at, answer = rng.randrange(5), rng.choice(("extra", "keep", "term", "fix", "unsure"))
            made.append((make(answer, at), at))
            tell(*made[-1], path)
        elif what in ("undo", "redo") and made:
            record, at = rng.choice(made[-10:])
            learning.revoke(record["decision_id"], path=path) if what == "undo" else tell(dict(record), at, path)
        elif what == "button":
            was = {at: r["origin"] for at, r in ((round((r["start_ms"] / 1000 - 10) / 7), r) for r in learning.samples(500, path=path))}
            learning.undo_recent(path=path)
            erased.update({at: version() for at, origin in was.items() if origin == "import"})     # a file's answer leaves nothing behind
        elif what in ("switch", "delete") and ids():
            at, key = rng.choice(sorted(ids().items()))
            if what == "delete":
                learning.delete_sample(key, path=path)
                erased[at] = version()
            else:
                learning.disable_sample(key, rng.random() < .6, path=path)
        elif what == "clear":
            learning.clear(path=path)
            lowest = version()
        elif what == "import":
            learning.import_(theirs, path=path)
        elif what == "back" and version() > lowest:
            target = rng.randrange(max(lowest, version() - 25), version())
            learning.rollback(target, path=path)
            back += 1
            now = in_force(path)
            for at in range(5):
                if erased.get(at, -1) <= target:
                    assert now.get(at) == shown[target].get(at), (seed, turn, target, at)
        shown[version()] = in_force(path)
        agrees(path)
        speaks(path)
    assert back > 10
