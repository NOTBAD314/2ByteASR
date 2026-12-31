"""Whatever a receipt changes, the managed projection leaves the document the receipt describes.

The whole-document route (``_plain`` + ``_replay`` + ``_apply``) is the reference: same receipts, same
document, field by field. The managed one must get there without giving the captions back.
"""
import copy
import random
from types import SimpleNamespace

import pytest

from twobyteasr.projects.document_read import read_fields
from twobyteasr.projects.edit_journal import changes
from twobyteasr.projects.save_ownership import access, bind_studio_reader, own_loaded_project
from twobyteasr.projects.studio_project import SubtitleProject
from twobyteasr.studio.field_projection import project_records
from twobyteasr.studio.history_drawer_ui import FIELDS, _plain
from twobyteasr.studio.managed_projection import project_managed
from twobyteasr.timeline.caption_interval_tree import CaptionTree
from twobyteasr.timeline.caption_revision import current

KEY = 'caption_timeline'


def receipt(cue):
    words = [dict(text=cue['text'], char_start=0, char_end=len(cue['text']), start_ms=cue['start_ms'],
                  end_ms=cue['end_ms'], evidence_ref='e')]
    return dict(source_cue_id=cue['id'], text=cue['text'], words=words, word_alignment='exact_token_text',
                word_base_interval=[cue['start_ms'], cue['end_ms']], word_base_words=copy.deepcopy(words),
                word_base_alignment='exact_token_text', word_clock_offset_ms=0, evidence_clock_offset_ms=0)


def document(count=90, *, ordered=True, statuses=False, translated=False, records=False, terms=False):
    cues = [dict(id=f'c{i}', speaker_id=f'S{i % 2}', start_ms=i * 1000, end_ms=i * 1000 + 800, text=f'字幕{i}',
                 evidence_refs=['e'] if i % 3 else []) for i in range(count)]
    if not ordered:
        cues[4], cues[9] = cues[9], cues[4]
    state = {KEY: dict(version=1, source_archive=['a'], instances={c['id']: receipt(c) for c in cues if c['evidence_refs']}),
             'manual_caption_text': {'c3': 1}}
    if statuses:
        state['cue_statuses'] = {'c1': 'reviewed', 'c5': 'pending'}
    if terms:
        state['term_word_overrides'] = {'c7': dict(text='字幕7', words=copy.deepcopy(receipt(cues[7])['words']))}
    meta = {'language': {'code': 'zh'}}
    if translated:
        meta['translations'] = {c['id']: f'line {c["id"]}' for c in cues[::2]}
    if records:
        meta['translation_records'] = dict(version=1, target='en', history=[], records={
            c['id']: dict(text=f'line {c["id"]}', origin='manual', manual_punctuation_epoch=i) for i, c in enumerate(cues[::2])})
    data = SubtitleProject.from_dict(dict(
        schema_version=1, project_id='p', media=dict(path='C:/m.mp4', duration_ms=count * 1000), cues=cues,
        speakers=[dict(id='S0', name='A'), dict(id='S1', name='B')], studio_state=state, generation_metadata=meta,
        asr_evidence={'e': dict(words=[])}, render_settings={'_cue_domain': 'timeline'})).to_dict()
    return data


def opened(data):
    project = SubtitleProject.from_dict(copy.deepcopy(data))
    own_loaded_project(project)
    bind_studio_reader(project)
    return project


def content(project):
    with access(project):
        return {name: _plain(project, name) for name in FIELDS if name != 'asr_evidence'}


def delta(before, after):
    result = []
    for name in before:
        if before[name] != after[name]:
            if name in ('studio_state', 'generation_metadata'):
                for key in before[name].keys() | after[name].keys():
                    a, b = before[name], after[name]
                    if key in a and key in b:
                        changes(a[key], b[key], [name, key], result)
                    else:
                        result.append([[name, key], [a[key]] if key in a else [], [b[key]] if key in b else []])
            else:
                changes(before[name], after[name], [name], result)
    return copy.deepcopy(result)


def managed(project):
    owner = vars(project)['_formal_owner']
    return not owner.legacy and current(project) is not None


def carried(project):
    """What a view was told of all captions is what reading all of them says. The names it was told of."""
    root = current(project)
    told = {name: vars(root)[name] for name in ('_identities', '_has_derived', '_untranslated') if name in vars(root)}
    for name in told:
        del vars(root)[name]
    now = dict(_identities=root.identities(), _has_derived=root._derived(), _untranslated=root.untranslated())
    assert told == {name: now[name] for name in told}
    vars(root).update(told)
    return told.keys()


