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
from ..storage.version_space import MIB, catalog_space, live_bytes, require_space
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
        from .project_fields import formal, table
        state = {k:v for k,v in data.get("studio_state",{}).items() if formal("studio_state", k)}
        state.pop("editor_branch_journal_v1", None)
        meta = {k:v for k,v in data.get("generation_metadata",{}).items()
                if formal("generation_metadata",k) or k.startswith("ai_")}
        roots = {k: data[k] for k in table()["root"]["formal"] if k in data}
        return dict(roots, studio_state=state, generation_metadata=meta)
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
        # Only an explicit destination choice can authorize a directory. Never
        # probe a network mount while holding the local writer transaction.
        folder = (change or {}).get("external")
        if folder:
            try:
                location = _folder_identity(folder)
            except OSError:
                location = None
        with self.connect(bool(change)) as db:
            if change:
                for k,v in change.items():
                    if k not in DEFAULTS or (k != "external" and (type(v) != int or v < 1)):
                        raise ValueError(k)
                    db.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (k,json.dumps(v)))
                if folder and location:
                    _mirror_tables(db)
                    db.execute("INSERT OR REPLACE INTO mirror_roots VALUES(?,?)", (folder, location))
                    # A previously unreachable destination has no known identity.
                    # Never redirect a pending transfer which already has one.
                    db.execute("UPDATE pending_mirrors SET location=? WHERE folder=? AND location IS NULL",
                               (location, folder))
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
            # New compressed blocks, the second local copy, and their indexes.
            self._reserve(len(encoder.data), len(referenced(index)))
            pos = 0
            for k,(size,n) in encoder.blocks.items():
                db.execute("INSERT INTO blocks VALUES(?,?,?)",(k,n,memoryview(encoder.data)[pos:pos+size]))
                pos += size
            return self._record(db,index,source,title,pin,kind)

    def _reserve(self, new_bytes, keys):
        # Only newly allocated blocks consume space. Refs and B-tree splits
        # still cost pages even when almost all media and captions are shared.
        estimate = 2 * (new_bytes + keys * 512 + 64 * 1024)
        require_space(self.root, estimate, "本机版本和保护副本")

    def archive(self, raw, source, kind, title="", pin=False, when=None):
        """Archive only the sealed head, independent of a NAS or subsequent compaction."""
        index,blocks,_,_ = _scan(raw)
        index.pop("blocks")
        if groups := extension_groups(index):
            index["foreign"] = sorted(groups)
        with self.connect(True) as db:
            keys = referenced(index)
            missing = sum(blocks[k][1] for k in keys if k in blocks and not
                          db.execute("SELECT 1 FROM blocks WHERE k=?", (k,)).fetchone())
            self._reserve(missing, len(keys))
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
        external = db.execute("SELECT v FROM settings WHERE k='external'").fetchone()
        if external and (folder := json.loads(external[0])):
            # Same transaction as the new version. Other processes, a restart, and
            # even a prune before submit() all see the hold. It is not a user pin.
            _mirror_tables(db)
            db.execute("""INSERT INTO pending_mirrors(id,folder,checksum,location)
                          VALUES(?,?,?,(SELECT location FROM mirror_roots WHERE folder=?))""",
                       (key, folder, digest(packed), folder))
        return key

    @staticmethod
    def _pending(db):
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='pending_mirrors'").fetchone():
            return {}
        return dict(db.execute("SELECT id,folder FROM pending_mirrors"))

    def pending_mirrors(self):
        if not self.file.exists():
            return {}
        with self.connect() as db:
            return self._pending(db)

    def verify_destination(self, key, folder, location):
        with self.connect() as db:
            pending = self._pending(db)
            if key not in pending:
                return
            if pending[key] != str(folder):
                raise ValueError("外部备份位置不一致，已暂停复制")
            if "location" not in {col[1] for col in db.execute("PRAGMA table_info(pending_mirrors)")}:
                raise ValueError("请重新确认外部备份位置")
            expected = db.execute("SELECT location FROM pending_mirrors WHERE id=?", (key,)).fetchone()[0]
            if not expected:
                raise ValueError("请在版本备份设置中确认外部备份文件夹")
            if expected != location:
                raise ValueError("外部备份盘或文件夹已更换，旧版本将留在本机等待原位置")

    def confirm_mirror(self, key, folder, checksum):
        with self.connect(True) as db:
            if key in self._pending(db):
                changed = db.execute("DELETE FROM pending_mirrors WHERE id=? AND folder=? AND checksum=?",
                                     (key, str(folder), checksum)).rowcount
                if not changed:
                    raise ValueError("外部备份位置或版本已变化，暂时保留本机版本")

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

    def usage(self):
        """Physical sizes of both local catalogs, including indexes and reusable pages."""
        return catalog_space(self), catalog_space(self.standby())

    def compact_unused(self):
        """Explicit maintenance only. SQLite owns the rewrite and the rollback journal."""
        released = 0
        for vault, measured in zip((self, self.standby()), self.usage()):
            if not measured.free_bytes:
                continue
            with vault.connect(True) as db:
                check_catalog(db)
                before = vault.file.stat().st_size
                require_space(vault.root, 2 * before, "压缩版本库")
                db.commit()
                db.execute("VACUUM")
                db.execute("BEGIN")
                check_catalog(db)
                released += max(0, before - vault.file.stat().st_size)
        return released

    def prune(self,policy,now=None):
        """Only rows of this private database. Keep latest by source and category, plus daily anchors."""
        cutoff = (now or time.time()) - policy["days"]*86400
        with self.connect(True) as db:
            pending = self._pending(db)
            anchors, dates, counts = {}, set(), {}
            candidates = []
            for r in db.execute("SELECT id,pid,source,stamp,kind,pinned FROM versions ORDER BY stamp DESC,rowid DESC"):
                project = (r["source"],r["pid"])
                group = (project,r["kind"] if r["kind"] in (FORMAL,AUTO) else "快照")
                day = (project,datetime.fromtimestamp(r["stamp"]).date())
                expired = r["stamp"] < cutoff
                counts[project] = counts.get(project,0)+1
                if not r["pinned"] and r["id"] not in pending and group in anchors and (expired or day in dates):
                    candidates.append((r["id"], expired or counts[project] > policy["count"], anchors[group]))
                anchors.setdefault(group, r["id"])
                dates.add(day)
            limit = policy["mib"] * MIB
            standby = self.standby()
            initial = not standby.file.exists()
            if candidates and (not initial or live_bytes(db) * 2 > limit or any(due for _, due, _ in candidates)):
                with standby.connect(True) as other:
                    # Reusable pages count in the disk inventory, not as a
                    # reason to discard a further, otherwise retained version.
                    size = live_bytes(db) + live_bytes(other)
                    if size > limit or initial or any(due for _, due, _ in candidates):
                        check_catalog(db)
                        check_catalog(other)
                        missing = _missing(db, other)
                        if missing:
                            if not initial:
                                raise ValueError("保护副本未完成，已暂停回收，请重新打开程序")
                            _backfill(db, other, missing)
                        checked = set()
                        for key, due, anchor in reversed(candidates):
                            if not due and live_bytes(db) + live_bytes(other) <= limit:
                                continue
                            # Healthy refs do not prove the kept version is readable.
                            # Check only groups losing history, once per transaction.
                            if anchor not in checked:
                                Vault._read(db, anchor)
                                Vault._read(other, anchor)
                                checked.add(anchor)
                            remove_version(db, key)
                            remove_version(other, key)
        # Report the allocated bytes after both commits. Do not count the
        # transaction's transient rollback journal as a permanent reduction.
        # The detailed UI inventory also separates payload and indexes, but
        # computing dbstat on every keystroke backup would scan the whole file.
        total = 0
        for vault in (self, standby):
            for suffix in ("", "-wal", "-shm"):
                try:
                    total += vault.file.with_name(vault.file.name + suffix).stat().st_size
                except FileNotFoundError:
                    continue
        return total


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
    selected = data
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
        def merge_map(now, then, name, entry=item):
            previous = then.get(name, {})
            if not isinstance(previous, dict) or not isinstance(now.get(name, {}), dict):
                raise ValueError("字幕或轨道的附加信息无法合并，请完整恢复")
            if entry in previous:
                now.setdefault(name, {})[entry] = previous[entry]
            elif name in now:
                now[name].pop(entry, None)
                if not now[name] and name not in then:
                    now.pop(name)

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
            from ..timeline.studio_edit_sequence import source_cue_id_of
            from ..subtitle_rules.current_issues import DECISIONS, LEGACY_INPUTS, LEGACY_SCOPES
            timeline = current.get("render_settings", {}).get("_cue_domain") == "timeline"
            if timeline != (data.get("render_settings", {}).get("_cue_domain") == "timeline"):
                raise ValueError("字幕时间基准已变化，请完整恢复")
            # A timeline cue can have a literal '#' in its persistent ID. Only
            # legacy display projections share review status with a source.
            review_key = item if timeline else source_cue_id_of(item)
            merge_map(state, past, "cue_statuses", review_key)
            for name in ("manual_caption_text", "term_word_overrides", "review_confirmations",
                         "intentional_empty_sources", LEGACY_INPUTS, LEGACY_SCOPES):
                merge_map(state, past, name)
            merge_map(state, past, DECISIONS, "reviewed:" + item)
            # Keep other captions' clocks, including when this cue did not have
            # a receipt in the selected version. Never import a sibling's timing.
            old_clock = past.get("caption_timeline", {})
            clock = state.get("caption_timeline", {})
            if old_clock.get("version", 1) != clock.get("version", 1):
                raise ValueError("逐字时间记录版本不同，请完整恢复")
            if item in old_clock.get("instances", {}) or item in clock.get("instances", {}):
                clock = state.setdefault("caption_timeline", {"version": 1, "instances": {}})
                merge_map(clock, old_clock, "instances")
                clock.setdefault("instances", {})
                if not old_clock and clock == {"version": 1, "instances": {}}:
                    state.pop("caption_timeline")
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
        base_id = data["project_id"]
        # Fork the top-level maps so the original issue identities can still be checked.
        data = dict(data, project_id=uuid.uuid4().hex, studio_state=dict(data["studio_state"]))
        data["studio_state"].pop("editor_branch_journal_v1",None)
        if (data["studio_state"].get("current_issue_decisions")
                or selected["studio_state"].get("current_issue_decisions")):
            from .version_review import rebind_decisions
            rebind_decisions(data, selected, item if base and field == "cues" else None, base_id=base_id)
        raw = json.dumps(data,ensure_ascii=False,allow_nan=False).encode()
    project = SubtitleProject.from_dict(data)
    if base:
        from ..timeline.studio_media_pool import validate_media_graph
        validate_media_graph(project)
    from .version_attachments import copy_bytes
    require_space(target.parent, len(raw) + copy_bytes(data, target), "恢复工程副本及附件")
    _clip_documents("export_for_save",data,target,lambda:_journal_in(data))
    _new_copy(target,raw)
    return target


