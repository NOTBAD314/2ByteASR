"""Prepare the surfaces people open next while Home is idle (2026-11-18).

The user asked for every load to show within 0.2 s. The first Application
Settings window, the first model workshop visit and Studio's first sheet were
built at click time (221-470 ms before anything showed). This runs that work
earlier, on the GUI thread (Qt widgets live there), as short steps with an
event-loop turn between them, only while Home is idle: no pressed mouse button,
no popup, no modal window, no tour and no recent navigation. Leaving Home
pauses it; the click paths still build anything that is not ready yet.
"""
from __future__ import annotations

import logging
import os
import sys
import time

from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtWidgets import QApplication

log = logging.getLogger(__name__)

STEP_GAP_MS = 16
WAIT_MS = 400
LONG_STEP_MS = 120       # noted in the startup trace, with the line it stopped at
HANDOFF_S = 15.0         # Home's first seconds: other threads load modules, read lists and count words


def _note_long_step(steps, milliseconds) -> None:
    from ..diagnostics.startup_trace import trace
    while True:
        frame = getattr(steps, 'gi_frame', None)
        inner = getattr(steps, 'gi_yieldfrom', None)
        if inner is None and frame is not None and frame.f_code is _meanwhile.__code__:      # it drives two by hand
            inner = frame.f_locals['others' if frame.f_locals.get('waiting') else 'steps']
        if inner is None:
            break
        steps = inner
    trace('HOME_PREPARATION_LONG_STEP', duration_ms=round(milliseconds),
          before=f'{frame.f_code.co_name}:{frame.f_lineno}' if frame is not None else '')


class IdlePreparation(QObject):
    """Drive a generator of GUI-thread steps one event-loop turn at a time."""

    def __init__(self, parent, steps, *, allowed):
        super().__init__(parent)
        self._steps = steps
        self._allowed = allowed
        self.done = False
        self.timings: list[float] = []
        self._pointer = None
        self._pointer_seen = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._step)

    def start(self) -> None:
        if not self.done and not self._timer.isActive():
            self._timer.start(STEP_GAP_MS)

    def _idle(self) -> bool:
        from .startup_warmup import warming
        owner = self.parent()
        if owner is not None and warming(owner):
            # 2026-12-01: under the launch screen the user sees nothing and cannot click: back to back.
            try:
                return QApplication.activeModalWidget() is None and bool(self._allowed())
            except Exception:  # noqa: BLE001
                return False
        if (QApplication.mouseButtons() != Qt.MouseButton.NoButton or QApplication.activePopupWidget()
                or QApplication.activeModalWidget() or _dialog_or_motion()):
            return False
        # 2026-11-19: not while the pointer is moving. A step takes up to 0.3 s on the GUI thread,
        # and a moving pointer is about to click something: preparation waits until it rests.
        from PySide6.QtGui import QCursor
        at = QCursor.pos()
        moved, self._pointer = at != self._pointer, at
        if moved and self._pointer_seen:
            return False
        self._pointer_seen = True
        try:
            return bool(self._allowed())
        except Exception:  # noqa: BLE001 - a closing window is simply not idle
            return False

    def _step(self) -> None:
        if self.done:
            return
        if not self._idle():
            self._timer.start(WAIT_MS)
            return
        began = time.perf_counter()
        try:
            next(self._steps)
        except StopIteration:
            self.done = True
            return
        except Exception:  # noqa: BLE001 - preparation is optional; the click path still works
            log.exception('idle preparation stopped')
            self.done = True
            return
        finally:
            self.timings.append((time.perf_counter() - began) * 1000)
            if self.timings[-1] >= LONG_STEP_MS:
                _note_long_step(self._steps, self.timings[-1])
        from .startup_warmup import warming
        # Under the launch cover, yield to Qt after each completed step.
        # The extra frame gap is only needed when the user can interact.
        self._timer.start(0 if warming(self.parent()) else STEP_GAP_MS)


