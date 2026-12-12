"""Studio「提炼到知识库」: after a task, propose new names / memes, preview the diff, write back (2026-12-09)."""
from __future__ import annotations

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QHBoxLayout, QHeaderView, QLabel, QMessageBox,
                               QPlainTextEdit, QPushButton, QSplitter, QTableWidget, QTableWidgetItem, QVBoxLayout)

from ..glossary import knowledge_base as kb
from ..i18n import tr

KIND_LABEL = {'name': '名称', 'meme': '梗', 'note': '备注'}
VERIFIED_LABEL = {'yes': '已核验', 'no': '核验不符', 'unknown': '未核验'}


from ..app.dialog_workers import DialogWorker


class _ExtractJob(DialogWorker):
    done = Signal(object, str, str)        # proposals, note, error

    def __init__(self, provider, profile, lines, verify_online, parent=None):
        super().__init__(parent)
        self.provider, self.profile, self.lines, self.verify_online = provider, profile, lines, verify_online

    def run(self):
        try:
            proposals, note = kb.extract(self.provider, self.profile, self.lines, verify_online=self.verify_online,
                                         cancel_check=self.isInterruptionRequested)
            self.done.emit(proposals, note, '')
        except Exception as exc:  # noqa: BLE001 - shown to the user
            self.done.emit([], '', str(exc))


def project_lines(project) -> list[str]:
    lines = []
    for cue in getattr(project, 'cues', ()) or ():
        text = str(getattr(cue, 'text', '') or '').strip()
        if text:
            lines.append(text)
    return lines


