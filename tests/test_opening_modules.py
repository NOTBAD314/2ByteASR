"""What the first opening of a project imports is loaded one module a step, on Home or in the project library."""
import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

ROOT = Path(__file__).parents[1]


def test_every_listed_module_loads_in_its_own_step():
    # In a fresh process: the order counts, a module before what needs it, and none may fail.
    code = '''
import sys
from PySide6.QtWidgets import QApplication
app = QApplication([])
from twobyteasr.app.studio_module_preload import EDITING_MODULES, MODULES, OPENING_MODULES as opening, import_module
OPENING_MODULES = (*opening, *EDITING_MODULES)
assert len(set(OPENING_MODULES)) == len(OPENING_MODULES)
for name in MODULES:
    import_module('twobyteasr.' + name)
import twobyteasr.app.ui
from twobyteasr.app import idle_prepare
missing = [name for name in OPENING_MODULES if 'twobyteasr.' + name not in sys.modules]
assert missing
steps = sum(1 for _ in idle_prepare._opening_module_steps())
assert 0 < steps <= len(missing)
assert all('twobyteasr.' + name in sys.modules for name in OPENING_MODULES)
assert not list(idle_prepare._opening_module_steps())
'''
    result = subprocess.run([sys.executable, '-X', 'utf8', '-c', code], capture_output=True, text=True,
                            encoding='utf8', cwd=ROOT)
    assert result.returncode == 0, result.stderr[-3000:]


def test_the_project_library_is_quiet_only_while_nothing_is_open_or_opening(monkeypatch):
    from twobyteasr.app.idle_prepare import _editor_idle, _library_idle
    from twobyteasr.playback import playback_gc_budget
    page = SimpleNamespace(project=None, _project_opening_path='', _readiness=SimpleNamespace(active=False))
    window = SimpleNamespace(built_page=lambda name: page, pages=SimpleNamespace(currentWidget=lambda: page))
    assert _library_idle(window)
    page._project_opening_path = 'a.2byteproj'
    assert not _library_idle(window)
    page._project_opening_path = ''
    page._readiness.active = True
    assert not _library_idle(window)
    page._readiness.active = False
    page.project = object()
    assert not _library_idle(window)
    page.video = SimpleNamespace(_paused=True)
    monkeypatch.setattr(playback_gc_budget, '_last_gui_activity', time.monotonic() - 5)
    assert _editor_idle(window)
    page.video._paused = False
    assert not _editor_idle(window)
    page.video._paused = True
    monkeypatch.setattr(playback_gc_budget, '_last_gui_activity', time.monotonic())
    assert not _editor_idle(window)
    page.project = None
    window.pages = SimpleNamespace(currentWidget=lambda: None)
    assert not _library_idle(window)
