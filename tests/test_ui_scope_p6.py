"""A complete selection changes the cost of the inspector, never its target."""
from dataclasses import replace
from types import SimpleNamespace as NS

import pytest

from tests.test_query_projection_p5 import movie
from twobyteasr.caption_style.scope_faces import ScopeFaces
from twobyteasr.projects.document_read import published_root
from twobyteasr.projects.save_ownership import bind_studio_reader, own_loaded_project
from twobyteasr.projects.studio_project import SubtitleProject
from twobyteasr.studio import presentation_scope as scopes
from twobyteasr.timeline.selection_scope import SelectionScope


def page_for(monkeypatch, other=False):
    monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', '1')
    monkeypatch.setenv('TWOBYTE_SUBTITLE_INDEX', '1')
    data = movie(256)
    data.pop('asr_evidence')
    data['studio_state']['caption_timeline'] = {'version': 1, 'instances': {}}
    for i, cue in enumerate(data['cues']):
        cue.pop('evidence_refs')
        if other:
            cue['speaker_id'] = 'S00'
        if i % 37 == 0:
            cue['appearance_override'] = {'original': {'font_size': 48 + i % 3}}
    p = SubtitleProject.from_dict(data)
    own_loaded_project(p)
    bind_studio_reader(p)
    return NS(project=p, selected_cue_id='c1', timeline=NS(locked_speakers=set()),
              selection_model=NS(scope=SelectionScope.explicit(['c1', 'c2'], 'c1')))


def test_full_selection_preserves_face_order_representatives_and_keys(monkeypatch):
    page = page_for(monkeypatch)
    root = published_root(page.project)
    scope = scopes.capture_scope(page, scope='all', layer='original')
    chosen = scopes.selection_face_ids(page, root, scope)
    assert chosen is None
    faces = ScopeFaces()
    first = list(faces.each(root.tree, chosen, ('original',), {}))
    assert first == list(faces.each(root.tree, set(scope.cue_ids), ('original',), {}))
    assert first and len({key for _, _, key in first}) > 1
    # A subsequent partial selection still uses the existing per-leaf membership.
    partial = set(scope.cue_ids[::11])
    result = list(faces.each(root.tree, partial, ('original',), {}))
    assert all(row.id in partial for row, _, _ in result)
    assert result == list(ScopeFaces().each(root.tree, partial, ('original',), {}))
    with pytest.raises(ValueError):
        list(faces.each(root.tree, None, ('translation',), {}))


@pytest.mark.parametrize('reason', ['all_ids', 'other', 'locked', 'scope', 'layer', 'copy',
                                    'disabled', 'index_off', 'replaced_root', 'id_injection'])
def test_partial_or_stale_selection_must_use_explicit_targets(monkeypatch, reason):
    page = page_for(monkeypatch)
    root = published_root(page.project)
    if reason == 'locked':
        page.timeline.locked_speakers = {'B'}
    keys = [k for k, _ in root.identities()] if reason == 'all_ids' else None
    scope = scopes.capture_scope(page, ids=keys,
        scope='selected' if reason == 'scope' else 'all',
        layer='group' if reason == 'layer' else 'original')
    if reason == 'other':
        page = page_for(monkeypatch, other=True)
        scopes.capture_scope(page, scope='all', layer='original')
    if reason == 'replaced_root':
        root = published_root(page_for(monkeypatch, other=True).project)
    if reason == 'copy':
        scope = replace(scope)
    if reason == 'id_injection':
        scope = replace(scope, cue_ids=scope.cue_ids[1:] + ('foreign',))
    if reason == 'disabled':
        monkeypatch.setenv('TWOBYTE_SELECTION_SCOPE', '0')
    if reason == 'index_off':
        monkeypatch.setenv('TWOBYTE_SUBTITLE_INDEX', '0')
    assert scopes.selection_face_ids(page, root, scope) == set(scope.cue_ids)
    if reason == 'locked':
        assert scope.locked_ids and scope.cue_ids


@pytest.mark.parametrize('selection', [False, True])
def test_only_inspector_selection_refresh_may_skip_the_full_set(monkeypatch, selection):
    from twobyteasr.caption_style.studio_style_controller import StudioStyleController
    page = page_for(monkeypatch)
    page.style_scope = NS(currentData=lambda: 'all')
    page.style_layer = NS(currentData=lambda: 'original')
    page.style_font_size = page.style_spacing = NS()
    page.style_fill_swatch = page.style_outline_swatch = page.style_back_swatch = NS(findChild=lambda typ: None)
    page._style_color_button_type = lambda: object
    asked = []

    def observe(tree, chosen, languages, translated):
        asked.append(chosen)
        return iter(())

    controller = NS(session=NS(project=page.project), page=page, _scope_faces=NS(each=observe),
                    _control_baseline={'selection_inputs': ('ready',) if selection else None})
    StudioStyleController._apply_mixed_style_display(controller, None)
    explicit = set(scopes.capture_scope(page).cue_ids)
    assert len(explicit) == 256
    assert asked == [None if selection else explicit]
