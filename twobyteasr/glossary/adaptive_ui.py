"""Local memory management. Only the storage worker touches the database."""
from __future__ import annotations

from concurrent.futures import Future
from datetime import datetime
from html import escape
from pathlib import Path
from threading import Event, Thread

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QGridLayout,
    QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton,
    QScrollArea, QSizePolicy, QTabWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from ..design.theme_manager import theme_key
from ..design.typography import TITLE_FONT_STACK, UI_FONT_STACK
from ..design.ui_theme import blend_hex, theme_definition
from .adaptive_intent import KINDS, MODES, SCOPES
from .adaptive_service import engine


_LEVELS = ("L0 观察中", "L1 建议候选", "L2 可信", "L3 高可信")
_STATES = {"paused": "暂停", "frozen": "冻结", "active": "启用"}
_ORIGINS = {"user_edit": "手动修改", "explicit": "主动标记", "history": "历史工程", "import": "导入规则",
            "search_replace": "查找替换", "model_adoption": "手动采用", "restore": "手动还原", "user_term": "手动术语"}
_OUTCOMES = {"applied": "已应用", "shadow": "模拟", "suggested": "建议"}
_STATS = {"total": "已学习", "trusted": "可信", "observing": "观察中", "recent": "近 30 天应用",
          "reversed": "被改回", "evidence": "有效证据"}
_PAGE_SIZE = 100


def _time(value):
    return datetime.fromtimestamp(value).strftime("%Y-%m-%d %H:%M") if value else "—"


def _interval(row):
    if row.get("start_ms") is None:
        return "—"
    return f"{row['start_ms'] / 1000:.3f} – {row['end_ms'] / 1000:.3f} 秒"


def _label(text):
    label = QLabel()
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setText(text)
    label.setWordWrap(True)
    return label


def _button(text, handler, *, primary=False):
    button = QPushButton(text)
    button.setAutoDefault(False)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setProperty("primary", primary)
    button.clicked.connect(lambda _checked=False: handler())
    return button


def _line(layout, *widgets):
    line = QHBoxLayout()
    line.setSpacing(8)
    for widget in widgets:
        if widget is None:
            line.addStretch(1)
        else:
            line.addWidget(widget)
    layout.addLayout(line)
    return line


def _combo(items):
    combo = QComboBox()
    for key, label in items.items():
        combo.addItem(label, key)
    return combo


def _entry(placeholder):
    field = QLineEdit()
    field.setPlaceholderText(placeholder)
    field.setAccessibleName(placeholder)
    field.setClearButtonEnabled(True)
    return field


def _table(columns, *, multi=False):
    table = QTableWidget(0, len(columns))
    table.setHorizontalHeaderLabels(columns)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection if multi else
                           QAbstractItemView.SelectionMode.SingleSelection)
    table.verticalHeader().hide()
    table.verticalHeader().setDefaultSectionSize(36)
    table.setShowGrid(False)
    table.setAlternatingRowColors(True)
    table.setWordWrap(False)
    table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
    table.horizontalHeader().setStretchLastSection(True)
    for i, width in enumerate(columns.values()):
        table.setColumnWidth(i, width)
    return table


def _fill(table, values):
    table.setUpdatesEnabled(False)
    try:
        table.setRowCount(0)
        table.setRowCount(len(values))
        for i, row in enumerate(values):
            for j, value in enumerate(row):
                item = QTableWidgetItem(str(value) if value is not None and value != "" else "—")
                item.setToolTip("<p>" + escape(item.text()) + "</p>")
                table.setItem(i, j, item)
        table.scrollToTop()
    finally:
        table.setUpdatesEnabled(True)


def _selection(table):
    return sorted(index.row() for index in table.selectionModel().selectedRows())


def _confirm(parent, text):
    return QMessageBox.question(parent, "兔白记忆", text, QMessageBox.Yes | QMessageBox.No,
                                QMessageBox.No) == QMessageBox.Yes


def _shell(dialog, content, title, size, chip=""):
    from ..app.rounded_dialog import RoundedDialogShell
    shell = RoundedDialogShell(dialog, content, title=title, size=size, chip=chip)
    area = dialog.screen().availableGeometry()
    dialog.resize(min(dialog.width(), area.width()), min(dialog.height(), area.height()))
    return shell


