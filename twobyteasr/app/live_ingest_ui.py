"""Opt-in OBS recording monitor. One background writer, one explicit retry per click."""
from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Event, Thread
from uuid import uuid4

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QFileDialog, QGridLayout, QHBoxLayout, QHeaderView,
    QLabel, QPushButton, QSpinBox, QStackedWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
)

from ..i18n import tr, user_text
from ..recognition.nextgen_delivery import enabled


_MODELS = {"sensevoice": "SenseVoice", "qwen_local": "Qwen ASR", "funasr_nano": "Fun-ASR Nano",
           "whisper_turbo": "Whisper Turbo", "firered": "FireRed ASR", "paraformer": "Paraformer"}


def add_action(menu, center):
    def show():
        if not enabled():
            return
        owner = center.owner
        dialog = getattr(owner, "live_ingest_dialog", None)
        if dialog is None:
            dialog = owner.live_ingest_dialog = LiveDialog(owner)
        center.hide()
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    menu.addAction(tr("边录边识…"), show).setObjectName("liveIngest")


@dataclass
class Recording:
    source: Path
    folder: Path
    backend: str
    settings: dict
    progress: object = None

    @property
    def phase(self):
        return self.progress.phase.value if self.progress else "starting"


def _catalog(root, messages):
    """Read the same live.sqlite3 as the writer. Never start a recovered job."""
    from ..recognition.live_ingest import Phase, Progress, session_info
    from ..projects.series_store import SeriesStore

    recordings, series = [], []
    try:
        series = [(s.name, s.id) for s in SeriesStore().list()]
        if root.is_dir():
            candidates = sorted((p for p in root.iterdir() if p.is_dir() and len(p.name) == 32
                                 and all(c in "0123456789abcdef" for c in p.name)
                                 and p.resolve().parent == root.resolve()), key=lambda p: p.stat().st_mtime_ns,
                                reverse=True)
            for folder in candidates:
                try:
                    info = session_info(folder)
                except (OSError, ValueError):
                    continue
                if info["backend"] not in _MODELS:
                    continue
                phase, reason = Phase.PAUSED, ""
                if info["complete"]:
                    phase, reason = ((Phase.COMPLETE, "") if info["project"]
                                     else (Phase.BLOCKED, "project_missing"))
                elif info["pending"]:
                    phase, reason = Phase.BLOCKED, "recognition_unconfirmed"
                progress = Progress(phase, info["duration_ms"], info["count"], info["captions"],
                                    info["draft"], info["project"], reason, voice_warning=info["voice_warning"])
                recordings.append(Recording(Path(info["source"]), folder, info["backend"], info["settings"], progress))
    finally:
        messages.put(("catalog", (series, recordings)))


class _Run:
    def __init__(self):
        self.pause = Event()
        self.finish = Event()
        self.wake = Event()
        self.stop = Event()
        self.token = None

    def poll(self, record, messages, retry):
        from ..recognition.live_ingest import LiveIngest, LiveSettings, Phase, Progress
        from ..recognition.nextgen_delivery import voice_bank
        from ..recognition.overlap_backends import PrimaryASR
        from ..recognition.speaker_vault_audio import EcapaEmbedder
        from ..recognition.service import CancellationToken

        current = record.progress or Progress(Phase.WAITING, 0, 0, 0, None, None)
        own_session = False
        try:
            from ..recognition import asr
            settings = LiveSettings(**record.settings)
            warning = ""
            vault = embedder = None
            try:
                store = voice_bank()
                if any(not p.series or p.series == settings.series for p in store.profiles()):
                    embedder = EcapaEmbedder.local(cancel_check=self.stop.is_set)
                    vault = store
            except Exception as error:
                # A broken optional voice bank must not stop local transcription.
                warning = type(error).__name__
            self.token = CancellationToken()
            transcribe = PrimaryASR(record.backend, cancellation_token=self.token)
            # Reuse the local model for this run without releasing a session
            # already owned by Studio or a recognition queue.
            if not asr.local_asr_session_state()["enabled"]:
                asr.begin_local_asr_session()
                own_session = True
            job = LiveIngest(record.source, record.folder, transcribe, backend=record.backend, settings=settings,
                             vault=vault, cancelled=self.stop.is_set, embedder=embedder, voice_warning=warning)
            while not self.stop.is_set() and enabled():
                if self.pause.is_set():
                    current = (replace(current, phase=Phase.BLOCKED, reason="recognition_unconfirmed") if retry
                               else replace(current, phase=Phase.PAUSED, reason=""))
                    break
                before = current.chunks
                current = job.poll(finish=self.finish.is_set(), retry=retry)
                # Lock contention or a partial read before ASR must not eat the
                # user's retry. A committed window always consumes it.
                retry = retry and current.chunks == before and current.phase in (Phase.WAITING, Phase.LOCKED)
                if current.phase in (Phase.COMPLETE, Phase.PAUSED, Phase.BLOCKED):
                    break
                messages.put(("progress", current))
                if current.phase in (Phase.WAITING, Phase.LOCKED):
                    self.wake.wait(.8)
                    self.wake.clear()
        except Exception:
            # The SQLite pending ticket, not a GUI exception, decides whether
            # the next manual check must ask for a separate recognition retry.
            current = replace(current, phase=Phase.BLOCKED, reason="check")
        finally:
            try:
                if own_session:
                    asr.end_local_asr_session()
            finally:
                messages.put(("done", current))


