"""Local adaptive recognition memory. One Store per worker, never a QWidget or project.

SQLite transactions are the publication boundary. An epoch fences stale async writes;
a revision invalidates predictions on changes to rules, contexts or consent.
"""
from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from .adaptive_intent import (DEFAULTS, KINDS, PUNCT, SOUND, TEXT, SAFE_ORIGINS, VERSION, WORD_SLACK_MS,
                              applies, classify, clean, digest, last_word, learning_scope, listed_word,
                              normalized_scope, phrase, settings_patch)


def path_for_memory():
    from ..runtime_paths import user_data_root
    return Path(user_data_root()) / "adaptive-asr" / "memory.sqlite3"


def dumps(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False)


def now():
    return int(time.time())


class Outdated(ValueError):
    pass


# Process-local fast invalidation for hot paths such as legal split scoring.
# A worker still checks the persisted fence before sending or committing.
_change_token = 0


def change_token():
    return _change_token


class Store:
    def __init__(self,path=None):
        self.path=Path(path) if path is not None else path_for_memory()
        self.path.parent.mkdir(parents=True,exist_ok=True)
        from .memory_copies import put_back_if_gone
        put_back_if_gone(self.path)
        self.db=sqlite3.connect(self.path,timeout=.65,isolation_level=None)
        self.db.row_factory=sqlite3.Row
        try:
            self.db.execute("PRAGMA foreign_keys=ON")
            self.db.execute("PRAGMA secure_delete=ON")
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("PRAGMA synchronous=FULL")
            self._migrate()
        except BaseException:
            self.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self,*_):
        self.close()

    def close(self):
        self.db.close()

    @contextmanager
    def transaction(self,expected=None,*,write=True):
        self.db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        try:
            if expected is not None:
                current=self.settings()
                if any(current[k]!=expected[k] for k in ("epoch","revision") if k in expected):
                    raise Outdated("记忆或应用设置已更新，请刷新。")
            self._invalidate=False
            yield self.db
            self.db.commit()
            if self._invalidate:
                global _change_token
                _change_token+=1
        except BaseException:
            self.db.rollback()
            raise

    def _migrate(self):
        version=self.db.execute("PRAGMA user_version").fetchone()[0]
        if version>2:
            raise ValueError("记忆数据库版本较新，未改动原内容。")
        if version==2:
            for table in ("config","rules","events","applications","imports","ignored","profiles"):
                self.db.execute(f"SELECT 1 FROM {table} LIMIT 0")
            return
        with self.transaction() as db:
            for sql in (
                "CREATE TABLE IF NOT EXISTS config(id INTEGER PRIMARY KEY CHECK(id=1), epoch TEXT, revision INTEGER, data TEXT)",
                """CREATE TABLE IF NOT EXISTS rules(
                    id TEXT PRIMARY KEY, source TEXT NOT NULL, target TEXT NOT NULL, kind TEXT NOT NULL,
                    scope TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'active', confirmed INTEGER DEFAULT 0,
                    positive INTEGER DEFAULT 0, negative INTEGER DEFAULT 0, direct INTEGER DEFAULT 0,
                    supported INTEGER DEFAULT 0, created INTEGER NOT NULL, updated INTEGER NOT NULL,
                    version INTEGER NOT NULL DEFAULT 1, UNIQUE(source,target,kind,scope))""",
                """CREATE TABLE IF NOT EXISTS events(
                    id TEXT PRIMARY KEY, rule TEXT REFERENCES rules(id) ON DELETE CASCADE,
                    project TEXT, media TEXT, cue TEXT, node TEXT, origin TEXT, action TEXT, intent TEXT,
                    start_ms INTEGER, end_ms INTEGER, vote INTEGER, explicit INTEGER, support INTEGER,
                    active INTEGER DEFAULT 1, details TEXT, batch TEXT, created INTEGER)""",
                """CREATE TABLE IF NOT EXISTS applications(
                    id TEXT PRIMARY KEY, rule TEXT REFERENCES rules(id) ON DELETE CASCADE, job TEXT,
                    media TEXT, project TEXT, cue TEXT, start_ms INTEGER, end_ms INTEGER, before_text TEXT,
                    after_text TEXT, reason TEXT, policy TEXT, outcome TEXT, created INTEGER, version INTEGER)""",
                "CREATE INDEX IF NOT EXISTS rule_scope ON rules(scope,updated DESC)",
                "CREATE INDEX IF NOT EXISTS rule_prefix ON rules(substr(source,1,2),status)",
                "CREATE INDEX IF NOT EXISTS rule_kind ON rules(kind,status)",
                "CREATE INDEX IF NOT EXISTS event_node ON events(project,node)",
                "CREATE INDEX IF NOT EXISTS event_rule ON events(rule,active,media)",
                "CREATE INDEX IF NOT EXISTS event_address ON events(media,start_ms,end_ms)",
                "CREATE INDEX IF NOT EXISTS event_import ON events(batch)",
                "CREATE INDEX IF NOT EXISTS event_cue ON events(project,cue,active,created)",
                "CREATE INDEX IF NOT EXISTS application_lookup ON applications(job,cue)",
                "CREATE INDEX IF NOT EXISTS application_rule ON applications(rule,created)",
                "CREATE INDEX IF NOT EXISTS application_media ON applications(media,start_ms,created)",
                "CREATE TABLE IF NOT EXISTS imports(id TEXT PRIMARY KEY, created INTEGER, kind TEXT, count INTEGER)",
                "CREATE TABLE IF NOT EXISTS profiles(project TEXT PRIMARY KEY, data TEXT NOT NULL)",
                "CREATE TABLE IF NOT EXISTS ignored(project TEXT, cue TEXT, PRIMARY KEY(project,cue))",
            ):
                db.execute(sql)
            db.execute("INSERT OR IGNORE INTO config VALUES(1,?,0,'{}')",(uuid.uuid4().hex,))
            db.execute("PRAGMA user_version=2")

    def settings(self):
        r=self.db.execute("SELECT * FROM config WHERE id=1").fetchone()
        return dict(DEFAULTS,**settings_patch(json.loads(r["data"])),epoch=r["epoch"],revision=r["revision"])

    def _bump(self, *, fence=False):
        self._invalidate=True
        if fence:
            self.db.execute("UPDATE config SET epoch=?,revision=revision+1",(uuid.uuid4().hex,))
        else:
            self.db.execute("UPDATE config SET revision=revision+1")

    def configure(self, patch):
        with self.transaction() as db:
            values={**self.settings(),**settings_patch(patch)}
            db.execute("UPDATE config SET data=?",(dumps(settings_patch(values)),))
            self._bump(fence=True)
        self._copies_too()
        return self.settings()

    def _copies_too(self):
        from .memory_copies import after_removal
        after_removal(self.db,self.path)

    def profile(self,project):
        if not project:
            return {}
        row=self.db.execute("SELECT data FROM profiles WHERE project=?",(project,)).fetchone()
        return json.loads(row[0]) if row else {}

    def bind(self,project,values,*,expected,automatic=False):
        if not project:
            raise ValueError("此工程还没有稳定标识。")
        with self.transaction(expected) as db:
            if self.settings()["mode"]=="off":
                return False
            fields={k:values.get(k,"") for k in ("game","streamer","series")}
            fields=settings_patch(fields)
            if automatic:
                db.execute("INSERT OR IGNORE INTO profiles VALUES(?,?)",(project,dumps(fields)))
            else:
                db.execute("INSERT OR REPLACE INTO profiles VALUES(?,?)",(project,dumps(fields)))
                self._bump(fence=True)
        return True

    def _recount(self,ids):
        for rid in set(ids)-{None,""}:
            counts=self.db.execute("""
                SELECT count(DISTINCT CASE WHEN vote>0 AND media!='' THEN media END),
                       count(DISTINCT CASE WHEN vote<0 THEN coalesce(nullif(media,''),project) END),
                       count(DISTINCT CASE WHEN vote>0 AND explicit=1 AND media!='' THEN media END),
                       count(DISTINCT CASE WHEN vote>0 AND support=1 AND media!='' THEN media END)
                FROM events WHERE rule=? AND active=1""",(rid,)).fetchone()
            self.db.execute("""UPDATE rules SET positive=?,negative=?,direct=?,supported=?,
                               updated=?,version=version+1 WHERE id=?""",(*counts,now(),rid))

    @staticmethod
    def grade(row):
        n=row["positive"]
        if row["status"]!="active" or row["negative"] or n==0:
            return 0
        if n>=3 and (row["confirmed"] or row["direct"]>=2) and (row["supported"] or row["direct"]>=2):
            return 3
        if row["confirmed"] or row["direct"] or (n>=2 and row["supported"]):
            return 2
        return 1 if n>=2 else 0

    def _rule(self,source,target,kind,scope):
        values=(source,target,kind,dumps(scope))
        self.db.execute("""INSERT OR IGNORE INTO rules(id,source,target,kind,scope,created,updated)
                        VALUES(?,?,?,?,?,?,?)""",(uuid.uuid4().hex,*values,now(),now()))
        return self.db.execute("SELECT id FROM rules WHERE source=? AND target=? AND kind=? AND scope=?",values).fetchone()[0]

    @staticmethod
    def _final_words(item):
        """The lent list. Only a changed last word gets here, so other edits never decode the evidence."""
        rows=item.get("_final_words")
        if rows is None or isinstance(rows,list):
            return rows
        try:
            from ..projects.studio_revisions import thaw_json
            return (thaw_json(rows) or {}).get("final_words")
        except Exception:
            return None  # an unreadable attachment must not lose the edit

    def _last_word(self,item,kind,before,after,explicit,start,end):
        """(kind, details) of an edit that says something about a line's last word; details is None if none does.

        A person may cut a real last word to shorten a line. The cut speaks about recognition only
        when the program itself had doubts about that word, or the person said so. A word that was
        put back or confirmed is right in any case.
        """
        origin,action=item.get("origin","system"),item.get("action","text")
        kept=action=="keep"
        if kept:
            text=PUNCT.sub("",before)
            changed=(text[-1:],"kept") if len(text)>1 and origin=="user_edit" else None
        else:
            changed=last_word(before,after) if origin in SAFE_ORIGINS|{"restore"} or action=="candidate" else None
        if changed is None:
            return kind,None
        word,edit=changed
        line=PUNCT.sub("",after if edit=="cut" else before)[:-1 if kept else None]
        entry=listed_word(self._final_words(item),word,line,start,end)
        doubt=entry["action"] if entry else "explicit" if explicit else ""
        if edit=="cut":
            if kind in ("tail","shorten") and not explicit:
                kind="tail" if entry and origin=="user_edit" else "shorten"
            if kind!="tail":
                return kind,None
        elif kept:
            if doubt not in ("review","voice"):
                return kind,None
            kind="speech"
        elif kind in ("omission","rewrite","unknown"):
            kind="omission"
        else:
            return kind,None
        low,high=((round(entry["start"]*1000),round(entry["end"]*1000)) if entry else
                  (max(start,end-WORD_SLACK_MS),end+WORD_SLACK_MS))
        return kind,dict(word=word,word_edit=edit,word_doubt=doubt,word_start_ms=low,word_end_ms=high,
                         **{k:clean(item[k],128) for k in ("streamer","game","provider") if item.get(k)})

    def _record(self,item,settings,batch):
        project,media,cue,node=(str(item.get(k,""))[:128] for k in ("project","media","cue","node"))
        if not project or not node or not cue:
            return None
        origin,action=item.get("origin","system"),item.get("action","text")
        explicit=origin=="explicit"
        if origin!="history":
            item={**item,**self.profile(project)}
        if self.db.execute("SELECT 1 FROM ignored WHERE project=? AND cue=?",(project,cue)).fetchone():
            if not explicit:
                return None
            self.db.execute("DELETE FROM ignored WHERE project=? AND cue=?",(project,cue))
        before,after=(clean(item.get(k),256) for k in ("before","after"))
        if (item.get("before") and not before) or (item.get("after") and not after):
            return None
        kind=classify(before,after,action,item.get("kind","") if explicit else "")
        start,end=(int(item.get(k,0)) for k in ("start_ms","end_ms"))
        if start<0 or end<start:
            return None
        kind,word=self._last_word(item,kind,before,after,explicit,start,end)
        if action=="keep" and not word:
            return None  # confirming a line nobody doubted says nothing
        source,target=phrase(before,after,kind)
        scope=normalized_scope(item["scope"]) if explicit and "scope" in item else learning_scope(settings,item)
        if not scope and not explicit:
            return None
        eid=digest(project,node,cue,action)
        if self.db.execute("SELECT 1 FROM events WHERE id=?",(eid,)).fetchone():
            return None
        rid=None
        vote=0
        # A reversion of a suggestion or auto-edit is a counterexample to the
        # same rule, never a new rule in the opposite direction.
        application=None
        related_receipt=False
        job=str(item.get("job",""))
        if origin in ("user_edit","explicit","history") and action in ("text","replace") and before!=after:
            # Don't attach a stale take, clock or edited rule to a new cue.
            matches=self.db.execute("""SELECT a.*,r.source,r.target,r.scope FROM applications a
                JOIN rules r ON r.id=a.rule
                WHERE a.cue=? AND ((a.project=? AND (?='' OR a.job=?)) OR (a.job=? AND a.job!=''))
                AND ((a.outcome='applied' AND a.before_text=? AND a.after_text=?)
                 OR (a.outcome IN ('shadow','suggested') AND a.before_text=? AND a.after_text=?))
                ORDER BY a.rowid DESC LIMIT 2""",(cue,project,job,job,job,after,before,before,after)).fetchall()
            # A drifted clock is not proof either way. Do not create a
            # new positive reverse rule merely because correlation failed.
            related_receipt=bool(matches)
            if (len(matches)==1 and media and matches[0]["media"]==media and
                    matches[0]["start_ms"]==item.get("timeline_start_ms",start) and
                    matches[0]["end_ms"]==item.get("timeline_end_ms",end)):
                receipt=matches[0]
                # Vote counts advance rule.version as well. Compare the
                # actual spelling change, not that moving counter, and do
                # not let a conflicting binding vote for another profile.
                definition=json.loads(receipt["scope"])
                context_ok=all(not item.get(k) or item[k]==v for k,v in definition.items())
                source_text=receipt["before_text"]
                original=receipt["source"]
                if (context_ok and original and source_text.count(original)==1 and
                        source_text.replace(original,receipt["target"],1)==receipt["after_text"]):
                    application=receipt
        if application and application["outcome"]=="applied":
            rid,vote=application["rule"],-1
        elif application:
            rid,vote=application["rule"],1
        elif word and word["word_edit"]!="cut" and (row:=self.db.execute(
                "SELECT id FROM rules WHERE kind='tail' AND scope=? AND source=?",
                (dumps(scope),after if word["word_edit"]=="back" else before)).fetchone()):
            # The word this rule calls invented was right after all.
            rid,vote=row[0],-1
        elif (not related_receipt and origin in SAFE_ORIGINS and (kind in TEXT or kind in ("tail","boundary","omission") or
                                         (kind in SOUND and explicit))):
            if kind=="boundary":
                source,target=action,""
            if kind in SOUND:
                source,target=clean(before),""
                # Explicit reclassification supersedes prior labels for this
                # source interval. A stale lyric label must never resurface.
                affected=set()
                for r in self.db.execute("""SELECT id,rule FROM events WHERE active=1 AND project=?
                        AND media=? AND cue=? AND explicit=1 AND intent IN
                        ('speech','exclude','game_voice','singalong','lyrics')""",(project,media,cue)):
                    affected.add(r["rule"])
                    self.db.execute("DELETE FROM events WHERE id=?",(r["id"],))
                self._recount(affected)
            if source and (target or kind in SOUND or kind=="boundary"):
                rid=self._rule(source,target,kind,scope)
                vote=1
        # Only retain local excerpt data for learnable observations. No paths,
        # full transcripts, role prompts, raw responses or waveform buffers.
        details={k:clean(item.get(k),64) for k in ("language","model","speaker","context","reference") if item.get(k)}
        if rid and kind in TEXT|{"tail","omission"}:
            details.update(before=source[:64],after=target[:64])
        for key in ("audio_stream","pause_ms","chars","duration_ms","level_db","pitch_change","contrast_db","speed","split_at"):
            value=item.get(key)
            if type(value) in (int,float) and -1e8<value<1e8:
                details[key]=round(value,3)
        if item.get("edge"):
            details["edge"]=clean(item["edge"],16)
        if application:
            details["application"]=application["id"]
        if origin not in SAFE_ORIGINS:
            details={k:details[k] for k in ("language","model") if k in details}
        if word:
            details.update(word)
        if kind=="boundary" and origin in ("user_edit","explicit"):
            details["by_hand"]=1  # older versions stored the AI's own line breaks as user edits
        details["version"]=VERSION
        independent=item.get("independent_match")
        if item.get("_evidence") and rid and origin=="user_edit":
            import marshal
            from .adaptive_intent import independent_match
            independent=independent_match(marshal.loads(item["_evidence"]),before,after,start,end)
        if independent:
            details["independent_model"]=clean(independent,64)
        support=int(bool(independent or item.get("acoustic_verified")))
        self.db.execute("""INSERT INTO events(id,rule,project,media,cue,node,origin,action,intent,start_ms,end_ms,
            vote,explicit,support,details,batch,created) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (eid,rid,project,media,cue,node,origin,action,kind,start,end,vote,int(explicit),support,dumps(details),batch,now()))
        return rid or ""

    def record(self, items, *, expected=None, batch=""):
        with self.transaction(expected) as db:
            settings=self.settings()
            if settings["mode"]=="off" or not settings["learn"]:
                return 0
            touched=[]
            superseded=set()
            for item in items:
                if (item.get("supersedes") and item.get("origin")=="user_edit"
                        and item.get("action")=="text" and not batch):
                    previous=digest(item["project"],item["supersedes"],item["cue"],"text")
                    existing=db.execute("SELECT rule FROM events WHERE id=? AND origin='user_edit'",
                                        (previous,)).fetchone()
                    if existing:
                        db.execute("DELETE FROM events WHERE id=?",(previous,))
                        superseded.add(existing["rule"])
                    if item.get("before")==item.get("after"):
                        continue
                rid=self._record(item,settings,batch)
                if rid is not None:
                    touched.append(rid)
            self._recount(set(touched)|superseded)
            for rid in superseded:
                db.execute("""DELETE FROM rules WHERE id=? AND confirmed=0 AND status='active'
                              AND NOT EXISTS(SELECT 1 FROM events WHERE rule=?)
                              AND NOT EXISTS(SELECT 1 FROM applications WHERE rule=?)""",(rid,rid,rid))
            if batch and touched:
                db.execute("INSERT OR REPLACE INTO imports VALUES(?,?,?,?)",(batch,now(),"history",len(touched)))
            if touched or superseded:
                self._bump()
            return len(touched)

    def move(self,project,off,on,*,expected=None):
        """Undo/redo follows the actual branch head, not the Qt stack depth."""
        with self.transaction(expected) as db:
            ids=set()
            for nodes,active in ((off,0),(on,1)):
                for node in nodes:
                    params=(project,node)
                    ids.update(r[0] for r in db.execute("SELECT rule FROM events WHERE project=? AND node=?",params))
                    db.execute("UPDATE events SET active=? WHERE project=? AND node=?",(active,*params))
            if ids:
                self._recount(ids)
                self._bump()

    def ignore(self,project,cue):
        with self.transaction() as db:
            keys=(project,cue)
            db.execute("INSERT OR IGNORE INTO ignored VALUES(?,?)",keys)
            ids=[row[0] for row in db.execute("SELECT rule FROM events WHERE project=? AND cue=?",keys)]
            db.execute("DELETE FROM events WHERE project=? AND cue=?",keys)
            self._recount(ids)
            self._bump(fence=True)

    @staticmethod
    def _application_id(row):
        # A retried window can reuse all logical IDs with different
        # evidence. Its predecessor must never publish or delete this row.
        return digest(row["job"], row["project"], row["cue"], row["rule"],
                      row["outcome"], row["version"], row["media"],
                      row["start_ms"], row["end_ms"], row["before_text"], row["after_text"])

    def stage_applications(self,rows,expected):
        # A pending row belongs to one attempt. Only publication coalesces.
        staged=[dict(row,_pending_id=uuid.uuid4().hex) for row in rows]
        self.log_applications(staged,expected,pending=True)
        return staged

    def finish_applications(self,rows,committed):
        # Publication never re-inserts rows. A clear, delete or database
        # replacement during project save therefore wins over the task.
        with self.transaction() as db:
            for row in rows:
                key=row["_pending_id"]
                if committed:
                    db.execute("UPDATE OR IGNORE applications SET id=?,outcome=? WHERE id=? AND outcome='pending'",
                               (self._application_id(row),row["outcome"],key))
                db.execute("DELETE FROM applications WHERE id=? AND outcome='pending'",(key,))

    def log_applications(self,rows,expected,*,pending=False):
        with self.transaction(expected) as db:
            if self.settings()["mode"]=="off":
                return
            for r in rows:
                key=r["_pending_id"] if pending else self._application_id(r)
                db.execute("""INSERT OR IGNORE INTO applications VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (key,r["rule"],r["job"],r["media"],r["project"],r["cue"],r["start_ms"],r["end_ms"],
                     r["before_text"],r["after_text"],r["reason"],VERSION,"pending" if pending else r["outcome"],now(),r["version"]))
            db.execute("""DELETE FROM applications WHERE rowid IN
                         (SELECT rowid FROM applications ORDER BY rowid DESC LIMIT -1 OFFSET 20000)""")

    def applications(self, *, project="",cue="",job="",limit=100):
        sql="SELECT * FROM applications WHERE outcome!='pending'"
        params=[]
        for field,v in (("project",project),("cue",cue),("job",job)):
            if v:
                sql+=f" AND {field}=?"
                params.append(str(v))
        sql+=" ORDER BY rowid DESC LIMIT ?"
        return [dict(r) for r in self.db.execute(sql,(*params,min(500,int(limit))))]

    def latest(self,project,cue):
        row=self.db.execute("""SELECT e.*,r.source,r.target,r.scope FROM events e LEFT JOIN rules r ON r.id=e.rule
                WHERE e.project=? AND e.cue=? AND e.active=1 ORDER BY e.rowid DESC LIMIT 1""",(project,cue)).fetchone()
        return dict(row) if row else None

    def evidence(self,rid):
        rows=self.db.execute("SELECT * FROM events WHERE rule=? ORDER BY rowid DESC LIMIT 500",(rid,))
        return [dict(r,details=json.loads(r["details"])) for r in rows]

    def _row(self,row):
        return dict(row,scope=json.loads(row["scope"]),level=self.grade(row))

    def page(self, query="",kind="",filters=None,offset=0,limit=120):
        where=["1"]
        params=[]
        if query:
            where.append("(instr(lower(source),lower(?)) OR instr(lower(target),lower(?)))")
            params.extend([query,query])
        if kind:
            where.append("kind=?")
            params.append(kind)
        for key,val in (filters or {}).items():
            if val and key in ("streamer","game","model","language","project","series"):
                where.append(f"json_extract(scope,'$.{key}')=?")
                params.append(val)
        cond=" AND ".join(where)
        count=self.db.execute("SELECT count(*) FROM rules WHERE "+cond,params).fetchone()[0]
        rows=self.db.execute("""SELECT *, (SELECT max(created) FROM applications a WHERE a.rule=r.id) AS last_used
            FROM rules r WHERE """+cond+" ORDER BY updated DESC,rowid DESC LIMIT ? OFFSET ?",
            (*params,max(1,min(500,limit)),max(0,offset)))
        return [self._row(r) for r in rows],count

    def summary(self):
        counts=[0,0,0,0]
        for row in self.db.execute("SELECT status,positive,negative,direct,supported,confirmed FROM rules"):
            counts[self.grade(row)]+=1
        def count(query,*args):
            return self.db.execute("SELECT count(*) FROM "+query,args).fetchone()[0]
        return dict(total=sum(counts),trusted=sum(counts[2:]),observing=counts[0],candidate=counts[1],
            high=counts[3],recent=count("applications WHERE outcome='applied' AND created>=?",now()-30*86400),
            reversed=count("events WHERE vote<0 AND active=1"),evidence=count(
                "(SELECT DISTINCT rule,media FROM events WHERE vote!=0 AND media!='' AND active=1)"),
            observed=count("events WHERE active=1"),shadow=count("applications WHERE outcome='shadow'"),
            intents=dict(self.db.execute("SELECT intent,count(*) FROM events WHERE active=1 GROUP BY intent")))

    def manage(self,ids,operation,**changes):
        """User-selected rules only. Editing a conclusion does not transfer trust."""
        with self.transaction() as db:
            rows=[self._row(row) for rid in dict.fromkeys(ids)
                  if (row:=db.execute("SELECT * FROM rules WHERE id=?",(rid,)).fetchone())]
            if not rows:
                raise ValueError("所选记忆已变化，请刷新")
            if operation=="merge":
                first=rows[0]
                if len(rows)<2 or any((r["source"].casefold(),r["target"].casefold(),r["scope"],r["kind"])
                        !=(first["source"].casefold(),first["target"].casefold(),first["scope"],first["kind"]) for r in rows):
                    raise ValueError("仅可合并范围和类别相同、写法相同或仅大小写不同的记忆")
                for r in rows[1:]:
                    for table in ("events","applications"):
                        db.execute(f"UPDATE {table} SET rule=? WHERE rule=?",(first["id"],r["id"]))
                    db.execute("DELETE FROM rules WHERE id=?",(r["id"],))
                self._recount([first["id"]])
            else:
                for r in rows:
                    rid=r["id"]
                    if operation=="delete":
                        db.execute("DELETE FROM rules WHERE id=?",(rid,))
                    elif operation=="confirm":
                        db.execute("UPDATE rules SET confirmed=1,version=version+1,updated=? WHERE id=?",(now(),rid))
                    elif operation in ("pause","resume","freeze"):
                        status={"pause":"paused","resume":"active","freeze":"frozen"}[operation]
                        db.execute("UPDATE rules SET status=?,version=version+1 WHERE id=?",(status,rid))
                    elif operation=="edit":
                        source=clean(changes.get("source",r["source"]))
                        target=clean(changes.get("target",r["target"]))
                        kind=changes.get("kind",r["kind"])
                        scope=normalized_scope(changes.get("scope",r["scope"]))
                        if not source or kind not in KINDS or (kind in TEXT and (not target or source==target)):
                            raise ValueError("请检查原始写法、修正和类别")
                        reset=(source,target,kind)!=(r["source"],r["target"],r["kind"])
                        db.execute("""UPDATE rules SET source=?,target=?,kind=?,scope=?,confirmed=0,
                                   version=version+1,updated=? WHERE id=?""",(source,target,kind,dumps(scope),now(),rid))
                        db.execute("UPDATE events SET explicit=0,support=0 WHERE rule=?",(rid,))
                        if reset:
                            db.execute("UPDATE events SET vote=0 WHERE rule=? AND vote>0",(rid,))
                        self._recount([rid])
                    else:
                        raise ValueError("不支持的操作")
            self._bump(fence=True)
        if operation in ("delete","edit"):
            self._copies_too()

    def forget_event(self,eid):
        with self.transaction() as db:
            row=db.execute("SELECT rule FROM events WHERE id=?",(eid,)).fetchone()
            db.execute("DELETE FROM events WHERE id=?",(eid,))
            if row:
                self._recount([row[0]])
                self._bump(fence=True)
        self._copies_too()

    def imports(self):
        return [dict(r) for r in self.db.execute("SELECT * FROM imports ORDER BY rowid DESC LIMIT 100")]

    def undo_import(self,batch):
        if not batch:
            raise ValueError("未选择导入批次")
        with self.transaction() as db:
            touched={r[0] for r in db.execute("SELECT rule FROM events WHERE batch=?",(batch,))}
            db.execute("DELETE FROM events WHERE batch=?",(batch,))
            db.execute("DELETE FROM imports WHERE id=?",(batch,))
            self._recount(touched)
            for rid in touched:
                db.execute("DELETE FROM rules WHERE id=? AND NOT EXISTS(SELECT 1 FROM events WHERE rule=?)",(rid,rid))
            self._bump(fence=True)
        self._copies_too()

    def clear(self):
        with self.transaction() as db:
            for table in ("applications","events","rules","imports","ignored","profiles"):
                db.execute("DELETE FROM "+table)
            db.execute("UPDATE config SET data=?",(dumps(dict(DEFAULTS,mode="off")),))
            self._bump(fence=True)
        self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        from .memory_copies import forget
        forget(self.path)

    def export_file(self,path):
        """Only rule definitions, no evidence, projects, audio, settings or consent."""
        rows=[dict(source=r["source"],target=r["target"],kind=r["kind"],scope=json.loads(r["scope"]))
              for r in self.db.execute("SELECT source,target,kind,scope FROM rules")]
        dest=Path(path)
        if dest.suffix.lower()!=".json" or dest.resolve()==self.path.resolve():
            raise ValueError("请选择新的 JSON 文件")
        with dest.open("x",encoding="utf8") as handle:
            json.dump(dict(schema=1,rules=rows),handle,ensure_ascii=False,indent=2)
        return len(rows)

    def import_file(self,path,*,expected=None):
        path=Path(path)
        if path.stat().st_size>8*1024**2:
            raise ValueError("记忆文件过大")
        obj=json.loads(path.read_bytes())
        if obj.get("schema")!=1 or not isinstance(obj.get("rules"),list) or len(obj["rules"])>20000:
            raise ValueError("记忆文件格式或版本不支持")
        batch=uuid.uuid4().hex
        count=0
        with self.transaction(expected) as db:
            for r in obj["rules"]:
                a,b=clean(r["source"]),clean(r["target"])
                kind=r["kind"]
                if kind not in KINDS or not a or (kind in TEXT and (not b or a==b)):
                    raise ValueError("文件含无效记忆，未导入")
                scope=normalized_scope(r.get("scope") or {})
                if db.execute("SELECT 1 FROM rules WHERE source=? AND target=? AND kind=? AND scope=?",
                              (a,b,kind,dumps(scope))).fetchone():
                    continue
                rid=self._rule(a,b,kind,scope)
                db.execute("UPDATE rules SET status='paused' WHERE id=?",(rid,))
                db.execute("""INSERT INTO events(id,rule,origin,action,intent,vote,explicit,support,details,batch,created)
                              VALUES(?,?,'import','import',?,0,0,0,'{}',?,?)""",(uuid.uuid4().hex,rid,kind,batch,now()))
                count+=1
            if count:
                db.execute("INSERT INTO imports VALUES(?,?,?,?)",(batch,now(),"rules",count))
                self._bump(fence=True)
        return count
