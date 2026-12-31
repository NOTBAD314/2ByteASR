"""Local-only, opt-in media index. Mounts never own or delete the source files."""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QObject, QTimer, Signal


def tools_dir():
    from twobyteasr.projects.studio_project import studio_settings_path
    return Path(os.environ.get('TWOBYTEASR_EDITOR_TOOLS_DIR') or studio_settings_path().parent / 'editor-tools')


def normalized(text):
    return unicodedata.normalize('NFKC', str(text)).casefold().strip()


@lru_cache(maxsize=8192)
def search_keys(text):
    name = normalized(text)
    if not any('\u3400' <= char <= '\u9fff' for char in name):
        return name, name, name
    from pypinyin import lazy_pinyin
    parts = lazy_pinyin(name, errors=lambda chunk: list(chunk))
    return name, ''.join(parts), ''.join(part[:1] for part in parts)


def match_score(query, keys):
    name, roman, initials = keys
    if not query:
        return 0
    if name == query:
        return 100
    if initials.startswith(query) and initials != name:
        return 85
    if roman.startswith(query) and roman != name:
        return 80
    if name.startswith(query):
        return 75
    return 60 if any(query in key for key in keys) else -1


def classify(path):
    tokens = normalized(str(path))
    ext = Path(path).suffix.lower()
    if ext in ('.wav', '.mp3', '.m4a', '.aac', '.ogg', '.flac', '.opus', '.aiff'):
        return 'bgm' if any(key in tokens for key in ('bgm', 'music', '配乐', '配樂', '音乐', '音樂')) else 'sfx'
    if ext in ('.mp4', '.mkv', '.mov', '.webm', '.avi', '.m4v', '.ts'):
        return 'green' if any(key in tokens for key in ('绿幕', '綠幕', 'green')) else 'video'
    if ext in ('.gif', '.webp') or (ext in ('.png', '.apng') and any(key in tokens for key in ('表情', '贴纸', '貼紙', 'sticker', 'meme'))):
        return 'sticker'
    return 'image' if ext in ('.png', '.jpg', '.jpeg', '.bmp', '.avif', '.tif', '.tiff') else None


def _tokens(fields):
    grams = {field[start:start + size] for field in fields for size in (1, 2, 3)
             for start in range(len(field) - size + 1)}
    return ' '.join('g' + gram.encode().hex() for gram in grams)


