"""A long history is kept once, compressed: opening, editing, saving and copying do not write it out."""
import copy
import json
import os
import pickle
import random

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from tests.test_managed_recognition_project_20261207 import opened
from tests.test_split_journal_20261208 import app, page_for  # noqa: F401
from twobyteasr.projects import edit_journal, project_read_cache
from twobyteasr.projects.document_read import StudioState, read_records_only, read_value, state_copy
from twobyteasr.projects.studio_project import load_project, save_autosave_revision, save_project, save_project_revision
from twobyteasr.projects.studio_revisions import StudioRevisionStore
from twobyteasr.projects.studio_runtime_state import state_for
from twobyteasr.projects.studio_save import capture_manual_save
from twobyteasr.studio import history_drawer_ui as history
from twobyteasr.timeline.studio_clip_edit import clip_edit_command, preview_clip_edit, ripple_ranges_command
from twobyteasr.timeline.studio_commands import SetCueFieldsCommand

KEY = edit_journal.KEY


@pytest.fixture
def small_files_too(monkeypatch):
    """Treat every history as a long one, whatever its size."""
    monkeypatch.setattr(edit_journal, 'PACK_FROM', 1)


@pytest.fixture
def written(monkeypatch):
    """How often a whole history was turned into lists and dictionaries."""
    found = []
    for name in ('written_graph', 'plain_graph'):
        whole = getattr(edit_journal, name)
        monkeypatch.setattr(edit_journal, name, lambda graph, *a, _whole=whole, _name=name, **k: (
            edit_journal.packed(graph) and found.append(_name), _whole(graph, *a, **k))[1])
    return found


def page_on(project, page):
    page.project = project
    store = page._revision_store = StudioRevisionStore(project)
    state_for(project).subscribe(store.consume)
    return history.HistoryStack(page)


def save(page, path):
    """As the Studio saves, whether or not the document left the managed path."""
    page.saves = getattr(page, 'saves', 0)+1
    return save_project_revision(capture_manual_save(page, page.project, page.saves), path, compact=True)[0]


def autosave(page, path):
    page.saves = getattr(page, 'saves', 0)+1
    base = path.with_name(f'recovery-{page.saves}')
    saved, _ = save_autosave_revision(page._revision_store.refresh_persistence(page.saves), path, base=base)
    content = json.loads(saved.read_text('utf-8'))
    return content.get('project', content)


def with_cuts(tmp_path, count=3):
    page, stack, _owner = page_for(tmp_path, 'records')
    starts = sorted(row.start_ms for row in read_records_only(page.project))
    for index in range(count):
        stack.push(ripple_ranges_command(page.project, [(starts[5+9*index]+50, starts[5+9*index]+2900)]))
    return page, save(page, tmp_path/'long.2byteproj')


def shown(project):
    return [(c.id, c.start_ms, c.end_ms, c.text) for c in read_records_only(project)]


# ---------------------------------------------------------------- the state as a dictionary

def graph_of(count=3, rows=400):
    nodes, parent = {}, 'root'
    for index in range(count):
        key = f'n{index}'
        nodes[key] = {'parent': parent, 'time': index, 'label': f'step {index}', 'star': False,
                      'delta': [[['cues', row, 'start_ms'], [row], [row+index+1]] for row in range(rows)]}
        parent = key
    return {'head': parent, 'nodes': nodes}


