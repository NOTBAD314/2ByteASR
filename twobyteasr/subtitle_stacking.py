"""Deterministic overlap stacking for simultaneous cues.

Two speakers talking over each other used to render both cues at the same
anchor (bottom-center default), painting one on top of the other. This module
computes a pure per-cue display offset — earlier cue stays lowest, each later
cue stacks above the heights of everything below it — and never writes back
into user styles, cue transforms or recipes.

The offset is a *display layout result*: it depends only on (cue set, texts,
resolved styles, play resolution), so preview, seek and export all agree.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Iterable, Sequence

# Same magnitude as the bilingual secondary line spacing in ass_compiler
# (font_size * 1.06); extra room for outline/shadow bleed.
_STACK_GAP_FACTOR = 1.12
_OUTLINE_SLAB = 2.0
# Never push stacked captions above this fraction of the play height.
_TOP_SAFETY = 0.12
# Cues that overlap for less than this are effectively sequential; leave both
# at their authored anchors (avoids a visible hop for 1-frame collisions).
_MIN_OVERLAP_MS = 60


@dataclass(frozen=True, slots=True)
class StackLayout:
    """Resolved upward offsets in play-resolution pixels, keyed by cue id."""

    offsets: dict[str, float]

    def offset_for(self, cue_id: str) -> float:
        return self.offsets.get(str(cue_id), 0.0)

    @property
    def signature(self) -> str:
        if not self.offsets:
            return ""
        items = sorted(self.offsets.items())
        return ";".join(f"{key}:{value:.1f}" for key, value in items)


def _cluster_overlaps(cues: Sequence) -> list[list]:
    """Group cues into connected overlap clusters (transitive closure).

    Input order is irrelevant; each cluster is returned sorted by
    (start_ms, end_ms, id) — the same ordering cue runtime state uses, so the
    layout is stable across seeks and replays.
    """
    ordered = sorted(cues, key=lambda cue: (cue.start_ms, cue.end_ms, cue.id))
    clusters: list[list] = []
    current: list = []
    cluster_end = -1
    for cue in ordered:
        if current and cue.start_ms >= cluster_end:
            clusters.append(current)
            current = []
            cluster_end = -1
        current.append(cue)
        cluster_end = max(cluster_end, cue.end_ms)
    if current:
        clusters.append(current)
    return [cluster for cluster in clusters if len(cluster) > 1]


def _pair_overlap_ms(a, b) -> float:
    return max(0.0, min(a.end_ms, b.end_ms) - max(a.start_ms, b.start_ms))


def _cue_stack_metrics(resolved) -> tuple[float, float]:
    """(height_px, gap_px) of one cue from its resolved caption measurement.

    ``resolved`` is a ResolvedCaptionStyle (read-only measurement contract):
    height = line_count * line_height * scale_y + outline/shadow allowance;
    the gap between stack rows follows the bilingual-line precedent
    (own font size * factor). StyleRecipe.layout is a plain dict.
    """
    style = resolved.style
    layout = dict(resolved.recipe.layout or {})
    line_count = max(1, int(resolved.line_count or layout.get("lineCount") or 1))
    line_height = float(layout.get("lineHeightPx") or 0.0)
    if line_height <= 0.0:
        line_height = float(style.font_size) * 1.16
    scale_y = max(0.05, float(style.scale_y or 100.0) / 100.0)
    slab = max(float(style.outline_width or 0.0), float(getattr(style, "outline2_width", 0.0) or 0.0))
    slab = max(slab, float(style.shadow or 0.0))
    height = line_count * line_height * scale_y + slab * _OUTLINE_SLAB
    gap = float(style.font_size or 20.0) * _STACK_GAP_FACTOR
    return height, gap


def compute_stack_layout(
    cues: Iterable,
    *,
    resolve_one: Callable[[object], object],
    play_res_y: float,
    enabled: bool = True,
) -> StackLayout:
    """Compute per-cue upward stacking offsets.

    ``resolve_one(cue)`` returns the cue's ResolvedCaptionStyle (cached). The
    earliest cue of a cluster keeps offset 0 (lowest); each subsequent cue is
    raised by the total height of everything stacked below it plus a gap.
    Offsets are clamped so the stack cannot run off the top of the frame.
    """
    cues = [cue for cue in cues if cue is not None]
    offsets: dict[str, float] = {}
    if not enabled:
        return StackLayout(offsets)
    for cluster in _cluster_overlaps(cues):
        # Drop clusters whose members never genuinely co-display (frame-level
        # grazes): only real overlaps displace anything.
        if not any(
            _pair_overlap_ms(a, b) >= _MIN_OVERLAP_MS
            for i, a in enumerate(cluster)
            for b in cluster[i + 1:]
        ):
            continue
        metrics: dict[str, tuple[float, float]] = {}
        for cue in cluster:
            try:
                resolved = resolve_one(cue)
                metrics[str(cue.id)] = _cue_stack_metrics(resolved) if resolved else (0.0, 0.0)
            except Exception:
                metrics[str(cue.id)] = (0.0, 0.0)
        accumulated = 0.0
        max_offset = max(0.0, float(play_res_y) * (1.0 - _TOP_SAFETY))
        for index, cue in enumerate(cluster):
            key = str(cue.id)
            if index > 0:
                below_height, below_gap = metrics.get(str(cluster[index - 1].id), (0.0, 0.0))
                accumulated += below_height + below_gap
            offset = min(accumulated, max_offset)
            if offset > 0.5:
                offsets[key] = round(offset, 1)
    return StackLayout(offsets)
