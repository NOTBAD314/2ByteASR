"""「个人化识别」: the switches and the list of what 智能听校 has learned. A tab of the 兔白记忆 window.

Everything here calls listen_learning; the page keeps no state of its own.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QCheckBox, QFileDialog, QGridLayout, QMessageBox, QVBoxLayout, QWidget

from ..i18n import tr
from . import listen_learning as learning
from .listen_intent import DECISION_LABELS, INTENT_LABELS

SWITCHES = {
    "enabled": "启用个人化识别改进",
    "explicit_only": "只从智能听校的明确决定中学习",
    "recommend_from_edits": "从日常修改中推荐可以学习的情况",
    "use_streamer": "使用已确认的主播数据",
    "suggestions_only": "只给建议，不自动改字",
    "auto_apply": "自动应用高可信修正",
    "keep_audio": "保留短音频证据",
    "shadow_mode": "影子模式：提示类似案例和以前的改法",
}
HINTS = {
    "enabled": "关闭后，识别不再读取这些样本，听校里的决定也不再记下。已有的样本保留。",
    "explicit_only": "只有在智能听校里听过并确认、或者主动标记为识别修正的修改才会成为样本。",
    "recommend_from_edits": "打开后，平时改字时会提示「这像是识别错误，要记下来吗」。不点确认就不会学习。",
    "use_streamer": "同一位已确认的主播的样本算得更重，别的主播的算得更轻。说话人编号（S00）不算身份。",
    "suggestions_only": "学到的写法只作为建议出现，由你决定是否采用。",
    "auto_apply": "仅当至少三份录音的修正一致，才可在听校中点「听后应用」。听完疑点且核实原声后自动改这一处，可撤销。",
    "keep_audio": "默认只记录素材和时间位置。打开后才会另存很短的一段声音，关闭时一并删除。",
    "shadow_mode": "只在智能听校里调整先听哪一处、多显示一句提示，不会删字或改字，也不影响识别。关闭后影子模型也停用。",
}
PAGE = 200


class _PersonalChanges(QObject):
    changed = Signal(str)


# A panel may be opened before or after the Studio page. Connections end with the receiver.
personal_changes = _PersonalChanges()


def _when(value):
    return datetime.fromtimestamp(value).strftime("%Y-%m-%d %H:%M") if value else "—"


def trouble(counts):
    """What the page says when the samples cannot be read."""
    first = str(tr("学习样本库打不开。为了不误删，识别时会保留所有被怀疑的字。"))
    more = {"damaged": tr("样本库的文件已损坏或被清空，里面的样本读不出来。可以按「重新开始一个空的样本库」；损坏的文件会改名留在原来的文件夹。"),
            "busy": tr("样本库正被另一个程序占用，过一会儿再打开这一页。"),
            "newer": tr("样本库由较新的版本写入，请用那个版本打开。")}.get(counts.get("problem"), "")
    return f"{first} {more}".strip()


def agreed(counts):
    """How the shadow suggestions compare with what the person decided afterwards. Counts, never a rate."""
    similar, fixes = counts["suggestions"]["similar"], counts["suggestions"]["correction"]
    if not similar["made"] and not fixes["made"]:
        return ""
    said = str(tr("影子提示：类似案例提示过 {made} 处，之后你决定了 {answered} 处，{agreed} 处和提示一样；以前的改法提示过 {fixes} 处，你决定了 {fixed} 处，{same} 处改得一样。",
                  made=similar["made"], answered=similar["answered"], agreed=similar["agreed"],
                  fixes=fixes["made"], fixed=fixes["answered"], same=fixes["agreed"]))
    if similar["answered"] + fixes["answered"] < 20:
        said += " " + str(tr("还不到 20 处，看不出准不准。"))
    return said


def summary(counts):
    """The two lines above the list: what was learned, and what the small model may say about itself."""
    if not counts.get("readable", True):
        return trouble(counts), ""
    first = str(tr("已确认多字 {errors} 处 · 确认有说 {real} 处 · 可用样本 {samples} 条（带声音测量 {measured} 条）· 来自 {media} 份录音",
                   errors=counts["confirmed_errors"], real=counts["confirmed_real"], samples=counts["samples"],
                   measured=counts["model_samples"], media=counts["media"]))
    shadow = counts["shadow"]
    if shadow["state"] == "ready":
        second = (str(tr("影子模型：只参与排序，不会删字。事后有 {answered} 处得到了你的确认，其中 {agreed} 处与它的估计一致。",
                         answered=shadow["answered"], agreed=shadow["agreed"])) if shadow["evidence"] != "none" else
                  str(tr("影子模型：只参与排序，不会删字。还没有证据说明它带来了改善。")))
    elif shadow["state"] == "not_better":
        second = str(tr("影子模型：在留出的录音上不比直接看比例更准，暂不参与排序。"))
    else:
        second = str(tr("影子模型：数据不足，不估计也不影响任何结果（需要 {need} 条带声音测量的样本、来自至少 {media} 份录音，现在 {have} 条）。",
                        need=shadow["need_samples"], media=shadow["need_media"], have=shadow["samples"]))
    if counts.get("synthetic"):
        second += " " + str(tr("这是练习用的模拟数据，不是你的确认。"))
    return first, "\n".join(filter(None, (second, agreed(counts))))


def rows_of(samples):
    """The list's rows: time, decision (marked when it came from a file), type, word, line, corrected line, model, state."""
    result = []
    for row in samples:
        state = tr("已失效") if not row["valid"] else tr("已停用") if row["disabled"] else tr("可用")
        decision = tr(DECISION_LABELS.get(row["decision"], row["decision"] or ""))
        if row.get("origin") == "import":                   # somebody's answer in a file, not one heard here
            decision = tr("{decision}（导入）", decision=decision)
        result.append((_when(row["updated"] or row["created"]), decision, tr(INTENT_LABELS.get(row["intent"], row["intent"] or "")), row["suspect"], row["original"],
                       row["corrected"] if row["corrected"] != row["original"] else "", row["model"], state))
    return result


