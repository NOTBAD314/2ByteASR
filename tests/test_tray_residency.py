"""Default exit, idle resource cleanup and the real second-launch acknowledgement."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
if __name__ == '__main__':
    from twobyteasr.test_isolation import install
    install()

from PySide6.QtWidgets import QApplication, QWidget
from twobyteasr.app import tray_residency as tray


def test_disabled_busy_and_update_follow_normal_close(monkeypatch):
    app = QApplication.instance() or QApplication([])
    window = QWidget()
    window._pending_update = None
    resident = tray.TrayResidency(window)
    monkeypatch.setattr(tray, 'read_studio_preferences', lambda: {})
    assert not resident.park_if_idle(None) and resident.icon is None
    monkeypatch.setattr(tray, 'read_studio_preferences', lambda: {'tray_residency': True})
    monkeypatch.setattr(tray.QSystemTrayIcon, 'isSystemTrayAvailable', lambda: True)
    window._update_blockers = lambda: ['recognition']
    assert not resident.park_if_idle(None)
    window._pending_update = object()
    window._update_blockers = lambda: []
    assert not resident.park_if_idle(None)
    window.deleteLater()


def test_project_release_precedes_hide_and_exit_cleans_tray(monkeypatch):
    app = QApplication.instance() or QApplication([])
    window = QWidget()
    window._pending_update = None
    window._update_blockers = lambda: []
    window._desktop_intake = SimpleNamespace(receive_external=lambda paths: window.show())
    resident = tray.TrayResidency(window)
    monkeypatch.setattr(tray, 'read_studio_preferences', lambda: {'tray_residency': True})
    monkeypatch.setattr(tray.QSystemTrayIcon, 'isSystemTrayAvailable', lambda: True)
    from twobyteasr.recognition import asr
    asr.begin_local_asr_session(persistent=True)
    assert asr.local_asr_session_state()['persistent']
    released = []
    def close_project(*, skip_dirty_guard):
        released.append((skip_dirty_guard, window.isVisible()))
        return True
    studio = SimpleNamespace(project=object(), show_project_hub=close_project)
    window.show()
    assert resident.park_if_idle(studio) and not window.isVisible()
    assert released == [(True, True)]
    assert not asr.local_asr_session_state()['enabled']
    resident.menu.actions()[0].trigger()
    assert window.isVisible()
    resident.menu.actions()[1].trigger()
    assert not window.isVisible() and resident.exiting
    resident.dispose()
    assert resident.icon is None and resident.menu is None
    window.deleteLater()


def test_second_launch_restores_real_window(tmp_path):
    # Dedicated process so the normal GUI exit cannot quit the pytest application.
    receipt = tmp_path / 'wake.json'
    env = dict(os.environ, TWOBYTEASR_TEST_ROOT=str(tmp_path / 'tmp' / 'owner'),
               TWOBYTEASR_SKIP_FIRST_RUN_WIZARD='1', PYTHONIOENCODING='utf-8')
    process = subprocess.run([sys.executable, '-X', 'utf8', __file__, str(receipt)],
                             cwd=ROOT, env=env, timeout=55, capture_output=True, text=True, encoding='utf8')
    assert process.returncode == 0 and receipt.exists(), (process.stdout, process.stderr)
    result = json.loads(receipt.read_text())
    assert result['restored'] and result['client_returncode'] == 0
    print('second launch to visible window (ms):', result['wake_ms'])


def exercise_desktop(receipt):
    from twobyteasr.test_isolation import install, install_pytest_network_guard
    install()
    install_pytest_network_guard()
    from PySide6.QtCore import QTimer
    from PySide6.QtTest import QTest
    from twobyteasr.app import ui
    import quick_start

    def exercise(window):
        def enable():
            dialog = window._application_settings_dialog
            assert dialog.tray_residency_box.isVisible() and not dialog.tray_residency_box.isChecked()
            dialog.tray_residency_box.setChecked(True)
            dialog.accept()
        QTimer.singleShot(60, enable)
        window._open_application_settings('工程与保存')
        # Headless Qt has no shell tray. The native run uses the actual tray.
        if QApplication.platformName() == 'offscreen':
            tray.QSystemTrayIcon.isSystemTrayAvailable = staticmethod(lambda: True)
        assert not window.close() and not window.isVisible()
        QTest.qWait(500)  # let settings save and the hide event finish
        start = time.perf_counter()
        client = subprocess.Popen([sys.executable, '-X', 'utf8', 'quick_start.py'], cwd=ROOT)
        try:
            while not window.isVisible() and time.perf_counter() - start < 4:
                QTest.qWait(5)
            elapsed = round(1000 * (time.perf_counter() - start), 1)
            result = dict(restored=window.isVisible(), wake_ms=elapsed, client_returncode=client.wait(timeout=3))
        finally:
            if client.poll() is None:
                client.kill()
                client.wait(timeout=3)
        receipt.write_text(json.dumps(result))
        window._tray_residency.menu.actions()[1].trigger()

    original = ui.MainWindow._after_startup_interactive
    def interactive(window):
        original(window)
        def checked():
            try:
                exercise(window)
            except BaseException:
                import traceback
                traceback.print_exc()
                QApplication.quit()
        QTimer.singleShot(600, checked)
    ui.MainWindow._after_startup_interactive = interactive
    sys.argv = ['quick_start.py']
    quick_start.main()


if __name__ == '__main__':
    exercise_desktop(Path(sys.argv[1]))