def test_whatever_is_done_to_it_it_answers_like_an_ordinary_dictionary():
    whole = graph_of()
    for seed in range(60):
        rng = random.Random(seed)
        plain = {'zoom': 3, KEY: copy.deepcopy(whole), 'bilingual': {'mode': 'x'}}
        state = StudioState({'zoom': 3, 'bilingual': {'mode': 'x'}}, edit_journal.stored_graph(whole))
        assert state.history is not None
        for _ in range(12):
            key = rng.choice(('zoom', KEY, 'bilingual', 'new', 'none'))
            act = rng.choice(('get', 'set', 'del', 'pop', 'setdefault', 'update', 'items', 'values', 'in', 'or', 'copy', 'deepcopy',
                              'dict', 'star', 'json', 'pickle', 'len', 'keys', 'back'))
            if act == 'get':
                assert state.get(key) == plain.get(key)
            elif act == 'set':
                value = rng.choice((1, None, {'a': 1}))
                state[key], plain[key] = value, copy.deepcopy(value)
            elif act == 'del' and key in plain:
                del state[key], plain[key]
            elif act == 'pop':
                assert state.pop(key, 'no') == plain.pop(key, 'no')
            elif act == 'setdefault':
                assert state.setdefault(key, 5) == plain.setdefault(key, 5)
            elif act == 'update':
                state.update({key: 7}, other=2)
                plain.update({key: 7}, other=2)
            elif act == 'items':
                assert sorted(state.items(), key=str) == sorted(plain.items(), key=str)
            elif act == 'values':
                assert sorted(map(str, state.values())) == sorted(map(str, plain.values()))
            elif act == 'in':
                assert (key in state) == (key in plain)
            elif act == 'or':
                assert state | {'a': 1} == plain | {'a': 1} and {'a': 1} | state == {'a': 1} | plain
            elif act == 'copy':
                state = rng.choice((state.copy, lambda: copy.copy(state), lambda: state_copy(state)))()
            elif act == 'deepcopy':
                state = copy.deepcopy(state)
            elif act == 'dict':
                assert dict(state) == plain and {**state} == plain
            elif act == 'star' and isinstance(plain.get(KEY), dict):    # who asks for the key may change it
                state[KEY]['nodes']['n0']['star'] = plain[KEY]['nodes']['n0']['star'] = rng.random() < .5
            elif act == 'json':
                assert json.loads(json.dumps(state)) == plain
            elif act == 'pickle':
                again = pickle.loads(pickle.dumps(state))
                assert type(again) is dict and again == plain
            elif act == 'back':
                state = StudioState(state.rest(), None if state.history is None else state.history)
            assert set(state) == set(plain) and len(state) == len(plain) and list(state.keys()) == list(state)
            assert state == plain and plain == state and not state != plain


def test_a_copy_shares_the_steps_and_never_the_changes():
    first = StudioState({'zoom': 3}, edit_journal.stored_graph(graph_of()))
    second, third = first.copy(), copy.deepcopy(first)
    assert all(state.history['nodes']['n1']['delta'] is first.history['nodes']['n1']['delta'] for state in (second, third))
    second[KEY]['nodes']['n1']['star'] = True               # written out in the one copy that asked for it
    second[KEY]['nodes'].pop('n2')
    third.peek(KEY)['nodes']['n3'] = {'parent': 'n2', 'delta': []}
    assert first.history is not None and first == {'zoom': 3, KEY: graph_of()}


# ---------------------------------------------------------------- a whole session

def test_a_session_beside_a_long_history_never_writes_it_out(app, tmp_path, small_files_too, written):
    page, path = with_cuts(tmp_path)
    whole = json.loads(path.read_bytes())['studio_state'][KEY]
    assert len(whole['nodes']) == 3
    written.clear()
    project = opened(path)
    stack = page_on(project, page)
    start = shown(project)
    key = read_records_only(project)[7].id
    stack.push(SetCueFieldsCommand(project, key, {'text': 'other words'}, 'Edit subtitle'))
    track = project.video_tracks[0]
    last = max(track.clips, key=lambda clip: clip.timeline_out_ms)
    begin, end = last.timeline_in_ms, last.timeline_out_ms
    stack.push(clip_edit_command(project, track.id, 'trim', clip_id=last.id, start=begin, end=end-400))
    preview_clip_edit(project, dict(mode='trim_end', track_id=track.id, clip_id=last.id, preview_in=begin, preview_out=end-900))
    stack.push(ripple_ranges_command(project, [(9_000, 9_900)]))
    copies = [state_copy(project.studio_state), project.studio_state.copy(), copy.deepcopy(project.studio_state)]
    from twobyteasr.exports.studio_subtitle_export import SubtitleExportOptions, export_subtitle_artifacts
    export_subtitle_artifacts(project, tmp_path/'subtitles', 'subtitles', SubtitleExportOptions())
    save(page, path)
    for _ in range(3):
        stack.undo()
    assert shown(project) == start
    stack.checkout(history.ROOT)
    stack.checkout(whole['head'])
    assert shown(project) == start
    stack.push(SetCueFieldsCommand(project, key, {'text': 'last words'}, 'Edit subtitle'))
    recovered = autosave(page, path)
    assert not written
    assert all(state.history is not None for state in copies)
    saved = json.loads(path.read_bytes())['studio_state'][KEY]['nodes']
    assert len(saved) == 6 and {name: saved[name] for name in whole['nodes']} == whole['nodes']
    kept = recovered['studio_state'][KEY]['nodes']
    assert len(kept) == 7 and {name: kept[name] for name in saved} == saved


