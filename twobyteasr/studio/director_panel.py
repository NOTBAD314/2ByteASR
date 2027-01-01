"""Studio director. The worker only sees a pinned document and a cancellation token."""
from __future__ import annotations

from copy import deepcopy
from html import escape
from queue import Empty, SimpleQueue

from PySide6.QtCore import QRunnable, Qt, QThreadPool, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QApplication, QCheckBox, QDialog, QFrame, QHBoxLayout, QHeaderView,
                               QLabel, QMessageBox, QPushButton, QSizePolicy, QTabWidget, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from ..i18n import tr
from ..projects.project_snapshot import pin_edit
from ..recognition.nextgen_delivery import enabled
from ..recognition.service import CancellationToken, CancelledError
from .director_agent import InvalidPlan, configured_provider, generate_plan
from .director_commands import Refused, apply_selected
from .director_guard import editor_idle, generation
from .director_picture_ui import PicturePanel
from .director_proofread import SpellingRequest, review_spellings
from .director_scan import project_key, scan_project
from .director_voice_ui import VoicePanel


def _clock(ms):
    seconds, millis = divmod(int(ms), 1000)
    minutes, second = divmod(seconds, 60)
    hour, minute = divmod(minutes, 60)
    return (f"{hour}:" if hour else "") + f"{minute:02d}:{second:02d}.{millis:03d}"


def _label(text="", *, role="", wrap=False):
    widget = QLabel(text)
    widget.setTextFormat(Qt.PlainText)
    widget.setWordWrap(wrap)
    if role:
        widget.setObjectName(role)
    return widget


def _button(text, callback, *, primary=False):
    button = QPushButton(text)
    button.setAutoDefault(False)
    button.setProperty("primary", primary)
    button.clicked.connect(callback)
    return button


def _skin():
    from ..app.main_ui_helpers import _active_theme_definition
    t = _active_theme_definition()
    return f"""
        #director {{ background:{t.app_background}; color:{t.text}; }}
        #director QLabel, #director QCheckBox, #director QGroupBox {{ color:{t.text}; background:transparent; }}
        #director QLabel#muted {{ color:{t.text_muted}; }}
        #director QLabel#headline {{ font-size:17px; font-weight:600; }}
        #director QLabel#score {{ color:{t.accent}; font-size:14px; font-weight:600; }}
        #director QLabel#still {{ background:{t.surface_muted}; color:{t.text_muted}; border-radius:6px; }}
        #director QFrame#notes {{ border:1px solid {t.border}; border-radius:9px; background:{t.surface}; }}
        #director QPushButton, #director QComboBox, #director QLineEdit {{
            background:{t.surface}; color:{t.text}; padding:6px 10px; border:1px solid {t.border}; border-radius:6px; }}
        #director QPushButton[primary="true"] {{ background:{t.accent}; color:{"white" if t.on_accent_is_light else "black"}; border-color:{t.accent}; }}
        #director QPushButton:hover {{ border-color:{t.accent}; }}
        #director QPushButton:disabled, #director QComboBox:disabled {{ background:{t.surface_muted}; color:{t.text_muted}; border-color:{t.border}; }}
        #director QTabWidget::pane {{ border:0; }}
        #director QTabBar::tab {{ padding:8px 14px; color:{t.text_muted}; border-bottom:2px solid {t.border}; }}
        #director QTabBar::tab:selected {{ color:{t.text}; border-bottom-color:{t.accent}; font-weight:600; }}
        #director QTreeWidget {{ background:{t.surface}; color:{t.text}; border:1px solid {t.border};
                                border-radius:8px; outline:0; selection-background-color:{t.selected};
                                selection-color:{t.text}; }}
        #director QTreeWidget::item {{ padding:6px 3px; }}
        #director QHeaderView::section {{ border:0; padding:7px 4px; background:{t.panel}; color:{t.text_muted}; }}
        #director QGroupBox {{ border:1px solid {t.border}; border-radius:8px; margin-top:12px; padding:12px 8px 4px; }}
        #director QGroupBox::title {{ subcontrol-origin:margin; left:10px; padding:0 4px; }}
    """


