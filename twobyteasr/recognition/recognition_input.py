"""Immutable, timeline-local recognition input and non-destructive delivery.

The rendered WAV is the media seen by *every* pipeline branch and cache.
No worker writes back to the source project. Results retain the edit graph;
their cues use the captured timeline, with an explicit projection contract.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import subprocess
import time
import uuid
import wave
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace


def _digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                    separators=(",", ":")).encode("utf-8")).hexdigest()


def _graph_sources(graph):
    from .recognition_result import source_stat

    sources = {}
    for layer in graph["segments"]:
        path = Path(layer["source_path"]).resolve()
        stat = path.stat()
        sources[str(path)] = source_stat(stat)
    return sources


def capture_recognition_snapshot(project, project_path="", *, lanes=None, lane=None, range_ms=None):
    """See ``_capture``; ``lane`` alone hears one picked lane in a single run
    (仅本地识别: its transcript is stored apart, nothing is replaced).

    ``range_ms`` (2026-10-25, 只重新识别这一段): only this stretch of the
    timeline mix is heard; the result replaces the captions there
    (``range_recognition``)."""
    if range_ms is not None:
        if lanes or lane is not None:
            raise ValueError("只识别一段时不能同时选择音轨。")
        return _capture(project, project_path, range_ms=range_ms)
    if lane is None:
        return _capture(project, project_path, lanes=lanes)
    snapshot = _capture(project, project_path, lanes=[lane])
    run = snapshot.pop("audio_lanes")[0]
    snapshot.pop("audio_lanes_digest", None)
    snapshot.update(audio_graph=run["audio_graph"], sources=run["sources"], audio_source=run["audio_source"])
    identity = {k: snapshot[k] for k in ("version", "duration_ms", "audio_graph", "sequence", "sources", "audio_source")}
    snapshot["fingerprint"] = _digest(identity)
    return snapshot


def _capture(project, project_path="", *, lanes=None, range_ms=None):
    """Freeze what one recognition run hears.

    Without ``lanes`` the input is the timeline mix (as before). With
    ``lanes`` (rows of ``timeline.audio_stream_lanes.recognizable_lanes``,
    2026-10-24) every picked audio lane gets its own graph, sources and
    fingerprint under ``audio_lanes``: one lane, one input, one result, so
    two dubs are never mixed into one recognition.
    """
    from ..playback.audio_graph import capture_audio_graph, capture_lane_audio_graph
    from ..timeline.studio_edit_sequence import sequence_of, timeline_duration_ms
    project = copy.deepcopy(project)
    data = project.to_dict()
    duration = timeline_duration_ms(project)
    if duration <= 0:
        raise ValueError("当前时间轴为空，无法识别字幕。")
    sequence = sequence_of(project).to_dict()
    snapshot = {"project": data, "project_id": project.project_id, "project_path": str(project_path),
                "project_revision": project_content_revision(data)}
    if not lanes:
        graph = capture_audio_graph(project)
        identity = {"version": 2, "duration_ms": duration, "audio_graph": graph,
                    "sequence": sequence, "sources": _graph_sources(graph)}
        if range_ms is not None:
            start, end = int(range_ms[0]), int(range_ms[1])
            if start < 0 or end > duration or end <= start:
                raise ValueError("要识别的这一段超出了时间轴，请重新设置入点和出点。")
            identity.update(duration_ms=end - start, range_ms=[start, end])
        return {**identity, "fingerprint": _digest(identity), **snapshot}
    from ..timeline.audio_stream_lanes import source_key
    runs = []
    for row in lanes:
        lane_id = str(row["lane_id"])
        graph = capture_lane_audio_graph(project, lane_id)
        if not graph["segments"]:
            raise ValueError(f"音轨 {lane_id} 在当前时间轴上没有可识别的声音（片段被停用或不在剪辑范围内）。")
        source = {key: row.get(key) for key in ("lane_id", "route_id", "asset_id", "source_path", "source_name",
                                                 "fingerprint", "ordinal", "stream_index", "follower")}
        source["record"] = dict(row.get("record") or {})
        source["source_key"] = source_key(row)
        identity = {"version": 2, "duration_ms": duration, "audio_graph": graph,
                    "sequence": sequence, "sources": _graph_sources(graph), "audio_source": source}
        runs.append({**identity, "fingerprint": _digest(identity)})
    sources = {}
    for run in runs:
        sources.update(run["sources"])
    identity = {"version": 2, "duration_ms": duration, "audio_graph": runs[0]["audio_graph"],
                "sequence": sequence, "sources": sources,
                "audio_lanes_digest": _digest([run["fingerprint"] for run in runs])}
    return {**identity, "fingerprint": _digest(identity), "audio_lanes": runs, **snapshot}


def lane_snapshots(snapshot):
    """One self-contained snapshot per picked lane ([snapshot] for a mix run)."""
    runs = snapshot.get("audio_lanes") or []
    if not runs:
        return [snapshot]
    shared = {k: v for k, v in snapshot.items() if k not in {"audio_lanes", "audio_lanes_digest"}}
    return [{**shared, **copy.deepcopy(run), "lane_index": index, "lane_total": len(runs)}
            for index, run in enumerate(runs, 1)]


def range_identity_keys(snapshot):
    """Extra identity keys of a range run (two stretches of one length never share a cache)."""
    return ("range_ms",) if snapshot.get("range_ms") else ()


def project_content_revision(data):
    # Conservative late-result guard: studio_state also contains mixer edits.
    return _digest({k: v for k, v in data.items() if k != "updated_at"})


# 2026-11-27: the timeline WAV must grow at least once in this window while
# ffmpeg renders it; a render that writes nothing for this long is stopped.
RENDER_STALL_SECONDS = 180.0
# How often a long wait or render reports itself on screen.
PROGRESS_EVERY_SECONDS = 10.0


def _clock(seconds):
    seconds = max(0, int(seconds))
    return f"{seconds // 60} 分 {seconds % 60:02d} 秒" if seconds >= 60 else f"{seconds} 秒"


class TimelineInputError(RuntimeError):
    def __init__(self, message, **diagnostics):
        super().__init__(message)
        self.diagnostics = diagnostics


def identify_timeline_source(source, captured, context, *, report, progress=None):
    """Rebind a growing FLV to its stable final bytes without changing its clip ranges."""
    from .recognition_result import RecognitionSourceChanged, media_identity_for_task, source_stat

    path = Path(source)
    token = context.cancellation_token
    is_flv = path.suffix.casefold() == ".flv"
    for attempt in range(4):
        token.raise_if_cancelled()
        try:
            stat = source_stat(path.stat())
            replaced = any(captured.get(field) not in (None, stat[field]) for field in ("device", "inode"))
            if replaced or stat["size"] < captured["size"] or (
                    (stat["size"], stat["mtime_ns"]) != (captured["size"], captured["mtime_ns"])
                    and not (is_flv and stat["size"] > captured["size"])):
                raise TimelineInputError(f"识别启动后素材已改变：{source}", source=source,
                                         captured=captured, current=stat)
            current = media_identity_for_task(source, context, progress=progress)
            if (current["size"], current["mtime_ns"]) != (stat["size"], stat["mtime_ns"]):
                context.media_identities.pop(os.path.normcase(str(path.resolve())), None)
                raise TimelineInputError(f"识别启动后素材已改变：{source}", source=source,
                                         captured=stat, current=current)
            if stat["size"] != captured["size"]:
                report("timeline_source_grown", source=source, captured=captured, current=stat)
            return {**stat, "sha256": current["sha256"]}
        except (RecognitionSourceChanged, PermissionError) as exc:
            if isinstance(exc, RecognitionSourceChanged):
                before, after = exc.diagnostics["before"], exc.diagnostics["after"]
                retryable = (before["device"], before["inode"]) == (after["device"], after["inode"]) and (
                    after["size"] > before["size"] or after["size"] > captured["size"])
            else:
                retryable = getattr(exc, "winerror", None) in (32, 33)
            if not is_flv or not retryable:
                raise
            if attempt == 3:
                raise TimelineInputError("FLV 素材仍在写入或被占用，请等录制结束、文件稳定后再试。",
                    source=source, attempts=attempt+1, cause=type(exc).__name__,
                    source_state=getattr(exc, "diagnostics", {}), os_error=getattr(exc, "winerror", None)) from exc
            report("timeline_source_retry", source=source, attempt=attempt + 1,
                   exception_type=type(exc).__name__, details=getattr(exc, "diagnostics", {}),
                   error=str(exc))
            token.wait(0.25 * 2**attempt)


@contextmanager
def _timeline_render_lease(root, token):
    from .task_journal import FileLease, TaskBusy

    lease = FileLease(root / "render.lock")
    deadline = time.monotonic() + 120
    while True:
        if token is not None:
            token.raise_if_cancelled()
        try:
            lease.acquire()
            break
        except TaskBusy as exc:
            if time.monotonic() >= deadline:
                raise TimelineInputError("等候另一识别任务准备时间轴音频超时。", cache_path=str(root)) from exc
            if token is None:
                time.sleep(0.1)
            else:
                token.wait(0.1)
    try:
        yield
    finally:
        lease.close()


def prepare_recognition_input(snapshot, cache_root, ffmpeg, *, token=None, report=None, progress=None):
    from ..exports.timeline_media import resolve_audio_layers, TIME_CONTRACT
    from .recognition_result import source_stat

    def verify_sources():
        for source, identity in snapshot["sources"].items():
            stat = source_stat(Path(source).stat())
            if any(stat[key] != identity[key] for key in stat.keys() & identity.keys()):
                raise TimelineInputError(f"识别启动后素材已改变：{source}", source=source,
                                         captured=identity, current=stat)

    verify_sources()
    policy = snapshot.get('language_recovery_policy') or {}
    if policy.get('reuse_candidates') and policy.get('input_pcm'):
        from .candidate_audio import prepare_candidate_input
        return prepare_candidate_input(snapshot, cache_root, token=token)

    def cancelled():
        if token is not None:
            token.raise_if_cancelled()
        return False

    range_start, range_end = snapshot.get('range_ms') or (0, snapshot['duration_ms'])
    active_layers = [layer for layer in snapshot['audio_graph']['segments']
                     if layer['timeline_in_ms'] < range_end and range_start < layer['timeline_out_ms']]
    if not active_layers:
        raise TimelineInputError("所选时间轴范围内没有可识别的音频片段。", range_ms=[range_start, range_end])
    if report:
        report("queue_preparation", phase="timeline_source", label="验证片段音频与定位")
    from ..media.indexed_media import GenerationLockTimeout

    def waiting(source, seconds):
        if progress is not None and int(seconds) % int(PROGRESS_EVERY_SECONDS) == 0:
            progress(f"工作台正在生成素材「{Path(source).name}」的辅助文件（已等 {_clock(seconds)}）")

    try:
        layers, timebases = resolve_audio_layers(active_layers, ffmpeg, cancelled=cancelled,
                                                 waiting=waiting, note=progress)
    except GenerationLockTimeout as exc:
        raise TimelineInputError(f"工作台为这个素材生成辅助文件超过 {_clock(exc.waited)}，识别已停止。",
                                 waiting_seconds=exc.waited) from exc
    verify_sources()
    snapshot.update(version=2, media_time_contract=TIME_CONTRACT, media_timebases=timebases)
    snapshot['fingerprint'] = _digest({**{k: snapshot[k] for k in
        ('version', 'duration_ms', 'audio_graph', 'sequence', 'sources', 'media_time_contract', 'media_timebases')
        + range_identity_keys(snapshot)}, "audio_preparation": "validated-mix-v3"})
    root = Path(cache_root) / "timeline-inputs" / snapshot["fingerprint"]
    with _timeline_render_lease(root, token):
        verify_sources()
        prepared = _render_timeline_input(snapshot, root, ffmpeg, layers, range_start, range_end, token, report, verify_sources, progress)
        from ..storage.storage_service import register_cache
        sources = list(snapshot['sources'])
        for path in (Path(prepared), root / 'input.json'):
            if len(sources) == 1:
                register_cache(path, 'audio', producer='timeline_mix', source=sources[0])
            else:
                register_cache(path, 'evidence', producer='timeline_mix', rebuild='multi_source')
        for leaf in ('render.log', 'render-command.json'):
            if (root / leaf).is_file():
                register_cache(root / leaf, 'log', producer='timeline_mix')
        return prepared


def _clip_sample_count_ok(decoded, wanted_ms, sample_rate):
    # AAC/MP3 seek and trim may lose a few codec frames. Short clips must
    # still supply most of their audio; a missing stream never passes.
    tolerance_ms = min(80, wanted_ms / 10)
    return decoded > 0 and decoded * 1000 >= (wanted_ms - tolerance_ms) * sample_rate


def _probe_audio_stream_tail_ms(ffmpeg, source_path, stream_index=0):
    """Return (container_duration_ms, audio_end_ms) for a source, or (None, None)."""
    from ..system.processes import run_hidden_subprocess

    ffprobe = Path(ffmpeg).with_name("ffprobe.exe" if os.name == "nt" else "ffprobe")
    if not ffprobe.is_file():
        return None, None
    try:
        proc = run_hidden_subprocess(
            [str(ffprobe), "-v", "error", "-show_entries",
             "format=duration:stream=index,codec_type,start_time,duration",
             "-of", "json", str(source_path)],
            purpose="probe audio stream duration",
            capture_output=True, text=True, timeout=15,
        )
        if proc.returncode != 0:
            return None, None
        data = json.loads(proc.stdout or "{}")
    except (OSError, ValueError, subprocess.SubprocessError):
        return None, None
    fmt_dur = (data.get("format") or {}).get("duration")
    try:
        container_ms = float(fmt_dur) * 1000.0 if fmt_dur is not None else None
    except (TypeError, ValueError):
        container_ms = None
    audio_streams = [s for s in (data.get("streams") or []) if s.get("codec_type") == "audio"]
    if not (0 <= int(stream_index) < len(audio_streams)):
        return container_ms, None
    stream = audio_streams[int(stream_index)]
    try:
        s_dur = float(stream["duration"]) * 1000.0 if stream.get("duration") is not None else None
        s_start = float(stream.get("start_time") or 0.0) * 1000.0
    except (TypeError, ValueError):
        return container_ms, None
    if s_dur is None or s_dur <= 0:
        return container_ms, None
    return container_ms, max(0.0, s_start) + s_dur


def _layer_sample_count_ok(decoded, layer, range_start, range_end, sample_rate, ffmpeg):
    """Accept full audio decode when a video container slightly outlasts its audio stream."""
    clip_start = max(range_start, layer["timeline_in_ms"])
    clip_end = min(range_end, layer["timeline_out_ms"])
    wanted_ms = clip_end - clip_start
    if _clip_sample_count_ok(decoded, wanted_ms, sample_rate):
        return True
    if decoded <= 0 or wanted_ms <= 0:
        return False
    rate = float(layer.get("playback_rate") or 1.0)
    if rate <= 0:
        return False
    source_start_ms = float(layer.get("source_in_ms", 0)) + (clip_start - layer["timeline_in_ms"]) * rate
    source_end_ms = source_start_ms + wanted_ms * rate
    container_ms, audio_end_ms = _probe_audio_stream_tail_ms(
        ffmpeg, layer["source_path"], int(layer.get("stream_index", 0)),
    )
    if container_ms is None or audio_end_ms is None:
        return False
    if source_end_ms > container_ms + 50.0 or audio_end_ms >= source_end_ms:
        return False
    available_ms = max(0.0, min(source_end_ms, audio_end_ms) - source_start_ms) / rate
    return available_ms > 0 and _clip_sample_count_ok(decoded, available_ms, sample_rate)


def _render_timeline_input(snapshot, root, ffmpeg, layers, range_start, range_end, token, report, verify_sources, progress):
    from ..exports.audio_export import MIX_SAMPLE_RATE, audio_mix_arguments
    from ..system.processes import popen_hidden_subprocess, stop_process_tree
    from ..exports.timeline_media import TIME_CONTRACT
    from ..storage.atomic_files import replace_atomic, write_text_atomic

    target, manifest = root / "timeline.wav", root / "input.json"
    expected_frames = round(snapshot["duration_ms"] * 16)
    if target.is_file() and manifest.is_file():
        try:
            prior = json.loads(manifest.read_text(encoding="utf-8"))
            with wave.open(str(target), "rb") as wav:
                valid = (wav.getnframes() == expected_frames and wav.getframerate() == 16000
                         and wav.getnchannels() == 1 and wav.getsampwidth() == 2)
            if (valid and prior.get("fingerprint") == snapshot["fingerprint"]
                    and prior.get('media_time_contract') == TIME_CONTRACT
                    and prior.get('audio_sha256') == _file_sha256(target)):
                return str(target)
        except (OSError, ValueError, wave.Error):
            pass
    duration = snapshot["duration_ms"] / 1000
    # A range run hears only [range_start, range_end) of the timeline mix.
    job = SimpleNamespace(start_seconds=range_start / 1000, duration_seconds=duration,
                          video_graph={"duration_ms": range_end})
    # Every mapped audio stream must decode. The export mixer normally omits
    # sources without audio; recognition must fail if an active clip is unreadable.
    args = audio_mix_arguments(str(ffmpeg), job, layers, require_audio=True)
    if args == ["-an"]:
        raise TimelineInputError("时间轴没有可识别的音频。", range_ms=[range_start, range_end])
    temporary = root / f"timeline-{uuid.uuid4().hex}.wav"
    command = [str(ffmpeg), "-hide_banner", "-nostdin", "-xerror", "-y", "-f", "lavfi", "-i",
               f"anullsrc=r=16000:cl=mono:d={duration:.6f}", *args,
               "-t", f"{duration:.6f}", "-ac", "1", "-ar", "16000", str(temporary)]
    write_text_atomic(root / "render-command.json", json.dumps(command, ensure_ascii=False))
    if report:
        report("queue_preparation", phase="timeline_mix", label="提取并拼接片段音频")
    expected_bytes = expected_frames * 2
    if progress is not None:
        progress(f"正在从时间轴提取识别用的音频（{_clock(duration)}）")
    try:
        # File stderr avoids a full pipe deadlock during long media decoding.
        with (root / "render.log").open("w", encoding="utf-8") as log:
            proc = popen_hidden_subprocess(command, purpose="timeline recognition audio", stdout=subprocess.DEVNULL, stderr=log)
            started = last_growth = last_report = time.monotonic()
            last_size = -1
            try:
                while True:
                    if token is not None:
                        token.raise_if_cancelled()
                    try:
                        code = proc.wait(timeout=.2)
                        break
                    except subprocess.TimeoutExpired:
                        pass
                    now = time.monotonic()
                    try:
                        size = temporary.stat().st_size
                    except OSError:
                        size = -1
                    if size != last_size:
                        last_size, last_growth = size, now
                    if now - last_growth > RENDER_STALL_SECONDS:
                        raise TimelineInputError(
                            f"提取识别音频时 {_clock(now - last_growth)} 没有任何进展（素材所在的硬盘可能休眠、断开或很忙），"
                            f"识别已停止。详情：{root / 'render.log'}",
                            elapsed_seconds=now-started, render_log=str(root / "render.log"))
                    if progress is not None and now - last_report >= PROGRESS_EVERY_SECONDS:
                        last_report = now
                        share = min(99, int(100 * max(0, size) / expected_bytes)) if expected_bytes else 0
                        progress(f"正在提取识别用的音频 {share}%（已用 {_clock(now - started)}）")
            finally:
                if proc.poll() is None:
                    stop_process_tree(proc)
        def log_tail(size):
            with (root / "render.log").open("rb") as stream:
                stream.seek(max(0, os.fstat(stream.fileno()).st_size - size))
                return stream.read().decode("utf-8", "replace")

        def failure(message, **details):
            return TimelineInputError(message, returncode=code, stderr=log_tail(12000), **details,
                                      range_ms=[range_start, range_end], layers=layers)

        if code:
            raise failure(f"时间轴音频准备失败，请查看 {root / 'render.log'}")
        counts = {int(index): int(count) for index, count in
                  re.findall(r"\[astats@asrclip(\d+) @ [^\]]+\] Number of samples: (\d+)",
                             log_tail(12000 + 256 * len(layers)))}
        for index, layer in enumerate(layers):
            wanted_ms = min(range_end, layer["timeline_out_ms"]) - max(range_start, layer["timeline_in_ms"])
            if not _layer_sample_count_ok(counts.get(index, 0), layer, range_start, range_end, MIX_SAMPLE_RATE, ffmpeg):
                raise failure("有时间轴片段音频未完整解码，已停止识别。",
                              layer_index=index, wanted_ms=wanted_ms, decoded_samples=counts.get(index, 0),
                              measured_sample_rate=MIX_SAMPLE_RATE)
        try:
            with wave.open(str(temporary), "rb") as wav:
                valid = (wav.getnframes() == expected_frames and wav.getframerate() == 16000
                         and wav.getnchannels() == 1 and wav.getsampwidth() == 2
                         and temporary.stat().st_size >= expected_frames * 2 + 44)
            if not valid:
                raise failure("时间轴音频格式或样本数与剪辑快照不一致，已停止识别。")
        except (OSError, EOFError, wave.Error) as exc:
            raise failure("时间轴音频无法读取，已停止识别。") from exc
        verify_sources()
        if token is not None:
            token.raise_if_cancelled()
        public = {k: v for k, v in snapshot.items() if k != "project"}
        public.update(input_path=str(target), sample_rate=16000, channels=1,
                      frames=expected_frames, time_domain="timeline", audio_sha256=_file_sha256(temporary),
                      rendered_audio_segments=layers, project_range_ms=[range_start, range_end])
        replace_atomic(temporary, target)
        write_text_atomic(manifest, json.dumps(public, ensure_ascii=False, indent=2))
        return str(target)
    finally:
        temporary.unlink(missing_ok=True)


def _file_sha256(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def attach_timeline_result(result, snapshot):
    """Return an independent result project without changing source data."""
    from ..projects.studio_project import SubtitleProject
    captured = SubtitleProject.from_dict(copy.deepcopy(snapshot["project"]))
    # A new recognition project owns a different set of caption identities.
    # Its source still retains the complete branch graph and Rust anchor.
    from ..projects.studio_revisions import EDIT_JOURNAL_KEY
    if (os.environ.get('TWOBYTE_UNIFIED_STUDIO')=='1' or
            'rust_anchor_v1' in (captured.studio_state.get(EDIT_JOURNAL_KEY) or {})):
        captured.studio_state.pop(EDIT_JOURNAL_KEY,None)
    original = captured.to_dict()
    if not result.cues:
        captured.project_id = uuid.uuid4().hex
        captured.report_path = result.report_path
        captured.generation_metadata['last_empty_recognition'] = copy.deepcopy(result.generation_metadata)
        if result.generation_metadata.get('transcript_acceptance'):
            captured.generation_metadata['transcript_acceptance'] = copy.deepcopy(result.generation_metadata['transcript_acceptance'])
        return captured
    captured.project_id = uuid.uuid4().hex
    captured.studio_state["project_name"] = f"{Path(snapshot.get('project_path') or '时间轴').stem} · 识别结果"
    captured.studio_state["project_name_automatic"] = True
    captured.studio_state["project_name_origin"] = {"kind": "recognition_result", "parent": Path(snapshot.get("project_path") or "").stem}
    if snapshot.get("range_ms"):
        return _attach_range_result(captured, result, snapshot)
    # A full run allocates fresh cue ids; an old id such as '1' does not
    # authorize inheriting its translation, language or word receipts.
    original_caption_metadata={key:copy.deepcopy(captured.generation_metadata[key])
        for key in _FULL_RESULT_CAPTION_METADATA if key in captured.generation_metadata}
    for key in _FULL_RESULT_CAPTION_METADATA:captured.generation_metadata.pop(key,None)
    captured.cues = result.cues
    # These cues are a new recognition result. Anonymous ids cannot inherit
    # the previous task's host identity or hidden-track state.
    captured.speakers = copy.deepcopy(result.speakers)
    speaker_ids = [s.id for s in captured.speakers]
    order = result.studio_state.get('speaker_track_order', [])
    captured.studio_state['speaker_track_order'] = list(dict.fromkeys(
        [sid for sid in order if sid in speaker_ids] + speaker_ids))
    captured.studio_state['subtitle_track_visibility'] = copy.deepcopy(
        result.studio_state.get('subtitle_track_visibility', {}))
    # Speaker roles belong to the new result's speakers, never the old ones.
    if result.studio_state.get('speaker_roles'):
        captured.studio_state['speaker_roles'] = copy.deepcopy(result.studio_state['speaker_roles'])
    else:
        captured.studio_state.pop('speaker_roles', None)
    # Cuts noted for somebody the old result had ignored; the new captions were heard after them.
    from ..timeline.set_aside_captions import KEY as SET_ASIDE_EDITS
    captured.studio_state.pop(SET_ASIDE_EDITS, None)
    if captured.studio_state.get('last_selected_cue') not in {c.id for c in result.cues}:
        captured.studio_state.pop('last_selected_cue', None)
    captured.generation_metadata.pop('speaker_recovery_error', None)
    captured.asr_evidence = result.asr_evidence
    captured.report_path = result.report_path
    captured.original_outputs = copy.deepcopy(result.original_outputs)
    captured.generation_metadata = {**captured.generation_metadata, **result.generation_metadata,
        "timeline_recognition": {"fingerprint": snapshot["fingerprint"],
            "request_fingerprint": snapshot.get("request_fingerprint") or snapshot["fingerprint"],
            "media_time_contract": snapshot.get('media_time_contract', 'legacy-v1'),
            "media_timebases": copy.deepcopy(snapshot.get('media_timebases', {})),
            "source_project_id": snapshot["project_id"],
            "source_project_path": snapshot["project_path"],
            "source_project_revision": snapshot["project_revision"],
            "duration_ms": snapshot["duration_ms"], "sequence": snapshot["sequence"],
            "cue_ids": [cue.id for cue in result.cues],
            "original_cues": original["cues"], "original_speakers": original["speakers"],
            "caption_metadata_keys": list(_FULL_RESULT_CAPTION_METADATA),
            "original_caption_metadata": original_caption_metadata,
            "original_asr_evidence": copy.deepcopy(original.get("asr_evidence",{}))}}
    from ..timeline.caption_source_receipts import initialize_recognition_receipts
    prior_domain = captured.render_settings.get('_cue_domain')
    initialize_recognition_receipts(captured, result)
    if prior_domain != 'timeline' and not snapshot.get('audio_source'):
        # An old caller can still request a source-clock view of this fresh
        # result before Studio reopens it. This is a runtime capability only:
        # the saved timeline and its word records must agree on their clock.
        captured._source_projection_for_result = captured.project_id
    return captured


class ResultAdoptionRefused(ValueError):
    """The result stays an independent project; the message says why."""


def adoptable_result_path(result_path, snapshot):
    """True for the one result project of a full run started from ``snapshot``'s project.

    A range run is spliced into the open project elsewhere; each picked audio
    track of a multi-track run has its own result under ``lanes/``.
    """
    if not snapshot or snapshot.get("range_ms") or not snapshot.get("project_path"):
        return False
    try:
        result, original = Path(result_path).resolve(), Path(snapshot["project_path"]).resolve()
    except OSError:
        return False
    return (result.is_file() and original.is_file() and result != original
            and result.parent.parent == original.parent / "recognition-results")


def adopt_timeline_result(result_path, snapshot, *, merge_saved=None, studio=None, delivery=None):
    """Write a full run's result back into the project it was started from.

    2026-12-08 (user): recognizing from an open project left two projects in
    the library, 「原工程」 and 「原工程 · 识别结果」. The run still delivers
    its independent result first. The caller (GUI thread) has established that
    the source project was not changed during the run - in memory and on disk -
    and calls this: the result takes the source project's id, creation time and
    name, is written to the source project's file (``save_project`` keeps the
    previous copy), and the independent result folder and its library record
    are removed. Returns ``(project_path, reference)`` for the reopen.

    Raises ``ResultAdoptionRefused`` before anything is written when the result
    cannot be adopted; the independent result then stays as delivered.
    """
    import shutil
    from ..projects.studio_project import adopt_recent_project_result, load_project, save_project
    from .recognition_result import committed_result_reference, stamp_result
    if not adoptable_result_path(result_path, snapshot):
        raise ResultAdoptionRefused("不是这次整片识别的独立结果")
    result_path, original_path = Path(result_path).resolve(), Path(snapshot["project_path"]).resolve()
    from ..projects.studio_revisions import EDIT_JOURNAL_KEY
    source_graph=((snapshot.get('project') or {}).get('studio_state') or {}).get(EDIT_JOURNAL_KEY) or {}
    bound=os.environ.get('TWOBYTE_UNIFIED_STUDIO')=='1' or 'rust_anchor_v1' in source_graph
    if bound and studio is None:
        raise ResultAdoptionRefused('需要在已绑定的源工程中提交识别结果。独立结果已保留。')
    project = load_project(result_path)
    origin = (project.generation_metadata.get("timeline_recognition") or {})
    if origin.get("source_project_id") != snapshot.get("project_id"):
        raise ResultAdoptionRefused("识别结果不属于当前工程")
    stamp = dict(project.generation_metadata.get("recognition_result") or {})
    identity = copy.deepcopy(project.generation_metadata.get("media_identity") or {})
    if not stamp.get("job_id") or not identity.get("fingerprint"):
        raise ResultAdoptionRefused("识别结果缺少交付记录")
    if bound:
        from .recognition_result import verify_result_reference
        # The run's own process adds what it measured in the sources and digests the input again: only the
        # fingerprint of the request can be the one this window sent (2026-12-31, the range run did this already).
        if (not snapshot.get('fingerprint') or not snapshot.get('project_revision')
                or (origin.get('request_fingerprint') or origin.get('fingerprint'))!=snapshot['fingerprint']
                or origin.get('source_project_revision')!=snapshot['project_revision']
                or not origin.get('source_project_path')
                or Path(origin['source_project_path']).resolve()!=original_path):
            raise ResultAdoptionRefused('识别来源、版本或时间轴已改变')
        if delivery is not None:
            verify_result_reference(delivery,project=project,project_path=result_path)
        verify_result_reference(dict(stamp,scope='delivery'),project=project,project_path=result_path)
    # Bring externally stored evidence into memory before its folder goes away.
    project.asr_evidence  # noqa: B018 - the property reads the side file once
    if merge_saved is not None:
        saved = load_project(original_path)
        if saved.project_id != snapshot["project_id"]:
            raise ResultAdoptionRefused("磁盘工程已更换")
        # The captions go into what is on disk now, with the cuts and settings made since the run began.
        source_graph = saved.studio_state.get(EDIT_JOURNAL_KEY) or {}
        merge_saved(saved, project)
        project = saved
    source = snapshot.get("project") or {}
    source_state = source.get("studio_state") or {}
    project.project_id = str(snapshot["project_id"])
    if source.get("created_at"):
        project.created_at = str(source["created_at"])
    for key in (() if merge_saved else ("project_name", "project_name_automatic", "project_name_origin")):
        if key in source_state:
            project.studio_state[key] = copy.deepcopy(source_state[key])
        else:
            project.studio_state.pop(key, None)
    project.generation_metadata["timeline_recognition"]["written_to_source_project"] = True
    stamp_result(project, original_path, job_id=stamp["job_id"], media_identity=identity)
    if bound:
        from ..projects.durable_proposal import adopt_result
        reference=dict(project.generation_metadata['recognition_result'])
        verify_result_reference(reference,project=project,project_path=original_path)
        adopt_result(studio,original_path,project,source_graph)
        # Keep the separate delivery until an independent reopen proves that
        # the checkpoint and all of its attachments are portable.
        adopt_recent_project_result(original_path,result_path,cue_count=len(project.cues))
        return str(original_path),reference
    for folder, names in (("subtitles", ("transcript.txt", "master.srt", "analysis_transcript.txt", "analysis.srt")),
                          ("reports", ("task-report.json",))):
        for name in names:
            delivered = result_path.parent / folder / name
            if delivered.is_file():
                (original_path.parent / folder).mkdir(parents=True, exist_ok=True)
                shutil.copy2(delivered, original_path.parent / folder / name)
    save_project(project, original_path, compact=True, owned=True, cooperative=False)
    reference = committed_result_reference(project, original_path)
    adopt_recent_project_result(original_path, result_path, cue_count=len(project.cues))
    # Only this run's own folder, created minutes ago under the project's
    # ``recognition-results``; never a path taken from the result's contents.
    shutil.rmtree(result_path.parent, ignore_errors=True)
    try:
        result_path.parent.parent.rmdir()
    except OSError:
        pass  # other runs' results are still there
    return str(original_path), reference


# Metadata about the captions and speakers themselves: a range run's values
# describe its own anonymous result, so the captured project keeps its own.
_RANGE_KEPT_METADATA = ("translations", "translation_records", "speaker_names", "asr_cue_states",
                        "asr_replacement_mapping", "cue_forced_alignment", "speaker_recovery",
                        "speaker_recovery_error", "transcript_acceptance", "speech_coverage")


_FULL_RESULT_CAPTION_METADATA=(*_RANGE_KEPT_METADATA,"language","subtitle_output",
    "subtitle_punctuation","analysis_transcript","segmentation_source_spans")


def _attach_range_result(captured, result, snapshot):
    """2026-10-25 (只重新识别这一段): the captured project with only the range replaced.

    The written result is the whole captured project with the range's new
    captions spliced in, which is also what the Studio's undoable
    replacement produces from it; speakers, styles, the edit and every caption
    outside the range stay as captured. ``timeline_recognition["range"]``
    names the new captions for the Studio.
    """
    from .range_recognition import apply_plan, cue_signature, history_entry, range_payload, splice_range
    start, end = (int(value) for value in snapshot["range_ms"])
    # The incoming lyric receipt uses the window's clock, not the document's.
    # The mapped rows are kept with this splice in range_recognitions.
    kept_keys = (*_RANGE_KEPT_METADATA, "background_lyrics")
    kept = {key: copy.deepcopy(captured.generation_metadata[key])
            for key in kept_keys if key in captured.generation_metadata}
    metadata = {**captured.generation_metadata, **result.generation_metadata}
    for key in kept_keys:
        metadata.pop(key, None)
    metadata.update(kept)
    if 'speech_coverage' not in kept and result.generation_metadata.get('speech_coverage'):
        metadata['speech_coverage'] = copy.deepcopy(result.generation_metadata['speech_coverage'])
    captured.report_path = result.report_path
    captured.original_outputs = copy.deepcopy(result.original_outputs)
    info = {"fingerprint": snapshot["fingerprint"],
            "request_fingerprint": snapshot.get("request_fingerprint") or snapshot["fingerprint"],
            "media_time_contract": snapshot.get('media_time_contract', 'legacy-v1'),
            "media_timebases": copy.deepcopy(snapshot.get('media_timebases', {})),
            "source_project_id": snapshot["project_id"],
            "source_project_path": snapshot["project_path"],
            "source_project_revision": snapshot["project_revision"],
            "duration_ms": snapshot["duration_ms"], "sequence": snapshot["sequence"],
            "range_ms": [start, end]}
    captured.generation_metadata = {**metadata, "timeline_recognition": info}
    # Input fingerprints repeat on a retry. Speaker labels belong to this
    # result task, so use its persistent project identity as well.
    import hashlib
    task = str(result.generation_metadata.get('job_id') or result.project_id)
    prefix = 'range-' + hashlib.sha256(task.encode('utf8')).hexdigest()[:12]
    payload = range_payload(result, start, end, prefix=prefix, span_project=captured)
    plan = splice_range(captured, (start, end), payload, foreign_speakers=True)
    if result.generation_metadata.get('transcript_acceptance'):
        from .language_recovery_project import inherit_range_appearance
        inherit_range_appearance(captured, plan)
    info["cue_ids"] = list(plan.inserted_ids)
    info["range"] = {"window_ms": [start, end], "requested_ms": list(snapshot.get("requested_range_ms") or (start, end)),
                     "cue_ids": list(plan.inserted_ids), "replaced_cue_ids": list(plan.removed_ids),
                     "replaced_signature": cue_signature(captured, plan.removed_ids),
                     "speaker_map": dict(plan.speaker_map),
                     "speaker_identity_policy": "task-scoped-unconfirmed",
                     "speaker_task_id": task}
    apply_plan(captured, plan, history_entry(plan, snapshot.get("requested_range_ms"),
                                             fingerprint=snapshot["fingerprint"]))
    if captured.studio_state.get('last_selected_cue') not in {c.id for c in captured.cues}:
        captured.studio_state.pop('last_selected_cue', None)
    return captured


def matching_recognition_segments(current, previous, old):
    """Match an instance and its split descendants, never just a filename.

    Legacy splits lack ancestry. Recover only unchanged affine pieces inside
    exactly one captured instance; never guess moved or ambiguous pieces.
    """
    known = {s['id'] for s in previous}
    for seg in current.segments:
        if seg.source_path != old['source_path']:
            continue
        if seg.id == old['id'] or old['id'] in current.segment_lineage.get(seg.id, []):
            yield seg
            continue
        if seg.id in known or seg.id in current.segment_lineage:
            continue
        candidates = []
        for origin in previous:
            if origin['source_path'] != seg.source_path:
                continue
            rate = (origin['source_out_ms']-origin['source_in_ms']) / max(1,origin['timeline_out_ms']-origin['timeline_in_ms'])
            if rate <= 0 or not (origin['source_in_ms'] <= seg.source_in_ms < seg.source_out_ms <= origin['source_out_ms']):
                continue
            a = origin['timeline_in_ms']+(seg.source_in_ms-origin['source_in_ms'])/rate
            b = origin['timeline_in_ms']+(seg.source_out_ms-origin['source_in_ms'])/rate
            if abs(a-seg.timeline_in_ms) <= 1 and abs(b-seg.timeline_out_ms) <= 1:
                candidates.append(origin['id'])
        if candidates == [old['id']]:
            yield seg


def project_recognized_cues(project, *, domain):
    """Map snapshot-local cues through the current sequence (including rate).

    Instance IDs take precedence over source ranges, so a repeated source is
    never multiplied merely because it appears twice in the captured edit.
    """
    from ..timeline.studio_edit_sequence import caption_projection_sequence
    info = project.generation_metadata.get("timeline_recognition")
    if not info:
        return None
    current = caption_projection_sequence(project)
    previous = info["sequence"].get("segments", [])
    fields = ("id", "source_path", "source_in_ms", "source_out_ms", "timeline_in_ms", "timeline_out_ms")
    same_mapping = [tuple(getattr(s,k) for k in fields) for s in current.segments] == [
        tuple(s[k] for k in fields) for s in previous]
    if domain == "timeline" and same_mapping:
        # A cue crossing a cut already has valid task time. Splitting it into
        # two copies would repeat the whole text and inflate export counts.
        return sorted(copy.deepcopy(project.cues),key=lambda c:(c.start_ms,c.end_ms,c.id))
    output = []
    owners = {}
    for cue in project.cues:
        # Cues authored in the result project share its captured timeline.
        uncovered = [(cue.start_ms, cue.end_ms)]
        for old in previous:
            a, b = max(cue.start_ms, old["timeline_in_ms"]), min(cue.end_ms, old["timeline_out_ms"])
            if b <= a:
                continue
            uncovered = [(left, right) for x, y in uncovered
                         for left, right in ((x, min(y, a)), (max(x, b), y)) if right > left]
            old_rate = (old["source_out_ms"]-old["source_in_ms"])/max(1,old["timeline_out_ms"]-old["timeline_in_ms"])
            sa = old["source_in_ms"]+(a-old["timeline_in_ms"])*old_rate
            sb = old["source_in_ms"]+(b-old["timeline_in_ms"])*old_rate
            for seg in matching_recognition_segments(current, previous, old):
                left, right = max(sa, seg.source_in_ms), min(sb, seg.source_out_ms)
                if right <= left:
                    continue
                rate = seg.source_duration_ms/max(1, seg.duration_ms)
                item = copy.deepcopy(cue)
                item.id = f"{cue.id}#{seg.id}"
                if domain == "source":
                    item.start_ms, item.end_ms = round(left), round(right)
                else:
                    item.start_ms = round(seg.timeline_in_ms+(left-seg.source_in_ms)/rate)
                    item.end_ms = round(seg.timeline_in_ms+(right-seg.source_in_ms)/rate)
                output.append(item)
                owners[id(item)] = cue.id
        # Preserve every part outside the captured V1 coverage, including the
        # independent tail of a cue crossing a V1 boundary. No ownership can
        # be inferred for these pieces from a primary-video-only snapshot.
        for index, (a, b) in enumerate(uncovered):
            item = copy.deepcopy(cue)
            item.start_ms, item.end_ms = a, b
            item.id = cue.id if (a, b) == (cue.start_ms, cue.end_ms) else f'{cue.id}#gap-{index}'
            output.append(item)
            owners[id(item)] = cue.id
    # A pure cut must not restart a crossing sentence at the cut. Join only
    # contiguous fragments of one canonical cue; never rewrite authored data.
    grouped = {}
    for item in output:
        grouped.setdefault(owners[id(item)], []).append(item)
    joined = []
    originals = {c.id:c for c in project.cues}
    for canonical_id, pieces in grouped.items():
        merged = []
        for item in sorted(pieces, key=lambda c:(c.start_ms,c.end_ms,c.id)):
            if merged and item.start_ms <= merged[-1].end_ms + 1:
                merged[-1].end_ms = max(merged[-1].end_ms, item.end_ms)
            elif not any(p.start_ms == item.start_ms and p.end_ms == item.end_ms for p in merged):
                merged.append(item)
        original = originals[canonical_id]
        if domain == 'timeline' and len(merged) == 1 and (merged[0].start_ms,merged[0].end_ms) == (original.start_ms,original.end_ms):
            merged[0].id = original.id
        joined.extend(merged)
    return sorted(joined, key=lambda c: (c.start_ms, c.end_ms, c.id))
