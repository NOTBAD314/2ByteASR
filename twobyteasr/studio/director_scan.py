"""Local scene evidence: one frozen timeline, one mix, one visible picture scan."""
from __future__ import annotations

from dataclasses import dataclass, replace
import hashlib
from pathlib import Path

from ..projects.document_read import read_cues, read_fields
from ..recognition.live_acoustics import acoustic_curve
from ..recognition.nextgen_audio import read_floats, timeline_audio
from ..recognition.nextgen_delivery import enabled
from ..recognition.nextgen_picture import PictureSuggestion, picture_suggestions
from ..recognition.service import CancellationToken, CancelledError
from ..recognition.transcript_data import SpeechSegment
from ..recognition.visual_context import picture_spans
from ..recognition.visual_glossary_bridge import VisualGlossary, analyze_project
from ..subtitle_rules.multimodal_context import VisualContext
from ..timeline.studio_edit_sequence import projected_cues, sequence_of, timeline_duration_ms
from .director_agent import SceneDossier, compile_dossier
from .studio_reasr import protected_reasr_ids
from .studio_text_tools import locked_tracks


@dataclass(frozen=True)
class DirectorScan:
    revision: str
    dossier: SceneDossier
    context: VisualContext
    glossary: VisualGlossary
    picture: tuple[PictureSuggestion, ...]
    previews: dict[int, bytes]
    sound: bool


def _sources(project):
    rows = []
    for path in sorted({asset.canonical_source for asset in project.media_pool}):
        try:
            stat = Path(path).stat() if path else None
        except OSError:
            stat = None
        rows.append((path, (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns) if stat else None))
    return rows


def project_key(project) -> str:
    """Detect late results even after a direct, non-command edit. Exclude playhead and selection."""
    from ..playback.audio_graph import capture_audio_graph

    state = read_fields(project, "studio_state")
    meta = read_fields(project, "generation_metadata")
    seq = sequence_of(project)
    digest = hashlib.sha256()

    def record(value):
        digest.update(repr(value).encode("utf8", "replace"))
        digest.update(b"\x00")

    record((project.project_id, project.media.path, project.media.duration_ms, _sources(project)))
    record((project.video_tracks, project.audio_tracks, project.speakers, project.styles, project.render_settings))
    record((seq.segments, seq.video_track_locked, seq.markers, seq.clip_candidates, seq.empty_timeline))
    record(capture_audio_graph(project))
    for key in ("locked_speakers", "subtitle_track_locks", "locked_cue_ids", "manual_caption_text",
                "review_confirmations", "series_binding", "clip_transitions"):
        record(state.get(key))
    record((meta.get("language"), meta.get("terminology_snapshot"), meta.get("translations")))
    for cue in read_cues(project):
        record((cue.id, cue.start_ms, cue.end_ms, cue.text, cue.speaker_id, cue.style_id,
                cue.original_text, cue.appearance_generation, cue.transform))
    return digest.hexdigest()


def _energy(project, cues, token):
    """Read in bounded blocks and keep speech rate on the same clock as the actual edit mix."""
    curve, cursor, active = [], 0, []
    with timeline_audio(project, token=token) as stream:
        while stream.tell() < stream.getnframes():
            token.raise_if_cancelled()
            offset = stream.tell() // 16
            pcm = read_floats(stream, 16000 * 20)
            if not len(pcm):
                raise EOFError
            end = offset + len(pcm) / 16
            active = [cue for cue in active if cue.end_ms > offset]
            while cursor < len(cues) and cues[cursor].start_ms < end:
                active.append(cues[cursor])
                cursor += 1
            speech = [SpeechSegment(i, (cue.start_ms-offset)/1000, (cue.end_ms-offset)/1000,
                                    cue.text, 1., []) for i, cue in enumerate(active)]
            curve.extend(acoustic_curve(pcm, speech, offset_ms=offset,
                                        previous_db=curve[-1].dbfs if curve else None))
    return tuple(curve)

def scan_project(project, *, revision=None, ocr=True, backend=None, token=None, eye_reader=None, progress=None):
    """Analyze a detached project obtained with pin_edit. A failed modality stays explicit."""
    from .director_frames import cover_previews
    if not enabled():
        raise PermissionError("director disabled")
    token = token or CancellationToken()
    report = progress or (lambda *_: None)
    token.raise_if_cancelled()
    stamp = _sources(project)
    revision = revision or project_key(project)
    duration = timeline_duration_ms(project)
    if duration <= 0:
        raise ValueError("empty timeline")
    cues = sorted(projected_cues(project), key=lambda c: c.start_ms)
    protected = protected_reasr_ids(project, cues, locked_tracks(project))
    protected.update(c.id for c in cues if c.original_text and c.original_text != c.text)
    shown = [c for c in cues if c.speaker_id not in project.hidden_speaker_ids()]
    report("sound", 0, duration)
    try:
        curve = _energy(project, shown, token)
    except (CancelledError, InterruptedError):
        raise
    except (ValueError, RuntimeError, OSError, EOFError):
        curve = ()
    token.raise_if_cancelled()
    report("picture", 0, duration)
    context, glossary = analyze_project(
        project, ocr=ocr, backend=backend, cancelled=lambda: token.is_cancelled,
        on_keyframe=lambda info, _frame: report("picture", info.at_ms, duration))
    suggestions = picture_suggestions(project, context, glossary, protected=protected)
    report("dossier", 0, duration)
    dossier = compile_dossier(shown, curve, context, duration_ms=duration, project_id=project.project_id,
                              revision=revision, terms_by_cue={s.cue_id: s.terms for s in suggestions})
    eyes, previews = cover_previews(dossier, picture_spans(project), token, eye_reader=eye_reader)
    # Screen only what the editor will actually be able to inspect, including
    # a fallback frame when the first frame is a blink.
    scenes = tuple(replace(s, covers_ms=tuple(at for at in s.covers_ms if at in previews))
                   for s in dossier.scenes)
    dossier = replace(dossier, scenes=scenes, unchecked_eyes=any(eyes.get(at) is None for at in previews))
    token.raise_if_cancelled()
    if stamp != _sources(project):
        raise RuntimeError("recording changed during analysis")
    return DirectorScan(revision, dossier, context, glossary, suggestions, previews, bool(curve))
