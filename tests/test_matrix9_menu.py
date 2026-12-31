"""Trigger every Studio AI QAction against an offline, instrumented destination.

Covers menu wiring, selection and dispatch. No provider or model is run here.
"""
import os
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QApplication, QInputDialog, QMenu, QPushButton, QWidget

from twobyteasr.media import vocal_enhancement
from twobyteasr.projects.project_range import set_range
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.studio import (lively_marks, studio_ai_menu, studio_lyrics_alignment,
                              studio_range_recognition, studio_reasr_batch, visual_context_ui)


class Page(QWidget):
    glossary_proofread_requested = Signal()


@pytest.fixture
def menu(monkeypatch):
    app = QApplication.instance() or QApplication([])
    page = Page()
    page.project = SubtitleProject(StudioMedia('fixture.mp4', duration_ms=9000),
                                  cues=[StudioCue('first', 0, 3000, 'a'),
                                        StudioCue('inside', 4000, 5000, 'b'),
                                        StudioCue('last', 5200, 7500, 'c')])
    page.project.validate()
    set_range(page.project, 2000, 6000)
    page.selected_cue_id = 'inside'
    page.timeline = SimpleNamespace(locked_speakers=set())
    page.cue_controller = SimpleNamespace(current_cue_id=lambda: 'inside')
    page.selected_cue_ids = lambda: ['first', 'inside']
    calls = []
    page.glossary_proofread_requested.connect(lambda: calls.append('proofread'))
    page._open_ai_cleanup = lambda: calls.append('cleanup')
    page._smart_align_selected = lambda: calls.append('align selection')
    page._open_translation_dialog = lambda scope, auto_start=False: calls.append(('translate', scope, auto_start))
    page.run_sentence_refine = lambda whole_project: calls.append(('split', whole_project))
    page._open_api_setup_guide = lambda vendor, step: calls.append((vendor, step))
    for name in ('ai_optimize_button', 'smart_align_button', 'reasr_button'):
        button = QPushButton(page)
        button.clicked.connect(lambda checked=False, key=name: calls.append(key))
        setattr(page, name, button)

    def record(_page, cue_ids=(), *, speaker=False, voice_mode='off'):
        calls.append(('recognize', tuple(cue_ids), speaker, voice_mode))

    monkeypatch.setattr(studio_reasr_batch, 'start', record)
    monkeypatch.setattr(studio_lyrics_alignment, 'show', lambda _: calls.append('lyrics'))
    monkeypatch.setattr(studio_range_recognition, 'open_range_recognition', lambda _: calls.append('range'))
    monkeypatch.setattr(studio_range_recognition, 'range_state', lambda _: ('', (2000, 6000)))
    monkeypatch.setattr(lively_marks, 'run_lively_marks', lambda _, selected=False: calls.append(('marks', selected)))
    monkeypatch.setattr(visual_context_ui, 'open_visual_panel', lambda _, mode: calls.append(('vision', mode)))
    monkeypatch.setattr(visual_context_ui, 'nex_readiness', lambda: (False, 'offline'))
    monkeypatch.setattr(vocal_enhancement, 'assets_present', lambda: True)
    monkeypatch.setattr('twobyteasr.system.runtime_registry.resolve_runtime_python', lambda _: 'offline')

    def cancel_install(_page, title, prompt, choices, *args):
        calls.append(('cancel', len(choices)))
        return '', False

    monkeypatch.setattr(QInputDialog, 'getItem', cancel_install)
    page.menu = QMenu(page)
    studio_ai_menu.build_ai_menu(page, page.menu)
    try:
        yield page, calls
    finally:
        page.close()
        app.processEvents()


