"""Exercise the Studio media pool, real handoff dialogs and Rust undo on a private Windows desktop."""
from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import traceback
from unittest.mock import patch

TREE = Path(__file__).resolve().parents[1]
ROOT = TREE.parents[1]
TEMP = ROOT / 'tmp' / 'rust7'


def check(out, worker, language):
    import unified_sandbox
    home = out / 'profile'
    os.environ.update(TWOBYTE_UNIFIED_STUDIO='1', TWOBYTE_DOCUMENT_EXE=str(worker),
                      TWOBYTEASR_MPV=str(ROOT / 'tools/mpv/mpv.exe'))
    unified_sandbox.install(home)
    out = home
    from PySide6.QtCore import QPoint, Qt, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QFileDialog, QMainWindow, QMessageBox
    from PySide6.QtMultimedia import QAudioBufferOutput
    from capture_process_window import print_window, visible_windows
    from twobyteasr.design.theme_manager import apply_application_theme
    from twobyteasr.app.settings_profile import configure_gui_settings_profile
    from twobyteasr.i18n import save_language
    from twobyteasr.projects.studio_project import save_project, SubtitleProject
    from twobyteasr.projects.unified_document import attached
    from twobyteasr.projects.semantic_merge import revision_digest
    from twobyteasr.projects.team_handoff import read_handoff, verify_handoff
    from twobyteasr.studio.handoff_merge_ui import HandoffMergeDialog
    from twobyteasr.studio.media_dependencies_ui import _snapshot
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from tests.w18_handoff_sample import check_result, decisions, exchange

    assert configure_gui_settings_profile()
    app = QApplication([])
    assert app.platformName() == 'windows'
    if language != 'zh':
        save_language(language)
    apply_application_theme(app, 'grape')
    failures, events = [], []

    def log(step, **info):
        events.append(dict(step=step, **info))
        (out / 'events.json').write_text(json.dumps(events, ensure_ascii=False, indent=2), encoding='utf8')
        print(step, info, flush=True)

    def caught(kind, exc, tb):
        failures.append(''.join(traceback.format_exception(kind, exc, tb)))
        print(failures[-1], file=sys.stderr, flush=True)
    sys.excepthook = caught

    def pump(ms=90):
        until = time.monotonic() + ms / 1000
        while time.monotonic() < until:
            app.processEvents()
            time.sleep(.004)
        if failures:
            raise RuntimeError(failures[-1])

    def wait(predicate, limit=35):
        stop = time.monotonic() + limit
        while not predicate():
            if time.monotonic() > stop:
                raise TimeoutError(events[-1] if events else 'no events')
            pump(15)

    def screenshot(widget, name):
        widget.raise_()
        widget.activateWindow()
        pump(210)
        assert widget.isVisible() and widget.windowHandle().isExposed()
        user32 = ctypes.windll.user32
        user32.WindowFromPoint.argtypes = [wintypes.POINT]
        user32.WindowFromPoint.restype = wintypes.HWND
        user32.GetAncestor.argtypes = [wintypes.HWND, ctypes.c_uint]
        user32.GetAncestor.restype = wintypes.HWND
        scale = widget.devicePixelRatioF()
        point = widget.mapToGlobal(QPoint(30, 30))
        owner = user32.WindowFromPoint(wintypes.POINT(round(point.x() * scale), round(point.y() * scale)))
        assert int(user32.GetAncestor(owner, 2) or 0) == int(widget.winId())
        window_id = int(widget.winId())
        bounds = dict(visible_windows({os.getpid()}))[window_id]
        picture = print_window(window_id, bounds).convert('RGB')
        assert picture.getcolors(64) is None, 'Empty desktop capture'
        picture.save(out / (name + '.png'))
        log(name, width=picture.width, height=picture.height, capture='PrintWindow', visible_owner=True)

    movie = home / '渡口.mp4'
    ffmpeg = ROOT / 'tools/ffmpeg/bin/ffmpeg.exe'
    subprocess.run([str(ffmpeg), '-nostdin', '-v', 'error', '-n', '-f', 'lavfi', '-i',
                    'color=c=0x203447:s=640x360:r=25:d=245', '-f', 'lavfi', '-i',
                    'sine=frequency=409:sample_rate=48000:duration=245', '-c:v', 'libx264',
                    '-threads', '2', '-preset', 'ultrafast', '-g', '50', '-pix_fmt', 'yuv420p',
                    '-c:a', 'aac', '-b:a', '96k', str(movie)],
                   check=True, timeout=70, creationflags=subprocess.CREATE_NO_WINDOW)
    digest = hashlib.sha256(movie.read_bytes()).hexdigest()
    src, ours, returned, issued = exchange(home, movie)
    save_project(ours, src)
    log('fixtures', original=movie.stat().st_size, issued=issued.stat().st_size,
        returned=returned.stat().st_size, cues=200, edits=200, translations=200)
    window = QMainWindow()
    page = SubtitleStudioPage()
    window.setCentralWidget(page)
    window.resize(1380, 840)
    window.show()
    page.volume_slider.setValue(0)
    watch = QTimer(window)

    def modal():
        popup = app.activeModalWidget()
        if isinstance(popup, QMessageBox) and popup.isVisible():
            failures.append(popup.windowTitle() + ' ' + popup.text())
            popup.reject()

    watch.timeout.connect(modal)
    watch.start(250)

    def view():
        return SubtitleProject.from_dict(_snapshot(page, page.project)())

    def open_dialog():
        menu = page.media_pool_panel.build_context_menu()
        action, = [a for a in menu.actions() if a.objectName() == 'teamHandoffAction']
        assert action.isEnabled()
        action.trigger()
        menu.deleteLater()
        wait(lambda: isinstance(app.activeModalWidget(), HandoffMergeDialog))
        return app.activeModalWidget()

    try:
        opened = []
        page.open_project(src, on_ready=lambda: opened.append(True))
        wait(lambda: opened and page.project is not None, 65)
        wait(lambda: page.video.controller is not None and page.video.controller.running)
        pump(500)
        core = attached(page.project)
        assert core and not core.broken and Path(core.client.proc.args[0]).resolve() == worker
        log('opened', project=page.project.project_id, worker=hashlib.sha256(worker.read_bytes()).hexdigest())
        before = view()
        before_digest = revision_digest(before)
        history, head = page.undo_stack.index(), core.head
        dialog = open_dialog()
        if language != 'zh':
            catalog = json.loads((TREE / 'twobyteasr/locales' / (language + '.json')).read_bytes())
            assert dialog.windowTitle() == catalog['同事交接与冲突裁决']
            assert dialog.import_button.text() == catalog['导入并比较…']
            assert dialog.actions['ours'].text() == catalog['保留我的']
            assert dialog.nodes_button.text() == catalog['局域网节点…']
            log('language', locale=language, title=dialog.windowTitle())
        dialog.member.setText('小岚')
        dialog.owner.setText('阿明')
        dialog.start.setValue(2)
        dialog.end.setValue(245)
        dialog.checklist.setText('片中人名，末班车')
        dialog.notes.setPlainText('请听校原文，确认英文译文。片头已经剪去两秒。')
        screenshot(dialog, '01-package')
        second = home / '另一次发件.2bytehandoff'
        with patch.object(QFileDialog, 'getSaveFileName', return_value=(str(second), '')):
            QTest.mouseClick(dialog.pack_button, Qt.LeftButton)
        wait(lambda: not dialog.busy)
        assert second.is_file(), dialog.status.text()
        assert verify_handoff(second).assignments[0].owner == '阿明'
        log('pack-button', bytes=second.stat().st_size)
        graph_path = home / 'master.delivery.json'
        dialog.tabs.setCurrentIndex(2)
        with patch.object(QFileDialog, 'getSaveFileName', return_value=(str(graph_path), '')):
            QTest.mouseClick(dialog.baseline_button, Qt.LeftButton)
            wait(lambda: not dialog.busy)
        assert graph_path.is_file(), dialog.status.text()
        dialog.tabs.setCurrentIndex(0)
        with patch.object(QFileDialog, 'getOpenFileName', return_value=(str(returned), '')):
            QTest.mouseClick(dialog.import_button, Qt.LeftButton)
            wait(lambda: not dialog.busy, 60)
        assert dialog.plan is not None, dialog.status.text()
        log('conflict-paths', count=len(dialog.plan.conflicts), paths=[c.key for c in dialog.plan.conflicts[:8]])
        decisions(dialog.plan.conflicts)
        assert not dialog.apply_button.isEnabled() and core.head == head
        log('import-button', conflicts=len(dialog.plan.conflicts), head=head)
        screenshot(dialog, '02-conflicts')
        # Decode the selected *original* interval. Mute only our preview object.
        from twobyteasr.studio.handoff_merge_ui import OriginalAudio
        dialog.audio = OriginalAudio(dialog)
        dialog.audio.output.setMuted(True)
        probe = QAudioBufferOutput(dialog)
        buffers, positions = [], []
        probe.audioBufferReceived.connect(lambda b: buffers.append((b.startTime(), b.frameCount())) if b.frameCount() else None)
        dialog.audio.player.setAudioBufferOutput(probe)
        dialog.audio.player.positionChanged.connect(positions.append)
        QTest.mouseClick(dialog.listen, Qt.LeftButton)
        wait(lambda: buffers and not dialog.audio.end_ms, 12)
        assert 2050000 <= buffers[0][0] <= 2350000 and 3050 <= max(positions) <= 3400, (buffers[:3], positions[-8:])
        log('original-preview', start_us=buffers[0][0], end_ms=max(positions), samples=sum(n for _, n in buffers))
        for i, key in enumerate(('ours', 'theirs', 'manual', 'theirs', 'ours')):
            assert dialog.listing.currentRow() == i
            if key == 'manual':
                dialog.manual.setPlainText('夜幕降临了')
                screenshot(dialog, '03-manual')
                QTest.mouseClick(dialog.fuse, Qt.LeftButton)
            else:
                QTest.mouseClick(dialog.actions[key], Qt.LeftButton)
            pump(25)
        assert len(dialog.choices) == 5 and dialog.apply_button.isEnabled()
        assert core.head == head and revision_digest(view()) == before_digest
        log('decisions', manual=1, ours=2, theirs=2, before_unchanged=True)
        QTest.mouseClick(dialog.apply_button, Qt.LeftButton)
        if page.undo_stack.index() != history + 1:
            raise AssertionError(dialog.status.text())
        wait(lambda: app.activeModalWidget() is None)
        pump(280)
        after = view()
        check_result(after)
        assert core.head != head
        assert core.client.request('get', id='cue:' + after.cues[2].id)['text'] == '夜幕降临了'
        log('merged', head=core.head, actions=page.undo_stack.index() - history,
            translations=len(after.generation_metadata['translations']))
        page.undo_stack.undo()
        pump(250)
        undone = view()
        assert core.head == head and page.undo_stack.index() == history
        assert revision_digest(undone) == before_digest
        assert not undone.generation_metadata.get('translations')
        log('undo', exact=True, head=core.head)
        page.undo_stack.redo()
        pump(220)
        check_result(view())
        assert not core.broken
        log('redo', head=core.head)
        delivery = open_dialog()
        delivery.tabs.setCurrentIndex(2)
        with patch.object(QFileDialog, 'getOpenFileName', return_value=(str(graph_path), '')):
            delivery._load_graph()
            wait(lambda: not delivery.busy)
        assert delivery.table.rowCount() == 6 and delivery.deliver_button.isEnabled(), delivery.status.text()
        assert not delivery.delivery[1]['clean'].affected
        screenshot(delivery, '04-delivery')
        delivery.reject()
        pump()
        saved = []
        page.project_controller.save(on_finished=lambda path, err: saved.append((path, err)))
        wait(lambda: saved, 60)
        assert saved[0][1] is None and Path(saved[0][0]) == src, saved
        assert hashlib.sha256(movie.read_bytes()).hexdigest() == digest
        log('saved', bytes=src.stat().st_size, source_unchanged=True)
        old_id = page.project.project_id
        receive = open_dialog()
        with patch.object(QFileDialog, 'getOpenFileName', return_value=(str(issued), '')):
            QTest.mouseClick(receive.receive_button, Qt.LeftButton)
            wait(lambda: page.project is not None and page.project.project_id != old_id
                 and attached(page.project) is not None and app.activeModalWidget() is None, 55)
        pump(350)
        received = read_handoff(page.project_path)
        assert received.base_revision == verify_handoff(issued).base_revision
        assert received.local_id == page.project.project_id and received.local_id != old_id
        assert Path(page.project.media.path).samefile(movie)
        reply = open_dialog()
        reply.member.setText('阿明')
        back = home / '同事界面回传.2bytehandoff'
        with patch.object(QFileDialog, 'getSaveFileName', return_value=(str(back), '')):
            QTest.mouseClick(reply.pack_button, Qt.LeftButton)
            wait(lambda: not reply.busy)
        assert back.exists(), reply.status.text()
        assert verify_handoff(back).base_revision == received.base_revision
        reply.reject()
        log('received-and-returned', source_bound=True, same_base=True)
    finally:
        watch.stop()
        page.close_page()
        window.close()
        pump(200)
    from twobyteasr.projects.portable_bundle import read_bundle_source
    check_result(read_bundle_source(src))
    log('saved-reopen', ok=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--worker', default=os.environ.get('TWOBYTE_DOCUMENT_EXE'))
    parser.add_argument('--language', choices=('zh', 'en', 'ja', 'zh-Hant'), default='zh')
    parser.add_argument('--child', action='store_true')
    args = parser.parse_args()
    out = args.out.resolve()
    if not args.worker or not out.is_relative_to(TEMP) or out == TEMP:
        parser.error('Use a new folder in checkout tmp/rust7/ and a matched Rust Document worker')
    worker = Path(args.worker).resolve(strict=True)
    if args.child:
        check(out, worker, args.language)
        return 0
    from isolated_windows_desktop import run_on_desktop
    out.mkdir(parents=True, exist_ok=False)
    env = dict(os.environ, QT_QPA_PLATFORM='windows', TWOBYTEASR_TEST_ROOT=str(out / 'env'),
               TWOBYTEASR_DISABLE_UPDATE_CHECK='1', PYTHONDONTWRITEBYTECODE='1')
    cmd = [sys.executable, '-B', '-X', 'utf8', str(Path(__file__).resolve()), '--out', str(out),
           '--worker', str(worker), '--language', args.language, '--child']
    print(out, flush=True)
    return run_on_desktop(cmd, cwd=TREE, env=env, output=out / 'process', timeout=300)


if __name__ == '__main__':
    raise SystemExit(main())
