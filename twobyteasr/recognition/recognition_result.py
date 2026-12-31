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


class RecognitionSourceChanged(RuntimeError):
    def __init__(self, path, before, after):
        super().__init__(f"计算素材身份时文件已改变：{path}")
        self.diagnostics = {"source": str(path), "before": source_stat(before), "after": source_stat(after)}


def source_stat(stat):
    return dict(size=stat.st_size, mtime_ns=stat.st_mtime_ns, device=stat.st_dev, inode=stat.st_ino)


def digest_payload(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                    separators=(",", ":")).encode("utf-8", "whole-characters")).hexdigest()


def validate_job_id(value):
    value = str(value or "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", value):
        raise ValueError("识别任务 ID 无效。")
    return value


def media_identity_for_task(media_path, context=None, *, selection=None, progress=None):
    """Reuse a verified full SHA-256. Small files are cheaper to hash directly."""
    path = Path(media_path).resolve()
    canonical = os.path.normcase(str(path))
    if selection is None and context is not None:
        # The audio stream a home-page entry recognizes (2026-10-24): each
        # picked track of one file is its own input with its own caches.
        from .audio_stream_choice import active_choice, selection as stream_selection
        selection = stream_selection(active_choice(path, context))
    selected = dict(selection or {})
    key = canonical
    cache = getattr(context, "media_identities", None)
    lock = getattr(context, "media_identity_lock", None)

    stamps = getattr(context, "media_identity_stamps", None)
    def obtain():
        from ..system.preparation_cache import change_time, read, receipt_path, save
        stat = path.stat()
        if cache is not None and key in cache:
            prior = cache[key]
            if (int(stat.st_size), int(stat.st_mtime_ns)) != (prior["size"], prior["mtime_ns"]):
                raise RuntimeError(f"识别过程中素材已改变：{path}")
            if stamps is not None and key in stamps:
                with open(path, "rb") as stream:
                    if (stat.st_dev, stat.st_ino, change_time(stream)) != stamps[key]:
                        raise RecognitionSourceChanged(path, stat, path.stat())
            return dict(prior)
        sha = hashlib.sha256()
        token = getattr(context, "cancellation_token", None)
        import time
        started = last_report = time.monotonic()
        done = 0
        receipt = signature = cached_digest = None
        with path.open("rb") as stream:
            if token is not None:
                token.raise_if_cancelled()
            changed = change_time(stream)
            if stat.st_size >= 16 * 1024**2 and changed is not None:
                sample = hashlib.sha256(stream.read(65536))
                stream.seek(-65536, os.SEEK_END)
                sample.update(stream.read(65536))
                stream.seek(0)
                signature = [canonical, stat.st_size, stat.st_mtime_ns, stat.st_dev,
                             stat.st_ino, changed, sample.hexdigest()]
                receipt = receipt_path("source-sha256-v1", canonical)
                entry = read(receipt)
                if isinstance(entry, dict) and entry.get("signature") == signature:
                    digest = entry.get("sha256")
                    if isinstance(digest, str) and re.fullmatch("[0-9a-f]{64}", digest):
                        cached_digest = digest
                        done = stat.st_size
            # Hash the bytes observed at entry. Following a fast recorder's
            # moving EOF would let a single attempt run indefinitely.
            while done < stat.st_size:
                # Small inputs already checked cancellation just before reading.
                if token is not None and (done or signature is not None):
                    token.raise_if_cancelled()
                chunk = stream.read(min(16 * 1024 * 1024, stat.st_size - done))
                if not chunk:
                    break
                sha.update(chunk)
                done += len(chunk)
                now = time.monotonic()
                if progress is not None and now - last_report >= 1.25:
                    last_report = now
                    share = int(100 * done / stat.st_size) if stat.st_size else 100
                    progress(f"正在核对素材「{path.name}」{share}%（{done / 2**30:.1f} / {stat.st_size / 2**30:.1f} GB，"
                             f"已用 {int(now - started)} 秒）")
            changed_during_read = change_time(stream) != changed
        after = path.stat()
        if changed_during_read or done != stat.st_size or source_stat(stat) != source_stat(after):
            raise RecognitionSourceChanged(path, stat, after)
        digest = cached_digest or sha.hexdigest()
        if receipt is not None and cached_digest is None:
            save(receipt, {"signature": signature, "sha256": digest})
        identity = {"path": canonical, "size": int(stat.st_size),
                    "mtime_ns": int(stat.st_mtime_ns), "sha256": digest}
        if cache is not None:
            cache[key] = dict(identity)
            if stamps is not None:
                stamps[key] = (stat.st_dev, stat.st_ino, changed)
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
    from ..projects.studio_project import project_library_root, PROJECT_SUFFIX
    from ..projects.project_paths import legacy_stem, internal_project_path
    job_id = validate_job_id(job_id)
    safe_name=legacy_stem(Path(media_path).stem)
    root=project_library_root()
    legacy=root/f'{safe_name}__{job_id}_{int(media_index)}'/f'{safe_name}{PROJECT_SUFFIX}'
    if legacy.is_file():
        return legacy
    return internal_project_path(root, f'{job_id}:{int(media_index)}')


