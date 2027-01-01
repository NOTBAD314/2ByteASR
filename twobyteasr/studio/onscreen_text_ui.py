"""画面文字（花字）: pick the part of the picture to read, try a minute from the playhead, make a track.

2026-12-09 (user): 预览画面框选 ROI 与「跳过底部主字幕带」、从播放头「试跑 1 分钟」临时叠加预览、
自动生成带坐标的独立花字轨与「背景中位色底板遮盖」；LaMa 原字抹除做成独立按需下载的外部可选运行层.

* The area (region and skipped band) is remembered per project in QSettings and also used by the
  picture-text scan of ``VisualContextDialog``.
* 「试跑 1 分钟」 scans from the playhead with a one-second step and draws what it read over the
  preview (``TrialOverlay``) while the dialog is open; nothing is written to the project.
* 「生成花字轨」 scans the in/out range (or the whole timeline), joins the reads into items
  (``recognition.onscreen_text``) and adds one positioned track with ``ImportSubtitlesCommand``.
* LaMa (``recognition.lama_inpaint``) is offered only as a download; once there, it writes a copy of
  the video with the items' words erased.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import tempfile
import threading

from PySide6.QtCore import QPointF, QRectF, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QProgressBar,
    QPushButton, QVBoxLayout, QWidget,
)

from ..i18n import tr
from ..recognition import onscreen_text as ot

AREA_KEY = 'onscreen_text/area/'
ACCENT = QColor('#FF5C8A')


# ---- the remembered area ---------------------------------------------------------------------
def _identity(page):
    return hashlib.sha1(str(getattr(page, 'project_path', '') or page.project.media.path or 'unsaved').encode()).hexdigest()


def _qsettings():
    from PySide6.QtCore import QSettings
    return QSettings('2ByteASR', '2ByteASR')


def area_for(page, default_skip=False):
    """(region or None, skip fraction) for the page's project, as last chosen in the 花字 dialog.

    With nothing chosen yet the whole picture is read and, unless ``default_skip``, nothing is
    skipped: the picture-evidence scan keeps reading what it read before 2026-12-09.
    """
    from ..recognition.visual_ocr import clean_area
    try:
        value = json.loads(str(_qsettings().value(AREA_KEY + _identity(page), '') or '{}'))
    except (TypeError, ValueError):
        value = {}
    skip = value.get('skip', ot.subtitle_band(page.project)) if value.get('skip_on', default_skip) else 0.
    return clean_area(value.get('region'), skip)


def area_choice(page):
    """(region, skip_on, band) as the controls show them."""
    try:
        value = json.loads(str(_qsettings().value(AREA_KEY + _identity(page), '') or '{}'))
    except (TypeError, ValueError):
        value = {}
    from ..recognition.visual_ocr import clean_area
    region, _ = clean_area(value.get('region'))
    return region, bool(value.get('skip_on', True)), float(value.get('skip', ot.subtitle_band(page.project)))


def remember_area(page, region, skip_on, band):
    from ..recognition.visual_ocr import clean_area
    region, band = clean_area(region, band)
    _qsettings().setValue(AREA_KEY + _identity(page), json.dumps(
        dict(region=list(region) if region else None, skip_on=bool(skip_on), skip=band)))


def area_text(region, skip):
    where = tr('整个画面') if region is None else tr('框选区域（左 {x}% 上 {y}% 宽 {w}% 高 {h}%）',
                                                    x=round(region[0]*100), y=round(region[1]*100),
                                                    w=round(region[2]*100), h=round(region[3]*100))
    return where + ('，' + tr('跳过底部 {percent}%', percent=round(skip*100)) if skip else '')


# ---- a frame of the preview ------------------------------------------------------------------
def grab_frame(page, ms, folder):
    """The picture under the playhead as a PNG in ``folder``, from the clip's own source file."""
    from ..recognition import visual_context as vc
    from ..recognition.lama_inpaint import _ffmpeg, _run
    spans = vc.region(vc.picture_spans(page.project), int(ms), int(ms) + 1)
    if not spans:
        raise ValueError(tr('播放头这里没有视频画面'))
    span = spans[0]
    target = Path(folder) / f'frame-{int(ms)}.png'
    _run([_ffmpeg(), '-nostdin', '-hide_banner', '-loglevel', 'error', '-ss', f'{span.source_time(int(ms))/1000:.3f}',
          '-i', str(span.path), '-map', '0:v:0', '-frames:v', '1', '-y', str(target)], 60)
    return target


