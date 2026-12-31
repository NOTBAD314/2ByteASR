"""The light Studio loading surface and its request-scoped progress owner."""
from __future__ import annotations
from collections import deque
from contextlib import nullcontext
import json
from pathlib import Path
import sys
import time
import weakref
from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QRegion
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QPushButton, QStackedLayout, QToolButton,
                               QVBoxLayout, QWidget)
from ..i18n import bind_text
from ..design.typography import emphasis_qss
from .loading_workbench import TOP

TASKS = ('创建工作台界面', '读取工程', '建立时间轴', '准备播放器', '准备音频', '准备字幕', '首屏绘制')
NATIVE_COVER_PENDING_TIMEOUT_MS = 3000  # Watchdog after the window is on screen, never a handoff delay.
# The window facts behind the cover's checks, kept with a failure for the log and 「复制错误信息」.
COVER_EVIDENCE_KEYS = ('checks', 'logical_rect', 'root_logical_rect', 'child_rect', 'root_client_rect',
                       'alpha_buffer_size', 'surface_type', 'style', 'ex_style', 'root_ex_style',
                       'hwnd', 'root_hwnd', 'first_visible_root_child', 'native_region_kind',
                       'complete_paint', 'logical_visible', 'child_visible', 'root_visible', 'root_minimized')

LIBRARY_TASKS = ('搭工作台框架', '装工具面板', '铺时间轴', '摆工程库', '读取工程列表')
# The workspace builder's progress names (SubtitleStudioPage deferred build),
# in order, grouped into the library face's first four steps.
LIBRARY_BUILD_PARTS = (
    ('工作台工具栏', 0), ('字幕列表', 0), ('视频承载区', 0), ('字幕编辑区', 0),
    ('AI 工具', 1), ('字幕样式', 1), ('动效面板', 1), ('视频面板', 1), ('剪辑助手面板', 1), ('素材面板', 1), ('工具面板', 1),
    ('时间轴工具栏', 2), ('时间轴', 2),
    ('工程库布局', 3), ('工程库标题', 3), ('工程库导航', 3),
)


def library_step_state(completed, detail=''):
    """(done groups, current group) of the library face from the real build reports."""
    if '首屏绘制' in completed:
        return set(LIBRARY_TASKS), ''
    if '创建工作台界面' in completed:
        return set(LIBRARY_TASKS[:4]), LIBRARY_TASKS[4]
    names = [name for name, _group in LIBRARY_BUILD_PARTS]
    built = set(names[:names.index(detail) + 1]) if detail in names else set()
    done = {LIBRARY_TASKS[group] for group in range(4)
            if all(name in built for name, owner in LIBRARY_BUILD_PARTS if owner == group)}
    current = next((task for task in LIBRARY_TASKS if task not in done), '')
    return done, current


