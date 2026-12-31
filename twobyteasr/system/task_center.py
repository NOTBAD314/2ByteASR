"""Product work queue. One controller thread owns SQLite. Workers only write private files."""
from __future__ import annotations

from collections import Counter
from contextlib import ExitStack
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import threading
import time
import uuid

ACTIVE = ("Preparing", "Running", "Pausing", "Cancelling")
PENDING = ("Queued", "WaitingForResource")
RETRY = ("Failed", "Cancelled", "PartiallyCompleted", "Recoverable")
MODES = ("前景剪辑优先", "平衡", "后台工作优先", "仅空闲时")
RESOURCES = {"cpu", "ram", "gpu", "vram", "encode", "decode", "disk", "space", "network", "api"}


@dataclass(frozen=True)
class Task:
    id: str
    kind: str
    group: str = ""
    parent: str = ""
    deps: tuple[str, ...] = ()
    priority: int = 0
    source: str = "用户"
    project: str = ""
    revision: str = ""
    input: str = ""
    identity: str = ""
    model: str = ""
    params: dict = field(default_factory=dict)
    needs: dict = field(default_factory=lambda: {"cpu": 1})
    recovery: str = "restart"
    output: str = ""
    request_keys: tuple[str, ...] = ()


class Interrupted(Exception):
    pass


class Partial(Exception):
    """The adapter saved a reusable subset in its own durable store."""


class DeviceBusy(Exception):
    pass


class Limited(Exception):
    def __init__(self, seconds):
        self.seconds = max(1, min(86400, int(seconds)))


class Context:
    def __init__(self, task, target, inputs):
        self.task, self.target, self.inputs = task, target, inputs
        self.stop = threading.Event()
        self.throttle = threading.Event()
        self.progress = ("准备", 0.)

    def report(self, stage, fraction=0.):
        while self.throttle.is_set() and not self.stop.wait(.1):
            self.progress = ("前景优先，等待空闲", self.progress[1])
        if self.stop.is_set():
            raise Interrupted()
        self.progress = (str(stage)[:160], min(.999, max(0., float(fraction))))


def fingerprint(path, stop=None):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        while chunk := stream.read(1024 * 1024):
            if stop and stop.is_set():
                raise Interrupted()
            digest.update(chunk)
    return digest.hexdigest()


def paid_status(keys, journal=None):
    if not keys:
        return ""
    if journal is None:
        from ..providers.ai_journal import journal as get_journal
        journal = get_journal()
    known = journal.known(keys)
    if not all(known.get(key) == "reuse" for key in keys):
        raise RuntimeError("付费结果未确认，已阻止发送。请在原任务核对账单和缓存")
    return "复用已有答复"


def execute(ctx, handler, journal):
    task = ctx.task
    ctx.report("核对输入")
    if task.input and fingerprint(task.input, ctx.stop) != task.identity:
        raise ValueError("素材已改变，请重新添加")
    for path, digest in ctx.inputs.values():
        if path and fingerprint(path, ctx.stop) != digest:
            raise ValueError("上游成果已改变，请核对文件")
    if task.request_keys:
        ctx.report(paid_status(task.request_keys, journal))
    with ExitStack() as leases:
        if task.needs.get("vram"):
            from . import gpu_room
            from .vram_scheduler import vram_lease
            try:
                leases.enter_context(vram_lease(task.kind, task.needs["vram"], task.priority, timeout=0))
            except TimeoutError:
                raise DeviceBusy() from None
            leases.enter_context(gpu_room.wanted(task.kind))
        ctx.report("开始执行")
        handler(ctx)
    ctx.report("核对成果", .99)
    if task.input and fingerprint(task.input, ctx.stop) != task.identity:
        raise ValueError("执行期间素材已改变，请重新添加")
    if ctx.target:
        with ctx.target.open("rb+") as f:
            os.fsync(f.fileno())
        return fingerprint(ctx.target, ctx.stop)
    return ""


