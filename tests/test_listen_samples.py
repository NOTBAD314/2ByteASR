"""The listen-check sample store: one sample per place, history, rollback, export, migration. No Qt, no model."""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import uuid

import pytest

from twobyteasr.glossary import listen_samples as samples
from twobyteasr.glossary.listen_samples import Newer, Store, place_of

ROOT = Path(__file__).resolve().parents[1]
MEDIA = "m" * 64


def fields(word="这", start=26700, end=26900, *, intent="ASR_INSERTION", media=MEDIA, project="p1", **more):
    decision = {"ASR_INSERTION": "confirm_extra", "ASR_CORRECT_KEEP": "keep_spoken"}.get(intent, "correct")
    return dict(dict(place=place_of(media, 0, project), decision=decision, intent=intent,
                     polarity={"ASR_INSERTION": 1, "ASR_CORRECT_KEEP": -1}.get(intent, 0), item=f"listen:extra_tail:c:{start}:{word}",
                     kind="extra_tail", position="tail", project=project, cue="c", media=media, stream=0, clock="source",
                     start_ms=start, end_ms=end, suspect=word, sound="zhe", original="啊" + word, corrected="啊",
                     model="qwen-x", model_version="1", language="zh", features=dict(gain=-8.0, heard=.001),
                     scope=dict(language="zh", model="qwen-x")), **more)


def decision(intent="ASR_INSERTION", made_by="user"):
    return dict(id=uuid.uuid4().hex, item="i", project="p1", decision="d", intent=intent, made_by=made_by, made_at="t")


@pytest.fixture
def store(tmp_path):
    with Store(tmp_path / "listen.sqlite3") as value:
        yield value


def live(store, usable=True):
    return store.samples(usable=usable)


def test_a_new_store_has_its_version_its_tables_and_write_ahead_logging(store):
    assert store.db.execute("PRAGMA user_version").fetchone()[0] == samples.SCHEMA == 3
    assert store.db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    tables = {r[0] for r in store.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"meta", "samples", "decisions", "versions", "shadow", "audio"} <= tables
    assert store.version() == 0 and store.epoch()


def test_the_same_place_is_one_sample_however_often_it_is_decided(store):
    first, how = store.put(fields(), decision())
    assert how == "added"
    for _ in range(100):
        again, how = store.put(fields(), decision())
        assert (again, how) == (first, "same")
    rows = live(store)
    assert len(rows) == 1 and rows[0]["confirmations"] == 101
    assert store.version() == 1                              # nothing new was learned by repeating it
    assert store.db.execute("SELECT count(*) FROM samples").fetchone()[0] == 1
    assert store.db.execute("SELECT count(*) FROM decisions").fetchone()[0] == samples.DECISIONS_KEPT


def test_a_range_within_150_ms_is_the_same_place_and_a_further_one_is_another(store):
    store.put(fields(start=26700, end=26900), decision())
    store.put(fields(start=26840, end=27040), decision())     # recognised again, the clock moved a little
    assert len(live(store)) == 1
    store.put(fields(start=26860, end=27060), decision())     # 160 ms from where the sample was first heard... but 20 ms from now
    assert len(live(store)) == 1
    store.put(fields(start=27100, end=27300), decision())     # a second 这 a quarter of a second later
    store.put(fields(word="我"), decision())                   # another word at the first place
    store.put(fields(media="n" * 64), decision())             # the same time in another recording
    assert len(live(store)) == 4


def test_a_new_answer_replaces_the_old_one_and_taking_it_back_restores_it(store):
    extra, kept = decision(), decision("ASR_CORRECT_KEEP")
    sample, _ = store.put(fields(), extra)
    again, how = store.put(fields(intent="ASR_CORRECT_KEEP", corrected="啊这"), kept)
    assert (again, how) == (sample, "replaced")
    assert [(r["intent"], r["valid"]) for r in live(store)] == [("ASR_CORRECT_KEEP", 1)]
    assert store.revoke(kept["id"])
    assert [(r["intent"], r["valid"], r["id"]) for r in live(store)] == [("ASR_INSERTION", 1, sample)]
    assert store.revoke(extra["id"]) and not live(store)
    assert [(r["valid"], r["id"]) for r in live(store, usable=False)] == [(0, sample)]
    assert not store.revoke(extra["id"]) and not store.revoke("unknown")
    assert store.restore(extra["id"]) and live(store)[0]["intent"] == "ASR_INSERTION"   # redo
    assert not store.restore(extra["id"])


