"""Recognition history backed by the existing per-media JSON reports."""

from __future__ import annotations

import atexit
import json
import os
import re
import threading
import time
from collections import Counter, OrderedDict
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any

import qtawesome as qta
from PySide6.QtCore import QEvent, QObject, QSize, QStringListModel, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QSyntaxHighlighter, QTextCharFormat
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListView,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from twobyteasr.i18n import current_language, translate, ui_literal
from twobyteasr.design.ui_navigation import NAVIGATION_QSS, style_workspace_page_title
from twobyteasr.design.ui_theme import (
    AMBER,
    AMBER_SOFT,
    BACKGROUND,
    BORDER,
    CORAL,
    GREEN,
    GREEN_SOFT,
    GREEN_SUBTLE,
    INK,
    MUTED,
    SURFACE,
    SURFACE_MUTED,
)

from ..i18n import bind_text, tr
from ..glossary.selection_feedback import recorded_glossary_counts, recorded_glossary_label, recorded_term_count
from .recognition_outcome import (
    OUTCOME_VERSION, RecognitionOutcome, normalize_recognition_outcome, review_severity,
)
from .report_stream import INLINE_BYTES, ReportPages, save_redacted_report, search_report
from ..system.resident_worker import ResidentWorker
from ..storage.atomic_files import replace_atomic
from ..design.themed_icons import install_themed_icon
from ..design.typography import emphasis_qss, emphasized, weighted_font


_SENSITIVE_KEY_PARTS = (
    "api_key",
    "apikey",
    "access_key",
    "authorization",
    "credential",
    "password",
    "private_key",
    "secret",
    "bearer",
)
_SECRET_VALUE = re.compile(
    r"(?i)(?:bearer\s+[a-z0-9._~+/=-]{12,}|(?:sk|key|token)[-_][a-z0-9._-]{12,})"
)


def _sensitive_key(key: object) -> bool:
    normalized = str(key or "").strip().lower().replace("-", "_")
    if normalized.endswith(("_count", "_counts", "_source")):
        return False
    return normalized in {"token", "headers", "cookies"} or any(
        part in normalized for part in _SENSITIVE_KEY_PARTS
    )


