"""Checksum-bound SRT companions; no internal markers in player-visible text."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from ..projects.subtitle_import import (IMPORT_KEY, SIDECAR_FORMAT, imported_track,
                                       normalize_language, normalize_speaker, sidecar_path)


def track_language(project, track_id: str, fallback: str = "") -> str:
    track = imported_track(project, track_id)
    return track.get("language", "") if track else fallback


def write_srt_metadata(candidate: Path, project, cues, *, export_id: str,
                       layer: str = "original", source_language: str = "", target: str = "") -> Path:
    from ..subtitle_rules.language_rules import project_language
    from .subtitle_snapshot import scope_translations
    from .studio_subtitle_export import _lookup_translation

    from .subtitle_json import pretty_record
    speakers = {s.id: s for s in project.speakers}
    translations = None
    rows = []
    has_import_association = False
    tracks = {}
    fallback_language = source_language or project_language(project) or ''
    for number, cue in enumerate(sorted(cues, key=lambda c: (c.start_ms, c.end_ms, c.id)), 1):
        if cue.speaker_id not in tracks:
            import re
            track = imported_track(project, cue.speaker_id)
            speaker = speakers.get(cue.speaker_id)
            label = normalize_speaker(speaker.name if speaker else "")
            sid = track.get("speaker", "") if track else (
                label if re.fullmatch(r"S\d+", label) else normalize_speaker(cue.speaker_id))
            tracks[cue.speaker_id] = (sid, track_language(project, cue.speaker_id, fallback_language),
                                      track.get("role", "independent") if track else "original")
        sid, language, role = tracks[cue.speaker_id]
        # Plain display rows without a selected layer are original text,
        # including the fallback shown when a translation is missing.
        shown = getattr(cue, "_export_text_layer", layer)
        if shown in ("translation", "bilingual"):
            role = shown
            language = target if shown == "translation" else ""
            if shown == "translation" and not target:
                if translations is None:
                    translations = scope_translations(project)
                language = (_lookup_translation(translations, cue.id) or {}).get("target", "")
        original = project.generation_metadata.get(IMPORT_KEY, {}).get("cues", {}).get(cue.id, {})
        has_import_association |= bool(original)
        association = original.get("association") or (
            dict(export_id=original["export_id"], cue_id=original["source_cue"])
            if original.get("export_id") and original.get("source_cue") else dict(export_id=export_id, cue_id=cue.id))
        rows.append(dict(number=number, start_ms=cue.start_ms, end_ms=cue.end_ms,
                         speaker=sid, language=normalize_language(language), track_id=cue.speaker_id,
                         cue_id=cue.id, role=role, association=association))
    payload = dict(format=SIDECAR_FORMAT, version=1, export_id=export_id,
                   project_id=project.project_id, sha256=hashlib.sha256(candidate.read_bytes()).hexdigest(), rows=rows)
    companion = sidecar_path(candidate)
    # Imported associations are free-form and can include historical floats.
    encoded = json.dumps(payload, ensure_ascii=False, indent=2) if has_import_association else pretty_record(payload)
    companion.write_text(encoded + "\n", encoding="utf-8")
    return companion
