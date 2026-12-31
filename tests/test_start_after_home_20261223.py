"""Home's first seconds: who holds the window's thread, and what a look at it may not do (2026-12-23)."""
from __future__ import annotations

import sys
import threading
import weakref
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication, QWidget

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


def test_no_diagnostic_keeps_the_frames_of_another_thread():
    """A kept frame keeps its QPainter: Qt then paints on with a dead one and the program ends."""
    keeping = [path.relative_to(ROOT).as_posix() for path in (ROOT / 'twobyteasr').rglob('*.py')
               if 'acceptance' not in path.parts and '_current_frames()' in path.read_text('utf-8-sig')
               and any('_current_frames()' in line and '``' not in line for line in path.read_text('utf-8-sig').splitlines())]
    assert keeping == []


def test_a_stack_is_read_without_keeping_what_the_frame_holds():
    from twobyteasr.diagnostics.gui_stall_watchdog import python_stacks

    class Painter:
        pass
    main, looked, seen, gone = threading.get_ident(), threading.Event(), {}, []

    def paint_something():
        painter = Painter()
        weakref.finalize(painter, lambda: gone.append(threading.get_ident()))
        worker = threading.Thread(target=lambda: (seen.update(python_stacks()), looked.set()))
        worker.start()
        assert looked.wait(5)
        worker.join(5)
    paint_something()
    assert gone == [main]                      # ended with its function, on its own thread
    names = [row.rsplit(':', 1)[1] for row in seen[main]]
    assert 'paint_something' in names and seen[main][names.index('paint_something')].startswith(Path(__file__).name + ':')


def test_the_start_asks_for_a_short_handover_and_ends_it(app, monkeypatch):
    if sys.platform != 'win32':
        pytest.skip('the wait for a system tick is a Windows matter')
    from twobyteasr.app import idle_prepare, launch_motion
    from twobyteasr.studio import gui_thread_handoff as handoff
    window, before = QWidget(), sys.getswitchinterval()
    try:
        handoff.request_switch_interval('launch screen', launch_motion.SWITCH_INTERVAL_S)
        idle_prepare.hand_over_quickly(window)
        handoff.release_switch_interval('launch screen')         # the launch screen goes a moment later
        assert sys.getswitchinterval() == pytest.approx(handoff.INTERVAL)
    finally:
        window._startup_handoff.release()
        window.deleteLater()
    assert sys.getswitchinterval() == pytest.approx(before)


def test_other_pages_are_prepared_while_the_term_library_waits():
    from twobyteasr.app.idle_prepare import _meanwhile
    done = []

    def library():
        yield done.append('list')
        yield True                             # its counts are made on a thread
        yield True
        yield done.append('drawn')

    def others():
        for name in ('picker', 'settings', 'more'):
            yield done.append(name)
    rest = others()
    turns = sum(1 for _ in _meanwhile(library(), rest))
    assert done == ['list', 'picker', 'settings', 'drawn'] and turns == 4
    list(rest)
    assert done[-1] == 'more'


def test_a_long_step_is_named_also_while_two_are_driven_by_turns(monkeypatch):
    from twobyteasr.app import idle_prepare
    said = []
    monkeypatch.setattr('twobyteasr.diagnostics.startup_trace.trace', lambda _name, **values: said.append(values['before'].partition(':')[0]))

    def library():
        yield True
        yield False

    def settings():
        yield

    def both():
        yield from idle_prepare._meanwhile(library(), settings())
    steps = both()
    for _ in steps:
        idle_prepare._note_long_step(steps, 200)
    assert said == ['settings', 'library']


def test_a_workshop_opened_at_once_builds_no_stand_in(app, monkeypatch, tmp_path):
    from twobyteasr.local_models.model_workshop import ModelWorkshopPage
    from twobyteasr.runtime_paths import MODEL_ROOT_ENV, USER_DATA_ENV, reset_runtime_paths
    monkeypatch.setenv('TWOBYTEASR_TEST_ROOT', str(tmp_path))
    monkeypatch.setenv(MODEL_ROOT_ENV, str(tmp_path / 'models'))
    monkeypatch.setenv(USER_DATA_ENV, str(tmp_path / 'local'))
    reset_runtime_paths()
    page = ModelWorkshopPage(ROOT, {'models': {}}, defer_ui=True, shell=False)
    try:
        assert page.layout() is None
        page.restore_active_navigation()       # the order of MainWindow._open_model_workshop
        page.ensure_ui()
        assert page._ui_built and page.layout().count() == 2
        assert page.workshop_nav_button.isChecked()
    finally:
        page.deleteLater()
        reset_runtime_paths()
