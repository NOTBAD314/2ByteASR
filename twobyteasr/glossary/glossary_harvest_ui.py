"""One opt-in review surface; all background work receives value snapshots, not widgets."""
from __future__ import annotations

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFrame, QHBoxLayout, QLabel,
                               QPushButton, QScrollArea, QVBoxLayout, QWidget)

from ..design.studio_theme import apply_secondary_surface_theme, refresh_secondary_surface_theme
from ..design.theme_manager import theme_key
from ..design.ui_theme import theme_definition

from .ai_term_distiller import CATEGORIES, Harvest, distill
from .silent_term_harvester import enqueue


_reader = ThreadPoolExecutor(max_workers=2, thread_name_prefix='term-harvest')


def _catalog():
    import subtitle_core as legacy
    return {row['id']: row['name'] for row in legacy.glossary_catalog()}


def _review(store, project_id, allow_ai, cache):
    endpoint = None
    if allow_ai:
        import subtitle_core as legacy
        from ..providers.llm_config import endpoint_from_settings
        try:
            endpoint = endpoint_from_settings(legacy.RUNTIME_SETTINGS, 'polish')
        except (OSError, ValueError, TypeError, RuntimeError):
            endpoint = None
    result = distill(store.load(strict=True)['candidates'], project_id, endpoint=endpoint, cache=cache)
    return result, _catalog() if result.cards else {}


def accept_selected(store, project_id, selections):
    groups = defaultdict(list)
    available = _catalog()
    for card, destination, category in selections:
        if (destination not in available or (card.binding and destination != card.binding)
                or (card.options and destination not in card.options) or category not in CATEGORIES):
            raise ValueError('请为每个勾选项选择可用词库和类别。')
        groups[destination].append((card, category))
    saved, errors = 0, []
    for destination, entries in groups.items():
        categories = {identity: category for card, category in entries for identity in card.ids}
        definitions = {identity: card.definition for card, _ in entries for identity in card.ids}
        expected = {identity: tokens for card, _ in entries for identity, tokens in card.expected}
        try:
            saved += store.accept(list(categories), destination, categories=categories, definitions=definitions,
                                  project_id=project_id, expected=expected)
            errors.extend(store.errors)
        except (ValueError, OSError) as exc:
            errors.append(str(exc))
    return f'已确认 {saved} 条映射。' + (' 未收下：' + '；'.join(dict.fromkeys(errors)) if errors else '')


def _label(text):
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    return label


