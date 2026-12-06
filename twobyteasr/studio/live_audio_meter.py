"""Stereo project-bus metering, clip-location index and nondestructive master limiting."""
from __future__ import annotations

from array import array
from bisect import bisect_left, bisect_right
from collections import deque
from contextlib import contextmanager
import math
from pathlib import Path
import queue
import subprocess
import tempfile
import threading
import time
from types import SimpleNamespace
import uuid

from PySide6.QtCore import QAbstractListModel, QEvent, QModelIndex, QPoint, QSettings, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QUndoCommand
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QPushButton, QSizePolicy, QVBoxLayout, QWidget

METER_VISIBLE_KEY = 'studio/cue_list_meter_visible'   # UI state (QSettings), not the settings schema

RATE = 48000
BLOCK = RATE // 60
CLIP_DB = -.3
CLIP = 10**(CLIP_DB/20)
CEILING = 10**(-1/20)
K_FILTER = ('biquad=b0=1.53512485958697:b1=-2.69169618940638:b2=1.19839281085285:'
            'a0=1:a1=-1.69065929318241:a2=.73248077421585,'
            'biquad=b0=1:b1=-2:b2=1:a0=1:a1=-1.99004745483398:a2=.99007225036621')


def decibels(peak):
    return 20*math.log10(peak) if peak > 0 else -math.inf


def loudness(power):
    return -.691 + 10*math.log10(power) if power > 0 else -math.inf


class ClipIndex:
    """One indexed event per continuous over-threshold region, including block seams."""
    def __init__(self):
        self.starts = array('q'); self.ends = array('q'); self.peaks = array('f')
        self.frames = 0

    def feed(self, pcm):
        import numpy as np
        if not len(pcm): return
        peak = np.max(np.abs(pcm), axis=1)
        loud = peak >= np.float32(CLIP)
        if loud.any():
            edges = np.flatnonzero(np.diff(loud, prepend=False, append=False)).reshape(-1, 2)
            magnitudes = np.maximum.reduceat(peak, edges[:, 0]) if len(edges) else ()
            for (first, stop), amplitude in zip(edges, magnitudes):
                start, end = self.frames+int(first), self.frames+int(stop)
                if self.ends and self.ends[-1] == start:
                    self.ends[-1] = end; self.peaks[-1] = max(self.peaks[-1], amplitude)
                else:
                    self.starts.append(start); self.ends.append(end); self.peaks.append(amplitude)
        self.frames += len(pcm)


