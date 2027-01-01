"""Opt-in additions to fresh recognition deliveries. No work at import time."""
from __future__ import annotations

from collections import defaultdict
from pathlib import Path
import os


def enabled() -> bool:
    return os.environ.get("TWOBYTEASR_ASR_NEXTGEN") == "1"


def voice_bank():
    from ..runtime_paths import user_data_root
    from .speaker_vault import SpeakerVault
    if not enabled():
        raise RuntimeError("next-generation ASR is disabled")
    return SpeakerVault(Path(user_data_root()) / "asr-nextgen" / "voices.sqlite3",
                        model="ecapa-v1", candidate_threshold=.45, margin=.08)


def bound_series(project):
    return str((project.studio_state.get("series_binding") or {}).get("series_id") or "")


def _series_scope(project, profiles):
    explicit = bound_series(project)
    if explicit or not any(p.series for p in profiles):
        return explicit
    from ..projects.series_guess import media_folder, known_episodes
    from ..projects.series_store import SeriesStore
    folder = media_folder(project.media.path)
    # Only an unambiguous folder observed in a prior *bound* episode. Never
    # assume the most recent series, a similar title or an arbitrary S00.
    ids = {s.id for s in SeriesStore().list() if folder and any(
        os.path.normcase(r["folder"]) == folder for r in known_episodes(s))}
    return next(iter(ids)) if len(ids) == 1 else ""


def _raw_activity(project):
    """Only measured, local-to-this-source ASR rows, never the current display or LLM text."""
    from .asr_source_evidence import independent_model
    from .speaker_vault_audio import Activity

    for ref, data in project.asr_evidence.items():
        if not isinstance(data, dict) or not isinstance(ref, str) or not ref.startswith("segment:"):
            continue
        label = data.get("speaker_id")
        lo, hi = data.get("start_ms"), data.get("end_ms")
        score = data.get("confidence")
        source = str(data.get("primary_source") or "").removesuffix("-primary")
        if (not isinstance(label, str) or not label.strip() or label != label.strip()
                or label in {"UNASSIGNED", "SUBTITLES", "GAME_BACKGROUND"}
                or type(lo) is not int or type(hi) is not int or not 0 <= lo < hi <= project.media.duration_ms
                or type(score) not in (int, float) or not .50 <= score <= 1.
                or not independent_model(source)):
            continue
        yield ref, Activity(lo / 1000, hi / 1000, label, float(score))


def _original_clock(project):
    """Restrict raw activity to an uncut, unretimed, single-source timeline mix."""
    from ..projects.document_read import read_fields
    from ..timeline.studio_edit_sequence import sequence_of
    from ..playback.audio_graph import capture_audio_graph

    seq = sequence_of(project)
    graph = capture_audio_graph(project)
    if len(seq.segments) != 1 or len(graph["segments"]) != 1 or len(project.media_pool) != 1:
        return False
    segment, sound = seq.segments[0], graph["segments"][0]
    duration = project.media.duration_ms
    path = Path(project.media.path).resolve()
    identity = read_fields(project, "generation_metadata").get("media_identity") or {}
    stream = (identity.get("selection") or {}).get("audio_stream", 0)
    return (sound.get("stream_index") == stream and duration > 0 and segment.source_in_ms == segment.timeline_in_ms == 0
            and segment.source_out_ms == segment.timeline_out_ms == duration
            and Path(segment.source_path).resolve() == path == Path(sound["source_path"]).resolve()
            and sound["source_in_ms"] == sound["timeline_in_ms"] == 0
            and sound["source_out_ms"] == sound["timeline_out_ms"] == duration
            and sound.get("playback_rate", 1) == 1 and not sound.get("speed_curve")
            and not graph.get("clip_transitions"))


def _regions(project):
    """Exclude evidence-only overlaps from clean samples. Never guess the clock of a recut."""
    raw = list(_raw_activity(project))
    usable = bool(raw and _original_clock(project))
    samples, overlaps = _solo_ranges(project, extra=(row for _, row in raw) if usable else ())
    return samples, overlaps, bool(raw and not usable)


