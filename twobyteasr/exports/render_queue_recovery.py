"""Bounded checks for records left by an earlier Studio process.

Only the private closed-GOP journal can establish recoverable progress.
A partial file, a filename or a percentage is never a completion record.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path

from .studio_render import validate_export_config


def acquire_lease(path: Path):
    """The queue belongs to one process. The OS releases the byte lock on crash."""
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = path.with_suffix(path.suffix + ".lease").open("a+b")
    try:
        stream.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return stream
    except OSError as exc:
        import errno
        stream.close()
        if exc.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
            return None
        raise


def validate_record(job):
    if not all(isinstance(s, str) and "\0" not in s for s in
               (job.media_path, job.ass_path, job.output_path)) or not job.output_path.strip():
        raise ValueError("缺少输出路径或路径损坏")
    if not isinstance(job.export_context, dict) or not isinstance(job.export_context.get("failure", {}), dict):
        raise ValueError("导出参数损坏")
    if not all(value is None or isinstance(value, dict) for value in
               (job.video_graph, job.audio_graph, job.direct_video_graph, job.export_project_data)):
        raise ValueError("工程快照损坏")
    sources = job.export_context.get('source_versions', {})
    if not isinstance(sources, dict) or not isinstance(sources.get('files', {}), dict):
        raise ValueError("素材版本记录损坏")
    if not isinstance(job.settings.incremental, bool):
        raise ValueError("断点续算设置损坏")
    if not isinstance(job.settings.encoder, str):
        raise ValueError("编码器设置损坏")
    validate_export_config(job)


def safe_percent(value):
    try:
        number = float(value)
    except (ValueError, TypeError, OverflowError):
        return 0.0
    return max(0.0, min(number, 100.0)) if math.isfinite(number) else 0.0


def _partial_status(item, root):
    """Recognize our scratch inventory and a child still writing the exact file."""
    import socket
    context_id = item.job.export_context.get("job_id")
    output = Path(item.job.output_path).resolve()
    for note in (root / "render-queue-work").glob("*.json"):
        try:
            data = json.loads(note.read_text(encoding="utf8"))
            if not (data.get("queue_job_id") == item.id or context_id and context_id == data.get("job_id")):
                continue
            if data["host"] != socket.gethostname() or Path(data["output"]) != output:
                continue
            from .export_scratch import _name, encoder_uses, owner_alive
            partial = output.with_name(_name(output, note.stem, data["kind"]))
            if partial != Path(data["path"]):
                continue
            stat = partial.lstat()
            if data["identity"] != [stat.st_dev, stat.st_ino]:
                continue
            if owner_alive(data) or encoder_uses(partial):
                return "导出进程或子进程可能仍在写临时文件，请等它退出后再试。"
        except (OSError, TypeError, AttributeError, ValueError, KeyError):
            continue
    return ""


def execution_checksum(job):
    """The executor reads a separate clip graph, even with a valid project snapshot."""
    from dataclasses import asdict
    from ..system.cache_identity import checksum
    context = job.export_context
    settings = asdict(job.settings)
    if settings["output_kind"] == "video":
        settings.pop("audio_bit_depth", None)  # not persisted on video jobs
    fields = ("project_revision", "ass_sha256", "source_versions", "output_collection_id",
              "output_ranges", "output_layout", "output_host")
    version = context.get("execution_version", 1)
    if version == 2:
        fields += ("job_id", "project_path", "delivery_mode", "parallel_segments", "force_video_encode",
                   "preserve_audio_streams", "advanced_display", "accept_soft_shadow_ass", "caption_canvas")
    return checksum([version, job.media_path, job.ass_path, job.output_path, settings,
                     job.start_seconds, job.duration_seconds, job.edit_segments,
                     job.video_graph, job.direct_video_graph, job.audio_graph,
                     [context.get(k) for k in fields]])


def restart_blocker(item, root):
    """Both full restarts and checkpoint reuse require the original frozen request."""
    job = item.job
    try:
        validate_record(job)
        output = Path(job.output_path)
        if output.exists():
            return "输出路径已有文件，已保留原文件。请在工程中另选文件名。"
        if not output.parent.is_dir():
            return "输出目录不存在。"
        partial = _partial_status(item, root)
        if partial:
            return partial
        from .export_checkpoints import recovery_ass
        caption = recovery_ass(job)
        if caption and not Path(caption).is_file():
            return "导出字幕快照已丢失，请从工程重新导出。"
        if job.ass_path and job.export_context.get("ass_sha256"):
            from ..system.cache_identity import digest_file
            if digest_file(caption) != job.export_context["ass_sha256"]:
                return "导出字幕快照已改变，请从工程重新导出。"
        sources = []
        if job.video_graph:
            from ..media.media_availability import export_sources
            start = float(job.start_seconds or 0) * 1000
            end = start + float(job.duration_seconds or math.inf) * 1000
            sources.extend(export_sources(job.video_graph, start, end))
        if job.audio_graph:
            sources.extend(layer["source_path"] for layer in job.audio_graph.get("inputs", ())
                           if layer.get("audio_enabled", True) and not layer.get("track_muted"))
        if job.media_path and not job.direct_video_graph and not job.audio_graph:
            sources.append(job.media_path)
        if not sources and not job.audio_graph and not job.direct_video_graph:
            return "缺少源素材。"
        for path in set(sources):
            if not Path(path).is_file():
                return f"源素材不存在：{path}"
        from .export_validation import verify_source_versions
        if (job.export_context.get("studio_engine_v2") and job.export_context.get("project_revision")
                and "source_versions" not in job.export_context and sources):
            return "旧任务缺少素材版本，请从工程重新导出。"
        verify_source_versions(job)
        if ("source_versions" in job.export_context
                and job.export_context.get("execution_checksum") != execution_checksum(job)):
            return "导出范围、片段或混音与送出时的快照不一致。请从工程重新导出。"
        snapshot = item._snapshot
        revision = job.export_context.get("project_revision")
        if job.settings.output_kind == "audio" and revision:
            encoded = json.dumps(job.audio_graph, ensure_ascii=False, sort_keys=True).encode("utf8")
            if not job.audio_graph or revision != "audio-sha256:" + hashlib.sha256(encoded).hexdigest():
                return "音频快照与导出时不一致。"
        elif revision and revision != "unavailable":
            encoded = snapshot.encoded if snapshot else json.dumps(
                job.export_project_data, ensure_ascii=False, sort_keys=True, separators=(",", ":")
            ).encode("utf8")
            if revision != "sha256:" + hashlib.sha256(encoded).hexdigest():
                return "工程快照与导出时不一致。"
        project = json.loads(snapshot.encoded) if snapshot else job.export_project_data
        if project is not None:
            from ..projects.studio_project import SubtitleProject
            if not project:
                return "工程快照为空。"
            SubtitleProject.from_dict(project)
    except Exception as exc:
        return f"导出快照校验失败：{exc}"
    return ""


def describe_interruption(item):
    from .export_checkpoints import pending_summary, unavailable_reason
    progress = item.progress
    try:
        saved = pending_summary(item.job)
    except OSError:
        saved = {}
        progress['recovery_reason'] = '暂时无法访问断点缓存盘，请检查连接和空间'
    for field in ('completed_segments', 'total_segments', 'checkpoint_percent',
                  'checkpoint_frames', 'total_frames', 'audio_ready', 'reused_segments', 'encoded_segments'):
        progress.pop(field, None)
    progress.update({key: str(value) for key, value in saved.items()})
    if saved.get('completed_segments') or saved.get('audio_ready'):
        progress.pop('recovery_reason', None)
        progress['overall_percent'] = str(saved['checkpoint_percent'])
        if item.status in ('Interrupted', 'Waiting'):
            item.status = 'Interrupted'
            item.error = '上次导出异常中断。继续时会逐段校验，只补算未完成或失效的部分。'
    elif item.status in ('Interrupted', 'Paused', 'Failed', 'Cancelled'):
        reason = progress.get('recovery_reason') or unavailable_reason(item.job)
        if not reason:
            reason = '没有完整、可校验的断点'
        progress['recovery_reason'] = reason
        if item.status == 'Interrupted':
            item.error = f'上次导出异常中断。{reason}，重新导出会从头开始。'


def recover_record(item, root):
    if item.status == "Completed":
        return
    if item.status == "Cancelling":
        item.status, item.error = "Cancelled", ""
    elif item.status == "Pausing":
        item.status, item.error = "Paused", ""
    elif item.status == "Queued" and not item.error and not item.progress:
        item.status = "Waiting"
    elif item.status in {"Queued", "Rendering", "Recoverable"}:
        item.status = "Interrupted"
    describe_interruption(item)
    item.restart_error = restart_blocker(item, root)
    if item.restart_error and item.status in {"Waiting", "Paused", "Interrupted"}:
        item.status = "Failed"
        item.error = item.restart_error
