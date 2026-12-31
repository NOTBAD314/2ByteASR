"""字幕体检: which captions of the whole film cannot be read, do not fit, or have characters no font can draw.

Runs on a detached copy, on a worker. Each fix was tried on that copy and measured again before it is offered.
"""
from __future__ import annotations

import copy
import json
import unicodedata
from collections import defaultdict
from dataclasses import asdict, dataclass, field, replace
from fractions import Fraction
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen, QTextLayout, QTransform

from .bilingual_layout import is_companion, project_display_cues, translations_of
from .caption_keyframes import snapshot_pose
from .caption_layer_transform import LAYER_KEY, target_ids
from .canvas_flow import KEY as PORTRAIT
from .collision_layout import instance_layout, shifted_snapshot, visible_subtitle_cues
from .continuity_layout import canvas_leases
from .visual_snapshot import build_visual_cue_snapshot
from ..rendering.advanced_live_renderer import caption_ink_layout, render_live_snapshot
from ..rendering.caption_pose import apply_pose
from ..rendering.caption_scene import paint_plate
from ..timeline.studio_edit_sequence import projected_cues

DIM, OUT, MISSING = 'dim', 'out', 'missing'
BATCH, NEAR_MS = 64, 3000
APART = 2.0             # the lighter over the darker colour, below which two colours run into each other
TINTED, HUE = 1.5, 80   # pink on white stands off by its colour as well
EDGE_SHARE = .2         # so much of a letter's edge must stand off what is around it: a thin outline or a soft shadow does
BLURRED = .25           # so much of a caption may be lost before it counts as hard to read
WIDTH = 960


@dataclass
class Fix:
    labels: list[str] = field(default_factory=list)
    appearance: dict | None = None
    transform: dict | None = None
    text: str | None = None
    translation: str | None = None


@dataclass
class Problem:
    id: str
    start: int
    end: int
    text: str
    kinds: list[str]
    reasons: list[str]
    before: tuple
    unknown: str = ''
    fix: Fix | None = None
    picture: bytes = b''


@dataclass
class Report:
    total: int = 0
    checked: int = 0
    unseen: int = 0
    problems: list[Problem] = field(default_factory=list)


def state_of(cue, translations):
    """What a fix writes and what it was worked out from. A caption that has moved on since is not touched."""
    return (cue.text, str(translations.get(cue.id) or ''), copy.deepcopy(cue.appearance_override),
            copy.deepcopy(cue.transform), cue.style_id, cue.base_preset_id or cue.style_id)


# ------------------------------------------------------------------ where the captions are

@dataclass
class Shown:
    snap: object
    language: str


def _place(project, rows, check):
    """Every caption as the preview places it: bilingual lines, hidden tracks and captions making room for each other."""
    snaps, languages = [], {}
    for cue in visible_subtitle_cues(project, project_display_cues(project, rows)):
        check()
        snaps.append(build_visual_cue_snapshot(project, cue.id, resolved_cue=cue))
        languages[cue.id] = 'translation' if (is_companion(cue.id) or cue.appearance_override.get('_translation_display')) else 'original'
    offsets = (canvas_leases(project, snaps) if project.studio_state.get(PORTRAIT) else instance_layout(snaps)).offsets
    groups = defaultdict(list)
    for snap in snaps:
        owner = snap.cue_id[:-3] if is_companion(snap.cue_id) else snap.cue_id
        groups[owner].append(Shown(shifted_snapshot(snap, offsets.get(snap.cue_id, 0.)), languages[snap.cue_id]))
    return groups


def _web(snap):
    return bool(snap.style_recipe.get('webTheme'))


def _pose(snap, ms):
    if snap.caption_keys:
        pose = snapshot_pose(snap, ms - snap.start_ms)
        return pose['position_x'], pose['position_y'], pose['rotation'], pose['scale_x']/100, pose['scale_y']/100
    return snap.position_x, snap.position_y, snap.rotation, snap.scale_x, snap.scale_y