class _Work(QRunnable):
    def __init__(self, out, token, *, materialize=None, revision="", ocr=False, provider=None, book=None):
        super().__init__()
        self.out, self.token = out, token
        self.materialize, self.revision, self.ocr = materialize, revision, ocr
        self.provider, self.book = provider, book

    def run(self):
        def progress(stage, current, total):
            self.out.put(("progress", (stage, current, total)))
        try:
            self.token.raise_if_cancelled()
            scan = None
            if self.materialize is not None:
                scan = scan_project(self.materialize(), revision=self.revision, ocr=self.ocr,
                                    token=self.token, progress=progress)
                self.book = scan.dossier
            if isinstance(self.book, SpellingRequest):
                votes = review_spellings(self.book, self.provider, allow_remote=True,
                                         cancelled=lambda: self.token.is_cancelled)
                self.out.put(("votes", votes))
                return
            plan = generate_plan(self.book, provider=self.provider, allow_remote=self.provider is not None,
                                 cancelled=lambda: self.token.is_cancelled)
            self.out.put(("result", (scan, plan)))
        except (InterruptedError, CancelledError):
            self.out.put(("stopped", None))
        except InvalidPlan:
            self.out.put(("invalid", None))
        except Exception as error:
            self.out.put(("failed", type(error).__name__))


def _details(item):
    if item.kind == "camera":
        return tr("放大至 {scale}% · 停留 {ms} 毫秒，再回到原景别").format(
            scale=round(item.zoom * 100), ms=item.hold_ms)
    if item.kind == "cover":
        return tr("标记封面帧 {time}，保留标题文案").format(time=_clock(item.focus_ms))
    if item.kind == "music":
        return tr("{mood} · 建议重拍 {times}").format(
            mood=item.mood, times=" / ".join(_clock(t) for t in item.beats_ms))
    return tr("加入高光候选，保留原始时间线")


