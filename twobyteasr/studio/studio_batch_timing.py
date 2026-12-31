"""Preview and apply scoped timing rules without moving other speakers.

2026-12-18 (user): the result shows at once, in the window and on the timeline behind it; ``套用`` writes it
as one undo step.
"""
from bisect import bisect_left
from collections import defaultdict, deque
from dataclasses import dataclass
import json

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QGridLayout, QHBoxLayout, QInputDialog, QLabel, QPlainTextEdit,
    QPushButton, QSpinBox, QStackedWidget, QVBoxLayout,
)

from ..i18n import tr
from ..projects.document_read import read_fields
from ..projects.project_range import clock_text, range_points
from ..projects.studio_project import studio_settings_path
from ..timeline.caption_frame_time import project_frame_rate
from ..timeline.studio_edit_sequence import map_timing_to_source, source_cue_id_of, timeline_duration_ms
from ..timeline.timeline_cue_gesture import CueInterval


@dataclass(frozen=True)
class TimingRules:
    start_delta: int = 0
    end_delta: int = 0
    shift: int = 0
    min_gap: int = 0
    fill_gap: int = 0
    min_duration: int = 50
    max_duration: int = 0
    frame_rate: float = 0


def preview(cues, targets, protected, rules, duration, *, preserves_pause=None):
    by_speaker = defaultdict(list)
    original = {}
    for cue in cues:
        by_speaker[cue.speaker_id].append(cue)
        original[cue.id] = CueInterval(cue.start_ms, cue.end_ms, cue.speaker_id)
    proposed = dict(original)
    issues = {}
    candidates = targets - protected
    for cue_id in candidates:
        cue = original[cue_id]
        start = cue.start_ms + rules.shift + rules.start_delta
        end = cue.end_ms + rules.shift + rules.end_delta
        if rules.max_duration and end - start > rules.max_duration:
            issues[cue_id] = "duration_too_long"
            continue
        if end - start < rules.min_duration:
            end = start + rules.min_duration
        if rules.frame_rate:
            start, end = (round(round(point * rules.frame_rate / 1000) * 1000 / rules.frame_rate)
                          for point in (start, end))
        if not 0 <= start <= end - rules.min_duration or end > duration:
            issues[cue_id] = "outside_project"
            continue
        proposed[cue_id] = CueInterval(start, end, cue.speaker_id)

    for lane in by_speaker.values():
        lane.sort(key=lambda row: (row.start_ms, row.end_ms, row.id))
        pending = deque(range(len(lane) - 1))
        while pending:
            index = pending.popleft()
            left, right = lane[index:index + 2]
            a, b = proposed[left.id], proposed[right.id]
            old_gap = right.start_ms - left.end_ms
            gap = b.start_ms - a.end_ms
            if gap < min(old_gap, rules.min_gap):
                for position, item in ((index, left), (index + 1, right)):
                    if proposed[item.id] != original[item.id]:
                        issues[item.id] = "same_speaker_overlap" if gap < 0 else "minimum_gap_requires_review"
                        proposed[item.id] = original[item.id]
                        pending.extend(i for i in (position - 1, position) if 0 <= i < len(lane) - 1)
    # A fill does not cross a new entrance on another lane. An existing
    # overlap stays on its original tracks and receives no timing changes
    # on the other speaker's lane.
    starts = sorted(cue.start_ms for cue in proposed.values())

    for lane in by_speaker.values():
        for left, right in zip(lane, lane[1:]):
            a, b = proposed[left.id], proposed[right.id]
            gap = b.start_ms - a.end_ms
            if left.id not in candidates or left.id in issues or gap < 0:
                continue
            if 0 <= gap < rules.min_gap:
                # Leave existing speech-bearing tails in place. A shorter cue
                # requires an explicit offset or an acoustically reviewed edit.
                issues[left.id] = "minimum_gap_requires_review"
            elif rules.min_gap <= gap <= rules.fill_gap and gap > rules.min_gap:
                end = b.start_ms - rules.min_gap
                if rules.max_duration and end - a.start_ms > rules.max_duration:
                    continue
                if bisect_left(starts, end) > bisect_left(starts, a.end_ms):
                    issues[left.id] = "other_speaker_overlap"
                    continue
                if preserves_pause is not None and preserves_pause(left, right):
                    issues[left.id] = "measured_pause"
                    continue
                proposed[left.id] = CueInterval(a.start_ms, end, a.speaker_id)

    changes = {key: value for key, value in proposed.items() if value != original[key]}
    return changes, issues


