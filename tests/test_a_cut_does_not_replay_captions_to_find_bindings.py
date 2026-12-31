"""Q, W and every other edit of the film ask whether a caption hangs on a clip that goes away.

The answer lies in the stored bindings. Asking for it used to move the words of every caption through every cut
made so far, twice, and held the window for seconds on a long project. Counted here, not timed."""
import json
import os
import random

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtWidgets import QApplication, QWidget

import twobyteasr.subtitle_rules.subtitle_translation as translation
from tests.test_a_cut_moves_everything_in_a_large_project import CUTS, differences, film, whole
from tests.test_managed_recognition_project_20261207 import opened, recognised
from tests.test_managed_text_edits_20261207 import owner
from twobyteasr.caption_style import caption_parents
from twobyteasr.projects.document_read import published_root
from twobyteasr.projects.studio_project import load_project, save_project
from twobyteasr.projects.studio_revisions import EDIT_JOURNAL_KEY
from twobyteasr.studio.history_drawer_ui import HistoryStack
from twobyteasr.timeline import parenting, studio_caption_timeline
from twobyteasr.timeline.studio_caption_timeline import KEY
from twobyteasr.timeline.managed_caption_splice import prepare
from twobyteasr.timeline.managed_caption_split import prepare_split
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
from twobyteasr.timeline.studio_track_delete import DeleteTrackCommand

APP = QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def the_same_every_time(monkeypatch):
    monkeypatch.setattr(translation, '_now', lambda: '2026-12-07T00:00:00')


def unbound(folder):
    project = recognised(5)
    project.render_settings['_cue_domain'] = 'timeline'
    return save_project(project, folder/'unbound.2byteproj')


@pytest.mark.parametrize('make', [unbound, film], ids=['no caption hangs on a clip', 'five captions do'])
def test_the_question_moves_no_caption_however_many_cuts_came_before(tmp_path, monkeypatch, make):
    project, moved, asked = opened(make(tmp_path)), [], []
    move = studio_caption_timeline.shift_caption
    monkeypatch.setattr(studio_caption_timeline, 'shift_caption', lambda *a, **k: (moved.append(a[1].id), move(*a, **k))[1])
    for number in range(5):
        at = 40_000 + number*4_000
        command = ripple_ranges_command(project, [(at, at + 700)])
        moved.clear()
        command = caption_parents.keep_children(project, command, at)
        asked.append(len(moved))
        command.redo()
    assert not owner(project).legacy, 'the edits have to stay on the path of large projects'
    root = published_root(project)
    assert root.parent is not None and len(root.tree) > 80
    assert asked == [0]*5


def test_the_stored_bindings_are_those_of_the_receipts(tmp_path):
    """Also of captions cut through, split, joined, deleted or cut away whole, and on the way back."""
    translated, done, left_behind = film(tmp_path), set(), 0
    project = load_project(translated)
    for name in ('translations', 'translation_records'):
        project.generation_metadata.pop(name)
    untranslated = save_project(project, tmp_path/'untranslated.2byteproj')     # joined and deleted on the fast path
    for seed in range(10):
        pick, project, undo = random.Random(seed), opened((translated, untranslated)[seed % 2]), []
        roots = [published_root(project)]
        for _ in range(14):
            captions = sorted(roots[-1].tree, key=lambda row: row.start_ms)
            kind, at = pick.choice(('cut', 'cut', 'split', 'merge', 'delete', 'undo')), pick.randrange(5_000, 32_000)
            near = min(range(len(captions) - 1), key=lambda place: abs(captions[place].start_ms - at))
            row, after = captions[near], captions[near + 1]
            command = None
            if kind == 'undo':
                if undo:
                    undo.pop().undo()
                    done.add(kind)
            elif kind == 'cut':
                command = ripple_ranges_command(project, [(at, at + pick.choice((90, 900, 3_000, 6_000)))])
            elif kind == 'split':
                command = prepare_split(project, row.id, (row.start_ms + row.end_ms)//2, row.text[:2], row.text[2:], None)
            else:               # None with translations or where neighbours overlap: that edit leaves the path of large projects
                command = prepare(project, kind, {row.id, after.id} if kind == 'merge' else {row.id}, None, None)
            if command is not None:
                command.redo()
                undo.append(command)
                done.add(kind)
            assert not owner(project).legacy, kind
            roots.append(published_root(project))
        for root in roots:
            receipts = root.field('studio_state')[KEY]['instances']
            stored = {key: receipt[parenting.KEY] for key, receipt in receipts.items() if receipt.get(parenting.KEY)}
            on_screen = {key: ref for key, ref in stored.items() if root.tree.get_by_id(key) is not None}
            assert root.stored_parents() == stored
            assert root.parents() == on_screen
            left_behind += len(stored) - len(on_screen)
    assert done == {'cut', 'split', 'merge', 'delete', 'undo'} and left_behind


def test_a_caption_cut_away_with_its_binding_comes_back_after_its_parent_was_deleted(tmp_path):
    """Cut away c4 whole, cut elsewhere, delete the clip the others follow, then all the way back, forward and through a save."""
    path, results = film(tmp_path), []
    for managed in (True, False):
        project = opened(path, managed)
        page = QWidget()
        page.project = project
        stack, history = HistoryStack(page), [whole(project)]
        gone = next(cue for cue in load_project(path).cues if cue.id == 'c4')
        steps = [lambda: ripple_ranges_command(project, [(gone.start_ms - 20, gone.end_ms + 250)]),
                 lambda: CUTS['middle'](project), lambda: DeleteTrackCommand(project, 'video', 'L')]
        for step in steps:
            stack.push(step())
            history.append(whole(project))
        bound = [{key for key, receipt in side['state'][KEY]['instances'].items() if receipt.get(parenting.KEY)} for side in history]
        assert 'c4' in bound[0] and 'c4' not in {cue['id'] for cue in history[1]['cues']}
        assert not bound[-1] & {cue['id'] for cue in history[-1]['cues']}, 'nothing on screen may hang on a deleted clip'
        for index in reversed(range(len(steps))):
            stack.undo()
            assert differences(seen(whole(project)), seen(history[index])) == []
        for index in range(len(steps)):
            stack.redo()
            assert differences(seen(whole(project)), seen(history[index + 1])) == []
        again = opened(save_project(project, tmp_path/f'again-{managed}.2byteproj'), managed)
        assert differences(whole(again)['tracks'], history[-1]['tracks']) == []
        assert differences(whole(again)['cues'], history[-1]['cues']) == []
        results.append(renamed([seen(document) for document in history]))
    assert differences(*results) == []


def seen(document):
    """Without the journal of the undo history, which grows with every step."""
    return {**document, 'state': {key: value for key, value in document['state'].items() if key != EDIT_JOURNAL_KEY}}


def renamed(history):
    """The random names of new clips as places on their track, also where only a caption still names them."""
    text = json.dumps([{**document, 'sequence': {key: value for key, value in document['sequence'].items() if key != 'segment_lineage'}}
                       for document in history])
    known = {clip['id'] for track in history[0]['tracks'] for clip in track['clips']}
    for step, document in enumerate(history):
        for track in document['tracks']:
            for index, clip in enumerate(track['clips']):
                if clip['id'] not in known:
                    text = text.replace(clip['id'], f"{track['id']}/{step}/{index}")
    return json.loads(text)
