"""The multi-rule workflow opened from Studio's existing Find/Replace panel."""
from __future__ import annotations

import re
from functools import partial
from time import monotonic

from PySide6.QtCore import QSignalBlocker, Qt, QTimer
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QSizePolicy,
                               QSplitter, QTableView, QTextBrowser, QVBoxLayout, QWidget)

from ..design.studio_theme import build_secondary_surface_qss
from ..design.theme_manager import theme_definition, theme_key
from ..i18n import tr
from .batch_edit_commit import adopt
from .batch_edit_models import ComparisonModel, RuleModel
from .batch_edit_preview import Preview
from .batch_edit_rules import KINDS, MAX_RULES, MODES, Rule, RuleError, parse_lines
from .batch_edit_source import Manuscript, Scope, selection, STATES, STALE
from .batch_edit_store import Scheme, SchemeStore

HELP = {
    'name': '英文名忽略大小写并匹配完整名称。例「ark」不会改到「market」。',
    'literal': '区分大小写。留空替换栏可删词，整句清空会被拦下。',
    'regex': r'例  (\d+)帧 → \1 fps。支持分组替换，超时停止整批。',
    'repeat': '只保留连续出现的第一个语气词，例「嗯，嗯嗯」改成「嗯」。',
    'digits': '例  ０１２，３４５．６％ → 012,345.6%',
    'quantity': '沿用中文数量规则，例「六十帧」改为「60帧」。保留词库专名与固定说法。',
    'units': '例  １２ 公斤 → 12 kg，300毫秒 → 300 ms，120FPS → 120 fps。',
    'format': '例  16 ： 09 → 16:09，1920 x 1080 → 1920×1080。',
    'lines': '去掉每行首尾空格、空白行，保留非空行之间的换行。',
    'space': '连续空格、全角空格和制表符合成一个半角空格。',
    'half': '全角英数、ASCII 符号和全角空格转成半角。',
    'full': '半角英数、ASCII 符号和空格转成全角。',
    'zh': '英文逗号、句号、问叹号等改为中文标点，保留缩写和网址。',
    'en': '中文逗号、句号、问叹号等改为英文标点。',
}


def _button(title, slot):
    button = QPushButton(tr(title))
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setAutoDefault(False)
    button.clicked.connect(lambda _checked=False: slot())
    return button


def _combo(name, choices):
    box = QComboBox()
    box.setAccessibleName(tr(name))
    box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    box.setMinimumContentsLength(3)
    box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    for value, text in choices.items():
        box.addItem(tr(text), value)
    return box


def _label(text, role='hint'):
    label = QLabel(tr(text))
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setObjectName(role)
    return label


def _line(*widgets):
    layout = QHBoxLayout()
    layout.setSpacing(6)
    for widget in widgets:
        if widget is None:
            layout.addStretch()
        else:
            layout.addWidget(widget)
    return layout


def _table(model, fixed):
    table = QTableView()
    table.setModel(model)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.setWordWrap(False)
    table.setShowGrid(False)
    table.setAlternatingRowColors(True)
    table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
    table.verticalHeader().hide()
    table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
    table.verticalHeader().setDefaultSectionSize(max(34, table.fontMetrics().height() + 13))
    header = table.horizontalHeader()
    header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    header.setMinimumSectionSize(58)
    for col, width in fixed.items():
        header.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
        table.setColumnWidth(col, width)
    return table


def _ms(text, default):
    text = text.strip().replace('：', ':').replace(',', '.')
    if not text:
        return default
    if not re.fullmatch(r'(?:[0-9]{1,5}:){0,2}[0-9]{1,8}(?:\.[0-9]{1,3})?', text):
        raise ValueError(tr('时间可用秒数或 01:23:45.678。'))
    whole, _, fraction = text.partition('.')
    parts = list(map(int, whole.split(':')))
    if any(v >= 60 for v in parts[1:]):
        raise ValueError(tr('时间中的分、秒必须小于 60。'))
    seconds = 0
    for part in parts:
        seconds = seconds * 60 + part
    return 1000 * seconds + int(fraction.ljust(3, '0'))


