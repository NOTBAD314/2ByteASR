"""Moving clips keeps every picture, linked sound, word and key at the same moment of its clip, and leaves the rest.

The film of ``sync_marks`` has known times on every item. Each step says which items go where; that is worked out here
and not with the code under test. The same must hold after undo, redo, saving and opening again."""
import os
import random

import pytest

from tests.sync_marks import LOCKED, document, exported, film, linked_wrong, marks, untouched
from tests.test_history_returns_to_every_step import head, workspace
from tests.test_managed_recognition_project_20261207 import opened
from twobyteasr.projects.studio_project import load_project, save_project
from twobyteasr.projects.studio_revisions import EDIT_JOURNAL_KEY
from twobyteasr.timeline.managed_caption_splice import prepare_intervals
from twobyteasr.timeline.studio_clip_edit import clip_edit_command, reassign_clips_command, ripple_ranges_command
from twobyteasr.timeline.studio_commands import EditCueIntervalsCommand
from twobyteasr.timeline.studio_selection import ClipSelection, move_selection_command
from twobyteasr.timeline.timeline_cue_gesture import CueInterval

SEEDS = int(os.environ.get('SYNC_SEEDS', 3))
WAYS = ('ordinary', 'large', 'first edit')
MUSIC, FIXED = 'music', {'picture kept', 'sound kept 0', 'caption held', 'sound music 0'}


def ready(folder, way):
    """``large``: kept in the indexed tree of an opened file. ``first edit``: captions still on the clock of the film."""
    path = save_project(film(folder, 'film' if way == 'first edit' else 'timeline'), folder/'start.2byteproj')
    project = opened(path, managed=way == 'large')
    assert (vars(project)['_formal_owner'].legacy is False) == (way == 'large')
    return project


def items_of(ids):
    return {name for key in ids for name in ((f'picture {key}', f'sound {key} 0', f'sound {key} 1') if key in ('x', 'z') else (f'caption {key}',))}


def moved(before, ids, delta, lane=None, speaker=None):
    """The marks after ``ids`` went ``delta`` later, their pictures to track ``lane``. A caption that follows a picture
    without moving along takes its place from another moment of it: only its own keys are compared."""
    going, after = items_of(ids), {}
    apart = ('x' in ids) != ('carried' in ids)
    for item, row in before.items():
        rows = {}
        for mark, (time, *look) in row.items():
            if item in going:
                time += delta
                if item.startswith('picture') and lane:
                    look = [*look[:-1], lane]
                if mark == 'start' and speaker:
                    look = [speaker]
            rows[mark] = (time, *(look[:1] if item == 'caption carried' and apart and mark.startswith('key') else look))
        after[item] = rows
    return after


def rippled(before, a, b):
    """The marks after ``[a, b)`` was cut out of everything but the music and what is locked. A caption that the cut
    goes through is left out: ``test_a_cut_moves_everything_in_a_large_project`` has those."""
    after = {}
    for item, row in before.items():
        if item in FIXED:
            after[item] = row
            continue
        if item.startswith('caption'):
            start, end = row['start'][0], row['end'][0]
            if start < b and end > a and not a <= start < end <= b:
                after[item] = None
                continue
        rows = {mark: (time if time < a or mark == 'end' and time == a else time - (b - a), *look)
                for mark, (time, *look) in row.items() if not a <= time < b or mark == 'end' and time == a}
        if rows and not (item.startswith('caption') and 'start' not in rows):
            after[item] = rows
    return after


def wrong(expected, seen):
    rows = []
    for item in sorted(expected.keys() | seen.keys()):
        want, got = expected.get(item, {}), seen.get(item, {})
        if want is None:
            continue
        for mark in sorted(want.keys() | got.keys(), key=str):
            first, second = want.get(mark), got.get(mark)
            if first is None or second is None or tuple(first) != tuple(second[:len(first)]):
                rows.append((item, mark, 'expected', first, 'seen', second))
    return rows


def clip(project, key):
    return next((track, item) for track in project.video_tracks for item in track.clips if item.asset_id == key)


def one(project, before, delta=3000, key='x'):
    track, item = clip(project, key)
    return clip_edit_command(project, track.id, 'move', clip_id=item.id, start=item.timeline_in_ms + delta), moved(before, {key}, delta)


