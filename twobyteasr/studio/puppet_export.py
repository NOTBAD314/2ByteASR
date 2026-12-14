"""「导出木偶…」: a puppet clip by itself as a transparent video, a PNG sequence or a Spine project (2026-12-12).

``add_menu`` puts the entry on a puppet clip's menu, ``start`` asks what and where, and a thread of its own does the
rest (``write``), with a progress window that can cancel. Only the puppet goes out, over its whole stage: its pose, keys
and sway as the clip shows them, without the clip's place, effects and transitions. Frames come from an engine of the
export's own, one for each frame of the project's rate over the clip's whole length, with straight alpha.

Everything is written beside its place under another name and gets its name when it is whole; cancelled, failed or with
the page closed, what there is of it is deleted. A video never replaces a file the user did not agree to (the save
dialog asks), a sequence and a Spine project get a folder of their own. Nothing of the project is changed.
"""
from __future__ import annotations

import copy
import logging
import math
import os
import shutil
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtWidgets import QButtonGroup, QComboBox, QDialog, QFileDialog, QHBoxLayout, QLabel, QPushButton, QRadioButton, QVBoxLayout, QWidget

from ..i18n import tr
from ..playback.puppet_layer import KEY
from . import puppet_entry

RUNNING = '_puppet_exporting'           # on the page, while one is going on
HEIGHTS = 2160, 1440, 1080, 720
MAX_SIDE, MAX_PIXELS = 8192, 7680 * 4320     # of a frame the engine draws
_LOOK_MS = 50
_log = logging.getLogger(__name__)
_TO_YUV = 'scale=out_color_matrix=bt709:out_range=tv,setparams=range=tv:colorspace=bt709:color_primaries=bt709:color_trc=bt709,format='
CODECS = {
    'mov': ['-vf', _TO_YUV + 'yuva444p10le', '-c:v', 'prores_ks', '-profile:v', '4444', '-alpha_bits', '16', '-vendor', 'apl0'],
    # libvpx cannot look ahead with alpha (auto-alt-ref); alpha_mode says to players that there is some.
    'webm': ['-vf', _TO_YUV + 'yuva420p', '-c:v', 'libvpx-vp9', '-auto-alt-ref', '0', '-crf', '18', '-b:v', '0', '-row-mt', '1',
             '-deadline', 'good', '-cpu-used', '4', '-metadata:s:v:0', 'alpha_mode=1']}


class Stopped(Exception):
    """The user, or the closing of the page, ended it."""


class Failed(Exception):
    """A translated sentence the user has to read."""


@dataclass(frozen=True)
class Job:
    """What is to be written, all of it copied from the project."""
    kind: str                           # 'mov', 'webm', 'png' or 'spine'
    target: Path                        # the video file, or the new folder
    name: str
    record: dict                        # the clip's puppet record
    source_in: float                    # ms
    length: float                       # of the clip on the timeline, ms
    rate: float                         # source ms that pass in one of the timeline's
    fps: Fraction
    size: tuple[int, int] | None        # width, height; None: the puppet's own

    @property
    def count(self) -> int:
        return max(1, round(Fraction(self.length) * self.fps / 1000))


def add_menu(page, menu, clip) -> None:
    clip_id = clip.id
    menu.addAction(tr('导出木偶…'), lambda: start(page, clip_id))


def start(page, clip_id) -> None:
    """What 「导出木偶…」 does."""
    if getattr(page, RUNNING, False):
        page._show_studio_hint(tr('上一次导出木偶还没结束'))
        return
    found = puppet_entry.located(page.project, clip_id)
    if found is None or KEY not in found[1].effects or not puppet_entry._core_ready(page):
        return
    _track, clip, asset = found
    from ..puppet import clip_binding, store
    from .puppet_session import LOST
    record = clip_binding.binding(clip.effects)
    try:
        document = store.get_document(record['doc'])
    except (TypeError, store.PuppetStoreError):
        puppet_entry.notice(page, tr('不能导出木偶'), tr(LOST, folder=store.PROJECT_FOLDER))
        return
    from ..playback.playback_plan import project_fps
    fps = Fraction(project_fps(page.project) or 30).limit_denominator(1001)
    length = clip.timeline_out_ms - clip.timeline_in_ms
    dialog = ExportDialog(page, document['stage'], length, fps)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return
    kind, size = dialog.chosen()
    name = file_name(puppet_entry.picture_name(asset))
    target = ask_target(page, kind, name)
    if target is not None:
        _Exporting(page, Job(kind, target, name, copy.deepcopy(record), float(clip.source_in_ms), float(length),
                             float(clip.playback_rate or 1.), fps, size))


def file_name(name: str) -> str:
    return ''.join('_' if letter in '<>:"/\\|?*' or ord(letter) < 32 else letter for letter in name).strip(' .')[:80] or str(tr('木偶'))


