"""Derived, per-library card index. JSON owns edits; SQLite readers pin one committed revision."""
from __future__ import annotations

from collections import Counter, OrderedDict, defaultdict
from contextlib import closing, contextmanager
from contextvars import ContextVar
from hashlib import sha256
from functools import lru_cache
import json
import os
from pathlib import Path
import sqlite3

from ..storage.sqlite_paths import read_only_uri
from threading import Lock

from .multilingual_terms import LANGUAGES, card_rows, is_confirmed, legacy_is_confirmed, translation_state

PAGE = 48
VERSION = 4
GRAM_PAGE = PAGE * 8


_read_identities = ContextVar("glossary_refresh_identities", default=None)


@contextmanager
def file_read_snapshot():
    """Reuse file observations during a synchronous refresh of one pinned page."""
    token = _read_identities.set({})
    try:
        yield
    finally:
        _read_identities.reset(token)


def file_identity(path):
    observed = _read_identities.get()
    key = os.path.normcase(os.fspath(path))
    if observed is not None and key in observed:
        return observed[key]
    try:
        stat, changed = _stat_with_change(path)
        identity = stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, changed
    except FileNotFoundError:
        identity = None
    if observed is not None:
        observed[key] = identity
    return identity


if os.name == "nt":
    import ctypes
    import msvcrt
    from ctypes import wintypes
    _file_info = ctypes.WinDLL("kernel32", use_last_error=True).GetFileInformationByHandleEx
    _file_info.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]

    def _stat_with_change(path):
        # Query one handle so replacement cannot mix the two files' identities.
        with open(path, "rb") as handle:
            fd = handle.fileno()
            stat = os.fstat(fd)
            info = (ctypes.c_longlong * 5)()
            if _file_info(msvcrt.get_osfhandle(fd), 0, ctypes.byref(info), ctypes.sizeof(info)):
                return stat, info[3]
            return stat, stat.st_ctime_ns
else:
    def _stat_with_change(path):
        stat = os.stat(path)
        return stat, stat.st_ctime_ns


def cache_file(source, library):
    from ..runtime_paths import user_data_root
    key = sha256((os.path.normcase(os.path.abspath(source)) + '\0' + library).encode()).hexdigest()
    return user_data_root() / "cache" / f"term-query-v{VERSION}" / (key + ".sqlite")


@lru_cache(maxsize=48)
def _source_digest(path, identity):
    from ..storage.guarded_publish import digest
    value = digest(path) if identity else None
    return value.hex() if value is not None else ""


def forget_source_hashes():
    _source_digest.cache_clear()


def source_stamp(legacy, name, library):
    """Includes every named lexicon (also detect a missing file appearing)."""
    profiles = legacy.load_game_profiles()
    identity = legacy.runtime_game_identity(name)
    profile = next((v for k, v in profiles.items() if legacy.runtime_game_identity(v.get("identity", k)) == identity), {})
    paths = [legacy.LEARNED_TERMS_PATH, legacy.GAME_PROFILES_PATH]
    lexicons = profile.get("lexicons", ())
    if lexicons:
        base = Path(legacy.SCRIPT_DIR).resolve()
    for rel in lexicons:
        if isinstance(rel, str):
            candidate = (base / rel).resolve()
            if candidate.is_relative_to(base):
                paths.append(candidate)
    identities = [file_identity(path) for path in paths]
    stamp = encode([library, name, profile, identities, [_source_digest(str(p),t) for p,t in zip(paths,identities)]])
    large = sum(stat[2] for i, stat in enumerate(identities) if stat and i != 1) >= 96 * 1024
    return sha256(stamp.encode()).hexdigest(), large


