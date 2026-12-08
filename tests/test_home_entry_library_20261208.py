"""Home's 「字幕工作台」 goes to the project library (2026-12-08).

User: 进入工程 → 返回首页 → 再点进入工作台 reopened the last project instead
of the library. Entries without a project (top bar, the card's button, the
shortcut) now show the library; unsaved changes are asked about first; an
entry that names a project still opens it. Also the three buttons beside a
loaded source get their own compact style.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest


@pytest.fixture
def home(monkeypatch):
    from twobyteasr.projects import studio_save
    monkeypatch.setattr(studio_save, 'defer_navigation_until_saved', lambda *a, **k: False)
    monkeypatch.setattr(studio_save, 'cancel_navigation_after_save', lambda *a, **k: None)
    calls = []
    answers = {'confirm': True}

    def confirm(action, **kwargs):
        calls.append(('confirm', action))
        return answers['confirm']

    def hub(*, skip_dirty_guard=False):
        calls.append(('hub', skip_dirty_guard))
        studio.project = None
        return True
    studio = SimpleNamespace(project=object(), _recognition_running=False, show_project_hub=hub,
                             project_controller=SimpleNamespace(dirty_guard=SimpleNamespace(confirm=confirm)),
                             _studio_trace=lambda *a, **k: None, session=SimpleNamespace(project_path=None))
    window = SimpleNamespace(built_page=lambda name: studio, studio_page=studio, glossary_proofread_page=None,
                             _open_subtitle_studio=lambda path, **k: calls.append(('open', path)))
    return window, studio, calls, answers


def _enter(window, *args, **kwargs):
    from twobyteasr.app.ui import MainWindow
    return MainWindow.open_studio_project(window, *args, **kwargs)


def test_home_entry_closes_the_retained_project_and_shows_the_library(home):
    window, studio, calls, _answers = home
    _enter(window, source='header', library=True)
    assert calls == [('confirm', '关闭当前工程'), ('hub', True), ('open', None)]
    assert studio.project is None


def test_unsaved_changes_cancelled_keeps_the_project_and_stays_on_home(home):
    window, studio, calls, answers = home
    answers['confirm'] = False
    _enter(window, library=True)
    assert calls == [('confirm', '关闭当前工程')] and studio.project is not None


def test_a_named_project_still_opens_that_project(home):
    window, studio, calls, _answers = home
    _enter(window, 'C:/work/a.2byteproj', library=True)   # 继续编辑 / 最近工程
    assert calls == [('open', 'C:/work/a.2byteproj')] and studio.project is not None


def test_internal_entries_without_library_keep_the_open_project(home):
    window, studio, calls, _answers = home
    _enter(window)   # e.g. search, a dropped file's hand-over
    assert calls == [('open', None)] and studio.project is not None


def test_a_project_waiting_for_its_recognition_is_not_closed(home):
    window, studio, calls, _answers = home
    studio._recognition_running = True
    _enter(window, library=True)
    assert calls == [('open', None)] and studio.project is not None


@pytest.mark.parametrize('theme_key', ['warm', 'midnight'])
def test_loaded_source_buttons_have_their_own_compact_style(theme_key):
    from twobyteasr.design.home_qss import build_home_qss, design_a_tones
    from twobyteasr.design.ui_theme import THEMES
    theme = THEMES[theme_key]
    sheet = build_home_qss(theme)
    row = 'QFrame#mediaRow[empty="false"] QPushButton#softAction'
    tones = design_a_tones(theme)
    assert f'{row}[mediaAction] {{ min-height: 34px; max-height: 34px; border-radius: 17px;' in sheet   # 36 px with its edge
    primary = sheet.split(f'{row}[mediaAction="primary"] {{ background: ')[1].split(';')[0]
    assert f'{row}[mediaAction="primary"] {{ background: {primary}; color: {theme.accent_text};' in sheet
    assert f'{row}[mediaAction="quiet"] {{ background: {tones["quiet"]}; color: {theme.text_secondary};' in sheet
    assert primary not in (tones['quiet'], tones['nav'])   # 字幕工作台 stands out from the other two
    # The empty drop zone's large button is untouched.
    assert 'QFrame#mediaRow QPushButton#softAction[heroAction="true"] { border-radius: 22px; padding: 0 26px; font-size: 15px; }' in sheet
    assert sheet.index(f'{row}[mediaAction]') > sheet.index('QFrame#mediaRow QPushButton#softAction { min-height: 44px;')