def cue_identity(project):
    return [{"id": str(c.id), "start_ms": int(c.start_ms), "end_ms": int(c.end_ms),
             "text": c.text, "speaker_id": c.speaker_id} for c in project.cues]


def input_graph_identity(project):
    """Persistent source/geometry/mapping only; no previews or runtime metadata."""
    from dataclasses import asdict,is_dataclass
    from ..timeline.studio_edit_sequence import persist_sequence
    persist_sequence(project)
    # Captions, raw ASR evidence and translation history are not graph data.
    # Serializing/deep-copying all of them here multiplied final save work.
    plain=lambda value:asdict(value) if is_dataclass(value) else value
    data={key:[plain(row) for row in getattr(project,key)] for key in
          ('media_pool','video_tracks','audio_tracks','av_track_groups')}
    data.update(media=plain(project.media),edit_sequence=project.edit_sequence,
                studio_state={'media_time_mapping':project.studio_state.get('media_time_mapping')})
    def pick(row, fields):
        return {key: row.get(key) for key in fields if key in row}
    media = pick(data.get("media") or {}, ("path", "fingerprint", "duration_ms", "width", "height"))
    assets = []
    for asset in data.get("media_pool") or []:
        item = pick(asset, ("asset_id", "canonical_source", "fingerprint", "duration_ms"))
        for kind, fields in (("video_metadata", ("has_video", "width", "height", "fps", "timebase", "rotation", "start_time_ms", "first_pts_ms", "source_start_ms")),
                             ("audio_metadata", ("has_audio", "sample_rate", "channels", "stream_index", "audio_stream_index", "timebase", "start_time_ms", "first_pts_ms", "source_start_ms"))):
            item[kind] = pick(asset.get(kind) or {}, fields)
        assets.append(item)
    result = {"media": media, "media_pool": assets}
    for kind in ("video_tracks", "audio_tracks"):
        tracks = []
        for track in data.get(kind) or []:
            item = pick(track, ("id", "enabled", "muted", "gain_db", "z_index"))
            item["clips"] = [pick(clip, ("id", "asset_id", "enabled", "audio_enabled", "source_in_ms", "source_out_ms", "timeline_in_ms", "timeline_out_ms", "playback_rate", "stream_index", "gain_db", "linked_video_clip_id", "link_group_id", "transform")) for clip in track.get("clips") or []]
            tracks.append(item)
        result[kind] = tracks
    result["av_track_groups"] = data.get("av_track_groups") or []
    sequence = data.get("edit_sequence") or {}
    result["sequence"] = pick(sequence, ("source_path", "source_duration_ms", "empty_timeline", "segments"))
    result["media_time_mapping"] = (data.get("studio_state") or {}).get("media_time_mapping") or {}
    return result


def stamp_result(project, path, *, job_id, media_identity):
    rows = cue_identity(project)
    identity = dict(media_identity or {})
    fingerprint = str(identity.get("fingerprint") or "")
    if not fingerprint:
        raise RecognitionResultMismatch("识别结果缺少本次输入指纹，已停止工程交付。")
    base = {"path": str(Path(path).resolve()), "project_id": project.project_id,
            "job_id": validate_job_id(job_id), "media_fingerprint": fingerprint,
            "cue_count": len(rows), "cue_digest": digest_payload(rows),
            "input_graph_digest": digest_payload(input_graph_identity(project)),
            "project_manual_edit_count": len(project.edit_history),
            "project_edit_history_digest": digest_payload(project.edit_history)}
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
    from ..diagnostics.event_log import emit
    emit("recognition.project_written",result="completed",module="recognition",project_id=project.project_id,
         task_id=ref.get("job_id"),target_path=path,result_revision=ref.get("result_revision"),cue_count=len(project.cues))
    return ref


WORKING_SCOPE = "working"


def working_reference(reference):
    """``reference`` for reopening the delivered project after delivery.

    2026-10-10 (user report): the result page kept the delivery reference and
    demanded the delivered caption digest on every later Studio open, so any
    proofreading or Studio edit made the project "not this recognition".
    A working reference proves the same identity (path, project, job, the
    committed recognition stamp, media content) as strictly, but accepts the
    captions, cuts and manual revisions the user made since delivery."""
    if not reference:
        return ""
    if isinstance(reference, str):
        try:
            reference = json.loads(reference)
        except (ValueError, TypeError):
            return reference  # verification reports the broken reference
    if not isinstance(reference, dict):
        return reference
    return json.dumps(dict(reference, scope=WORKING_SCOPE), ensure_ascii=False)


