"""Desktop recipe editor. Only '保存到系列' changes the stored series binding."""
from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFormLayout, QHBoxLayout,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton,
                               QSpinBox, QTabWidget, QVBoxLayout, QWidget)

from ..caption_style.style_presets import StylePresetStore
from ..exports.export_presets import PRODUCT_PRESETS, load_user_presets
from ..projects.series_store import SeriesStore
from ..recognition.recognition_plans import RECOGNITION_PLANS
from ..recognition.recognition_profiles import ProjectProfileStore
from ..subtitle_rules.language_rules import SUPPORTED_REQUESTS
from ..subtitle_rules.subtitle_translation import TARGET_LABELS, TARGETS
from .profile import FORMATS, bind_series, resolve_series


LABELS = dict(srt="SRT", ass="ASS", jianying="剪映草稿", video="压制成片")


def _combo(rows, selected):
    box = QComboBox()
    for key, label in rows:
        box.addItem(label, key)
    if box.findData(selected) < 0:
        box.addItem(f"未找到 · {selected}", selected)
    box.setCurrentIndex(box.findData(selected))
    return box


def _number(value, lo, hi, suffix=""):
    box = QDoubleSpinBox() if isinstance(lo, float) else QSpinBox()
    box.setRange(lo, hi)
    if isinstance(box, QDoubleSpinBox):
        box.setSingleStep(.1)
    box.setValue(value)
    box.setSuffix(suffix)
    return box


def _choices(view, entries, chosen):
    view.clear()
    options = dict(entries)
    for key in chosen:
        options.setdefault(key, f"当前未找到 · {key}")
    for key, label in options.items():
        row = QListWidgetItem(label, view)
        row.setToolTip(key)
        row.setData(Qt.UserRole, key)
        row.setCheckState(Qt.Checked if key in chosen else Qt.Unchecked)
    if not options:
        row = QListWidgetItem("本机还没有可选记录", view)
        row.setFlags(Qt.NoItemFlags)


def _checked(view):
    return tuple(view.item(i).data(Qt.UserRole) for i in range(view.count())
                 if view.item(i).checkState() == Qt.Checked)


