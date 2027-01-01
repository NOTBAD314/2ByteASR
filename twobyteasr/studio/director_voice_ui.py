"""The optional Studio voice panel. All model and disk work runs away from Qt."""
from __future__ import annotations

from queue import Empty, SimpleQueue
from uuid import uuid4

from PySide6.QtCore import QBuffer, QIODevice, QRunnable, QThreadPool, QTimer, Qt, Signal
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QGroupBox, QHBoxLayout,
    QLabel, QLineEdit, QMessageBox, QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

from ..i18n import tr
from ..projects.project_snapshot import pin_edit
from ..recognition.nextgen_delivery import enabled, voice_bank
from ..recognition.overlap_separation import LOCAL_ASR_BACKENDS
from ..recognition.service import CancellationToken
from ..recognition.speaker_vault import VoiceProfile, portable_style
from . import director_voice_actions as actions
from .director_guard import editor_idle


class _Work(QRunnable):
    """Qt owns the runnable. Completion contains plain data even if the panel has gone."""

    def __init__(self, token, task, out):
        super().__init__()
        self.token, self.task, self.out = token, task, out

    def run(self):
        try:
            self.token.raise_if_cancelled()
            self.out.put((True, self.task(self.token)))
        except Exception as exc:
            self.out.put((False, type(exc).__name__))


def _row(*widgets):
    box = QHBoxLayout()
    box.setContentsMargins(0, 0, 0, 0)
    for widget in widgets:
        box.addWidget(widget)
    return box


def _combo():
    combo = QComboBox()
    combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(6)
    combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    return combo


def _note(text):
    label = QLabel(text)
    label.setWordWrap(True)
    label.setTextFormat(Qt.TextFormat.PlainText)
    return label


def _clock(ms):
    seconds, tail = divmod(ms, 1000)
    minutes, second = divmod(seconds, 60)
    return f"{minutes:02d}:{second:02d}.{tail:03d}"


def _preview_pcm(data, device):
    """Produce bounded PCM for the active device, including stereo-only Windows outputs."""
    import numpy as np
    from PySide6.QtMultimedia import QAudioFormat

    fmt = QAudioFormat()
    fmt.setSampleRate(16000)
    fmt.setChannelCount(1)
    fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
    if not device.isFormatSupported(fmt):
        fmt = device.preferredFormat()
    if not fmt.isValid() or not device.isFormatSupported(fmt):
        return None, b""
    samples = data * (.9 / max(.15, float(np.max(np.abs(data)))))
    if fmt.sampleRate() != 16000:
        ratio = fmt.sampleRate() / 16000
        samples = np.interp(np.arange(round(len(samples) * ratio)) / ratio, np.arange(len(samples)), samples)
    kind = QAudioFormat.SampleFormat
    scale = {kind.Int16: (32767, 0, "<i2"), kind.Int32: (2147483647, 0, "<i4"),
             kind.Float: (1, 0, "<f4"), kind.UInt8: (127, 128, "u1")}.get(fmt.sampleFormat())
    if scale is None:
        return None, b""
    gain, offset, dtype = scale
    packed = (samples * gain + offset).astype(dtype)
    return fmt, np.repeat(packed, fmt.channelCount()).tobytes()