def edit(data, rng, steps=None):
    """One edit of a document by hand; several captions, banks and settings in one receipt."""
    data = copy.deepcopy(data)
    cues, state, meta = data['cues'], data['studio_state'], data['generation_metadata']
    line = state.setdefault(KEY, dict(version=1, instances={}))
    receipts = line['instances']
    for _ in range(steps or rng.randint(1, 5)):
        at = rng.randrange(len(cues))
        cue = cues[at]
        kind = rng.randrange(17)
        if kind == 0:
            del cues[at]
        elif kind == 1:
            receipts.pop(cues.pop(at)['id'], None)
        elif kind == 2:
            new = dict(copy.deepcopy(cue), id=f'n{rng.randrange(10**9)}', start_ms=cue['end_ms'], end_ms=cue['end_ms'] + 100)
            cues.insert(at + 1, new)
            receipts[new['id']] = receipt(new)
        elif kind == 3:
            cue['text'] += '改'
            if cue['id'] in receipts:
                receipts[cue['id']]['text'] = cue['text']
        elif kind == 4:
            cue['appearance_override'] = {'size': rng.randrange(40)}
            cue['appearance_generation'] += 1
        elif kind == 5:
            by = rng.choice((-300, 90, 700))
            cue['start_ms'], cue['end_ms'] = max(0, cue['start_ms'] + by), max(0, cue['start_ms'] + by) + 500
        elif kind == 6:
            for later in cues[at:]:
                later['start_ms'] += 250
                later['end_ms'] += 250
                if later['id'] in receipts:
                    for word in receipts[later['id']]['words']:
                        word['start_ms'] += 250
                        word['end_ms'] += 250
        elif kind == 7:
            state.setdefault('cue_statuses', {})[cue['id']] = rng.choice(('reviewed', 'pending'))
        elif kind == 8 and state.get('cue_statuses'):
            if rng.random() < .5:
                del state['cue_statuses']
            else:
                state['cue_statuses'].pop(next(iter(state['cue_statuses'])))
        elif kind == 9:
            state.setdefault('term_word_overrides', {})[cue['id']] = dict(text=cue['text'], words=[])
        elif kind == 10 and state.get('term_word_overrides'):
            state['term_word_overrides'].pop(next(iter(state['term_word_overrides'])))
        elif kind == 11:
            meta.setdefault('translations', {})[cue['id']] = f'new {rng.randrange(99)}'
            if 'translation_records' in meta:
                meta['translation_records']['records'][cue['id']] = dict(
                    text=meta['translations'][cue['id']], origin='manual', manual_punctuation_epoch=rng.randrange(9))
        elif kind == 12 and meta.get('translations'):
            key = next(iter(meta['translations']))
            del meta['translations'][key]
            meta.get('translation_records', {}).get('records', {}).pop(key, None)
        elif kind == 13:
            line['source_archive'] = [rng.randrange(99)]
        elif kind == 14:
            state['manual_caption_text'] = {cue['id']: rng.randrange(9)}
            state[f'extra{rng.randrange(3)}'] = {'n': rng.randrange(9)}
            state.pop(f'extra{rng.randrange(3)}', None)
        elif kind == 15:
            data['speakers'][0]['name'] = f'甲{rng.randrange(99)}'
            meta[f'note{rng.randrange(3)}'] = [rng.randrange(9)]
        elif kind == 16:
            cue['speaker_id'] = 'S0' if cue['speaker_id'] == 'S1' else 'S1'
    if not receipts and rng.random() < .3:
        state.pop(KEY)
    return data


KINDS = dict(plain={}, stored_out_of_order=dict(ordered=False), reviewed=dict(statuses=True, terms=True),
             translated=dict(translated=True), recorded=dict(translated=True, records=True, ordered=False, statuses=True))