def _dialog_or_motion() -> bool:
    """A dialog is open (SpringDialog runs its own loop without being modal) or a motion plays.

    2026-11-20 (user: the settings open at a low frame rate, slowly): opened soon after a start,
    the settings grew at 24 fps with 70-110 ms gaps. The main thread was building model workshop
    cards here between the frames (one card a step, ~30 ms each): activeModalWidget() is None
    for these dialogs, so preparation went on under the motion and while the window was open."""
    app = QApplication.instance()
    if app is None:
        return False
    if getattr(app, '_spring_visible_dialogs', None):
        return True
    motion = getattr(app, '_dialog_motion', None)
    try:
        if motion is not None and motion.flying():
            return True
        # 2026-11-27 (user: when Home appears and while 兔白 plays with the page she stutters): a
        # step here held the GUI thread 30-200 ms between her frames. Not while she is in motion.
        from ..design import frame_clock
        if not frame_clock.may_prepare():
            return True
        from ..design import transitions
        return bool(transitions._ACTIVE_FADES)
    except Exception:  # noqa: BLE001 - never stop preparation over a probe
        return False


def window_steps(window):
    """Studio's sheet, then whatever the home-page idle preparation has not done yet."""
    start_opening_modules(window)
    yield from _studio_sheet_steps()
    import threading
    def prepare_workers():
        from ..system.resident_worker import shared_worker
        from ..rendering.ass_compile_actor import warm_compiler
        worker=shared_worker()
        if worker is not None:
            worker.call('twobyteasr.subtitle_rules.qc_process:warm',None,wait=False)
        warm_compiler()
    threading.Thread(target=prepare_workers,daemon=True,name='studio-idle-preparation').start()
    yield
    # The earlier Home runner owns these pages (including their real first
    # layout/paint). Reuse it even if settings finished building first.
    start_pages(window)
    # Independent of the startup readiness gate. Never prolong the launch screen.
    if hasattr(window, '_prepare_idle_studio'):
        from .startup_warmup import warming
        def prepare():
            if not warming(window) and _home_idle(window) and not _dialog_or_motion():
                window._prepare_idle_studio()
            elif (window.built_page('studio') is None and window.isVisible()
                  and window.__dict__.get('_studio_page_building') is None
                  and window.__dict__.get('_studio_entry_pending') is None):
                QTimer.singleShot(750, window, prepare)
        QTimer.singleShot(400, window, prepare)


def hand_over_quickly(window) -> None:
    """While the start's own threads work behind Home, the window gets the interpreter back at once.

    2026-12-23: the recognition modules, the word counts and the pictures load on threads for the first
    seconds. Every time the window's thread had given the interpreter away it waited for a whole system
    tick (up to 16 ms) to get it back, dozens of times in a row: 0.15-0.3 s without an answer that no
    single line of code explains. The workbench has asked for a short handover since 2026-10-22
    (``studio.gui_thread_handoff``); Home's first seconds ask for the same, then it ends by itself.
    """
    from ..studio.gui_thread_handoff import GuiThreadHandoff
    if window.__dict__.get('_startup_handoff') is not None:
        return
    handoff = window._startup_handoff = GuiThreadHandoff()
    handoff.acquire()
    QTimer.singleShot(int(HANDOFF_S * 1000), window, handoff.release)


def _meanwhile(steps, others):
    """``steps``; whenever they only wait for a worker (they yield True), one of ``others`` runs instead."""
    for waiting in steps:
        if waiting:
            next(others, None)
        yield