def _styles(t):
    muted = blend_hex(t.surface, t.text, .055)
    controls = Path(__file__).resolve().parents[2] / "assets" / "controls"
    check = (controls / f"check-{'light' if t.on_accent_is_light else 'dark'}.svg").as_posix()
    arrow = (controls / f"chevron-{'dark' if t.is_light else 'light'}.svg").as_posix()
    return f"""
    QWidget#memoryContent, QTabWidget::pane {{ background: {t.surface}; border: 0; }}
    QLabel, QCheckBox {{ color: {t.text}; background: transparent; font-family: {UI_FONT_STACK}; font-size: 14px; }}
    QLabel#metric {{ color: {t.text_muted}; font-size: 13px; }}
    QLabel#number {{ color: {t.text}; font: 800 21px {TITLE_FONT_STACK}; }}
    QPushButton, QTabBar::tab {{ border-radius: 10px; background: {muted}; color: {t.text};
        font-family: {TITLE_FONT_STACK}; font-weight: 700; font-size: 14px; padding: 7px 12px; border: 0; }}
    QTabBar::tab {{ margin-right: 5px; }}
    QPushButton:hover, QTabBar::tab:hover {{ background: {t.selected}; }}
    QPushButton[primary="true"], QTabBar::tab:selected {{ background: {t.accent}; color: {t.text_on_accent}; }}
    QPushButton[primary="true"]:hover {{ background: {t.accent_hover}; }}
    QPushButton:disabled {{ background: {muted}; color: {t.disabled}; }}
    QTableWidget, QPlainTextEdit, QLineEdit, QComboBox {{ background: {t.input_surface}; color: {t.text};
        font-family: {UI_FONT_STACK}; font-size: 14px; border: 1px solid {t.border}; border-radius: 10px;
        selection-color: {t.text_on_accent}; selection-background-color: {t.accent}; }}
    QComboBox, QLineEdit {{ padding: 5px 8px; min-height: 22px; }}
    QComboBox {{ padding-right: 26px; }}
    QComboBox::drop-down {{ border: 0; width: 25px; }}
    QComboBox::down-arrow {{ image: url("{arrow}"); width: 14px; height: 14px; }}
    QCheckBox::indicator, QTableWidget::indicator {{ width: 16px; height: 16px; border: 1px solid {t.border_strong};
        background: {t.input_surface}; border-radius: 5px; }}
    QCheckBox::indicator:checked, QTableWidget::indicator:checked {{ image: url("{check}");
        background: {t.accent}; border: 1px solid {t.accent_text}; }}
    QCheckBox:disabled {{ color: {t.disabled}; }}
    QTableWidget {{ alternate-background-color: {muted}; }}
    QTableWidget::item {{ padding: 0 5px; }}
    QTableWidget::item:selected {{ color: {t.text_on_accent}; background: {t.accent}; }}
    QHeaderView::section {{ color: {t.text_secondary}; background: {muted}; padding: 8px 5px; border: 0;
        font-family: {TITLE_FONT_STACK}; font-size: 13px; font-weight: 700; }}
    """


def promote_term(parent, source, target):
    """Offer one spelling to the regular editor. Only its explicit confirmation writes it."""
    import subtitle_core as legacy
    from .quick_term_capture import QuickTermCandidate, lint_candidate
    from .quick_term_dialog import QuickTermCaptureDialog
    try:
        libraries = legacy.glossary_catalog()
        if not libraries:
            return "请先在术语库中新建一本词库。"
        names = [f"{item['name']} · {item['id']}" for item in libraries]
        selection, ok = QInputDialog.getItem(parent, "添加到术语库", "选择目标词库", names, 0, False)
        if not ok:
            return "未写入词库。"
        library = libraries[names.index(selection)]
        dialog = QuickTermCaptureDialog(library_name=library["name"], library_id=library["id"],
                                        legacy=legacy, parent=parent)
        source, target = (source or target).strip(), (target or source).strip()
        dialog.panel.input_box.setPlainText(target if source == target else f"{source} -> {target}")
        warnings, dangerous = lint_candidate(source, target)
        candidate = QuickTermCandidate(source, target, warnings=warnings, dangerous=dangerous,
                                       checked=not dangerous, origin="user_term")
        dialog.panel.set_candidates([candidate], "确认后才会加入正式术语，原有字幕和记忆保持不变。")
        receipts = []
        dialog.panel.committed.connect(receipts.append)
        dialog.exec()
        dialog.deleteLater()
        if not receipts:
            return "未写入词库。"
        owner = parent
        while owner is not None:
            if hasattr(owner, "_notify_library_changed"):
                owner._notify_library_changed()
                refresh = getattr(owner, "refresh_current_game", None)
                if callable(refresh):
                    refresh()
                break
            owner = owner.parentWidget()
        return f"《{library['name']}》新增 {sum(r['added'] for r in receipts)} 条，跳过 {sum(r['skipped'] for r in receipts)} 条。"
    except Exception as exc:
        return f"请检查术语库。{exc}"


def _local_models(store):
    """File presence only. Never initialize a model or request a download."""
    from ..runtime_paths import (_load_lock_models, get_runtime_paths,
                                 model_files_present, resolve_model_dir)
    specs = _load_lock_models(get_runtime_paths().install_root)
    parts = []
    for folder, label in (("FireRedASR2-AED", "FireRed 局部补听"), ("Qwen3-ASR-1.7B", "Qwen 本地热词")):
        required = next((s.get("required_files") for s in specs.values()
                         if Path(s.get("path", "")).name == folder), None)
        status = "无法核对" if not required else (
            "文件齐备" if model_files_present(resolve_model_dir(folder), required) else "文件不全")
        parts.append(label + " · " + status)
    return "　".join(parts) + "。实际调用取决于任务设置和运行环境。"