def test_every_way_of_saving_keeps_every_step(app, tmp_path, small_files_too):
    page, path = with_cuts(tmp_path)
    whole = json.loads(path.read_bytes())['studio_state'][KEY]
    managed, plain, unmanaged = opened(path), load_project(path), opened(path, managed=False)
    page_on(managed, page)
    results = [save(page, tmp_path/'a.2byteproj'), save_project(plain, tmp_path/'b.2byteproj'),
               save_project(unmanaged, tmp_path/'c.2byteproj'), save_project(load_project(path), tmp_path/'d.2byteproj', compact=True)
               if 'compact' in save_project.__code__.co_varnames else save_project(load_project(path), tmp_path/'d.2byteproj')]
    for result in results:
        assert json.loads(result.read_bytes())['studio_state'][KEY] == whole
    # The compact file is what the ordinary writer makes of the same values, byte for byte.
    text = results[0].read_bytes()
    assert text.strip() == json.dumps(json.loads(text), ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()


def test_whoever_changes_the_history_itself_is_saved(app, tmp_path, small_files_too):
    page, path = with_cuts(tmp_path)
    project = load_project(path)
    graph = project.studio_state[KEY]
    first = next(iter(graph['nodes']))
    assert isinstance(graph['nodes'][first]['delta'], list)
    graph['nodes'][first]['label'] = 'renamed'
    save_project(project, path)
    assert json.loads(path.read_bytes())['studio_state'][KEY]['nodes'][first]['label'] == 'renamed'
    # A star of a step in the drawer is a change of the history alone.
    project = opened(path)
    stack = page_on(project, page)
    stack.star(first)
    save(page, path)
    again = json.loads(path.read_bytes())['studio_state'][KEY]['nodes']
    assert again[first]['star'] is True and len(again) == 3


@pytest.mark.parametrize('leave', ['before', 'between', 'after'])
def test_undo_and_redo_after_leaving_the_managed_document(app, tmp_path, small_files_too, written, leave):
    page, path = with_cuts(tmp_path)
    project = opened(path)
    stack = page_on(project, page)
    start = shown(project)

    def leave_now():
        project.cues[3].text = project.cues[3].text          # something borrows the whole caption list
        assert vars(project)['_formal_owner'].legacy
    if leave == 'before':
        leave_now()
    stack.push(ripple_ranges_command(project, [(9_000, 9_900)]))
    once = shown(project)
    if leave == 'between':
        leave_now()
    stack.push(ripple_ranges_command(project, [(19_000, 21_900)]))
    twice = shown(project)
    if leave == 'after':
        leave_now()
    stack.undo()
    assert shown(project) == once
    stack.undo()
    assert shown(project) == start
    stack.redo()
    stack.redo()
    assert shown(project) == twice
    save(page, path)
    graph = json.loads(path.read_bytes())['studio_state'][KEY]
    assert len(graph['nodes']) == 5 and graph['head'] in graph['nodes']
    project = opened(path)
    stack = page_on(project, page)
    stack.checkout(graph['nodes'][graph['nodes'][graph['head']]['parent']]['parent'])
    assert shown(project) == start


# ---------------------------------------------------------------- unusual files

def test_half_a_character_in_an_old_step_is_kept_as_before(app, tmp_path, small_files_too):
    page, path = with_cuts(tmp_path, 1)
    document = json.loads(path.read_bytes())
    node = next(iter(document['studio_state'][KEY]['nodes'].values()))
    node['delta'].append([['generation_metadata', 'note'], [], ['half \ud83d']])
    odd = tmp_path/'odd.2byteproj'
    odd.write_text(json.dumps(document), encoding='utf-8')
    plain, packed = odd.read_bytes(), project_read_cache.parse_document(odd)[0]
    assert packed is not None and b'\\ud83d' in plain
    project = load_project(odd)
    save_project(project, odd)
    kept = next(iter(json.loads(odd.read_bytes())['studio_state'][KEY]['nodes'].values()))
    assert kept['delta'][:-1] == node['delta'][:-1] and kept['delta'][-1][:2] == node['delta'][-1][:2]


@pytest.mark.parametrize('damage', [{'head': 'x'}, {'head': 'x', 'nodes': []}, 'text', None, {'head': 'gone', 'nodes': {}},
                                    {'head': 'n0', 'nodes': {'n0': None, 'n1': {'parent': 'root'}, 'n2': {'delta': 'odd'}}}])
def test_a_damaged_history_stays_what_it_was(app, tmp_path, damage):
    page, path = with_cuts(tmp_path, 1)
    document = json.loads(path.read_bytes())
    document['studio_state'][KEY] = damage
    path.write_text(json.dumps(document, ensure_ascii=False), encoding='utf-8')
    before = save_project(load_project(path), tmp_path/'again.2byteproj')
    assert json.loads(before.read_bytes())['studio_state'][KEY] == damage
    page_on(opened(path), page)
    save(page, tmp_path/'managed.2byteproj')
    assert json.loads((tmp_path/'managed.2byteproj').read_bytes())['studio_state'][KEY] == damage


# ---------------------------------------------------------------- reading the file step by step

def read(raw):
    document = project_read_cache._load_steps_apart(raw)
    if document is not None and edit_journal.packed(document['studio_state'][KEY]):
        document['studio_state'][KEY] = edit_journal.written_graph(document['studio_state'][KEY])
    return document


def compact(value, **more):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), **more).encode('utf-8')


