"""Exercise real page actions with synthetic relocations and no OS picker."""
import os
from pathlib import Path
import shutil
from time import monotonic

from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox, QMenu

from twobyteasr.media.relocation_identity import fingerprint_at_source
from twobyteasr.projects.studio_project import SubtitleProject, StudioMedia, StudioCue, save_project, load_project
from twobyteasr.projects.unified_document import attached
from twobyteasr.studio.studio_helpers import probe_media_identity
from twobyteasr.studio.studio_ui import SubtitleStudioPage
from twobyteasr.studio.media_dependencies_ui import DependencyDialog
from twobyteasr.system.platform_media import ffmpeg_tool
from twobyteasr.system.processes import run_hidden_subprocess
from twobyteasr.timeline.studio_media_pool import add_media_asset


def sample(root):
    folder = root/'relocated'
    folder.mkdir()
    video = folder/'scene.mp4'
    audio = folder/'bgm.wav'
    run_hidden_subprocess([str(ffmpeg_tool()), '-v', 'error', '-nostdin', '-f', 'lavfi',
        '-i', 'testsrc2=size=320x180:rate=30:duration=2', '-f', 'lavfi', '-i', 'anullsrc=d=2',
        '-map', '0:v', '-c:v', 'libx264', '-threads', '1', str(video), '-map', '1:a', str(audio)],
        purpose='synthetic dependencies', check=True, timeout=15, capture_output=True)
    duplicate = folder/'second'
    duplicate.mkdir()
    shutil.copy2(video, duplicate/video.name)
    old = root/'removed'
    info = probe_media_identity(video)
    p = SubtitleProject(StudioMedia(str(old/video.name), duration_ms=info['duration_ms'], width=320, height=180),
                        cues=[StudioCue('c', 100, 600, '离线素材测试')])
    p.validate()
    add_media_asset(p, old/audio.name, duration_ms=probe_media_identity(audio)['duration_ms'])
    for asset in p.media_pool:
        meta = probe_media_identity(folder/Path(asset.canonical_source).name)
        asset.fingerprint = fingerprint_at_source(meta, asset.canonical_source)
        assert asset.fingerprint
    p.media.fingerprint = p.media_pool[0].fingerprint
    return save_project(p, root/'移盘工程.2byteproj'), folder


def test_page(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    if os.environ.get('HUB_DESKTOP'):
        import ctypes
        from ctypes import wintypes as W
        user = ctypes.WinDLL('user32')
        user.GetThreadDesktop.restype = W.HANDLE
        desk = user.GetThreadDesktop(ctypes.windll.kernel32.GetCurrentThreadId())
        text = ctypes.create_unicode_buffer(256)
        needed = W.DWORD()
        assert user.GetUserObjectInformationW(W.HANDLE(desk), 2, text, ctypes.sizeof(text), ctypes.byref(needed))
        assert text.value == os.environ['HUB_DESKTOP'] and app.platformName() == 'windows'
        print('desktop', text.value)
    path, folder = sample(tmp_path)
    original = path.read_bytes()
    dest = tmp_path/'out'
    dest.mkdir()
    page = SubtitleStudioPage()
    page.audio_engine.set_output_suppressed(True)
    page.resize(1520, 940)
    page.show()
    def capture(widget, name):
        QTest.qWait(120)
        assert widget.grab().save(str(tmp_path/(name+'.png')))
        print('pixels', tmp_path/name, flush=True)
    def wait(fn):
        deadline = monotonic()+30
        while not fn():
            assert monotonic() < deadline, [type(w).__name__ for w in app.topLevelWidgets() if w.isVisible()]
            QTest.qWait(40)
    def click(button):
        assert button.isEnabled(), dialog.note.text()
        QTest.mouseClick(button, Qt.LeftButton)
        wait(lambda: not dialog.busy)
        print(dialog.note.text(), flush=True)
    def pick():
        menu = app.activePopupWidget()
        if isinstance(menu, QMenu):
            for action in menu.actions():
                if '工程依赖' in action.text():
                    menu.grab().save(str(tmp_path/'library.png'))
                    QTest.mouseClick(menu, Qt.LeftButton, pos=menu.actionGeometry(action).center())
                    return
            menu.close()
    def yes():
        box = app.activeModalWidget()
        if isinstance(box, QMessageBox):
            QTest.mouseClick(box.button(QMessageBox.Yes), Qt.LeftButton)
    def visible():
        return next((w for w in page.findChildren(DependencyDialog) if w.isVisible()), None)
    try:
        QTest.qWait(250)
        QTimer.singleShot(150, pick)
        page._recent_project_menu(str(path))
        wait(visible)
        dialog = visible()
        wait(lambda: not dialog.busy)
        print('inventory', dialog.note.text(), flush=True)
        assert len(dialog.offline) == 2
        capture(dialog, 'offline')
        core = attached(page.project)
        if os.environ.get('TWOBYTE_UNIFIED_STUDIO') == '1':
            assert core and not core.broken
            print('Rust', core.client.proc.pid, core.client.path)
        click(dialog.close_button)
        menu = page.media_pool_panel.build_context_menu()
        action = next(a for a in menu.actions() if '工程依赖' in a.text())
        capture(page, 'studio')
        action.trigger()
        wait(visible)
        dialog = visible()
        wait(lambda: not dialog.busy)
        monkeypatch.setattr(QFileDialog, 'getExistingDirectory', lambda *_: str(folder))
        click(dialog.map)
        print([(r.asset.display_name, len(r.candidates), r.rejected) for r,b in dialog.choices])
        assert [b.currentIndex() for r,b in dialog.choices] == [0, 1]
        capture(dialog, 'preview')
        def accept():
            QTest.keyClick(dialog.choices[0][1], Qt.Key_Down)
            QTimer.singleShot(120, yes)
            click(dialog.apply)
            assert not dialog.offline and Path(page.project.media.path).is_file()
            if core:
                assert not core.broken and 'relocated' in str(core.client.request('studio_snapshot'))
        accept()
        capture(dialog, 'linked')
        click(dialog.undo)
        assert len(dialog.offline) == 2 and 'removed' in page.project.media.path
        capture(dialog, 'undo')
        click(dialog.map)
        accept()
        monkeypatch.setattr(QFileDialog, 'getExistingDirectory', lambda *_: str(dest))
        click(dialog.copy)
        assert '重开验证通过' in dialog.note.text()
        capture(dialog, 'delivery')
        check = load_project(dest/'交付.2byteproj')
        assert all(Path(a.canonical_source).parent == dest for a in check.media_pool)
        assert check.cues[0].text == '离线素材测试' and path.read_bytes() == original
        click(dialog.close_button)
    finally:
        page.close_page()
        page.close()
        app.processEvents()
