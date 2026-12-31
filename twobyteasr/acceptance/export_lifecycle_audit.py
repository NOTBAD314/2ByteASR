"""Real-window check: what an export leaves behind when it fails, is cancelled and is asked for again.

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=export-lifecycle`` (isolated data, started by
``scripts/verify_export_lifecycle_headed.py``). For every project named there it presses the real buttons in this order:
失败 → 重试 (成功) → 导出, 安全取消 → 导出, 失败 → 重试, 失败 → 重试 (成功). A failure is made here: the output of the card's route stops
taking packets, as on a full disk, and the FFmpeg that takes over is given a folder that does not exist. Nothing is filled up for real.

After each one it writes down the encoders and decoders still open, the pictures an encoder still holds, card memory and streams this program asked for,
the driver's encoder sessions, child programs, threads, memory and files. What the driver keeps for next time (one context, a few hundred MB) stays
once and does not grow; any encoder, picture or lane that stays is a leak. ``card_mb`` is the whole card, every other program's share included: read it, judge nothing by it.
"""
from __future__ import annotations

from collections import Counter
import errno
import gc
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import traceback

ORDER = ('fail', 'success', 'cancel', 'fail', 'fail', 'success')
OWNED = ('Pump', 'Lane', 'StaticLane', 'IndependentLane', '_Decoder', 'Reader', 'PaintedLayer', 'SequentialExportDecoder', 'OutputContainer')


class Full:
    """An output that takes ``left`` packets and then reports a full disk."""
    def __init__(self, inner, left):
        self.inner, self.left = inner, left

    def __getattr__(self, name):
        return getattr(self.inner, name)

    def __enter__(self):
        self.inner.__enter__()
        return self

    def __exit__(self, *problem):
        return self.inner.__exit__(*problem)

    def mux(self, packet):
        self.left -= 1
        if self.left < 0:
            raise OSError(errno.ENOSPC, 'No space left on device (made by the check)')
        self.inner.mux(packet)


class Ledger:
    def __init__(self, folder):
        import psutil
        from ..exports.cuda_driver import Driver
        self.folder, self.me, self.system = folder, psutil.Process(), psutil.virtual_memory
        self.buffers, self.streams = {}, set()
        alloc, free, stream, destroy = Driver.alloc, Driver.free, Driver.stream, Driver.destroy_stream

        def alloc_too(driver, size):
            pointer = alloc(driver, size)
            self.buffers[pointer] = size
            return pointer

        def free_too(driver, pointer):
            self.buffers.pop(pointer, None)
            return free(driver, pointer)

        def stream_too(driver):
            handle = stream(driver)
            self.streams.add(handle.value)
            return handle

        def destroy_too(driver, handle):
            if handle:
                self.streams.discard(handle.value)
            return destroy(driver, handle)
        Driver.alloc, Driver.free, Driver.stream, Driver.destroy_stream = alloc_too, free_too, stream_too, destroy_too

    def take(self):
        from ..exports.cuda_driver import Driver, lent_count
        kinds = Counter()
        for item in gc.get_objects():
            name = type(item).__name__
            if name == 'VideoCodecContext':
                if item.is_open:
                    kinds['encoders' if item.is_encoder else 'decoders'] += 1
            elif name in OWNED:
                kinds[name] += 1
        memory = self.me.memory_info()
        row = dict(encoders=kinds.pop('encoders', 0), decoders=kinds.pop('decoders', 0), lent_pictures=lent_count(), objects=dict(kinds),
                   card_streams=len(self.streams), card_buffers_mb=round(sum(self.buffers.values()) / 1e6), shared_card_context=getattr(Driver, '_shared', None) is not None,
                   programs=dict(Counter(child.name() for child in self.me.children(recursive=True))), threads=sorted(thread.name for thread in threading.enumerate()), os_threads=self.me.num_threads(),
                   handles=self.me.num_handles(), private_mb=round(memory.private / 1e6), free_ram_mb=round(self.system().available / 1e6),
                   files=sorted(str(path.relative_to(self.folder)) for path in self.folder.rglob('*') if path.is_file()))
        try:
            text = subprocess.run(['nvidia-smi', '--query-gpu=encoder.stats.sessionCount,memory.used', '--format=csv,noheader,nounits'], capture_output=True, text=True, timeout=20,
                                  creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)).stdout
            row['driver_encoder_sessions'], row['card_mb'] = (int(value) for value in text.splitlines()[0].split(','))
        except (OSError, ValueError, IndexError, subprocess.SubprocessError):
            pass
        return row