@pytest.mark.parametrize('name,expected', [
    ('cue_proofread_action', 'proofread'),
    ('cue_cleanup_action', 'cleanup'),
    ('ai_refine_project_action', ('split', True)),
    ('ai_translate_project_action', ('translate', 'all', False)),
    ('ai_lively_marks_action', ('marks', False)),
    ('ai_visual_ocr_action', ('vision', 'ocr')),
    ('ai_visual_nex_action', ('vision', 'nex')),
    ('ai_visual_moss_setup_action', ('mosi_moss_pro', 'asr')),
    ('ai_visual_search_action', ('vision', 'search')),
    ('ai_optimize_action', 'ai_optimize_button'),
    ('ai_smart_align_action', 'smart_align_button'),
    ('ai_smart_align_selection_action', 'align selection'),
    ('ai_reasr_action', 'reasr_button'),
    ('ai_reasr_selection_action', ('recognize', ('first', 'inside'), False, 'off')),
    ('ai_reasr_enhanced_action', ('recognize', ('first', 'inside'), False, 'prefer')),
    ('ai_reasr_auto_audio_action', ('recognize', ('first', 'inside'), False, 'auto')),
    ('ai_reasr_speaker_action', ('recognize', (), True, 'off')),
    ('ai_refine_selection_action', ('split', False)),
    ('ai_translate_selected_action', ('translate', 'selected', False)),
    ('ai_lively_marks_selected_action', ('marks', True)),
    ('ai_range_reasr_action', 'range'),
    ('ai_range_reasr_suggestions_action', ('recognize', ('inside',), False, 'off')),
    ('ai_lyrics_alignment_action', 'lyrics'),
    ('ai_audio_setup_action', ('cancel', 4 if os.name == 'nt' else 1)),
], ids=lambda value: value if isinstance(value, str) else None)
def test_menu_route(menu, name, expected):
    page, calls = menu
    action = getattr(page, name)
    assert action in page.menu.actions() and action.isEnabled()
    action.trigger()
    assert calls == [expected]
    # The legacy QAction is retained for automation. Also exercise the current
    # left panel and its variant menu, which users actually open.
    from twobyteasr.studio import ai_actions as catalog
    from twobyteasr.studio.ai_actions_page import AiActionsPage, variants_menu

    routes = {
        'cue_proofread_action': ('project', 'proofread'),
        'cue_cleanup_action': ('project', 'cleanup'),
        'ai_refine_project_action': ('project', 'refine'),
        'ai_translate_project_action': ('project', 'translate'),
        'ai_lively_marks_action': ('project', 'lively'),
        'ai_visual_ocr_action': ('project', 'visual_ocr'),
        'ai_visual_nex_action': ('project', 'visual_nex'),
        'ai_visual_search_action': ('project', 'visual_search'),
        'ai_optimize_action': ('selected', 'design'),
        'ai_smart_align_selection_action': ('selected', 'smart_align'),
        'ai_reasr_selection_action': ('selected', 'reasr'),
        'ai_refine_selection_action': ('selected', 'refine'),
        'ai_translate_selected_action': ('selected', 'translate'),
        'ai_lively_marks_selected_action': ('selected', 'lively'),
        'ai_range_reasr_suggestions_action': ('inout', 'reasr'),
        'ai_lyrics_alignment_action': ('inout', 'lyrics'),
    }
    variants = ['ai_reasr_action', 'ai_reasr_enhanced_action', 'ai_reasr_auto_audio_action',
                'ai_reasr_speaker_action', 'ai_range_reasr_action', 'ai_audio_setup_action']
    calls.clear()
    if name in routes:
        scope, action_id = routes[name]
        panel = AiActionsPage(page, page)
        panel.set_scope(scope)
        assert panel.rows[action_id].isEnabled()
        assert panel.run(action_id)
        assert calls == [expected]
    elif name in variants:
        more = variants_menu(page, catalog.BY_ID['reasr'], page)
        row = more.actions()[variants.index(name)]
        assert row.isEnabled()
        row.trigger()
        assert calls == [expected]
    else:
        assert name in ('ai_visual_moss_setup_action', 'ai_smart_align_action')
    assert [c.text for c in page.project.cues] == ['a', 'b', 'c']


def test_missing_enhancement_and_selection(menu, monkeypatch):
    page, calls = menu
    monkeypatch.setattr(vocal_enhancement, 'assets_present', lambda: False)
    page.menu.aboutToShow.emit()
    assert not page.ai_reasr_enhanced_action.isEnabled()
    assert not page.ai_reasr_auto_audio_action.isEnabled()
    assert page.ai_reasr_selection_action.isEnabled()
    page.selected_cue_ids = lambda: []
    page.menu.aboutToShow.emit()
    for name in ('refine_selection', 'translate_selected', 'smart_align_selection', 'reasr_selection',
                 'lively_marks_selected'):
        action = getattr(page, 'ai_' + name + '_action')
        assert not action.isEnabled()
        action.trigger()
    assert calls == []