class KnowledgeExtractionDialog(QDialog):
    def __init__(self, parent=None, *, lines, context=(), provider_factory=None):
        super().__init__(parent)
        self.setObjectName('knowledgeExtractDialog')
        self.setWindowTitle(tr('提炼到知识库'))
        self.resize(1040, 680)
        self.lines = list(lines)
        self.context = list(context)
        self.provider_factory = provider_factory
        self.proposals: list[kb.Proposal] = []
        self._job = None
        layout = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(QLabel(tr('写入：')))
        self.target = QComboBox()
        self.target.setObjectName('knowledgeTarget')
        self.target.currentIndexChanged.connect(self._preview)
        top.addWidget(self.target, 1)
        self.verify = QCheckBox(tr('联网核验写法和含义'))
        self.verify.setToolTip(tr('文字 AI 服务支持联网检索时才会核验；不支持时只按字幕提炼并说明'))
        top.addWidget(self.verify)
        self.run_button = QPushButton(tr('开始提炼'))
        self.run_button.setObjectName('knowledgeRun')
        self.run_button.clicked.connect(self.start)
        top.addWidget(self.run_button)
        layout.addLayout(top)
        self.status = QLabel(tr('从这个工程的 {count} 句字幕里找知识库还没有的名称和梗；写入前可以逐条取舍、看改动。',
                                count=len(self.lines)))
        self.status.setWordWrap(True)
        self.status.setObjectName('knowledgeExtractStatus')
        layout.addWidget(self.status)
        split = QSplitter(Qt.Orientation.Vertical)
        self.table = QTableWidget(0, 6)
        self.table.setObjectName('knowledgeProposals')
        self.table.setHorizontalHeaderLabels([tr('采用'), tr('类型'), tr('写法'), tr('说明'), tr('字幕原句'), tr('核验')])
        header = self.table.horizontalHeader()
        for column, mode in enumerate((QHeaderView.ResizeMode.ResizeToContents, QHeaderView.ResizeMode.ResizeToContents,
                                       QHeaderView.ResizeMode.ResizeToContents, QHeaderView.ResizeMode.Stretch,
                                       QHeaderView.ResizeMode.Stretch, QHeaderView.ResizeMode.ResizeToContents)):
            header.setSectionResizeMode(column, mode)
        self.table.itemChanged.connect(self._item_changed)
        split.addWidget(self.table)
        self.diff_view = QPlainTextEdit()
        self.diff_view.setObjectName('knowledgeDiff')
        self.diff_view.setReadOnly(True)
        self.diff_view.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.diff_view.setPlaceholderText(tr('勾选的条目写入后，这份资料会这样变化'))
        split.addWidget(self.diff_view)
        split.setSizes([380, 220])
        layout.addWidget(split, 1)
        bottom = QHBoxLayout()
        bottom.addStretch(1)
        self.write_button = QPushButton(tr('写入知识库'))
        self.write_button.setObjectName('knowledgeWrite')
        self.write_button.setEnabled(False)
        self.write_button.clicked.connect(self.write)
        bottom.addWidget(self.write_button)
        close = QPushButton(tr('关闭'))
        close.clicked.connect(self.close)
        bottom.addWidget(close)
        layout.addLayout(bottom)
        self._fill_targets()

    # ------------------------------------------------------------ targets
    def _fill_targets(self, select_path: str = ''):
        self.target.blockSignals(True)
        self.target.clear()
        profiles = kb.load_all()
        bound = {str(p.path) for p in kb.bound_profiles(self.context, profiles=profiles)}
        ordered = sorted(profiles, key=lambda p: (str(p.path) not in bound, kb.KIND_ORDER.index(p.kind), p.name))
        for profile in ordered:
            mark = tr('（与本工程匹配）') if str(profile.path) in bound else ''
            self.target.addItem(f'{tr(kb.KINDS[profile.kind])} · {profile.name}{mark}', str(profile.path))
        for kind in ('streamer', 'project'):
            self.target.addItem(tr('新建「{kind}」资料…', kind=tr(kb.KINDS[kind])), f'new:{kind}')
        index = self.target.findData(select_path) if select_path else 0
        self.target.setCurrentIndex(max(0, index))
        self.target.blockSignals(False)

    def _profile(self):
        data = str(self.target.currentData() or '')
        if data.startswith('new:'):
            return None
        try:
            return kb.load(data)
        except OSError:
            return None

    def _ensure_profile(self):
        data = str(self.target.currentData() or '')
        if not data.startswith('new:'):
            return self._profile()
        from PySide6.QtWidgets import QInputDialog
        kind = data.split(':', 1)[1]
        name, ok = QInputDialog.getText(self, tr('新建资料'), tr('「{kind}」的名字：', kind=tr(kb.KINDS[kind])))
        if not ok or not name.strip():
            return None
        profile = kb.create(kind, name.strip())
        self._fill_targets(str(profile.path))
        return profile

    # ------------------------------------------------------------ run
    def start(self):
        if self._job is not None:
            self._job.requestInterruption()
            self.status.setText(tr('正在取消…'))
            return
        profile = self._ensure_profile()
        if profile is None:
            return
        if not self.lines:
            self.status.setText(tr('这个工程还没有字幕。'))
            return
        try:
            provider = self.provider_factory() if self.provider_factory else None
        except Exception as exc:  # noqa: BLE001
            self.status.setText(tr('文字 AI 不可用：') + str(exc))
            return
        if provider is None:
            self.status.setText(tr('还没有设置文字 AI。请先在设置的 AI 服务里选好服务。'))
            return
        self.run_button.setText(tr('取消'))
        self.status.setText(tr('文字 AI 正在读字幕、找新名称和梗…'))
        self._job = _ExtractJob(provider, profile, self.lines, self.verify.isChecked(), self)
        self._job.connect_ui(self._job.done, self._finished)
        self._job.start()

    def _finished(self, proposals, note, error):
        self._job = None
        self.run_button.setText(tr('重新提炼'))
        if error:
            self.status.setText(tr('提炼没有完成：') + error)
            return
        self.set_proposals(proposals)
        message = tr('找到 {count} 条新内容；核验不符的默认不勾。', count=len(proposals)) if proposals else \
            tr('没有找到知识库里还没有的名称或梗。')
        self.status.setText(message + (' ' + tr(note) if note else ''))

    def set_proposals(self, proposals):
        self.proposals = list(proposals)
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.proposals))
        for row, item in enumerate(self.proposals):
            check = QTableWidgetItem()
            check.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            check.setCheckState(Qt.CheckState.Checked if item.accepted else Qt.CheckState.Unchecked)
            self.table.setItem(row, 0, check)
            for column, text in enumerate((tr(KIND_LABEL.get(item.kind, item.kind)), item.term, item.note,
                                           item.evidence, tr(VERIFIED_LABEL.get(item.verified, item.verified))
                                           + (f' · {item.source}' if item.source else '')), 1):
                cell = QTableWidgetItem(text)
                cell.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
                              | (Qt.ItemFlag.ItemIsEditable if column in (2, 3) else Qt.ItemFlag.NoItemFlags))
                cell.setToolTip(text)
                self.table.setItem(row, column, cell)
        self.table.blockSignals(False)
        self._preview()

    def _item_changed(self, cell):
        row = cell.row()
        if 0 <= row < len(self.proposals):
            proposal = self.proposals[row]
            if cell.column() == 0:
                proposal.accepted = cell.checkState() == Qt.CheckState.Checked
            elif cell.column() == 2:
                proposal.term = cell.text().strip() or proposal.term
            elif cell.column() == 3:
                proposal.note = cell.text().strip()
        self._preview()

    def _preview(self):
        profile = self._profile()
        accepted = [p for p in self.proposals if p.accepted]
        if profile is None or not accepted:
            self.diff_view.setPlainText('')
            self.write_button.setEnabled(False)
            return
        current = profile.path.read_text(encoding='utf-8', errors='replace')
        change = kb.diff(current, kb.apply(current, accepted), profile.path.name)
        self.diff_view.setPlainText(change or tr('（这些条目资料里已经有了）'))
        self.write_button.setEnabled(bool(change))
        self.write_button.setText(tr('写入「{name}」（{count}）', name=profile.name, count=len(accepted)))

    def write(self):
        profile = self._profile()
        if profile is None:
            return
        accepted = [p for p in self.proposals if p.accepted]
        profile, change = kb.write_back(profile, accepted)
        lines = sum(1 for line in change.splitlines() if line.startswith('+') and not line.startswith('+++'))
        self.status.setText(tr('已写入「{name}」：新增 {count} 行。下次 AI 校对和翻译会带上。', name=profile.name, count=lines))
        self._preview()

    def closeEvent(self, event):
        if self._job is not None:
            self._job.retire()
        super().closeEvent(event)


def open_knowledge_extraction(page) -> KnowledgeExtractionDialog | None:
    from ..design.studio_theme import studio_message_box
    project = getattr(page, 'project', None)
    lines = project_lines(project)
    if not lines:
        studio_message_box(page, QMessageBox.Icon.Information, tr('提炼到知识库'), tr('这个工程还没有字幕。'))
        return None
    media = str(getattr(getattr(project, 'media', None), 'path', '') or '')
    from pathlib import Path
    context = kb.context_strings(extra=[Path(media).stem, Path(media).parent.name] if media else [])

    def provider():
        from ..caption_design.studio_ai import GLOBAL_PROVIDER_REGISTRY
        from ..providers.ai_providers import provider_for_stage
        from ..providers.llm_config import text_ai_key_missing
        settings = GLOBAL_PROVIDER_REGISTRY.settings()
        if text_ai_key_missing(settings, 'polish'):
            raise RuntimeError(tr('还没有设置文字 AI 的 API Key'))
        return provider_for_stage(settings, 'polish')
    dialog = KnowledgeExtractionDialog(page, lines=lines, context=context, provider_factory=provider)
    dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
    dialog.show()
    return dialog
