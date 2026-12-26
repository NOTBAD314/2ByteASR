"""「章节向导」: the 章节进度条 in three steps, ① 分章 → ② 外观 → ③ 位置与检查 (2026-12-10).

User (2026-12-10): 「現在章節工具也非常難用 也要給我設計三版草稿看看讓其更好用且更方便調用AI設計和規劃。」
Of the three drafts the user chose draft 2 (``tmp/studio-feedback-20261210/drafts-chapters/draft-2*.png``):
a window in the app's own rounded frame over the workbench; the steps can be switched back and forth
and 「完成」 is there at every step.

Two kinds of change, as in the window this replaced:

- a direct edit (a click between two sentences, a title, a dragged boundary, a position or a colour)
  is written at once, one undo step each;
- a whole set made for the user (AI 分章, 本机分析, chapters from the markers, the cuts or cut evenly, a look
  clicked in step ②, an AI look) is only previewed, in the wizard and in the workbench preview,
  until 「采用」 / 「套用」 (or 「…并下一步」 / 「…并完成」) writes it as one undo step. Edits made in
  the manuscript while AI chapters are previewed change the preview.

「取消」 puts the bar back as it was when the wizard opened (the wizard's own steps are undone when
they are the last ones, otherwise one 「恢复」 step is written). The preview draws the frame at the
playhead with ``chapter_progress_bar.paint_on`` and the captions over it, the order of every export.
While the wizard is open it knows where the captions are (sampled, off the GUI thread) and moves a bar
with 「自动避开字幕」 on off them whenever it is written (``ChapterBar.adjust``).
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import queue
import tempfile
import threading

from PySide6.QtCore import QObject, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QStackedWidget,
                               QToolButton, QToolTip, QVBoxLayout, QWidget)

from ..i18n import bind_text, tr
from ..playback import chapter_bar_placement as placement
from ..playback import chapter_progress_bar as bar

STEPS = (('split', '分章'), ('look', '外观'), ('place', '位置与检查'))
NEXT_LABELS = ('下一步：外观', '下一步：位置与检查')
ADOPT_NEXT = ('采用并下一步：外观', '套用并下一步：位置与检查')
FRAME_DELAY_MS = 220        # the frame is fetched once the clicks settle
SAMPLED_CAPTIONS = 80       # captions measured for 「自动避开字幕」 (one per style / speaker / length)
WIZARD_SIZE = (1600, 930)
HELP = ('① 分章：AI 读字幕分章，或用本机分析（不用 AI，还会列出重点，点一条就跳过去）、时间轴标记、主轨切点、均分；在稿子里两句之间点一下分章，再点一下取消，'
        '小标题直接改。\n② 外观：点一套先在大画面里看，「套用」才换；也可以一句话或一张参考图让 AI 设计 3 套。\n'
        '③ 位置与检查：条放哪、压没压字幕（压住的画红框），每个分界前后各播 3 秒看一眼；每章的标题、时间、颜色在这里改。'
        '外观细调在第 ② 步的「更多细调」。\n'
        '改分界、改标题马上写进工程，每一步都能撤销；整套生成的章节和外观先预览，点「采用」/「套用」才写入。')


def _theme():
    from ..design.studio_theme import _active_theme
    return _active_theme(None)


def _wash(colour, alpha):
    found = QColor(colour)
    return f'rgba({found.red()},{found.green()},{found.blue()},{alpha})'


# ---------------------------------------------------------------- work off the GUI thread

def grab_frame(frozen, ms, ffmpeg) -> QImage | None:
    """The film's picture at ``ms`` without the chapter bar and without captions (None: no picture)."""
    from ..exports.frame_export import save_project_frame
    from ..exports.video_export import capture_video_graph
    from ..timeline.pip_keyframes import sample_frame_graph
    graph = sample_frame_graph(capture_video_graph(frozen), ms)
    graph.pop(bar.KEY, None)
    with tempfile.TemporaryDirectory(prefix='2byte-chapter-frame-') as directory:
        result = save_project_frame(frozen, graph, ms, directory, 'chapter', subtitles=False,
                                    require_video_frame=True, ffmpeg=ffmpeg)
        image = QImage(result['path'])
    return None if image.isNull() else image


def caption_layer(project, cues, ms, width, height) -> QImage | None:
    """The captions showing at ``ms``, drawn by the caption renderer on a transparent picture."""
    from ..caption_style.visual_snapshot import build_visual_cue_snapshot
    from ..rendering.advanced_live_renderer import render_live_snapshot
    image = None
    for cue in cues:
        if not cue.start_ms <= ms < cue.end_ms:
            continue
        snapshot = build_visual_cue_snapshot(project, cue.id, width=width, height=height, resolved_cue=cue)
        if snapshot is None:
            continue
        layer = render_live_snapshot(snapshot, width=width, height=height)
        if layer is None or layer.isNull():
            continue
        if image is None:
            image = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
            image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        painter.drawImage(QRect(0, 0, width, height), layer)
        painter.end()
    return image