def batch_summary_key(legacy, spec, enabled, active, language):
    path, current_id, stamp = spec
    others = []
    # The current stamp already covers the *whole* learned JSON and profiles
    # file. Only separately referenced lexicons can vary independently.
    if active and any(library != current_id for library in enabled):
        profiles = legacy.load_game_profiles()
        referenced = [profile for profile in profiles.values() if profile.get("lexicons")]
        if referenced:
            root = Path(legacy.SCRIPT_DIR).resolve()
            paths = {candidate for profile in referenced for rel in profile["lexicons"]
                     if isinstance(rel,str) and (candidate := (root / rel).resolve()).is_relative_to(root)}
            for lexicon in sorted(paths):
                identity = file_identity(lexicon)
                others.append((str(lexicon),identity,_source_digest(str(lexicon),identity)))
    key = sha256(encode([stamp, enabled, active, language, others]).encode()).hexdigest()
    return path, key


_batch_results = OrderedDict()
_batch_lock = Lock()


def _remember_batch(cache, result):
    with _batch_lock:
        _batch_results[cache] = result
        _batch_results.move_to_end(cache)
        if len(_batch_results) > 8:
            _batch_results.popitem(last=False)


def read_batch_summary(cache):
    with _batch_lock:
        if cache in _batch_results:
            return _batch_results[cache]
    card_path, key = cache
    path = card_path.with_suffix(".summary.sqlite")
    if not path.is_file():
        return None
    try:
        with closing(sqlite3.connect(read_only_uri(path), uri=True, timeout=.02)) as db:
            row = db.execute("SELECT result FROM summary WHERE stamp=?", (key,)).fetchone()
            if row:
                result = json.loads(row[0])
                _remember_batch(cache, result)
                return result
    except (sqlite3.Error, ValueError, OSError):
        return None


def write_batch_summary(cache, result):
    _remember_batch(cache, result)
    card_path, key = cache
    path = card_path.with_suffix(".summary.sqlite")
    try:
        path.parent.mkdir(parents=True,exist_ok=True)
        with closing(sqlite3.connect(path,timeout=.5)) as db, db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("CREATE TABLE IF NOT EXISTS summary(stamp TEXT UNIQUE,result TEXT NOT NULL)")
            db.execute("INSERT OR REPLACE INTO summary(stamp,result) VALUES(?,?)", (key,encode(result)))
            db.execute("DELETE FROM summary WHERE rowid NOT IN (SELECT rowid FROM summary ORDER BY rowid DESC LIMIT 8)")
    except (sqlite3.Error, OSError):
        pass  # The caller can still use the exact result in memory.


_encoder = json.JSONEncoder(ensure_ascii=False, separators=(",", ":"))


def encode(value):
    return _encoder.encode(value)


_SCHEMA = """
CREATE TABLE IF NOT EXISTS library(library_id TEXT PRIMARY KEY, revision TEXT, info TEXT);
CREATE TABLE IF NOT EXISTS revision(library_id TEXT PRIMARY KEY, revision TEXT NOT NULL, source_hash TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS provenance(pid INTEGER PRIMARY KEY, sources TEXT UNIQUE NOT NULL);
CREATE TABLE IF NOT EXISTS concept(cid INTEGER PRIMARY KEY, stable TEXT NOT NULL UNIQUE,
    pos INTEGER NOT NULL, body TEXT NOT NULL, searchable TEXT NOT NULL, status TEXT NOT NULL,
    is_concept INTEGER NOT NULL, pending INTEGER NOT NULL, signature BLOB NOT NULL);
CREATE INDEX IF NOT EXISTS card_order ON concept(pos);
CREATE INDEX IF NOT EXISTS card_status ON concept(status,pos);
CREATE TABLE IF NOT EXISTS category(name TEXT, cid INTEGER, PRIMARY KEY(name,cid)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS category_card ON category(cid);
CREATE TABLE IF NOT EXISTS short_gram(value TEXT, block INTEGER, ids TEXT NOT NULL, PRIMARY KEY(value,block)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS gram_count(value TEXT PRIMARY KEY, n INTEGER) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS language(code TEXT,state TEXT,cid INTEGER,PRIMARY KEY(cid,code)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS spelling(cid INTEGER,language TEXT,kind TEXT,normalized TEXT,
    spelling TEXT,provenance INTEGER REFERENCES provenance(pid),enabled INTEGER);
CREATE INDEX IF NOT EXISTS spelling_lookup ON spelling(normalized,kind,enabled,cid);
CREATE INDEX IF NOT EXISTS spelling_card ON spelling(cid);
"""


