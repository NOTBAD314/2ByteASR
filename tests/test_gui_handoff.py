"""Regression tests for the real page stack, nested inspector and loading handoff."""
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication, QPushButton, QStackedWidget, QWidget

from twobyteasr.design import frame_clock, press_motion, transitions


@pytest.fixture
def app(monkeypatch):
    application = QApplication.instance() or QApplication([])
    monkeypatch.setattr(transitions, 'enabled', lambda: True)
    yield application
    transitions.end_all()


def test_live_home_is_never_an_incoming_snapshot_even_when_reversed(app, monkeypatch):
    stack = QStackedWidget()
    stack.resize(730, 411)
    stack.addWidget(QWidget())
    stack.addWidget(QWidget())
    stack.show()
    app.processEvents()
    try:
        old = stack.grab()
        stack.setCurrentIndex(1)
        motion = transitions.PageMotion(-1)
        motion.reveal_live = True
        called = []
        monkeypatch.setattr(motion, 'capture', lambda _: called.append(True))
        hold = transitions.start_page_hold(stack, old, immediate=True, motion=lambda: motion)
        app.processEvents()
        assert not called and hold.new is None and hold.isVisible()
        hold.paint_clock.elapsed_ms = motion.total_ms / 2
        hold._tick()
        assert 0 < hold.x() < stack.width()
        assert stack.currentWidget().geometry() == stack.contentsRect()
        assert transitions.capture_region(stack) is not None
        assert hold._done and not hold.isVisible() and hold not in transitions._ACTIVE_FADES
        hold = transitions.start_page_hold(stack, old, immediate=True, motion=lambda: motion)
        stack.resize(779, 415)
        assert hold._done and not hold.isVisible()
    finally:
        stack.close()


def test_descendant_tool_stack_never_captures_or_runs_a_button_effect(app, monkeypatch):
    owner = QWidget()
    panel = QWidget(owner)
    panel.setProperty('instantToolPages', True)
    stack = QStackedWidget(panel)
    button = QPushButton('A')
    stack.addWidget(button)
    stack.addWidget(QWidget())
    owner.show()
    app.processEvents()
    try:
        listener = transitions.StackFades(app)
        called = []
        monkeypatch.setattr(transitions, 'capture_region', lambda *a, **k: called.append(True))
        listener.on_event(button, QEvent(QEvent.Hide))
        assert not called and not listener._pending and not press_motion.eligible(button)
        panel.setProperty('instantToolPages', False)
        listener.on_event(button, QEvent(QEvent.Hide))
        assert called
    finally:
        owner.close()


def test_unfinished_studio_resumes_only_its_own_instance(app):
    from twobyteasr.app.ui import MainWindow
    calls = []
    page = SimpleNamespace(finish_workspace_construction=lambda: calls.append('finish'))
    host = SimpleNamespace(_idle_studio_build=True, _studio_page_building=page,
                           _studio_construction_finished=lambda: calls.append('attach'),
                           built_page=lambda name: page)
    assert MainWindow._build_lazy_page(host, 'studio') is page
    assert calls == ['finish', 'attach'] and not host._idle_studio_build
    host._studio_construction_discarding = host._idle_studio_build = True
    with pytest.raises(RuntimeError):
        MainWindow._build_lazy_page(host, 'studio')
    assert calls == ['finish', 'attach']


def test_long_mascot_errand_yields_to_idle_preparation_but_dialog_still_blocks(app, monkeypatch):
    monkeypatch.setattr(frame_clock, '_hold_until', 0)
    monkeypatch.setattr(frame_clock, '_master', None)
    pet = frame_clock.FrameTimer(app, motion=True)
    dialog = frame_clock.FrameTimer(app, motion=True)
    try:
        pet.autonomous = True
        pet.start()
        assert not frame_clock.may_prepare()
        pet.background_after = 0
        assert frame_clock.may_prepare() and frame_clock.motion_active()
        dialog.start()
        assert not frame_clock.may_prepare()
    finally:
        pet.stop()
        dialog.stop()


def test_transform_parent_chapters_and_nested_tool_reuse(app):
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    page = SubtitleStudioPage()
    try:
        transform = page.caption_transform_panel
        layout = transform.parentWidget().layout()
        assert 0 < layout.indexOf(transform) < layout.indexOf(page.parent_card.card)
        assert layout.indexOf(page.chapter_bar_card) == layout.count() - 2  # before stretch
        assert page.chapter_bar_card.is_expanded()
        assert page.context_panel.property('instantToolPages')
        pages = [page.context_drawer.widget(i) for i in range(page.context_drawer.count())]
        for i in (3, 1, 3, 1, 3):
            page.context_tools.buttons[i].click()
            assert page.context_drawer.currentWidget() is pages[i]
            assert page.context_tools.buttons[i].isChecked()
        page._collapse_context_panel()
        assert page.context_panel.isHidden()
        page._show_context_panel_now(True)
        assert not page.context_panel.isHidden()
        assert page.context_drawer.currentWidget() is pages[3]
    finally:
        page.close_page()
        page.deleteLater()


@pytest.mark.parametrize('ratio', [1., 1.25, 1.5, 1.75, 2.])
def test_fractional_crops_share_one_physical_edge(ratio):
    from PySide6.QtCore import QRect
    first = transitions._pixel_rect(QRect(17, 3, 115, 222), ratio)
    second = transitions._pixel_rect(QRect(132, 3, 111, 222), ratio)
    whole = transitions._pixel_rect(QRect(17, 3, 226, 222), ratio)
    assert first.right() + 1 == second.left()
    assert first.united(second) == whole


def test_failed_previous_save_preserves_old_mode_and_navigation():
    from twobyteasr.app.ui import MainWindow
    from twobyteasr.glossary.glossary_proofread import GlossaryProofreadPage
    review = SimpleNamespace(_save_to_result=True, settle_writes=lambda: False)
    review.open_task = lambda *a, **kw: GlossaryProofreadPage.open_task(review, *a, **kw)
    project = object()
    studio = SimpleNamespace(session=SimpleNamespace(project=project))
    host = SimpleNamespace(_ensure_proofread_surface=lambda: review, _glossary_proofread_return='original')
    MainWindow._show_glossary_proofread(host, 'current', project, studio=studio)
    assert review._save_to_result and host._glossary_proofread_return == 'original'


def test_video_summary_reuse_requires_published_root_and_complete_measurement(monkeypatch):
    from twobyteasr.caption_style import layer_geometry
    from twobyteasr.caption_style.caption_transform_panel import CaptionTransformPanel
    from twobyteasr.projects import document_read
    project, roots, calls = object(), [object()], []
    cache = layer_geometry.LayerGeometry()
    cache.bind(project)
    cache.usable = lambda _: True
    cache.summary = lambda *a, **k: ({'position_x': len(calls)}, set())
    cache.missing = lambda *a, **k: False
    panel = SimpleNamespace(page=SimpleNamespace(project=project), _shown_summary=None)
    monkeypatch.setattr(layer_geometry, 'geometry_of', lambda _: cache)
    monkeypatch.setattr(document_read, 'published_root', lambda _: roots[0])
    monkeypatch.setattr(document_read, 'read_selected', lambda _, ids: calls.append(ids) or [])

    def read(scope='all'):
        return CaptionTransformPanel._large_geometry_summary(
            panel, scope, [SimpleNamespace(id='cue')], 'original', None)

    assert read() == read()
    assert len(calls) == 1
    read('selected')
    roots[0] = object()
    read('selected')
    cache.clear()
    read('selected')
    assert len(calls) == 4
    roots[0] = None
    read('selected')
    read('selected')
    assert len(calls) == 6