def budget():
    from .memory_budget import memory_status
    from .resource_governor import GLOBAL_RESOURCE_GOVERNOR
    from .task_resources import task_budget
    state = GLOBAL_RESOURCE_GOVERNOR.snapshot()
    available = memory_status()["available"]
    existing = task_budget(dict(available_bytes=available, foreground=state.playback or state.dragging))
    # GPU capacity is resolved lazily. The host must supply hardware codec slots.
    return dict(cpu=existing.cpu_workers, ram=max(0, available // 1048576 - 384),
                gpu=0, vram=0, encode=0, decode=0, disk=2, network=existing.upload_workers,
                api=min(existing.ai_requests, 2))


class Center:
    def __init__(self, root, handlers, *, limits=None, journal=None, revision=None, workers=4):
        root = Path(root)
        root.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(root / "tasks.sqlite", timeout=.2)
        self.db.row_factory = sqlite3.Row
        self.sql = self.db.execute
        self.sql("pragma locking_mode=exclusive")
        self.sql("pragma synchronous=full")
        try:
            self.sql("begin exclusive")
        except sqlite3.Error:
            self.db.close()
            raise
        if self.sql("pragma user_version").fetchone()[0] not in (0, 1):
            self.db.close()
            raise ValueError("任务库版本较新，请更新程序")
        self.sql("""create table if not exists jobs(
            id text primary key, spec text, state text, rank integer, stage text default '',
            progress real default 0, elapsed real default 0, error text default '',
            file_id text default '', temp text default '', digest text default '', wake real default 0,
            attempt integer default 0, changed integer default 0)""")
        self.sql("create index if not exists waiting on jobs(state,rank)")
        self.sql("create index if not exists updates on jobs(changed)")
        self.sql("create table if not exists edges(job text, dep text, primary key(job,dep))")
        self.sql("create table if not exists prefs(name text primary key, value text)")
        self.sql("pragma user_version=1")
        self.serial = self.sql("select coalesce(max(changed),0) from jobs").fetchone()[0]
        self.handlers, self.limits, self.journal = handlers, limits or budget, journal
        self.revision = revision
        self.workers = workers
        self.pool = ThreadPoolExecutor(workers, thread_name_prefix="UserTask")
        self.root = root
        self.running = {}
        self.ready = threading.Event()
        self.used = Counter()
        self.busy = False
        mode = self.sql("select value from prefs where name='mode'").fetchone()
        self.mode = mode[0] if mode else MODES[1]
        self.api_after = self.sql("select coalesce(max(wake),0) from jobs where error='请求限流'").fetchone()[0]
        self.recover()
        self.db.commit()

    def get(self, key):
        row = self.sql("select * from jobs where id=?", (key,)).fetchone()
        if not row:
            raise KeyError(key)
        return dict(row)

    def change(self, key, **fields):
        self.serial += 1
        fields["changed"] = self.serial
        assignments = ",".join(k + "=?" for k in fields)
        self.sql(f"update jobs set {assignments} where id=?", (*fields.values(), key))

    def changes(self, since, count=200):
        return [dict(r) for r in self.sql(
            "select * from jobs where changed>? order by changed limit ?", (since, count))]

    def set_mode(self, mode):
        if mode not in MODES:
            raise ValueError(mode)
        with self.db:
            self.sql("insert or replace into prefs values('mode',?)", (mode,))
        self.mode = mode

    def submit(self, tasks):
        """Topological order. Idempotent for an identical batch, all or nothing."""
        with self.db:
            for t in tasks:
                if not isinstance(t.id, str) or len(t.id)>256 or not isinstance(t.params,dict):
                    raise ValueError("无效任务参数")
                if (not t.id or t.kind not in self.handlers or t.recovery not in
                        ("restart", "checkpoint", "none") or not isinstance(t.priority, int)
                        or bool(t.input) != bool(t.identity) or bool(t.project) != bool(t.revision)
                        or any(k not in RESOURCES or type(v) is not int or v < 0 for k, v in t.needs.items())
                        or (t.output and not Path(t.output).is_absolute())):
                    raise ValueError("无效任务 " + t.id)
                raw = json.dumps(asdict(t), sort_keys=True, allow_nan=False)
                if len(raw)>65536:
                    raise ValueError("任务参数过大，请传入文件引用")
                old = self.sql("select spec,state from jobs where id=?", (t.id,)).fetchone()
                if old:
                    if old[0] != raw:
                        previous = json.loads(old[0])
                        previous["priority"] = t.priority
                        if previous != json.loads(raw):
                            raise ValueError("任务编号冲突")
                        if old["state"] in PENDING:
                            self.change(t.id,rank=t.priority)
                    continue
                for dep in (*t.deps, *([t.parent] if t.parent else [])):
                    parent = json.loads(self.get(dep)["spec"])
                    if parent["project"] and (parent["project"], parent["revision"]) != (t.project,t.revision):
                        raise ValueError("不允许依赖其他工程版本")
                self.serial += 1
                self.sql("insert into jobs(id,spec,state,rank,changed) values(?,?,'Queued',?,?)",
                         (t.id, raw, t.priority, self.serial))
                self.db.executemany("insert into edges values(?,?)", [(t.id, d) for d in t.deps])

    def current(self, task):
        return not task.project or (self.revision is not None and self.revision(task.project) == task.revision)

    def result_for(self, key, project, revision):
        row = self.get(key)
        t = Task(**json.loads(row["spec"]))
        if (row["state"] != "Completed" or (project, revision) != (t.project, t.revision)
                or not self.current(t) or not t.output or fingerprint(t.output) != row["digest"]):
            raise ValueError("工程、版本或成果不匹配")
        return t.output

    def command(self, key, action):
        r = self.get(key)
        t, s = Task(**json.loads(r["spec"])), r["state"]
        with self.db:
            if action == "cancel" and s in PENDING + ("Paused", "Recoverable", "PartiallyCompleted"):
                self.change(key, state="Cancelled", stage="已取消")
            elif (action == "resume" and s == "Paused") or (
                    action == "retry" and s in RETRY and (not r["attempt"] or t.recovery != "none")):
                self.change(key, state="Queued", stage="", error="", progress=0, wake=0, elapsed=0)
            elif action == "pause" and s in PENDING:
                self.change(key, state="Paused", stage="已暂停")
            elif s in PENDING and action in ("up", "down"):
                self.change(key, rank=r["rank"] + (1 if action == "up" else -1))
            elif key in self.running and s != "Cancelling" and (
                    action == "cancel" or action == "pause" and t.recovery == "checkpoint"):
                self.change(key, state="Cancelling" if action == "cancel" else "Pausing")
                self.running[key][0].stop.set()

    def close_project(self, project):
        for r in list(self.sql("select id,spec from jobs where state not in ('Completed','Cancelled','Failed')")):
            if project and json.loads(r["spec"])["project"] == project:
                self.command(r["id"], "cancel")

    @staticmethod
    def published(t, temp, digest, file_id):
        try:
            stat = os.stat(t.output, follow_symlinks=False)
            owned = (stat.st_ino and file_id == f"{stat.st_dev}/{stat.st_ino}" if os.name == "nt"
                     else os.path.samefile(temp, t.output))
            return owned and fingerprint(t.output) == digest
        except OSError:
            return False

    def recover(self):
        for row in list(self.sql("select * from jobs where state in ('Preparing','Running','Pausing','Cancelling')")):
            t = Task(**json.loads(row["spec"]))
            temp = Path(row["temp"]) if row["temp"] else None
            if row["digest"] and temp and self.published(t, temp, row["digest"], row["file_id"]):
                self.change(t.id, state="Completed", progress=1, stage="已完成", temp="")
            elif row["state"] in ("Cancelling", "Pausing"):
                self.change(t.id, state="Cancelled" if row["state"] == "Cancelling" else "Paused",
                            stage="已中断", temp="", digest="")
            else:
                self.change(t.id, state="Failed" if t.recovery == "none" else "Recoverable",
                            error="上次执行中断，请核对后重试", temp="", digest="")
            if temp:
                self.clean(t, temp)

    @staticmethod
    def clean(t, temp):
        if temp and t.output and temp.parent == Path(t.output).parent and temp.name.startswith(".tb-work-"):
            try:
                temp.unlink(missing_ok=True)
            except OSError:
                pass


    def start(self, t, row):
        temp = Path(t.output).with_name(".tb-work-" + uuid.uuid4().hex + Path(t.output).suffix) if t.output else None
        inputs = {}
        for dep in t.deps:
            item = self.get(dep)
            inputs[dep] = (json.loads(item["spec"])["output"], item["digest"])
        ctx = Context(t, temp, inputs)
        ctx.checkpoint = self.root / (hashlib.sha256(row["spec"].encode()).hexdigest() + ".resume")
        with self.db:
            self.change(t.id, state="Preparing", stage="准备", wake=0, attempt=row["attempt"] + 1,
                        temp=str(temp or ""), digest="", error="")
        future = self.pool.submit(execute, ctx, self.handlers[t.kind], self.journal)
        self.running[t.id] = (ctx, future, time.monotonic(), row["elapsed"])
        future.add_done_callback(lambda _: self.ready.set())
        self.used.update(t.needs)
        if t.needs.get("api"):
            self.api_after = time.time() + .5

    def collect(self):
        for key, (ctx, future, started, elapsed) in list(self.running.items()):
            t, r = ctx.task, self.get(key)
            spent = elapsed + time.monotonic() - started
            if not future.done():
                stage, progress = ctx.progress
                if not ctx.stop.is_set() and (stage != r["stage"] or progress != r["progress"]
                                                or spent - r["elapsed"] > 1):
                    self.change(key, state="Running", stage=stage, progress=progress, elapsed=spent)
                continue
            state, error, wake = "Completed", "", 0
            try:
                digest = future.result()
                if ctx.stop.is_set():
                    raise Interrupted()
                if not self.current(t):
                    raise ValueError("工程版本已改变，已阻止交付")
                if ctx.target:
                    # Commit intent before an atomic, no-clobber publication on the same volume.
                    stat = ctx.target.stat()
                    self.change(key, digest=digest, file_id=f"{stat.st_dev}/{stat.st_ino}")
                    self.db.commit()
                    if os.name == "nt":
                        os.rename(ctx.target, t.output)  # fails if another writer won
                    else:
                        os.link(ctx.target, t.output)
            except Interrupted:
                state = "Paused" if r["state"] == "Pausing" else "Cancelled"
            except DeviceBusy:
                state, error, wake = "WaitingForResource", "等待显存", time.time()+1
            except Limited as exc:
                self.api_after = wake = time.time() + exc.seconds
                state, error = "WaitingForResource", "请求限流"
            except Partial as exc:
                state, error = "PartiallyCompleted", str(exc)
            except FileExistsError:
                state, error = "Failed", "输出已存在，请移走原文件或选择新位置"
            except BaseException as exc:
                state, error = "Failed", f"{type(exc).__name__}: {exc}"
            if r["state"] in ("Cancelling", "Pausing"):
                state = "Cancelled" if r["state"] == "Cancelling" else "Paused"
            self.change(key, state=state, stage="已完成" if state == "Completed" else "",
                        error=error[:512], elapsed=spent, wake=wake, temp="",
                        progress=1 if state == "Completed" else ctx.progress[1])
            self.db.commit()
            self.clean(t, ctx.target)
            if state == "Completed":
                try:
                    ctx.checkpoint.unlink(missing_ok=True)
                except OSError:
                    pass
            self.used.subtract(t.needs)
            del self.running[key]

    def tick(self):
        self.collect()
        self.db.commit()
        count = min(self.workers, (1, 2, self.workers, self.workers)[MODES.index(self.mode)])
        if self.busy:
            if self.mode in (MODES[0], MODES[3]):
                count = 0
            elif self.mode == MODES[1]:
                count = 1
        for ctx, *_ in self.running.values():
            if count == 0 and ctx.task.recovery == "checkpoint":
                ctx.throttle.set()
            else:
                ctx.throttle.clear()
        if not self.sql("select 1 from jobs where state in ('Queued','WaitingForResource') limit 1").fetchone():
            return
        limits = dict(self.limits())
        checked_device = False
        rows = self.sql("""select j.*, (select e.dep from edges e join jobs p on p.id=e.dep
            where e.job=j.id and p.state!='Completed' limit 1) blocker
            from jobs j where state in ('Queued','WaitingForResource')
            order by rank desc, j.rowid""")
        for row in rows:
            t = Task(**json.loads(row["spec"]))
            if self.limits is budget and not checked_device and any(
                    t.needs.get(k) for k in ("gpu","vram","encode","decode")):
                from .vram_scheduler import shared_scheduler
                capacity = shared_scheduler().capacity_mb
                if capacity:
                    limits.update(gpu=1, vram=capacity)
                checked_device = True
            reason = ""
            if row["blocker"]:
                upstream = self.get(row["blocker"])
                label = json.loads(upstream["spec"])["kind"]
                reason = ("请先处理上游 " if upstream["state"] in RETRY else "等待上游 ") + label
            elif len(self.running) >= count:
                reason = "等待前景空闲" if not count else "等待执行名额"
            elif row["wake"] > time.time():
                reason = row["error"] or "等待资源"
            elif t.needs.get("api") and time.time() < self.api_after:
                reason = "请求限流"
            elif t.model and any(c.task.model == t.model for c, *_ in self.running.values()):
                reason = "等待模型 " + t.model
            else:
                for k, v in t.needs.items():
                    if k != "space" and v + self.used[k] > limits.get(k, 0):
                        reason = "等待资源 " + k
                        break
            if reason:
                if row["stage"] != reason:
                    self.change(t.id, state="Queued" if row["blocker"] else "WaitingForResource", stage=reason)
                if reason == "等待执行名额":
                    break  # the remaining queue stays queued until a slot opens
                continue
            try:
                if t.kind not in self.handlers or not self.current(t):
                    raise ValueError("处理器不可用或工程版本已改变")
                if t.output:
                    if any(os.path.normcase(ctx.task.output) == os.path.normcase(t.output)
                           for ctx, *_ in self.running.values()):
                        raise FileExistsError("另一个工作正在写入相同路径")
                    if os.path.lexists(t.output):
                        raise FileExistsError("输出已存在，请先移走同名文件")
                    if shutil.disk_usage(Path(t.output).parent).free // 1048576 < self.used["space"] + t.needs.get("space", 1):
                        if row["stage"] != "磁盘空间不足":
                            self.change(t.id, state="WaitingForResource", stage="磁盘空间不足")
                        continue
                self.start(t, row)
            except (ValueError, OSError) as exc:
                self.change(t.id, state="Failed", stage="", error=str(exc)[:512])
        self.db.commit()

    def close(self):
        try:
            self.collect()
        finally:
            for ctx, *_ in self.running.values():
                ctx.stop.set()
            self.pool.shutdown(wait=True, cancel_futures=True)
            for ctx, *_ in self.running.values():
                self.used.subtract(ctx.task.needs)
            self.running.clear()
            try:
                self.recover()
                self.db.commit()
            finally:
                self.db.close()