def _clock(ms):
    seconds = ms // 1000
    return f"{seconds//3600:02}:{seconds//60%60:02}:{seconds%60:02}.{ms%1000:03}"


def _title(phase):
    return {"ready": tr("待开始"), "starting": tr("正在准备…"), "paused": tr("已暂停"),
            "waiting": tr("等待录播写入"), "locked": tr("等待文件解锁"), "recording": tr("正在识别"),
            "draining": tr("正在收尾"), "blocked": tr("需要处理"), "complete": tr("工程已就绪")}[phase]


def _note(phase, reason):
    if phase == "blocked":
        return {
            "recognition_unconfirmed": tr("当前片段未确认。请检查本地模型，点击重试才会再次识别这一段。"),
            "project_missing": tr("找不到已完成的工程，请检查文件是否已移动。"),
            "edited_output": tr("输出文件已在别处修改，已停止写入。请保留修改后的文件。"),
            "source_changed": tr("录播被替换、截短或分段顺序变化。请恢复原录播后重试。"),
            "source_missing": tr("找不到录播，请检查原文件或目录。"),
            "incomplete": tr("无法读取录播尾段，请检查音轨和录制是否完整。"),
            "no_header": tr("录播仍为空，请检查录制。"),
        }.get(reason, tr("无法读取或保存任务，请检查本地模型和磁盘后重试。"))
    if phase == "complete":
        return tr("已保存字幕和高能标记，可以打开工程精修。")
    if phase == "paused":
        return tr("进度已保留，继续时从上次完成的位置开始。")
    if phase == "locked":
        return tr("录播暂时被占用，解锁后会自动继续。")
    return tr("录制停止且文件稳定后会自动收尾。收起此窗口后仍会继续识别。")


