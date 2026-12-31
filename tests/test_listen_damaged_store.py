"""A learning store cut to nothing: recognition holds every word, the page says it, and only a person starts afresh."""
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

from tests.test_listen_learning import ctx, extra, item, keep, own_store, runtime   # noqa: F401 - fixture
from twobyteasr.glossary import listen_learning as learning, listen_learning_ui as page, listen_samples as samples

ROOT = Path(__file__).resolve().parents[1]
WORD = dict(suffix="我", kind="final_word", context="协议", after="", start=1., end=1.2)


def cut(target):
    """The file is there with no bytes: what a full disk or a broken copy leaves behind."""
    learning.shutdown()
    for suffix in ("-wal", "-shm"):
        Path(f"{target}{suffix}").unlink(missing_ok=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"")


def holds_everything():
    known = learning.for_recording(runtime(1))
    return (known is not None and not known.readable and known.protects_word(1., 1.2, "我") and known.review_only(WORD)
            and not known.confirmed_extra(1., 1.2, "我"))


def test_a_store_that_never_existed_starts_as_before(own_store):
    assert not own_store.exists() and learning.for_recording(runtime(1)) is None
    counts = learning.stats()
    assert counts["readable"] and counts["problem"] == learning.problem() == "" and counts["samples"] == 0
    assert not own_store.exists()                               # looking creates nothing
    assert learning.record(keep(), item=item(), context=ctx())["learned"] and own_store.stat().st_size > 0


def test_an_emptied_store_holds_every_word_back(own_store):
    learning.record(keep(), item=item(), context=ctx())
    cut(own_store)
    assert holds_everything()
    counts = learning.stats()
    assert not counts["readable"] and counts["problem"] == learning.problem() == "damaged"
    out = learning.record(extra(), item=item(), context=ctx())
    assert not out["learned"] and out["reason"] == "unreadable"
    assert own_store.stat().st_size == 0                        # nothing quietly made a new one in its place
    assert learning.settings() == learning.DEFAULTS and learning.advise([item()], ctx())[item()["id"]]["rank_delta"] == 0.
    with pytest.raises(ValueError):
        learning.undo_recent()                                  # the page shows the reason
    assert holds_everything()


def test_a_store_emptied_while_the_program_has_it_open(own_store):
    learning.record(keep(), item=item(), context=ctx())
    assert learning.for_recording(runtime(1)).readable
    try:
        with open(own_store, "r+b") as stream:
            stream.truncate(0)
    except OSError:
        pytest.skip("this system does not let another program cut an open file")
    assert holds_everything() and learning.problem() == "damaged"


def test_a_file_that_was_never_finished_is_damaged_too(own_store):
    own_store.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(own_store)
    db.execute("CREATE TABLE left_over(x)")
    db.commit()
    db.close()
    assert holds_everything() and learning.problem() == "damaged"


def test_creating_the_store_never_leaves_an_empty_file_behind(tmp_path, monkeypatch):
    def fails(db):
        raise sqlite3.OperationalError("disk full")
    monkeypatch.setattr(samples, "_v3", fails)
    monkeypatch.setattr(samples, "_STEPS", tuple(getattr(samples, f"_v{i}") for i in range(1, samples.SCHEMA + 1)))
    with pytest.raises(sqlite3.OperationalError):
        samples.Store(tmp_path / "listen.sqlite3")
    assert list(tmp_path.iterdir()) == []


def test_two_programs_creating_the_store_at_once_both_get_it(tmp_path):
    target = tmp_path / "listen.sqlite3"
    code = ("import sys; from twobyteasr.glossary.listen_samples import Store\n"
            "with Store(sys.argv[1]) as s: print(s.epoch())")
    runs = [subprocess.Popen([sys.executable, "-X", "utf8", "-c", code, str(target)], cwd=ROOT, stdout=subprocess.PIPE, text=True)
            for _ in range(4)]
    epochs = [run.communicate(timeout=60)[0].strip() for run in runs]
    assert all(run.returncode == 0 for run in runs) and epochs[0] and len(set(epochs)) == 1
    assert [p.name for p in tmp_path.iterdir() if not p.name.startswith("listen.sqlite3")] == []


def test_starting_afresh_is_the_persons_choice_and_keeps_the_damaged_file(own_store):
    learning.record(keep(), item=item(), context=ctx())
    with pytest.raises(ValueError):
        learning.start_fresh()                                  # a store that reads well is not thrown away
    assert learning.stats()["samples"] == 1
    learning.shutdown()
    own_store.write_bytes(b"broken" * 400)
    kept = Path(learning.start_fresh())
    assert kept.parent == own_store.parent and kept.read_bytes() == b"broken" * 400
    counts = learning.stats()
    assert counts["readable"] and counts["samples"] == 0 and learning.for_recording(runtime(1)) is None
    assert learning.record(keep(), item=item(), context=ctx())["learned"]
    learning.clear()                                            # 「清空」 means what was put aside as well
    assert not kept.exists()


def test_a_store_of_a_later_program_is_not_replaced(own_store):
    learning.record(keep(), item=item(), context=ctx())
    learning.shutdown()
    with samples.Store(own_store) as store:
        store.db.execute(f"PRAGMA user_version={samples.SCHEMA + 1}")
    assert holds_everything() and learning.problem() == "newer"
    with pytest.raises(ValueError):
        learning.start_fresh()


def test_the_page_says_it_and_offers_an_empty_store(own_store, monkeypatch):
    from PySide6.QtWidgets import QApplication, QMessageBox
    app = QApplication.instance() or QApplication([])           # noqa: F841 - kept alive for the widgets
    cut(own_store)
    panel = page.PersonalPanel(None, path=own_store)
    assert "学习样本库打不开" in panel.counts.text() and "已损坏或被清空" in panel.counts.text()
    assert not panel.fresh.isHidden()
    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a) or QMessageBox.StandardButton.No)
    panel.fresh.click()
    assert len(asked) == 1 and holds_everything() and own_store.stat().st_size == 0        # No: nothing changed
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    panel.fresh.click()
    assert panel.fresh.isHidden() and "已换成空的样本库" in panel.notice.text() and learning.stats()["readable"]
    panel.deleteLater()


def test_the_page_offers_nothing_of_the_kind_for_a_good_store(own_store):
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])           # noqa: F841
    panel = page.PersonalPanel(None, path=own_store)
    assert panel.fresh.isHidden()
    panel.deleteLater()
