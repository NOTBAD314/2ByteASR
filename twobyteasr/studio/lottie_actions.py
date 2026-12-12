"""Lottie in the studio (2026-12-11, motion workbench M4): 「导入 Lottie 动画…」 in the media pool's menus, a
``.json`` / ``.lottie`` dragged onto the pool, the timeline or the picture, 「导出为 Lottie…」 on a clip, and the
short answer that says what came in and what stayed out.

Reading and converting (``timeline/lottie_import``) runs in the drop probes' background threads; only putting the
layers into the project is done here, one undo step at the playhead (a drop on the timeline: where it was
let go). A drag with other files besides Lottie ones is left to the ordinary file drop."""
from __future__ import annotations

import json
from html import escape
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QFileDialog, QFrame, QLabel, QScrollArea, QVBoxLayout, QWidget

from ..i18n import bind_text, tr
from ..timeline import lottie_export, lottie_import
from ..timeline.lottie_import import LottieError

SUFFIXES = lottie_import.SUFFIXES
OPEN_FILTER = 'Lottie (*.json *.lottie)'
SAVE_FILTERS = {'.json': 'Lottie JSON (*.json)', '.lottie': 'dotLottie (*.lottie)'}


def measure(layer):
    """The kernel's line positions of a title, or None without a kernel that draws text."""
    from ..playback import content_layer, text_fonts
    from ..timeline import content_text
    kernel = content_layer.module('layout_text')
    if kernel is None:
        return None
    return json.loads(kernel.layout_text(content_text.frame_json(layer, 0, text_fonts.registered_key, text_fonts.registered_fallback(layer))))


# ---------------------------------------------------------------- in

def add_import_action(menu, page):
    from ..design.themed_icons import themed_icon
    action = menu.addAction(themed_icon('fa5s.magic', 'primary'), tr('导入 Lottie 动画…'), lambda: choose_and_import(page))
    action.setEnabled(page.project is not None)
    return action


def choose_and_import(page):
    paths, _filter = QFileDialog.getOpenFileNames(page, tr('导入 Lottie 动画'), '', OPEN_FILTER)
    import_files(page, paths)


def _converted(path, canvas):
    """(plan, '') or (None, why not), in a background thread."""
    try:
        return lottie_import.convert(lottie_import.load(path), canvas, measure), ''
    except LottieError as error:
        return None, str(error)


def import_files(page, paths, at_ms=None):
    """Each file as layers from ``at_ms`` (the playhead), one undo step per file."""
    from . import timeline_file_drop as drops
    project = page.project
    paths = [Path(path) for path in paths]
    if project is None or not paths:
        return
    start = int(page.timeline.playhead_ms if at_ms is None else at_ms)
    canvas = drops.canvas_size(project)
    futures = [drops._shared(f'lottie{canvas}', path, _converted, canvas) for path in paths]

    def finish():
        if page.project is not project:
            return
        for path, future in zip(paths, futures):
            try:
                plan, reason = future.result(timeout=0)
            except Exception:  # noqa: BLE001 -- still running after a minute, or a fault of ours: the file stays out
                plan, reason = None, tr('读取时出错')
            if plan is None:
                bind_text(page.save_state, '导入 Lottie 没有成功：{name}，{reason}', name=path.name, reason=tr(reason))
                continue
            _place(page, plan, start)

    drops.when_probed(page, futures, finish)


def _place(page, plan, start):
    from ..timeline.studio_selection import ClipSelection
    try:
        command, placed = lottie_import.import_command(page.project, plan, start)
    except (ValueError, OSError) as error:
        bind_text(page.save_state, '导入 Lottie 没有成功：{name}，{reason}', name=plan.name, reason=tr(str(error)))
        return
    page.undo_stack.push(command)
    page._ensure_timeline_lane_space()
    page.timeline.refresh_media_graph()
    page.timeline._publish_clip_selection(ClipSelection({clip_id for _track, clip_id in placed}, set(), set()))
    page._video_clip_selected(*placed[-1])
    page.timeline._publish_clip_selection(ClipSelection({clip_id for _track, clip_id in placed}, set(), set()))
    page._refresh_video_transform_panel()
    page._sync_video_compositor(int(page.timeline.playhead_ms))
    pool = getattr(page, 'media_pool_panel', None)
    if pool is not None:
        pool.refresh(page.project)
    drawn = sum(layer.kind != 'null' for layer in plan.layers)
    bind_text(page.save_state, '已导入 Lottie「{name}」：{count} 个图层；Ctrl+Z 撤销', name=plan.name, count=drawn)
    if plan.matters:
        show_answer(page, tr('已导入「{name}」', name=plan.name), tr('带进来 {count} 个图层。', count=drawn), plan,
                    tr('没带进来'), tr('换了做法'))