def stable_id(card):
    return card.get("concept_id") or encode(["reference",card["target"],card["source"]])


def index_source(legacy, library, entry, references, reference_cards):
    """Stream a privately decoded JSON revision; only editable pages expand legacy groups."""
    from .multilingual_terms import legacy_id, legacy_projection
    from .glossary_skill import quote_normalize_term
    concepts = entry.get("concepts", ())
    owned = {tuple(pair) for term in concepts for pair in term.get("legacy_keys", ())}
    groups = {}
    for row in entry.get("mappings", ()):
        if isinstance(row, dict) and row.get("from") and row.get("to") and (row["from"],row["to"]) not in owned:
            target = str(row["to"])
            prior = groups.setdefault(target,row)
            if prior is not row:
                if isinstance(prior,list):
                    prior.append(row)
                else:
                    groups[target] = [prior,row]
    from .terminology import mapping_is_confirmed
    seen, confirmed_names, count = set(), set(), 0
    for record in legacy_projection(entry, copy_records=False):
        pair = record.get("from"),record.get("to")
        if not all(pair) or pair in seen:
            continue
        seen.add(pair)
        implicit_manual = not record.get("provenance") and record.get("origin") in {"手动","批量导入","用户确认"}
        if (implicit_manual or legacy.learned_mapping_provenance(record) == "user_confirmed") and mapping_is_confirmed(record,inferred_manual=True):
            count += 1
            if references:
                confirmed_names.add(quote_normalize_term(str(pair[1])))
    represented = set(groups) | {n["name"] for term in concepts for n in term["names"].values()}
    represented.update(pair[1] for pair in owned)
    def cards():
        yield from reference_cards(confirmed_names, represented, references)
        for term in concepts:
            yield from card_rows((term,))
        for target, rows in groups.items():
            yield legacy_id(library,target), target, rows if isinstance(rows,list) else [rows]
    return cards(), count


def _expand(sid, target, rows, *, editable=False):
    from .multilingual_terms import legacy_concept
    card, = card_rows((legacy_concept(sid, target, rows, copy_records=editable),))
    if editable:
        # Decoded JSON gave these UI fields independent lists.
        card["categories"] = list(card["categories"])
        card["heard"] = list(card["heard"])
    card["actions"] = list(card["actions"])
    return card


def _decode_card(sid, data):
    value = json.loads(data)
    return _expand(sid, str(value[0]["to"]), value, editable=True) if isinstance(value, list) else value


def _short_postings(db, fts):
    # Group postings in document order. One small JSON array covers eight UI
    # pages; exact totals and page seeks do not scan or expand common grams.
    buffers = defaultdict(list)
    blocks = Counter()
    ready = []
    insert = "INSERT INTO short_gram VALUES(?,?,?)"
    db.execute("DELETE FROM short_gram")
    db.execute("DELETE FROM gram_count")
    for cid, text in db.execute("SELECT cid,searchable FROM concept ORDER BY pos"):
        grams = set(text)
        grams.update(map(str.__add__, text, text[1:]))
        if not fts:
            grams.update(text[i:i+3] for i in range(len(text)-2))
        for gram in grams:
            bucket = buffers[gram]
            bucket.append(cid)
            if len(bucket) == GRAM_PAGE:
                ready.append((gram,blocks[gram],encode(bucket)))
                blocks[gram] += 1
                bucket.clear()
        if len(ready) >= 128:
            db.executemany(insert,ready)
            ready.clear()
    db.executemany(insert,ready)
    db.executemany(insert,((g,blocks[g],encode(ids)) for g,ids in buffers.items() if ids))
    db.executemany("INSERT INTO gram_count VALUES(?,?)",
                   ((g,blocks[g]*GRAM_PAGE+len(ids)) for g,ids in buffers.items()))