def test_a_decision_that_teaches_nothing_stops_the_sample_until_it_is_taken_back(store):
    learned, edit = decision(), decision("CREATIVE_EDIT")
    store.put(fields(), learned)
    place = fields()["place"]
    assert store.supersede(place, "这", 26720, 26910, edit)
    assert not live(store) and live(store, usable=False)[0]["valid"] == 0
    assert not store.supersede(place, "这", 26720, 26910, decision("UNKNOWN"))     # nothing left to stop
    assert not store.supersede(place, "我", 26720, 26910, decision("UNKNOWN"))     # no sample at all
    row = store.decision(edit["id"])
    assert row["learned"] == 0 and row["payload"] is None    # no text of the edit is kept
    assert store.revoke(edit["id"]) and live(store)[0]["valid"] == 1


def test_putting_the_same_decision_twice_changes_nothing(store):
    once = decision()
    first = store.put(fields(), once)
    assert store.put(fields(), once) == (first[0], "same")
    assert store.version() == 1 and live(store)[0]["confirmations"] == 1


def test_one_sample_can_be_switched_off_deleted_and_everything_cleared(store):
    a, _ = store.put(fields(), decision())
    b, _ = store.put(fields(word="我"), decision())
    assert store.disable(a) and not store.disable(a)
    assert [r["id"] for r in live(store)] == [b]
    assert store.disable(a, False) and len(live(store)) == 2
    assert store.delete(a) and not store.delete(a)
    assert [r["id"] for r in live(store, usable=False)] == [b]
    assert store.db.execute("SELECT count(*) FROM decisions").fetchone()[0] == 1
    epoch = store.epoch()
    assert store.clear() == 1
    assert not live(store, usable=False) and store.epoch() != epoch
    assert store.db.execute("SELECT count(*) FROM decisions").fetchone()[0] == 0
    assert store.statistics()["total"] == 0


def test_clearing_one_scope_leaves_the_rest(store):
    store.put(fields(streamer="甲", game="G1"), decision())
    store.put(fields(word="我", streamer="乙", game="G1"), decision())
    store.put(fields(word="他", streamer="乙", game="G2", model="other"), decision())
    assert store.clear(dict(streamer="乙", game="G2")) == 1
    assert store.clear(dict(model="none")) == 0 and store.clear(dict(unknown="x")) == 0
    assert sorted(r["suspect"] for r in live(store)) == ["我", "这"]
    assert store.clear(dict(streamer="甲")) == 1 and [r["suspect"] for r in live(store)] == ["我"]


def test_an_earlier_learning_version_can_be_restored(store):
    a, _ = store.put(fields(), decision())                                   # version 1
    store.put(fields(word="我"), decision())                                  # version 2
    store.put(fields(intent="ASR_CORRECT_KEEP", corrected="啊这"), decision("ASR_CORRECT_KEEP"))     # 3: 这 was said after all
    store.disable(a)                                                          # 4
    assert store.version() == 4
    after = store.rollback(2)
    assert after == 5
    assert sorted((r["suspect"], r["intent"], r["disabled"]) for r in live(store)) == [
        ("我", "ASR_INSERTION", 0), ("这", "ASR_INSERTION", 0)]
    assert [v["undone"] for v in store.versions()] == [0, 1, 1, 0, 0]
    store.rollback(0)
    assert not live(store, usable=False)
    with pytest.raises(ValueError):
        store.rollback(99)
    store.put(fields(), decision())
    cleared = store.version() + 1
    store.clear()
    with pytest.raises(ValueError):                         # what was cleared is gone for good
        store.rollback(cleared - 1)