_FIELDS = (
    ("shift", "整体偏移", -60000, 60000, 0),
    ("start_delta", "起点偏移", -60000, 60000, 0),
    ("end_delta", "终点偏移", -60000, 60000, 0),
    ("min_gap", "同一说话人最小间隔", 0, 5000, 0),
    ("fill_gap", "接上多短的空隙", 0, 5000, 500),
    ("min_duration", "最短时长", 50, 5000, 50),
    ("max_duration", "最长时长", 0, 60000, 0),
)
# Where the sliders end; a larger number is typed.
_EVERYDAY = dict(shift=(-1000, 1000), start_delta=(-500, 500), end_delta=(-500, 500), min_gap=(0, 500),
                 fill_gap=(0, 1500), min_duration=(50, 2000), max_duration=(1000, 12000))
_PLACES = dict(shift=(0, 0), start_delta=(1, 0), end_delta=(2, 0), min_gap=(3, 0),
               min_duration=(0, 1), max_duration=(1, 1), fill_gap=(2, 1))
_MESSAGES = {
    "duration_too_long": "超过最长时长，待检查",
    "outside_project": "会超出工程或产生无效时码",
    "same_speaker_overlap": "会增加同一说话人的重叠",
    "minimum_gap_requires_review": "需要检查语音尾部才能设置最小间隔",
    "mapping": "时间无法无损映射到原片，本批暂停套用",
    "other_speaker_overlap": "延长会盖到其他字幕，已保留空白",
    "measured_pause": "词时码显示这里有明确停顿，已保留空白",
}

_PRESET_KEY = "batch_caption_timing_presets"


def _preset_settings():
    path = studio_settings_path()
    try:
        settings = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        settings = {}
    if not isinstance(settings, dict):
        raise ValueError("工作台设置格式无效")
    return path, settings


def load_timing_presets():
    try:
        _, settings = _preset_settings()
    except (OSError, ValueError):
        return {}
    data = settings.get(_PRESET_KEY, {})
    if not isinstance(data, dict):
        return {}
    return {name: values for name, values in data.items() if isinstance(values, dict)}


def save_timing_preset(name, values):
    from ..storage.studio_settings import update_settings

    def mutate(settings):
        presets = settings.get(_PRESET_KEY)
        if not isinstance(presets, dict):
            presets = {}
        clean = {key: min(hi, max(lo, int(values.get(key, initial)))) for key, _, lo, hi, initial in _FIELDS}
        clean["frame_snap"] = bool(values.get("frame_snap"))
        settings[_PRESET_KEY] = {**presets, name: clean}

    update_settings(studio_settings_path(), mutate)


def protected_cue_ids(project, cues, locked_speakers):
    from ..subtitle_rules.display_continuity import boundary_blocked
    from ..timeline.studio_caption_timeline import KEY

    locked = set(locked_speakers)
    confirmations = project.studio_state.get("review_confirmations") or {}
    receipts = (read_fields(project, 'studio_state').get(KEY) or {}).get("instances") or {}
    return {cue.id for cue in cues if (
        cue.speaker_id in locked or confirmations.get(cue.id)
        or confirmations.get(source_cue_id_of(cue.id))
        or boundary_blocked(cue, receipts.get(cue.id))
        or (receipts.get(cue.id) or {}).get("protected_start")
    )}


