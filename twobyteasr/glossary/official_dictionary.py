"""Official game dictionaries: read-only local indexes beside the user glossary.

A corpus pack (``corpus_bundle``) or an official term source (``term_sources``)
is installed as one SQLite file under ``%LOCALAPPDATA%\\2ByteASR\\
official_dictionaries``. It is never merged into the user's glossary and is
never pasted whole into a prompt: for each AI batch ``recall`` looks up only
the names that occur in (or sound like) the batch text and returns the Top-K,
with every surface form and its frequency so the model can choose between
competing translations. ``promote`` copies chosen concepts into the user's
glossary on request.

Index layout (schema 1): ``concepts(id, key, kind, category)``,
``names(concept, lang, text, norm, phon, count, is_primary)`` with B-tree
indexes on ``norm`` (exact and prefix lookups) and ``phon`` (pinyin / kana
reading), ``dialogue(quest, title, seq, lang, speaker, text)``, ``meta`` and,
when SQLite has it, an FTS5 trigram table for substring search.

Which dictionaries a task uses: installed, enabled, and either bound to every
project (``bind='always'``) or one of their game names matches a glossary
library of the run (proofreading) or the translation game context.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3

from ..storage.sqlite_paths import read_only_uri
import threading
import time
import unicodedata
import uuid
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Sequence

from .corpus_bundle import Concept, DialogueLine, iter_names, language_code, normalize_term

SCHEMA = 1
REGISTRY_FILE = 'registry.json'
HITS_FILE = 'hits.json'
CJK_RUN = re.compile(r'[぀-ヿㇰ-ㇿ㐀-䶿一-鿿豈-﫿가-힯々〆ー]+')
HAN_RUN = re.compile(r'[㐀-䶿一-鿿豈-﫿々]+')
KANA_RUN = re.compile(r'[぀-ヿー]+')
WORD = re.compile(r"[0-9A-Za-zÀ-ɏͰ-ϿЀ-ӿ']+")
MAX_SPAN = 16
_LOCK = threading.RLock()


class DictionaryError(ValueError):
    pass


# ------------------------------------------------------------ storage
def store_dir() -> Path:
    from ..runtime_paths import user_data_root
    return user_data_root() / 'official_dictionaries'


def _registry_path() -> Path:
    return store_dir() / REGISTRY_FILE


def _atomic_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f'.{path.name}.{uuid.uuid4().hex[:8]}.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=1), encoding='utf-8')
    os.replace(tmp, path)


def load_registry() -> dict:
    from ..storage import kept_copy
    try:
        value = kept_copy.load(_registry_path()) or {}
    except (OSError, ValueError):
        value = {}
    value.setdefault('schema', SCHEMA)
    if not isinstance(value.get('dictionaries'), dict):
        value['dictionaries'] = _found_on_disk()
    return value


def _found_on_disk() -> dict:
    """The register is gone or unreadable: every installed dictionary still says what it is."""
    found = {}
    for path in sorted(store_dir().glob('*.sqlite')):
        try:
            with closing(sqlite3.connect(read_only_uri(path), uri=True)) as db:
                meta = {key: json.loads(text) for key, text in db.execute('SELECT key, value FROM meta')}
                languages = [row[0] for row in db.execute('SELECT DISTINCT lang FROM names ORDER BY lang')]
            stat = path.stat()
            found[str(meta['id'])] = DictionaryInfo(
                id=str(meta['id']), title=str(meta.get('title') or meta['id']), game_names=tuple(meta.get('game_names') or ()),
                languages=tuple(languages), file=path.name, version=str(meta.get('version') or ''),
                origin=str(meta.get('origin') or 'bundle'), revision=f'{stat.st_size:x}-{stat.st_mtime_ns:x}'[:16],
                installed_at=stat.st_mtime).to_dict()
        except (sqlite3.Error, OSError, ValueError, KeyError, TypeError):
            continue
    return found


def _save_registry(value: dict) -> None:
    from ..storage import kept_copy
    kept_copy.write_json(_registry_path(), value, indent=1)


@dataclass
class DictionaryInfo:
    id: str
    title: str
    game_names: tuple[str, ...]
    languages: tuple[str, ...]
    file: str
    enabled: bool = True
    bind: str = 'game'                   # 'game' | 'always'
    extra_games: tuple[str, ...] = ()
    counts: dict = field(default_factory=dict)
    version: str = ''
    source: str = ''
    license: str = ''
    origin: str = 'bundle'
    revision: str = ''
    installed_at: float = 0.0
    stats: dict = field(default_factory=dict)

    @property
    def path(self) -> Path:
        return store_dir() / self.file

    @property
    def all_game_names(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys((*self.game_names, *self.extra_games)))

    def matches(self, names: Iterable[str]) -> bool:
        if self.bind == 'always':
            return True
        mine = {normalize_term(n) for n in self.all_game_names if normalize_term(n)}
        if not mine:
            return False
        for name in names:
            key = normalize_term(name)
            if not key:
                continue
            if key in mine or any(len(m) >= 2 and m in key for m in mine):
                return True
        return False

    def to_dict(self) -> dict:
        return dict(id=self.id, title=self.title, game_names=list(self.game_names), languages=list(self.languages),
                    file=self.file, enabled=self.enabled, bind=self.bind, extra_games=list(self.extra_games),
                    counts=self.counts, version=self.version, source=self.source, license=self.license,
                    origin=self.origin, revision=self.revision, installed_at=self.installed_at, stats=self.stats)

    @classmethod
    def from_dict(cls, value: dict) -> 'DictionaryInfo':
        return cls(id=str(value.get('id', '')), title=str(value.get('title', '')),
                   game_names=tuple(value.get('game_names') or ()), languages=tuple(value.get('languages') or ()),
                   file=str(value.get('file', '')), enabled=bool(value.get('enabled', True)),
                   bind='always' if value.get('bind') == 'always' else 'game',
                   extra_games=tuple(value.get('extra_games') or ()), counts=dict(value.get('counts') or {}),
                   version=str(value.get('version', '')), source=str(value.get('source', '')),
                   license=str(value.get('license', '')), origin=str(value.get('origin', 'bundle')),
                   revision=str(value.get('revision', '')), installed_at=float(value.get('installed_at', 0) or 0),
                   stats=dict(value.get('stats') or {}))


def installed() -> list[DictionaryInfo]:
    with _LOCK:
        rows = load_registry()['dictionaries']
    out = []
    for value in rows.values():
        info = DictionaryInfo.from_dict(value)
        if info.id and info.file and info.path.is_file():
            out.append(info)
    return sorted(out, key=lambda item: item.title.casefold())


def get(dictionary_id: str) -> DictionaryInfo | None:
    return next((info for info in installed() if info.id == dictionary_id), None)


def _update(dictionary_id: str, **changes) -> DictionaryInfo:
    with _LOCK:
        registry = load_registry()
        value = registry['dictionaries'].get(dictionary_id)
        if not value:
            raise DictionaryError('辞典不存在')
        value.update(changes)
        _save_registry(registry)
        return DictionaryInfo.from_dict(value)


def set_enabled(dictionary_id: str, enabled: bool) -> DictionaryInfo:
    return _update(dictionary_id, enabled=bool(enabled))


def set_binding(dictionary_id: str, bind: str, extra_games: Sequence[str] = ()) -> DictionaryInfo:
    names = [str(n).strip() for n in extra_games if str(n).strip()]
    return _update(dictionary_id, bind='always' if bind == 'always' else 'game', extra_games=names[:24])


def remove(dictionary_id: str) -> bool:
    with _LOCK:
        registry = load_registry()
        value = registry['dictionaries'].pop(dictionary_id, None)
        if not value:
            return False
        _save_registry(registry)
        try:
            (store_dir() / str(value.get('file', ''))).unlink()
        except OSError:
            pass
        return True


# ------------------------------------------------------------ build
@dataclass
class InstallResult:
    info: DictionaryInfo | None
    replaced: bool = False
    refused: bool = False
    message: str = ''
    warnings: list[str] = field(default_factory=list)


def _phonetic(text: str, lang: str, reading: str = '') -> str:
    if lang in {'zh-Hans', 'zh-Hant'}:
        han = ''.join(HAN_RUN.findall(text))
        if len(han) < 2 or len(han) != len(normalize_term(text)):
            return ''
        try:
            from ..subtitle_rules.text_similarity import phonetic_text
            value = phonetic_text(han)
        except Exception:
            return ''
        return 'zh:' + value if len(value) >= 4 else ''
    if lang == 'ja':
        source = reading or (text if KANA_RUN.fullmatch(normalize_term(text) or '-') else '')
        value = _hiragana(normalize_term(source))
        return 'ja:' + value if len(value) >= 2 else ''
    return ''


def _hiragana(text: str) -> str:
    return ''.join(chr(ord(ch) - 0x60) if 'ァ' <= ch <= 'ヶ' else ch for ch in text)


def _has_trigram(db: sqlite3.Connection) -> bool:
    try:
        db.execute("CREATE VIRTUAL TABLE temp.trigram_probe USING fts5(x, tokenize='trigram')")
        db.execute('DROP TABLE temp.trigram_probe')
        return True
    except sqlite3.Error:
        return False


def _build_index(path: Path, concepts: dict[str, Concept], dialogue: Sequence[DialogueLine], meta: dict) -> dict:
    if path.exists():
        path.unlink()
    counts = dict(concepts=0, names=0, dialogue=len(dialogue), quests=len({line.quest for line in dialogue}))
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            PRAGMA journal_mode=OFF;
            PRAGMA synchronous=OFF;
            CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
            CREATE TABLE concepts(id INTEGER PRIMARY KEY, key TEXT NOT NULL, kind TEXT, category TEXT);
            CREATE TABLE names(concept INTEGER, lang TEXT, text TEXT, norm TEXT, phon TEXT, count INTEGER,
                               is_primary INTEGER);
            CREATE TABLE dialogue(quest TEXT, title TEXT, seq INTEGER, lang TEXT, speaker TEXT, text TEXT);
        """)
        rows = []
        for index, concept in enumerate(concepts.values(), start=1):
            db.execute('INSERT INTO concepts VALUES(?,?,?,?)', (index, concept.key, concept.kind, concept.category))
            counts['concepts'] += 1
            for _concept, lang, text, count, primary in iter_names([concept]):
                norm = normalize_term(text)
                if not norm:
                    continue
                rows.append((index, lang, text, norm, _phonetic(text, lang, concept.readings.get(lang, '')),
                             int(count), int(primary)))
            if len(rows) > 20000:
                db.executemany('INSERT INTO names VALUES(?,?,?,?,?,?,?)', rows)
                counts['names'] += len(rows)
                rows.clear()
        db.executemany('INSERT INTO names VALUES(?,?,?,?,?,?,?)', rows)
        counts['names'] += len(rows)
        db.executemany('INSERT INTO dialogue VALUES(?,?,?,?,?,?)',
                       ((d.quest, d.title, d.seq, d.lang, d.speaker, d.text) for d in dialogue))
        db.executescript("""
            CREATE INDEX names_norm ON names(norm);
            CREATE INDEX names_phon ON names(phon) WHERE phon != '';
            CREATE INDEX names_concept ON names(concept, lang);
            CREATE INDEX dialogue_quest ON dialogue(lang, quest, seq);
        """)
        trigram = _has_trigram(db)
        if trigram:
            db.execute("CREATE VIRTUAL TABLE names_fts USING fts5(norm, content='names', content_rowid='rowid', "
                       "tokenize='trigram')")
            db.execute("INSERT INTO names_fts(rowid, norm) SELECT rowid, norm FROM names")
        meta = dict(meta, schema=SCHEMA, trigram=int(trigram))
        db.executemany('INSERT INTO meta VALUES(?,?)', ((k, json.dumps(v, ensure_ascii=False)) for k, v in meta.items()))
        db.commit()
        db.execute('VACUUM')
    return counts