class _CardWrites:
    def __init__(self,db,fts,initial):
        self.db,self.fts,self.initial = db,fts,initial
        self.source_ids = dict(db.execute("SELECT sources,pid FROM provenance"))
        self.next_source = max(self.source_ids.values(), default=0)
        self.pending = defaultdict(list)

    def add(self,cid,sid,pos,body,search,status,concept,pending,signature,categories,states,claims):
        values = self.pending
        values["concept"].append((cid,sid,pos,body,search,status,concept,pending,signature))
        values["category"].extend((c,cid) for c in dict.fromkeys(categories))
        values["language"].extend((code,state,cid) for code,state in states)
        for code, entries, sources, enabled in claims:
            pid = self.source_ids.get(sources)
            if pid is None:
                self.next_source += 1
                pid = self.source_ids[sources] = self.next_source
                values["provenance"].append((pid,sources))
            for kind, spellings in entries:
                values["spelling"].extend((cid,code,kind,v.casefold(),v,pid,enabled) for v in spellings)
        if not self.initial and self.fts:
            values["full_text"].append((cid,search))
        if len(values["concept"]) >= 512:
            self.flush()

    def flush(self):
        for table, rows in self.pending.items():
            if rows:
                columns = "(rowid,searchable)" if table == "full_text" else ""
                self.db.executemany(f"INSERT INTO {table}{columns} VALUES({','.join('?'*len(rows[0]))})",rows)
        self.pending.clear()


def _remove_card(db, cid, fts):
    if fts:
        db.execute("DELETE FROM full_text WHERE rowid=?", (cid,))
    for table in ("category", "spelling", "language", "concept"):
        db.execute(f"DELETE FROM {table} WHERE cid=?", (cid,))


