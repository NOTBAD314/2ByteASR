"""A separate AssetVault index for user-picked sounds. No discovery, watcher or file deletion."""
from __future__ import annotations

from contextlib import closing
import json
import os
from pathlib import Path
import stat
import time

from ..media.shot_cache import source_stamp
from ..storage.storage_service import safe_path
from .local_asset_vault import AssetVault, _tokens, classify, match_score, normalized, search_keys, tools_dir
from .media_dependencies import local


def checked_path(value, *, folder=False):
    path = Path(value)
    if (not local(path) or path == path.parent or '..' in path.parts or ':' in str(path)[len(path.drive):]
            or path.is_relative_to(Path(__file__).resolve().parents[2] / 'assets')
            or not safe_path(path, (path.parent,))):
        raise ValueError('只接受明确选择的本机音效或文件夹，不支持网络、链接或内置资源')
    if folder:
        if not path.is_dir():
            raise ValueError('无法读取所选文件夹')
    elif classify(path) not in ('bgm', 'sfx') or not path.is_file():
        raise ValueError('音效已失联或格式不支持，请选择本机音频文件')
    return path


def audio_files(folder, stopped):
    """Recurse only below the single selected directory. Skip redirected subtrees."""
    root = checked_path(folder, folder=True)
    pending = [root]
    while pending:
        current = checked_path(pending.pop(), folder=True)
        if current != root and not current.is_relative_to(root):
            raise ValueError('文件夹位置已改变，已停止索引')
        with os.scandir(current) as entries:
            for entry in entries:
                if stopped():
                    raise InterruptedError('已取消索引')
                info = entry.stat(follow_symlinks=False)
                if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
                    continue
                if stat.S_ISDIR(info.st_mode):
                    pending.append(Path(entry.path))
                elif stat.S_ISREG(info.st_mode) and classify(entry.name) in ('sfx', 'bgm'):
                    yield checked_path(entry.path)


class SoundShelf(AssetVault):
    def __init__(self, database=None):
        super().__init__(database or tools_dir() / 'personal-sounds.sqlite3')
        with closing(self.connect()) as db, db:
            db.execute('CREATE TABLE IF NOT EXISTS picked(id INTEGER PRIMARY KEY AUTOINCREMENT, '
                       'path TEXT UNIQUE, stamp TEXT NOT NULL, used INTEGER NOT NULL DEFAULT 0)')

    def index(self, *, files=(), folder=None, stopped=lambda: False):
        if bool(files) == bool(folder):
            raise ValueError('请选择文件或一个文件夹')
        entries = audio_files(folder, stopped) if folder else (checked_path(value) for value in files)
        found = {}
        for path in entries:
            if stopped():
                raise InterruptedError('已取消索引')
            if len(found) >= 20000:
                raise ValueError('一次最多索引两万个音效，请选择更小的文件夹')
            signed = source_stamp(path, cancelled=stopped)
            found[signed[0]] = path, signed, search_keys(path.stem)
        with self.lock, closing(self.connect()) as db, db:
            for key, (path, signed, names) in found.items():
                if stopped():
                    raise InterruptedError('已取消索引')
                previous = db.execute('SELECT id, stamp FROM picked WHERE path=?', (key,)).fetchone()
                encoded = json.dumps(signed)
                if previous:
                    if previous['stamp'] != encoded:
                        db.execute('UPDATE picked SET stamp=? WHERE id=?', (encoded, previous['id']))
                        db.execute('UPDATE assets SET modified=?,size=?,duration_ms=NULL,thumbnail=NULL WHERE id=?',
                                   (signed[2], signed[1], previous['id']))
                    continue
                uid = db.execute('INSERT INTO picked(path,stamp) VALUES(?,?)', (key, encoded)).lastrowid
                db.execute('INSERT INTO assets(id,path,parent,root,name,roman,initials,kind,modified,size) '
                           'VALUES(?,?,?,?,?,?,?,?,?,?)',
                           (uid, str(path), str(path.parent), str(folder or path), *names, 'sfx', signed[2], signed[1]))
                db.execute('INSERT INTO grams(rowid,tokens) VALUES(?,?)', (uid, _tokens(names)))
        return len(found)

    def require_pick(self, uid, path):
        with closing(self.connect()) as db:
            item = db.execute('SELECT stamp FROM picked WHERE id=? AND path=?',
                              (uid, os.path.normcase(str(path)))).fetchone()
        if not item:
            raise ValueError('此音效已移出索引，请重新选择')
        actual = checked_path(path)
        if list(source_stamp(actual)) != json.loads(item['stamp']):
            raise ValueError('音效已改版，请重新选择文件后再使用')
        return actual

    def used(self, uid):
        with self.lock, closing(self.connect()) as db, db:
            db.execute('UPDATE picked SET used=? WHERE id=?', (time.time_ns(), uid))

    def recent(self, query='', *, favorite=False):
        with closing(self.connect()) as db:
            rows = db.execute('SELECT a.* FROM assets a JOIN picked p ON a.id=p.id WHERE p.used>0 '
                              'AND (?=0 OR a.favorite=1) ORDER BY p.used DESC, a.id DESC LIMIT 100',
                              (int(favorite),)).fetchall()
        text = normalized(query)
        result = []
        for row in rows:
            item = dict(row)
            item['tags'] = json.loads(item['tags'])
            if (not text or match_score(text, (item['name'], item['roman'], item['initials'])) >= 0
                    or any(text in normalized(tag) for tag in item['tags'])):
                result.append(item)
        return result

    def forget(self, uid):
        with self.lock, closing(self.connect()) as db, db:
            row = db.execute('SELECT path FROM assets WHERE id=?', (uid,)).fetchone()
            if row:
                db.execute('DELETE FROM assets WHERE id=?', (uid,))
                db.execute('DELETE FROM picked WHERE id=?', (uid,))
                # The general vault normally keeps stars for remounted folders.
                db.execute('DELETE FROM marks WHERE path=?', (row['path'],))