def _mirror_tables(db):
    db.execute("""CREATE TABLE IF NOT EXISTS mirror_roots(
        folder TEXT PRIMARY KEY, location TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS pending_mirrors(
        id TEXT PRIMARY KEY REFERENCES versions(id) ON DELETE RESTRICT, folder TEXT NOT NULL,
        checksum TEXT NOT NULL, location TEXT)""")
    if "location" not in {col[1] for col in db.execute("PRAGMA table_info(pending_mirrors)")}:
        db.execute("ALTER TABLE pending_mirrors ADD COLUMN location TEXT")


def _folder_identity(folder):
    from ..storage.storage_service import safe_path
    path = Path(folder)
    if not path.is_absolute() or not path.is_dir():
        raise OSError("外部备份位置未连接")
    info = path.stat()
    if not info.st_ino or not safe_path(path / "2ByteASR-Versions", (path,)):
        raise ValueError("无法确认外部备份盘或文件夹身份")
    return f"{info.st_dev}/{info.st_ino}"


def external_vault(folder):
    root = Path(folder)
    if not root.is_absolute() or not root.is_dir():
        raise OSError("外部备份位置未连接")
    from .studio_project import require_private_output
    return Vault(require_private_output(root / "2ByteASR-Versions"))


def mirror(local,key,folder):
    location = _folder_identity(folder)
    local.verify_destination(key, folder, location)
    dest = external_vault(folder)
    checksum = replicate(local, key, dest, external=True)
    # Reopen the committed destination. Do not release the hold on a failed
    # write, a partial copy or a corrupt previously shared block.
    with dest.connect() as db:
        Vault._read(db, key)
        if db.execute("SELECT checksum FROM versions WHERE id=?", (key,)).fetchone()[0] != checksum:
            raise ValueError("外部版本与本机版本不一致")
    if _folder_identity(folder) != location:
        raise ValueError("复制期间外部备份位置已变化，本机版本仍受保护")
    local.confirm_mirror(key, folder, checksum)