def test_a_formal_save_is_read_step_by_step_and_whole_with_one_result(app, tmp_path, small_files_too):
    _page, path = with_cuts(tmp_path)
    raw = path.read_bytes()
    assert read(raw) == json.loads(raw)


@pytest.mark.parametrize('graph', [
    {'head': 'root', 'nodes': {}}, {}, {'nodes': {'a': {}}}, {'head': 'a', 'nodes': [1, 2]}, {'head': None, 'nodes': None},
    {'nodes': {'"é\\n': {'delta': [], 'label': 'a "quoted" \n } , ] text 中文😀'}}, 'more': [{'x': [[]]}], 'z': 1.5e300}])
def test_unusual_shapes_are_read_as_they_are(graph):
    for document in ({'a': 1, 'studio_state': {KEY: graph, 'zoom': 3}, 'z': []}, {'studio_state': {'a': '}{', KEY: graph}}):
        assert read(compact(document)) == document


@pytest.mark.parametrize('raw', [
    json.dumps({'studio_state': {KEY: {'head': 'root', 'nodes': {}}}}).encode(),              # with spaces: another writer
    compact({'studio_state': {'zoom': 1}}),
    compact({'studio_state': {KEY: {'nodes': {}}, 'note': f'about {KEY}'}}),                  # the name stands in it twice
    compact({'other': {KEY: {'nodes': {}}}, 'studio_state': {}}),                              # in another place
    compact({'studio_state': {KEY: {'nodes': {'a': {'delta': []}}}}})[:-4],                    # cut off
    compact({'studio_state': {KEY: {'nodes': {'a': {'delta': []}}}}}).replace(b'[]', b'[,]'),
    compact({'studio_state': {KEY: {'nodes': {'a': {}}}}}).replace(b'"a":{}', b'"a":{},'),
    compact({'studio_state': {KEY: {'nodes': {'a': {}}}}}).replace(b'"a":{}', b'"a":{},"a":{}'),
    compact({'studio_state': {KEY: {'nodes': {'a': 'x'}}}}).replace(b'x', b'\xff'),
    b'', b'{"studio_state":{"' + KEY.encode() + b'":{',
])
def test_everything_else_is_left_to_the_ordinary_reader(raw):
    assert project_read_cache._load_steps_apart(raw) is None


def test_a_file_that_was_cut_off_is_still_refused(tmp_path):
    path = tmp_path/'short.2byteproj'
    path.write_bytes(compact({'studio_state': {KEY: {'nodes': {'a': {'delta': [1]}}}}})[:-3])
    with pytest.raises(ValueError):
        project_read_cache.parse_document(path)


# ---------------------------------------------------------------- the packed text

def test_text_comes_back_in_pieces_and_a_torn_one_is_an_error():
    text = json.dumps([[['cues', row, 'text'], ['中文😀'*20], ['é']] for row in range(3000)],
                      ensure_ascii=False, separators=(',', ':'))
    packed = edit_journal.PackedText.of(text)
    assert b''.join(packed.chunks(1000)) == text.encode() and packed.text() == text and len(packed) == len(text.encode())
    assert all(len(piece) <= 1000 for piece in packed.chunks(1000)) and len(packed.data) < len(text)//4
    assert packed.opening(3) == json.loads(text)[:3]
    with pytest.raises(ValueError):
        list(edit_journal.PackedText(packed.data[:-40]).chunks())


