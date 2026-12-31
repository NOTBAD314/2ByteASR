"""Local backup catalog. Only the Studio writer creates project state."""
from contextlib import contextmanager
from datetime import datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import time
import uuid
import zlib

from ..storage.studio_checkpoint import _scan, decode, extension_groups, unpack
from .unified_storage import _Encoder, _copy_extensions, _index, _new_copy

DEFAULTS = dict(reviewed=0, minutes=5, count=50, days=30, mib=4096, external="")
FORMAL = "正式保存"
AUTO = "自动保存"


def default_home():
    from ..system.studio_mode import writer_home
    root = writer_home()
    if not root:
        raise RuntimeError("工程核心未启用")
    return root / "ProjectVersions"


def home():
    from .studio_project import require_private_output
    root = default_home()
    pointer = root / "location.txt"
    if not pointer.is_file():
        return root
    path = Path(pointer.read_text(encoding="utf8"))
    if not path.is_absolute() or path.name!="ProjectVersions":
        raise ValueError("本机备份位置无效")
    return require_private_output(path)


def change_home(folder,policy):
    """Old catalogs stay intact. A new location starts an independent history."""
    from .studio_project import require_private_output
    base = require_private_output(Path(folder))
    if not base.is_absolute() or not base.is_dir() or base.resolve()!=base:
        raise ValueError("请选择现有本机文件夹")
    target = base / "ProjectVersions"
    new = Vault(target)
    new.options({**policy,"reviewed":1})
    pointer = default_home() / "location.txt"
    pointer.parent.mkdir(parents=True,exist_ok=True)
    if pointer.is_symlink():
        raise ValueError("备份位置配置异常")
    tmp = pointer.with_name(uuid.uuid4().hex+".tmp")
    with tmp.open("x",encoding="utf8") as f:
        f.write(str(target))
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp,pointer)


def worker(**request):
    from ..studio.document_client import executable
    result = subprocess.run([str(executable()), "rescue"], input=json.dumps(
        request, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode(),
        capture_output=True, timeout=90, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors="replace")[:500])
    return result.stdout


def compare(left, right):
    def visible(data):
        from .project_fields import formal
        state = {k:v for k,v in data.get("studio_state",{}).items()
                 if formal("studio_state",k) and k!="manual_caption_text"}
        state.pop("editor_branch_journal_v1", None)
        meta = {k:v for k,v in data.get("generation_metadata",{}).items()
                if formal("generation_metadata",k) or k.startswith("ai_")}
        return dict(data, studio_state=state, generation_metadata=meta, asr_evidence={})
    return json.loads(worker(op="diff", a=visible(left), b=visible(right)))


def digest(data):
    return sha256(data).hexdigest()