def page_steps(window):
    """The model workshop, the term library and the recognition history, complete while hidden.

    2026-11-19 (user: going to a page flashes two or three times before it is there): a first
    visit built the page in front of the user (placeholders, then half, then all). The pages are
    built here, soon after startup and before Studio's modules, down to the last model card, so a
    visit finds a finished page. A visit before this is done waits behind the old page's picture
    (``design.transitions.PageHold``) instead of showing the stages.
    """
    # 2026-12-23: Home's biggest card opens this one, and it was prepared after the history and the AI form.
    yield from _picker_steps(window, ('primary',))
    yield from _history_steps(window)
    if not window._recognition_page_deferred and window.__dict__.get('_ai_form_window') is None:
        form = window._prepare_ai_form_window()
        yield                                      # building it and dressing it: a turn each (235 ms together)
        from shiboken6 import isValid
        if isValid(form):
            form.ensurePolished()
        yield
    yield from _workshop_steps(window)             # the longest first visit of all without it
    # 2026-12-23: the term library came last, six seconds after Home, and then waited for its counts with
    # nothing else going on: a visit before that waited in front of the user (0.5-0.9 s).
    others = _picker_and_settings_steps(window)
    yield from _meanwhile(_term_library_steps(window), others)
    yield from others


def _picker_and_settings_steps(window):
    from .application_settings import prepare_application_settings_steps
    yield from _picker_steps(window, ('primary', 'timeline', 'review'))
    yield from prepare_application_settings_steps(window)


def _picker_steps(window, roles):
    """The model pickers with every card, so that an opening shows real cards in its first frame."""
    if window._recognition_page_deferred or window._modal_host.isVisible():
        return
    if 'twobyteasr.local_models.model_workshop' not in sys.modules:
        from .studio_module_preload import import_module
        import_module('twobyteasr.local_models.model_workshop')
        yield
    if window.built_page('workshop') is None:
        window.workshop_page               # the first model picker needs it; alone it is half as long
        yield
    for role in roles:
        picker, _created = window._prepare_model_picker(role)
        picker.ensurePolished()
        yield
        # No card constructors or skeleton fade competing with the real opening.
        for card in picker.cards.values():
            if picker.isVisible():
                break
            if getattr(card, '_card', True) is None:
                card.materialize()
                yield


def _studio_sheet_steps():
    # Cached per theme. Its first build writes the control icons and loads the
    # loading font (about 0.1 s) while Studio's construction step waited on it.
    from ..design.studio_theme import build_studio_qss
    build_studio_qss()
    yield


def _workshop_steps(window):
    page = window.built_page('workshop')
    if page is None:
        page = window.workshop_page   # constructing it starts its background status check
        yield
    yield from page.prepare_hidden_steps()
    yield from presize_hidden_page(page)
    # Every model card, not only the first ones: left for the visit they were built in front of
    # the user behind a grey placeholder list (about a second). One card a turn; the layout pass
    # for all of them is paid here (presize), not by a later click.
    viewport = getattr(page, '_card_viewport', None)
    built = False
    for card in list((getattr(viewport, 'cards', None) or {}).values()):
        if page.isVisible():
            return
        if getattr(card, '_card', True) is None:
            card.materialize()
            built = True
            yield
    if built:
        yield from presize_hidden_page(page)
    yield from prerender_hidden_page(window, page)


HISTORY_MODULES = ('twobyteasr.recognition.recognition_history',)


def _history_steps(window):
    # Built on the first visit until 2026-11-19 (its module, the page and the first read of the
    # reports). The reports are read in its own thread; the cards come with the first showing.
    if window.built_page('history') is None:
        # 2026-12-23: loading its module and building the page were one piece of 200 ms, the first
        # thing the pointer met after Home. Both are turns of their own.
        from .studio_module_preload import import_module
        for name in HISTORY_MODULES:
            import_module(name)
            yield
        if window.built_page('history') is None:
            window._construct_lazy_page('history')
            yield
    page = window.built_page('history')
    if page is not None:
        yield from presize_hidden_page(page)
        yield from prerender_hidden_page(window, page)