def test_statistics_count_what_still_counts(store):
    a, _ = store.put(fields(), decision())
    store.put(fields(word="我", intent="ASR_CORRECT_KEEP", features=None), decision("ASR_CORRECT_KEEP"))
    store.put(fields(word="成", intent="TERMINOLOGY", media=""), decision("TERMINOLOGY"))
    store.disable(a)
    counts = store.statistics()
    assert (counts["total"], counts["usable"], counts["errors"], counts["kept"], counts["measured"]) == (3, 2, 0, 1, 0)
    assert counts["media"] == 1 and counts["disabled"] == 1 and counts["by_intent"] == {"ASR_CORRECT_KEEP": 1, "TERMINOLOGY": 1}
    assert store.statistics("project=?", ("other",))["total"] == 0


def test_export_and_import_carry_the_samples_to_another_store(store, tmp_path):
    a, _ = store.put(fields(streamer="甲"), decision())
    store.put(fields(word="我", intent="ASR_CORRECT_KEEP"), decision("ASR_CORRECT_KEEP"))
    store.disable(a)
    file = tmp_path / "samples.jsonl"
    assert store.export(file) == 2
    lines = file.read_text("utf-8").splitlines()
    header = json.loads(lines[0])
    assert header["format"] == samples.FORMAT and header["version"] == 1 and header["count"] == 2 and len(lines) == 3
    with Store(tmp_path / "other.sqlite3") as other:
        result = other.import_(file, lambda row: dict(row, origin="import"))
        assert (result["added"], result["replaced"], result["skipped"]) == (2, 0, 0)
        rows = {r["suspect"]: r for r in live(other, usable=False)}
        assert rows["这"]["disabled"] == 1 and rows["这"]["streamer"] == "甲" and rows["这"]["features"] == dict(gain=-8.0, heard=.001)
        assert rows["我"]["intent"] == "ASR_CORRECT_KEEP" and rows["我"]["origin"] == "import"
        assert other.import_(file, lambda row: row)["skipped"] == 2        # the same file again adds nothing
        other.rollback(result["version"] - 1)                              # one step takes the whole import back
        assert not live(other, usable=False)
        file.write_text(lines[0] + "\nnot json\n" + lines[1] + "\n", "utf-8")
        assert other.import_(file, lambda row: row)["skipped"] == 1
        file.write_text(json.dumps(dict(header, version=2)) + "\n", "utf-8")
        with pytest.raises(Newer):
            other.import_(file, lambda row: row)
        file.write_text('{"format":"something else"}\n', "utf-8")
        with pytest.raises(ValueError):
            other.import_(file, lambda row: row)


def test_a_first_version_file_is_upgraded_with_its_samples(tmp_path):
    path = tmp_path / "old.sqlite3"
    db = sqlite3.connect(path, isolation_level=None)
    db.execute("BEGIN")
    samples._v1(db)
    db.execute("PRAGMA user_version=1")
    db.execute("COMMIT")
    db.execute("""INSERT INTO samples(id,dedupe,place,born,decision,intent,polarity,suspect,sound,start_ms,end_ms,language)
                  VALUES('old','d','p',1,'confirm_extra','ASR_INSERTION',1,'这','zhe',1000,1200,'zh')""")
    db.execute("UPDATE meta SET value='1' WHERE key='version'")
    db.close()
    with Store(path) as store:
        assert store.db.execute("PRAGMA user_version").fetchone()[0] == samples.SCHEMA
        assert [r["id"] for r in live(store)] == ["old"] and store.version() == 1
        store.log_shadow([dict(item="i", fit="f", state="ready", probability=.9, verdict="likely_extra")])
        assert store.audio_usage() == dict(clips=0, bytes=0)


def test_a_file_from_a_later_version_is_left_alone(tmp_path):
    path = tmp_path / "newer.sqlite3"
    with Store(path) as store:
        store.put(fields(), decision())
        store.db.execute(f"PRAGMA user_version={samples.SCHEMA + 1}")
    before = path.read_bytes()
    with pytest.raises(Newer):
        Store(path)
    assert path.read_bytes() == before


