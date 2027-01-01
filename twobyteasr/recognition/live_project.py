"""Convert immutable recording windows to the existing Studio project schema."""
from __future__ import annotations

from dataclasses import asdict
import hashlib
from typing import Iterable

from ..i18n import tr
from ..projects.studio_project import (MediaAsset, StudioCue, StudioMedia, StudioSpeaker,
                                       SubtitleProject, VideoClip, VideoTrack)
from ..timeline.studio_edit_sequence import EditSequence, TimelineMarker, VideoSegment
from .live_acoustics import acoustic_curve
from .live_media import RATE
from .transcript_data import SpeechSegment

EVENT_LABELS = {"surge": "音量骤升", "rapid": "语速激增", "laugh": "疑似笑声", "scream": "疑似尖叫"}


def window_record(pcm, segments: list[SpeechSegment], matches, *, start_ms: int, index: int,
                  previous_db: float | None):
    """A complete batch fits one SQLite commit. Never persist biometric vectors."""
    duration = len(pcm) / RATE
    curve = acoustic_curve(pcm, segments, offset_ms=start_ms, previous_db=previous_db)
    rows = []
    for pos, segment in enumerate(segments):
        if not 0 <= segment.start < segment.end <= duration + .05:
            raise ValueError("ASR interval outside the recording window")
        if not segment.text.strip():
            continue
        lo = round(1000 * segment.start)
        hi = round(1000 * min(duration, segment.end))
        if hi <= lo:
            raise ValueError("empty ASR interval")
        local_id = segment.speaker or "S00"
        match = matches.get(local_id)
        # A diarizer's numbering starts over with every independent ASR call.
        label = f"live-{index}-{local_id}"
        if ((not match or match.status == "unknown") and local_id == "S00"
                and all(s.speaker == "S00" for s in segments)):
            label = "S00"  # undiarized main lane, no identity inferred
        known = {}
        review = {}
        if match and match.profile:
            profile = match.profile
            if match.status in ("auto", "confirmed"):
                label = "voice-" + hashlib.sha256(profile.key.encode("utf-8")).hexdigest()[:16]
                known = {"name": profile.name, "color": profile.color, "style_id": profile.style_id,
                         "preset": profile.preset}
            elif match.status == "candidate":
                review = {"key": profile.key, "score": round(float(match.score), 5)}
        words = []
        for word in segment.words or ():
            if isinstance(word, dict):
                a = word["start_ms"] if "start_ms" in word else word["start"] * 1000
                b = word["end_ms"] if "end_ms" in word else word["end"] * 1000
                text = str(word.get("text") or word.get("word") or "")
            else:
                a, b, text = word.start * 1000, word.end * 1000, word.text
            a, b = max(0, round(a)), min(round(duration * 1000), round(b))
            if text and b > a:
                words.append({"start_ms": start_ms + a, "end_ms": start_ms + b, "text": text})
        rows.append({
            "id": f"live-{index}-{pos}", "start_ms": start_ms + lo, "end_ms": start_ms + hi,
            "text": segment.text, "speaker_id": label, "local_speaker": local_id,
            "confidence": float(segment.confidence), "primary_source": segment.primary_source,
            "words": words, "profile": known, "review": review,
        })
    return {"rows": rows, "curve": [asdict(p) for p in curve]}


def build_project(state: dict, windows: Iterable[dict], *, final: bool) -> SubtitleProject:
    """Keep segment sources separate, with continuous video, audio and caption clocks."""
    parts = [p for p in state["parts"] if p["duration_ms"] > 0]
    if not parts:
        raise ValueError("empty recording")
    assets, clips, segments = [], [], []
    for i, part in enumerate(parts):
        duration, offset = part["duration_ms"], part["offset_ms"]
        media = StudioMedia(part["path"], duration_ms=duration, width=part["width"], height=part["height"])
        media.validate()
        if not i:
            primary = media
        asset = MediaAsset.from_legacy(media)
        assets.append(asset)
        clips.append(VideoClip(f"live-{i}", asset.asset_id, 0, duration, offset, offset + duration))
        segments.append(VideoSegment(f"live-{i}", media.path, 0, duration, offset, offset + duration))
    sequence = EditSequence(source_path=primary.path, source_duration_ms=primary.duration_ms,
                            video_track_locked=False, segments=segments)
    cues, speakers, evidence, curve, review, last = [], {}, {}, [], {}, {}
    for window in windows:
        for row in window["rows"]:
            ref = "segment:" + row["id"]
            if final:
                evidence[ref] = {k: v for k, v in row.items() if k not in {"profile", "review", "id"}}
            sid, profile = row["speaker_id"], row["profile"]
            style_id = profile.get("style_id") or "default"
            if sid not in speakers:
                speakers[sid] = StudioSpeaker(sid, name=profile.get("name", ""),
                                               color=profile.get("color", ""), style_id=style_id)
            if row["review"]:
                review[sid] = row["review"]
            color = profile.get("color")
            appearance = dict(profile.get("preset") or {})
            if color:
                appearance["primary_color"] = color
            cues.append(StudioCue(row["id"], row["start_ms"], row["end_ms"], row["text"],
                                  speaker_id=sid, style_id=style_id, evidence_refs=[ref] if final else [],
                                  appearance_override=appearance))
        for point in window["curve"]:
            at = point["at_ms"]
            if final:
                curve.append(point)
            for kind in point["events"]:
                if at - last.get(kind, -3000) >= 2500:
                    sequence.markers.append(TimelineMarker(f"live-{kind}-{at}", at,
                                                           tr(EVENT_LABELS[kind]), "live-" + kind))
                    last[kind] = at
    cues.sort(key=lambda cue: (cue.start_ms, cue.end_ms, cue.id))
    series = state["settings"]["series"]
    project = SubtitleProject(
        studio_state={"series_binding": {"series_id": series}} if series else {},
        media=primary, media_pool=assets, video_tracks=[VideoTrack("V1", "V1", clips)],
        project_id=state["project_id"] if final else state["draft_id"], edit_sequence=sequence.to_dict(),
        cues=cues, speakers=list(speakers.values()), asr_evidence=evidence,
        render_settings={"_cue_domain": "timeline"},
        generation_metadata={"live_ingest": {
            "complete": final, "chunk_count": state["count"], "audio_index": state["settings"]["audio_index"],
            "duration_ms": state["duration_ms"], "curve": curve, "speaker_review": review,
            "backend": state["backend"], "voice_warning": state.get("voice_warning", ""),
        }},
    )
    # Only refer to installed styles. A live project is created from scratch.
    available = {style.id for style in project.styles}
    for item in [*project.speakers, *project.cues]:
        if item.style_id not in available:
            item.style_id = "default"
    project.validate()
    if state["settings"]["audio_index"]:
        for track in project.audio_tracks:
            # stream_ordinal is reserved for follower lanes. The primary
            # linked track stores its selection per clip.
            for clip in track.clips:
                clip.stream_index = state["settings"]["audio_index"]
    if final:
        from ..caption_style.subtitle_stacking import initialize_project_layout
        initialize_project_layout(project)
    return project