def _box(snap, ms):
    """The letters with their outline, in design pixels. A glow or a shadow may leave the picture."""
    bounds = caption_ink_layout(snap)[6]
    edge = max((float(s.get('width', 0) or 0) for s in snap.strokes), default=0.)
    x, y, angle, sx, sy = _pose(snap, ms)
    return QTransform().translate(x, y).rotate(angle).scale(sx, sy).mapRect(bounds.adjusted(-edge, -edge, edge, edge))


def _group_box(group, ms):
    box = QRectF()
    for shown in group:
        if shown.snap.text.strip():
            box = box.united(_box(shown.snap, ms))
    return box


def _missing(font, text):
    """Whether something in ``text`` comes out as an empty box, the system's substitute fonts included."""
    layout = QTextLayout(text, font)
    layout.beginLayout()
    while (line := layout.createLine()).isValid():
        line.setLineWidth(1e7)
    layout.endLayout()
    return any(0 in run.glyphIndexes() for run in layout.glyphRuns())


def _unknown(snap):
    """Characters no font can draw. One of a private area means something in the caption's own font only."""
    font = caption_ink_layout(snap)[0]
    alone = QFont(font)
    alone.setStyleStrategy(QFont.StyleStrategy.NoFontMerging)
    private = [c for c in dict.fromkeys(snap.text) if unicodedata.category(c) == 'Co' and _missing(alone, c)]
    if not private and not _missing(font, snap.text):
        return []
    return [c for c in dict.fromkeys(snap.text) if c in private
            or unicodedata.category(c) not in ('Cc', 'Cf', 'Mn', 'Zs', 'Co') and _missing(font, c)]


# ------------------------------------------------------------------ what is behind them

class Film:
    """The picture without captions, small. A file stays open for the next question."""

    def __init__(self, project, width, height):
        self.project, self.width, self.height = project, width, height
        self.files, self.graph, self.last = {}, None, (None, None)
        self.paths = {a.asset_id: a.canonical_source for a in project.media_pool}

    def close(self):
        for container in self.files.values():
            container.close()
        self.files = {}

    def at(self, ms):
        if self.last[0] != ms:
            try:
                self.last = ms, self._draw(ms)
            except Exception:       # no film here, a file is gone, a codec: this caption is counted as not seen
                self.last = ms, None
        return self.last[1]

    def _draw(self, ms):
        project = self.project
        clips = [(t.z_index, t.id, c) for t in project.video_tracks if t.enabled for c in t.clips
                 if c.enabled and c.timeline_in_ms <= ms < c.timeline_out_ms]
        if not clips:
            return None
        paths = [Path(self.paths.get(c.asset_id) or '') for _, _, c in clips]
        plain = not (project.studio_state.get('canvas_background') or any(p.suffix.lower() == '.flv' or not p.is_file() for p in paths)
                     or any(c.effects.keys() - {'blendMode', 'chromaKey', 'playbackPitchV1'} for _, _, c in clips))
        return self._layers(ms, clips, paths) if plain else self._whole(ms)

    def _layers(self, ms, clips, paths):
        from ..exports.video_export import paint_layer
        from ..timeline.clip_time_mapper import project_to_source_exact
        image = QImage(self.width, self.height, QImage.Format_ARGB32_Premultiplied)
        image.fill(Qt.black)
        with QPainter(image) as painter:
            painter.setRenderHint(QPainter.SmoothPixmapTransform)
            for (_, _, clip), path in sorted(zip(clips, paths), key=lambda row: row[0][:2]):
                layer = self._frame(path, project_to_source_exact(clip, Fraction(ms, 1000)))
                paint_layer(painter, self.width, self.height, layer, asdict(clip))
        return image

    def _frame(self, path, seconds):
        import av
        from ..media.animated_gif import is_frame_image
        from ..playback.video_decode_worker import display_bgra
        if is_frame_image(path):
            from ..exports.frame_export import decode_frame
            return decode_frame(path, seconds)[0]
        container = self.files.get(path)
        if container is None:
            container = self.files[path] = av.open(str(path))
            container.streams.video[0].thread_type = 'AUTO'
            container.streams.video[0].codec_context.skip_frame = 'NONREF'      # a frame or two early, and a fifth faster
        stream = container.streams.video[0]
        target = Fraction(seconds) + Fraction(container.start_time or 0, 1000000)
        for back in (0, 2, None):
            container.seek(int((target - back)/stream.time_base) if back is not None and target > back else 0,
                           stream=stream, backward=True)
            frame = None
            for candidate in container.decode(stream):
                if candidate.pts is None:
                    continue
                if candidate.pts*candidate.time_base > target:
                    break
                frame = candidate
            if frame is not None:
                break
        else:
            raise RuntimeError('no picture')
        w, h, pixels = display_bgra(frame, float(stream.sample_aspect_ratio or 1), (self.width, self.height))
        return QImage(pixels, w, h, w*4, QImage.Format_ARGB32).copy()

    def _whole(self, ms):
        """Effects, grades, several layers: the painter of 保存当前帧."""
        import tempfile
        from ..exports.frame_export import save_project_frame
        from ..playback.audio_engine import studio_ffmpeg_path
        if self.graph is None:
            from ..exports.video_export import capture_video_graph
            self.graph = capture_video_graph(self.project)
        with tempfile.TemporaryDirectory(prefix='2byte-caption-check-') as folder:
            path = save_project_frame(self.project, self.graph, ms, folder, 'check', subtitles=False,
                                      require_video_frame=True, ffmpeg=studio_ffmpeg_path())['path']
            image = QImage(path)
            image.load(path)
        return None if image.isNull() else image.scaled(self.width, self.height, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)


