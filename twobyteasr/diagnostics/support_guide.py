"""Explain local evidence only. Never include arbitrary log strings in a suggestion."""
from dataclasses import dataclass
import math


@dataclass(frozen=True)
class Advice:
    title: str
    evidence: str
    next_step: str
    sequence: int | None


def number(value):
    return type(value) in (int, float) and 0 <= value < 1e16 and math.isfinite(value)


def explain(events, traces=()):
    found, counters, starts = {}, {}, {}

    def add(title, evidence, step, row):
        seq = row.get("sequence")
        found[title] = Advice(title, evidence, step, seq if type(seq) is int and seq > 0 else None)

    worst = 0
    for row in events:
        if not isinstance(row, dict):
            continue
        name = str(row.get("event_name") or row.get("event", "")).lower().replace("_", ".")
        session = str(row.get("session_id") or "")
        if name == "resources" and session and isinstance(row.get("processes"), list):
            for item in row["processes"]:
                if not isinstance(item, dict) or item.get("role") != "main":
                    continue
                value = item.get("read_bytes")
                key = session, str(item.get("pid"))
                if not number(value) or not item.get("pid"):
                    continue
                delta = value - counters.get(key, value)
                counters[key] = value
                if delta > 0:
                    add("读盘", f"相邻采样间主程序读取了 {delta/1048576:.2f} MiB。包括缓存和其他 I/O，不能单凭读取量判定磁盘慢。",
                        "核对卡顿时段的读取记录，再用本机副本对照。", row)
        if name == "input.paint" and number(row.get("paint_ms")) and row["paint_ms"] > worst:
            worst = row["paint_ms"]
            add("重绘", f"这段记录里，从操作开始到画面更新最长 {worst:.1f} 毫秒。包含界面处理时间，不能只归因于显卡。",
                "定位这次操作，核对重绘前是否已有排队。", row)
        if name in ("model.started", "model.loaded") and session and row.get("pid") and row.get("task_id"):
            key = session, str(row["task_id"]), str(row["pid"]), str(row.get("role"))
            stamp = row.get("monotonic_ms")
            if name == "model.started":
                starts[key] = stamp
            else:
                start = starts.pop(key, None)
                if number(stamp) and number(start) and stamp >= start:
                    add("模型等待", f"进程启动到模型就绪用了 {(stamp-start)/1000:.2f} 秒，包括读取权重和初始化。",
                        "先检查这次载入，再对照同模型第二次启动。", row)
        if name in ("video.export.export.route.fallback", "export.route.fallback"):
            details = row.get("value", row)
            if not isinstance(details, dict):
                continue
            why = {"input_media": "源视频解码失败", "split_mismatch": "分段编码规格不同"}.get(str(details.get("reason")))
            route = "改用逐帧合成，需重新处理画面" if details.get("route") == "raster_compositor" else "切换了导出路线"
            add("导出退回", (why or "记录未保留具体原因，可能是源片解码错误或分段规格不同") + "，" + route + "。",
                "核对导出记录中的源视频解码和分段规格，保留原画质设置。", row)
    for row in traces:
        if row.get("event") == "StudioPlaybackSource" and row.get("kind") != "proxy":
            reason = {"exact_seek": "精确定位时使用原时间轴", "near_gap_boundary": "播放位置靠近缺口边界",
                      "paused": "暂停时按原时间定位"}.get(str(row.get("reason")))
            if reason or row.get("optimized_ready") is False:
                add("代理", (reason or "当时没有可用的优化源") + "，该次没有走连续代理。不能据此判定代理损坏。",
                    "在连续播放时检查代理是否就绪，再对照原片。", row)
    return list(found.values())


def scoped_traces(options, marked, recent):
    from .support_bundle import _stamp
    project = marked.get("project_id")
    if not project or options.get("scope") == "previous":
        return ()
    end = _stamp(options.get("end") or marked.get("marked_at"))
    if end is None:
        return ()
    start = _stamp(options.get("start")) if options.get("scope") == "range" else end - 900
    if start is None:
        return ()
    return [r for r in recent() if r.get("project_id") == project and r.get("event") == "StudioPlaybackSource"
            and start <= (_stamp(r.get("time")) or 0) <= end]
