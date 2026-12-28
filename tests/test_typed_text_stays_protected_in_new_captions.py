"""自己打過字的字幕，拆開、合併、複製、被剪斷以後，還是算自己打的，重新辨識不會蓋掉。

每一種做法都看：哪些字幕受保護、復原後和原來一樣、重做、從歷史跳回，以及存檔重開。
"""
import copy
import os
from types import SimpleNamespace

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtWidgets import QApplication

from tests.test_history_returns_to_every_step import content, head, workspace
from tests.test_managed_recognition_project_20261207 import opened, recognised
from twobyteasr.projects.document_read import read_cue_by_id
from twobyteasr.projects.studio_project import load_project, save_project
from twobyteasr.studio import history_drawer_ui as history
from twobyteasr.studio.studio_reasr import protected_reasr_ids
from twobyteasr.timeline import media_clipboard, studio_commands as commands
from twobyteasr.timeline.caption_revision import current
from twobyteasr.timeline.managed_caption_split import CaptionSplitCommand
from twobyteasr.timeline.managed_caption_splice import ManagedSplice
from twobyteasr.timeline.caption_copy_command import PasteCaptionsCommand, capture_captions
from twobyteasr.timeline.caption_tidy import TidySplice, prepare_cleanup_command
from twobyteasr.timeline.caret_split import caret_split_command, plan_caret_cut
from twobyteasr.timeline.sentence_refine_command import RefineCuesCommand
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
from twobyteasr.timeline.studio_edit_commands import generate_edit_command, restore_full_sequence_command
from twobyteasr.timeline.studio_edit_sequence import HighlightCandidate
from twobyteasr.timeline.studio_selection import ClipSelection, copy_selection_command

ORIGIN = commands.MutationOrigin
LONG, OPENED, NEW = 'a long project', 'opened from a file', 'never saved'
KINDS = pytest.mark.parametrize('kind', [LONG, OPENED, NEW])


@pytest.fixture(scope='module', autouse=True)
def app():
    return QApplication.instance() or QApplication([])


def start(folder, kind, translated=True):
    """A project of that kind with its editing history. From 64 captions on, an opened one is edited row by row."""
    project = recording(count=90 if kind == LONG else 54)
    if not translated:
        for name in ('translations', 'translation_records'):
            project.generation_metadata.pop(name)
    if kind != NEW:
        project = opened(save_project(project, folder / 'work.2byteproj'))
    return project, workspace(project)[1]


def recording(count):
    project = recognised(13, count)
    for row, following in zip(project.cues, project.cues[1:]):
        row.end_ms = min(row.end_ms, following.start_ms - 40)
        row.transform.pop('display_handoff', None)
    project.validate()
    return project


def row_by_row(project):
    owner = vars(project).get('_formal_owner')
    return owner is not None and owner.studio_bound and not owner.legacy


def cue(project, key):
    return read_cue_by_id(project, key)


def cues(project):
    return copy.copy(project).cues


def ids(project):
    return {row.id for row in cues(project)}


def state(project):
    """Read from a copy: a project whose own state was handed out is no longer edited row by row."""
    return SimpleNamespace(studio_state=content(project)['studio_state'])


def protected(project):
    return protected_reasr_ids(state(project), cues(project), ())


def remembered(project):
    """What the project says was typed into the captions it still has."""
    manual = state(project).studio_state.get('manual_caption_text') or {}
    return {row.id: manual[row.id] for row in cues(project) if row.id in manual}


def type_into(stack, project, key, text='今天我们瞧瞧这个游戏真的'):
    stack.push(commands.SetCueFieldsCommand(project, key, {'text': text}, '修改字幕文字', origin=ORIGIN.USER_EDIT))
    commands.seal_undo_merge(stack)


def index(project, key):
    return next(i for i, row in enumerate(cues(project)) if row.id == key)


def pieces(row, *cuts):
    """``row`` divided after so many characters, its time shared out evenly."""
    edges = [0, *cuts, len(row.text)]
    result = []
    for number, (a, b) in enumerate(zip(edges, edges[1:])):
        part = copy.deepcopy(row)
        part.id = f'{row.id}-new-{number}'
        part.text = row.text[a:b]
        length = row.end_ms - row.start_ms
        part.start_ms = row.start_ms + length * a // len(row.text)
        part.end_ms = row.start_ms + length * b // len(row.text)
        result.append(part)
    return result