def install_concepts(dictionary_id: str, title: str, *, concepts: dict[str, Concept],
                     dialogue: Sequence[DialogueLine] = (), game_names: Sequence[str] = (),
                     languages: Sequence[str] = (), origin: str = 'bundle', version: str = '', source: str = '',
                     license: str = '', empty_values: int = 0, force: bool = False) -> InstallResult:
    """Build (or replace) one dictionary; a degraded update is refused unless ``force``."""
    from .term_source_guard import GuardPolicy, SourceStats, evaluate
    dictionary_id = re.sub(r'[^0-9A-Za-z._-]+', '-', str(dictionary_id)).strip('-.')[:80] or 'dictionary'
    names_total = sum(len(bucket) for c in concepts.values() for bucket in c.names.values())
    if not concepts and not dialogue:
        return InstallResult(None, refused=True, message='没有可用的条目或对话')
    stats = SourceStats(entries=len(concepts), empty=int(empty_values), version=version)
    previous = get(dictionary_id)
    warnings: list[str] = []
    if previous is not None:
        verdict = evaluate(SourceStats.from_dict(previous.stats), stats, GuardPolicy(min_entries=0))
        if not verdict.accepted and not force:
            return InstallResult(previous, refused=True, message=verdict.message)
        if not verdict.accepted:
            warnings.append('已按要求强制覆盖：' + verdict.message)
        warnings.extend(verdict.notes)
    langs = list(dict.fromkeys([*filter(None, (language_code(x) for x in languages)),
                                *sorted({lang for c in concepts.values() for lang in c.names}),
                                *sorted({d.lang for d in dialogue})]))
    folder = store_dir()
    folder.mkdir(parents=True, exist_ok=True)
    final_name = f'{dictionary_id}.sqlite'
    tmp = folder / f'.{dictionary_id}.{uuid.uuid4().hex[:8]}.building'
    try:
        counts = _build_index(tmp, concepts, dialogue, dict(id=dictionary_id, title=title, origin=origin,
                                                            version=version, game_names=list(game_names)))
        digest = hashlib.sha256()
        with open(tmp, 'rb') as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b''):
                digest.update(chunk)
        with _LOCK:
            _CACHE.clear()
            os.replace(tmp, folder / final_name)
            registry = load_registry()
            old = registry['dictionaries'].get(dictionary_id) or {}
            info = DictionaryInfo(id=dictionary_id, title=str(title)[:120] or dictionary_id,
                                  game_names=tuple(dict.fromkeys(str(n).strip() for n in game_names if str(n).strip())),
                                  languages=tuple(langs), file=final_name, enabled=bool(old.get('enabled', True)),
                                  bind='always' if old.get('bind') == 'always' else 'game',
                                  extra_games=tuple(old.get('extra_games') or ()),
                                  counts=dict(counts, names=names_total if names_total else counts['names']),
                                  version=version, source=source, license=license, origin=origin,
                                  revision=digest.hexdigest()[:16], installed_at=time.time(), stats=stats.to_dict())
            registry['dictionaries'][dictionary_id] = info.to_dict()
            _save_registry(registry)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
    return InstallResult(info, replaced=previous is not None, warnings=warnings,
                         message=f'{info.title}：{counts["concepts"]} 个条目、{counts["names"]} 个名称、'
                                 f'{counts["quests"]} 个剧情 / {counts["dialogue"]} 句对话')