def replicate(local, key, dest, *, external=False):
    if dest.file == local.file:
        raise ValueError("请选择其他位置")
    with local.connect() as src, dest.connect(True) as out:
        if external and key in local._pending(src):
            # A durable RESTRICT reference protects the manifest and immutable
            # blocks. Never hold a source transaction or a live SELECT cursor
            # while waiting for a network drive. One block in memory at a time.
            src.commit()
        return _replicate_row(src, out, key)


def _replicate_row(src, out, key):
    row = src.execute("SELECT * FROM versions WHERE id=?",(key,)).fetchone()
    if row is None:
        raise ValueError("本机版本不存在，无法复制")
    existing = out.execute("SELECT checksum,source,pid FROM versions WHERE id=?", (key,)).fetchone()
    if existing is not None:
        if tuple(existing) != (row["checksum"], row["source"], row["pid"]):
            raise ValueError("同名版本内容不一致，未覆盖")
        return row["checksum"]
    if digest(row["manifest"])!=row["checksum"]:
        raise ValueError("版本目录校验失败")
    expected=referenced(json.loads(unpack_manifest(row["manifest"])))
    sizes = dict(src.execute("SELECT k,length(data) FROM refs JOIN blocks USING(k) WHERE id=?", (key,)))
    if expected != sizes.keys():
        raise ValueError("版本引用不完整")
    missing = {k for k in sizes if not out.execute("SELECT 1 FROM blocks WHERE k=?", (k,)).fetchone()}
    # Include catalog repairs and first-use protection of an older standalone vault.
    dest = Path(out.execute("PRAGMA database_list").fetchone()[2])
    needed = sum(sizes[k] for k in missing) + len(sizes) * 512 + len(row["manifest"])
    require_space(dest.parent, needed + 64 * 1024, "复制版本")
    out.execute("INSERT INTO versions VALUES(?,?,?,?,?,?,?,?,?,?)",tuple(row))
    for k in sizes:
        if k in missing:
            block = src.execute("SELECT n,data FROM blocks WHERE k=?",(k,)).fetchone()
            if block is None:
                raise ValueError("复制期间本机版本已变化")
            n, data = block
            unpack(data,n,k)
            out.execute("INSERT INTO blocks VALUES(?,?,?)",(k,n,data))
        out.execute("INSERT INTO refs VALUES(?,?)",(key,k))
    return row["checksum"]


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