class _AreaCanvas(QWidget):
    changed = Signal()

    def __init__(self, picture, region, band):
        super().__init__()
        self.picture = QPixmap(str(picture))
        self.region, self.band = region, band
        self._anchor = None
        self.setMinimumSize(640, 360)
        self.setCursor(Qt.CursorShape.CrossCursor)

    def frame(self):
        width, height = self.picture.width() or 16, self.picture.height() or 9
        scale = min(self.width()/width, self.height()/height)
        w, h = width*scale, height*scale
        return QRectF((self.width()-w)/2, (self.height()-h)/2, w, h)

    def _fraction(self, pos):
        rect = self.frame()
        return (max(0., min(1., (pos.x()-rect.x())/rect.width())), max(0., min(1., (pos.y()-rect.y())/rect.height())))

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._anchor = self._fraction(event.position())

    def mouseMoveEvent(self, event):
        if self._anchor is not None:
            (x0, y0), (x1, y1) = self._anchor, self._fraction(event.position())
            self.region = (min(x0, x1), min(y0, y1), abs(x1-x0), abs(y1-y0))
            self.update()

    def mouseReleaseEvent(self, event):
        if self._anchor is not None:
            self._anchor = None
            if self.region and (self.region[2] < .02 or self.region[3] < .02):
                self.region = None
            self.update()
            self.changed.emit()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor('#101014'))
        rect = self.frame()
        painter.drawPixmap(rect, self.picture, QRectF(self.picture.rect()))
        if self.band:
            band = QRectF(rect.x(), rect.bottom() - rect.height()*self.band, rect.width(), rect.height()*self.band)
            painter.fillRect(band, QColor(255, 92, 138, 70))
            painter.setPen(QPen(ACCENT, 1, Qt.PenStyle.DashLine))
            painter.drawLine(band.topLeft(), band.topRight())
            painter.setPen(QColor('#FFFFFF'))
            painter.drawText(band.adjusted(8, 4, -8, -4), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
                             tr('主字幕带：不读这里'))
        if self.region:
            x, y, w, h = self.region
            box = QRectF(rect.x() + x*rect.width(), rect.y() + y*rect.height(), w*rect.width(), h*rect.height())
            shade = QColor(0, 0, 0, 120)
            for part in (QRectF(rect.x(), rect.y(), rect.width(), box.top()-rect.y()),
                         QRectF(rect.x(), box.bottom(), rect.width(), rect.bottom()-box.bottom()),
                         QRectF(rect.x(), box.top(), box.left()-rect.x(), box.height()),
                         QRectF(box.right(), box.top(), rect.right()-box.right(), box.height())):
                painter.fillRect(part, shade)
            painter.setPen(QPen(ACCENT, 2))
            painter.drawRect(box)
        painter.end()


