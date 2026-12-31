"""The in and out points, markers, chapters and sound curves of a film follow a cut, and the ordinary cut is the judge.

A film with one marker used to have the whole project copied and compared for each Q or W."""
import os
from random import Random
from types import SimpleNamespace

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication, QWidget

from scripts.verify_document_matched import fixture
from twobyteasr.projects.save_ownership import bind_studio_reader, own_loaded_project
from twobyteasr.projects.studio_project import SubtitleProject, load_project, save_project_revision
from twobyteasr.projects.unified_document import attached, bind, release
from twobyteasr.studio import native_intent
from twobyteasr.studio.history_drawer_ui import HistoryStack, _plain
from twobyteasr.studio.timeline_selection import TimelineSelectionMixin
from twobyteasr.timeline import native_projection
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
from twobyteasr.timeline.studio_edit_sequence import runtime_of, sequence_of
from twobyteasr.timeline.studio_selection import ClipSelection

FILM = 160000


def film(random):
    data = fixture('movie.mp4', 80, 40)
    times = lambda n: sorted(random.sample(range(0, FILM, 250), n))
    sequence, state = data['edit_sequence'], data['studio_state']
    sequence['in_point_ms'], sequence['out_point_ms'] = random.choice((2000, 30000)), random.choice((130000, FILM))
    sequence['markers'] = [dict(id=f'm{i}', time_ms=at, label=f'Mark {i}', kind='note') for i, at in enumerate(times(6))]
    edges = [0, *(at for at in times(7) if at), FILM]
    state['chapter_bar'] = dict(enabled=True, chapters=[
        dict(id=f'k{i}', title=f'Part {i}', start_ms=a, end_ms=b) for i, (a, b) in enumerate(zip(edges, edges[1:]))])
    curve = lambda: [[at, -float(random.randrange(20)), random.choice(('linear', 'hold'))] for at in times(8)]
    state['audio_keyframes'] = dict(A1=dict(manual=curve()), A2=dict(manual=curve(), duck=curve()))
    data['audio_tracks'].append(dict(id='A2', name='Music', clips=[dict(
        id='bed', asset_id='src', timeline_in_ms=1000, timeline_out_ms=91000, source_in_ms=0, source_out_ms=90000)]))
    for media, lane, prefix in (('video', 'V1', 'v'), ('audio', 'A1', 'a')):
        for i, at in enumerate(sorted(random.sample(range(40), 7))):
            edge = random.choice(('seam', 'seam', 'in', 'out')) if at < 39 else 'out'
            left, right = f'{prefix}{at}' * (edge != 'in'), f'{prefix}{at + (edge == "seam")}' * (edge != 'out')
            linked = dict(left_linked_video_clip_id=left.replace('a', 'v'), right_linked_video_clip_id=right.replace('a', 'v'))
            state.setdefault('clip_transitions', []).append(dict(
                id=f't{prefix}{i}', media=media, track_id=lane, left_clip_id=left, right_clip_id=right, edge=edge,
                duration_ms=random.choice((200, 500, 3000)), **linked if media == 'audio' else {}))
    return data


def transitions(project):
    """Each with where its clips are: a cut gives new pieces their own names, and those differ."""
    clips = {clip.id: clip for track in (*project.video_tracks, *project.audio_tracks) for clip in track.clips}
    place = lambda key: key and (clips[key].timeline_in_ms, clips[key].timeline_out_ms) if key in clips else key and 'gone'
    return [{key: place(value) if key.endswith('_clip_id') else value for key, value in item.items()}
            for item in _plain(project, 'studio_state')['clip_transitions']]


def marks(project):
    sequence, state = sequence_of(project), _plain(project, 'studio_state')
    return dict(points=(sequence.in_point_ms, sequence.out_point_ms), markers=[m.to_dict() for m in sequence.markers],
                chapters=state['chapter_bar'], curves=state['audio_keyframes'], transitions=transitions(project))


def clips(project):
    return [[(c.timeline_in_ms, c.timeline_out_ms, c.source_in_ms, c.source_out_ms) for c in track.clips]
            for track in (*project.video_tracks, *project.audio_tracks)]


def opened(data):
    project = SubtitleProject.from_dict(data)
    own_loaded_project(project)
    bind_studio_reader(project)
    return project