class LoudnessWindow:
    """3-second short term and gated integrated power in 400-ms overlapping blocks."""
    def __init__(self):
        import numpy as np
        self.window = deque(maxlen=30); self.samples = 0; self.energy = 0.
        self.count = np.zeros(16001, dtype='int64'); self.power = np.zeros(16001)
        self.total = 0.; self.blocks = 0; self.short = self.integrated = -math.inf

    def feed(self, weighted):
        import numpy as np
        while len(weighted):
            take = min(RATE//10-self.samples, len(weighted)); part = weighted[:take]; weighted = weighted[take:]
            self.energy += np.einsum('ij,ij->', part, part, dtype=np.float64); self.samples += take
            if self.samples != RATE//10: continue
            self.window.append(float(self.energy)/self.samples); self.energy = 0.; self.samples = 0
            if len(self.window) == 30: self.short = loudness(sum(self.window)/30)
            if len(self.window) < 4: continue
            mean = sum(tuple(self.window)[-4:])/4; level = loudness(mean)
            if level < -70.: continue
            bucket = max(0, min(16000, round((level+70)*100)))
            self.count[bucket] += 1; self.power[bucket] += mean; self.total += mean; self.blocks += 1
            gate = min(16000, max(0, math.ceil((loudness(self.total/self.blocks)-10+70)*100)))
            count = int(self.count[gate:].sum()); self.integrated = loudness(float(self.power[gate:].sum())/count) if count else -math.inf


class Task:
    def __init__(self):
        self.stopped = threading.Event(); self.lock = threading.Lock(); self.child = None

    def check(self):
        if self.stopped.is_set(): raise InterruptedError('已取消')

    def cancel(self):
        self.stopped.set()
        with self.lock:
            if self.child and self.child.poll() is None:
                try:
                    self.child._cancellation_requested = True
                    self.child.kill()
                except OSError: pass

    @contextmanager
    def process(self, argv, *, pipe=True):
        from ..system.processes import popen_hidden_subprocess
        with tempfile.TemporaryFile() as errors:
            with self.lock:
                self.check()
                process = popen_hidden_subprocess(argv, purpose='Studio project audio meter',
                    stdout=subprocess.PIPE if pipe else subprocess.DEVNULL, stderr=errors, stdin=subprocess.DEVNULL)
                self.child = process
            try:
                yield process
                code = process.wait(timeout=10); self.check()
                if code:
                    errors.seek(0, 2); errors.seek(max(0, errors.tell()-700))
                    raise ValueError('音频解码/限幅失败：'+errors.read().decode('utf-8', 'replace').strip())
            finally:
                if process.poll() is None: process.kill(); process.wait(timeout=3)
                if process.stdout: process.stdout.close()
                with self.lock: self.child = None


def freeze_mix(project):
    from ..playback.audio_graph import capture_audio_graph
    from ..timeline.studio_edit_sequence import timeline_duration_ms
    graph = capture_audio_graph(project); duration = timeline_duration_ms(project)/1000.
    if not graph['segments'] or duration <= 0: raise ValueError('工程没有可听音轨')
    offline = {asset.asset_id for asset in project.media_pool if asset.offline}
    if offline and any(clip.enabled and clip.asset_id in offline for track in (*project.video_tracks, *project.audio_tracks)
                       if track.enabled and not track.muted for clip in track.clips):
        raise ValueError('存在失联素材，请重新链接后再测量')
    return duration, graph['segments']


def mix_args(ffmpeg, mix, start=0., *, weighted=False, effect=''):
    from ..exports.audio_export import compile_audio_mix
    duration, layers = mix; span = max(.001, duration-start)
    job = SimpleNamespace(start_seconds=start, duration_seconds=span, video_graph=None)
    inputs, filters, label = compile_audio_mix(ffmpeg, job, layers, input_offset=0, sample_rate=RATE,
                                               channels=2, audio_only=True, audio_verified=True)
    if not label:
        label = '[silence]'; filters = [f'anullsrc=r={RATE}:cl=stereo,atrim=duration={span:.6f}{label}']
    stereo = f'{label}aformat=sample_fmts=flt:sample_rates={RATE}:channel_layouts=stereo'
    if weighted:
        filters += [stereo+'[lr]', '[lr]asplit[raw][filter]', '[filter]'+K_FILTER+'[weighted]',
                    '[raw][weighted]join=inputs=2:channel_layout=quad:map=0.0-FL|0.1-FR|1.0-BL|1.1-BR[meter]']
    else: filters.append(stereo+(','+effect if effect else '')+'[meter]')
    return [str(ffmpeg), '-hide_banner', '-nostdin', '-loglevel', 'error', '-xerror', *inputs,
            '-filter_complex_threads', '1', '-filter_complex', ';'.join(filters), '-map', '[meter]']


def pcm_blocks(command, task, channels, frames):
    import numpy as np
    with task.process([*command, '-c:a', 'pcm_f32le', '-f', 'f32le', 'pipe:1']) as child:
        while True:
            task.check(); data = child.stdout.read(frames*channels*4)
            if not data: break
            if len(data) % (channels*4): raise ValueError('PCM 帧不完整')
            yield np.frombuffer(data, dtype='<f4').reshape(-1, channels)


def scan_mix(ffmpeg, mix, task, progress=None):
    index = ClipIndex(); total = round(mix[0]*RATE); previous = -1
    for pcm in pcm_blocks(mix_args(ffmpeg, mix), task, 2, 16384):
        index.feed(pcm); fraction = min(99, index.frames*100//max(1, total))
        if progress and fraction != previous: progress(fraction); previous = fraction
    if abs(total-index.frames) > 1: raise ValueError('混音长度不符，未发布不完整的爆音清单')
    return index


def render_limited(ffmpeg, mix, folder, task):
    import numpy as np
    folder = Path(folder); folder.mkdir(parents=True, exist_ok=True)
    identifier = uuid.uuid4().hex; candidate = folder/(identifier+'.part.wav'); target = folder/(identifier+'.wav')
    try:
        gain = 1.
        for attempt in range(2):
            effect = ('aresample=192000,alimiter=limit=0.886135:attack=5:release=70:level=0:latency=1,'
                      f'aresample=48000,volume={gain:.12f},apad,atrim=duration={mix[0]:.6f}')
            command = [*mix_args(ffmpeg, mix, effect=effect), '-c:a', 'pcm_f32le', '-rf64', 'auto', '-y', str(candidate)]
            with task.process(command, pipe=False) as child:
                while child.poll() is None:
                    if task.stopped.wait(.05): task.check()
            peak = 0.; counts = 0
            verify = [str(ffmpeg), '-nostdin', '-v', 'error', '-xerror', '-i', str(candidate), '-af', 'aresample=192000']
            for block in pcm_blocks(verify, task, 2, 32768):
                peak = max(peak, float(np.max(np.abs(block)))); counts += len(block)
            if abs(counts-round(mix[0]*192000)) > 8: raise ValueError('限幅成品时长不符，未更改工程')
            if peak <= CEILING:
                task.check(); candidate.replace(target); return target, decibels(peak)
            gain *= CEILING/peak*.998
        raise ValueError('复测超过 -1.0 dBTP，未更改工程')
    finally: candidate.unlink(missing_ok=True)


class ApplyLimitedMaster(QUndoCommand):
    def __init__(self, project, path, duration):
        from ..projects.studio_project import AudioClip, AudioTrack, MediaAsset
        super().__init__('应用 -1.0 dBTP 限幅母带'); self.project = project
        key = uuid.uuid4().hex; duration_ms = round(duration*1000)
        self.asset = MediaAsset('limited-'+key, str(path), '限幅母带 −1 dBTP', key, duration_ms,
                                {'has_video': False}, {'has_audio': True, 'channels': 2, 'sample_rate': RATE})
        clip = AudioClip('clip-'+key, self.asset.asset_id, 0, duration_ms, 0, duration_ms)
        self.lane = AudioTrack('A-'+key[:10], '限幅母带 −1 dBTP', [clip], soloed=True)
        self.solo_flags = [(track.id, track.soloed) for track in (*project.video_tracks,*project.audio_tracks) if track.soloed]
        self.settings = {key: project.studio_state.get(key) for key in ('project_gain_db','audio_solo_track_ids')}

    def apply(self, active):
        from ..projects.studio_runtime_state import DirtyDomain as D, state_for
        project = self.project
        with state_for(project).transaction(project, action_id='limited_master',
                dirty=D.AUDIO_TRACKS | D.MEDIA_POOL | D.ASSET_CATALOG | D.AUDIO_GAIN | D.AUTOSAVE | D.TIMELINE_PIXELS):
            previous = dict(self.solo_flags)
            for track in (*project.video_tracks, *project.audio_tracks):
                if track.id in previous: track.soloed = not active
            if active:
                project.media_pool.append(self.asset); project.audio_tracks.append(self.lane)
                project.studio_state.update(project_gain_db=0., audio_solo_track_ids=[self.lane.id])
            else:
                project.media_pool[:] = [asset for asset in project.media_pool if asset.asset_id != self.asset.asset_id]
                project.audio_tracks[:] = [track for track in project.audio_tracks if track.id != self.lane.id]
                for key, value in self.settings.items():
                    if value is None: project.studio_state.pop(key, None)
                    else: project.studio_state[key] = value

    def redo(self): self.apply(True)
    def undo(self): self.apply(False)

class EventList(QAbstractListModel):
    def __init__(self, parent):
        super().__init__(parent); self.indexed = ClipIndex()

    def replace(self, indexed):
        self.beginResetModel(); self.indexed = indexed; self.endResetModel()

    def rowCount(self, parent=QModelIndex()): return 0 if parent.isValid() else len(self.indexed.starts)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        row = index.row()
        if role == Qt.ItemDataRole.DisplayRole and 0 <= row < len(self.indexed.starts):
            seconds = self.indexed.starts[row]/RATE
            return f'{int(seconds//60):02d}:{seconds%60:06.3f}  {decibels(self.indexed.peaks[row]):+.2f} dBFS'
        return None


class TimelinePeaks(QWidget):
    def __init__(self, timeline, model, seek):
        super().__init__(timeline); self.timeline = timeline; self.model = model; self.seek = seek
        self.setFixedHeight(7); self.setToolTip('红色爆音标记：点击跳转')
        timeline.installEventFilter(self); model.modelReset.connect(self.sync); self.sync()

    def sync(self):
        self.setGeometry(self.timeline.TRACK_HEADER_WIDTH, self.timeline.RULER_HEIGHT-7,
                         max(1, self.timeline.width()-self.timeline.TRACK_HEADER_WIDTH), 7)
        self.setVisible(bool(self.model.rowCount())); self.raise_(); self.update()

    def eventFilter(self, owner, event):
        if event.type() == QEvent.Type.Resize: self.sync()
        elif event.type() == QEvent.Type.Paint and self.isVisible():
            viewport = (owner.visible_start_ms, owner.visible_duration_ms, owner.width())
            if getattr(self, '_viewport', None) != viewport: self._viewport = viewport; self.update()
        return False

    def paintEvent(self, event):
        painter = QPainter(self); painter.setPen(QColor('#ff4959')); starts = self.model.indexed.starts
        start = self.timeline.visible_start_ms; duration = max(1,self.timeline.visible_duration_ms)
        idx = bisect_left(starts, start*RATE/1000); limit = bisect_right(starts,(start+duration)*RATE/1000)
        while idx < limit:
            ms = starts[idx]*1000/RATE; coord = round(self.timeline._time_to_x(ms))-self.x()
            painter.drawLine(coord, 0, coord, 6)
            next_ms = self.timeline._x_to_time(coord+1+self.x()); idx = max(idx+1, bisect_left(starts,next_ms*RATE/1000,idx+1,limit))
        painter.end()

    def mousePressEvent(self, event):
        starts = self.model.indexed.starts; pos = self.timeline._x_to_time(event.position().x()+self.x())*RATE/1000
        if not starts: return
        right = bisect_left(starts, pos); idx = min((max(0,right-1),min(len(starts)-1,right)), key=lambda idx:abs(starts[idx]-pos))
        if abs(self.timeline._time_to_x(starts[idx]*1000/RATE)-event.position().x()-self.x()) <= 6: self.seek(idx)
        else: event.ignore()


class PeakDisplay(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent); self.setMinimumWidth(145); self.setFixedHeight(32)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.clipped = False; self.peaks = (-math.inf, -math.inf); self.hold = list(self.peaks); self.until = [0., 0.]
        self.short = self.integrated = -math.inf; self.setToolTip('序列混音表（非设备音量）・峰值保持 1 秒・点击清除爆音灯')
        self.setAccessibleName('立体声峰值和响度；点击重置爆音灯')

    def sample(self, levels, short, integrated, now=None):
        now = time.monotonic() if now is None else now
        self.peaks = tuple(decibels(float(value)) for value in levels); self.short = short; self.integrated = integrated
        for channel, value in enumerate(self.peaks):
            if levels[channel] >= CLIP-2e-8: self.clipped = True
            if value >= self.hold[channel] or now >= self.until[channel]:
                self.hold[channel] = value; self.until[channel] = now+1.
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton: self.clipped = False; self.update()

    def paintEvent(self, event):
        painter = QPainter(self); font = painter.font(); font.setPixelSize(10); painter.setFont(font)
        width = self.width(); end = max(32, width-116); start = 12
        position = lambda value: start+round((end-start)*max(0.,min(1.,(value+60)/60)))
        for channel, name in enumerate(('L','R')):
            top = 2+channel*11; painter.setPen(QColor('#dce7ee')); painter.drawText(1,top+8,name)
            painter.fillRect(start,top,end-start,7,QColor('#293440'))
            for low, high, hue in ((-60,-12,'#56ce8e'),(-12,-3,'#f5c358'),(-3,0,'#fa5063')):
                left = position(low); right = position(min(self.peaks[channel], high))
                if left < right: painter.fillRect(left,top,right-left,7,QColor(hue))
            if math.isfinite(self.hold[channel]):
                painter.fillRect(min(end-1,position(self.hold[channel])),top,1,7,QColor('#ffffff'))
        painter.setPen(QColor('#9aaebe')); painter.drawText(start,31,'−60'); painter.drawText(end-11,31,'0')
        def level(value): return f'{value:.1f}' if math.isfinite(value) else '—'
        painter.setPen(QColor('#ecf2f8')); painter.drawText(end+5,11,'S '+level(self.short)+' LUFS')
        painter.drawText(end+5,24,'I  '+level(self.integrated)+' LUFS'); painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor('#ff283e' if self.clipped else '#43505d')); painter.drawEllipse(width-12,6,10,10); painter.end()


class VerticalPeakDisplay(PeakDisplay):
    """2026-12-03 (合并版 ③): the same meter as a slim strip beside the cue rows.

    Clip lamp on top, L / R bars with a one-second peak hold, and the
    integrated (else short-term) loudness written upwards underneath.
    Colours come from the active theme.
    """
    WIDTH = 24
    TEXT = 66

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumWidth(0); self.setFixedWidth(self.WIDTH)
        self.setMinimumHeight(self.TEXT+60); self.setMaximumHeight(16777215)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)

    def sample(self, levels, short, integrated, now=None):
        super().sample(levels, short, integrated, now)
        def level(value): return f'{value:.1f}' if math.isfinite(value) else '—'
        self.setToolTip(f'序列混音表（非设备音量）\nS {level(self.short)} LUFS · I {level(self.integrated)} LUFS\n'
                        '峰值保持 1 秒 · 点击清除爆音灯 · 右键更多')

    def paintEvent(self, event):
        from ..design.theme_manager import theme_key
        from ..design.ui_theme import theme_definition
        theme = theme_definition(theme_key())
        painter = QPainter(self); painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        width, height = self.width(), self.height()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme.danger if self.clipped else theme.border_strong))
        painter.drawEllipse(width//2-3, 2, 6, 6)
        top, bottom = 13, max(20, height-self.TEXT)
        span = bottom-top
        position = lambda value: bottom-round(span*max(0., min(1., (value+60)/60)))
        bars = 5; gap = 3; left = (width-2*bars-gap)//2
        for channel in range(2):
            x = left+channel*(bars+gap)
            painter.fillRect(x, top, bars, span, QColor(theme.border))
            for low, high, hue in ((-60, -12, theme.success), (-12, -3, theme.warning), (-3, 0, theme.danger)):
                upper = position(min(self.peaks[channel], high)); lower = position(low)
                if upper < lower: painter.fillRect(x, upper, bars, lower-upper, QColor(hue))
            if math.isfinite(self.hold[channel]):
                painter.fillRect(x, max(top, position(self.hold[channel])), bars, 2, QColor(theme.warning))
        value = self.integrated if math.isfinite(self.integrated) else self.short
        text = (f'{value:.1f}' if math.isfinite(value) else '—') + ' LUFS'
        font = painter.font(); font.setPixelSize(10); painter.setFont(font); painter.setPen(QColor(theme.text_muted))
        painter.save(); painter.translate(width/2+4, height-2); painter.rotate(-90)
        painter.drawText(0, 0, text); painter.restore(); painter.end()


def stream_meter(ffmpeg, mix, start, task, frames):
    import numpy as np
    window = LoudnessWindow(); offset = 0
    for block in pcm_blocks(mix_args(ffmpeg,mix,start,weighted=True), task, 4, BLOCK):
        window.feed(block[:,2:]); powers = np.abs(block[:,:2]).max(axis=0)
        record = (round(start*1000+offset*1000/RATE), powers, window.short, window.integrated)
        while not task.stopped.is_set():
            try: frames.put(record,timeout=.04); break
            except queue.Full: continue
        task.check(); offset += len(block)


class LiveAudioPanel(QWidget):
    completed = Signal(object, str, object, object)
    progress = Signal(object, int)

    def __init__(self, page, compact=False):
        super().__init__(); self.page = page; self.project = None; self.active_job = self.live = None
        self.frames = None; self.pending = None; self.markers = None; self.playing = False; self.revision = None
        self.retry_at = 0.
        self.failures = 0
        self.restart_timer = QTimer(self)
        self.restart_timer.setSingleShot(True)
        self.restart_timer.timeout.connect(self._launch_live)
        self.timeline_revision = None; self.detacher = None; self.mix_version = 0
        self.compact = bool(compact); self.metering = True; self.toggle = None; self.follow = None
        self.setObjectName('liveAudioPanel'); layout = QVBoxLayout(self); layout.setContentsMargins(2,0,2,0); layout.setSpacing(0)
        self.display = (VerticalPeakDisplay if compact else PeakDisplay)(self); layout.addWidget(self.display)
        actions = QHBoxLayout(); actions.setContentsMargins(0,0,0,0); actions.setSpacing(2)
        if compact:
            # The strip's commands live in its right-click menu; these hidden
            # controls keep the job state (「取消 42%」, event list) in one place.
            layout.setContentsMargins(0,0,0,0); self.setFixedWidth(VerticalPeakDisplay.WIDTH)
            self.controls = QWidget(self); self.controls.hide(); self.controls.setLayout(actions)
            self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            self.customContextMenuRequested.connect(lambda pos: self.show_menu(self.mapToGlobal(pos)))
        else: layout.addLayout(actions)
        self.scan = QPushButton('扫描全片爆音'); self.repair = QPushButton('−1 dBTP 限幅'); self.events = QComboBox()
        for button in (self.scan,self.repair): actions.addWidget(button); button.setEnabled(False)
        self.repair.setToolTip('生成限幅母带并独奏；原轨保留，Ctrl+Z 撤销。后续改混音需重新生成。')
        self.model = EventList(self); self.events.setModel(self.model); self.events.setMinimumWidth(45)
        self.events.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed); actions.addWidget(self.events,1)
        self.events.setPlaceholderText('爆音位置'); self.events.activated.connect(self.jump)
        self.scan.clicked.connect(lambda: self.start_job('scan')); self.repair.clicked.connect(lambda: self.start_job('repair'))
        self.completed.connect(self.result); self.progress.connect(self._progress)
        self.timer = QTimer(self); self.timer.setTimerType(Qt.TimerType.PreciseTimer); self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.tick); page.video.playback_state_changed.connect(self.transport)

    def bind(self, project):
        if project is self.project: return
        self.shutdown(); self.failures = 0; self.retry_at = 0.; self.project = project; self.mix_version = 0; self.display.clipped = False
        self.model.replace(ClipIndex()); self.events.setPlaceholderText('爆音位置'); self.buttons()
        if self.markers is None and hasattr(self.page,'timeline'):
            self.markers = TimelinePeaks(self.page.timeline,self.model,self.jump)
        if project:
            from ..projects.studio_runtime_state import state_for
            runtime = state_for(project)
            runtime.subscribe(self._changed)
            self.detacher = lambda: runtime.unsubscribe(self._changed)

    def _changed(self, *args):
        from ..projects.studio_runtime_state import DirtyDomain as D
        delta = args[-1]
        if delta.dirty & (D.AUDIO_TRACKS | D.VIDEO_TRACKS | D.AUDIO_GAIN | D.MEDIA_TIMING | D.SEQUENCE_STRUCTURE | D.MEDIA_POOL):
            self.mix_version += 1
            self.failures = 0; self.retry_at = 0.
            if self.model.rowCount(): self.model.replace(ClipIndex()); self.events.setPlaceholderText('混音已更改，请重扫')
            if self.playing: self._restart()

    def buttons(self):
        self.scan.setEnabled(bool(self.project)); self.repair.setEnabled(bool(self.project and not self.active_job))
        self.scan.setText('取消' if self.active_job else '扫描全片爆音')

    def _progress(self, job, percent):
        if job is self.active_job: self.scan.setText(f'取消 {percent}%')

    def jump(self, row):
        if 0 <= row < self.model.rowCount(): self.page._seek(self.model.indexed.starts[row]/RATE, accurate=True)

    def start_job(self, kind):
        if self.active_job: self.active_job.cancel(); return
        if not self.project: return
        try: mix = freeze_mix(self.project)
        except (OSError, ValueError) as error: self.notice(str(error)); return
        from ..projects.studio_project import studio_data_root
        from ..playback.audio_engine import studio_ffmpeg_path
        job = self.active_job = Task(); job.version = self.mix_version; self.buttons()
        folder = studio_data_root()/'generated-media'/'masters'; ffmpeg = studio_ffmpeg_path()
        def work():
            result = None; failure = None
            try:
                if kind == 'scan': result = scan_mix(ffmpeg,mix,job,lambda percent:self.progress.emit(job,percent))
                else: result = (*render_limited(ffmpeg,mix,folder,job), mix[0])
            except (ValueError, OSError, InterruptedError, subprocess.SubprocessError) as error: failure = str(error)
            try: self.completed.emit(job, kind, result, failure)
            except RuntimeError:
                if kind == 'repair' and result: result[0].unlink(missing_ok=True)
        threading.Thread(target=work,name='studio-peak-'+kind,daemon=True).start()

    def notice(self, message):
        self.events.setToolTip(message); self.events.setPlaceholderText(message); self.events.setCurrentIndex(-1)
        if self.compact: self.setToolTip(message)
        status = getattr(self.page,'status_label',None)
        if status is not None: status.setText(message)

    def result(self, job, kind, result, error):
        if kind == 'live':
            if job is self.live and error:
                self._stop_live()
                self.failures += 1
                self.retry_at = time.monotonic() + min(60, 2**min(self.failures,6))
                self.notice(error[-400:])
                from ..diagnostics.event_log import emit
                emit('audio.meter_failed', module='studio', result='failed', attempts=self.failures,
                     reason=next((tag for word,tag in (('matches no streams','missing_stream'),('No such file','missing_file'),
                            ('Invalid argument','invalid_argument'),('Invalid data','invalid_input')) if word in error),'decode_failed'))

            return
        if job is not self.active_job or job.stopped.is_set() or job.version != self.mix_version:
            if kind == 'repair' and result: result[0].unlink(missing_ok=True)
            if job is self.active_job:
                self.active_job = None; self.buttons(); self.notice('已取消或混音已改变，未应用')
            return
        self.active_job = None; self.buttons()
        if error: self.notice(error); return
        if kind == 'scan':
            self.model.replace(result); self.notice(f'{self.model.rowCount()} 处爆音 · 点击跳转')
        else:
            path, peak, duration = result
            self.page.undo_stack.push(ApplyLimitedMaster(self.project,path,duration)); self.notice(f'限幅母带 {peak:.2f} dBTP · 可撤销')

    def _stop_live(self):
        self.restart_timer.stop()
        if self.live: self.live.cancel()
        self.live = self.pending = self.frames = None; self.timer.stop()

    def _restart(self):
        self._stop_live()
        if self.playing and self.metering and self.failures < 4 and time.monotonic() >= self.retry_at:
            self.restart_timer.start(150)

    def _launch_live(self):
        if not self.playing: return
        if not self.metering or not self.project or not hasattr(self.page,'timeline'): return
        try: mix = freeze_mix(self.project)
        except (ValueError,OSError): return
        from ..playback.audio_engine import studio_ffmpeg_path
        ffmpeg = studio_ffmpeg_path(); job = self.live = Task(); frames = self.frames = queue.Queue(20)
        self.last_pos = self.page.timeline.playhead_ms; start = self.last_pos/1000
        self.anchor_time = time.perf_counter()
        self.clock_moving = False
        if start >= mix[0]:
            self.live = self.frames = None
            return
        def work():
            try: stream_meter(ffmpeg,mix,start,job,frames)
            except (ValueError,OSError,subprocess.SubprocessError) as error:
                if not job.stopped.is_set():
                    try: self.completed.emit(job,'live',None,str(error))
                    except RuntimeError: pass
        threading.Thread(target=work,name='studio-peak-live',daemon=True).start()
        self.deadline = time.perf_counter(); self.timer.start(1)

    def transport(self, paused):
        if not paused and self.playing and (self.live or self.restart_timer.isActive()): return
        self.playing = not paused
        if not paused: self._restart()
        else:
            self._stop_live(); self.display.sample((0.,0.),self.display.short,self.display.integrated)

    def tick(self):
        if self.live is None: return
        pos = self.page.timeline.playhead_ms
        if pos < self.last_pos-70 or pos > self.last_pos+350:
            self._restart(); return
        clock_now = time.perf_counter()
        if pos != self.last_pos:
            self.anchor_time = clock_now; self.clock_moving = pos > self.last_pos; self.last_pos = pos
        rate = max(0., float(getattr(self.page, '_shuttle_speed', 1.) or 1.))
        cutoff = pos + (min(75., (clock_now-self.anchor_time)*1000)*rate if self.clock_moving else 0.)
        peaks = [0.,0.]; latest = None
        while self.frames is not None:
            if self.pending is None:
                try: self.pending = self.frames.get_nowait()
                except queue.Empty: break
            stamp, levels, short, integrated = self.pending
            if stamp > cutoff+8: break
            peaks = [max(before,now) for before,now in zip(peaks,levels)]; latest = (short,integrated); self.pending = None
        if latest is not None:
            self.failures = 0; self.retry_at = 0.
            self.display.sample(peaks,*latest)
        now = time.perf_counter()
        self.deadline += 1/60
        if self.deadline <= now:
            self.deadline += (math.floor((now-self.deadline)*60)+1)/60
        self.timer.start(max(1, round(1000*(self.deadline-now))))

    # -- 2026-12-03: the strip beside the subtitle list ---------------------

    def build_menu(self):
        from ..design.studio_theme import create_studio_menu
        from ..design.themed_icons import themed_icon
        from ..i18n import tr
        menu = create_studio_menu(self)
        menu.addAction(themed_icon('fa5s.eye-slash', 'primary'), tr('隐藏响度表'), lambda: self.set_meter_visible(False))
        menu.addSeparator()
        scan = menu.addAction(themed_icon('fa5s.search', 'primary'), self.scan.text(), lambda: self.start_job('scan'))
        scan.setEnabled(self.scan.isEnabled())
        repair = menu.addAction(themed_icon('fa5s.sliders-h', 'primary'), self.repair.text(), lambda: self.start_job('repair'))
        repair.setEnabled(self.repair.isEnabled()); repair.setToolTip(self.repair.toolTip())
        from .studio_media_pool_ui import StudioMediaPoolPanel
        events = StudioMediaPoolPanel._submenu(menu, themed_icon('fa5s.map-pin', 'primary'), tr('爆音位置'))
        count = self.model.rowCount(); shown = min(count, 60)
        for row in range(shown):
            events.addAction(self.model.data(self.model.index(row)), lambda row=row: self.jump(row))
        if count > shown:
            events.addSeparator()
            events.addAction(tr('共 {value0} 处，其余看时间线红色标记', value0=count)).setEnabled(False)
        if not count:
            events.addAction(self.events.placeholderText() or tr('还没有扫描')).setEnabled(False)
        return menu

    def show_menu(self, global_pos):
        menu = self.build_menu(); menu.exec(global_pos); menu.deleteLater()

    def set_meter_visible(self, visible, remember=True):
        """Hidden takes no room and stops live metering; the choice is remembered."""
        visible = bool(visible)
        if visible and not self.metering: self.failures=0; self.retry_at=0.
        self.metering = visible
        if remember: QSettings('2ByteASR', '2ByteASR').setValue(METER_VISIBLE_KEY, visible)
        if self.toggle is not None:
            self.toggle.blockSignals(True); self.toggle.setChecked(visible); self.toggle.blockSignals(False)
        self._sync_visible()
        if not visible: self._stop_live()
        elif self.playing: self._restart()

    def _sync_visible(self):
        follow = self.follow
        self.setVisible(self.metering and (follow is None or not follow.isHidden()))

    def eventFilter(self, watched, event):
        if watched is self.follow and event.type() in (QEvent.Type.Show, QEvent.Type.Hide): self._sync_visible()
        return False

    def shutdown(self):
        if self.detacher: self.detacher(); self.detacher = None
        self.playing = False; self._stop_live()
        if self.active_job: self.active_job.cancel(); self.active_job = None
        self.project = None; self.display.sample((0.,0.),-math.inf,-math.inf)


