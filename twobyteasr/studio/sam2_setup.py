"""Offer and run the SAM 2.1 download from the object mask panel.

2026-12-04 (user): the model is not sent with the app or its updates; when the user reaches
for object selection the panel says it can be downloaded, and downloads it only on their word.
"""
from __future__ import annotations

from pathlib import Path
import threading

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QToolButton

from ..i18n import tr
from ..media import sam2_engine

OFFER = '想选得更准，可以下载 SAM 2.1（约 309 MB，只下载一次）：点一下或框一下就能选中整个物体，追踪也更稳。不下载也能继续用现在的方式。'


class OfferRow(QFrame):
    """Shown under the panel's status line after the first selection made without the model."""

    def __init__(self, page, parent=None):
        super().__init__(parent)
        self.page = page
        self.setObjectName('maskEngineOffer')
        line = QHBoxLayout(self)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        line.setContentsMargins(10, 8, 8, 8)
        line.setSpacing(8)
        self.words = QLabel(tr(OFFER), self)
        self.words.setObjectName('maskEngineOfferText')
        self.words.setWordWrap(True)
        line.addWidget(self.words, 1)
        self.get = QToolButton(self)
        self.get.setText(tr('下载'))
        self.get.setObjectName('maskEngineDownload')
        self.get.setProperty('maskPrimary', True)
        self.get.clicked.connect(lambda: download(self.page, self.settle))
        line.addWidget(self.get, 0, Qt.AlignmentFlag.AlignTop)
        self.hide()

    def offer(self, status=None):
        self.setVisible((status or sam2_engine.status()) == 'no-model')
        self.get.setEnabled(not getattr(self.page, '_sam2_setup_active', False))

    def settle(self):
        self.offer()
        controller = getattr(self.page.video, 'object_masks', None)
        if controller and controller.opened:
            controller._model_checked = (0., False)
            controller.reflect()
            controller.warm_engine()


def download(page, done=lambda: None, *, light=False):
    from ..media.vocal_enhancement import _run
    from ..runtime_paths import get_runtime_paths

    if getattr(page, '_sam2_setup_active', False):
        return
    paths = get_runtime_paths()
    python = sam2_engine.runtime_python()
    script = Path(paths.install_root) / 'scripts' / 'prepare_sam2_model.py'
    if not python or not script.is_file():
        page._show_studio_hint(tr('请先准备本机识别运行环境'))
        return
    page._sam2_setup_active = True
    cancel, finished, failures = threading.Event(), threading.Event(), []
    target = sam2_engine.efficient_model_path() if light else sam2_engine.model_path()
    size = sam2_engine.EFFICIENT_SIZE if light else sam2_engine.MODEL_SIZE
    label = 'EfficientTAM-S' if light else 'SAM 2.1'
    part = target.with_name(target.name + '.part')

    def prepare():
        try:
            _run([python, '-B', '-X', 'utf8', str(script), *(['--efficient'] if light else [])], 'Download '+label+' weights', cancel.is_set,
                 cwd=str(paths.install_root), timeout=3 * 3600)
            if light and not sam2_engine.tracking_weights('standard'):
                failures.append(True)
        except Exception:
            failures.append(True)
        finally:
            finished.set()

    from ..app.busy_dialog import BusyDialog
    progress = BusyDialog(tr('正在下载模型')+' · '+label, tr('取消'), 0, 100, page)
    progress.setWindowModality(Qt.WindowModality.NonModal)
    progress.setAutoClose(False)
    progress.setAutoReset(False)
    progress.setMinimumDuration(0)
    progress.canceled.connect(cancel.set)
    page.destroyed.connect(lambda *_: cancel.set())
    timer = QTimer(progress, interval=300)

    def collect():
        if not finished.is_set():
            try:
                received = part.stat().st_size if part.is_file() else 0
            except OSError:
                received = 0
            progress.setValue(min(99, int(received * 100 / size)))
            return
        timer.stop()
        progress.deleteLater()
        page._sam2_setup_active = False
        if not failures and (sam2_engine.light_file_present() if light else sam2_engine.status() == 'ready'):
            page._show_studio_hint(label+tr(' 已准备好'))
        elif cancel.is_set():
            page._show_studio_hint(tr('已取消下载，下次会从断开的地方继续'))
        else:
            page._show_studio_hint(label+tr(' 没有下载完成，请检查网络后再试'))
        done()

    timer.timeout.connect(collect)
    progress.show()
    timer.start()
    threading.Thread(target=prepare, daemon=True, name='studio-sam2-setup').start()