def show(page):
    project = page.project
    if project is None:
        return
    from ..design.dialog_dress import attach
    from ..design.soft_widgets import SegmentedControl
    from ..design.theme_manager import theme_key
    from ..design.ui_theme import theme_definition
    from ..design.ui_widgets import SwitchControl
    from .studio_cue_table import _speaker_color
    from .timing_parts import CompareStrip, RuleSlider, StripCue, above_timeline
    timeline = page.timeline
    cues = list(timeline._timeline_cue_by_id.values())
    order = sorted(cues, key=lambda cue: (cue.start_ms, cue.end_ms, cue.id))
    selected = set(page.selected_cue_ids())
    active = timeline._timeline_cue_by_id.get(page.selected_cue_id)
    in_point, out_point = range_points(project)
    protected = protected_cue_ids(project, cues, timeline.locked_speakers)
    duration = timeline_duration_ms(project)
    fps = project_frame_rate(project)
    theme = theme_definition(theme_key())
    dialog = QDialog(page)
    dialog.setObjectName("BatchCaptionTiming")
    dialog.setWindowTitle(tr("批量调整字幕时间"))
    column = QVBoxLayout(dialog)
    column.setContentsMargins(11, 0, 11, 11)
    column.setSpacing(12)
    counts = QLabel(dialog)
    counts.setWordWrap(True)
    counts.setStyleSheet(f"background:transparent; color:{theme.text_secondary};")
    details = QPushButton(tr("看明细"), dialog)
    details.setCheckable(True)
    details.setAutoDefault(False)
    details.setStyleSheet(f"QPushButton {{background:transparent; border:0; padding:0 4px; color:{theme.accent_text};"
                          " font-weight:700;} QPushButton:disabled {color:transparent;}")
    line = QHBoxLayout()
    line.addWidget(counts, 1)
    line.addWidget(details)
    column.addLayout(line)
    pages = QStackedWidget(dialog)
    strip = CompareStrip(96, pages)
    changes_view = QPlainTextEdit(pages)
    changes_view.setReadOnly(True)
    changes_view.setStyleSheet(f"QPlainTextEdit {{background:{theme.input_surface}; border:0; border-radius:12px;"
                               f" padding:8px 10px; color:{theme.text_secondary};}}")
    pages.addWidget(strip)
    pages.addWidget(changes_view)
    pages.setFixedHeight(96)
    column.addWidget(pages)

    preset = QComboBox(dialog)
    preset.setAccessibleName(tr("时间轴预设"))
    preset.addItem(tr("视频剪辑"), ("builtin", 500))
    preset.addItem(tr("专业字幕"), ("builtin", 0))
    saved_presets = load_timing_presets()
    for name in sorted(saved_presets):
        preset.addItem(name, ("saved", name))
    scope = QComboBox(dialog)
    scope.setAccessibleName(tr("范围"))
    same_speaker = {cue.id for cue in cues if active is not None and cue.speaker_id == active.speaker_id}
    in_range = {cue.id for cue in cues if in_point is not None and out_point is not None
                and in_point <= cue.start_ms < cue.end_ms <= out_point}
    scopes = dict(selected=selected, speaker=same_speaker, range=in_range, all={cue.id for cue in cues})
    for label, key in ((tr("选中 {count} 条", count=len(selected)), "selected"), (tr("当前说话人"), "speaker"),
                       (tr("入出点之间"), "range"), (tr("全部字幕"), "all")):
        if scopes[key] or key == "all":
            scope.addItem(label, key)
    choices = QHBoxLayout()
    choices.setSpacing(18)
    choices.addWidget(SegmentedControl(preset, dialog), 1)
    choices.addWidget(SegmentedControl(scope, dialog), 1)
    column.addLayout(choices)

    rules_grid = QGridLayout()
    rules_grid.setHorizontalSpacing(34)
    rules_grid.setVerticalSpacing(8)
    rules_grid.setColumnStretch(0, 1)
    rules_grid.setColumnStretch(1, 1)
    controls = {}
    for key, title, low, high, initial in _FIELDS:
        spin = QSpinBox(dialog)
        spin.setObjectName(f"BatchCaptionTiming_{key}")
        spin.setRange(low, high)
        spin.setValue(initial)
        spin.setSuffix(" ms")
        controls[key] = spin
        rules_grid.addWidget(RuleSlider(title, spin, _EVERYDAY[key], unlimited=key == "max_duration", parent=dialog),
                             *_PLACES[key])
    align = SwitchControl(tr("对齐影片的帧"), dialog)
    align.setEnabled(bool(fps))
    rules_grid.addWidget(align, 3, 1)
    column.addLayout(rules_grid)

    buttons = QDialogButtonBox(dialog)
    save_preset = buttons.addButton(tr("存成规则预设"), QDialogButtonBox.ButtonRole.ActionRole)
    cancel = buttons.addButton(tr("取消"), QDialogButtonBox.ButtonRole.RejectRole)
    apply = buttons.addButton(tr("套用"), QDialogButtonBox.ButtonRole.AcceptRole)
    apply.setObjectName("ApplyBatchCaptionTiming")
    apply.setEnabled(False)
    for button in (save_preset, cancel):
        button.setAutoDefault(False)
    column.addWidget(buttons)
    result = {}
    state = dict(touched=False)
    measured = {}
    colors = {}
    # One run for a whole drag; the project's captions do not change while the window is open.
    soon = QTimer(dialog)
    soon.setSingleShot(True)
    soon.setInterval(40)

    def load_preset():
        kind, key = preset.currentData()
        if kind == "builtin":
            for field, _, _, _, initial in _FIELDS:
                controls[field].setValue(key if field == "fill_gap" else initial)
            align.setChecked(False)
            return
        values = saved_presets[key]
        for field, _, _, _, initial in _FIELDS:
            value = values.get(field, initial)
            controls[field].setValue(value if type(value) is int else initial)
        align.setChecked(bool(fps and values.get("frame_snap") is True))

    def store_preset():
        name, accepted = QInputDialog.getText(dialog, tr("保存规则预设"), tr("预设名称"))
        name = name.strip()
        if not accepted or not name:
            return
        values = {key: spin.value() for key, spin in controls.items()}
        values["frame_snap"] = align.isChecked()
        try:
            save_timing_preset(name, values)
        except (OSError, ValueError):
            counts.setText(tr("预设无法写入工作台设置"))
            return
        saved_presets[name] = values
        index = preset.findData(("saved", name))
        if index < 0:
            preset.addItem(name, ("saved", name))
            index = preset.count() - 1
        preset.setCurrentIndex(index)

    def protects_silence(left, right):
        from ..timeline.acoustic_span import acoustic_span
        for cue in (left, right):
            if cue.id not in measured:
                measured[cue.id] = acoustic_span(project, cue)
        a, b = measured[left.id], measured[right.id]
        return bool(a and b and a.end_grade not in {"unreliable", "unmeasured"}
                    and b.start_grade not in {"unreliable", "unmeasured"}
                    and b.start_ms - a.end_ms >= 650)

    def show_result(changes, targets):
        """The first changed captions with what stands between them; the timeline shows all of them."""
        at = next((i for i, cue in enumerate(order) if cue.id in changes), None)
        if at is None:
            at = next((i for i, cue in enumerate(order) if cue.id in targets), 0)
        lane = order[at].speaker_id if order else ""
        near = [cue for cue in order[at:at + 40] if cue.speaker_id == lane][:4]
        if lane not in colors:
            colors[lane] = _speaker_color(project, lane).name()
        strip.show_cues([StripCue(cue.start_ms, cue.end_ms, cue.text, colors[lane],
                                  (changes[cue.id].start_ms, changes[cue.id].end_ms) if cue.id in changes else None)
                         for cue in near])
        timeline.rehearse_timing(changes)

    def refresh():
        soon.stop()
        targets = scopes[scope.currentData()]
        rules = TimingRules(**{key: spin.value() for key, spin in controls.items()},
                            frame_rate=fps if align.isChecked() else 0)
        result.clear()
        if rules.max_duration and rules.max_duration < rules.min_duration:
            apply.setEnabled(False)
            counts.setText(tr("最长时长应大于或等于最短时长"))
            changes_view.clear()
            show_result({}, targets)
            return
        changes, issues = preview(cues, targets, protected, rules, duration,
                                  preserves_pause=protects_silence)
        lines = []
        mapping_failed = False
        for cue in cues:
            value = changes.get(cue.id)
            if value is not None:
                stored = page._cue_lookup.get(source_cue_id_of(cue.id)) or page._cue_lookup.get(cue.id)
                mapped = map_timing_to_source(project, stored, value.start_ms, value.end_ms) if stored else None
                if mapped is None or mapped[0] < 0 or mapped[1] - mapped[0] < 50:
                    issues[cue.id] = "mapping"
                    mapping_failed = True
                elif len(lines) < 120:
                    lines.append(f"{clock_text(cue.start_ms)}–{clock_text(cue.end_ms)} → "
                                 f"{clock_text(value.start_ms)}–{clock_text(value.end_ms)}  {cue.text[:80]}")
            if cue.id in issues and len(lines) < 120:
                lines.append(f"{clock_text(cue.start_ms)}  {tr(_MESSAGES[issues[cue.id]])}  {cue.text[:80]}")
        counts.setText(tr("调整 {changed} 条 · 锁定或已确认 {protected} 条 · 待检查 {issues} 条",
                          changed=len(changes), protected=len(targets & protected), issues=len(issues)))
        changes_view.setPlainText("\n".join(lines))
        details.setEnabled(bool(lines))
        if not lines:
            details.setChecked(False)
        result.update(changes)
        apply.setEnabled(bool(changes) and not mapping_failed)
        apply.setText(tr("套用到 {count} 条", count=len(changes)) if changes else tr("套用"))
        show_result(changes, targets)

    def later(*_args):
        state["touched"] = True
        soon.start()

    def commit():
        if soon.isActive():
            refresh()
        if not result or not apply.isEnabled():
            return
        current = timeline._timeline_cue_by_id
        def moved(cue):                         # the Rust version hands out a new object at every look
            now = current.get(cue.id)
            return now is None or (now.start_ms, now.end_ms, now.speaker_id) != (cue.start_ms, cue.end_ms, cue.speaker_id)
        if page.project is not project or any(map(moved, cues)):
            apply.setEnabled(False)
            counts.setText(tr("字幕已改变，请重新打开批量工具"))
            return
        timeline.rehearse_timing(None)
        page.cue_controller.commit_timeline_edit(dict(result))
        dialog.accept()

    def click_away():
        if not state["touched"]:
            dialog.reject()                         # nothing was set: a click beside it closes it

    soon.timeout.connect(refresh)
    for spin in controls.values():
        spin.valueChanged.connect(later)
    for box in (preset, scope):
        box.currentIndexChanged.connect(later)
    align.toggled.connect(later)
    preset.currentIndexChanged.connect(load_preset)
    save_preset.clicked.connect(store_preset)
    details.toggled.connect(lambda on: pages.setCurrentIndex(1 if on else 0))
    buttons.accepted.connect(commit)
    buttons.rejected.connect(dialog.reject)
    dialog.click_away = click_away
    refresh()
    dialog.resize(700, dialog.sizeHint().height())
    attach(dialog, above_timeline(timeline), 'above')
    try:
        dialog.exec()
    finally:
        soon.stop()
        timeline.rehearse_timing(None)