def test_another_connection_and_another_process_see_the_same_samples(tmp_path):
    path = tmp_path / "shared.sqlite3"
    with Store(path) as first:
        first.put(fields(), decision())
        with Store(path) as second:                          # both open at once
            assert len(live(second)) == 1
            second.put(fields(word="我"), decision())
        assert len(live(first)) == 2
    script = ("import sys,uuid;from twobyteasr.glossary.listen_samples import Store,place_of\n"
              "s=Store(sys.argv[1]);f=dict(place=place_of('x'*64,0,'p'),decision='keep_spoken',intent='ASR_CORRECT_KEEP',"
              "polarity=-1,media='x'*64,start_ms=5,end_ms=9,suspect='他',sound='ta',language='zh')\n"
              "s.put(f,dict(id=uuid.uuid4().hex,decision='keep_spoken',intent='ASR_CORRECT_KEEP',made_by='user'))\n"
              "print(len(s.samples()));s.close()")
    done = subprocess.run([sys.executable, "-X", "utf8", "-c", script, str(path)], cwd=ROOT, capture_output=True,
                          text=True, timeout=120, env=dict(os.environ, PYTHONPATH=str(ROOT)))
    assert done.returncode == 0 and done.stdout.strip() == "3", done.stderr[-2000:]
    with Store(path) as again:                               # reopened after everything was closed
        assert sorted(r["suspect"] for r in live(again)) == ["他", "我", "这"]
    assert not Path(str(path) + "-wal").exists() or Path(str(path) + "-wal").stat().st_size == 0


def test_a_reader_never_creates_the_file(tmp_path):
    with pytest.raises(samples.Missing):
        Store(tmp_path / "absent.sqlite3", create=False)
    assert not (tmp_path / "absent.sqlite3").exists()


def test_shadow_predictions_are_kept_once_and_meet_the_later_answer(store):
    row = dict(item="listen:1", place=fields()["place"], start_ms=26700, suspect="这", project="p1", fit="f@1",
               version=1, state="ready", probability=.91, verdict="likely_extra", basis=dict(samples=50))
    store.log_shadow([row, row, dict(row, item="listen:2", start_ms=90000, probability=.2)])
    assert len(store.shadow()) == 2 and store.shadow(["listen:1"])[0]["basis"] == dict(samples=50)
    store.put(fields(), decision())
    answered = {r["item"]: r["outcome"] for r in store.shadow()}
    assert answered == {"listen:1": "extra", "listen:2": None}
    assert store.shadow_record() == dict(predicted=2, answered=1, agreed=1)


def test_short_sound_is_capped_trimmed_and_purged(store):
    a, _ = store.put(fields(), decision())
    b, _ = store.put(fields(word="我"), decision())
    assert not store.put_audio(a, b"x" * (samples.AUDIO_CLIP_BYTES + 1))
    assert not store.put_audio("missing", b"x" * 10) and not store.put_audio(a, b"")
    assert store.put_audio(a, b"a" * 1000, seconds=.03) and store.put_audio(b, b"b" * 2000)
    assert store.audio(a) == dict(format="pcm_s16le_16k_mono", seconds=.03, data=b"a" * 1000)
    assert store.audio_usage() == dict(clips=2, bytes=3000)
    with store.transaction():
        store._trim_audio(limit=2500)                        # over the total: the oldest clip goes first
    assert store.audio(a) is None and store.audio(b) is not None
    store.put_audio(a, b"a" * 10)
    store.delete(a)
    assert store.audio(a) is None
    assert store.purge_audio() == 1 and store.audio_usage()["clips"] == 0


def test_settings_live_in_the_store_and_count_as_a_change(store):
    state = store.state()
    store.save_settings(dict(enabled=False))
    assert store.settings() == dict(enabled=False) and store.state() != state
    assert store.state()[:2] == state[:2]