@pytest.mark.parametrize('value', [(1, 2), {1: 'a'}, float('nan'), {'a': [{'b': (1,)}]}])
def test_values_that_json_would_change_are_not_kept_as_text(value):
    delta = edit_journal.JournalRecords.of([[['generation_metadata', 'x'], [value], []]]*300)
    (held, _captions), = edit_journal.pack_records([delta])
    assert held[:1] != edit_journal.PackedText.MARK
    assert repr(edit_journal._unpack(held)) == repr([[['generation_metadata', 'x'], [value], []]]*300)


def test_values_that_come_back_exactly_are():
    records = [[['generation_metadata', 'x'], [{'a': [1, 2.5, None, True, 'half \ud83d']}], []]]*300
    delta = edit_journal.JournalRecords.of(records)
    (held, _captions), = edit_journal.pack_records([delta])
    assert held[:1] == edit_journal.PackedText.MARK and edit_journal._unpack(held) == records
    assert read_value(None, 'studio_state', KEY, 5) == 5


def test_letting_the_old_document_go_leaves_a_history_that_someone_still_holds():
    from types import SimpleNamespace
    from twobyteasr.projects import caption_reclaim
    state, other = (StudioState({'zoom': 3}, edit_journal.stored_graph(graph_of())) for _ in range(2))
    shared = other.history['nodes']['n0']['delta']
    prepared = SimpleNamespace(cues=[], leftover=[{'studio_state': state}, {'studio_state': other}])
    del other
    caption_reclaim.discard(prepared)
    assert state == {'zoom': 3, KEY: graph_of()} and len(shared) == 400


def test_letting_the_old_document_go_does_not_write_its_history_out(monkeypatch):
    from types import SimpleNamespace
    from twobyteasr.projects import caption_reclaim
    state = StudioState({'zoom': 3}, edit_journal.stored_graph(graph_of()))
    fields = {'studio_state': state}
    prepared = SimpleNamespace(cues=[], leftover=[fields, {'studio_state': SimpleNamespace(released=state)}])
    del state
    written = []
    whole = edit_journal.written_graph
    monkeypatch.setattr(edit_journal, 'written_graph', lambda graph: written.append(1) or whole(graph))
    del fields
    caption_reclaim.discard(prepared)
    assert not written and not prepared.leftover


@pytest.mark.parametrize('names', ['rising', 'falling'])
def test_a_save_goes_on_from_the_one_before_whatever_the_steps_are_called(app, tmp_path, small_files_too, monkeypatch, names):
    """The worker keeps the newest captions it was sent, so the oldest step has to come first."""
    import weakref
    from collections import deque
    from importlib import import_module
    from types import SimpleNamespace
    from twobyteasr.system import resident_worker
    from twobyteasr.timeline import caption_revision_wire as wire, studio_caption_timeline
    monkeypatch.setattr(wire, '_kept', deque(maxlen=wire.KEPT))
    monkeypatch.setattr(wire, '_known', weakref.WeakValueDictionary())
    monkeypatch.setattr(wire, '_stated', deque())
    given, moved, shift = [], [], studio_caption_timeline.shift_caption

    def uuid4():
        given.append(1)
        return SimpleNamespace(hex=f'{len(given) if names == "rising" else 10**6-len(given):032x}')

    def call(job, payload, **_more):
        module, name = job.split(':')
        with monkeypatch.context() as inside:
            inside.setattr(studio_caption_timeline, 'shift_caption', lambda *a: moved.append(1) or shift(*a))
            return pickle.loads(pickle.dumps(getattr(import_module(module), name)(pickle.loads(pickle.dumps(payload)))))
    monkeypatch.setattr(history, 'uuid4', uuid4)
    monkeypatch.setattr(resident_worker, 'shared_worker', lambda: SimpleNamespace(call=call, running=True))
    page, stack, _owner = page_for(tmp_path, 'records')
    starts = sorted(row.start_ms for row in read_records_only(page.project))

    def cut(number):
        stack.push(ripple_ranges_command(page.project, [(starts[2]+40*number, starts[2]+40*number+200)]))
    for number in range(6):
        cut(number)
    save(page, tmp_path/'all.2byteproj')
    assert 0 < len(moved) <= 6*len(starts)          # each cut once: neither for the history again nor for the captions
    for number in range(6, 9):
        moved.clear()
        cut(number)
        saved = save(page, tmp_path/'all.2byteproj')
        assert 0 < len(moved) <= len(starts)        # the new cut alone
    assert shown(load_project(saved)) == shown(page.project)
