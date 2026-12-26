"""Search over many analysed videos: a line, a chapter, a character or a kind of event, and where it is.

One SQLite file keeps every analysed version of every project. It is an index next to the projects, not a
part of them: it can be deleted and built again. A search reads the newest version of each project unless
one is named. Text is compared simplified and casefolded, so either script finds the other.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import sqlite3
import time

from .contract import CONTENT_TYPES, EVENT_KINDS, ContractError, Understanding
from .lexicon import fold

_TABLES = """
CREATE TABLE IF NOT EXISTS versions (id INTEGER PRIMARY KEY, project TEXT NOT NULL, source_key TEXT NOT NULL, title TEXT, game TEXT,
  saved REAL NOT NULL, payload TEXT NOT NULL, UNIQUE (project, source_key));
CREATE TABLE IF NOT EXISTS nodes (version INTEGER NOT NULL, kind TEXT NOT NULL, node TEXT NOT NULL, start_ms INTEGER, end_ms INTEGER,
  label TEXT, tag TEXT, folded TEXT, names TEXT);
CREATE INDEX IF NOT EXISTS nodes_by_version ON nodes (version, kind, tag);
CREATE TABLE IF NOT EXISTS names (version INTEGER NOT NULL, name TEXT NOT NULL, folded TEXT NOT NULL, category TEXT, cue TEXT, start_ms INTEGER, end_ms INTEGER);
CREATE INDEX IF NOT EXISTS names_by_name ON names (folded, version);
"""


@dataclass(frozen=True)
class Hit:
    project: str
    title: str
    kind: str                       # cue / event / chapter / goal / name
    node: str
    start_ms: int
    end_ms: int
    label: str
    tag: str = ''                   # event kind, content type, goal status or name category


class Library:
    def __init__(self, path=':memory:'):
        if path != ':memory:':
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.executescript(_TABLES)

    def close(self):
        self.db.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    # ------------------------------------------------------------ storing

    def add(self, result: Understanding, *, saved: float | None = None) -> bool:
        """Stores a version. False when exactly these captions are stored already; then only its wording is renewed."""
        with self.db:
            old = self.db.execute('SELECT id FROM versions WHERE project = ? AND source_key = ?', (result.project_id, result.source_key)).fetchone()
            if old:
                self._drop(old[0])
            row = self.db.execute('INSERT INTO versions (project, source_key, title, game, saved, payload) VALUES (?, ?, ?, ?, ?, ?)',
                                  (result.project_id, result.source_key, result.video.title, result.video.game, time.time() if saved is None else saved,
                                   json.dumps(result.to_dict(), ensure_ascii=False)))
            version = row.lastrowid
            nodes = [(version, 'cue', cue.id, cue.start_ms, cue.end_ms, cue.text, cue.speaker, fold(cue.text), '') for cue in result.cues]
            about = goal_words(result)
            nodes += [(version, 'event', event.id, event.start_ms, event.end_ms, event.text, event.kind,
                       fold(' '.join((EVENT_KINDS[event.kind], event.text, *about.get(event.id, ())))), fold(' '.join(event.terms))) for event in result.events]
            nodes += [(version, 'goal', arc.id, arc.start_ms, arc.end_ms, arc.goal, arc.status, fold(arc.goal), fold(' '.join(arc.terms))) for arc in result.arcs]
            for detail, chapters in result.chapters.items():
                nodes += [(version, f'chapter-{detail}', row.id, row.start_ms, row.end_ms, row.title, row.content_type,
                           fold(' '.join((row.title, row.summary_text, *row.keywords, CONTENT_TYPES[row.content_type]))), fold(' '.join(row.terms))) for row in chapters]
            self.db.executemany('INSERT INTO nodes VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)', nodes)
            self.db.executemany('INSERT INTO names VALUES (?, ?, ?, ?, ?, ?, ?)',
                                [(version, row.canonical, fold(row.canonical), row.category, row.cue_id, row.start_ms, row.end_ms) for row in result.mentions])
        return old is None

    def _drop(self, version):
        for table, column in (('nodes', 'version'), ('names', 'version'), ('versions', 'id')):
            self.db.execute(f'DELETE FROM {table} WHERE {column} = ?', (version,))

    def remove(self, project: str) -> int:
        """Forgets every version of a project; returns how many there were."""
        with self.db:
            rows = self.db.execute('SELECT id FROM versions WHERE project = ?', (project,)).fetchall()
            for version, in rows:
                self._drop(version)
        return len(rows)

    def versions(self, project: str) -> list[tuple[str, float]]:
        """(source key, saved at) of a project, newest first."""
        return self.db.execute('SELECT source_key, saved FROM versions WHERE project = ? ORDER BY saved DESC, id DESC', (project,)).fetchall()

    def projects(self) -> list[tuple[str, str, str]]:
        """(project, title, game) of every project in its newest version."""
        return self.db.execute(f'SELECT project, title, game FROM versions WHERE id IN ({_NEWEST}) ORDER BY project').fetchall()

    def load(self, project: str, key: str | None = None) -> Understanding:
        row = self.db.execute('SELECT payload FROM versions WHERE project = ? AND (? IS NULL OR source_key = ?) ORDER BY saved DESC, id DESC LIMIT 1',
                              (project, key, key)).fetchone()
        if row is None:
            raise ContractError(f'索引里没有工程 {project}' + (f' 的版本 {key}' if key else ''))
        return Understanding.from_dict(json.loads(row[0]))

    # ------------------------------------------------------------ finding

    def search(self, text: str = '', *, kinds=('chapter-standard', 'event', 'goal', 'cue'), role: str = '', event: str = '', content_type: str = '',
               project: str = '', game: str = '', limit: int = 50) -> list[Hit]:
        """Every word of ``text`` must occur. ``role`` keeps what names that character, ``event`` one kind of event,
        ``content_type`` chapters of that type. Chapters first, then events, goals and captions, each in time order."""
        if event:
            if event not in EVENT_KINDS:
                raise ValueError(f'未知的事件类型：{event}')
            kinds = ('event',)
        if content_type:
            if content_type not in CONTENT_TYPES:
                raise ValueError(f'未知的内容类型：{content_type}')
            kinds = tuple(kind for kind in kinds if kind.startswith('chapter-')) or ('chapter-standard',)
        where, values = [f'v.id IN ({_NEWEST})', f'n.kind IN ({", ".join("?" * len(kinds))})'], list(kinds)
        for word in fold(text).split():
            where.append("(n.folded LIKE ? ESCAPE '\\' OR n.names LIKE ? ESCAPE '\\')")
            values += [_like(word)] * 2
        if role:
            where.append("(n.names LIKE ? ESCAPE '\\' OR n.folded LIKE ? ESCAPE '\\')")
            values += [_like(fold(role))] * 2
        for column, value in (('n.tag', event or content_type), ('v.project', project), ('v.game', game)):
            if value:
                where.append(f'{column} = ?')
                values.append(value)
        order = ' '.join(f"WHEN '{kind}' THEN {at}" for at, kind in enumerate(('chapter-coarse', 'chapter-standard', 'chapter-fine', 'event', 'goal', 'cue')))
        rows = self.db.execute(f'SELECT v.project, v.title, n.kind, n.node, n.start_ms, n.end_ms, n.label, n.tag FROM nodes n JOIN versions v ON v.id = n.version '
                               f'WHERE {" AND ".join(where)} ORDER BY CASE n.kind {order} END, v.project, n.start_ms LIMIT ?', (*values, limit))
        return [Hit(*row) for row in rows]

    def where_is(self, name: str, *, limit: int = 200) -> list[Hit]:
        """Every place a character or term is named, in every project."""
        rows = self.db.execute(f"SELECT v.project, v.title, 'name', m.cue, m.start_ms, m.end_ms, m.name, m.category FROM names m JOIN versions v ON v.id = m.version "
                               f"WHERE v.id IN ({_NEWEST}) AND m.folded LIKE ? ESCAPE '\\' ORDER BY v.project, m.start_ms LIMIT ?", (_like(fold(name)), limit))
        return [Hit(*row) for row in rows]

    def roles(self) -> list[tuple[str, str, int, int]]:
        """(name, category, projects, times) over the newest versions, the most common first."""
        return self.db.execute(f'SELECT name, category, COUNT(DISTINCT version), COUNT(*) FROM names WHERE version IN ({_NEWEST}) '
                               'GROUP BY name, category ORDER BY 3 DESC, 4 DESC, name').fetchall()


def goal_words(result: Understanding) -> dict[str, list[str]]:
    """Event id -> the goal it belongs to and its names: 「倒了」 alone does not say who fell."""
    rows: dict[str, list[str]] = {}
    for arc in result.arcs:
        for step in arc.steps:
            rows.setdefault(step.event_id, []).extend((arc.goal, *arc.terms))
    return rows


_NEWEST = ('SELECT id FROM versions a WHERE NOT EXISTS (SELECT 1 FROM versions b WHERE b.project = a.project AND '
           '(b.saved > a.saved OR b.saved = a.saved AND b.id > a.id))')


def _like(word: str) -> str:
    return '%' + word.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'
