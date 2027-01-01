"""Evidence in the Studio listening queue and the caption menu.

Only the two explicit accept buttons reach the editor command. Inference,
thumbnail decoding and preparation for listening run on detached data.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
import os
from pathlib import Path
from queue import Empty, SimpleQueue
import sqlite3

from PySide6.QtCore import QBuffer, QIODevice, QRunnable, QSize, Qt, QThreadPool, QTimer
from PySide6.QtGui import QIcon, QImage, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QDialog, QFrame, QHeaderView, QLabel,
                               QScrollArea, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from ..design.tray_colours import tray_colours
from ..i18n import tr
from ..projects.project_snapshot import pin_edit
from ..recognition.service import CancellationToken
from . import evidence_proofread_actions as review
from . import evidence_proofread_media as media
from . import evidence_proofread_widgets as ui


def enabled():
    return os.getenv("TWOBYTEASR_EVIDENCE_PROOFREAD", "") not in ("0", "off", "false")


def show_evidence(page, cue_id=None, span=None):
    if not enabled() or not review.idle(page):
        return
    listener = getattr(page, "_listen_controller", None)
    if listener is not None and listener.active:
        listener._pending_apply = None
        listener._after_play.stop()
        listener._follow.stop()
        listener.player.stop()
        listener._pause_main()
    elif getattr(page, "video", None) and getattr(page.video, "controller", None):
        if not page.video.playback_position_snapshot().paused:
            page.video.set_paused(True)
            page._sync_play_button(True)
    current = getattr(page, "_evidence_proofread", None)
    if current is not None and current.isVisible():
        current.raise_()
        return
    box = EvidenceDialog(page, cue_id, span)
    page._evidence_proofread = box
    box.finished.connect(lambda _: setattr(page, "_evidence_proofread", None))
    box.open()
    box.load()


class _Job(QRunnable):
    def __init__(self, work, token, replies):
        super().__init__()
        self.work, self.token, self.replies = work, token, replies

    def run(self):
        try:
            self.token.raise_if_cancelled()
            self.replies.put((True, self.work(self.token)))
        except Exception as error:
            self.replies.put((False, type(error).__name__))


class EvidenceDialog(QDialog):
    def __init__(self, page, cue_id=None, span=None):
        super().__init__(page.window())
        self.page, self.owner = page, page.project
        self.focus_id, self.span = cue_id, span
        self.exceptions = review.ExceptionsList(self.owner)
        self.colours = tray_colours()
        self.ignored = set()
        self.token = self.sink = self.card = self.graph = self.undo_at = None
        self.stamps = {}
        self.preview = ()
        self.sync_entity = None
        self.extra = {}
        self.timer = QTimer(self)
        self.timer.setInterval(30)
        self.timer.timeout.connect(self._receive)
        self.finished.connect(self._stop)
        QApplication.instance().aboutToQuit.connect(self._stop)
        self.setWindowTitle(tr("证据听校"))
        # The assistant refuses every press/set in a listen panel, even from the caption menu.
        self.setObjectName("listenPanel")
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setStyleSheet(ui.style(self.colours))
        self._build()
        screen = self.screen().availableGeometry()
        self.resize(min(875, screen.width()-48), min(636, screen.height()-70))

    def _build(self):
        body = QVBoxLayout(self)
        body.setContentsMargins(18, 16, 18, 14)
        body.setSpacing(10)
        self.queue = ui.combo()
        self.queue.setAccessibleName(tr("待核对的字幕"))
        self.queue.currentIndexChanged.connect(self._pick)
        self.all_sources = ui.button(tr("全部证据来源"), lambda: ui.details(self.card, self))
        self.refresh = ui.button(tr("刷新"), self._refresh)
        body.addLayout(ui.row(self.queue, self.all_sources, self.refresh))

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        content = QWidget()
        self.scroll.setWidget(content)
        body.addWidget(self.scroll, 1)
        host = QVBoxLayout(content)
        host.setContentsMargins(0, 0, 0, 0)
        host.setSpacing(10)

        summary, box = ui.panel()
        self.suggestion = ui.label(role="headline")
        self.sentence = ui.label(role="sentence")
        self.sentence.setTextFormat(Qt.RichText)
        self.why = ui.label(role="accent")
        self.notes = ui.label(role="muted")
        for widget in (self.suggestion, self.sentence, self.why, self.notes):
            box.addWidget(widget)
        host.addWidget(summary)

        source, box = ui.panel()
        box.addWidget(ui.label(tr("声音与说话人"), "title"))
        self.location = ui.label(role="muted")
        self.original = ui.button(tr("听原声"), lambda: self._play(self.overlap_mix or self.card.original))
        self.stem = ui.button(tr("听分离人声"), lambda: self._play(self.card.separated))
        self.word = ui.button(tr("只听这个词"), lambda: self._play(self.card.focus))
        self.stop = ui.button(tr("停止"), self._stop)
        self.split = ui.button(tr("本机分离叠话"), self._split)
        self.quality = ui.label()
        self.voice = ui.label(role="muted")
        box.addWidget(self.location)
        box.addWidget(ui.flow(self.original, self.stem, self.word, self.stop, self.split))
        box.addWidget(self.quality)
        box.addWidget(self.voice)
        box.addSpacing(3)
        box.addWidget(ui.label(tr("词库与历史"), "title"))
        self.history = ui.label()
        box.addWidget(self.history)
        box.addStretch()

        picture, box = ui.panel()
        self.ocr = ui.button(tr("识别本句画面"), self._ocr)
        box.addLayout(ui.row(ui.label(tr("画面文字"), "title"), self.ocr))
        self.frame = ui.button("", self._enlarge, "frame")
        self.frame.setAccessibleName(tr("放大画面"))
        self.frame.setMinimumHeight(148)
        self.frame.setIconSize(QSize(265, 148))
        box.addWidget(self.frame)
        self.frames = ui.combo()
        self.frames.setAccessibleName(tr("画面文字"))
        self.frames.currentIndexChanged.connect(self._thumbnail)
        self.frame_note = ui.label(role="muted")
        box.addWidget(self.frames)
        box.addWidget(self.frame_note)
        box.addStretch()
        columns = ui.row(source, picture)
        columns.setStretch(0, 1)
        columns.setStretch(1, 1)
        host.addLayout(columns)

        local, box = ui.panel()
        self.model = ui.combo()
        self.model.setAccessibleName(tr("本机识别模型"))
        for key, name in media.MODELS.items():
            self.model.addItem(name, key)
        settings = getattr(self.page, "runtime_settings", {}) or {}
        models = settings.get("models", {})
        for key in (models.get("qwen_asr_backend"), models.get("primary_asr_backend")):
            key = "qwen_local" if key == "local" else key
            if key in media.MODELS:
                self.model.setCurrentIndex(self.model.findData(key))
                break
        self.scope = ui.combo()
        self.scope.setAccessibleName(tr("识别范围"))
        self.retry = ui.button(tr("仅此区间重新识别"), self._retry)
        self.transcript = ui.label()
        box.addLayout(ui.row(ui.label(tr("本机复听"), "title"), self.scope, self.model, self.retry))
        box.addWidget(self.transcript)
        self.transcript.hide()
        host.addWidget(local)
        host.addStretch()

        self.diffs = QTableWidget(0, 3)
        self.diffs.setHorizontalHeaderLabels([tr("位置"), tr("当前字幕"), tr("采用后")])
        self.diffs.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.diffs.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.diffs.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.diffs.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.diffs.verticalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.diffs.setTextElideMode(Qt.ElideNone)
        self.diffs.verticalHeader().hide()
        self.diffs.setItemDelegate(ui.DifferenceDelegate(self.diffs, self.colours))
        self.diffs.hide()
        body.addWidget(self.diffs, 1)

        self.status = ui.label(role="muted")
        self.cancel = ui.button(tr("取消"), self._stop)
        body.addLayout(ui.row(self.status, self.cancel))
        self.ignore = ui.button(tr("忽略并加入白名单"), self._ignore)
        self.undo = ui.button(tr("撤销采用"), self._undo)
        self.batch = ui.button(tr("预览同实体修改"), self._preview)
        self.single = ui.button(tr("仅改此处"), self._single, "primary")
        self.back = ui.button(tr("返回"), self._back)
        self.accept_all = ui.button("", self._batch, "primary")
        self.close_button = ui.button(tr("关闭"), self.reject)
        body.addWidget(ui.flow(self.close_button, self.undo, self.ignore, self.batch, self.single,
                               self.back, self.accept_all))
        self._buttons()

    def _buttons(self):
        ready = self.token is None
        card = self.card
        normal = not self.preview
        self.cancel.setVisible(not ready)
        self.cancel.setEnabled(not ready and not self.token.is_cancelled)
        self.stop.setEnabled(self.sink is not None)
        self.queue.setEnabled(normal and ready and card is not None)
        self.scroll.setVisible(normal)
        self.diffs.setVisible(not normal)
        self.scroll.widget().setEnabled(ready and card is not None)
        self.refresh.setEnabled(normal and ready)
        self.all_sources.setEnabled(ready and card is not None)
        self.undo.setVisible(normal and self.undo_at is not None)
        self.undo.setEnabled(ready)
        self.back.setVisible(not normal)
        self.accept_all.setVisible(not normal)
        self.accept_all.setEnabled(ready and not normal)
        for button in (self.ignore, self.single, self.batch):
            button.setVisible(normal and card is not None and bool(card.after))
            button.setEnabled(ready)
        if not card:
            return
        excluded = self.exceptions.key(card) in self.ignored
        self.ignore.setText(tr("移出白名单") if excluded else tr("忽略并加入白名单"))
        actionable = bool(card.entity_id) and not card.review_only
        self.ignore.setEnabled(ready and actionable)
        self.single.setEnabled(ready and actionable and not excluded and bool(card.after) and not card.protected)
        sync = card.batchable and self.sync_entity == (card.entity_id, card.after)
        self.batch.setVisible(normal and not excluded and (bool(self.others) or sync))
        self.batch.setText(tr("预览同步其余 {n} 处", n=len(self.others)+int(sync)))
        self.original.setEnabled(bool(card.mix or card.original))
        self.stem.setEnabled(card.separated is not None)
        self.word.setVisible(card.focus is not None)
        self.split.setVisible(bool(card.original and card.overlap and not card.separated))
        self.ocr.setEnabled(bool(card.original))
        self.retry.setEnabled(self.scope.count() > 0)

    def _current(self):
        if (enabled() and self.owner is self.page.project and review.idle(self.page)
                and review.revision(self.page) == self.version):
            return True
        self.status.setText(tr("工程已变化，刷新后再核对。"))
        return False

    def _run(self, task, callback, progress, failure):
        if self.token or not self._current():
            return
        self._silence()
        self.token = CancellationToken()
        self.callback, self.failure = callback, failure
        self.replies = SimpleQueue()
        self.status.setText(progress)
        self._buttons()
        QThreadPool.globalInstance().start(_Job(task, self.token, self.replies))
        self.timer.start()

    def _receive(self):
        try:
            ok, result = self.replies.get_nowait()
        except Empty:
            return
        self.timer.stop()
        cancelled = self.token.is_cancelled
        self.token = None
        self._buttons()
        if cancelled or not self._current():
            return
        if not ok:
            self.status.setText(self.failure)
            return
        self.status.clear()
        self.callback(result)

    def _stop(self):
        self._silence()
        if self.token:
            self.token.cancel()
            # Drain this worker's reply before allowing a second local model task.
            self.status.setText(tr("已取消，原文未改。"))
            self._buttons()

    def _refresh(self):
        self.extra.clear()
        self.load()

    def load(self, *, notice=""):
        if self.page.project is not self.owner or self.token:
            return
        self.version = review.revision(self.page)
        try:
            draft = pin_edit(self.owner)
        except RuntimeError:
            self.status.setText(tr("工程已变化，刷新后再核对。"))
            return
        target = self.focus_id or getattr(self.page, "selected_cue_id", None)
        track_locks = review.locked_caption_speakers(self.owner, self.page)
        extras, exceptions = dict(self.extra), self.exceptions
        listener = getattr(self.page, "_listen_controller", None)
        if listener is not None and listener.active:
            # Runtime QC may be newer than the saved recognition attachments. Pass only
            # the visible warning data, never the live controller, blind labels or players.
            keys = ("cue_id", "text", "state", "span", "suggestion", "reason")
            extras["listen_items"] = deepcopy([
                {**{key: item.get(key) for key in keys},
                 "evidence": {key: (item.get("evidence") or {}).get(key) for key in ("sources", "others")}}
                for item in listener.items.items
                if not item.get("gone") and not item.get("label_case") and item.get("state") == "open"])
        self.card = None
        self.queue.clear()

        def work(token):
            from ..recognition.evidence_graph import build_graph

            project = draft()
            fallback = (target,) if target else tuple(c.id for c in project.cues[:1])
            graph = build_graph(project, fallback_ids=fallback, cancelled=lambda: token.is_cancelled, **extras)
            token.raise_if_cancelled()
            # An unsaved track lock or an inherited confirmation may be more restrictive
            # than the recognition receipt. Hide those occurrences from the preview too.
            held = review.protected_reasr_ids(project, project.cues, track_locks)
            if held:
                graph = replace(graph, cards=tuple(
                    replace(c, protected=True, high_confidence=False, reasons=(*c.reasons, "protected"))
                    if c.cue_id in held and not c.protected else c for c in graph.cards))
            return graph, exceptions.entries(), media.media_stamp(graph.cards)

        def ready(result):
            self.graph, self.ignored, self.stamps = result
            self._populate(target, notice)

        self._run(work, ready, tr("正在整理本片证据…"), tr("无法读取证据，请检查原片和本机资料。"))

    def _populate(self, target, notice=""):
        self.queue.blockSignals(True)
        self.queue.clear()
        self.cards = tuple(sorted(self.graph.cards, key=lambda c: self.exceptions.key(c) in self.ignored))
        selected = None
        for index, card in enumerate(self.cards):
            value = f"{card.before} → {card.after}" if card.after else card.text
            if self.exceptions.key(card) in self.ignored:
                value = tr("已忽略 · {item}", item=value)
            self.queue.addItem(f"{ui.clock(card.start_ms)}    {card.speaker_id}    {value[:90]}")
            if card.cue_id == target and (selected is None or self.span and card.start <= self.span[0] < card.end):
                selected = index
        self.queue.setCurrentIndex(selected or 0)
        self.queue.blockSignals(False)
        if self.cards:
            self._pick(selected or 0, notice)
        else:
            self.status.setText(tr("没有可供核对的字幕。"))
            self._buttons()

    def _pick(self, index, notice=""):
        if index < 0 or self.token:
            return
        self._silence()
        c = self.card = self.cards[index]
        self.focus_id, self.span = c.cue_id, (c.start, c.end)
        self.others = tuple(o for o in self.graph.related(c) if self.exceptions.key(o) not in self.ignored)
        self.suggestion.setText(tr("建议 {before} → {after}", before=c.before, after=c.after)
                                if c.after else tr("复听这条字幕"))
        self.sentence.setText(ui.highlighted(c.text, c.start, c.end, self.colours))
        self.why.setText(ui.reasons(k for k in c.reasons if k not in {"voice", "unknown", "mix", "separated"}))
        self.why.setVisible(bool(self.why.text()))
        notes = []
        if c.review_only:
            notes.append(tr("来自智能听校，仅供核对。"))
        elif c.after:
            if c.high_confidence:
                notes.append(tr("高置信建议"))
            notes.append(tr("候选评分 {score}", score=f"{c.confidence:.2f}"))
        if c.alternatives:
            notes.append(tr("其他写法 {names}", names=" / ".join(c.alternatives)))
        self.notes.setText("   ·   ".join(notes))
        self.notes.setVisible(bool(notes))
        self.location.setText(f"{Path(c.original.path).name} · {ui.interval(c.original)}"
                              if c.original else tr("无法确定对应的原片位置"))
        self.overlap_mix = c.mix
        if not self.overlap_mix and c.original and c.overlap:
            self.overlap_mix = replace(c.original, start_ms=c.overlap[0], end_ms=c.overlap[1])
        self.original.setText(tr("听叠话原声") if self.overlap_mix else tr("听原声"))
        self.quality.setText((tr("分离轨质量更好") if c.prefer_separated else tr("保留原声，分离轨供对照"))
                             if c.separated else tr("还没有可用的分离轨"))
        self.voice.setText(ui.voice_text(c.voice))
        libraries = " / ".join(c.libraries) or tr("未命中系列词库")
        self.history.setText(tr("{sources} · 历史确认 {count} 次", sources=libraries, count=c.history_count))
        self.scope.clear()
        for ref, title in ((c.original, tr("整句原声")), (self.overlap_mix, tr("叠话原声")),
                           (c.separated, tr("分离人声")), (c.focus, tr("只听这个词"))):
            if ref:
                self.scope.addItem(title, ref)
                self.scope.setItemData(self.scope.count()-1, ui.interval(ref), Qt.ToolTipRole)
        self.transcript.hide()
        self.frames.blockSignals(True)
        self.frames.clear()
        self.pictures = sorted(c.frames, key=lambda f: f.text != c.after)
        for frame in self.pictures:
            self.frames.addItem(f"{ui.clock(frame.at_ms)}   {frame.category} · {frame.text}")
        self.frames.blockSignals(False)
        self.frames.setVisible(len(c.frames) > 1)
        self.frame.setIcon(QIcon())
        self.frame.setText(tr("没有画面证据"))
        self.frame.setEnabled(False)
        self.frame_note.setText(tr("可在本机读取原片中的画面文字。"))
        self._buttons()
        self.scroll.verticalScrollBar().setValue(0)
        self.status.setText(notice)
        if c.frames:
            self._thumbnail(0, notice)

    def _unchanged(self, cards):
        if not self._current():
            return False
        for path, current in media.media_stamp(cards).items():
            if current != self.stamps.get(path):
                self.status.setText(tr("原片已变化，证据已过期。"))
                return False
        return True

    def _thumbnail(self, index, notice=""):
        if index < 0 or self.token or not self._unchanged((self.card,)):
            return
        frame = self.pictures[index]
        self.frame_note.setText(f"OCR  ·  {ui.clock(frame.at_ms)}  ·  {frame.category}  ·  {frame.text}")
        self.frame.setIcon(QIcon())
        self.frame.setText(tr("画面不可用"))
        self.frame.setEnabled(False)

        def ready(image):
            if not self._unchanged((self.card,)):
                return
            data = image.tobytes()
            copy = QImage(data, image.width, image.height, 3 * image.width, QImage.Format_RGB888).copy()
            self.photo = QPixmap.fromImage(copy)
            self.frame.setText("")
            self.frame.setIcon(QIcon(self.photo))
            self.frame.setEnabled(True)
            self.status.setText(notice)

        self._run(lambda token: media.picture(frame, token), ready, notice, tr("无法读取这一帧。"))

    def _enlarge(self):
        dialog = QDialog(self)
        dialog.setAttribute(Qt.WA_DeleteOnClose)
        dialog.setWindowTitle(self.frame_note.text())
        label = QLabel()
        label.setPixmap(self.photo)
        QVBoxLayout(dialog).addWidget(label)
        dialog.open()

    def _play(self, ref):
        if ref is None or not self._unchanged((self.card,)):
            return
        self._run(lambda token: media.audio(ref, token), self._start_sound,
                  tr("正在读取声音…"), tr("无法读取这段声音。"))

    def _start_sound(self, pcm):
        from PySide6.QtMultimedia import QAudio, QAudioSink, QMediaDevices
        from .director_voice_ui import _preview_pcm

        if not self._unchanged((self.card,)):
            return
        device = QMediaDevices.defaultAudioOutput()
        fmt, packed = _preview_pcm(pcm, device)
        if device.isNull() or not packed:
            self.status.setText(tr("当前音频设备无法试听。"))
            return
        sink = self.sink = QAudioSink(device, fmt, self)
        slider = getattr(self.page, "volume_slider", None)
        if slider is not None:
            sink.setVolume(min(1., max(0., slider.value()/100.)))
        stream = QBuffer(sink)
        stream.setData(packed)
        stream.open(QIODevice.ReadOnly)

        def changed(state):
            if self.sink is sink and state in (QAudio.IdleState, QAudio.StoppedState):
                if sink.error() != QAudio.NoError:
                    self.status.setText(tr("当前音频设备无法试听。"))
                QTimer.singleShot(0, self, lambda: self._silence() if self.sink is sink else None)

        sink.stateChanged.connect(changed)
        sink.start(stream)
        self._buttons()

    def _silence(self):
        sink, self.sink = self.sink, None
        if sink is not None:
            sink.reset()
            sink.deleteLater()
            self.stop.setEnabled(False)

    def _extra(self, **data):
        if not self._unchanged((self.card,)):
            return
        source = self.card.original.path
        if source != self.extra.get("source_path"):
            self.extra = {"source_path": source}
        self.extra.update(data)
        self.load()

    def _ocr(self):
        if self._unchanged((self.card,)):
            ref = self.card.original
            self._run(lambda token: media.read_picture(ref, token),
                      lambda result: self._extra(visual=result, visual_domain="source") if result.terms else
                      self.status.setText(tr("本句画面没有可核对的词。")),
                      tr("正在本机识别本句画面…"), tr("无法读取画面，请检查原片或本机 OCR。"))

    def _split(self):
        if self._unchanged((self.card,)):
            draft, card = pin_edit(self.owner), self.card
            self._run(lambda token: media.split(draft(), card, token),
                      lambda result: self._extra(windows=(result,)), tr("正在本机分离这段叠话…"),
                      tr("请检查分离模型和独讲样本，无法确认说话人时保留原声。"))

    def _retry(self):
        if not self._unchanged((self.card,)):
            return
        if (getattr(self.page, "_recognition_running", False)
                or getattr(getattr(self.page, "_reasr_task", None), "ended", 0) is None):
            self.status.setText(tr("正在识别，请稍后再试。"))
            return
        draft = pin_edit(self.owner)
        ref, backend = self.scope.currentData(), self.model.currentData()
        self.transcript.hide()

        def ready(text):
            if self._unchanged((self.card,)):
                self.transcript.setText(tr("复听结果（未改正文） · {text}", text=text))
                self.transcript.show()
                QTimer.singleShot(0, self, lambda: self.scroll.ensureWidgetVisible(self.transcript))

        self._run(lambda token: media.local_transcript(ref, backend, draft(), token), ready,
                  tr("正在本机复听这个区间…"), tr("未获得结果，请检查本机模型与声音区间（最长 30 秒）。"))

    def _ignore(self):
        if not self._unchanged((self.card,)):
            return
        ignore = self.exceptions.key(self.card) not in self.ignored
        try:
            self.exceptions.set_ignored(self.card, ignore)
            self.ignored = self.exceptions.entries()
        except (OSError, sqlite3.Error):
            self.status.setText(tr("无法保存本片白名单。"))
            return
        self._populate(self.focus_id, tr("已忽略本片中这个词的这项建议。") if ignore else tr("已移出白名单。"))

    def _preview(self):
        cards = (self.card, *self.others)
        if not self._unchanged(cards):
            return
        changes = review.planned_changes(self.page, cards, ignored=self.ignored)
        if not changes:
            self.status.setText(tr("字幕已变化、已确认或已锁定，没有改动。"))
            return
        self._silence()
        self.preview = changes
        self.diffs.setRowCount(len(changes))
        for row, change in enumerate(changes):
            for col, text in enumerate((f"{ui.clock(change.start_ms)} · {change.speaker}",
                                        change.before, change.after)):
                item = QTableWidgetItem(text)
                if col:
                    item.setData(Qt.UserRole, ui.difference_ranges(change.cards, after=col == 2))
                self.diffs.setItem(row, col, item)
        self.status.setText(tr("包含当前项，共 {n} 处。确认后可一步撤销。", n=len(cards)))
        self.accept_all.setText(tr("确认采用 {n} 处", n=len(cards)))
        self._buttons()
        self.diffs.resizeRowsToContents()

    def _back(self):
        self.preview = ()
        self.status.clear()
        self._buttons()

    def _single(self):
        self._commit(review.planned_changes(self.page, (self.card,), ignored=self.ignored))

    def _batch(self):
        self._commit(self.preview)

    def _commit(self, changes):
        cards = tuple(c for row in changes for c in row.cards)
        if self.token or not self._unchanged(cards):
            return
        self._silence()
        try:
            accepted = review.adopt(self.page, changes, self.version)
        except (ValueError, OSError, RuntimeError, KeyError, sqlite3.Error):
            accepted = False
        if not accepted:
            self.status.setText(tr("字幕已变化、已确认或已锁定，没有改动。"))
            return
        self.undo_at = review.revision(self.page)
        self.sync_entity = None
        if len(cards) == 1 and self.others:
            self.sync_entity = (cards[0].entity_id, cards[0].after)
            self.focus_id = self.others[0].cue_id
            self.span = (self.others[0].start, self.others[0].end)
        self._back()
        self.load(notice=tr("已采用 {n} 处，可一步撤销。", n=len(cards)))

    def _undo(self):
        if not self._current() or self.undo_at != self.version or not self.page.undo_stack.canUndo():
            self.status.setText(tr("工程已变化，刷新后再核对。"))
            return
        self._silence()
        before = self.page.undo_stack.index()
        self.page.undo_stack.undo()
        self.undo_at = None
        self.sync_entity = None
        self.load(notice=tr("已撤销采用。") if self.page.undo_stack.index() < before else tr("未能撤销。"))