def several(project, before, delta=2500):
    track, item = clip(project, 'z')
    return (clip_edit_command(project, track.id, 'move', clip_id=item.id, start=item.timeline_in_ms + delta, clip_ids={'x', 'z'}),
            moved(before, {'x', 'z'}, delta))


def selected(ids, delta):
    def step(project, before, delta=delta):
        videos = {key for key in ids if key in ('x', 'z')}
        choice = ClipSelection(videos, set(), set(ids) - videos)
        return move_selection_command(project, choice, delta, locked_speakers=(LOCKED,)), moved(before, set(ids) - {'held'}, delta)
    return step


def by_sound(project, before):
    """Picked up by its second sound, on a lane of its own."""
    lane = next(track for track in project.audio_tracks if track.stream_ordinal == 1)
    choice = ClipSelection(set(), {next(item.id for item in lane.clips if item.asset_id == 'x')}, {'carried'})
    return move_selection_command(project, choice, 4200, locked_speakers=(LOCKED,)), moved(before, {'x', 'carried'}, 4200)


def lifted(ids, delta, lane):
    def step(project, before, delta=delta):
        source = clip(project, ids[0])[0]
        start = min(item.timeline_in_ms for item in source.clips if item.asset_id in ids)
        if lane:
            return reassign_clips_command(project, source.id, lane, ids, start=start + delta), moved(before, ids, delta, lane)
        command = reassign_clips_command(project, source.id, '', ids, start=start + delta, new_track_index=4)
        return command, moved(before, ids, delta, 'new')
    return step


def dragged(ids, delta, speaker=''):
    """The release of captions dragged on the timeline (``commit_timeline_edit``)."""
    def step(project, before, delta=delta):
        values = {key: (before[f'caption {key}']['start'][0] + delta, before[f'caption {key}']['end'][0] + delta,
                        speaker or before[f'caption {key}']['start'][1]) for key in ids}
        command = prepare_intervals(project, values, '调整字幕时间与轨道') or EditCueIntervalsCommand(
            project, {key: CueInterval(*value) for key, value in values.items()})
        return command, moved(before, ids, delta, speaker=speaker)
    return step


def closed(edge, key, into):
    def step(project, before):
        track, item = clip(project, key)
        at = item.timeline_in_ms + into
        a, b = (item.timeline_in_ms, at) if edge == 'ripple_start' else (at, item.timeline_out_ms)
        return clip_edit_command(project, track.id, edge, clip_id=item.id, time_ms=at, locked_speakers=(LOCKED,)), rippled(before, a, b)
    return step


def ranges(a, b):
    return lambda project, before: (ripple_ranges_command(project, [(a, b)], locked_speakers=(LOCKED,)), rippled(before, a, b))


STEPS = {
    'one later': one,
    'one earlier': lambda project, before: one(project, before, -4000),
    'fast one': lambda project, before: one(project, before, 5010, 'z'),
    'two of a lane': several,
    'by its second sound': by_sound,
    'picture and its caption': selected(('x', 'carried'), 3500),
    'pictures and captions': selected(('x', 'z', 'words', 'carried', 'swapped'), 1770),
    'a locked caption among them': selected(('x', 'carried', 'held', 'words'), -2300),
    'captions': selected(('words', 'carried', 'swapped', 'plain'), 1230),
    'one caption with replaced words': selected(('swapped',), 5000),
    'one caption with keys': selected(('late',), -1700),
    'captions dragged': dragged(('words', 'late'), 900),
    'caption to another speaker': dragged(('swapped',), 3300, 'S1'),
    'to another lane': lifted(('x',), 0, 'V3'),
    'to another lane later': lifted(('x',), 2600, 'V3'),
    'two to another lane': lifted(('x', 'z'), -1500, 'V3'),
    'to a new lane': lifted(('z',), 1000, ''),
    'two sounds to a new lane': lifted(('x',), 700, ''),
    'close before a cut': closed('ripple_start', 'x', 400),
    'close after a cut': closed('ripple_end', 'z', 4400),
    'close a stretch of film': ranges(16_400, 22_600),
    'close early': ranges(2000, 4300),
}