# ------------------------------------------------------------------ can they be read

def _pixels(image):
    import numpy as np
    image = image.convertToFormat(QImage.Format_RGBA8888)
    return np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.width(), 4).copy()


def _light(rgb):
    import numpy as np
    c = rgb.astype('float32')/255
    return np.where(c <= .04045, c/12.92, ((c + .055)/1.055)**2.4) @ np.array([.2126, .7152, .0722], 'float32') + .05


def _posed(painter, snap, ms, width, height):
    if snap.caption_keys:
        apply_pose(painter, snap, snapshot_pose(snap, ms - snap.start_ms), width, height)


def _shape(snap, ms, width, height, edge=0.):
    """The letters alone, or a band of ``edge`` pixels around them included."""
    path = caption_ink_layout(snap, width/max(1., snap.playres_x))[5]
    image = QImage(width, height, QImage.Format_ARGB32_Premultiplied)
    image.fill(Qt.transparent)
    with QPainter(image) as painter:
        painter.setRenderHint(QPainter.Antialiasing)
        _posed(painter, snap, ms, width, height)
        painter.translate(snap.position_x*width/snap.playres_x, snap.position_y*height/snap.playres_y)
        painter.rotate(snap.rotation)
        painter.scale(snap.scale_x, snap.scale_y)
        if edge:
            painter.strokePath(path, QPen(Qt.white, 2*edge, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.fillPath(path, Qt.white)
    return image


def _ink(snap, ms, width, height):
    drawn = render_live_snapshot(snap, width=width, height=height)
    if not snap.caption_keys:
        return drawn
    image = QImage(width, height, QImage.Format_ARGB32_Premultiplied)
    image.fill(Qt.transparent)
    with QPainter(image) as painter:
        _posed(painter, snap, ms, width, height)
        painter.drawImage(0, 0, drawn)
    return image


class Look:
    """One line's letters and the narrow band around them, ready to be compared on any background."""

    def __init__(self, snap, ms, width, height):
        scale = width/max(1., snap.playres_x)
        size = max(6., snap.font_size*scale*snap.scale_y)
        edge = max(2., .07*size)
        box = _box(snap, ms)
        pad = edge + 3
        area = (QRectF(box.x()*scale, box.y()*height/snap.playres_y, box.width()*scale, box.height()*height/snap.playres_y)
                .adjusted(-pad, -pad, pad, pad).intersected(QRectF(0, 0, width, height)).toAlignedRect())
        self.area, self.cell, self.usable = area, max(6, round(size)), False
        if area.isEmpty():
            return
        letters = _pixels(_shape(snap, ms, width, height).copy(area))[:, :, 3]
        around = _pixels(_shape(snap, ms, width, height, edge).copy(area))[:, :, 3]
        ink = _pixels(_ink(snap, ms, width, height).copy(area)).astype('float32')
        self.inside = letters > 200
        self.around = (around > 200) & (letters == 0)
        self.rgb, self.alpha = ink[:, :, :3], ink[:, :, 3:]/255
        self.usable = bool(self.inside.any() and self.around.any())

    def lost(self, plate=None):
        """Which part of the caption runs into its surroundings. Without a plate: on the worst one there is."""
        import numpy as np
        if not self.usable:
            return 0.
        if plate is None:
            behind = np.median(self.rgb[self.inside], axis=0)
        else:
            behind = _pixels(plate.copy(self.area))[:, :, :3].astype('float32')
        colour = self.rgb*self.alpha + behind*(1 - self.alpha)
        light = _light(colour)
        self.fill = float(np.median(light[self.inside]))
        total = bad = 0
        for left in range(0, light.shape[1], self.cell):
            part = slice(left, left + self.cell)
            inside, around = self.inside[:, part], self.around[:, part]
            weight = int(inside.sum())
            if weight < 8 or not around.any():
                continue
            own, near = np.median(light[:, part][inside]), light[:, part][around]
            ratio = np.maximum(own, near)/np.minimum(own, near)
            hue = np.ptp(colour[:, part][around] - np.median(colour[:, part][inside], axis=0), axis=1)
            total += weight
            if np.mean((ratio >= APART) | (ratio >= TINTED) & (hue >= HUE)) < EDGE_SHARE:
                bad += weight
        return bad/total if total else 0.


class Reader:
    def __init__(self, film):
        self.film, self.safe = film, {}

    def anywhere(self, snap, ms, look):
        """An outline or a plate that holds on any picture needs no picture. It belongs to the look, not to the words."""
        if snap.text_marks or snap.caption_keys:
            return look.lost() <= BLURRED
        recipe = {k: v for k, v in snap.style_recipe.items() if k not in ('layout', 'name')}
        key = json.dumps([snap.font_family, snap.font_size, snap.font_weight, snap.scale_x, snap.scale_y, snap.fill, snap.strokes,
                          snap.shadow, snap.glow, recipe], default=str, sort_keys=True)
        if key not in self.safe:
            self.safe[key] = look.lost() <= BLURRED
        return self.safe[key]

    def dim(self, group, ms):
        """The languages that cannot be read, and whether the picture could be looked at where it had to be."""
        bad, seen = [], True
        for shown in group:
            if not shown.snap.text.strip() or _web(shown.snap) or shown.snap.onscreen_plate:
                continue
            look = Look(shown.snap, ms, self.film.width, self.film.height)
            if self.anywhere(shown.snap, ms, look):
                continue
            plate = self.film.at(ms)
            if plate is None:
                seen = False
            elif look.lost(plate) > BLURRED:
                bad.append((shown, look.fill))
        return bad, seen


# ------------------------------------------------------------------ what helps

def _outlined(cue, language, width, colour):
    override = dict(cue.appearance_override or {})
    values = dict(outline_width=width, outline_color=colour)
    if language == 'translation':
        layer = dict(override.get('translation') or {})
        layer['style'] = {**(layer.get('style') or {}), **values}
        override['translation'] = layer
    else:
        override.update(values)
    return replace(cue, appearance_override=override)


def _moved(project, cue, changes):
    from .caption_group_transform import inverse_changes
    transform = dict(cue.transform or {})
    layers = {k: dict(v) for k, v in (transform.get(LAYER_KEY) or {}).items()}
    for language, values in changes.items():
        layers.setdefault(language, {}).update(inverse_changes(project, cue, values))
    return replace(cue, transform={**transform, LAYER_KEY: layers})


def _into(box, width, height):
    """How far to move ``box`` so that it stays off the edges."""
    margin = height*.03
    dx = max(margin - box.left(), 0.) or min(width - margin - box.right(), 0.)
    dy = max(margin - box.top(), 0.) or min(height - margin - box.bottom(), 0.)
    return dx, dy


def _cut(box, width, height):
    over = {'左边超出画面': -box.left(), '右边超出画面': box.right() - width,
            '上边超出画面': -box.top(), '下边超出画面': box.bottom() - height}
    reason = max(over, key=over.get)
    return reason if over[reason] > 1 else ''


class Check:
    def __init__(self, project, cancelled, film=None):
        self.project, self.cancelled = project, cancelled
        width, height = project.media.width or 1920, project.media.height or 1080
        scale = min(1., WIDTH/max(width, height))
        self.film = film or Film(project, max(2, round(width*scale)), max(2, round(height*scale)))
        self.reader = Reader(self.film)
        self.design = (int(project.render_settings.get('play_res_x', 1920)), int(project.render_settings.get('play_res_y', 1080)))

    def stop(self):
        if self.cancelled():
            raise InterruptedError()

    def outside(self, cue, groups, ms):
        """Why ``cue`` does not fit: a reason, or nothing."""
        group = [s for s in groups.get(cue.id, ()) if not _web(s.snap)]
        box = _group_box(group, ms)
        if box.isEmpty():
            return None
        if any(s.snap.resolved_caption.requires_split for s in group) or box.width() > self.design[0] or box.height() > self.design[1]:
            return '太长，画面里放不下'
        if reason := _cut(box, *self.design):
            return reason
        return None

    def _with(self, cue, near):
        return _place(self.project, [cue if c.id == cue.id else c for c in near], self.stop)

    def refit(self, cue, groups, near, ms):
        """The smallest change that puts the caption where it can be seen whole."""
        group = [s for s in groups[cue.id] if s.snap.text.strip()]
        if any(s.snap.caption_keys for s in group):
            return None, ''                                                 # its place is keyed: by hand
        width, height = self.design

        def shifted(source, rows, dx, dy):
            return _moved(self.project, source, {s.language: dict(position_x=round(s.snap.position_x + dx, 2),
                                                                  position_y=round(s.snap.position_y + dy, 2)) for s in rows})

        def fits(candidate):
            return self.outside(candidate, self._with(candidate, near), ms) is None

        box = _group_box(group, ms)
        if box.width() <= width*.94 and box.height() <= height*.94 and fits(candidate := shifted(cue, group, *_into(box, width, height))):
            return candidate, '移回画面里'
        for factor in (.85, .7, .55, .4):
            self.stop()
            smaller = _moved(self.project, cue, {s.language: dict(font_size=round(s.snap.font_size*factor, 1)) for s in group})
            if fits(smaller):
                return smaller, '缩小到放得下'
            rows = self._with(smaller, near).get(cue.id) or []
            box = _group_box(rows, ms)
            if not box.isEmpty() and box.width() <= width*.94 and box.height() <= height*.94:
                if fits(candidate := shifted(smaller, rows, *_into(box, width, height))):
                    return candidate, '缩小到放得下'
        return None, ''

    def clear(self, cue, near, ms):
        """An outline in the colour that stands off the letters, as thin as is enough."""
        label = ''
        for share in (.06, .09, .13):
            self.stop()
            group = self._with(cue, near).get(cue.id) or []
            bad, seen = self.reader.dim(group, ms)
            if not bad:
                return (cue, label) if seen else (None, '')
            for shown, fill in bad:
                old = max((float(s.get('width', 0) or 0) for s in shown.snap.strokes), default=0.)
                colour = '#000000' if fill > .18 else '#FFFFFF'
                before = next((str(s.get('color') or '') for s in shown.snap.strokes), '')
                same = old > 0 and before and (QColor(before).lightnessF() < .5) == (colour == '#000000')
                label = label or ('描边加粗' if same else '换描边颜色' if old > 0 else '加上描边')
                cue = _outlined(cue, shown.language, min(20., max(old, round(shown.snap.font_size*share*2)/2)), colour)
        group = self._with(cue, near).get(cue.id) or []
        return (None, '') if self.reader.dim(group, ms)[0] else (cue, label)

    def one(self, cue, groups, near, translations):
        group = groups[cue.id]
        ms = cue.start_ms + max(1, cue.end_ms - cue.start_ms)//2
        reasons, kinds, fixes, work = [], [], [], cue
        text = translation = None
        unknown = {s.language: _unknown(s.snap) for s in group if s.snap.text.strip() and not _web(s.snap)}
        chars = ''.join(dict.fromkeys(c for part in unknown.values() for c in part))
        if chars:
            kinds.append(MISSING)
            reasons.append('有字显示不出来')
            table = str.maketrans('', '', chars)
            if unknown.get('original'):
                text = ' '.join(cue.text.translate(table).split(' ')).strip()
            if unknown.get('translation'):
                translation = str(translations.get(cue.id) or '').translate(table).strip()
            fixes.append('删掉这个字' if text != '' and translation != '' else '')
        if reason := self.outside(cue, groups, ms):
            kinds.append(OUT)
            reasons.append(reason)
            moved, label = self.refit(work, groups, near, ms)
            work = moved or work
            fixes.append(label)
        bad, seen = self.reader.dim(group, ms)
        if bad:
            kinds.append(DIM)
            reasons.append('字和背景的颜色太接近')
            clear, label = self.clear(work, near, ms)
            work = clear or work
            fixes.append(label)
        if not kinds:
            return None, seen
        problem = Problem(cue.id, cue.start_ms, cue.end_ms, cue.text, kinds, reasons, state_of(cue, translations), chars)
        if all(fixes):          # half a repair would take the caption off the list with a fault left in it
            problem.fix = Fix(fixes,
                              dict(work.appearance_override) if work.appearance_override != cue.appearance_override else None,
                              dict(work.transform) if work.transform != cue.transform else None, text or None, translation or None)
        problem.picture = self.picture(cue, groups, near, ms)
        return problem, seen

    def picture(self, cue, groups, near, ms):
        """The caption with the film around it, for the list."""
        width, height = self.film.width, self.film.height
        behind = self.film.at(ms)
        image = behind.copy() if behind is not None else QImage(width, height, QImage.Format_ARGB32_Premultiplied)
        if behind is None:
            image.fill(QColor('#333944'))
        with QPainter(image) as painter:
            for shown in (s for c in near if c.start_ms <= ms < c.end_ms for s in groups.get(c.id, ())):
                if shown.snap.onscreen_plate and shown.language == 'original':
                    paint_plate(painter, shown.snap, 0., None, ms - shown.snap.start_ms, ms, width, height)
                painter.drawImage(0, 0, _ink(shown.snap, ms, width, height))
        box = _group_box(groups[cue.id], ms)
        box = QTransform.fromScale(width/self.design[0], height/self.design[1]).mapRect(box).intersected(QRectF(0, 0, width, height))
        wide = min(width, max(box.width()*1.15, width*.38))
        area = QRectF(0, 0, wide, min(height, wide*9/16))
        area.moveCenter(box.center() if not box.isEmpty() else QRectF(0, 0, width, height).center())
        area.moveLeft(min(max(0., area.left()), width - area.width()))
        area.moveTop(min(max(0., area.top()), height - area.height()))
        buffer = QBuffer()
        buffer.open(QIODevice.WriteOnly)
        image.copy(area.toAlignedRect()).scaled(256, 144, Qt.KeepAspectRatio, Qt.SmoothTransformation).convertToFormat(
            QImage.Format_RGB32).save(buffer, 'JPEG', 86)
        return bytes(buffer.data())


def check(project, *, cancelled=lambda: False, progress=lambda done, total, found: None, film=None) -> Report:
    """Look at every caption that is shown. Stopped half way it reports what it has seen so far."""
    work = Check(project, cancelled, film)
    rows = sorted(projected_cues(project), key=lambda c: (c.start_ms, c.end_ms, c.id))
    translations = translations_of(project.generation_metadata)
    report, carry = Report(len(rows)), []
    try:
        for first in range(0, len(rows), BATCH):
            batch = rows[first:first + BATCH]
            last, end = first + len(batch), max(c.end_ms for c in batch)
            while last < len(rows) and rows[last].start_ms < end:
                last += 1
            carry = [c for c in carry if c.end_ms > batch[0].start_ms - NEAR_MS]
            around = carry + rows[first:last]
            groups = _place(project, around, work.stop)
            for number, cue in enumerate(batch, first + 1):
                work.stop()
                if cue.id in groups:
                    near = [c for c in around if c.start_ms < cue.end_ms + NEAR_MS and cue.start_ms - NEAR_MS < c.end_ms]
                    problem, seen = work.one(cue, groups, near, translations)
                    report.unseen += not seen
                    if problem:
                        report.problems.append(problem)
                report.checked = number
                progress(number, len(rows), len(report.problems))
            carry += batch
    except InterruptedError:
        pass
    finally:
        work.film.close()
    return report


# ------------------------------------------------------------------ writing the fixes

def as_they_are(project, problems):
    """{problem id: (its caption, what the caption holds now)}, without the captions that are gone."""
    from ..projects.document_read import read_selected
    keys = {p.id: next(iter(target_ids(project, [p.id]))) for p in problems}
    rows = {c.id: c for c in read_selected(project, set(keys.values()))}
    translations = translations_of(project.generation_metadata)
    return {name: (rows[key], state_of(rows[key], translations)) for name, key in keys.items() if key in rows}


def apply(page, problems, label):
    """Write the fixes as one step of the undo list. Returns what the captions hold afterwards, {problem id: state},
    and how many were left because they are locked."""
    from ..timeline.caption_locks import locked_ids
    from ..timeline.history_steps import one_step
    from ..timeline.studio_commands import SetCueFieldsCommand, SetCuesPresentationCommand, SetCueTranslationCommand
    project, stack = page.project, page.undo_stack
    problems = [p for p in problems if p.fix]
    now = as_they_are(project, problems)
    ready = [(p, now[p.id][0]) for p in problems if p.id in now and now[p.id][1] == p.before]
    locked = locked_ids(project, page, [c.id for _, c in ready]) if ready else set()
    ready, held = [row for row in ready if row[1].id not in locked], len({c.id for _, c in ready} & locked)
    if not ready:
        return {}, held
    targets = {c.id: (c, p.fix) for p, c in reversed(ready)}
    looks = {key: (c, f) for key, (c, f) in targets.items() if f.appearance is not None or f.transform is not None}
    with one_step(stack, label):
        if looks:
            first = next(iter(looks.values()))[0]
            stack.push(SetCuesPresentationCommand(
                project, looks, style_id=first.style_id, effect_id=first.effect_id,
                style_ids={k: c.style_id for k, (c, _) in looks.items()}, effect_ids={k: c.effect_id for k, (c, _) in looks.items()},
                appearance_overrides={k: f.appearance for k, (_, f) in looks.items() if f.appearance is not None},
                transform_overrides={k: f.transform for k, (_, f) in looks.items() if f.transform is not None},
                merge_enabled=False, text=label, changed=page._changed))
        for key, (_, fix) in targets.items():
            if fix.text is not None:
                stack.push(SetCueFieldsCommand(project, key, {'text': fix.text}, label, page._changed))
            if fix.translation is not None:
                stack.push(SetCueTranslationCommand(project, key, fix.translation, page._changed))
    after = as_they_are(project, [p for p, _ in ready])
    return {name: state for name, (_, state) in after.items() if state != now[name][1]}, held