def rebuild(path, library, stamp, source_hash, cards, mapping_count, current):
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=5)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA temp_store=MEMORY")
        db.execute("PRAGMA cache_size=-32768")
        schema = [sql.strip() for sql in _SCHEMA.split(";") if sql.strip()]
        for sql in schema:
            if sql.startswith("CREATE TABLE"):
                db.execute(sql)
        try:
            db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS full_text USING fts5(searchable,tokenize='trigram case_sensitive 1')")
            fts = True
        except sqlite3.OperationalError as exc:
            if "tokenizer" not in str(exc) and "module" not in str(exc):
                raise
            fts = False
        with db:
            db.execute("BEGIN IMMEDIATE")
            old = {sid:(cid,pos,sig) for sid,cid,pos,sig in db.execute("SELECT stable,cid,pos,signature FROM concept")}
            initial = not old
            writes = _CardWrites(db,fts,initial)
            next_cid = max((row[0] for row in old.values()),default=0)
            facet_counts = Counter()
            previous = db.execute("SELECT revision FROM library WHERE library_id=?", (library,)).fetchone()
            added, removed, changed = [], [], []
            order_changed = False
            previous_pos, ordered = -1, True
            stats = Counter(total=0, confirmed=0, reference=0, hidden=0)
            categories, sources = set(), set()
            langs, present, pending = Counter(), Counter(), Counter()
            concepts = names = candidates = waiting = any_pending = 0
            for pos, item in enumerate(cards):
                if isinstance(item, tuple):
                    sid, target, records = item
                    body = encode(records)
                    row = records[0]
                    category = row.get("category", "其他")
                    simple = (len(records)==1 and row["from"]==target and target==target.strip()
                              and "\n" not in target and "\r" not in target and isinstance(category,str)
                              and category and category==category.strip())
                    if simple:
                        confirmed = legacy_is_confirmed(row)
                        search = ("und "+LANGUAGES["und"]+"  "+target+" "+category).casefold()
                        status = "confirmed" if confirmed else "candidate"
                        cats, codes, candidate_codes = (category,), ("und",), ()
                        states = (("und","confirmed" if confirmed else "pending"),)
                        has_term, is_pending, n_pending, is_waiting = True, not confirmed, int(not confirmed), False
                        claims = (("und",(("canonical",(target,)),),body,confirmed and bool(row.get("correction_enabled",True))),)
                    else:
                        card = _expand(sid,target,records)
                else:
                    card = item
                    sid, body, simple = stable_id(card), encode(card), False
                if not simple:
                    search, status, category = card["searchable"], card["status"], card.get("category")
                    cats = tuple(dict.fromkeys(card.get("categories",(category,))))
                    term = card.get("concept") or {}
                    has_term, is_pending = bool(term), bool(card.get("pending_languages"))
                    typed = term.get("names",{})
                    codes = tuple(typed)
                    alternatives = term.get("candidates",{})
                    candidate_codes = tuple(alternatives)
                    states = tuple((code,translation_state(term,code)) for code in sorted(typed.keys() | alternatives.keys()))
                    n_pending = card.get("pending_name_count",0)
                    is_waiting = any(alternatives.values())
                    claims = [(code,(("canonical",(name["name"],)),("alias",name.get("aliases",())),
                                     ("mishearing",name.get("mishearings",()))),encode(name.get("sources",())),
                               is_confirmed(name) and name.get("correction_enabled",True)) for code,name in typed.items()]
                signature = sha256(body.encode()).digest()
                prior = old.pop(sid,None)
                if prior is None or prior[2] != signature:
                    if prior:
                        cid = prior[0]
                        _remove_card(db,cid,fts)
                    else:
                        next_cid += 1
                        cid = next_cid
                    display_body = encode(_expand(sid,target,records)) if pos < PAGE and isinstance(item,tuple) else body
                    writes.add(cid,sid,pos,display_body,search,status,has_term,is_pending,signature,cats,states,claims)
                    (changed if prior else added).append(sid)
                elif prior[1] != pos:
                    db.execute("UPDATE concept SET pos=? WHERE cid=?", (pos,prior[0]))
                if prior:
                    ordered = ordered and previous_pos < prior[1]
                    previous_pos = prior[1]
                    order_changed |= prior[1] != pos
                stats["total"] += 1
                stats[status] += 1
                if category:
                    categories.add(category)
                facet_counts[(cats,status,has_term,is_pending,states)] += 1
                if has_term:
                    concepts += 1
                    names += len(codes)
                    candidates += n_pending
                    any_pending += is_pending
                    waiting += is_waiting
                    langs.update((*codes[1:], *candidate_codes))
                    sources.add(codes[0].split("-")[0])
                    for code,state in states:
                        present[code] += state != "missing"
                        pending[code] += state in ("pending","candidate")
            writes.flush()
            for sid,(cid,_,_) in old.items():
                _remove_card(db,cid,fts)
                removed.append(sid)
            if initial and fts:
                db.execute("INSERT INTO full_text(rowid,searchable) SELECT cid,searchable FROM concept")
            for sql in schema:
                if sql.startswith("CREATE INDEX"):
                    db.execute(sql)
            if added or removed or changed or order_changed:
                _short_postings(db,fts)
            facets = {}
            for (cats,status,has_term,is_pending,states),n in facet_counts.items():
                for cat in ("",*(c for c in cats if c)):
                    for bucket in ("",status):
                        field = facets.setdefault(cat,{}).setdefault(bucket,[0,0,0,{}])
                        field[0] += n
                        field[1] += n * (not has_term)
                        field[2] += n * is_pending
                        for code,state in states:
                            counts = field[3].setdefault(code,[0,0])
                            counts[0] += n * (state in ("confirmed","pending"))
                            counts[1] += n * (state in ("pending","candidate"))
            if not current():
                raise ValueError("词库在建立索引期间发生变化，请重新读取")
            delta = (dict(added=added, removed=removed, changed=changed, moved=order_changed, ordered=ordered)
                     if len(added)+len(removed)+len(changed) <= 96 else None)
            try:
                db.execute("SELECT value FROM json_each('[]')").fetchone()
                json_table = True
            except sqlite3.OperationalError:
                json_table = False
            info = dict(stats=stats, facets=facets, json_table=json_table, categories=sorted(categories), mapping_count=mapping_count,
                concepts=concepts, names=names, candidates=candidates, waiting=waiting, any_pending=any_pending,
                display_codes=[k for k,v in langs.most_common() if k!="und"], sources=sorted(sources),
                present=present, pending=pending, fts=fts, previous=previous[0] if previous else None, delta=delta)
            db.execute("INSERT OR REPLACE INTO revision VALUES(?,?,?)", (library,stamp,source_hash))
            db.execute("INSERT OR REPLACE INTO library VALUES(?,?,?)", (library,stamp,encode(info)))


