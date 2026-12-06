"""Scoped claim lookup and one compatible JSON publication per reviewed operation."""
from contextlib import closing
from pathlib import Path
import os
import sqlite3
import time

from .learning_review import storage_lock
from .query_index import cache_file
from .terminology import mapping_is_confirmed
from ..storage.guarded_publish import protect, UNSPECIFIED


def commit(legacy, library, proposals, *, learning=False, origin="批量导入", expected=UNSPECIFIED, outcomes=None):
    # A damaged or locked derived DB cannot own a user edit. Retry from
    # the original JSON in memory only if publication has not happened.
    records = tuple(proposals)
    with storage_lock(legacy.LEARNED_TERMS_PATH), protect(legacy.LEARNED_TERMS_PATH) as guard:
        base = guard[1]
        receipts = []
        for cache in (True, False):
            receipts.clear()
            published = []
            try:
                count = _commit(legacy, library, records, guard, cache, published,
                                learning, origin, expected, receipts if outcomes is not None else None)
            except sqlite3.Error as exc:
                if published:
                    count = published[0]
                elif cache and guard[1] == base:
                    continue
                else:
                    raise OSError("无法建立词库写入事务") from exc
            if outcomes is not None:
                outcomes.extend(receipts)
            return count


def _commit(legacy, library, proposals, guard, cache, published, learning, origin, expected, outcomes):
    path = Path(legacy.LEARNED_TERMS_PATH)
    if expected is not UNSPECIFIED and expected != guard[1]:
        raise ValueError("预览后词库已在别处修改，请重新读取后再导入")
    payload = legacy.load_learned_term_payload(strict=True)
    games = payload.setdefault("games", {})
    key = legacy._glossary_entry_key(library, games) if learning else legacy._glossary_write_key(library, games)
    if not key:
        raise ValueError("目标词库不存在，请重新选择")
    if not learning:
        payload["schema"] = max(2, int(payload.get("schema",1) or 1))
        payload["hidden_profile_ids"] = [str(x) for x in payload.get("hidden_profile_ids",())
                                         if str(x).strip() and str(x) != key]
    entry = games.setdefault(key, {"game":legacy.canonicalize_runtime_game_name(library),"mappings":[]})
    records = entry.setdefault("mappings", [])
    db_path = cache_file(path, key).with_suffix(".claims.sqlite")
    if cache:
        try:
            db_path.parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            cache = False
    with closing(sqlite3.connect(db_path if cache else ":memory:")) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript("""
            CREATE TABLE IF NOT EXISTS version(id INTEGER PRIMARY KEY, source BLOB);
            CREATE TABLE IF NOT EXISTS coverage(field TEXT,key TEXT,PRIMARY KEY(field,key)) WITHOUT ROWID;
            CREATE TABLE IF NOT EXISTS claim(pos INTEGER PRIMARY KEY, alias TEXT, target TEXT, confirmed INTEGER);
            CREATE INDEX IF NOT EXISTS by_alias ON claim(alias,confirmed);
            CREATE INDEX IF NOT EXISTS by_target ON claim(target,confirmed);
        """)
        with db:
            db.execute("BEGIN IMMEDIATE")
            version = db.execute("SELECT source FROM version WHERE id=1").fetchone()
            if version != (guard[1],):
                db.execute("DELETE FROM claim")
                db.execute("DELETE FROM coverage")
            proposals = tuple(proposals)
            requested = {(field, legacy.clean_glossary_term(row.get(field,"")).casefold())
                         for row in proposals for field in ("from","to")}
            missing = {(f,k) for f,k in requested if not db.execute(
                "SELECT 1 FROM coverage WHERE field=? AND key=?", (f,k)).fetchone()}
            if missing:
                aliases = {k for f,k in missing if f=="from"}
                targets = {k for f,k in missing if f=="to"}
                def relevant():
                    for i,row in enumerate(records):
                        alias, target = str(row.get("from","")).casefold(), str(row.get("to","")).casefold()
                        if alias in aliases or target in targets:
                            confirmed = mapping_is_confirmed(row, inferred_manual=
                                legacy.learned_mapping_provenance(row) == "user_confirmed")
                            yield i,alias,target,confirmed
                db.executemany("INSERT OR REPLACE INTO claim VALUES(?,?,?,?)", relevant())
                db.executemany("INSERT INTO coverage VALUES(?,?)",missing)
            added = 0
            for proposal in proposals:
                try:
                    alias = legacy.clean_glossary_term(proposal.get("from",""))
                    target = legacy.clean_glossary_term(proposal.get("to",""))
                    if not alias or not target:
                        raise ValueError("规范词和误识别写法不能为空")
                    a, t = alias.casefold(), target.casefold()
                    prior = db.execute("SELECT pos,confirmed FROM claim WHERE alias=? ORDER BY pos",(a,)).fetchall()
                    same = False
                    for pos,confirmed in prior:
                        if confirmed:
                            if records[pos]["to"].casefold() != t:
                                raise ValueError(f"别名冲突：{alias} 已指向 {records[pos]['to']}")
                            same = True
                    if same:
                        if outcomes is not None:
                            outcomes.append("exists")
                        continue
                    owners = [records[pos] for pos, in db.execute("SELECT pos FROM claim WHERE target=? AND confirmed=1",(t,))]
                    spellings = {row["to"] for row in owners}
                    if learning and len(spellings)>1:
                        raise ValueError("规范词已有不同大小写，请先处理词库冲突")
                    if len(spellings)==1:
                        target = next(iter(spellings))
                except ValueError as exc:
                    if outcomes is None:
                        raise
                    outcomes.append(exc)
                    continue
                category = proposal.get("category","其他")
                if learning:
                    pos = next((pos for pos,_ in prior if records[pos].get("from")==alias and records[pos].get("to")==target),len(records))
                    row = records[pos] if pos<len(records) else {"from":alias,"to":target}
                    row.update(confirmed=True,provenance="user_confirmed",confirmation_action="learning_review",
                               review_status="accepted",origin=proposal.get("origin",origin),category=category,
                               updated=time.strftime("%Y-%m-%d"),verification="user_review")
                    if owners:
                        for field,default in (("correction_enabled",True),("emphasis_enabled",False)):
                            row[field] = all(bool(owner.get(field,default)) for owner in owners)
                else:
                    pos = len(records)
                    row = {"from":alias,"to":target,"reason":"手动添加","sources":["user_manual"],
                           "verification":"user_manual","confirmed":True,"provenance":"user_confirmed",
                           "category":legacy.clean_subtitle_text(category) or "其他","origin":origin,
                           "confirmation_action":"add","updated":time.strftime("%Y-%m-%d")}
                if pos==len(records):
                    records.append(row)
                db.execute("INSERT OR REPLACE INTO claim VALUES(?,?,?,1)",(pos,a,t))
                legacy._touch_glossary_entry(entry,key)
                added += 1
                if outcomes is not None:
                    outcomes.append("saved")
            if added:
                path.parent.mkdir(parents=True,exist_ok=True)
                legacy.atomic_write_json(os.fspath(path),payload)
                published.append(added)
            db.execute("INSERT OR REPLACE INTO version VALUES(1,?)",(guard[1],))
            return added