def ask_target(page, kind, name) -> Path | None:
    if kind in CODECS:
        path, _filter = QFileDialog.getSaveFileName(page, tr('导出木偶'), f'{name}.{kind}', f'{kind.upper()} (*.{kind})')
        if not path:
            return None
        path = Path(path)
        return path if path.suffix.lower() == f'.{kind}' else path.with_name(f'{path.name}.{kind}')
    folder = QFileDialog.getExistingDirectory(page, tr('选一个文件夹，木偶会放进里面的新文件夹'))
    return free_folder(Path(folder), name) if folder else None


def free_folder(folder: Path, name: str) -> Path:
    """A folder in ``folder`` that is not there yet."""
    number = 1
    while (found := folder / (name if number == 1 else f'{name} {number}')).exists():
        number += 1
    return found


def frame_size(stage, height: int | None, even: bool) -> tuple[int, int]:
    """Width and height of the frames: the stage's own, or of this height, within what the engine draws."""
    share = 1. if height is None else height / stage['height']
    wide, high = stage['width'] * share, stage['height'] * share
    share = min(1., MAX_SIDE / max(wide, high), math.sqrt(MAX_PIXELS / (wide * high)))
    step = 2 if even else 1
    return tuple(max(step, step * math.floor(side * share / step + .5)) for side in (wide, high))


# ---------------------------------------------------------------- what is asked

class ExportDialog(QDialog):
    def __init__(self, page, stage, length, fps):
        super().__init__(page)
        from ..app.rounded_dialog import RoundedDialogShell
        from ..design.presentation import button_role
        from ..design.studio_theme import apply_secondary_surface_theme
        from ..design.theme_manager import theme_key
        from ..design.typography import TITLE_FONT_STACK, UI_FONT_STACK
        from ..design.ui_theme import theme_definition
        self.setObjectName('puppetExportDialog')
        self.stage = stage
        body = QWidget()
        column = QVBoxLayout(body)
        column.setContentsMargins(0, 6, 6, 0)
        column.setSpacing(6)
        self.kinds = QButtonGroup(self)
        self.buttons = {}
        for kind, title, about in (
                ('mov', tr('透明视频 MOV'), tr('ProRes 4444，常用的剪辑软件都能用，文件比较大')),
                ('webm', tr('透明视频 WebM'), tr('VP9，文件小，适合网页和直播软件')),
                ('png', tr('PNG 序列'), tr('每一帧一张透明图片，放在一个新文件夹里')),
                ('spine', tr('Spine 工程'), tr('Spine 4.1 的骨骼、网格、图集和动画，放在一个新文件夹里'))):
            button = self.buttons[kind] = QRadioButton(title)
            button.setObjectName(f'puppetExport_{kind}')
            self.kinds.addButton(button)
            column.addWidget(button)
            words = QLabel(about)
            words.setObjectName('puppetExportAbout')
            words.setWordWrap(True)
            words.setContentsMargins(26, 0, 0, 6)
            column.addWidget(words)
        row = QHBoxLayout()
        self.size_label = QLabel(tr('画面大小'))
        row.addWidget(self.size_label)
        self.sizes = QComboBox()
        self.sizes.setObjectName('puppetExportSize')
        own = frame_size(stage, None, False)
        self.sizes.addItem(tr('木偶原来的大小（{width} × {height}）', width=own[0], height=own[1]), None)
        for height in HEIGHTS:
            if height < own[1]:
                self.sizes.addItem('{} × {}'.format(*frame_size(stage, height, True)), height)
        row.addWidget(self.sizes, 1)
        column.addLayout(row)
        self.words = QLabel()
        self.words.setObjectName('puppetExportNotice')
        self.words.setWordWrap(True)
        column.addWidget(self.words)
        column.addStretch(1)
        self.about_frames = tr('整个片段 {seconds} 秒，每秒 {fps} 帧。只有木偶本身，不带片段上的特效。', seconds=f'{length / 1000:.1f}', fps=f'{float(fps):g}')
        foot = QHBoxLayout()
        foot.addStretch(1)
        cancel = QPushButton(tr('取消'))
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        self.go = button_role(QPushButton(tr('选位置并导出')), 'primary')
        self.go.setObjectName('puppetExportGo')
        self.go.setDefault(True)
        self.go.clicked.connect(self.accept)
        foot.addWidget(cancel)
        foot.addWidget(self.go)
        column.addLayout(foot)
        self.shell = RoundedDialogShell(self, body, title=str(tr('导出木偶')), size=(500, 440), margins=(22, 14, 16, 16))
        apply_secondary_surface_theme(self)
        theme = theme_definition(theme_key())
        body.setObjectName('puppetExportBody')
        body.setStyleSheet(f'''
            QWidget#puppetExportBody QLabel {{ color: {theme.text}; font-family: {UI_FONT_STACK}; font-size: 13px; }}
            QWidget#puppetExportBody QLabel#puppetExportAbout {{ color: {theme.text_muted}; }}
            QWidget#puppetExportBody QRadioButton {{ font-family: {TITLE_FONT_STACK}; font-size: 14px; font-weight: 800; }}
            QWidget#puppetExportBody QComboBox {{ font-family: {UI_FONT_STACK}; font-size: 13px; }}''')
        self.kinds.buttonToggled.connect(lambda *_: self._say())
        self.buttons['mov'].setChecked(True)

    def _say(self):
        spine = self.buttons['spine'].isChecked()
        self.sizes.setEnabled(not spine)
        self.size_label.setEnabled(not spine)
        self.words.setText(tr('在别的程序里用 Spine 官方的运行库播放这些文件，需要你自己有 Spine 许可证。') if spine else self.about_frames)

    def chosen(self) -> tuple[str, tuple[int, int] | None]:
        kind = next(kind for kind, button in self.buttons.items() if button.isChecked())
        return kind, None if kind == 'spine' else frame_size(self.stage, self.sizes.currentData(), kind in CODECS)


