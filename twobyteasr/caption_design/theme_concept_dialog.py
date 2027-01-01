"""字幕候选作品工作台: one large picture, the candidates under it, and what to do with the one on show.

The user's choice of 2026-12-15 (draft 2): their own film fills the window and every candidate lies on it at its real
size and place; 1/2/3 switch at the same moment of playback and holding Space shows the caption they have now. The
column at the right says what the design is, how it moves, and what could be changed (``candidate_rail``). The window
stays usable while the AI works: it only reports clicks, ``StudioThemeDraftController`` does the work.
"""
from __future__ import annotations

import json
import time
from bisect import bisect_left, bisect_right
from pathlib import Path

from PySide6.QtCore import QEvent, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QMovie, QPixmap
from PySide6.QtWidgets import (QAbstractButton, QApplication, QDialog, QFrame, QHBoxLayout, QLabel, QListWidgetItem, QPlainTextEdit,
                               QVBoxLayout, QWidget)

from ..i18n import bind_text, tr
from . import candidate_advice as advice
from . import candidate_words as words
from .candidate_rail import CandidateRail, ElidedLabel, tone_ink
from .candidate_stage import (CARD, MINE, CandidateStage, CandidateStrip, CandidateTimeline, FittedPicture, GroundDots,
                              PlayButton, PresentCard, StageBar, StageNote, caption_box, card_picture)
from .candidate_viewer import MotionPreviewDialog, SubjectPreviewDialog

__all__ = ['FittedPicture', 'MotionPreviewDialog', 'SubjectPreviewDialog', 'ThemeConceptDialog', 'movie_frame_times']


def movie_frame_times(path):
    """GIF encoders coalesce hold frames; indexes are not a constant-rate clock."""
    from PIL import Image
    times, elapsed = [], 0
    with Image.open(path) as source:
        for index in range(source.n_frames):
            source.seek(index)
            times.append(elapsed)
            elapsed += max(1, int(source.info.get('duration', 100)))
    return times


def _window_buttons(window):
    """Minimise, maximise and close. Minimising takes the main window along: this one has no taskbar button."""
    from ..app.rounded_window import WindowButtons

    def minimize():
        owner = window.parentWidget()
        (owner.window() if owner is not None else window).showMinimized()
    buttons = WindowButtons(window)
    buttons.minimize_button = buttons._button('fa5s.minus', '最小化', minimize)
    buttons.layout().insertWidget(0, buttons.minimize_button)
    for button in (buttons.minimize_button, buttons.maximize_button, buttons.close_button):
        button.setFixedSize(34, 34)
        button.setAutoDefault(False)
    return buttons


# (button, its tooltip) for what ``candidate_attempt.primary_action`` decides.
PRIMARY = {'adopt': ('采用这个字幕', '用到现在这句字幕上，别的候选都还留着'),
           'cancel': ('停止这一稿', '先停下来，已经写好的部分会留着'),
           'preview': ('只重出预览', '内容没问题，重新画一次预览，不用 AI'),
           'implementation': ('补全没写完的部分', '前面写好的不动，最多用一次 AI'),
           'continue': ('修好再试', '先在本机修，修不好才用一次 AI；原来的版本留着')}
BADGES = {'queued': '排队中', 'running': '制作中', 'accepted': '制作中', 'repairing': '正在修', 'finishing': '快好了', 'failed': '没做完',
          'cancelled': '已停止', 'rejected': '没开始', 'ready': '能用', 'render_pending': '等预览'}
GOOD_NEWS_MS = 12_000
MENU = (('enlarge', '单独放大看', ''), ('moves', '动作说明', ''), ('', '', ''), ('preview', '只重出预览', '不用 AI'),
        ('implementation', '补全没写完的部分', '最多一次 AI'), ('rebuild', '按原说明重新写', '最多一次 AI'),
        ('redo', '换个方向重做…', '重新设计，先写要改什么'))


def _restyle(widget, name, value):
    """Set a property the style sheet asks about; nothing when it is unchanged."""
    if widget.property(name) != value:
        widget.setProperty(name, value)
        widget.style().unpolish(widget)
        widget.style().polish(widget)