def verify_result_reference(reference, *, project=None, project_path=None):
    """Return the exact loaded project or raise; never discover another path.

    A delivery reference names the exact committed result: captions, input
    graph and manual revision counter must equal what was delivered. A
    ``working_reference`` (scope "working") names the same project after the
    user edited it: every identity check stays, content may differ."""
    if isinstance(reference, str):
        try:
            reference = json.loads(reference)
        except (ValueError, TypeError) as exc:
            raise RecognitionResultMismatch("识别结果引用无效。") from exc
    if not isinstance(reference, dict):
        raise RecognitionResultMismatch("识别结果引用缺失。")
    working = reference.get("scope") == WORKING_SCOPE
    fields = ("path", "project_id", "job_id", "result_revision", "media_fingerprint", "cue_digest")
    if any(not reference.get(k) for k in fields) or "cue_count" not in reference:
        raise RecognitionResultMismatch("识别结果引用不完整，无法确认本次工程。")
    path = Path(reference["path"]).resolve()
    revision_payload = {k: reference[k] for k in ("path", "project_id", "job_id", "media_fingerprint", "cue_count", "cue_digest")}
    # Old saved projects remain readable without migration; new deliveries pin
    # their graph and manual edit counter in the same metadata extension.
    if reference.get("input_graph_digest"):
        fields += ("input_graph_digest", "project_manual_edit_count", "project_edit_history_digest")
        revision_payload.update(input_graph_digest=reference["input_graph_digest"],
                                project_manual_edit_count=reference.get("project_manual_edit_count"),
                                project_edit_history_digest=reference.get("project_edit_history_digest"))
    if digest_payload(revision_payload) != reference["result_revision"]:
        raise RecognitionResultMismatch("识别结果版本摘要损坏。")
    if project_path is not None and path != Path(project_path).resolve():
        raise RecognitionResultMismatch("打开的工程路径与本次识别结果不一致。")
    reading = project is None
    if reading:
        from ..projects.studio_project import load_project
        project = load_project(path,apply_annotations=False)
    stored = dict(project.generation_metadata.get("recognition_result") or {})
    if any(stored.get(k) != reference.get(k) for k in (*fields, "cue_count")):
        raise RecognitionResultMismatch("工程任务身份或结果版本与本次识别不一致。")
    if project.project_id != reference["project_id"]:
        raise RecognitionResultMismatch("工程 ID 与本次识别结果不一致。")
    rows = cue_identity(project)
    initial_digest = digest_payload(rows) if not working else None
    if not working and initial_digest != reference['cue_digest']:
        # An automatically hidden lyric can already have been saved by Studio.
        # Check its original ownership against the signed delivery digest.
        from .background_lyrics import METADATA_KEY, SPEAKER_ID
        mark = project.generation_metadata.get(METADATA_KEY) or {}
        originals = {str(r.get('id')):r for r in mark.get('lines',()) if isinstance(r,dict)}
        rows = [dict(r,speaker_id=originals[r['id']]['speaker_id'])
                if r['speaker_id']==SPEAKER_ID and r['id'] in originals and 'speaker_id' in originals[r['id']]
                and all(originals[r['id']].get(k)==r[k] for k in ('text','start_ms','end_ms')) else r for r in rows]
        initial_digest = digest_payload(rows)
    if not working and (len(rows) != reference['cue_count'] or initial_digest != reference['cue_digest']):
        raise RecognitionResultMismatch("工程字幕数量或文本时间摘要与已保存结果不一致。")
    if dict(project.generation_metadata.get("media_identity") or {}).get("fingerprint") != reference["media_fingerprint"]:
        raise RecognitionResultMismatch("工程媒体指纹与本次识别输入不一致。")
    if reference.get("input_graph_digest") and not working:
        if digest_payload(input_graph_identity(project)) != reference["input_graph_digest"]:
            raise RecognitionResultMismatch("识别提交后工程素材、裁切或时间轴映射已改变，已停止打开过期结果。")
        if (len(project.edit_history) != reference.get("project_manual_edit_count")
                or digest_payload(project.edit_history) != reference.get("project_edit_history_digest")):
            raise RecognitionResultMismatch("识别提交后工程已有人工修订，已停止打开过期结果。")
    identity = dict(project.generation_metadata.get("media_identity") or {})
    sources = project.generation_metadata.get("input_source_identities") or {identity.get("path", ""):identity}
    for source, expected in sources.items():
        if not source or not isinstance(expected, dict) or not expected.get("sha256"):
            raise RecognitionResultMismatch("工程缺少已识别媒体的内容身份。")
        try:
            stat = Path(source).stat()
        except OSError as exc:
            raise RecognitionResultMismatch("本次识别的媒体已不可用，无法确认 Studio 输入。") from exc
        if (int(stat.st_size), int(stat.st_mtime_ns)) != (expected.get("size"), expected.get("mtime_ns")):
            raise RecognitionResultMismatch("识别完成后媒体文件已改变，已停止打开过期结果。")
    if reading:
        from .background_lyrics import published,adopt
        annotation = published(project,path)
        if annotation:
            adopt(project,annotation)
    return project
