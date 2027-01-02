"""What a selection asks about all captions is handed on over cuts, joins, splits, undo and redo, and stays exact."""
import gc
import os
import random
import weakref

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from tests.test_managed_recognition_project_20261207 import opened, recognised
from tests.test_managed_text_edits_20261207 import translate
from twobyteasr.projects.document_read import root_of
from twobyteasr.projects.studio_project import save_project
from twobyteasr.projects.studio_runtime_state import state_for
from twobyteasr.timeline import caption_answers as answers
from twobyteasr.timeline.managed_caption_splice import prepare_intervals
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
from twobyteasr.timeline.studio_commands import (SetCueFieldsCommand, delete_cues_command, merge_cues_command,
                                                 split_cue_command)
from twobyteasr.timeline.studio_edit_sequence import source_cue_id_of

NAMES = '_identities', '_caption_ids', '_untranslated', '_derived_ids', '_faces_original', '_faces_translation'


@pytest.fixture(scope='module', autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


def read_whole(root):
    """The same questions, answered row by row."""
    rows = list(root.tree)
    keys = [row.id for row in rows]

    def shown(key):
        text = root.translation_at(key)
        return root.translation_at(source_cue_id_of(key)) if text is None else text
    faces = {'original': {}, 'translation': {}}
    for language, found in faces.items():
        for row in rows:
            if language == 'original' or root.translation_at(row.id):
                face = answers.face_of(row, language)
                count, first = found.get(face, (0, row.id))
                found[face] = count+1, first
    return (tuple((row.id, row.speaker_id) for row in rows), tuple(keys), frozenset(key for key in keys if not shown(key)),
            {key: source_cue_id_of(key) for key in keys if source_cue_id_of(key) != key}, faces)


def asked(root):
    return (root.identities(), root.caption_ids(), root.untranslated(), root._derived(),
            {language: root.faces(language) for language in ('original', 'translation')})


def edits(project, stack, rng):
    root = root_of(project)
    rows = list(root.tree)
    row = rng.choice(rows)
    kind = rng.choice(('cut', 'cut', 'cut', 'text', 'translate', 'clear', 'speaker', 'look', 'split', 'join', 'delete', 'trim',
                       'undo', 'undo', 'redo'))
    if kind == 'cut':
        start = rng.randrange(0, max(row.end_ms, 1))
        ranges = [(start, start+rng.choice((1, 40, 700, 2500, 9000)))]
        if rng.random() < .3:
            ranges.append((ranges[0][1]+3000, ranges[0][1]+3600))
        locked = {'S01'} if rng.random() < .25 else ()
        stack.push(ripple_ranges_command(project, ranges, locked_speakers=locked))
    elif kind == 'text':
        stack.push(SetCueFieldsCommand(project, row.id, {'text': f'改{rng.random()}'}, 'Edit subtitle'))
    elif kind in ('translate', 'clear'):
        translate(project, stack, row.id, 'A new line' if kind == 'translate' else '')
    elif kind == 'speaker':
        stack.push(SetCueFieldsCommand(project, row.id, {'speaker_id': rng.choice(('S00', 'S01'))}, 'Set speaker'))
    elif kind == 'look':
        stack.push(SetCueFieldsCommand(project, row.id, {'appearance_override': rng.choice(({}, {'font_size': 40}, {'bold': True}))},
                                       'Style'))
    elif kind == 'split' and row.end_ms-row.start_ms > 400:
        stack.push(split_cue_command(project, row.id, (row.start_ms+row.end_ms)//2, row.text[:2], row.text[2:]))
    elif kind == 'join':
        index = rng.randrange(len(rows)-1)
        stack.push(merge_cues_command(project, rows[index].id, rows[index+1].id))
    elif kind == 'delete':
        stack.push(delete_cues_command(project, {row.id for row in rng.sample(rows, min(2, len(rows)))}))
    elif kind == 'trim':
        command = prepare_intervals(project, {row.id: (row.start_ms, row.end_ms-60, row.speaker_id)}, 'Adjust timing')
        if command is not None:
            stack.push(command)
    elif kind == 'undo':
        for _ in range(rng.choice((1, 1, 1, 3, 6))):
            stack.undo()
    else:
        stack.redo()
    return kind


@pytest.mark.parametrize('seed', range(24))
def test_every_answer_equals_a_full_read(tmp_path, seed):
    rng = random.Random(seed)
    source = recognised(seed, count=70)
    if seed % 3 == 1:       # stored in another order than time
        source.cues[4], source.cues[9] = source.cues[9], source.cues[4]
    if seed % 4 == 2:
        for cue in source.cues[::9]:
            source.generation_metadata['translations'].pop(cue.id, None)
            source.generation_metadata['translation_records']['records'].pop(cue.id, None)
    path = save_project(source, tmp_path/'answers.2byteproj')
    project, stack = opened(path), QUndoStack()
    done = []
    for _ in range(60):
        if len(root_of(project).tree) < 12:
            break
        try:
            done.append(edits(project, stack, rng))
        except (ValueError, KeyError) as error:         # this caption cannot be cut, joined or split there
            done.append(repr(error))
        if root_of(project) is None:                    # an edit without a short path: start again from the file
            project, stack = opened(path), QUndoStack()
            done.append('opened again')
        if rng.random() < .75:                          # sometimes several edits lie between two questions
            assert asked(root_of(project)) == read_whole(root_of(project)), done
    assert sum(kind == 'cut' for kind in done) > 3


def test_a_cut_and_its_undo_read_only_the_captions_they_touch(tmp_path, monkeypatch):
    project, stack = opened(save_project(recognised(2), tmp_path/'p.2byteproj')), QUndoStack()
    asked(root_of(project))
    monkeypatch.setattr(answers, '_document', lambda tree: pytest.fail('all captions were read again'))
    monkeypatch.setattr(answers, '_by_speaker', lambda *_: pytest.fail('all captions were read again'))
    asked_for = []
    whole = answers.source_cue_id_of
    monkeypatch.setattr(answers, 'source_cue_id_of', lambda key: asked_for.append(key) or whole(key))
    for start in (40_000, 61_000, 82_300):
        stack.push(ripple_ranges_command(project, [(start, start+900)]))
        asked(root_of(project))
    for _ in range(3):
        stack.undo()
        asked(root_of(project))
    for _ in range(3):
        stack.redo()
        asked(root_of(project))
    assert len(asked_for) < 120, len(asked_for)          # nine questions about 90 captions


def forgotten(root):
    """``root`` as if nobody had asked it, or what it was made from, anything yet."""
    node = root
    while node is not None:
        for name in NAMES:
            vars(node).pop(name, None)
        node = node.parent
    return root


@pytest.mark.parametrize('seed', range(8))
def test_the_first_question_is_answered_right_at_any_revision(tmp_path, seed):
    """The first click after opening, or after many edits, reads all captions in one go."""
    rng, path = random.Random(100+seed), save_project(recognised(seed), tmp_path/'p.2byteproj')
    project, stack = opened(path), QUndoStack()
    checked = 0
    for _ in range(24):
        try:
            edits(project, stack, rng)
        except (ValueError, KeyError):              # this caption cannot be cut, joined or split there
            pass
        root = root_of(project)
        if root is None or len(root.tree) < 12:     # an edit without a short path: start again from the file
            project, stack = opened(path), QUndoStack()
            continue
        assert asked(forgotten(root)) == read_whole(root)
        checked += 1
    assert checked > 8


def test_looks_that_are_made_anew_at_every_question_are_told_apart(tmp_path, monkeypatch):
    """An object that is gone leaves its address to the next one: two looks must not become one."""
    root = root_of(opened(save_project(recognised(9), tmp_path/'p.2byteproj')))

    class Look:
        def __init__(self, size):
            self.size = size

        def __eq__(self, other):
            return self.size == other.size

        def __hash__(self):
            return hash(self.size)

    class Row:
        def __init__(self, row, number):
            self.row, self.number = row, number

        def __getattr__(self, name):
            return Look(self.number % 3) if name == 'appearance_override' else getattr(self.row, name)
    living = {}

    def address(value):
        """Like ``id``, with the lowest address that nobody lives at."""
        if not isinstance(value, Look):
            return id(value)
        for place, held in list(living.items()):
            if held() is None:
                del living[place]
            elif held() is value:
                return place
        place = next(number for number in range(len(living)+1) if number not in living)
        living[place] = weakref.ref(value)
        return place
    rows = [Row(row, number) for number, row in enumerate(root.tree)]
    monkeypatch.setattr(answers, 'id', address, raising=False)
    monkeypatch.setattr(answers, '_by_speaker', lambda node, speaker=None: iter(rows))
    monkeypatch.setattr(answers, 'face_of', lambda row, language: (row.speaker_id, row.appearance_override.size))
    expected = {}
    for row in rows:
        face = row.speaker_id, row.number % 3
        count, first = expected.get(face, (0, row.id))
        expected[face] = count+1, first
    assert answers.faces(forgotten(root), 'original') == expected and len(expected) >= 3


def test_the_undo_list_does_not_keep_an_answer_per_edit(tmp_path):
    project, stack = opened(save_project(recognised(5), tmp_path/'p.2byteproj')), QUndoStack()
    roots = [root_of(project)]
    asked(roots[0])
    for start in range(20_000, 80_000, 3_000):
        stack.push(ripple_ranges_command(project, [(start, start+300)]))
        roots.append(root_of(project))
        asked(roots[-1])
    for name in NAMES:
        holding = [index for index, root in enumerate(roots) if name in vars(root)]
        assert 0 in holding and len(roots)-1 in holding
        assert len(holding) <= answers.KEEP+1, (name, holding)


def test_an_answer_does_not_keep_a_dropped_edit_alive(tmp_path):
    project, stack = opened(save_project(recognised(6), tmp_path/'p.2byteproj')), QUndoStack()
    stack.push(ripple_ranges_command(project, [(30_000, 31_000)]))
    dropped = weakref.ref(root_of(project))
    asked(dropped())
    stack.undo()
    stack.push(ripple_ranges_command(project, [(50_000, 51_000)]))        # the undone cut can no longer be redone
    asked(root_of(project))
    state_for(project).delta_history.clear()       # the last changes, kept for views that ask what happened
    gc.collect()
    assert dropped() is None