class CardIndex:
    """A GUI-thread reader of immutable pages from a pinned WAL transaction."""
    @classmethod
    def open(cls, path, library, revision):
        if not path.is_file():
            return None
        db = sqlite3.connect(read_only_uri(path), uri=True, timeout=.1)
        try:
            db.execute("BEGIN")
            row = db.execute("SELECT info FROM library WHERE library_id=? AND revision=?", (library,revision)).fetchone()
        except sqlite3.DatabaseError:
            db.close()
            return None
        if row is None:
            db.close()
            return None
        return cls(db, library, revision, json.loads(row[0]))

    def __init__(self, db, library, revision, info):
        self.db, self.library, self.revision, self.info = db,library,revision,info
        self.json_table = info.get("json_table", False)
        self.conflicts = None
        self.conflict_count = 0
        self.conflict_version = 0

    def set_conflicts(self, targets):
        if self.conflicts == targets:
            return
        self.conflict_version += 1
        self.conflict_table = f"conflict_{self.conflict_version}"
        self.db.execute(f"CREATE TEMP TABLE {self.conflict_table}(cid INTEGER PRIMARY KEY)")
        self.db.executemany(f"""INSERT OR IGNORE INTO {self.conflict_table}
            SELECT cid FROM spelling WHERE normalized=? AND kind='canonical' AND enabled=1""",
            ((v,) for v in targets))
        self.conflict_count = self.db.execute(f"SELECT count(*) FROM {self.conflict_table}").fetchone()[0]
        self.conflicts = targets

    def source_hash(self):
        return self.db.execute("SELECT source_hash FROM revision WHERE library_id=?", (self.library,)).fetchone()[0]

    def record(self, sid):
        row = self.db.execute("SELECT body FROM concept WHERE stable=?", (sid,)).fetchone()
        return _decode_card(sid,row[0]) if row else None

    def query(self, text="", category="", status="", display="", language=""):
        return CardPage(self, text, category, status, display, language)


