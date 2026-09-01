"""Single-owner audio routing for the Studio media graph.

The project graph stores intent (master, mute, solo, clip audio).  This module
resolves that intent into one concrete output owner so mpv and secondary
decoders cannot independently decide to create audible sessions.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Mapping


@dataclass(frozen=True, slots=True)
class AudioPlaybackDecision:
    master_track_id: str
    audible_track_id: str = ""
    # True when the resident mpv instance is decoding the selected primary
    # stream.  A non-primary external lane still uses the dedicated sink.
    mpv_output_enabled: bool = False
    secondary_track_id: str = ""
    reason: str = "no-active-audio"
    source_path: str = ""
    source_ms: int = 0
    playback_rate: float = 1.0

    @property
    def has_owner(self) -> bool:
        return bool(self.audible_track_id)


class AudioPlaybackGraph:
    """Resolve exactly one audio sink for a multitrack composition."""

    def __init__(self, *, master_track_id: str = "") -> None:
        self.master_track_id = str(master_track_id or "")
        self.solo_track_ids: frozenset[str] = frozenset()
        self.generation = 0
        self.last_decision = AudioPlaybackDecision(self.master_track_id)

    def configure(self, *, master_track_id: str, solo_track_ids: Iterable[str] = ()) -> None:
        self.master_track_id = str(master_track_id or "")
        self.solo_track_ids = frozenset(str(item) for item in solo_track_ids if str(item))
        self.generation += 1

    def decide(
        self,
        layers: Iterable[Mapping[str, Any]],
        *,
        base_track_id: str = "",
        volume: float = 1.0,
    ) -> AudioPlaybackDecision:
        del volume  # volume is applied by the one selected sink, never used for ownership.
        active = [dict(layer) for layer in layers]
        master = self.master_track_id
        if not master:
            self.last_decision = AudioPlaybackDecision(master, reason="no-master")
            return self.last_decision
        if self.solo_track_ids and master not in self.solo_track_ids:
            self.last_decision = AudioPlaybackDecision(master, reason="master-not-soloed")
            return self.last_decision
        candidate = next(
            (
                layer
                for layer in active
                if str(layer.get("track_id") or "") == master
                and bool(layer.get("audio_enabled", True))
                and not bool(layer.get("track_muted", False))
            ),
            None,
        )
        if candidate is None:
            self.last_decision = AudioPlaybackDecision(master, reason="master-inactive-or-muted")
            return self.last_decision
        track_id = str(candidate.get("track_id") or "")
        is_base = track_id == str(base_track_id or "")
        mpv_primary = bool(is_base and (candidate.get("source_path") or candidate.get("primary_media")))
        self.last_decision = AudioPlaybackDecision(
            master_track_id=master,
            audible_track_id=track_id,
            mpv_output_enabled=mpv_primary,
            secondary_track_id="",
            reason="mpv-primary" if mpv_primary else "studio-sink-external",
            source_path=str(candidate.get("source_path") or ""),
            source_ms=max(0, int(candidate.get("source_ms") or 0)),
            playback_rate=max(0.125, float(candidate.get("playback_rate") or 1.0)),
        )
        return self.last_decision


def solo_track_ids(project: Any) -> frozenset[str]:
    value = getattr(project, "studio_state", {}).get("audio_solo_track_ids", ())
    if isinstance(value, str):
        value = (value,)
    ids = {str(item) for item in (value or ()) if str(item)}
    ids.update(
        str(track.id)
        for track in getattr(project, "video_tracks", ())
        if bool(getattr(track, "soloed", False))
    )
    return frozenset(ids)


def set_audio_track_solo(project: Any, track_id: str, enabled: bool) -> None:
    current = set(solo_track_ids(project))
    track_id = str(track_id or "")
    if enabled:
        current.add(track_id)
    else:
        current.discard(track_id)
    project.studio_state["audio_solo_track_ids"] = sorted(current)


__all__ = [
    "AudioPlaybackDecision",
    "AudioPlaybackGraph",
    "set_audio_track_solo",
    "solo_track_ids",
]
