"""Explicit creator decisions, shared by Studio's review and preset surfaces."""
from __future__ import annotations

from dataclasses import replace
from sqlite3 import Error
from uuid import uuid4

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (QComboBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QPushButton, QVBoxLayout)

from ..glossary.creator_memory import (Choice, CreatorMemory, Outdated, HIGHLIGHT_ACTIONS,
                                       highlight_label)
from ..runtime_paths import user_data_root
from .studio_text_tools import glossary_pairs
from .text_search_snapshot import text_key


class _MemoryEvents(QObject):
    changed = Signal()


memory_events = _MemoryEvents()


def storage():
    return CreatorMemory(user_data_root() / "creator-memory")


def offer_text(dialog, original, replacement, event, entity):
    project = dialog._page.session.project
    item = Choice("name" if entity else "correction", original, replacement,
                  project.project_id, event, person=replacement if entity else "")
    dialog._creator_choice = (text_key(project, mode="original"), item)


def open_review(owner, project, *, page=None, kind="text"):
    if project is None:
        return
    dialog = CreatorReview(owner, project, page, kind)
    owner.creator_review = dialog
    dialog.open()


def _label(text):
    label = QLabel(text)
    label.setTextFormat(Qt.PlainText)
    label.setWordWrap(True)
    return label


class CreatorReview(QDialog):
    def __init__(self, owner, project, page, kind):
        super().__init__(owner)
        self.owner, self.project, self.page, self.kind = owner, project, page, kind
        self.db = storage()
        self.active = False
        self.setWindowTitle("创作者记忆")
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.resize(710, 510)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(10)

        def button(row, text, action):
            control = QPushButton(text)
            control.setAutoDefault(False)
            control.clicked.connect(lambda: self.run(action))
            row.addWidget(control)
            return control

        top = QHBoxLayout()
        layout.addLayout(top)
        self.toggle = button(top, "启用本机记忆", self.switch)
        self.series = QLineEdit()
        self.series.setPlaceholderText("系列名称 · 留空仅限本工程")
        top.addWidget(self.series, 1)
        self.refresh = button(top, "确认范围并预览", self.bind)
        self.notice = _label("仅保存在本机。切换系列后，先确认范围；关闭后不再提示。")
        layout.addWidget(self.notice)
        action = QHBoxLayout()
        layout.addLayout(action)
        self.source = _label("")
        action.addWidget(self.source, 1)
        self.remember = button(action, "记住这次选择", self.learn)
        self.reason = QComboBox()
        self.reason.addItem("请选择忽略原因", "")
        for key, text in HIGHLIGHT_ACTIONS.items():
            if key != "accept":
                self.reason.addItem(text, key)
        self.reason.hide()
        self.reason.currentIndexChanged.connect(self._reason_changed)
        layout.addWidget(self.reason)
        self.results = QListWidget()
        self.results.setWordWrap(True)
        self.results.setAlternatingRowColors(True)
        layout.addWidget(self.results, 1)
        self.status = _label("")
        layout.addWidget(self.status)
        foot = QHBoxLayout()
        layout.addLayout(foot)
        self.manage = button(foot, "管理记忆", self.inventory)
        self.forget = button(foot, "忘记所选", self.remove)
        self.clear_preference = button(foot, "清空精华偏好…", self._clear_preference)
        self.clear_preference.hide()
        self.clear_keys = ()
        self.undo_memory = button(foot, "撤销记住", self.undo_learn)
        self.undo_memory.hide()
        self.last_key = None
        foot.addStretch()
        self.cancel = button(foot, "不采用", self.reject)
        self.apply = button(foot, "确认采用勾选项", self.adopt)
        self.apply.setDefault(False)
        if kind == "highlight":
            self.apply.hide()
            self.cancel.setText("关闭")
            self.notice.setText("只在点「记住这次选择」后学习。保留记录可撤回，停用本机记忆会同时关闭其他记忆。")
        self.results.itemChanged.connect(self._selection)
        self.series.textEdited.connect(self.invalidate)
        if kind == "highlight":
            from ..design.studio_theme import apply_secondary_surface_theme
            from ..design.typography import CONTENT_FONT_STACK
            from ..design.ui_theme import theme_definition
            from ..design.theme_manager import theme_key
            apply_secondary_surface_theme(self)
            foreground = theme_definition(theme_key()).text
            for note in (self.notice,self.source,self.status):
                note.setStyleSheet(f"color:{foreground};font-family:{CONTENT_FONT_STACK};font-size:14px;")
        self.run(self.initialize)

    def _clear_preference(self):
        if self.kind != "highlight" or not self.clear_keys:
            return
        if not self.clear_armed:
            self.clear_armed = True
            self.clear_preference.setText("确认全部清空")
            self.status.setText(f"将清空本机所有工程的 {len(self.clear_keys)} 条精华偏好，不可撤销。"
                                "已采用的剪辑、粗剪及文字记忆会保留。关闭窗口可取消。")
            return
        removed = self.db.clear_highlights(self.clear_keys,confirmed=True)
        self.last_key = None
        self.undo_memory.hide()
        self.owner._taste_offer = None
        memory_events.changed.emit()
        self.inventory()
        self.status.setText(f"已清空 {removed} 条精华偏好，原剪辑未改变。")

    def _reason_changed(self):
        if self.kind == "highlight" and not self.reason.isHidden():
            self.pending = self.candidate()
            self.remember.setEnabled(self.pending is not None)

    def undo_learn(self):
        if not self.last_key or not self.db.forget(self.last_key):
            raise Outdated("该记录已移除")
        self.last_key = None
        self.undo_memory.hide()
        memory_events.changed.emit()
        self.initialize()
        self.status.setText("已撤销这次记忆，原有剪辑未改变。")

    def _selection(self):
        managing = not self.forget.isHidden()
        count = len(self.checked())
        self.apply.setEnabled(not managing and (count > 0 if self.kind == "text" else count == 1))
        self.forget.setEnabled(managing and count == 1)

    def run(self, action):
        try:
            current = (self.owner._project if self.kind == "highlight" else
                       self.page.session.project if self.page is not None else self.owner.project)
            if self.kind == "highlight" and self.db.path != storage().path:
                raise Outdated("本机资料目录已改变")
            if self.project is not current:
                raise Outdated("工程已切换，请重新打开")
            action()
        except (ValueError, Error, OSError, KeyError, RuntimeError, TypeError, AttributeError) as exc:
            self.invalidate()
            self.status.setText("操作未完成，请重新预览 · " + str(exc)[:120])

    def initialize(self):
        self.series.setText(self.db.series_for(self.project))
        self.preview()

    def invalidate(self):
        self.results.clear()
        self.reason.hide()
        self.reason.setCurrentIndex(0)
        self.batch = None
        self.pending = None
        self.forget.hide()
        self.clear_armed = False
        self.clear_keys = ()
        self.clear_preference.setText("清空精华偏好…")
        self.clear_preference.hide()
        self.remember.setEnabled(False)
        self.apply.setEnabled(False)
        self.source.clear()
        self.status.setText("请确认范围并重新预览")

    def switch(self):
        self.db.set_enabled(not self.active)
        memory_events.changed.emit()
        self.initialize()

    def bind(self):
        self.db.bind_series(self.project, self.series.text().strip())
        memory_events.changed.emit()
        self.initialize()

    def scope(self):
        series = self.db.series_for(self.project)
        if not self.db.enabled or self.series.text().strip() != series:
            raise Outdated("已停用或系列已改变")
        return series

    def preference(self):
        if self.kind == "cut":
            from .cut_list import HELD_AS
            row = self.owner.list.current_row()
            if row is None:
                raise ValueError("请先选中一条剪辑候选")
            if row.waits or row.limit == "never":
                raise ValueError("受保护和待复核片段仍须逐条判断")
            target = "remove" if row.cut else "keep"
            manual = getattr(self.owner, "_creator_decision", None) == (row.key, row.kind, row.cut)
            return (HELD_AS.get(row.kind, row.kind), target, {"remove": "剪", "keep": "保留"},
                    row, manual)
        combo = self.owner.style_preset if self.kind == "style" else self.owner.preset
        labels = {str(combo.itemData(i)): combo.itemText(i) for i in range(combo.count())
                  if combo.itemData(i) and combo.itemData(i) != "custom"
                  and combo.model().index(i, 0).flags() & Qt.ItemIsEnabled}
        target = str(combo.currentData() or "")
        return ("字幕样式" if self.kind == "style" else "视频导出", target, labels, combo, target in labels)

    def inputs(self):
        slot, value, labels, control, manual = self.preference()
        return dict(series=self.scope(), current={(self.kind, slot): value},
                    available={self.kind: labels}), control, manual

    def candidate(self):
        if self.kind == "highlight":
            item = self.owner.pending_taste()
            if item and item.target == "dislike":
                target = self.reason.currentData()
                return replace(item, target=target) if target else None
            return item
        if self.kind == "text":
            offered = getattr(self.owner, "_creator_choice", None)
            if not offered or offered[0] != text_key(self.project, mode="original"):
                return None
            return offered[1]
        slot, target, _, _, manual = self.preference()
        if manual:
            return Choice(self.kind, slot, target, self.project.project_id, self.event)
        return None

    def learn(self):
        series = self.scope()
        if not self.pending or self.candidate() != self.pending:
            raise Outdated("原选择已改变")
        item = replace(self.pending, series=series, scope="series" if series else "project")
        origin = "user_edit" if self.kind == "text" else "manual_" + self.kind
        key = self.db.record(item, origin=origin, decision="remember")
        if not key:
            raise Outdated("没有保存")
        if self.kind == "highlight":
            self.owner._taste_offer = None
            self.last_key = key
            self.undo_memory.show()
        memory_events.changed.emit()
        self.preview()
        self.status.setText("已记住 · " + item.evidence + "。需要撤回时可在管理记忆中忘记。")

    def add(self, title, data, conflicts=()):
        item = QListWidgetItem(title + ("\n" + " · ".join(conflicts) if conflicts else ""))
        item.setData(Qt.UserRole, data)
        if conflicts:
            item.setFlags(Qt.NoItemFlags)
        else:
            item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Unchecked)
        self.results.addItem(item)

    def checked(self):
        return [item.data(Qt.UserRole) for item in
                (self.results.item(i) for i in range(self.results.count()))
                if item.checkState() == Qt.Checked]

    def inventory(self):
        self.invalidate()
        self.source.setText("本机所有工程 · 忘记不会改动已采用的字幕")
        entries = self.db.inventory()
        if self.kind == "highlight":
            self.clear_keys = tuple(k for k, item in entries if item.kind == "highlight")
            self.clear_preference.setVisible(bool(self.clear_keys))
        for key, item in entries:
            target = item.target
            if item.kind == "highlight":
                self.add(f"精华 · {highlight_label(item)}    {item.evidence}", key)
                continue
            if item.kind == "cut":
                target = {"keep": "保留", "remove": "剪", "trim": "缩短"}[target]
            self.add(f"{item.source} → {target}    {item.evidence}", key)
        self.forget.show()
        self._selection()
        self.status.setText("请勾选一条要忘记的记录")

    def remove(self):
        chosen = self.checked()
        if len(chosen) != 1:
            raise ValueError("一次请选择一条")
        if not self.db.forget(chosen[0]):
            raise Outdated("记录已移除")
        if chosen[0] == self.last_key:
            self.last_key = None
            self.undo_memory.hide()
        memory_events.changed.emit()
        self.inventory()
        self.status.setText("已忘记。已打开的旧预览不能再应用。")

    def context(self):
        return dict(series=self.scope(), glossary=glossary_pairs(), page=self.page)

    def preview(self):
        self.invalidate()
        self.active = self.db.enabled
        self.toggle.setText("停用记忆" if self.active else "启用本机记忆")
        self.series.setEnabled(self.active)
        self.refresh.setEnabled(self.active)
        self.source.setText("")
        if not self.active:
            self.status.setText("已停用。不会学习或提供建议，仍可管理已保存的记录。")
            return
        if self.kind == "highlight":
            offered = self.owner.pending_taste()
            if offered:
                rejected = offered.target == "dislike"
                self.reason.setVisible(rejected)
                title = self.owner._taste_offer[0]["title"]
                detail = "已忽略，请选择原因" if rejected else highlight_label(offered)
                quoted = title if title.startswith("「") and title.endswith("」") else f"「{title}」"
                self.source.setText(f"{quoted} · {detail}")
            else:
                self.source.setText("加入、忽略或调整起止后，可在这里记住。已保留的片段也能从「更多操作」选作样本。")
            self.pending = self.candidate()
            self.remember.setEnabled(self.pending is not None)
            for item in self.db.highlight_choices(self.project):
                if item.kind == "highlight":
                    self.results.addItem(highlight_label(item) + " · " + item.evidence)
                elif item.kind == "cut":
                    self.results.addItem(f"粗剪 · {item.source} · 仅匹配同类型取舍")
            self.status.setText("个人排序只预览建议。确认加入后才保留起止，可在工作台撤销。")
            return
        self.event = uuid4().hex
        self.pending = self.candidate()
        self.remember.setEnabled(self.pending is not None)
        if self.kind == "text":
            self.source.setText(f"上次确认   {self.pending.source} → {self.pending.target}" if self.pending
                                else "在查找替换或词库中确认修改后，可在此记住。")
            from ..glossary.adaptive_intent import safe_text
            if self.pending and not safe_text(self.pending.source, self.pending.target, self.pending.kind):
                self.pending = None
                self.remember.setEnabled(False)
                self.source.setText("正文已保留。这次修改无法记住。请选择长度相近、不含数字或敏感内容的短词。")
            self.batch = self.db.preview(self.project, **self.context())
            for row in self.batch.rows:
                hit = row.hit
                start, end = hit.span
                excerpt = hit.baseline[max(0, start-16):start] + "【" + hit.original + "】" + hit.baseline[end:end+16]
                question = f"确认是「{row.choice.person}」" if row.choice.person else "确认改词"
                conflicts = tuple(c for c in row.conflicts if c != "请先确认人物身份")
                self.add(f"{hit.start_ms/1000:.2f}s   {excerpt} → {hit.replacement}    {question}\n"
                         f"{hit.reason} · {hit.evidence}", hit.proposal_id, conflicts)
        else:
            live, self.control, _ = self.inputs()
            slot, target, labels, _, _ = self.preference()
            self.source.setText(f"{slot} · 当前选择「{labels.get(target, target)}」")
            for row in self.db.preferences(self.project, **live):
                self.add(f"{row.reason} → {row.label}\n{row.choice.evidence}", row, row.conflicts)
        self._selection()
        hint = ("勾选表示确认这个位置的人物或改词。没有勾选的位置会保留原文。"
                if self.kind == "text" else "采用只更改当前选择，不会执行剪辑或导出。")
        self.status.setText(hint if self.results.count() else "当前范围没有匹配的建议")

    def adopt(self):
        selected = self.checked()
        if not selected:
            raise ValueError("请先勾选要采用的建议")
        if self.kind == "text":
            context = self.context()
            if self.batch != self.db.preview(self.project, **context):
                raise Outdated("字幕或记忆已变更")
            context["people"] = {(r.hit.cue_id, r.hit.span[0]): r.choice.person for r in self.batch.rows
                                 if r.hit.proposal_id in selected and r.choice.person}
            current = self.db.preview(self.project, **context)
            self.db.confirm(self.project, self.page.session.undo_stack, current, selected,
                            confirmed=True, **context)
        else:
            if len(selected) != 1:
                raise ValueError("请只选择一个预设或取舍")
            live, control, _ = self.inputs()
            if control != self.control:
                raise Outdated("当前候选已切换")
            target = self.db.accept_preference(self.project, selected[0], confirmed=True, **live)
            if self.kind == "cut":
                self.owner.decided.emit(dict.fromkeys(control.members, target == "remove"))
                self.owner._creator_decision = None
            else:
                index = control.findData(target)
                if index < 0:
                    raise Outdated("预设已移除")
                control.setCurrentIndex(index)
                if self.kind == "style":
                    self.owner._preset_activated(index)
        self.accept()