class AssetVault:
    def __init__(self, database=None):
        self.path = Path(database or tools_dir() / 'vault.sqlite3')
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        with closing(self.connect()) as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='keep_marks'").fetchone() is None:
                # One transaction: each statement used to wait for the disk on its own (0.1-0.4 s, page opening).
                db.executescript('''PRAGMA journal_mode=WAL; BEGIN IMMEDIATE;
                  CREATE TABLE IF NOT EXISTS roots(path TEXT PRIMARY KEY);
                  CREATE TABLE IF NOT EXISTS dirs(path TEXT PRIMARY KEY, root TEXT NOT NULL);
                  CREATE TABLE IF NOT EXISTS assets(id INTEGER PRIMARY KEY, path TEXT UNIQUE, parent TEXT,
                    root TEXT, name TEXT, roman TEXT, initials TEXT, kind TEXT, modified INTEGER, size INTEGER,
                    favorite INTEGER DEFAULT 0, tags TEXT DEFAULT '[]', duration_ms INTEGER, thumbnail BLOB);
                  CREATE INDEX IF NOT EXISTS by_parent ON assets(parent);
                  CREATE INDEX IF NOT EXISTS by_name ON assets(name);
                  CREATE INDEX IF NOT EXISTS by_initials ON assets(initials);
                  CREATE INDEX IF NOT EXISTS by_roman ON assets(roman);
                  CREATE VIRTUAL TABLE IF NOT EXISTS grams USING fts5(tokens);
                  CREATE TRIGGER IF NOT EXISTS forget_grams AFTER DELETE ON assets BEGIN
                    DELETE FROM grams WHERE rowid=old.id; END;
                  CREATE INDEX IF NOT EXISTS by_stamp ON assets(size, modified);
                  CREATE TABLE IF NOT EXISTS marks(path TEXT PRIMARY KEY, name TEXT, size INTEGER, modified INTEGER,
                    favorite INTEGER, tags TEXT);
                  CREATE TRIGGER IF NOT EXISTS keep_marks AFTER DELETE ON assets WHEN old.favorite=1 OR old.tags<>'[]' BEGIN
                    INSERT OR REPLACE INTO marks VALUES(old.path, old.name, old.size, old.modified, old.favorite, old.tags); END;
                  COMMIT;''')

    def connect(self):
        db = sqlite3.connect(self.path, timeout=3)
        db.row_factory = sqlite3.Row
        return db

    def _give_back_marks(self, db):
        """Stars and tags are the user's, the index is not. A file that left the index (its folder was renamed, it was
        written anew, its drive was away) finds them again by its path, or by its size and time under another path."""
        for by in ('a.path=m.path', "a.size=m.size AND a.modified=m.modified AND a.size>0"):
            rows = db.execute(f"SELECT m.path AS was, m.favorite, m.tags, a.id FROM marks m JOIN assets a ON {by}"
                              " WHERE a.favorite=0 AND a.tags='[]' ORDER BY a.name=m.name").fetchall()
            for row in {row['was']: row for row in rows}.values():
                self.edit(row['id'], tags=json.loads(row['tags']), favorite=row['favorite'])
                with db:
                    db.execute('DELETE FROM marks WHERE path=?', (row['was'],))

    def _paths(self, table):
        with closing(self.connect()) as db:
            return [row[0] for row in db.execute(f'SELECT path FROM {table} ORDER BY path')]

    def roots(self):
        return self._paths('roots')

    def directories(self):
        return self._paths('dirs')

    def mount(self, directory, scan=True):
        path = Path(directory).resolve(strict=True)
        if not path.is_dir():
            raise ValueError('必须选择文件夹')
        with self.lock, closing(self.connect()) as db, db:
            for row in db.execute('SELECT path FROM roots'):
                other = Path(row[0])
                if path != other and (path.is_relative_to(other) or other.is_relative_to(path)):
                    raise ValueError('素材目录已被另一挂载目录覆盖')
            db.execute('INSERT OR IGNORE INTO roots VALUES(?)', (str(path),))
        if scan:
            self.sync(path, recursive=True)
        return str(path)

    def unmount(self, directory):
        root = str(Path(directory).resolve())
        with self.lock, closing(self.connect()) as db, db:
            db.execute('DELETE FROM assets WHERE root=?', (root,))
            db.execute('DELETE FROM dirs WHERE root=?', (root,))
            db.execute('DELETE FROM roots WHERE path=?', (root,))

    def sync(self, directory, recursive=False, stopped=lambda: False):
        directory = Path(directory).resolve()
        with self.lock, closing(self.connect()) as db:
            root = next((row[0] for row in db.execute('SELECT path FROM roots')
                         if directory.is_relative_to(Path(row[0]))), None)
            if not root:
                return
            pending = [directory]
            while pending and not stopped():
                parent = pending.pop()
                try:
                    with os.scandir(parent) as iterator:
                        entries = list(iterator)
                except (FileNotFoundError, NotADirectoryError):
                    if parent != Path(root):
                        with db:
                            self._forget_dir(db, str(parent), root)
                    continue
                except OSError:
                    continue
                with db:
                    previous = {row['path']: row for row in db.execute('SELECT id,path,modified,size FROM assets WHERE parent=?', (str(parent),))}
                    known_dirs = {row[0] for row in db.execute('SELECT path FROM dirs WHERE root=? AND path>=? AND path<?',
                                  (root, str(parent) + os.sep, str(parent) + os.sep + chr(0x10ffff))) if Path(row[0]).parent == parent}
                    db.execute('INSERT OR IGNORE INTO dirs VALUES(?,?)', (str(parent), root))
                    for entry in entries:
                        if stopped():
                            return
                        try:
                            if entry.is_symlink() or getattr(os.path, 'isjunction', lambda path: False)(entry.path):
                                continue
                            if entry.is_dir(follow_symlinks=False):
                                if recursive or entry.path not in known_dirs:
                                    pending.append(Path(entry.path))
                                known_dirs.discard(entry.path)
                                continue
                            old = previous.pop(entry.path, None)
                            kind = classify(entry.path)
                            if not kind or not entry.is_file(follow_symlinks=False):
                                continue
                            stat = entry.stat(follow_symlinks=False)
                        except OSError:
                            continue
                        if old:
                            if (old['modified'], old['size']) != (stat.st_mtime_ns, stat.st_size):
                                db.execute('UPDATE assets SET modified=?,size=?,duration_ms=NULL,thumbnail=NULL WHERE id=?',
                                           (stat.st_mtime_ns, stat.st_size, old['id']))
                            continue
                        keys = search_keys(Path(entry.name).stem)
                        cursor = db.execute('INSERT INTO assets(path,parent,root,name,roman,initials,kind,modified,size) VALUES(?,?,?,?,?,?,?,?,?)',
                                            (entry.path, str(parent), root, *keys, kind, stat.st_mtime_ns, stat.st_size))
                        db.execute('INSERT INTO grams(rowid,tokens) VALUES(?,?)', (cursor.lastrowid, _tokens(keys)))
                    db.executemany('DELETE FROM assets WHERE id=?', [(row['id'],) for row in previous.values()])
                    for missing in known_dirs:
                        self._forget_dir(db, missing, root)
            self._give_back_marks(db)

    @staticmethod
    def _forget_dir(db, path, root):
        for table in ('assets', 'dirs'):
            db.execute(f'DELETE FROM {table} WHERE root=? AND (path=? OR (path>=? AND path<?))',
                       (root, path, path + os.sep, path + os.sep + chr(0x10ffff)))

    def edit(self, asset_id, *, tags=None, favorite=None):
        with self.lock, closing(self.connect()) as db, db:
            if favorite is not None:
                db.execute('UPDATE assets SET favorite=? WHERE id=?', (int(bool(favorite)), asset_id))
            if tags is not None:
                tags = list(dict.fromkeys(str(tag).strip()[:80] for tag in tags if str(tag).strip()))[:32]
                row = db.execute('SELECT name,roman,initials FROM assets WHERE id=?', (asset_id,)).fetchone()
                if row:
                    db.execute('UPDATE assets SET tags=? WHERE id=?', (json.dumps(tags, ensure_ascii=False), asset_id))
                    db.execute('UPDATE grams SET tokens=? WHERE rowid=?', (_tokens((*row, *(normalized(tag) for tag in tags))), asset_id))

    def cache(self, asset_id, modified, *, duration_ms=None, thumbnail=None):
        with closing(self.connect()) as db, db:
            db.execute('UPDATE assets SET duration_ms=COALESCE(?,duration_ms), thumbnail=COALESCE(?,thumbnail) WHERE id=? AND modified=?',
                       (duration_ms, thumbnail, asset_id, modified))

    def thumbnail(self, asset_id):
        with closing(self.connect()) as db:
            row = db.execute('SELECT thumbnail FROM assets WHERE id=?', (asset_id,)).fetchone()
            return row[0] if row else None

    @staticmethod
    def _filters(kind, favorite):
        conditions, params = [], []
        if kind:
            conditions.append('kind=?')
            params.append(kind)
        if favorite:
            conditions.append('favorite=1')
        return (' WHERE ' + ' AND '.join(conditions) if conditions else ''), params

    def browse(self, *, kind=None, favorite=False, offset=0, limit=200):
        """Every indexed file in name order, one page at a time (2026-12-10: the 素材库 grid scrolls
        through the whole library; ``search`` answers a typed query with its best matches only)."""
        where, params = self._filters(kind, favorite)
        limit, offset = max(1, min(int(limit), 500)), max(0, int(offset))
        with closing(self.connect()) as db:
            rows = db.execute('SELECT id,path,name,roman,initials,kind,favorite,tags,modified,duration_ms FROM assets'
                              + where + ' ORDER BY name, id LIMIT ? OFFSET ?', (*params, limit, offset)).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item['tags'] = json.loads(item['tags'])
            result.append(item)
        return result

    def count(self, *, kind=None, favorite=False):
        where, params = self._filters(kind, favorite)
        with closing(self.connect()) as db:
            return int(db.execute('SELECT count(*) FROM assets' + where, params).fetchone()[0])

    def search(self, text='', *, kind=None, favorite=False, limit=50):
        query = normalized(text)[:160]
        limit = max(1, min(int(limit), 200))
        conditions, params = [], []
        if kind:
            conditions.append('kind=?')
            params.append(kind)
        if favorite:
            conditions.append('favorite=1')
        filters = ''.join(' AND ' + clause for clause in conditions)
        result = {}
        fields = 'id,path,name,roman,initials,kind,favorite,tags,modified,duration_ms'
        with closing(self.connect()) as db:
            def take(prefix, args):
                for row in db.execute('SELECT ' + fields + ' FROM assets WHERE ' + prefix + filters + ' LIMIT ?', (*args, *params, limit)):
                    if row['id'] not in result:
                        item = dict(row)
                        item['tags'] = json.loads(item['tags'])
                        item['score'] = max(match_score(query, (item['name'], item['roman'], item['initials'])),
                                            50 if any(query in normalized(tag) for tag in item['tags']) else -1)
                        result[item['id']] = item
            if not query:
                take('1', ())
            else:
                take('name=?', (query,))
                for column in ('initials', 'roman', 'name'):
                    take(f'{column}>=? AND {column}<?', (query, query + chr(0x10ffff)))
                width = min(3, len(query))
                samples = {query[index:index + width] for index in range(len(query) - width + 1)}
                expression = ' AND '.join('g' + sample.encode().hex() for sample in sorted(samples))
                select = ('SELECT ' + fields + ' FROM grams JOIN assets ON assets.id=grams.rowid WHERE grams MATCH ?'
                          ' AND (instr(name,?) OR instr(roman,?) OR instr(initials,?) OR instr(lower(tags),?))'
                          + filters + ' LIMIT ?')
                for row in db.execute(select, (expression, query, query, query, query, *params, limit)):
                    if row['id'] not in result:
                        item = dict(row)
                        item['tags'] = json.loads(item['tags'])
                        item['score'] = max(50, match_score(query, (item['name'], item['roman'], item['initials'])))
                        result[item['id']] = item
        return sorted(result.values(), key=lambda item: (-item['score'], -item['favorite'], item['name'], item['id']))[:limit]