class RegionPicker(QDialog):
    """Drag a rectangle over the frame under the playhead; the subtitle band is shaded."""

    def __init__(self, parent, picture, region, skip_on, band):
        super().__init__(parent)
        self.setWindowTitle(tr('框选要识别的画面区域'))
        layout = QVBoxLayout(self)
        hint = QLabel(tr('在画面上拖出一个框，只识别框里的文字；不框就是整个画面。'))
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.canvas = _AreaCanvas(picture, region, band if skip_on else 0.)
        layout.addWidget(self.canvas, 1)
        row = QHBoxLayout()
        self.skip = QCheckBox(tr('跳过底部主字幕带'))
        self.skip.setChecked(skip_on)
        self.band = QDoubleSpinBox()
        self.band.setRange(5, 60)
        self.band.setSuffix(' %')
        self.band.setDecimals(0)
        self.band.setValue(round(band*100))
        for widget in (self.skip, self.band):
            row.addWidget(widget)
        row.addStretch(1)
        self.whole = QPushButton(tr('整个画面'))
        self.cancel = QPushButton(tr('取消'))
        self.accept_button = QPushButton(tr('用这个区域'))
        self.accept_button.setDefault(True)
        for widget in (self.whole, self.cancel, self.accept_button):
            row.addWidget(widget)
        layout.addLayout(row)
        self.skip.toggled.connect(self._band)
        self.band.valueChanged.connect(self._band)
        self.whole.clicked.connect(self._whole)
        self.cancel.clicked.connect(self.reject)
        self.accept_button.clicked.connect(self.accept)
        self.resize(900, 620)

    def _band(self, *_):
        self.canvas.band = self.band.value()/100 if self.skip.isChecked() else 0.
        self.canvas.update()

    def _whole(self):
        self.canvas.region = None
        self.canvas.update()

    def result_area(self):
        return self.canvas.region, self.skip.isChecked(), self.band.value()/100


