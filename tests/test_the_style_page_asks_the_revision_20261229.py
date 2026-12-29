"""The style page answers "which captions" and "which looks" from the caption revision, as a walk over all of them would."""
import gc
import os
import random
from types import SimpleNamespace

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from tests.test_caption_answers_between_revisions_20261229 import edits
from tests.test_managed_recognition_project_20261207 import opened, recognised
from twobyteasr.caption_style.studio_style_controller import StudioStyleController
from twobyteasr.projects.document_read import root_of
from twobyteasr.projects.studio_project import save_project
from twobyteasr.projects.studio_revisions import RenderCueDTO, StudioRevisionStore
from twobyteasr.studio.presentation_scope import capture_scope
from twobyteasr.timeline.caption_answers import face_of
from twobyteasr.timeline.selection_scope import SelectionScope
from twobyteasr.timeline.studio_edit_sequence import source_cue_id_of

LAYERS = 'original', 'translation', 'group'


@pytest.fixture(scope='module', autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


@pytest.fixture
def path(tmp_path):
    document = recognised(11, 150)
    for index, cue in enumerate(document.cues):
        if index % 7 == 0:
            cue.appearance_override = {'original': {'font_size': 40 + index % 3}}
        if index % 11 == 0:
            cue.transform = {'layers': {'translation': {'font_size': 30}}}
        if index % 13 == 0:
            document.generation_metadata['translations'].pop(cue.id, None)
    return save_project(document, tmp_path / 'styles.2byteproj')


def shown(root, key):
    text = root.translation_at(key)
    return root.translation_at(source_cue_id_of(key)) if text is None else text


def walked(root, kind, layer, current, picked, locked=()):
    """(captions in scope, locked ones, ones without this layer), one caption at a time."""
    speaker = root.tree.get_by_id(current).speaker_id
    result = [], [], []
    for row in root.tree:
        if kind == 'speaker' and row.speaker_id != speaker or kind == 'selected' and row.id not in picked:
            continue
        place = 1 if row.id in locked else 2 if layer == 'translation' and not shown(root, row.id) else 0
        result[place].append(row.id)
    return tuple(map(tuple, result))


def looks(root, chosen, layer):
    languages = ('original', 'translation') if layer == 'group' else (layer,)
    return {face_of(root.tree.get_by_id(key), language) for key in chosen for language in languages
            if language == 'original' or root.translation_at(key)}


def check(project, rng, locked=()):
    root = root_of(project)
    keys = [row.id for row in root.tree]
    current, picked = rng.choice(keys), set(rng.sample(keys, rng.choice((3, len(keys) * 2 // 3))))
    page = SimpleNamespace(project=project, selected_cue_id=current,
                           selection_model=SimpleNamespace(scope=SelectionScope.explicit(picked, current)))
    controller = SimpleNamespace(session=SimpleNamespace(project=project))
    for kind in ('all', 'speaker', 'selected'):
        for layer in LAYERS:
            scope = capture_scope(page, scope=kind, layer=layer)
            assert (scope.cue_ids, scope.locked_ids, scope.missing_layer_ids) == walked(
                root, kind, layer, current, picked, locked), (kind, layer)
            found = list(StudioStyleController._faces_in_scope(controller, root, scope, layer))
            assert {face for face, _, _ in found} == looks(root, scope.cue_ids, layer), (kind, layer)
            for face, cue, language in found:
                assert cue.id in scope.cue_ids and face_of(cue, language) == face


@pytest.mark.parametrize('seed', range(6))
def test_scope_and_looks_equal_a_walk_after_any_edit(path, seed):
    rng = random.Random(seed)
    project, stack, done = opened(path), QUndoStack(), []
    assert root_of(project) is not None
    check(project, rng)
    for _ in range(24):
        try:
            done.append(edits(project, stack, rng))
        except (ValueError, KeyError) as error:         # this caption cannot be cut, joined or split there
            done.append(repr(error))
        if root_of(project) is None:                    # an edit without a short path: start again from the file
            project, stack = opened(path), QUndoStack()
            done.append('opened again')
        check(project, rng)
    assert {'cut', 'undo'} <= set(done)


def test_a_locked_caption_is_left_out_of_scope_and_looks(tmp_path):
    document = recognised(11, 150)
    odd = document.cues[20]
    odd.appearance_override = {'original': {'font_size': 99}}
    document.studio_state['locked_cue_ids'] = [odd.id]
    project = opened(save_project(document, tmp_path / 'locked.2byteproj'))
    check(project, random.Random(1), locked={odd.id})


def copies_of(ids):
    return sum(1 for item in gc.get_objects() if type(item) is RenderCueDTO and item.id in ids)


def test_an_opened_project_has_one_copy_of_its_captions(tmp_path):
    document = recognised(23, 300)
    for number, cue in enumerate(document.cues):
        cue.id = f'only-here-{number}'
    document.generation_metadata['translations'] = {}
    document.generation_metadata.pop('translation_records', None)
    document.asr_evidence = {}
    for cue in document.cues:
        cue.evidence_refs = []
    from twobyteasr.projects.project_open_preparation import prepare
    from twobyteasr.projects.studio_project import load_project
    ids = {cue.id for cue in document.cues}
    path = save_project(document, tmp_path / 'one.2byteproj')
    del document
    prepared = prepare(load_project(path))
    gc.collect()
    assert root_of(prepared) is not None
    assert copies_of(ids) == len(ids)


def test_a_save_takes_unchanged_captions_again_and_changed_ones_anew():
    project = recognised(2, 90)
    store = StudioRevisionStore(project)
    first = store.manual_save_cues()
    project.cues[4].text = 'written without an edit'
    project.cues[5].transform = {'position_x': 3}
    second = store.manual_save_cues()
    assert [a is b for a, b in zip(first, second)] == [n not in (4, 5) for n in range(90)]
    assert second == tuple(RenderCueDTO.capture(cue) for cue in project.cues)
    project.cues.reverse()
    assert {id(cue) for cue in store.manual_save_cues()} == {id(cue) for cue in second}
