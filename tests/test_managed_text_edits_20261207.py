"""Text, translation and display edits keep the fast caption path and give the ordinary result."""
import json
import os
import random
from types import SimpleNamespace

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

import twobyteasr.subtitle_rules.subtitle_translation as translation
from tests.test_managed_recognition_project_20261207 import opened, recognised
from twobyteasr.projects.document_read import read_cues, read_value, root_of
from twobyteasr.projects.studio_project import save_project
from twobyteasr.projects.studio_revisions import thaw_json
from twobyteasr.projects.studio_runtime_state import state_for
from twobyteasr.caption_style.bilingual_layout import BilingualSettings
from twobyteasr.studio.presentation_scope import capture_scope
from twobyteasr.studio.studio_bilingual import SetBilingualDisplayCommand, set_manual_translation
from twobyteasr.timeline.studio_commands import SetCueFieldsCommand


@pytest.fixture(scope='module', autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    monkeypatch.setattr(translation, '_now', lambda: '2026-12-07T00:00:00')


def owner(project):
    return vars(project)['_formal_owner']


def saved(project):
    """What a save writes, read without borrowing the live document."""
    if owner(project).legacy:
        cues, state, meta = [vars(c) for c in project.cues], project.studio_state, project.generation_metadata
    else:
        pinned = owner(project).pin(project)
        cues, state, meta = [r.to_dict() for r in pinned.cues], thaw_json(pinned.studio_state), thaw_json(pinned.generation_metadata)
    state = {k: v for k, v in state.items() if k != 'current_issue_legacy_inputs'}
    return json.dumps([cues, state, meta], sort_keys=True, ensure_ascii=False, default=str)


def translate(project, stack, key, text):
    set_manual_translation(SimpleNamespace(project=project, session=SimpleNamespace(project=project, undo_stack=stack)), key, text)


@pytest.mark.parametrize('translated', ['records', 'none'])
def test_edits_and_undo_match_the_ordinary_path(tmp_path, translated):
    source = recognised(3)
    if translated == 'none':
        source.generation_metadata.pop('translations')
        source.generation_metadata.pop('translation_records')
    path = save_project(source, tmp_path/'edits.2byteproj')
    pair = [(opened(path, managed), QUndoStack()) for managed in (True, False)]
    start = saved(pair[0][0])

    def both(run):
        for project, stack in pair:
            run(project, stack)
        assert saved(pair[0][0]) == saved(pair[1][0])
        assert not owner(pair[0][0]).legacy

    for text in ('改', '改过', '改过的字幕'):
        both(lambda p, s: s.push(SetCueFieldsCommand(p, 'c12', {'text': text}, 'Edit subtitle')))
    both(lambda p, s: translate(p, s, 'c13', 'A new line'))
    both(lambda p, s: translate(p, s, 'c14', ''))
    assert root_of(pair[0][0]).translation_at('c13') == 'A new line'
    assert read_value(pair[0][0], 'generation_metadata', 'translations')['c13'] == 'A new line'
    while pair[0][1].canUndo():
        both(lambda p, s: s.undo())
    assert [c['text'] for c in json.loads(saved(pair[0][0]))[0]] == [c['text'] for c in json.loads(start)[0]]
    while pair[0][1].canRedo():
        both(lambda p, s: s.redo())


def test_display_setting_keeps_the_fast_path(tmp_path):
    project = opened(save_project(recognised(1), tmp_path/'display.2byteproj'))
    stack = QUndoStack()
    stack.push(SetBilingualDisplayCommand(project, BilingualSettings(mode='bilingual')))
    assert not owner(project).legacy and root_of(project) is not None
    assert project.studio_state['bilingual_mode'] is True
    stack.undo()
    assert not owner(project).legacy


def page_for(project, kind, layer, cue='c12'):
    combo = lambda value: SimpleNamespace(currentData=lambda: value)
    return SimpleNamespace(project=project, style_scope=combo(kind), style_layer=combo(layer), selected_cue_id=cue)


@pytest.mark.parametrize('layer', ['original', 'translation', 'group'])
@pytest.mark.parametrize('kind', ['all', 'speaker'])
def test_scope_matches_the_ordinary_path_and_is_reused(tmp_path, kind, layer):
    path = save_project(recognised(2), tmp_path/'scope.2byteproj')
    managed, plain = opened(path), opened(path, False)
    for project in (managed, plain):
        project.studio_state['locked_cue_ids'] = ['c20']
        translate(project, QUndoStack(), 'c13', '')
    page = page_for(managed, kind, layer)
    first = capture_scope(page)
    assert first == capture_scope(page_for(plain, kind, layer))
    QUndoStack().push(SetCueFieldsCommand(managed, 'c12', {'text': '别的字'}, 'Edit subtitle'))
    assert capture_scope(page) is first                 # nothing it depends on changed
    for project in (managed, plain):
        translate(project, QUndoStack(), 'c13', 'back again')
        translate(project, QUndoStack(), 'c15', '')
    assert capture_scope(page) == capture_scope(page_for(plain, kind, layer))
    assert not owner(managed).legacy


def test_time_order_queries_match_a_sorted_list(tmp_path):
    project = opened(save_project(recognised(4), tmp_path/'order.2byteproj'))
    runtime, rows = state_for(project), sorted(read_cues(project), key=lambda c: (c.start_ms, c.end_ms, c.id))
    rng = random.Random(4)
    for _ in range(40):
        at = rng.randrange(-1000, rows[-1].end_ms+2000)
        following = runtime.started_by(at)
        assert following == sum(c.start_ms <= at for c in rows)
        assert runtime._cue_order[following:following+12] == tuple(c.id for c in rows[following:following+12])
        ended = sorted((c for c in rows if c.end_ms <= at), key=lambda c: (c.end_ms, c.start_ms, c.id), reverse=True)
        assert [c.id for c in runtime.cues_before(at)] == [c.id for c in ended]


def test_one_caption_is_found_without_building_the_others(tmp_path, monkeypatch):
    from twobyteasr.projects import document_read
    from twobyteasr.timeline import caption_revision
    from twobyteasr.timeline.studio_design_target import design_cue
    from tests.test_managed_recognition_project_20261207 import opened, recognised
    project = opened(save_project(recognised(3), tmp_path/'find.2byteproj'))
    expected = next(cue for cue in document_read.read_cues(project) if cue.id == 'c70')
    built, real = [], caption_revision.editable
    monkeypatch.setattr(caption_revision, 'editable', lambda row: built.append(row.id) or real(row))
    assert design_cue(project, 'c70') == expected
    assert design_cue(project, 'missing') is None
    assert built == ['c70']
    assert document_read.find_cue([expected], 'c70') is expected        # ordinary rows