# ---- what the trial read, over the preview ---------------------------------------------------
class TrialOverlay(QWidget):
    """Boxes and words the trial read, drawn over the preview at the playhead. Not part of the project."""

    def __init__(self, page, items):
        host = getattr(page, 'video', None)
        super().__init__(host if isinstance(host, QWidget) else None)
        self.page, self.items = page, list(items)
        self.setObjectName('onscreenTrialOverlay')
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self._last = None
        self.timer = QTimer(self, interval=66)
        self.timer.timeout.connect(self._tick)
        self.place()
        self.show()
        self.raise_()
        self.timer.start()

    def place(self):
        compositor = getattr(self.page, 'video_compositor', None)
        parent = self.parentWidget()
        if isinstance(compositor, QWidget) and parent is not None and compositor.parentWidget() is parent:
            self.setGeometry(compositor.geometry())
        elif parent is not None:
            self.setGeometry(parent.rect())

    def playhead(self):
        return int(getattr(getattr(self.page, 'timeline', None), 'playhead_ms', 0) or 0)

    def _tick(self):
        now = self.playhead()
        if now != self._last:
            self._last = now
            self.update()

    def picture_rect(self):
        media = self.page.project.media
        width = getattr(media, 'width', 0) or int(self.page.project.render_settings.get('play_res_x', 1920) or 1920)
        height = getattr(media, 'height', 0) or int(self.page.project.render_settings.get('play_res_y', 1080) or 1080)
        scale = min(self.width()/width, self.height()/height)
        return QRectF((self.width()-width*scale)/2, (self.height()-height*scale)/2, width*scale, height*scale)

    def shown(self):
        return ot.active(self.items, self.playhead())

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.picture_rect()
        font = QFont(self.font())
        font.setPixelSize(13)
        painter.setFont(font)
        shown = self.shown()
        for item in shown:
            x, y, w, h = item.box
            box = QRectF(rect.x() + x*rect.width(), rect.y() + y*rect.height(), w*rect.width(), h*rect.height())
            painter.setPen(QPen(ACCENT, 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(box, 3, 3)
            label = QRectF(box.left(), max(rect.top(), box.top() - 20), max(box.width(), 60), 18)
            painter.fillRect(label, QColor(16, 16, 20, 210))
            painter.setPen(QColor('#FFFFFF'))
            painter.drawText(label.adjusted(4, 0, -4, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                             item.text)
        chip = QRectF(rect.x() + 8, rect.bottom() - 30, 300, 22)      # bottom left: the words are usually higher up
        painter.fillRect(chip, QColor(16, 16, 20, 200))
        painter.setPen(QColor('#FFD166'))
        painter.drawText(chip.adjusted(8, 0, -8, 0), Qt.AlignmentFlag.AlignVCenter,
                         tr('试跑预览：此刻 {now} 处画面文字（不会写进工程）', now=len(shown)))
        painter.end()

    def close_overlay(self):
        self.timer.stop()
        self.hide()
        self.deleteLater()


# ---- jobs --------------------------------------------------------------------------------------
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
            value = self.task(self.stop, self.progress.emit)
            self.done.emit(value, '')
        except Exception as error:  # noqa: BLE001 - the dialog shows the reason
            from ..recognition.visual_ocr import ScanCancelled
            from ..recognition.lama_inpaint import LamaCancelled
            self.done.emit(None, '' if isinstance(error, (ScanCancelled, LamaCancelled)) else str(error) or type(error).__name__)


def scan_items(project, start, end, cancel, progress, *, region, skip, step_ms, choice='auto', cache=None):
    """Read ``start``–``end`` of the timeline and return the joined on-screen text items."""
    from ..recognition import visual_context as vc
    from ..recognition import visual_ocr as ocr
    from ..runtime_paths import get_runtime_paths
    spans = vc.region(vc.picture_spans(project), int(start), int(end))
    if not spans:
        raise ValueError(tr('这一段没有视频画面'))
    cache = Path(cache) if cache is not None else get_runtime_paths().cache_root / 'visual-ocr-v1'
    if choice == 'auto' and not _rapid_ready():
        choice = 'winrt'
    result = vc.scan_region(spans, cache, step_ms, choice, cancel, progress, region=region, skip_bottom=skip,
                            require_boxes=True)
    if result is None:
        raise ocr.ScanCancelled()
    index, _note = result
    return ot.collect(index.frames, step_ms)


def _rapid_ready():
    from ..recognition import visual_ocr_runtime as runtime
    try:
        return runtime.status() == 'ready'
    except Exception:  # noqa: BLE001
        return False


def _clock(ms):
    from ..providers.nex_multimodal import clock
    return clock(ms)


class OnscreenTextDialog(QDialog):
    def __init__(self, page, *, cache=None, scanner=scan_items):
        super().__init__(page if isinstance(page, QWidget) else None)
        self.page, self.project = page, page.project
        self.cache, self.scanner = cache, scanner
        self.items, self.overlay, self.job = [], None, None
        self.setWindowTitle(tr('画面文字（花字）'))
        self.setObjectName('onscreenTextDialog')
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        intro = QLabel(tr('把画面上的文字（花字、标题、游戏界面字）读成一条单独的字幕轨，每条放在原来的位置上。'))
        intro.setWordWrap(True)
        layout.addWidget(intro)

        region, skip_on, band = area_choice(page)
        self.region = region
        area = QHBoxLayout()
        self.area_label = QLabel()
        self.area_label.setWordWrap(True)
        self.pick = QPushButton(tr('在画面上框选…'))
        self.whole = QPushButton(tr('整个画面'))
        area.addWidget(self.area_label, 1)
        area.addWidget(self.pick)
        area.addWidget(self.whole)
        layout.addLayout(area)
        skip_row = QHBoxLayout()
        self.skip = QCheckBox(tr('跳过底部主字幕带'))
        self.skip.setChecked(skip_on)
        self.skip.setToolTip(tr('画面底部已经压好的主字幕不当成花字；高度按默认字幕样式估算，可以改'))
        self.band = QDoubleSpinBox()
        self.band.setRange(5, 60)
        self.band.setDecimals(0)
        self.band.setSuffix(' %')
        self.band.setValue(round(band*100))
        skip_row.addWidget(self.skip)
        skip_row.addWidget(self.band)
        skip_row.addStretch(1)
        layout.addLayout(skip_row)

        plate_row = QHBoxLayout()
        plate_row.addWidget(QLabel(tr('底板')))
        from ..design.soft_widgets import SegmentedControl
        self.plate = QComboBox()
        self.plate.addItem(tr('背景中位色底板'), 'median')
        self.plate.addItem(tr('不加底板'), 'none')
        self.plate_segments = SegmentedControl(self.plate, self)
        self.plate_segments.setToolTip(tr('底板取原文字周围画面的中位色，盖住原来的字，新字写在上面'))
        plate_row.addWidget(self.plate_segments, 1)
        layout.addLayout(plate_row)

        actions = QHBoxLayout()
        self.trial = QPushButton(tr('从播放头试跑 1 分钟'))
        self.trial.setToolTip(tr('只读播放头后面 1 分钟，结果临时画在预览上，不改工程'))
        self.clear_trial = QPushButton(tr('关闭试跑预览'))
        self.generate = QPushButton(tr('生成花字轨'))
        self.generate.setDefault(True)
        for widget in (self.trial, self.clear_trial, self.generate):
            actions.addWidget(widget)
        layout.addLayout(actions)
        self.range_label = QLabel()
        self.range_label.setObjectName('onscreenRange')
        layout.addWidget(self.range_label)

        self.results = QListWidget()
        self.results.setMinimumHeight(160)
        self.results.setToolTip(tr('双击跳到这条画面文字'))
        layout.addWidget(self.results, 1)
        status = QHBoxLayout()
        self.status = QLabel(tr('还没有读'))
        self.status.setWordWrap(True)
        self.busy = QProgressBar()
        self.busy.setRange(0, 0)
        self.busy.setFixedWidth(110)
        self.busy.hide()
        self.cancel = QPushButton(tr('停止'))
        self.cancel.hide()
        status.addWidget(self.status, 1)
        status.addWidget(self.busy)
        status.addWidget(self.cancel)
        layout.addLayout(status)

        lama = QHBoxLayout()
        self.lama_state = QLabel()
        self.lama_state.setWordWrap(True)
        self.lama_button = QPushButton()
        lama.addWidget(self.lama_state, 1)
        lama.addWidget(self.lama_button)
        layout.addLayout(lama)

        self.pick.clicked.connect(self._pick)
        self.whole.clicked.connect(self._whole)
        self.skip.toggled.connect(self._area_changed)
        self.band.valueChanged.connect(self._area_changed)
        self.trial.clicked.connect(self._trial)
        self.clear_trial.clicked.connect(self.close_trial)
        self.generate.clicked.connect(self._generate)
        self.cancel.clicked.connect(self._cancel)
        self.results.itemDoubleClicked.connect(self._seek)
        self.lama_button.clicked.connect(self._lama)
        self._area_changed()
        self._refresh_lama()
        self.clear_trial.setEnabled(False)
        self.resize(640, 560)

    # -- area
    def area(self):
        from ..recognition.visual_ocr import clean_area
        return clean_area(self.region, self.band.value()/100 if self.skip.isChecked() else 0.)

    def _area_changed(self, *_):
        self.band.setEnabled(self.skip.isChecked())
        region, skip = self.area()
        self.area_label.setText(tr('画面区域：') + area_text(region, skip))
        remember_area(self.page, self.region, self.skip.isChecked(), self.band.value()/100)
        start, end = self.bounds()
        self.range_label.setText(tr('生成花字轨读取 {start} – {end}（有入点出点时只读这一段）',
                                    start=_clock(start), end=_clock(end)))

    def _pick(self):
        folder = Path(tempfile.mkdtemp(prefix='onscreen-frame-'))
        try:
            picture = grab_frame(self.page, self.page.timeline.playhead_ms, folder)
        except Exception as error:  # noqa: BLE001
            self.status.setText(tr('取不到播放头的画面：{error}', error=error))
            return
        picker = RegionPicker(self, picture, self.region, self.skip.isChecked(), self.band.value()/100)
        if picker.exec() == QDialog.DialogCode.Accepted:
            self.region, skip_on, band = picker.result_area()
            self.skip.setChecked(skip_on)
            self.band.setValue(round(band*100))
            self._area_changed()
        import shutil
        shutil.rmtree(folder, ignore_errors=True)

    def _whole(self):
        self.region = None
        self._area_changed()

    def bounds(self):
        from ..timeline.studio_edit_sequence import timeline_duration_ms
        total = max(1, timeline_duration_ms(self.project))
        try:
            from ..recognition.range_recognition import requested_range
            chosen = requested_range(self.project)
        except Exception:  # noqa: BLE001 - no in/out range
            chosen = None
        if chosen and chosen[1] > chosen[0]:
            return int(chosen[0]), int(min(total, chosen[1]))
        return 0, int(total)

    # -- jobs
    def _start(self, kind, task, text):
        if self.job is not None:
            return
        self.kind = kind
        self.job = _Job(task, self)
        self.job.connect_ui(self.job.progress, self.status.setText)
        self.job.connect_ui(self.job.done, self._finished)
        for widget in (self.trial, self.generate, self.lama_button, self.pick):
            widget.setEnabled(False)
        self.busy.show()
        self.cancel.show()
        self.status.setText(text)
        self.job.start()

    def _cancel(self):
        if self.job is not None:
            self.job.stop.set()
            self.status.setText(tr('正在停止…'))

    def _finished(self, value, error):
        self.job = None
        self.busy.hide()
        self.cancel.hide()
        for widget in (self.trial, self.generate, self.pick):
            widget.setEnabled(True)
        self._refresh_lama()
        if error:
            self.status.setText(tr('没有完成：{error}', error=error))
            return
        if value is None:
            self.status.setText(tr('已停止'))
            return
        getattr(self, '_after_' + self.kind)(value)

    def _scan_task(self, start, end, step):
        region, skip = self.area()
        project, cache, scanner = self.project, self.cache, self.scanner
        return lambda stop, progress: scanner(project, start, end, stop, progress, region=region, skip=skip,
                                              step_ms=step, cache=cache)

    def _trial(self):
        from ..timeline.studio_edit_sequence import timeline_duration_ms
        start = int(self.page.timeline.playhead_ms)
        end = min(max(start + 1, timeline_duration_ms(self.project)), start + ot.TRIAL_MS)
        self._start('trial', self._scan_task(start, end, ot.TRIAL_STEP_MS),
                    tr('正在试跑 {start} – {end}…', start=_clock(start), end=_clock(end)))

    def _after_trial(self, items):
        self.items = items
        self._fill(items)
        self.close_trial()
        self.overlay = TrialOverlay(self.page, items)
        self.clear_trial.setEnabled(True)
        self.status.setText(tr('试跑读到 {count} 处画面文字，已临时画在预览上；播放或拖动播放头查看。', count=len(items)))

    def close_trial(self):
        if self.overlay is not None:
            self.overlay.close_overlay()
            self.overlay = None
        self.clear_trial.setEnabled(False)

    def _generate(self):
        start, end = self.bounds()
        step = 1000 if end - start <= 10*60_000 else 2000
        self.read_from = self._film()
        self._start('generate', self._scan_task(start, end, step),
                    tr('正在读取 {start} – {end} 的画面文字…', start=_clock(start), end=_clock(end)))

    def _film(self):
        from marshal import dumps
        from ..projects.studio_project import borrowed_media_records
        from ..timeline.studio_edit_sequence import sequence_of
        return dumps((borrowed_media_records(self.project)['video_tracks'], sequence_of(self.project).to_dict()), 2)

    def _after_generate(self, items):
        if getattr(self.page, 'project', None) is not self.project:
            self.status.setText(tr('工程已切换，已丢弃旧取帧结果。'))
            return
        if self._film() != self.read_from:
            self._generate()                                    # cut meanwhile: the frames that were read are reused
            return
        self.items = items
        self._fill(items)
        if not items:
            self.status.setText(tr('这一段没有读到画面文字；可以换个区域或关掉「跳过底部主字幕带」再试。'))
            return
        self.apply(items)

    def apply(self, items):
        from .nested_sequence_ui import captions_belong_to_parent
        if captions_belong_to_parent(self.page):
            return
        from ..timeline.subtitle_import_command import ImportSubtitlesCommand
        plan = ot.plan_track(self.project, items, plate=self.plate.currentData())
        changed, tracks = getattr(self.page, '_changed', None), getattr(self.page, '_populate_speakers', None)
        command = ImportSubtitlesCommand(self.project, plan, changed if callable(changed) else None,
                                         tracks if callable(tracks) else None)
        command.setText(tr('生成花字轨'))
        stack = getattr(self.page, 'undo_stack', None)
        if stack is not None:
            stack.push(command)
        else:
            command.redo()
        name = plan.speakers[0].name
        extra = ('；' + '；'.join(plan.warnings)) if plan.warnings else ''
        self.status.setText(tr('已生成「{name}」：{count} 条，放在原文字的位置上，可以 Ctrl+Z 撤销。', name=name,
                               count=len(plan.cues)) + extra)
        self.last_track = plan.speakers[0].id
        return plan

    def _fill(self, items):
        self.results.clear()
        for item in items:
            row = QListWidgetItem(f'{_clock(item.start_ms)} – {_clock(item.end_ms)}　{item.text}')
            row.setData(Qt.ItemDataRole.UserRole, item.start_ms)
            self.results.addItem(row)

    def _seek(self, row):
        seek = getattr(self.page, '_seek', None)
        if callable(seek):
            seek(int(row.data(Qt.ItemDataRole.UserRole)) / 1000)

    # -- LaMa
    def _refresh_lama(self):
        from ..recognition import lama_inpaint as lama
        state = lama.status()
        self.lama_status = state
        text = tr(lama.STATUS_TEXT[state])
        if state == 'ready':
            self.lama_button.setText(tr('用 LaMa 抹除原字，另存视频…'))
            self.lama_button.setEnabled(bool(self.items) and self.job is None)
            if not self.items:
                text += tr('；先试跑或生成花字轨，再抹除')
        elif state == 'no-model':
            self.lama_button.setText(tr('下载 LaMa 模型（约 208 MB）'))
            self.lama_button.setEnabled(self.job is None)
        elif state == 'no-runtime':
            self.lama_button.setText(tr('先下载识别组件'))
            self.lama_button.setEnabled(self.job is None)
        else:
            self.lama_button.setText(tr('LaMa 不可用'))
            self.lama_button.setEnabled(False)
        self.lama_state.setText(text)

    def _lama(self):
        from ..recognition import lama_inpaint as lama
        state = self.lama_status
        if state == 'no-runtime':
            from ..recognition import visual_ocr_runtime as runtime
            self._start('download', lambda stop, progress: runtime.install(lambda text, _f: progress(text), stop.is_set),
                        tr('正在下载画面文字识别组件…'))
        elif state == 'no-model':
            def fetch(stop, progress):
                return lama.download(lambda done, total, host: progress(
                    tr('正在下载 LaMa 模型 {done} / {total} MB（{host}）', done=done//1_048_576, total=total//1_048_576,
                       host=host)), stop.is_set)
            self._start('download', fetch, tr('正在下载 LaMa 模型…'))
        elif state == 'ready' and self.items:
            self.erase_to(None)

    def _after_download(self, _value):
        self._refresh_lama()
        self.status.setText(tr('已下载。'))

    def erase_to(self, target):
        from ..recognition import lama_inpaint as lama
        media = Path(self.project.media.path)
        items = [item for item in self.items if not item.source_path or Path(item.source_path) == media]
        if not items:
            self.status.setText(tr('这些画面文字不在主视频文件里，不能抹除'))
            return
        if target is None:
            suggestion = str(media.with_name(media.stem + '_抹除花字.mp4'))
            target, _ = QFileDialog.getSaveFileName(self, tr('抹除原字后的视频另存为'), suggestion, 'MP4 (*.mp4)')
            if not target:
                return
        self._start('erase', lambda stop, progress: lama.erase_video(
            media, items, target, progress=lambda text, *_: progress(text), cancel=stop.is_set), tr('正在用 LaMa 抹除…'))

    def _after_erase(self, path):
        self.status.setText(tr('已写出 {path}（原视频没有改动）', path=path))

    def done(self, code):
        self._cancel()
        if self.job is not None:
            self.job.retire()
        self.close_trial()
        super().done(code)

    def closeEvent(self, event):
        self._cancel()
        if self.job is not None:
            self.job.retire()
        self.close_trial()
        super().closeEvent(event)


def open_onscreen_text(page, **options):
    if getattr(page, 'project', None) is None:
        return None
    dialog = OnscreenTextDialog(page, **options)
    dialog.show()
    return dialog
