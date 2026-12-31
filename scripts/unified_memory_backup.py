"""Take a byte-stable read-only copy. Never open the source with SQLite."""
import argparse
from pathlib import Path
import hashlib
import json
import os
import re
import shutil
import sqlite3
import tempfile


def digest(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    return h.hexdigest()


def signature(folder):
    return {p.relative_to(folder).as_posix():digest(p) for p in folder.rglob('*')
            if p.is_file() and not p.name.endswith('-shm')}


def collect(source, output):
    source=source.resolve(strict=True)
    output=output.resolve()
    if not (source/'memory.sqlite3').is_file() or output.is_relative_to(source):
        raise ValueError('Expected adaptive-asr and a distinct new backup directory')
    if any(p.is_symlink() or not p.resolve().is_relative_to(source) for p in source.rglob('*')):
        raise ValueError('Refuse redirected database files')
    before=signature(source)
    output.mkdir(parents=True,exist_ok=False)
    raw=output/'raw'
    shutil.copytree(source,raw,ignore=shutil.ignore_patterns('*-shm'))
    if signature(raw)!=before or signature(source)!=before:
        raise RuntimeError('File set changed during capture. Do not restore this attempt.')
    report={'source':str(source),'sha256':before,'databases':{}}
    with tempfile.TemporaryDirectory(dir=output) as private:
        working=Path(private)/'working'
        shutil.copytree(raw,working)
        for name in before:
            if not name.endswith(('.sqlite3','.sqlite','.db')):continue
            db=sqlite3.connect(working/name)
            try:
                target=output/'verified'/name
                target.parent.mkdir(parents=True,exist_ok=True)
                dest=sqlite3.connect(target)
                try:
                    db.backup(dest)
                    if dest.execute('pragma integrity_check').fetchall()!=[('ok',)]:
                        raise ValueError('corrupt snapshot')
                    entry=report['databases'][name]={'integrity':'ok'}
                    if name=='memory.sqlite3':
                        rows=dest.execute('select origin,action,cue,active,created from events').fetchall()
                        entry.update(events=len(rows),active=sum(bool(r[3]) for r in rows),
                            numeric_cue_ids=sum(bool(re.fullmatch('c[0-9]+',str(r[2]))) for r in rows),
                            first=min((r[4] for r in rows),default=None),last=max((r[4] for r in rows),default=None),
                            origins=dest.execute('select origin,action,count(*) from events group by origin,action').fetchall())
                finally:
                    dest.close()
            finally:
                db.close()
    if signature(source)!=before:raise RuntimeError('Source changed while verifying')
    (output/'backup.json').write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf8')
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source',type=Path)
    parser.add_argument('output',type=Path)
    args=parser.parse_args()
    print(collect(args.source,args.output)['databases'])
