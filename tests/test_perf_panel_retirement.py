"""Only completed inspector bindings can be retired during a switch."""
from types import SimpleNamespace
import gc
import weakref

import pytest

from twobyteasr.studio.studio_ui import SubtitleStudioPage


class Document:
    pass


def panel(doc):
    return SimpleNamespace(
        project=doc,
        translation_text=SimpleNamespace(binding=(doc, 'same', 'en'), dirty=False,
                                         composing=False, loading=False),
        style_controller=SimpleNamespace(_control_baseline={'project': doc, 'edited_fields': set()},
                                         _edit_draft=None),
    )


@pytest.mark.parametrize('which', ['translation', 'style', 'both'])
def test_hidden_panels_release_finished_project(which):
    old = Document()
    ref = weakref.ref(old)
    page = panel(old)
    if which == 'translation':
        page.style_controller._control_baseline = None
    if which == 'style':
        page.translation_text.binding = None
    SubtitleStudioPage._retire_project_panels(page)
    page.project = Document()
    del old
    gc.collect()
    assert ref() is None


@pytest.mark.parametrize('state', ['dirty', 'composing', 'loading', 'other'])
def test_retiring_page_cannot_commit_or_discard_a_draft(state):
    page = panel(Document())
    editor = page.translation_text
    if state == 'other':
        editor.binding = (Document(), 'same', 'en')
    else:
        setattr(editor, state, True)
    expected = editor.binding
    SubtitleStudioPage._retire_project_panels(page)
    assert editor.binding is expected


@pytest.mark.parametrize('state', ['draft', 'edited', 'other'])
def test_only_finished_style_snapshot_is_retired(state):
    page = panel(Document())
    ctrl = page.style_controller
    expected = ctrl._control_baseline
    if state == 'draft':
        ctrl._edit_draft = {'project': page.project}
    elif state == 'edited':
        expected['edited_fields'].add('font')
    else:
        expected['project'] = Document()
    SubtitleStudioPage._retire_project_panels(page)
    assert ctrl._control_baseline is expected