def test_a_second_version_file_is_upgraded_with_what_it_knew(tmp_path):
    """The store as the last program left it: switches, undone and taken back answers, a second audio track, a term."""
    path = tmp_path / "second.sqlite3"
    db = sqlite3.connect(path, isolation_level=None)
    db.execute("BEGIN")
    samples._v1(db), samples._v2(db)
    db.execute("PRAGMA user_version=2")

    def sample(name, version, *, place="p:0", valid=1, disabled=0, intent="ASR_INSERTION", project="p1", stream=0, media="p"):
        db.execute("""INSERT INTO samples(id,dedupe,place,born,valid,disabled,decision_id,decision,intent,polarity,suspect,sound,
                      start_ms,end_ms,language,project,stream,media,original,corrected)
                      VALUES(?,?,?,?,?,?,?,'d',?,1,'这','zhe',1000,1200,'zh',?,?,?,'甲','乙')""",
                   (name, "at-" + name, place, version, valid, disabled, "by-" + name, intent, project, stream, media))

    def decided(name, version, state="active", revoked=None, intent="ASR_INSERTION", payload='{"place":"p:0","decision":"d","intent":"ASR_INSERTION","polarity":1}'):
        db.execute("""INSERT INTO decisions(id,dedupe,sample,intent,made_by,learned,state,version,revoked_at,payload)
                      VALUES(?,?,?,?,'user',1,?,?,?,?)""", ("by-" + name, "at-" + name, name, intent, state, version, revoked, payload))
    sample("plain", 1), decided("plain", 1)
    sample("off", 5, disabled=1), decided("off", 2)
    sample("on-again", 7, disabled=0), decided("on-again", 3)
    sample("undone", 8, valid=0), decided("undone", 4, "revoked", 8)
    sample("button", 10, valid=0), decided("button", 9, "revoked", 10)
    sample("term", 11, intent="TERMINOLOGY"), decided("term", 11, intent="TERMINOLOGY")
    sample("track", 12, place="project:p7", project="p7", stream=1, media=""), decided("track", 12)
    for version, action, detail in ((5, "disable", '{"sample":"off"}'), (6, "disable", '{"sample":"on-again"}'),
                                    (7, "enable", '{"sample":"on-again"}'), (8, "revoke", "{}"), (10, "undo", '{"step":9}')):
        db.execute("INSERT INTO versions VALUES(?,0,?,?,0)", (version, action, detail))
    db.execute("UPDATE meta SET value='12' WHERE key='version'")
    db.execute("COMMIT")
    db.close()
    with Store(path) as store:
        assert store.db.execute("PRAGMA user_version").fetchone()[0] == samples.SCHEMA and store.version() == 12
        assert {r["id"] for r in live(store)} == {"plain", "on-again", "term", "track"}
        assert store.sample("track")["place"] == "project:p7:1"
        rows = {r["id"]: r for r in store.db.execute("SELECT * FROM decisions")}
        assert [rows["by-" + n]["off"] for n in ("plain", "off", "on-again")] == [0, 1, 0]
        assert (rows["by-undone"]["state"], rows["by-button"]["state"]) == ("revoked", "withdrawn")
        assert store.restore("by-undone") and not store.restore("by-button")
        assert [(token, stands, row["id"]) for token, stands, row in store.offers()] == [(samples.offer_token("by-term"), True, "term")]
        assert store.suggestions() == []


def test_a_failed_upgrade_leaves_the_file_as_it_was(tmp_path, monkeypatch):
    path = tmp_path / "second.sqlite3"
    db = sqlite3.connect(path, isolation_level=None)
    samples._v1(db), samples._v2(db)
    db.execute("PRAGMA user_version=2")
    db.close()

    def fails(db):
        samples._v3(db)
        raise sqlite3.OperationalError("disk full")
    with monkeypatch.context() as patch:
        patch.setattr(samples, "_STEPS", (samples._v1, samples._v2, fails))
        with pytest.raises(sqlite3.OperationalError):
            Store(path)
    db = sqlite3.connect(path)
    assert db.execute("PRAGMA user_version").fetchone()[0] == 2
    assert not db.execute("SELECT 1 FROM sqlite_master WHERE name='suggestions'").fetchall()
    db.close()
    with Store(path) as store:
        assert store.suggestions() == []