class CardPage:
    def __init__(self, reader, text, category, status, display, language):
        self.reader = reader
        self.filters = text, category, status, display, language
        clauses, args = [], []
        if text:
            if len(text) >= 3 and reader.info["fts"] and "\0" not in text:
                clauses.append("cid IN (SELECT rowid FROM full_text WHERE full_text MATCH ?)")
                args.append('"'+text.replace('"','""')+'"')
            elif reader.json_table:
                gram = text[:min(3 if not reader.info["fts"] else 2,len(text))]
                clauses.append("cid IN (SELECT j.value FROM short_gram g,json_each(g.ids) j WHERE g.value=?)")
                args.append(gram)
            clauses.append("instr(searchable,?)>0")
            args.append(text)
        if category:            # one stored name, or several that are shown as one category
            names = (category,) if isinstance(category, str) else tuple(category)
            clauses.append("cid IN (SELECT cid FROM category WHERE name IN (" + ",".join("?"*len(names)) + "))")
            args.extend(names)
        if status == "conflict":
            clauses.append(f"cid IN (SELECT cid FROM {reader.conflict_table})")
        elif status:
            clauses.append("status=?")
            args.append(status)
        if language == "pending" and not display:
            clauses.append("(NOT is_concept OR pending)")
        elif language in {"has","missing","pending"} and display:
            states = {"has":"('confirmed','pending')", "missing":"('confirmed','pending')", "pending":"('pending','candidate')"}
            op = "NOT IN" if language=="missing" else "IN"
            clauses.append(f"(NOT is_concept OR cid {op} (SELECT cid FROM language WHERE code=? AND state IN {states[language]}))")
            args.append(display)
        elif language=="missing":
            clauses.append("NOT is_concept")
        self.where = " AND ".join(clauses) or "1"
        self.args = args
        self.short = text if text and len(text)<=2 and not (category or status or language) else None
        self.display = display
        if self.short:
            count = reader.db.execute("SELECT n FROM gram_count WHERE value=?", (self.short,)).fetchone()
            self.total = count[0] if count else 0
        elif not text and status != "conflict" and isinstance(category, str):
            total, refs, pending_any, codes = reader.info["facets"].get(category,{}).get(status,(0,0,0,{}))
            present, waiting = codes.get(display, (0,0))
            if language == "pending":
                self.total = refs + (waiting if display else pending_any)
            elif language == "has" and display:
                self.total = refs + present
            elif language == "missing":
                self.total = total - present if display else refs
            else:
                self.total = total
        elif not text and status == "conflict" and not (category or language):
            self.total = reader.conflict_count
        elif clauses:
            self.total = reader.db.execute("SELECT count(*) FROM concept WHERE "+self.where,args).fetchone()[0]
        else:
            self.total = reader.info["stats"]["total"]
        self.pages = OrderedDict()
        self.next_pos = {}
        self.materialized = 0
        if self.total:
            self._fetch(0)

    def __len__(self):
        return self.total

    def _fetch(self, page):
        if page in self.pages:
            self.pages.move_to_end(page)
            return self.pages[page]
        start = self.next_pos.get(page)
        if self.short:
            first = page * PAGE
            encoded = self.reader.db.execute("SELECT ids FROM short_gram WHERE value=? AND block=?",
                                             (self.short,first//GRAM_PAGE)).fetchone()
            ids = json.loads(encoded[0])[first%GRAM_PAGE:first%GRAM_PAGE+PAGE] if encoded else []
            sql = "SELECT pos,stable,body FROM concept WHERE cid IN (" + ",".join("?"*len(ids)) + ") ORDER BY pos"
            args = ids
        elif start is None:
            sql = "SELECT pos,stable,body FROM concept WHERE "+self.where+" ORDER BY pos LIMIT ? OFFSET ?"
            args = [*self.args,PAGE,page*PAGE]
        else:
            sql = "SELECT pos,stable,body FROM concept WHERE ("+self.where+") AND pos>? ORDER BY pos LIMIT ?"
            args = [*self.args,start,PAGE]
        rows = []
        for pos, sid, body in self.reader.db.execute(sql,args):
            card = _decode_card(sid,body)
            if self.display and card.get("concept"):
                card, = card_rows([card["concept"]],self.display)
            rows.append(card)
            self.next_pos[page+1] = pos
        self.materialized += len(rows)
        self.pages[page] = rows
        if len(self.pages)>2:
            self.pages.popitem(last=False)
        return rows

    def __getitem__(self, row):
        if not 0 <= row < self.total:
            raise IndexError(row)
        return self._fetch(row//PAGE)[row%PAGE]

    def index_of(self, sid):
        if not isinstance(sid,str):
            sid = encode(["reference",sid[0],sid[1]])
        db = self.reader.db
        result = db.execute("SELECT pos FROM concept WHERE stable=? AND ("+self.where+")",[sid,*self.args]).fetchone()
        if result is None:
            return None
        if self.where=="1":
            return result[0]
        return db.execute("SELECT count(*) FROM concept WHERE pos<? AND ("+self.where+")",[result[0],*self.args]).fetchone()[0]