class BatchEditDialog(QDialog):
    def __init__(self, page, *, store=None):
        super().__init__(page)
        self.page = page
        self.project = page.session.project
        self.store = store or SchemeStore()
        self.schemes = {}
        self.run = self.cache = None
        self._held = set()
        self._inherited = {}
        self.applied = 0
        self._saving = False
        self._editing = None
        self.theme = theme_definition(theme_key())
        self.setWindowTitle(tr('多规则整理字幕'))
        self.setObjectName('batchEdit')
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self._theme()
        self.timer = QTimer(self)
        self.timer.setInterval(4)
        self.timer.timeout.connect(self._advance)
        self.watch = QTimer(self)
        self.watch.setInterval(190)
        self.watch.timeout.connect(self._watch)
        self.watch.start()
        self.rules = RuleModel(self)
        self.comparison = ComparisonModel(self)
        self.comparison.checked.connect(self._status)
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 16)
        root.setSpacing(10)
        self._plans(root)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(10)
        splitter.addWidget(self._editor())
        splitter.addWidget(self._results())
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([370, 718])
        root.addWidget(splitter, 1)
        self._footer(root)
        self.rules.edited.connect(self._rules_changed)
        self.mode.currentIndexChanged.connect(self._mode_changed)
        self._mode_changed()
        self._kind_changed()
        self._buttons()
        self._fill_scope(Manuscript(page, filters_only=True))
        self._note(tr('添加规则或粘贴两列文字。预览只读取文稿，确认后才会修改。'))
        self._refresh_schemes()
        screen = page.screen().availableGeometry()
        self.resize(min(1140, screen.width() - 50), min(752, screen.height() - 100))

    def _theme(self):
        t = self.theme
        self.setStyleSheet(build_secondary_surface_qss(t) + f"""
            QDialog#batchEdit {{ background: {t.app_background}; color: {t.text}; }}
            QFrame#batchPane {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: 12px; }}
            QDialog#batchEdit QLabel {{ color: {t.text}; background: transparent; }}
            QDialog#batchEdit QLabel#hint {{ color: {t.text_secondary}; }}
            QDialog#batchEdit QLabel#heading {{ font-size: 16px; font-weight: 700; }}
            QDialog#batchEdit QPushButton {{ min-width: 0; min-height: 26px; padding: 2px 10px; }}
            QDialog#batchEdit QLineEdit, QDialog#batchEdit QComboBox {{
                min-width: 0px; min-height: 26px; padding-top: 2px; padding-bottom: 2px; }}
            QDialog#batchEdit QTableView {{ background: {t.surface}; alternate-background-color: {t.panel};
                border: 1px solid {t.border}; color: {t.text}; selection-background-color: {t.selected};
                selection-color: {t.text}; border-radius: 7px; }}
            QDialog#batchEdit QTableView::item {{ padding: 2px 4px; }}
            QDialog#batchEdit QHeaderView::section {{ background: {t.panel}; color: {t.text_secondary};
                border: none; border-bottom: 1px solid {t.border}; padding: 6px 3px; }}
            QDialog#batchEdit QTextBrowser {{ border: none; border-radius: 8px;
                color: {t.text}; background: {t.input_surface}; padding: 5px; }}
            QDialog#batchEdit QProgressBar {{ background: {t.border}; border: 0; border-radius: 2px; }}
            QDialog#batchEdit QProgressBar::chunk {{ background: {t.accent}; border-radius: 2px; }}
            QDialog#batchEdit QPushButton#commitBatch {{ background: {t.accent}; color: {t.text_on_accent};
                font-weight: bold; padding: 4px 16px; border: none; }}
            QDialog#batchEdit QPushButton#commitBatch:disabled {{ background: {t.panel}; color: {t.text_muted}; }}
            QDialog#batchEdit QPushButton#commitBatch:hover:enabled {{ background: {t.accent_hover}; }}
        """)

    def _plans(self, root):
        self.plans = _combo('已有方案', {None: '新方案'})
        self.plans.activated.connect(self._load)
        self.name = QLineEdit()
        self.name.setMaxLength(80)
        self.name.setPlaceholderText(tr('方案名称'))
        self.name.setAccessibleName(tr('方案名称'))
        self.save_button = _button('保存', self._save)
        self.copy_button = _button('复制', self._copy)
        self.delete_button = _button('删除方案', self._delete)
        root.addLayout(_line(_label('处理方案', 'heading'), self.plans, self.name, self.save_button,
                             self.copy_button, _button('新建', self._new), None, self.delete_button))
        self.plans.setMinimumWidth(138)
        self.name.setMinimumWidth(145)

    def _pane(self):
        pane = QFrame()
        pane.setObjectName('batchPane')
        layout = QVBoxLayout(pane)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)
        return pane, layout

    def _editor(self):
        pane, layout = self._pane()
        self.mode = _combo('规则语义', MODES)
        layout.addLayout(_line(_label('规则', 'heading'), self.mode))
        self.example = _label('')
        self.example.setWordWrap(True)
        layout.addWidget(self.example)
        self.rule_table = _table(self.rules, {0: 87, 1: 98})
        self.rule_table.setAccessibleName(tr('有序规则，勾选启用，双击编辑'))
        self.rule_table.doubleClicked.connect(self._edit)
        self.rule_table.selectionModel().currentRowChanged.connect(self._buttons)
        layout.addWidget(self.rule_table, 1)
        self.up = _button('上移', partial(self._move, -1))
        self.down = _button('下移', partial(self._move, 1))
        self.remove = _button('移除', self._remove)
        self.solo = _button('单条预览', self._solo)
        layout.addLayout(_line(self.up, self.down, self.remove, None, self.solo))
        self.kind = _combo('规则类型', KINDS)
        self.kind.currentIndexChanged.connect(self._kind_changed)
        self.paste = _button('粘贴多条…', self._paste)
        self.add = _button('添加规则', self._add)
        self.cancel_edit = _button('放弃编辑', self._reset_input)
        self.cancel_edit.hide()
        layout.addLayout(_line(self.kind, self.paste, self.cancel_edit, self.add))
        self.find = QLineEdit()
        self.find.setPlaceholderText(tr('查找文字'))
        self.find.setAccessibleName(tr('查找文字或语气词'))
        self.replace = QLineEdit()
        self.replace.setPlaceholderText(tr('替换为'))
        self.replace.setAccessibleName(tr('替换为'))
        self.find.textChanged.connect(self._draft_changed)
        self.replace.textChanged.connect(self._draft_changed)
        self.find.returnPressed.connect(self._find_return)
        self.replace.returnPressed.connect(self._add)
        layout.addLayout(_line(self.find, self.replace))
        self.hint = _label('')
        self.hint.setWordWrap(True)
        self.hint.setMinimumHeight(38)
        layout.addWidget(self.hint)
        pane.setMinimumWidth(332)
        return pane

    def _results(self):
        pane, layout = self._pane()
        self.layer = _combo('文字层', {'original': '原文', 'translation': '译文', 'both': '原文和译文'})
        self.track = _combo('字幕轨道', {None: '全部字幕轨'})
        self.language = _combo('语言', {None: '全部语言'})
        self.speaker = _combo('说话人', {None: '全部说话人'})
        self.state = _combo('文字状态', {None: '全部状态', **STATES})
        self.keep_scope = QCheckBox()
        self.keep_scope.hide()
        self.keep_scope.toggled.connect(self._invalidate)
        layout.addWidget(self.keep_scope)
        self.only_selection = QCheckBox(tr('仅选区'))
        self.only_selection.toggled.connect(self._invalidate)
        self.start, self.end = QLineEdit(), QLineEdit()
        for value, hint in [(self.start, '起点'), (self.end, '终点')]:
            value.setPlaceholderText(tr(hint))
            value.setAccessibleName(tr(hint))
            value.setToolTip(tr('输入秒数或 01:23:45.678。留空不限制，含与时间段有交集的字幕。'))
            value.textChanged.connect(self._invalidate)
        grid = QGridLayout()
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(6)
        for i, box in enumerate((self.layer, self.track, self.language, self.speaker, self.state)):
            box.currentIndexChanged.connect(self._invalidate)
            grid.addWidget(box, 0, i)
            grid.setColumnStretch(i, 1)
        grid.addWidget(self.only_selection, 1, 0)
        grid.addWidget(self.start, 1, 1)
        grid.addWidget(self.end, 1, 2)
        grid.addWidget(_label('秒或时分秒 · 留空不限'), 1, 3, 1, 2)
        layout.addLayout(grid)
        self.display = _combo('筛选预览', {'all': '全部结果', 'change': '可采用', 'conflict': '冲突和连锁', 'skip': '已跳过'})
        self.display.currentIndexChanged.connect(self._show_group)
        self.display.setMinimumWidth(115)
        self.check_all = _button('勾选所示', partial(self.comparison.choose_visible, True))
        self.uncheck_all = _button('排除所示', partial(self.comparison.choose_visible, False))
        layout.addLayout(_line(_label('逐句比对', 'heading'), self.display, None, self.check_all, self.uncheck_all))
        self.table = _table(self.comparison, {0: 119, 3: 148})
        self.table.setAccessibleName(tr('逐句比对，取消勾选即可排除'))
        self.table.selectionModel().currentRowChanged.connect(self._detail)
        layout.addWidget(self.table, 1)
        self.detail = QTextBrowser()
        self.detail.setOpenLinks(False)
        self.detail.setMaximumHeight(112)
        self.detail.setMinimumHeight(73)
        self.detail.setPlaceholderText(tr('点选一行查看完整差异。人工校对、手动译文、留空和锁定内容不会写入。'))
        layout.addWidget(self.detail)
        pane.setMinimumWidth(463)
        return pane

    def _footer(self, root):
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(4)
        self.progress.setStyleSheet('QProgressBar { min-height: 4px; max-height: 4px; padding: 0; }')
        self.progress.setValue(0)
        root.addWidget(self.progress)
        self.notice = _label('')
        self.notice.setWordWrap(True)
        self.notice.setMinimumHeight(21)
        root.addWidget(self.notice)
        self.test_button = _button('试套 20 条', partial(self.preview, sample=20))
        self.preview_button = _button('预览已启用规则', self.preview)
        self.stop_button = _button('取消计算', self._cancel)
        self.stop_button.setEnabled(False)
        self.check_all.setEnabled(False)
        self.uncheck_all.setEnabled(False)
        self.apply_button = _button('采用所选…', self._apply)
        self.apply_button.setObjectName('commitBatch')
        self.apply_button.setEnabled(False)
        root.addLayout(_line(self.test_button, self.preview_button, self.stop_button, None,
                             _button('关闭', self.reject), self.apply_button))

    def _note(self, message, error=False):
        self.notice.setText(message)
        colour = self.theme.danger if error else self.theme.text_secondary
        if self.notice.styleSheet() != f'color: {colour};':
            self.notice.setStyleSheet(f'color: {colour};')

    def _ask(self, title, text, confirm):
        box = QMessageBox(QMessageBox.Icon.Question, tr(title), text, parent=self)
        box.setTextFormat(Qt.TextFormat.PlainText)
        action = box.addButton(tr(confirm), QMessageBox.ButtonRole.AcceptRole)
        cancel = box.addButton(tr('取消'), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        from shiboken6 import isValid
        box.exec()
        if not isValid(box):
            return False
        confirmed = box.clickedButton() == action
        box.deleteLater()
        return confirmed and isValid(self) and self.isVisible()

    def _refresh_schemes(self, selected=None):
        try:
            self.schemes = self.store.read()
        except (ValueError, OSError) as exc:
            self._note(str(exc), True)
            return
        self.plans.clear()
        self.plans.addItem(tr('新方案'), None)
        for key in self.schemes:
            self.plans.addItem(key, key)
        self.plans.setCurrentIndex(max(0, self.plans.findData(selected)) if selected else 0)
        self.delete_button.setEnabled(self.plans.currentData() is not None)

    def _load(self, index):
        key = self.plans.itemData(index)
        if key is None:
            self._new()
            return
        item = self.schemes[key]
        self.name.setText(item.name)
        self.mode.setCurrentIndex(self.mode.findData(item.mode))
        self._reset()
        self._held.clear()
        self._replace_rules(item.rules)
        self.delete_button.setEnabled(True)
        self._note(tr('已载入方案，预览后再采用。'))

    def _new(self):
        self.plans.setCurrentIndex(0)
        self.delete_button.setEnabled(False)
        self.name.clear()
        self.mode.setCurrentIndex(0)
        self._reset()
        self._held.clear()
        self._replace_rules([])
        self.name.setFocus()

    def _draft_changed(self, *_):
        if self.run:
            self._invalidate()

    def _has_draft(self):
        if self._editing is not None or self.find.text() or self.replace.text():
            self._note(tr('请先添加或更新正在输入的规则，或清空输入框。'), True)
            return True
        return False

    def _save(self):
        if self._has_draft():
            return
        name = self.name.text().strip()
        try:
            value = Scheme(name, self.mode.currentData(), tuple(self.rules.rules))
            previous = self.schemes.get(name)
            if previous and value != previous and not self._ask(
                    '更新方案', tr('要覆盖已有方案「{name}」吗？', name=name), '更新方案'):
                return
            self.store.save(value, previous)
            self._refresh_schemes(name)
            self._note(tr('方案已保存在本机。'))
        except (ValueError, OSError) as exc:
            self._error(exc)

    def _copy(self):
        if self._has_draft():
            return
        base = (self.name.text().strip() or tr('新方案'))[:63]
        label = base + tr(' 副本')
        name, n = label, 1
        while name in self.schemes:
            n += 1
            name = f'{label} {n}'
        self.name.setText(name)
        self.plans.setCurrentIndex(0)
        self.delete_button.setEnabled(False)
        self.name.selectAll()
        self.name.setFocus()
        self._note(tr('已复制规则，可改名后保存为新方案。'))

    def _delete(self):
        entry = self.schemes.get(self.plans.currentData())
        if entry and self._ask('删除方案', tr('从本机删除「{name}」？当前规则仍可继续编辑。', name=entry.name),
                               '删除方案'):
            try:
                self.store.delete(entry)
                self._refresh_schemes()
                self._note(tr('已删除本地方案。'))
            except (OSError, ValueError) as exc:
                self._error(exc)

    def _mode_changed(self, *_):
        self.example.setText(tr('A → B、B → C　原文 A B 得到 B C。冲突跳过整句。')
                             if self.mode.currentData() == 'parallel'
                             else tr('A → B、B → C　原文 A B 得到 C C。后面的规则会改前面的结果。'))
        self._invalidate()

    def _kind_changed(self, *_):
        kind = self.kind.currentData()
        if kind not in ('literal', 'name', 'regex', 'repeat'):
            self.find.clear()
        if kind not in ('literal', 'name', 'regex'):
            self.replace.clear()
        self.find.setVisible(kind in ('literal', 'name', 'regex', 'repeat'))
        self.replace.setVisible(kind in ('literal', 'name', 'regex'))
        self.replace.setPlaceholderText(tr('统一名称') if kind == 'name' else tr('替换为'))
        self.find.setPlaceholderText(tr('要合并的语气词') if kind == 'repeat' else tr('查找文字'))
        self.hint.setText(tr(HELP[kind]))

    def _find_return(self):
        if self.kind.currentData() == 'repeat':
            self._add()
        else:
            self.replace.setFocus()

    def _index(self):
        return self.rule_table.currentIndex().row()

    def _buttons(self, *_):
        i = self._index()
        self.up.setEnabled(i > 0)
        self.down.setEnabled(0 <= i < len(self.rules.rules) - 1)
        self.remove.setEnabled(i >= 0)
        self.solo.setEnabled(i >= 0)
        self.copy_button.setEnabled(bool(self.rules.rules))
        self.save_button.setEnabled(bool(self.rules.rules))

    def _edit(self, index):
        if index.column() == 0:
            return
        self._editing = index.row()
        rule = self.rules.rules[self._editing]
        self.kind.setCurrentIndex(self.kind.findData(rule.kind))
        self.find.setText(rule.find)
        self.replace.setText(rule.replace)
        self.add.setText(tr('更新第 {n} 条', n=self._editing + 1))
        self.paste.hide()
        self.cancel_edit.show()
        self.find.setFocus()
        self._invalidate()

    def _reset_input(self):
        self._editing = None
        self.add.setText(tr('添加规则'))
        self.cancel_edit.hide()
        self.paste.show()
        self.find.clear()
        self.replace.clear()

    def _replace_rules(self, rules, index=0):
        if len(rules) > MAX_RULES:
            self._note(tr('每套方案最多 {n} 条规则。', n=MAX_RULES), True)
            return
        self._reset_input()
        self.rules.set_rules(rules)
        if rules:
            self.rule_table.selectRow(min(index, len(rules) - 1))
        self._buttons()

    def _rules_changed(self):
        self._invalidate()
        seen = {}
        for i, rule in enumerate(self.rules.rules, 1):
            if rule.enabled and rule in seen:
                self._note(tr('第 {a}、{b} 条重复。可取消勾选或移除。', a=seen[rule], b=i), True)
                return
            if rule.enabled:
                seen[rule] = i
        self._note(tr('已启用 {n} 条规则。可上下移动，双击编辑。', n=len(seen)))

    def _add(self):
        kind = self.kind.currentData()
        rules = self.rules.rules.copy()
        src = self.find.text() if kind in ('literal', 'name', 'regex', 'repeat') else ''
        dst = self.replace.text() if kind in ('literal', 'name', 'regex') else ''
        if kind in ('literal', 'name', 'regex', 'repeat') and not src:
            self.find.setFocus()
            self._note(tr('请填写查找文字。'), True)
            return
        index = self._editing
        if index is not None:
            rules[index] = Rule(kind, src, dst, rules[index].enabled)
        else:
            index = len(rules)
            rules.append(Rule(kind, src, dst))
        self._replace_rules(rules, index)
        if src:
            self.find.setFocus()

    def _move(self, offset):
        rules, i = self.rules.rules.copy(), self._index()
        if i >= 0 and 0 <= i + offset < len(rules):
            rules.insert(i + offset, rules.pop(i))
            self._replace_rules(rules, i + offset)

    def _remove(self):
        rules, i = self.rules.rules.copy(), self._index()
        if i >= 0:
            del rules[i]
            self._replace_rules(rules, i)

    def _paste(self):
        if self._has_draft():
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(tr('粘贴多条规则'))
        layout = QVBoxLayout(dialog)
        hint = _label('从表格粘贴两列可保留首尾空格。也可每行输入「原名 → 新名」。')
        hint.setWordWrap(True)
        layout.addWidget(hint)
        body = QPlainTextEdit()
        body.setPlaceholderText(tr('艾尔登法环 → 艾尔登法环™\n帧数 -> 帧率'))
        layout.addWidget(body)
        feedback = _label('')
        feedback.setWordWrap(True)
        layout.addWidget(feedback)
        kind = _combo('粘贴规则类型', {k: KINDS[k] for k in ('literal', 'name', 'regex')})
        kind.setCurrentIndex(max(0, kind.findData(self.kind.currentData())))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(tr('加入规则'))
        layout.addLayout(_line(kind, None, buttons))

        def accept():
            try:
                new = parse_lines(body.toPlainText(), kind.currentData())
                if len(self.rules.rules) + len(new) > MAX_RULES:
                    raise RuleError(tr('每套方案最多 {n} 条规则。', n=MAX_RULES))
            except RuleError as exc:
                feedback.setText(str(exc))
                return
            self._replace_rules(self.rules.rules + new, len(self.rules.rules))
            dialog.accept()

        buttons.accepted.connect(accept)
        buttons.rejected.connect(dialog.reject)
        dialog.resize(492, 328)
        body.setFocus()
        from shiboken6 import isValid
        dialog.exec()
        if isValid(dialog):
            dialog.deleteLater()

    def _fill_scope(self, source):
        for box, choices in ((self.speaker, source.speakers), (self.track, source.track_names),
                             (self.language, {v: v or tr('未标注语言') for v in sorted(source.languages)})):
            with QSignalBlocker(box):
                for value, text in choices.items():
                    if box.findData(value) < 0:
                        box.addItem(text, value)

    def inherit_targets(self, targets, scope):
        from ..projects.save_ownership import access
        from .studio_text_tools import (SCOPE_ALL, SCOPE_SELECTED, SCOPE_SPEAKER, SCOPE_TRACK, SCOPE_RANGE,
                                        SCOPE_CURRENT, scope_cue_ids)
        mode = targets.mode_value()
        inherited, labels = {}, []
        if scope not in (SCOPE_ALL, SCOPE_SELECTED):
            names = {SCOPE_CURRENT: '当前字幕', SCOPE_SPEAKER: '当前说话人',
                     SCOPE_TRACK: '当前轨道', SCOPE_RANGE: '当前时间范围'}
            timeline = getattr(self.page, 'timeline', None)
            if scope == SCOPE_TRACK and getattr(timeline, 'active_subtitle_layer', '') == 'translation':
                inherited['generated_only'] = True
                labels.append(tr('生成译文轨'))
            else:
                with access(self.project):
                    ids = frozenset(scope_cue_ids(self.page, scope))
                inherited['inherited_ids'] = ids
                labels.append(f'{tr(names.get(scope, "原范围"))} · {len(ids)} {tr("句")}')
        with QSignalBlocker(self.layer), QSignalBlocker(self.only_selection), QSignalBlocker(self.track):
            self.layer.setCurrentIndex(max(0, self.layer.findData(mode)))
            self.only_selection.setChecked(scope == SCOPE_SELECTED)
            self.track.setCurrentIndex(0)
            key = targets.track.currentData()
            if key and mode == 'translation':
                if self.track.findData(key) < 0:
                    self.track.addItem(targets.track.currentText(), key)
                self.track.setCurrentIndex(self.track.findData(key))
            elif key and mode == 'both':
                inherited['translation_track'] = key
                labels.append(tr('译文限所选轨') + ' · ' + targets.track.currentText())
        self._inherited = inherited
        with QSignalBlocker(self.keep_scope):
            text = tr('保留打开时的查找范围') + ' · ' + ' / '.join(labels)
            self.keep_scope.setToolTip(text)
            self.keep_scope.setText(self.keep_scope.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, 416))
            self.keep_scope.setVisible(bool(labels))
            self.keep_scope.setChecked(bool(labels))
        if self.run or self.cache:
            self._invalidate()

    def _scope(self):
        return Scope(self.layer.currentData(), selection(self.page) if self.only_selection.isChecked() else None,
                     _ms(self.start.text(), 0), _ms(self.end.text(), None), self.track.currentData(),
                     self.language.currentData(), self.speaker.currentData(), self.state.currentData(),
                     **(self._inherited if self.keep_scope.isChecked() else {}))

    def _reset(self, *, keep=False):
        self.timer.stop()
        if self.run and not self.run.complete and not self.run.error:
            self.run.cancel()
        if keep and self.run and self.run.complete:
            self.cache = self.run
        if not keep:
            self.cache = None
        self.run = None
        self.comparison.bind(None)
        self.detail.clear()
        self.stop_button.setEnabled(False)
        self.check_all.setEnabled(False)
        self.uncheck_all.setEnabled(False)
        self.apply_button.setEnabled(False)
        self.apply_button.setText(tr('采用所选…'))
        self.progress.setValue(0)
        self.rules.mark_invalid(0)

    def _invalidate(self, *_):
        self._reset(keep=True)
        self._note(tr('条件已变更，请重新预览。'))

    def _cancel(self):
        self._reset()
        self._note(tr('已取消，本次没有写入。'))

    def _watch(self):
        if self._saving:
            return
        if self.page.session.project is not self.project or getattr(self.page, '_close_requested', False):
            self.reject()
        elif self.run and not self.run.source.current(self.page):
            self._reset()
            self._note(tr(STALE), True)

    def _error(self, exc):
        number = getattr(exc, 'number', 0)
        if number:
            self.rules.mark_invalid(number)
            self.rule_table.selectRow(number - 1)
        self._note(str(exc), True)

    def _solo(self):
        if self._index() >= 0:
            self.preview(solo=self._index() + 1)

    def preview(self, *, sample=0, solo=None):
        self._reset(keep=True)
        if self._has_draft():
            return
        if self.page.session.project is not self.project:
            self.reject()
            return
        try:
            self.run = Preview(self.page, self.rules.rules, self.mode.currentData(), self._scope(),
                               solo=solo, sample=sample, cached=self.cache, held=self._held)
        except (ValueError, RuntimeError) as exc:
            self._error(exc)
            return
        self.cache = None
        self.display.setCurrentIndex(0)
        self.comparison.bind(self.run)
        self.stop_button.setEnabled(True)
        self._next_status = 0
        self.progress.setRange(0, max(1, self.run.source.total))
        self._status()
        self.timer.start()

    def _advance(self):
        run = self.run
        if not run:
            return
        waiting = run.pump(self.page, self.comparison.append)
        if not waiting:
            self.timer.stop()
            self.stop_button.setEnabled(False)
            if run.error:
                self._reset()
                self._note(run.error, True)
                if run.invalid_rule:
                    self.rules.mark_invalid(run.invalid_rule)
                    self.rule_table.selectRow(run.invalid_rule - 1)
                return
            self._fill_scope(run.source)
            self.check_all.setEnabled(bool(run.changed and not run.sample))
            self.uncheck_all.setEnabled(bool(run.changed and not run.sample))
        if not waiting or monotonic() >= self._next_status:
            self._status()
            self._next_status = monotonic() + .08
        if self.comparison.rowCount() and not self.table.currentIndex().isValid():
            self.table.setCurrentIndex(self.comparison.index(0, 0))

    def _show_group(self, *_):
        self.detail.clear()
        self.comparison.show_group(self.display.currentData())
        if self.comparison.rowCount():
            self.table.setCurrentIndex(self.comparison.index(0, 0))

    def _detail(self, current, *_):
        self.detail.setHtml(self.comparison.detail(current))

    def _status(self):
        run = self.run
        if not run:
            return
        self.progress.setValue(self.progress.maximum() if run.complete else run.scanned)
        self.apply_button.setEnabled(run.can_apply)
        self.apply_button.setText(tr('采用 {n} 条…', n=run.accepted) if run.can_apply else tr('采用所选…'))
        prefix = tr('试套 · 不写入') if run.sample else tr('仅第 {n} 条规则', n=run.solo) if run.solo else tr('已启用规则')
        if not run.complete:
            prefix += tr(' · 扫描 {n} / {total}', n=run.scanned, total=run.source.total)
        metrics = tr('范围内 {n} 条文字 · 修改 {changes} · 冲突 {conflicts} · 跳过 {skips} · 已排除 {out}',
                     n=run.included, changes=run.changed, conflicts=run.conflicts, skips=run.skipped, out=len(run.excluded))
        self._note('　'.join((prefix, metrics, *run.warnings[:1])))
        self.notice.setToolTip(tr('共命中 {n} 处。修改与排除按原文、译文分别计数。', n=run.hits)
                               + ('\n' + '\n'.join(run.warnings) if run.warnings else ''))

    def _apply(self):
        run = self.run
        if not run or not run.can_apply or self._has_draft():
            return
        count = run.accepted
        kind = tr('只用第 {n} 条规则', n=run.solo) if run.solo else self.mode.currentText()
        translated = sum(item.line.target.layer == 'translation' for item in run.selected())
        text = tr('将按「{kind}」修改勾选的 {count} 条文字，其中原文 {original} 条、译文 {translated} 条。'
                  '包含筛选后隐藏的勾选项。跳过和排除项保持原样，可在工作台一次撤销。',
                  kind=kind, count=count, original=count - translated, translated=translated)
        if not self._ask('确认采用', text, '确认采用'):
            return
        if run is not self.run or not run.can_apply or count != run.accepted:
            self._note(tr(STALE), True)
            return
        self._saving = True
        self.apply_button.setEnabled(False)
        self.setCursor(Qt.CursorShape.WaitCursor)
        self._note(tr('正在核对并提交 {n} 条文字，完成后可在工作台一次撤销。', n=count))
        # Paint the actual operation before entering the atomic writer. Never
        # pump arbitrary Qt events while the document and its cursor change.
        self.notice.repaint()
        self.apply_button.repaint()
        try:
            self.applied = adopt(self.page, run, confirmed=True)
        except Exception as exc:
            self._reset()
            self._error(exc)
            return
        finally:
            self._saving = False
            self.unsetCursor()
        self.accept()

    def done(self, result):
        self.watch.stop()
        # A project can retire while the confirmation or paste window owns
        # the nested event loop. Release it before the parent is deleted.
        for child in self.findChildren(QDialog, options=Qt.FindChildOption.FindDirectChildrenOnly):
            if child.isVisible():
                child.reject()
        self._reset()
        super().done(result)