class VoicePanel(QWidget):
    busyChanged = Signal(bool)

    def __init__(self, page, parent=None):
        super().__init__(parent)
        self.page = page
        self.token = self.scan = self.preview = self.sink = self.revision = None
        self.out = SimpleQueue()
        self.timer = QTimer(self)
        self.timer.setInterval(60)
        self.timer.timeout.connect(self._receive)
        QApplication.instance().aboutToQuit.connect(self.cancel)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 10, 8, 4)
        self.analyze = QPushButton(tr("分析说话人"))
        self.analyze.setProperty("primary", True)
        self.stop = QPushButton(tr("停止"))
        self.status = _note(tr("从本机时间线提取独讲样本，并找出同时说话的片段。"))
        top = _row(self.analyze, self.stop, self.status)
        top.setStretch(2, 1)
        layout.addLayout(top)
        self.profile_box = self._profile_controls()
        self.review_box = self._review_controls()
        boxes = _row(self.profile_box, self.review_box)
        boxes.setStretch(0, 4)
        boxes.setStretch(1, 5)
        layout.addLayout(boxes, 1)
        self.analyze.clicked.connect(self._start_scan)
        self.stop.clicked.connect(self.cancel)
        self._buttons()

    def _profile_controls(self):
        box = QGroupBox(tr("跨集声纹"))
        layout = QVBoxLayout(box)
        form = QFormLayout()
        self.track, self.profile = _combo(), _combo()
        self.name, self.color, self.notes = QLineEdit(), QLineEdit(), QLineEdit()
        self.name.setMaxLength(80)
        self.notes.setMaxLength(256)
        self.color.setMaxLength(7)
        self.color.setPlaceholderText("#83CCFF")
        self.color.setMaximumWidth(104)
        self.role, self.style = _combo(), _combo()
        for label, key in ((tr("主播"), "host"), (tr("固定搭档"), "partner"), (tr("嘉宾"), "guest")):
            self.role.addItem(label, key)
        form.addRow(tr("本集声道"), self.track)
        form.addRow(tr("声纹档案"), self.profile)
        form.addRow(tr("显示名"), self.name)
        self.threshold = QDoubleSpinBox()
        self.threshold.setRange(.45, 1.)
        self.threshold.setSingleStep(.05)
        self.threshold.setValue(.70)
        self.threshold.setToolTip(tr("达到此相似度且候选明确时，自动套用档案。"))
        form.addRow(tr("身份"), _row(self.role, QLabel(tr("自动匹配阈值")), self.threshold))
        form.addRow(tr("样式与颜色"), _row(self.style, self.color))
        form.addRow(tr("口癖备注"), self.notes)
        self.only_series = QCheckBox(tr("仅用于本系列"))
        layout.addLayout(form)
        layout.addWidget(self.only_series)
        self.match = _note(tr("只有明确登记或确认，样本才会进入本机档案。"))
        layout.addWidget(self.match)
        layout.addStretch()
        self.confirm = QPushButton(tr("确认匹配并入库"))
        self.confirm.setProperty("primary", True)
        self.register = QPushButton(tr("登记并套用"))
        self.delete = QPushButton(tr("删除档案"))
        layout.addWidget(self.confirm)
        layout.addLayout(_row(self.register, self.delete))
        self.track.currentIndexChanged.connect(self._track_changed)
        self.profile.currentIndexChanged.connect(self._profile_changed)
        self.register.clicked.connect(self._register)
        self.confirm.clicked.connect(self._confirm)
        self.delete.clicked.connect(self._delete)
        return box

    def _review_controls(self):
        box = QGroupBox(tr("叠话听校"))
        layout = QVBoxLayout(box)
        self.window, self.model = _combo(), _combo()
        names = {"sensevoice": "SenseVoice", "qwen_local": "Qwen3-ASR", "firered": "FireRed",
                 "funasr_nano": "Fun-ASR Nano", "whisper_turbo": "Whisper Turbo", "paraformer": "Paraformer"}
        for key in LOCAL_ASR_BACKENDS:
            self.model.addItem(names[key], key)
        self.model.setCurrentIndex(self.model.findData("sensevoice"))
        self.split = QPushButton(tr("分离并转写"))
        self.split.setToolTip(tr("分离时在本机保存原声、两路人声和识别依据，供听校使用。"))
        self.listen_mix = QPushButton(tr("听原声"))
        layout.addLayout(_row(self.window, self.listen_mix))
        layout.addLayout(_row(self.model, self.split))
        self.checks, self.before, self.after, self.listen = [], [], [], []
        for channel in (0, 1):
            check = QCheckBox(tr("声道 {n}", n=channel + 1))
            before, after = QLineEdit(), QLineEdit()
            for editor, text in ((before, tr("当前字幕")), (after, tr("分轨转写"))):
                editor.setReadOnly(True)
                editor.setPlaceholderText(text)
                editor.setAccessibleName(text)
            play = QPushButton(tr("试听"))
            heading = _row(check, play)
            heading.setStretch(0, 1)
            layout.addLayout(heading)
            comparison = QFormLayout()
            comparison.addRow(tr("当前字幕"), before)
            comparison.addRow(tr("分轨转写"), after)
            layout.addLayout(comparison)
            self.checks.append(check)
            self.before.append(before)
            self.after.append(after)
            self.listen.append(play)
            play.clicked.connect(lambda _, i=channel: self._play(i + 1))
            check.toggled.connect(self._selection)
        layout.addStretch()
        layout.addWidget(_note(tr("仅可替换完整、未锁定的原句。手改、已确认和有译文的字幕保留。")))
        self.apply = QPushButton(tr("采用勾选的转写"))
        self.apply.setProperty("primary", True)
        layout.addWidget(self.apply)
        self.window.currentIndexChanged.connect(self._reset_review)
        self.model.currentIndexChanged.connect(self._reset_review)
        self.split.clicked.connect(self._separate)
        self.listen_mix.clicked.connect(lambda: self._play(0))
        self.apply.clicked.connect(self._apply)
        return box

    def is_busy(self):
        return self.token is not None

    def cancel(self):
        self._silence()
        if self.token:
            self.token.cancel()
            self.status.setText(tr("正在停止…"))

    def hideEvent(self, event):
        self.cancel()
        super().hideEvent(event)

    def _buttons(self):
        free = not self.is_busy() and enabled()
        self.analyze.setEnabled(free)
        self.stop.setEnabled(self.is_busy() or self.sink is not None)
        self.profile_box.setEnabled(free and self.scan is not None)
        self.review_box.setEnabled(free and self.scan is not None)
        current = self.track.currentData()
        match = self.scan.matches.get(current) if self.scan else None
        self.confirm.setEnabled(bool(match and match.profile and match.status in ("candidate", "auto")
                                     and match.profile.key == self.profile.currentData()))
        self.confirm.setText(tr("套用匹配") if match and match.status == "auto" else tr("确认匹配并入库"))
        self.register.setEnabled(bool(self.scan and current in self.scan.probes and not self.profile.currentData()))
        self.delete.setEnabled(bool(self.profile.currentData()))
        self.split.setEnabled(self.window.currentIndex() >= 0)
        self.listen_mix.setEnabled(self.preview is not None)
        for i in range(2):
            self.listen[i].setEnabled(self.preview is not None)
            self.checks[i].setEnabled(bool(self.preview and self.preview.lanes[i].target))
        self._selection()

    def _selection(self):
        self.apply.setEnabled(bool(self.preview and any(c.isChecked() for c in self.checks)))

    def _begin(self, task, callback, progress, *, storage=False):
        if self.token or not enabled():
            return
        self._silence()
        self.token = CancellationToken()
        self.storage = storage
        self.done = callback
        self.status.setText(progress)
        self._buttons()
        QThreadPool.globalInstance().start(_Work(self.token, task, self.out))
        self.timer.start()
        self.busyChanged.emit(True)

    def _current(self):
        try:
            if enabled() and editor_idle(self.page) and actions.stamp(self.page) == self.revision:
                return True
        except (OSError, RuntimeError, ValueError, AttributeError):
            pass
        self.scan = self.preview = None
        self._buttons()
        self.status.setText(tr("工程已变化，请重新分析。"))
        return False

    def _receive(self):
        try:
            ok, result = self.out.get_nowait()
        except Empty:
            return
        self.timer.stop()
        cancelled = self.token.is_cancelled
        self.token = None
        callback, self.done = self.done, None
        try:
            if cancelled:
                if self.storage:
                    self.scan = self.preview = None
                self.status.setText(tr("已停止。") if not self.storage or not ok else
                                    tr("已更新本机档案，工程未修改。"))
            elif not ok:
                self.status.setText(tr("操作未完成，请检查本机模型、音轨或档案。"))
            elif self._current():
                callback(result)
            elif self.storage:
                self.status.setText(tr("已更新本机档案，工程未修改。"))
        except Exception:
            self.status.setText(tr("工程未能更新，请重新分析。"))
        finally:
            self._buttons()
            self.busyChanged.emit(False)

    def _start_scan(self):
        if self.is_busy() or not enabled():
            return
        if not editor_idle(self.page):
            self.status.setText(tr("请先完成字幕或译文编辑。"))
            return
        self.scan = None
        self._reset_review()
        try:
            self.revision = actions.stamp(self.page)
            materialize = pin_edit(self.page.project)
        except Exception:
            self.status.setText(tr("请先打开有音频和字幕的工程。"))
            self._buttons()
            return
        self._begin(lambda token: actions.scan(materialize(), token), self._scanned, tr("正在比对本机声纹…"))

    def _scanned(self, result):
        self.scan = result
        project = self.page.project
        for widget in (self.track, self.window, self.profile, self.style):
            widget.clear()
        for speaker in project.speakers:
            shown = speaker.id if not speaker.name or speaker.name == speaker.id else f"{speaker.name}  ·  {speaker.id}"
            self.track.addItem(shown, speaker.id)
        self.style.addItem(tr("默认样式"), "")
        for style in project.styles:
            if style.id != "default":
                self.style.addItem(style.name, style.id)
        self.profile.addItem(tr("新建档案"), "")
        for profile in result.profiles:
            self.profile.addItem(profile.name, profile.key)
        for a, b, left, right in result.windows:
            self.window.addItem(f"{_clock(a)} – {_clock(b)}  ·  {left} / {right}")
        self._track_changed()
        self._reset_review()
        self.status.setText(tr("独讲 {voices} 人，叠话 {count} 段。", voices=len(result.probes),
                               count=len(result.windows)) if not result.voice_error else
                            tr("未能提取声纹，请检查本机 ECAPA 模型和音轨。"))
        if result.clock_warning:
            self.status.setText(tr("原片时间无法核对，已停用缺失声道补入。"))

    def _track_changed(self):
        if not self.scan:
            return
        label = self.track.currentData()
        match = self.scan.matches.get(label)
        if match and match.profile:
            self.match.setText(tr("匹配 {name}，相似度 {score}%", name=match.profile.name,
                                  score=round(match.score * 100)))
            self.profile.setCurrentIndex(self.profile.findData(match.profile.key))
        else:
            self.profile.setCurrentIndex(0)
            self.match.setText(tr("样本仅在登记后保存到本机。") if label in self.scan.probes else
                               tr("独讲时间不足或无法提取声纹。"))
        self._profile_changed()

    def _profile_changed(self):
        if not self.scan:
            return
        profile = next((p for p in self.scan.profiles if p.key == self.profile.currentData()), None)
        speaker = next((s for s in getattr(self.page.project, "speakers", ()) if s.id == self.track.currentData()), None)
        self.name.setText(profile.name if profile else (speaker.name if speaker and speaker.name != speaker.id else ""))
        self.role.setCurrentIndex(self.role.findData(profile.role if profile else "guest"))
        self.style.setCurrentIndex(max(0, self.style.findData(profile.style_id if profile else "")))
        self.color.setText(profile.color if profile else (speaker.color if speaker else ""))
        self.notes.setText(profile.notes if profile else "")
        self.only_series.setChecked(bool(profile.series if profile else self.scan.series))
        self.only_series.setEnabled(bool(self.scan.series) and not profile)
        self.threshold.setValue(profile.threshold if profile else .70)
        for editor in (self.name, self.role, self.style, self.color, self.notes, self.threshold):
            editor.setEnabled(not profile)
        self._buttons()

    def _update_profile(self, operation, *, storage=True):
        label, scan = self.track.currentData(), self.scan

        def run(token):
            bank = voice_bank()
            token.raise_if_cancelled()
            chosen = operation(bank)
            return chosen, bank.profiles(), bank.identify_vectors(scan.probes, series=scan.series)

        def finish(payload):
            chosen, scan.profiles, scan.matches = payload
            changed = False
            if chosen:
                command = actions.voice_command(self.page, label, chosen)
                if command:
                    self.page.undo_stack.push(command)
                    changed = self.page.project.speakers == command.after_speakers
            self.revision = actions.stamp(self.page)
            self._scanned(scan)
            self.track.setCurrentIndex(self.track.findData(label))
            if changed:
                self.status.setText(tr("已套用。撤销仅还原工程中的名字和样式。"))
            elif storage:
                self.status.setText(tr("已更新本机档案，工程未修改。"))
            else:
                self.status.setText(tr("已保留手动名字、样式和锁定轨道。"))

        self._begin(run, finish, tr("正在核对本机档案…"), storage=storage)

    def _register(self):
        if not self._current():
            return
        try:
            style = next((s for s in self.page.project.styles if s.id == self.style.currentData()), None)
            profile = VoiceProfile(uuid4().hex, self.name.text().strip(), role=self.role.currentData(),
                                   color=self.color.text().strip(), style_id=self.style.currentData(),
                                   series=self.scan.series if self.only_series.isChecked() else "",
                                   notes=self.notes.text().strip(), threshold=self.threshold.value(),
                                   preset=portable_style(style))
        except ValueError:
            self.status.setText(tr("请填写名字。颜色可留空或填写 #RRGGBB。"))
            return
        voice = self.scan.probes[self.track.currentData()]

        def add(bank):
            from ..recognition.speaker_vault import VoiceMatch
            bank.enroll(profile, [voice])
            return VoiceMatch("confirmed", profile, 1., 1)

        self._update_profile(add)

    def _confirm(self):
        if not self._current():
            return
        label = self.track.currentData()
        scan = self.scan
        match = scan.matches[label]
        if match.status == "candidate":
            self._update_profile(lambda bank: bank.confirm(match))
        else:
            def verify(bank):
                if bank.identify_vectors(scan.probes, series=scan.series).get(label) != match:
                    raise ValueError("profile changed")
                return match
            self._update_profile(verify, storage=False)

    def _delete(self):
        key = self.profile.currentData()
        if not key:
            return
        answer = QMessageBox.question(self, tr("删除档案"),
                                      tr("删除本机声纹档案“{name}”？此操作无法撤销。", name=self.profile.currentText()),
                                      QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                      QMessageBox.StandardButton.No)
        if answer == QMessageBox.StandardButton.Yes and self._current():
            selected = next(p for p in self.scan.profiles if p.key == key)
            def remove(bank):
                if selected not in bank.profiles() or not bank.delete(key):
                    raise ValueError("profile removed")
            self._update_profile(remove)

    def _reset_review(self):
        self.preview = None
        self._silence()
        for i in range(2):
            self.checks[i].setChecked(False)
            self.checks[i].setText(tr("声道 {n}", n=i + 1))
            self.before[i].clear()
            self.after[i].clear()
        self._buttons()

    def _separate(self):
        if not self._current():
            return
        self._reset_review()
        samples = self.scan.samples
        window = self.scan.windows[self.window.currentIndex()]
        model = self.model.currentData()
        try:
            materialize = pin_edit(self.page.project)
        except Exception:
            self.status.setText(tr("工程已变化，请重新分析。"))
            return
        self._begin(lambda token: actions.separate(materialize(), samples, window, model, token),
                    self._review, tr("正在本机分离和转写，请稍候…"))

    def _review(self, preview):
        self.preview = actions.prepare_preview(self.page, preview)
        speakers = {s.id: s.name for s in self.page.project.speakers}
        for i, lane in enumerate(preview.lanes):
            if lane.speaker:
                label = speakers.get(lane.speaker, lane.speaker).replace("&", "&&")
                self.checks[i].setText(f'{tr("补入缺失声道")} · {label}' if lane.addition else label)
            for editor, value in ((self.before[i], lane.before), (self.after[i], lane.after)):
                editor.setText(value)
                editor.setCursorPosition(0)
        self.status.setText(tr("请先试听，再勾选需要采用的声道。") if any(l.target for l in preview.lanes) else
                            tr("没有可替换的完整原句或证据不足，仅供试听。"))

    def _apply(self):
        if not self._current() or self.preview is None:
            return
        selected = [lane for lane, box in zip(self.preview.lanes, self.checks) if box.isChecked()]
        try:
            if not actions.adopt(self.page, selected):
                self.status.setText(tr("原句已受保护，未替换。"))
                return
        except Exception:
            self.status.setText(tr("工程未能更新，请重新分析。"))
            return
        self.scan = None
        self._reset_review()
        self.status.setText(tr("已采用 {count} 条，可一步撤销。", count=len(selected)))

    def _play(self, index):
        if not self._current() or not self.preview:
            return
        from PySide6.QtMultimedia import QAudio, QAudioSink, QMediaDevices

        self._silence()
        device = QMediaDevices.defaultAudioOutput()
        fmt, pcm = _preview_pcm(self.preview.audio[index], device)
        if device.isNull() or not pcm:
            self.status.setText(tr("当前音频设备无法试听。"))
            return
        sink = QAudioSink(device, fmt, self)
        stream = QBuffer(sink)
        stream.setData(pcm)
        stream.open(QIODevice.OpenModeFlag.ReadOnly)
        self.sink = sink

        def finished(state):
            if sink is self.sink and state in (QAudio.State.IdleState, QAudio.State.StoppedState):
                QTimer.singleShot(0, self, lambda: self._silence() if self.sink is sink else None)

        sink.stateChanged.connect(finished)
        sink.start(stream)
        self._buttons()

    def _silence(self):
        sink, self.sink = self.sink, None
        if sink is not None:
            sink.reset()
            sink.deleteLater()
            self.stop.setEnabled(self.is_busy())