class ProfileDialog(QDialog):
    def __init__(self, profile, parent):
        super().__init__(parent)
        from ..studio.studio_finish_flow import glossary_catalog_labels
        self.profile = profile
        self.bound = False
        self.setObjectName("automationProfile")
        self.setWindowTitle("编辑自动化配方")
        self.resize(620, 585)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 22, 22, 20)
        layout.setSpacing(14)
        self.name = QLineEdit(profile.name)
        self.name.setPlaceholderText("为这份配方命名")
        top = QFormLayout()
        top.addRow("配方名称", self.name)
        layout.addLayout(top)
        tabs = QTabWidget()
        layout.addWidget(tabs, 1)

        def page(label):
            tab = QWidget()
            form = QFormLayout(tab)
            form.setContentsMargins(18, 20, 18, 18)
            form.setSpacing(12)
            form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
            tabs.addTab(tab, label)
            return form

        first = page("识别和系列")
        self.series = _combo([("", "不绑定系列"), *((r.id, r.name) for r in SeriesStore().list())], profile.series_id)
        first.addRow("系列文件夹", self.series)
        plans = [(p.key, p.label + (" · 云端" if p.cloud else " · 本机"))
                 for p in RECOGNITION_PLANS if p.key != "custom"]
        plans += [("saved:" + p.id, "我的方案 · " + p.name) for p in ProjectProfileStore().list()]
        self.plan = _combo(plans, "saved:" + profile.recognition_profile_id
                           if profile.recognition_profile_id else profile.recognition_plan)
        first.addRow("识别方案", self.plan)
        self.language = _combo([(lang, {"auto": "自动识别", "zh": "中文"}.get(lang, TARGET_LABELS.get(lang, lang)))
                                for lang in SUPPORTED_REQUESTS], profile.language)
        first.addRow("素材语言", self.language)
        self.speakers = _number(profile.expected_speakers, 0, 6, " 人")
        self.speakers.setSpecialValueText("自动判断")
        first.addRow("说话人数", self.speakers)
        self.coverage = _combo([("all_dialogue", "全部对话"), ("host_priority", "主播优先"),
                                ("host_only", "只保留主播")], profile.dialogue_coverage_mode)
        first.addRow("对话范围", self.coverage)
        self.voiceprints = QListWidget()
        self.voiceprints.setMinimumHeight(88)
        first.addRow("主播声纹", self.voiceprints)

        second = page("词库和翻译")
        self.inherit = QCheckBox("同时启用系列自己的词库和共用词库")
        self.inherit.setChecked(profile.use_series_glossaries)
        second.addRow("系列词库", self.inherit)
        self.glossaries = QListWidget()
        self.glossaries.setMinimumHeight(112)
        _choices(self.glossaries, glossary_catalog_labels(), profile.glossary_ids)
        second.addRow("附加词库", self.glossaries)
        self.translation = _combo([("off", "不翻译"), ("hy-mt3", "本机 Hy-MT3 · 双语"),
                                   ("text-ai", "已配置的文字 AI · 可能收费")], profile.translation)
        self.target = _combo([(lang, TARGET_LABELS[lang]) for lang in TARGETS], profile.translation_target)
        second.addRow("翻译", self.translation)
        second.addRow("翻译成", self.target)
        second.addRow(QLabel("Hy-MT3 只在本机运行。选择文字 AI 会把字幕发给已配置的服务。"))

        third = page("粗剪和导出")
        self.cut = _combo([("off", "不剪停顿"), ("silence", "仅剪静音"), ("smart", "智能口播 · FireRedVAD")],
                          profile.pause_mode)
        third.addRow("停顿处理", self.cut)
        self.minimum = _number(profile.minimum_pause_s, .5, 3600., " 秒")
        self.padding = _number(profile.padding_s, 0., 60., " 秒")
        third.addRow("最短停顿", self.minimum)
        third.addRow("两侧各留", self.padding)
        styles = [("", "跟随系列或默认样式")]
        styles += [(key, style.name) for key, style in StylePresetStore().all().items()]
        self.style_choice = _combo(styles, profile.style_preset)
        third.addRow("字幕样式", self.style_choice)
        exports = QHBoxLayout()
        self.formats = {}
        for key in FORMATS:
            box = QCheckBox(LABELS[key])
            box.setChecked(key in profile.exports)
            self.formats[key] = box
            exports.addWidget(box)
        third.addRow("导出内容", exports)
        presets = [(p["id"], p.get("label") or p["id"]) for p in [*PRODUCT_PRESETS, *load_user_presets()]]
        self.render = _combo(presets, profile.render_preset)
        third.addRow("压制预设", self.render)

        last = page("命名和重试")
        self.naming = QLineEdit(profile.naming_template)
        last.addRow("文件名", self.naming)
        hint = QLabel("可用 {stem} 原名、{series} 系列名、{index:02d} 序号、{hash} 内容摘要。")
        hint.setWordWrap(True)
        last.addRow("", hint)
        self.retries = _number(profile.retries, 0, 10, " 次")
        self.parallel = _number(profile.max_concurrency, 1, 4, " 条")
        self.skip = QCheckBox("跳过内容、配方和输出清单都一致的素材")
        self.skip.setChecked(profile.skip_processed)
        last.addRow("失败重试", self.retries)
        last.addRow("最多并发", self.parallel)
        last.addRow("", self.skip)
        last.addRow("", QLabel("同一时间只执行一项识别、后处理或压制。"))

        buttons = QHBoxLayout()
        self.bind = QPushButton("保存到系列")
        self.bind.setAutoDefault(False)
        self.bind.clicked.connect(lambda: self._save(True))
        buttons.addWidget(self.bind)
        buttons.addStretch()
        cancel = QPushButton("取消")
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        self.apply = QPushButton("应用到队列")
        self.apply.setDefault(True)
        self.apply.setProperty("primary", True)
        self.apply.clicked.connect(lambda: self._save(False))
        buttons.addWidget(self.apply)
        layout.addLayout(buttons)
        self.series.currentIndexChanged.connect(self._voices)
        self.translation.currentIndexChanged.connect(self._refresh)
        self.cut.currentIndexChanged.connect(self._refresh)
        self.formats["video"].toggled.connect(self._refresh)
        self._voices()
        self._refresh()

    def _refresh(self):
        self.target.setEnabled(self.translation.currentData() != "off")
        self.render.setEnabled(self.formats["video"].isChecked())
        for field in (self.minimum, self.padding):
            field.setEnabled(self.cut.currentData() != "off")

    def _voices(self):
        from ..recognition.speakers import load_host_voiceprint_registry
        sid = self.series.currentData()
        self.bind.setEnabled(bool(sid))
        self.inherit.setEnabled(bool(sid))
        entries = []
        store = SeriesStore()
        rec = store.get(sid) if sid else None
        if rec:
            bank = store.load_voiceprints(sid)
            entries.extend((c.cast_id, "系列 · " + c.name) for c in rec.cast if c.cast_id in bank)
        try:
            entries.extend(("registry:" + h["id"], "本机 · " + h["name"])
                           for h in load_host_voiceprint_registry()["hosts"])
        except (ValueError, TypeError, OSError, ImportError):
            pass
        if self.voiceprints.count():
            chosen = tuple(k for k in _checked(self.voiceprints) if k.startswith("registry:"))
        else:
            chosen = self.profile.host_voiceprint_ids
        _choices(self.voiceprints, entries, chosen)

    def _save(self, bind):
        key = self.plan.currentData()
        try:
            profile = replace(self.profile, name=self.name.text().strip(), series_id=self.series.currentData(),
                              recognition_plan="custom" if key.startswith("saved:") else key,
                              recognition_profile_id=key[6:] if key.startswith("saved:") else "",
                              language=self.language.currentData(), expected_speakers=self.speakers.value(),
                              dialogue_coverage_mode=self.coverage.currentData(), glossary_ids=_checked(self.glossaries),
                              use_series_glossaries=self.inherit.isChecked(), host_voiceprint_ids=_checked(self.voiceprints),
                              translation=self.translation.currentData(), translation_target=self.target.currentData(),
                              pause_mode=self.cut.currentData(), minimum_pause_s=self.minimum.value(),
                              padding_s=self.padding.value(), style_preset=self.style_choice.currentData(),
                              exports=tuple(k for k, b in self.formats.items() if b.isChecked()),
                              render_preset=self.render.currentData(), naming_template=self.naming.text().strip(),
                              retries=self.retries.value(), skip_processed=self.skip.isChecked(),
                              max_concurrency=self.parallel.value())
            if bind:
                bind_series(profile.series_id, profile)
            else:
                resolve_series(profile)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "检查配方", str(exc))
            return
        self.profile, self.bound = profile, bind
        self.accept()