# ---------------------------------------------------------------- out

def add_export_action(page, menu, clip_id, chosen=None):
    """「导出为 Lottie…」 on a clip's menu: the clip, or everything selected when it is part of that."""
    ids = set((chosen or ((), ()))[0]) or {clip_id}
    if not lottie_export.can_export(page.project, ids):
        return None                                     # nothing Lottie has a layer for: the menu stays short
    import qtawesome as qta
    action = menu.addAction(qta.icon('fa5s.magic'), tr('导出为 Lottie…'))
    action.triggered.connect(lambda: choose_and_export(page, ids))
    return action


def choose_and_export(page, ids):
    try:
        out = lottie_export.export(page.project, ids, measure=measure)
    except LottieError as error:
        bind_text(page.save_state, '没有导出：{reason}', reason=tr(str(error)))
        return None
    name = ''.join('_' if letter in '<>:"/\\|?*' or ord(letter) < 32 else letter for letter in out.name).strip(' .') or 'Lottie'
    path, chosen = QFileDialog.getSaveFileName(page, tr('导出为 Lottie'), f'{name}.json', ';;'.join(SAVE_FILTERS.values()))
    if not path:
        return None
    path = Path(path)
    if path.suffix.lower() not in SAVE_FILTERS:
        path = path.with_name(path.name + ('.lottie' if chosen == SAVE_FILTERS['.lottie'] else '.json'))
    return export_to(page, out, path)


def export_to(page, out, path):
    try:
        lottie_export.save(out, path)
    except (OSError, ValueError) as error:
        bind_text(page.save_state, '没有导出：{reason}', reason=tr(str(error)))
        return None
    bind_text(page.save_state, '已导出 Lottie：{path}', path=str(path))
    if out.matters:
        show_answer(page, tr('已导出「{name}」', name=Path(path).name), tr('导出了 {count} 个图层。', count=out.layers), out,
                    tr('没导出'), tr('换了做法'))
    return path


# ---------------------------------------------------------------- the answer

def _said(note):
    """A note in the user's language, with the app's own words inside it (an effect, a list of them) too."""
    return str(tr(note.text, **{name: tr('、').join(map(tr, value.split('、'))) if isinstance(value, str) else value
                                for name, value in note.arguments.items()}))


def _grouped(notes):
    """[(names of layers, what is said about all of them)]: each text once, and each set of layers once."""
    texts, rows = {}, {}
    for note in notes:
        names = texts.setdefault(_said(note), [])
        if note.layer and note.layer not in names:
            names.append(note.layer)
    for text, names in texts.items():
        rows.setdefault(tuple(names), []).append(text)
    return list(rows.items())


def answer_html(result, skipped_title, changed_title):
    parts = []
    for title, notes in ((skipped_title, result.skipped), (changed_title, result.changed)):
        if not notes:
            continue
        rows = ''
        for names, texts in _grouped(notes):
            about = tr('{names} 等 {count} 个图层', names=tr('、').join(names[:3]), count=len(names)) if len(names) > 3 else tr('、').join(names)
            lines = '<br>'.join(escape(text) for text in texts)
            rows += f'<p style="margin:0 0 8px 0"><b>{escape(about)}</b><br>{lines}</p>' if about else f'<p style="margin:0 0 8px 0">{lines}</p>'
        parts.append(f'<p style="margin:4px 0 6px 0"><span style="font-size:large"><b>{escape(title)}</b></span></p>{rows}')
    return ''.join(parts)