def start(window, output: Path):
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QPushButton
    app = QApplication.instance()
    spec = json.loads((output / 'export-lifecycle.json').read_text('utf-8'))
    exports = Path(spec['exports'])
    result = dict(checks=[], metrics={}, errors=[], passed=False, pid=os.getpid(), executable=os.path.realpath(sys.executable), frozen=bool(getattr(sys, 'frozen', False)))

    def save():
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), 'utf-8')

    def check(name, ok, detail=None):
        result['checks'].append(dict(name=name, passed=bool(ok), detail=detail))
        save()

    def settle(ms, until=None):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            app.processEvents()
            if until is not None and until():
                return True
            time.sleep(.01)
        return until() if until is not None else True

    studio = lambda: window.built_page('studio')

    def press(button):
        settle(400)
        assert button.isVisible() and button.isEnabled(), button.text()
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)

    def open_project(path):
        window.open_studio_project(str(path))
        return settle(60000, until=lambda: studio() is not None and studio().project is not None and Path(studio().session.project_path or '').resolve() == path.resolve()
                      and studio().isVisible() and not window._studio_loading_session.active)

    import av
    from ..rendering import advanced_renderer
    real_open, real_process, broken = av.open, advanced_renderer._run_streaming_process_impl, [False]

    def opened(path, mode='r', *args, **more):
        box = real_open(path, mode, *args, **more)
        return Full(box, 90) if broken[0] and mode == 'w' else box

    def process(command, *args, **more):
        # Not the one that only copies what the card has encoded: that way the card's route is stopped half way, as asked.
        if broken[0] and Path(str(command[0])).stem.lower().startswith('ffmpeg') and '-c:v' in command and command[command.index('-c:v') + 1] != 'copy':
            command = [*command[:-1], str(output / 'no such folder' / Path(str(command[-1])).name)]
        return real_process(command, *args, **more)
    av.open, advanced_renderer._run_streaming_process_impl = opened, process
    if not spec.get('vulkan', True):
        from ..exports import gpu_vulkan_device
        gpu_vulkan_device.vulkan_index = lambda ffmpeg: None
    ledger = Ledger(exports)

    def quiet(before):
        """Wait for what was asked to stop; nothing is collected here on purpose."""
        settle(8000, until=lambda: threading.active_count() <= len(before['threads']) and not [t for t in threading.enumerate() if 'export' in t.name.lower() or 'cuda' in t.name.lower()])
        settle(600)

    def one(workspace, page, name, what, before):
        broken[0] = what == 'fail'
        ended = []
        links = [(workspace.render_succeeded, lambda path: ended.append('success')), (workspace.render_failed, lambda text: ended.append('fail')), (workspace.render_cancelled, lambda: ended.append('cancel'))]
        for signal, slot in links:
            signal.connect(slot)
        began = time.monotonic()
        # The way back in is the one a person has: 重试 on the failure page, 开始导出 on the setup page.
        if workspace.pages.currentWidget() is workspace.failure_page:
            press(workspace.retry_button)
        else:
            workspace.filename.setText(name)
            settle(500)
            press(workspace.export_button)
        settle(3000, until=lambda: workspace._running or ended)
        if what == 'cancel':
            settle(60000, until=lambda: ended or int((getattr(workspace, '_progress_payload', None) or {}).get('frame') or 0) > spec['cancel_after'])
            press(next(button for button in workspace.exporting_page.findChildren(QPushButton) if button.text() == '安全取消'))
        settle(spec['limit'] * 1000, until=lambda: ended)
        broken[0] = False
        for signal, slot in links:
            signal.disconnect(slot)
        quiet(before)
        job = workspace._last_job
        done = dict(getattr(job, 'completion_metadata', None) or {})
        now = ledger.take()
        film = exports / f'{name}.mp4'
        row = dict(asked=what, ended=ended, seconds=round(time.monotonic() - began, 1), effects_route=done.get('effects_route'), caption_route=done.get('caption_route'), film=film.is_file(),
                   page=workspace.pages.currentWidget().objectName(), reason=workspace.failure_reason.text()[:300] if ended == ['fail'] else None, **now)
        window.grab().save(str(output / f'{name}-{what}.png'))
        if ended == ['success']:
            with real_open(str(film)) as made:
                row['frames'] = sum(1 for _ in made.decode(video=0))
        return row

    def run_all():
        try:
            for project in spec['projects']:
                kind = Path(project).stem
                check(f'{kind}: opens', open_project(Path(project)))
                page = studio()
                settle(2500)
                page.video.set_paused(True)
                rows = result['metrics'].setdefault(kind, [])
                before = ledger.take()
                rows.append(dict(asked='nothing yet', **before))
                press(page.studio_render_button)
                settle(15000, until=lambda: page.export_workspace is not None and page.export_workspace.isVisible())
                workspace = page.export_workspace
                workspace.directory.setText(str(exports))
                settle(120000, until=lambda: workspace.encoder.findData('h264_nvenc') >= 0)     # listed in the background at startup
                index = workspace.encoder.findData('h264_nvenc')
                if index >= 0:
                    workspace.encoder.setCurrentIndex(index)
                check(f'{kind}: the card encodes', workspace.encoder.currentData() == 'h264_nvenc')
                for number, what in enumerate(spec.get('order') or ORDER):
                    if workspace.pages.currentWidget() is workspace.success_page:
                        workspace._return_to_settings()
                    # a retry keeps the name of the export that failed
                    name = f'{kind}-{number}' if number == 0 or rows[-1]['ended'] != ['fail'] else name
                    row = one(workspace, page, name, what, before)
                    rows.append(row)
                    check(f'{kind} {number + 1} {what}: ends as asked', row['ended'] == [what], dict(ended=row['ended'], reason=row['reason']))
                    check(f'{kind} {number + 1} {what}: no encoder, picture, lane or child program is left',
                          not (row['encoders'] or row['lent_pictures'] or row['objects'] or row['card_streams'] or row['card_buffers_mb'] or row['decoders'] > before['decoders']
                               or set(row['programs']) - set(before['programs']) - {'conhost.exe'}),
                          {key: row[key] for key in ('encoders', 'decoders', 'lent_pictures', 'objects', 'card_streams', 'card_buffers_mb', 'programs')})
                    if what == 'success':
                        check(f'{kind} {number + 1}: the film is whole', row.get('frames') == spec['frames'], row.get('frames'))
                    else:
                        check(f'{kind} {number + 1} {what}: no film and no folder of parts is left', not row['film'] and not [path for path in row['files'] if '-' in Path(path).parts[0] and Path(path).parts[0].startswith('.')], row['files'])
                    result['metrics'][kind] = rows
                    save()
                page._close_export_workspace() if hasattr(page, '_close_export_workspace') else workspace._back()
                settle(1500)
                page.undo_stack.setClean()
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
        av.open, advanced_renderer._run_streaming_process_impl = real_open, real_process
        if studio() is not None:
            studio().undo_stack.setClean()
        result['passed'] = bool(result['checks']) and all(row['passed'] for row in result['checks']) and not result['errors']
        save()
        window.close()
        QTimer.singleShot(500, app.quit)

    def shutdown():
        result['gui_shutdown'] = True
        save()

    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(3000, run_all)