class LiveDialog(QDialog):
    def __init__(self, owner):
        from ..runtime_paths import user_data_root
        from .main_ui_helpers import _active_theme_definition

        super().__init__(owner)
        self.owner = owner
        self.setWindowTitle(tr("边录边识"))
        self.setObjectName("liveIngestPanel")
        self.resize(810, 540)
        self.root = Path(user_data_root()) / "asr-nextgen" / "live"
        self.messages = SimpleQueue()
        self.run = None
        self.loading = True
        self.source = None
        self.record = None
        t = _active_theme_definition()
        self.setStyleSheet(f"""
            #liveIngestPanel {{ background:{t.app_background}; color:{t.text} }}
            #liveIngestPanel QLabel {{ color:{t.text}; background:transparent }}
            #liveIngestPanel QPushButton, #liveIngestPanel QSpinBox, #liveIngestPanel QComboBox {{
              color:{t.text}; background:{t.surface}; border:1px solid {t.border};
              border-radius:7px; padding:7px 12px }}
            #liveIngestPanel QPushButton:hover {{ border-color:{t.accent} }}
            #liveIngestPanel QPushButton:disabled, #liveIngestPanel QComboBox:disabled,
            #liveIngestPanel QSpinBox:disabled {{ color:{t.text_muted}; background:{t.surface_muted} }}
            #liveIngestPanel #liveAction:enabled {{ background:{t.accent}; border-color:{t.accent};
              color:{"white" if t.on_accent_is_light else "black"}; font-weight:600 }}
            #liveIngestPanel QTreeWidget, #liveIngestPanel #emptyLive {{ background:{t.surface};
              border:1px solid {t.border}; border-radius:9px; color:{t.text}; outline:0 }}
            #liveIngestPanel QTreeWidget::item {{ padding:5px 2px }}
            #liveIngestPanel QHeaderView::section {{ background:{t.panel}; color:{t.text_muted};
              padding:8px; border:0 }}
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)

        def row():
            line = QHBoxLayout()
            layout.addLayout(line)
            return line

        def button(line, label, callback):
            item = QPushButton(label)
            item.setAutoDefault(False)
            item.clicked.connect(callback)
            line.addWidget(item)
            return item

        line = row()
        self.sources = QComboBox()
        self.sources.setMinimumContentsLength(20)
        self.sources.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.sources.addItem(tr("选择录播来源，或在这里继续上次任务"))
        line.addWidget(self.sources, 1)
        self.file = button(line, tr("选录播文件"), lambda: self._pick(False))
        self.folder = button(line, tr("选分段目录"), lambda: self._pick(True))
        options = QGridLayout()
        layout.addLayout(options)
        self.model = QComboBox()
        for key, label in _MODELS.items():
            self.model.addItem(label, key)
        self.window_s = QSpinBox()
        self.window_s.setRange(2, 120)
        self.window_s.setValue(12)
        self.track = QSpinBox()
        self.track.setRange(1, 32)
        self.series = QComboBox()
        self.series.addItem(tr("不指定系列"), "")
        self.series.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        for i, (label, field, stretch) in enumerate((
            (tr("本地识别模型"), self.model, 3), (tr("窗口时长（秒）"), self.window_s, 2),
            (tr("录播音轨"), self.track, 2), (tr("系列声纹"), self.series, 4),
        )):
            options.addWidget(QLabel(label), 0, i)
            options.addWidget(field, 1, i)
            options.setColumnStretch(i, stretch)
        line = row()
        self.state = QLabel()
        self.state.setStyleSheet("font-weight:600")
        line.addWidget(self.state)
        line.addStretch()
        self.metrics = QLabel()
        line.addWidget(self.metrics)
        self.stack = QStackedWidget()
        layout.addWidget(self.stack, 1)
        self.empty = QLabel(tr("支持 MKV、FLV、TS。识别后会在这里显示字幕和高能提示。"))
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setWordWrap(True)
        self.empty.setObjectName("emptyLive")
        self.stack.addWidget(self.empty)
        self.table = QTreeWidget()
        self.table.setRootIsDecorated(False)
        self.table.setHeaderLabels([tr("识别至"), tr("最近一句"), tr("高能提示")])
        self.table.header().setStretchLastSection(False)
        self.table.header().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.header().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.table.setColumnWidth(2, 215)
        self.stack.addWidget(self.table)
        for widget in (self.sources, self.series, self.table):
            user_text(widget)
        self.note = QLabel()
        self.note.setWordWrap(True)
        self.note.setTextFormat(Qt.PlainText)
        layout.addWidget(self.note)
        line = row()
        button(line, tr("收起到后台"), self.hide)
        line.addStretch()
        self.finish = button(line, tr("录制已结束"), self._finish)
        self.action = button(line, tr("开始识别"), self._act)
        self.action.setObjectName("liveAction")
        self.sources.currentIndexChanged.connect(self._select)
        self.timer = QTimer(self, interval=120)
        self.timer.timeout.connect(self._drain)
        self.timer.start()
        QApplication.instance().aboutToQuit.connect(self.shutdown)
        self._refresh()
        Thread(target=_catalog, args=(self.root, self.messages), daemon=True, name="LiveCatalog").start()

    def _pick(self, folder):
        if folder:
            chosen = QFileDialog.getExistingDirectory(self, tr("选分段目录"))
        else:
            chosen = QFileDialog.getOpenFileName(self, tr("选录播文件"), "",
                                                 tr("录播文件 (*.mkv *.flv *.ts)"))[0]
        if not chosen:
            return
        path = Path(chosen)
        for i in range(1, self.sources.count()):
            old = self.sources.itemData(i)
            if old.source == path and old.phase != "complete" and old.progress.reason != "source_changed":
                self.sources.setCurrentIndex(i)
                return
        self.source = path
        self.sources.setItemText(0, str(path))
        self.sources.setCurrentIndex(0)
        self._select(0)

    def _select(self, index):
        self.record = record = self.sources.itemData(index)
        self.table.clear()
        self.stack.setCurrentWidget(self.empty)
        if record:
            self.model.setCurrentIndex(self.model.findData(record.backend))
            self.window_s.setValue(round(record.settings["window_s"]))
            self.track.setValue(record.settings["audio_index"]+1)
            sid = record.settings["series"]
            if self.series.findData(sid) < 0:
                self.series.addItem(tr("原系列已移除"), sid)
            self.series.setCurrentIndex(self.series.findData(sid))
        self.sources.setToolTip(str(record.source if record else self.source or ""))
        self._refresh()

    def _act(self):
        if not enabled() or self.loading:
            return
        if self.run:
            self.run.pause.set()
            self.run.wake.set()
            self._refresh()
            return
        if self.record and self.record.phase == "complete":
            self.hide()
            self.owner.open_studio_project(str(self.record.progress.project), mode="edit", source="live-ingest")
            return
        if self.record is None:
            if not self.source:
                return
            duration = self.window_s.value()
            settings = dict(window_s=duration, silence_search_s=min(1.8, duration/2),
                            audio_index=self.track.value()-1, series=self.series.currentData())
            item = Recording(self.source, self.root / uuid4().hex, self.model.currentData(), settings)
            self.source = None
            self.sources.setItemText(0, tr("选择录播来源，或在这里继续上次任务"))
            self.sources.insertItem(1, item.source.name, item)
            self.sources.setCurrentIndex(1)
        retry = bool(self.record.progress and self.record.progress.reason == "recognition_unconfirmed")
        self.run = _Run()
        self.timer.start()
        self._refresh()
        self.worker = Thread(target=self.run.poll, args=(self.record, self.messages, retry),
                             name="LiveIngest", daemon=True)
        self.worker.start()

    def _finish(self):
        if self.run:
            self.run.finish.set()
            self.run.wake.set()
            self._refresh()

    def _drain(self):
        for _ in range(32):
            try:
                kind, value = self.messages.get_nowait()
            except Empty:
                break
            if kind == "catalog":
                series, recordings = value
                for name, sid in series:
                    self.series.addItem(name, sid)
                for record in recordings:
                    self.sources.addItem(self._label(record), record)
                self.loading = False
            else:
                previous = self.record.progress
                self.record.progress = value
                if value.chunks > (previous.chunks if previous else 0):
                    events = {"surge": tr("音量骤升"), "rapid": tr("语速激增"),
                              "laugh": tr("疑似笑声"), "scream": tr("疑似尖叫")}
                    text = value.last_text if not previous or previous.captions < value.captions else ""
                    labels = " · ".join(events[event] for event in value.events if event in events)
                    row = QTreeWidgetItem([_clock(value.duration_ms), text or "—", labels])
                    row.setToolTip(1, text)
                    row.setToolTip(2, labels)
                    self.table.insertTopLevelItem(0, row)
                    if self.table.topLevelItemCount() > 100:
                        self.table.takeTopLevelItem(100)
                    self.stack.setCurrentWidget(self.table)
                if kind == "done":
                    self.run = None
                    self.sources.setItemText(self.sources.currentIndex(), self._label(self.record))
            self._refresh()
        if not self.loading and not self.run:
            self.timer.stop()

    @staticmethod
    def _label(record):
        return f"{_title(record.phase)} · {_clock(record.progress.duration_ms)} · {record.source.name}"

    def _refresh(self):
        idle = not self.loading and not self.run
        for item in (self.sources, self.file, self.folder):
            item.setEnabled(idle)
        for item in (self.model, self.window_s, self.track, self.series):
            item.setEnabled(idle and self.record is None)
        p = self.record.progress if self.record else None
        phase = self.record.phase if self.record else "ready"
        if self.loading or (self.run and phase in {"blocked", "paused"}):
            phase = "starting"
        self.state.setText(_title(phase))
        self.metrics.setText(tr("{time}  ·  {count} 段  ·  {captions} 条字幕",
                                time=_clock(p.duration_ms if p else 0), count=p.chunks if p else 0,
                                captions=p.captions if p else 0))
        self.finish.setVisible(bool(self.run))
        note = _note(phase, p.reason if p else "")
        if p and p.voice_warning:
            note += " " + tr("声纹暂不可用，字幕照常识别。")
        self.note.setText(note)
        if self.run:
            self.action.setText(tr("暂停"))
            self.action.setEnabled(not self.run.pause.is_set())
            self.finish.setEnabled(not self.run.pause.is_set() and not self.run.finish.is_set())
            if self.run.pause.is_set():
                self.note.setText(tr("当前片段处理完成后暂停。"))
            elif self.run.finish.is_set():
                self.note.setText(tr("请在录制软件中停止写入，文件关闭后会自动收尾。"))
        else:
            action = tr("开始识别")
            if phase == "complete":
                action = tr("在工作台打开")
            elif phase == "paused":
                action = tr("继续识别")
            elif phase == "blocked":
                action = tr("重试当前片段") if p.reason == "recognition_unconfirmed" else tr("重新检查")
            self.action.setText(action)
            self.action.setEnabled(idle and bool(self.record or self.source))

    def shutdown(self):
        self.timer.stop()
        if self.run:
            self.run.stop.set()
            if self.run.token:
                self.run.token.cancel()
            self.run.wake.set()
            if getattr(self, "worker", None) is not None:
                self.worker.join(timeout=4)
