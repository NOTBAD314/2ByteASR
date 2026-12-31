"""After Home stands: settle what the start left open about the model folders (2026-12-23).

The start uses the registered folders and the ones found before, and asks no other disk. Here, on a
thread of its own, a folder whose disk was asleep is waited for, one that is gone is looked for, and
the disks are searched when they never were (``runtime_paths.confirm_model_locations``). Home shows a
line only when there is something to say.
"""
from __future__ import annotations

import threading
import time

from PySide6.QtCore import QObject, QTimer, Signal

from ..i18n import tr

STILL_WAITING_MS = 3000
LOOK_AGAIN_S = 15.0


class ModelLocationCheck(QObject):
    settled = Signal(dict)

    def __init__(self, window):
        super().__init__(window)
        self._window = window
        self._stop = threading.Event()
        self.result = None
        self.settled.connect(self._apply)
        self.destroyed.connect(self._stop.set)
        self._thread = threading.Thread(target=self._run, name='model-locations', daemon=True)

    def start(self):
        from ..runtime_paths import model_root_state
        if model_root_state() == 'waiting':
            QTimer.singleShot(STILL_WAITING_MS, self, self._say_waiting)
        self._thread.start()

    def _emit(self, result):
        try:
            self.settled.emit(result)
        except RuntimeError:
            pass                       # the window closed meanwhile

    def _run(self):
        from ..diagnostics.startup_trace import mark
        from ..runtime_paths import confirm_model_locations, model_root_state
        was, began = model_root_state(), time.perf_counter()
        try:
            result = confirm_model_locations()
        except Exception as error:     # noqa: BLE001 - the models stay as they were read at the start
            mark('MODEL_LOCATIONS', before=was, error=f'{type(error).__name__}: {error}'[:180])
            return
        mark('MODEL_LOCATIONS', before=was, state=result['state'], changed=result['changed'],
             searched=[name.rstrip(':') for name in result['searched']],
             duration_ms=round((time.perf_counter() - began) * 1000))
        self._emit(result)
        if result['state'] == 'missing':
            self._wait_for_the_disk()

    def _wait_for_the_disk(self):
        """An unplugged disk: Windows is asked for the drive letter (no disk wakes up for that)."""
        from ..local_models.model_locations import away
        from ..runtime_paths import confirm_model_locations, get_runtime_paths
        while away(get_runtime_paths().model_root):
            if self._stop.wait(LOOK_AGAIN_S):
                return
        try:
            again = confirm_model_locations()
        except Exception:              # noqa: BLE001
            return
        if again['state'] == 'here':
            self._emit({**again, 'changed': True, 'back': True})

    def _say_waiting(self):
        if self.result is None:
            from ..runtime_paths import get_runtime_paths
            self._window._show_startup_notice(tr('模型文件夹 {path} 所在的磁盘还没有响应，正在后台等它。其他功能可以照常使用。')
                                              .format(path=get_runtime_paths().model_root))

    def _apply(self, result):
        from ..runtime_paths import get_runtime_paths
        self.result, window = result, self._window
        root = get_runtime_paths().model_root
        if result['state'] == 'missing':
            window._show_startup_notice(tr('找不到模型文件夹 {path}，磁盘可能没有接上。其他功能可以照常使用；也可以到「设置 → 存储与缓存」点「重新扫描模型位置」。')
                                        .format(path=root))
        elif result.get('back'):
            window._show_startup_notice(tr('模型文件夹 {path} 已经可以使用。').format(path=root))
        elif result['notice']:
            window._show_startup_notice(result['notice'])
        if result['changed']:
            refresh_models(window)


def refresh_models(window):
    """Read the installed models again after their folders changed."""
    page = window.built_page('workshop')
    if page is not None:
        page.refresh()
    else:
        # The last reading was made without the folders just found: joining it would keep them "not downloaded".
        from ..local_models.model_status_cache import request_registry
        from .ui import APP_ROOT
        request_registry(APP_ROOT, window._home_registry_ready.emit, force=True)
    window._refresh_available_asr_choices()


def start(window):
    check = window._model_location_check = ModelLocationCheck(window)
    check.start()
    return check