def redact_report_payload(value: Any) -> Any:
    """Recursively remove credentials from both expected and legacy reports."""
    if isinstance(value, dict):
        return {
            str(key): "<已隐藏>" if _sensitive_key(key) else redact_report_payload(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [redact_report_payload(item) for item in value]
    if isinstance(value, tuple):
        return [redact_report_payload(item) for item in value]
    if isinstance(value, str):
        return _SECRET_VALUE.sub("<已隐藏>", value)
    return value


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _date_value(value: object) -> datetime:
    text = str(value or "").strip()
    if not text:
        return datetime.min
    try:
        parsed=datetime.fromisoformat(text.replace("Z", "+00:00"))
        return (parsed.astimezone() if parsed.tzinfo is not None else parsed).replace(tzinfo=None)
    except ValueError:
        pass
    for pattern in (
        "%Y-%m-%dT%H:%M:%S%z",
        "%m/%d/%Y %H:%M:%S",
        "%Y-%m-%d %H:%M:%S",
    ):
        try:
            return datetime.strptime(text, pattern).replace(tzinfo=None)
        except ValueError:
            continue
    return datetime.min


def _display_date(value: object) -> str:
    parsed = _date_value(value)
    return parsed.strftime("%Y-%m-%d %H:%M") if parsed != datetime.min else str(value or "未知")


_PRIMARY_NAMES = {
    "moss": "MOSS",
    "firered": "FireRed",
    "qwen_local": "Qwen3-ASR",
    "firered_llm": "FireRedASR2-LLM",
    "qwen_asr": "Qwen3-ASR",
    "whisper_turbo": "Whisper Turbo",
    "sensevoice": "SenseVoice",
    "paraformer": "Paraformer",
    "funasr_nano": "Fun-ASR Nano",
    "api": "在线 API",
    "off": "未启用",
}
_TIMELINE_NAMES = {
    "local": "FireRed",
    "firered": "FireRed",
    "qwen_aligner": "Qwen Aligner",
    "qwen_ultra_aligner": "Qwen Ultra",
    "qwen_ultra_head": "Qwen Ultra + Local Head",
    "mfa_aligner": "MFA（实验）",
    "cohere_aligner": "Cohere Transcribe 2",
    "cohere_aligner_nano": "Cohere Transcribe 2 Nano",
    "whisper_turbo": "Whisper Turbo",
    "paraformer": "Paraformer",
    "off": "未启用",
}
_REVIEW_NAMES = {
    "local": "Qwen3-ASR",
    "api": "Qwen3-ASR API",
    "whisper_turbo": "Whisper Turbo",
    "sensevoice": "SenseVoice",
    "funasr_nano": "Fun-ASR Nano",
    "off": "未启用",
}


def _inferred_primary(stages: list[Any]) -> str:
    labels = " ".join(str(_dict(stage).get("label", "")) for stage in stages).casefold()
    for needle, label in (
        ("moss", "MOSS"),
        ("sensevoice", "SenseVoice"),
        ("paraformer", "Paraformer"),
        ("whisper", "Whisper Turbo"),
        ("fun-asr", "Fun-ASR Nano"),
        ("qwen3", "Qwen3-ASR"),
        ("firered", "FireRed"),
    ):
        if needle in labels:
            return label
    return "未知"


_SEVERITIES = ("error", "warning", "review", "info", "debug")


def _review_severity(item: dict[str, Any]) -> str:
    return review_severity(item)


def _severity_summary(payload: dict[str, Any]) -> tuple[dict[str, int], tuple[str, ...], tuple[str, ...]]:
    outcome = normalize_recognition_outcome(payload)
    return dict(outcome.severity_counts), outcome.problems, outcome.review_notes


class _RecordFacts:
    """Severity helpers shared by full report records and list summaries."""

    def severity_count(self, severity: str) -> int:
        return dict(self.severity_counts).get(severity, 0)

    @property
    def anomaly_count(self) -> int:
        return self.severity_count("error") + self.severity_count("warning")

    @property
    def review_count(self) -> int:
        return self.severity_count("review")

    @property
    def has_anomaly(self) -> bool:
        return self.anomaly_count > 0 or self.status in {"failed", "cancelled", "skipped", "partial", "unknown", "interrupted", "needs_recovery", "empty_result"}


@dataclass(frozen=True)
class RecognitionRecord(_RecordFacts):
    """Report details and, for a large journal, locations of its evidence."""

    path: Path
    payload: dict[str, Any]
    media_name: str
    completed_at: str
    completed_sort: datetime
    elapsed_seconds: float
    media_seconds: float
    primary_model: str
    timeline_model: str
    review_model: str
    ai_model: str
    glossary_count: int
    status: str
    status_label: str
    problems: tuple[str, ...]
    severity_counts: tuple[tuple[str, int], ...]
    review_notes: tuple[str, ...]
    outcome: RecognitionOutcome
    report_pages: ReportPages | None = None
    prepared_diagnosis: tuple | None = None
    glossary_effective_terms: int | None = None

    @property
    def cue_count(self) -> int:
        return int(_dict(self.payload.get("result")).get("cue_count") or 0)


_RecognitionRecordCache = dict[
    Path, tuple[int, int, RecognitionRecord | None, str | None, int]
]


def _outcome_event(value):
    if not isinstance(value, dict):
        return False
    name = str(value.get("event") or "")
    return name in {"polishing_summary", "speech_coverage_final", "cloud_correction_applied", "terminology_polish_final", "terminology_snapshot_loaded", "studio_project_saved",
                    "studio_project_save_failed", "project_save_failed"} or name.startswith("domain_term_")


def _compact_outcome_event(value):
    if value.get('event') == 'terminology_snapshot_loaded':
        return {key: value[key] for key in ('event', 'effective_terms', 'libraries', 'snapshot_digest') if key in value}
    if value.get("event") != "terminology_polish_final":
        return value
    details = _dict(value.get("details"))
    keys = ("accepted_edits", "rejected_edits", "unreviewed_suspects", "new_suspects",
            "recall_gaps", "candidate_usage", "suspect_results", "final_text", "input_text", "disposition")
    return {"event": value["event"], "cue_id": value.get("cue_id"),
            "details": {key: details[key] for key in keys if key in details}}


def parse_recognition_report(path: Path, *, cancel=None, summary=False) -> RecognitionRecord:
    from .task_journal import history_report

    payload, pages = history_report(path, cancel=cancel, summary=summary, select_event=_outcome_event,
                                    map_event=_compact_outcome_event)
    if not isinstance(payload, dict):
        raise ValueError("报告顶层不是 JSON 对象")
    return _recognition_record(path, payload, pages)


_report_reader = ResidentWorker("recognition-history-reader")
atexit.register(_report_reader.close)


def _history_detail_request(parts, *, cancel=None):
    path, settings, language, prepare_diagnosis = parts
    try:
        full = parse_recognition_report(path, cancel=cancel)
        if prepare_diagnosis and full.report_pages is not None and (
            full.status in _RETRYABLE or full.status in _FAILED_LIKE or full.problems
        ):
            from .history_diagnosis_panel import prepare_history_diagnosis

            prepared = prepare_history_diagnosis(full.payload, settings=settings, language=language,
                item_error=str(_dict(full.payload.get("result")).get("error") or ""))
            full = replace(full, prepared_diagnosis=prepared)
        return full, None
    except (OSError, UnicodeError, ValueError, TypeError, KeyError, RecursionError) as exc:
        return None, f"{path.name}: {exc}"


def _load_history_detail_async(parts, cancel):
    if os.environ.get("TWOBYTEASR_RESIDENT_WORKER") == "0":
        return _history_detail_request(parts, cancel=cancel)
    try:
        response = _report_reader.call(
            "twobyteasr.recognition.recognition_history:_history_detail_request", parts,
            cancel_check=cancel.is_set)
    except (OSError, RuntimeError):
        response = None
    if response is not None:
        return response
    if cancel.is_set():
        return None, ""
    return None, tr("报告读取进程已退出，请重新打开")


def _recognition_record(path, payload, pages=None):
    media = _dict(payload.get("media"))
    settings = _dict(payload.get("settings"))
    models = _dict(settings.get("models"))
    profile = _dict(settings.get("content_profile"))
    switches = _dict(settings.get("switches"))
    result = _dict(payload.get("result"))
    stages = _list(payload.get("stages"))

    primary_backend = str(models.get("primary_asr_backend") or "")
    primary = _PRIMARY_NAMES.get(primary_backend, primary_backend) if primary_backend else _inferred_primary(stages)
    if primary_backend=='api' and models.get('qwen_asr_api_provider')=='mosi_moss_pro':
        primary='MOSS Pro（MOSI）'
    timeline_backend = str(models.get("firered_asr_backend") or "off")
    timeline = _TIMELINE_NAMES.get(timeline_backend, timeline_backend)
    review_backend = str(models.get("qwen_asr_backend") or "off")
    review = _REVIEW_NAMES.get(review_backend, review_backend)

    ai_enabled = switches.get("use_ai_grouping") is not False
    ai_model = str(models.get("group_model") or models.get("polish_model") or "") if ai_enabled else ""
    glossary_count, glossary_effective_terms = recorded_glossary_counts(profile, _list(payload.get('events')))

    outcome = normalize_recognition_outcome(payload)
    if payload.get('journal_version') == 1:
        raw = payload.get('status', 'unknown')
        labels = {'queued':'等待启动', 'running':'运行中', 'interrupted':'意外中断 · 可继续',
                  'failed':'失败 · 可重试', 'cancelled':'已取消', 'partial':'部分完成', 'completed':'完成',
                  'no_speech':'未检测到人声','needs_recovery':'暂无可用字幕 · 待恢复','empty_result':'没有可用字幕'}
        if raw == 'completed' and outcome.core_status == 'completed':
            labels['completed'] = outcome.status_label  # 已完成 · 有待检查项 reads the same on every page
        saved = _dict(_dict(payload.get('task')).get('outcome'))
        if saved.get('status') == raw and saved.get('label') and not _list(payload.get('events')):
            labels[raw] = str(saved['label'])
            outcome = replace(outcome, title=str(saved.get('title') or outcome.title))
        task_error = _dict(payload.get("task")).get("last_error")
        outcome = replace(outcome, core_status=raw, status_label=labels.get(raw, outcome.status_label),
            result_usable=bool(result.get('outputs', {}).get('project') and result.get('cue_count')),
            problems=tuple(dict.fromkeys((*outcome.problems, *([task_error] if task_error else [])))))
    status = outcome.core_status
    status_label = outcome.status_label
    severity_counts = dict(outcome.severity_counts)
    problems, review_notes = outcome.problems, outcome.review_notes
    finished = payload.get("finished_at") or payload.get("started_at") or path.stat().st_mtime
    if isinstance(finished, (int, float)):
        completed_sort = datetime.fromtimestamp(float(finished))
        completed_at = completed_sort.strftime("%Y-%m-%d %H:%M")
    else:
        completed_sort = _date_value(finished)
        completed_at = _display_date(finished)

    return RecognitionRecord(
        path=Path(path),
        payload=payload,
        media_name=str(media.get("name") or Path(path).name.replace("_字幕任务报告.json", "")),
        completed_at=completed_at,
        completed_sort=completed_sort,
        elapsed_seconds=float(result.get("elapsed_seconds") or 0),
        media_seconds=float(
            result.get("audio_seconds")
            or media.get("duration_seconds")
            or media.get("duration")
            or 0
        ),
        primary_model=primary or "未知",
        timeline_model=timeline or "未知",
        review_model=review or "未知",
        ai_model=ai_model,
        glossary_count=glossary_count,
        glossary_effective_terms=glossary_effective_terms,
        status=status,
        status_label=status_label,
        problems=problems,
        severity_counts=tuple((key, severity_counts[key]) for key in _SEVERITIES),
        review_notes=review_notes,
        outcome=outcome,
        report_pages=pages,
    )


def _record_identity(record: RecognitionRecord) -> tuple[str, str, str]:
    """Stable task identity: file stem plus media plus start time.

    One task's multi-stage report is a single file, so this never splits it.
    The same report copied into a second root (same stem and started_at) is
    one record, while a genuinely re-run media gets a new started_at (and the
    previous run is archived under a timestamped stem) and stays separate.
    """
    media = record.payload.get("media") if isinstance(record.payload, dict) else {}
    media_path = str(media.get("path") or record.media_name) if isinstance(media, dict) else record.media_name
    started = str(record.payload.get("started_at") or record.completed_sort.isoformat())
    if record.payload.get('job_id'):
        return (str(record.payload['job_id']), os.path.normcase(media_path), '')
    task_id = str(record.payload.get("task_id") or record.payload.get("run_id") or "").strip()
    return (task_id or record.path.stem, media_path, started)


def load_recognition_records(
    report_root: Path,
    *,
    extra_roots: tuple[Path, ...] | list[Path] = (),
    cache: _RecognitionRecordCache | None = None,
) -> tuple[list[RecognitionRecord], list[str]]:
    records: list[RecognitionRecord] = []
    errors: list[str] = []
    active_cache: _RecognitionRecordCache = {}
    roots: list[Path] = [Path(report_root)]
    for extra in extra_roots:
        extra = Path(extra)
        if extra not in roots:
            roots.append(extra)
    seen_identities: set[tuple[str, str, str]] = set()
    for root in roots:
        if not root.is_dir():
            continue
        for path in root.glob("*_字幕任务报告.json"):
            mtime_ns: int | None = None
            size: int | None = None
            try:
                stat = path.stat()
                mtime_ns = stat.st_mtime_ns
                size = stat.st_size
                cached = cache.get(path) if cache is not None else None
                if cached is not None and cached[:2] == (mtime_ns, size) and len(cached) > 4 and cached[4] == OUTCOME_VERSION:
                    record, error = cached[2], cached[3]
                elif size > 12 * 1024 * 1024:
                    raise ValueError("报告超过 12 MB")
                else:
                    record = parse_recognition_report(path)
                    error = None
                active_cache[path] = (mtime_ns, size, record, error, OUTCOME_VERSION)
                if record is not None:
                    identity = _record_identity(record)
                    if identity in seen_identities:
                        continue
                    seen_identities.add(identity)
                    records.append(record)
                elif error:
                    errors.append(error)
            except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
                error = f"{path.name}: {exc}"
                errors.append(error)
                if mtime_ns is not None and size is not None:
                    active_cache[path] = (mtime_ns, size, None, error, OUTCOME_VERSION)
    if cache is not None:
        cache.clear()
        cache.update(active_cache)
    records.sort(key=lambda item: item.completed_sort, reverse=True)
    return records, errors


def discover_legacy_report_roots() -> list[Path]:
    """Known locations that may hold reports from previous installs.

    Bounded to the app's own directories (never a whole-drive scan): previous
    ``dist-prev-*`` backups created by staged rebuilds. In source mode they sit
    next to the repo root (= install root); in frozen mode the install root is
    ``<repo>/dist/2ByteASR`` so the backups hang two levels up.
    """
    roots: list[Path] = []
    try:
        from ..runtime_paths import detect_install_root

        install = detect_install_root()
        bases = [install, install.parent.parent]
    except Exception:
        bases = [Path.cwd()]
    seen: set[Path] = set()
    for base in bases:
        try:
            for candidate in sorted(base.glob("dist-prev-*/reports")):
                resolved = candidate.resolve()
                if resolved in seen:
                    continue
                seen.add(resolved)
                if candidate.is_dir():
                    roots.append(resolved)
        except OSError:
            continue
    return roots


def _report_started_at(path: Path) -> str:
    """Cheap identity probe: read only the head of the JSON document."""
    try:
        with path.open("rb") as source:
            head = source.read(4096).decode("utf-8", errors="replace")
    except OSError:
        return ""
    match = re.search(r'"started_at"\s*:\s*"([^"]+)"', head)
    return match.group(1) if match else ""


def repair_recognition_history(
    target_root: Path,
    *,
    extra_roots: tuple[Path, ...] | list[Path] = (),
) -> dict:
    """Import reports found in legacy roots into the stable root (copy, never move).

    One bad file must not abort the import; originals always stay untouched.
    """
    import shutil

    target = Path(target_root)
    target.mkdir(parents=True, exist_ok=True)
    existing: set[tuple[str, str]] = set()
    for path in target.glob("*_字幕任务报告.json"):
        started = _report_started_at(path)
        existing.add((path.stem, started))
    roots = [Path(root) for root in extra_roots if Path(root) != target]
    from . import reporting

    roots.extend(discover_legacy_report_roots())
    if reporting.LEGACY_REPORT_ROOTS:
        roots.extend(
            root for root in reporting.LEGACY_REPORT_ROOTS if root != target
        )
    result = {"found": 0, "imported": 0, "duplicates": 0, "failed": 0, "failed_files": []}
    seen_sources: set[Path] = set()
    for root in roots:
        if not root.is_dir():
            continue
        try:
            paths = sorted(root.glob("*_字幕任务报告.json"))
        except OSError:
            continue
        for path in paths:
            if path in seen_sources:
                continue
            seen_sources.add(path)
            result["found"] += 1
            started = _report_started_at(path)
            key = (path.stem, started)
            if key in existing:
                result["duplicates"] += 1
                continue
            try:
                parse_recognition_report(path, summary=True)
            except (OSError, ValueError, RecursionError) as exc:
                result["failed"] += 1
                result["failed_files"].append(f"{path.name}: {exc}")
                continue
            destination = target / path.name
            if destination.exists():
                stamp = re.sub(r"\D", "", started)[:14] or time.strftime("%Y%m%d%H%M%S")
                destination = target / f"{path.stem}_{stamp}{path.suffix}"
            try:
                shutil.copyfile(path, destination)
                existing.add(key)
                result["imported"] += 1
                sibling = path.with_name(path.stem + ".txt")
                if sibling.exists():
                    shutil.copyfile(
                        sibling, destination.with_name(destination.stem + ".txt")
                    )
            except OSError:
                result["failed"] += 1
                result["failed_files"].append(path.name)
    return result


# ---------------------------------------------------------------- list index
# 2026-10-12: the history list shows light summaries only. A full report is
# parsed once per (path, mtime_ns, size, outcome version) and its summary is
# persisted in the cache folder (never inside the reports folder), so a later
# start only stats the report files. The index is rebuildable: losing it
# costs one background re-read of the reports.
HISTORY_INDEX_SCHEMA = 3
HISTORY_INDEX_NAME = "recognition-history-index.json"
REPORT_GLOB = "*_字幕任务报告.json"
# Changed reports this small are read at once (a just-finished task shows up
# without a second pass); larger or more of them go to a background thread.
_INLINE_PARSE_BYTES = 192 * 1024
_INLINE_PARSE_BUDGET_S = 0.04
_INLINE_DETAIL_BYTES = 256 * 1024
# A summary index up to this size is read when the page is built (a few ms), so its first
# picture already shows the records (2026-11-22).


@dataclass(frozen=True)
class RecognitionSummary(_RecordFacts):
    """What one history card shows. Never holds the report payload."""

    path: Path
    media_name: str
    completed_at: str
    completed_sort: datetime
    elapsed_seconds: float
    media_seconds: float
    cue_count: int
    primary_model: str
    timeline_model: str
    review_model: str
    ai_model: str
    glossary_count: int
    status: str
    status_label: str
    problems: tuple[str, ...]
    severity_counts: tuple[tuple[str, int], ...]
    identity: tuple[str, str, str]
    glossary_effective_terms: int | None = None

    def to_json(self) -> dict[str, Any]:
        return {
            "media_name": self.media_name, "completed_at": self.completed_at,
            "completed_sort": self.completed_sort.isoformat(), "elapsed_seconds": self.elapsed_seconds,
            "media_seconds": self.media_seconds, "cue_count": self.cue_count,
            "primary_model": self.primary_model, "timeline_model": self.timeline_model,
            "review_model": self.review_model, "ai_model": self.ai_model,
            "glossary_count": self.glossary_count, "status": self.status, "status_label": self.status_label,
            "glossary_effective_terms": self.glossary_effective_terms,
            "problems": list(self.problems), "severity_counts": [list(item) for item in self.severity_counts],
            "identity": list(self.identity),
        }

    @classmethod
    def from_json(cls, path: Path, data: dict[str, Any]) -> "RecognitionSummary":
        return cls(
            path=Path(path), media_name=str(data["media_name"]), completed_at=str(data["completed_at"]),
            completed_sort=datetime.fromisoformat(str(data["completed_sort"])),
            elapsed_seconds=float(data["elapsed_seconds"]), media_seconds=float(data["media_seconds"]),
            cue_count=int(data["cue_count"]), primary_model=str(data["primary_model"]),
            timeline_model=str(data["timeline_model"]), review_model=str(data["review_model"]),
            ai_model=str(data["ai_model"]), glossary_count=int(data["glossary_count"]),
            glossary_effective_terms=recorded_term_count(data.get("glossary_effective_terms")),
            status=str(data["status"]), status_label=str(data["status_label"]),
            problems=tuple(str(item) for item in data["problems"]),
            severity_counts=tuple((str(key), int(value)) for key, value in data["severity_counts"]),
            identity=tuple(str(item) for item in data["identity"]),
        )


def summarize_record(record: RecognitionRecord) -> RecognitionSummary:
    return RecognitionSummary(
        path=record.path, media_name=record.media_name, completed_at=record.completed_at,
        completed_sort=record.completed_sort, elapsed_seconds=record.elapsed_seconds,
        media_seconds=record.media_seconds, cue_count=record.cue_count, primary_model=record.primary_model,
        timeline_model=record.timeline_model, review_model=record.review_model, ai_model=record.ai_model,
        glossary_count=record.glossary_count, status=record.status, status_label=record.status_label,
        glossary_effective_terms=record.glossary_effective_terms,
        problems=tuple(record.problems), severity_counts=tuple(record.severity_counts),
        identity=_record_identity(record),
    )


def summarize_report(path: Path) -> RecognitionSummary:
    """Parse one report and keep only what the list shows (payload dropped)."""
    return summarize_record(parse_recognition_report(path, summary=True))


def default_history_index_path() -> Path:
    from ..runtime_paths import user_data_root

    return user_data_root() / "cache" / HISTORY_INDEX_NAME


def list_report_files(roots) -> tuple[list[tuple[Path, int, int]], list[str]]:
    """Report files with (mtime_ns, size): the only per-file I/O of a refresh."""
    listing: list[tuple[Path, int, int]] = []
    errors: list[str] = []
    for root in roots:
        root = Path(root)
        try:
            if not root.is_dir():
                continue
            if root.name == 'recognition-tasks':
                from .task_journal import history_paths
                paths = list(history_paths(root, reconcile_records=False))
            else:
                paths = list(root.glob(REPORT_GLOB))
        except OSError as exc:
            errors.append(f"{root}: {exc}")
            continue
        for path in paths:
            try:
                stat = (path if path.is_file() or path.name != "task.json"
                        else path.with_name("task.previous.json")).stat()
            except OSError as exc:
                errors.append(f"{path.name}: {exc}")
                continue
            listing.append((path, int(stat.st_mtime_ns), int(stat.st_size)))
    return listing, errors


def parse_listed_report(path: Path, mtime_ns: int, size: int):
    """(path, mtime_ns, size, summary, error, cacheable) for one listed file."""
    try:
        summary = summarize_report(path)
        return path, mtime_ns, size, summary, None, True
    except (UnicodeError, ValueError, TypeError, KeyError, AttributeError, RecursionError) as exc:
        # Content errors stay cached until the file changes.
        return path, mtime_ns, size, None, f"{path.name}: {exc}", True
    except OSError as exc:
        # Locked, still being written or gone: read again next time.
        return path, mtime_ns, size, None, f"{path.name}: {exc}", False


class RecognitionHistoryIndex:
    """Persisted list summaries keyed by path + mtime_ns + size + OUTCOME_VERSION."""

    _warm = OrderedDict()
    _warm_lock = threading.Lock()

    @classmethod
    def _remember(cls, path, entries):
        with cls._warm_lock:
            cls._warm.pop(path, None)
            if len(entries) <= 256:
                cls._warm[path] = entries.copy()
                if len(cls._warm) > 4:
                    cls._warm.popitem(last=False)

    def seed(self):
        with self._warm_lock:
            self.entries.update(self._warm.get(self.path, {}))

    def __init__(self, path: Path | None):
        self.path = Path(path) if path is not None else None
        self.entries: dict[str, tuple[int, int, RecognitionSummary | None, str | None]] = {}
        self.dirty = False
        self._loaded = False

    def load(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        if self.path is None:
            return
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if (not isinstance(payload, dict) or payload.get("schema") != HISTORY_INDEX_SCHEMA
                or payload.get("outcome_version") != OUTCOME_VERSION):
            return
        self._decode(payload)
        self._remember(self.path, self.entries)

    def _decode(self, payload):
        rows = payload.get("entries")
        for key, row in (rows.items() if isinstance(rows, dict) else ()):
            try:
                summary = RecognitionSummary.from_json(Path(key), row["summary"]) if row.get("summary") else None
                error = str(row["error"]) if row.get("error") else None
                if summary is None and error is None:
                    continue
                self.entries.setdefault(str(key), (int(row["mtime_ns"]), int(row["size"]), summary, error))
            except (AttributeError, KeyError, TypeError, ValueError):
                continue

    def lookup(self, path: Path, mtime_ns: int, size: int):
        row = self.entries.get(str(path))
        return row if row is not None and row[0] == mtime_ns and row[1] == size else None

    def put(self, path: Path, mtime_ns: int, size: int, summary, error) -> None:
        self.entries[str(path)] = (int(mtime_ns), int(size), summary, error)
        self.dirty = True

    def payload(self, keep: set[str]) -> dict[str, Any]:
        entries = {}
        for key, (mtime_ns, size, summary, error) in self.entries.items():
            if key not in keep:
                continue
            row: dict[str, Any] = {"mtime_ns": mtime_ns, "size": size}
            if summary is not None:
                row["summary"] = summary.to_json()
            else:
                row["error"] = error
            entries[key] = row
        return {"schema": HISTORY_INDEX_SCHEMA, "outcome_version": OUTCOME_VERSION, "entries": entries}

    @staticmethod
    def write(path: Path, payload: dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        try:
            temporary.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
            replace_atomic(temporary, path)
            snapshot = RecognitionHistoryIndex(path)
            if len(payload.get('entries', {})) <= 256:
                snapshot._decode(payload)
            snapshot._remember(path, snapshot.entries)
        finally:
            try:
                temporary.unlink()
            except OSError:
                pass


def assemble_summaries(listing, index: RecognitionHistoryIndex):
    """Records for a listing: the current summary, else the previous one of a
    report that changed and is being re-read. Deduplicated like the loader."""
    records: list[RecognitionSummary] = []
    errors: list[str] = []
    seen: set[tuple[str, str, str]] = set()
    for path, mtime_ns, size in listing:
        row = index.entries.get(str(path))
        if row is None:
            continue
        summary, error = row[2], row[3]
        if summary is not None:
            if summary.identity in seen:
                continue
            seen.add(summary.identity)
            records.append(summary)
        elif error and row[0] == mtime_ns and row[1] == size:
            errors.append(error)
    records.sort(key=lambda item: item.completed_sort, reverse=True)
    return records, errors


HISTORY_QSS = NAVIGATION_QSS + f"""
QWidget#historyRoot {{ background: {BACKGROUND}; color: {INK}; }}
QFrame#historySidebar {{ background: {SURFACE_MUTED}; border: 1px solid {BORDER}; border-radius: 16px; }}
QFrame#historyContent {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 16px; }}
QWidget#historyListHost {{ background: transparent; }}
QFrame#historyCard {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 14px; }}
QFrame#historyCard:hover {{ background: #fffaf2; border-color: #b9cdb4; }}
QLabel#historyTitle {{ color: {INK}; font-size: 23px; font-weight: 700; font-family: "Source Han Sans SC", "思源黑体", "Microsoft YaHei UI"; }}
QLabel#historyItemTitle {{ color: {INK}; font-size: 15px; font-weight: 700; }}
QLabel#historyPipeline {{ color: {INK}; font-size: 13px; font-weight: 600; }}
QLabel#historyMuted {{ color: {MUTED}; font-size: 12px; font-weight: 500; }}
QFrame#historyMetric {{ background: #f7f3eb; border: 1px solid #ebe2d5; border-radius: 9px; }}
QLabel#historyMetricLabel {{ color: {MUTED}; font-size: 10px; font-weight: 600; }}
QLabel#historyMetricValue {{ color: {INK}; font-size: 12px; font-weight: 700; }}
QFrame#historyPipelineStrip {{ background: {GREEN_SUBTLE}; border: 1px solid #d4e1cf; border-radius: 10px; }}
QLabel#historyMetaChip {{ background: #f4f0e7; color: #59574f; border-radius: 8px; padding: 3px 8px; font-size: 11px; font-weight: 600; }}
QLabel#historyMetaChipWarn {{ background: {AMBER_SOFT}; color: #8b612b; border-radius: 8px; padding: 3px 8px; font-size: 11px; font-weight: 700; }}
QLabel#historyMetaChipReview {{ background: #fbefda; color: #8a6125; border-radius: 8px; padding: 3px 8px; font-size: 11px; font-weight: 700; }}
QLabel#historyStatusGood {{ background: {GREEN_SOFT}; color: {GREEN}; border-radius: 9px; padding: 4px 9px; font-weight: 700; }}
QLabel#historyStatusWarn {{ background: {AMBER_SOFT}; color: #8b612b; border-radius: 9px; padding: 4px 9px; font-weight: 700; }}
QLabel#historyStatusError {{ background: #f6e5e0; color: {CORAL}; border-radius: 9px; padding: 4px 9px; font-weight: 700; }}
QPushButton#historyPrimary {{ background: {GREEN}; color: white; border: 1px solid {GREEN}; border-radius: 10px; padding: 8px 14px; font-weight: 700; }}
QPushButton#historyPrimary:hover {{ background: #43754b; }}
QPushButton#historySecondary {{ background: {SURFACE}; color: {INK}; border: 1px solid {BORDER}; border-radius: 10px; padding: 8px 13px; font-weight: 600; }}
QPushButton#historySecondary:hover {{ background: {GREEN_SUBTLE}; border-color: #9fbd9f; }}
QPushButton#historyDetails {{ background: #eef5eb; color: {GREEN}; border: 1px solid #b9cdb4; border-radius: 10px; padding: 8px 14px; font-weight: 700; }}
QPushButton#historyDetails:hover {{ background: #e1eddd; border-color: #8eaf8e; }}
QPushButton#historyRawToggle {{ background: transparent; color: #a85f52; border: 1px solid #d6a297; border-radius: 9px; padding: 7px 11px; font-weight: 600; }}
QPushButton#historyRawToggle:hover {{ background: #fbefeb; border-color: #bf7d70; }}
QLineEdit#historySearch {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 10px; padding: 8px 10px; }}
QPlainTextEdit#historyRaw {{ background: #202522; color: #d8ddd8; border: 1px solid #3f4943; border-radius: 10px; padding: 10px 12px; selection-background-color: #496256; }}
QTableWidget#historyStages {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 12px; gridline-color: {BORDER}; selection-background-color: {GREEN_SOFT}; }}
QHeaderView::section {{ background: #f5f0e7; color: {MUTED}; border: 0; border-bottom: 1px solid {BORDER}; padding: 8px; font-weight: 600; }}
QLabel#historySummaryPill {{ background: #f4f0e7; color: #59574f; border-radius: 9px; padding: 4px 9px; font-size: 11px; font-weight: 600; }}
QLabel#historyReviewPill {{ background: #fbefda; color: #8a6125; border-radius: 9px; padding: 4px 9px; font-size: 11px; font-weight: 700; }}
QLabel#historyStageStatusGood {{ background: #e5f0e2; color: #47734c; border-radius: 8px; padding: 3px 8px; font-size: 11px; font-weight: 700; }}
QLabel#historyStageStatusWarn {{ background: #fbefda; color: #8a6125; border-radius: 8px; padding: 3px 8px; font-size: 11px; font-weight: 700; }}
QLabel#historyStageStatusError {{ background: #f6e5e0; color: #a95447; border-radius: 8px; padding: 3px 8px; font-size: 11px; font-weight: 700; }}
QLabel#historyResourcePill {{ background: #f3f1ec; color: #66645d; border-radius: 7px; padding: 3px 7px; font-size: 11px; }}
QFrame#historyInfoSection {{ background: #faf8f3; border: 1px solid #ebe3d7; border-radius: 11px; }}
QFrame#historyReviewSection {{ background: #fffaf0; border: 1px solid #ead3a8; border-left: 3px solid #c89543; border-radius: 11px; }}
QLabel#historySectionTitle {{ color: {INK}; font-size: 14px; font-weight: 700; }}
QLabel#historyConfigKey {{ color: {MUTED}; font-size: 12px; font-weight: 600; }}
QLabel#historyConfigValue {{ color: {INK}; font-size: 12px; font-weight: 600; }}
"""


# retheme_qss 的全局字面量表覆盖了标准暖色调；这里补齐识别记录页特有的
# 状态色/边框色到语义 token，让四种主题下都不残留浅色硬编码。
_HISTORY_TOKEN_OVERRIDES = {
    # hover/边框（绿系）
    "#b9cdb4": "border_strong",
    "#d4e1cf": "border",
    "#8eaf8e": "accent",
    "#eef5eb": "accent_soft",
    "#e1eddd": "accent_soft",
    "#e5f0e2": "accent_soft",
    "#47734c": "accent",
    # 面板/中性的填充与文字
    "#ebe2d5": "border",
    "#ebe3d7": "border",
    "#f4f0e7": "timeline",
    "#f3f1ec": "panel",
    "#59574f": "text_muted",
    "#66645d": "text_muted",
    # 警示（琥珀系）
    "#8b612b": "warning",
    "#8a6125": "warning",
    "#fbefda": "warning_soft",
    "#ead3a8": "warning_soft",
    "#c89543": "warning",
    "#fffaf0": "surface_elevated",
    # 危险（珊瑚系）
    "#f6e5e0": "danger_soft",
    "#a95447": "danger",
    "#a85f52": "danger",
    "#d6a297": "danger",
    "#fbefeb": "danger_soft",
    "#bf7d70": "danger",
    # 原始 JSON 查看器（刻意保持深色代码面）
    "#202522": "media",
    "#3f4943": "border_strong",
    "#d8ddd8": "text_secondary",
    "#496256": "selected",
}


def _ai_tone(t) -> str:
    """The AI entries' colour (violet, as in the 2026-11-11 designs)."""
    return "#4b3c9e" if getattr(t, "is_light", True) else "#b2a6f2"


def _ai_soft(t) -> str:
    from ..design.ui_theme import blend_hex
    return blend_hex(t.surface_elevated, _ai_tone(t), 0.08 if getattr(t, "is_light", True) else 0.16)


def _ai_edge(t) -> str:
    from ..design.ui_theme import blend_hex
    return blend_hex(t.surface_elevated, _ai_tone(t), 0.32)


def history_redesign_qss(t) -> str:
    """2026-11-11 records design C and details design A, from theme tokens only."""
    from ..design.picture_theme import glass
    from ..design.typography import TITLE_FONT_STACK
    from ..design.ui_theme import blend_hex
    heavy = f"font-family: {TITLE_FONT_STACK}; font-weight: 800;"
    tint = blend_hex(t.surface, t.text, 0.085 if t.is_light else 0.14)
    tint_hover = blend_hex(t.surface, t.text, 0.14 if t.is_light else 0.2)
    ai = _ai_tone(t)
    ai_soft, ai_edge = _ai_soft(t), _ai_edge(t)
    on_ai = "#ffffff" if getattr(t, "is_light", True) else "#17131f"
    on_accent = getattr(t, "text_on_accent", "") or "#ffffff"
    return f"""
QFrame#historyContent {{ background: transparent; border: 0; }}
QScrollArea#historyScroll, QScrollArea#historyScroll > QWidget#qt_scrollarea_viewport,
QScrollArea#historyScroll > QWidget > QWidget#historyListHost {{ background: transparent; border: 0; }}
QFrame#historyEmpty {{ background: transparent; border: 1px dashed {t.border_strong}; border-radius: 14px; }}
QFrame#historyViewSwitch {{ background: {t.timeline}; border: 0; border-radius: 10px; }}
QPushButton#historyViewButton {{ background: transparent; color: {t.text_secondary}; border: 0; border-radius: 8px;
    padding: 5px 13px; font-weight: 600; }}
QPushButton#historyViewButton:hover {{ color: {t.text}; }}
QPushButton#historyViewButton:checked {{ background: {t.accent}; color: {on_accent}; }}
QPushButton#historyViewButton, QPushButton#historyToolButton, QPushButton#historyRowButton,
QPushButton#historyDetails, QPushButton#historySecondary, QPushButton#historyPrimary,
QPushButton#historyAiButton, QPushButton#historyErrorCopy {{ {heavy} }}
QLabel#historyTitle, QLabel#historyGroupTitle, QLabel#historyAttemptTime, QLabel#historyAttemptDuration,
QLabel#historyAttemptMedia, QLabel#historyTileValue, QLabel#historyProblemName, QLabel#historyAiTitle,
QLabel#historyDiagTitle, QLabel#historyDiagConclusionText, QLabel#historyDiagStepTitle, QLabel#historyDiagStrong,
QLabel#historySectionTitle, QLabel#historyStepTitle, QLabel#historyCaption, QLabel#historyTileLabel,
QLabel#historyErrorCaption, QLabel#historyStatusError, QLabel#historyStatusWarn, QLabel#historyStatusGood,
QLabel#historyDiagConclusionCaption, QLabel#historyDiagConfidence {{ {heavy} }}
QPushButton#historyToolButton {{ background: {tint}; color: {t.text}; border: 0; border-radius: 9px;
    padding: 7px 12px; }}
QPushButton#historyToolButton:hover {{ background: {tint_hover}; }}
QFrame#historyGroup {{ background: {glass(t.key, t.surface, t.text)}; border: 1px solid {t.border}; border-radius: 14px; }}
QFrame#historyGroup[flat="true"] {{ background: transparent; border: 0; }}
QFrame#historyGroupHeader {{ background: transparent; border: 0; border-bottom: 1px solid {t.border}; }}
QWidget#historyGroupBody {{ background: transparent; }}
QLabel#historyGroupTitle {{ color: {t.text}; font-size: 18px; font-weight: 700; }}
QLabel#historySingleHint {{ color: {t.text_muted}; border: 1px dashed {t.border_strong}; border-radius: 14px;
    padding: 14px 18px; font-size: 13px; }}
QLabel#historyMediaBadge {{ background: {getattr(t, "log_background", "") or t.media}; color: {getattr(t, "log_text", "") or t.app_background}; border-radius: 10px;
    font-size: 13px; font-weight: 800; }}
QFrame#historyAttempt {{ background: transparent; border: 0; border-radius: 10px; }}
QFrame#historyAttempt:hover {{ background: {t.panel}; }}
QFrame#historyGroup[flat="true"] QFrame#historyAttempt {{ background: {t.surface}; border: 1px solid {t.border}; }}
QFrame#historyGroup[flat="true"] QFrame#historyAttempt:hover {{ background: {t.surface_elevated}; border-color: {t.border_strong}; }}
QLabel#historyAttemptNumber {{ border-radius: 13px; font-size: 12px; font-weight: 700;
    background: {t.success_soft}; color: {t.success}; }}
QLabel#historyAttemptNumber[tone="error"] {{ background: {t.danger_soft}; color: {t.danger}; }}
QLabel#historyAttemptNumber[tone="warn"] {{ background: {t.warning_soft}; color: {t.warning}; }}
QLabel#historyAttemptTime {{ color: {t.text}; font-size: 14px; font-weight: 600; }}
QLabel#historyAttemptDuration {{ color: {t.text}; font-size: 14px; font-weight: 700; }}
QLabel#historyAttemptMedia {{ color: {t.text}; font-weight: 700; }}
QPushButton#historyRowButton, QFrame#historyAttempt QPushButton#historyDetails {{ background: {tint};
    color: {t.text}; border: 0; border-radius: 8px; padding: 7px 12px; font-size: 12px; font-weight: 600; }}
QPushButton#historyRowButton:hover, QFrame#historyAttempt QPushButton#historyDetails:hover {{ background: {tint_hover}; }}
QFrame#historyOverview {{ background: {t.panel}; border: 0; border-left: 1px solid {t.border}; }}
QLabel#historyCaption {{ color: {t.text_muted}; font-size: 12px; font-weight: 700; }}
QFrame#historyTile, QFrame#historyTileDanger, QFrame#historyProblemCard {{ background: {t.surface};
    border: 1px solid {t.border}; border-radius: 12px; }}
QFrame#historyTileDanger {{ background: {t.danger_soft}; border-color: {t.danger_soft}; }}
QLabel#historyTileLabel {{ color: {t.text_muted}; font-size: 12px; font-weight: 600; }}
QFrame#historyTileDanger QLabel#historyTileLabel, QFrame#historyTileDanger QLabel#historyTileValue {{ color: {t.danger}; }}
QLabel#historyTileValue {{ color: {t.text}; font-size: 24px; font-weight: 800; }}
QLabel#historyProblemName {{ color: {t.text}; font-size: 13px; }}
QFrame#historyProblemBar {{ background: {t.danger}; border: 0; border-radius: 3px; }}
QFrame#historyAiCard {{ background: {ai_soft}; border: 1px solid {ai_edge}; border-radius: 14px; }}
QLabel#historyAiTitle {{ color: {ai}; font-size: 16px; font-weight: 700; }}
QLabel#historyAiFoot {{ color: {t.text_muted}; font-size: 11px; }}
QPushButton#historyAiButton {{ background: {ai}; color: {on_ai}; border: 1px solid {ai}; border-radius: 10px;
    padding: 9px 14px; font-weight: 700; }}
QPushButton#historyAiButton:hover {{ background: {ai_edge}; border-color: {ai_edge}; color: {ai}; }}
QPushButton#historyAiButton:disabled {{ background: {t.disabled}; border-color: {t.disabled}; }}
QFrame#historyDetailSide {{ background: {t.panel}; border: 0; border-radius: 16px; }}
QLabel#historyDetailIcon {{ background: {t.danger}; border-radius: 13px; }}
QLabel#historyStepTitle {{ color: {t.text}; font-weight: 600; }}
QPushButton#historyCloseButton {{ background: transparent; color: {t.text_secondary}; border: 0; border-radius: 9px;
    font-size: 20px; padding: 2px 10px; }}
QPushButton#historyCloseButton:hover {{ background: {t.selected}; color: {t.text}; }}
QFrame#historyErrorCard {{ background: {t.danger_soft}; border: 0; border-radius: 12px; }}
QLabel#historyErrorCaption {{ color: {t.danger}; font-size: 12px; font-weight: 700; }}
QLabel#historyErrorText {{ color: {t.danger}; font-family: "Cascadia Mono", Consolas, monospace; font-size: 12px; }}
QLabel#historyErrorChip {{ background: {t.surface}; color: {t.danger}; border-radius: 6px; padding: 2px 7px;
    font-size: 11px; font-weight: 600; }}
QPushButton#historyErrorCopy {{ background: {t.surface}; color: {t.danger}; border: 0; border-radius: 7px;
    padding: 3px 10px; font-size: 12px; font-weight: 600; }}
QLabel#historyDiagTitle {{ color: {ai}; font-size: 17px; font-weight: 800; }}
QFrame#historyDetailSide QFrame#historyInfoSection {{ background: {t.surface_elevated}; border: 1px solid {t.border}; border-radius: 12px; }}
QFrame#historyDetailSide QLabel#historySectionTitle {{ color: {t.text}; font-size: 14px; font-weight: 700; }}
QLabel#historyDiagStepTitle {{ color: {t.text}; font-size: 15px; }}
QLabel#historyDiagStepDetail {{ color: {t.text_muted}; font-size: 12px; }}
QLabel#historyDiagSource {{ background: {t.timeline}; color: {t.text_secondary}; border-radius: 6px; padding: 2px 8px;
    font-size: 12px; font-weight: 600; }}
QLabel#historyDiagSource[source="ai"] {{ background: {ai_soft}; color: {ai}; }}
QFrame#historyDiagConclusion {{ background: {ai}; border: 0; border-radius: 16px; }}
QLabel#historyDiagConclusionCaption {{ color: {on_ai}; font-size: 12px; font-weight: 700; }}
QLabel#historyDiagConclusionText {{ color: {on_ai}; font-size: 22px; font-weight: 800; }}
QLabel#historyDiagConfidence {{ color: {on_ai}; font-size: 12px; font-weight: 700; }}
QFrame#historyDiagMeterTrack {{ background: rgba(255, 255, 255, 64); border: 0; border-radius: 3px; }}
QFrame#historyDiagMeterFill {{ background: {on_ai}; border: 0; border-radius: 3px; }}
QFrame#historyDiagCard {{ background: {t.surface_elevated}; border: 1px solid {t.border}; border-radius: 12px; }}
QFrame#historyDiagLogCard {{ background: transparent; border: 0; }}
QLabel#historyDiagLog {{ background: {getattr(t, "log_background", "") or t.media}; color: {getattr(t, "log_text", "") or t.app_background}; border-radius: 10px; padding: 10px 12px;
    font-family: "Cascadia Mono", Consolas, monospace; font-size: 12px; }}
QLabel#historyDiagBody {{ color: {t.text}; font-size: 13px; }}
QLabel#historyDiagStrong {{ color: {t.text}; font-weight: 700; }}
QFrame#historyDiagStep {{ background: {t.surface_elevated}; border: 1px solid {t.border}; border-radius: 14px; }}
QFrame#historyDiagStep[first="true"] {{ border: 2px solid {ai_edge}; background: {t.surface_elevated}; }}
QFrame#historyDiagStep QPushButton#historyRowButton {{ background: {tint}; color: {t.text}; border: 0; border-radius: 9px;
    padding: 8px 14px; font-size: 13px; }}
QFrame#historyDiagStep QPushButton#historyAiButton {{ padding: 8px 14px; font-size: 13px; }}
QLabel#historyDiagStepNumber {{ background: {t.timeline}; color: {ai}; border-radius: 14px; font-weight: 700; }}
QLabel#historyDiagStepNumber[first="true"] {{ background: {ai}; color: {on_accent}; }}
QFrame#historyDiagFallback {{ background: transparent; border: 1px dashed {ai_edge}; border-radius: 12px; }}
QFrame#historyDiagCta {{ background: {ai_soft}; border: 1px solid {ai_edge}; border-radius: 12px; }}
"""


@emphasized
def _picture_ground_qss(t) -> str:
    """On the user's own picture the page shows it (app/picture_ground.py) and its frames are see-through."""
    from ..design.picture_theme import choice_of, glass
    if choice_of(t.key) is None:
        return ""
    return f"""
QWidget#historyRoot QStackedWidget, QWidget#historyListView {{ background: transparent; }}
QFrame#historySidebar {{ background: {glass(t.key, t.panel, t.text_secondary)}; }}
QFrame#historyOverview {{ background: {glass(t.key, t.panel, t.text_secondary)}; border: 1px solid {t.border}; border-radius: 14px; }}
"""


def build_history_page_qss(theme=None) -> str:
    from twobyteasr.design.qss_retheme import retheme_qss
    from twobyteasr.design.theme_manager import theme_key
    from twobyteasr.design.ui_theme import theme_definition

    # theme_definition() 无参时返回默认主题而非当前主题；必须经 theme_key() 解析。
    active = theme or theme_definition(theme_key())
    qss = HISTORY_QSS
    for literal, token in _HISTORY_TOKEN_OVERRIDES.items():
        qss = qss.replace(literal, getattr(active, token, literal))
    from twobyteasr.design.semantic_qss import build_semantic_qss
    from .history_json_page import json_page_qss
    return (retheme_qss(qss, active) + build_semantic_qss(active) + history_redesign_qss(active)
            + json_page_qss(active) + _picture_ground_qss(active))


def _duration_label(seconds: float) -> str:
    """Human-readable media/run duration without long decimal-heavy prose."""
    value = max(0.0, float(seconds or 0))
    if value >= 60:
        whole = int(round(value))
        return f"{whole // 60}:{whole % 60:02d}"
    if not value:
        return translate("未记录", current_language())
    unit = "seconds" if current_language() == "en" else "秒"
    return f"{value:.1f} {unit}"


def _timeline_label(seconds: float) -> str:
    """A saved range can start at zero; zero is not a missing duration."""
    whole = max(0, int(round(float(seconds))))
    return f"{whole // 60}:{whole % 60:02d}"


class HistoryMetric(QFrame):
    def __init__(self, label: str, value: str, parent=None):
        super().__init__(parent)
        self.setObjectName("historyMetric")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(9, 5, 9, 5)
        layout.setSpacing(1)
        eyebrow = QLabel(label)
        eyebrow.setObjectName("historyMetricLabel")
        number = QLabel(value)
        number.setObjectName("historyMetricValue")
        layout.addWidget(eyebrow)
        layout.addWidget(number)


_RETRYABLE = {"failed", "interrupted", "partial", "cancelled", "needs_recovery"}
_FAILED_LIKE = {"failed", "cancelled", "interrupted", "needs_recovery", "empty_result", "unknown"}


def short_service_name(label: str) -> str:
    """"DeepSeek API · deepseek-v4-flash" → "DeepSeek"."""
    head = str(label or "").split(" · ")[0].strip()
    for suffix in (" API", "API"):
        if head.endswith(suffix) and len(head) > len(suffix):
            head = head[: -len(suffix)].strip()
    return head


def _current_theme():
    from ..design.theme_manager import theme_key
    from ..design.ui_theme import theme_definition
    return theme_definition(theme_key())


def _status_object(status: str) -> str:
    if status == "failed":
        return "historyStatusError"
    if status in {"partial", "unknown", "cancelled", "interrupted", "needs_recovery", "empty_result"}:
        return "historyStatusWarn"
    return "historyStatusGood"


def _chain_text(record) -> str:
    """One line: the three model roles, the AI and the term libraries."""
    language = current_language()
    parts = [f"{record.primary_model} → {record.timeline_model} → {record.review_model}"]
    if record.ai_model:
        parts.append(f"AI {record.ai_model}")
    glossary = recorded_glossary_label(record.glossary_count, record.glossary_effective_terms)
    if record.glossary_count and record.glossary_effective_terms == 0:
        parts.insert(0, glossary)  # Keep the warning visible when the model chain is elided.
    else:
        parts.append(glossary)
    cues = int(getattr(record, "cue_count", 0) or 0)
    if cues:
        parts.append(f"{cues} " + ui_literal("条字幕", language))
    return " · ".join(parts)


_WINDOWS_PATH = re.compile(r"[A-Za-z]:[\\/][^\s()（）:：;；,，]*")


def _short_problem(text: str, limit: int = 120) -> str:
    """A problem line without folder paths (they belong in the details)."""
    value = _WINDOWS_PATH.sub("…", " ".join(str(text or "").split()))
    value = re.sub(r"\(\s*…\s*\)|（\s*…\s*）", "", value).replace("  ", " ").strip()
    return value[:limit] + ("…" if len(value) > limit else "")


def _problem_headline(text: str) -> str:
    """The part before the first colon (“模型运行时 main 不可用”), else the text."""
    value = str(text or "")
    for mark in ("：", ":"):
        head = value.split(mark, 1)[0].strip()
        if 4 <= len(head) < len(value):
            return head
    return value


class _RoundBadge(QLabel):
    """A filled circle with centred text; painted, so zoom or a later
    application sheet can never square it off (2026-11-12, user)."""

    def __init__(self, size: int = 28, parent=None):
        super().__init__(parent)
        self._diameter = size
        self.setFixedSize(size, size)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)

    def paintEvent(self, _event):
        from PySide6.QtGui import QPainter
        from ..design.theme_manager import theme_key
        from ..design.ui_theme import theme_definition
        t = theme_definition(theme_key())
        tone = str(self.property("tone") or "good")
        from ..design.ui_theme import blend_hex
        strong = 0.2 if getattr(t, "is_light", True) else 0.3
        fill, ink = {"error": (blend_hex(t.surface, t.danger, strong), t.danger),
                     "warn": (blend_hex(t.surface, t.warning, strong), t.warning),
                     "first": (getattr(t, "info", "") or t.accent, getattr(t, "text_on_accent", "") or "#ffffff"),
                     "muted": (t.timeline, t.text_muted),
                     "ai_first": (_ai_tone(t), "#ffffff" if getattr(t, "is_light", True) else "#17131f"),
                     "ai": (blend_hex(t.surface, _ai_tone(t), 0.16), _ai_tone(t))
                     }.get(tone, (blend_hex(t.surface, t.success, strong), t.success))
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        side = min(self.width(), self.height())
        rect = self.rect().adjusted((self.width() - side) // 2, (self.height() - side) // 2, 0, 0)
        rect.setSize(QSize(side, side))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(fill))
        painter.drawEllipse(rect)
        from ..design.typography import SOURCE_HAN_FAMILY_ALIASES
        font = QFont(SOURCE_HAN_FAMILY_ALIASES[0])
        weighted_font(font, QFont.Weight.Black)
        font.setPixelSize(max(10, int(side * 0.45)))
        painter.setFont(font)
        painter.setPen(QColor(ink))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, self.text())
        painter.end()


def _media_badge_text(name: str) -> str:
    suffix = Path(str(name or "")).suffix.lstrip(".").upper()
    return suffix[:4] or "MEDIA"


def _group_key(record) -> str:
    """Attempts at the same media file share a group, whatever folder they ran from."""
    return os.path.normcase(str(record.media_name or "").strip())


class _ElideLabel(QLabel):
    """A one-line label that ends in "…" when narrow; the full text is the tooltip."""

    def __init__(self, text: str = "", object_name: str = "historyMuted", parent=None):
        super().__init__(parent)
        self.setObjectName(object_name)
        self.setMinimumWidth(40)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._full = ""
        self.set_full_text(text)

    def set_full_text(self, text: str) -> None:
        self._full = str(text or "")
        self.setToolTip(self._full)
        self._fit()

    def full_text(self) -> str:
        return self._full

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._fit()

    def _fit(self):
        width = self.width() if self.isVisible() else 10000
        shown = self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideRight, max(20, width - 2))
        if shown != self.text():
            super().setText(shown)


class HistoryCard(QFrame):
    """One attempt (one task report) as a single row: when, how long, which
    models, its status, and JSON / 详情 (2026-11-11 records design C). Rows sit
    inside a media group (按素材) or straight in the list (按时间, with the
    media name shown)."""

    requested = Signal(object)
    raw_requested = Signal(object)

    def __init__(self, record: RecognitionRecord, parent=None):
        super().__init__(parent)
        language = current_language()
        self.record = record
        self.setObjectName("historyAttempt")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 11, 10, 11)
        layout.setSpacing(16)
        self.number = _RoundBadge(28)
        self.number.setObjectName("historyAttemptNumber")
        self.number.setProperty("tone", "error" if record.status in _FAILED_LIKE else
                                ("warn" if record.status == "partial" else "good"))
        self.number.hide()
        layout.addWidget(self.number, 0, Qt.AlignmentFlag.AlignVCenter)
        self.media_label = _ElideLabel(record.media_name, "historyAttemptMedia")
        self.media_label.setMinimumWidth(120)
        self.media_label.hide()
        layout.addWidget(self.media_label, 3)
        when = QLabel(record.completed_at)
        when.setObjectName("historyAttemptTime")
        layout.addWidget(when)
        duration = QLabel(_duration_label(record.elapsed_seconds))
        duration.setObjectName("historyAttemptDuration")
        duration.setMinimumWidth(duration.fontMetrics().horizontalAdvance("000.0 秒") + 8)
        layout.addWidget(duration)
        empty = record.glossary_count and record.glossary_effective_terms == 0
        self.chain_label = _ElideLabel(_chain_text(record), "historyStatusWarn" if empty else "historyMuted")
        layout.addWidget(self.chain_label, 6)
        problems = []
        if record.anomaly_count:
            problems.append(f"{record.anomaly_count} " + ("issues" if language == "en" else ui_literal("个问题", language)))
        if record.review_count:
            problems.append(f"{record.review_count} " + ("review items" if language == "en" else ui_literal("项待检查", language)))
        self.status_label = QLabel(translate(record.status_label, language))
        self.status_label.setObjectName(_status_object(record.status))
        if problems:
            self.status_label.setToolTip(" · ".join(problems))
        layout.addWidget(self.status_label, 0, Qt.AlignmentFlag.AlignVCenter)
        self.raw_button = QPushButton("JSON")
        self.raw_button.setObjectName("historyRowButton")
        install_themed_icon(self.raw_button, "fa5s.code", "secondary")
        bind_text(self.raw_button, "查看原始 JSON", property="toolTip")
        self.raw_button.clicked.connect(lambda: self.raw_requested.emit(record))
        layout.addWidget(self.raw_button, 0, Qt.AlignmentFlag.AlignVCenter)
        self.details_button = QPushButton(translate("详情", language))
        self.details_button.setObjectName("historyDetails")
        self.details_button.clicked.connect(lambda: self.requested.emit(record))
        layout.addWidget(self.details_button, 0, Qt.AlignmentFlag.AlignVCenter)

    def set_attempt(self, number: int | None, *, show_media: bool) -> None:
        text = str(number) if number else ""
        if self.number.text() != text:
            self.number.setText(text)
        if self.number.isHidden() == bool(number):
            self.number.setVisible(bool(number))
        if self.media_label.isHidden() == show_media:
            self.media_label.setVisible(show_media)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.requested.emit(self.record)
        super().mouseReleaseEvent(event)