@pytest.mark.parametrize('kind', KINDS)
@pytest.mark.parametrize('seed', range(6))
def test_every_receipt_leaves_the_document_it_describes_and_the_captions_managed(kind, seed):
    rng = random.Random(f'{kind}{seed}')
    project = opened(document(**KINDS[kind]))
    page = SimpleNamespace(project=project)
    states = [content(project)]
    patches = []
    carried(project)
    for _ in range(7):
        target = edit(states[-1], rng)
        # What the document says is what a project built from it says.
        target = content(opened({**document(**KINDS[kind]), **target}))
        patches.append(delta(states[-1], target))
        project_records(page, [dict(delta=patches[-1], reverse=False)])
        assert managed(project)
        carried(project)
        assert content(project) == target
        states.append(target)
    # Undo all, one or several steps at a time, and come back.
    at = len(patches)
    while at:
        by = min(at, rng.randint(1, 3))
        project_records(page, [dict(delta=patches[i], reverse=True) for i in range(at - 1, at - 1 - by, -1)])
        at -= by
        assert managed(project) and content(project) == states[at]
        carried(project)
    project_records(page, [dict(delta=patch, reverse=False) for patch in patches])
    assert managed(project) and content(project) == states[-1]
    # What is asked for one caption at a time agrees with the whole.
    root, whole = current(project), states[-1]
    line = whole['studio_state'].get(KEY, {}).get('instances', {})
    for key in {*line, *(cue['id'] for cue in whole['cues'])}:
        assert root.row_state(key)[0] == line.get(key)
        assert root.translation_at(key) == whole['generation_metadata'].get('translations', {}).get(key)
    assert [row.id for row in root.tree] == [cue['id'] for cue in whole['cues']]
    assert read_fields(project, 'studio_state').get('cue_statuses', {}) == whole['studio_state'].get('cue_statuses', {})


@pytest.mark.parametrize('kind', KINDS)
def test_an_edit_of_a_few_captions_reads_no_others_again(kind, monkeypatch):
    project = opened(document(**KINDS[kind]))
    page = SimpleNamespace(project=project)
    rng, read = random.Random(kind), []
    whole = CaptionTree.__iter__
    monkeypatch.setattr(CaptionTree, '__iter__', lambda self: read.append(self) or whole(self))
    carried(project)
    names, kept, told = current(project).identities(), 0, 0
    data = content(project)
    for step in range(60):
        target = copy.deepcopy(data)
        at = rng.randrange(1, len(target['cues']) - 1)
        cue, by = target['cues'][at], rng.choice((-40, 40))
        if step % 6 == 4:
            del target['cues'][at]
        elif step % 6 == 5:
            cue['speaker_id'] = 'S0' if cue['speaker_id'] == 'S1' else 'S1'
        elif step % 6 == 3:
            target['cues'].insert(at + 1, dict(copy.deepcopy(cue), id=f'c{at}-part-{step}'))
            target['cues'][at + 1]['start_ms'] += 10
        elif step % 6 == 2:
            target['generation_metadata'].setdefault('translations', {})[cue['id']] = rng.choice(('', 'x'))
        elif step % 6 == 1:
            cue['end_ms'] += by
        else:
            cue['text'] += '。'
        project_records(page, [dict(delta=delta(data, target), reverse=False)])
        read.clear()
        root = current(project)
        now = root.identities()
        root._derived(), root.untranslated()
        told += not read
        kept += now is names
        assert carried(project)
        data, names = target, now
    assert told >= 50 and kept >= 30


