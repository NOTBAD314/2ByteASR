"""Budget and remove only complete, owned render-cache files; leases win under the DB write lock."""
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
import re
import shutil
import time
from .storage_service import FileByteCounter, StorageService, safe_path, _alive

FILES=re.compile(r'([0-9a-f]{64})(?:\.preview)?\.(?:json|mkv|ffconcat)$')
PRODUCERS=('studio_render_cache','studio_render_run')


class CacheFull(OSError):
    pass


@dataclass
class Space:
    used:int=0
    removed:int=0
    held:int=0


def _inventory(root,ignore=()):
    root=Path(root).absolute()
    if not root.is_dir() or not safe_path(root,(root.parent,)):return []
    found=[]
    for path in root.iterdir():
        if not safe_path(path,(root,)):continue
        if path.is_dir() and re.fullmatch('[0-9a-f]{2}',path.name):
            files=path.iterdir()
        elif path.is_file():
            files=(path,)
        else:continue
        for f in files:
            if f in ignore or not safe_path(f,(root,)):continue
            try:
                if f.is_file():found.append((f,f.stat()))
            except OSError:pass
    return found


def usage(root):
    counter = FileByteCounter()
    return sum(counter.charge_stat(info) for _, info in _inventory(root))


def _replacement_credit(files, replacing):
    """Only the last link being replaced can free the old file's bytes."""
    credit = 0
    links = {}
    for path, info in files:
        if path not in replacing:
            continue
        if info.st_nlink == 1:
            credit += info.st_size
        elif info.st_ino:
            links.setdefault((info.st_dev, info.st_ino), []).append(info)
    for group in links.values():
        if all(info.st_nlink == len(group) and info.st_size == group[0].st_size for info in group):
            credit += group[0].st_size
    return credit


@contextmanager
def room(root,budget,needed,keep=(),invalid=(),ignore=(),clear=False,replacing=()):
    """Serialize admission and publication across workers, and recheck every lease before unlink."""
    root=Path(root).absolute()
    service=StorageService()
    if not safe_path(root,(root.parent,)):raise OSError('预渲染缓存路径不可用')
    with service._db() as db:
        db.execute('BEGIN IMMEDIATE')
        ignore = set(ignore)
        files=_inventory(root,ignore)
        counter = FileByteCounter()
        space=Space(used=sum(counter.charge_stat(s) for _,s in files))
        # Separate room for the OS/other caches. Finished partial files already occupy
        # disk space and replace their names atomically at publication.
        parent=root
        while not parent.exists():parent=parent.parent
        staged=sum(counter.charge_stat(p.stat()) for p in ignore if p.is_file())
        budget=min(budget,space.used+shutil.disk_usage(parent).free+staged-128*1024**2)
        replacing=set(replacing)
        if replacing:
            for target in replacing:
                if not safe_path(target,(root,)):raise OSError('预渲染缓存路径不可用')
                if any(_alive(owner) for (owner,) in db.execute('SELECT owner FROM leases WHERE path=?',(str(target),))):
                    raise CacheFull('预渲染空间不足，正在使用的缓存无法清理')
            needed=max(0,needed-_replacement_credit(files,replacing))
        if clear or space.used+needed>budget:
            leases=list(db.execute('SELECT path,owner FROM leases'))
            living={owner for _,owner in leases}  # check each process identity only once
            living={owner for owner in living if _alive(owner)}
            held={Path(p) for p,owner in leases if owner in living}
            abandoned={Path(p) for p,owner in leases if owner not in living}
            for p,stat in files:
                if (stat.st_nlink == 1 and p not in held and re.fullmatch(r'[0-9a-f]{32}(?:\.json)?\.partial',p.name)
                        and (p in abandoned or time.time()-stat.st_mtime>86400)):
                    try:p.unlink()
                    except OSError:continue
                    db.execute('DELETE FROM leases WHERE path=?',(str(p),))
                    space.used-=stat.st_size;space.removed+=stat.st_size
            records={Path(p):(producer,used) for p,producer,used in db.execute(
                'SELECT path,producer,used FROM entries WHERE producer IN (?,?)',PRODUCERS)}
            groups={}
            for f,stat in files:
                match=FILES.fullmatch(f.name)
                if match and ((f.parent==root and f.suffix=='.ffconcat') or f.parent.name==match[1][:2]):
                    groups.setdefault(match[1],[]).append((f,stat))
            protected=set(keep)
            # A leased playlist also protects its children between their individual leases.
            for manifest in held:
                if manifest.parent==root and manifest.suffix=='.ffconcat' and safe_path(manifest,(root,)):
                    try:
                        for line in manifest.read_text('ascii').splitlines():
                            match=FILES.fullmatch(line[8:]) if line.startswith('file ') else None
                            if match:protected.add(match[1])
                    except OSError:pass
            invalid=set(invalid)
            def priority(item):
                key,group=item
                return key not in invalid,max(records.get(p,('',s.st_mtime))[1] for p,s in group)
            held_bytes = FileByteCounter()
            for key,group in sorted(groups.items(),key=priority):
                if not clear and space.used+needed<=budget:break
                if key in protected or any(p in held or p in replacing or s.st_nlink > 1 for p,s in group):
                    space.held+=sum(held_bytes.charge_stat(s) for _,s in group)
                    continue
                # Cache layouts from before the category split have the same producer records.
                if not all(p in records for p,_ in group):continue
                for p,stat in sorted(group,key=lambda x:x[0].suffix!='.json'):
                    try:
                        p.unlink()
                    except FileNotFoundError:pass
                    except OSError:continue
                    db.execute('DELETE FROM entries WHERE path=?',(str(p),))
                    space.used-=stat.st_size;space.removed+=stat.st_size
        if not clear and space.used+needed>budget:
            db.commit()
            raise CacheFull('预渲染空间不足，正在使用的缓存无法清理')
        try:yield space
        finally:db.commit()


def clear_unused(root):
    with room(root,0,0,clear=True) as space:return space