class Vault:
    def __init__(self, root=None):
        # People move AppData to another disk and leave a folder link behind. The real folder is just as much theirs.
        self.root = Path(root) if root else home().resolve()
        self.file = self.root / "studio-versions-v1.sqlite3"

    @contextmanager
    def connect(self, write=False):
        if self.root.resolve() != self.root or self.file.is_symlink():
            raise ValueError("请使用独立的本机备份目录")
        self.root.mkdir(parents=True, exist_ok=True)
        if self.file.exists() and self.file.stat().st_nlink != 1:
            raise ValueError("备份库路径不安全")
        db = sqlite3.connect(self.file, timeout=8)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA synchronous=FULL")
            with db:
                if not db.execute("PRAGMA application_id").fetchone()[0]:
                    db.execute("BEGIN IMMEDIATE")
                    if not db.execute("SELECT 1 FROM sqlite_master").fetchone():
                        db.execute("PRAGMA application_id=19262201")
                        db.execute("CREATE TABLE blocks(k TEXT PRIMARY KEY,n INTEGER,data BLOB)")
                        db.execute("""CREATE TABLE versions(id TEXT PRIMARY KEY,source TEXT,pid TEXT,
                            stamp REAL,kind TEXT,title TEXT,pinned INTEGER,info TEXT,manifest BLOB,checksum TEXT)""")
                        db.execute("""CREATE TABLE refs(id TEXT REFERENCES versions ON DELETE CASCADE,
                            k TEXT REFERENCES blocks,PRIMARY KEY(id,k)) WITHOUT ROWID""")
                        db.execute("CREATE INDEX by_block ON refs(k)")
                        db.execute("CREATE TABLE settings(k TEXT PRIMARY KEY,v TEXT)")
                    db.commit()
                if db.execute("PRAGMA application_id").fetchone()[0] != 19262201:
                    raise ValueError("无法确认备份库身份")
                if write:
                    db.execute("BEGIN IMMEDIATE")
                else:
                    db.execute("BEGIN")
                yield db
        finally:
            db.close()

    def options(self, change=None):
        with self.connect(bool(change)) as db:
            if change:
                for k,v in change.items():
                    if k not in DEFAULTS or (k != "external" and (type(v) != int or v < 1)):
                        raise ValueError(k)
                    db.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (k,json.dumps(v)))
            return {**DEFAULTS, **{k:json.loads(v) for k,v in db.execute("SELECT * FROM settings")}}

    def list(self):
        with self.connect() as db:
            return [dict(r) for r in db.execute("""SELECT id,source,pid,stamp,kind,title,pinned,info
                FROM versions ORDER BY stamp DESC,rowid DESC""")]

    def protect(self, key, on):
        with self.connect(True) as db:
            if not db.execute("UPDATE versions SET pinned=? WHERE id=?", (int(on),key)).rowcount:
                raise ValueError("版本已过期")
        if self.standby().file.exists():
            with self.standby().connect(True) as other:
                other.execute("UPDATE versions SET pinned=? WHERE id=?",(int(on),key))

    def capture(self, frozen, source, title, pin=False, kind="快照"):
        revision = frozen.resolve()
        with self.connect(True) as db:
            known = {k:(0,size,n) for k,size,n in db.execute("SELECT k,length(data),n FROM blocks")}
            encoder = _Encoder(known)
            index = _index(encoder, frozen.ticket._data, revision, frozen.stamp, None)
            if frozen.extensions:
                _copy_extensions(encoder,index,frozen.extensions)
            pos = 0
            for k,(size,n) in encoder.blocks.items():
                db.execute("INSERT INTO blocks VALUES(?,?,?)",(k,n,memoryview(encoder.data)[pos:pos+size]))
                pos += size
            return self._record(db,index,source,title,pin,kind)

    def archive(self, raw, source, kind, title="", pin=False, when=None):
        """Archive only the sealed head, independent of a NAS or subsequent compaction."""
        index,blocks,_,_ = _scan(raw)
        index.pop("blocks")
        if groups := extension_groups(index):
            index["foreign"] = sorted(groups)
        with self.connect(True) as db:
            def supply(k):
                start,size,n = blocks[k]
                data = memoryview(raw)[start:start+size]
                unpack(data,n,k)
                db.execute("INSERT INTO blocks VALUES(?,?,?)",(k,n,data))
            return self._record(db,index,source,title or kind,pin,kind,supply,when)

    def _record(self,db,index,source,title,pin,kind,supply=None,when=None):
        index.pop("live_bytes",None)
        index["fields"].pop("autosave",None)
        header,packed = worker(op="manifest",index=index).split(b"\n",1)
        result = json.loads(header)
        if digest(packed) != result["sha"]:
            raise ValueError("版本目录校验失败")
        size = len(packed)
        for k in result["keys"]:
            row = db.execute("SELECT length(data) FROM blocks WHERE k=?",(k,)).fetchone()
            if not row and supply:
                supply(k)
                row = db.execute("SELECT length(data) FROM blocks WHERE k=?",(k,)).fetchone()
            if not row:
                raise ValueError("版本缺少区块")
            size += row[0]

        def field(name):
            k = index["fields"][name]
            data,n = db.execute("SELECT data,n FROM blocks WHERE k=?",(k,)).fetchone()
            return json.loads(unpack(data,n,k))

        video,audio = field("video_tracks"),field("audio_tracks")
        clips = [c for t in video for c in t["clips"]]
        duration = max((c["timeline_out_ms"] for c in clips), default=field("media").get("duration_ms",0))
        info = dict(cues=index["count"],clips=len(clips),audio=len(audio),duration=duration,
                    size=size,head=index["head"],revision=index["revision"])
        if kind==AUTO:
            info["autosave_key"] = digest(str(Path(source).absolute()).encode())[:24]
        head = index.get("nodes",{}).get(index["head"])
        if head and title in (FORMAL,AUTO,"打开时的正式文件"):
            data,n = db.execute("SELECT data,n FROM blocks WHERE k=?",(head,)).fetchone()
            label = json.loads(unpack(data,n,head)).get("label")
            if label:
                title = str(label)[:100]
        key = uuid.uuid4().hex
        db.execute("INSERT INTO versions VALUES(?,?,?,?,?,?,?,?,?,?)",
                   (key,os.path.normcase(os.path.abspath(source)),index["project_id"],when or time.time(),
                    kind,title,int(pin),json.dumps(info),packed,digest(packed)))
        db.executemany("INSERT INTO refs VALUES(?,?)",((key,k) for k in result["keys"]))
        return key

    def standby(self):
        return Vault(self.root / "redundant-v1")

    def safeguard(self, key):
        replicate(self, key, self.standby())

    def available(self):
        try:
            primary = self.list() if self.file.exists() else []
        except (sqlite3.DatabaseError, ValueError, OSError):
            if not self.standby().file.exists():
                raise
            return [dict(row, fallback=True) for row in self.standby().list()]
        if not primary and self.standby().file.exists():
            return [dict(row, fallback=True) for row in self.standby().list()]
        return primary

    def recover(self, key):
        try:
            if not self.file.exists():
                raise ValueError("主备份库缺失")
            return (*self.read(key), False)
        except (sqlite3.DatabaseError, ValueError, OSError, TypeError, KeyError) as exc:
            if not self.standby().file.exists():
                raise
            try:
                return (*self.standby().read(key), True)
            except Exception as secondary:
                raise ValueError(f"主库和保护副本均未通过校验：{exc} / {secondary}") from secondary

    def read(self,key):
        with self.connect() as db:
            return self._read(db,key)

    @staticmethod
    def _read(db,key):
        row = db.execute("SELECT manifest,checksum,pid FROM versions WHERE id=?",(key,)).fetchone()
        if not row or digest(row[0]) != row[1]:
            raise ValueError("备份目录损坏或版本已过期，请选择其他时间点")
        index = json.loads(unpack_manifest(row[0]))
        if index["project_id"] != row[2]:
            raise ValueError("工程身份不符")
        if referenced(index) != {k for k, in db.execute("SELECT k FROM refs WHERE id=?", (key,))}:
            raise ValueError("版本引用与目录不符")
        encoder = _Encoder({})
        for k,n,data in db.execute("SELECT k,n,data FROM blocks JOIN refs USING(k) WHERE id=?",(key,)):
            unpack(data,n,k)
            encoder.blocks[k] = (len(data),n)
            encoder.data.extend(data)
        index["live_bytes"] = len(encoder.data)
        raw = encoder.frame(index,bytes(32))
        return raw,decode(raw, extensions={})

    def startup_rows(self):
        """Read each catalog once when in sync. No write reservation on the common path."""
        if not self.file.exists():
            return self.available()
        standby = self.standby()
        with self.connect() as src:
            rows = list(src.execute(f"SELECT {_IDENTITY},info FROM versions ORDER BY stamp DESC,rowid DESC"))
            if standby.file.exists():
                with standby.connect() as out:
                    other = out.execute(f"SELECT {_IDENTITY} FROM versions")
                    if {tuple(r) for r in other} == {r[:-1] for r in rows}:
                        return [dict(r) for r in rows]
            elif not rows:
                return rows
        # Never upgrade the read transaction. Recheck both sides under the
        # writer locks before deciding what can be copied or reporting a conflict.
        self.reconcile_standby()
        return self.available()

    def reconcile_standby(self):
        """Startup worker only. Lock in the same order as GC and read committed rows only."""
        if not self.file.exists():
            return 0
        with self.connect(True) as src, self.standby().connect(True) as out:
            missing = _missing(src, out)
            if missing:
                check_catalog(src)
                check_catalog(out)
                _backfill(src, out, missing)
            return len(missing)

    def prune(self,policy,now=None):
        """Only rows of this private database. Keep latest by source and category, plus daily anchors."""
        cutoff = (now or time.time()) - policy["days"]*86400
        with self.connect(True) as db:
            seen,dates,counts = set(),set(),{}
            candidates = []
            for r in db.execute("SELECT id,pid,source,stamp,kind,pinned FROM versions ORDER BY stamp DESC,rowid DESC"):
                project = (r["source"],r["pid"])
                group = (project,r["kind"] if r["kind"] in (FORMAL,AUTO) else "快照")
                day = (project,datetime.fromtimestamp(r["stamp"]).date())
                expired = r["stamp"] < cutoff
                counts[project] = counts.get(project,0)+1
                if not r["pinned"] and group in seen and (expired or day in dates):
                    candidates.append((r["id"],expired or counts[project]>policy["count"]))
                seen.add(group)
                dates.add(day)
            size = db.execute("SELECT coalesce(sum(length(data)),0) FROM blocks").fetchone()[0]
            size += db.execute("SELECT coalesce(sum(length(manifest)),0) FROM versions").fetchone()[0]
            if not candidates or (size <= policy["mib"]*1048576 and not any(expired for _,expired in candidates)):
                return size
            # Keep both catalogs locked until their references have passed
            # validation. An error in the standby must not commit primary GC.
            check_catalog(db)
            standby = self.standby()
            initial = not standby.file.exists()
            with standby.connect(True) as other:
                check_catalog(other)
                missing = _missing(db, other)
                if missing:
                    if not initial:
                        raise ValueError("保护副本未完成，已暂停回收，请重新打开程序")
                    # A legacy standalone vault must be protected before its first GC.
                    _backfill(db, other, missing)
                for key,expired in reversed(candidates):
                    if not expired and size <= policy["mib"]*1048576:
                        continue
                    size -= remove_version(db,key)
                    remove_version(other,key)
        return size