@pytest.fixture
def shell(monkeypatch):
    if not os.getenv('TWOBYTE_UNIFIED_HOME') or not os.getenv('TWOBYTE_DOCUMENT_EXE'):
        pytest.skip('requires unified sandbox and release worker')
    monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', '1')
    QApplication.instance() or QApplication([])
    pages = []

    def show(project):
        page = QWidget()
        page.project = project
        page.timeline = SimpleNamespace(
            playhead_ms=2000, clip_selection=ClipSelection, refresh_media_graph=lambda: None, set_playhead=lambda pos: None,
            selected_segment_ids=set(), selected_audio_clip_ids=set(), selected_video_clip_id='', selected_segment_id='')
        page.timeline.drop_gone_clips = lambda project: TimelineSelectionMixin.drop_gone_clips(page.timeline, project)
        page._seek = lambda t: None
        page.save_state = SimpleNamespace(setText=lambda t: None)
        page.undo_stack = HistoryStack(page)
        bind(project)
        pages.append(page)
        return page
    yield show
    for page in pages:
        release(page.project)
        page.close()


def ordinary(data, cuts):
    """What the ordinary cut makes of it, and what the film was before each."""
    project = SubtitleProject.from_dict(data)
    stack, seen = QUndoStack(), [(marks(project), clips(project))]
    for a, b, sounds in cuts:
        stack.push(ripple_ranges_command(project, [(a, b)], include_independent_audio=sounds))
        seen.append((marks(project), clips(project)))
    return seen


def cut(page, a, b, sounds):
    command = dict(op='ripple', start=a, end=b)
    if not sounds:
        command['fixed_audio'] = ['A2']
    return native_intent.push(page, command, 'cut')


def written(page):
    """The same from the writer's own document."""
    data = attached(page.project).client.request('studio_snapshot')
    sequence, state = data['edit_sequence'], data['studio_state']
    return dict(points=(sequence['in_point_ms'], sequence['out_point_ms']), markers=sequence['markers'],
                chapters=state['chapter_bar'], curves=state['audio_keyframes'],
                transitions=transitions(SubtitleProject.from_dict(data)))


@pytest.mark.parametrize('seed', range(12))
def test_a_cut_takes_along_what_the_ordinary_one_does(shell, tmp_path, seed):
    random = Random(seed)
    data, cuts, end = film(random), [], FILM - 60000
    for _ in range(4):
        a = random.randrange(0, end - 9000, 250)
        cuts.append((a, a + random.choice((250, 1750, 4000, 8500)), random.random() < .5))
        end -= cuts[-1][1] - a
    expected = ordinary(data, cuts)
    page = shell(opened(data))
    seen = lambda: (marks(page.project), clips(page.project))
    assert seen() == expected[0]
    heads = [attached(page.project).head]
    for step, after in zip(cuts, expected[1:]):
        assert cut(page, *step), step
        assert seen() == after
        assert written(page) == after[0]
        heads.append(attached(page.project).head)
        runtime = runtime_of(page.project)
        assert runtime.marker_by_id == {m.id: m for m in sequence_of(page.project).markers}
        assert {m.id for m in runtime._marker_index.query(0, FILM)} == runtime.marker_by_id.keys()
    for before in reversed(expected[:-1]):
        page.undo_stack.undo()
        assert seen() == before and written(page) == before[0]
    for after in expected[1:]:
        page.undo_stack.redo()
        assert seen() == after and written(page) == after[0]

    core, project = attached(page.project), page.project
    path, _ = save_project_revision(core.pin(vars(project)['_formal_owner'].pin(project)), tmp_path / 'cut.2byteproj', compact=True)
    again = load_project(path, apply_annotations=False)
    bind_studio_reader(again)
    page = shell(again)
    assert seen() == expected[-1] and written(page) == expected[-1][0]
    for i in (3, 1, 0, 4, 2):
        assert page.undo_stack.checkout(heads[i])
        assert seen() == expected[i] and written(page) == expected[i][0]


def everyday(random, project):
    """One edit of a picture by its place: ``(kind, place of the clip, times)``."""
    lane = project.video_tracks[0].clips
    i = random.randrange(1, len(lane) - 1)
    clip, room = lane[i], lane[i].timeline_out_ms - lane[i].timeline_in_ms
    kind = random.choice(('split', 'delete', 'trim', 'move', 'ripple_start', 'ripple_end'))
    if kind == 'move':
        i = next((k for k in range(1, len(lane)) if lane[k].timeline_in_ms > lane[k - 1].timeline_out_ms), None)
        if i is not None:
            return kind, i, lane[i].timeline_in_ms - random.randint(1, lane[i].timeline_in_ms - lane[i - 1].timeline_out_ms)
        kind, i = 'delete', random.randrange(1, len(lane) - 1)
    if kind == 'delete':
        return kind, i, None
    if room < 400:
        return kind if kind == 'trim' else 'delete', i, (clip.timeline_in_ms, clip.timeline_out_ms - 1)
    at = clip.timeline_in_ms + random.randrange(100, room - 100)
    if kind == 'trim':
        return kind, i, random.choice(((clip.timeline_in_ms, at), (at, clip.timeline_out_ms), (at - 50, at + 50)))
    return kind, i, at