class HistoryGroup(QFrame):
    """Every attempt at one media file: a header that says how it went and
    what to do next, then the attempts newest first."""

    retry_requested = Signal(object)
    result_requested = Signal(object)
    details_requested = Signal(object)

    def __init__(self, key: str, parent=None):
        super().__init__(parent)
        self.key = key
        self.records: list = []
        self._signature = None
        self.setObjectName("historyGroup")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.header = QFrame()
        self.header.setObjectName("historyGroupHeader")
        head = QHBoxLayout(self.header)
        head.setContentsMargins(16, 14, 14, 14)
        head.setSpacing(14)
        self.badge = QLabel("")
        self.badge.setObjectName("historyMediaBadge")
        self.badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.badge.setFixedSize(72, 50)
        head.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignVCenter)
        text = QVBoxLayout()
        text.setSpacing(3)
        title_row = QHBoxLayout()
        title_row.setSpacing(10)
        self.title = QLabel("")
        self.title.setObjectName("historyGroupTitle")
        self.title.setWordWrap(True)
        title_row.addWidget(self.title, 0)
        self.verdict = QLabel("")
        self.verdict.setObjectName("historyStatusError")
        title_row.addWidget(self.verdict, 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addStretch(1)
        text.addLayout(title_row)
        self.meta = _ElideLabel("", "historyMuted")
        text.addWidget(self.meta)
        head.addLayout(text, 1)
        self.secondary_button = QPushButton()
        self.secondary_button.setObjectName("historySecondary")
        self.secondary_button.clicked.connect(lambda: self.records and self.details_requested.emit(self.records[0]))
        head.addWidget(self.secondary_button, 0, Qt.AlignmentFlag.AlignVCenter)
        self.primary_button = QPushButton()
        self.primary_button.setObjectName("historyPrimary")
        self.primary_button.clicked.connect(self._primary)
        head.addWidget(self.primary_button, 0, Qt.AlignmentFlag.AlignVCenter)
        outer.addWidget(self.header)
        self.body = QWidget()
        self.body.setObjectName("historyGroupBody")
        self.rows = QVBoxLayout(self.body)
        self.rows.setContentsMargins(6, 4, 6, 6)
        self.rows.setSpacing(2)
        outer.addWidget(self.body)

    def set_header_visible(self, visible: bool) -> None:
        if self.header.isHidden() == visible:
            self.header.setVisible(visible)
        if self.property("flat") is not (not visible):
            self.setProperty("flat", not visible)
            self.style().unpolish(self)
            self.style().polish(self)

    def update_records(self, records: list) -> None:
        self.records = list(records)
        signature = (tuple(records), current_language())
        if not records or signature == self._signature:
            return
        self._signature = signature
        language = current_language()
        latest = records[0]
        self.badge.setText(_media_badge_text(latest.media_name))
        self.title.setText(latest.media_name)
        count = len(records)
        failed = sum(1 for record in records if record.status in _FAILED_LIKE)
        if latest.status == "completed":
            verdict, tone = tr("最近一次已完成"), "historyStatusGood"
        elif count > 1 and failed == count:
            verdict, tone = tr("{count} 次尝试 · 全部失败", count=count), "historyStatusError"
        elif count > 1:
            verdict = tr("{count} 次尝试 · 最近：{status}", count=count, status=translate(latest.status_label, language))
            tone = _status_object(latest.status)
        else:
            verdict, tone = translate(latest.status_label, language), _status_object(latest.status)
        self.verdict.setText(str(verdict))
        if self.verdict.objectName() != tone:
            self.verdict.setObjectName(tone)
            self.verdict.style().unpolish(self.verdict)
            self.verdict.style().polish(self.verdict)
        meta = [str(tr("最近 {time}", time=latest.completed_at))]
        if latest.problems:
            meta.append(_short_problem(latest.problems[0], 160))
        elif latest.media_seconds:
            meta.append(str(tr("素材时长 {duration}", duration=_duration_label(latest.media_seconds))))
        self.meta.set_full_text(" · ".join(meta))
        retry = latest.status in _RETRYABLE
        if retry:
            bind_text(self.primary_button, "继续处理" if latest.status == "interrupted" else "重试最近一次")
            install_themed_icon(self.primary_button, "fa5s.redo-alt", "on_accent")
        else:
            bind_text(self.primary_button, "打开识别结果")
            install_themed_icon(self.primary_button, "fa5s.folder-open", "on_accent")
        self.primary_button.setVisible(retry or latest.status == "completed")
        bind_text(self.secondary_button, "查看详情")

    def _primary(self) -> None:
        if not self.records:
            return
        latest = self.records[0]
        (self.retry_requested if latest.status in _RETRYABLE else self.result_requested).emit(latest)


class HistoryOverview(QFrame):
    """Right column: counts, the most frequent problems and the AI entry."""

    analyse_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("historyOverview")
        self.setMinimumWidth(290)
        self.setMaximumWidth(360)
        self._signature = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)
        layout.addWidget(self._caption("概况"))
        tiles = QHBoxLayout()
        tiles.setSpacing(8)
        self.total_tile = self._tile("任务", "historyTile")
        self.failed_tile = self._tile("失败", "historyTileDanger")
        self.done_tile = self._tile("完成", "historyTile")
        for tile in (self.total_tile, self.failed_tile, self.done_tile):
            tiles.addWidget(tile, 1)
        layout.addLayout(tiles)
        layout.addWidget(self._caption("问题排行"))
        self.problem_host = QFrame()
        self.problem_host.setObjectName("historyProblemCard")
        self.problem_rows = QVBoxLayout(self.problem_host)
        self.problem_rows.setContentsMargins(14, 12, 14, 12)
        self.problem_rows.setSpacing(10)
        layout.addWidget(self.problem_host)
        self.ai_card = QFrame()
        self.ai_card.setObjectName("historyAiCard")
        ai = QVBoxLayout(self.ai_card)
        ai.setContentsMargins(16, 14, 16, 14)
        ai.setSpacing(8)
        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        spark = QLabel()
        spark.setPixmap(qta.icon("fa5s.magic", color=_ai_tone(_current_theme())).pixmap(16, 16))
        title_row.addWidget(spark)
        ai_title = QLabel()
        bind_text(ai_title, "让 AI 找原因")
        ai_title.setObjectName("historyAiTitle")
        title_row.addWidget(ai_title, 1)
        ai.addLayout(title_row)
        self.ai_note = QLabel()
        self.ai_note.setObjectName("historyMuted")
        self.ai_note.setWordWrap(True)
        ai.addWidget(self.ai_note)
        self.ai_button = QPushButton()
        self.ai_button.setObjectName("historyAiButton")
        self.ai_button.setIcon(qta.icon("fa5s.magic", color="white"))
        self.ai_button.setMinimumHeight(40)
        self.ai_button.clicked.connect(self.analyse_requested)
        ai.addWidget(self.ai_button)
        foot = QLabel()
        bind_text(foot, "API Key 等敏感字段会先打码再发送")
        foot.setObjectName("historyAiFoot")
        ai.addWidget(foot)
        layout.addWidget(self.ai_card)
        layout.addStretch(1)
        self.footer = QLabel()
        self.footer.setObjectName("historyMuted")
        self.footer.setWordWrap(True)
        bind_text(self.footer, "任务从开始即保存；中断后可继续处理，已完成的阶段会尽量复用。")
        layout.addWidget(self.footer)

    @staticmethod
    def _caption(text: str) -> QLabel:
        label = QLabel()
        bind_text(label, text)
        label.setObjectName("historyCaption")
        return label

    @staticmethod
    def _tile(label: str, object_name: str) -> QFrame:
        tile = QFrame()
        tile.setObjectName(object_name)
        box = QVBoxLayout(tile)
        box.setContentsMargins(12, 9, 12, 9)
        box.setSpacing(0)
        caption = QLabel()
        bind_text(caption, label)
        caption.setObjectName("historyTileLabel")
        value = QLabel("0")
        value.setObjectName("historyTileValue")
        box.addWidget(caption)
        box.addWidget(value)
        tile.value = value
        return tile

    def update_records(self, records: list, ai_service: str) -> None:
        signature = (tuple(records), ai_service, current_language())
        if signature == self._signature:
            return
        self._signature = signature
        failed = [record for record in records if record.status in _FAILED_LIKE]
        self.total_tile.value.setText(str(len(records)))
        self.failed_tile.value.setText(str(len(failed)))
        self.done_tile.value.setText(str(sum(record.status == "completed" for record in records)))
        while self.problem_rows.count():
            item = self.problem_rows.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()
            elif item.layout() is not None:
                item.layout().deleteLater()
        counts = Counter(_short_problem(record.problems[0], 70) for record in records
                         if record.has_anomaly and record.problems)
        top = counts.most_common(3)
        if not top:
            empty = QLabel()
            bind_text(empty, "没有失败或异常的任务。")
            empty.setObjectName("historyMuted")
            empty.setWordWrap(True)
            self.problem_rows.addWidget(empty)
        highest = top[0][1] if top else 1
        for text, count in top:
            row = QWidget()
            box = QVBoxLayout(row)
            box.setContentsMargins(0, 0, 0, 0)
            box.setSpacing(5)
            line = QHBoxLayout()
            line.setSpacing(8)
            name = _ElideLabel(_problem_headline(text), "historyProblemName")
            name.setToolTip(text)
            line.addWidget(name, 1)
            chip = QLabel(f"× {count}")
            chip.setObjectName("historyStatusError")
            line.addWidget(chip, 0, Qt.AlignmentFlag.AlignTop)
            box.addLayout(line)
            track = QHBoxLayout()
            track.setContentsMargins(0, 0, 0, 0)
            track.setSpacing(0)
            bar = QFrame()
            bar.setObjectName("historyProblemBar")
            bar.setFixedHeight(6)
            track.addWidget(bar, count)
            if highest > count:
                track.addStretch(highest - count)
            box.addLayout(track)
            self.problem_rows.addWidget(row)
        self.ai_card.setVisible(bool(failed))
        if failed:
            bind_text(self.ai_note, "把最近一次失败的日志、配置和环境交给你自己的 AI（{service}），得到原因和解决步骤。",
                      service=ai_service or str(tr("你设置的 AI")))
            bind_text(self.ai_button, "分析最近一次失败")