_IDENTITY = "id,pid,source,stamp,kind,title,pinned,checksum"


def _missing(src, out):
    # A divergent version or pin can be evidence of a separate interruption.
    # Never infer that the other side intended to unpin or delete it.
    query = f"SELECT {_IDENTITY} FROM versions"
    primary = {r[0]: tuple(r[1:]) for r in src.execute(query)}
    for row in out.execute(query):
        if primary.pop(row[0], None) != tuple(row[1:]):
            raise ValueError("主库与保护库的版本或重要标记冲突，已暂停回收")
    return list(primary)


def _backfill(src, out, missing):
    from .studio_project import SubtitleProject
    for key in missing:
        # Prove the whole checkpoint, not just the directory. Never use recover()
        # here: its fallback would make the proof depend on the destination.
        data = Vault._read(src, key)[1]
        SubtitleProject.from_dict(data)
        del data
        _replicate_row(src, out, key)
        # Includes pre-existing shared blocks in the destination transaction.
        Vault._read(out, key)
    if _missing(src, out):
        raise ValueError("保护副本仍不完整，已暂停回收")


def referenced(index):
    keys = set(index["cues"])
    for name in ("fields","studio_state","generation_metadata","journal","nodes",*extension_groups(index)):
        keys.update(index.get(name,{}).values())
    return keys


