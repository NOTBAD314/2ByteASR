"""One immutable queue specification and one atomic checkpoint per input.

A lease belongs to the OS, so a killed runner never strands a queue. There is
no in-memory "last processed index": any subset of the items can be resumed.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import uuid

from ..exports.export_preferences import output_basename
from ..recognition.task_journal import FileLease
from ..storage.atomic_files import write_text_atomic
from .profile import AutomationProfile, automation_root, resolve_series


STATES = ("pending", "recognizing", "postprocessing", "exporting", "done", "failed", "skipped")
TERMINAL = {"done", "skipped"}
_ID = re.compile("[a-f0-9]{32}")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def save_json(path: Path, value: dict):
    return write_text_atomic(path, json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def read_json(path: Path) -> dict:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"账本格式错误 {path.name}")
    return value


def file_stamp(path: Path):
    stat = path.stat()
    return [stat.st_size, stat.st_mtime_ns]


def local_model_key(choice):
    if not choice or not choice.ready:
        return ""
    path = Path(choice.path).resolve()
    return hashlib.sha256(json.dumps([str(path), file_stamp(path)]).encode()).hexdigest()


def content_hash(path: Path, check=lambda: None) -> str:
    before = file_stamp(path)
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(2 ** 20), b""):
            check()
            digest.update(chunk)
    if file_stamp(path) != before:
        raise ValueError("读取时素材发生变化，请等复制完成再继续")
    return digest.hexdigest()


@dataclass
class BatchItem:
    index: int
    source: str
    stem: str
    state: str = "pending"
    digest: str = ""
    input_stamp: list = field(default_factory=list)
    job_id: str = ""
    raw_project: str = ""
    raw_stamp: list = field(default_factory=list)
    outputs: dict = field(default_factory=dict)
    receipts: dict = field(default_factory=dict)
    publishing: dict = field(default_factory=dict)
    staging_id: str = ""
    planned: bool = True
    reused_source: str = ""
    superseded: bool = False
    attempts: int = 0
    elapsed_seconds: float = 0
    cue_count: int = 0
    low_confidence: int = 0
    needs_review: int = 0
    review_cue_id: str = ""
    engine: str = ""
    fallbacks: list = field(default_factory=list)
    error: str = ""
    failed_stage: str = ""
    skip_reason: str = ""
    paid_pending: bool = False
    notes: list = field(default_factory=list)

    def __post_init__(self):
        if (type(self.index) is not int or self.index < 1 or self.state not in STATES
                or not Path(self.source).is_absolute() or self.stem in (".", "..", "")
                or output_basename(self.stem) != self.stem
                or (self.job_id and not _ID.fullmatch(self.job_id))):
            raise ValueError("队列条目无效")


def _available_stem(root, base, used):
    stem, suffix = base, 1
    while stem.casefold() in used or os.path.lexists(root / stem):
        suffix += 1
        stem = f"{base} ({suffix})"
    return stem


def item_plans(inputs, profile: AutomationProfile, series_name="", *, existing=(), check=lambda: None):
    """Shared by dry run and execution. No folders are created here."""
    root = Path(profile.output_dir)
    used = {item.stem.casefold() for item in existing}
    for index, source in enumerate(inputs, start=len(existing) + 1):
        check()
        source = Path(source).resolve()
        try:
            digest = content_hash(source, check) if "{hash}" in profile.naming_template else ""
            base = output_basename(profile.output_stem(source, index, digest, series_name))
        except (OSError, ValueError) as exc:
            # This input has no usable output name yet. Keep the rest of the queue runnable.
            yield BatchItem(index, str(source), f"pending-{index}", state="failed",
                            planned=False, failed_stage="pending", error=str(exc))
            continue
        stem = _available_stem(root, base, used)
        used.add(stem.casefold())
        try:
            stamp = file_stamp(source)
        except OSError:
            stamp = []
        yield BatchItem(index, str(source), stem, digest=digest, input_stamp=stamp)


def resolve_profile(profile: AutomationProfile, inputs, output_dir=None, watch=None):
    profile, series = resolve_series(profile)
    destination = output_dir or profile.output_dir
    if not destination:
        parent = Path(watch) if watch else Path(inputs[0]).resolve().parent
        destination = parent / "2ByteASR-batch"
    root = Path(destination).expanduser().resolve()
    if root.exists() and not root.is_dir():
        raise ValueError("输出位置必须是文件夹")
    return replace(profile, output_dir=str(root)), series.name if series else ""


def resource_key(profile, *, role=None):
    """Invalidate old completion receipts when a referenced preset is edited in place."""
    from .native_export import render_preset
    from .profile import series_record
    resources = {}
    style = profile.style_preset
    if profile.series_id:
        series = series_record(profile.series_id)
        if not style:
            resources["visual"] = series.visual
            style = next((series.visual.get(k) for k in ("subtitle_style_preset", "preset_id", "preset")
                          if series.visual.get(k)), "")
        if profile.host_voiceprint_ids:
            resources["cast"] = [(c.cast_id, c.name, c.updated_at) for c in series.cast
                                 if c.cast_id in profile.host_voiceprint_ids]
    if style:
        from ..caption_style.style_presets import StylePresetStore
        resources["style"] = StylePresetStore().load_patch(style)
    if "video" in profile.exports:
        resources["video"] = render_preset(profile.render_preset)
    if profile.translation == "text-ai":
        from .postprocess import translation_role
        resources["translation"] = (role or translation_role()).fingerprint
    return hashlib.sha256(json.dumps(resources, sort_keys=True).encode()).hexdigest()


def planned_paths(profile, item):
    from ..exports.subtitle_formats_extra import artifact_name
    folder = Path(profile.output_dir) / item.stem
    outputs = {"project": str(folder / f"{item.stem}.2byteproj")}
    for kind in profile.exports:
        if kind == "video":
            from .native_export import render_preset
            ext = render_preset(profile.render_preset)["container"]
            filename = f"{item.stem}.{ext}"
        else:
            filename = artifact_name(item.stem, kind)
        outputs[kind] = str(folder / filename)
    return outputs


class QueueStore:
    def __init__(self, directory, spec):
        self.directory = Path(directory).resolve()
        self.id = spec["queue_id"]
        if not _ID.fullmatch(self.id) or self.directory.name != self.id or spec.get("version") != 1:
            raise ValueError("队列 ID 或版本无效")
        self.profile = AutomationProfile.from_dict(spec["profile"])
        self.recognition_key = spec["recognition_key"]
        self.charge_route = spec["charge_route"]
        if not re.fullmatch("[0-9a-f]{64}", self.charge_route):
            raise ValueError("队列缺少识别服务指纹")
        self.resource_key = spec["resource_key"]
        self.local_model = spec.get("local_model", "")
        if not re.fullmatch("[0-9a-f]{64}", self.recognition_key):
            raise ValueError("队列缺少识别方案指纹")
        self.output = Path(self.profile.output_dir)
        if not self.output.is_absolute():
            raise ValueError("账本缺少绝对输出路径")
        self.series_name = spec["series_name"]
        self.created_at = spec["created_at"]
        self.watch = spec.get("watch", "")
        self.max_cost_usd = spec.get("max_cost_usd")
        if self.max_cost_usd is not None and (
                not math.isfinite(self.max_cost_usd) or self.max_cost_usd < 0):
            raise ValueError("费用上限应为非负有限数值")

    @classmethod
    def create(cls, profile, inputs, *, output_dir=None, watch=None, max_cost_usd=None, check=lambda: None):
        from .native_asr import charge_route, recognition_key, recognition_settings
        inputs = list(inputs)
        if not inputs and not watch:
            raise ValueError("请添加要处理的素材")
        profile, name = resolve_profile(profile, inputs, output_dir, watch)
        snapshot = recognition_settings(profile)[0]
        queue_id = uuid.uuid4().hex
        store = cls(automation_root() / "queues" / queue_id, dict(
            version=1, queue_id=queue_id, created_at=now(), profile=profile.to_dict(),
            recognition_key=recognition_key(snapshot), charge_route=charge_route(snapshot),
            resource_key=resource_key(profile),
            series_name=name, watch=str(Path(watch).resolve()) if watch else "", max_cost_usd=max_cost_usd))
        items = list(item_plans(inputs, profile, name, check=check))
        store.directory.mkdir(parents=True, exist_ok=False)
        for item in items:
            store.save(item)
        store.save_spec()
        return store

    def save_spec(self):
        save_json(self.directory / "queue.json", dict(
            version=1, queue_id=self.id, created_at=self.created_at, profile=self.profile.to_dict(),
            recognition_key=self.recognition_key, resource_key=self.resource_key,
            charge_route=self.charge_route, local_model=self.local_model,
            series_name=self.series_name, watch=self.watch,
            max_cost_usd=self.max_cost_usd))

    @classmethod
    def open(cls, reference):
        directory = (automation_root() / "queues" / str(reference) if _ID.fullmatch(str(reference))
                     else Path(reference).expanduser().resolve())
        return cls(directory, read_json(directory / "queue.json"))

    @classmethod
    def recent(cls):
        paths = (automation_root() / "queues").glob("*/queue.json")
        for path in sorted(paths, key=lambda p: p.stat().st_mtime_ns, reverse=True):
            try:
                yield cls.open(path.parent)
            except (OSError, ValueError, KeyError, TypeError):
                continue

    def lease(self):
        return FileLease(self.directory / "executor.lock")

    def save(self, item: BatchItem):
        save_json(self.directory / "items" / f"{item.index:08d}.json", asdict(item))

    def items(self):
        items = []
        for path in sorted((self.directory / "items").glob("*.json")):
            item = BatchItem(**read_json(path))
            if item.index != len(items) + 1:
                raise ValueError("队列条目缺失或顺序损坏")
            items.append(item)
        if not items and not self.watch:
            raise ValueError("队列没有条目")
        return items

    def append(self, paths, check=lambda: None):
        """Called by the active watcher while holding the queue lease."""
        added = list(item_plans(paths, self.profile, self.series_name, existing=self.items(), check=check))
        for item in added:
            self.save(item)
        return added

    def replan(self, item):
        rows = self.items()
        name = self.profile.output_stem(Path(item.source), item.index, item.digest, self.series_name)
        base = output_basename(name)
        used = {r.stem.casefold() for r in rows if r.index != item.index}
        item.stem, item.planned = _available_stem(self.output, base, used), True
        self.save(item)

    def work(self, item):
        return self.directory / "work" / str(item.index)

    def folder(self, item):
        return self.output / item.stem

    def paths(self, item):
        return planned_paths(self.profile, item)

    def cache_key(self, item):
        identity = f"{self.profile.fingerprint()}-{self.recognition_key}-{self.resource_key}-{self.local_model}-{item.digest}"
        name = hashlib.sha256(identity.encode()).hexdigest()
        return automation_root() / "completed" / name[:2] / f"{name}.json"

    def remember(self, item):
        save_json(self.cache_key(item), {"queue_id": self.id, "index": item.index})

    def previous(self, item, check=lambda: None):
        if not self.profile.skip_processed:
            return None
        try:
            ref = read_json(self.cache_key(item))
            other = self.open(ref["queue_id"])
            row = BatchItem(**read_json(other.directory / "items" / f"{ref['index']:08d}.json"))
            if (row.state == "done" and self.cache_key(item) == other.cache_key(row)
                    and row.outputs == other.paths(row)
                    and all(artifacts_valid(row, kind) for kind in row.outputs)
                    and (item.source == row.source or content_hash(Path(row.source), check) == item.digest)):
                return row
        except (OSError, ValueError, KeyError, TypeError):
            pass
        return None


def artifacts_valid(item: BatchItem, kind: str) -> bool:
    receipt = item.receipts.get(kind, {})
    try:
        return item.outputs.get(kind) in receipt and all(
            file_stamp(Path(path)) == stamp for path, stamp in receipt.items())
    except OSError:
        return False
