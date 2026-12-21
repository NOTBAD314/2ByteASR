"""Media clip look for the Studio timeline.

2026-12-17, draft D 「压痕线＋无框名字」 (the user's pick after two rounds; drafts in
``tmp/workbench-feedback-1217/drafts``). The look before it (2026-11-23: rounded ends with a gap
and a colour bridge at razor cuts, a two-colour dot between sources, names in a frosted pill) had
the user see dots to flinch at and clips that looked like a piece was missing. Now:

* Clips that meet lie flush: no gap, no notch, no dot. A cut is only a crease, one dark and one
  light hairline side by side, fainter between very narrow clips. The frames of one clip touch, so
  the only vertical lines on a lane are cuts.
* The name has no frame: it is written on the picture over a soft shade at its top, the duration
  at the right end when there is room. While the sound is linked to its picture the name is written
  once, on the picture; a sound on its own carries its own, in its own lane, above its waveform.
* Audio cards: a tint of the source's colour with the waveform in that colour, so a change of
  source shows as a change of colour.

Selection follows the same outline (``clip_outline``), just inside the card.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import math
import zlib

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap

from ..design.timeline_theme import TimelinePalette, mix
from ..design.typography import weighted_font

LANE_PAD = 2.0             # px between a lane's edge and its cards
CLIP_RADIUS = 3.0          # of an end nothing touches
INK_LINE = 3.0             # source-colour line under video thumbnails
NAME_HEIGHT = 18.0         # the line the name is written on
NAME_SHADE = 27.0          # how far the soft shade behind it reaches down
FOLD_WIDTH = 20.0          # a puppet's arrow before its name
NAME_MIN_CLIP_HEIGHT = 30.0
NAME_MIN_WIDTH = 44.0      # narrower clips show only their creases
DETAIL_MIN_WIDTH = 110.0
CREASE_THIN = 16.0         # between clips narrower than this the crease is fainter
SELECTION_WIDTH = 2.0
NAME_INK = "#fffaf5"       # on the shade over a picture, in every theme

# Muted source hues; each theme mixes them toward its own ink and lane colour.
MEDIA_HUES = ("#5b93a8", "#b9875a", "#7b6db5", "#6f9a6a", "#b0707f", "#8f8a58")


@dataclass(frozen=True)
class MediaColors:
    ink: QColor        # bottom line, waveform
    tint: QColor       # audio card fill
    base: QColor       # video card fill behind thumbnails
    pill: QColor       # behind a puppet's arrow on a card too low for a name
    text: QColor       # a name on an audio card


def media_colors(palette: TimelinePalette, key: str, *, offline: bool = False) -> MediaColors:
    """Stable colours for one source file (same file, same colour, every lane)."""
    if offline:
        hue = QColor(palette.playhead)
    else:
        hue = QColor(MEDIA_HUES[zlib.crc32(str(key or "").encode("utf-8")) % len(MEDIA_HUES)])
    lane = QColor(palette.track_background)
    text = QColor(palette.clip_text)
    if palette.dark:
        ink = mix(hue, "#ffffff", 0.28)
        tint = mix(lane, hue, 0.34)
        base = mix(lane, "#ffffff", 0.07)
        pill = QColor(palette.background)
        pill.setAlphaF(0.84)
    else:
        ink = mix(hue, text, 0.12)
        tint = mix(lane, hue, 0.32)
        base = mix(lane, text, 0.07)
        pill = QColor(255, 255, 255)
        pill.setAlphaF(0.9)
    return MediaColors(ink, tint, base, pill, text)


@dataclass(frozen=True)
class ClipShape:
    true_left: float       # real project-time edges (thumbnail anchoring)
    true_right: float
    body: QRectF           # drawn card, artificial ends off-screen
    radius: float
    flush_left: bool = False     # a clip touches this end: square
    flush_right: bool = False

    def path(self, grow: float = 0.0) -> QPainterPath:
        rect = self.body.adjusted(-grow, -grow, grow, grow)
        radius = max(0.0, self.radius + grow)
        left = 0.0 if self.flush_left else radius
        right = 0.0 if self.flush_right else radius
        return corner_path(rect, left, right, right, left)


def card_band(row: QRectF) -> tuple[float, float]:
    """(top, height) of the cards on a lane."""
    return row.top() + LANE_PAD, row.height() - 2 * LANE_PAD


def corner_path(rect: QRectF, top_left: float, top_right: float,
                bottom_right: float, bottom_left: float) -> QPainterPath:
    """Rounded rectangle with an independent radius per corner."""
    x, y, w, h = rect.x(), rect.y(), max(0.0, rect.width()), max(0.0, rect.height())
    limit = min(w, h) / 2.0
    tl, tr, br, bl = (max(0.0, min(limit, r)) for r in (top_left, top_right, bottom_right, bottom_left))
    path = QPainterPath()
    path.moveTo(x + tl, y)
    path.lineTo(x + w - tr, y)
    if tr:
        path.arcTo(QRectF(x + w - 2 * tr, y, 2 * tr, 2 * tr), 90, -90)
    path.lineTo(x + w, y + h - br)
    if br:
        path.arcTo(QRectF(x + w - 2 * br, y + h - 2 * br, 2 * br, 2 * br), 0, -90)
    path.lineTo(x + bl, y + h)
    if bl:
        path.arcTo(QRectF(x, y + h - 2 * bl, 2 * bl, 2 * bl), 270, -90)
    path.lineTo(x, y + tl)
    if tl:
        path.arcTo(QRectF(x, y, 2 * tl, 2 * tl), 180, -90)
    path.closeSubpath()
    return path


def clip_shape(left: float, right: float, top: float, height: float,
               view_left: float, view_right: float, *, flush_left: bool = False,
               flush_right: bool = False) -> ClipShape:
    """Card in real project-time x; ``flush_*``: another clip begins or ends right there."""
    width = max(0.0, right - left)
    radius = min(CLIP_RADIUS, max(0.0, height) / 2.0, width / 2.0)
    x1 = max(left, view_left - radius - 2.0)
    x2 = min(right, view_right + radius + 2.0)
    body = QRectF(x1, top, max(0.0, x2 - x1), max(0.0, height))
    return ClipShape(left, right, body, radius, flush_left, flush_right)


def clip_outline(left: float, right: float, top: float, height: float,
                 view_left: float, view_right: float, *, flush_left: bool = False,
                 flush_right: bool = False) -> QPainterPath:
    """The path a selection highlight strokes: just inside the clip's own card, so that a neighbour
    never covers half of it."""
    return clip_shape(left, right, top, height, view_left, view_right,
                      flush_left=flush_left, flush_right=flush_right).path(-SELECTION_WIDTH / 2.0)


def thumbnail_height(shape: ClipShape) -> float:
    return max(0.0, shape.body.height() - INK_LINE)


def thumbnail_cells(shape: ClipShape, source_in: float, source_out: float,
                    view_left: float, view_right: float, lod_ms: int) -> list[tuple[QRectF, int]]:
    """Full-height 16:9 cells, side by side: first frame at the clip start, last at its end.

    Sample times sit on the filmstrip's LOD grid so a trim or zoom step
    reuses decoded frames instead of asking for new ones each pixel.
    """
    cell_height = thumbnail_height(shape)
    if cell_height < 8 or source_out <= source_in:
        return []
    cell_width = cell_height * 16.0 / 9.0
    x0 = shape.true_left
    span = shape.true_right - x0
    if span <= 2:
        return []
    # No light between two frames: it would read as a cut. One frame more than fits, the earlier
    # ones centre-cropped narrower (never stretched).
    count = max(2, math.ceil((span - cell_width) / cell_width - 1e-6) + 1) if span > cell_width * 1.2 else 1
    step = (span - cell_width) / (count - 1) if count > 1 else 0.0
    lod = max(1, int(lod_ms))
    first_ms = min(int(source_out) - 1, -(-int(source_in) // lod) * lod)
    last_ms = max(first_ms, ((int(source_out) - 1) // lod) * lod)
    top = shape.body.top()
    cells = []
    start = 0 if count == 1 else max(0, int((view_left - x0 - cell_width) // step))
    for index in range(start, count):
        x = x0 + index * step
        if x > view_right:
            break
        if x + cell_width < view_left:
            continue
        if count == 1:
            ms = first_ms
        else:
            fraction = index / (count - 1)
            ms = int(round((first_ms + (last_ms - first_ms) * fraction) / lod)) * lod
            ms = min(last_ms, max(first_ms, ms))
        # A pixel under the next frame: two soft edges side by side would let the card shine through.
        width = cell_width if index == count - 1 else min(cell_width, step + 1.0)
        cells.append((QRectF(x, top, width, cell_height), int(ms)))
    return cells


def paint_video_card(painter: QPainter, shape: ClipShape, colors: MediaColors) -> None:
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(colors.base)
    painter.drawPath(shape.path())


def paint_shape_card(painter: QPainter, shape: ClipShape, palette: TimelinePalette, selected: bool) -> None:
    """Opaque violet card with a contrasting keyline, including at thumbnail widths."""
    body = shape.body
    gradient = QLinearGradient(body.topLeft(), body.bottomLeft())
    gradient.setColorAt(0, QColor("#574397" if palette.dark else "#4b3988"))
    gradient.setColorAt(1, QColor("#9980dc" if palette.dark else "#8065c3"))
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.fillPath(shape.path(), gradient)
    if body.width() >= 3:
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor("#d4c4ff" if palette.dark else "#483776"), 1))
        painter.drawPath(shape.path(-0.5))
    if selected and body.width() >= 7:
        painter.setPen(QPen(QColor("#ffffff"), 1))
        painter.drawPath(shape.path(-2.75))
    painter.restore()


def paint_video_card_finish(painter: QPainter, shape: ClipShape, colors: MediaColors,
                            palette: TimelinePalette, selected: bool) -> None:
    """Bottom source line and (if selected) the outline."""
    painter.save()
    painter.setClipPath(shape.path(), Qt.ClipOperation.IntersectClip)
    painter.fillRect(QRectF(shape.body.left(), shape.body.bottom() - INK_LINE,
                            shape.body.width(), INK_LINE), colors.ink)
    painter.restore()
    if selected:
        paint_selection_outline(painter, palette, shape.path(-SELECTION_WIDTH / 2.0))


def selection_color(palette: TimelinePalette) -> QColor:
    """A near-white selection colour would read as a crease's light line: lean it to the playhead's."""
    color = QColor(palette.clip_selected_border)
    return mix(color, palette.playhead, 0.6) if palette.dark and min(color.getRgb()[:3]) > 200 else color


def paint_selection_outline(painter: QPainter, palette: TimelinePalette, path: QPainterPath) -> None:
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(selection_color(palette), SELECTION_WIDTH))
    painter.drawPath(path)
    painter.restore()


def _name_font(painter: QPainter, point_size: float, weight: int) -> QFont:
    font = QFont(painter.font())
    font.setPointSizeF(point_size)
    font.setItalic(False)
    weighted_font(font, weight)
    return font


def fold_rect(body: QRectF, view_left: float, view_right: float) -> QRectF:
    """Where a puppet clip's arrow is: before its name, or a chip of its own on a card too low or
    too narrow for a name. Empty when not even that fits."""
    left, right = max(body.left(), view_left), min(body.right(), view_right)
    if body.height() >= NAME_MIN_CLIP_HEIGHT and right - left >= NAME_MIN_WIDTH:
        return QRectF(left + 2.0, body.top(), FOLD_WIDTH, NAME_HEIGHT)
    side = min(17.0, body.height() - 4.0)
    if side < 13.0 or right - left < side + 4.0:
        return QRectF()
    return QRectF(left + min(6.0, (right - left - side) / 2.0), body.center().y() - side / 2.0, side, side)


def _paint_fold(painter: QPainter, rect: QRectF, ink: QColor, opened: bool) -> None:
    """The arrow in ``rect``: to the right while the clip's rows are folded, down while they are open."""
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(ink, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    x, y = rect.center().x(), rect.center().y()
    points = ((x - 3.5, y - 1.75), (x, y + 1.75), (x + 3.5, y - 1.75)) if opened else (
        (x - 1.75, y - 3.5), (x + 1.75, y), (x - 1.75, y + 3.5))
    painter.drawPolyline([QPointF(*point) for point in points])


@lru_cache(maxsize=8)
def _shade_strip(ratio: float) -> QPixmap:
    """The fade behind a name, drawn once: a gradient brush rounds differently in a partial repaint."""
    strip = QPixmap(4, max(1, round(NAME_SHADE * ratio)))
    strip.fill(Qt.GlobalColor.transparent)
    fade = QLinearGradient(0, 0, 0, strip.height())
    for at, alpha in ((0.0, 0.86), (0.5, 0.60), (1.0, 0.0)):
        stop = QColor("#0a070c")
        stop.setAlphaF(alpha)
        fade.setColorAt(at, stop)
    painter = QPainter(strip)
    painter.fillRect(strip.rect(), fade)
    painter.end()
    return strip


def paint_clip_name(painter: QPainter, shape: ClipShape, colors: MediaColors, label: str,
                    detail: str, view_left: float, view_right: float, point_size: float = 8.0,
                    fold: bool | None = None, shade: bool = True) -> bool:
    """The name on the clip's top line, sticking to the viewport's left edge, and at the right end
    ``detail`` when there is room. ``shade``: over a picture, white on a soft dark fade; an audio
    card's own colour carries the words. False when the clip is too small for a name.

    ``fold`` (a puppet clip): an arrow before the name, True while its rows are open."""
    body = shape.body
    left, right = max(body.left(), view_left), min(body.right(), view_right)
    if body.height() < NAME_MIN_CLIP_HEIGHT or right - left < NAME_MIN_WIDTH:
        chip = fold_rect(body, view_left, view_right) if fold is not None else QRectF()
        if not chip.isEmpty():
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(colors.pill)
            painter.drawRoundedRect(chip, chip.height() / 2.0, chip.height() / 2.0)
            _paint_fold(painter, chip, colors.text, fold)
            painter.restore()
        return False
    ink = QColor(NAME_INK) if shade else QColor(colors.text)
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    if shade:
        strip = _shade_strip(painter.device().devicePixelRatioF())
        deep = min(NAME_SHADE, body.height() - INK_LINE)
        painter.save()
        painter.setClipPath(shape.path(), Qt.ClipOperation.IntersectClip)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        painter.drawPixmap(QRectF(left, body.top(), right - left, deep), strip,
                           QRectF(0, 0, strip.width(), strip.height() * deep / NAME_SHADE))
        painter.restore()
    if fold is not None:
        _paint_fold(painter, fold_rect(body, view_left, view_right), ink, fold)
    start = left + (2.0 + FOLD_WIDTH if fold is not None else 7.0)
    end = right - 6.0
    if detail and right - left > DETAIL_MIN_WIDTH:
        font = _name_font(painter, point_size, 500)
        width = QFontMetricsF(font).horizontalAdvance(detail)
        faded = QColor(ink)
        faded.setAlphaF(0.68)
        painter.setFont(font)
        painter.setPen(faded)
        painter.drawText(QRectF(end - width - 1.0, body.top(), width + 2.0, NAME_HEIGHT),
                         Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, detail)
        end -= width + 10.0
    painter.setFont(_name_font(painter, point_size, 700))
    painter.setPen(ink)
    room = max(4.0, end - start)
    painter.drawText(QRectF(start, body.top(), room, NAME_HEIGHT),
                     Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                     painter.fontMetrics().elidedText(label, Qt.TextElideMode.ElideRight, int(room)))
    painter.restore()
    return True


def paint_cut_crease(painter: QPainter, palette: TimelinePalette, x: float, top: float, height: float,
                     *, thin: bool = False) -> None:
    """A cut: one dark and one light hairline on the touching edges, like a fold in paper."""
    at = round(x)
    dark, light = QColor("#08060a"), QColor("#ffffff")
    dark.setAlphaF(0.78 if palette.dark else 0.55)
    light.setAlphaF((0.22 if thin else 0.46) if palette.dark else (0.4 if thin else 0.8))
    painter.fillRect(QRectF(at - 1, top, 1, height), dark)
    painter.fillRect(QRectF(at, top, 1, height), light)


def paint_audio_card(painter: QPainter, shape: ClipShape, colors: MediaColors) -> None:
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(colors.tint)
    painter.drawPath(shape.path())
    painter.restore()


def format_clip_duration(ms: int) -> str:
    seconds = max(0, int(ms)) / 1000.0
    if seconds < 60:
        return f"{seconds:.1f}s"
    minutes, rest = divmod(int(seconds), 60)
    if minutes < 60:
        return f"{minutes}:{rest:02d}"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02d}:{rest:02d}"
