"""Replay using HANDOFF_SEED. All faults are confined to pytest temp files."""
import json
import os
import random
import sqlite3

import pytest

from tests.test_unified_document import session
from twobyteasr.projects.unified_background import capture_background
from twobyteasr.projects.version_vault import Vault, DEFAULTS, check_catalog
from twobyteasr.timeline.studio_commands import SetCueFieldsCommand


def test_index_and_shared_data_failure(session,tmp_path):
    page,p,_=session
    vault=Vault(tmp_path)
    keys=[]
    for i in range(3):
        page.undo_stack.push(SetCueFieldsCommand(p,"a",{"text":str(i)},"edit"))
        key=vault.capture(capture_background(page,p,i,storage=True),"project","edit")
        vault.safeguard(key)
        keys.append(key)
    with vault.connect(True) as db:
        shared=db.execute("SELECT k FROM refs GROUP BY k HAVING count(*)=3 LIMIT 1").fetchone()[0]
        db.execute("UPDATE blocks SET data=x'00' WHERE k=?",(shared,))
        db.execute("DELETE FROM refs WHERE id=? AND k=?",(keys[0],shared))
    with pytest.raises(ValueError):
        vault.prune(dict(DEFAULTS,count=1))
    for i,key in enumerate(keys):
        _,data,reserve=vault.recover(key)
        assert reserve and data["cues"][0]["text"]==str(i)
    with vault.file.open("r+b") as f:
        f.write(b"damaged index")
    assert len(vault.available())==3
    assert all(vault.recover(k)[2] for k in keys)


def test_random_catalog(session,tmp_path):
    page,p,_=session
    seed=int(os.environ.get("HANDOFF_SEED","8122602"))
    rng=random.Random(seed)
    vault=Vault(tmp_path)
    pinned=set()
    trace=[]
    for i in range(40):
        op=rng.choice(["save","save","undo","redo","pin","prune"])
        trace.append(op)
        if op=="save" or not vault.list():
            page.undo_stack.push(SetCueFieldsCommand(p,"a",{"text":str(i)},"edit"))
            name=rng.choice(["one","two"])
            key=vault.capture(capture_background(page,p,i,storage=True),name,str(i))
            vault.safeguard(key)
        elif op=="pin":
            key=rng.choice(vault.list())["id"]
            vault.protect(key,key not in pinned)
            pinned.symmetric_difference_update([key])
        elif op=="prune":
            vault.prune(dict(DEFAULTS,count=2))
        elif op=="undo":
            page.undo_stack.undo()
        else:
            page.undo_stack.redo()
        for store in (vault,vault.standby()):
            with store.connect() as db:
                check_catalog(db)
                assert not db.execute("SELECT k FROM blocks EXCEPT SELECT k FROM refs").fetchall(),(seed,trace)
            assert pinned=={r["id"] for r in store.list() if r["pinned"]},(seed,trace)
        assert vault.list()==vault.standby().list(),(seed,trace)
    for r in vault.list():
        assert vault.read(r["id"])[1]["cues"][0]["text"]==r["title"],(seed,trace)


@pytest.mark.parametrize("damaged", ["primary", "standby"])
def test_bad_reference_stops_both_catalogs_before_pruning(session, tmp_path, damaged):
    page, project, _ = session
    vault = Vault(tmp_path)
    primary = vault.capture(capture_background(page, project, 0, storage=True), "test", "first")
    vault.safeguard(primary)
    latest = vault.archive(vault.read(primary)[0], "test", "edit", "last")
    vault.safeguard(latest)
    reserve = vault.standby()
    before = vault.list()
    assert len(before) == 2 and before == reserve.list()
    target = reserve if damaged == "standby" else vault
    with target.connect(True) as db:
        db.execute("DELETE FROM refs WHERE id=?", (latest,))
    with pytest.raises(ValueError, match="引用"):
        vault.prune(dict(DEFAULTS, count=1))
    assert vault.list() == reserve.list() == before
    assert vault.read(primary) == reserve.read(primary)