class VaultWatcher(QObject):
    changed = Signal()
    finished = Signal(str)
    failed = Signal(str)

    def __init__(self, vault, parent=None):
        super().__init__(parent)
        self.vault = vault
        self.watcher = QFileSystemWatcher(self)
        self.watcher.directoryChanged.connect(self.schedule)
        self.pending = {}
        self.busy = False
        self.stop = threading.Event()
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='vault-index')
        self.timer = QTimer(self, singleShot=True, interval=100)
        self.timer.timeout.connect(self._dispatch)
        self.finished.connect(self._ready)
        for root in vault.roots():
            self.schedule(root, True)

    def schedule(self, directory, recursive=False):
        self.pending[directory] = recursive or self.pending.get(directory, False)
        self.timer.start()

    def _dispatch(self):
        if self.busy or not self.pending or self.stop.is_set():
            return
        self.busy = True
        tasks, self.pending = self.pending, {}
        def run():
            error = ''
            try:
                for path, recursive in tasks.items():
                    self.vault.sync(path, recursive, self.stop.is_set)
            except (OSError, sqlite3.Error) as exc:
                error = str(exc)
            if not self.stop.is_set():
                self.finished.emit(error)
        self.pool.submit(run)

    def _ready(self, error):
        if self.stop.is_set():
            return
        self.busy = False
        target = set(self.vault.directories())
        current = set(self.watcher.directories())
        if current - target:
            self.watcher.removePaths(sorted(current - target))
        if target - current:
            rejected = self.watcher.addPaths(sorted(target - current))
            if rejected:
                error = error or f'{len(rejected)} 个目录无法监听，可手动刷新'
        if error:
            self.failed.emit(error)
        self.changed.emit()
        self._dispatch()

    def close(self):
        self.stop.set()
        self.timer.stop()
        self.pool.shutdown(wait=False, cancel_futures=True)