class _ProportionalStageTable(QTableWidget):
    """Stage rows sized from their real content (2026-10-14).

    Row heights used to be a fixed 28 px set before the dialog's style sheet
    and interface zoom applied, while the status/resource pills need ~31 px at
    110% zoom, so their text was cut; long resources were cut without "…".
    Rows, columns, elided pill text and the table height are refitted on every
    resize, style, font or zoom change.
    """

    _ratios = (0.38, 0.12, 0.13, 0.37)
    _fitting = False

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()

    def event(self, event):
        result = super().event(event)
        if event.type() in (QEvent.Type.StyleChange, QEvent.Type.FontChange, QEvent.Type.Show,
                            QEvent.Type.Polish):
            QTimer.singleShot(0, self, self._fit)
        return result

    def _fit(self):
        if self._fitting:
            return
        self._fitting = True
        try:
            width = max(0, self.viewport().width())
            for column, ratio in enumerate(self._ratios):
                self.setColumnWidth(column, max(60, int(width * ratio)))
            line = self.fontMetrics().height()
            for row in range(self.rowCount()):
                height = line + 16
                for column in (1, 3):
                    host = self.cellWidget(row, column)
                    if host is None:
                        continue
                    pill = host.findChild(QLabel)
                    if pill is not None and column == 3:
                        margins = host.layout().contentsMargins()
                        _elide_pill(pill, self.columnWidth(column) - margins.left() - margins.right() - 4)
                    height = max(height, host.sizeHint().height() + 6)
                if self.rowHeight(row) != height:
                    self.setRowHeight(row, height)
            total = (self.horizontalHeader().sizeHint().height()
                     + sum(self.rowHeight(row) for row in range(self.rowCount()))
                     + self.frameWidth() * 2)
            total = max(58, total)
            if self.minimumHeight() != total or self.maximumHeight() != total:
                self.setFixedHeight(total)
        finally:
            self._fitting = False


def _stage_table_sheet() -> str:
    """The table's own sheet. The details dialog carries the full application
    sheet, which outranks the history page's rules for its children; there the
    generic ``QAbstractItemView { border }`` drew a second rounded box around
    the header (2026-10-14)."""
    from ..design.theme_manager import theme_key
    from ..design.ui_theme import theme_definition
    t = theme_definition(theme_key())
    return (
        f"QTableWidget#historyStages {{ background: {t.surface}; color: {t.text}; border: 1px solid {t.border};"
        f" border-radius: 12px; padding: 0 4px; selection-background-color: {t.selected}; selection-color: {t.text}; }}"
        f"QTableWidget#historyStages::item {{ border: 0; border-bottom: 1px solid {t.hairline}; padding-left: 6px; }}"
        f"QTableWidget#historyStages::item:selected {{ background: {t.selected}; color: {t.text}; }}"
        f"QHeaderView {{ background: transparent; border: 0; }}"
        f"QHeaderView::section {{ background: transparent; color: {t.text_muted}; border: 0;"
        f" border-bottom: 1px solid {t.border}; padding: 8px 10px; font-size: 12px; font-weight: 600; }}"
    )


def _elide_pill(pill: QLabel, available: int) -> None:
    """Show as much of a pill's text as fits, ending in "…"; full text stays in the tooltip."""
    full = pill.property("fullText")
    if not full:
        full = pill.text()
        pill.setProperty("fullText", full)
    metrics = pill.fontMetrics()
    chrome = pill.sizeHint().width() - metrics.horizontalAdvance(pill.text())
    shown = metrics.elidedText(full, Qt.TextElideMode.ElideRight, max(24, available - chrome))
    if shown != pill.text():
        pill.setText(shown)
    if shown != full:
        pill.setToolTip(full)


_RAW_HIGHLIGHT_MAX_LINES = 20000
# Above this the details page suggests saving the JSON as a file instead of pasting it.
LARGE_RAW_JSON_BYTES = 1024 * 1024


class _JsonHighlighter(QSyntaxHighlighter):
    def __init__(self, document):
        super().__init__(document)
        self._formats = {}
        for name, color in {
            "key": "#83c7df", "string": "#9fce9c", "number": "#e1b96c",
            "literal": "#c7a0df", "null": "#8f9992", "punctuation": "#c9ceca",
        }.items():
            fmt = QTextCharFormat()
            fmt.setForeground(QColor(color))
            self._formats[name] = fmt

    def highlightBlock(self, text: str):
        for name, pattern in (
            ("string", r'"(?:\\.|[^"\\])*"'),
            ("key", r'"(?:\\.|[^"\\])*"(?=\s*:)'),
            ("number", r'(?<![\w.])-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?'),
            ("literal", r'\b(?:true|false)\b'),
            ("null", r'\bnull\b'),
            ("punctuation", r'[{}\[\],:]'),
        ):
            for match in re.finditer(pattern, text):
                self.setFormat(match.start(), match.end() - match.start(), self._formats[name])


def _history_section(title: str, object_name: str = "historyInfoSection") -> tuple[QFrame, QVBoxLayout]:
    frame = QFrame()
    frame.setObjectName(object_name)
    box = QVBoxLayout(frame)
    box.setContentsMargins(13, 11, 13, 12)
    box.setSpacing(7)
    heading = QLabel()
    bind_text(heading, title)
    heading.setObjectName("historySectionTitle")
    box.addWidget(heading)
    return frame, box


def _history_pill(text: str, object_name: str = "historySummaryPill") -> QLabel:
    label = QLabel()
    bind_text(label, text)
    label.setObjectName(object_name)
    label.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
    return label


class _ElidingPill(QLabel):
    """A pill that keeps its "…" visible in whatever width it ends up with.

    The table elides against the column width, but an interface zoom can
    enlarge the font afterwards; at 135% the label got 15 px less than its
    text needed and the ellipsis was cut to "." (2026-10-14).
    """

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_text()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            QTimer.singleShot(0, self, self._fit_text)

    def _fit_text(self):
        full = self.property("fullText") or self.text()
        hint = self.sizeHint().width()
        if not full or self.width() >= hint:
            return
        metrics = self.fontMetrics()
        chrome = hint - metrics.horizontalAdvance(self.text())
        shown = metrics.elidedText(full, Qt.TextElideMode.ElideRight, max(24, self.width() - chrome))
        if shown != self.text():
            self.setProperty("fullText", full)
            self.setText(shown)


