"""Machine and human views of the same committed queue snapshot."""
from __future__ import annotations

from collections import Counter
from pathlib import Path
import re
import subprocess
import sys

from ..storage.atomic_files import write_text_atomic
from .queue_store import STATES, TERMINAL, now, save_json


def launcher():
    if getattr(sys, "frozen", False):
        return [sys.executable]
    return [sys.executable, "-X", "utf8", str(Path(__file__).resolve().parents[2] / "quick_start.py")]


def reason(message):
    text = " ".join(str(message).split())
    text = re.sub(r"(?i)(bearer\s+|(?:api[_-]?key|token|secret|password)\s*[=:]\s*)[^\s,]+", r"\1***", text)
    return re.sub(r"https?://\S+", "[服务地址]", text)[:600]


def item_report(item):
    return {key: getattr(item, key) for key in (
        "index", "source", "state", "attempts", "elapsed_seconds", "cue_count", "low_confidence",
        "needs_review", "review_cue_id", "engine", "fallbacks", "outputs", "error", "failed_stage", "skip_reason",
        "notes", "paid_pending", "superseded")}


def write_report(store, *, cancelled=False):
    items = store.items()
    counts = Counter(item.state for item in items)
    report = dict(version=1, queue_id=store.id, directory=str(store.directory), profile=store.profile.name,
                  created_at=store.created_at, updated_at=now(), cancelled=cancelled,
                  max_cost_usd=store.max_cost_usd, counts={s: counts[s] for s in STATES}, items=[])
    labels = dict(pending="待处理", recognizing="识别中", postprocessing="后处理中", exporting="导出中",
                  done="完成", failed="失败", skipped="已跳过")
    output_labels = dict(project="工作台工程", srt="SRT", ass="ASS", jianying="剪映草稿", video="成片")
    lines = [f"# 批量自动化日报 · {store.profile.name}", "", f"队列 \x60{store.id}\x60　{report['updated_at']}", "",
             f"共 {len(items)} 条，完成 {counts['done']}，失败 {counts['failed']}，跳过 {counts['skipped']}，"
             f"待处理 {sum(counts[s] for s in STATES[:4])}。"]
    if cancelled:
        lines.append("已取消。下次从未完成阶段继续。")
    for item in items:
        row = item_report(item)
        row["retry_command"] = ""
        if item.state not in TERMINAL and not item.paid_pending:
            row["retry_command"] = subprocess.list2cmdline(
                [*launcher(), "--batch", "--resume", store.id, "--only", str(item.index)])
        report["items"].append(row)
        lines += ["", f"## {item.index}. {Path(item.source).name} · {labels[item.state]}", "",
                  f"- 素材 \x60{item.source}\x60",
                  f"- 用时 {item.elapsed_seconds:.2f} 秒，字幕 {item.cue_count} 句，"
                  f"低置信度 {item.low_confidence} 句，待听校 {item.needs_review} 句",
                  f"- 实际引擎 {item.engine or '暂无回执'}，回退原因 {'、'.join(item.fallbacks) or '无'}"]
        for kind, path in item.outputs.items():
            lines.append(f"- {output_labels.get(kind, kind)} \x60{path}\x60")
        for note in filter(None, [item.skip_reason, *item.notes, item.error]):
            lines.append(f"- {note}")
        if row["retry_command"]:
            lines.extend(["", "单条续跑命令", "", "\x60\x60\x60cmd", row["retry_command"], "\x60\x60\x60"])
        elif item.paid_pending:
            lines.append("- 付费请求结果不明确，请先核对服务商账单和识别记录，不自动重发。")
    save_json(store.directory / "batch-report.json", report)
    write_text_atomic(store.directory / "batch-report.md", "\n".join(lines) + "\n")
    return report