class StudioLoadingView(QFrame):
    """What is shown while a project or the library opens.

    A project: the workbench itself coming in, with the project's cover in the monitor (2026-12-18, the
    user's draft A; ``loading_workbench``, moved by ``loading_motion``). The library: the bunny and the
    recent projects (2026-11-02). ``card`` stays the same object for the whole request; the shared status
    label and buttons move between the two faces.
    """
    painted = Signal()
    geometry_changed = Signal()
    native_cover_changed = Signal()
    pick_changed = Signal()
    direct_cover_ready = Signal(object, object)

    def __init__(self, host, coverage=None, *, page_stack=False, native_cover=False, owner=None):
        from ..design.native_loading_cover import native_cover_supported
        cover_owner = owner if isinstance(owner, QWidget) else host.window()
        use_cover = bool(native_cover and native_cover_supported(cover_owner))
        if use_cover:
            host, coverage, page_stack = cover_owner, cover_owner, False
        super().__init__(host)
        self._direct_cover_wanted = None
        self._direct_cover_active = set()
        self._direct_cover_cached = None
        self.direct_cover_ready.connect(self._receive_direct_cover, Qt.ConnectionType.QueuedConnection)
        self.native_cover_requested = bool(native_cover)
        self.native_cover_owner = cover_owner
        self.uses_native_cover = use_cover
        self.coverage = coverage or host
        self.page_stack = bool(page_stack)
        self._cover_painted_region = QRegion()
        self._cover_painted_stamp = self._cover_submitted_stamp = None
        self.setObjectName('studioLoadingSurface')
        # 2026-11-18 (user: entering Studio should be smooth): the loading card fades in and, when
        # Studio is ready, fades out over it instead of cutting (design.transitions).
        from ..design.transitions import fade_on_show_and_hide
        fade_on_show_and_hide(self)
        self.setProperty('enterMotion', True)   # 2026-11-20: shown = a step inside (moves left, grows)
        self._owns_theme_sheet = True
        if self.uses_native_cover:
            # The format is immutable once the native resource exists.
            # This order requests alpha for this child, never for its root.
            self.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
            self.setAttribute(Qt.WidgetAttribute.WA_DontCreateNativeAncestors)
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
            self.setAttribute(Qt.WidgetAttribute.WA_NativeWindow)
            self.painted.connect(self._confirm_native_paint, Qt.ConnectionType.QueuedConnection)
        elif not self.page_stack:
            self.setAttribute(Qt.WidgetAttribute.WA_DontCreateNativeAncestors, sys.platform == 'win32')
            self.setAttribute(Qt.WidgetAttribute.WA_NativeWindow)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self._surface_background = QColor('#18171c')
        self.library_mode = False
        self.cover_pixmap = None
        self.motion = None           # the opening as the compositor plays it, while it does
        self.motion_origin = None    # the clicked cover or button, on the desktop
        self.fresh_path = ''         # a project that was just created, and is empty
        self._poster_path = ''
        self.clicked_cover = None    # (project, its picture in the library): shown until the project's own is read
        self._outline_seen = False   # the real workbench has been measured for this opening
        self.part_source = None      # (name) -> the real part of the workbench as it looks now
        self.library_page = None     # () -> the library's page while that is what the window shows
        self.arrival = None          # the library as the compositor brings it in, while it does
        self._line_key = ''
        self.media_notice = ''
        self._progress_signature = None
        self.window_title_bar = None
        if self.uses_native_cover:
            from ..app.window_chrome_widgets import WindowTitleBar
            self.window_title_bar = WindowTitleBar(self.native_cover_owner)
            self.window_title_bar.setParent(self)
            # Its buttons stand exactly where the workbench and the library have theirs.
            self.window_title_bar.setFixedHeight(TOP)
            self.window_title_bar.setCursor(Qt.CursorShape.ArrowCursor)
            self.window_title_bar.layout().setContentsMargins(8, 0, 12, 0)
            self.window_title_bar.layout().setSpacing(1)
        self.card = QFrame(self)
        self.card.setObjectName('studioLoadingCard')
        self.faces = QStackedLayout(self.card)
        self._build_project_face()
        self._build_library_face()
        self.faces.addWidget(self.project_face)
        self.faces.addWidget(self.library_face)
        # Shared status and actions; parented to whichever face is showing.
        self.icon = QLabel(self.card)  # Kept for callers; the faces carry the art.
        self.icon.hide()
        self.label = QLabel('', self.card)
        self.label.setObjectName('studioLoadingStatus')
        self.label.setTextFormat(Qt.TextFormat.PlainText)
        self.label.setWordWrap(True)
        self.back = QPushButton(self.card)
        self.back.setObjectName('studioLoadingBack')
        self.copy_error = QPushButton(self.card)
        bind_text(self.copy_error, '复制错误信息')
        self.copy_error.setObjectName('studioLoadingCopyError')
        self.error_detail = ''  # the stack of the last failure; copied, not shown on the card
        self.copy_error.clicked.connect(lambda: QApplication.clipboard().setText(self.error_report()))
        self.retry = QPushButton(self.card)
        bind_text(self.retry, '重试')
        self.retry.setObjectName('studioLoadingRetry')
        for button in (self.back, self.copy_error, self.retry):
            button.setCursor(Qt.CursorShape.PointingHandCursor)
        from ..design.bunny_mascot import BunnyMascot
        self.perch = BunnyMascot(self, height=150, motion='bob')
        self.perch.setVisible(self.perch.available)
        self.live_bunny = False      # 2026-11-27: the real 兔白 sits on the card; its own bunny steps aside
        self._seat_shared(library=False)
        host.installEventFilter(self)
        if self.coverage is not host:
            self.coverage.installEventFilter(self)
        self.hide()

    # ------------------------------------------------------------ the faces
    def _build_project_face(self):
        from .loading_workbench import MonitorCover, Playhead, WorkbenchSteps
        from ..design.elided_label import ElidedLabel
        from ..design.themed_icons import install_themed_icon
        face = self.project_face = QFrame(self.card)
        face.setObjectName('studioLoadingWorkbench')
        self.steps_view = WorkbenchSteps(TASKS, face)
        self.cover = MonitorCover(face)
        self.bar = Playhead(face)
        self.bar.setRange(0, len(TASKS))
        self.cancel = QToolButton(face)
        self.cancel.setObjectName('studioLoadingCancel')
        self.cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cancel.setIconSize(QSize(18, 18))
        install_themed_icon(self.cancel, 'fa5s.arrow-left')
        self.project_name = ElidedLabel('', face, minimum=40)
        self.project_name.setObjectName('studioLoadingProject')
        # Only a failure has something to say and to press.
        notice = self.notice = QFrame(face)
        notice.setObjectName('studioLoadingNotice')
        column = QVBoxLayout(notice)
        column.setContentsMargins(24, 20, 24, 20)
        column.setSpacing(14)
        self.eyebrow = QLabel(notice)
        self.eyebrow.setObjectName('studioLoadingEyebrow')
        column.addWidget(self.eyebrow)
        self.project_status = QVBoxLayout()
        column.addLayout(self.project_status)
        self.project_actions = QHBoxLayout()
        self.project_actions.setSpacing(8)
        self.project_actions.addStretch(1)
        column.addLayout(self.project_actions)
        notice.hide()

    def _arrange_workbench(self):
        """Every part of the project face in its place in the workbench."""
        from .loading_workbench import HEADER, recall
        width, height = self.width(), self.height()
        steps = self.steps_view
        steps.setGeometry(0, 0, width, height)
        if steps.outline.get('size') != [width, height]:
            steps.set_outline(recall(width, height))
        monitor = steps.rect_of('monitor').toRect()
        picture = steps.rect_of('picture').toRect() if 'picture' in steps.outline else monitor
        self.cover.setGeometry(picture)
        rows = steps.rect_of('timeline').toRect()
        header = min(HEADER, rows.width() // 3)
        self.bar.set_place(rows.adjusted(header, 0, 0, 0))
        self.cancel.setGeometry(12, 9, 42, 33)
        controls = 132 if self.window_title_bar is not None else 12
        self.project_name.setGeometry(60, 7, max(60, min(360, width - controls - 72)), 38)
        if not self.notice.isHidden():
            room = min(560, max(320, monitor.width() - 48))
            self.notice.setFixedWidth(room)
            tall = self.notice.layout().heightForWidth(room)
            self.notice.setFixedHeight(min(max(140, tall), height - TOP - 24))
            self.notice.move(monitor.center().x() - room // 2,
                             max(TOP + 12, monitor.center().y() - self.notice.height() // 2))
            self.notice.raise_()

    def _build_library_face(self):
        from .loading_faces import ReadinessSteps, RecentFan
        from ..design.bunny_mascot import BunnyMascot
        face = self.library_face = QFrame(self.card)
        face.setObjectName('studioLoadingLibrary')
        row = QHBoxLayout(face)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(40)
        left = QVBoxLayout()
        left.setSpacing(0)
        left.addStretch(1)
        who = QHBoxLayout()
        who.setSpacing(0)
        self.library_bunny = BunnyMascot(face, height=170, motion='bob')
        self.library_bunny.setVisible(self.library_bunny.available)
        who.addWidget(self.library_bunny, 0, Qt.AlignmentFlag.AlignBottom)
        self.bubble = QLabel(face)
        self.bubble.setObjectName('studioLoadingBubble')
        who.addWidget(self.bubble, 0, Qt.AlignmentFlag.AlignTop)
        who.addStretch(1)
        who_box = QVBoxLayout()
        who_box.setContentsMargins(0, 0, 0, 0)
        who_box.addLayout(who)
        left.addLayout(who_box)
        left.addSpacing(10)
        self.library_title = QLabel(face)
        bind_text(self.library_title, '正在打开工程库')
        self.library_title.setObjectName('studioLoadingLibraryTitle')
        left.addWidget(self.library_title)
        left.addSpacing(6)
        self.library_status = QVBoxLayout()
        left.addLayout(self.library_status)
        left.addSpacing(18)
        self.library_steps = ReadinessSteps(LIBRARY_TASKS, face, compact=True)
        self.library_steps.setFixedWidth(340)
        left.addWidget(self.library_steps)
        left.addSpacing(16)
        self.library_actions = QHBoxLayout()
        self.library_actions.setSpacing(8)
        self.library_actions.addStretch(1)
        left.addLayout(self.library_actions)
        left.addStretch(1)
        left_host = self.left_host = QWidget(face)
        left_host.setLayout(left)
        left_host.setFixedWidth(420)
        row.addWidget(left_host)
        panel = self.recent_panel = QFrame(face)
        panel.setObjectName('studioLoadingRecent')
        column = QVBoxLayout(panel)
        column.setContentsMargins(28, 24, 28, 24)
        header = QHBoxLayout()
        title = QLabel(panel)
        bind_text(title, '最近编辑')
        title.setObjectName('studioLoadingRecentTitle')
        header.addWidget(title)
        header.addStretch(1)
        column.addLayout(header)
        self.fan = RecentFan(panel)
        self.fan.picked.connect(lambda _index: self._sync_pick())
        column.addWidget(self.fan, 1)
        self.recent_empty = QLabel(panel)
        bind_text(self.recent_empty, '还没有工程。进入工程库后可以新建或导入。')
        self.recent_empty.setObjectName('studioLoadingRecentHint')
        self.recent_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        column.addWidget(self.recent_empty, 1)
        footer = QHBoxLayout()
        self.recent_hint = QLabel(panel)
        bind_text(self.recent_hint, '点一张卡片，工作台好了就直接打开它；\n不选就照常进入工程库。')
        self.recent_hint.setObjectName('studioLoadingRecentHint')
        footer.addWidget(self.recent_hint, 1)
        self.pick_toggle = QPushButton(panel)
        self.pick_toggle.setObjectName('studioLoadingPick')
        self.pick_toggle.setCheckable(True)
        self.pick_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pick_toggle.toggled.connect(self._toggle_pick)
        footer.addWidget(self.pick_toggle)
        column.addLayout(footer)
        row.addWidget(panel, 1)

    def _seat_shared(self, *, library):
        """Move the status label and the three buttons into the visible face."""
        status = self.library_status if library else self.project_status
        actions = self.library_actions if library else self.project_actions
        for layout in (self.library_status, self.project_status, self.library_actions, self.project_actions):
            for widget in (self.label, self.back, self.copy_error, self.retry):
                layout.removeWidget(widget)
        status.addWidget(self.label)
        for index, button in enumerate((self.back, self.copy_error, self.retry)):
            if library:
                actions.insertWidget(index, button)
            else:
                actions.addWidget(button)

    def _toggle_pick(self, checked):
        self.fan.set_armed(checked)
        self._sync_pick()

    def _sync_pick(self):
        entry = self.fan.selected_entry()
        self.pick_toggle.blockSignals(True)
        self.pick_toggle.setChecked(self.fan.armed)
        self.pick_toggle.blockSignals(False)
        from ..i18n import tr
        self.pick_toggle.setText(('✓ ' if self.fan.armed else '') + tr('就绪后打开「{name}」', name=str(entry.get('name') or '')) if entry else '')
        self.pick_changed.emit()

    def picked_project(self) -> str:
        entry = self.fan.selected_entry() if self.library_mode and self.fan.armed else None
        return str(entry.get('path') or '') if entry else ''

    def set_mode(self, *, library: bool, path: str = '', entries=()):
        """Choose the face for a new request and fill it from the library records."""
        # A branch switch can skip the second entrance. Retire the previous
        # owner before changing faces, including callbacks caused by layout.
        previous, self.motion = self.motion, None
        if previous is not None:
            previous.finish()
            if isinstance(previous, QObject) and previous.parent() is self:
                previous.setParent(None)
        self.library_mode = bool(library)
        self._direct_cover_wanted = None
        self.faces.setCurrentWidget(self.library_face if library else self.project_face)
        self._seat_shared(library=library)
        self._show_perch()
        if self.arrival is not None:
            self.arrival.finish()
        self.bar.reset_progress()
        self.steps_view.darken()
        self._outline_seen = False
        if not library and self.width() > 0:
            from .loading_workbench import recall
            self.steps_view.set_outline(recall(self.width(), self.height()))
        self.notice.hide()
        self.cover.set_failed(False)
        self._line_key = ''
        self.media_notice = ''
        self._progress_signature = None
        for mascot in (self.perch, self.library_bunny):
            mascot.set_mood('idle')
        self.steps_view.times, self.library_steps.times = {}, {}
        self.steps_view.reused, self.library_steps.reused = {}, {}
        self.steps_view.failed_detail = ''
        entries = [entry for entry in (entries or ()) if isinstance(entry, dict)]
        if library:
            self.refresh_fan(entries, reset=True)
            self.library_steps.set_state((), LIBRARY_TASKS[0])
        else:
            self._fill_poster(path, entries)
        self.fit_card()
        self.update()

    def refresh_fan(self, entries, *, reset=False):
        from os.path import normcase, normpath
        fan = self.fan
        old = None if reset or not getattr(fan, 'chosen', False) else fan.selected_entry()
        armed = fan.armed
        fan.set_entries(row for row in entries if not row.get("recovered_only"))
        if old and old.get("path"):
            key = normcase(normpath(old["path"]))
            for index, entry in enumerate(fan.entries):
                if entry.get("path") and normcase(normpath(entry["path"])) == key:
                    fan.set_armed(armed, index)
                    break
        has = bool(fan.entries)
        fan.setVisible(has)
        self.recent_empty.setVisible(not has)
        self.recent_hint.setVisible(has)
        self.pick_toggle.setVisible(has)
        self._sync_pick()

    def _fill_poster(self, path, entries):
        import os
        key = os.path.normcase(os.path.normpath(path)) if path else ''
        self._poster_path = str(path)
        entry = next((item for item in entries if item.get('path')
                      and os.path.normcase(os.path.normpath(item['path'])) == key), {})
        image = entry.get('cover_image')
        if image is None and self.clicked_cover is not None and self.clicked_cover[0] == str(path):
            early = self.clicked_cover[1]
        else:
            early = None
        self._direct_cover_wanted = None
        if key and image is None and 'cover_checked' not in entry:
            # Direct file opens may precede the recent-project list. Only the
            # dedicated reader touches this path, which may be an offline share.
            wanted = (str(path), str(entry.get('cover') or ''))
            self._direct_cover_wanted = wanted
            cached = self._direct_cover_cached
            if cached and cached[0] == wanted and cached[1] > time.monotonic():
                image = cached[2]
            else:
                self._start_direct_cover()
        self._show_poster_image(image if image is not None else early)
        if entry.get('name'):
            self.project_name.setText(str(entry['name']))

    def _show_poster_image(self, image):
        from PySide6.QtGui import QPixmap
        self.cover_pixmap = QPixmap.fromImage(image) if image is not None else QPixmap()
        self.cover.set_cover(self.cover_pixmap, blank=self._is_fresh())
        if self.motion is not None:
            self.motion.cover()

    def _is_fresh(self) -> bool:
        return bool(self.fresh_path) and self.fresh_path == self._poster_path

    def _start_direct_cover(self):
        import threading
        wanted = self._direct_cover_wanted
        if not wanted or wanted in self._direct_cover_active or len(self._direct_cover_active) >= 2:
            return
        self._direct_cover_active.add(wanted)
        ref = weakref.ref(self)
        def read():
            from ..app.recent_project_checks import read_project_cover
            try:
                _, image = read_project_cover(*wanted)
            except (OSError, ValueError):
                image = None
            view = ref()
            if view is not None:
                try:
                    view.direct_cover_ready.emit(wanted, image)
                except RuntimeError:
                    pass
        threading.Thread(target=read, name='studio-direct-cover', daemon=True).start()

    def _receive_direct_cover(self, finished, image):
        self._direct_cover_active.discard(finished)
        wanted = self._direct_cover_wanted
        if finished == wanted and not self.library_mode:
            self._direct_cover_cached = finished, time.monotonic() + 60, image
            self._show_poster_image(image)
        elif wanted and (not self._direct_cover_cached or self._direct_cover_cached[0] != wanted):
            self._start_direct_cover()

    # ------------------------------------------------------------- updates
    def show_progress(self, completed, current, detail='', failed='', error=''):
        """Mirror the session's real state onto the active face."""
        from ..i18n import current_language
        signature=(frozenset(completed),current,detail,failed,error,self.media_notice,self.library_mode,current_language())
        if getattr(self,'_progress_signature',None)==signature:return
        self._progress_signature=signature
        from .loading_faces import DEFAULT_LINE, READY_LINE, STAGE_LINES, _tr, failure_line
        from ..i18n import tr
        if self.library_mode:
            done, group = library_step_state(completed, detail)
            if failed:
                self.library_steps.set_state(done, '', group or LIBRARY_TASKS[0])
            else:
                self.library_steps.set_state(done, group)
            stage_for_line = group
            bind_text(self.library_title, '没能打开工程库' if failed else '正在打开工程库')
        else:
            stage_for_line = current
            self.bar.failed = bool(failed)
            self.bar.finished = len(completed) >= len(TASKS)
            self.bar.update()
        line = (failure_line(failed, error) if failed else self.media_notice or
                (READY_LINE if not stage_for_line else STAGE_LINES.get(stage_for_line, DEFAULT_LINE)))
        mascot = self.library_bunny if self.library_mode else self.perch
        mascot.set_mood('sad' if failed else 'idle')
        # 2026-12-03 (user: opening a project was choppy while the bunny moved): the card's own
        # bunny is one still picture while the project loads on the same thread; it moves again
        # only to be sad with a failure.
        for each in (self.perch, self.library_bunny):
            each.hold_still(not failed, 'loading')
        if line != self._line_key:
            self._line_key = line
            if not failed:
                mascot.talk(.7)
            if self.library_mode:
                self.bubble.setText(_tr(line))
            else:
                self.cover.set_line(_tr(line))
                self.bar.set_line(_tr(line))
        self.cover.set_failed(bool(failed) and not self.library_mode)
        self.notice.setVisible(bool(failed) and not self.library_mode)
        if self.motion is not None:
            if failed:
                self.motion.give_way()
            else:
                self.motion.progress()
        state = 'failed' if failed else 'ready' if not current else 'loading'
        if self.eyebrow.property('state') != state:
            self.eyebrow.setProperty('state', state)
            self.eyebrow.setText(tr('没能打开') if failed else tr('准备好了') if state == 'ready'
                                 else tr('正在打开工程'))
            self.eyebrow.style().unpolish(self.eyebrow)
            self.eyebrow.style().polish(self.eyebrow)
        if self.label.property('failed') != bool(failed):
            self.label.setProperty('failed', bool(failed))
            self.label.setContentsMargins(*((14, 10, 14, 10) if failed else (0, 0, 0, 0)))
            self.label.style().unpolish(self.label)
            self.label.style().polish(self.label)

    # -------------------------------------------------------------- layout
    def eventFilter(self, watched, event):
        if (self.page_stack and watched is self.parentWidget()
                and event.type() in (QEvent.Type.Resize, QEvent.Type.LayoutRequest)):
            # The owner commits hidden-page geometry after the stack has
            # handled this event. The view never sizes or reveals Studio.
            self.geometry_changed.emit()
        if watched in (self.parentWidget(), self.coverage) and event.type() in (QEvent.Type.Resize, QEvent.Type.Move):
            self.sync_geometry()
        if self.uses_native_cover and watched is self.native_cover_owner:
            if event.type() == QEvent.Type.WindowStateChange and self.window_title_bar is not None:
                self.window_title_bar.sync_window_state()
                self.native_cover_changed.emit()
            elif event.type() == QEvent.Type.Show:
                self.native_cover_changed.emit()
        return False

    def _show_perch(self):
        from ..app import bunny_events
        prefs = bunny_events.load()
        allowed = bunny_events.resident_wanted(prefs) and not self.live_bunny
        self.perch.setVisible(bool(allowed and not prefs['hide_in_studio']
                                   and self.perch.available and not self.library_mode))
        self.library_bunny.setVisible(bool(allowed and self.library_mode and self.library_bunny.available))

    def set_live_bunny(self, seated: bool) -> None:
        """The living 兔白 sits on this card (bunny_scenes 'loading'): its own picture of her hides."""
        if bool(seated) != self.live_bunny:
            self.live_bunny = bool(seated)
            self._show_perch()

    def _place_perch(self):
        """On the edge of the message when there is one, else on the edge of the timeline's toolbar."""
        if self.notice.isHidden():
            bar, monitor = self.steps_view.rect_of('bar'), self.steps_view.rect_of('monitor')
            x, y = monitor.right() - 40, bar.top()
        else:
            x, y = self.notice.geometry().right() - 24, self.notice.geometry().top() + 1
        self.perch.move(round(x) - self.perch.width(), round(y) - self.perch.height() + 26)
        self.perch.raise_()

    def sync_geometry(self):
        if self.page_stack:
            return  # The owner's StackOne layout owns the page rectangle.
        host = self.parentWidget()
        origin = self.coverage.mapTo(host, QPoint()) if self.coverage is not host else QPoint()
        self.setGeometry(QRect(origin, self.coverage.size()))

    def _cover_stamp(self):
        from ..design.native_loading_cover import existing_handle
        return (existing_handle(self), existing_handle(self.native_cover_owner),
                tuple(self.geometry().getRect()), tuple(self.native_cover_owner.rect().getRect()),
                float(self.devicePixelRatioF()))

    def _invalidate_native_paint(self):
        if self.uses_native_cover:
            self._cover_painted_region = QRegion()
            self._cover_painted_stamp = self._cover_submitted_stamp = None
            self.native_cover_changed.emit()

    def resizeEvent(self, event):
        self._invalidate_native_paint()
        super().resizeEvent(event)
        self.fit_card()

    def hideEvent(self, event):
        if self.motion is not None and not self.motion.leaving:
            self.motion.finish()
        self._invalidate_native_paint()
        super().hideEvent(event)

    def _confirm_native_paint(self, *, notify=True):
        if (self.uses_native_cover and self.isVisible()
                and self._cover_painted_stamp == self._cover_stamp()
                and QRegion(self.rect()).subtracted(self._cover_painted_region).isEmpty()):
            self._cover_submitted_stamp = self._cover_painted_stamp
        if notify:
            self.native_cover_changed.emit()

    def native_cover_state(self):
        from ..design.native_loading_cover import native_cover_state
        complete = bool(self.uses_native_cover and self._cover_submitted_stamp is not None
                        and self._cover_submitted_stamp == self._cover_stamp())
        stamp=(self._cover_stamp() if self.uses_native_cover else None,complete,self.native_cover_requested,self.uses_native_cover,
               self.isVisible(),self._surface_background.alpha())
        cached=getattr(self,'_native_observation',None)
        if cached is None or cached[0]!=stamp:
            value=native_cover_state(self,self.native_cover_owner,
                requested=self.native_cover_requested,supported=self.uses_native_cover,
                complete_paint=complete,opaque_background=self._surface_background.alpha()==255)
            self._native_observation=stamp,value
            QTimer.singleShot(0,self,lambda:setattr(self,'_native_observation',None))
        return dict(self._native_observation[1])

    # ---------------------------------------------------------------- motion
    def play_entrance(self, before, origin) -> bool:
        """The compositor brings the workbench in (``transitions`` asks when this view is shown)."""
        from .library_entrance import LibraryEntrance
        from .loading_motion import OpeningMotion, usable
        if not usable(self):
            return False
        motion = LibraryEntrance(self) if self.library_mode else OpeningMotion(self)
        if not motion.enter(before, origin):
            motion.deleteLater()
            return False
        self.motion = motion
        return True

    def play_exit(self) -> bool:
        """... and takes it off the real one, while this view is still on the screen."""
        if self.library_mode:
            return self._deal_the_fan()
        motion = self.motion
        return bool(motion is not None and motion.running() and motion.leave(self._real_playhead()))

    def _deal_the_fan(self) -> bool:
        """2026-12-20 (user): the recent projects go from the fan to their places on the shelf, the rest of
        the library comes in around them. Not when it was cancelled, failed, or opens a picked project."""
        from .library_arrival import LibraryArrival
        from .loading_motion import usable
        if len(self.library_steps.completed) < len(LIBRARY_TASKS) or self.picked_project() or not usable(self):
            return False
        if self.motion is not None:
            self.motion.finish()
        if self.arrival is not None:
            self.arrival.deleteLater()
        self.arrival = LibraryArrival(self, self.library_page)
        return self.arrival.leave()

    def entrance_left_ms(self) -> int:
        return self.motion.left_ms() if self.motion is not None else 0

    def _real_playhead(self):
        if self.bar.value() < self.bar.maximum():
            return None                                 # cancelled: there is no workbench under it
        return self._part('playhead')

    def _part(self, name):
        try:
            return self.part_source(name) if callable(self.part_source) else None
        except Exception:  # noqa: BLE001 - the bare shape stays, an opening never fails over its looks
            import logging
            logging.getLogger(__name__).debug('no %s of the workbench', name, exc_info=True)
            return None

    def light_parts(self, completed):
        """The parts whose stages are done show what the real ones show."""
        from .loading_workbench import LIGHTS
        if self.library_mode or not callable(self.part_source):
            return
        if not self._outline_seen and '建立时间轴' in completed:
            # It has its project and its final layout behind this view now.
            outline = self._part('outline')
            if outline:
                self._outline_seen = True
                head = self._part('playhead')
                if head is not None and outline.get('timeline'):
                    from .loading_workbench import HEADER
                    self.bar.set_goal(head[0] - outline['timeline'][0] - HEADER)
                if outline != self.steps_view.outline:
                    self.steps_view.set_outline(outline)
                    self._arrange_workbench()
                    if self.motion is not None:
                        self.motion.reshape()
        if not self._outline_seen:
            return
        for stage in completed:
            for name in LIGHTS.get(stage, ()):
                if name in self.steps_view.lit:
                    continue
                picture = self._part(name)
                if picture is not None and not picture.isNull() and self.steps_view.light(name, picture) \
                        and self.motion is not None:
                    self.motion.light(name)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), self._surface_background)
        painter.end()
        if self.uses_native_cover:
            stamp = self._cover_stamp()
            if stamp != self._cover_painted_stamp:
                self._cover_painted_region = QRegion()
                self._cover_submitted_stamp = None
            self._cover_painted_stamp = stamp
            self._cover_painted_region |= event.region().intersected(QRegion(self.rect()))
        self.painted.emit()

    def error_report(self) -> str:
        """What 「复制错误信息」 copies: the message on the card, then the stack if one was kept."""
        text = self.label.text()
        detail = str(getattr(self, 'error_detail', '') or '').strip()
        return text + '\n\n' + detail if detail else text

    def fit_card(self):
        """The library's card up to 1180×600 in the middle; a project has the whole window."""
        title = self.window_title_bar.height() if self.window_title_bar is not None else 0
        width, height = self.width(), self.height() - title
        if width <= 0 or height <= 0:
            return
        if self.window_title_bar is not None:
            self.window_title_bar.setGeometry(0, 0, width, title)
        if self.library_mode:
            size = QSize(max(820, min(1180, width - 100)), max(480, min(600, height - 120)))
            place = QRect(QPoint((width - size.width()) // 2, title + (height - size.height()) // 2), size)
        else:
            place = self.rect()
        if self.card.geometry() != place:
            self.card.setGeometry(place)
        self.card.lower()
        if not self.library_mode:
            self._arrange_workbench()
            if self.window_title_bar is not None:
                # Only its controls: the rest of the strip is the workbench's toolbar.
                self.window_title_bar.setGeometry(54, 0, width - 54, title)
        self._place_perch()

    def refresh_theme_palette(self):
        self.apply_theme()

    def apply_theme(self):
        from ..design.theme_manager import theme_key, theme_definition
        theme = theme_definition(theme_key())
        signature=(theme_key(),self.uses_native_cover)
        if getattr(self,'_applied_theme_signature',None)==signature:return
        self._applied_theme_signature=signature
        self._surface_background = QColor(theme.app_background)
        if self.uses_native_cover:
            self._surface_background.setAlpha(255)
        background = self._surface_background.name() if self.uses_native_cover else theme.app_background
        self._invalidate_native_paint()
        self.setStyleSheet(
            emphasis_qss(f'QFrame#studioLoadingSurface {{background:{background};}}'
            'QFrame#studioLoadingCard, QFrame#studioLoadingLibrary {background:transparent;border:0;}'
            'QFrame#studioLoadingWorkbench {background:transparent;border:0;}'
            f'QFrame#studioLoadingNotice {{background:{theme.surface};border:1px solid {theme.border_strong};border-radius:18px;}}'
            'QToolButton#studioLoadingCancel {background:transparent;border:0;border-radius:10px;padding:0;}'
            f'QToolButton#studioLoadingCancel:hover {{background:{theme.surface_elevated};}}'
            f'QFrame#studioLoadingRecent {{background:{theme.surface};border:1px solid {theme.border};border-radius:32px;}}'
            f'QLabel {{color:{theme.text};background:transparent;border:0;}}'
            f'QLabel#studioLoadingEyebrow {{color:{theme.text};font-size:18px;font-weight:800;}}'
            f'QLabel#studioLoadingProject {{color:{theme.text};font-size:15px;font-weight:600;}}'
            f'QLabel#studioLoadingStatus {{color:{theme.text_muted};font-size:12px;}}'
            f'QLabel#studioLoadingStatus[failed="true"] {{color:{theme.text_secondary};background:{theme.danger_soft};'
            'border-radius:14px;padding:10px 14px;font-size:12px;}'
            'QLabel#studioLoadingLibraryTitle {font-size:30px;font-weight:900;}'
            f'QLabel#studioLoadingBubble {{background:{theme.surface};border:1px solid {theme.border};border-radius:18px;'
            'border-bottom-left-radius:6px;padding:10px 16px;font-size:14px;font-weight:800;margin-top:28px;}'
            'QLabel#studioLoadingRecentTitle {font-size:16px;font-weight:800;}'
            f'QLabel#studioLoadingRecentHint {{color:{theme.text_muted};font-size:12px;}}'
            f'QPushButton {{background:{theme.surface};color:{theme.text_secondary};border:1px solid {theme.border};'
            'border-radius:19px;padding:0 18px;min-height:38px;font-weight:700;}'
            f'QPushButton:hover {{border-color:{theme.border_strong};color:{theme.text};}}'
            f'QPushButton#studioLoadingRetry {{background:{theme.accent};color:{theme.text_on_accent};border:0;}}'
            f'QPushButton#studioLoadingRetry:hover {{background:{theme.accent_hover};}}'
            f'QPushButton#studioLoadingPick {{background:{theme.panel};}}'
            f'QPushButton#studioLoadingPick:checked {{background:{theme.accent_soft};color:{theme.accent_text};border-color:transparent;}}'
            + ('QFrame#windowTitleBar {background:transparent;border:0;}'
               'QPushButton#windowControl,QPushButton#windowControlClose '
               '{padding:0;min-width:38px;max-width:38px;min-height:30px;max-height:30px;border:0;border-radius:8px;}'
               if self.uses_native_cover else '')))
        self.cover._scaled = None
        for widget in (self, self.steps_view, self.library_steps, self.cover, self.bar, self.fan):
            widget.update()


class StudioLoadingSession(QObject):
    """Own request identity, progress and delivery of the persistent loading view.

    Workers and builders report to this request; only its owner navigates.
    A StudioReadiness gate may attach after construction without resetting it.
    """
    changed = Signal()

    def __init__(self, host, owner=None, *, coverage=None, page_stack=False,
                 native_cover=False, input_host=None):
        super().__init__(owner or host)
        from ..design.native_loading_cover import InputHostLease
        self.native_cover_requested = bool(native_cover)
        self.view = StudioLoadingView(host, coverage, page_stack=page_stack,
                                      native_cover=native_cover, owner=owner)
        self.uses_native_cover = self.view.uses_native_cover
        self._input_lease = InputHostLease(input_host)
        self._input_host_requested = input_host is not None
        self._native_input_ready = input_host is None
        self._native_present_pending = None
        self._native_cover_fault = ''
        self._native_pending_token = None
        self._native_callback_complete = False
        self._native_waiting_owner = False
        self._native_armed_visible = False
        self._native_cover_continued = None
        self._native_cover_authorized_generation = None
        self.on_present = None
        self.on_reveal = None
        self.on_retired = None
        self.handoff_scope = None
        self.generation = 0
        self.active = False
        self.state = 'idle'
        self.path = ''
        self.completed = set()
        self.events = deque(maxlen=256)
        self.started = time.perf_counter()
        self.deliveries = 0
        self.on_cancel = self.on_retry = None
        self.return_target = 'home'
        # Recent project entries (path/name/cover/count/edited/duration_ms),
        # set by the owner before ``begin``; they fill both faces.
        self.recent_entries = []
        self._detail = ''
        self._mark_at = self.started
        self._surfaces = []
        self._stage_text = ('', '')
        self._elapsed_timer = QTimer(self)
        self._elapsed_timer.setInterval(100)
        self._elapsed_timer.timeout.connect(self._refresh_elapsed)
        self._completion_callback = None
        self._completion_generation = None
        for steps in (self.view.steps_view, self.view.library_steps):
            steps.completion_painted.connect(self._completion_painted, Qt.ConnectionType.QueuedConnection)
            steps.completion_finished.connect(self._completion_finished, Qt.ConnectionType.QueuedConnection)
        self.view.back.clicked.connect(self.request_cancel)
        self.view.cancel.clicked.connect(self.request_cancel)
        self.view.retry.clicked.connect(self.request_retry)
        if self.uses_native_cover:
            self.view.native_cover_changed.connect(self._native_cover_updated)
            self.destroyed.connect(self._input_lease.release)
            self.destroyed.connect(self.view.deleteLater)

    def _record(self, event, **fields):
        moment = time.perf_counter()
        phase = fields.get('stage')
        measured_phase = getattr(self, '_diagnostic_phase', None)
        phase_started = getattr(self, '_diagnostic_phase_started', self.started)
        phase_ms = round((moment-phase_started)*1000, 3)
        if phase and phase != getattr(self, '_diagnostic_phase', None):
            self._diagnostic_phase, self._diagnostic_phase_started = phase, moment
        request_id = f'load-{id(self):x}-{self.generation}'
        row = dict(event=event, generation=self.generation, elapsed_ms=round((moment-self.started)*1000, 3),
                   phase_name=measured_phase, phase_elapsed_ms=phase_ms, **fields)
        self.events.append(row)
        from ..diagnostics.event_log import emit
        emit('studio.loading', result=event, component='studio_loading',
             operation_id=request_id, request_id=request_id, **row)
        self.changed.emit()

    def attach_surface(self, video):
        from .studio_video_canvas import MpvCanvas
        page = video._studio_page()
        surfaces = page.findChildren(MpvCanvas) if page is not None else [video]
        self._surfaces = [weakref.ref(item) for item in surfaces]
        self._sync_surface()

    def _sync_surface(self):
        from shiboken6 import isValid
        blocked = self.state in {'preparing', 'failed'}
        authorized = self._native_cover_authorized_generation == self.generation
        if (self.uses_native_cover and self.state == 'preparing' and not authorized
                and not self._native_cover_fault):
            # No new editor/IO has been exposed yet. Do not blank the previous
            # owner's frame during theme setup or the cover's first paint.
            return
        covered = bool(self.uses_native_cover and self.state == 'preparing' and authorized
                       and self.native_cover_state()['cover_verified'])
        for reference in self._surfaces:
            video = reference()
            if video is not None and isValid(video):
                exempt = covered and video.window() is self.view.native_cover_owner
                video.set_presentation_blocked('loading', blocked and not exempt)

    def native_cover_state(self):
        result = dict(self.view.native_cover_state())
        result.update(uses_native_cover=self.uses_native_cover, generation=self.generation,
                      input_host_requested=self._input_host_requested,
                      input_lease_held=self._input_lease.held, input_ready=self._native_input_ready,
                      surface_release_authorized=self._native_cover_authorized_generation == self.generation)
        if self.uses_native_cover and not self._native_input_ready:
            result['verified'] = False
            result['reasons'] = [*result['reasons'], 'input host not protected']
        if self._native_cover_fault:
            result['verified'] = False
            result['reasons'] = [*result['reasons'], self._native_cover_fault]
        result['status'] = ('failed' if self._native_cover_fault else
            'verified' if result['verified'] else
            'inactive' if self.uses_native_cover and self.state not in {'preparing', 'failed'} else
            'continued_unverified' if self._native_cover_continued == self.generation else
            'waiting_for_visible_owner' if self._native_waiting_owner else
            'pending' if self.uses_native_cover else
            'unsupported' if self.native_cover_requested else 'not_requested')
        # ``verified`` is what callers gate the editor on; ``cover_verified`` is the evidence itself.
        # A load the watchdog let go on proceeds, but its native video is never exempted.
        result['cover_verified'] = bool(result['verified'])
        if result['status'] == 'continued_unverified' and self.active:
            result['verified'] = True
        return result

    def _cover_evidence(self):
        """The cover's failed checks and the window facts behind them (best effort, never raises)."""
        try:
            state = self.view.native_cover_state()
        except Exception as error:  # noqa: BLE001 - evidence must not become a second failure
            return {'reasons': [f'evidence unavailable: {error}']}
        evidence = {key: state[key] for key in COVER_EVIDENCE_KEYS if key in state}
        evidence['reasons'] = list(state.get('reasons') or [])
        try:
            evidence['dpr'] = round(float(self.view.devicePixelRatioF()), 4)
            screen = self.view.native_cover_owner.screen()
            evidence['screen'] = screen.name() if screen is not None else ''
        except (RuntimeError, AttributeError):
            pass
        return evidence

    def _arm_native_cover_timeout(self):
        token, generation = object(), self.generation
        owner = self.view.native_cover_owner
        self._native_pending_token = token
        self._native_waiting_owner = False
        self._native_armed_visible = bool(owner.isVisible() and not owner.isMinimized())
        QTimer.singleShot(NATIVE_COVER_PENDING_TIMEOUT_MS, self,
                         lambda: self._native_cover_timeout(token, generation))

    def _native_cover_timeout(self, token, generation):
        if (token is not self._native_pending_token or generation != self.generation
                or self._native_present_pending != generation or self._native_cover_fault
                or self.state not in {'preparing', 'failed'}):
            return
        owner = self.view.native_cover_owner
        if not owner.isVisible() or owner.isMinimized():
            self._native_waiting_owner = True
            return  # An intentional minimized window resumes on its Show/state event.
        try:
            # A due watchdog may run before the cover's first queued paint: paint it, then judge.
            self.view.raise_()
            self.view.repaint()
            self.view._confirm_native_paint(notify=False)
            if self._present_behind_native_cover(generation):
                self._sync_surface()
                return
        except Exception as error:
            if generation == self.generation:
                self._recover_native_cover(error)
            return
        if token is not self._native_pending_token or generation != self.generation:
            return
        if not self._native_armed_visible:
            # 2026-12-13 (user report: 「没能打开工程库」 on every start): the startup library arms
            # this while the window is still hidden. On a slow machine the 3 s ran out before the
            # window had shown; the cover now gets its full period on screen.
            self._arm_native_cover_timeout()
            return
        self._continue_without_verified_cover(generation)

    def _continue_without_verified_cover(self, generation):
        """2026-12-13 (user report: retry and 返回主页 did nothing, restarting came back to the same
        failure): a cover that cannot be proven no longer stops the load. The card stays up, native
        video stays blocked and keys stay leased; only an editor peeking past an unproven cover is
        risked. The failed checks go to the log so the cause can be found."""
        evidence = self._cover_evidence()
        input_ready = self._input_lease.acquire(self.view.native_cover_owner, self.view)
        if generation != self.generation:
            return
        self._native_input_ready = input_ready
        if not input_ready:
            self._recover_native_cover('输入区域不属于当前窗口，无法保护准备中的工作台')
            return
        self._native_present_pending = None
        self._native_pending_token = None
        self._native_waiting_owner = False
        self._native_cover_continued = generation
        self._native_cover_authorized_generation = generation
        self._record('native_cover_unverified', reasons=evidence['reasons'], cover=evidence)
        invoke = not self._native_callback_complete
        self._native_callback_complete = True
        self._sync_surface()
        if generation != self.generation:
            return
        if invoke and callable(self.on_present):
            self.on_present()
        if generation != self.generation:
            return
        self.view.raise_()
        self.view.repaint()

    def _native_cover_updated(self):
        # Native cover repaint signals can arrive during QObject teardown,
        # when the parent has gone but its Python wrapper is still referenced.
        from shiboken6 import isValid
        if not isValid(self) or not isValid(self.view) or (
                self.uses_native_cover and not isValid(self.view.native_cover_owner)):
            return
        generation = self.generation
        if (self.uses_native_cover and not self._native_cover_fault and self.view.isVisible()
                and self.state in {'preparing', 'failed'}):
            if (self._native_present_pending is None and self._native_callback_complete
                    and self._native_cover_continued != generation
                    and not self.view.native_cover_state()['verified']):
                self._native_present_pending = generation
                self._arm_native_cover_timeout()
            elif (self._native_waiting_owner and self.view.native_cover_owner.isVisible()
                    and not self.view.native_cover_owner.isMinimized()):
                self._arm_native_cover_timeout()
        try:
            if self._native_present_pending == self.generation and self.state in {'preparing', 'failed'}:
                self._present_behind_native_cover(self.generation)
        except Exception as error:
            if generation == self.generation:
                self._recover_native_cover(error)
        # The on_present callback can close the window synchronously.
        if isValid(self) and isValid(self.view) and (
                not self.uses_native_cover or isValid(self.view.native_cover_owner)):
            self._sync_surface()

    def _present_behind_native_cover(self, generation):
        if self._native_cover_fault or generation != self.generation:
            return False
        # The owner's first Show can stack its newly created native content
        # above this already-painted cover. Restore our child order before
        # checking that the editor is protected, as on the post-show handoff.
        self.view.raise_()
        self.view._native_observation=None
        if not self.view.native_cover_state()['verified']:
            return False
        input_ready = self._input_lease.acquire(self.view.native_cover_owner, self.view)
        if generation != self.generation:
            return False
        self._native_input_ready = input_ready
        if not self._native_input_ready:
            self._recover_native_cover('输入区域不属于当前窗口，无法保护准备中的工作台')
            return False
        self.view._native_observation=None
        if not self.view.native_cover_state()['verified']:
            return False  # Disabling input may have changed the owner's layout.
        self._native_present_pending = None
        invoke = not self._native_callback_complete
        self._native_callback_complete = True
        self._native_cover_authorized_generation = generation
        self._sync_surface()
        if generation != self.generation:
            return False
        if invoke and callable(self.on_present):
            self.on_present()
        if generation != self.generation:
            return False
        # Showing the editor may have raised its native ancestors above us.
        self.view.raise_()
        self.view.repaint()
        self.view._confirm_native_paint(notify=False)
        verified = self.native_cover_state()['verified']
        if verified:
            self._native_present_pending = None
            self._native_pending_token = None
            self._native_waiting_owner = False
        else:
            self._native_present_pending = generation
        return verified

    def _recover_native_cover(self, error):
        """Keep the same cover after a handoff callback fails; never recurse into present."""
        generation = self.generation
        self._native_cover_fault = str(error)
        self._native_present_pending = None
        self._native_pending_token = None
        self._native_waiting_owner = False
        self.state, self.active = 'failed', False
        input_ready = self._input_lease.acquire(self.view.native_cover_owner, self.view)
        if generation != self.generation:
            return
        self._native_input_ready = input_ready
        evidence = self._cover_evidence()
        # 2026-12-13: 「复制错误信息」 used to copy only the sentence; which check failed was unknown.
        self.view.error_detail = ('载入卡自检：' + '、'.join(evidence['reasons'] or ['全部通过']) + '\n'
                                  + json.dumps(evidence, ensure_ascii=False, default=str))
        self.view.steps_view.set_state(self.completed, '', '首屏绘制')
        bind_text(self.view.label, '准备工作台失败\n{error}', error=str(error))
        self.view.show_progress(self.completed, '', self._detail, failed='首屏绘制')
        self.view.retry.setVisible(callable(self.on_retry))
        self.view.copy_error.show()
        self.view.fit_card()
        self.view.sync_geometry()
        self.view.show()
        self.view.raise_()
        self.view.repaint()
        self.view._confirm_native_paint(notify=False)
        if generation != self.generation:
            return
        self._block_surfaces('loading', True)
        self._record('native_cover_failed', error=str(error), reasons=evidence['reasons'], cover=evidence)

    def hold_navigation(self):
        self._block_surfaces('navigation', True)

    def _block_surfaces(self, reason, blocked):
        from shiboken6 import isValid
        for reference in self._surfaces:
            video = reference()
            if video is not None and isValid(video):
                video.set_presentation_blocked(reason, blocked)

    def begin(self, path, *, on_cancel=None, on_retry=None, return_target='home', present=True):
        self._cancel_completion()
        self.generation += 1
        self._native_cover_fault = ''
        self._native_present_pending = None
        self._native_pending_token = None
        self._native_callback_complete = False
        self._native_waiting_owner = False
        self._native_cover_authorized_generation = None
        self._native_input_ready = not self._input_host_requested or self._input_lease.held
        self.path = str(path or '')
        self.state, self.active = 'preparing', True
        self.started = time.perf_counter()
        self._diagnostic_phase = None
        self._diagnostic_phase_started = self.started
        self._elapsed_timer.start()
        self.completed = set()
        self.events.clear()
        self.deliveries = 0
        self.on_cancel, self.on_retry = on_cancel, on_retry
        self.return_target = return_target
        self.view.bar.setValue(0)
        self.view.project_name.setText(Path(path).stem if path else '工程库')
        leave = '返回工程库' if return_target == 'hub' else '返回主页'
        bind_text(self.view.back, leave)
        bind_text(self.view.cancel, leave, property='toolTip')
        self.view.retry.hide()
        self.view.copy_error.hide()
        self.view.steps_view.skipped = {}
        self._detail = ''
        self._mark_at = self.started
        self.view.apply_theme()
        self.view.set_mode(library=not path, path=self.path, entries=self.recent_entries)
        self.stage('创建工作台界面')
        self._record('begin')
        if present:
            self.present()
        return self.generation

    def present(self):
        """Paint the complete cover before withdrawing native video pixels."""
        self._one_bunny()
        self.view.ensurePolished()
        self.view.sync_geometry()
        self.view.fit_card()
        # Resolve hidden layouts before making the first pixel visible. A
        # queued LayoutRequest after show used to move the poster/perch.
        for face in (self.view.project_face, self.view.library_face, self.view.card, self.view):
            if face.layout() is not None:
                face.layout().activate()
        self.view._place_perch()
        if self.uses_native_cover:
            generation = self.generation
            self._native_present_pending = generation
            self._native_callback_complete = False
            self._arm_native_cover_timeout()
            self.view.sync_geometry()
            self.view.show()
            self.view.raise_()
            self.view.repaint()
            self.view._confirm_native_paint(notify=False)
            try:
                presented = self._present_behind_native_cover(generation)
            except Exception as error:
                if generation == self.generation:
                    self._recover_native_cover(error)
                raise
            self._sync_surface()
            self._still_the_bunny()
            return presented
        if callable(self.on_present):
            self.on_present()
        self.view.sync_geometry()
        self.view.show()
        self.view.raise_()
        self.view.repaint()
        self._sync_surface()
        self._still_the_bunny()
        return True

    def _bunny_errands(self):
        owner = self.parent()
        for each in (owner, owner.window() if isinstance(owner, QWidget) else None):
            errands = getattr(getattr(each, '__dict__', {}).get('_bunny_chat'), 'errands', None)
            if errands is not None:
                return errands
        return None

    def _one_bunny(self):
        """2026-12-04 (user: the bunny on the card showed, then vanished): which bunny the card
        shows is settled before its first frame. The card used to paint its own picture of her and
        drop it a moment later, when the living 兔白 was noticed standing in the window."""
        mascot = getattr(self._bunny_errands(), 'mascot', None)
        try:
            self.view.set_live_bunny(bool(mascot is not None and mascot.isVisible()))
        except RuntimeError:  # her widget is already gone
            pass

    def _still_the_bunny(self):
        """2026-12-03 (user: loading speed first; 兔白 may simply stop where she is): she stops the
        moment the card shows, not at her next look round. Nothing waits for her."""
        errands = self._bunny_errands()
        if errands is not None:
            try:
                errands._consider()
            except Exception:  # noqa: BLE001 - she never holds a project back
                pass

    def _retire_view(self):
        from ..app.bunny_resident import refresh_visibility
        refresh_visibility(self.view.native_cover_owner, navigation=True)
        if self.uses_native_cover:
            generation = self.generation
            self._native_present_pending = None
            self._native_pending_token = None
            self._native_waiting_owner = False
            self._cover_before_hide()
            self.view.hide()
            if generation != self.generation:
                return
            self._input_lease.release()
            if generation != self.generation:
                return
            self._native_input_ready = not self._input_host_requested
            try:
                if callable(self.on_retired):
                    self.on_retired()
            except Exception as error:
                if generation == self.generation:
                    self._recover_native_cover(error)
                raise
            self._sync_surface()
            return
        visible = self.view.isVisible()
        self._cover_before_hide()
        self.view.hide()
        if visible:
            # Hide invalidates the backing store. Flush that transition before
            # releasing native video, including dirty-guard rejection/reuse.
            self.view.coverage.repaint()
        if callable(self.on_retired):
            self.on_retired()
        self._sync_surface()

    def _cover_before_hide(self):
        # 2026-11-19 (user: entering the workbench still flashes): the card's picture is put over it
        # while it is still on the screen, then fades; Qt's Hide event came after the card's native
        # window had gone, so the editor showed for a moment before the fade window covered it.
        fade = getattr(self.view, '_show_hide_fade', None)
        if fade is not None:
            try:
                fade.before_hide()
            except Exception:  # noqa: BLE001 - the card is hidden either way
                pass

    def _hold_native_visibility(self):
        return self.handoff_scope() if callable(self.handoff_scope) else nullcontext()

    def stage(self, stage, detail=''):
        if not self.active:
            return
        task = stage if stage in TASKS else ('建立时间轴' if stage.startswith(('恢复', '建立')) else '准备字幕')
        self._stage_text = (stage, detail)
        self._refresh_elapsed()
        self.view.steps_view.set_state(self.completed, task)
        if stage == '创建工作台界面':
            self._detail = str(detail or '')
        self.view.show_progress(self.completed, task, self._detail)
        self.view.fit_card()
        if not self.events or self.events[-1].get('stage') != stage or self.events[-1].get('detail') != detail:
            self._record('stage', stage=stage, detail=detail)

    def _refresh_elapsed(self):
        from ..i18n import tr
        if not self.active:
            self._elapsed_timer.stop()
            return
        stage, detail = self._stage_text
        self.view.label.setText(f"{tr(stage)}{(' · ' + tr(detail)) if detail else ''} · {time.perf_counter()-self.started:.1f}s")

    def mark(self, stage):
        if self.active and stage not in self.completed:
            self.completed.add(stage)
            now = time.perf_counter()
            self.view.steps_view.times[stage] = now - self._mark_at
            self._mark_at = now
            self.view.bar.setValue(len(self.completed))
            current = self.view.steps_view.current
            current = '' if len(self.completed) >= len(TASKS) else current
            self.view.steps_view.set_state(self.completed, current)
            self.view.show_progress(self.completed, current, self._detail)
            self.view.light_parts(self.completed)
            self._record('complete_stage', stage=stage)

    def fail(self, stage, error, detail=''):
        if not self.active:
            return
        self._cancel_completion()
        self.state, self.active = 'failed', False
        self.view.error_detail = str(detail or '')
        self._elapsed_timer.stop()
        self.view.steps_view.set_state(self.completed, '', stage)
        bind_text(self.view.label, '{stage}失败\n{error}\n工程文件仍保留，可重试载入：\n{value2}', stage=stage, error=error, value2=self.path)
        self.view.show_progress(self.completed, '', self._detail, failed=stage, error=str(error))
        self.view.retry.show()
        self.view.copy_error.show()
        self.view.fit_card()
        self.present()
        self._record('failed', stage=stage, error=str(error), traceback=str(detail or ''))

    def skip(self, stage, reason):
        if self.active:
            self.view.steps_view.skipped[stage] = str(reason)
            self.mark(stage)
            self._record('skipped', stage=stage, reason=str(reason))

    def reuse(self, stage, reason):
        if self.active:
            self.view.steps_view.reused[stage] = str(reason)
            if stage == '创建工作台界面':
                self.view.library_steps.reused.update({name:str(reason) for name in LIBRARY_TASKS[:4]})
            self.mark(stage)
            self._record('reused', stage=stage, reason=str(reason))

    def deliver(self, generation):
        if not self.active or generation != self.generation or self.deliveries:
            return False
        with self._hold_native_visibility():
            try:
                if callable(self.on_reveal):
                    self.on_reveal()
            except Exception as error:
                if generation == self.generation and self.active:
                    if self.uses_native_cover:
                        self._recover_native_cover(error)
                    elif callable(self.on_present):
                        self.on_present()
                raise
            if generation != self.generation or not self.active:
                return False
            self.state, self.active = 'ready', False
            self._elapsed_timer.stop()
            self._retire_view()
        if generation != self.generation or self.state != 'ready':
            return False
        self.deliveries += 1
        self._record('delivered')
        return True

    def complete(self, generation, callback=None):
        """Present real terminal stages and finish a painted success gesture.

        Resource readiness and navigation are separate. No sleeping, nested
        event loop, or fabricated progress: the visible step painter owns the
        animation's start and end; generation checks own the later handoff.
        """
        if (not self.active or generation != self.generation or self.deliveries
                or set(TASKS) - self.completed):
            return False
        if self._completion_generation == generation:
            return True
        self._completion_generation = generation
        self._completion_callback = callback
        self.state = 'finishing'
        self._stage_text = ('准备好了', '')
        self._refresh_elapsed()
        self.view.show_progress(self.completed, '', self._detail)
        if not self.view.library_mode:
            self.view.bar.show_terminal_value()
        self._record('resources_ready')
        steps = self.view.library_steps if self.view.library_mode else self.view.steps_view
        steps.finish_after_paint()
        return True

    def _cancel_completion(self):
        self._completion_generation = None
        self._completion_callback = None
        for steps in (self.view.steps_view, self.view.library_steps):
            steps.cancel_completion()

    def _completion_painted(self):
        if self.active and self._completion_generation == self.generation:
            self._record('completion_painted')

    def _completion_finished(self):
        generation = self._completion_generation
        if generation is None or generation != self.generation or not self.active:
            return
        # A queued finish from a retired face must not finish its successor.
        steps = self.view.library_steps if self.view.library_mode else self.view.steps_view
        if steps._finishing or steps._finish_started is None:
            return
        left = self.view.entrance_left_ms()
        if left > 0:                                    # ready before the workbench has come in: let it land
            QTimer.singleShot(left, self, self._completion_finished)
            return
        callback = self._completion_callback
        self._completion_callback = None
        self._record('completion_animation_finished',
                     progress_shown=None if self.view.library_mode else self.view.bar._shown)
        try:
            delivered = self.deliver(generation)
        except Exception as error:
            self.fail('首屏绘制', str(error))
            return
        if delivered and callable(callback) and generation == self.generation:
            callback()

    def resume_ready(self, path):
        """Bind a retained, already verified editor after another open was cancelled.

        No loading view or second delivery is needed. A fresh identity still
        retires results belonging to the cancelled request.
        """
        self._cancel_completion()
        self._elapsed_timer.stop()
        self.generation += 1
        generation = self.generation
        self._native_cover_fault = ''
        self.path = str(path)
        self.state, self.active = 'ready', False
        self.completed = set(TASKS)
        self.on_retry = None
        with self._hold_native_visibility():
            self._retire_view()
        if generation != self.generation:
            return generation
        self._record('resumed')
        return generation

    def abort(self, *, reveal=None):
        self._cancel_completion()
        self._elapsed_timer.stop()
        self.generation += 1
        self._native_cover_fault = ''
        generation = self.generation
        self.state, self.active = 'cancelled', False
        with self._hold_native_visibility():
            if callable(reveal):
                reveal()
            if generation != self.generation:
                return
            self._retire_view()
        if generation != self.generation:
            return
        self.on_retry = None
        self._record('cancelled')

    def picked_project(self) -> str:
        """The recent project picked on the library face to open once the library is ready."""
        return self.view.picked_project() if self.state in {'preparing', 'ready'} else ''

    def request_cancel(self):
        callback = self.on_cancel
        if callable(callback):
            callback()
        else:
            self.abort()

    def request_retry(self):
        if self.state == 'failed' and callable(self.on_retry):
            self.on_retry()

    def snapshot(self):
        return dict(generation=self.generation, state=self.state, completed=sorted(self.completed),
                    deliveries=self.deliveries, events=list(self.events))