def check_catalog(db):
    """Never infer liveness just from a possibly damaged secondary index."""
    if db.execute("PRAGMA quick_check").fetchone()[0]!="ok" or db.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("备份库结构异常，已暂停回收")
    for key,packed,checksum,pid in db.execute("SELECT id,manifest,checksum,pid FROM versions"):
        if digest(packed)!=checksum:
            raise ValueError("版本目录损坏，已暂停回收")
        index=json.loads(unpack_manifest(packed))
        actual={k for k, in db.execute("SELECT k FROM refs WHERE id=?",(key,))}
        if index["project_id"]!=pid or referenced(index)!=actual:
            raise ValueError("引用不一致，已暂停回收")


def remove_version(db,key):
    row=db.execute("SELECT length(manifest) FROM versions WHERE id=? AND pinned=0",(key,)).fetchone()
    if not row:
        return 0
    removed=row[0]
    keys=list(db.execute("SELECT k FROM refs WHERE id=?",(key,)))
    db.execute("DELETE FROM versions WHERE id=? AND pinned=0",(key,))
    for (k,) in keys:
        if not db.execute("SELECT 1 FROM refs WHERE k=?",(k,)).fetchone():
            removed+=db.execute("SELECT length(data) FROM blocks WHERE k=?",(k,)).fetchone()[0]
            db.execute("DELETE FROM blocks WHERE k=?",(k,))
    return removed


