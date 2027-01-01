"""Studio entry for issuing, reviewing and committing a team return."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime
import json
from pathlib import Path
from threading import Thread
from uuid import uuid4

from PySide6.QtCore import Qt, Signal, QUrl
from PySide6.QtGui import QFontDatabase, QUndoCommand
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QDialog, QDoubleSpinBox, QFileDialog, QFormLayout,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget, QMessageBox, QPlainTextEdit,
    QProgressBar, QPushButton, QTabWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from ..i18n import tr
from ..projects import team_handoff as team
from ..projects.nle_import import merge_nle, NleLayerRemoval
from ..projects.semantic_merge import Manual, revision_digest
from ..projects.studio_project import SubtitleProject
from ..timeline.caption_locks import CaptionWrites, command_blocked
from .media_dependencies_ui import _snapshot


def _timestamp(ms):
    total, milli = divmod(ms, 1000)
    minutes, seconds = divmod(total, 60)
    hours, minutes = divmod(minutes, 60)
    return f'{hours:02}:{minutes:02}:{seconds:02}.{milli:03}'


def _modified(stamp):
    try:
        return datetime.fromisoformat(stamp.replace('Z', '+00:00')).astimezone().strftime('%Y-%m-%d %H:%M:%S')
    except (ValueError, AttributeError, OverflowError, OSError):
        return ''


def _note(text='', name='hint'):
    label = QLabel()
    label.setTextFormat(Qt.PlainText)
    label.setWordWrap(True)
    label.setObjectName(name)
    label.setText(text)
    label.setTextInteractionFlags(Qt.TextSelectableByMouse)
    return label


def _button(text, slot, name=''):
    button = QPushButton(text)
    button.setAutoDefault(False)
    button.setObjectName(name)
    button.clicked.connect(slot)
    return button


def _line(layout, *items):
    row = QHBoxLayout()
    for item in items:
        if item is None:
            row.addStretch()
        else:
            row.addWidget(item)
    layout.addLayout(row)
    return row


def _show(value):
    if value is None:
        return tr('已删除')
    if isinstance(value, str):
        return value or tr('已清空')
    return json.dumps(value, ensure_ascii=False, indent=2)


def _changed_keys(before, after):
    return {k for k in before.keys() | after.keys() if k not in before or k not in after or before[k] != after[k]}


def _translations(project):
    meta = project.generation_metadata
    return meta.get('translations', {}), meta.get('translation_records', {}).get('records', {})


class HandoffMergeCommand(QUndoCommand):
    """One journal entry. HistoryStack rehearses this on a draft when Rust owns the document."""

    def __init__(self, project, before, after):
        super().__init__(tr('合入同事修改'))
        self.project = project
        fields = ('cues', 'speakers', 'styles', 'style_recipes', 'effects', 'media_pool',
                  'video_tracks', 'audio_tracks', 'av_track_groups', 'edit_sequence', 'render_settings')
        changed = [key for key in fields if getattr(before, key) != getattr(after, key)]
        self.before = {k: getattr(before, k) for k in changed}
        self.after = {k: getattr(after, k) for k in changed}
        self.patches = {}
        for field in ('studio_state', 'generation_metadata'):
            old, new = getattr(before, field), getattr(after, field)
            keys = _changed_keys(old, new)
            if keys:
                self.patches[field] = (keys, {k: old[k] for k in keys if k in old},
                                       {k: new[k] for k in keys if k in new})
        rows = [{c.id: c for c in p.cues} for p in (before, after)]
        originals = _changed_keys(*rows)
        translated = set()
        for left, right in zip(_translations(before), _translations(after)):
            translated.update(_changed_keys(left, right))
        self.writes = CaptionWrites(originals, translated,
                                    {c.speaker_id for c in after.cues if c.id in originals})
        for category in ('video_tracks', 'audio_tracks'):
            new = {t.id: t for t in getattr(after, category)}
            for lane in getattr(before, category):
                if lane.locked and (lane.id not in new or lane.clips != new[lane.id].clips):
                    raise ValueError(tr('轨道已锁定，请先解锁再合并'))

    def caption_writes(self):
        return self.writes

    def _commit(self, forward):
        from .history_drawer_ui import _apply
        from ..projects.document_read import read_fields
        values = deepcopy(self.after if forward else self.before)
        for field, (keys, old, new) in self.patches.items():
            kept = {k: v for k, v in read_fields(self.project, field).items() if k not in keys}
            kept.update(deepcopy(new if forward else old))
            values[field] = kept
        _apply(self.project, values)
        from ..subtitle_rules.subtitle_translation import mark_manual_intent
        for key in self.writes.translations:
            mark_manual_intent(self.project, key)

    def redo(self):
        self._commit(True)

    def undo(self):
        self._commit(False)


def apply_merge(page, plan, choices):
    """Validate the *entire* result before offering one command to Studio."""
    live = page.project
    if live is None:
        raise ValueError(tr('请先打开工程'))
    current = _snapshot(page, live)()
    before = SubtitleProject.from_dict(current)
    after = plan.resolve(choices, current=current)
    command = HandoffMergeCommand(live, before, after)
    if not command.after and not command.patches:
        return False
    if command_blocked(live, command, page):
        raise ValueError(tr('轨道已锁定，请先解锁再合并'))
    page.undo_stack.push(command)
    from ..projects.unified_document import attached
    if attached(live) is not None:
        # The Rust stack rehearsed on its own draft. In-flight results also
        # have to see an edit on the live owner after the commit.
        from ..subtitle_rules.subtitle_translation import mark_manual_intent
        for key in command.writes.translations:
            mark_manual_intent(live, key)
    return True


class OriginalAudio:
    """Short, source-clock preview independent of the edited timeline."""

    def __init__(self, owner):
        from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
        self.player = QMediaPlayer(owner)
        self.output = QAudioOutput(owner)
        self.player.setAudioOutput(self.output)
        self.player.positionChanged.connect(self.position)
        self.player.mediaStatusChanged.connect(self.loaded)
        self.player.errorOccurred.connect(lambda *_: owner.status.setText(self.player.errorString()))
        self.pending = None
        self.end_ms = 0
        self._ready = (QMediaPlayer.LoadedMedia, QMediaPlayer.BufferedMedia)

    def play(self, item):
        self.stop()
        if not item.source_path or not Path(item.source_path).is_file():
            raise ValueError(tr('找不到这句的原声素材'))
        source = QUrl.fromLocalFile(item.source_path)
        self.pending = item.start_ms
        self.end_ms = item.end_ms
        if self.player.source() != source:
            self.player.setSource(source)
        self.loaded(self.player.mediaStatus())

    def loaded(self, state):
        if self.pending is not None and state in self._ready:
            start, self.pending = self.pending, None
            self.player.setPosition(start)
            self.player.play()

    def position(self, value):
        if self.end_ms and value >= self.end_ms:
            self.stop()

    def stop(self):
        self.pending, self.end_ms = None, 0
        self.player.stop()


class _Nodes(QDialog):
    """Pair only for this window. Neither a graph nor a queue can select or persist a node."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle(tr('局域网编码节点'))
        self.resize(550, 375)
        self.clients = list(parent.clients)
        layout = QVBoxLayout(self)
        layout.addWidget(_note(tr('只向下方节点发送已选清洁母版和字幕图层。关闭交接窗口后不保留配对密钥。')))
        self.listing = QListWidget()
        layout.addWidget(self.listing, 1)
        self.address = QLineEdit()
        self.address.setPlaceholderText('https://192.168.1.10:8848')
        self.key = QLineEdit()
        self.key.setPlaceholderText(tr('节点配对密钥'))
        self.key.setEchoMode(QLineEdit.Password)
        _line(layout, self.address, self.key, _button(tr('添加节点'), self._add))
        self.note = _note(tr('只使用可信节点。HTTP 不加密，请优先选择 HTTPS。'))
        layout.addWidget(self.note)
        _line(layout, _button(tr('移除选中节点'), self._remove), None, _button(tr('取消'), self.reject),
              _button(tr('确定'), self.accept, 'primary'))
        self._refresh()

    def _refresh(self):
        self.listing.clear()
        for client in self.clients:
            scheme = 'https' if client.context else 'http'
            self.listing.addItem(f'{scheme}://{client.host}:{client.port}')

    def _add(self):
        from ..system.lan_client import LanClient
        try:
            client = LanClient(self.address.text().strip(), self.key.text().strip(), timeout=8, retries=1)
            if len(self.clients) >= 64 or any((c.host, c.port) == (client.host, client.port) for c in self.clients):
                raise ValueError()
        except (UnicodeError, ValueError):
            self.note.setText(tr('请检查节点地址、配对密钥和重复项'))
            return
        self.clients.append(client)
        self.address.clear()
        self.key.clear()
        self._refresh()

    def _remove(self):
        i = self.listing.currentRow()
        if i >= 0:
            self.clients.pop(i)
            self._refresh()