@pytest.mark.parametrize('seed', range(16))
def test_everyday_edits_keep_the_transitions_the_ordinary_ones_do(shell, seed):
    from twobyteasr.timeline.studio_clip_edit import clip_edit_command, playhead_edit_command
    from twobyteasr.timeline.studio_selection import delete_selection_command
    random = Random(seed)
    data = film(random)
    if seed % 2:            # beside music of its own no clip is moved or trimmed this way
        data['audio_tracks'].pop()
        data['studio_state']['audio_keyframes'].pop('A2')
    page, plain, stack = shell(opened(data)), SubtitleProject.from_dict(data), QUndoStack()
    seen = [(marks(plain), clips(plain))]
    done = set()
    for _ in range(10):
        kind, i, at = everyday(random, plain)
        ours, theirs = (project.video_tracks[0].clips[i] for project in (page.project, plain))
        if kind == 'delete':
            taken = native_intent.delete(page, ClipSelection({ours.id}))
            command = delete_selection_command(plain, ClipSelection({theirs.id}))
        elif kind in ('trim', 'move'):
            times = dict(start=at) if kind == 'move' else dict(start=at[0], end=at[1])
            taken = native_intent.clip(page, 'V1', kind, dict(times, clip_id=ours.id))
            command = clip_edit_command(plain, 'V1', kind, clip_id=theirs.id, **times)
        else:
            page.timeline.playhead_ms = at
            taken = native_intent.playhead(page, kind, at)
            command = playhead_edit_command(plain, kind, at)
        assert taken or not seed % 2 and kind in ('trim', 'move'), (kind, i, at)
        if not taken:
            continue
        stack.push(command)
        done.add(kind)
        seen.append((marks(plain), clips(plain)))
        assert (marks(page.project), clips(page.project)) == seen[-1], (kind, i, at)
        assert written(page) == seen[-1][0]
    assert len(done) > 1
    for before in reversed(seen[:-1]):
        page.undo_stack.undo()
        assert (marks(page.project), clips(page.project)) == before and written(page) == before[0]
    for after in seen[1:]:
        page.undo_stack.redo()
        assert (marks(page.project), clips(page.project)) == after


def test_the_ordinary_cut_decides_where_the_play_range_is_cut_out(shell):
    data = film(Random(0))
    data['edit_sequence'].update(in_point_ms=8000, out_point_ms=12000)
    page = shell(opened(data))
    before = marks(page.project)
    assert not cut(page, 6000, 14000, False)
    assert marks(page.project) == before == written(page)
    assert native_projection.along(page.project, dict(op='ripple', start=6000, end=14000))[0] == 'playback range is cut out'


def test_an_edit_nobody_told_the_writer_of_is_not_written_over(shell):
    """The writer compares what it is told a field was with what it holds; a wrong move of a mark is refused too."""
    page = shell(opened(film(Random(1))))
    client = attached(page.project).client
    head, before = attached(page.project).head, written(page)
    start, end = 20000, 24000
    command = dict(op='ripple', start=start, end=end)
    command.update(native_projection.along(page.project, command)[1])
    good = native_projection.with_transitions(
        page.project, command, lambda c: client.request('studio_plan', target='1' * 32, command=c))['along']
    where = {record[0][1]: i for i, record in enumerate(good)}

    def refused(change):
        from copy import deepcopy
        records = deepcopy(good)
        change(records)
        with pytest.raises(RuntimeError, match='unsupported'):
            client.request('studio_native', parent=head, target='1' * 32, publish_token='0' * 32,
                           command=dict(op='ripple', start=start, end=end, along=records))
        assert written(page) == before
    refused(lambda r: r[where['markers']][1][0][0].update(label='Other'))
    refused(lambda r: r[where['markers']][2][0][-1].update(time_ms=1))
    refused(lambda r: r[where['markers']][2][0].pop())
    refused(lambda r: r[where['chapter_bar']][2][0].update(enabled=False))
    refused(lambda r: r[where['out_point_ms']][2].__setitem__(0, 5))
    refused(lambda r: r[where['audio_keyframes']][2][0].pop('A2'))
    refused(lambda r: r.pop(where['audio_keyframes']))
    refused(lambda r: r.pop(where['clip_transitions']))
    refused(lambda r: r[where['clip_transitions']][2][0].append(dict(r[where['clip_transitions']][2][0][0], id='new')))
    refused(lambda r: r[where['clip_transitions']][2][0].append(r[where['clip_transitions']][2][0][0]))
    refused(lambda r: r.append(r[0]))
    refused(lambda r: r.append([['studio_state', 'title'], ['a'], ['b']]))