class PersonalPanel(QWidget):
    def __init__(self, owner=None, *, path=None):
        from .adaptive_ui import _button, _label, _line, _table
        super().__init__(owner)
        self.path, self.samples = path, []
        layout = QVBoxLayout(self)
        layout.setSpacing(5)
        layout.setContentsMargins(0, 8, 0, 0)
        self.counts, self.shadow = _label(""), _label("")
        layout.addWidget(self.counts)
        self.fresh = _button("重新开始一个空的样本库", self._fresh)
        self.fresh.hide()
        _line(layout, self.fresh, None)
        layout.addWidget(self.shadow)
        self.switches = {}
        grid = QGridLayout()
        grid.setHorizontalSpacing(24)
        grid.setVerticalSpacing(2)
        grid.setColumnStretch(2, 1)
        for row, pair in enumerate((("enabled", "explicit_only"), ("suggestions_only", "auto_apply"),
                                    ("recommend_from_edits", "use_streamer"), ("keep_audio", "shadow_mode"))):
            for column, key in enumerate(pair):
                box = self.switches[key] = QCheckBox(str(tr(SWITCHES[key])))
                box.setToolTip(str(tr(HINTS[key])))
                grid.addWidget(box, row, column)
        layout.addLayout(grid)
        self.switches["auto_apply"].clicked.connect(self._toggle_auto)
        self.switches["suggestions_only"].clicked.connect(self._toggle_suggestions)
        self.switches["enabled"].clicked.connect(self._toggle_enabled)
        self.save = _button("保存个人化设置", self._save, primary=True)
        rules = str(tr("只学习你在智能听校里亲耳确认的结果。剪辑需要的修改、不确定和跳过不会被学习，程序和 AI 的判断也不算。"))
        privacy = str(tr("主播沿用兔白记忆中确认的名字。短音频只保存在本机，关掉保留选项会删除已有片段。"))
        _line(layout, _label(rules + "\n" + privacy), self.save).setStretch(0, 1)
        self.table = _table({"时间": 145, "你的决定": 115, "学到的类型": 96, "字词": 78, "原句": 176, "改成": 166,
                             "模型": 110, "状态": 70}, multi=True)
        self.table.setAccessibleName(str(tr("已学习的样本")))
        self.table.setMinimumHeight(110)
        layout.addWidget(self.table, 1)
        self.disable = _button("停用所选", lambda: self._each(lambda key: learning.disable_sample(key, True, path=self.path)))
        self.enable = _button("重新启用", lambda: self._each(lambda key: learning.disable_sample(key, False, path=self.path)))
        self.delete = _button("删除所选", self._delete)
        self.undo = _button("撤销最近一次学习", self._undo)
        self.picked = (self.disable, self.enable, self.delete)
        _line(layout, *self.picked, self.undo, None, _button("导入样本", self._import), _button("导出样本", self._export),
              _button("清空听校学习数据", self._clear))
        self.notice = _label("")
        layout.addWidget(self.notice)
        self.table.itemSelectionChanged.connect(self._picked)
        self.reload()

    # ---- reading

    def reload(self, message=""):
        from .adaptive_ui import _fill
        options = learning.settings(self.path)              # neither of the two raises: a broken file gives defaults
        counts = learning.stats(path=self.path)
        try:
            self.samples = learning.samples(PAGE, path=self.path) if counts.get("readable", True) else []
        except Exception:                                    # the window stays usable whatever the file is
            self.samples, counts = [], dict(counts, readable=False)
        for key, box in self.switches.items():
            box.setChecked(bool(options[key]))
        self._confirmed_auto = options["enabled"] and options["auto_apply"] and not options["suggestions_only"]
        self.switches["auto_apply"].setChecked(self._confirmed_auto)
        self.switches["auto_apply"].setEnabled(options["enabled"])
        self.fresh.setVisible(counts.get("problem") == "damaged")
        first, second = summary(counts)
        self.counts.setText(first)
        self.shadow.setText(second)
        _fill(self.table, rows_of(self.samples))
        self.undo.setEnabled(learning.can_undo(self.path))
        self._picked()
        self.notice.setText(str(message))

    def _picked(self):
        chosen = bool(self.table.selectionModel().selectedRows())
        for button in self.picked:
            button.setEnabled(chosen)

    def _chosen(self):
        from .adaptive_ui import _selection
        return [self.samples[i]["id"] for i in _selection(self.table) if i < len(self.samples)]

    def _ask(self, text):
        return QMessageBox.question(self, str(tr("个人化识别")), str(text), QMessageBox.Yes | QMessageBox.No,
                                    QMessageBox.No) == QMessageBox.Yes

    # ---- changing

    def _toggle_auto(self, checked):
        self._confirmed_auto = bool(checked and self._ask(tr(
            "开启后，至少三份录音的修正一致时，可点「听后应用」。听完疑点并核实原声后自动改这一处，不再询问。可以撤销，不会学回这次自动修改。要开启吗？")))
        self.switches["auto_apply"].setChecked(self._confirmed_auto)
        self.switches["suggestions_only"].setChecked(not self._confirmed_auto)

    def _toggle_suggestions(self, checked):
        if checked:
            self._toggle_auto(False)

    def _toggle_enabled(self, checked):
        self.switches["auto_apply"].setEnabled(checked)
        if not checked:
            self._toggle_auto(False)

    def _changed(self, message):
        self.reload(message)
        personal_changes.changed.emit(learning._key(self.path))

    def _save(self):
        patch = {key: box.isChecked() for key, box in self.switches.items()}
        patch["auto_apply"] = bool(self._confirmed_auto and patch["auto_apply"] and patch["enabled"]
                                   and not patch["suggestions_only"])
        try:
            learning.configure(patch, path=self.path)
        except Exception as error:
            return self.reload(tr("没有保存：{error}", error=tr(str(error))))
        self._changed(tr("个人化设置已保存。"))

    def _each(self, change):
        count = sum(bool(change(key)) for key in self._chosen())
        self._changed(tr("已处理 {count} 条样本。", count=count))

    def _delete(self):
        keys = self._chosen()
        if keys and self._ask(tr("删除所选的 {count} 条样本？删除后不能恢复。", count=len(keys))):
            self._each(lambda key: learning.delete_sample(key, path=self.path))

    def _undo(self):
        try:
            done = learning.undo_recent(path=self.path)
        except Exception as error:
            return self.reload(tr("没有撤销：{error}", error=tr(str(error))))
        self._changed(tr("已撤销最近一次学习。") if done else tr("没有可以撤销的学习。"))

    def _fresh(self):
        if not self._ask(tr("重新开始一个空的样本库？以前听过的结果都不在里面，识别也不再因此保留所有被怀疑的字。损坏的文件会改名留在原来的文件夹。")):
            return
        try:
            kept = learning.start_fresh(path=self.path)
        except Exception as error:
            return self.reload(tr("没有重新开始：{error}", error=tr(str(error))))
        self._changed(tr("已换成空的样本库。损坏的文件留作「{name}」。", name=Path(kept).name))

    def _export(self):
        target, _ = QFileDialog.getSaveFileName(self, str(tr("导出听校学习样本")), "listen-samples.jsonl", "JSON Lines (*.jsonl)")
        if not target:
            return
        try:
            self.reload(tr("已导出 {count} 条样本。文件里有字幕原文，请妥善保管。", count=learning.export(target, path=self.path)))
        except Exception as error:
            self.reload(tr("没有导出：{error}", error=tr(str(error))))

    def _import(self):
        source, _ = QFileDialog.getOpenFileName(self, str(tr("导入听校学习样本")), "", "JSON Lines (*.jsonl)")
        if not source:
            return
        try:
            result = learning.import_(source, path=self.path)
        except Exception as error:
            return self.reload(tr("没有导入：{error}", error=tr(str(error))))
        said = str(tr("新增 {added} 条，更新 {replaced} 条，跳过 {skipped} 条。可以用「撤销最近一次学习」整批撤回。",
                      added=result["added"], replaced=result["replaced"], skipped=result["skipped"]))
        if result["kept_own"]:
            said += " " + str(tr("另有 {count} 处你在这台电脑上已经决定过，保留你自己的。", count=result["kept_own"]))
        self._changed(said)

    def clear_all(self):
        """Without asking: the caller has asked. A store that cannot be opened is reported, never raised."""
        try:
            count = learning.clear(path=self.path)
        except Exception as error:
            return self.reload(tr("没有清空：{error}", error=tr(str(error))))
        self._changed(tr("已清空 {count} 条样本。", count=count))

    def _clear(self):
        if self._ask(tr("清空智能听校学到的全部样本？此操作无法撤销，工程、字幕和兔白记忆不受影响。")):
            self.clear_all()