# ---------------------------------------------------------------- written

def write(job: Job, stopped=lambda: False, progress=lambda share: None) -> list[str]:
    """Write it, and say what is not quite the same in it. ``Stopped``; ``Failed`` with what the user has to read.
    Minutes for a long clip: for a thread."""
    from ..puppet import engine_process, picture, rig, store
    from ..puppet.engine_renderer import EngineRenderer
    part = job.target.with_name(f'.{job.target.stem}.{uuid.uuid4().hex[:8]}.partial{job.target.suffix if job.kind in CODECS else ""}')
    renderer = EngineRenderer('export')
    try:
        document = rig.drawn_document(store.get_document(job.record['doc']))
        renderer.warm()
        job.target.parent.mkdir(parents=True, exist_ok=True)
        if job.kind == 'spine':
            notes = _spine(job, document, renderer, part, stopped, progress)
        else:
            notes = []
            (_sequence if job.kind == 'png' else _video)(job, _frames(job, document, renderer, stopped, progress), part)
        if stopped():
            raise Stopped
        os.replace(part, job.target)
        return notes
    except (engine_process.EngineUnavailable, picture.Unavailable) as exc:
        from .puppet_bake import TROUBLE, WHY
        code = picture._failure(exc).code
        _log.warning('a puppet cannot be exported (%s): %r', code, exc)
        raise Failed(tr(WHY.get(code, TROUBLE), folder=store.PROJECT_FOLDER)) from exc
    except store.PuppetStoreError as exc:
        from .puppet_session import LOST
        raise Failed(tr(LOST, folder=store.PROJECT_FOLDER)) from exc
    except OSError as exc:
        _log.warning('a puppet cannot be written: %s', exc)
        raise Failed(tr('读写文件失败，请检查磁盘空间和文件权限')) from exc
    finally:
        renderer.close()
        if part.is_dir():
            shutil.rmtree(part, ignore_errors=True)
        else:
            part.unlink(missing_ok=True)


def _spine(job, document, renderer, part, stopped, progress) -> list[str]:
    from ..puppet import layers, spine_export
    span = job.source_in, job.source_in + job.length * job.rate
    try:
        return spine_export.export(document, layers.stored_textures(document), part, job.name, record=job.record, span=span, rate=job.rate,
                                   engine=renderer, cancelled=stopped, progress=progress).notes
    except spine_export.Cancelled:
        raise Stopped from None


def _frames(job, document, renderer, stopped, progress):
    """The frames, (height, width, 4) uint8 BGRA with straight alpha."""
    from ..puppet import clip_binding, picture
    own = clip_binding.frame_rate(job.record)
    width, height = job.size or frame_size(document['stage'], None, job.kind in CODECS)
    sheet, last, drawn = picture.size_only(height, width), None, None
    for n in range(job.count):
        if stopped():
            raise Stopped
        index = picture.frame_index(job.source_in + float(n * 1000 / job.fps) * job.rate, own)
        if index != last:
            last = index
            drawn = renderer.render(picture.PuppetFrame(job.record, index, own, index * 1000 / own, sheet, 'export'))
            if drawn is None:
                raise Failed(tr('有一帧画不出来，没有导出。请先在画面里看看这个片段的木偶是不是正常'))
        yield drawn
        progress((n + 1) / job.count)


def _sequence(job, frames, part) -> None:
    import cv2
    part.mkdir(parents=True)
    digits = max(4, len(str(job.count)))
    for n, frame in enumerate(frames, 1):
        (part / f'{job.name}_{n:0{digits}}.png').write_bytes(cv2.imencode('.png', frame, [cv2.IMWRITE_PNG_COMPRESSION, 3])[1].tobytes())