def _history_table_pill(text: str, object_name: str, tooltip: str = "") -> QWidget:
    host = QWidget()
    box = QHBoxLayout(host)
    box.setContentsMargins(6, 3, 6, 3)
    box.setSpacing(0)
    label = _ElidingPill()
    bind_text(label, text)
    label.setObjectName(object_name)
    label.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
    if tooltip:
        label.setToolTip(tooltip)
    box.addWidget(label, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    return host


def _history_config_row(label: str, value: str, *, translate_value=False, warning=False) -> QWidget:
    row = QWidget()
    box = QHBoxLayout(row)
    box.setContentsMargins(0, 0, 0, 0)
    box.setSpacing(10)
    key = QLabel()
    bind_text(key, label)
    key.setObjectName("historyConfigKey")
    key.setWordWrap(True)
    key.setFixedWidth(118)
    content = QLabel(value)
    if translate_value or hasattr(value, "source"):
        bind_text(content, value)
    content.setObjectName("historyStatusWarn" if warning else "historyConfigValue")
    content.setWordWrap(True)
    content.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    box.addWidget(key)
    box.addWidget(content, 1)
    return row


def _history_model_name(role: str, record: RecognitionRecord, models: dict[str, Any]) -> str:
    if role == "primary":
        return "MOSS-Transcribe-Diarize" if record.primary_model == "MOSS" else record.primary_model
    if role == "timeline":
        return "FireRedASR2-AED" if record.timeline_model == "FireRed" else record.timeline_model
    qwen_model = str(models.get("qwen_asr_model") or "")
    match = re.search(r"Qwen3-ASR-([\d.]+B)", qwen_model, re.IGNORECASE)
    if record.review_model == "Qwen3-ASR" and match:
        return f"Qwen3-ASR {match.group(1)}"
    return record.review_model


def _label_named(text: str, object_name: str) -> QLabel:
    label = QLabel()
    bind_text(label, text)
    label.setObjectName(object_name)
    return label


class RecognitionHistoryDetail(QWidget):
    """One task's details (2026-11-11 details design A).

    A failed or troubled task leads with the diagnosis card (local check, then
    the user's AI on request) and keeps the error text, the next actions, the
    stages and the configuration in a side column. A finished task shows its
    result, outputs and review items instead. The complete report stays in
    the developer view behind 「原始 JSON」, one click from the header.
    """

    result_requested = Signal(object)
    diagnose_requested = Signal(object)
    resume_requested = Signal(object)
    partial_requested = Signal(object)
    action_requested = Signal(str)
    close_requested = Signal()
    _raw_saved = Signal(str)
    _page_loaded = Signal(int, str, object, str)
    _search_loaded = Signal(object, str)

    def __init__(self, record: RecognitionRecord, parent=None, *, settings: dict | None = None,
                 closable: bool = False, attempt: int = 0, raw_only: bool = False):
        super().__init__(parent)
        self.record = record
        self._cancel_report_io = threading.Event()
        self._raw_saved.connect(self._finish_raw_save)
        self._page_loaded.connect(self._show_report_page)
        self._search_loaded.connect(self._show_report_search)
        self._report_page = 0
        self.setObjectName("historyDetail")
        from ..app.ui_zoom import set_sheet as _set_sheet
        # Its own sheet: inside the details dialog the application sheet would
        # otherwise outrank the page rules for these children.
        _set_sheet(self, build_history_page_qss())
        language = current_language()
        result = _dict(record.payload.get("result"))
        task = _dict(record.payload.get('task'))
        troubled = record.status in _RETRYABLE or record.status in _FAILED_LIKE or bool(record.problems)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(14)

        if raw_only:
            self.diagnosis_panel = None
            self._build_raw(layout)
            self._toggle_inline_raw()
            return

        # ── header: what, how it ended, the developer view one click away
        header = QHBoxLayout()
        header.setSpacing(14)
        if troubled:
            icon = QLabel()
            icon.setObjectName("historyDetailIcon")
            icon.setFixedSize(48, 48)
            icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
            icon.setPixmap(qta.icon("fa5s.exclamation-triangle", color="white").pixmap(22, 22))
            header.addWidget(icon, 0, Qt.AlignmentFlag.AlignTop)
        title_box = QVBoxLayout()
        title_box.setSpacing(4)
        title_row = QHBoxLayout()
        title_row.setSpacing(10)
        title = QLabel(record.media_name)
        title.setObjectName("historyTitle")
        title.setWordWrap(True)
        title_row.addWidget(title, 0)
        title_row.addWidget(_history_pill(record.status_label, _status_object(record.status)), 0, Qt.AlignmentFlag.AlignVCenter)
        if record.outcome.review_issue_count:
            title_row.addWidget(_history_pill(tr("{count} 项待检查问题", count=record.outcome.review_issue_count),
                                              "historyReviewPill"), 0, Qt.AlignmentFlag.AlignVCenter)
        if attempt > 1:
            title_row.addWidget(_history_pill(str(tr("第 {count} 次尝试", count=attempt))), 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addStretch(1)
        title_box.addLayout(title_row)
        facts = [str(tr("{time} · 本文件耗时 {duration}", time=record.completed_at,
                        duration=_duration_label(record.elapsed_seconds)))]
        if record.media_seconds:
            facts.append(str(tr("素材时长 {duration}", duration=_duration_label(record.media_seconds))))
        cue_count = int(result.get("cue_count") or 0)
        if cue_count:
            facts.append(str(tr("{count} 条字幕", count=cue_count)))
        if task:
            requests = task.get('remote_requests') or {}
            facts.append(str(tr("{count} 个阶段产物可复用", count=len(task.get('cache_files') or {}) + len(task.get('artifacts') or {}))))
        meta = QLabel(" · ".join(facts))
        meta.setObjectName("historyMuted")
        meta.setWordWrap(True)
        title_box.addWidget(meta)
        committed = _dict(result.get("outputs")).get("result_ref_json")
        if isinstance(committed, str) and len(committed) <= 16384:
            try:
                project_id = _dict(json.loads(committed)).get("project_id")
            except ValueError:
                project_id = None
            if isinstance(project_id, str) and project_id:
                from ..app.project_stage_summary import ProjectStageSummary

                self.project_stages = ProjectStageSummary(self)
                self.project_stages.set_project(project_id)
                title_box.addWidget(self.project_stages)
        header.addLayout(title_box, 1)
        self.raw_button = QPushButton()
        bind_text(self.raw_button, "原始 JSON")
        self.raw_button.setObjectName("historyToolButton")
        install_themed_icon(self.raw_button, "fa5s.code", "secondary")
        header.addWidget(self.raw_button, 0, Qt.AlignmentFlag.AlignTop)
        self.folder_button = QPushButton()
        bind_text(self.folder_button, "日志文件夹")
        self.folder_button.setObjectName("historyToolButton")
        install_themed_icon(self.folder_button, "fa5s.folder-open", "secondary")
        self.folder_button.clicked.connect(self._open_folder)
        header.addWidget(self.folder_button, 0, Qt.AlignmentFlag.AlignTop)
        if closable:
            close = QPushButton("×")
            close.setObjectName("historyCloseButton")
            bind_text(close, "关闭", property="accessibleName")
            close.clicked.connect(self.close_requested)
            header.addWidget(close, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(header)

        media_index = str(task.get('media_index', 1))
        guard = _dict(_dict(task.get('language_guard')).get(media_index))
        requests = _dict(_dict(task.get('language_requests')).get(media_index)) or _dict(task.get('remote_requests'))
        latest_requests = list(requests.values())
        if not guard or not latest_requests:
            events = record.payload.get('events') or []
            relevant = [row for row in events if isinstance(row, dict)] if isinstance(events, list) else []
            guard = guard or next((row for row in reversed(relevant) if row.get('event') == 'language_guard_summary'), {})
            latest_requests = latest_requests or [row for row in relevant if row.get('event') == 'asr_language_request']
        receipts = {}
        for request in latest_requests:
            parameters = _dict(_dict(request).get('parameters'))
            selected = {key: parameters[key] for key in ('language', 'language_hints',
                        'speaker_diarization_enabled', 'diarization_enabled', 'keep_dialect') if key in parameters}
            if selected:
                signature = json.dumps(selected, ensure_ascii=False, sort_keys=True)
                receipts[signature] = receipts.get(signature, False) or bool(request.get('conflict'))
        if guard or receipts:
            lines = []
            if guard:
                lines.append(str(tr('请求语言 {language} · 异常 {anomalies} · 修复 {repaired} · 待确认 {pending}',
                    language=guard.get('requested_language', ''), anomalies=guard.get('anomalies', 0),
                    repaired=guard.get('repaired', 0), pending=guard.get('pending', 0))))
                lines.append(str(tr('重新识别 {count} 次 · 音频 {seconds} 秒',
                    count=guard.get('requests', 0), seconds=guard.get('audio_seconds', 0))))
                if guard.get('repaired_by'):
                    lines.append(str(tr('修复来源 {sources}', sources=' · '.join(
                        f'{source} ({count})' for source, count in _dict(guard['repaired_by']).items()))))
            for signature, has_conflict in list(receipts.items())[:4]:
                lines.append(signature + (' · ' + str(tr('检测到原生分轨语言冲突')) if has_conflict else ''))
            language_receipt = QLabel('\n'.join(lines))
            language_receipt.setObjectName('historyMuted')
            language_receipt.setTextFormat(Qt.TextFormat.PlainText)
            language_receipt.setWordWrap(True)
            language_receipt.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            layout.addWidget(language_receipt)

        columns = QHBoxLayout()
        columns.setSpacing(20)
        # Fixed 1.65 : 1 split (details design A): neither column's content
        # may claim the other's width.
        main_host = QWidget()
        main_host.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        main = QVBoxLayout(main_host)
        main.setContentsMargins(0, 0, 0, 0)
        main.setSpacing(14)
        side_frame = QFrame()
        side_frame.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        side_frame.setObjectName("historyDetailSide")
        side = QVBoxLayout(side_frame)
        side.setContentsMargins(16, 16, 16, 16)
        side.setSpacing(12)

        # ── the diagnosis card (troubled tasks)
        self.diagnosis_panel = None
        if troubled:
            from .history_diagnosis_panel import HistoryDiagnosisPanel
            self.diagnosis_panel = HistoryDiagnosisPanel(
                record.payload, item_error=str(result.get("error") or ""), task_name=record.media_name,
                settings=settings, prepared=record.prepared_diagnosis)
            self.diagnosis_panel.action_requested.connect(self.action_requested)
            main.addWidget(self.diagnosis_panel)

        # ── error text
        if record.problems:
            error = QFrame()
            error.setObjectName("historyErrorCard")
            error_box = QVBoxLayout(error)
            error_box.setContentsMargins(14, 12, 14, 12)
            error_box.setSpacing(8)
            error_head = QHBoxLayout()
            error_head.addWidget(_label_named("错误原文" if record.status == "failed" else "警告", "historyErrorCaption"), 1)
            copy_error = QPushButton()
            bind_text(copy_error, "复制")
            copy_error.setObjectName("historyErrorCopy")
            from PySide6.QtWidgets import QApplication
            copy_error.clicked.connect(lambda: QApplication.clipboard().setText("\n".join(record.problems)))
            error_head.addWidget(copy_error)
            error_box.addLayout(error_head)
            from .history_diagnosis_panel import breakable
            message = QLabel(breakable("\n".join(f"• {item}" if len(record.problems) > 1 else str(item)
                                                  for item in record.problems[:6])))
            message.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            message.setObjectName("historyErrorText")
            message.setWordWrap(True)
            message.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            error_box.addWidget(message)
            if task:
                chips = QHBoxLayout()
                chips.setSpacing(6)
                requests = task.get('remote_requests') or {}
                total = max(int(task.get('remote_total') or 0), len(requests))
                for text in (tr("阶段：{stage}", stage=str(task.get('current_stage') or '等待启动')),
                             tr("分片 {done} / {total}", done=len(requests), total=total)):
                    chips.addWidget(_history_pill(str(text), "historyErrorChip"))
                chips.addStretch(1)
                error_box.addLayout(chips)
            side.addWidget(error)

        # ── next actions
        actions = QVBoxLayout()
        actions.setSpacing(8)
        if record.outcome.result_usable and _dict(result.get("outputs")).get("project"):
            self.open_result_button = QPushButton()
            bind_text(self.open_result_button, "打开识别结果")
            self.open_result_button.setObjectName("historyPrimary")
            self.open_result_button.setToolTip(str(result["outputs"]["project"]))
            self.open_result_button.clicked.connect(lambda: self.result_requested.emit(record))
        if task and record.status in {'interrupted', 'failed', 'partial', 'cancelled'}:
            self.resume_button = QPushButton()
            bind_text(self.resume_button, '继续处理' if record.status == 'interrupted' else '重试未完成部分')
            self.resume_button.setObjectName('historyPrimary')
            self.resume_button.setMinimumHeight(44)
            install_themed_icon(self.resume_button, "fa5s.redo-alt", "on_accent")
            self.resume_button.clicked.connect(lambda: self.resume_requested.emit(record))
            actions.addWidget(self.resume_button)
            if not hasattr(self, 'open_result_button') and (task.get('artifacts') or task.get('shards')):
                self.partial_button = QPushButton(tr('查看已保存部分'))
                self.partial_button.setObjectName('historySecondary')
                self.partial_button.clicked.connect(lambda: self.partial_requested.emit(record))
                actions.addWidget(self.partial_button)
        if hasattr(self, "open_result_button"):
            actions.insertWidget(0, self.open_result_button)
        # 2026-10-23 (user): the full local check with every finding.
        self.diagnose_button = QPushButton()
        bind_text(self.diagnose_button, "排查原因")
        bind_text(self.diagnose_button, "本地检查的全部检查项", property="toolTip")
        self.diagnose_button.setObjectName("historySecondary")
        self.diagnose_button.clicked.connect(lambda: self.diagnose_requested.emit(record))
        secondary = QHBoxLayout()
        secondary.setSpacing(8)
        if troubled:
            self.switch_model_button = QPushButton()
            bind_text(self.switch_model_button, "换个模型重跑")
            self.switch_model_button.setObjectName("historySecondary")
            self.switch_model_button.clicked.connect(lambda: self.action_requested.emit("pick_primary"))
            secondary.addWidget(self.switch_model_button, 1)
        secondary.addWidget(self.diagnose_button, 1)
        actions.addLayout(secondary)
        side.addLayout(actions)

        # ── stages
        stages = _list(record.payload.get("stages"))
        self.stage_table = _ProportionalStageTable(len(stages), 4)
        self.stage_table.setObjectName("historyStages")
        self.stage_table.setHorizontalHeaderLabels(["阶段", "状态", "耗时", "资源"])
        self.stage_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.stage_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.stage_table.verticalHeader().hide()
        self.stage_table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.stage_table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.stage_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.stage_table.horizontalHeader().setDefaultAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.stage_table.setShowGrid(False)
        self.stage_table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        from ..app.ui_zoom import set_sheet
        set_sheet(self.stage_table, emphasis_qss(_stage_table_sheet()))
        status_labels = {
            "running": ("进行中", "historyResourcePill"),
            "interrupted": ("中断", "historyStageStatusWarn"),
            "cancelled": ("已取消", "historyStageStatusWarn"),
            "completed": ("完成", "historyStageStatusGood"),
            "fallback": ("降级", "historyStageStatusWarn"),
            "failed": ("失败", "historyStageStatusError"),
            "skipped": ("跳过", "historyStageStatusWarn"),
        }
        for row, stage_value in enumerate(stages):
            stage = _dict(stage_value)
            label = str(stage.get("label") or f"阶段 {stage.get('index', row + 1)}")
            self.stage_table.setItem(row, 0, QTableWidgetItem(label))
            raw_status = str(stage.get("status") or "unknown").lower()
            status_text, status_name = status_labels.get(raw_status, (raw_status or "未知", "historyResourcePill"))
            self.stage_table.setCellWidget(row, 1, _history_table_pill(status_text, status_name))
            self.stage_table.setItem(row, 2, QTableWidgetItem(_duration_label(float(stage.get("elapsed_seconds") or 0))))
            resource_text = str(stage.get("resource") or "—")
            self.stage_table.setCellWidget(row, 3, _history_table_pill(resource_text, "historyResourcePill", resource_text))
            self.stage_table.setRowHeight(row, 34)
        self.stage_table._fit()
        stage_section = QVBoxLayout()
        stage_section.setSpacing(6)
        if troubled:
            self.stage_table.hide()
            stage_section.addWidget(self._stage_steps(record, stages))
        else:
            stage_section.addWidget(_label_named("阶段", "historyCaption"))
            stage_section.addWidget(self.stage_table)

        # ── processing result (rows that still say 待确认 add nothing to a failed task)
        outcome_section, outcome_box = _history_section("处理结果")
        rows = [("核心处理", record.outcome.status_label, True),
                ("文字校对", record.outcome.polish_label, True),
                ("联网核验", record.outcome.search_label, True)]
        for key, value, translated in rows:
            if str(value).endswith("待确认"):
                continue
            outcome_box.addWidget(_history_config_row(key, value, translate_value=translated))
        if record.outcome.search_reason:
            reason = QLabel()
            bind_text(reason, record.outcome.search_reason)
            reason.setObjectName("historyMuted")
            reason.setWordWrap(True)
            outcome_box.addWidget(reason)
        if record.outcome.processed_records:
            outcome_box.addWidget(_history_config_row("处理记录", tr("{count} 条处理记录", count=record.outcome.processed_records)))
        if record.outcome.fallback_records:
            fallback_batches = int(_dict(record.payload.get('polishing_summary')).get('fallback_batches') or 0)
            remaining = (tr('{batches} 批 · {count} 条处理记录（已保留原文）',
                            batches=fallback_batches, count=record.outcome.fallback_records)
                         if fallback_batches else tr('{count} 条处理记录（已保留原文）',
                                                      count=record.outcome.fallback_records))
            outcome_box.addWidget(_history_config_row('校对待重试', remaining))
        if record.outcome.accepted_edits or not troubled:
            outcome_box.addWidget(_history_config_row("实际接受修改", tr("{count} 处文字修改", count=record.outcome.accepted_edits)))
        for key, count in record.outcome.polish_dispositions:
            labels = {"unchanged": "校对无需改动", "applied": "校对修改已采用",
                      "kept_with_rejections": "校对保留原文", "pending": "校对候选待确认",
                      "unprocessed": "校对尚未完成", "not_sent": "没有疑点，没送 AI"}
            outcome_box.addWidget(_history_config_row(labels.get(key, key), tr("{count} 条处理记录", count=count)))
        if record.outcome.review_issue_count:
            outcome_box.addWidget(_history_config_row("待检查问题", tr("{count} 项检查问题", count=record.outcome.review_issue_count)))
        if task:
            outcome_box.addWidget(_history_config_row('最近进展', _display_date(task.get('last_progress_at'))))
            requests = task.get('remote_requests') or {}
            total = max(int(task.get('remote_total') or 0), len(requests))
            outcome_box.addWidget(_history_config_row('识别分片', tr('已保存 {done} / {total}；待完成 {pending}',
                done=len(requests), total=total, pending=max(0, total - len(requests)))))
            if requests:
                ordered = sorted((r for r in requests.values() if r.get('end') is not None),
                                 key=lambda r: float(r.get('start') or 0))
                spans = [f"{_timeline_label(r.get('start') or 0)}–{_timeline_label(r['end'])}" for r in ordered]
                if spans:
                    outcome_box.addWidget(_history_config_row('已保存范围', '、'.join(spans)))
            outcome_box.addWidget(_history_config_row('已保存结果', tr('{count} 个阶段产物；{requests} 个远端分片',
                count=len(task.get('cache_files') or {}) + len(task.get('artifacts') or {}), requests=len(requests))))

        # ── configuration
        settings_payload = _dict(record.payload.get("settings"))
        models = _dict(settings_payload.get("models"))
        switches = _dict(settings_payload.get("switches"))
        profile = _dict(settings_payload.get("content_profile"))
        config, config_box = _history_section("本次配置")
        config_values = [
            ("主力转写", _history_model_name("primary", record, models)),
            ("时间轴", _history_model_name("timeline", record, models)),
            ("文字复核", _history_model_name("review", record, models)),
        ]
        if models.get('primary_asr_backend') == 'api' and models.get('qwen_asr_api_model'):
            config_values.append(('云端模型', str(models['qwen_asr_api_model'])))
        language_settings = _dict(settings_payload.get('subtitle_language'))
        requested = language_settings.get('requested_language') or language_settings.get('recognition_language')
        if requested:
            config_values.append(('源语言', {'zh': '中文', 'en': '英语', 'ja': '日语', 'auto': '自动判断'}.get(str(requested), str(requested))))
        output = language_settings.get('subtitle_output') or language_settings.get('output')
        if output:
            config_values.append(('字幕输出', {'original': '仅原文', 'translation': '仅译文', 'bilingual': '双语'}.get(str(output), str(output))))
        if record.ai_model:
            provider = str(models.get("polish_provider") or models.get("group_provider") or "").strip()
            base_url = str(models.get("polish_base_url") or models.get("group_base_url") or "").lower()
            provider_label = "DeepSeek" if "deepseek" in provider.lower() or "deepseek" in base_url else provider
            config_values.append(("AI", f"{provider_label} · {record.ai_model}" if provider_label else record.ai_model))
        if "enabled_glossary_ids" in profile or record.glossary_count:
            config_values.append(("词库", recorded_glossary_label(record.glossary_count, record.glossary_effective_terms)))
        coverage = switches.get("dialogue_coverage_mode")
        if coverage:
            config_values.append(("对白覆盖", {
                "all_dialogue": "全部对白", "host_priority": "主播优先", "host_only": "仅主播",
            }.get(str(coverage), str(coverage))))
        for key, value in config_values:
            if str(value).strip() and str(value) not in {"未知", "未启用"}:
                config_box.addWidget(_history_config_row(key, value, warning=(
                    key == "词库" and record.glossary_count > 0 and record.glossary_effective_terms == 0)))

        # ── outputs and review items
        outputs = _dict(result.get("outputs"))
        output_items = []
        if outputs.get("txt"):
            output_items.append("TXT ✓")
        if outputs.get("srt"):
            output_items.append("SRT ✓")
        track_count = len(_list(outputs.get("speaker_outputs")))
        if track_count:
            output_items.append(f"分轨 SRT · {track_count}")
        output_section = None
        if output_items:
            output_section, output_box = _history_section("输出")
            output_row = QHBoxLayout()
            output_row.setSpacing(6)
            for item in output_items:
                output_row.addWidget(_history_pill(item))
            output_row.addStretch(1)
            output_box.addLayout(output_row)
        review_section = self._review_section(record)

        if troubled:
            side.addLayout(stage_section)
            side.addWidget(config)
            side.addWidget(outcome_section)
            for section in (output_section, review_section):
                if section is not None:
                    side.addWidget(section)
        else:
            tiles = QHBoxLayout()
            tiles.setSpacing(10)
            for caption, value in (("字幕", str(cue_count or "—")),
                                   ("素材时长", _duration_label(record.media_seconds) if record.media_seconds else "—"),
                                   ("本文件耗时", _duration_label(record.elapsed_seconds)),
                                   ("实际接受修改", str(record.outcome.accepted_edits))):
                tile = QFrame()
                tile.setObjectName("historyTile")
                box = QVBoxLayout(tile)
                box.setContentsMargins(14, 10, 14, 10)
                box.setSpacing(0)
                box.addWidget(_label_named(caption, "historyTileLabel"))
                number = QLabel(value)
                number.setObjectName("historyTileValue")
                box.addWidget(number)
                tiles.addWidget(tile, 1)
            main.addLayout(tiles)
            main.addLayout(stage_section)
            main.addWidget(outcome_section)
            for section in (output_section, review_section):
                if section is not None:
                    main.addWidget(section)
            side.addWidget(config)
        main.addStretch(1)
        side.addStretch(1)
        columns.addWidget(main_host, 165)
        columns.addWidget(side_frame, 100)
        layout.addLayout(columns)

        self._build_raw(layout)
        if record.payload.get("report_read_error"):
            notice = QLabel(str(record.payload["report_read_error"]))
            notice.setWordWrap(True)
            layout.addWidget(notice)
        self.summary_ready = True
        self.raw_button.clicked.connect(self._toggle_raw)

    def _build_raw(self, layout):
        raw_actions = QHBoxLayout()
        self.copy_button = QPushButton("复制 JSON")
        self.copy_button.setObjectName("historySecondary")
        self.copy_button.hide()
        # 2026-10-22: a 24-minute task's JSON is ~3.4 MB; pasted into a chat
        # window it froze Claude for 68 s. A file is the way to share it.
        self.save_button = QPushButton("另存为…")
        self.save_button.setObjectName("historySecondary")
        self.save_button.hide()
        raw_actions.addWidget(self.copy_button)
        raw_actions.addWidget(self.save_button)
        raw_actions.addStretch(1)
        layout.addLayout(raw_actions)
        self.raw_note = QLabel()
        self.raw_note.setObjectName("settingsDescription")
        self.raw_note.setWordWrap(True)
        self.raw_note.hide()
        layout.addWidget(self.raw_note)
        self._raw_text: str | None = None
        self.raw_handler = None
        self._details_layout = layout
        self.copy_button.clicked.connect(self._copy_raw)
        self.save_button.clicked.connect(self._save_raw)

    def _stage_steps(self, record, stages) -> QFrame:
        """Numbered steps (details design A). Without stage rows the steps are
        the configured roles, the first one carrying the task's failure."""
        frame = QFrame()
        frame.setObjectName("historyInfoSection")
        box = QVBoxLayout(frame)
        box.setContentsMargins(14, 12, 14, 12)
        box.setSpacing(10)
        box.addWidget(_label_named("阶段", "historySectionTitle"))
        labels = {"completed": ("完成", "historyStageStatusGood", "good"),
                  "failed": ("失败", "historyStageStatusError", "error"),
                  "interrupted": ("中断", "historyStageStatusWarn", "warn"),
                  "cancelled": ("已取消", "historyStageStatusWarn", "warn"),
                  "fallback": ("降级", "historyStageStatusWarn", "warn"),
                  "skipped": ("跳过", "historyResourcePill", "muted"),
                  "running": ("进行中", "historyResourcePill", "muted")}
        rows = []
        if stages:
            for stage_value in stages:
                stage = _dict(stage_value)
                status = str(stage.get("status") or "").lower()
                seconds = float(stage.get("elapsed_seconds") or 0)
                rows.append((str(stage.get("label") or "阶段"), str(stage.get("resource") or "") or
                             (_duration_label(seconds) if seconds else ""), status))
        else:
            models = _dict(_dict(record.payload.get("settings")).get("models"))
            failed = record.status in _FAILED_LIKE
            rows.append(("主力转写", _history_model_name("primary", record, models), "failed" if failed else "running"))
            timeline = _history_model_name("timeline", record, models)
            rows.append(("字幕时间轴", timeline, "skipped" if timeline in {"未启用", "未知"} else "pending"))
            review = _history_model_name("review", record, models)
            rows.append(("文字复核", review, "skipped" if review in {"未启用", "未知"} else "pending"))
            if record.ai_model:
                rows.append(("AI 校对", record.ai_model, "pending"))
        for index, (title, detail, status) in enumerate(rows, 1):
            text, object_name, tone = labels.get(status, ("未运行", "historyResourcePill", "muted"))
            line = QHBoxLayout()
            line.setSpacing(10)
            badge = _RoundBadge(24)
            badge.setText("!" if tone == "error" else ("✓" if tone == "good" else str(index)))
            badge.setProperty("tone", tone)
            line.addWidget(badge, 0, Qt.AlignmentFlag.AlignTop)
            texts = QVBoxLayout()
            texts.setSpacing(0)
            name = QLabel()
            bind_text(name, title)
            name.setObjectName("historyDiagStrong" if tone == "error" else "historyStepTitle")
            texts.addWidget(name)
            if detail:
                sub = QLabel(detail)
                sub.setObjectName("historyMuted")
                sub.setWordWrap(True)
                texts.addWidget(sub)
            line.addLayout(texts, 1)
            line.addWidget(_history_pill(text, object_name), 0, Qt.AlignmentFlag.AlignTop)
            box.addLayout(line)
        return frame

    def _review_section(self, record):
        review_items = [
            _dict(item) for item in _list(record.payload.get("review_items"))
            if _review_severity(_dict(item)) == "review"
        ]
        if not review_items:
            return None
        review, review_box = _history_section(tr("可复核信息 {count} 项", count=len(review_items)), "historyReviewSection")
        for category, count in Counter(str(item.get("category") or "待复核项") for item in review_items).most_common():
            review_box.addWidget(_history_config_row(category, tr("{count} 项问题", count=count)))
        segment_items = [item for item in review_items if any(item.get(key) not in (None, "") for key in ("cue_id", "segment_id", "timestamp", "text"))]
        if segment_items and record.report_pages is not None:
            self.review_detail_button = QPushButton(tr("查看待检查分页"))
            self.review_detail_button.setObjectName("historySecondary")
            review_box.addWidget(self.review_detail_button, 0, Qt.AlignmentFlag.AlignLeft)

            def show_reviews():
                if not self._ensure_raw_view().isVisible():
                    self._toggle_inline_raw()
                index = self.report_array.findData("review_items")
                if index >= 0:
                    self.report_array.setCurrentIndex(index)

            self.review_detail_button.clicked.connect(show_reviews)
        elif segment_items:
            self.review_detail_button = QPushButton("展开分段详情")
            self.review_detail_button.setObjectName("historySecondary")
            review_box.addWidget(self.review_detail_button, 0, Qt.AlignmentFlag.AlignLeft)
            review_details = QLabel()
            review_details.setObjectName("historyMuted")
            review_details.setWordWrap(True)
            review_details.hide()
            review_box.addWidget(review_details)

            def toggle_review_details(_checked=False, items=segment_items, label=review_details):
                # Long evidence lists are only formatted when asked for.
                if not label.text():
                    label.setText("\n".join(
                        f"• {item.get('category') or '待复核项'} · "
                        f"{item.get('cue_id', item.get('segment_id', item.get('timestamp', '')))} · "
                        f"{item.get('text') or item.get('message') or item.get('detail') or ''}"
                        for item in items
                    ))
                label.setVisible(not label.isVisible())
                (bind_text(self.review_detail_button, '收起分段详情') if label.isVisible()
                 else bind_text(self.review_detail_button, '展开分段详情'))
            self.review_detail_button.clicked.connect(toggle_review_details)
        return review

    def _open_folder(self) -> None:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        folder = Path(self.record.path).parent
        if folder.is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def shutdown(self) -> None:
        self._cancel_report_io.set()
        if self.diagnosis_panel is not None:
            self.diagnosis_panel.shutdown()

    @property
    def raw_text(self) -> str:
        if self._raw_text is None:
            payload = self.record.payload
            if self.record.report_pages is not None:
                payload = {key: payload[key] for key in ("journal_version", "job_id", "status", "media", "settings")
                           if key in payload}
                payload["event_count"] = len(self.record.report_pages.arrays.get("events", ()))
            self._raw_text = json.dumps(redact_report_payload(payload), ensure_ascii=False, indent=2)
        return self._raw_text

    def _ensure_report_browser(self):
        pages = self.record.report_pages
        if pages is None or not any(pages.arrays.values()):
            return
        host = QFrame()
        layout = QVBoxLayout(host)
        controls = QHBoxLayout()
        self.report_array = QComboBox()
        for field, label in (("events", "事件"), ("review_items", "待检查")):
            if pages.arrays.get(field):
                self.report_array.addItem(tr(label), field)
        self.report_previous = QPushButton(tr("上一页"))
        self.report_next = QPushButton(tr("下一页"))
        self.report_counter = QLabel()
        self.report_previous.clicked.connect(lambda: self._load_report_page(self._report_page - 1))
        self.report_next.clicked.connect(lambda: self._load_report_page(self._report_page + 1))
        self.report_array.currentIndexChanged.connect(lambda: self._load_report_page(0))
        for widget in (self.report_array, self.report_previous, self.report_next, self.report_counter):
            controls.addWidget(widget)
        controls.addStretch()
        layout.addLayout(controls)
        search = QHBoxLayout()
        self.report_query = QLineEdit()
        self.report_query.setPlaceholderText(tr("搜索脱敏后的整个报告"))
        self.report_query.setMaxLength(256)
        self.report_search = QPushButton(tr("搜索"))
        self.report_search.clicked.connect(self._search_report)
        self.report_query.returnPressed.connect(self._search_report)
        self.report_reset = QPushButton(tr("返回分页"))
        self.report_reset.hide()
        self.report_reset.clicked.connect(lambda: self._load_report_page(self._report_page))
        for widget in (self.report_query, self.report_search, self.report_reset):
            search.addWidget(widget)
        layout.addLayout(search)
        view = QListView(host)
        view.setMinimumHeight(210)
        self.report_model = QStringListModel(view)
        view.setModel(self.report_model)
        view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        layout.addWidget(view)
        self._details_layout.addWidget(host)
        self.report_browser = host
        self._load_report_page(0)

    def _load_report_page(self, page):
        self.report_reset.hide()
        self.report_search.setEnabled(False)
        self.report_array.setEnabled(False)
        self.report_previous.setEnabled(False)
        self.report_next.setEnabled(False)
        pages = self.record.report_pages
        field = self.report_array.currentData()
        signal, cancel = self._page_loaded, self._cancel_report_io

        def work():
            error = ""
            rows = []
            try:
                for item in pages.read(field, page * 30, 30, cancel=cancel):
                    item = _dict(item)
                    keys = ("time", "event", "stage", "reason", "category", "cue_id", "text", "message")
                    fields = [str(item[key])[:180] for key in keys if isinstance(item.get(key), (str, int))]
                    rows.append(redact_report_payload(" · ".join(fields)))
            except (OSError, ValueError, RecursionError) as exc:
                error = str(exc)
            if not cancel.is_set():
                try:
                    signal.emit(page, field, rows, error)
                except RuntimeError:
                    pass

        threading.Thread(target=work, daemon=True, name="history-evidence-page").start()

    def _show_report_page(self, page, field, rows, error):
        if self._cancel_report_io.is_set() or field != self.report_array.currentData():
            return
        self._report_page = page
        self.report_model.setStringList(rows)
        self.report_search.setEnabled(True)
        total = len(self.record.report_pages.arrays[field])
        self.report_counter.setText(error or f"{page * 30 + 1}–{page * 30 + len(rows)} / {total}")
        self.report_array.setEnabled(True)
        self.report_previous.setEnabled(not error and page > 0)
        self.report_next.setEnabled(not error and (page + 1) * 30 < total)

    def _search_report(self):
        query = self.report_query.text().strip()
        if not query or not self.report_search.isEnabled():
            return
        for control in (self.report_array, self.report_previous, self.report_next,
                        self.report_search, self.report_reset):
            control.setEnabled(False)
        self.report_counter.setText(tr("正在搜索…"))
        pages, signal, cancel = self.record.report_pages, self._search_loaded, self._cancel_report_io

        def work():
            matches, error = [], ""
            try:
                matches = search_report(pages, query, redact_report_payload, _sensitive_key, cancel=cancel)
            except (OSError, ValueError, RecursionError) as exc:
                error = str(exc)
            if not cancel.is_set():
                try:
                    signal.emit(matches, error)
                except RuntimeError:
                    pass

        threading.Thread(target=work, daemon=True, name="history-report-search").start()

    def _show_report_search(self, matches, error):
        if self._cancel_report_io.is_set():
            return
        self.report_model.setStringList(matches)
        self.report_counter.setText(error or tr("显示 {count} 个搜索结果，最多 50 个", count=len(matches)))
        self.report_search.setEnabled(True)
        self.report_reset.setEnabled(True)
        self.report_reset.show()

    def _ensure_raw_view(self) -> QPlainTextEdit:
        view = vars(self).get("raw_view")
        if view is not None:
            return view
        view = QPlainTextEdit()
        view.setObjectName("historyRaw")
        view.setReadOnly(True)
        view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        view.setFont(QFont("Cascadia Mono", 10))
        view.setPlainText(self.raw_text[:INLINE_BYTES])
        view.setMinimumHeight(300)
        view.hide()
        if view.document().blockCount() <= _RAW_HIGHLIGHT_MAX_LINES:
            # QSyntaxHighlighter re-highlights the whole document at once.
            self._raw_highlighter = _JsonHighlighter(view.document())
        self._details_layout.addWidget(view)
        if self.window().property("_uiZoomApplied") is not None:
            from ..app.ui_zoom import apply_to
            apply_to(view)
        self.raw_view = view
        self._ensure_report_browser()
        return view

    def _toggle_raw(self):
        if callable(self.raw_handler):
            self.raw_handler(self.record)
            return
        self._toggle_inline_raw()

    def _toggle_inline_raw(self):
        view = self._ensure_raw_view()
        visible = view.isHidden()
        view.setVisible(visible)
        pages = self.record.report_pages
        self.copy_button.setVisible(visible and pages is None)
        self.save_button.setVisible(visible)
        size = pages.identity[0] if pages is not None else len(self.raw_text.encode("utf-8"))
        if pages is not None:
            bind_text(self.raw_note, 'JSON 有 {size} MB。这里显示预览与分页，另存可取得完整脱敏报告。',
                      size=f"{size / 1024 / 1024:.1f}")
        elif size >= LARGE_RAW_JSON_BYTES:
            bind_text(self.raw_note, 'JSON 有 {size} MB，粘贴到聊天或 AI 窗口可能让它卡住很久；要分享时请点“另存为…”保存成文件再附上。',
                      size=f"{size / 1024 / 1024:.1f}")
        self.raw_note.setVisible(visible and (pages is not None or size >= LARGE_RAW_JSON_BYTES))
        if hasattr(self, "report_browser"):
            self.report_browser.setVisible(visible)
        if hasattr(self, 'raw_button'):
            bind_text(self.raw_button, '收起 JSON' if visible else '原始 JSON')
        if visible:
            QTimer.singleShot(0, lambda: self._reveal(view))

    def _reveal(self, view) -> None:
        from shiboken6 import isValid
        parent = self.parentWidget()
        while parent is not None and not isinstance(parent, QScrollArea):
            parent = parent.parentWidget()
        if parent is not None and isValid(view) and view.isVisible():
            parent.ensureWidgetVisible(view, 0, 0)

    def _copy_raw(self):
        from PySide6.QtWidgets import QApplication
        QApplication.clipboard().setText(self.raw_text)

    def _save_raw(self):
        from PySide6.QtCore import QStandardPaths
        from PySide6.QtWidgets import QFileDialog
        folder = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation) or str(Path.home())
        stem = re.sub(r'[\\/:*?"<>|]+', "_", Path(str(self.record.media_name or "recognition")).stem)[:80] or "recognition"
        path, _filter = QFileDialog.getSaveFileName(self, tr("另存为…"), str(Path(folder) / f"{stem}.json"), "JSON (*.json)")
        if not path:
            return
        pages = self.record.report_pages
        if pages is not None:
            self.save_button.setEnabled(False)
            bind_text(self.raw_note, "正在保存…")
            self.raw_note.show()
            signal, cancel = self._raw_saved, self._cancel_report_io

            def work():
                error = ""
                try:
                    save_redacted_report(pages.path, path, redact_report_payload, _sensitive_key,
                                         cancel=cancel, identity=pages.identity)
                except (OSError, ValueError, RecursionError) as exc:
                    error = str(exc)
                if not cancel.is_set():
                    try:
                        signal.emit(error)
                    except RuntimeError:
                        pass

            threading.Thread(target=work, daemon=True, name="history-report-save").start()
            return
        try:
            if Path(path).resolve() == Path(self.record.path).resolve():
                raise ValueError("请选择不同于原报告的文件")
            from ..storage.atomic_files import write_text_atomic
            write_text_atomic(Path(path), self.raw_text)
        except (OSError, ValueError) as exc:
            self._finish_raw_save(str(exc))
        else:
            self._finish_raw_save("")

    def _finish_raw_save(self, error):
        self.save_button.setEnabled(True)
        if error:
            bind_text(self.raw_note, '保存失败：{error}', error=error)
        else:
            bind_text(self.raw_note, '已保存')
        if self.save_button.isVisible():
            self.raw_note.show()


class RecognitionHistoryPage(QWidget):
    recognition_requested = Signal()
    workshop_requested = Signal()
    terms_requested = Signal()
    result_requested = Signal(object)
    diagnose_requested = Signal(object)
    resume_requested = Signal(object)
    partial_requested = Signal(object)
    online_requested = Signal()
    # (generation, payload) from the background report reader.
    _parsed = Signal(int, object)
    _repaired = Signal(object)
    # (request id, parsed record or None, error) from the detail reader.
    _detail_loaded = Signal(int, object, object)

    PAGE_SIZE = 20

    def __init__(self, report_root: Path, parent=None, *, extra_roots: tuple[Path, ...] | list[Path] = (),
                 index_path: Path | None = None, async_scan=False):
        super().__init__(parent)
        self._async_scan = async_scan
        self.report_root = Path(report_root)
        self.extra_roots = [Path(root) for root in extra_roots if Path(root) != self.report_root]
        self.records: list[RecognitionSummary] = []
        self._display: list[RecognitionSummary] = []
        self._cards: list[HistoryCard] = []
        self._cards_by_path: dict[Path, HistoryCard] = {}
        self._card_rows: dict[HistoryCard, QWidget] = {}
        self._index = RecognitionHistoryIndex(default_history_index_path() if index_path is None else index_path)
        # Older audits clear this mapping to force a re-read of every report.
        self._record_cache = self._index.entries
        self._listing: list[tuple[Path, int, int]] = []
        self._list_errors: list[str] = []
        self._errors: list[str] = []
        self._rendered_language = ""
        self._says_reading = False          # the empty page shows 「正在读取」
        self._generation = 0
        self._jobs: set[object] = set()
        self._inflight: set[tuple[str, int, int]] = set()
        self._transient: dict[str, str] = {}
        self._job_counter = 0
        self._more_scheduled = False
        self._render_pending = False
        self._card_timer = QTimer(self)
        self._card_timer.setSingleShot(True)
        self._card_timer.setInterval(8)
        self._card_timer.timeout.connect(self._paint_filtered_cards)
        self._shown_once = False
        self._initial_page_size = 4 if async_scan else self.PAGE_SIZE
        self._built_limit = self._initial_page_size
        self._notice = ""
        self._repairing = False
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(400)
        self._save_timer.timeout.connect(self._save_index)
        self._parsed.connect(self._on_parsed)
        self._repaired.connect(self._on_repaired)
        # Open detail dialogs waiting for their report, by request id. The
        # worker thread only ever sees the page signal, the id and the path;
        # it never holds the dialog or any of its children.
        self._detail_requests: dict[int, object] = {}
        self._detail_request_counter = 0
        self._detail_loaded.connect(self._on_detail_loaded)
        self._view = "media"
        self._groups: dict[str, HistoryGroup] = {}
        self.setObjectName("historyRoot")
        from ..app.ui_zoom import set_sheet
        set_sheet(self, build_history_page_qss())
        self._build()
        if async_scan:
            self._seed_from_index()
        self.refresh()
        if async_scan:
            self._render()          # the seeded records, or 「正在读取」 while the first scan runs
        self._live_timer = QTimer(self)
        self._live_timer.setInterval(2000)
        self._live_timer.timeout.connect(lambda: self.refresh() if self.isVisible() and not self.background_busy() else None)
        if self.isVisible():self._live_timer.start()

    def restore_active_navigation(self):
        self.nav.set_active("history")
        self.show_list()

    def refresh_theme_palette(self) -> None:
        from ..app.ui_zoom import set_sheet
        set_sheet(self, build_history_page_qss())
        panel = self.__dict__.get('bundle_panel')
        if panel is not None:
            panel.refresh_theme_palette()
        if self.json_page is not None:
            self.json_page.refresh_theme()

    # ------------------------------------------------------------- raw JSON page
    def show_list(self) -> None:
        self._cancel_json_load()
        if self.json_page is not None:
            self.json_page.clear_paged_view()
        if self.main_stack.currentWidget() is self.list_view:
            return
        from ..design.transitions import content_change
        with content_change(self.main_stack):
            self.main_stack.setCurrentWidget(self.list_view)

    def _ensure_json_page(self):
        if self.json_page is None:
            from .history_json_page import HistoryJsonPage
            page = HistoryJsonPage()
            page.back_requested.connect(self.show_list)
            self.main_stack.addWidget(page)
            if self.property("_uiZoomApplied") is not None:
                from ..app.ui_zoom import apply_to
                apply_to(page)
            self.json_page = page
        return self.json_page

    def _cancel_json_load(self):
        pending = getattr(self, '_json_request', None)
        if pending is not None:
            request, cancel = pending
            cancel.set()
            self._detail_requests.pop(request, None)
            self._json_request = None

    def show_raw_json(self, record) -> None:
        """Open a dedicated view using the same bounded reader as the details dialog."""
        self._cancel_json_load()
        page = self._ensure_json_page()
        page.show_loading(record)
        if self.main_stack.currentWidget() is not page:
            from ..design.transitions import content_change
            with content_change(self.main_stack):
                self.main_stack.setCurrentWidget(page)

        def install(full, error):
            self._json_request = None
            if full is None:
                page.show_loading(record, tr("无法读取这份报告：{error}", error=error or ""))
            else:
                page.show_record(full)

        if isinstance(record, RecognitionRecord):
            install(record, None)
        else:
            path = Path(record.path)
            parts = (path, None, current_language(), False)
            try:
                small = path.stat().st_size <= INLINE_BYTES and path.name != 'task.json'
            except OSError:
                small = True
            if small:
                install(*_history_detail_request(parts))
            else:
                self._detail_request_counter += 1
                request = self._detail_request_counter
                cancel = threading.Event()
                self._json_request = (request, cancel)
                self._detail_requests[request] = install
                signal = self._detail_loaded

                def work():
                    full, error = _load_history_detail_async(parts, cancel)
                    if not cancel.is_set():
                        try:
                            signal.emit(request, full, error)
                        except RuntimeError:
                            pass

                threading.Thread(target=work, daemon=True, name='history-json-reader').start()
        page.setFocus()

    def background_busy(self) -> bool:
        """True while reports are being read or the index written."""
        return bool(self._jobs) or self._save_timer.isActive()

    def page_settled(self) -> bool:
        """Its reports are read (the main window shows a page only then:
        ``design.transitions.PageHold``); writing the index afterwards changes nothing on screen."""
        return not self._jobs

    def read_ahead(self) -> None:
        """Look for new and changed reports now, before the page is shown. 2026-12-23 (user: the history
        opens with old content and fills in after the animation): the look began when the motion was over."""
        if self._async_scan and self._shown_once:
            self._check_on_entry()

    def _roots(self) -> list[Path]:
        from .task_journal import task_root
        roots = [task_root(), Path(self.report_root)]
        for extra in self.extra_roots:
            if Path(extra) not in roots:
                roots.append(Path(extra))
        return roots

    def _build(self):
        from ..design.ui_navigation import WorkspaceSidebar

        language = current_language()
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(12)
        sidebar = WorkspaceSidebar("history", object_name="historySidebar")
        nav = sidebar.navigation
        nav.recognition_requested.connect(self.recognition_requested)
        nav.workshop_requested.connect(self.workshop_requested)
        nav.terms_requested.connect(self.terms_requested)
        self.nav = nav
        self.sidebar = sidebar
        side = sidebar.body
        # 2026-11-23 (user): the same sidebar as the workshop and the term library (the current
        # bundle and the model health, ``bundle_summary``); the records' summary sits by the title.
        from ..local_models.bundle_summary import BundleSummaryPanel
        self.bundle_panel = BundleSummaryPanel()
        side.addWidget(self.bundle_panel, 1)
        self.summary = QLabel()
        self.summary.setObjectName("historyMuted")
        outer.addWidget(sidebar)

        # 2026-11-11 (records design C): no outer box around the list; the
        # page sits on the window background like every other page.
        content = QFrame()
        content.setObjectName("historyContent")
        body = QVBoxLayout(content)
        body.setContentsMargins(8, 10, 8, 12)
        body.setSpacing(12)
        header = QHBoxLayout()
        header.setSpacing(10)
        title = QLabel(translate("识别记录", language))
        title.setObjectName("historyTitle")
        style_workspace_page_title(title)
        header.addWidget(title)
        self.view_switch = QFrame()
        self.view_switch.setObjectName("historyViewSwitch")
        switch = QHBoxLayout(self.view_switch)
        switch.setContentsMargins(3, 3, 3, 3)
        switch.setSpacing(2)
        self.view_buttons = {}
        for key, text in (("media", "按素材"), ("time", "按时间")):
            button = QPushButton()
            bind_text(button, text)
            button.setObjectName("historyViewButton")
            button.setCheckable(True)
            button.setChecked(key == self._view)
            button.clicked.connect(lambda _checked=False, key=key: self._set_view(key))
            switch.addWidget(button)
            self.view_buttons[key] = button
        header.addWidget(self.view_switch, 0, Qt.AlignmentFlag.AlignVCenter)
        header.addWidget(self.summary, 0, Qt.AlignmentFlag.AlignVCenter)
        header.addStretch(1)
        self.summary.setWordWrap(True)
        title_row = header
        header = QHBoxLayout()
        header.setSpacing(10)
        self.search = QLineEdit()
        self.search.setObjectName("historySearch")
        bind_text(self.search, translate('搜索素材、模型、AI 或状态', language), property='placeholderText')
        self.search.setClearButtonEnabled(True)
        # 2026-11-26: the wider interface face (then 猫啃什锦黑) overflowed this row
        # at 1440 px; a narrower search box and an icon-only repair button fit it.
        self.search.setMinimumWidth(150)
        self.search.setMaximumWidth(340)
        self.search.textChanged.connect(self._search_changed)
        header.addWidget(self.search, 1)
        online = QPushButton()
        online.setObjectName("historyOnlineDownloads")
        bind_text(online, "在线下载记录")
        online.clicked.connect(self.online_requested)
        header.addWidget(online)
        self.repair_button = QPushButton()
        self.repair_button.setObjectName("historyToolButton")
        bind_text(self.repair_button, translate("修复索引", language), property='accessibleName')
        install_themed_icon(self.repair_button, "fa5s.database", "secondary")
        bind_text(self.repair_button, translate('从旧安装目录等已知位置找回历史识别报告（复制到稳定目录，不改动原始文件）', language), property='toolTip')
        self.repair_button.clicked.connect(self._repair_records)
        header.addWidget(self.repair_button)
        refresh = QPushButton()
        refresh.setObjectName("historyToolButton")
        install_themed_icon(refresh, "fa5s.sync-alt", "secondary")
        bind_text(refresh, translate("刷新记录", language), property='toolTip')
        bind_text(refresh, translate("刷新记录", language), property='accessibleName')
        refresh.clicked.connect(self.refresh)
        header.addWidget(refresh)
        actions = header
        header = QHBoxLayout()
        header.setSpacing(10)
        header.addLayout(title_row)
        header.addLayout(actions)
        self._history_rows = (content, header, title_row, actions)
        content.installEventFilter(self)
        body.addLayout(header)
        from ..app.progress_widgets import ActiveRecognitionEntry
        self.active_recognition_entry = ActiveRecognitionEntry(content)
        body.addWidget(self.active_recognition_entry)
        scroll = QScrollArea()
        scroll.setObjectName("historyScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll = scroll
        host = QWidget()
        host.setObjectName("historyListHost")
        self.cards_layout = QVBoxLayout(host)
        self.cards_layout.setContentsMargins(0, 0, 4, 0)
        self.cards_layout.setSpacing(12)
        self.empty = QFrame()
        self.empty.setObjectName("historyEmpty")
        self.empty.setMinimumHeight(220)
        empty_layout = QVBoxLayout(self.empty)
        empty_layout.setContentsMargins(24, 28, 24, 28)
        empty_layout.addStretch(1)
        self.empty_title = QLabel(translate("还没有识别记录", language))
        self.empty_title.setObjectName("historyItemTitle")
        self.empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(self.empty_title)
        self.empty_note = QLabel(
            translate("完成第一条字幕任务后，任务状态、模型组合和审核结果会出现在这里。", language)
        )
        self.empty_note.setObjectName("historyMuted")
        self.empty_note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_note.setWordWrap(True)
        empty_layout.addWidget(self.empty_note)
        self.empty_start = QPushButton(translate("开始识别", language))
        self.empty_start.setObjectName("historyPrimary")
        install_themed_icon(self.empty_start, "fa5s.play", "on_accent")
        self.empty_start.clicked.connect(self.recognition_requested)
        empty_layout.addWidget(self.empty_start, 0, Qt.AlignmentFlag.AlignHCenter)
        empty_layout.addStretch(1)
        self.cards_layout.addWidget(self.empty)
        # Rows are built a page at a time as the list scrolls; search and the
        # record count always cover every record (data-level filter).
        self.single_hint = QLabel()
        self.single_hint.setObjectName("historySingleHint")
        self.single_hint.setWordWrap(True)
        bind_text(self.single_hint, "✓  没有其它素材的记录。完成的任务也会显示在这里，并可以直接打开字幕。")
        self.single_hint.hide()
        self.cards_layout.addWidget(self.single_hint)
        self.more_button = QPushButton()
        self.more_button.setObjectName("historySecondary")
        self.more_button.clicked.connect(self._show_more)
        self.more_button.hide()
        self.cards_layout.addWidget(self.more_button, 0, Qt.AlignmentFlag.AlignHCenter)
        self.cards_layout.addStretch(1)
        scroll.setWidget(host)
        scroll.verticalScrollBar().valueChanged.connect(self._maybe_show_more)
        scroll.verticalScrollBar().rangeChanged.connect(lambda _low, _high: self._maybe_show_more())
        body.addWidget(scroll, 1)
        # 2026-11-22: the list (with its overview) and a report's raw JSON page share the area
        # right of the sidebar; the JSON page is built on its first use.
        self.main_stack = QStackedWidget()
        self.main_stack.setObjectName("historyMainStack")
        self.list_view = QWidget()
        self.list_view.setObjectName("historyListView")
        list_row = QHBoxLayout(self.list_view)
        list_row.setContentsMargins(0, 0, 0, 0)
        list_row.setSpacing(outer.spacing())
        list_row.addWidget(content, 1)
        self.overview = HistoryOverview()
        self.overview.analyse_requested.connect(self._analyse_latest_failure)
        list_row.addWidget(self.overview)
        self.main_stack.addWidget(self.list_view)
        self.json_page = None
        outer.addWidget(self.main_stack, 1)

    # ------------------------------------------------------------- loading
    def refresh(self):
        """Re-read the report folders (explicit refresh, language change, task end).

        Only reports whose path / mtime / size changed are parsed: small ones
        at once within a short budget, the rest in a background thread.
        """
        if self._async_scan:
            if any(job[0] == 'entry' for job in self._jobs):
                self._generation += 1  # a later change owns the next listing
            self._check_on_entry()
        else:
            self._reload(inline_budget=_INLINE_PARSE_BUDGET_S)

    def _reload(self, *, inline_budget: float = 0.0, force: bool = False) -> None:
        self._index.load()
        self._generation += 1
        generation = self._generation
        listing, list_errors = list_report_files(self._roots())
        self._listing, self._list_errors = listing, list_errors
        pending: list[tuple[Path, int, int]] = []
        deadline = time.perf_counter() + max(0.0, inline_budget)
        for path, mtime_ns, size in listing:
            if not force and self._index.lookup(path, mtime_ns, size) is not None:
                continue
            if (str(path), mtime_ns, size) in self._inflight:
                continue
            if not force and size <= _INLINE_PARSE_BYTES and time.perf_counter() < deadline:
                self._store(parse_listed_report(path, mtime_ns, size))
            else:
                pending.append((path, mtime_ns, size))
        if pending:
            self._start_parse(generation, pending)
        elif self._index.dirty:
            self._save_timer.start()
        self._render()

    def _store(self, row) -> None:
        path, mtime_ns, size, summary, error, cacheable = row
        if cacheable:
            self._index.put(path, mtime_ns, size, summary, error)
            self._transient.pop(str(path), None)
        else:
            # A locked or vanished file is reported but never cached; the
            # next refresh reads it again.
            self._transient[str(path)] = error

    def _new_job(self, kind: str):
        self._job_counter += 1
        job = (kind, self._job_counter)
        self._jobs.add(job)
        return job

    def _start_parse(self, generation: int, pending) -> None:
        job = self._new_job("parse")
        for path, mtime_ns, size in pending:
            self._inflight.add((str(path), mtime_ns, size))
        signal = self._parsed

        def work():
            rows, last = [], time.perf_counter()
            try:
                for path, mtime_ns, size in pending:
                    rows.append(parse_listed_report(path, mtime_ns, size))
                    if time.perf_counter() - last > 0.25:
                        signal.emit(generation, {"job": job, "rows": rows, "final": False})
                        rows, last = [], time.perf_counter()
            finally:
                try:
                    signal.emit(generation, {"job": job, "rows": rows, "final": True,
                                             "pending": [(str(p), m, s) for p, m, s in pending]})
                except RuntimeError:
                    pass  # the page was closed meanwhile

        threading.Thread(target=work, daemon=True, name="history-report-reader").start()

    def _first_scan_running(self) -> bool:
        return self._async_scan and not self._index._loaded and any(job[0] == "entry" for job in self._jobs)

    def _seed_from_index(self) -> None:
        """Seed from memory only; the entry worker reads and validates the persisted summaries."""
        self._index.seed()
        self._listing = [(Path(key), row[0], row[1]) for key, row in self._index.entries.items()]

    def _check_on_entry(self) -> None:
        """Entering the page: stat the report folders off the GUI thread and
        read only new or changed reports (a finished, failed or cancelled task
        shows up without a full rescan)."""
        if any(job[0] == "entry" for job in self._jobs):
            return
        generation = self._generation
        job = self._new_job("entry")
        def completed_entries(entries):
            return {key: (row[0], row[1]) for key, row in entries.items()
                    if row[2] is None or row[2].status not in {"running", "queued"}}

        known = completed_entries(self._index.entries)
        inflight = set(self._inflight)
        roots = self._roots()
        signal = self._parsed
        initial = not self._index._loaded
        index_path = self._index.path

        def work():
            listing, errors, rows = [], [], []
            first_sent = False
            initial_entries = None
            try:
                if initial:
                    index = RecognitionHistoryIndex(index_path)
                    index.load()
                    initial_entries = index.entries
                    known.update(completed_entries(index.entries))
                    if initial_entries:
                        signal.emit(generation, {'job': job, 'rows': [], 'final': False,
                            'listing': [(Path(key), row[0], row[1]) for key, row in initial_entries.items()],
                            'list_errors': [], 'initial_entries': initial_entries})
                        initial_entries = None
                listing, errors = list_report_files(roots)
                # Newest filesystem summaries first; the visible list keeps
                # its existing completed-time sort as each batch arrives.
                for path, mtime_ns, size in sorted(listing, key=lambda item: item[1], reverse=True):
                    key = str(path)
                    if known.get(key) == (mtime_ns, size) or (key, mtime_ns, size) in inflight:
                        continue
                    rows.append(parse_listed_report(path, mtime_ns, size))
                    # One large report can take longer than the entire first
                    # paint budget. Publish the first result before scanning on.
                    if self._async_scan and (len(rows) >= 16 or (not first_sent and rows[-1][3] is not None)):
                        signal.emit(generation, {'job': job, 'rows': rows, 'final': False,
                            'listing': listing, 'list_errors': errors, 'initial_entries': initial_entries})
                        batch, rows, initial_entries = rows, [], None
                        first_sent = first_sent or any(row[3] is not None for row in batch)
            finally:
                try:
                    signal.emit(generation, {"job": job, "rows": rows, "final": True,
                                             "listing": listing, "list_errors": errors,
                                             "initial_entries": initial_entries})
                except RuntimeError:
                    pass

        threading.Thread(target=work, daemon=True, name="history-entry-check").start()

    def _on_parsed(self, generation: int, payload) -> None:
        if self._async_scan and generation != self._generation and not payload.get('save'):
            if payload.get('final'):
                self._jobs.discard(payload.get('job'))
                for key in payload.get('pending', ()): self._inflight.discard(tuple(key))
                QTimer.singleShot(0, self, self._check_on_entry)
            return
        initial_entries = payload.get('initial_entries')
        if initial_entries is not None:
            self._index.entries.update(initial_entries)
            self._index._loaded = True
        for row in payload.get("rows", ()):
            self._store(row)
        if payload.get("final"):
            self._jobs.discard(payload.get("job"))
            for key in payload.get("pending", ()):
                self._inflight.discard(tuple(key))
            if payload.get("save"):
                return
            if self._index.dirty:
                self._save_timer.start()
        if "listing" in payload:
            if generation != self._generation:
                return  # a newer reload owns the listing; its rows were kept
            if payload["listing"] == self._listing and payload["list_errors"] == self._list_errors \
                    and not payload.get("rows") and (self._listing or not payload.get("final")):
                return
            self._listing, self._list_errors = payload["listing"], payload["list_errors"]
        elif not payload.get("rows") and not payload.get("final"):
            return
        if self._shown_once and self._async_scan and self.isVisible():
            from ..design.transitions import is_held
            if is_held(self):
                self._render()          # still behind the old page: it arrives with its new content
                return
            if not self._render_pending:
                self._render_pending = True
                self._after_entry_motion(self._render_if_pending)
            return
        if self._shown_once and not self.isVisible():
            # The user left the page: keep the data, build cards when shown.
            self._render_pending = True
            return
        self._render()

    def _save_index(self) -> None:
        if self._jobs:
            self._save_timer.start()
            return
        if not self._index.dirty or self._index.path is None:
            return
        self._index.dirty = False
        payload = self._index.payload({str(path) for path, _mtime, _size in self._listing})
        target = self._index.path
        job = self._new_job("save")
        signal = self._parsed

        def work():
            try:
                RecognitionHistoryIndex.write(target, payload)
            except OSError:
                pass  # a cache: the next change writes it again
            finally:
                try:
                    signal.emit(-1, {"job": job, "rows": [], "final": True, "save": True})
                except RuntimeError:
                    pass

        threading.Thread(target=work, daemon=True, name="history-index-writer").start()

    # ------------------------------------------------------------- display
    def _after_entry_motion(self, callback):
        def dispatch():
            if self.isVisible():
                after = getattr(self.window(), '_after_page_motion', None)
                if after is None:
                    callback()
                else:
                    after(self, callback)
        QTimer.singleShot(0, self, dispatch)

    def _render_if_pending(self):
        if self._render_pending:
            self._render()

    def hideEvent(self,event):
        if hasattr(self,'_live_timer'):self._live_timer.stop()
        super().hideEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        if hasattr(self,'_live_timer'):self._live_timer.start()
        if self._shown_once:
            self._after_entry_motion(self._check_on_entry)
        self._shown_once = True
        if self._render_pending:
            self._after_entry_motion(self._render_if_pending)

    def _render(self) -> None:
        self._render_pending = False
        records, errors = assemble_summaries(self._listing, self._index)
        listed = {str(path) for path, _mtime, _size in self._listing}
        errors = [*self._list_errors, *errors,
                  *(error for key, error in self._transient.items() if key in listed)]
        language = current_language()
        if (
            records == self.records
            and errors == self._errors
            and language == self._rendered_language
            and self._says_reading == (not records and self._first_scan_running())
        ):
            self._refresh_overview()
            return
        present = {record.path: record for record in records}
        for path, card in list(self._cards_by_path.items()):
            if present.get(path) != card.record or language != self._rendered_language:
                self._detach_card(card)
        self.records = records
        self._errors = errors
        self._rendered_language = language
        self._update_summary()
        self._apply_filter()

    def _update_summary(self) -> None:
        language = current_language()
        loading = sum(1 for _key in self._inflight)
        errors = self._errors
        if language == "en":
            summary = (
                f"{len(self.records)} task records\n"
                f"{sum(record.has_anomaly for record in self.records)} with warnings or anomalies"
            )
            if errors:
                summary += f"\n{len(errors)} unreadable files"
        else:
            summary = (
                f"{len(self.records)} " + ui_literal("条任务记录", language) + "\n"
                f"{sum(record.has_anomaly for record in self.records)} " + ui_literal("条含警告或异常", language)
            ) + (f"\n{len(errors)} " + ui_literal("个文件无法读取", language) if errors else "")
        if loading:
            summary += "\n" + tr("正在读取 {count} 份报告…", count=loading)
        if self._notice:
            summary += "\n" + self._notice
        self.summary.setText(summary)
        # Each unreadable file is named; the page itself stays usable.
        self.summary.setToolTip("\n".join(errors[:12]) + ("\n…" if len(errors) > 12 else ""))

    def _detach_card(self, card: HistoryCard) -> None:
        self._card_rows.pop(card, None)
        self._cards_by_path.pop(card.record.path, None)
        parent = card.parentWidget()
        if parent is not None and parent.layout() is not None:
            parent.layout().removeWidget(card)
        card.hide()
        card.setParent(None)
        card.deleteLater()

    def _make_card(self, record) -> HistoryCard:
        card = HistoryCard(record)
        card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        card.requested.connect(self._show_detail)
        card.raw_requested.connect(self.show_raw_json)
        self._card_rows[card] = card
        self._cards_by_path[record.path] = card
        if self.property("_uiZoomApplied") is not None:
            # The page was scaled before this row existed.
            from ..app.ui_zoom import apply_to
            apply_to(card)
        return card

    def _group(self, key: str) -> "HistoryGroup":
        group = self._groups.get(key)
        if group is None:
            group = HistoryGroup(key)
            group.details_requested.connect(self._show_detail)
            group.retry_requested.connect(lambda record: self._emit_full(record, self.resume_requested))
            group.result_requested.connect(lambda record: self._emit_full(record, self.result_requested))
            self._groups[key] = group
            if self.property("_uiZoomApplied") is not None:
                from ..app.ui_zoom import apply_to
                apply_to(group)
        return group

    def eventFilter(self, watched, event):
        parts = getattr(self, "_history_rows", None)
        if (parts and watched is parts[0]
                and event.type() in (QEvent.Type.Resize, QEvent.Type.LayoutRequest, QEvent.Type.Show)):
            content, header, labels, actions = parts
            # Both rows fit independently on a portrait display. Keep the
            # one-line header whenever the current font and labels allow it.
            hint = self.search.fontMetrics().horizontalAdvance(self.search.placeholderText())
            width = min(self.search.maximumWidth(), max(150, hint + 28))
            if self.search.minimumWidth() != width:
                self.search.setMinimumWidth(width)
            margins = content.layout().contentsMargins()
            available = content.width() - margins.left() - margins.right()
            needed = labels.sizeHint().width() + header.spacing() + actions.minimumSize().width()
            direction = (QHBoxLayout.Direction.TopToBottom if available < needed
                         else QHBoxLayout.Direction.LeftToRight)
            if header.direction() != direction:
                header.setDirection(direction)
        return super().eventFilter(watched, event)

    def _set_view(self, view: str) -> None:
        if view not in {"media", "time"}:
            return
        for key, button in self.view_buttons.items():
            button.setChecked(key == view)
        if view == self._view:
            return
        self._view = view
        self._apply_filter()

    @staticmethod
    def _haystack(record) -> str:
        return " ".join(
            (
                record.media_name,
                record.primary_model,
                record.timeline_model,
                record.review_model,
                record.ai_model,
                record.status_label,
                *record.problems,
            )
        ).casefold()

    def _search_changed(self, _text=""):
        self._built_limit = self._initial_page_size
        self._apply_filter()

    def _apply_filter(self, _text=""):
        query = self.search.text().strip().casefold()
        self._display = [record for record in self.records if query in self._haystack(record)] if query else self.records
        self._paint_filtered_cards()

    def _paint_filtered_cards(self):
        self._card_timer.stop()
        query = self.search.text().strip()
        display = self._display
        wanted = display[:self._built_limit]
        by_media = self._view == "media"
        # 按素材: one group per media file, attempts newest first. 按时间: a
        # single headerless group in time order.
        ordered: dict[str, list] = {}
        for record in wanted:
            ordered.setdefault(_group_key(record) if by_media else "\0time", []).append(record)
        cards: list[HistoryCard] = []
        created = False
        for index, (key, records) in enumerate(ordered.items()):
            group = self._group(key)
            group.set_header_visible(by_media)
            group.update_records(records)
            if self.cards_layout.indexOf(group) != index:
                self.cards_layout.insertWidget(index, group)
            visible_position = 0
            for position, record in enumerate(records):
                card = self._cards_by_path.get(record.path)
                if card is not None and card.record != record:
                    self._detach_card(card)
                    card = None
                if card is None:
                    if self._async_scan and created:
                        if not self._card_timer.isActive():
                            self._card_timer.start()
                        continue
                    card = self._make_card(record)
                    created = True
                if group.rows.indexOf(card) != visible_position:
                    group.rows.insertWidget(visible_position, card)
                visible_position += 1
                card.set_attempt(len(records) - position if by_media and len(records) > 1 else None,
                                 show_media=not by_media)
                if card.isHidden():
                    card.show()
                cards.append(card)
            if group.isHidden():
                group.show()
        for key, group in list(self._groups.items()):
            if key not in ordered:
                if group.rows.count() == 0 or len(self._groups) > 64:
                    self.cards_layout.removeWidget(group)
                    group.hide()
                    group.setParent(None)
                    group.deleteLater()
                    self._groups.pop(key, None)
                elif not group.isHidden():
                    group.hide()
        wanted_paths = {record.path for record in wanted}
        for path, card in list(self._cards_by_path.items()):
            if path not in wanted_paths and not card.isHidden():
                card.hide()
        self._cards = cards
        remaining = len(display) - len(wanted)
        if remaining > 0:
            self.more_button.setText(tr("显示更多（还有 {count} 条）", count=remaining))
            self.more_button.show()
        else:
            self.more_button.hide()
        self._says_reading = not self.records and self._first_scan_running()
        if not display and self.records:
            bind_text(self.empty_title, translate('没有符合搜索条件的记录', current_language()))
            bind_text(self.empty_note, translate('换个关键词，或清空搜索查看全部任务记录。', current_language()))
            self.empty_start.hide()
        elif not display and self._first_scan_running():
            # 2026-11-22: the first scan has not answered yet. 「还没有识别记录」 here was wrong
            # (and was what the page switch drew before the records popped in).
            bind_text(self.empty_title, translate('正在读取识别记录…', current_language()))
            self.empty_note.setText("")
            self.empty_start.hide()
        else:
            bind_text(self.empty_title, translate('还没有识别记录', current_language()))
            bind_text(self.empty_note, translate('完成第一条字幕任务后，任务状态、模型组合和审核结果会出现在这里。', current_language()))
            self.empty_start.show()
        self.empty.setVisible(not display)
        hint = by_media and len(ordered) == 1 and not query and remaining <= 0
        if self.single_hint.isHidden() == hint:
            self.single_hint.setVisible(hint)
        if hint and self.cards_layout.indexOf(self.single_hint) != len(ordered):
            self.cards_layout.insertWidget(len(ordered), self.single_hint)
        self._refresh_overview()

    def _refresh_overview(self):
        service = self._ai_service()
        signature = (id(self.records), current_language(), service)
        if signature != getattr(self, '_overview_signature', None):
            self.overview.update_records(self.records, service)
            self._overview_signature = signature

    def _settings(self) -> dict | None:
        window = self.window()
        legacy = getattr(window, "legacy", None)
        settings = getattr(legacy, "RUNTIME_SETTINGS", None)
        return settings if isinstance(settings, dict) else None

    def _ai_service(self) -> str:
        settings = self._settings()
        if settings is None:
            return ""
        try:
            from ..providers.llm_config import effective_ai_identity, text_ai_key_missing
            if text_ai_key_missing(settings, "polish"):
                return ""
            identity = effective_ai_identity(settings, "polish")
            return short_service_name(str(identity.get("label") or identity.get("service")
                                          or identity.get("provider") or identity.get("model") or ""))
        except Exception:
            return ""

    def _full_record(self, record):
        if isinstance(record, RecognitionRecord):
            return record
        try:
            return parse_recognition_report(Path(record.path))
        except (OSError, UnicodeError, ValueError, TypeError, KeyError):
            return None

    def _emit_full(self, record, signal) -> None:
        if isinstance(record, RecognitionRecord) or not self._async_scan:
            full = self._full_record(record)
            if full is not None:
                signal.emit(full)
            return
        if getattr(self, "_record_action_inflight", False):
            return
        self._record_action_inflight = True
        self._detail_request_counter += 1
        request = self._detail_request_counter
        path, reply = Path(record.path), self._detail_loaded

        def install(full, error):
            self._record_action_inflight = False
            if not self.isVisible():
                return
            if full is not None:
                signal.emit(full)
            elif error:
                self._notice = tr("无法读取这份报告：{error}", error=error)
                self._render()

        self._detail_requests[request] = install

        def work():
            full, error = _load_history_detail_async((path, None, "", False), threading.Event())
            try:
                reply.emit(request, full, error)
            except RuntimeError:
                pass

        threading.Thread(target=work, daemon=True, name="history-result-reader").start()

    def _analyse_latest_failure(self) -> None:
        latest = next((record for record in self.records if record.status in _FAILED_LIKE), None)
        if latest is not None:
            self._show_detail(latest, analyse=True)

    def _show_more(self) -> None:
        self._more_scheduled = False
        if len(self._display) <= self._built_limit:
            return
        self._built_limit += 8 if self._async_scan else self.PAGE_SIZE
        self._apply_filter()

    def _maybe_show_more(self, _value=None) -> None:
        if len(self._display) <= self._built_limit or not self.isVisible():
            return
        bar = self.scroll.verticalScrollBar()
        if self._async_scan and bar.value() == 0:
            return  # a first-page range change is not a user scroll request
        if bar.maximum() - bar.value() <= self.scroll.viewport().height() and not self._more_scheduled:
            self._more_scheduled = True
            QTimer.singleShot(0, self._show_more)

    # ------------------------------------------------------------- repair
    def _repair_records(self):
        if self._repairing:
            return
        language = current_language()
        self._repairing = True
        self.repair_button.setEnabled(False)
        bind_text(self.repair_button, translate('正在扫描…', language))
        from . import reporting

        target = self.report_root
        extra = [
            *self.extra_roots,
            *(
                reporting.REPORT_ROOT,
                *(reporting.LEGACY_REPORT_ROOTS or ()),
            ),
        ]
        job = self._new_job("repair")
        signal = self._repaired

        def work():
            try:
                result = repair_recognition_history(target, extra_roots=extra)
            except Exception as exc:  # noqa: BLE001 - shown to the user, never fatal
                result = {"found": 0, "imported": 0, "duplicates": 0, "failed": 1, "failed_files": [str(exc)]}
            result["job"] = job
            try:
                signal.emit(result)
            except RuntimeError:
                pass

        threading.Thread(target=work, daemon=True, name="history-repair").start()

    def _on_repaired(self, result) -> None:
        self._jobs.discard(result.pop("job", None))
        self._repairing = False
        language = current_language()
        self.repair_button.setEnabled(True)
        bind_text(self.repair_button, translate('重新扫描 / 修复记录索引', language))
        if language == "en":
            summary = (
                f"Found {result['found']} legacy reports · imported {result['imported']}"
                f" · duplicates {result['duplicates']} · failed {result['failed']}"
            )
        else:
            summary = (
                f"找到旧报告 {result['found']} 份：新导入 {result['imported']}、"
                f"重复 {result['duplicates']}、失败 {result['failed']}"
            )
        if result.get("failed_files"):
            summary += "（" + "、".join(result["failed_files"][:3]) + "…）"
        self._notice = summary
        # Explicit repair rebuilds the summary index from every report, in the
        # background; the current cards stay until fresh summaries arrive.
        self._reload(force=True)

    # ------------------------------------------------------------- details
    def _show_detail(self, record, *, show_raw: bool = False, analyse: bool = False):
        from ..design.main_ui_dialogs import SpringDialog

        class ReportDialog(SpringDialog):
            ENTRY_ANIMATED = False
            EXIT_ANIMATED = False

        dialog = ReportDialog(self, backdrop=False)
        language = current_language()
        bind_text(dialog, f"{translate('识别记录', language)}｜{record.media_name}", property='windowTitle')
        dialog.resize(1180, 860)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(22, 18, 18, 16)
        scroll = QScrollArea()
        scroll.setObjectName("historyDetailScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        placeholder = QLabel(tr("正在读取报告…"))
        placeholder.setObjectName("historyMuted")
        placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        placeholder.setWordWrap(True)
        scroll.setWidget(placeholder)
        layout.addWidget(scroll, 1)
        installed = []
        settings = self._settings_copy()

        def install(full, error):
            from shiboken6 import isValid
            if not isValid(dialog) or not isValid(scroll):
                return
            if full is None:
                if isValid(placeholder):
                    placeholder.setText(tr("无法读取这份报告：{error}", error=error or ""))
                return
            detail = RecognitionHistoryDetail(full, settings=settings, closable=True,
                                              attempt=self._attempt_number(record))
            installed.append(detail)
            detail.close_requested.connect(dialog.accept)
            detail.raw_handler = lambda selected: (dialog.accept(), QTimer.singleShot(
                0, lambda: self.show_raw_json(selected)))
            detail.action_requested.connect(lambda action, selected=full: (dialog.accept(), QTimer.singleShot(
                0, lambda: self._run_detail_action(action, selected))))
            detail.resume_requested.connect(lambda selected: (dialog.accept(), self.resume_requested.emit(selected)))
            detail.partial_requested.connect(lambda selected: (dialog.accept(), self.partial_requested.emit(selected)))
            detail.result_requested.connect(lambda selected: (dialog.accept(), self.result_requested.emit(selected)))
            # The 排查原因 window opens after this one has closed (no nested modal loops).
            detail.diagnose_requested.connect(lambda selected: (dialog.accept(), QTimer.singleShot(
                0, lambda: self.diagnose_requested.emit(selected))))
            # 2026-11-18: 「加载中」 gives way to the report with a fade, not a cut.
            from ..design.transitions import content_change
            if full.report_pages is not None:
                scroll.setWidget(detail)
            else:
                with content_change(scroll):
                    scroll.setWidget(detail)
            if dialog.property("_uiZoomApplied") is not None:
                from ..app.ui_zoom import apply_to
                apply_to(detail)
            if show_raw:
                detail.raw_button.click()
            if analyse and detail.diagnosis_panel is not None:
                QTimer.singleShot(0, detail.diagnosis_panel.start)

        request = None
        cancel = threading.Event()
        if isinstance(record, RecognitionRecord):
            install(record, None)
        else:
            # Only the selected report is read; a large one off the GUI thread.
            path = Path(record.path)
            try:
                size = path.stat().st_size
            except OSError as exc:
                size, early_error = -1, f"{path.name}: {exc}"
            else:
                early_error = None

            parts = (path, settings, language, True)

            if early_error is not None:
                install(None, early_error)
            elif size <= min(_INLINE_DETAIL_BYTES, INLINE_BYTES) and path.name != "task.json":
                install(*_history_detail_request(parts, cancel=cancel))
            else:
                self._detail_request_counter += 1
                request = self._detail_request_counter
                self._detail_requests[request] = install
                signal = self._detail_loaded

                def work(request=request, signal=signal, parts=parts):
                    full, error = _load_history_detail_async(parts, cancel)
                    if cancel.is_set():
                        return
                    try:
                        signal.emit(request, full, error)
                    except RuntimeError:
                        pass  # the page itself is gone

                worker = threading.Thread(target=work, daemon=True, name="history-detail-reader")
                QTimer.singleShot(0, dialog, worker.start)
        dialog.exec()
        cancel.set()
        for detail in installed:
            from shiboken6 import isValid
            if isValid(detail):
                detail.shutdown()
        if request is not None:
            # Closed before the report arrived: a late result is dropped.
            self._detail_requests.pop(request, None)
        # Each opened report used to stay alive as a hidden child dialog of the
        # page (~150 widgets and the whole report text per opening).
        dialog.deleteLater()

    def _attempt_number(self, record) -> int:
        key = _group_key(record)
        same = sorted((item for item in self.records if _group_key(item) == key), key=lambda item: item.completed_sort)
        for index, item in enumerate(same, 1):
            if item.path == record.path:
                return index
        return 0

    def _settings_copy(self) -> dict | None:
        import copy
        settings = self._settings()
        return copy.deepcopy(settings) if settings is not None else None

    def _run_detail_action(self, action: str, record) -> None:
        from .history_diagnosis import RESUME_ACTION
        if action == RESUME_ACTION:
            self.resume_requested.emit(record)
            return
        from ..app.run_diagnosis_dialog import run_diagnosis_action
        run_diagnosis_action(self.window(), action)

    def _on_detail_loaded(self, request: int, full, error) -> None:
        """Queued on the GUI thread; installs only into a dialog still open."""
        install = self._detail_requests.pop(request, None)
        if install is not None:
            install(full, error)
