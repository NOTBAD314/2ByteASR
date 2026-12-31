"""Render a separate, editable time-warped take on a worker. Never mutate a live draft."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event

from PySide6.QtCore import QEventLoop, Qt, QTimer
from PySide6.QtWidgets import QFileDialog, QProgressDialog

from ..i18n import tr
from ..timeline.continuous_edit import Prepared


def _produce(take, destination, cancel, report):
    from ..playback.continuous_media import identity, render_continuous
    from .studio_helpers import probe_media_identity
    take.check_destination(destination)
    if identity(take.source) != take.source_stat:
        raise ValueError('原片已改变，请重新选择')
    # Compare like-for-like probe identities. Historical project labels
    # and full content digests are not interchangeable with the 20-hex probe.
    import re
    if re.fullmatch(r'[0-9a-f]{20}', take.fingerprint, re.I):
        if probe_media_identity(take.source).get('fingerprint') != take.fingerprint:
            raise ValueError('当前原片与工程中的素材不一致，请先重新链接')
    result = render_continuous(take.source, destination, take.source_in_ms, take.clock,
                               stop=cancel, progress=report)
    after = identity(destination)
    meta = probe_media_identity(destination)
    if not meta.get('has_video') or abs(int(meta.get('duration_ms') or 0) - take.clock.duration) > 1:
        raise ValueError('新素材时长或画面与预期不符，未修改工程')
    if bool(result['audio']) != bool(meta.get('has_audio')):
        raise ValueError('新素材音频流未就绪，未修改工程')
    return after, meta, result


def prepare(card, take):
    """The modal progress dialog keeps the event loop live while decoding and verifying."""
    from ..playback.continuous_media import Cancelled
    from .asset_vault_ui import vault_metadata
    src = Path(take.source)
    suggested = src.with_name(src.stem + '-curve.mov')
    name, _ = QFileDialog.getSaveFileName(card, tr('变速素材另存为（保留原片）'),
                                           str(suggested), tr('无损变速素材 (*.mov)'))
    if not name:
        return None
    destination = Path(name)
    cancel = Event()
    value = 0
    def report(fraction):
        nonlocal value
        value = min(99, round(100 * fraction))
    dialog = QProgressDialog(tr('正在生成变速素材…'), tr('取消'), 0, 100, card)
    dialog.setWindowTitle(tr('片内连续变速'))
    dialog.setWindowModality(Qt.WindowModal)
    dialog.setMinimumDuration(0)
    dialog.setAutoClose(False)
    dialog.canceled.connect(cancel.set)
    dialog.setValue(0)
    timer = QTimer(dialog)
    loop = QEventLoop()
    def update():
        if future.done():
            loop.quit()
            return
        if value >= 80:
            dialog.setLabelText(tr('正在核对画面与声音…'))
        if not cancel.is_set():
            dialog.setValue(value)
    timer.timeout.connect(update)
    try:
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix='continuous-take') as pool:
            future = pool.submit(_produce, take, destination, cancel, report)
            timer.start(60)
            loop.exec()
            timer.stop()
            if cancel.is_set():
                return None
            stat, meta, result = future.result()
    except Cancelled:
        return None
    except Exception as exc:
        raise ValueError(tr('未应用连续变速。{reason}', reason=str(exc))) from exc
    finally:
        timer.stop()
        dialog.close()
        dialog.deleteLater()
    _, video, audio = vault_metadata(destination, meta)
    return Prepared(take, str(destination), stat, str(meta['fingerprint']), video, audio, result)