def install_bundle(path: str | Path, *, force: bool = False, progress=None, cancel_check=None) -> InstallResult:
    from .corpus_bundle import parse_bundle
    parsed = parse_bundle(path, progress=progress, cancel_check=cancel_check)
    manifest = parsed.manifest
    result = install_concepts(manifest.bundle_id, manifest.title, concepts=parsed.concepts, dialogue=parsed.dialogue,
                              game_names=manifest.game_names, languages=manifest.languages, origin='bundle',
                              version=manifest.version, source=manifest.source or Path(path).name,
                              license=manifest.license, empty_values=parsed.empty_values, force=force)
    if parsed.skipped_rows:
        result.warnings.append(f'跳过 {parsed.skipped_rows} 行无法识别的数据')
    return result


# ------------------------------------------------------------ reading
_CACHE: dict[str, 'OfficialDictionary'] = {}


class OfficialDictionary:
    def __init__(self, info: DictionaryInfo):
        self.info = info
        self._local = threading.local()
        self._trigram = None

    @classmethod
    def open(cls, info: DictionaryInfo) -> 'OfficialDictionary':
        key = f'{info.id}:{info.revision}'
        with _LOCK:
            cached = _CACHE.get(key)
            if cached is None:
                cached = _CACHE[key] = cls(info)
            return cached

    def _db(self) -> sqlite3.Connection:
        db = getattr(self._local, 'db', None)
        if db is None:
            uri = read_only_uri(self.info.path)
            db = sqlite3.connect(uri, uri=True, check_same_thread=True)
            self._local.db = db
        return db

    @property
    def trigram(self) -> bool:
        if self._trigram is None:
            row = self._db().execute("SELECT value FROM meta WHERE key='trigram'").fetchone()
            self._trigram = bool(row and json.loads(row[0]))
        return self._trigram

    def _in(self, column: str, keys: Sequence[str], extra: str = '', params: Sequence = ()) -> list[tuple]:
        rows: list[tuple] = []
        keys = list(dict.fromkeys(keys))
        db = self._db()
        for start in range(0, len(keys), 400):
            chunk = keys[start:start + 400]
            marks = ','.join('?' * len(chunk))
            rows.extend(db.execute(
                f'SELECT n.concept, n.lang, n.text, n.norm, n.phon, n.count, c.key, c.category, c.kind '
                f'FROM names n JOIN concepts c ON c.id = n.concept WHERE n.{column} IN ({marks}){extra}',
                (*chunk, *params)))
        return rows

    def lookup(self, norms: Sequence[str]) -> list[tuple]:
        return self._in('norm', norms)

    def lookup_phonetic(self, phons: Sequence[str]) -> list[tuple]:
        return self._in('phon', phons)

    def names_of(self, concept_ids: Iterable[int]) -> dict[int, dict[str, list[tuple[str, int]]]]:
        ids = list(dict.fromkeys(int(i) for i in concept_ids))
        out: dict[int, dict[str, list[tuple[str, int]]]] = {}
        db = self._db()
        for start in range(0, len(ids), 400):
            chunk = ids[start:start + 400]
            marks = ','.join('?' * len(chunk))
            for concept, lang, text, count, primary in db.execute(
                    f'SELECT concept, lang, text, count, is_primary FROM names WHERE concept IN ({marks}) '
                    f'ORDER BY concept, lang, count DESC, is_primary DESC, rowid', chunk):
                out.setdefault(concept, {}).setdefault(lang, []).append((text, count))
        return out

    def search(self, query: str, *, limit: int = 200) -> list[dict]:
        """Concepts whose name starts with or contains ``query`` (prefix first)."""
        key = normalize_term(query)
        if not key:
            return []
        db = self._db()
        seen: dict[int, None] = {}
        for (concept,) in db.execute('SELECT DISTINCT concept FROM names WHERE norm >= ? AND norm < ? LIMIT ?',
                                     (key, key + '\U0010ffff', limit)):
            seen.setdefault(concept)
        if len(seen) < limit:
            if self.trigram and len(key) >= 3:
                sql = ('SELECT DISTINCT n.concept FROM names_fts f JOIN names n ON n.rowid = f.rowid '
                       'WHERE names_fts MATCH ? LIMIT ?')
                params = ('"' + key.replace('"', '""') + '"', limit)
            else:
                sql = "SELECT DISTINCT concept FROM names WHERE norm LIKE ? ESCAPE '\\' LIMIT ?"
                params = ('%' + key.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%', limit)
            for (concept,) in db.execute(sql, params):
                seen.setdefault(concept)
                if len(seen) >= limit:
                    break
        return self.describe(list(seen)[:limit])

    def describe(self, concept_ids: Sequence[int]) -> list[dict]:
        if not concept_ids:
            return []
        db = self._db()
        marks = ','.join('?' * len(concept_ids))
        meta = {row[0]: row[1:] for row in db.execute(
            f'SELECT id, key, kind, category FROM concepts WHERE id IN ({marks})', list(concept_ids))}
        names = self.names_of(concept_ids)
        return [dict(id=cid, key=meta[cid][0], kind=meta[cid][1], category=meta[cid][2], names=names.get(cid, {}))
                for cid in concept_ids if cid in meta]

    def concept_ids_for_keys(self, keys: Sequence[str]) -> list[int]:
        db = self._db()
        out = []
        for start in range(0, len(keys), 400):
            chunk = list(keys[start:start + 400])
            marks = ','.join('?' * len(chunk))
            out.extend(row[0] for row in db.execute(f'SELECT id FROM concepts WHERE key IN ({marks})', chunk))
        return out

    def quests(self, lang: str) -> list[tuple[str, str, int]]:
        return [tuple(row) for row in self._db().execute(
            "SELECT quest, COALESCE(MAX(NULLIF(title, '')), quest), COUNT(*) FROM dialogue WHERE lang = ? "
            'GROUP BY quest ORDER BY MIN(rowid)',
            (lang,))]

    def dialogue_languages(self) -> list[str]:
        return [row[0] for row in self._db().execute('SELECT DISTINCT lang FROM dialogue ORDER BY lang')]

    def dialogue(self, quest: str, lang: str) -> list[tuple[int, str, str]]:
        return [tuple(row) for row in self._db().execute(
            'SELECT seq, speaker, text FROM dialogue WHERE quest = ? AND lang = ? ORDER BY seq, rowid', (quest, lang))]


def active(game_names: Iterable[str] = ()) -> list[OfficialDictionary]:
    names = [str(n) for n in game_names if str(n or '').strip()]
    return [OfficialDictionary.open(info) for info in installed() if info.enabled and info.matches(names)]


def identity(dictionaries: Sequence[OfficialDictionary]) -> str:
    return ','.join(sorted(f'{d.info.id}@{d.info.revision}' for d in dictionaries))


# ------------------------------------------------------------ recall
@dataclass
class Hit:
    dictionary: str
    concept: int
    key: str
    category: str
    surface: str              # the span of the subtitle text
    matched: str              # the official name it matched
    lang: str
    kind: str                 # 'exact' | 'phonetic'
    names: dict = field(default_factory=dict)   # lang -> [(text, count)]
    score: tuple = ()

    def forms(self, lang: str) -> list[tuple[str, int]]:
        return list(self.names.get(lang, ()))


def _surface_keys(text: str) -> dict[str, str]:
    """normalized candidate span -> the original-looking surface."""
    text = unicodedata.normalize('NFKC', str(text or ''))
    keys: dict[str, str] = {}
    # Chunks between spaces / punctuation; one holding CJK gives every span, so
    # mixed names such as 「灵石001号」 or 「コハク港」 are found too.
    for chunk in re.split(r'[\s　-〃〈-】！-／：-＠,.!?;:()\[\]{}"\'"]+', text):
        if not CJK_RUN.search(chunk):
            continue
        norm = normalize_term(chunk)
        n = len(norm)
        for i in range(n):
            for length in range(2, min(MAX_SPAN, n - i) + 1):
                keys.setdefault(norm[i:i + length], norm[i:i + length])
    words = WORD.findall(text)
    for i in range(len(words)):
        for length in range(1, 5):
            if i + length > len(words):
                break
            surface = ' '.join(words[i:i + length])
            norm = normalize_term(surface)
            if len(norm) >= 3:
                keys.setdefault(norm, surface)
    return keys


def _phonetic_keys(text: str, lang: str) -> dict[str, str]:
    keys: dict[str, str] = {}
    text = unicodedata.normalize('NFKC', str(text or ''))
    if lang in {'zh-Hans', 'zh-Hant', 'zh'}:
        try:
            from ..subtitle_rules.text_similarity import phonetic_text
        except Exception:
            return keys
        for run in HAN_RUN.findall(text):
            for i in range(len(run)):
                for length in range(2, min(8, len(run) - i) + 1):
                    piece = run[i:i + length]
                    value = phonetic_text(piece)
                    if len(value) >= 4:
                        keys.setdefault('zh:' + value, piece)
    elif lang == 'ja':
        for run in KANA_RUN.findall(text):
            norm = _hiragana(normalize_term(run))
            for i in range(len(norm)):
                for length in range(2, min(12, len(norm) - i) + 1):
                    keys.setdefault('ja:' + norm[i:i + length], run)
    return keys


def recall(texts: Sequence[str], *, source_lang: str, dictionaries: Sequence[OfficialDictionary],
           k: int = 12, phonetic: bool = True) -> list[Hit]:
    """Top-K official names that occur in, or sound like spans of, ``texts``."""
    source_lang = language_code(source_lang) or source_lang
    joined = '\n'.join(str(t or '') for t in texts)
    if not joined.strip() or not dictionaries:
        return []
    surface = _surface_keys(joined)
    sounds = _phonetic_keys(joined, source_lang) if phonetic else {}
    best: dict[tuple[str, int], Hit] = {}
    for dictionary in dictionaries:
        found = [(row, 'exact') for row in dictionary.lookup(list(surface))]
        if sounds:
            found += [(row, 'phonetic') for row in dictionary.lookup_phonetic(list(sounds))]
        for (concept, lang, text, norm, phon, count, key, category, kind), how in found:
            if how == 'exact':
                span = surface.get(norm, text)
                rank = 3 if lang == source_lang else 2
            else:
                span = sounds.get(phon, '')
                if normalize_term(span) == norm:
                    continue        # already an exact hit
                rank = 1
            if len(norm) < 2:
                continue
            score = (rank, len(norm), int(count or 0))
            ident = (dictionary.info.id, concept)
            old = best.get(ident)
            if old is None or score > old.score:
                best[ident] = Hit(dictionary.info.id, concept, key, category, span, text, lang, how, score=score)
    hits = sorted(best.values(), key=lambda h: h.score, reverse=True)
    accepted: list[Hit] = []
    for hit in hits:
        span = normalize_term(hit.surface)
        if any(other.kind == 'exact' and span and span != normalize_term(other.surface)
               and span in normalize_term(other.surface) for other in accepted):
            continue            # inside a longer accepted name
        accepted.append(hit)
        if len(accepted) >= k:
            break
    by_dictionary: dict[str, list[Hit]] = {}
    for hit in accepted:
        by_dictionary.setdefault(hit.dictionary, []).append(hit)
    lookup = {d.info.id: d for d in dictionaries}
    for dictionary_id, group in by_dictionary.items():
        names = lookup[dictionary_id].names_of(h.concept for h in group)
        for hit in group:
            hit.names = names.get(hit.concept, {})
    return accepted


# ------------------------------------------------------------ AI hints
PROOFREAD_RULE = ('官方辞典（只读参考，来自用户安装的游戏语料包）：下面列出本批字幕里出现或读音相近的官方名称。'
                  '它只是候选证据，不是用户词库的确认映射；读音相近不等于必须改，仍按上面的证据规则决定。')
TRANSLATION_RULE = ('official_dictionary 是游戏官方多语对照的只读参考：source 是原文里出现的名称，translations '
                    '按官方出现次数从高到低排列；多数情况用次数最高的译名，有多个译名时按上下文选择。'
                    'glossary / translation_terminology（用户词库）与它冲突时以用户词库为准。')


def _context_games() -> list[str]:
    names: list[str] = []
    try:
        from ..recognition.run_context import get_runtime_context
        game = str(getattr(get_runtime_context(), 'game_name', '') or '')
        if game:
            names.append(game)
    except Exception:
        pass
    try:
        from .terminology import runtime_snapshot
        snapshot = runtime_snapshot()
    except Exception:
        return names
    return names + [name for library in snapshot.libraries for name in (library.name, library.id) if name]


def task_language() -> str:
    """The language of the running recognition task (zh resolved to its script)."""
    try:
        from ..recognition.run_context import get_runtime_context
        context = get_runtime_context()
    except Exception:
        return 'zh-Hans'
    code = str(getattr(context, 'task_language', '') or getattr(context, 'requested_language', '') or 'zh')
    if code in {'zh', 'auto', 'und', ''}:
        code = str(getattr(context, 'chinese_script', '') or 'zh-Hans')
    return language_code(code) or code


def proofread_hints(texts: Sequence[str], language: str, *, game_names: Iterable[str] | None = None,
                    k: int = 10) -> str:
    """Prompt block for one proofreading batch, or '' (the prompt then stays unchanged)."""
    try:
        dictionaries = active(_context_games() if game_names is None else game_names)
        if not dictionaries:
            return ''
        hits = recall(texts, source_lang=language, dictionaries=dictionaries, k=k)
    except (sqlite3.Error, OSError, DictionaryError):
        return ''
    lang = language_code(language) or language
    lines = []
    for hit in hits:
        forms = hit.forms(lang) or hit.forms(hit.lang)
        if not forms:
            continue
        official = forms[0][0]
        label = f'（{hit.category}）' if hit.category else ''
        if hit.kind == 'phonetic' or normalize_term(hit.surface) != normalize_term(official):
            others = '、'.join(text for text, _ in forms[1:3])
            more = f'；其他写法：{others}' if others else ''
            lines.append(f'\n- 「{hit.surface}」读音或写法接近官方名称「{official}」{label}{more}')
        else:
            lines.append(f'\n- 「{official}」是官方名称{label}')
    if not lines:
        return ''
    record_hits(hits)
    return '\n' + PROOFREAD_RULE + ''.join(lines)


@dataclass
class TranslationRecall:
    dictionaries: list[OfficialDictionary]
    source_lang: str
    target_lang: str
    k: int = 12

    @property
    def identity(self) -> str:
        return identity(self.dictionaries)

    def terms(self, texts: Sequence[str]) -> list[dict]:
        try:
            hits = recall(texts, source_lang=self.source_lang, dictionaries=self.dictionaries, k=self.k)
        except (sqlite3.Error, OSError):
            return []
        out = []
        for hit in hits:
            targets = hit.forms(self.target_lang)
            if not targets:
                continue
            row = dict(source=hit.surface if hit.kind == 'exact' else hit.matched,
                       translations=[dict(text=text, count=count) for text, count in targets[:4]])
            if hit.category:
                row['category'] = hit.category
            if hit.kind == 'phonetic':
                row['heard_as'] = hit.surface
            out.append(row)
        if out:
            record_hits(hits)
        return out


def translation_recall(source_lang: str, target_lang: str, game_context: str = '', *,
                       game_names: Iterable[str] = ()) -> TranslationRecall | None:
    """A recall bound to the dictionaries this translation should use, or None."""
    low = str(target_lang or '').casefold()
    if low.startswith('zh'):
        target = 'zh-Hant' if any(mark in low for mark in ('hant', 'tw', 'hk')) else 'zh-Hans'
    else:
        target = language_code(target_lang)
    names = [*game_names, str(game_context or '')]
    try:
        dictionaries = active(names + _context_games())
    except (OSError, ValueError):
        return None
    if not dictionaries:
        return None
    return TranslationRecall(dictionaries, language_code(source_lang) or source_lang, target)


# ------------------------------------------------------------ hit statistics and promotion
def record_hits(hits: Sequence[Hit]) -> None:
    if not hits:
        return
    path = store_dir() / HITS_FILE
    with _LOCK:
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            data = {}
        if not isinstance(data, dict):
            data = {}
        for hit in hits:
            bucket = data.setdefault(hit.dictionary, {})
            bucket[hit.key] = int(bucket.get(hit.key, 0)) + 1
        try:
            _atomic_json(path, data)
        except OSError:
            pass


def top_hits(dictionary_id: str, limit: int = 50) -> list[tuple[str, int]]:
    try:
        data = json.loads((store_dir() / HITS_FILE).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return []
    bucket = data.get(dictionary_id) if isinstance(data, dict) else None
    if not isinstance(bucket, dict):
        return []
    return sorted(((str(k), int(v)) for k, v in bucket.items()), key=lambda kv: (-kv[1], kv[0]))[:limit]


def promotion_concepts(dictionary: OfficialDictionary, concept_ids: Sequence[int],
                       languages: Sequence[str] | None = None) -> list[dict]:
    """Rows for ``multilingual_terms.import_concepts``: the top form per language."""
    from .multilingual_terms import name_record
    wanted = {language_code(x) for x in languages} if languages else None
    rows = []
    for item in dictionary.describe(list(concept_ids)):
        names = {}
        for lang, forms in item['names'].items():
            if wanted is not None and lang not in wanted:
                continue
            if lang not in {'zh-Hans', 'zh-Hant', 'ja', 'en', 'ko'} or not forms:
                continue
            top, *rest = [text for text, _ in forms]
            names[lang] = name_record(top, aliases=rest[:3], sources=[f'官方辞典:{dictionary.info.id}'],
                                      origin='官方辞典')
        if not names:
            continue
        stable = uuid.uuid5(uuid.NAMESPACE_URL, f'2byteasr-official:{dictionary.info.id}:{item["key"]}').hex
        category = item['category'] or '其他'
        rows.append(dict(id='concept:' + stable, names=names, category=category, categories=[category],
                         candidates={}, description=f'官方辞典 {dictionary.info.title}'))
    return rows


def promote(legacy, library_id: str, dictionary: OfficialDictionary, concept_ids: Sequence[int],
            languages: Sequence[str] | None = None):
    """Copy concepts into the user's glossary library; returns import stats."""
    from .multilingual_terms import import_concepts
    rows = promotion_concepts(dictionary, concept_ids, languages)
    if not rows:
        raise DictionaryError('选中的条目没有可用的名称')
    return import_concepts(legacy, library_id, rows)
