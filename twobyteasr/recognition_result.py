"""Task-owned media identities and exact, committed recognition references.

Recognition cache identity is independent of project identity: identical input
may reuse computation, while each job still owns its own persistent project.
All persisted fields live in the existing generation_metadata extension point.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path


class RecognitionResultMismatch(ValueError):
    """A result reference no longer names the committed recognition result."""


def digest_payload(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                    separators=(",", ":")).encode("utf-8")).hexdigest()


def validate_job_id(value):
    value = str(value or "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", value):
        raise ValueError("识别任务 ID 无效。")
    return value


def media_identity_for_task(media_path, context=None, *, selection=None):
    """Hash each source once per queue; stat checks catch later normal writes."""
    path = Path(media_path).resolve()
    canonical = os.path.normcase(str(path))
    selected = dict(selection or {})
    key = canonical
    cache = getattr(context, "media_identities", None)
    lock = getattr(context, "media_identity_lock", None)

    def obtain():
        stat = path.stat()
        if cache is not None and key in cache:
            prior = cache[key]
            if (int(stat.st_size), int(stat.st_mtime_ns)) != (prior["size"], prior["mtime_ns"]):
                raise RuntimeError(f"识别过程中素材已改变：{path}")
            return dict(prior)
        sha = hashlib.sha256()
        token = getattr(context, "cancellation_token", None)
        with path.open("rb") as stream:
            while True:
                if token is not None:
                    token.raise_if_cancelled()
                chunk = stream.read(4 * 1024 * 1024)
                if not chunk:
                    break
                sha.update(chunk)
        after = path.stat()
        if (stat.st_size, stat.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise RuntimeError(f"计算素材身份时文件已改变：{path}")
        identity = {"path": canonical, "size": int(stat.st_size),
                    "mtime_ns": int(stat.st_mtime_ns), "sha256": sha.hexdigest()}
        if cache is not None:
            cache[key] = dict(identity)
        return identity

    if lock is not None:
        with lock:
            identity = obtain()
    else:
        identity = obtain()
    identity["selection"] = selected
    identity["fingerprint"] = digest_payload({"sha256": identity["sha256"], "selection": selected})
    return identity


def recognition_project_path(media_path, job_id, *, media_index=1):
    from .studio_project import canonical_project_path
    canonical = canonical_project_path(media_path)
    job_id = validate_job_id(job_id)
    # Full job IDs prevent basename collisions and same-second overwrites.
    directory = canonical.parent.with_name(f"{canonical.parent.name}__{job_id}_{int(media_index)}")
    return directory / canonical.name


def cue_identity(project):
    return [{"id": str(c.id), "start_ms": int(c.start_ms), "end_ms": int(c.end_ms),
             "text": c.text, "speaker_id": c.speaker_id} for c in project.cues]


def stamp_result(project, path, *, job_id, media_identity):
    rows = cue_identity(project)
    identity = dict(media_identity or {})
    fingerprint = str(identity.get("fingerprint") or "")
    if not fingerprint:
        raise RecognitionResultMismatch("识别结果缺少本次输入指纹，已停止工程交付。")
    base = {"path": str(Path(path).resolve()), "project_id": project.project_id,
            "job_id": validate_job_id(job_id), "media_fingerprint": fingerprint,
            "cue_count": len(rows), "cue_digest": digest_payload(rows)}
    base["result_revision"] = digest_payload(base)
    project.generation_metadata["recognition_result"] = dict(base)
    project.generation_metadata["media_identity"] = identity
    for receipt in (project.studio_state.get('caption_timeline') or {}).get('instances', {}).values():
        for span in receipt.get('source_spans', ()):
            span.update(job_id=base['job_id'], result_revision=base['result_revision'])
    return base


def committed_result_reference(project, path):
    ref = dict(project.generation_metadata.get("recognition_result") or {})
    verify_result_reference(ref, project=project, project_path=path)
    return ref


def verify_result_reference(reference, *, project=None, project_path=None):
    """Return the exact loaded project or raise; never discover another path."""
    if isinstance(reference, str):
        try:
            reference = json.loads(reference)
        except (ValueError, TypeError) as exc:
            raise RecognitionResultMismatch("识别结果引用无效。") from exc
    if not isinstance(reference, dict):
        raise RecognitionResultMismatch("识别结果引用缺失。")
    fields = ("path", "project_id", "job_id", "result_revision", "media_fingerprint", "cue_digest")
    if any(not reference.get(k) for k in fields) or "cue_count" not in reference:
        raise RecognitionResultMismatch("识别结果引用不完整，无法确认本次工程。")
    path = Path(reference["path"]).resolve()
    revision_payload = {k: reference[k] for k in ("path", "project_id", "job_id", "media_fingerprint", "cue_count", "cue_digest")}
    if digest_payload(revision_payload) != reference["result_revision"]:
        raise RecognitionResultMismatch("识别结果版本摘要损坏。")
    if project_path is not None and path != Path(project_path).resolve():
        raise RecognitionResultMismatch("打开的工程路径与本次识别结果不一致。")
    if project is None:
        from .studio_project import load_project
        project = load_project(path)
    stored = dict(project.generation_metadata.get("recognition_result") or {})
    if any(stored.get(k) != reference.get(k) for k in (*fields, "cue_count")):
        raise RecognitionResultMismatch("工程任务身份或结果版本与本次识别不一致。")
    if project.project_id != reference["project_id"]:
        raise RecognitionResultMismatch("工程 ID 与本次识别结果不一致。")
    rows = cue_identity(project)
    if len(rows) != reference["cue_count"] or digest_payload(rows) != reference["cue_digest"]:
        raise RecognitionResultMismatch("工程字幕数量或文本时间摘要与已保存结果不一致。")
    if dict(project.generation_metadata.get("media_identity") or {}).get("fingerprint") != reference["media_fingerprint"]:
        raise RecognitionResultMismatch("工程媒体指纹与本次识别输入不一致。")
    return project