class ThemeConceptDialog(QDialog):
    recovery_requested = Signal(str, str)
    refine_requested = Signal(str, str)     # candidate, what the user wrote
    redo_requested = Signal(str, str)
    cancel_requested = Signal(str)

    def __init__(self, concepts, previews, parent=None):
        super().__init__(parent)
        self.setObjectName('candidateWorkbench')
        self._owns_theme_sheet = True       # the whole sheet is written in ``refresh_theme_palette``
        bind_text(self, '字幕候选作品工作台', property='windowTitle')
        self.selected_id, self.selected_revision, self.movie = '', '', None
        self.concepts, self.previews, self.task_states, self.feedback = [], {}, {}, {}
        self.part, self._action, self._work_theme = -1, '', None
        self._preview_key, self._frame_times = None, []
        self._drafts, self._redo, self._sent, self._since = {}, set(), {}, {}
        self._cards, self._pictures = {}, {}
        self._task, self._scene, self._latched, self._held = None, None, False, False
        self._ground_chosen, self._listening, self._shown_change = False, None, None
        self.refresh_theme_palette()
        outer = QVBoxLayout(self)           # its margin is the frame's shadow
        outer.setContentsMargins(0, 0, 0, 0)
        self.root = QFrame()
        self.root.setObjectName('candidateRoot')
        outer.addWidget(self.root)
        column = QVBoxLayout(self.root)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        column.addWidget(self._build_top())
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        column.addLayout(body, 1)
        body.addWidget(self._build_left(), 1)
        body.addWidget(self._build_rail())
        from ..app.rounded_window import RoundedWindow
        self.chrome = RoundedWindow(self, self.root, title_areas=[self.top_bar], buttons=self.window_buttons)
        self.status_timer = QTimer(self, interval=1000)
        self.status_timer.timeout.connect(self.refresh_task_states)
        self._good_news = QTimer(self, singleShot=True, interval=GOOD_NEWS_MS)
        self._good_news.timeout.connect(self._forget_good_news)
        QApplication.instance().focusChanged.connect(self._listen)
        self.installEventFilter(self)
        self._fit_screen()
        self._theme_parts()
        self.update_concepts(concepts, previews)
        self.status_timer.start()

    # ---------------------------------------------------------------- construction
    def _build_top(self):
        bar = self.top_bar = QFrame()
        bar.setObjectName('candidateTop')
        bar.setFixedHeight(56)
        row = QHBoxLayout(bar)
        row.setContentsMargins(18, 0, 11, 0)
        row.setSpacing(10)
        heading = bind_text(QLabel(), '字幕候选作品工作台')
        heading.setObjectName('candidateHeading')
        row.addWidget(heading)
        self.request = ElidedLabel()
        self.request.setObjectName('candidateRequest')
        self.request.hide()
        row.addWidget(self.request)
        row.addSpacing(6)
        self.dot = QLabel()
        self.dot.setObjectName('candidateDot')
        self.dot.setFixedSize(8, 8)
        row.addWidget(self.dot)
        self.overview = QLabel()
        self.overview.setObjectName('candidateSummary')
        row.addWidget(self.overview)
        row.addStretch(1)
        self.window_buttons = _window_buttons(self)
        row.addWidget(self.window_buttons)
        return bar

    def _build_left(self):
        left = QWidget()
        column = QVBoxLayout(left)
        column.setContentsMargins(16, 16, 16, 14)
        column.setSpacing(12)
        self.picture = CandidateStage()
        self.picture.setObjectName('subtitleSubjectPreview')
        bind_text(self.picture, '点画面播放 / 暂停', property='toolTip')
        self.picture.clicked.connect(self.toggle_play)
        self.ground_bar = StageBar((('我的画面', '放在你的画面上看'), ('只看字', '换成纯色底，只看字和框')))
        self.ground_dots = GroundDots()
        self.ground_bar.layout().addWidget(self.ground_dots)
        self.ground_dots.hide()
        self.ground_bar.picked.connect(self._choose_ground)
        self.ground_dots.picked.connect(self._set_ground)
        self.view_bar = StageBar((('整个画面', '看字在画面里有多大、在哪里'), ('放大看字', '凑近看字的边缘和材质')))
        self.view_bar.picked.connect(self._choose_view)
        self.hint = QFrame()
        self.hint.setObjectName('stageHint')
        row = QHBoxLayout(self.hint)
        row.setContentsMargins(10, 5, 10, 5)
        row.setSpacing(6)
        self.hint_words = []
        for text, name in (('按住', 'stageHintText'), ('空格', 'stageKey'), ('看现在的字幕', 'stageHintText')):
            label = bind_text(QLabel(), text)
            label.setObjectName(name)
            row.addWidget(label)
            self.hint_words.append(label)
        self.notice = QFrame()
        self.notice.setObjectName('stageNotice')
        row = QHBoxLayout(self.notice)
        row.setContentsMargins(12, 6, 12, 6)
        self.notice_text = QLabel()
        self.notice_text.setObjectName('stageNoticeText')
        row.addWidget(self.notice_text)
        self.note = StageNote()
        self.picture.set_overlays(left=self.ground_bar, right=self.view_bar, hint=self.hint, notice=self.notice, note=self.note)
        self.hint.hide()
        self.notice.hide()
        self.note.hide()
        column.addWidget(self.picture, 1)

        transport = QHBoxLayout()
        transport.setSpacing(12)
        self.play_button = PlayButton()
        self.play_button.clicked.connect(self.toggle_play)
        transport.addWidget(self.play_button)
        self.timecode = QLabel()
        self.timecode.setObjectName('timecode')
        transport.addWidget(self.timecode)
        self.scrubber = CandidateTimeline()
        self.scrubber.valueChanged.connect(self.seek_frame)
        self.scrubber.sliderPressed.connect(lambda: self.seek_frame(self.scrubber.value()))
        bind_text(self.scrubber, '播放位置', property='accessibleName')
        transport.addWidget(self.scrubber, 1)
        self.speed = StageBar((('1×', '原速'), ('0.5×', '放慢一半，看清动作')))
        self.speed.setObjectName('speedBar')
        self.speed.picked.connect(self._speed)
        transport.addWidget(self.speed)
        column.addLayout(transport)

        cards = self.cards_row = QHBoxLayout()
        cards.setSpacing(0)
        self.candidate_list = CandidateStrip()
        self.candidate_list.currentRowChanged.connect(self._picked_row)
        self.candidate_list.itemClicked.connect(lambda _item: self._show_present(False))
        self.present_card = PresentCard()
        bind_text(self.present_card, '现在的字幕')
        bind_text(self.present_card, '看这句字幕现在的样子（按 0）', property='toolTip')
        self.present_card.clicked.connect(lambda on: self._show_present(on))
        self.present_card.hide()
        cards.addWidget(self.candidate_list, 3)
        cards.addWidget(self.present_card, 1)
        cards.addStretch(0)
        column.addLayout(cards)
        return left

    def _build_rail(self):
        from .reference_plate import ReferencePlate
        rail = self.rail = CandidateRail()
        self.reference_plate = ReferencePlate()
        rail.body_column.insertWidget(1,self.reference_plate)
        rail.setProperty('uiZoomOwnSize', True)         # ``_fit_rail`` sets it, at the zoom
        self.title, self.status, self.details = rail.name, rail.badge.text, rail.details
        self.primary, self.later, self.more, self.action_feedback = rail.primary, rail.later, rail.more, rail.feedback
        self.primary.clicked.connect(self._primary)
        bind_text(self.later, '先留着，以后再选')
        bind_text(self.later, '关掉窗口，候选都还在；正在做的会继续做', property='toolTip')
        self.later.clicked.connect(self.reject)
        for index, button in enumerate(rail.moves):
            button.clicked.connect(lambda _checked=False, part=index: self.show_part(-1 if self.part == part else part))
        for way in rail.ways:
            way.clicked.connect(lambda _checked=False, mode=way.mode: self._way(mode))
        rail.change.sent.connect(self._send)
        rail.change.redo_wanted.connect(lambda: self._set_redo(self.current_concept().get('id') not in self._redo))
        rail.change.text.textChanged.connect(self._keep_draft)
        self._build_menu()
        return rail

    def _build_menu(self):
        from ..design.studio_theme import create_studio_menu
        menu = create_studio_menu(self.more)
        self.menu_items = {}
        for key, label, tip in MENU:
            if not key:
                menu.addSeparator()
                continue
            item = menu.addAction(tr(label))
            item.setToolTip(tr(tip) if tip else '')
            item.setData(key)
            item.triggered.connect(lambda _checked=False, chosen=key: self._way(chosen))
            self.menu_items[key] = item
        menu.setToolTipsVisible(True)
        self.more.setMenu(menu)

    def _fit_screen(self):
        from ..app.rounded_window import SHADOW
        screen = (self.parentWidget() or self).screen().availableGeometry()
        edge = 2*SHADOW                     # the shadow around the frame belongs to the window
        self.setMinimumSize(min(820+edge, screen.width()-40), min(560+edge, screen.height()-60))
        self.resize(min(1400+edge, screen.width()-80), min(860+edge, screen.height()-80))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_rail()
        QTimer.singleShot(0, self._settle)

    def _settle(self):
        """After a new size has reached the parts."""
        self._fit_rail()
        self._refresh_hint()

    def _fit_rail(self):
        from ..app.ui_zoom import logical, px
        wide = logical(self.width())
        self.rail.setFixedWidth(px(max(320, min(384, max(round(wide*.31), logical(self.rail.needed_width()))))))
        self.timecode.setVisible(wide >= 900 and not self.current_concept().get('planning'))

    def apply_ui_zoom(self, _factor):
        self._fit_rail()
        self._pictures.clear()

    # ---------------------------------------------------------------- what the window is about
    def _show_request(self, concept):
        request = concept.get('artwork_brief') or getattr(self, '_original_request', '')
        self.request.set_words(' '.join(str(request).split()))
        self.request.setVisible(bool(self.request.text()))

    def set_task(self, request, project=None, cue_id=''):
        """The user's own words, and the caption being redesigned: its picture goes under the candidates."""
        self._original_request = request or ''
        self._show_request(self.current_concept() or {})
        if self._task is not None and self._task[0] is project and self._task[1] == cue_id:
            return                          # called for every candidate that arrives
        if self._task is not None:
            self._latest_research = None
            self.reference_plate.present(None)
        self._task = (project, cue_id) if project is not None else None
        self.picture.scene, self.picture.present = QPixmap(), QPixmap()
        self._pictures.clear()
        self._show_present(False)
        self._refresh_hint()
        self._ground_ready()
        self._load_scene()

    def _load_scene(self):
        if self._task is None:
            return
        from .candidate_scene import CandidateScene
        if self._scene is None:
            self._scene = CandidateScene(self)
            self._scene.arrived.connect(self._scene_arrived)
        loading = self._scene.load(*self._task)
        known = not self.picture.present.isNull()
        self.present_card.setVisible(loading or known)
        if loading and not known:
            self.present_card.setEnabled(False)
            self.present_card.set_picture(None, tr('正在读取…'))
        self._fit_cards()

    def _scene_arrived(self, name, image):
        if name == 'failed':
            if self.picture.present.isNull():
                self.present_card.hide()
                self._fit_cards()
            return
        setattr(self.picture, name, QPixmap.fromImage(image))
        self._pictures.clear()
        if name == 'present':
            self.present_card.setEnabled(True)
            self.present_card.set_picture(self._present_picture)
        self._ground_ready()
        self._refresh_hint()
        self.picture.update()
        self.candidate_list.viewport().update()

    def _ground_ready(self):
        """Until the project's picture is read (or when it cannot be), the frame the AI was given."""
        if self.picture.scene.isNull():
            from .candidate_scene import ledger_picture
            found = next((path for path in map(ledger_picture, self.concepts) if path), '')
            if found:
                self.picture.scene = QPixmap(found)
                self._pictures.clear()
        mine = not self.picture.scene.isNull()
        self.ground_bar.buttons[MINE].setEnabled(mine)
        if not self._ground_chosen or not mine:
            self.ground_bar.buttons[0 if mine else 1].setChecked(True)
            self._choose_ground(0 if mine else 1, chosen=False)

    def current_concept(self):
        row = self.candidate_list.currentRow()
        return self.concepts[row] if 0 <= row < len(self.concepts) else {}

    def _standing(self, concept):
        """(tone, badge) of a candidate. A change that failed or was stopped leaves the version it started from as
        usable as it was; a change in progress is told apart from a first making."""
        from .design_progress import ACTIVE_STATES, candidate_status
        status = candidate_status(concept, self.task_states.get(concept.get('id')))
        usable = self._next_step(dict(concept, pending=False)) == 'adopt'
        if status in ACTIVE_STATES:
            if concept.get('planning'):
                current = self.task_states.get(concept.get('id')) or {}
                if current.get('stage') in {'research','vision_review','repair'}:
                    return 'busy', tr(words.PRECISION_STEPS[words.PRECISION_PHASES.index(current['stage'])])
                event = current.get('activity') or {}
                fields = event.get('preview') or {}
                if fields.get('text') or fields.get('name'):
                    return 'busy', tr('已有构思')
                return 'busy', tr('正在构思') if concept is self.concepts[0] else tr('等待方向')
            phase = (self.task_states.get(concept['id']) or {}).get('stage')
            if phase in words.PRECISION_PHASES and status != 'queued':
                return 'busy', tr(words.PRECISION_STEPS[words.PRECISION_PHASES.index(phase)])
            return 'busy', tr('正在改') if usable else tr(BADGES[status])
        if usable:
            return 'ready', tr(BADGES['ready'])
        return ('failed' if status == 'failed' else 'idle'), tr(BADGES[status if status != 'ready' else 'render_pending'])

    @staticmethod
    def _next_step(concept):
        from .candidate_attempt import primary_action
        return primary_action(concept)[0]

    def update_concepts(self, concepts, previews):
        from .candidate_attempt import revision
        selected = self.current_concept().get('id')
        scroll = self.candidate_list.horizontalScrollBar().value()
        self.concepts, self.previews = concepts, previews
        for concept in concepts:            # the change the user asked for is in: its words have done their work
            key = concept['id']
            if key in self._sent and revision(concept) != self._sent[key]:
                del self._sent[key]
                self._drafts.pop(key, None)
                self._redo.discard(key)
        self.candidate_list.blockSignals(True)
        self.candidate_list.clear()
        self._cards.clear()
        for concept in concepts:
            item = QListWidgetItem()
            item.setData(Qt.UserRole, concept['id'])
            item.setToolTip(concept['name']+'\n'+str(concept.get('composition', ''))[:160])
            self.candidate_list.addItem(item)
        self.candidate_list.setCurrentRow(next((i for i, c in enumerate(concepts) if c['id'] == selected), 0))
        self.candidate_list.blockSignals(False)
        self._fit_cards()
        self.candidate_list.horizontalScrollBar().setValue(scroll)
        self._ground_ready()
        self._show_selected()

    def _fit_cards(self):
        shown = self.candidate_list.shown = max(1, min(3, len(self.concepts)))
        self.cards_row.setStretch(0, shown)
        self.cards_row.setStretch(2, 3-shown)   # one or two candidates keep the size they have among three
        self.candidate_list.fit_cards()

    def _picked_row(self, _row):
        self._show_present(False)
        self._show_selected()
        self.candidate_list.scrollToItem(self.candidate_list.currentItem())

    # ---------------------------------------------------------------- the candidate on show
    def _source(self, concept):
        """(kind, where its picture comes from): 'frames', 'gif' or 'still'."""
        motion = concept.get('motion_preview') or {}
        if motion.get('status') == 'motion_ready':
            folder = motion.get('transparent_frames')
            if folder and Path(folder).is_dir():
                return 'frames', folder
            context = motion.get('context') or {}
            path = motion.get('gif') if self.picture.close_up or not context.get('gif') else context['gif']
            if path and Path(path).is_file():
                return 'gif', path
        return 'still', concept.get('preview_picture') or self.previews.get(concept.get('id'), '')

    def _show_selected(self):
        concept = self.current_concept()
        if not concept:
            return
        motion = concept.get('motion_preview') or {}
        in_film = bool((motion.get('context') or {}).get('gif'))
        kind, path = self._source(concept)
        key = (concept['id'], kind, path)
        if key != self._preview_key:
            at, running = self._moment(), self.movie is None or self.movie.state() == QMovie.Running
            self._preview_key = key
            self._close_movie()
            self.picture.original = QPixmap()
            self.picture.whole = kind == 'frames' or kind == 'gif' and not self.picture.close_up and in_film
            self.picture.box = caption_box(motion) if kind == 'frames' else None
            if kind == 'still':
                self.picture.original = QPixmap(path)
            else:
                self._open_movie(kind, path, motion, at, running)
        playable = self.movie is not None
        for widget in (self.play_button, self.scrubber, self.speed):
            widget.setEnabled(playable)
        self.view_bar.setVisible(self.picture.box is not None or kind == 'gif' and in_film)
        self._show_design(concept)
        self._show_details(concept)
        self._sync_play_button()
        if not playable:
            self.timecode.setText('')
        self.picture.update()
        self.refresh_task_states()

    def _open_movie(self, kind, path, motion, at, running):
        if kind == 'frames':
            from .candidate_preview_player import CandidatePreviewPlayer
            whole = {name: value for name, value in motion.items() if name != 'context'}
            self.movie = CandidatePreviewPlayer(whole, context=True, parent=self)     # full frames, not the cropped caption
            self._frame_times = [i*1000/motion.get('fps', 24) for i in range(motion['frame_count'])]
        else:
            try:
                self._frame_times = movie_frame_times(path)
            except (OSError, ValueError):
                self._frame_times = []
            self.movie = QMovie(path)
            self.movie.setParent(self)
            self.movie.setCacheMode(QMovie.CacheAll)
            self.movie.finished.connect(self._loop_finished)
        self.movie.frameChanged.connect(self._frame)
        blocked = self.scrubber.blockSignals(True)
        self.scrubber.setMaximum(max(1, self.movie.frameCount()-1))
        self.scrubber.blockSignals(blocked)
        self._speed()
        first, last = self._frame_range()
        frame = max(0, bisect_right(self._frame_times, at)-1) if self._frame_times else 0
        self.movie.jumpToFrame(frame if first <= frame <= last else first)
        if running:
            self._start_playback()
        else:
            self.movie.setPaused(True)

    def _show_design(self, concept):
        rail, design = self.rail, advice.read_design(concept)
        rail.name.set_words(concept['name'])
        rail.set_about(concept.get('composition'), self._work_theme.accent_text)
        rail.swatches.set_colours(design.palette[:4], self._work_theme.panel)
        rail.set_notes([tr(note) for note in advice.picture_notes(concept)] if concept.get('authored_theme') else [])
        build, rest, duration = self._parts()
        moving = self.movie is not None and (build > 0 or rest < duration)
        rail.move_card.setVisible(moving)
        for button, note, seconds in zip(rail.moves, (design.entrance, design.hold, design.leaving), (build, rest-build, duration-rest)):
            button.describe(tr(note) if note else '', f'{seconds/1000:.1f}s')
        if not moving:
            self.part = -1
        self._mark_part()

    def _show_details(self, concept):
        source, design = concept.get('authored_theme') or {}, advice.read_design(concept)
        spec = source.get('motionSpec') or {}
        self._set_detail('设计说明', str(concept.get('composition', '')))
        if spec:
            lines = [f'{tr(name)}：{tr(note) if note else ""}{size}' for name, note, size in (
                ('入场', design.entrance, f'（{spec.get("buildMs", 0):g} ms）'), ('停留', design.hold, ''),
                ('退场', design.leaving, f'（{spec.get("resolveMs", 0):g} ms）'))]
            if spec.get('timingProfile') == 'readable-pixel':
                lines.append('\n'+tr('字幕越短，进出场越快：3 秒以上播完整的；1.8 到 3 秒用 0.32 秒进、0.28 秒出；更短的几乎直接出现。'))
            lines.append('\n'+tr('每一步的数字在「源码与诊断」里。'))
            self._set_detail('动效', '\n'.join(lines))
        else:
            self._set_detail('动效', tr('还没有写好的动作。'))
        self._diagnosis = '\n\n'.join(part if isinstance(part, str) else json.dumps(part, ensure_ascii=False, indent=2) for part in (
            concept.get('technical_errors'), str(concept.get('preview_integrity_error') or ''), source) if part)
        self._failed_task = None

    def _show_diagnosis(self, state):
        """Why the last task failed, in the words of the code, over the source."""
        failed = tuple(str(state[name]) for name in ('stage', 'category', 'error') if state.get(name)) if state.get('error') else ()
        if failed != self._failed_task:
            self._failed_task = failed
            self._set_detail('源码与诊断', '\n'.join((*failed, '', self._diagnosis) if failed else (self._diagnosis,)))

    def _set_detail(self, name, text):
        field = self.details[name]
        if field.toPlainText() == text:
            return
        bar = field.verticalScrollBar()
        position, follow = bar.value(), name == '生成记录' and bar.value() >= bar.maximum()-3
        field.setPlainText(text)
        bar.setValue(bar.maximum() if follow else position)

    def _show_change(self, concept, tone):
        """The change box belongs to a finished design, or to 「换个方向重做」."""
        from .candidate_attempt import revision
        change, key = self.rail.change, concept['id']
        redo = key in self._redo
        shown = bool(concept.get('ledger_path')) and tone != 'busy' and (redo or tone == 'ready' and bool(concept.get('authored_theme')))
        if not shown and change.isAncestorOf(self.focusWidget() or self):
            self.setFocus(Qt.OtherFocusReason)          # or the next button gets the focus ring, as if it had been clicked
        change.setVisible(shown)
        self.rail.seat_bunny()
        if not shown:
            self._shown_change = None
            return
        state = (key, revision(concept), redo, self._work_theme.key)
        if state != self._shown_change:
            self._shown_change = state
            change.show_concept(concept, self._drafts.get(key, ''), redo=redo, theme=self._work_theme)
            QTimer.singleShot(0, self._fit_rail)        # after its new words have their size
        change.set_waiting('别的稿还在做，等它做完再改' if any(self._standing(c)[0] == 'busy' for c in self.concepts) else '')

    def _keep_draft(self):
        key = self.current_concept().get('id')
        if key and self._shown_change and self._shown_change[0] == key:
            self._drafts[key] = self.rail.change.text.toPlainText()

    # ---------------------------------------------------------------- clicks that lead to work
    def _primary(self):
        key = self.current_concept()['id']
        if self._action == 'adopt':
            self.choose(key)
        elif self._action == 'cancel':
            self.show_action_feedback(key, '正在停止')
            self.cancel_requested.emit(key)
        else:
            self._request(self._action)

    def _way(self, mode):
        if mode == 'enlarge':
            self.enlarge()
        elif mode == 'moves':
            self.rail.open_detail('动效')
        elif mode == 'redo':
            self._set_redo(True)
        else:
            self._request(mode)

    def _request(self, mode):
        key = self.current_concept()['id']
        self.show_action_feedback(key, '正在建立任务')
        self.recovery_requested.emit(key, mode)

    def _set_redo(self, on):
        concept = self.current_concept()
        if not concept.get('ledger_path'):
            return
        (self._redo.add if on else self._redo.discard)(concept['id'])
        self.refresh_task_states()
        self.rail.pages.setCurrentIndex(0)
        if on:
            self.rail.change.text.setFocus(Qt.OtherFocusReason)
            QTimer.singleShot(0, lambda: self.rail.scroll.ensureWidgetVisible(self.rail.change))

    def _send(self, text, redo):
        from .candidate_attempt import revision
        concept = self.current_concept()
        self._sent[concept['id']] = revision(concept)
        self.show_action_feedback(concept['id'], '正在建立任务')
        (self.redo_requested if redo else self.refine_requested).emit(concept['id'], text)

    def choose(self, key):
        from .candidate_attempt import revision
        concept = next((c for c in self.concepts if c['id'] == key), {})
        if self._next_step(concept) != 'adopt':
            self.show_action_feedback(key, '当前版本尚未完成源码与预览验证，不能采用')
            return
        self.selected_id, self.selected_revision = key, revision(concept)
        self.accept()

    # ---------------------------------------------------------------- states
    def show_action_feedback(self, key, message, *, busy=False):
        """What the task code has to say about ``key``: shown as one everyday sentence, its own words in the tooltip."""
        message = str(message)
        done = not busy and '恢复完成' in message
        good = done or busy or '建立任务' in message and '未' not in message or '正在停止' in message
        self.feedback[key] = dict(text=words.plain_message(message, busy=busy), raw=message, tone='good' if good else 'bad')
        if done:
            self._good_news.start()
        if busy:                                # at once, also where the last try failed; the next tick brings the details
            from .design_progress import ACTIVE_STATES
            if (self.task_states.get(key) or {}).get('status') not in ACTIVE_STATES:
                self.task_states = {**self.task_states, key: dict(status='running')}
        self.refresh_task_states()

    def _forget_good_news(self):
        self.feedback = {key: said for key, said in self.feedback.items() if said['tone'] != 'good'}
        self.refresh_task_states()

    def set_task_states(self, states):
        self.task_states = states
        self.refresh_task_states()

    def refresh_task_states(self):
        """Everything that follows from the running work; also on a timer, for the clock."""
        from .design_progress import candidate_status
        now, standings = time.monotonic(), {}
        for concept in self.concepts:
            key = concept['id']
            standings[key] = self._standing(concept)
            if standings[key][0] == 'busy':
                self._since.setdefault(key, now)
            else:
                self._since.pop(key, None)
        self._refresh_summary([tone for tone, _badge in standings.values()])
        for row, concept in enumerate(self.concepts):
            self._refresh_card(row, concept, *standings[concept['id']], now)
        concept = self.current_concept()
        if not concept:
            return
        key, rail = concept['id'], self.rail
        tone, badge = standings[key]
        state = self.task_states.get(key) or {}
        self._show_request(concept)
        research = (state.get('reference_research') or (state.get('activity') or {}).get('reference_research')
                    or concept.get('reference_research') or self.task_states.get('reference_research'))
        if concept.get('artwork_brief'):
            self.reference_plate.present(concept.get('reference_research'))
        elif research and isinstance(research,dict) and research.get('thumbnails'):
            self._latest_research = research
            self.reference_plate.present(research)
        else:
            self.reference_plate.present(research if isinstance(research,dict) and 'thumbnails' in research
                                         else getattr(self,'_latest_research',None))
        rail.badge.show_state(tone, badge, self._work_theme)
        effective = dict(concept, pending=False)
        if tone != 'ready' and candidate_status(concept, state) in {'failed', 'cancelled'}:
            effective['technical_status'] = 'failed'
        self._set_primary('cancel' if tone == 'busy' else self._next_step(effective))
        planning = bool(concept.get('planning'))
        for part in (rail.source, rail.more):
            part.setVisible(not planning)
        for part in (self.play_button, self.scrubber, self.speed):
            part.setVisible(not planning)
        from ..app.ui_zoom import logical
        self.timecode.setVisible(not planning and logical(self.width()) >= 900)
        source, ledger = bool(concept.get('authored_theme')), bool(concept.get('ledger_path'))
        rail.ways_card.setVisible(tone in {'failed', 'idle'})
        for way in rail.ways:
            way.setVisible(dict(preview=source, redo=ledger).get(way.mode, True))
            way.mark_best(way.mode == self._action)
        for mode, item in self.menu_items.items():
            item.setEnabled(self.movie is not None or not self.picture.original.isNull() if mode == 'enlarge' else mode == 'moves'
                            or tone != 'busy' and dict(preview=source, redo=ledger).get(mode, True))
        self._show_change(concept, tone)
        self._show_note(concept, tone, badge, state, now)
        self._show_feedback(key, tone, state)
        self._refresh_records(concept, state, now)
        self._show_diagnosis(state)

    def _set_primary(self, action):
        self._action = action
        label, tip = PRIMARY[action]
        if action == 'cancel' and self.current_concept().get('planning'):
            label, tip = '取消生成', '停止这次字幕设计'
        bind_text(self.primary, label)
        bind_text(self.primary, tip, property='toolTip')
        _restyle(self.primary, 'act', 'cancel' if action == 'cancel' else '')

    def _refresh_summary(self, tones):
        ready, busy, total = tones.count('ready'), tones.count('busy'), len(tones)
        if busy and self.current_concept().get('planning'):
            stage = (self.task_states.get(self.current_concept()['id']) or {}).get('stage')
            if stage in {'research','vision_review','repair'}:
                bind_text(self.overview, '{phase} · 精绘 {total} 稿',
                          phase=tr(words.PRECISION_STEPS[words.PRECISION_PHASES.index(stage)]), total=total)
            elif stage == 'direction':
                bind_text(self.overview, '正在构思 · 精绘 {total} 稿', total=total)
            else:
                bind_text(self.overview, '正在构思 · {total} 个方向', total=total)
        elif busy:
            bind_text(self.overview, '{ready} 个能用 · {busy} 个正在做', ready=ready, busy=busy)
        elif ready == total > 1:
            bind_text(self.overview, '{ready} 个都能用了', ready=ready)
        elif ready == total:
            bind_text(self.overview, '可以用了')
        else:
            bind_text(self.overview, '{ready} 个能用 · {left} 个没做完', ready=ready, left=total-ready)
        _restyle(self.dot, 'tone', 'busy' if busy else 'ready' if ready else 'failed')

    def _spent(self, concept, state, now):
        return words.spent_text(words.spent_seconds(state, now) or int(now-self._since.get(concept['id'], now)))

    def _refresh_card(self, row, concept, tone, badge, now):
        item = self.candidate_list.item(row)
        kind, path = self._source(concept)
        veil = ''
        if not path:
            veil = (tr('正在做…')+'\n'+self._spent(concept, self.task_states.get(concept['id']), now) if tone == 'busy'
                    else tr('还没有预览'))
        if concept.get('planning') and tone == 'busy':
            veil = badge
        from .generation_stage import palette
        activity = (self.task_states.get(concept['id']) or {}).get('activity') or {}
        preview = (activity.get('preview') or {}) if tone == 'busy' and not path else {}
        colors = palette(preview.get('colors'))
        name = preview.get('name') or concept['name']
        shown = (name, badge, tone, veil, kind, path, self._work_theme.key, colors)
        if item is None or self._cards.get(row) == shown:
            return
        self._cards[row] = shown
        item.setData(Qt.AccessibleTextRole, f'{row+1} {name} {badge}')
        item.setData(CARD, dict(key=str(row+1), name=name, palette=colors, badge=badge, dot=tone_ink(self._work_theme, tone), veil=veil,
                                picture=(lambda size, ratio, c=concept: self._card_picture(c, size, ratio)) if path else None))

    def _card_picture(self, concept, size, ratio):
        kind, path = self._source(concept)
        key = (concept['id'], path, self.picture.scene.cacheKey(), size.toTuple(), ratio)
        if key not in self._pictures:
            motion = concept.get('motion_preview') or {}
            if kind == 'frames':            # in the middle of its rest, as it looks while it is read
                frame = QPixmap(str(Path(path)/f"{int(motion['frame_count'])//2:04}.png"))
            else:
                frame = QPixmap(concept.get('preview_picture') or self.previews.get(concept['id'], '') or path)
            if len(self._pictures) > 40:
                self._pictures.clear()
            self._pictures[key] = card_picture(self.picture, frame, caption_box(motion) if kind == 'frames' else None, size, ratio)
        return self._pictures[key]

    def _present_picture(self, size, ratio):
        key = ('present', self.picture.present.cacheKey(), size.toTuple(), ratio)
        if key not in self._pictures:
            boxes = (caption_box(concept.get('motion_preview') or {}) for concept in self.concepts)
            box = next((found for found in boxes if found is not None), QRectF(.1, .72, .8, .2))
            self._pictures[key] = card_picture(self.picture, self.picture.present, box, size, ratio)
        return self._pictures[key]

    def _show_note(self, concept, tone, badge, state, now):
        """On the picture: what is being made or why there is nothing; over a running preview only a short line."""
        picture = self.movie is not None or not self.picture.original.isNull()
        spent = self._spent(concept, state, now) if tone == 'busy' else ''
        notice = ''
        self.note.setVisible(not picture and not self.picture.show_present and tone != 'busy')
        self._generating = not picture and tone == 'busy'
        self.picture.generation.setVisible(self._generating and not self.picture.show_present)
        self.ground_bar.setVisible(picture)
        self.rail.steps.setVisible(tone == 'busy')
        if tone == 'busy':
            self._show_generation(concept, state, spent)
        else:
            self.rail.steps.stream.feed(None, '')
            self.rail.steps.stream.toggle.setChecked(False)
        if picture:
            if tone == 'busy':
                notice = (tr('{doing} · {spent}，现在看到的是原来那稿', doing=badge, spent=spent) if concept.get('authored_theme')
                          else f'{badge} · {spent}')
            elif self.movie is None:
                notice = tr('这是一张静态图，动画还没画好')
        elif tone != 'busy':
            reason = words.failure_reason(concept, state) if tone == 'failed' or state else ''
            saved = tr('写好的内容都留着，可以接着做。') if concept.get('authored_theme') else tr('设计说明还留着，可以接着做。')
            self.note.show_note(tr('这一稿没做完') if tone == 'failed' else tr('还没有预览'), reason or saved, saved if reason else '')
        if self.picture.veiled == picture:
            self.picture.veiled = not picture
            self.picture.update()
        if self.notice_text.text() != notice:
            self.notice_text.setText(notice)
        self.notice.setVisible(bool(notice))
        self._refresh_hint()                    # both have their place between the two switches

    def _show_generation(self, concept, state, spent):
        from .generation_stage import activity_label, palette, prose, tags
        step = words.step_of(state)
        steps = self.rail.steps
        phase = state.get('stage')
        precision = phase in words.PRECISION_PHASES
        names = words.step_names(state)
        steps.show_step(step, spent, self._work_theme, names)
        activity = state.get('activity') or {}
        preview = activity.get('preview') or {}
        stream_key = (concept['id'], phase, state.get('repairs')) if precision else concept['id']
        steps.stream.feed(stream_key, activity.get('raw_tail'))
        count = activity.get('output_chars') or 0
        if state.get('status') == 'queued':
            stage = tr('等待开始')
        elif phase == 'repair':
            stage = tr('第 {n} 次返工', n=state.get('repairs') or 1)
        elif precision:
            stage = f'{step+1}/{len(names)}  ·  ' + tr(names[step])
        else:
            stage = tr(('正在构思', '正在制作字幕', '正在检查', '正在绘制预览')[step])
        remote = phase != 'review' if precision else step < 2
        if remote and state.get('status') != 'queued':
            model = ((state.get('vision_model') or activity.get('vision_model')) if phase == 'vision_review'
                     else activity.get('model'))
            stage = '  ·  '.join(filter(None, (stage, activity_label(activity), str(model or '')[:70])))
        if count:
            bind_text(steps.about, '已收到 {count} 字正文', count=count)
        else:
            bind_text(steps.about, '等候正文时，可以先看其他方向。' if remote else '完成后会自动显示预览。')
        if not self._generating:
            return
        title = prose(preview.get('name') or concept['name'])
        text = prose(preview.get('text') or concept.get('composition'))
        summary = prose(activity.get('public_summary'))
        colors = palette(preview.get('colors')) or tuple(advice.read_design(concept).palette[:4])
        keywords = tags(preview.get('keywords') or (), title)
        self.rail.name.set_words(title)
        if tuple(self.rail.swatches.colours) != colors[:4]:
            self.rail.swatches.set_colours(colors[:4], self._work_theme.panel)
        about = summary or text or tr('正在等待设计内容，收到后会显示在画面上。')
        self.rail.set_about(about, self._work_theme.accent_text)
        self._set_detail('设计说明', '\n\n'.join(dict.fromkeys(item for item in (text, summary) if item)))
        if not text and not summary:
            text = tr('等待模型返回第一段设计内容。') if step == 0 else tr('完成后，字幕会出现在这幅画面上。')
        self.picture.generation.present(title, stage, text, summary, keywords, colors, self._work_theme)

    def _show_feedback(self, key, tone, state):
        said = dict(self.feedback.get(key) or dict(text='', raw='', tone=''))
        if state.get('status') in {'failed', 'cancelled'}:
            from ..providers.provider_diagnostics import redact_diagnostics
            detail = str(state.get('error') or state.get('detail') or '').strip()
            said.update(tone='bad', raw=redact_diagnostics(detail))
            if tone == 'ready':  # The previous version is still selectable.
                said['text'] = (tr('停下来了，原来那稿没动。') if state['status'] == 'cancelled' else
                                tr('这次没改成：{reason}原来那稿没动。', reason=words.failure_reason({}, state)))
            if state['status'] == 'failed' and detail:
                said['text'] = '\n'.join(dict.fromkeys(filter(None, (said['text'], said['raw'][:240]))))
        else:
            note = state.get('vision_note') or (state.get('activity') or {}).get('vision_note')
            if not note and tone == 'ready':
                concept = self.current_concept()
                note = concept.get('vision_note') or (concept.get('vision_result') or {}).get('message')
            if note:
                said['text'] = '\n'.join(filter(None,(said['text'], str(note)[:240])))
        label = self.action_feedback
        label.setTextFormat(Qt.PlainText)
        _restyle(label, 'tone', said['tone'])
        if label.text() != said['text']:
            label.setText(said['text'])
        label.setToolTip(said['raw'] if said['raw'] != said['text'] else '')
        label.setVisible(bool(said['text']))

    def _refresh_records(self, concept, state, now):
        from .design_progress import status_text
        activity = dict(state.get('activity') or {})
        if state.get('stage') in words.PRECISION_PHASES:
            activity['production_state'] = tr(words.step_names(state)[words.step_of(state)])
        if state.get('stage') in {'technical_validation', 'rendering', 'ready', 'render_validation', 'render_pending'}:
            activity['production_state'] = state.get('detail') or {
                'technical_validation': '源码检查中', 'rendering': '生成真实预览中', 'ready': '完整预览已就绪',
                'render_validation': '预览检查失败', 'render_pending': '等待重建预览'}[state['stage']]
        if not activity:
            badge = self._standing(concept)[1]
            activity = dict(local_state=state.get('detail') or badge, status=state.get('status', 'idle'), production_state=badge)
            if concept.get('authored_theme'):
                activity.update(body_summary='完整源码已保存', transport_summary='本次为本地预览；没有远端进度记录')
        kept = {name: concept.get(name) for name in ('latest_attempt', 'source_origin', 'ledger_path', 'automatic_completion',
                                                     'source_recovery', 'reference_research') if concept.get(name)}
        if isinstance(kept.get('reference_research'),dict):
            kept['reference_research']={k:v for k,v in kept['reference_research'].items() if k!='thumbnails'}
        for field in ('vision_model','vision_note'):
            if state.get(field) or activity.get(field):
                kept[field] = state.get(field) or activity.get(field)
        verdict={} if state.get('status') in {'failed', 'cancelled'} else concept.get('vision_result') or {}
        reasons=[]
        if verdict:
            kept['视觉审稿']=verdict
            for report in verdict.get('rounds',[]):
                reasons.append(tr('第 {n} 轮',n=report['round'])+' · '+str(report['score'])+' / 100')
                reasons.extend('• '+note for note in report.get('issues',[]))
                reasons.extend('→ '+note for note in report.get('changes',[]))
        self._set_detail('生成记录', '\n\n'.join(filter(None,[status_text(activity, now),
            '\n'.join(reasons), json.dumps(kept, ensure_ascii=False, indent=2)])))

    # ---------------------------------------------------------------- what lies under the caption, and how close
    def _choose_ground(self, index, *, chosen=True):
        self._ground_chosen = self._ground_chosen or chosen
        self.ground_dots.setVisible(index == 1)
        self._set_ground(MINE if index == 0 else self.ground_dots.group.checkedId())

    def _set_ground(self, ground):
        self.picture.ground = ground
        self.picture.update()

    def _choose_view(self, index):
        self.picture.close_up = bool(index)
        self._show_selected()               # an older preview has another picture for it
        self.picture.update()

    def _show_present(self, on, *, held=False):
        on = bool(on) and not self.picture.present.isNull()
        if held:
            self._held = on
        else:
            self._latched = on
        shown = self._held or self._latched
        self.present_card.setChecked(shown)
        if self.picture.show_present != shown:
            self.picture.show_present = self.candidate_list.muted = shown
            self._refresh_hint()
            generating = getattr(self, '_generating', False)
            self.note.setVisible(self.picture.veiled and not shown and not generating)
            self.picture.generation.setVisible(generating and not shown)
            self.picture.update()
            self.candidate_list.viewport().update()

    def _refresh_hint(self):
        self.hint.setVisible(not self.picture.present.isNull() and self.picture.roomy and not self.notice_text.text())
        shown = self.picture.show_present
        for label in self.hint_words[:2]:
            label.setVisible(not shown)
        bind_text(self.hint_words[2], '这是现在的字幕' if shown else '看现在的字幕')

    # ---------------------------------------------------------------- playing
    def _parts(self):
        """(entrance ends, exit begins, everything ends) in ms."""
        concept = self.current_concept()
        duration = float((concept.get('motion_preview') or {}).get('duration_ms') or 6000)
        spec = (concept.get('authored_theme') or {}).get('motionSpec') or {}
        build = min(duration, max(0., float(spec.get('buildMs') or 0)))
        return build, max(build, duration-max(0., float(spec.get('resolveMs') or 0))), duration

    def _frame_range(self):
        last = max(0, self.movie.frameCount()-1)
        if not self._frame_times or self.part < 0:
            return 0, last
        build, rest, _duration = self._parts()
        begin, end = ((0, build), (build, rest), (rest, None))[self.part]
        first = min(last, bisect_left(self._frame_times, begin))
        return first, last if end is None else max(first, min(last, bisect_left(self._frame_times, end)))

    def _moment(self):
        """Where the playhead is, in ms, so the next candidate goes on from there."""
        if self.movie is None or not self._frame_times:
            return 0.
        return self._frame_times[min(max(0, self.movie.currentFrameNumber()), len(self._frame_times)-1)]

    def show_part(self, part):
        """Play only the entrance (0), the rest (1) or the exit (2), again and again; -1 plays everything."""
        self.part = part
        self._mark_part()
        if self.movie:
            self._start_playback(reset=True)

    def _mark_part(self):
        for index, button in enumerate(self.rail.moves):
            button.setChecked(index == self.part)
        build, rest, duration = self._parts()
        self.scrubber.set_parts(build/duration, rest/duration, self.part)
        self._mark_progress()

    def _mark_progress(self):
        if self.part < 0:
            return
        edges = (0., *self._parts())
        begin, end = edges[self.part], edges[self.part+1]
        running = bool(self.movie and self.movie.state() == QMovie.Running)
        self.rail.moves[self.part].set_progress(max(0., min(1., (self._moment()-begin)/max(1., end-begin))), running)

    def _frame(self, frame):
        if not self.movie:
            return
        first, last = self._frame_range()
        if self.movie.state() == QMovie.Running and not first <= frame <= last:
            movie = self.movie
            QTimer.singleShot(0, lambda: self._restart_part(movie))
            return
        self.picture.original = self.movie.currentPixmap()
        self.picture.update()
        blocked = self.scrubber.blockSignals(True)
        self.scrubber.setValue(frame)
        self.scrubber.blockSignals(blocked)
        self.timecode.setText(tr('{at} / {all} 秒', at=f'{self._moment()/1000:.2f}', all=f'{self._parts()[2]/1000:.2f}'))
        self._mark_progress()

    def _restart_part(self, movie):
        if movie is self.movie and movie.state() == QMovie.Running:
            movie.jumpToFrame(self._frame_range()[0])

    def _loop_finished(self):
        if self.isVisible() and self.movie:
            self._start_playback(reset=True)

    def _start_playback(self, reset=False):
        if not self.movie:
            return
        first, last = self._frame_range()
        if reset or not first <= self.movie.currentFrameNumber() <= last:
            self.movie.jumpToFrame(first)
        if self.movie.state() == QMovie.NotRunning:
            self.movie.start()
        else:
            self.movie.setPaused(False)
        self._sync_play_button()

    def _speed(self, *_):
        if self.movie:
            self.movie.setSpeed(50 if self.speed.group.checkedId() else 100)

    def seek_frame(self, frame):
        if self.movie:
            self.movie.setPaused(True)
            first, last = self._frame_range()
            if not first <= frame <= last:
                self.part = -1
                self._mark_part()
            self.movie.jumpToFrame(frame)
            self._sync_play_button()

    def toggle_play(self):
        if not self.movie:
            return
        if self.movie.state() == QMovie.Running:
            self.movie.setPaused(True)
            self._sync_play_button()
        else:
            self._start_playback()

    def _sync_play_button(self):
        from .candidate_controls import playback_icon
        running = bool(self.movie and self.movie.state() == QMovie.Running)
        self.play_button.setIcon(playback_icon(running, self._work_theme.text))
        bind_text(self.play_button, '暂停' if running else '播放', property='accessibleName')
        bind_text(self.play_button, '暂停' if running else '播放', property='toolTip')
        self._mark_progress()

    def _close_movie(self):
        if self.movie:
            self.movie.stop()
            self.movie.deleteLater()
        self.movie, self._frame_times = None, []

    def enlarge(self):
        concept = self.current_concept()
        still = concept.get('preview_picture') or self.previews.get(concept.get('id'), '')
        if (concept.get('motion_preview') or {}).get('status') == 'motion_ready':
            self.play(concept)
        elif still:
            SubjectPreviewDialog(concept, still, self).exec()

    def play(self, concept):
        dialog = MotionPreviewDialog(concept, self)
        dialog.setAttribute(Qt.WA_DeleteOnClose)
        dialog.show()

    # ---------------------------------------------------------------- keys
    def _listen(self, _old, new):
        """Keys go to the focused part first, so the window listens there (and never to the whole application)."""
        from shiboken6 import isValid
        if self._listening is not None and isValid(self._listening):
            self._listening.removeEventFilter(self)
        self._listening = new if new is not None and new is not self and self.isAncestorOf(new) else None
        if self._listening is not None:
            self._listening.installEventFilter(self)
        if self._held and (new is None or new.window() is not self):
            self._show_present(False, held=True)

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease) and self._key(watched, event, kind == QEvent.Type.KeyPress):
            return True
        return super().eventFilter(watched, event)

    def _key(self, watched, event, pressed) -> bool:
        typing = isinstance(watched, QPlainTextEdit) and not watched.isReadOnly()
        if typing or event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier:
            return False
        key = event.key()
        if key == Qt.Key_Space:
            if not event.isAutoRepeat():
                self._show_present(pressed, held=True)
            return True
        if not pressed:
            return False
        if Qt.Key_1 <= key <= Qt.Key_9:
            row = key-Qt.Key_1
            if row < len(self.concepts):
                self._show_present(False)
                self.candidate_list.setCurrentRow(row)
            return True
        if key == Qt.Key_0:
            self._show_present(not self._latched)
            return True
        if key in (Qt.Key_Return, Qt.Key_Enter) and isinstance(watched, QAbstractButton):    # Space is taken
            watched.click()
            return True
        if key == Qt.Key_Escape and (self._latched or self.rail.pages.currentIndex()):
            if self._latched:
                self._show_present(False)
            else:
                self.rail.pages.setCurrentIndex(0)
            return True
        return False

    # ---------------------------------------------------------------- theme, opening, closing
    def refresh_theme_palette(self):
        from ..app import ui_zoom
        from ..design.studio_theme import build_secondary_surface_qss
        from ..design.theme_manager import theme_key
        from ..design.ui_theme import theme_definition
        from .candidate_controls import workbench_qss
        self._work_theme = theme_definition(theme_key())
        ui_zoom.set_sheet(self, build_secondary_surface_qss(self._work_theme)+workbench_qss(self._work_theme))
        if hasattr(self, 'chrome'):
            self._theme_parts()
            self._cards.clear()
            self._show_selected()

    def _theme_parts(self):
        """The parts that paint themselves."""
        theme = self._work_theme
        self.picture.media = theme.media
        for part in (self.scrubber, self.present_card, *self.rail.moves, *self.rail.ways):
            part.theme = theme
            part.update()
        self.candidate_list.theme = theme
        self.candidate_list.viewport().update()

    def showEvent(self, event):
        super().showEvent(event)
        if not self.status_timer.isActive():        # opened again
            self.status_timer.start()
            self._start_playback()
            self.refresh_task_states()
            self._load_scene()              # the caption may have been edited in between

    def done(self, value):
        self.status_timer.stop()
        if self.movie:
            self.movie.stop()
        if self._scene is not None:
            self._scene.stop()
        self._show_present(False)
        self._show_present(False, held=True)
        super().done(value)