def _term_library_steps(window):
    # 2026-11-18: its first visit imported the glossary modules and built the
    # library after the switch (320-530 ms); see TermLibraryPage.prepare_hidden_steps.
    if 'twobyteasr.glossary.main_ui_glossary' not in sys.modules:
        from .studio_module_preload import import_module
        import_module('twobyteasr.glossary.main_ui_glossary')
        yield
    prepare = getattr(getattr(window, 'term_library_page', None), 'prepare_hidden_steps', None)
    if prepare is not None:
        yield from prepare()
        yield from presize_hidden_page(window.term_library_page)
        yield from prerender_hidden_page(window, window.term_library_page)


def presize_hidden_page(page):
    """Lay a prepared page out at the size the page stack will give it.

    A hidden stack page keeps its old geometry (QStackedLayout sizes only the
    current page), so the first switch resized and laid out the whole page
    inside the click. Done here, the switch finds the layout already current
    unless the window was resized since.
    """
    from shiboken6 import isValid
    stack = page.parentWidget() if isValid(page) else None
    if stack is None or page.isVisible() or stack.contentsRect().isEmpty():
        return
    page.setGeometry(future_page_rect(page, stack))
    layout = page.layout()
    if layout is not None:
        yield
        if isValid(page) and not page.isVisible():
            layout.activate()


def future_page_rect(page, stack):
    """The rectangle ``page`` will have when shown. Home's start bar under the page stack is
    hidden on every other page, and the stack then grows by its height (2026-11-19: prepared at
    Home's height, a page was laid out and drawn again at its real size on the first visit)."""
    rect = stack.contentsRect()
    window = page.window()
    bar = getattr(window, 'bottom_bar', None)
    try:
        if (bar is not None and bar.isVisible() and page is not getattr(window, 'settings_scroll', None)
                and bar.parentWidget() is stack.parentWidget()):
            layout = getattr(window, 'content_layout', None)
            rect.setHeight(rect.height() + bar.height() + (layout.spacing() if layout is not None else 0))
            room = getattr(window, '_page_margins', None)
            if layout is not None and callable(room):
                # 2026-12-21: Home's margins are smaller, so a page was prepared 7 px too high and
                # laid out again on its first visit.
                now, (left, top, right, bottom) = layout.contentsMargins(), room(page)
                rect.setWidth(rect.width() + now.left() + now.right() - left - right)
                rect.setHeight(rect.height() + now.top() + now.bottom() - top - bottom)
    except RuntimeError:
        pass
    return rect


def prerender_hidden_page(window, page):
    """Do once, hidden, what a page's first showing does: the interface language and zoom are put
    on it, every widget is polished and it is drawn once into a picture nobody sees (2026-11-19).

    User (2026-11-19): going to the model workshop or the term library stalls first, so the motion
    after it is not felt at all. Recorded, a first visit kept the old page 0.3-0.5 s: the language
    pass of the switch, the layout of widgets shown for the first time and the first drawing of
    every widget (text layout, icons, style rules), all on the click. A second visit took 0.1 s.
    After this, a first visit costs what a second one does.
    """
    from shiboken6 import isValid
    if not isValid(page) or page.isVisible() or os.environ.get('TWOBYTEASR_PAGE_PRERENDER', '1') == '0':
        return
    prepare = getattr(window, '_prepare_page_presentation', None)
    if callable(prepare):
        prepare(page)
        yield
    if not isValid(page) or page.isVisible():
        return
    page.ensurePolished()
    layout = page.layout()
    if layout is not None:
        layout.activate()
    yield
    if not isValid(page) or page.isVisible() or page.width() < 2 or page.height() < 2:
        return
    # Its own last layout passes (2026-12-21), a turn each where the page can (2026-12-23).
    steps, settle = getattr(page, 'settle_hidden_steps', None), getattr(page, 'settle_hidden_page', None)
    if callable(steps) or callable(settle):
        if callable(steps):
            yield from steps()
        else:
            settle()
        yield
        if not isValid(page) or page.isVisible():
            return
    from PySide6.QtGui import QPixmap
    ratio = page.devicePixelRatioF() or 1.0
    picture = QPixmap(max(1, round(page.width() * ratio)), max(1, round(page.height() * ratio)))
    picture.setDevicePixelRatio(ratio)
    picture.fill(Qt.GlobalColor.transparent)
    page.render(picture)