def show_answer(page, title, lead, result, skipped_title, changed_title):
    """What came in (or went out) and what did not, in a small window that does not hold up the studio."""
    from ..design.studio_theme import apply_secondary_surface_theme
    dialog = QDialog(page)
    dialog.setObjectName('lottieAnswer')
    dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    dialog.setWindowTitle(title)
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(18, 16, 18, 14)
    layout.setSpacing(10)
    layout.addWidget(QLabel(lead))
    words = QLabel(answer_html(result, skipped_title, changed_title))
    words.setObjectName('lottieAnswerNotes')
    words.setTextFormat(Qt.TextFormat.RichText)
    words.setWordWrap(True)
    words.setAlignment(Qt.AlignmentFlag.AlignTop)
    words.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    holder = QWidget()
    inside = QVBoxLayout(holder)
    inside.setContentsMargins(0, 0, 8, 0)
    inside.addWidget(words)
    area = QScrollArea()
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setWidgetResizable(True)
    area.setWidget(holder)
    layout.addWidget(area, 1)
    buttons = QDialogButtonBox()
    buttons.addButton(tr('知道了'), QDialogButtonBox.ButtonRole.AcceptRole)
    buttons.accepted.connect(dialog.accept)
    layout.addWidget(buttons)
    apply_secondary_surface_theme(dialog)
    dialog.ensurePolished()
    width = 460
    dialog.resize(width, min(600, words.heightForWidth(width - 52) + 130))
    dialog.open()
    return dialog


# ---------------------------------------------------------------- dragged in

def dragged(mime):
    """The Lottie files of a drag that holds nothing else, else []."""
    from .timeline_file_drop import OWN_FORMAT
    if mime is None or not mime.hasUrls() or any(name.startswith(OWN_FORMAT) for name in mime.formats()):
        return []
    paths = [Path(url.toLocalFile()) for url in mime.urls() if url.isLocalFile()]
    return paths if paths and all(path.suffix.lower() in SUFFIXES and path.is_file() for path in paths) else []


class LottieDrop(QObject):
    """Takes Lottie files over the page, its pool, its timeline and its picture before the media drops look."""

    def __init__(self, page):
        super().__init__(page)
        self.page, self.shown, self.said = page, None, ''
        for widget in (page, getattr(page, 'media_pool_panel', None), page.timeline, getattr(page, 'video', None)):
            if widget is not None:
                widget.installEventFilter(self)

    def _start(self, widget, event):
        from .source_timeline_drop import drop_start
        if widget is not self.page.timeline:
            return int(self.page.timeline.playhead_ms)
        return int(drop_start(self.page.timeline, self.page.project, event.position().toPoint(), 1000, event.modifiers()))

    def _show(self, widget, start):
        from . import timeline_lane_target as lanes
        from .studio_helpers import short_timeline_timecode
        text = tr('松手导入 Lottie 动画：从 {time} 开始，新建图层', time=short_timeline_timecode(start))
        if self.shown is not widget:
            self._hide()
            self.said = self.page.save_state.text()
        self.shown = widget
        if widget is self.page.timeline:
            widget.set_file_drop_preview(dict(lane=lanes.LaneTarget('note'), ghosts=[], label=text))
        elif widget is getattr(self.page, 'video', None) and getattr(self.page, 'canvas_file_drop', None) is not None:
            from .timeline_file_drop import canvas_rect
            rect = canvas_rect(self.page)
            hint = self.page.canvas_file_drop.hint
            hint.show_at(rect, QPointF(), QRectF(), text, False)
            hint.point = None                   # no cross: the layers stand where the animation has them
        else:
            self.page.save_state.setText(text)

    def _hide(self):
        shown, self.shown = self.shown, None
        if shown is self.page.timeline:
            shown.set_file_drop_preview(None)
        elif shown is getattr(self.page, 'video', None) and shown is not None and getattr(self.page, 'canvas_file_drop', None) is not None:
            self.page.canvas_file_drop.hint.hide()
        elif shown is not None:
            self.page.save_state.setText(self.said)

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind == QEvent.Type.DragLeave:
            if self.shown is not None:
                self._hide()
            return False
        if kind not in (QEvent.Type.DragEnter, QEvent.Type.DragMove, QEvent.Type.Drop) or self.page.project is None:
            return False
        paths = dragged(event.mimeData())
        if not paths:
            return False
        start = self._start(watched, event)
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()
        if kind == QEvent.Type.Drop:
            self._hide()
            import_files(self.page, paths, start)
        else:
            self._show(watched, start)
        return True


def install(page):
    """Called once, after the page's own file drops, so that this filter is asked first."""
    if getattr(page, 'lottie_drop', None) is None:
        page.lottie_drop = LottieDrop(page)