def _solo_ranges(project, *, wanted=None, extra=()):
    """Longest exclusive speech first, at most 12 s per person, bounded seeks."""
    from .speaker_vault_audio import activity_spans
    from ..timeline.studio_edit_sequence import projected_cues, timeline_duration_ms
    rows = [*projected_cues(project), *extra]
    spans = activity_spans(rows, 1000, timeline_duration_ms(project))
    grouped = []
    for a, b, active in spans:
        pair = tuple(sorted(active))
        if grouped and grouped[-1][1:] == (a, pair):
            a = grouped.pop()[0]
        grouped.append((a, b, pair))
    by_speaker, overlaps = defaultdict(list), []
    for a, b, pair in grouped:
        if len(pair) == 2 and b - a >= 180:
            overlaps.append((a, b, *pair))
        if len(pair) == 1 and (wanted is None or pair[0] in wanted):
            by_speaker[pair[0]].append((a, b))
    samples = []
    for label, ranges in by_speaker.items():
        remaining = 12000
        for a, b in sorted(ranges, key=lambda r: r[0] - r[1])[:6]:
            n = min(b - a - 80, remaining)
            if n < 600:
                break
            samples.append({"speaker": label, "start": (a + 40) / 1000, "end": (a + 40 + n) / 1000})
            remaining -= n
    return samples, overlaps


def voice_features(samples, parts, embedder):
    import numpy as np
    from .speaker_vault_audio import embed_batch

    solos = defaultdict(list)
    for sample, pcm in zip(samples, parts, strict=True):
        if len(pcm) >= 9600 and np.isfinite(pcm).all() and np.mean(pcm ** 2) > 1.e-7:
            solos[sample["speaker"]].append(pcm)
    if not solos:
        return {}
    batch = [np.concatenate(rows) for rows in solos.values()]
    return dict(zip(solos, embed_batch(embedder, batch, 16000), strict=True))


def _match_new(project, info):
    from .live_media import read_window
    from .speaker_vault import EcapaEmbedder, apply_speaker_matches

    samples, overlaps, uncertain = _regions(project)
    if overlaps:
        info["overlap_ranges"] = overlaps
    if uncertain:
        info["voice_error"] = "uncertain_audio_clock"
        return
    bank = voice_bank()
    profiles = bank.profiles()
    if not profiles or not samples:
        return
    scope = _series_scope(project, profiles)
    if not any(not p.series or p.series == scope for p in profiles):
        return
    path = Path(project.media.path)
    stat = path.stat()
    identity = project.generation_metadata.get("media_identity") or {}
    selection = identity.get("selection") or {}
    parts = []
    for sample in samples:
        start = round(sample["start"] * 16000)
        count = round((sample["end"] - sample["start"]) * 16000)
        window = read_window(path, stat.st_size, start, count, audio_index=int(selection.get("audio_stream", 0)),
                             home_selection=selection)
        if window.damaged_tail:
            raise ValueError("bad voice sample")
        parts.append(window.pcm)
    current = path.stat()
    if (stat.st_ino, stat.st_size, stat.st_mtime_ns) != (current.st_ino, current.st_size, current.st_mtime_ns):
        raise ValueError("voice source changed")
    probes = voice_features(samples, parts, EcapaEmbedder.local())
    matches = bank.identify_vectors(probes, series=scope)
    apply_speaker_matches(project, matches)
    info["voices"] = {sid: {"key": m.profile.key, "status": m.status, "score": round(m.score, 5)}
                      for sid, m in matches.items() if m.profile}


def enrich_new_project(project):
    """Only called on a new, unedited home result, before its first save."""
    if not enabled() or not project.cues:
        return
    info = {}
    try:
        _match_new(project, info)
    except Exception as error:
        # Model availability and damaged optional stores cannot suppress a
        # completed transcript. Do not copy worker logs into a project.
        info["voice_error"] = type(error).__name__
    if project.media.width and project.media.height:
        from .run_context import get_runtime_context
        from .service import CancelledError
        token = getattr(get_runtime_context(), "cancellation_token", None)
        try:
            from .nextgen_picture import delivery_review
            info["picture"] = delivery_review(project, cancelled=lambda: bool(token and token.is_cancelled))
        except (CancelledError, InterruptedError):
            raise CancelledError("任务已取消") from None
        except Exception as error:
            info["picture_error"] = type(error).__name__
    if info:
        project.generation_metadata["asr_nextgen"] = info