class HarvestPanel(QDialog):
    def __init__(self, service):
        super().__init__(service.page)
        self.service = service
        self.setWindowTitle('本片术语收割')
        self.resize(645, 470)
        outer = QVBoxLayout(self)
        self.summary = _label('')
        outer.addWidget(self.summary)
        self.ai = QCheckBox('允许本片后台 AI 提纯（仅发送词对与统计，不发送字幕原句）')
        self.ai.setChecked(service.allow_ai)
        self.ai.toggled.connect(service.set_ai)
        outer.addWidget(self.ai)
        self.scroll = QScrollArea()
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setWidgetResizable(True)
        outer.addWidget(self.scroll, 1)
        self.notice = _label('只有点击收下，才会写入正式词库。')
        outer.addWidget(self.notice)
        actions = QHBoxLayout()
        self.all = QPushButton('全选')
        self.all.clicked.connect(lambda: [check.setChecked(True) for _, check, _, _ in self.rows])
        actions.addWidget(self.all)
        actions.addStretch()
        self.save = QPushButton('收下勾选')
        self.save.setProperty('buttonRole', 'primary')
        self.save.clicked.connect(self.accept_checked)
        actions.addWidget(self.save)
        outer.addLayout(actions)
        self.rows = []

        apply_secondary_surface_theme(self)

    def render(self, result, catalog):
        state = {card.expected:(check.isChecked(), dest.currentData(), category.currentText())
                 for card, check, dest, category in self.rows}
        self.rows = []
        self.summary.setText(result.summary)
        refresh_secondary_surface_theme(self)
        theme = theme_definition(theme_key())
        body = QWidget()
        body.setObjectName('harvestBody')
        body.setStyleSheet(
            f'QWidget#harvestBody {{background:{theme.panel};}} '
            f'QFrame#harvestCard {{background:{theme.surface_elevated}; border:1px solid {theme.border}; border-radius:8px;}} '
            f'QFrame#harvestCard QLabel, QFrame#harvestCard QCheckBox {{color:{theme.text}; background:transparent;}} '
            f'QFrame#harvestCard QComboBox:disabled {{color:{theme.text_secondary};}}')
        stack = QVBoxLayout(body)
        stack.setAlignment(Qt.AlignmentFlag.AlignTop)
        for card in result.cards:
            checked, destination, category = state.get(card.expected, (card.high, card.binding, card.category))
            frame = QFrame()
            frame.setObjectName('harvestCard')
            frame.setFrameShape(QFrame.Shape.StyledPanel)
            box = QVBoxLayout(frame)
            top = QHBoxLayout()
            check = QCheckBox(card.term.replace('&', '&&'))
            check.setChecked(checked)
            font = check.font(); font.setBold(True); check.setFont(font)
            top.addWidget(check, 1)
            top.addWidget(_label(f'{card.hits} 次 · ' + ('高置信' if card.high else '待判断')))
            skip = QPushButton('略过')
            skip.clicked.connect(lambda _checked=False, item=card: self.service.dismiss(item))
            top.addWidget(skip)
            box.addLayout(top)
            box.addWidget(_label('、'.join(card.aliases) + ' → ' + card.term + '　·　' + card.definition))
            if card.contexts:
                context = _label('本片：' + card.contexts[0]); context.setToolTip('\n'.join(card.contexts))
                box.addWidget(context)
            if card.visuals:
                box.addWidget(_label('画面：' + ' / '.join(card.visuals)))
            fields = QHBoxLayout()
            fields.addWidget(_label('分类'))
            kind = QComboBox(); kind.addItems(CATEGORIES); kind.setCurrentText(category)
            fields.addWidget(kind)
            fields.addWidget(_label('写入'))
            dest = QComboBox(); dest.addItem('请选择词库', '')
            for identity in ((card.binding,) if card.binding else (card.options or tuple(catalog))):
                if identity in catalog:
                    dest.addItem(catalog[identity], identity)
            dest.setCurrentIndex(max(0, dest.findData(destination)))
            dest.setEnabled(not card.binding)
            fields.addWidget(dest, 1)
            box.addLayout(fields); stack.addWidget(frame)
            self.rows.append((card, check, dest, kind))
        if not self.rows:
            stack.addWidget(_label('还没有值得收下的专名。继续剪辑即可，普通改写和标点不会出现在这里。'))
        old = self.scroll.takeWidget()
        self.scroll.setWidget(body)
        if old is not None:
            old.deleteLater()
        self.all.setEnabled(bool(self.rows)); self.save.setEnabled(bool(self.rows))

    def accept_checked(self):
        selected = [(card, dest.currentData(), category.currentText()) for card, check, dest, category in self.rows if check.isChecked()]
        if not selected or any(not dest for _, dest, _ in selected):
            self.notice.setText('请勾选专名，并选择要写入的词库。')
            return
        self.service.submit(accept_selected, tuple(selected))