def _snapshot(store, query, kind, filters, offset, project, cue, job):
    with store.transaction(write=False):
        rows, count = store.page(query, kind, filters, offset, _PAGE_SIZE)
        if not rows and offset:
            offset = 0
            rows, count = store.page(query, kind, filters, offset, _PAGE_SIZE)
        return (store.settings(), store.summary(), rows, count, offset,
                store.applications(project=project, cue=cue, job=job), store.imports())


def _manage(store, ids, action, expected, changes):
    if expected != store.settings()["epoch"]:
        raise ValueError("记忆或设置已经改变，请刷新后重新选择。")
    store.manage(ids, action, **changes)


class MemoryDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.cfg = {}
        self.rows = []
        self.records = []
        self.batches = []
        self.offset = 0
        self.context = ("", "", "")
        self.focus_request = None
        self.waiting = None
        self.poll = QTimer(self)
        self.poll.setInterval(30)
        self.poll.timeout.connect(self._receive)
        content = QWidget()
        content.setObjectName("memoryContent")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 4, 4, 2)
        layout.setSpacing(14)
        self.stats = {}
        counts = QGridLayout()
        for i, (key, name) in enumerate(_STATS.items()):
            label = QLabel(name)
            label.setObjectName("metric")
            counts.addWidget(label, 0, i)
            self.stats[key] = QLabel("—")
            self.stats[key].setObjectName("number")
            counts.addWidget(self.stats[key], 1, i)
            counts.setColumnStretch(i, 1)
        layout.addLayout(counts)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)
        self._library()
        self._applications()
        self.history = HistoryPage(self)
        self.tabs.addTab(self.history, "从工程学习")
        self._imports()
        self._settings()
        from .listen_learning_ui import PersonalPanel
        self.personal = PersonalPanel(self)                 # what 智能听校 learned: its own store and switches
        self.tabs.addTab(self.personal, "个人化识别")
        self.notice = _label("")
        self.notice.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.refresh_button = _button("刷新", self.refresh)
        self.repair = _button("检查并修复数据库", self._repair)
        _line(layout, self.notice, self.repair, self.refresh_button).setStretch(0, 1)
        self.shell = _shell(self, content, "兔白记忆", (1070, 690), "读取中")
        content.setStyleSheet(_styles(theme_definition(theme_key())))
        self.finished.connect(self._closed)
        self.destroyed.connect(lambda *_, event=self.history.stop: event.set())

    def _page(self, title):
        page = QWidget()
        self.tabs.addTab(page, title)
        layout = QVBoxLayout(page)
        layout.setSpacing(10)
        layout.setContentsMargins(0, 12, 0, 0)
        return layout

    def _closed(self, *_):
        self.history.stop.set()
        self.poll.stop()

    def _submit(self, callback, operation, *args, **kwargs):
        if self.waiting:
            return
        try:
            self.waiting = (engine().submit(operation, *args, **kwargs), callback)
        except Exception as exc:
            self.notice.setText(f"操作未完成。{str(exc)[:160]}")
            return
        self.tabs.setEnabled(False)
        self.refresh_button.setEnabled(False)
        self.repair.setEnabled(False)
        self.poll.start()

    def _receive(self):
        future, callback = self.waiting
        if not future.done():
            return
        self.poll.stop()
        self.waiting = None
        self.tabs.setEnabled(True)
        self.refresh_button.setEnabled(True)
        self.repair.setEnabled(True)
        try:
            result = future.result()
        except Exception as exc:
            self.notice.setText(f"操作未完成。{str(exc)[:160]}")
            if not self.cfg:
                self.tabs.setEnabled(False)
            return
        callback(result)
        if self.focus_request and not self.waiting:
            self.focus_cue(*self.focus_request)

    def refresh(self, message=""):
        if self.waiting:
            return
        filters = {k: field.text().strip() for k, field in self.filters.items()}
        self._submit(lambda result: self._display(result, message), _snapshot, self.query.text().strip(),
                     self.kind.currentData(), filters, self.offset, *self.context)

    def focus_cue(self, project_id, cue_id, job):
        if self.waiting:
            self.focus_request = (project_id, cue_id, job)
            return
        self.focus_request = None
        self.context = (project_id, cue_id, job)
        self.tabs.setCurrentIndex(1 if any(self.context) else 0)
        self.all_records.setVisible(any(self.context))
        self.context_label.setText("本句的应用记录" if cue_id else "本任务的应用记录" if job else
                                   "本工程的应用记录" if project_id else "最近 100 条应用记录")
        self.refresh()

    def _display(self, result, message):
        cfg, summary, self.rows, count, self.offset, self.records, self.batches = result
        if cfg.get("epoch") != self.cfg.get("epoch"):
            self._load_config(cfg)
        self.cfg = cfg
        chip = MODES[cfg["mode"]]
        if cfg["mode"] != "off":
            if cfg["shadow"]:
                chip += " · 影子模式"
            if not cfg["learn"]:
                chip += " · 暂停学习"
        self.shell.chip.setText(chip)
        for key, label in self.stats.items():
            label.setText(str(summary[key]))
        self.stats["trusted"].setToolTip(f"其中 L3 高可信 {summary['high']} 条")
        _fill(self.rules, [(r["source"], r["target"], KINDS[r["kind"]],
                            "、".join(f"{SCOPES[k]} · {v}" for k, v in r["scope"].items()) or "全局",
                            _LEVELS[r["level"]], r["positive"], _time(r["last_used"]),
                            _STATES[r["status"]] + (" · 已确认" if r["confirmed"] else "")) for r in self.rows])
        self.page_number.setText(f"{self.offset + 1 if count else 0}–{self.offset + len(self.rows)} / {count}")
        self.previous.setEnabled(bool(self.offset))
        self.next.setEnabled(self.offset + len(self.rows) < count)
        self._selection_changed()
        _fill(self.log, [(_time(r["created"]), _OUTCOMES.get(r["outcome"], r["outcome"]), _interval(r),
                          r["before_text"], r["after_text"], r["reason"]) for r in self.records])
        self.explanation.clear()
        self.log_evidence.setEnabled(False)
        if self.records:
            self.log.selectRow(0)
        _fill(self.imports, [(_time(r["created"]), "历史工程" if r["kind"] == "history" else "规则文件",
                              r["count"], r["id"]) for r in self.batches])
        tip = "允许发送本批相关的云端校对提示。" if cfg["cloud"] else "只保存在本机。学习记忆与正式术语分开管理。"
        if not count and self.tabs.currentIndex() == 0:
            tip = "没有符合条件的记忆。可检查筛选条件，或选择「从工程学习」。"
        self.notice.setText(message or tip)

    def _library(self):
        layout = self._page("记忆管理")
        self.query = _entry("搜索原文或修正结果")
        self.kind = _combo({"": "全部分类", **KINDS})
        self.filters = {k: _entry(v) for k, v in SCOPES.items()}
        for key, field in self.filters.items():
            field.setToolTip(f"按{SCOPES[key]}精确匹配，可与其他条件组合。留空不限。")
        for field in [self.query, *self.filters.values()]:
            field.returnPressed.connect(self._search)
        _line(layout, self.query, self.kind, _button("筛选", self._search, primary=True),
              _button("重置", self._reset)).setStretch(0, 1)
        _line(layout, *self.filters.values())
        self.rules = _table({"原始识别": 110, "修正结果": 110, "分类": 88, "适用范围": 112, "可信等级": 102,
                             "独立证据": 76, "最近使用": 142, "状态": 78}, multi=True)
        self.rules.itemSelectionChanged.connect(self._selection_changed)
        self.rules.cellDoubleClicked.connect(lambda *_: self._act("evidence"))
        layout.addWidget(self.rules, 1)
        self.actions = {}
        for op, text in (("evidence", "查看证据"), ("edit", "修改与范围"), ("promote", "转入正式术语"),
                         ("confirm", "确认"), ("pause", "暂停"), ("resume", "恢复"), ("freeze", "冻结"),
                         ("merge", "合并"), ("delete", "删除")):
            self.actions[op] = _button(text, lambda op=op: self._act(op))
        self.previous = _button("上一页", lambda: self._turn(-1))
        self.next = _button("下一页", lambda: self._turn(1))
        self.page_number = QLabel()
        self.selected = QLabel()
        _line(layout, _button("全选本页", self.rules.selectAll), self.selected, None,
              self.previous, self.page_number, self.next)
        _line(layout, *self.actions.values(), None)

    def _turn(self, delta):
        self.offset += delta * _PAGE_SIZE
        self.refresh()

    def _search(self):
        self.offset = 0
        self.refresh()

    def _reset(self):
        self._reset_fields()
        self._search()

    def _reset_fields(self):
        for field in [self.query, *self.filters.values()]:
            field.clear()
        self.kind.setCurrentIndex(0)

    def _selection_changed(self):
        count = len(_selection(self.rules))
        self.selected.setText(f"已选 {count} 条")
        for op, button in self.actions.items():
            button.setEnabled(count == 1 if op in ("evidence", "edit", "promote") else
                              count >= 2 if op == "merge" else count > 0)

    def _act(self, op):
        chosen = [self.rows[i] for i in _selection(self.rules)]
        if not chosen:
            return
        first = chosen[0]
        if op == "evidence":
            self._evidence(first["id"])
            return
        if op == "promote":
            self.notice.setText(promote_term(self, first["source"], first["target"]))
            return
        changes = {}
        if op == "edit":
            changes = self._edit(first)
            if not changes:
                return
        if op == "delete" and not _confirm(self, f"删除选中的 {len(chosen)} 条记忆、关联证据和应用记录？"
                                                "此操作无法撤销，正式术语不受影响。"):
            return
        if op == "merge" and not _confirm(self, f"把 {len(chosen)} 条同范围、同类记忆合并到所选首行？"
                                               "只允许大小写差异，合并后会重新统计独立证据。"):
            return
        self._submit(lambda _: self.refresh("所选记忆已更新。"), _manage, [r["id"] for r in chosen],
                     op, self.cfg["epoch"], changes)

    def _edit(self, row):
        dialog = QDialog(self)
        content = QWidget()
        layout = QVBoxLayout(content)
        form = QFormLayout()
        fields = {}
        for key, name in (("source", "原始识别"), ("target", "修正结果"), *SCOPES.items()):
            field = _entry("留空不限" if key in SCOPES else name)
            field.setText(row["scope"].get(key, "") if key in SCOPES else row[key])
            fields[key] = field
            form.addRow(name, field)
        kind = _combo(KINDS)
        kind.setCurrentIndex(kind.findData(row["kind"]))
        form.insertRow(2, "记忆分类", kind)
        layout.addLayout(form)
        layout.addWidget(_label("所有范围都留空会变成全局记忆。修改后重算可信度，更改写法或类别会清除原有支持票。"))
        _line(layout, None, _button("取消", dialog.reject), _button("保存修改", dialog.accept, primary=True))
        dialog.shell = _shell(dialog, content, "修改记忆", (530, 625))
        content.setStyleSheet(_styles(theme_definition(theme_key())))
        try:
            if not dialog.exec():
                return None
            scope = {k: fields[k].text().strip() for k in SCOPES if fields[k].text().strip()}
            change = dict(scope=scope, source=fields["source"].text().strip(),
                          target=fields["target"].text().strip(), kind=kind.currentData())
            if all(row[key] == value for key, value in change.items()):
                return None
            if row["scope"] and not scope and not _confirm(self, "将此记忆扩大到全局，允许所有工程匹配？"):
                return None
            return change
        finally:
            dialog.deleteLater()

    def _evidence(self, rid):
        self._submit(self._show_evidence, "evidence", rid)

    def _show_evidence(self, rows):
        if not rows:
            self.notice.setText("未找到对应证据，记忆可能已被删除。")
            return
        dialog = QDialog(self)
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.addWidget(_label("同一录音只算一份独立证据。改回原文会记为反例，撤销的证据不计入可信度。"))
        table = _table({"时间": 155, "来源": 118, "判断": 95, "类别": 115, "原始时间段": 175, "字幕": 115})
        _fill(table, [(_time(r["created"]), _ORIGINS.get(r["origin"], r["origin"]),
                       {1: "支持", 0: "观察", -1: "反例"}.get(r["vote"]) if r["active"] else "已撤销",
                       KINDS.get(r["intent"], r["intent"]), _interval(r), r["cue"]) for r in rows])
        layout.addWidget(table, 2)
        notes = QPlainTextEdit()
        notes.setReadOnly(True)
        layout.addWidget(notes, 1)

        def describe():
            if not _selection(table):
                return
            row = rows[_selection(table)[0]]
            labels = dict(model="模型", speaker="说话人", language="语言", context="上下文", reference="参考",
                          before="原始识别", after="人工修正", version="策略", application="应用记录",
                          pause_ms="停顿 (ms)", chars="字数", duration_ms="时长 (ms)", edge="位置",
                          level_db="音量 (dB)", pitch_change="音高变化", contrast_db="对比 (dB)", speed="语速",
                          split_at="切分位置", by_hand="手动断句", word="末字", word_edit="末字处理", word_doubt="程序当时的判断",
                          word_start_ms="末字开始 (ms)", word_end_ms="末字结束 (ms)", streamer="主播", game="游戏", provider="识别服务")
            parts = ["主动标记" if row["explicit"] else "", "有独立佐证" if row["support"] else ""]
            notes.setPlainText("\n".join(filter(None, [
                " · ".join(filter(None, parts)), f"工程  {row['project'] or '—'}",
                f"录音标识  {row['media'] or '—'}", *[f"{labels.get(k, k)}  {v}" for k, v in row["details"].items()]])))

        table.itemSelectionChanged.connect(describe)
        table.selectRow(0)
        _line(layout, _button("删除所选证据", dialog.accept), None, QLabel("最近 500 条"), _button("关闭", dialog.reject))
        dialog.shell = _shell(dialog, content, "纠错证据", (900, 555))
        content.setStyleSheet(_styles(theme_definition(theme_key())))
        if dialog.exec() and _selection(table) and _confirm(self, "删除这条证据并重新统计可信度？"):
            self._submit(lambda _: self.refresh("证据已删除。"), "forget_event", rows[_selection(table)[0]]["id"])
        dialog.deleteLater()

    def _applications(self):
        layout = self._page("应用记录")
        self.context_label = QLabel()
        self.all_records = _button("查看全部记录", self._all_records)
        self.log_evidence = _button("查看相关证据", lambda: self._evidence(self.records[_selection(self.log)[0]]["rule"]))
        _line(layout, self.context_label, None, self.all_records, self.log_evidence)
        self.log = _table({"时间": 150, "结果": 80, "原始时间段": 160, "原始识别": 160, "修正结果": 160, "原因": 220})
        self.explanation = QPlainTextEdit()
        self.explanation.setReadOnly(True)
        self.explanation.setPlaceholderText("选择一条应用记录查看修改原因和原始时间锚。")
        self.log.itemSelectionChanged.connect(self._why)
        layout.addWidget(self.log, 2)
        layout.addWidget(self.explanation, 1)

    def _all_records(self):
        self.context = ("", "", "")
        self.context_label.setText("最近 100 条应用记录")
        self.all_records.hide()
        self.refresh()

    def _why(self):
        indexes = _selection(self.log)
        self.log_evidence.setEnabled(bool(indexes))
        if not indexes:
            self.explanation.clear()
            return
        row = self.records[indexes[0]]
        self.explanation.setPlainText(
            f"{_interval(row)}    {row['before_text']} → {row['after_text']}\n{row['reason']}\n"
            f"字幕  {row['cue']}    规则  {row['rule']} · v{row['version']}\n"
            f"工程  {row['project']}    任务  {row['job']}    策略  {row['policy']}")

    def _imports(self):
        layout = self._page("导入与导出")
        layout.addWidget(_label("导出文件包含全部规则和适用范围，请妥善保管。文件不含证据、应用记录或隐私授权。"
                                "新导入的规则会暂停，重复规则会跳过。"))
        _line(layout, _button("导入记忆", self._import), _button("导出记忆", self._export), None,
              _button("清空学习数据", self._clear))
        layout.addWidget(QLabel("最近 100 个导入批次"))
        self.imports = _table({"导入时间": 170, "来源": 135, "新增记录": 110, "批次": 280})
        layout.addWidget(self.imports, 1)
        self.undo = _button("撤销所选导入", self._undo_import)
        self.undo.setEnabled(False)
        self.imports.itemSelectionChanged.connect(lambda: self.undo.setEnabled(bool(_selection(self.imports))))
        _line(layout, self.undo, None)

    def _import(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择记忆文件", "", "兔白记忆 (*.json)")
        if path:
            self._submit(lambda n: self.refresh(f"已导入 {n} 条新规则，默认暂停。"), "import_file", path, expected=self.cfg)

    def _export(self):
        path, _ = QFileDialog.getSaveFileName(self, "保存为新文件", "兔白记忆.json", "兔白记忆 (*.json)")
        if path:
            self._submit(lambda n: self.notice.setText(f"已导出 {n} 条规则。"), "export_file", path)

    def _undo_import(self):
        if _selection(self.imports) and _confirm(self, "撤销这个批次？只删除这次导入的证据及失去全部证据的记忆。"):
            batch = self.batches[_selection(self.imports)[0]]
            self._submit(lambda _: self.refresh("已撤销这个批次。"), "undo_import", batch["id"])

    def _clear(self):
        if _confirm(self, "清空记忆、证据、应用记录、学习设置和智能听校的学习样本，并关闭学习？此操作无法撤销，工程与正式术语会保留。"):
            self.history.reset()
            self._reset_fields()
            self.personal.clear_all()                       # "all learning data" means both stores
            self._submit(lambda _: self.refresh("已清空并关闭学习。"), "clear")

    def _repair(self):
        if _confirm(self, "检查本地记忆数据库？仅在确认损坏时隔离旧库并重建空库。随后可从规则文件导入。"):
            self.history.reset()
            self._submit(self.refresh, "repair")

    def _settings(self):
        page = self._page("学习设置")
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        pane = QWidget()
        body = QVBoxLayout(pane)
        body.setSpacing(12)
        scroll.setWidget(pane)
        page.addWidget(scroll, 1)
        self.mode = _combo(MODES)
        self.strength = _combo({"normal": "标准", "strict": "严格", "flexible": "灵活"})
        self.strength.setToolTip("灵活仍需高可信记忆和至少三份独立录音。严格要求更多独立录音和额外佐证。")
        _line(body, QLabel("学习模式"), self.mode, QLabel("应用强度"), self.strength, None)
        self.mode_hint = _label("")
        body.addWidget(self.mode_hint)
        self.switches = {key: QCheckBox(text) for key, text in {
            "learn": "采集新的人工纠错", "shadow": "影子模式（仅模拟）",
            "adapt": "个性化声学判断与断句", "hotwords": "使用本地热词",
            "project_only": "限当前工程", "model_only": "限同一识别模型",
            "cloud": "允许向已配置的云端校对服务发送本批相关术语和纠错提示"}.items()}
        _line(body, self.switches["learn"], self.switches["shadow"], None)
        _line(body, self.switches["adapt"], self.switches["hotwords"], None)
        body.addWidget(_label("下一批任务的适用范围。可组合填写，主播请用已确认的名字。"
                              "未指定主播、游戏或系列时，学习默认限于本工程。"))
        self.profiles = {k: _entry(SCOPES[k]) for k in ("streamer", "game", "series")}
        _line(body, *self.profiles.values())
        _line(body, self.switches["project_only"], self.switches["model_only"], None)
        body.addWidget(self.switches["cloud"])
        body.addWidget(_label("默认仅在本机处理，不建声纹。创意改写不会自动用于识别，正常对白优先保留。"
                              "仅自动模式且未启用影子模式时可以开启云端提示。"))
        self.capabilities = _label("未安装相应模型时仍可管理记忆和使用已有证据。")
        self.check_local = _button("检查本地模型", lambda: self._submit(self.capabilities.setText, _local_models))
        _line(body, self.check_local, self.capabilities, None)
        body.addStretch(1)
        self.save = _button("保存记忆设置", self._save_config, primary=True)
        _line(page, _button("还原未保存更改", lambda: self._load_config(self.cfg)), None, self.save)
        self.mode.currentIndexChanged.connect(self._update_options)
        self.switches["shadow"].toggled.connect(self._update_options)

    def _update_options(self):
        mode = self.mode.currentData()
        self.mode_hint.setText({
            "off": "停止采集和应用。已存记忆会保留，需要时可在「导入与导出」中清空。",
            "observe": "只在本机观察并记录，不改动交付字幕。",
            "suggest": "可查看建议及依据，保留原文。启用影子模式时只记录模拟结果。",
            "auto": "仅在适用范围匹配、证据充分且无冲突时应用高可信记忆。严格模式要求更充分的支持。",
        }[mode])
        self.switches["learn"].setEnabled(mode != "off")
        self.switches["shadow"].setEnabled(mode in ("suggest", "auto"))
        self.switches["cloud"].setEnabled(mode == "auto" and not self.switches["shadow"].isChecked())
        self.strength.setEnabled(mode == "auto")

    def _load_config(self, cfg):
        self.mode.setCurrentIndex(self.mode.findData(cfg["mode"]))
        self.strength.setCurrentIndex(self.strength.findData(cfg["strength"]))
        for key, checkbox in self.switches.items():
            checkbox.setChecked(cfg[key])
        for key, field in self.profiles.items():
            field.setText(cfg[key])
        self._update_options()

    def _save_config(self):
        patch = {key: field.text().strip() for key, field in self.profiles.items()}
        patch.update({key: box.isChecked() for key, box in self.switches.items()})
        patch.update(mode=self.mode.currentData(), strength=self.strength.currentData())
        patch["cloud"] = patch["cloud"] and self.switches["cloud"].isEnabled()
        patch["shadow"] = patch["shadow"] and self.switches["shadow"].isEnabled()
        if patch["cloud"] and not self.cfg["cloud"] and not _confirm(
                self, "同意将当前批次相关的术语和纠错提示随校对请求发送到已配置的云端服务？"):
            return
        self._submit(lambda _: self.refresh("记忆设置已保存。"), "configure", patch)


def _inspect(future, paths, stop, checkpoint):
    try:
        from .adaptive_history import inspect_files
        result = inspect_files(*paths, stop, checkpoint)
    except Exception as exc:
        future.set_exception(exc.with_traceback(None))
    else:
        future.set_result(result)


class HistoryPage(QWidget):
    """One explicit file selection, optional comparison and in-memory checkpoint."""
    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.stop = Event()
        self.future = None
        self.timer = QTimer(self)
        self.timer.setInterval(60)
        self.timer.timeout.connect(self._read)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 12, 0, 0)
        self.original = _button("选择原稿或工程", lambda: self._choose(0))
        self.edited = _button("选择修订稿（可选）", lambda: self._choose(1))
        self.clear = _button("重新选择", self.reset)
        self.start = _button("开始本地分析", self._start, primary=True)
        self.cancel = _button("取消分析", self._cancel)
        _line(layout, self.original, self.edited, self.clear, None, self.start, self.cancel)
        self.files = _label("")
        self.summary = _label("")
        layout.addWidget(self.files)
        layout.addWidget(self.summary)
        self.table = _table({"学习": 52, "时间段": 155, "原稿": 175, "修订稿": 175, "分类": 110, "判断依据": 270})
        self.table.itemChanged.connect(self._check)
        self.table.itemSelectionChanged.connect(self._reason)
        layout.addWidget(self.table, 1)
        self.reason = _label("")
        layout.addWidget(self.reason)
        self.eligible = QCheckBox("只看可学习项")
        self.eligible.toggled.connect(self._filter)
        self.prev = _button("上一页", lambda: self._turn(-1))
        self.next = _button("下一页", lambda: self._turn(1))
        self.pager = QLabel()
        self.accept = _button("学习所选", self._accept, primary=True)
        _line(layout, self.eligible, None, self.prev, self.pager, self.next, None, self.accept)
        self.reset()

    def reset(self):
        self.stop.set()
        self.paths = [None, None]
        self.sizes = ["", ""]
        self.files.setToolTip("")
        self._discard()
        self._controls()

    def _discard(self):
        self.result = {}
        self.expected = None
        self.selected = set()
        self.summary.setText("只分析选定文件，不修改工程。单份工程按原始识别文字核对，识别记录可与修订稿对照。")
        self.files.setText("    ".join(filter(None, self.sizes)))
        self._filter()

    def _choose(self, i):
        path, _ = QFileDialog.getOpenFileName(self, "选择要分析的文件", "", "工程或识别记录 (*.2byteproj *.json)")
        if not path:
            return
        file = Path(path)
        try:
            size = file.stat().st_size
        except OSError as exc:
            self.summary.setText(str(exc))
            return
        self.paths[i] = file
        self.sizes[i] = ("原稿" if i == 0 else "修订稿") + f"  {file.name}  ·  {size:,} 字节"
        self._discard()
        self.files.setToolTip("<br>".join(escape(str(p)) for p in self.paths if p))
        self._controls()

    def _controls(self):
        running = self.future is not None
        for button in (self.original, self.edited, self.clear):
            button.setEnabled(not running)
        self.cancel.setEnabled(running)
        self.start.setEnabled(not running and self.paths[0] is not None)
        self.start.setText("继续分析" if self.result.get("cancelled") else "开始本地分析")
        self.accept.setEnabled(bool(self.selected) and not running and not self.result.get("cancelled"))
        self.accept.setText(f"学习所选（{len(self.selected)}）")

    def _start(self):
        if self.future is not None or not self.paths[0]:
            return
        if not self.result.get("cancelled"):
            self._discard()
            self.expected = self.owner.cfg.copy()
        self.stop.clear()
        self.future = Future()
        Thread(target=_inspect, args=(self.future, tuple(self.paths), self.stop, self.result.get("checkpoint")),
               name="adaptive-history-preview", daemon=True).start()
        self.summary.setText("正在本机核对原始时间段和人工修改…")
        self._controls()
        self.timer.start()

    def _cancel(self):
        self.stop.set()
        self.cancel.setEnabled(False)
        self.summary.setText("正在停止，保留本窗口中的进度…")

    def _read(self):
        if not self.future.done():
            return
        self.timer.stop()
        future, self.future = self.future, None
        if self.expected is None:
            self._controls()
            return
        try:
            self.result = future.result()
        except Exception as exc:
            self._discard()
            self.summary.setText(f"分析未完成。{exc}")
        else:
            text = "   ".join(f"{k} {v}" for k, v in self.result["summary"].items())
            self.summary.setText(("已暂停，本窗口内可继续。 " if self.result["cancelled"] else "") + text)
            self._filter()
        self._controls()

    def _filter(self):
        self.indices = [i for i, row in enumerate(self.result.get("rows", []))
                        if not self.eligible.isChecked() or row["eligible"]]
        self.offset = 0
        self._turn(0)

    def _turn(self, direction):
        self.offset += direction * _PAGE_SIZE
        shown = self.indices[self.offset:self.offset + _PAGE_SIZE]
        rows = [self.result["rows"][i] for i in shown]
        self.table.blockSignals(True)
        try:
            _fill(self.table, [("" if r["eligible"] else "—", _interval(r), r["before"], r["after"],
                                KINDS[r["kind"]], r["reason"]) for r in rows])
            for i, row in enumerate(rows):
                if row["eligible"]:
                    item = self.table.item(i, 0)
                    item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    item.setCheckState(Qt.CheckState.Checked if shown[i] in self.selected else Qt.CheckState.Unchecked)
                    item.setText("")
        finally:
            self.table.blockSignals(False)
        self.pager.setText(f"{self.offset + 1 if rows else 0}–{self.offset + len(rows)} / {len(self.indices)}")
        self.prev.setEnabled(self.offset > 0)
        self.next.setEnabled(self.offset + len(rows) < len(self.indices))
        self.reason.setText("")
        if rows:
            self.table.selectRow(0)

    def _reason(self):
        if _selection(self.table):
            self.reason.setText(self.table.item(_selection(self.table)[0], 5).text())

    def _check(self, item):
        index = self.indices[self.offset + item.row()]
        if self.result["rows"][index]["eligible"] and item.checkState() == Qt.CheckState.Checked:
            self.selected.add(index)
        else:
            self.selected.discard(index)
        self._controls()

    def _accept(self):
        from .adaptive_history import accept_history
        if not self.expected or self.expected["epoch"] != self.owner.cfg["epoch"]:
            self.owner.notice.setText("设置或记忆已改变，请重新分析。")
            return
        if self.expected["mode"] == "off" or not self.expected["learn"]:
            self.owner.notice.setText("学习已暂停。请先开启学习，再重新分析。")
            return
        chosen = [self.result["rows"][i] for i in sorted(self.selected)]
        self.owner._submit(self._accepted, accept_history, chosen, expected=self.expected)

    def _accepted(self, result):
        self.selected.clear()
        self._turn(0)
        self._controls()
        self.owner.refresh(f"本次新增 {result['count']} 条证据，已跳过重复项。可在「导入与导出」撤销。")


def open_memory(parent, *, project_id="", cue_id="", job=""):
    window = parent.window()
    dialog = getattr(window, "_adaptive_memory_dialog", None)
    if dialog is None or not dialog.isVisible():
        dialog = MemoryDialog(parent)
        window._adaptive_memory_dialog = dialog

        def clear(*_):
            if getattr(window, "_adaptive_memory_dialog", None) is dialog:
                window._adaptive_memory_dialog = None

        dialog.finished.connect(clear)
    dialog.focus_cue(project_id, cue_id, job)
    dialog.show()
    dialog.raise_()
    dialog.activateWindow()
    return dialog