class DirectorDialog(QDialog):
    def __init__(self, page):
        super().__init__(page)
        self.setObjectName("director")
        self.setWindowTitle(tr("多模态导演"))
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setStyleSheet(_skin())
        self.page, self.owner = page, page.project
        self.generation = generation(page)
        self.scan = self.plan = self.token = self.receipt = None
        self.closed = False
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._drain)
        self.resize(1040, 676)
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(12)
        toolbar = QHBoxLayout()
        self.analyze = _button(tr("分析画面和声音"), self._analyze, primary=True)
        self.ocr = QCheckBox(tr("提取画面词"))
        self.ocr.setChecked(True)
        self.ai = _button(tr("用 AI 编导"), self._ask_ai)
        self.cancel = _button(tr("停止"), self._stop)
        self.status = _label(tr("本机分析。仅在确认后发送场记。"), role="muted", wrap=True)
        for control in (self.analyze, self.ocr, self.ai, self.cancel):
            toolbar.addWidget(control)
        toolbar.addSpacing(8)
        toolbar.addWidget(self.status, 1)
        root.addLayout(toolbar)
        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)
        self.tabs.addTab(self._plan_panel(), tr("导演方案"))
        self.picture = PicturePanel(page, self)
        self.voice = VoicePanel(page, self)
        self.tabs.addTab(self.picture, tr("画面校对"))
        self.tabs.addTab(self.voice, tr("声纹与叠话"))
        self.tabs.currentChanged.connect(self._controls)
        self.voice.busyChanged.connect(self._controls)
        self.page.undo_stack.indexChanged.connect(self._controls)
        self.undo = _button(tr("撤销本次应用"), self._undo)
        self.apply = _button(tr("应用已勾选建议"), self._apply, primary=True)
        bar = QHBoxLayout()
        self.summary = _label(tr("先分析当前工程，再勾选想采用的建议。"), role="muted", wrap=True)
        bar.addWidget(self.summary, 1)
        bar.addWidget(self.undo)
        bar.addWidget(self.apply)
        root.addLayout(bar)
        self._controls()
        QApplication.instance().aboutToQuit.connect(self._stop)

    def _plan_panel(self):
        panel = QWidget()
        row = QHBoxLayout(panel)
        row.setContentsMargins(0, 12, 0, 0)
        row.setSpacing(14)
        self.table = QTreeWidget()
        self.table.setRootIsDecorated(False)
        self.table.setAlternatingRowColors(False)
        self.table.setUniformRowHeights(True)
        self.table.setHeaderLabels([tr("类型"), tr("入点"), tr("建议"), tr("情绪分")])
        self.table.header().setStretchLastSection(False)
        for column in (0, 1, 3):
            self.table.header().setSectionResizeMode(column, QHeaderView.ResizeToContents)
        self.table.header().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.itemChanged.connect(self._controls)
        self.table.currentItemChanged.connect(self._preview)
        self.table.itemDoubleClicked.connect(self._locate)
        row.addWidget(self.table, 5)
        box = QFrame()
        box.setObjectName("notes")
        box.setMinimumWidth(288)
        box.setMaximumWidth(400)
        right = QVBoxLayout(box)
        right.setContentsMargins(15, 15, 15, 15)
        right.setSpacing(9)
        self.still = _label(tr("片段预览"), role="still")
        self.still.setAlignment(Qt.AlignCenter)
        self.still.setFixedHeight(151)
        self.still.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.headline = _label(tr("选择一条建议查看依据"), role="headline", wrap=True)
        self.score = _label(role="score", wrap=True)
        self.why = _label(wrap=True)
        self.effect = _label(role="muted", wrap=True)
        self.quote = _label(role="muted", wrap=True)
        self.quote.setMaximumHeight(78)
        self.locate = _button(tr("在工作台定位"), self._locate)
        for item in (self.still, self.headline, self.score, self.why, self.effect, self.quote):
            right.addWidget(item)
        right.addStretch(1)
        right.addWidget(self.locate)
        row.addWidget(box, 3)
        return panel

    def _alive(self):
        return (enabled() and self.page.project is self.owner
                and self.generation == generation(self.page) and editor_idle(self.page))

    def _current(self):
        return self._alive() and self.scan and self.scan.revision == project_key(self.owner)

    def _checked(self):
        for n in range(self.table.topLevelItemCount()):
            row = self.table.topLevelItem(n)
            if row.checkState(0) == Qt.Checked:
                yield row.data(0, Qt.UserRole).id

    def _can_undo(self):
        stack = self.page.undo_stack
        return bool(self.receipt and self._alive() and stack.index() == self.receipt[0] and stack.canUndo()
                    and stack.command(stack.index() - 1) is self.receipt[1])

    def _controls(self, *_):
        if self.closed:
            return
        busy = self.token is not None
        ready = not busy and self._alive()
        plan_tab = self.tabs.currentIndex() == 0
        self.analyze.setEnabled(ready and not self.voice.is_busy())
        self.ocr.setEnabled(not busy)
        picture_tab = self.tabs.currentIndex() == 1
        self.ai.setVisible(plan_tab or picture_tab)
        self.ai.setText(tr("用 AI 核对画面词") if picture_tab else tr("用 AI 编导"))
        available = self.picture.scan if picture_tab else self.scan and self.scan.dossier.scenes
        self.ai.setEnabled(bool(ready and not self.voice.is_busy() and available))
        self.cancel.setVisible(busy)
        self.apply.setVisible(plan_tab)
        self.undo.setVisible(plan_tab)
        self.summary.setVisible(plan_tab)
        count = len(tuple(self._checked()))
        self.apply.setEnabled(bool(ready and count and not self._can_undo()))
        self.undo.setEnabled(not busy and self._can_undo())
        self.locate.setEnabled(ready and self.table.currentItem() is not None)
        if self.plan and not self._can_undo():
            self.summary.setText(tr("已勾选 {count} / {total} · 双击可在时间轴定位").format(
                count=count, total=len(self.plan.items)))

    def _start(self, **options):
        self.token = CancellationToken()
        self.queue = SimpleQueue()
        self._controls()
        self.timer.start(75)
        QThreadPool.globalInstance().start(_Work(self.queue, self.token, **options))

    def _analyze(self):
        if self.token or not self._alive() or self.voice.is_busy():
            return
        try:
            self.revision = project_key(self.owner)
            snapshot = pin_edit(self.owner)
        except (RuntimeError, OSError, ValueError):
            self.status.setText(tr("暂时无法读取工程，请结束当前编辑后重试"))
            return
        self.status.setText(tr("正在读取时间线…"))
        if self.tabs.currentIndex() == 2:
            self.tabs.setCurrentIndex(0)
        self._start(materialize=snapshot, revision=self.revision, ocr=self.ocr.isChecked())

    def _ask_ai(self):
        if self.token or not self._current():
            self.status.setText(tr("工程、锁定状态或素材已变化，请重新分析"))
            return
        if self.tabs.currentIndex() == 1:
            book = self.picture.spelling_review()
            if not book or not book.cue_ids:
                self.status.setText(tr("没有可交给 AI 核对的画面拼写"))
                return
        else:
            book = self.scan.dossier
        from ..providers.provider_registry import GLOBAL_PROVIDER_REGISTRY
        settings = deepcopy(getattr(self.page, "runtime_settings", None) or GLOBAL_PROVIDER_REGISTRY.settings())
        selection = GLOBAL_PROVIDER_REGISTRY.selection(settings, stage="polish")
        if not selection.credential_ready:
            self.status.setText(tr("还没有设置文字 AI 的 API Key"))
            return
        model = selection.model or selection.provider
        if isinstance(book, SpellingRequest):
            question = tr("将 {count} 条字幕原文、候选拼写和同窗画面词发送给 {model} 核对？不发送图片或原声。服务商可能收费。").format(
                count=len(book.cue_ids), model=model)
        else:
            question = tr("把 {count} 段场记发送给 {model}？包含字幕节选、画面词、声音和镜头摘要。不会发送图片、原声或声纹。服务商可能收费。").format(
                count=len(book.scenes), model=model)
        if not self._confirmed(question, book):
            return
        if not self._current() or self.token:
            return
        try:
            provider = configured_provider(settings)
        except Exception:
            self.status.setText(tr("无法连接当前文字 AI，请检查模型设置"))
            return
        self.status.setText(tr("正在核对画面词…") if isinstance(book, SpellingRequest) else tr("正在根据场记编导…"))
        self.revision = book.revision
        self._start(provider=provider, book=book)

    def _confirmed(self, question, book):
        box = QMessageBox(self)
        box.setWindowTitle(tr("用 AI 核对画面词") if isinstance(book, SpellingRequest) else tr("发送场记"))
        box.setTextFormat(Qt.PlainText)
        box.setText(question)
        box.setDetailedText(book.wire())
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        box.setDefaultButton(QMessageBox.No)
        return box.exec() == QMessageBox.Yes

    def _stop(self):
        if self.token:
            self.token.cancel()
        self.voice.cancel()

    def _drain(self):
        while self.token:
            try:
                event, value = self.queue.get_nowait()
            except Empty:
                return
            if event == "progress":
                stage, current, total = value
                if stage == "sound":
                    self.status.setText(tr("正在分析声音和说话节奏…"))
                elif stage == "picture":
                    self.status.setText(tr("正在分析画面 · {percent}%").format(percent=int(100 * current / total)))
                else:
                    self.status.setText(tr("正在筛选场景和封面…"))
                continue
            self.timer.stop()
            cancelled = self.token.is_cancelled
            self.token = None
            if event == "stopped" or cancelled:
                self.status.setText(tr("已停止，原工程未改动"))
            elif not self._alive() or self.revision != project_key(self.owner):
                self.status.setText(tr("工程、锁定状态或素材已变化，请重新分析"))
            elif event == "votes":
                self.picture.show_votes(value)
                self.tabs.setCurrentIndex(1)
                self.status.setText(tr("AI 仅提供参考，未自动勾选或改字"))
            elif event == "result":
                scan, plan = value
                if scan:
                    self.scan = scan
                    self.picture.set_scan(scan)
                else:
                    self.tabs.setCurrentIndex(0)
                self._show_plan(plan)
            elif event == "invalid":
                self.status.setText(tr("AI 回复超出允许范围，已保留原方案"))
            else:
                self.status.setText(tr("分析未完成，工程未改动（{error}）").format(error=value))
            self._controls()

    def _show_plan(self, plan):
        self.plan = plan
        self.receipt = None
        self.table.blockSignals(True)
        self.table.clear()
        names = {"clip": tr("高能切片"), "cover": tr("封面"), "music": tr("配乐"),
                 "camera": tr("运镜")}
        self.table.header().setSectionResizeMode(0, QHeaderView.Fixed)
        self.table.setColumnWidth(0, max(self.table.fontMetrics().horizontalAdvance(t)
                                         for t in names.values()) + 54)
        for item in plan.items:
            row = QTreeWidgetItem([names[item.kind], _clock(item.start_ms), item.title, str(item.score)])
            row.setData(0, Qt.UserRole, item)
            row.setFlags(row.flags() | Qt.ItemIsUserCheckable)
            row.setCheckState(0, Qt.Unchecked)
            row.setToolTip(2, f"<p>{escape(item.reason)}</p>")
            row.setTextAlignment(3, Qt.AlignCenter)
            self.table.addTopLevelItem(row)
        self.table.blockSignals(False)
        if plan.items:
            self.table.setCurrentItem(self.table.topLevelItem(0))
        else:
            self._preview()
        mode = tr("本机") if plan.origin == "local" else "AI"
        detail = tr("{mode} · {scenes} 段场记 · {cuts} 个切点 · {terms} 个画面词").format(
            mode=mode, scenes=len(plan.dossier.scenes), cuts=len(self.scan.context.cuts_ms),
            terms=len(self.scan.glossary.terms))
        notes = []
        if not plan.items:
            notes.append(tr("暂无可用建议"))
        if not self.scan.sound:
            notes.append(tr("未读到声音"))
        if self.scan.context.failed_clips:
            notes.append(tr("部分画面未读取"))
        if self.scan.glossary.status == "unavailable":
            notes.append(tr("画面识字不可用"))
        self.status.setText(" · ".join([detail, *notes]))
        self._controls()

    def _selection(self):
        row = self.table.currentItem()
        return row.data(0, Qt.UserRole) if row else None

    def _preview(self, *_):
        item = self._selection()
        if not item:
            self.still.setText(tr("片段预览"))
            self.headline.setText(tr("暂无可用建议"))
            for label in (self.score, self.why, self.effect, self.quote):
                label.clear()
            return
        scene = next(s for s in self.scan.dossier.scenes if s.id == item.scene_id)
        raw = self.scan.previews.get(scene.covers_ms[0]) if scene.covers_ms else None
        pixmap = QPixmap()
        if raw and pixmap.loadFromData(raw):
            self.still.setPixmap(pixmap.scaled(max(220, self.still.width()), self.still.height(),
                                               Qt.KeepAspectRatio, Qt.SmoothTransformation))
        else:
            self.still.setText(tr("此段没有合适的封面帧"))
        self.headline.setText(item.title)
        self.score.setText(f"{_clock(item.start_ms)}  –  {_clock(item.end_ms)}")
        self.why.setText(item.reason)
        detail = _details(item)
        if item.kind == "cover" and self.scan.dossier.unchecked_eyes:
            detail += "\n" + tr("眼睛状态未确认，请查看预览")
        self.effect.setText(detail)
        self.quote.setText("“" + scene.dialogue[:54] + ("…" if len(scene.dialogue) > 54 else "") + "”")

    def _locate(self, *_):
        item = self._selection()
        if item and self._current():
            self.page._seek(item.focus_ms / 1000., accurate=True)

    def _apply(self):
        if self.token or not self.plan or not self._alive() or self._can_undo():
            return
        stack = self.page.undo_stack
        try:
            receipt = apply_selected(self.owner, stack, self.plan, tuple(self._checked()),
                                     changed=getattr(self.page, "_sequence_changed", None))
        except Refused as error:
            self.status.setText(str(error))
            return
        except (RuntimeError, ValueError, KeyError, PermissionError):
            self.status.setText(tr("工作台未接受本次修改"))
            return
        self.receipt = (receipt.index, stack.command(receipt.index - 1), project_key(self.owner),
                        frozenset(getattr(self.page.timeline, "locked_speakers", ())))
        self.summary.setText(tr("已应用 {count} 条 · 新增 {clips} 个候选、{marks} 个标记，调整 {motion} 个片段").format(
            count=receipt.count, clips=receipt.candidates, marks=receipt.markers, motion=receipt.motion_clips))
        self._controls()

    def _undo(self):
        if (not self._can_undo() or self.receipt[2] != project_key(self.owner)
                or self.receipt[3] != frozenset(getattr(self.page.timeline, "locked_speakers", ()))):
            self.status.setText(tr("工程、锁定状态或素材已变化，请重新分析"))
            return
        self.page.undo_stack.undo()
        if self.page.undo_stack.index() < self.receipt[0]:
            self.receipt = None
            self.status.setText(tr("已撤销导演方案"))
        self._controls()

    def done(self, code):
        self.closed = True
        self.timer.stop()
        self._stop()
        super().done(code)