class HandoffMergeDialog(QDialog):
    finished_work = Signal(object, object)
    progress_text = Signal(str)

    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.project = page.project
        self.path = Path(page.project_path) if getattr(page, 'project_path', None) else None
        self.plan = self.audio = self.delivery = None
        self.choices, self.clean_masters = {}, {}
        self.clients = ()
        self.control = None
        self.fonts = ()
        self.roots = ()
        self.busy = False
        self.setWindowTitle(tr('同事交接与冲突裁决'))
        self.setObjectName('teamHandoff')
        self.resize(1000, 670)
        self.setWindowModality(Qt.WindowModal)
        self._theme()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 16)
        layout.setSpacing(12)
        title = _note(tr('同事交接与冲突裁决'), 'title')
        title.setWordWrap(False)
        _line(layout, title, None, _note(self.path.stem[:55] if self.path else ''))
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)
        self._packing(self._tab(tr('交接包')))
        self._merging(self._tab(tr('合并裁决')))
        self._delivery(self._tab(tr('多版本交付')))
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setFixedHeight(4)
        self.progress.hide()
        layout.addWidget(self.progress)
        self.status = _note()
        self.status.setMaximumHeight(54)
        self.close_button = _button(tr('关闭'), self.reject)
        self.stop_button = _button(tr('停止交付'), self._cancel_delivery)
        self.stop_button.hide()
        row = _line(layout, self.status, self.stop_button, self.close_button)
        row.setStretch(0, 1)
        self.finished_work.connect(self._complete, Qt.QueuedConnection)
        self.progress_text.connect(self.status.setText, Qt.QueuedConnection)
        self.tabs.currentChanged.connect(self._stop)
        self.finished.connect(self._stop)
        if self.path and team._sidecar(self.path).is_file():
            try:
                previous = team.read_handoff(self.path)
                self._tasks(previous)
            except Exception as error:
                self.status.setText(str(error))
        if not self.project:
            self.tabs.setTabEnabled(1, False)
            self.tabs.setTabEnabled(2, False)
            self.status.setText(tr('可接收同事的工程副本'))

    def _theme(self):
        from ..design.theme_manager import theme_key
        from ..design.ui_theme import theme_definition
        t = theme_definition(theme_key())
        self.setStyleSheet(f"""
            QDialog#teamHandoff {{ background: {t.app_background}; }}
            QDialog#teamHandoff QWidget {{ font-family: 'Microsoft YaHei UI'; font-size: 14px; color: {t.text}; }}
            QDialog#teamHandoff QLabel#hint {{ color: {t.text_secondary}; }}
            QDialog#teamHandoff QLabel#title {{ font-size: 20px; font-weight: 700; }}
            QDialog#teamHandoff QLabel#heading {{ font-size: 16px; font-weight: 600; }}
            QTabWidget::pane {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: 10px; }}
            QTabBar::tab {{ color: {t.text_secondary}; padding: 10px 19px; border-bottom: 3px solid transparent; }}
            QTabBar::tab:selected {{ color: {t.text}; border-bottom-color: {t.accent}; font-weight: 600; }}
            QListWidget, QTableWidget, QPlainTextEdit, QLineEdit, QDoubleSpinBox {{
                background: {t.panel}; border: 1px solid {t.border}; padding: 6px;
                border-radius: 7px; selection-background-color: {t.selected}; selection-color: {t.text}; }}
            QDialog#teamHandoff QPlainTextEdit#choiceText {{ font-size: 17px; padding: 10px; }}
            QListWidget::item {{ padding: 10px; margin: 2px; border-radius: 6px; }}
            QListWidget::item:selected {{ background: {t.selected}; color: {t.text}; }}
            QPushButton {{ background: {t.surface_elevated}; padding: 7px 14px; border: 1px solid {t.border};
                border-radius: 7px; min-height: 20px; }}
            QPushButton:hover {{ border-color: {t.accent}; }}
            QPushButton#primary, QPushButton:checked {{ background: {t.accent}; color: {t.text_on_accent};
                font-weight: bold; border-color: {t.accent}; }}
            QPushButton:disabled, QPushButton#primary:disabled {{ color: {t.disabled}; background: {t.panel};
                border-color: {t.border}; }}
            QHeaderView::section {{ background: {t.surface_elevated}; padding: 7px; border: 0; }}
            QProgressBar::chunk {{ background: {t.accent}; }}
        """)

    def _tab(self, title):
        tab = QWidget()
        self.tabs.addTab(tab, title)
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(12)
        return layout

    def _packing(self, layout):
        self.tasks = _note(tr('轻包只带工程、证据和已选附件。双方的原片需内容相同。'))
        layout.addWidget(self.tasks)
        self.member, self.owner = QLineEdit(), QLineEdit()
        self.member.setPlaceholderText(tr('你的名字'))
        self.owner.setPlaceholderText(tr('同事姓名，可留空'))
        self.start, self.end = QDoubleSpinBox(), QDoubleSpinBox()
        for item in (self.start, self.end):
            item.setDecimals(3)
            item.setRange(0, 9999999)
            item.setSuffix(' s')
        self.checklist = QLineEdit()
        self.checklist.setPlaceholderText(tr('用逗号分隔待校对项'))
        self.notes = QPlainTextEdit()
        self.notes.setPlaceholderText(tr('分工说明、已确认的用词或需要听校的地方'))
        self.notes.setMaximumHeight(86)
        form = QFormLayout()
        form.setSpacing(12)
        form.addRow(tr('发件人'), self.member)
        form.addRow(tr('负责人'), self.owner)
        interval = QHBoxLayout()
        interval.addWidget(self.start, 1)
        interval.addWidget(QLabel('–'))
        interval.addWidget(self.end, 1)
        interval.addWidget(_note(tr('起止均为零表示全片')), 2)
        form.addRow(tr('分工区间'), interval)
        form.addRow(tr('待校对'), self.checklist)
        form.addRow(tr('批注'), self.notes)
        layout.addLayout(form)
        self.full = QCheckBox(tr('完整包，包含原片'))
        self.proxies = QCheckBox(tr('附带已有代理'))
        self.font_button = _button(tr('选择可分享的字体…'), self._fonts)
        _line(layout, self.full, self.proxies, None, self.font_button)
        layout.addStretch()
        self.pack_button = _button(tr('打包交接…'), self._pack, 'primary')
        self.pack_button.setEnabled(self.project is not None)
        self.import_button = _button(tr('导入并比较…'), lambda: self._select(True))
        self.import_button.setEnabled(self.project is not None)
        self.roots_button = _button(tr('本机素材目录…'), self._roots)
        self.receive_button = _button(tr('接收为独立副本…'), lambda: self._select(False))
        _line(layout, self.roots_button, self.receive_button, None, self.import_button, self.pack_button)

    def _tasks(self, info):
        lines = [tr('来自 {name}', name=info.member)]
        for job in info.assignments:
            interval = (f'{_timestamp(job.start_ms)} – {_timestamp(job.end_ms)}'
                        if job.start_ms is not None else tr('全片'))
            lines.append('  ·  '.join(s for s in (job.owner, interval, ' / '.join(job.checklist), job.notes) if s))
        body = '\n'.join(lines)
        self.tasks.setText(body[:210])
        self.tasks.setToolTip(body)

    def _fonts(self):
        files, _ = QFileDialog.getOpenFileNames(self, tr('选择可分享的字体…'), '', '*.otf *.ttf *.ttc *.otc')
        if files:
            self.fonts = tuple(files)
            self.font_button.setText(tr('已选 {n} 个字体', n=len(files)))

    def _roots(self):
        folder = QFileDialog.getExistingDirectory(self, tr('本机素材目录…'))
        if folder:
            self.roots = (folder,)
            self.status.setText(folder)

    def _reader(self):
        if self.page.project is not self.project:
            raise ValueError(tr('工程已切换，请重新打开交接窗口'))
        return _snapshot(self.page, self.project) if self.project is not None else lambda: None

    def _pack(self):
        if not self.member.text().strip():
            self.member.setFocus()
            self.status.setText(tr('请填写发件人'))
            return
        try:
            start, end = (round(field.value() * 1000) for field in (self.start, self.end))
            jobs = None
            if self.owner.text().strip() or self.notes.toPlainText() or self.checklist.text() or start or end:
                items = tuple(x.strip() for x in self.checklist.text().replace('，', ',').split(',') if x.strip())
                jobs = [team.Assignment(self.owner.text().strip() or self.member.text().strip(),
                                        start if end or start else None, end or None, items, self.notes.toPlainText())]
            member = self.member.text().strip()
            mode = 'full' if self.full.isChecked() else 'light'
            proxies, fonts, path = self.proxies.isChecked(), self.fonts, self.path
            name, _ = QFileDialog.getSaveFileName(self, tr('打包交接…'),
                                                    (path.stem if path else member) + '.2bytehandoff', '*.2bytehandoff')
            if not name:
                return
            if not name.lower().endswith('.2bytehandoff'):
                name += '.2bytehandoff'
            read = self._reader()
            self._work(tr('正在收集并校验交接包…'),
                       lambda: team.pack_handoff(read(), name, member=member, mode=mode, project_path=path,
                                                 assignments=jobs, fonts=fonts, include_proxies=proxies),
                       lambda result: self.status.setText(tr('已打包并校验 {path}', path=str(result))))
        except Exception as exc:
            self.status.setText(str(exc))

    def _select(self, compare):
        filename, _ = QFileDialog.getOpenFileName(self, tr('选择交接包'), '', '*.2bytehandoff')
        if filename:
            self.receive(Path(filename), compare)

    def receive(self, source, compare=True):
        try:
            read = self._reader()
            path, roots = self.path, self.roots
            target = source.parent / f'{source.stem}-{uuid4().hex[:8]}'
            families = tuple(QFontDatabase.families())
            def unpack():
                current = read()
                info = team.unpack_handoff(source, target, media_roots=roots, current=current,
                                           available_fonts=families)
                return (info, current) if compare else (info, None)
            self._work(tr('正在校验并按内容匹配素材…'), unpack, lambda pair: self._received(*pair, path))
        except Exception as exc:
            self.status.setText(str(exc))

    def _received(self, info, current, path):
        self._tasks(info)
        if current is None:
            page = self.page
            def attach():
                try:
                    team.bind_received_copy(info, page.project_path, page.project.project_id)
                except Exception as exc:
                    QMessageBox.warning(page, tr('无法绑定交接记录'), str(exc))
            self.accept()
            page.open_project(info.project_path, on_ready=attach)
            return
        original = None
        if not path or not team._anchor(path, info.base_revision).is_file():
            name, _ = QFileDialog.getOpenFileName(self, tr('请选择本机原发件包以确认祖先'), '', '*.2bytehandoff')
            if not name:
                self.status.setText(tr('未核对共同祖先，未合入'))
                return
            original = Path(name)

        def compare():
            revision = team.verify_handoff(original).base_revision if original else None
            return team.merge_handoff(current, info, project_path=path, expected_revision=revision)
        self._work(tr('正在比较三方修改…'), compare, lambda plan: self.present(plan, info.member))

    def _nle(self):
        path, _ = QFileDialog.getOpenFileName(self, tr('选择导出时的祖先工程'), '', '*.2byteproj')
        if not path:
            return
        source, _ = QFileDialog.getOpenFileName(self, tr('选择外部回剪文件'), '', '*.otio *.xml *.fcpxml')
        if not source:
            return
        try:
            read = self._reader()
            def review(result):
                if isinstance(result, NleLayerRemoval):
                    if QMessageBox.question(self, tr('外部回剪…'), str(result),
                                            QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
                        self._work(tr('正在比较三方修改…'),
                                   lambda: merge_nle(path, read(), source, allow_layer_removal=True), review)
                    return
                self.present(result, Path(source).name)
            def compare():
                try:
                    return merge_nle(path, read(), source)
                except NleLayerRemoval as error:
                    return error
            self._work(tr('正在比较三方修改…'), compare, review)
        except Exception as exc:
            self.status.setText(str(exc))

    def _merging(self, layout):
        self.summary = _note(tr('选择回传包，核对双方改动'), 'heading')
        self.compare_button = _button(tr('导入并比较…'), lambda: self._select(True))
        _line(layout, self.summary, None, _button(tr('外部回剪…'), self._nle), self.compare_button)
        self.body = QWidget()
        body = QHBoxLayout(self.body)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(18)
        self.listing = QListWidget()
        self.listing.setMinimumWidth(175)
        self.listing.setMaximumWidth(240)
        self.listing.currentRowChanged.connect(self._select_conflict)
        body.addWidget(self.listing, 1)
        self.cards = QWidget()
        right = QVBoxLayout(self.cards)
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(9)
        self.position = _note('', 'heading')
        self.listen = _button(tr('试听原声'), self._listen)
        _line(right, self.position, self.listen).setStretch(0, 1)
        self.base_label = _note()
        right.addWidget(self.base_label)
        self.base_value = QPlainTextEdit()
        self.base_value.setReadOnly(True)
        self.base_value.setMinimumHeight(50)
        self.base_value.setMaximumHeight(70)
        right.addWidget(self.base_value)
        sides = QHBoxLayout()
        sides.setSpacing(14)
        right.addLayout(sides, 1)
        self.values, self.actions, self.dates = {}, {}, {}
        for key, label in (('ours', tr('保留我的')), ('theirs', tr('采用同事的'))):
            column = QVBoxLayout()
            sides.addLayout(column, 1)
            self.dates[key] = _note()
            column.addWidget(self.dates[key])
            value = self.values[key] = QPlainTextEdit()
            value.setObjectName('choiceText')
            value.setReadOnly(True)
            column.addWidget(value, 1)
            button = self.actions[key] = _button(label, lambda _checked=False, k=key: self._choose(k))
            button.setCheckable(True)
            column.addWidget(button)
        self.manual = QPlainTextEdit()
        self.manual.setPlaceholderText(tr('将两边的文字融合成一句'))
        self.manual.setMinimumHeight(50)
        self.manual.setMaximumHeight(74)
        self.manual.textChanged.connect(self._manual_changed)
        self.fuse = _button(tr('手动融合'), lambda: self._choose(Manual(self.manual.toPlainText())))
        self.fuse.setCheckable(True)
        line = _line(right, self.manual, self.fuse)
        line.setStretch(0, 1)
        body.addWidget(self.cards, 3)
        layout.addWidget(self.body, 1)
        self.empty = _note(tr('同一字段有两种改法时，在这里选择。确认合入前不会改变当前工程。'))
        self.empty.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.empty, 1)
        self.body.hide()
        self.counter = _note()
        self.apply_button = _button(tr('确认合入'), self._apply, 'primary')
        self.apply_button.setEnabled(False)
        _line(layout, self.counter, None, self.apply_button)

    def present(self, plan, member):
        self._stop()
        self.plan, self.choices = plan, {}
        self.tabs.setCurrentIndex(1)
        self.listing.clear()
        self.summary.setText(tr('来自 {name}', name=member[:36]))
        self.summary.setToolTip(str(member))
        for i, _ in enumerate(plan.conflicts):
            self.listing.addItem(self._caption(i))
        self.body.setVisible(bool(plan.conflicts))
        self.empty.setVisible(not plan.conflicts)
        self.empty.setText(tr('没有冲突。确认后将一次合入双方的修改。'))
        if plan.conflicts:
            self.listing.setCurrentRow(0)
        self._count()
        self.status.setText(tr('涉及 {cues} 句，译文 {translations} 处，删除 {deleted} 句和 {clips} 个片段。合入后可一步撤销。',
                               cues=len(plan.changed_cues), translations=len(plan.changed_translations),
                               deleted=len(plan.removed_cues), clips=len(plan.removed_clips)))

    def _caption(self, index):
        item = self.plan.conflicts[index]
        kind = {'text': tr('原文'), 'translation': tr('译文'), '@interval': tr('起止时间')}.get(item.field, item.field)
        position = _timestamp(item.start_ms)[3:] if item.start_ms is not None else item.key
        mark = '✓  ' if item.key in self.choices else ''
        return f'{mark}{index + 1}   {kind}\n{position}'

    def _count(self):
        count = len(self.plan.conflicts)
        self.counter.setText(tr('已裁决 {done} / {total}', done=len(self.choices), total=count))
        self.apply_button.setEnabled(len(self.choices) == count)

    def _select_conflict(self, index):
        self._stop()
        if index < 0 or not self.plan:
            return
        item = self.plan.conflicts[index]
        times = (f'{_timestamp(item.start_ms)} – {_timestamp(item.end_ms)}'
                 if item.start_ms is not None and item.end_ms is not None else item.key)
        self.position.setText(times)
        self.position.setToolTip(item.key)
        self.listen.setEnabled(bool(item.source_path and item.start_ms is not None and item.end_ms))
        self.base_label.setText(tr('共同祖先') + '   ·   ' + _modified(item.base_at))
        self.base_value.setPlainText(_show(item.base))
        self.dates['ours'].setText(tr('我的版本') + '   ·   ' + _modified(item.ours_at))
        self.dates['theirs'].setText(tr('同事的版本') + '   ·   ' + _modified(item.theirs_at))
        for key in ('ours', 'theirs'):
            self.values[key].setPlainText(_show(getattr(item, key)))
        choice = self.choices.get(item.key)
        self.manual.setEnabled(item.accepts_text)
        self.fuse.setEnabled(item.accepts_text)
        self.manual.blockSignals(True)
        self.manual.setPlainText(choice.text if isinstance(choice, Manual) else '')
        self.manual.blockSignals(False)
        self._show_choice(choice)

    def _show_choice(self, choice):
        for key, button in self.actions.items():
            button.setChecked(key == choice)
        self.fuse.setChecked(isinstance(choice, Manual))

    def _manual_changed(self):
        i = self.listing.currentRow()
        if i >= 0:
            self.choices.pop(self.plan.conflicts[i].key, None)
            self._show_choice(None)
            self.listing.item(i).setText(self._caption(i))
            self._count()

    def _choose(self, choice):
        i = self.listing.currentRow()
        if i < 0:
            return
        item = self.plan.conflicts[i]
        if isinstance(choice, Manual) and not choice.text.strip():
            if QMessageBox.question(self, tr('手动融合'), tr('确定要将这句清空吗？')) != QMessageBox.Yes:
                self._show_choice(self.choices.get(item.key))
                return
        self.choices[item.key] = choice
        self._show_choice(choice)
        self.listing.item(i).setText(self._caption(i))
        self._count()
        for offset in range(1, len(self.plan.conflicts)):
            index = (i + offset) % len(self.plan.conflicts)
            if self.plan.conflicts[index].key not in self.choices:
                self.listing.setCurrentRow(index)
                break

    def _listen(self):
        try:
            if self.audio is None:
                self.audio = OriginalAudio(self)
            video = getattr(self.page, 'video', None)
            if video:
                video.set_paused(True)
            self.audio.play(self.plan.conflicts[self.listing.currentRow()])
        except Exception as exc:
            self.status.setText(str(exc))

    def _stop(self, *_):
        if self.audio:
            self.audio.stop()

    def _apply(self):
        self._stop()
        try:
            if self.project is not self.page.project:
                raise ValueError(tr('工程已切换，请重新打开交接窗口'))
            changed = apply_merge(self.page, self.plan, self.choices)
            if changed:
                self.accept()
            else:
                self.status.setText(tr('没有需要合入的改动'))
        except Exception as exc:
            self.status.setText(str(exc))

    def _delivery(self, layout):
        self.baseline = self.path.with_name(self.path.name + '.delivery.json') if self.path else None
        self.delivery_label = _note(tr('先记录当前母版，修改后再分析各版本。默认竖版取开头 60 秒。'))
        layout.addWidget(self.delivery_label)
        self.baseline_button = _button(tr('记录母版…'), self._baseline)
        self.scan_button = _button(tr('分析影响'), self._analyze)
        self.nodes_button = _button(tr('局域网节点…'), self._nodes)
        self.resume_button = _button(tr('恢复交付队列…'), self._resume)
        _line(layout, self.baseline_button, _button(tr('载入交付图…'), self._load_graph), None,
              self.nodes_button, self.resume_button, self.scan_button)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels([tr('交付版本'), tr('重排'), tr('保护'), tr('待复核'), tr('重渲染区间')])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setShowGrid(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(36)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.Stretch)
        self.table.setWordWrap(False)
        self.table.cellDoubleClicked.connect(self._detail)
        layout.addWidget(self.table, 1)
        self.bind_button = _button(tr('为选中版本指定清洁母版…'), self._clean)
        self.deliver_button = _button(tr('只交付受影响的版本…'), self._deliver, 'primary')
        self.bind_button.setEnabled(False)
        self.deliver_button.setEnabled(False)
        layout.addWidget(_note(tr('默认输出返修区间。指定已完成剪辑和混音的同画幅清洁母版后，输出该版本的完整 MP4。不会自动重译。')))
        _line(layout, self.bind_button, None, self.deliver_button)

    def _baseline(self):
        name, _ = QFileDialog.getSaveFileName(self, tr('记录母版…'),
                                                str(self.baseline or 'master.delivery.json'), '*.json')
        if not name:
            return
        try:
            from ..projects.delivery_graph import DeliveryGraph
            read = self._reader()
            def create():
                project = SubtitleProject.from_dict(read())
                path = Path(name)
                if path.exists():
                    graph = DeliveryGraph.load(path).rebased(project)
                elif self.baseline and self.baseline.is_file():
                    graph = DeliveryGraph.load(self.baseline).rebased(project)
                else:
                    graph = DeliveryGraph.standard(project)
                return graph.save(path)
            self._work(tr('正在记录母版…'), create, self._set_graph)
        except Exception as exc:
            self.status.setText(str(exc))

    def _set_graph(self, path):
        self.baseline = Path(path)
        self.delivery_label.setText(str(path))
        self.table.setRowCount(0)
        self.clean_masters.clear()
        self.bind_button.setEnabled(False)
        self.deliver_button.setEnabled(False)
        self.delivery = None
        self.status.setText(tr('已选择交付图'))

    def _load_graph(self):
        name, _ = QFileDialog.getOpenFileName(self, tr('载入交付图…'), '', '*.json')
        if name:
            self._set_graph(name)
            self._analyze()

    def _analyze(self):
        if not self.baseline or not self.baseline.is_file():
            self.status.setText(tr('请先记录或载入母版'))
            return
        try:
            from ..projects.delivery_graph import DeliveryGraph
            read = self._reader()
            def inspect():
                graph = DeliveryGraph.load(self.baseline)
                current = SubtitleProject.from_dict(read())
                return graph, graph.analyze_impact(graph.diff(current)), revision_digest(current)
            self._work(tr('正在分析各版本…'), inspect, self._impacts)
        except Exception as exc:
            self.status.setText(str(exc))

    def _impacts(self, result):
        graph, items, _ = self.delivery = result
        self.clean_masters.clear()
        self.delivery_label.setText(str(self.baseline))
        self.table.setRowCount(len(items))
        labels = {'bilibili': tr('B站横版'), 'youtube-en': 'YouTube · EN', 'youtube-ja': 'YouTube · JA',
                  'douyin': tr('抖音竖版'), 'shorts-en': 'Shorts · EN', 'clean': tr('清洁母版')}
        for i, (key, impact) in enumerate(items.items()):
            rows = (impact.reflow_cues, impact.protected, impact.review)
            ranges = ', '.join(f'{_timestamp(a)} – {_timestamp(b)}' for a, b in impact.ranges_ms)
            state = tr('仅复核') if impact.review else tr('跳过')
            values = [labels.get(key, key), *(str(len(r)) for r in rows), ranges or state]
            for j, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setToolTip(', '.join(rows[j-1]) if 1 <= j <= 3 else value)
                item.setData(Qt.UserRole, key)
                self.table.setItem(i, j, item)
        self.bind_button.setEnabled(bool(items))
        self.deliver_button.setEnabled(any(r.ranges_ms for r in items.values()))
        self.status.setText(tr('悬停可查看句子编号和完整区间'))

    def _clean(self):
        index = self.table.currentRow()
        if index < 0:
            self.status.setText(tr('请先选中一个版本'))
            return
        file, _ = QFileDialog.getOpenFileName(self, tr('选择清洁母版'), '', '*.mp4')
        if file:
            item = self.table.item(index, 0)
            self.clean_masters[item.data(Qt.UserRole)] = Path(file)
            item.setText(item.text().removesuffix(' · MP4') + ' · MP4')
            item.setToolTip(file)
            self.status.setText(file)

    def _detail(self, row, _column):
        if not self.delivery:
            return
        key = self.table.item(row, 0).data(Qt.UserRole)
        impact = self.delivery[1][key]
        dialog = QDialog(self)
        dialog.setWindowTitle(self.table.item(row, 0).text())
        dialog.resize(680, 500)
        layout = QVBoxLayout(dialog)
        text = QPlainTextEdit()
        text.setReadOnly(True)
        lines = [tr('重渲染区间'), *[f'{_timestamp(a)} – {_timestamp(b)}' for a, b in impact.ranges_ms]]
        for heading, ids in ((tr('重排'), impact.reflow_cues), (tr('保护'), impact.protected),
                             (tr('已清空'), impact.cleared), (tr('待复核'), impact.review),
                             (tr('阅读速度过快'), impact.slow_reading)):
            if ids:
                lines.extend(('', heading, ', '.join(ids)))
        text.setPlainText('\n'.join(lines))
        layout.addWidget(text)
        _line(layout, None, _button(tr('关闭'), dialog.accept))
        dialog.exec()

    def _nodes(self):
        dialog = _Nodes(self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.clients = tuple(dialog.clients)
            self.nodes_button.setText(tr('已选 {n} 个节点', n=len(self.clients)) if self.clients else tr('局域网节点…'))
        dialog.key.clear()
        dialog.deleteLater()

    def _cancel_delivery(self):
        if self.control:
            self.control.cancel()
            self.stop_button.setEnabled(False)
            self.status.setText(tr('正在停止，已校验的分段会保留…'))

    def _resume(self):
        folder = QFileDialog.getExistingDirectory(self, tr('选择交付队列目录'))
        if folder:
            from ..projects.delivery_graph import DeliveryQueue
            self._start_delivery(lambda: DeliveryQueue.open(folder))

    def _deliver(self):
        if self.clients and not self.clean_masters:
            self.status.setText(tr('要使用节点，请先指定清洁母版'))
            return
        destination = QFileDialog.getExistingDirectory(self, tr('选择交付目录'))
        if not destination:
            return
        try:
            graph, _, digest = self.delivery
            read, masters = self._reader(), dict(self.clean_masters)
            def execute():
                project = SubtitleProject.from_dict(read())
                if revision_digest(project) != digest:
                    raise ValueError(tr('工程已变化，请重新分析'))
                return graph.enqueue(project, destination, clean_masters=masters)
            self._start_delivery(execute)
        except Exception as exc:
            self.status.setText(str(exc))

    def _start_delivery(self, prepare):
        from ..automation.runner import BatchControl
        from ..system.lan_client import LanGopDispatcher
        control = self.control = BatchControl()
        clients = self.clients
        self.stop_button.setEnabled(True)
        self.stop_button.show()

        def progress(row):
            if row.get('event') == 'progress':
                self.progress_text.emit(f"{row['label']}   {row['completed']} / {row['total']}")
            elif row.get('phase') == 'retired':
                self.progress_text.emit(tr('节点中断，保留已完成段并尝试改派'))
            elif row.get('phase') in ('verified', 'recovered'):
                self.progress_text.emit(tr('已校验帧区间 {start} – {stop}', start=row['start'], stop=row['stop']))

        def run():
            queue = prepare()
            if not queue:
                return tr('没有需要交付的区间')
            self.progress_text.emit(str(queue.directory))
            dispatch = (LanGopDispatcher(clients, queue.directory / 'segments', on_event=progress,
                                         cancelled=control.is_set) if clients else None)
            report = queue.run(control=control, emit=progress, dispatch=dispatch)
            return self._report(report, queue.directory)
        self._work(tr('正在交付受影响的版本…'), run, self.status.setText)

    @staticmethod
    def _report(report, folder):
        items = report.get('items', [])
        done = sum(item['state'] == 'done' for item in items)
        error = next((item['error'] for item in items if item.get('error')), '')
        return tr('已交付 {done} / {total}，队列记录位于 {path}', done=done,
                  total=len(items), path=str(folder)) + ('  ' + error if error else '')

    def _work(self, label, action, callback):
        if self.busy:
            return
        self._stop()
        self.busy = True
        self._callback = callback
        self.status.setText(label)
        self.progress.show()
        self.tabs.setEnabled(False)
        self.close_button.setEnabled(False)

        def run():
            try:
                value = action()
            except Exception as exc:
                self.finished_work.emit(None, exc)
            else:
                self.finished_work.emit(value, None)
        Thread(target=run, name='Studio handoff', daemon=True).start()

    def _complete(self, result, error):
        self.busy = False
        self.control = None
        self.stop_button.hide()
        self.progress.hide()
        self.tabs.setEnabled(True)
        self.close_button.setEnabled(True)
        callback, self._callback = self._callback, None
        try:
            if error:
                raise error
            callback(result)
        except Exception as exc:
            self.status.setText(str(exc))
        self.status.setToolTip(self.status.text())

    def reject(self):
        if self.control:
            self._cancel_delivery()
        elif not self.busy:
            super().reject()

    def closeEvent(self, event):
        if self.busy:
            self._cancel_delivery()
            event.ignore()
        else:
            super().closeEvent(event)


def open_handoff(page):
    dialog = HandoffMergeDialog(page)
    dialog.finished.connect(dialog.deleteLater)
    dialog.open()
    return dialog
