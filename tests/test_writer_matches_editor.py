"""Any mix of everyday edits gives the same project with and without the Rust writer.

After each edit the editor, the writer and the plain Python program agree; what is saved is what was on
the screen; it opens again; and the way back leads to the first captions.
"""
import copy
from functools import partial
import os
from types import SimpleNamespace

import pytest
from hypothesis import HealthCheck, given, settings, strategies as st

from twobyteasr.projects.document_read import read_cues
from twobyteasr.subtitle_rules import subtitle_translation as tr
from tests.writer_desk import Desk, alike, needs_writer, same, spoken

TALK = [
    ('a', 1000, 5000, [('今天', 1000, 1900), ('我们', 2200, 2900), ('去吃', 3100, 3900), ('火锅', 4200, 4900)]),
    ('b', 5200, 7000, [('好', 5200, 5900), ('啊', 6000, 6900)]),
    ('c', 7500, 9000, []),
    ('d', 9400, 13000, [('那', 9400, 9900), ('几点', 10000, 11000), ('见面', 11500, 12800)]),
    ('e', 14000, 16000, [('明天', 14000, 14800), ('见', 15000, 15900)]),
    ('f', 17000, 19000, []),
]
FILMS = {
    'plain': {},
    'translated': dict(translations=True),
    'range': dict(points=(1500, 18000)),
    'never cut': dict(fresh=True),
    'two voices': dict(talk=[
        ('a', 1000, 3200, [('今天', 1000, 1900), ('我们', 2200, 3100)]),
        ('b', 3080, 6000, [('好', 3080, 3900), ('啊', 4000, 5900)], 'S01'),
        ('c', 5700, 9000, [('那', 5700, 6900), ('几点', 7000, 8900)]),
        ('d', 8850, 9400, [], 'S01'),
        ('e', 9400, 13000, [('明天', 9400, 11000), ('见', 11500, 12800)]),
        ('f', 9400, 12000, [('嗯', 9400, 12000)], 'S01'),
    ]),
    'stored in another order': dict(order=(2, 0, 1, 5, 4, 3)),
    'sound alone': dict(sound=True),
    # The editor cuts these itself, by its own rules, and the writer takes the result.
    'picture alone': dict(silent=True),
    'with markers': dict(markers=(1000, 6500, 9000)),
    'with a sound curve': dict(curve=True),
    'with moving captions': dict(moving=True),
}


def film(movie, kind):
    options = FILMS[kind]
    data = spoken(movie, options.get('talk', TALK), count=8)
    if options.get('order'):
        data['cues'] = [data['cues'][place] for place in options['order']]
    if options.get('translations'):
        texts = {'a': 'Hot pot today', 'c': 'No words', 'e': 'See you'}
        said = {row['id']: row['text'] for row in data['cues']}
        data['generation_metadata'] = dict(translations=texts, translation_records=dict(
            tr._empty_container(), records={key: tr._record(text, said[key], origin='manual') for key, text in texts.items()}))
    if options.get('fresh'):                # as recognition leaves it: the times of the words are in its evidence
        del data['studio_state']['caption_timeline']
    if options.get('sound'):                # a recording without a picture
        data.update(video_tracks=[], av_track_groups=[], edit_sequence=dict(empty_timeline=True))
        data['audio_tracks'] = [dict(id='voice', name='Voice', clips=[
            dict(clip, linked_video_clip_id='', link_group_id='') for clip in data['audio_tracks'][0]['clips']])]
    if options.get('silent'):
        data.update(audio_tracks=[], av_track_groups=[])
    if options.get('markers'):
        data['edit_sequence']['markers'] = [dict(id=f'm{at}', time_ms=at, label=f'at {at}') for at in options['markers']]
    if options.get('curve'):
        data['studio_state']['audio_keyframes'] = {data['audio_tracks'][0]['id']: dict(
            manual=[[600, 0.0, 'linear'], [900, -20.0, 'linear'], [1500, -20.0, 'linear'], [1800, 0.0, 'linear']])}
    if options.get('moving'):
        for cue in data['cues']:
            keys = dict(position_x=[[0, 0.0, 'linear'], [1500, 150.0, 'linear']], opacity=[[200, 1.0, 'hold'], [900, 0.4, 'linear']])
            cue['transform'] = {**cue.get('transform', {}), 'language_layers': dict(original=dict(keyframes=keys))}
    if options.get('points'):
        data['edit_sequence'].update(in_point_ms=options['points'][0], out_point_ms=options['points'][1])
    return data