def test_a_cut_that_cannot_be_shown_puts_the_marks_back(shell, monkeypatch):
    page = shell(opened(film(Random(2))))
    before = marks(page.project), clips(page.project)
    owner = vars(page.project)['_formal_owner']

    def broken(snapshot):
        raise ValueError('no room')
    monkeypatch.setattr(owner, 'publish', broken)
    with pytest.raises(ValueError):
        cut(page, 20000, 24000, True)
    monkeypatch.undo()
    assert (marks(page.project), clips(page.project)) == before
    assert written(page) == before[0]


def test_marks_do_not_make_a_cut_read_the_whole_film(shell, monkeypatch):
    from twobyteasr.timeline import studio_clip_edit
    page = shell(opened(film(Random(3))))
    for name in ('_working_copy', '_prepare_ripple_ranges'):
        monkeypatch.setattr(studio_clip_edit, name, lambda *a, **k: pytest.fail('the whole project was copied'))
    lent = vars(page.project)['_formal_owner'].cue_borrows
    assert cut(page, 20000, 24000, False)
    page.undo_stack.undo()
    page.undo_stack.redo()
    assert vars(page.project)['_formal_owner'].cue_borrows == lent and 'cues' not in vars(page.project)


@pytest.mark.parametrize('managed', (True, False))
@pytest.mark.parametrize('seed', range(4))
def test_a_change_of_the_transitions_is_the_ordinary_one_and_copies_no_clip(shell, monkeypatch, managed, seed):
    from twobyteasr.projects import studio_runtime_state
    from twobyteasr.studio import studio_transition_ui
    from twobyteasr.timeline import studio_clip_edit, studio_media_pool
    from twobyteasr.timeline.studio_transitions import set_transition
    random = Random(seed)
    data = film(random)
    if seed == 3:
        data['studio_state'].pop('clip_transitions')
    plain, shown = SubtitleProject.from_dict(data), []

    def change(kind, i, length):
        def mutate(project):
            if kind == 'set':
                key = f'v{i}'
                set_transition(project, 'video', 'V1', key, f'v{i + 1}', 'seam', length, look=dict(id='push', direction='left'))
            else:
                rows = project.studio_state.get('clip_transitions', [])
                project.studio_state['clip_transitions'] = [row for k, row in enumerate(rows) if k != i % max(1, len(rows))]
        return mutate
    steps = [change(random.choice(('set', 'set', 'drop')), random.randrange(38), random.choice((80, 600))) for _ in range(5)]
    expected = [plain.studio_state.get('clip_transitions')]
    for mutate in steps:
        working = studio_clip_edit._working_copy(plain)
        mutate(working)
        studio_clip_edit._finalize_edit(plain, working, 'x').redo()
        expected.append(plain.studio_state.get('clip_transitions'))

    project = opened(data) if managed else SubtitleProject.from_dict(data)
    if managed:
        page = shell(project)
    else:
        page = SimpleNamespace(project=project, undo_stack=QUndoStack(), save_state=SimpleNamespace(setText=print),
                               timeline=SimpleNamespace(playhead_ms=0))
    page.timeline.update = lambda: None
    page._sync_multitrack_preview_at = shown.append
    held = lambda: [(id(clip), vars(clip) | {}) for track in (*project.video_tracks, *project.audio_tracks) for clip in track.clips]
    lanes = held()
    for module, name in ((studio_clip_edit, '_working_copy'), (studio_media_pool, 'validate_media_graph')):
        monkeypatch.setattr(module, name, lambda *a, **k: pytest.fail('every clip was looked at'))
    # New transitions are given names of their own; everything else has to be the same.
    now = lambda: _plain(project, 'studio_state').get('clip_transitions')
    named = lambda rows: rows if rows is None else [dict(row, id=0) for row in rows]
    for mutate, after in zip(steps, expected[1:]):
        assert studio_transition_ui.push_transitions(page, mutate, 'x')
        assert named(now()) == named(after)
    if managed:         # what changed nothing is no step there
        expected = expected[:1] + [now for was, now in zip(expected, expected[1:]) if now != was]
    steps = expected[1:]
    shown.clear()
    for before in reversed(expected[:-1]):
        page.undo_stack.undo()
        assert named(now()) == named(before)
    for after in expected[1:]:
        page.undo_stack.redo()
        assert named(now()) == named(after)
    assert len(shown) == 2 * len(steps)
    assert lanes == held()
    if managed:
        assert 'cues' not in vars(project) and written_transitions(page) == now()


def written_transitions(page):
    return attached(page.project).client.request('studio_snapshot')['studio_state']['clip_transitions']