def unpack_manifest(data):
    reader = zlib.decompressobj()
    raw = reader.decompress(data, (16<<20)+1)
    if not reader.eof or len(raw)>16<<20:
        raise ValueError("版本目录异常")
    return raw

def restore(vault, key, target, *, base=None, field=None, item=None, fork=False):
    """Publish a new file only. An edited copy starts a fresh history."""
    from .studio_project import SubtitleProject, _clip_documents, _journal_in, require_private_output
    target = require_private_output(Path(target))
    if target.suffix.lower() != ".2byteproj" or target.exists():
        raise FileExistsError("请选择不存在的 .2byteproj 文件")
    raw,data,_ = vault.recover(key)
    if base:
        entries = {r["id"]:r for r in vault.list()}
        for k in ("source","pid"):
            if entries[base][k] != entries[key][k]:
                raise ValueError("不能跨工程或跨路径合并")
        if field not in ("cues","video_tracks","audio_tracks"):
            raise ValueError("请选择字幕或轨道")
        original, current,_ = vault.recover(base)
        if extension_groups(_scan(original)[0]) or extension_groups(_scan(raw)[0]):
            raise ValueError("包含新版扩展，请完整恢复")
        chosen = next(r for r in data[field] if r["id"] == item)
        if field != "cues":
            assets = {a["asset_id"]:a for a in current["media_pool"]}
            old = {a["asset_id"]:a for a in data["media_pool"]}
            for c in chosen["clips"]:
                aid = c["asset_id"]
                if aid not in assets or assets[aid] != old.get(aid):
                    raise ValueError("素材不同，请完整恢复")
        else:
            for group,id_field in (("styles","style_id"),("speakers","speaker_id")):
                if current[group] and not any(r["id"]==chosen[id_field] for r in current[group]):
                    raise ValueError("说话人或样式已删除，请完整恢复")
            if any(ref not in current["asr_evidence"] for ref in chosen.get("evidence_refs",())):
                raise ValueError("识别附件缺失，请完整恢复")
        def merge_map(now, then, name):
            previous = then.get(name,{})
            if item in previous:
                now.setdefault(name,{})[item] = previous[item]
            elif name in now:
                now[name].pop(item,None)

        state, past = current["studio_state"], data["studio_state"]
        if field=="audio_tracks":
            for name in ("audio_track_gain_db","audio_keyframes"):
                merge_map(state,past,name)
        elif field=="video_tracks":
            from ..timeline.studio_media_pool import primary_video_track_id
            if item==primary_video_track_id(SubtitleProject.from_dict(current)):
                if item!=primary_video_track_id(SubtitleProject.from_dict(data)):
                    raise ValueError("主轨道已变更，请完整恢复")
                current["edit_sequence"]=data["edit_sequence"]
        else:
            merge_map(state,past,"manual_caption_text")
            meta, old_meta = current["generation_metadata"],data["generation_metadata"]
            records = old_meta.get("translation_records",{})
            if records and "translation_records" not in meta:
                meta["translation_records"] = dict(records,records={},history=[])
            live = meta.get("translation_records",{})
            if records and live.get("target")!=records.get("target"):
                raise ValueError("翻译目标语言已变更，请完整恢复")
            merge_map(live,records,"records")
            merge_map(meta,old_meta,"translations")
        rows = current[field]
        idx = next((i for i,r in enumerate(rows) if r["id"]==item),len(rows))
        rows[idx:idx+1] = [chosen]
        if field=="cues":
            rows.sort(key=lambda c:c["start_ms"])
        data = current
        fork = True
    if fork:
        if extension_groups(_scan(raw)[0]):
            raise ValueError("含不认识的扩展，请导出完整恢复副本")
        data["project_id"] = uuid.uuid4().hex
        data["studio_state"].pop("editor_branch_journal_v1",None)
        raw = json.dumps(data,ensure_ascii=False,allow_nan=False).encode()
    project = SubtitleProject.from_dict(data)
    if base:
        from ..timeline.studio_media_pool import validate_media_graph
        validate_media_graph(project)
    _clip_documents("export_for_save",data,target,lambda:_journal_in(data))
    _new_copy(target,raw)
    return target