def _cue(project, number):
    rows = sorted(read_cues(project), key=lambda row: (row.start_ms, row.end_ms, row.id))
    return rows[number % len(rows)]


def retype(project, number, text):
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    cue = _cue(project, number)
    if cue.text == text:
        raise ValueError('nothing to change')
    return SetCueFieldsCommand(project, cue.id, {'text': text}, '编辑字幕')


def translate(project, number, text):
    from twobyteasr.studio.studio_bilingual import ManualTranslationCommand
    cue = _cue(project, number)
    if (project.generation_metadata.get('translations') or {}).get(cue.id) == text:
        raise ValueError('nothing to change')
    return ManualTranslationCommand(project, cue, text)


def remove(project, number):
    from twobyteasr.timeline.studio_commands import delete_cues_command
    return delete_cues_command(project, {_cue(project, number).id}, None)


def join(project, number):
    from twobyteasr.timeline.studio_commands import merge_cues_command
    rows = sorted(project.cues, key=lambda row: (row.start_ms, row.end_ms, row.id))
    if len(rows) < 2:
        raise ValueError('one caption')
    at = number % (len(rows) - 1)
    return merge_cues_command(project, [rows[at].id, rows[at + 1].id], None)


def divide(project, number):
    from twobyteasr.timeline.studio_commands import split_cue_command
    cue = _cue(project, number)
    half = len(cue.text) // 2
    return split_cue_command(project, cue.id, (cue.start_ms + cue.end_ms) // 2, cue.text[:half], cue.text[half:], None)


def add(project, number):
    from twobyteasr.projects.studio_project import StudioCue
    from twobyteasr.timeline.studio_commands import add_cue_command
    end = max((row.end_ms for row in project.cues), default=0)
    return add_cue_command(project, StudioCue(f'typed{len(project.cues)}', end + 200, end + 900 + number, '手打的字幕', 'S00'))


def insert(project, number):
    """A caption typed into a pause, or over one that is there."""
    from twobyteasr.projects.studio_project import StudioCue
    from twobyteasr.timeline.studio_commands import add_cue_command
    start = 700 + number * 2300
    return add_cue_command(project, StudioCue(f'between{len(read_cues(project))}', start, start + 150, '中间的字幕', 'S00'))


def mark(project, number):
    from twobyteasr.timeline.studio_edit_sequence import TimelineMarker
    from twobyteasr.timeline.timeline_markers import marker_command
    return marker_command(project, TimelineMarker(f'mark-{number}', number * 2300, str(number)))


def chapters(project, number):
    from twobyteasr.studio.chapter_bar_ui import ChapterBarCommand
    rows = [dict(id=f'chapter-{i}', start_ms=at, end_ms=at + 1500 * (number + 1), title=str(i))
            for i, at in enumerate(range(0, 18_000, 1500 * (number + 1)))]
    return ChapterBarCommand(SimpleNamespace(project=project), dict(enabled=True, chapters=rows))


def points(project, number):
    from twobyteasr.timeline.studio_edit_commands import EditSequenceCommand
    from twobyteasr.timeline.studio_edit_sequence import sequence_of
    sequence = copy.deepcopy(sequence_of(project))
    end = max(part.timeline_out_ms for part in sequence.segments)
    wanted = end * number // 20, end * (number + 9) // 20
    if (sequence.in_point_ms, sequence.out_point_ms) == wanted:
        raise ValueError('they are there')      # with the writer this is no step; the plain program keeps an empty one
    sequence.in_point_ms, sequence.out_point_ms = wanted
    return EditSequenceCommand(project, sequence, None, '入点和出点')


def dissolve(project, number):
    from twobyteasr.timeline.studio_media_commands import media_graph_command
    from twobyteasr.timeline.studio_transitions import set_transition
    track = next(iter(project.video_tracks), None)
    if track is None:
        raise ValueError('no picture')
    pairs = [(one.id, two.id) for one, two in zip(track.clips, track.clips[1:]) if one.timeline_out_ms == two.timeline_in_ms]
    if not pairs:
        raise ValueError('no seam')
    return media_graph_command(project, '转场', lambda working: set_transition(working, 'video', track.id, *pairs[number % len(pairs)]))


def louder(project, number):
    from twobyteasr.timeline.clip_gain import clip_gains_command
    sounds = [(track.id, clip.id) for track in project.audio_tracks for clip in track.clips]
    return clip_gains_command(project, {sounds[number % len(sounds)]: number - 5.5})


times = st.integers(0, 420).map(lambda n: n * 50)
numbers = st.integers(0, 7)
texts = st.sampled_from(['改过的字', '去吃火锅吧', 'New words'])
steps = st.one_of(
    st.tuples(st.sampled_from(['ripple_start', 'ripple_end', 'split']), times),
    st.tuples(st.just('range'), times, st.sampled_from([100, 700, 2000, 5000])),
    st.tuples(st.just('retype'), numbers, texts),
    st.tuples(st.just('translate'), numbers, texts),
    st.tuples(st.sampled_from(['remove', 'join', 'divide', 'add', 'insert']), numbers),
    # What the cut has to take along beside the captions.
    st.tuples(st.sampled_from(['mark', 'chapters', 'points', 'dissolve', 'louder']), numbers),
    st.tuples(st.sampled_from(['undo', 'redo', 'save', 'reopen'])),
)


def do(desk, step):
    """Whether the step was refused. The two programs must also agree on that."""
    name, *values = step
    before = desk.meaning()
    try:
        if name in ('ripple_start', 'ripple_end', 'split'):
            desk.key(name, *values)
        elif name == 'range':
            desk.cut(values[0], values[0] + values[1])
        elif name in ('undo', 'redo'):
            getattr(desk.stack, name)()
        elif name == 'retype':
            desk.type(partial(retype, number=values[0], text=values[1]), partial(_cue, number=values[0]), values[1])
        elif name == 'insert':                  # the window does not borrow the captions to add one
            desk.stack.push(insert(desk.project, *values))
        elif name == 'save':
            desk.save()
        elif name == 'reopen':
            desk.save()
            desk.reopen()
        else:
            desk.push(partial(globals()[name], number=values[0], **({'text': values[1]} if len(values) > 1 else {})))
    except ValueError:
        same(before, desk.meaning(), f'{step} was refused and still changed something')
        return True
    return False


def walk(tmp_path, monkeypatch, kind, route):
    needs_writer()
    data = film(tmp_path/'film.mp4', kind)
    desks = {}
    try:
        for rust in (False, True):
            monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', '1' if rust else '0')
            desks[rust] = Desk(data, tmp_path/f'{rust}.2byteproj', rust=rust)
        plain, desk = desks[False], desks[True]
        first, start = desk.meaning(), desk.head
        for number, step in enumerate(route):
            refused = []
            for rust, each in desks.items():
                monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', '1' if rust else '0')
                refused.append(do(each, step))
            assert refused[0] == refused[1], f'{number} {step}: refused by {refused}'
            seen = desk.meaning()
            same(alike(plain.meaning(), seen), seen, f'{number} {step}: the plain program -> with the writer')
            same(desk.writer(), seen, f'{number} {step}: the writer -> the editor')
            desk.copies_agree(f'{number} {step}')
            plain.copies_agree(f'{number} {step}, the plain program')
            desk.rest()
            same(seen, desk.meaning(), f'{number} {step}: a moment of rest')
            desk.copies_agree(f'{number} {step}, after a rest')
        head, before = desk.head, desk.meaning()
        for rust, each in desks.items():
            monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', '1' if rust else '0')
            assert not do(each, ('reopen',))
        seen = desk.meaning()
        same(alike(plain.meaning(), seen), seen, 'opened again: the plain program -> with the writer')
        same(desk.writer(), desk.meaning(), 'the writer -> the editor, opened again')
        if desk.head != start:
            desk.stack.checkout(start)
            same(first, desk.meaning(), 'the first captions -> back at the first step')
            desk.save()
            desk.stack.checkout(head)
            # Opening may find lost word times again; the step itself was made without them.
            assert desk.meaning() == before or not same(seen, desk.meaning(), 'the last step -> forward again')
            desk.save()
    finally:
        for desk in desks.values():
            desk.close()


@pytest.mark.parametrize('kind', FILMS)
def test_any_mix_of_edits(tmp_path_factory, kind):
    @settings(max_examples=int(os.getenv('WRITER_EXAMPLES', '12')), deadline=None, database=None, print_blob=False,
              derandomize='WRITER_SEED' not in os.environ, suppress_health_check=list(HealthCheck))
    @given(route=st.lists(steps, min_size=1, max_size=7))
    def explore(route):
        with pytest.MonkeyPatch.context() as patch:
            walk(tmp_path_factory.mktemp('walk'), patch, kind, route)
    explore()


CUTS = {
    'Q in the middle of a sentence': [('ripple_start', 3000)],
    'W in the middle of a sentence': [('ripple_end', 3000)],
    'a range inside one sentence': [('range', 2000, 2000)],
    'a cut through a word': [('range', 2400, 100)],
    'a cut between words': [('range', 1950, 200)],
    'a caption without word times': [('range', 8000, 500)],
    'a piece is cut again': [('range', 2000, 2000), ('range', 2300, 300), ('undo',), ('undo',), ('redo',), ('redo',)],
    'a piece is retyped, moved and saved': [('range', 2000, 2000), ('retype', 1, '去吃火锅吧'), ('range', 0, 700), ('reopen',),
                                            ('range', 1000, 100)],
    'a typed caption is joined': [('add', 0), ('join', 5), ('reopen',), ('undo',)],
    'a retyped caption is cut': [('retype', 0, '改过的字'), ('range', 2000, 700), ('retype', 0, 'New words'), ('undo',), ('undo',),
                                 ('redo',), ('reopen',), ('range', 1500, 200)],
    'a retyped caption goes and comes back': [('retype', 0, '改过的字'), ('range', 900, 5000), ('save',), ('undo',), ('save',), ('undo',),
                                              ('redo',), ('redo',), ('retype', 1, 'New words'), ('range', 0, 9000), ('undo',)],
    'a translated caption goes and comes back': [('range', 900, 5000), ('undo',), ('redo',), ('undo',), ('translate', 0, 'New words'),
                                                 ('range', 900, 9000), ('save',), ('undo',), ('undo',), ('redo',), ('redo',)],
    'a cut takes the next voice away': [('range', 3080, 3000), ('undo',), ('redo',), ('reopen',), ('range', 2900, 100)],
    'a cut ends in the next voice': [('range', 2500, 1000), ('range', 5000, 700), ('undo',), ('undo',), ('redo',)],
    'a piece is joined again': [('range', 2000, 2000), ('join', 0), ('undo',), ('save',), ('join', 1)],
}


@pytest.mark.parametrize('kind', FILMS)
@pytest.mark.parametrize('name', CUTS)
def test_cut_captions(tmp_path, monkeypatch, kind, name):
    walk(tmp_path, monkeypatch, kind, CUTS[name])


# Found by the runs above, made as short as they go.
@pytest.mark.parametrize('kind, route', [
    ('plain', [('range', 12200, 2000), ('reopen',), ('range', 2700, 700)]),
    ('plain', [('translate', 7, '改过的字')]),
    ('plain', [('add', 2), ('undo',), ('split', 850), ('remove', 0), ('undo',)]),
    ('range', [('translate', 4, '改过的字'), ('reopen',), ('join', 0)]),
    ('translated', [('join', 5)]),
    ('translated', [('join', 7), ('translate', 7, 'New words')]),
    ('translated', [('range', 6750, 2000), ('divide', 0), ('reopen',), ('remove', 2)]),
    ('plain', [('range', 1000, 2000), ('ripple_end', 1950)]),
    ('translated', [('ripple_end', 18350), ('range', 15550, 100), ('undo',), ('ripple_end', 6600)]),
    # The only translation goes with its caption, or is cleared: the bank stays (2026-12-25, the save was refused).
    *((kind, [('translate', at, 'xx'), ('save',), ('remove', at), ('save',), ('undo',), ('save',), ('undo',), ('redo',), ('redo',)])
      for kind in ('two voices', 'never cut') for at in (0, 2)),
    # Words typed into a joined caption were refused by the quick way, and nobody took them (2026-12-25).
    *((kind, [('join', at), ('retype', at, 'xx'), ('save',), ('undo',), ('undo',), ('redo',), ('redo',)])
      for kind in ('plain', 'range', 'stored in another order') for at in (0, 2)),
    # A recording without a picture got a second sound track with every cut, and the way back was refused (2026-12-25).
    *(('sound alone', [cut, ('save',), ('undo',), ('save',), ('redo',), ('undo',)]) for cut in (
        ('ripple_start', 3000), ('ripple_end', 3000), ('range', 2000, 2000), ('split', 3000), ('louder', 1))),
    # A caption that a cut of the editor took away whole came back in the helper process; packed there, the history was refused
    # at every save after it (2026-12-25). In the second route the writer had written that caption before.
    *((kind, [*before, ('range', 900, 5000), ('range', 100, 300), ('undo',), ('save',), ('range', 100, 300), ('save',), ('undo',), ('save',)])
      for kind in ('picture alone', 'with markers', 'with a sound curve')
      for before in ((), (('retype', 0, 'x'),), (('retype', 1, 'x'), ('translate', 1, 'y')))),
    # The caption after an added one got a new place in the tree, and the next cut left its word times behind: every save was
    # refused from then on (2026-12-25).
    *((kind, [('insert', at), ('range', cut, 300), ('save',), ('undo',), ('save',), ('undo',), ('redo',), ('redo',), ('save',)])
      for kind in ('plain', 'with markers', 'picture alone', 'stored in another order', 'two voices')
      for at, cut in ((0, 800), (2, 7100), (4, 13_200), (2, 5000))),
    # Which translations there are, after steps back and cuts of other kinds (2026-12-25: every save was refused).
    ('plain', [('retype', 0, 'x'), ('translate', 0, 'other')]),
    *((kind, route) for kind in ('plain', 'translated') for route in (
        [('translate', 0, 'New words'), ('range', 900, 5000), ('divide', 0), ('save',), ('undo',), ('save',), ('undo',), ('save',),
         ('undo',), ('save',)],
        [('translate', 0, 'New words'), ('range', 900, 5000), ('retype', 1, 'more'), ('undo',), ('save',), ('undo',), ('save',),
         ('undo',), ('save',)],
        [('translate', 0, 'New words'), ('remove', 0), ('save',), ('undo',), ('save',), ('undo',), ('save',)],
        [('range', 900, 5000), ('translate', 0, 'New words'), ('split', 9000), ('undo',), ('undo',), ('save',), ('undo',), ('save',)],
        [('translate', 0, 'one'), ('translate', 1, 'two'), ('undo',), ('undo',), ('save',), ('redo',), ('save',)])),
])
def test_orders_that_once_failed(tmp_path, monkeypatch, kind, route):
    walk(tmp_path, monkeypatch, kind, route)
