"""Local bounded tracking cache. A run and all of its key blocks commit together."""
from bisect import bisect_left
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import time

from ..timeline.object_masks import Key, Shape

MAX_BYTES = 128 << 20


def run_id(source, anchor, mask, direction, low, high, step, model, worker, *, profile='standard'):
    def identity(path):
        path = Path(path).resolve(strict=True)
        stat = path.stat()
        return str(path), stat.st_size, stat.st_mtime_ns
    n = bisect_left(mask.keys, anchor, key=lambda k:k.ms)
    neighbours = mask.keys[n:n+1] if n < len(mask.keys) and mask.keys[n].ms == anchor else mask.keys[max(n-1,0):n+1]
    keys = [(k.ms,k.ease,k.shape.to_dict()) for k in mask.keys if k.manual or k in neighbours]
    helpers = [identity(p) for name in ('mask_motion_cuda.py','mask_nvdec.py','mask_stream.py')
               if (p := Path(worker).with_name(name)).is_file()] if profile=='standard' else []
    signature = (13,profile,helpers,identity(source.path),source.max_side,identity(model),identity(worker),
                 anchor,direction,low,high,step,keys)
    return hashlib.sha256(json.dumps(signature, separators=(',',':')).encode()).hexdigest()


def _connect(folder):
    folder.mkdir(parents=True,exist_ok=True)
    db = sqlite3.connect(folder/'tracks.db', timeout=.25)
    db.execute('PRAGMA foreign_keys=ON')
    db.execute('CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, touched REAL, bytes INTEGER, span TEXT)')
    db.execute('CREATE TABLE IF NOT EXISTS blocks (run TEXT REFERENCES runs(id) ON DELETE CASCADE, ordinal INTEGER, payload BLOB, PRIMARY KEY(run,ordinal))')
    return db


def read(folder, token, cancel):
    try:
        with closing(_connect(folder)) as db, db:
            db.execute('BEGIN')
            row = db.execute('SELECT span FROM runs WHERE id=?',(token,)).fetchone()
            if row is None:
                return None
            keys = []
            for (block,) in db.execute('SELECT payload FROM blocks WHERE run=? ORDER BY ordinal',(token,)):
                if cancel():
                    return None
                keys.extend(Key(ms,Shape.from_dict(shape),False) for ms,shape in json.loads(block))
            db.execute('UPDATE runs SET touched=? WHERE id=?',(time.time(),token))
            return tuple(keys), json.loads(row[0])
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError):
        return None


def write(folder, token, keys, span, cancel):
    try:
        with closing(_connect(folder)) as db, db:
            db.execute('INSERT OR REPLACE INTO runs VALUES(?,?,0,?)',(token,time.time(),json.dumps(span)))
            total = 0
            for first in range(0,len(keys),32):
                block = json.dumps([(k.ms,k.shape.to_dict()) for k in keys[first:first+32]],separators=(',',':')).encode()
                total += len(block)
                if total > MAX_BYTES or cancel():
                    db.rollback()
                    return
                db.execute('INSERT INTO blocks VALUES(?,?,?)',(token,first,block))
            db.execute('UPDATE runs SET bytes=? WHERE id=?',(total,token))
            used = 0
            for key,size in db.execute('SELECT id,bytes FROM runs ORDER BY touched DESC').fetchall():
                used += size
                if used > MAX_BYTES:
                    db.execute('DELETE FROM runs WHERE id=?',(key,))
    except (OSError,sqlite3.Error):
        pass