def _home_idle(window) -> bool:
    # _studio_idle_allowed also says yes while a Studio entry is queued (its
    # module preload must go on); preparation must not compete with it.
    if (window.__dict__.get('_studio_entry_pending') is not None
            or (window.__dict__.get('_studio_page_building') is not None
                and not window.__dict__.get('_idle_studio_build'))):
        return False
    return bool(window._studio_idle_allowed())


def start_pages(window) -> IdlePreparation:
    """Start building the pages (once per window), soon after the window is up."""
    runner = window.__dict__.get('_page_preparation')
    if runner is None:
        owner = window if isinstance(window, QObject) else None
        runner = window._page_preparation = IdlePreparation(
            owner, page_steps(window), allowed=lambda: _home_idle(window))
    runner.start()
    return runner


def _opening_module_steps():
    from .studio_module_preload import EDITING_MODULES, OPENING_MODULES, import_module
    for name in (*OPENING_MODULES, *EDITING_MODULES):
        if f'twobyteasr.{name}' not in sys.modules:
            import_module(f'twobyteasr.{name}')
            yield


def _library_idle(window) -> bool:
    """The project library is on screen and nothing is being opened."""
    page = window.built_page('studio')
    return (page is not None and window.pages.currentWidget() is page and page.project is None
            and not getattr(page, '_project_opening_path', '')
            and not getattr(getattr(page, '_readiness', None), 'active', False)
            and time.perf_counter() >= window.__dict__.get('_interaction_busy_until', 0))


def _editor_idle(window) -> bool:
    """A project is open, stands still, and nobody has touched it for a moment."""
    from ..playback.playback_gc_budget import recent_gui_interaction
    page = window.built_page('studio')
    return (page is not None and window.pages.currentWidget() is page and page.project is not None
            and not getattr(page, '_project_opening_path', '')
            and not getattr(getattr(page, '_readiness', None), 'active', False)
            and bool(getattr(page.video, '_paused', False)) and not recent_gui_interaction(.6))


def prepare_artwork(window, page):
    """Warm one part of a layer card at a time, only after the editor is ready and quiet."""
    from .studio_module_preload import import_module
    from ..studio.studio_workspace import prepare_artwork_cards

    def steps():
        for module in ('studio.text_card', 'studio.text_canvas_editor', 'studio.shape_card', 'studio.shape_pen_editor'):
            import_module('twobyteasr.' + module)
            yield
        yield from prepare_artwork_cards(page)

    def allowed():
        return (not page._close_requested and window.built_page('studio') is page
                and not getattr(window.__dict__.get('_studio_loading_session'), 'active', False)
                and _editor_idle(window))

    runner = page._artwork_preparation = IdlePreparation(page, steps(), allowed=allowed)
    runner.start()


def start_opening_modules(window) -> IdlePreparation:
    """Load what the first opening of a project and the first edits need, wherever the window rests."""
    runner = window.__dict__.get('_opening_modules')
    if runner is None:
        owner = window if isinstance(window, QObject) else None
        runner = window._opening_modules = IdlePreparation(
            owner, _opening_module_steps(),
            allowed=lambda: _home_idle(window) or _library_idle(window) or _editor_idle(window))
    runner.start()
    return runner


def start(window) -> IdlePreparation:
    """Start (once per window) after Studio's modules have been preloaded."""
    runner = window.__dict__.get('_idle_preparation')
    if runner is None:
        owner = window if isinstance(window, QObject) else None
        runner = window._idle_preparation = IdlePreparation(
            owner, window_steps(window), allowed=lambda: _home_idle(window))
    runner.start()
    return runner