# ---- one caption becomes several ----

def split(project):
    row = cue(project, 'c10')
    return commands.split_cue_command(project, 'c10', (row.start_ms + row.end_ms) // 2, row.text[:6], row.text[6:])


def split_at_the_caret(project):
    row = cue(project, 'c10')
    return caret_split_command(project, row, row.text, plan_caret_cut(project, row, row.text, 6))


def ripple_through(project):
    row = cue(project, 'c10')
    speech = (row.end_ms - row.start_ms) // 6
    return ripple_ranges_command(project, [(row.start_ms + 2 * speech, row.start_ms + 3 * speech)])


def two_ripples_through(project):
    row = cue(project, 'c10')
    return ripple_ranges_command(project, [(row.start_ms + 350, row.start_ms + 500), (row.start_ms + 1300, row.start_ms + 1450)])


def divided_by_the_ai(project):
    row = cue(project, 'c10')
    return RefineCuesCommand(project, [(index(project, 'c10'), 1, pieces(row, 4, 8))])


def divided_by_tidying(project):
    row = copy.deepcopy(cues(project)[index(project, 'c10')])
    return prepare_cleanup_command(project, {}, [TidySplice(index(project, 'c10'), [row], pieces(row, 6))])


DIVIDED = [split, split_at_the_caret, ripple_through, two_ripples_through, divided_by_the_ai, divided_by_tidying]
DIVISIONS = pytest.mark.parametrize('divide, kind', [
    (divide, kind) for divide in DIVIDED for kind in (LONG, OPENED, NEW)
    if (divide, kind) != (divided_by_tidying, NEW)])        # needs the word times a saved project has


@DIVISIONS
def test_every_piece_of_a_typed_caption_is_protected(tmp_path, kind, divide):
    project, stack = start(tmp_path, kind)
    type_into(stack, project, 'c10')
    before, text = content(project), cue(project, 'c10').text
    assert protected(project) == {'c10'}
    assert row_by_row(project) == (kind == LONG)
    command = divide(project)
    assert isinstance(command, CaptionSplitCommand) == (divide is split and kind == LONG)
    stack.push(command)
    made = {key for key in ids(project) if key == 'c10' or key.startswith('c10-')}
    assert len(made) >= (1 if 'ripple' in divide.__name__ else 2)
    assert protected(project) == made
    assert remembered(project) == {key: cue(project, key).text for key in made}
    assert not divide.__name__.startswith(('split', 'divided')) or ''.join(
        row.text for row in cues(project) if row.id in made) == text
    both_ways(stack, project, before, tmp_path)


@DIVISIONS
def test_pieces_of_a_recognised_caption_are_not(tmp_path, kind, divide):
    project, stack = start(tmp_path, kind)
    type_into(stack, project, 'c30')
    stack.push(divide(project))
    assert protected(project) == {'c30'}


def both_ways(stack, project, before, folder):
    """Undo gives the project as it was, redo and a jump in the history give the edit; a saved file keeps it."""
    node, after, kept = head(project), content(project), protected(project)
    stack.undo()
    assert content(project) == before
    stack.redo()
    assert content(project) == after
    back = history.journal(project)['nodes'][node]['parent']
    assert stack.checkout(back) and content(project) == before
    assert stack.checkout(node) and content(project) == after
    path = save_project(project, folder / 'again.2byteproj')
    assert protected(load_project(path)) == kept
    again = opened(path)
    assert protected(again) == kept and remembered(again) == remembered(project)


def test_text_typed_just_before_the_cut_counts(tmp_path):
    """The editor cuts what it shows, also when that was not taken over yet."""
    project, stack = start(tmp_path, LONG)
    row, text = cue(project, 'c10'), '今天我们一起瞧瞧'
    before = content(project)
    stack.push(caret_split_command(project, row, text, plan_caret_cut(project, row, text, 4)))
    made = {key for key in ids(project) if key == 'c10' or key.startswith('c10-')}
    assert len(made) == 2 and protected(project) == made
    stack.undo()
    assert content(project) == before and not protected(project)


# ---- several captions become one ----

def joined(project, *keys):
    return commands.merge_cues_command(project, keys)


@KINDS
@pytest.mark.parametrize('typed', [('c24',), ('c25',), ('c24', 'c25')])
def test_joined_with_a_typed_caption_the_whole_is_protected(tmp_path, kind, typed):
    project, stack = start(tmp_path, kind)
    for key in typed:
        type_into(stack, project, key)
    before = content(project)
    stack.push(joined(project, 'c24', 'c25'))
    assert protected(project) == {'c24'} and 'c25' not in ids(project)
    assert remembered(project) == {'c24': cue(project, 'c24').text}
    both_ways(stack, project, before, tmp_path)


@KINDS
@pytest.mark.parametrize('keys', [('c24', 'c27'), ('c24', 'c25', 'c26')])
def test_joining_captions_that_are_further_apart(tmp_path, kind, keys):
    project, stack = start(tmp_path, kind)
    type_into(stack, project, keys[-1])
    before = content(project)
    stack.push(joined(project, *keys))
    assert protected(project) == {'c24'}
    both_ways(stack, project, before, tmp_path)


@KINDS
def test_joining_recognised_captions_protects_nothing(tmp_path, kind):
    project, stack = start(tmp_path, kind)
    type_into(stack, project, 'c30')
    stack.push(joined(project, 'c24', 'c25'))
    assert protected(project) == {'c30'}


def test_captions_without_translations_are_joined_the_same_way(tmp_path):
    """Those take a path of their own that changes only the two rows."""
    project, stack = start(tmp_path, LONG, translated=False)
    type_into(stack, project, 'c25')
    before, command = content(project), joined(project, 'c24', 'c25')
    assert isinstance(command, ManagedSplice)
    stack.push(command)
    assert protected(project) == {'c24'}
    both_ways(stack, project, before, tmp_path)


@KINDS
def test_new_borders_between_a_typed_and_a_recognised_caption(tmp_path, kind):
    """The AI moves a border: words of the typed caption are now in both."""
    project, stack = start(tmp_path, kind)
    type_into(stack, project, 'c25')
    first, second, third = (copy.deepcopy(cue(project, key)) for key in ('c24', 'c25', 'c26'))
    first.end_ms = second.start_ms
    whole = copy.deepcopy(first)
    whole.text, whole.end_ms = first.text + second.text, second.end_ms
    before = content(project)
    replacement = [*pieces(whole, 6, len(first.text) + 4), third]
    replacement[2].end_ms = second.end_ms
    stack.push(RefineCuesCommand(project, [(index(project, 'c24'), 3, replacement)]))
    assert protected(project) == {'c24-new-1', 'c24-new-2'}
    both_ways(stack, project, before, tmp_path)


# ---- copies ----

def dragged(project):
    return copy_selection_command(project, ClipSelection(cue_ids={'c10', 'c11'}), 200_000)


def pasted_captions(project):
    return PasteCaptionsCommand(project, capture_captions(project, ['c10', 'c11']), 200_000)


def pasted_clip(project):
    clip = project.video_tracks[0].clips[0]
    data = media_clipboard.capture(project, ClipSelection(video_ids={clip.id}, cue_ids={'c10', 'c11'}))
    return media_clipboard.paste_command(project, data, clip.timeline_out_ms + 10_000)


@KINDS
@pytest.mark.parametrize('duplicate', [dragged, pasted_captions, pasted_clip])
def test_only_the_copy_of_the_typed_caption_is_protected(tmp_path, kind, duplicate):
    project, stack = start(tmp_path, kind)
    type_into(stack, project, 'c10')
    before, there = content(project), ids(project)
    stack.push(duplicate(project))
    made = ids(project) - there
    typed = {key for key in made if cue(project, key).text == cue(project, 'c10').text}
    assert len(made) == 2 and len(typed) == 1
    assert protected(project) == {'c10'} | typed
    both_ways(stack, project, before, tmp_path)


def test_a_typed_caption_pasted_into_another_project_is_protected(tmp_path):
    source, stack = start(tmp_path, LONG)
    type_into(stack, source, 'c10')
    clipboard = capture_captions(source, ['c10', 'c11'])
    (tmp_path / 'other').mkdir()
    target, other = start(tmp_path / 'other', LONG)
    before, there = content(target), ids(target)
    other.push(PasteCaptionsCommand(target, clipboard, 200_000))
    typed = {key for key in ids(target) - there if '瞧瞧' in cue(target, key).text}
    assert protected(target) == typed and len(typed) == 1
    both_ways(other, target, before, tmp_path)


def test_a_copy_goes_its_own_way(tmp_path):
    """Typing into the original later does not protect a copy that was made of recognised text."""
    project, stack = start(tmp_path, LONG)
    there = ids(project)
    stack.push(dragged(project))
    type_into(stack, project, 'c10')
    assert protected(project) == {'c10'} and len(ids(project) - there) == 2


# ---- what the protection is for ----

@KINDS
def test_a_new_recognition_does_not_write_over_the_pieces(tmp_path, kind):
    project, stack = start(tmp_path, kind)
    type_into(stack, project, 'c10')
    stack.push(split(project))
    made = {key: cue(project, key).text for key in ids(project) if key == 'c10' or key.startswith('c10-')}
    for key in made:
        stack.push(commands.SetCueFieldsCommand(project, key, {'text': '重新辨识今天我们来看这个游戏真的'}, '重新辨识', origin=ORIGIN.ASR))
    assert {key: cue(project, key).text for key in made} == made


def test_a_highlight_cut_and_back_to_the_full_recording(tmp_path):
    project, stack = start(tmp_path, NEW)
    type_into(stack, project, 'c10')
    row, text = cue(project, 'c10'), cue(project, 'c10').text
    speech = (row.end_ms - row.start_ms) // 6
    kept = [(row.start_ms - 5000, row.start_ms + 2 * speech + 40), (row.start_ms + 4 * speech - 40, row.end_ms + 6000)]
    stack.push(generate_edit_command(project, [HighlightCandidate(f'h{i}', f'h{i}', a, b, status='accepted')
                                               for i, (a, b) in enumerate(kept)]))
    made = {key for key in ids(project) if key == 'c10' or key.startswith('c10-')}
    assert made and protected(project) == made
    stack.push(restore_full_sequence_command(project))
    assert cue(project, 'c10').text == text
    assert protected(project) == {'c10'} and remembered(project) == {'c10': text}


@KINDS
def test_many_edits_in_a_row_and_all_of_them_back(tmp_path, kind):
    """Divide, cut, join and copy the same words; each step is taken back to exactly what it was."""
    project, stack = start(tmp_path, kind)
    seen = [(head(project), content(project), protected(project))]

    def step(command):
        stack.push(command)
        assert head(project) != seen[-1][0]
        seen.append((head(project), content(project), protected(project)))

    type_into(stack, project, 'c10')
    seen.append((head(project), content(project), protected(project)))
    step(split(project))
    first, second = sorted((row for row in cues(project) if row.id == 'c10' or row.id.startswith('c10-')), key=lambda row: row.start_ms)
    step(ripple_ranges_command(project, [(second.start_ms + 100, second.start_ms + 300)]))
    left = [row.id for row in cues(project) if row.id == second.id or row.id.startswith(second.id)]
    step(joined(project, first.id, *left))
    step(joined(project, first.id, 'c11'))
    step(copy_selection_command(project, ClipSelection(cue_ids={first.id}), 230_000))
    copied = seen[-1][2] - {first.id}
    assert seen[-1][2] == {first.id} | copied and len(copied) == 1
    step(commands.delete_cues_command(project, {first.id}))
    assert protected(project) == copied
    for back in (True, False):
        for node, before, kept in (reversed(seen[:-1]) if back else seen[1:]):
            stack.undo() if back else stack.redo()
            assert (head(project), content(project), protected(project)) == (node, before, kept)
    for node, before, kept in seen[::2] + seen[::-3]:
        assert stack.checkout(node) and (content(project), protected(project)) == (before, kept)


@pytest.mark.parametrize('typed', ['c10', 'c40', ''])
@pytest.mark.parametrize('divide', [split, ripple_through, two_ripples_through])
def test_a_long_project_stays_quick_to_edit(tmp_path, divide, typed):
    """Looking for typed text, or handing it on, must not unfold every caption of the project."""
    project = recording(count=90)
    if typed:
        project.studio_state['manual_caption_text'] = {typed: cue(project, typed).text}
    project = opened(save_project(project, tmp_path / 'work.2byteproj'))
    command = divide(project)
    assert current(project) is not None
    for turn in (command.redo, command.undo, command.redo):
        turn()
        assert current(project) is not None
    assert len(protected(project)) == (0 if not typed else 1 if typed == 'c40' else 3 if divide is two_ripples_through else 2)
