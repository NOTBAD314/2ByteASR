"""Pure Studio formatting, media identity, and style preview helpers."""

from __future__ import annotations

import hashlib
import json
import math
import os
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush, QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen,
    QRadialGradient,
)

from .processes import run_hidden_subprocess

if TYPE_CHECKING:
    from .studio_project import StudioMedia

def _library_duration(milliseconds: int) -> str:
    minutes, seconds = divmod(max(0, int(milliseconds)) // 1000, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes:02d}:{seconds:02d}"


def probe_media_identity(path: str | os.PathLike[str]) -> dict[str, object]:
    """Return the process-wide single-probe metadata snapshot as a mapping."""
    from .media_service import GLOBAL_MEDIA_SERVICE

    return GLOBAL_MEDIA_SERVICE.metadata(path).to_dict()


def media_relink_warning(media: StudioMedia, candidate: dict[str, object]) -> str:
    problems: list[str] = []
    expected_duration = int(media.duration_ms or 0)
    actual_duration = int(candidate.get("duration_ms") or 0)
    tolerance = max(3_000, round(expected_duration * 0.02))
    if expected_duration and actual_duration and abs(expected_duration - actual_duration) > tolerance:
        problems.append(
            f"时长不一致：工程记录 {_format_ms(expected_duration)}，所选媒体 {_format_ms(actual_duration)}"
        )
    expected_fingerprint = str(media.fingerprint or "")
    actual_fingerprint = str(candidate.get("fingerprint") or "")
    if expected_fingerprint and actual_fingerprint and expected_fingerprint != actual_fingerprint:
        problems.append("基础媒体指纹不一致")
    return "\n".join(problems)


def _format_ms(milliseconds: int) -> str:
    total = max(0, int(milliseconds))
    minutes, remainder = divmod(total, 60_000)
    seconds, millis = divmod(remainder, 1000)
    return f"{minutes:02d}:{seconds:02d}.{millis:03d}"



def _preview_color(value: object, fallback: str = "#FFFFFFFF") -> QColor:
    """Resolve legacy #RRGGBB, Qt #AARRGGBB, and recipe color values."""
    if isinstance(value, Mapping):
        value = value.get("color", fallback)
    color = QColor(str(value or fallback))
    return color if color.isValid() else QColor(fallback)


def resolve_fill_brush(fill: object, rect: QRectF) -> QBrush:
    """Shared fill resolver for StylePreview and motion/AI samples."""
    if not isinstance(fill, Mapping):
        return QBrush(_preview_color(fill))
    kind = str(fill.get("type", "solid")).lower()
    if kind == "solid":
        return QBrush(_preview_color(fill.get("color")))
    stops = [item for item in fill.get("stops", []) if isinstance(item, Mapping)]
    if kind in {"linear", "linear-gradient"}:
        angle = float(fill.get("angle", 0.0) or 0.0)
        import math
        radians = math.radians(angle)
        dx, dy = math.cos(radians), -math.sin(radians)
        center = rect.center()
        radius = max(rect.width(), rect.height())
        gradient = QLinearGradient(center.x() - dx * radius, center.y() - dy * radius, center.x() + dx * radius, center.y() + dy * radius)
    elif kind in {"radial", "radial-gradient"}:
        gradient = QRadialGradient(rect.center(), max(rect.width(), rect.height()) / 2)
    else:
        return QBrush(_preview_color(fill.get("color")))
    for stop in stops:
        try:
            position = max(0.0, min(1.0, float(stop.get("position", stop.get("pos", 0.0)))))
        except (TypeError, ValueError):
            continue
        gradient.setColorAt(position, _preview_color(stop.get("color")))
    return QBrush(gradient)


def render_style_sample(
    painter: QPainter,
    *,
    text: str,
    font: QFont,
    baseline: QPointF,
    fill: object,
    outline: object,
    outline_width: float = 0.0,
    rect: QRectF | None = None,
    opacity: float = 1.0,
    glow: Mapping[str, object] | None = None,
    strokes: list[Mapping[str, object]] | None = None,
) -> None:
    """Render one subtitle sample with the same glyph order as ASS.

    QPainter.drawText consumes the pen only; passing a QBrush through QPen
    therefore loses gradient/ARGB fill semantics. A path lets us explicitly
    stroke the outline and fill the glyph interior with the resolved brush.
    Both StylePreview and MotionPreview call this function.

    ``strokes`` (when given) paints multiple outline layers in list order —
    outermost first — enabling two-layer strokes (e.g. black outer + white
    inner) that a single ASS Outline cannot express.
    """
    path = QPainterPath()
    path.addText(baseline, font, str(text))
    bounds = path.boundingRect()
    fill_rect = QRectF(rect) if rect is not None else bounds
    fill_brush = resolve_fill_brush(fill, fill_rect)
    outline_color = _preview_color(outline, "#FF000000")
    width = max(0.0, float(outline_width or 0.0))
    if os.environ.get("TWOBYTEASR_DEBUG_STYLE_PREVIEW") == "1":
        print(
            "[STYLE_PREVIEW] draw_path"
            f" fill={fill_brush.color().name(QColor.NameFormat.HexArgb) if fill_brush.style() == Qt.BrushStyle.SolidPattern else 'gradient'}"
            f" outline={outline_color.name(QColor.NameFormat.HexArgb)} width={width:g}",
            flush=True,
        )
    painter.save()
    painter.setOpacity(max(0.0, min(1.0, float(opacity))))
    if isinstance(glow, Mapping) and glow.get("enabled"):
        glow_color = _preview_color(glow.get("color", "#FFFF0000"), "#FFFF0000")
        glow_opacity = max(0.08, min(0.9, float(glow.get("opacity", 1.0)) * 0.72))
        glow_color.setAlphaF(glow_opacity)
        glow_width = max(2.0, min(24.0, float(glow.get("blur", 8.0)) * 1.6))
        painter.strokePath(path, QPen(glow_color, glow_width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    if strokes:
        for stroke in strokes:
            stroke_color = _preview_color(stroke.get("color"), "#FF000000")
            stroke_width = max(0.0, float(stroke.get("width", 0) or 0.0))
            if stroke_width > 0.0 and stroke_color.alpha() > 0:
                painter.strokePath(path, QPen(stroke_color, stroke_width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    elif width > 0.0 and outline_color.alpha() > 0:
        painter.strokePath(path, QPen(outline_color, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    painter.fillPath(path, fill_brush)
    painter.restore()