class HarvestService(QObject):
    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.owner = self.badge = self.panel = self.reading = self.writing = None
        self.result, self.catalog, self.cache = Harvest(), {}, {}
        self.epoch, self.allow_ai = 0, False
        self.debounce = QTimer(self, singleShot=True, interval=700)
        self.debounce.timeout.connect(self.refresh)
        self.poll = QTimer(self, interval=90)
        self.poll.timeout.connect(self.consume)
        page.installEventFilter(self)

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.Type.Show, QEvent.Type.LayoutRequest):
            self.sync()
        return False

    def sync(self):
        page = self.page
        bar = getattr(page, '_studio_command_layout', None)
        tasks = getattr(page, 'subtitle_tasks_button', None)
        if self.badge is None and bar is not None and tasks is not None and bar.indexOf(tasks) >= 0:
            self.badge = QPushButton(page)
            self.badge.setObjectName('termHarvestBadge')
            self.badge.setAutoDefault(False)
            self.badge.setProperty('buttonRole', 'secondary')
            self.badge.setCursor(Qt.CursorShape.PointingHandCursor)
            self.badge.setAccessibleName('本片术语收割')
            self.badge.setToolTip('查看本片学到的专名；不会自动修改词库或字幕。')
            self.badge.clicked.connect(self.open_panel)
            bar.insertWidget(bar.indexOf(tasks) + 1, self.badge)
            self.paint_badge()
        project = getattr(page, 'project', None)
        if self.owner is not project:
            if self.panel is not None:
                self.panel.close(); self.panel.deleteLater(); self.panel = None
            self.owner, self.result, self.catalog, self.cache = project, Harvest(), {}, {}
            self.allow_ai = False
            self.dirty()
            self.paint_badge()

    def paint_badge(self):
        if self.badge is not None:
            count = len(self.result.cards)
            self.badge.setText(f'✨ 新学到 {count} 个专名' if count else '本片术语')
            self.badge.setFixedWidth(self.badge.fontMetrics().horizontalAdvance(self.badge.text()) + 32)
            self.badge.setVisible(self.owner is not None)

    def dirty(self):
        self.epoch += 1
        if self.owner is not None:
            self.debounce.start()

    def set_ai(self, enabled):
        self.allow_ai = enabled
        self.dirty()

    def refresh(self):
        self.sync()
        if self.owner is not None and self.reading is None:
            future = _reader.submit(_review, self.page._learning_store, self.owner.project_id, self.allow_ai, self.cache)
            self.reading = self.epoch, future
            self.poll.start()

    def consume(self):
        self.sync()
        if self.writing and self.writing[1].done():
            owner, future = self.writing; self.writing = None
            if self.owner is owner and self.panel is not None:
                try:
                    self.panel.notice.setText(str(future.result()))
                except Exception as exc:
                    self.panel.notice.setText('未能完成：' + str(exc)[:160])
                self.panel.setEnabled(True)
                self.dirty()
        if self.reading and self.reading[1].done():
            epoch, future = self.reading; self.reading = None
            if epoch != self.epoch:
                if not self.debounce.isActive():
                    self.refresh()
            else:
                try:
                    self.result, self.catalog = future.result()
                    self.paint_badge()
                    if self.panel is not None:
                        self.panel.render(self.result, self.catalog)
                except Exception as exc:
                    if self.panel is not None:
                        self.panel.notice.setText('未能读取本片候选：' + str(exc)[:160])
        if not self.reading and not self.writing:
            self.poll.stop()

    def open_panel(self):
        self.sync()
        if self.owner is None:
            return
        if self.panel is None:
            self.panel = HarvestPanel(self)
        self.panel.render(self.result, self.catalog)
        self.panel.show(); self.panel.raise_()
        self.debounce.stop(); self.refresh()

    def submit(self, action, *args):
        if self.owner is None or self.owner is not self.page.project or self.writing:
            return
        self.panel.setEnabled(False)
        store = self.page._learning_store
        self.writing = self.owner, enqueue(store.path, action, store, self.owner.project_id, *args)
        self.poll.start()

    def dismiss(self, card):
        def skip(store, project_id):
            store.ignore(card.ids, project_id=project_id, expected=dict(card.expected))
            return '已从本片略过；未修改正式词库。'
        self.submit(skip)


def install(page):
    if isinstance(page, QWidget):
        page._term_harvest = HarvestService(page)