def install_cue_list_meter(page, fallback=None):
    """Put the project-bus meter beside the subtitle list rows (2026-12-03).

    The strip sits right of ``page.cue_table`` in ``page.cue_table_row``; a
    toggle joins the cue search row. Hidden, it takes no width. Pages built
    without that slot keep the old horizontal bar at ``fallback``.
    """
    row = getattr(page, 'cue_table_row', None)
    if row is None:
        panel = page.live_audio_meter = LiveAudioPanel(page)
        if fallback is not None:
            layout, index = fallback; layout.insertWidget(index, panel)
        return panel
    from PySide6.QtWidgets import QToolButton
    from PySide6.QtCore import QSize
    from ..design.themed_icons import install_themed_icon
    from ..i18n import bind_text
    panel = page.live_audio_meter = LiveAudioPanel(page, compact=True)
    row.addWidget(panel)
    panel.follow = getattr(page, 'cue_table', None)
    if panel.follow is not None: panel.follow.installEventFilter(panel)
    button = page.cue_meter_button = QToolButton()
    button.setObjectName('cueMeterButton'); button.setCheckable(True)
    install_themed_icon(button, 'fa5s.chart-bar'); button.setIconSize(QSize(14, 14))
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    bind_text(button, '响度表：显示或隐藏字幕列表右侧的响度竖条（右键竖条可扫描爆音、限幅）', property='toolTip')
    button.toggled.connect(panel.set_meter_visible)
    panel.toggle = button
    search = getattr(page, 'cue_search_row', None)
    if search is not None:
        anchor = getattr(page, 'cue_filter_button', None)
        index = search.indexOf(anchor) if anchor is not None else -1
        search.insertWidget(index+1 if index >= 0 else search.count(), button)
    value = QSettings('2ByteASR', '2ByteASR').value(METER_VISIBLE_KEY, True)
    panel.set_meter_visible(str(value).lower() not in ('false', '0', ''), remember=False)
    return panel