class Walk:
    """Pushes steps and compares every mark after each one, its undo and its redo."""

    def __init__(self, folder, way):
        self.folder, self.way, self.checks = folder, way, 0
        self.adopt(ready(folder, way))
        self.fixed, self.seen = untouched(self.project), marks(self.project)
        self.states = {}

    def adopt(self, project):
        self.project = project
        self.page, self.stack = workspace(project)

    def look(self, expected, name, when):
        seen = marks(self.project)
        assert not (bad := wrong(expected, seen)), (name, when, len(bad), bad[:6])
        assert untouched(self.project) == self.fixed, (name, when)
        assert not linked_wrong(self.project), (name, when)
        self.checks += 1
        return seen

    def step(self, name, make):
        before, first = document(self.project), self.seen
        self.states.setdefault(head(self.project), first)
        tracks = {track.id for track in self.project.video_tracks}
        command, expected = make(self.project, first)
        self.stack.push(command)
        made = {track.id for track in self.project.video_tracks} - tracks
        for item, row in expected.items():
            if row and item.startswith('picture') and 'new' in {look[-1] for look in row.values()}:
                assert len(made) == 1, (name, made)
                expected[item] = {mark: (*look[:-1], *made) if look[-1] == 'new' else look for mark, look in row.items()}
        after, second = document(self.project), self.look(expected, name, 'done')
        self.stack.undo()
        self.look(first, name, 'undone')
        self.same(document(self.project), before, name, 'undone')
        self.stack.redo()
        self.look(second, name, 'redone')
        self.same(document(self.project), after, name, 'redone')
        self.seen = self.states[head(self.project)] = second

    def same(self, now, then, name, when):
        from tests.test_a_cut_moves_everything_in_a_large_project import differences
        for value in (now, then):
            value['studio_state'].pop(EDIT_JOURNAL_KEY, None)
            # Notes a caption move leaves in the receipt; ``content`` of the history tests leaves them out as well.
            for receipt in value['studio_state'].get('caption_timeline', {}).get('instances', {}).values():
                receipt.pop('display_interval', None)
                if not receipt.get('word_clock_offset_ms'):
                    receipt.pop('word_clock_offset_ms', None)
        assert not (rows := differences(then, now)), (name, when, rows[:4])

    def reopen(self, name):
        path = save_project(self.project, self.folder/'saved.2byteproj')
        self.adopt(opened(path, managed=self.way == 'large') if self.way != 'first edit' else load_project(path))
        self.look(self.seen, name, 'opened again')

    def back(self, name):
        """The history that was saved with the file leads back to every step."""
        here = head(self.project)
        for node in (*self.states, here):
            if node != head(self.project):
                assert self.stack.checkout(node), (name, 'history', node)
            self.look(self.states[node], name, f'history {list(self.states).index(node)}')


@pytest.mark.parametrize('way', WAYS)
@pytest.mark.parametrize('name', STEPS)
def test_one_step(tmp_path, name, way):
    walk = Walk(tmp_path, way)
    walk.step(name, STEPS[name])
    walk.reopen(name)
    files = exported(walk.project)
    words = {mark[5:]: look[0] for row in walk.seen.values() for mark, look in row.items() if str(mark).startswith('word ')}
    assert len(words) > 20 and files.keys() == words.keys()
    assert not {letter: (at, files[letter]) for letter, at in words.items() if any(abs(at - time) > 10 for time in files[letter])}
    walk.back(name)


def pieces(project, *lanes):
    return [(track, item) for track in project.video_tracks if not track.locked and (not lanes or track.id in lanes) for item in track.clips]


def taken(before, clips, cues, delta, lane=None):
    """``moved`` for pieces of clips: only the marks inside the piece go."""
    after, whole = {}, lambda item: item.split()[1]
    parts = [item for _track, item in clips]
    x_marks = set(before.get('picture x', {}))
    x_going = {mark for mark in x_marks for part in parts if part.asset_id == 'x' and part.source_in_ms <= mark < part.source_out_ms}
    steady = x_going == x_marks if 'carried' in cues else not x_going
    for item, row in before.items():
        rows = {}
        for mark, (time, *look) in row.items():
            if item.startswith('caption'):
                going = whole(item) in cues
                if item == 'caption carried' and not steady and str(mark).startswith('key'):
                    look = look[:1]
            else:
                going = any(part.asset_id == whole(item) and part.source_in_ms <= mark < part.source_out_ms for part in parts)
                if going and lane and item.startswith('picture'):
                    look = [*look[:-1], lane]
            rows[mark] = (time + delta * going, *look)
        after[item] = rows
    return after