@pytest.mark.parametrize('kind', KINDS)
def test_a_caption_added_taken_joined_split_or_moved_reads_no_others_again(kind, monkeypatch):
    from twobyteasr.projects.studio_project import StudioCue
    from twobyteasr.timeline.caption_revision import editable
    from twobyteasr.timeline.managed_caption_splice import prepare, prepare_intervals
    from twobyteasr.timeline.managed_caption_split import prepare_split
    project = opened(document(**KINDS[kind]))
    rng, read, told, done, last = random.Random(kind), [], 0, set(), None
    whole = CaptionTree.__iter__
    monkeypatch.setattr(CaptionTree, '__iter__', lambda self: read.append(self) or whole(self))
    current(project).identities()
    for step in range(80):
        rows = list(whole(current(project).tree))
        at = rng.randrange(1, len(rows) - 2)
        row, action = rows[at], ('add', 'delete', 'merge', 'split', 'move', 'undo')[step % 6]
        if action == 'add':
            start = rng.randrange(90_000)
            command = prepare(project, 'add', (), StudioCue(
                id=f'new{step}', start_ms=start, end_ms=start + 700, text='新', speaker_id=rng.choice(('S0', 'S1'))), None)
        elif action == 'delete':
            command = prepare(project, 'delete', [r.id for r in rows[at:at + rng.randint(1, 3)]], None, None)
        elif action == 'merge':
            command = prepare(project, 'merge', [row.id, rows[at + 1].id], None, None)
        elif action == 'split':
            if row.end_ms - row.start_ms < 200:
                continue
            command = prepare_split(project, row.id, (row.start_ms + row.end_ms) // 2, '左', '右', None)
        elif action == 'move':
            speaker = rng.choice((row.speaker_id, 'S0', 'S1'))
            command = prepare_intervals(project, {row.id: (row.start_ms + 20, row.end_ms + 20, speaker)}, '移动')
        else:
            command = last
        if command is None:
            continue
        read.clear()
        command.undo() if action == 'undo' else command.redo()
        last = command
        root = current(project)
        names = root.identities()
        told += not read
        done.add(action)
        assert names == tuple((r.id, r.speaker_id) for r in whole(root.tree)), action
    # Confirmed captions are added and deleted by the ordinary command.
    usual = {'split', 'move', 'undo'} | ({'add', 'delete'} if kind != 'reviewed' else set())
    assert managed(project) and done >= usual and told >= 35, (done, told)


def test_a_view_travels_to_another_process_whole():
    import pickle
    rng = random.Random(5)
    project = opened(document(ordered=False, translated=True, records=True, statuses=True))
    before = content(project)
    after = content(opened({**document(ordered=False, translated=True, records=True, statuses=True), **edit(before, rng, 12)}))
    project_records(SimpleNamespace(project=project), [dict(delta=delta(before, after), reverse=False)])
    root = current(project)
    copy_ = pickle.loads(pickle.dumps(root))
    assert [row.to_dict() for row in copy_.tree] == [row.to_dict() for row in root.tree]
    for name in ('studio_state', 'generation_metadata'):
        assert dict(copy_.field(name)) == dict(root.field(name))


def test_a_receipt_that_no_longer_fits_changes_nothing():
    project = opened(document(statuses=True))
    before = content(project)
    after = copy.deepcopy(before)
    after['cues'][3]['text'] = '另一句'
    del after['cues'][8]
    after['studio_state']['cue_statuses']['c1'] = 'pending'
    patch = delta(before, after)
    page = SimpleNamespace(project=project)
    project_records(page, [dict(delta=patch, reverse=False)])
    held = content(project)
    with pytest.raises(ValueError):
        project_records(page, [dict(delta=patch, reverse=False)])
    assert managed(project) and content(project) == held


def test_an_unfinished_change_is_taken_back_whole(monkeypatch):
    project = opened(document(statuses=True))
    before = content(project)
    after = copy.deepcopy(before)
    after['cues'][3]['text'] = '另一句'
    after['speakers'][0]['name'] = '乙'
    after['studio_state']['manual_caption_text'] = {'c9': 2}
    root = current(project)
    from twobyteasr.projects import studio_runtime_state

    def broken(self):
        raise ValueError('invalid')
    monkeypatch.setattr(studio_runtime_state.StateTransaction, '_validate_and_commit', broken)
    with access(project), pytest.raises(ValueError, match='invalid'):
        project_managed(project, [dict(delta=delta(before, after), reverse=False)])
    monkeypatch.undo()
    assert current(project) is root and content(project) == before


@pytest.mark.parametrize('kind', KINDS)
@pytest.mark.parametrize('locked', [(), ('S1',)])
def test_steps_the_editor_added_itself_are_folded_in(kind, locked):
    """A cut of the editor, a rewritten caption and a receipt after them: the view answers like the steps."""
    from twobyteasr.timeline.caption_revision import editable
    from twobyteasr.timeline.managed_caption_fields import with_rows
    from twobyteasr.timeline.managed_view import CaptionView, flatten
    rng = random.Random(f'{kind}{locked}')
    project = opened(document(**KINDS[kind]))
    page = SimpleNamespace(project=project)
    for turn in range(3):
        root = current(project)
        cut = root.cut(20_300 + turn * 9000, 24_100 + turn * 9000, locked)
        cut.bind_translations(root)
        cut.install(project, previous=root)
        cue = editable(next(iter(cut.tree.query_range(40_000, 41_000))))
        cue.text += '！'
        step = with_rows(cut, [cue])
        step.install(project, previous=cut)
        base, bands, entries, facts = flatten(step)
        view = CaptionView(base, step.tree, bands, entries, facts).seal()
        for name in ('studio_state', 'generation_metadata'):
            assert dict(view.field(name)) == dict(step.field(name))
        assert view.manual_epochs() == step.manual_epochs()
        object.__setattr__(step.tree, '_transport_owner', __import__('weakref').ref(step))
        before = content(project)
        target = content(opened({**document(**KINDS[kind]), **edit(before, rng)}))
        patch = delta(before, target)
        project_records(page, [dict(delta=patch, reverse=False)])
        assert managed(project) and content(project) == target
        project_records(page, [dict(delta=patch, reverse=True)])
        assert managed(project) and content(project) == before