def _video(job, frames, part) -> None:
    import subprocess
    from ..playback.audio_engine import studio_ffmpeg_path
    from ..system.processes import popen_hidden_subprocess, stop_process_tree
    process = None
    with tempfile.TemporaryFile() as said:
        try:
            for frame in frames:
                if process is None:
                    height, width = frame.shape[:2]
                    process = popen_hidden_subprocess(
                        [str(studio_ffmpeg_path()), '-hide_banner', '-loglevel', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'bgra', '-s',
                         f'{width}x{height}', '-r', f'{job.fps.numerator}/{job.fps.denominator}', '-i', '-', '-an', *CODECS[job.kind], str(part)],
                        purpose='puppet export', stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=said)
                try:
                    process.stdin.write(memoryview(_edges_kept(frame)).cast('B'))
                except OSError:                     # it has ended: what it said is below
                    break
            try:
                process.stdin.close()
            except OSError:
                pass
            if process.wait(timeout=600):
                said.seek(0)
                _log.warning('ffmpeg could not write a puppet: %s', said.read()[-2000:].decode('utf-8', 'replace'))
                raise Failed(tr('视频没有写成，请检查磁盘空间，或换一种格式再试'))
        except subprocess.TimeoutExpired:
            raise Failed(tr('视频没有写成，请检查磁盘空间，或换一种格式再试')) from None
        finally:
            if process is not None and process.poll() is None:
                stop_process_tree(process)
                process.wait(timeout=10)


def _edges_kept(frame):
    """The frame with the colours beside clear pixels carried into them: a codec smears colours over a few pixels, and
    black from under the clear ones would darken the puppet's edge."""
    import cv2
    import numpy as np
    alpha = frame[:, :, 3]
    if alpha.all():
        return np.ascontiguousarray(frame)
    share = alpha.astype(np.float32) / 255
    near = cv2.blur(share, (17, 17))
    colours = cv2.blur(frame[:, :, :3].astype(np.float32) * share[:, :, None], (17, 17))
    out = frame.copy()
    where = (alpha == 0) & (near > 1e-4)
    out[where, :3] = np.minimum(colours[where] / near[where, None] + .5, 255).astype(np.uint8)
    return out


# ---------------------------------------------------------------- from the page

def _work(job, stopped, outcome) -> None:
    """The thread. ``outcome`` gets 'share' as it goes, then 'done' (notes) or 'failed' (a sentence)."""
    try:
        outcome['done'] = write(job, stopped.is_set, lambda share: outcome.update(share=share))
    except Stopped:
        pass
    except Failed as exc:
        outcome['failed'] = str(exc)
    except Exception:
        _log.exception('exporting a puppet failed')
        outcome['failed'] = tr('出了意外的问题，详细情况已写进程序日志')


class _Exporting(QObject):
    """One export: the thread, the progress window, and what is said at the end."""

    def __init__(self, page, job):
        super().__init__(page)
        from ..app.busy_dialog import BusyDialog
        self.page, self.job = page, job
        setattr(page, RUNNING, True)
        # The thread holds neither the page nor this object: either may be gone before it ends.
        self.stopped, self.outcome = threading.Event(), {'share': 0.}
        stopped = self.stopped
        page.destroyed.connect(lambda *_: stopped.set())
        self.progress = BusyDialog(tr('正在导出木偶'), tr('取消'), 0, 1000, page)
        self.progress.setWindowModality(Qt.WindowModality.NonModal)
        self.progress.setAutoClose(False)
        self.progress.setAutoReset(False)
        self.progress.setMinimumDuration(300)
        self.progress.canceled.connect(self.stopped.set)
        self.timer = QTimer(self)
        self.timer.setInterval(_LOOK_MS)
        self.timer.timeout.connect(self._look)
        self.worker = threading.Thread(target=_work, name='puppet-export', daemon=True, args=(job, stopped, self.outcome))
        self.began = time.monotonic()
        self.worker.start()
        self.timer.start()

    def _look(self):
        if getattr(self.page, '_close_requested', False):
            self.stopped.set()
        if self.worker.is_alive():
            self.progress.setValue(min(999, int(1000 * self.outcome['share'])))
            return
        page, outcome = self.page, self.outcome
        self.timer.stop()
        self.progress.close()                       # gone before any notice
        self.progress.deleteLater()
        self.deleteLater()
        setattr(page, RUNNING, False)
        if getattr(page, '_close_requested', False):
            return
        if 'failed' in outcome:
            puppet_entry.notice(page, tr('木偶没有导出'), outcome['failed'])
        elif 'done' in outcome:
            detail = '\n'.join([str(tr('已存到 {path}', path=str(self.job.target))), *map(str, outcome['done'])])
            puppet_entry.notice(page, tr('木偶已导出'), detail)
        else:
            page._show_studio_hint(tr('已取消导出'))
