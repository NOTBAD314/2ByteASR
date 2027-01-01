"""The AI dubbing window: a TTS service, a voice per speaker, then a dub track (and the accompaniment).

2026-12-09 (user): 轻量化 AI 配音闭环. Opened from the mix button's menu (「AI 配音…」). The
service is the user's: a cloud TTS / voice-clone API or their own local HTTP server; nothing is
downloaded and no model ships with the app. 「生成配音并加入音轨」 runs ``media.dubbing.run`` in a
thread, then adds 「AI 配音 · 配音」 (and 「AI 配音 · 伴奏」) audio tracks in one undo step with the
original lanes muted, so the Studio's own playback and export play the dub. 「导出混音音频…」 mixes
the last dub with its bed to WAV / M4A.

The service settings (never the key) and each project's voice per speaker are remembered in the
Studio settings file under ``dubbing``; the key goes to the app's secret store.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import tempfile
import threading

from PySide6.QtCore import Qt, QThread, QUrl, Signal
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QProgressBar, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from ..i18n import tr
from ..media import dubbing
from ..providers import tts_providers as tts

SETTINGS_KEY = 'dubbing'
BEDS = (('accompaniment', '保留原伴奏（人声分离）'), ('duck', '原声压低'), ('none', '不加背景'))
NAME, LINES, LENGTH, VOICE, CLONE = range(5)


# ---- remembered choices --------------------------------------------------------------------------
def _settings_file():
    from ..projects.studio_project import studio_settings_path
    return studio_settings_path()


def load_choices():
    try:
        payload = json.loads(_settings_file().read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return {}
    value = payload.get(SETTINGS_KEY) if isinstance(payload, dict) else None
    return value if isinstance(value, dict) else {}


def save_choices(values):
    from ..storage.studio_settings import update_settings
    update_settings(_settings_file(), lambda payload: payload.update({SETTINGS_KEY: values}), required=False)


def project_key(page):
    project = page.project
    identity = getattr(page, 'project_path', '') or getattr(getattr(project, 'media', None), 'path', '') or 'unsaved'
    return hashlib.sha1(str(identity).encode('utf-8')).hexdigest()[:16]


# ---- the background job --------------------------------------------------------------------------
from ..app.dialog_workers import DialogWorker


class _Job(DialogWorker):
    progress = Signal(str)
    done = Signal(object, str)

    def __init__(self, task, parent=None):
        super().__init__(parent)
        self.task = task
        self.stop = threading.Event()

    def run(self):
        try:
            self.done.emit(self.task(self.stop.is_set, self.progress.emit), '')
        except Exception as error:  # noqa: BLE001 - the dialog shows the reason
            from ..recognition.service import CancelledError
            cancelled = isinstance(error, (dubbing.DubCancelled, CancelledError)) or self.stop.is_set()
            self.done.emit(None, '' if cancelled else (str(error) or type(error).__name__))


class DubbingDialog(QDialog):
    def __init__(self, page, *, runner=None, folder=None):
        super().__init__(page if isinstance(page, QWidget) else None)
        self.page, self.project = page, page.project
        self.runner = runner or dubbing.run
        self.folder = Path(folder) if folder else dubbing.work_folder(self.project, getattr(page, 'project_path', ''))
        self.job, self.result, self.player = None, None, None
        self.choices = load_choices()
        self.setWindowTitle(tr('AI 配音'))
        self.setObjectName('dubbingDialog')
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        intro = QLabel(tr('按说话人给每句字幕配音，贴合字幕时长后和原伴奏一起放进时间轴。'
                          '配音由你填的云端服务或你自己架设的本机服务完成，本软件不带任何配音模型。'))
        intro.setWordWrap(True)
        layout.addWidget(intro)

        form = QFormLayout()
        self.engine = QComboBox()
        for key, meta in tts.ENGINES.items():
            self.engine.addItem(tr(meta['label']), key)
        self.base = QLineEdit()
        self.model = QLineEdit()
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.rate = QComboBox()
        for value in (22050, 24000, 16000, 44100):
            self.rate.addItem(f'{value} Hz', value)
        self.service_hint = QLabel()
        self.service_hint.setWordWrap(True)
        form.addRow(tr('配音服务'), self.engine)
        form.addRow(tr('服务地址'), self.base)
        form.addRow(tr('模型'), self.model)
        form.addRow(tr('API Key'), self.key)
        form.addRow(tr('返回采样率'), self.rate)
        layout.addLayout(form)
        layout.addWidget(self.service_hint)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels([tr('说话人'), tr('句数'), tr('时长'), tr('音色（名称或 ID）'), tr('用原声克隆')])
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(VOICE, QHeaderView.ResizeMode.Stretch)
        for column in (NAME, LINES, LENGTH, CLONE):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        self.table.verticalHeader().setVisible(False)
        layout.addWidget(self.table, 1)

        options = QHBoxLayout()
        self.use_translation = QCheckBox(tr('配译文'))
        self.max_rate = QDoubleSpinBox()
        self.max_rate.setRange(1.0, 1.5)
        self.max_rate.setSingleStep(.05)
        self.max_rate.setDecimals(2)
        self.max_rate.setSuffix(' ×')
        self.max_rate.setToolTip(tr('配音比字幕长时最多加速到这个倍数（音高不变）；再长就在下一句开始前截短'))
        from ..design.soft_widgets import SegmentedControl          # the theme colours the chosen one
        self.bed = QComboBox()
        for key, label in BEDS:
            self.bed.addItem(tr(label), key)
        options.addWidget(self.use_translation)
        options.addWidget(QLabel(tr('最快加速')))
        options.addWidget(self.max_rate)
        options.addStretch(1)
        layout.addLayout(options)
        background = QHBoxLayout()                  # a row of its own: beside a long count the choices became a dropdown
        background.addWidget(QLabel(tr('背景')))
        background.addWidget(SegmentedControl(self.bed, self), 1)
        layout.addLayout(background)

        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.busy = QProgressBar()
        self.busy.setRange(0, 0)
        self.busy.hide()
        layout.addWidget(self.busy)
        buttons = QHBoxLayout()
        self.audition = QPushButton(tr('试听所选说话人'))
        self.generate = QPushButton(tr('生成配音并加入音轨'))
        self.export = QPushButton(tr('导出混音音频…'))
        self.cancel = QPushButton(tr('取消'))
        buttons.addWidget(self.audition)
        buttons.addStretch(1)
        buttons.addWidget(self.generate)
        buttons.addWidget(self.export)
        buttons.addWidget(self.cancel)
        layout.addLayout(buttons)

        self._restore()
        self.engine.currentIndexChanged.connect(self._engine_changed)
        self.audition.clicked.connect(self._audition)
        self.generate.clicked.connect(self._generate)
        self.export.clicked.connect(self._export)
        self.cancel.clicked.connect(self._cancel)
        self.export.setEnabled(False)
        self.cancel.setEnabled(False)
        self._engine_changed()
        self.resize(720, 620)

    # -- choices
    def _restore(self):
        engine = self.choices.get('engine') or {}
        settings = tts.settings_from(engine)
        self.engine.setCurrentIndex(max(0, self.engine.findData(settings.engine)))
        self.base.setText(settings.base_url)
        self.model.setText(settings.model)
        self.rate.setCurrentIndex(max(0, self.rate.findData(settings.sample_rate)))
        self.max_rate.setValue(float(self.choices.get('max_rate') or 1.25))
        self.bed.setCurrentIndex(max(0, self.bed.findData(self.choices.get('bed'))))
        lines = dubbing.collect_lines(self.project, use_translation=True)
        translated = sum(line.translated for line in lines)
        self.use_translation.setEnabled(bool(translated))
        self.use_translation.setChecked(bool(translated) and self.choices.get('use_translation', True))
        self.use_translation.setText(tr('配译文（{count} 句有译文）', count=translated) if translated else tr('配原文（没有译文）'))
        saved = (self.choices.get('voices') or {}).get(project_key(self.page), {})
        rows = dubbing.speakers(self.project, dubbing.collect_lines(self.project, use_translation=False))
        self.table.setRowCount(len(rows))
        for row, (speaker_id, name, count, seconds) in enumerate(rows):
            remembered = saved.get(speaker_id) or {}
            length = f'{int(seconds)//60}:{int(seconds) % 60:02d}'
            for column, text in ((NAME, name), (LINES, str(count)), (LENGTH, length)):
                item = QTableWidgetItem(text)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                item.setData(Qt.ItemDataRole.UserRole, speaker_id)
                self.table.setItem(row, column, item)
            self.table.setItem(row, VOICE, QTableWidgetItem(str(remembered.get('name') or '')))
            clone = QTableWidgetItem()
            clone.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            clone.setCheckState(Qt.CheckState.Checked if remembered.get('clone') else Qt.CheckState.Unchecked)
            self.table.setItem(row, CLONE, clone)
        if rows:
            self.table.selectRow(0)
        self.status.setText(tr('{count} 位说话人，{lines} 句字幕', count=len(rows), lines=len(lines)) if rows
                            else tr('这个工程没有可以配音的字幕'))
        self.generate.setEnabled(bool(rows))

    def _remember(self):
        settings = self.settings()
        voices, cloned = dict(self.choices.get('voices') or {}), self.cloned()
        voices[project_key(self.page)] = {speaker: dict(name=voice.name, clone=speaker in cloned)
                                          for speaker, voice in self.voices().items()}
        self.choices.update(engine=tts.public_values(settings), voices=voices, max_rate=self.max_rate.value(),
                            bed=self.bed.currentData(), use_translation=self.use_translation.isChecked())
        save_choices(self.choices)
        if self.key.text().strip():
            try:
                tts.store_key(settings.engine, settings.base(), self.key.text().strip())
            except Exception:  # noqa: BLE001 - the key still works for this run
                pass

    def _engine_changed(self, *_):
        engine = self.engine.currentData()
        meta = tts.ENGINES[engine]
        self.base.setPlaceholderText(meta['base'])
        self.model.setPlaceholderText(meta['model'] or tr('（不需要）'))
        self.model.setEnabled(bool(meta['model']))
        self.rate.setEnabled(engine == 'cosyvoice')
        stored = tts.stored_key(engine, self.base.text().strip() or meta['base'])
        self.key.setPlaceholderText(tr('已保存，留空就用保存的') if stored else
                                    (tr('必填') if meta['key'] else tr('自建服务一般不需要')))
        hints = {
            'openai': tr('OpenAI 或任何兼容 /audio/speech 的服务；音色填服务的音色名（如 alloy）。'),
            'elevenlabs': tr('音色填 ElevenLabs 的 voice ID；勾「用原声克隆」会先用这位说话人的原声在你的账号里建一个音色。'),
            'cosyvoice': tr('填 CosyVoice FastAPI 服务地址；音色填内置说话人（如 中文女），或勾「用原声克隆」用原声零样本克隆。'),
            'gpt_sovits': tr('填 GPT-SoVITS api_v2 地址；每位说话人都要参考音频，会自动截取原声（服务须在这台电脑上）。'),
            'fish_speech': tr('填 Fish Speech API 地址；音色填已保存的 reference_id，或勾「用原声克隆」。'),
        }
        self.service_hint.setText(hints[engine])
        if engine == 'gpt_sovits':
            for row in range(self.table.rowCount()):
                self.table.item(row, CLONE).setCheckState(Qt.CheckState.Checked)

    # -- reading the window
    def settings(self):
        engine = self.engine.currentData()
        settings = tts.TtsSettings(engine=engine, base_url=self.base.text().strip(), model=self.model.text().strip(),
                                   sample_rate=int(self.rate.currentData()))
        settings.api_key = self.key.text().strip() or tts.stored_key(engine, settings.base())
        return settings

    def voices(self):
        result = {}
        for row in range(self.table.rowCount()):
            speaker = self.table.item(row, NAME).data(Qt.ItemDataRole.UserRole)
            result[speaker] = tts.Voice(name=self.table.item(row, VOICE).text().strip())
        return result

    def cloned(self):
        return {self.table.item(row, NAME).data(Qt.ItemDataRole.UserRole) for row in range(self.table.rowCount())
                if self.table.item(row, CLONE).checkState() == Qt.CheckState.Checked}

    # -- jobs
    def _start(self, task, finished, message):
        if self.job is not None:
            return
        self.job = _Job(task, self)
        self.job.connect_ui(self.job.progress, self.status.setText)
        self.job.connect_ui(self.job.done, lambda value, error: self._finished(value, error, finished))
        for button in (self.generate, self.export, self.audition):
            button.setEnabled(False)
        self.cancel.setEnabled(True)
        self.busy.show()
        self.status.setText(message)
        self.job.start()

    def _finished(self, value, error, finished):
        self.job = None
        self.busy.hide()
        self.cancel.setEnabled(False)
        self.generate.setEnabled(self.table.rowCount() > 0)
        self.audition.setEnabled(True)
        self.export.setEnabled(self.result is not None)
        if error:
            self.status.setText(tr('没有完成：{error}', error=error))
        elif value is None:
            self.status.setText(tr('已停止，工程没有改动。'))
        else:
            finished(value)

    def _cancel(self):
        if self.job is not None:
            self.job.stop.set()
            self.status.setText(tr('正在停止…'))

    def _check(self):
        settings = self.settings()
        tts.check_address(settings)
        if tts.ENGINES[settings.engine]['key'] and not settings.api_key:
            raise tts.TtsError(tr('这个配音服务需要 API Key'))
        return settings

    def _generate(self):
        self._make()

    def _make(self, again=None):
        """``again``: the voices of the take before, so that a cloned one keeps its reference and every finished line."""
        try:
            settings = self._check()
        except Exception as error:  # noqa: BLE001
            self.status.setText(str(error))
            return
        if self.bed.currentData() == 'accompaniment':
            ready, reason = dubbing.accompaniment_ready()
            if not ready:
                self.status.setText(tr(reason))
                return
        self._remember()
        voices, clone, project = self.voices() | (again or {}), self.cloned(), self.project
        options = dict(use_translation=self.use_translation.isChecked(), max_rate=self.max_rate.value(),
                       bed_mode=self.bed.currentData(), clone=clone)
        folder, self.made_for = self.folder, self._film()

        def task(cancel, progress):
            return self.runner(project, voices, settings, folder, cancel=cancel, progress=progress, **options)
        self._start(task, self._apply, tr('正在准备配音…'))

    def _film(self):
        """What the dub is made for: where every line stands and what is heard under it."""
        from ..playback.audio_graph import audio_graph_signature
        return dubbing.collect_lines(self.project, use_translation=self.use_translation.isChecked()), audio_graph_signature(self.project)

    def _apply(self, result):
        if self.page.project is not self.project:
            self.status.setText(tr('工程已经切换，没有加入音轨'))
            return
        self.result = result
        saved = (self.choices.get('voices') or {}).get(project_key(self.page), {})
        for speaker, voice in result.voices.items():           # ElevenLabs clones: reuse the new voice id
            if voice.name and speaker in saved and not saved[speaker].get('name'):
                saved[speaker]['name'] = voice.name
                for row in range(self.table.rowCount()):
                    if self.table.item(row, NAME).data(Qt.ItemDataRole.UserRole) == speaker:
                        self.table.item(row, VOICE).setText(voice.name)
        save_choices(self.choices)
        if self._film() != self.made_for:
            self._make(result.voices)                           # cut meanwhile: the finished lines are reused
            return
        command = dubbing.tracks_command(self.project, result.dub, result.duration_ms, bed=result.bed)
        self.page.undo_stack.push(command)
        self.export.setEnabled(True)
        bed = {'accompaniment': tr('和原伴奏'), 'duck': tr('和压低的原声'), 'none': ''}[self.bed.currentData()] if result.bed else ''
        self.status.setText(tr('已加入「AI 配音」音轨{bed}：{summary}。原音轨已静音，播放就能试听；Ctrl+Z 撤销。',
                               bed=bed, summary=dubbing.summary_text(result.summary)))

    def _export(self):
        if self.result is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, tr('导出配音混音'), str(self.folder / 'dub-mix.wav'),
                                              'WAV (*.wav);;M4A (*.m4a)')
        if not path:
            return
        result = self.result

        def task(cancel, progress):
            progress(tr('正在混音…'))
            return dubbing.mix(result.dub, path, bed=result.bed, bed_mode='accompaniment' if result.bed else 'none')
        self._start(task, lambda target: self.status.setText(tr('已导出 {path}', path=str(target))), tr('正在混音…'))

    def _audition(self):
        try:
            settings = self._check()
        except Exception as error:  # noqa: BLE001
            self.status.setText(str(error))
            return
        row = max(0, self.table.currentRow())
        if self.table.rowCount() == 0:
            return
        speaker = self.table.item(row, NAME).data(Qt.ItemDataRole.UserRole)
        voice = self.voices()[speaker]
        lines = [line for line in dubbing.collect_lines(self.project, use_translation=self.use_translation.isChecked())
                 if line.speaker_id == speaker]
        if not lines:
            return
        line = lines[0]
        folder = Path(tempfile.mkdtemp(prefix='dub-audition-'))
        clone = speaker in self.cloned()
        project = self.project

        def task(cancel, progress):
            if clone and not voice.reference_audio:
                lane = dubbing.original_lane(project)
                if lane:
                    progress(tr('正在截取原声…'))
                    from ..media import vocal_separation_service as stems
                    from ..media.vocal_studio_bridge import JobControl
                    from ..playback.audio_graph import capture_lane_audio_graph
                    from dataclasses import replace
                    reference = dubbing.pick_reference(dubbing.collect_lines(project), speaker)
                    end = min(reference.end_ms, reference.start_ms + 12000)
                    layers = capture_lane_audio_graph(project, lane)['segments']
                    source, _ = stems.render_lane(layers, reference.start_ms, end, folder, JobControl(cancel=cancel))
                    shifted = replace(reference, start_ms=0, end_ms=end - reference.start_ms)
                    voice.reference_audio, voice.reference_text = map(str, dubbing.reference_clip(source, shifted, folder / 'ref.wav'))
            progress(tr('正在试听「{text}」…', text=line.text[:24]))
            return tts.synthesize(settings, line.text, voice, folder / 'audition.wav')
        self._start(task, self._play, tr('正在试听…'))

    def _play(self, path):
        from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
        if self.player is None:
            self.player = QMediaPlayer(self)
            self._output = QAudioOutput(self)
            self.player.setAudioOutput(self._output)
        self.player.setSource(QUrl.fromLocalFile(str(path)))
        self.player.play()
        self.status.setText(tr('正在播放试听：{name}', name=Path(path).name))

    def done(self, result):
        self._cancel()
        if self.job is not None:
            self.job.retire()
        if self.player is not None:
            self.player.stop()
        super().done(result)


def open_dubbing(page, **options):
    if getattr(page, 'project', None) is None:
        return None
    dialog = DubbingDialog(page, **options)
    dialog.show()
    return dialog