def sample_captions(cues, limit=SAMPLED_CAPTIONS) -> list:
    """The captions whose place stands for the others: the longest of every style, speaker, length and
    own transform (a moved caption is its own group)."""
    groups = {}
    for cue in cues:
        text = str(getattr(cue, 'text', '') or '').strip()
        if not text:
            continue
        key = (getattr(cue, 'style_id', ''), getattr(cue, 'speaker_id', ''), min(len(text) // 8, 12),
               text.count('\n'), repr(getattr(cue, 'transform', None))[:400])
        best = groups.get(key)
        if best is None or len(text) > len(str(best.text)):
            groups[key] = cue
    return sorted(groups.values(), key=lambda cue: -len(str(cue.text)))[:limit]


def caption_rects(project, cues, width, height) -> list[QRectF]:
    """Where the sampled captions are on the ``width`` x ``height`` picture."""
    from ..caption_style.collision_layout import visual_bounds
    from ..caption_style.visual_snapshot import build_visual_cue_snapshot
    rects = []
    for cue in cues:
        snapshot = build_visual_cue_snapshot(project, cue.id, width=width, height=height, resolved_cue=cue)
        if snapshot is None:
            continue
        bounds = visual_bounds(snapshot)
        if bounds is None or bounds.isEmpty():
            continue
        rects.extend(placement.scaled_rects([bounds], (snapshot.playres_x, snapshot.playres_y), (width, height)))
    return rects


class _Mail(QObject):
    frame = Signal(int, object, object)     # serial, frame, caption layer
    measured = Signal(object, int)          # rects (None when it failed), captions sampled
    clip = Signal(int, int, object, object)     # token, ms, frame, caption layer (step ③'s 「播分界前后 3 秒」)


def picture_at(frozen, captions, cues, ms, size, ffmpeg):
    """(frame, caption layer) at ``ms`` on the worker; either is None when there is none."""
    try:
        frame = grab_frame(frozen, ms, ffmpeg)
    except Exception:  # noqa: BLE001 - no picture here (empty track, audio only): a plain backdrop
        frame = None
    try:
        layer = caption_layer(captions, cues, ms, *size) if captions is not None else None
    except Exception:  # noqa: BLE001
        layer = None
    return frame, layer


# ---------------------------------------------------------------- AI requests of steps ① and ②

class AiJob:
    """One AI request off the GUI thread. ``work(cancelled, report)`` runs on a thread (``cancelled()``
    says 「取消」 was clicked, ``report(value)`` hands ``on_progress`` a value); every 120 ms the GUI
    thread looks for news, and when the work is over ``on_finished(kind, value)`` gets ('done', its
    result), ('failed', the exception) or ('cancelled', None)."""

    def __init__(self, owner, work, on_finished, *, on_progress=None, name='chapter-wizard-ai'):
        self._cancel, self._mailbox = threading.Event(), queue.Queue()
        self._on_finished, self._on_progress = on_finished, on_progress
        self._timer = QTimer(owner)
        self._timer.setInterval(120)
        self._timer.timeout.connect(self._poll)
        cancel, mailbox = self._cancel, self._mailbox

        def run():
            try:
                mailbox.put(('done', work(cancel.is_set, lambda value: mailbox.put(('progress', value)))))
            except Exception as exc:  # noqa: BLE001 - shown in the window, never raised into Qt
                mailbox.put(('failed', exc))

        self._timer.start()
        threading.Thread(target=run, daemon=True, name=name).start()

    def cancel(self):
        self._cancel.set()

    def _poll(self):
        while True:
            try:
                kind, value = self._mailbox.get_nowait()
            except queue.Empty:
                return
            if kind != 'progress':
                break
            if self._on_progress is not None:
                self._on_progress(value)
        self._timer.stop()
        self._timer.deleteLater()
        self._on_finished('cancelled' if self._cancel.is_set() else kind, value)


def error_text(exc) -> str:
    """A failed AI request in the window's words: no keys or tokens, at most 200 characters."""
    from ..media.link_download import redact
    return redact(str(exc) or type(exc).__name__)[:200]


def text_ai_missing() -> bool:
    """No API key for the text AI of 「字幕校对 / 润色」, the one both AI steps use."""
    from ..caption_design.studio_ai import GLOBAL_PROVIDER_REGISTRY
    from ..providers.llm_config import text_ai_key_missing
    return bool(text_ai_key_missing(GLOBAL_PROVIDER_REGISTRY.settings(), 'polish'))


def open_ai_settings(page, on_finished):
    """「设置 → AI 服务」 of the main window; ``on_finished()`` when it closes."""
    opener = getattr(page.window(), '_open_ai_settings_dialog', None)
    if callable(opener):
        opener(on_finished=lambda *_: on_finished())


def small_button(text, slot, name='cwSmall'):
    button = QPushButton()
    button.setObjectName(name)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    bind_text(button, text)
    button.clicked.connect(slot)
    return button


# ---------------------------------------------------------------- the picture

class FramePreview(QWidget):
    """The picture as the film shows it: frame, bar, captions. With ``marks`` (step ③) the measured captions
    are framed in dashed green, the bar in amber (with how far it is from them) and the captions it
    covers boxed in red, each with its label as the draft draws it (not while ``quiet``: a boundary
    playing); ``badge`` is a chip in the top right corner (a leading ▶ in the accent). ``fit_width``: as
    tall as the width needs (at most ``max_height``), the step's other parts right under it."""

    def __init__(self, wizard, step, *, marks=False, fit_width=False, parent=None):
        super().__init__(parent)
        self.wizard, self.step, self.show_marks = wizard, step, marks
        self.badge, self.quiet = '', False
        self.max_height = 1 << 20
        self._zones = (None, [])
        self.setObjectName('chapterWizardPreview')
        self.setMinimumSize(360, 203)
        self.setSizePolicy(QSizePolicy.Policy.Expanding,
                           QSizePolicy.Policy.Preferred if fit_width else QSizePolicy.Policy.Expanding)
        self._key = None
        self._picture = None

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        film_w, film_h = self.wizard.film_size
        return max(203, min(self.max_height, round(width * film_h / max(1, film_w))))

    def sizeHint(self):
        return QSize(640, self.heightForWidth(640))

    def picture_rect(self) -> QRect:
        film_w, film_h = self.wizard.film_size
        scale = min(self.width() / max(1, film_w), self.height() / max(1, film_h))
        width, height = max(1, round(film_w * scale)), max(1, round(film_h * scale))
        return QRect((self.width() - width) // 2, (self.height() - height) // 2, width, height)

    def _compose(self, size: QSize, setting) -> QImage:
        wizard = self.wizard
        picture = QImage(size, QImage.Format.Format_ARGB32_Premultiplied)
        painter = QPainter(picture)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        if wizard.frame is not None:
            painter.drawImage(QRect(QPoint(0, 0), size), wizard.frame)
        else:
            sky = QLinearGradient(0, 0, size.width(), size.height())
            sky.setColorAt(0, QColor('#2b3550'))
            sky.setColorAt(.6, QColor('#3f3552'))
            sky.setColorAt(1, QColor('#6b4d45'))
            painter.fillRect(picture.rect(), sky)
        painter.end()
        bar.paint_on(picture, dict(setting, enabled=True), float(wizard.time_ms))
        if wizard.captions is not None:
            painter = QPainter(picture)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.drawImage(QRect(QPoint(0, 0), size), wizard.captions)
            painter.end()
        return picture

    def paintEvent(self, event):
        wizard = self.wizard
        theme = _theme()
        rect = self.picture_rect()
        setting = wizard.shown(self.step)
        key = (rect.size().toTuple(), wizard.frame_serial, wizard.frame is None, wizard.time_ms,
               json.dumps(setting, sort_keys=True))
        if key != self._key or self._picture is None:
            self._picture = self._compose(rect.size(), setting)
            self._key = key
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(rect), 10, 10)
        painter.setClipPath(clip)
        painter.drawImage(rect.topLeft(), self._picture)
        if self.show_marks and wizard.caption_boxes and not self.quiet:
            self._paint_marks(painter, rect, setting, theme)
        painter.setClipping(False)
        notes = []
        if wizard.frame is None:
            notes.append(tr('正在取画面…') if wizard.frame_loading else tr('这一刻没有画面：用示意底色'))
        if not setting['enabled']:
            notes.append(tr('关着：成片里不显示'))
        font = QFont(self.font())
        font.setPixelSize(12)
        painter.setFont(font)
        x = rect.x() + 10
        for note in notes:
            width = painter.fontMetrics().horizontalAdvance(note) + 18
            self._pill(painter, QRectF(x, rect.y() + 10, width, 22), note)
            x += width + 6
        if self.badge:
            self._chip(painter, rect, self.badge, theme)
        painter.end()

    @staticmethod
    def _chip(painter, rect, words, theme):
        """The draft's ``chip`` in the top right corner: 28 px, a ▶ in the accent before the words."""
        font = QFont(painter.font())
        font.setPixelSize(13)
        font.setBold(True)
        painter.setFont(font)
        play = words.startswith('▶ ')
        text = words[2:] if play else words
        width = painter.fontMetrics().horizontalAdvance(text) + 22 + (16 if play else 0)
        chip = QRectF(rect.right() - 12 - width, rect.y() + 12, width, 28)
        path = QPainterPath()
        path.addRoundedRect(chip, 7, 7)
        painter.fillPath(path, QColor(20, 18, 15, 210))
        x = chip.x() + 11
        if play:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.accent_hover))
            middle = chip.center().y()
            painter.drawPolygon(QPolygonF([QPointF(x, middle - 5), QPointF(x + 8, middle), QPointF(x, middle + 5)]))
            x += 16
        painter.setPen(QColor(theme.text))
        painter.drawText(QRectF(x, chip.y(), chip.right() - x - 8, chip.height()),
                         Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)

    @staticmethod
    def _pill(painter, pill, words, colour=None, back=QColor(18, 14, 20, 210)):
        path = QPainterPath()
        path.addRoundedRect(pill, pill.height() / 2, pill.height() / 2)
        painter.fillPath(path, back)
        painter.setPen(QColor(colour or '#ffffff'))
        painter.drawText(pill, Qt.AlignmentFlag.AlignCenter, words)

    @staticmethod
    def _tag(painter, box, words, colour, back, below=False, at=None):
        """A label on a box's top left (``below``: under it; ``at``: its own top left), as the draft's
        ``.ov .lb``; its rect."""
        width = painter.fontMetrics().horizontalAdvance(words) + 16
        if at is not None:
            tag = QRectF(at.x(), at.y(), width, 20)
        else:
            tag = QRectF(box.x() - 1, box.bottom() + 4 if below else box.y() - 24, width, 20)
        path = QPainterPath()
        path.addRoundedRect(tag, 6, 6)
        painter.fillPath(path, QColor(back))
        painter.setPen(QColor(colour))
        painter.drawText(tag, Qt.AlignmentFlag.AlignCenter, words)
        return tag

    def _paint_marks(self, painter, rect, setting, theme):
        """The draft's overlays: captions measured (dashed green), the bar (amber, with its distance from
        them) and the captions it covers (red, 「压住字幕」)."""
        wizard = self.wizard
        width, height = wizard.film_size
        sx, sy = rect.width() / max(1, width), rect.height() / max(1, height)

        def place(box):
            return QRectF(rect.x() + box.x() * sx, rect.y() + box.y() * sy, box.width() * sx, box.height() * sy)

        if self._zones[0] is not wizard.caption_boxes:
            self._zones = (wizard.caption_boxes, placement.zones(wizard.caption_boxes, gap=12 * height / 1080))
        font = QFont(self.font())
        font.setPixelSize(12)
        font.setBold(True)
        painter.setFont(font)
        hits = placement.collisions(setting, wizard.caption_boxes, width, height) if setting['chapters'] else []
        zones = [place(zone) for zone in self._zones[1]]
        painter.setPen(QPen(QColor('#8fd08a'), 2, Qt.PenStyle.DashLine))
        painter.setBrush(QColor(143, 208, 138, 26))
        for zone in zones:
            painter.drawRoundedRect(zone, 6, 6)
        strip = None
        if setting['chapters']:
            strip = place(placement.occupied(setting, width, height)).adjusted(-4, -4, 4, 4)
            painter.setPen(QPen(QColor('#f0c35a'), 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(strip, 8, 8)
        painter.setPen(QPen(QColor('#ff6b5b'), 2))
        painter.setBrush(QColor(255, 80, 60, 41))
        for index in hits:
            painter.drawRoundedRect(place(wizard.caption_boxes[index]).adjusted(-2, -2, 2, 2), 6, 6)

        taken = []
        if strip is not None:
            gap = placement.clearance(setting, wizard.caption_boxes, width, height)
            if hits:
                words = tr('章节条 · 压住字幕')
            elif gap is not None:
                words = tr('章节条 · 离字幕 {px} px', px=round(gap[0] * 1080 / max(1, height)))
            else:
                words = tr('章节条')
            above = QRectF(strip.x(), strip.y() - 24, 10, 20)
            below = ((any(above.intersects(zone) for zone in zones) or above.top() < rect.top())
                     and strip.bottom() + 26 < rect.bottom())
            taken.append(self._tag(painter, strip, words, '#ffe2a0', '#5a4718', below=below))
        if hits:
            box = place(wizard.caption_boxes[hits[0]]).adjusted(-2, -2, 2, 2)
            self._tag(painter, box, tr('压住字幕'), '#ffc2b8', '#5a2620')
        elif zones:
            # Over the captions' top left as the draft has it; under them, beside them or just 「字幕区」
            # when the bar or the picture's edge is in the way.
            zone, blocked = zones[0], taken + ([strip] if strip is not None else [])
            metrics = painter.fontMetrics()
            for words in (tr('字幕区：量了 {count} 句有代表性的字幕', count=wizard.captions_sampled), tr('字幕区')):
                width = metrics.horizontalAdvance(words) + 16
                spots = (QPointF(zone.x() - 1, zone.y() - 24), QPointF(zone.x() - 1, zone.bottom() + 4),
                         QPointF(zone.right() + 8, zone.center().y() - 10),
                         QPointF(zone.left() - 8 - width, zone.center().y() - 10))
                spot = next((spot for spot in spots if QRectF(rect).contains(QRectF(spot.x(), spot.y(), width, 20))
                             and not any(QRectF(spot.x(), spot.y(), width, 20).intersects(other) for other in blocked)),
                            None)
                if spot is not None:
                    self._tag(painter, zone, words, '#bfe8b9', '#2e4a2c', at=spot)
                    break


# ---------------------------------------------------------------- the frame of the window

class StepChip(QPushButton):
    def __init__(self, number, label, parent=None):
        super().__init__(parent)
        self.number = number
        self.setObjectName('chapterWizardStep')
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.done = False
        bind_text(self, label)
        self.setFixedHeight(32)

    def sizeHint(self):
        hint = super().sizeHint()
        return QSize(hint.width() + 36, 32)

    def paintEvent(self, event):
        theme = _theme()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        current = self.isChecked()
        circle = QRectF(4, 5, 22, 22)
        if current:
            painter.setBrush(QColor(theme.accent))
            painter.setPen(Qt.PenStyle.NoPen)
        else:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(theme.accent if self.done else theme.text_muted), 1.6))
        painter.drawEllipse(circle)
        font = QFont(self.font())
        font.setPixelSize(12)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor(theme.text_on_accent if current else (theme.accent if self.done else theme.text_muted)))
        painter.drawText(circle, Qt.AlignmentFlag.AlignCenter, '✓' if self.done and not current else str(self.number))
        font.setPixelSize(14)
        font.setBold(current)
        painter.setFont(font)
        painter.setPen(QColor(theme.text if current or self.underMouse() else theme.text_secondary))
        painter.drawText(QRectF(34, 0, self.width() - 34, self.height()), Qt.AlignmentFlag.AlignVCenter, self.text())
        painter.end()