def external_vault(folder):
    root = Path(folder)
    if not root.is_absolute() or not root.is_dir():
        raise OSError("外部备份位置未连接")
    from .studio_project import require_private_output
    return Vault(require_private_output(root / "2ByteASR-Versions"))


def mirror(local,key,folder):
    replicate(local,key,external_vault(folder))


def replicate(local,key,dest):
    if dest.file == local.file:
        raise ValueError("请选择其他位置")
    with local.connect() as src, dest.connect(True) as out:
        _replicate_row(src, out, key)


def _replicate_row(src, out, key):
    row = src.execute("SELECT * FROM versions WHERE id=?",(key,)).fetchone()
    if row is None or out.execute("SELECT 1 FROM versions WHERE id=?",(key,)).fetchone():
        return
    if digest(row["manifest"])!=row["checksum"]:
        raise ValueError("版本目录校验失败")
    expected=referenced(json.loads(unpack_manifest(row["manifest"])))
    if expected!={k for k, in src.execute("SELECT k FROM refs WHERE id=?",(key,))}:
        raise ValueError("版本引用不完整")
    out.execute("INSERT INTO versions VALUES(?,?,?,?,?,?,?,?,?,?)",tuple(row))
    for (k,) in src.execute("SELECT k FROM refs WHERE id=?",(key,)):
        if not out.execute("SELECT 1 FROM blocks WHERE k=?",(k,)).fetchone():
            n,data = src.execute("SELECT n,data FROM blocks WHERE k=?",(k,)).fetchone()
            unpack(data,n,k)
            out.execute("INSERT INTO blocks VALUES(?,?,?)",(k,n,data))
        out.execute("INSERT INTO refs VALUES(?,?)",(key,k))


def inspect_file(vault,path,automatic=False):
    """No project load, repair, recovery discard or cache reads."""
    from ..storage.studio_checkpoint import complete_part
    path = Path(path)
    before = path.stat()
    raw = path.read_bytes()
    after = path.stat()
    if not os.path.samestat(before,after) or before.st_mtime_ns!=after.st_mtime_ns or before.st_size!=len(raw):
        raise ValueError("读取期间文件已变化")
    part = complete_part(raw)
    if not part:
        raise ValueError("没有完整的 2BYTES01 记录。旧版工程请通过工程库导入。")
    data = decode(part)
    from .studio_project import SubtitleProject
    SubtitleProject.from_dict(data)
    source = (data.get("autosave") or {}).get("project_path") or path
    if automatic:
        if not data.get("autosave") or not Path(source).is_absolute():
            return
        title = AUTO if part==raw else "写入中断 · 上一完整版本"
        return vault.archive(part,source,AUTO,title,when=before.st_mtime)
    title = ("截断前的完整版本" if part!=raw else "从文件恢复") + " · "+str(path.name)
    return vault.archive(part,source,"恢复稿",title,True)