def by_chance(pick, project, before):
    """One edit of a kind and size that ``pick`` chooses, and the marks after it."""
    kind = pick.choice(('move', 'move', 'group', 'group', 'captions', 'drag', 'lane', 'lane', 'cut', 'edge'))
    delta = 10 * pick.randrange(-700, 701)
    cues = sorted(item.split()[1] for item in before if item.startswith('caption') and item != 'caption held' and '-part' not in item)
    some = set(pick.sample(cues, pick.randrange(1, len(cues) + 1)))
    if kind == 'move':
        track, item = pick.choice(pieces(project))
        with_it = {other.id for other in track.clips if pick.random() < .4} | {item.id}
        delta = max(delta, -item.timeline_in_ms)
        going = [(track, other) for other in track.clips if other.id in with_it]
        return kind, clip_edit_command(project, track.id, 'move', clip_id=item.id, start=item.timeline_in_ms + delta, clip_ids=with_it), taken(before, going, (), delta)
    if kind == 'group':
        going = [pair for pair in pieces(project) if pick.random() < .5]
        starts = [item.timeline_in_ms for _track, item in going] + [before[f'caption {key}']['start'][0] for key in some]
        delta = max(delta, -min(starts))
        choice = ClipSelection({item.id for _track, item in going}, set(), some | {'held'})
        return kind, move_selection_command(project, choice, delta, locked_speakers=(LOCKED,)), taken(before, going, some, delta)
    if kind in ('captions', 'drag'):
        delta = max(delta, -min(before[f'caption {key}']['start'][0] for key in some))
        return kind, dragged(sorted(some), delta)(project, before)[0] if kind == 'drag' else move_selection_command(
            project, ClipSelection(set(), set(), some), delta, locked_speakers=(LOCKED,)), taken(before, [], some, delta)
    if kind == 'lane':
        above = [pair for pair in pieces(project) if pair[0].id != project.video_tracks[0].id]
        if not above:
            raise ValueError('nothing above the film')
        track, item = pick.choice(above)
        going = [(track, other) for other in track.clips if other is item or pick.random() < .5]
        first = min(other.timeline_in_ms for _track, other in going)
        delta = max(delta, -first)
        lanes = [other.id for other in project.video_tracks[1:] if not other.locked and other is not track] + ['']
        lane, ids = pick.choice(lanes), [other.id for _track, other in going]
        command = reassign_clips_command(project, track.id, lane, ids, start=first + delta,
                                         **({} if lane else dict(new_track_index=len(project.video_tracks))))
        return kind, command, taken(before, going, (), delta, lane or 'new')
    if kind == 'cut':
        a = 100 * pick.randrange(0, 560)
        b = a + 100 * pick.randrange(3, 60)
        return f'{kind} {a} {b}', *ranges(a, b)(project, before)
    track, item = pick.choice(pieces(project))
    at = item.timeline_in_ms + 100 * pick.randrange(1, max(2, (item.timeline_out_ms - item.timeline_in_ms) // 100))
    edge = pick.choice(('ripple_start', 'ripple_end'))
    a, b = (item.timeline_in_ms, at) if edge == 'ripple_start' else (at, item.timeline_out_ms)
    return edge, clip_edit_command(project, track.id, edge, clip_id=item.id, time_ms=at, locked_speakers=(LOCKED,)), rippled(before, a, b)


@pytest.mark.parametrize('way', WAYS)
@pytest.mark.parametrize('seed', range(SEEDS))
def test_many_steps(tmp_path, seed, way):
    pick, walk, done, refused = random.Random(f'{seed}'), Walk(tmp_path, way), [], 0
    while len(done) < 8:
        before = document(walk.project)
        try:
            kind, command, expected = by_chance(pick, walk.project, walk.seen)
        except ValueError:                      # a taken place, or nothing there
            walk.same(document(walk.project), before, 'refused', 'refused')
            refused += 1
            continue
        done.append(kind)
        walk.step(' > '.join(done), lambda project, seen: (command, expected))
        if len(done) in (4, 8):
            walk.reopen(' > '.join(done))
    walk.back('the end')
    print('steps', len(done), 'refused', refused, 'checks', walk.checks)