class _Pages(QStackedWidget):
    """The three steps. Windows makes a window as tall as its wrapped texts would like to be, past the bottom of a
    small screen; the steps scroll what does not fit, so they ask for no height of their own."""

    def hasHeightForWidth(self):
        return False


class ChapterWizard(QDialog):
    def __init__(self, page):
        super().__init__(page)
        from .chapter_bar_ui import chapter_bar
        from ..timeline.studio_edit_sequence import projected_cues
        from .chapter_plan_ai import spoken
        self.page, self.controller, self.project = page, chapter_bar(page), page.project
        self.setObjectName('chapterWizard')
        self.setWindowTitle(tr('章节向导'))
        self.setModal(False)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        stack = page.undo_stack
        self.opened, self.opened_index = self.controller.stored(), stack.index()
        self.cues = spoken(projected_cues(self.project, domain='timeline'))
        self.speakers = {speaker.id: speaker.name or speaker.id for speaker in getattr(self.project, 'speakers', ())}
        from .timeline_file_drop import canvas_size
        self.film_size = canvas_size(self.project)
        self.step = 0
        self.pending_chapters = None        # rows previewed in step ①
        self.pending_label = ''
        self.pending_source = ''            # step ①'s source that made them: 'ai' / 'content' / 'markers' / 'cuts' / 'even'
        self.pending_ai_titles: set[str] = set()
        self.ai_titles: set[str] = set()    # chapters (ids) whose title the AI wrote, this session
        self.pending_look = None            # (name, values) previewed in step ②
        self.playing = False                # step ③ plays a boundary: the stills wait
        self._previewing = False
        self._closing = False
        self.time_ms = min(self.controller.playhead_ms(), max(0, self.controller.duration_ms() - 1))
        self.frame, self.captions, self.frame_serial, self.frame_loading = None, None, 0, False
        self.caption_boxes, self.captions_sampled = None, 0
        self._caption_project = None        # the captions, frozen once for the worker
        self._mail = _Mail(self)
        self._mail.frame.connect(self._frame_arrived)
        self._mail.measured.connect(self._measured)
        # One worker: frames and the captions' places take turns on the same frozen project.
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='chapter-wizard')
        self._frame_timer = QTimer(self, singleShot=True, interval=FRAME_DELAY_MS)
        self._frame_timer.timeout.connect(self._fetch_frame)

        from ..app import ui_zoom
        from ..design.studio_theme import build_studio_qss
        # One sheet at the zoom, before the children are built: no second polish when it shows.
        ui_zoom.set_sheet(self, build_studio_qss() + self._style(), emphasis=False)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.root = QFrame()
        self.root.setObjectName('chapterWizardRoot')
        outer.addWidget(self.root)
        layout = QVBoxLayout(self.root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._build_top())
        self.pages = _Pages()
        self.pages.setObjectName('chapterWizardPages')
        layout.addWidget(self.pages, 1)
        from .chapter_wizard_look import LookStep
        from .chapter_wizard_place import PlaceStep
        from .chapter_wizard_split import SplitStep
        self.split = SplitStep(self)
        self.look = LookStep(self)
        self.place = PlaceStep(self)
        self.steps = (self.split, self.look, self.place)
        for step in self.steps:
            self.pages.addWidget(step)
        layout.addWidget(self._build_foot())
        from ..app.rounded_window import RoundedWindow
        self.chrome = RoundedWindow(self, self.root, title_areas=[self.top_bar], buttons=self.window_buttons)
        self._fit_screen()
        self.controller.adjust = self._adjust
        self.controller.changed.connect(self._controller_changed)
        self.finished.connect(lambda _result: self._cleanup())     # Esc closes through reject()
        self._fetch_frame()                     # the first picture before the captions are measured
        self._start_measuring()
        self.go(0)

    # ---- construction
    def _build_top(self):
        from .looks_studio_dialog import StudioWindowButtons
        top = self.top_bar = QFrame()
        top.setObjectName('chapterWizardTop')
        top.setFixedHeight(58)
        row = QHBoxLayout(top)
        row.setContentsMargins(20, 0, 12, 0)
        row.setSpacing(10)
        icon = QLabel()
        icon.setObjectName('chapterWizardIcon')
        from ..design.themed_icons import themed_icon
        icon.setPixmap(themed_icon('fa5s.bookmark', 'accent').pixmap(14, 14))
        icon.setFixedSize(30, 30)
        icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        row.addWidget(icon)
        title = QLabel()
        title.setObjectName('chapterWizardTitle')
        bind_text(title, '章节向导')
        row.addWidget(title)
        row.addSpacing(60)
        self.chips = []
        for index, (_key, label) in enumerate(STEPS):
            if index:
                line = QFrame()
                line.setObjectName('chapterWizardStepLine')
                line.setFixedSize(48, 2)
                row.addWidget(line)
            chip = StepChip(index + 1, label)
            chip.setObjectName(f'chapter_wizard_step_{index + 1}')
            chip.clicked.connect(lambda _c=False, at=index: self.go(at))
            row.addWidget(chip)
            self.chips.append(chip)
        row.addStretch(1)
        help_button = QToolButton()
        help_button.setObjectName('chapterWizardHelp')
        help_button.setText('?')
        bind_text(help_button, '章节向导怎么用', property='toolTip')
        help_button.clicked.connect(lambda: QToolTip.showText(
            help_button.mapToGlobal(help_button.rect().bottomLeft()), tr(HELP), help_button))
        row.addWidget(help_button)
        self.window_buttons = StudioWindowButtons(self)
        row.addWidget(self.window_buttons)
        return top

    def _build_foot(self):
        foot = QFrame()
        foot.setObjectName('chapterWizardFoot')
        foot.setFixedHeight(64)
        row = QHBoxLayout(foot)
        row.setContentsMargins(20, 0, 20, 0)
        row.setSpacing(10)
        self.back_button = QPushButton()
        self.back_button.setObjectName('chapterWizardSecondary')
        self.back_button.clicked.connect(lambda: self.go(self.step - 1))
        row.addWidget(self.back_button)
        self.info = QLabel()
        self.info.setObjectName('chapterWizardInfo')
        self.info.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        row.addWidget(self.info, 1)
        self.cancel_button = QPushButton()
        self.cancel_button.setObjectName('chapterWizardSecondary')
        bind_text(self.cancel_button, '取消')
        bind_text(self.cancel_button, '章节进度条回到打开向导时的样子', property='toolTip')
        self.cancel_button.clicked.connect(self.cancel)
        row.addWidget(self.cancel_button)
        self.finish_button = QPushButton()
        self.finish_button.setObjectName('chapterWizardSecondary')
        self.finish_button.clicked.connect(self.finish)
        row.addWidget(self.finish_button)
        self.next_button = QPushButton()
        self.next_button.setObjectName('chapterWizardPrimary')
        self.next_button.clicked.connect(self.next)
        row.addWidget(self.next_button)
        return foot

    def _fit_screen(self):
        from ..app.rounded_window import SHADOW
        screen = (self.page.screen() or self.screen()).availableGeometry()
        edge = 2 * SHADOW
        width = min(WIZARD_SIZE[0] + edge, screen.width() - 40)
        height = min(WIZARD_SIZE[1] + edge, screen.height() - 40)
        self.setMinimumSize(min(1100 + edge, screen.width() - 40), min(680 + edge, screen.height() - 40))
        self.resize(width, height)
        self.move(screen.x() + (screen.width() - width) // 2, screen.y() + (screen.height() - height) // 2)

    @staticmethod
    def _style():
        from ..design.ui_theme import blend_hex
        theme = _theme()
        on_accent = getattr(theme, 'text_on_accent', '') or '#ffffff'
        return f'''
QDialog#chapterWizard {{background:transparent;color:{theme.text}}}
QFrame#chapterWizardRoot {{background:{theme.app_background};border:none}}
QFrame#chapterWizardTop {{background:{theme.panel};border-bottom:1px solid {theme.border}}}
QFrame#chapterWizardFoot {{background:{theme.panel};border-top:1px solid {theme.border}}}
QFrame#chapterWizardStepLine {{background:{theme.border_strong}}}
QDialog#chapterWizard QLabel {{background:transparent;color:{theme.text_secondary};font-size:13px}}
QDialog#chapterWizard QLabel#chapterWizardTitle {{color:{theme.text};font-size:17px;font-weight:700}}
QDialog#chapterWizard QLabel#chapterWizardIcon {{background:{theme.accent_soft};border-radius:8px}}
QDialog#chapterWizard QLabel#chapterWizardInfo {{color:{theme.text_muted};font-size:12px}}
QDialog#chapterWizard QLabel#cwHeading {{color:{theme.text};font-size:14px;font-weight:700}}
QDialog#chapterWizard QLabel#cwMuted {{color:{theme.text_muted};font-size:12px}}
QDialog#chapterWizard QLabel#cwNumber {{color:{theme.text};font-size:22px;font-weight:700}}
QDialog#chapterWizard QLabel#cwBunnyText {{color:{theme.text};font-size:13px}}
QDialog#chapterWizard QLabel#cwNote {{color:{theme.text};font-size:12px}}
QDialog#chapterWizard QLabel#cwCheck {{color:{theme.text};font-size:13px;padding:2px 0}}
QDialog#chapterWizard QLabel#cwCheck[tone="bad"] {{color:{theme.danger}}}
QDialog#chapterWizard QLabel#cwCheck[tone="good"] {{color:{theme.success}}}
QPushButton#chapterWizardStep, QPushButton[objectName^="chapter_wizard_step_"] {{background:transparent;border:none}}
QToolButton#chapterWizardHelp {{background:{theme.surface_elevated};color:{theme.text};border:none;border-radius:14px;
  min-width:28px;max-width:28px;min-height:28px;max-height:28px;font-weight:700}}
QToolButton#chapterWizardHelp:hover {{background:{theme.selected}}}
QDialog#chapterWizard QPushButton#chapterWizardPrimary {{background:{theme.accent};color:{on_accent};border:none;
  border-radius:9px;padding:0 22px;min-height:36px;font-size:14px;font-weight:700}}
QDialog#chapterWizard QPushButton#chapterWizardPrimary:hover {{background:{theme.accent_hover}}}
QDialog#chapterWizard QPushButton#chapterWizardSecondary {{background:{theme.surface_elevated};color:{theme.text};
  border:1px solid {theme.border};border-radius:9px;padding:0 16px;min-height:36px;font-size:13px}}
QDialog#chapterWizard QPushButton#chapterWizardSecondary:hover {{background:{theme.selected}}}
QDialog#chapterWizard QPushButton#cwSmall {{background:{theme.surface_elevated};color:{theme.text};border:1px solid {theme.border};
  border-radius:7px;padding:0 10px;min-height:28px;font-size:12px}}
QDialog#chapterWizard QPushButton#cwSmall:hover {{background:{theme.selected}}}
QDialog#chapterWizard QPushButton#cwSmall:disabled {{color:{theme.disabled}}}
QDialog#chapterWizard QPushButton#cwAccent {{background:{theme.accent};color:{on_accent};border:none;border-radius:7px;
  padding:0 12px;min-height:28px;font-size:12px;font-weight:700}}
QDialog#chapterWizard QPushButton#cwAccent:hover {{background:{theme.accent_hover}}}
QDialog#chapterWizard QPushButton#cwAccent:disabled {{background:{theme.surface_elevated};color:{theme.disabled}}}
QDialog#chapterWizard QPushButton#cwSource {{background:transparent;color:{theme.text_secondary};border:none;border-radius:8px;
  padding:0 12px;min-height:30px;font-size:13px}}
QDialog#chapterWizard QPushButton#cwSource:hover {{color:{theme.text};background:{_wash(theme.text, 14)}}}
QDialog#chapterWizard QPushButton#cwSource:checked {{background:{theme.accent_soft};color:{theme.text};font-weight:700}}
QDialog#chapterWizard QPushButton#cwChip {{background:{theme.surface_elevated};color:{theme.text_secondary};border:1px solid transparent;
  border-radius:7px;padding:0 9px;min-height:26px;font-size:12px}}
QDialog#chapterWizard QPushButton#cwChip:hover {{color:{theme.text}}}
QDialog#chapterWizard QPushButton#cwChip:checked {{background:{theme.accent_soft};border-color:{theme.accent};color:{theme.text};font-weight:700}}
QFrame#cwSources {{background:{theme.panel};border:1px solid {theme.border};border-radius:10px}}
QFrame#cwCard {{background:{theme.panel};border:1px solid {theme.border};border-radius:12px}}
QFrame#cwBunny {{background:{_wash(theme.accent, 26)};border:1px solid {_wash(theme.accent, 70)};border-radius:12px}}
QFrame#cwWarn {{background:{theme.warning_soft};border:1px solid {theme.warning};border-radius:10px}}
QFrame#cwCandidate {{background:{theme.panel};border:1px solid {theme.border};border-radius:12px}}
QFrame#cwCandidate[previewing="true"] {{border:2px solid {theme.accent};background:{theme.selected}}}
QFrame#cwPill {{background:rgba(18,14,20,215);border:1px solid rgba(255,255,255,40);border-radius:16px}}
QFrame#cwRc {{background:{theme.surface_elevated};border:1px solid {theme.border};border-radius:14px}}
QFrame#cwAlert {{background:{blend_hex(theme.surface_elevated, theme.danger, .08)};border:1px solid {blend_hex(theme.border, theme.danger, .4)};border-radius:14px}}
QFrame#cwGroup {{background:transparent;border:none;border-top:1px solid {theme.border}}}
QWidget#chapterBarTuning, QScrollArea#cwScroll > QWidget > QWidget#chapterBarTuning {{background:{theme.surface_elevated};border:1px solid {theme.border_strong};border-radius:14px}}
QFrame#cwRow {{background:transparent;border:1px solid transparent;border-radius:9px}}
QFrame#cwRow[current="true"] {{background:{theme.selected};border-color:{blend_hex(theme.selected, theme.accent, .25)}}}
QDialog#chapterWizard QLabel#cwCardTitle {{color:{theme.text};font-size:16px;font-weight:800}}
QDialog#chapterWizard QLabel#cwSecTitle {{color:{theme.text};font-size:15px;font-weight:800}}
QDialog#chapterWizard QLabel#cwDrawerTitle {{color:{theme.text};font-size:15px;font-weight:800}}
QDialog#chapterWizard QLabel#cwGroupLabel {{color:{theme.text};font-size:13px;font-weight:800}}
QDialog#chapterWizard QLabel#cwField {{color:{theme.text};font-size:13px}}
QDialog#chapterWizard QLabel#cwLookName {{color:{theme.text};font-size:14px;font-weight:800}}
QDialog#chapterWizard QLabel#cwWhere {{color:{theme.text_secondary};font-size:13px}}
QDialog#chapterWizard QLabel#cwSummary {{color:{theme.text_secondary};font-size:13px}}
QDialog#chapterWizard QLabel#cwMono {{color:{theme.text_secondary};font-family:"JetBrains Mono","Cascadia Mono",Consolas;font-size:12px;font-weight:600}}
QDialog#chapterWizard QLabel#cwColHead {{color:{theme.text_muted};font-size:12px}}
QDialog#chapterWizard QLabel#cwRowNo {{color:{theme.text_muted};font-family:"JetBrains Mono","Cascadia Mono",Consolas;font-size:14px;font-weight:600}}
QDialog#chapterWizard QLabel#cwTick {{color:{blend_hex(theme.success, theme.text, .3)};font-size:15px;font-weight:800}}
QDialog#chapterWizard QLabel#cwBadge {{background:{theme.accent};color:{on_accent};border-radius:12px;font-size:13px;font-weight:900}}
QDialog#chapterWizard QLabel#cwTag {{background:{theme.border};color:{theme.text_secondary};border-radius:12px;
  padding:3px 10px;font-size:12px;font-weight:800}}
QDialog#chapterWizard QLabel#cwTag[tone="good"] {{background:{blend_hex(theme.surface_elevated, theme.success, .18)};color:{blend_hex(theme.success, theme.text, .3)}}}
QDialog#chapterWizard QLabel#cwTag[tone="bad"] {{background:{theme.danger_soft};color:{blend_hex(theme.danger, theme.text, .25)}}}
QDialog#chapterWizard QLabel#cwAlertMark {{color:{blend_hex(theme.danger, theme.text, .25)};font-size:16px;font-weight:800}}
QDialog#chapterWizard QLabel#cwAlertTitle {{color:{theme.text};font-size:16px;font-weight:800}}
QDialog#chapterWizard QLabel#cwAlertText {{color:{theme.text_secondary};font-size:13px}}
QDialog#chapterWizard QPushButton[cwKind="cwBtn"], QDialog#chapterWizard QPushButton[cwKind="cwBtnGhost"],
QDialog#chapterWizard QPushButton[cwKind="cwBtnPri"] {{background:{theme.border};color:{theme.text};
  border:1px solid {theme.border_strong};border-radius:9px;padding:0 14px;min-height:32px;max-height:32px;
  font-size:13px;font-weight:800}}
QDialog#chapterWizard QPushButton[cwKind="cwSm"], QDialog#chapterWizard QPushButton[cwKind="cwSmGhost"] {{
  background:{theme.border};color:{theme.text};border:1px solid {theme.border_strong};border-radius:8px;
  padding:0 10px;min-height:26px;max-height:26px;font-size:12px;font-weight:800}}
QDialog#chapterWizard QPushButton[cwKind="cwBtnGhost"], QDialog#chapterWizard QPushButton[cwKind="cwSmGhost"] {{background:transparent}}
QDialog#chapterWizard QPushButton[cwKind="cwBtnPri"] {{background:{theme.accent};border-color:{theme.accent};color:{on_accent}}}
QDialog#chapterWizard QPushButton[cwKind="cwBtn"]:hover, QDialog#chapterWizard QPushButton[cwKind="cwSm"]:hover,
QDialog#chapterWizard QPushButton[cwKind="cwBtnGhost"]:hover, QDialog#chapterWizard QPushButton[cwKind="cwSmGhost"]:hover {{
  background:{blend_hex(theme.border, theme.text, .1)}}}
QDialog#chapterWizard QPushButton[cwKind="cwBtnPri"]:hover {{background:{theme.accent_hover};border-color:{theme.accent_hover}}}
QDialog#chapterWizard QPushButton[cwKind="cwSm"]:checked {{background:{theme.selected};border-color:{theme.accent};color:{theme.accent_hover}}}
QDialog#chapterWizard QPushButton[cwKind^="cw"]:disabled {{background:transparent;color:{theme.disabled};border-color:{theme.border}}}
QDialog#chapterWizard QLineEdit#cwRowTitle {{background:transparent;color:{theme.text};border:1px solid transparent;
  border-radius:6px;padding:0 4px;font-size:16px;font-weight:600;min-height:28px;max-height:28px}}
QDialog#chapterWizard QLineEdit#cwRowTitle[current="true"] {{font-weight:800}}
QDialog#chapterWizard QLineEdit#cwRowTitle:hover {{border-color:{theme.border}}}
QDialog#chapterWizard QLineEdit#cwRowTitle:focus {{background:{theme.input_surface};border-color:{theme.accent}}}
QDialog#chapterWizard QLineEdit#cwTime {{background:{blend_hex(theme.input_surface, theme.surface_elevated, .35)};
  color:{theme.text};border:1px solid {theme.border};border-radius:7px;padding:0 2px;
  font-family:"JetBrains Mono","Cascadia Mono",Consolas;font-size:15px;font-weight:600}}
QDialog#chapterWizard QLineEdit#cwTime:hover {{border-color:{theme.border_strong}}}
QDialog#chapterWizard QLineEdit#cwTime:focus {{color:{theme.text};border-color:{theme.accent}}}
QToolButton#cwRowPlay {{background:{theme.border};color:{theme.text_secondary};border:none;border-radius:7px;
  min-width:30px;max-width:30px;min-height:28px;max-height:28px;font-size:12px}}
QToolButton#cwRowPlay[current="true"] {{background:{theme.accent};color:{on_accent}}}
QToolButton#cwRowPlay:hover {{background:{theme.accent_hover};color:{on_accent}}}
QDialog#chapterWizard QFrame#softSegmented {{background:{theme.input_surface};border:1px solid {theme.border};border-radius:9px}}
QDialog#chapterWizard QFrame#softSegmented QPushButton {{background:transparent;color:{theme.text_secondary};border:none;
  border-radius:7px;min-height:28px;max-height:28px;padding:0 6px;font-size:13px;font-weight:700}}
QDialog#chapterWizard QFrame#softSegmented QPushButton:hover {{color:{theme.text};background:{_wash(theme.text, 12)}}}
QDialog#chapterWizard QFrame#softSegmented QPushButton:checked {{background:{theme.accent};color:{on_accent}}}
QDialog#chapterWizard QFrame#softSegmented QPushButton:disabled {{background:transparent;color:{theme.disabled}}}
QDialog#chapterWizard QSlider::groove:horizontal {{height:4px;background:{theme.border_strong};border:none;border-radius:2px}}
QDialog#chapterWizard QSlider::sub-page:horizontal {{background:{theme.accent};border-radius:2px}}
QDialog#chapterWizard QSlider::add-page:horizontal {{background:{theme.border_strong};border-radius:2px}}
QDialog#chapterWizard QSlider::handle:horizontal {{width:16px;height:16px;margin:-6px 0;border-radius:8px;
  background:{blend_hex(theme.text, theme.surface_elevated, .06)};border:none}}
QDialog#chapterWizard QSlider::sub-page:horizontal:disabled {{background:{theme.border_strong}}}
QDialog#chapterWizard QSlider::handle:horizontal:disabled {{background:{theme.text_muted}}}
QDialog#chapterWizard QFrame#softCaptionField[cwCompact="true"] {{background:{theme.input_surface};border:1px solid {theme.border};border-radius:7px}}
QDialog#chapterWizard QFrame#softCaptionField[cwCompact="true"] QAbstractSpinBox {{background:transparent;border:none;padding:0;
  color:{theme.text};font-family:"JetBrains Mono","Cascadia Mono",Consolas;font-size:13px;font-weight:600}}
QDialog#chapterWizard QFrame#softCaptionField[cwCompact="true"] QLabel#softUnit {{color:{theme.text_muted};font-size:11px}}
QDialog#chapterWizard QFrame#cwPill QLabel {{color:#ffffff;font-size:12px}}
QDialog#chapterWizard QLineEdit#cwInput, QDialog#chapterWizard QPlainTextEdit#cwInput {{background:{theme.input_surface};
  color:{theme.text};border:1px solid {theme.border};border-radius:9px;padding:6px 10px;font-size:13px}}
QDialog#chapterWizard QLineEdit#cwInput:focus, QDialog#chapterWizard QPlainTextEdit#cwInput:focus {{border-color:{theme.accent}}}
QScrollArea#cwScroll, QScrollArea#cwScroll > QWidget > QWidget {{background:transparent;border:none}}
QDialog#chapterWizard QListWidget#cwMomentList {{background:{theme.panel};color:{theme.text_secondary};border:1px solid {theme.border};
  border-radius:12px;padding:4px;font-size:12px;outline:0}}
QDialog#chapterWizard QListWidget#cwMomentList::item {{border-radius:6px;padding:5px 8px}}
QDialog#chapterWizard QListWidget#cwMomentList::item:hover {{background:{_wash(theme.text, 14)}}}
QDialog#chapterWizard QListWidget#cwMomentList::item:selected {{background:{theme.accent_soft};color:{theme.text}}}
QAbstractScrollArea#chapterManuscript {{background:{theme.panel};border:1px solid {theme.border};border-radius:12px}}
QToolButton#chapterBarLook {{background:{theme.input_surface};border:1px solid {theme.border};border-radius:8px;
  padding:4px 2px 3px 2px;color:{theme.text};font-size:12px}}
QToolButton#chapterBarLook:hover {{border-color:{theme.accent}}}
QToolButton#chapterBarLook:checked {{border:2px solid {theme.accent};background:{theme.selected}}}
'''

    # ---- what is shown
    def pending_here(self, step=None) -> bool:
        step = self.step if step is None else step
        return (step == 0 and self.pending_chapters is not None) or (step == 1 and self.pending_look is not None)

    def base(self) -> dict:
        """The project's setting, or what a slider or the chapter strip is dragging right now."""
        if self.controller.dragging is not None and not self._previewing:
            return self.controller.current()
        return self.controller.stored()

    def shown(self, step=None) -> dict:
        """The setting the wizard's picture shows on ``step``: the project's, with that step's preview."""
        step = self.step if step is None else step
        setting = dict(self.base())
        if step == 0 and self.pending_chapters is not None:
            if not setting['chapters']:
                setting.update(enabled=True, avoid_captions=True)
            setting['chapters'] = bar.clean_chapters(self.pending_chapters)
        if step == 1 and self.pending_look is not None:
            setting.update(self.pending_look[1])
        setting = bar.normalized(setting)
        return self._adjust(setting) if setting['avoid_captions'] else setting

    def chapters(self) -> list[dict]:
        """The chapters step ① works on: the preview's while there is one, else the project's."""
        rows = self.pending_chapters if self.pending_chapters is not None else self.base()['chapters']
        return [dict(row) for row in rows]

    def _adjust(self, setting) -> dict:
        if not self.caption_boxes:
            return setting
        changes = placement.clear_place(setting, self.caption_boxes, *self.film_size)
        return bar.normalized(dict(setting, **changes)) if changes else setting

    def _preview(self):
        """The workbench preview follows the wizard's preview (or the project again without one)."""
        if self.pending_here():
            self._previewing = True
            self.controller.preview(self.shown())
        elif self._previewing:
            self._previewing = False
            if self.controller.dragging is not None:
                self.controller.stored_changed()

    def _controller_changed(self):
        if self._closing:
            return
        if self.page.project is not self.project:
            self.close()
            return
        if self.pending_here() and self.controller.dragging is None:
            self._previewing = True
            self.controller.preview(self.shown())       # comes back here with the preview in place
            return
        self.refresh()

    def refresh(self):
        self.steps[self.step].refresh()
        for step, chip in enumerate(self.chips):
            chip.setChecked(step == self.step)
            chip.done = step < self.step
            chip.update()
        self.back_button.setVisible(self.step > 0)
        if self.step > 0:
            bind_text(self.back_button, '← 上一步：{name}', name=tr(STEPS[self.step - 1][1]))
        pending = self.pending_chapters is not None or self.pending_look is not None
        last = self.step == len(self.steps) - 1
        self.next_button.setVisible(not last)
        if not last:
            bind_text(self.next_button, (ADOPT_NEXT if self.pending_here() else NEXT_LABELS)[self.step])
        name = 'chapterWizardPrimary' if last else 'chapterWizardSecondary'
        if self.finish_button.objectName() != name:
            self.finish_button.setObjectName(name)
            self.finish_button.style().unpolish(self.finish_button)
            self.finish_button.style().polish(self.finish_button)
        bind_text(self.finish_button, '采用并完成' if pending else '完成')
        bind_text(self.finish_button, '写入预览里的章节 / 外观，关掉向导' if pending else '关掉向导，改动都已写进工程',
                  property='toolTip')
        self.info.setText(self.steps[self.step].info())
        for preview in self.previews():
            preview.update()

    def previews(self):
        return [step.preview for step in self.steps]

    # ---- steps
    def go(self, step):
        step = max(0, min(len(self.steps) - 1, int(step)))
        leaving = getattr(self.steps[self.step], 'left', None)
        if step != self.step and leaving is not None:
            leaving()
        self.step = step
        self.pages.setCurrentIndex(step)
        self._preview()
        self.steps[step].entered()
        self.refresh()

    def next(self):
        if self.pending_here():
            self.adopt_pending(self.step)
        self.go(self.step + 1)

    def finish(self):
        for step in (0, 1):
            if self.pending_here(step):
                self.adopt_pending(step)
        self.close()

    def cancel(self):
        """The bar as it was when the wizard opened."""
        self.pending_chapters = self.pending_look = None
        self._preview()
        stack = self.page.undo_stack
        from .chapter_bar_ui import ChapterBarCommand
        ours = stack.index() >= self.opened_index and all(
            isinstance(stack.command(index), ChapterBarCommand) for index in range(self.opened_index, stack.index()))
        if ours:
            while stack.index() > self.opened_index:
                stack.undo()
        if self.controller.stored() != self.opened:
            adjust, self.controller.adjust = self.controller.adjust, None
            try:
                self.controller.commit(self.opened, '恢复章节进度条')
            finally:
                self.controller.adjust = adjust
        self.close()

    # ---- writing
    def write_chapters(self, rows, label):
        stored = self.controller.stored()
        changes = dict(chapters=bar.clean_chapters(rows))
        if not stored['chapters'] and changes['chapters']:
            # A new bar shows at once, and off the captions (its default place is where they are).
            changes.update(enabled=True, avoid_captions=True)
        self.controller.commit(dict(stored, **changes), label)
        from ..app.newbie_tasks import mark
        mark('chapter_wizard')

    def edit_chapters(self, change, label):
        """A direct edit in step ①: the preview's chapters while there is one, else written at once."""
        rows = change(self.chapters())
        if self.pending_chapters is not None:
            self.pending_chapters = rows
            self._preview()
            self.refresh()
            return
        self.write_chapters(rows, label)

    def set_pending_chapters(self, rows, label, ai_titles=(), source=''):
        self.pending_chapters = [dict(row) for row in rows] if rows is not None else None
        self.pending_label = label
        self.pending_source = source if rows is not None else ''
        self.pending_ai_titles = set(ai_titles) if rows is not None else set()
        self._preview()
        self.refresh()

    def set_pending_look(self, name, values):
        self.pending_look = (name, dict(values)) if values is not None else None
        self._preview()
        self.refresh()

    def drag_pending(self, chapters=None, look_changes=None):
        """A drag (a boundary on the 全片 strip, the bar height) while a preview shows: the preview follows
        the pointer; the full refresh waits for the release (too heavy on every move)."""
        if chapters is not None:
            self.pending_chapters = chapters
        if look_changes is not None:
            name, values = self.pending_look
            self.pending_look = (name, dict(values, **look_changes))
        self._preview()
        for preview in self.previews():
            preview.update()

    def adopt_pending(self, step):
        if step == 0 and self.pending_chapters is not None:
            rows, label = self.pending_chapters, self.pending_label
            self.ai_titles |= self.pending_ai_titles
            self.pending_chapters, self.pending_source, self.pending_ai_titles = None, '', set()
            self._previewing = False
            self.write_chapters(rows, label)
        elif step == 1 and self.pending_look is not None:
            (name, values), self.pending_look = self.pending_look, None
            self._previewing = False
            self.controller.commit(dict(self.controller.stored(), **values), tr('换外观：{name}', name=tr(name)))
        self.refresh()

    # ---- the picture
    def set_time(self, ms):
        ms = max(0, min(int(ms), max(0, self.controller.duration_ms() - 1)))
        if ms == self.time_ms:
            return
        self.time_ms = ms
        self._frame_timer.start()
        self.refresh()          # the step's own words follow too: 「画面停在 …」, the current sentence, the strip

    def seek(self, ms):
        """The wizard's picture and the workbench playhead go to ``ms``."""
        self.set_time(ms)
        if hasattr(self.page, '_seek'):
            self.page._seek(int(ms) / 1000.0)

    def _frozen(self):
        """The project frozen for the worker (None while an edit is being committed)."""
        from ..projects.project_snapshot import document_snapshot, video_frame_snapshot
        try:
            frozen = video_frame_snapshot(self.project)
            if self._caption_project is None and self.cues:
                self._caption_project = document_snapshot(self.project)
        except RuntimeError:
            return None
        return frozen

    def _fetch_frame(self):
        from ..playback.audio_engine import studio_ffmpeg_path
        if self._closing or self.playing:
            return
        frozen = self._frozen()
        if frozen is None:
            self._frame_timer.start()           # an edit is being committed: a moment later
            return
        self.frame_serial += 1
        serial, ms, cues, size = self.frame_serial, self.time_ms, list(self.cues), self.film_size
        captions, mail = self._caption_project, self._mail
        self.frame_loading = True
        ffmpeg = str(studio_ffmpeg_path())

        def work():
            frame, layer = picture_at(frozen, captions, cues, ms, size, ffmpeg)
            try:
                mail.frame.emit(serial, frame, layer)
            except RuntimeError:
                pass                            # the wizard is gone

        self._pool.submit(work)

    def fetch_clip(self, token, times, alive) -> bool:
        """The frames at ``times`` in that order on the worker, each mailed as ``clip(token, ms, …)``;
        a frame whose turn comes when ``alive()`` is False is skipped. False: not started (an edit is
        being committed)."""
        from ..playback.audio_engine import studio_ffmpeg_path
        frozen = self._frozen()
        if frozen is None or self._closing:
            return False
        self._frame_timer.stop()
        self.frame_serial += 1                  # a still on its way is not shown over the clip
        cues, size, captions, mail = list(self.cues), self.film_size, self._caption_project, self._mail
        ffmpeg = str(studio_ffmpeg_path())

        def work(ms):
            if not alive():
                return
            frame, layer = picture_at(frozen, captions, cues, ms, size, ffmpeg)
            try:
                mail.clip.emit(token, ms, frame, layer)
            except RuntimeError:
                pass

        for ms in times:
            self._pool.submit(work, ms)
        return True

    def refetch(self):
        """A fresh still at the picture's moment (after a boundary played)."""
        self._frame_timer.start()

    def _frame_arrived(self, serial, frame, layer):
        if serial != self.frame_serial or self.playing:
            return
        self.frame, self.captions, self.frame_loading = frame, layer, False
        for preview in self.previews():
            preview.update()

    def _start_measuring(self):
        frozen = self._caption_project
        if not self.cues:
            self.caption_boxes, self.captions_sampled = [], 0
            return
        if frozen is None:                      # not frozen yet (an edit was being committed)
            QTimer.singleShot(400, lambda: self._closing or self._start_measuring())
            return
        picked = sample_captions(self.cues)
        width, height = self.film_size
        mail = self._mail

        def work():
            try:
                rects = caption_rects(frozen, picked, width, height)
            except Exception:  # noqa: BLE001 - without the captions' place nothing is moved
                rects = None
            try:
                mail.measured.emit(rects, len(picked))
            except RuntimeError:
                pass

        self._pool.submit(work)

    def _measured(self, rects, sampled):
        if self._closing:
            return
        self.caption_boxes, self.captions_sampled = (rects if rects is not None else []), sampled
        stored = self.controller.stored()
        if stored['avoid_captions'] and self._adjust(stored) != stored:
            self.controller.commit(stored, '自动避开字幕')       # moved on the way in (``adjust``)
        if self.pending_here():
            self._preview()
        self.refresh()

    # ---- closing
    def closeEvent(self, event):
        self._cleanup()
        super().closeEvent(event)

    def _cleanup(self):
        """Closing by ×, Esc, 「完成」 or 「取消」: previews end, the workers stop, ``adjust`` goes."""
        if not self._closing:
            self._closing = True
            self._frame_timer.stop()
            self.pending_chapters = self.pending_look = None
            if self._previewing and self.controller.dragging is not None:
                self.controller.stored_changed()
            self._previewing = False
            for step in self.steps:
                step.closing()
            if self.controller.adjust == self._adjust:
                self.controller.adjust = None
            try:
                self.controller.changed.disconnect(self._controller_changed)
            except (RuntimeError, TypeError):
                pass
            self._pool.shutdown(wait=False, cancel_futures=True)
            if getattr(self.page, '_chapter_wizard', None) is self:
                self.page._chapter_wizard = None


def open_chapter_wizard(page, step=None):
    """Open (or bring forward) the page's 章节向导; ``step`` 0 / 1 / 2 opens on that step."""
    if getattr(page, 'project', None) is None:
        return None
    wizard = getattr(page, '_chapter_wizard', None)
    try:
        alive = wizard is not None and not wizard._closing and wizard.project is page.project
    except RuntimeError:
        alive = False
    if not alive:
        wizard = page._chapter_wizard = ChapterWizard(page)
    if step is not None:
        wizard.go(step)
    wizard.show()
    wizard.raise_()
    wizard.activateWindow()
    return wizard
