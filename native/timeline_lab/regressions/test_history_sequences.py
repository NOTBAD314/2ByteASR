"""The history and the project say the same thing, also when an edit, an undo or a jump is refused.

Rows found by ``history_lab.py`` at their shortest, and the promises behind them. Synthetic projects
only. TIMELINE_LAB_SOURCE names another source tree to test, as for the other files here:

    python -m pytest native/timeline_lab/regressions/test_history_sequences.py -q
"""
import copy
import os
import sys
import tempfile
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, os.environ.get('TIMELINE_LAB_SOURCE', str(Path(__file__).resolve().parents[3])))
sys.path.insert(1, str(Path(__file__).resolve().parent))
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
HOME = tempfile.mkdtemp(prefix='history-sequences-')
for name in ('HOME', 'USERPROFILE', 'LOCALAPPDATA', 'APPDATA', 'XDG_DATA_HOME', 'XDG_CONFIG_HOME', 'XDG_CACHE_HOME'):
    os.environ[name] = HOME

import pytest                                                                        # noqa: E402
from PySide6.QtGui import QUndoCommand                                               # noqa: E402

import history_lab as hl                                                             # noqa: E402
from twobyteasr.projects import studio_project                                        # noqa: E402
from twobyteasr.projects import studio_runtime_state as runtime                      # noqa: E402
from twobyteasr.projects.speaker_organization import speaker_edit_command            # noqa: E402
from twobyteasr.timeline import studio_commands as commands                          # noqa: E402

both = pytest.mark.parametrize('saved', [False, True], ids=['never saved', 'opened from a file'])


@pytest.fixture(autouse=True)
def one_moment(monkeypatch):
    """A saved project says in which second it was saved. Compared whole over the turn of a second, it differed."""
    moment = datetime.now(timezone.utc)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return moment.astimezone(tz)
    monkeypatch.setattr(studio_project, 'datetime', Clock)


@pytest.fixture
def quiet(monkeypatch):
    """What Qt reports of a command that failed inside it; pytest would take it for a failure of the test."""
    reported = []
    monkeypatch.setattr(sys, 'excepthook', lambda _kind, error, _trace: reported.append(error))
    return reported


@pytest.fixture
def lab(tmp_path, saved):
    return hl.Lab(tmp_path, captions=4, saved=saved, disk=False)


def write(lab, key, text):
    commands.seal_undo_merge(lab.page.undo_stack)
    lab.page.undo_stack.push(commands.SetCueFieldsCommand(lab.page.project, key, {'text': text}, '编辑字幕'))
    return lab.page.head


def texts(lab):
    return [cue['text'] for cue in lab.page.payload()['cues']]


def graph(lab):
    return hl.history.journal(lab.page.project)


def try_to(action, *args):
    """Do it; the error when it is refused aloud."""
    try:
        action(*args)
    except Exception as error:
        return error
    return None


class Fragile(QUndoCommand):
    """One text edit that refuses where the test says so."""

    def __init__(self, lab, key, text, refuses=''):
        super().__init__(f'{key} {text}')
        self.inner = commands.SetCueFieldsCommand(lab.page.project, key, {'text': text}, 'inner')
        self.refuses = refuses

    def redo(self):
        if self.refuses == 'redo': raise ValueError('redo refused')
        self.inner.redo()

    def undo(self):
        if self.refuses == 'undo': raise ValueError('undo refused')
        self.inner.undo()


@pytest.fixture
def refuse(monkeypatch):
    """The next change of the project fails when it is checked, as an invalid value would make it fail."""
    commit = runtime.StateTransaction._validate_and_commit

    def arm():
        waiting = [True]

        def refused(transaction):
            if waiting and transaction.action_id != 'history_head':
                waiting.clear()
                raise ValueError('the project would not be valid')
            return commit(transaction)
        monkeypatch.setattr(runtime.StateTransaction, '_validate_and_commit', refused)
    return arm


# ---------------------------------------------------------------- one record, two ways to write it

@both
def test_a_merge_of_two_speakers_can_be_left_and_returned_to(lab):
    """The merge kept speakers without their unset name style, the project showed them with it."""
    lab.step('merge_people')
    merged = lab.page.head
    lab.step('jump', 0)
    lab.step('jump', 1)
    assert lab.page.head == merged


@both
def test_a_merge_done_in_an_older_version_can_be_returned_to(lab):
    """Journals in saved projects hold speakers in either form."""
    lab.step('merge_people')
    merged = lab.page.head
    for record in graph(lab)['nodes'][merged]['delta']:
        if record[0] == ['speakers']:
            for side in record[1:3]:
                for speaker in side:
                    speaker.update(name_color='', name_font='', name_bold=False)
    lab.step('jump', 0)
    lab.step('jump', 1)
    assert lab.page.head == merged


@both
def test_a_name_style_given_and_taken_away_keeps_every_step_open(lab):
    stack, steps = lab.page.undo_stack, [lab.page.head]
    for changes in ({'name_color': '#ff0000'}, {'name_bold': True}, {'name_color': '', 'name_bold': False}, {'name_font': 'Arial'}):
        stack.push(commands.SetSpeakerCommand(lab.page.project, 'A', changes))
        steps.append(lab.page.head)
    lab.page.undo_stack.push(speaker_edit_command(lab.page.project, {'A'}, target='B'))
    steps.append(lab.page.head)
    shown = {}
    for step in (*reversed(steps[:-1]), *steps, *steps[::2], *steps[::-3]):
        if lab.page.head != step:
            stack.checkout(step)
        speakers = lab.page.payload()['speakers']
        assert shown.setdefault(step, speakers) == speakers
    assert [row.get('name_color') for row in shown[steps[1]]] == ['#ff0000', None]


def test_a_renamed_speaker_gets_its_own_name_back(tmp_path):
    """Undo gave the old name back as one typed by hand: 说话人 1 was called S00 from then on."""
    project = hl.film(3)
    project.speakers = [replace(row, id=f'S0{k}', name='') for k, row in enumerate(project.speakers)]
    for cue in project.cues:
        cue.speaker_id = {'A': 'S00', 'B': 'S01'}[cue.speaker_id]
    path = tmp_path / 'auto.2byteproj'
    hl.sp.save_project(project, path)
    page = hl.Page(hl.Lab.load(path), path)
    names = page.payload()['generation_metadata']['speaker_names']
    assert names['entries']['S00']['automatic']
    page.undo_stack.push(commands.SetSpeakerCommand(page.project, 'S00', {'name': '主播'}))
    renamed = page.head
    page.undo_stack.undo()
    assert page.payload()['generation_metadata']['speaker_names'] == names
    assert page.undo_stack.checkout(renamed)
    assert page.payload()['speakers'][0]['name'] == '主播'


@both
def test_a_new_speaker_has_its_name_reserved_in_the_step_that_made_it(lab):
    """The entry came with the next edit that checked the project, and stayed behind when that was undone."""
    lab.step('add_person')
    lab.step('give_caption')
    given = lab.page.head
    lab.step('undo')
    lab.step('jump', list(lab.worlds).index(given))
    lab.step('jump', 0)
    lab.step('jump', list(lab.worlds).index(given))


def test_undoing_after_a_reopening_leaves_the_later_step_open(tmp_path):
    """Opening a project reserves the names of all speakers, without a step."""
    lab = hl.Lab(tmp_path, captions=4, disk=False)
    for name in ('add_person', 'give_caption'):
        lab.step(name)
    given = lab.page.head
    lab.step('undo')
    lab.step('save_and_reopen')
    lab.step('jump', list(lab.worlds).index(given))
    lab.step('jump', 0)


@both
def test_a_typed_translation_undone_leaves_the_empty_one_that_was_there(lab):
    """A copy of a caption half without translation says so with an empty text. Undo left nothing at all, and a
    jump over that step was refused (test_studio_core, "a piece whose translation was empty")."""
    from twobyteasr.studio.studio_bilingual import set_manual_translation
    from twobyteasr.timeline.studio_selection import ClipSelection, copy_selection_command
    keys = [caption.key for caption in lab.world.captions]
    page = lab.page
    assert set_manual_translation(page, keys[0], 'first')
    page.undo_stack.push(commands.split_cue_command(page.project, keys[0], 700, '今天我们', '先看第一关'))
    halves = {cue.id for cue in page.project.cues} - set(keys[1:])
    page.undo_stack.push(copy_selection_command(page.project, ClipSelection(cue_ids=halves), 20000))
    right = page.project.cues[-1].id
    before = page.payload()['generation_metadata']['translations']
    assert before[right] == ''
    assert set_manual_translation(page, right, 'second')
    page.undo_stack.undo()
    assert page.payload()['generation_metadata']['translations'] == before


# ---------------------------------------------------------------- the history stands where the project is

@both
def test_a_refused_undo_leaves_the_history_on_the_step_the_project_is_on(lab, quiet):
    """Undoing a jump was refused, the history went back all the same: the next edit was filed under the wrong branch."""
    stack = lab.page.undo_stack
    write(lab, 'c0', '一')
    far = write(lab, 'c1', '二')
    was = texts(lab)
    stack.checkout('root')
    lab.page.project.cues[0].text = '别处改的'          # past the history, as code that keeps no step does
    now, index = texts(lab), stack.index()
    assert try_to(stack.undo) is not None
    assert texts(lab) == now
    assert (lab.page.head, stack.index()) == ('root', index)
    step = write(lab, 'c2', '三')
    assert graph(lab)['nodes'][step]['parent'] == 'root'
    stack.undo()
    lab.page.project.cues[0].text = lab.world.captions[0].text
    stack.checkout(far)                                 # the other branch is still whole
    assert texts(lab) == was


@both
@pytest.mark.parametrize('way', ['undo', 'redo'])
def test_a_command_that_refuses_moves_nothing(lab, quiet, way):
    stack = lab.page.undo_stack
    write(lab, 'c0', '一')
    command = Fragile(lab, 'c1', '二')
    stack.push(command)
    if way == 'redo':
        stack.undo()
    before = texts(lab), lab.page.head, stack.index(), stack.count()
    command.refuses = way
    assert try_to(getattr(stack, way)) is not None
    assert (texts(lab), lab.page.head, stack.index(), stack.count()) == before
    command.refuses = ''                                # and once nothing is in the way it works
    getattr(stack, way)()
    assert texts(lab)[:2] == ['一', '二' if way == 'redo' else lab.world.captions[1].text]


@both
@pytest.mark.parametrize('way', ['undo', 'redo'])
def test_a_step_of_several_edits_goes_whole_or_not_at_all(lab, quiet, way):
    """A macro stopped at the edit that refused and left the others undone."""
    stack = lab.page.undo_stack
    start = write(lab, 'c0', '一')
    rows = [Fragile(lab, 'c0', '甲'), Fragile(lab, 'c1', '乙'), Fragile(lab, 'c2', '丙')]
    stack.beginMacro('三处')
    for command in rows:
        stack.push(command)
    stack.endMacro()
    if way == 'redo':
        stack.undo()
        assert lab.page.head == start
    before = texts(lab), lab.page.head, stack.index()
    rows[1].refuses = way
    try_to(getattr(stack, way))
    assert (texts(lab), lab.page.head, stack.index()) == before
    rows[1].refuses = ''
    getattr(stack, way)()
    assert texts(lab)[:3] == (['甲', '乙', '丙'] if way == 'redo' else ['一', *(c.text for c in lab.world.captions[1:3])])


@both
def test_an_undo_that_gives_up_quietly_moves_nothing(lab, refuse):
    """Merging speakers reports its own failure and leaves the undo list by itself."""
    stack = lab.page.undo_stack
    write(lab, 'c0', '一')
    stack.push(speaker_edit_command(lab.page.project, {'A'}, target='B'))
    before = lab.page.payload()['speakers'], lab.page.head, stack.index()
    refuse()
    try_to(stack.undo)
    assert (lab.page.payload()['speakers'], lab.page.head, stack.index()) == before
    stack.undo()
    assert [row['id'] for row in lab.page.payload()['speakers']] == ['A', 'B']


def rename(lab):
    return commands.SetSpeakerCommand(lab.page.project, 'A', {'name': '丙'})


def role(lab):
    """The command behind 设置说话人用途: it keeps its error for the page and stays on the undo list."""
    asked = copy.copy(lab.page.project)
    asked.generation_metadata = {**lab.page.project.generation_metadata, 'speaker_organization': {'decisions': {'A': 'main'}}}
    asked.speakers = [replace(row, name='丙') if row.id == 'A' else row for row in asked.speakers]
    return commands.SetCandidateRoleCommand(lab.page.project, asked)


@both
@pytest.mark.parametrize('make', [rename, role])
@pytest.mark.parametrize('way', ['push', 'undo', 'redo'])
def test_a_refused_change_of_a_speaker_moves_nothing(lab, quiet, monkeypatch, make, way):
    """These commands work without a transaction: a refused one left the project half changed."""
    stack = lab.page.undo_stack
    write(lab, 'c0', '一')
    if way != 'push':
        stack.push(make(lab))
    if way == 'redo':
        stack.undo()
    act = (lambda: stack.push(make(lab))) if way == 'push' else getattr(stack, way)

    def state():
        payload = lab.page.payload()
        return payload['speakers'], payload['generation_metadata'].get('speaker_organization'), lab.page.head, stack.index(), stack.count()
    before = state()
    with monkeypatch.context() as patch:
        def refused(_project):
            raise ValueError('cue references missing speakers')
        patch.setattr(commands, '_validate_speaker_references', refused)
        try_to(act)
    assert state() == before
    act()
    assert lab.page.payload()['speakers'][0]['name'] == ('甲' if way == 'undo' else '丙')
    stack.checkout('root')
    assert lab.page.payload()['speakers'][0]['name'] == '甲' and texts(lab) == [c.text for c in lab.world.captions]


@both
def test_a_command_taken_off_the_undo_list_leaves_the_project_on_its_step(lab):
    """Qt drops an obsolete command without undoing it."""
    stack = lab.page.undo_stack
    start = write(lab, 'c0', '一')
    kept = write(lab, 'c1', '二')
    stack.command(stack.index() - 1).setObsolete(True)
    stack.undo()
    assert texts(lab)[:2] == ['一', '二'] and lab.page.head == kept
    step = write(lab, 'c2', '三')
    assert graph(lab)['nodes'][step]['parent'] == kept
    stack.undo(); assert lab.page.head == kept
    stack.checkout(start); assert texts(lab)[1] == lab.world.captions[1].text
    stack.checkout(kept); assert texts(lab)[:2] == ['一', '二']


# ---------------------------------------------------------------- an edit that did not happen is no step

@both
def test_a_refused_edit_leaves_nothing_to_undo(lab, quiet):
    """The next Ctrl+Z did nothing: it undid the edit that had been refused."""
    stack = lab.page.undo_stack
    first = write(lab, 'c0', '一')
    second = write(lab, 'c1', '二')
    stack.undo()
    before = texts(lab), copy.deepcopy(graph(lab)['nodes'])
    try_to(stack.push, Fragile(lab, 'c2', '三', 'redo'))
    assert quiet, 'a refused edit has to be reported'
    assert (texts(lab), graph(lab)['nodes']) == before and lab.page.head == first
    assert stack.index() == 1
    stack.redo()                                        # what could be redone still can
    assert lab.page.head == second and texts(lab)[:2] == ['一', '二']
    stack.undo(); stack.undo()
    assert lab.page.head == 'root' and texts(lab) == [c.text for c in lab.world.captions]


@both
def test_a_refused_merge_of_speakers_is_no_step(lab, refuse):
    """A command that says itself what it changed said so without having changed it."""
    stack = lab.page.undo_stack
    first = write(lab, 'c0', '一')
    before = lab.page.payload()['speakers'], set(graph(lab)['nodes'])
    command = speaker_edit_command(lab.page.project, {'A'}, target='B')
    refuse()
    try_to(stack.push, command)
    assert (lab.page.payload()['speakers'], set(graph(lab)['nodes'])) == before
    assert lab.page.head == first and stack.index() == 1
    stack.push(speaker_edit_command(lab.page.project, {'A'}, target='B'))
    merged = lab.page.head
    stack.checkout('root'); stack.checkout(merged)
    assert [row['id'] for row in lab.page.payload()['speakers']] == ['B']


@both
def test_a_refused_edit_inside_a_step_is_not_undone_with_it(lab, quiet):
    stack = lab.page.undo_stack
    write(lab, 'c0', '一')
    stack.beginMacro('两处')
    stack.push(Fragile(lab, 'c1', '乙'))
    refused = Fragile(lab, 'c0', '丢', 'redo')
    try_to(stack.push, refused)
    stack.endMacro()
    refused.refuses = ''
    whole = lab.page.head
    stack.undo()
    assert texts(lab)[:2] == ['一', lab.world.captions[1].text]
    stack.redo()
    assert texts(lab)[:2] == ['一', '乙'] and lab.page.head == whole


# ---------------------------------------------------------------- one action of several edits

def stands_as_before(lab, before, steps):
    """The project as it was, on the same step, and no trace of the action in either list.

    ``appearance_generation`` alone may differ: it counts repaints, and every undo raises it."""
    now = lab.page.payload()
    for payload in (before, now):
        payload['cues'] = [{key: value for key, value in cue.items() if key != 'appearance_generation'} for cue in payload['cues']]
        payload['studio_state'] = {key: value for key, value in payload['studio_state'].items() if key not in (hl.history.KEY, 'ai_sentence_refine')}
    assert now == before
    assert (lab.page.head, set(graph(lab)['nodes']), lab.page.undo_stack.index(), lab.page.undo_stack.count()) == steps
    write(lab, lab.world.captions[2].key, '之後')          # the history goes on from here
    assert texts(lab)[2] == '之後' and lab.page.undo_stack.index() == steps[2] + 1
    lab.page.undo_stack.undo()
    assert lab.page.head == steps[0] and texts(lab)[2] == before['cues'][2]['text']


def standing(lab):
    write(lab, lab.world.captions[3].key, '先前')
    return copy.deepcopy(lab.page.payload()), (
        lab.page.head, set(graph(lab)['nodes']), lab.page.undo_stack.index(), lab.page.undo_stack.count())


@both
def test_a_plan_of_the_assistant_that_fails_half_way_leaves_nothing(lab, monkeypatch, quiet):
    """The step was marked as dropped before it was undone, and Qt then drops it without undoing it."""
    from twobyteasr.local_mcp import production_layers as layers
    before, steps = standing(lab)
    project = lab.page.project
    clip = project.video_tracks[0].clips[0].id
    grade = layers._Run.grade_clip

    def fails_on_the_project(run, *args, **named):
        if run.project is project:
            raise ValueError('changed since the rehearsal')
        return grade(run, *args, **named)
    monkeypatch.setattr(layers._Run, 'grade_clip', fails_on_the_project)
    with pytest.raises(layers.BridgeError):
        layers.LayerOperations._layer_steps(None, lab.page, project, '兩步', [
            ('set_clip_crop', dict(clip_id=clip, left=10)), ('grade_clip', dict(clip_id=clip, grade={'exposure': .5}))])
    stands_as_before(lab, before, steps)


@both
def test_an_ai_division_of_captions_that_fails_half_way_leaves_nothing(lab, monkeypatch, quiet):
    """The step stayed open: every later edit went into it, and nothing could be undone any more."""
    from types import SimpleNamespace
    from PySide6.QtWidgets import QLabel
    from twobyteasr.studio import studio_sentence_refine_ui as refine
    before, steps = standing(lab)
    project = lab.page.project
    pair = project.cues[:2]

    def halves(cue, _action, **_options):
        middle = (cue.start_ms + cue.end_ms) // 2 if cue.id == pair[1].id else cue.start_ms     # the first: no time is left
        return [replace(copy.deepcopy(cue), end_ms=middle), replace(copy.deepcopy(cue), id=cue.id + '-b', start_ms=middle)]
    monkeypatch.setattr(refine, 'build_replacement_cues', halves)
    page = SimpleNamespace(project=project, undo_stack=lab.page.undo_stack, save_state=QLabel(), _changed=None,
                           _studio_trace=lambda *_a, **_k: None, _persist_refine_status=lambda: None,
                           _refine_unlocked=lambda cues: (cues, []), _mark_refined_cue_ids=lambda _ids: None)
    outcome = SimpleNamespace(llm_status='ok', llm_error='', requests=1, failed_cue_ids=[], rejected=0, actions=[
        SimpleNamespace(cue_id=cue.id, action='split', estimated_timing=False) for cue in pair])
    mixin = next(value for value in vars(refine).values() if hasattr(value, '_apply_sentence_refine'))
    assert try_to(mixin._apply_sentence_refine, page, outcome, list(pair)) is not None
    stands_as_before(lab, before, steps)


@both
@pytest.mark.parametrize('refused', ['the merge', 'the name'])
def test_a_speaker_action_that_fails_half_way_keeps_what_it_says_it_keeps(lab, monkeypatch, refused, quiet):
    """「当前工程已保留原状态」 was shown over a project in which one of the two edits had been made."""
    from types import SimpleNamespace
    from twobyteasr.studio.studio_speaker_manager import SpeakerManagerDialog as Manager
    before, steps = standing(lab)
    keys = [speaker.id for speaker in lab.page.project.speakers][:2]
    said = []
    commit, seen = runtime.StateTransaction._validate_and_commit, []

    def one_refused(transaction):
        if transaction.action_id != 'history_head':
            seen.append(transaction.action_id)
            if refused == 'the merge' and len(seen) == 1:
                raise ValueError('the project would not be valid')
        return commit(transaction)
    monkeypatch.setattr(runtime.StateTransaction, '_validate_and_commit', one_refused)
    if refused == 'the name':
        def not_valid(*_args): raise ValueError('the project would not be valid')
        monkeypatch.setattr(commands, '_validate_speaker_references', not_valid)
    lab.page._speaker_structure_changed = lambda *_args: None
    dialog = SimpleNamespace(page=lab.page, _snapshot_in_project=True, _stop_preview=lambda: None, _set_status=said.append,
                             _speaker=lambda key: True, _load_snapshot=lambda: None, refresh=lambda: None)
    dialog._push = lambda command: Manager._push(dialog, command)
    Manager._execute(dialog, '合并并改名', batch=('merge', keys, keys[0]), rename=(keys[0], '新名字'))
    assert '已保留原状态' in said[-1]
    stands_as_before(lab, before, steps)


@both
def test_an_action_inside_another_is_taken_back_with_it(lab, quiet):
    from twobyteasr.timeline.history_steps import one_step
    before, steps = standing(lab)
    stack, keys = lab.page.undo_stack, [caption.key for caption in lab.world.captions]

    def edit(key, text, refuses=''):
        stack.push(Fragile(lab, key, text, refuses))
    with pytest.raises(ValueError):
        with one_step(stack, '外'):
            edit(keys[0], '一')
            with one_step(stack, '內'):
                edit(keys[1], '二')
                edit(keys[2], '三', 'redo')
    stands_as_before(lab, before, steps)
    with one_step(stack, '外'):
        edit(keys[0], '一')
        with one_step(stack, '內'):
            edit(keys[1], '二')
    assert texts(lab)[:2] == ['一', '二'] and stack.index() == steps[2] + 1
    stack.undo()
    assert lab.page.head == steps[0]


@both
def test_a_cut_sheet_that_fails_half_way_leaves_nothing(lab, monkeypatch, quiet, tmp_path):
    """The half-made cut was undone, but the history kept it as a step one could jump to."""
    from twobyteasr.timeline import cut_compile
    before, steps = standing(lab)

    def compile_half(project, _sheet, push, **_options):
        push(commands.SetCueFieldsCommand(project, project.cues[0].id, {'text': '半份'}, '编辑字幕'))
        raise ValueError('the second clip is not there')
    monkeypatch.setattr(cut_compile, 'compile_with', compile_half)
    with pytest.raises(ValueError, match='second clip'):
        cut_compile.apply_on_stack(lab.page.project, {}, tmp_path / 'cut.2byteproj', lab.page.undo_stack)
    assert not cut_compile.sidecar_path(tmp_path / 'cut.2byteproj').exists()
    stands_as_before(lab, before, steps)


@both
def test_a_puppet_clip_that_cannot_be_trimmed_is_not_moved_either(lab, monkeypatch, quiet):
    """Its first half was undone, but could be redone, and the history kept it."""
    from twobyteasr.app import bunny_puppet_tools as tools
    from twobyteasr.app.bunny_tools import ToolError
    from twobyteasr.timeline import studio_clip_edit
    assert lab.step('add_picture_track', 0, 0, 0)
    before, steps = standing(lab)
    page = lab.page
    track, clip = next((t, t.clips[0]) for t in page.project.video_tracks[1:] if t.clips)
    monkeypatch.setattr(tools, '_page', lambda _window: page)
    monkeypatch.setattr(tools, '_target', lambda _page, _args: (track, clip))
    real = studio_clip_edit.clip_edit_command

    def refuses_to_trim(project, track_id, kind, page=None, **options):        # no window to paint here
        if kind == 'trim': raise ValueError('too short')
        return real(project, track_id, kind, **options)
    monkeypatch.setattr(studio_clip_edit, 'clip_edit_command', refuses_to_trim)
    with pytest.raises(ToolError, match='too short'):
        tools._fit(None, {'start': (clip.timeline_in_ms + 30_000) / 1000, 'end': (clip.timeline_out_ms + 31_000) / 1000})
    stands_as_before(lab, before, steps)


@both
def test_an_action_that_cannot_be_taken_back_stays_a_step(lab, quiet):
    """An edit inside refuses its undo. Then all of it stays, and the history has it."""
    from twobyteasr.timeline.history_steps import one_step
    _before, steps = standing(lab)
    stack, keys = lab.page.undo_stack, [caption.key for caption in lab.world.captions]
    with pytest.raises(RuntimeError):
        with one_step(stack, '外'):
            stack.push(Fragile(lab, keys[0], '一', 'undo'))
            stack.push(Fragile(lab, keys[1], '二'))
            raise RuntimeError('the third could not be made')
    assert texts(lab)[:2] == ['一', '二']
    assert stack.index() == steps[2] + 1 and lab.page.head not in steps[1]


# ---------------------------------------------------------------- what is no step of the history

def organized(project):
    from twobyteasr.projects.speaker_organization import organization_command
    return organization_command(project, {'B'}, 'merge', 'A')


def stage_repeated(project):
    from twobyteasr.app.stage_retry_commit import StageResultCommand
    candidate = type(project).from_dict(copy.deepcopy(project.to_dict()))
    candidate.cues[0].text = '重試後'
    candidate.generation_metadata['processing_recovery'] = {'version': 1, 'units': {}}
    return StageResultCommand(project, candidate, None)


def subtitles_downloaded(project):
    from twobyteasr.projects.link_import import LinkImportCommand, _snapshot
    after = type(project).from_dict(copy.deepcopy(project.to_dict()))
    after.cues.append(replace(copy.deepcopy(after.cues[0]), id='downloaded', start_ms=70_000, end_ms=71_000, text='下載的字幕'))
    after.generation_metadata['language'] = dict(code='zh', decided_by='downloaded_caption_track')
    after.studio_state['link_imports'] = {'version': 1, 'tasks': {}}
    return LinkImportCommand(project, None, prepared=(_snapshot(after), {}))


def speakers_recovered(project):
    from twobyteasr.recognition.speaker_recovery import candidate_snapshot
    project.generation_metadata['speaker_recovery'] = candidate_snapshot([], {'A', 'B'}, 2)
    return speakers_recovered_for_the_first_time(project)


def speakers_recovered_for_the_first_time(project):
    candidate = type(project).from_dict(copy.deepcopy(project.to_dict()))
    candidate.speakers[1].name = '找回的人'
    candidate.generation_metadata['speaker_recovery'] = dict(raw_segments=[], roles={}, expected_speakers=2)
    candidate.studio_state['speaker_track_order'] = ['B', 'A']
    return commands.RecoverSpeakersCommand(project, candidate)


@both
@pytest.mark.parametrize('made', [organized, stage_repeated, subtitles_downloaded, speakers_recovered])
def test_a_step_takes_back_only_what_it_changed(lab, made):
    """Locks and the background typed for a translation are set beside the history: undoing or redoing
    a step from before them used to put the whole of both dictionaries back, and they were gone."""
    page, stack = lab.page, lab.page.undo_stack
    beside = lambda: (page.project.studio_state.get('locked_speakers'), page.project.generation_metadata.get('translation_context'))

    def set_beside(locked, context):
        page.project.studio_state['locked_speakers'] = locked
        page.project.generation_metadata['translation_context'] = context

    def content():
        """Everything but the two settings and the history itself."""
        payload = page.payload()
        for name in ('locked_speakers', hl.history.KEY): payload['studio_state'].pop(name, None)
        payload['generation_metadata'].pop('translation_context', None)
        return payload
    command = made(page.project)
    before = content()
    stack.push(command)
    after = content()
    assert after != before

    set_beside(['A'], '遊戲直播')
    stack.undo()
    assert beside() == (['A'], '遊戲直播')
    assert content() == before
    set_beside([], '另一段背景')
    stack.redo()
    assert beside() == ([], '另一段背景')
    assert content() == after
    set_beside(['A'], '第三段')
    stack.checkout(hl.history.ROOT)
    assert beside() == (['A'], '第三段')
    assert content() == before


def apart_from_history(payload):
    """A saved project without the history itself, and without the count of repaints: every undo raises it."""
    payload = copy.deepcopy(payload)
    payload['studio_state'].pop(hl.history.KEY, None)
    for cue in payload['cues']: cue.pop('appearance_generation', None)
    return payload


def hidden_by_default(project):
    candidate = type(project).from_dict(copy.deepcopy(project.to_dict()))
    candidate.speakers[1].hidden = True
    candidate.generation_metadata['speaker_organization'] = {'low_share_policy': {'version': 1, 'ignored': {'B': {}}}}
    return commands.SetCandidateRoleCommand(project, candidate, automatic=True)


@both
@pytest.mark.parametrize('made', [speakers_recovered_for_the_first_time, hidden_by_default])
def test_a_step_whose_undo_leaves_something_can_be_returned_to(lab, made):
    """Undoing these two keeps something on purpose: the evidence to recover from, and that the default
    was declined. The step did not say so, and after one more edit its branch could not be reached."""
    page, stack = lab.page, lab.page.undo_stack
    stack.push(made(page.project))
    step, there = page.head, page.payload()
    stack.undo()
    left = page.payload()
    other = write(lab, lab.world.captions[0].key, '別的')
    aside = page.payload()

    stack.checkout(step)
    assert page.head == step and apart_from_history(page.payload()) == apart_from_history(there)
    stack.checkout(hl.history.ROOT)
    assert apart_from_history(page.payload()) == apart_from_history(left)
    stack.checkout(other)
    assert apart_from_history(page.payload()) == apart_from_history(aside)


# ---------------------------------------------------------------- rows

# ---------------------------------------------------------------- the picture and the file a crash leaves

@pytest.fixture(params=[4, 70], ids=['a few captions', 'many captions'])
def live(tmp_path, saved, request):
    return hl.Lab(tmp_path, captions=request.param, saved=saved, disk=False)


def shown(lab):
    """The captions the picture is drawn from."""
    return [(cue['id'], cue['text'], cue['speaker_id'], cue['start_ms']) for cue in
            hl.plain(lab.page._revision_store.materialize_render().timeline_cues)]


def there(lab):
    return [(cue['id'], cue['text'], cue['speaker_id'], cue['start_ms']) for cue in lab.page.payload()['cues']]


@both
def test_a_jump_takes_the_picture_and_the_recovery_file_along(live, tmp_path):
    """The file of a crash after a jump held the captions of the branch that was left, under the step gone to."""
    start = live.page.head
    write(live, 'c0', '第一条分支')
    live.push(commands.AssignSpeakerCommand(live.page.project, ['c1'], 'A'))
    first = live.page.head
    live.page.undo_stack.checkout(start)
    assert shown(live) == there(live)
    assert live.page.outdated(tmp_path / 'recovery') == []
    second = write(live, 'c2', '第二条分支')
    for step in (first, second, start, first):
        live.page.undo_stack.checkout(step)
        assert live.page.head == step
        assert shown(live) == there(live)
        assert live.page.outdated(tmp_path / 'recovery') == []


@both
def test_every_branch_can_be_returned_to_after_a_crash(live, tmp_path):
    start = live.page.head
    first = write(live, 'c0', '第一条分支')
    kept = {start: None, first: there(live)}
    live.page.undo_stack.checkout(start)
    kept[start] = there(live)
    second = write(live, 'c0', '第二条分支')
    kept[second] = there(live)
    live.page.undo_stack.checkout(first)
    page = live.opened(live.load(live.page.recovery(tmp_path / 'recovery')), live.page.path)
    assert page.head == first
    live.page = page
    for step in (first, *kept):
        page.undo_stack.checkout(step)
        assert (page.head, there(live)) == (step, kept[step])


@both
@pytest.mark.parametrize('way', ['push', 'undo', 'redo'])
def test_a_renamed_speaker_reaches_the_picture_and_the_recovery_file(live, tmp_path, way):
    live.push(commands.SetSpeakerCommand(live.page.project, 'A', {'name': '小明', 'color': '#123456'}))
    for move in {'push': (), 'undo': ('undo',), 'redo': ('undo', 'redo')}[way]:
        getattr(live.page.undo_stack, move)()
    drawn = [person.name for person in live.page._revision_store.materialize_render().speakers]
    assert drawn[0] == ('甲' if way == 'undo' else '小明')
    assert live.page.outdated(tmp_path / 'recovery') == []


@pytest.fixture
def studio(tmp_path, monkeypatch, request):
    """The Studio page itself, with captions only and without a player."""
    monkeypatch.setenv('TWOBYTEASR_DIAGNOSTIC_NO_PLAYER', '1')
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    project = studio_project.SubtitleProject(
        media=studio_project.StudioMedia(path=str(tmp_path / 'film.mp4'), duration_ms=600_000),
        speakers=[studio_project.StudioSpeaker('A', '甲'), studio_project.StudioSpeaker('B', '乙')],
        cues=[studio_project.StudioCue(f'c{k}', 3000*k, 3000*k + 1500, f'第{k}句', speaker_id='AB'[k % 2])
              for k in range(getattr(request, 'param', 6))])
    page = SubtitleStudioPage()
    hl.APP.processEvents()
    page.open_project(studio_project.save_project(project, tmp_path / 'studio.2byteproj'))
    hl.APP.processEvents()
    yield page
    page.close_page()
    page.deleteLater()
    hl.APP.processEvents()


def test_a_jump_takes_the_whole_page_along(studio):
    """Table, timeline, selection and the file of a crash: all on the step the history stands on."""
    stack, project = studio.undo_stack, studio.project
    head = lambda: hl.history.journal(project)['head']

    def parts():
        hl.APP.processEvents()
        told = lambda captions: {cue.id: (cue.text, cue.start_ms, cue.end_ms, cue.speaker_id) for cue in captions}
        table, there = studio.cue_model, told(project.cues)
        assert told(table.cue_at(row) for row in range(table.rowCount())) == there
        assert told(studio.timeline._timeline_cue_by_id.values()) == there
        assert told(studio.session._cue_lookup.values()) == there
        assert studio.selected_cue_id in there and set(studio.selected_cue_ids()) <= there.keys()
        assert told(studio_project.load_project(studio.flush_autosave()).cues) == there
        return there
    stack.push(commands.SetCueFieldsCommand(project, 'c1', {'text': '改过的句子'}, '编辑字幕'))
    plain, was = head(), parts()
    stack.push(commands.split_cue_command(project, 'c2', project.cues[2].start_ms + 700, '第', '2句'))
    stack.push(commands.delete_cues_command(project, ['c0']))
    cut, now = head(), parts()
    studio.select_cue(next(key for key in now if key not in was))
    for step, wanted in ((plain, was), (cut, now), (plain, was)):
        stack.checkout(step)
        assert parts() == wanted
    stack.undo()
    assert parts() == now


sizes = pytest.mark.parametrize('studio', [6, 100], ids=['a few captions', 'many captions'], indirect=True)


def on_screen(page, key):
    """The words and times of one caption in the project, the table, the timeline and the lookup of the page."""
    hl.APP.processEvents()
    table = page.cue_model
    found = [[cue for cue in rows if cue.id == key][0] for rows in (
        page.project.cues, [table.cue_at(row) for row in range(table.rowCount())],
        page.timeline._timeline_cue_by_id.values(), page.session._cue_lookup.values())]
    return [(cue.text, cue.start_ms, cue.end_ms) for cue in found]


@sizes
def test_the_page_goes_on_showing_edits_after_a_refused_one(studio, quiet):
    """The table kept the refused time, and none of the edits after it."""
    stack, project = studio.undo_stack, studio.project
    edit = lambda **values: stack.push(commands.SetCueFieldsCommand(project, 'c1', values, '编辑字幕',
                                                                   lambda: studio.cue_controller.cue_changed('c1')))
    edit(text='第一次')
    assert on_screen(studio, 'c1') == [('第一次', 3000, 4500)] * 4
    commands.seal_undo_merge(stack)
    steps = stack.count()
    edit(end_ms=2000)                           # an end before the start
    hl.APP.processEvents()
    assert stack.count() == steps and quiet
    assert on_screen(studio, 'c1') == [('第一次', 3000, 4500)] * 4
    commands.seal_undo_merge(stack)
    edit(text='第二次')
    assert on_screen(studio, 'c1') == [('第二次', 3000, 4500)] * 4
    stack.undo()
    assert on_screen(studio, 'c1') == [('第一次', 3000, 4500)] * 4


@sizes
def test_the_page_shows_what_is_typed_while_the_translation_window_has_the_captions(studio):
    """In a long project it showed the old words until the user paused for a second."""
    from twobyteasr.subtitle_rules.subtitle_translation import translation_source
    translation_source(studio.project)          # what the window reads when it opens
    for words in ('第一次', '第二次'):
        assert studio.cue_controller.set_text('c1', words)
        assert [row[0] for row in on_screen(studio, 'c1')] == [words] * 4


@sizes
def test_a_copy_that_is_undone_is_not_the_selected_caption_any_more(studio):
    from twobyteasr.timeline.studio_selection import ClipSelection, copy_selection_command
    stack, project = studio.undo_stack, studio.project
    command = copy_selection_command(project, ClipSelection(cue_ids={'c1', 'c3'}), 400_000, page=studio)
    stack.push(command)
    hl.APP.processEvents()
    studio.select_cue(project.cues[-1].id)
    stack.undo()
    hl.APP.processEvents()
    assert studio.selected_cue_id == project.cues[-1].id
    studio.cue_controller.nudge(20)             # raised: caption not found
    assert project.cues[-1].start_ms == 3000*(len(project.cues) - 1) + 20


@sizes
@pytest.mark.parametrize('way', ['undo', 'jump'])
def test_aligned_lyrics_can_be_taken_away_and_put_back(studio, way):
    """The new track got its name as the object that ``tr`` returns. The history kept it, no snapshot of the project
    could be made after that, and the undo left the lyrics where they were."""
    from types import SimpleNamespace
    from twobyteasr.studio import studio_lyrics_alignment as lyrics
    from twobyteasr.timeline.subtitle_import_command import ImportSubtitlesCommand
    project, stack = studio.project, studio.undo_stack
    before, texts = hl.history.journal(project)['head'], [cue.text for cue in project.cues]
    sung = [dict(text='唱一句', start_ms=0, end_ms=900, words=[dict(start_ms=0, end_ms=900, posterior=.9)])]
    stack.push(ImportSubtitlesCommand(project, lyrics._import_plan(
        project, SimpleNamespace(points=(100, 1100), lines=('唱一句',), enhance_voice=False), sung)))
    hl.APP.processEvents()
    after = hl.history.journal(project)['head']
    assert sorted(cue.text for cue in project.cues) == sorted([*texts, '唱一句'])
    stack.undo() if way == 'undo' else stack.checkout(before)
    assert [cue.text for cue in project.cues] == texts and hl.history.journal(project)['head'] == before
    stack.redo() if way == 'undo' else stack.checkout(after)
    assert sorted(cue.text for cue in project.cues) == sorted([*texts, '唱一句'])


@sizes
@pytest.mark.parametrize('way', ['undo', 'jump'])
def test_the_panels_follow_the_selection(studio, way):
    """An undo or a jump takes the selected caption away: the panels kept its words and times, for another caption."""
    stack, project = studio.undo_stack, studio.project
    studio.select_cue('c2')
    before = hl.history.journal(project)['head']
    stack.push(commands.add_cue_command(project, studio_project.StudioCue('new', 100, 900, '新句', speaker_id='A'),
                                        studio.cue_controller.model_changed))
    hl.APP.processEvents()
    studio.select_cue('new')
    hl.APP.processEvents()
    assert (studio.cue_text.toPlainText(), studio.start_ms.value()) == ('新句', 100)
    stack.undo() if way == 'undo' else stack.checkout(before)
    for _ in range(3):
        hl.APP.processEvents()
    chosen = next(cue for cue in project.cues if cue.id == studio.selected_cue_id)
    assert (studio.cue_text.toPlainText(), studio.start_ms.value()) == (chosen.text, chosen.start_ms)


@pytest.mark.parametrize('seed', [2, 4, 7])
def test_rows_with_the_picture_and_the_recovery_file(seed, tmp_path):
    made = hl.row(seed, 14, None, True, live=True)
    error = hl.play(made.steps, made.options, seed, folder=tmp_path, disk=False)
    assert error is None, f'{error} after {error.steps}'


ROWS = {
    'a merge of speakers, left and returned to':
        (86, dict(captions=3, saved=False), [('merge_people', 0, 0, 0), ('jump', 0, 0, 0), ('jump', 1, 0, 0)]),
    'a jump over a merge, undone':
        (71, dict(captions=3, saved=True), [('type_text', 0, 0, 0), ('move_caption', 0, 0, 0), ('move_caption', 0, 0, 0),
                                            ('merge_people', 0, 0, 0), ('receive_translation', 0, 0, 0), ('jump', 0, 0, 0),
                                            ('undo', 0, 0, 0)]),
    'a stretch cut out, undone and returned to':
        (119, dict(captions=3, saved=False), [('cut_out', 0, 0, 0), ('undo', 0, 0, 0), ('jump', 1, 0, 0)]),
    'typed, joined, translated by the service, divided, left':
        (67, dict(captions=3, saved=True), [('type_translation', 0, 0, 0), ('merge_captions', 0, 0, 0), ('receive_translation', 0, 0, 0),
                                            ('type_text', 0, 0, 0), ('type_text', 0, 0, 0), ('split_caption', 1, 0, 0), ('jump', 0, 0, 0)]),
}


@pytest.mark.parametrize('name', ROWS)
def test_the_shortest_rows(name, tmp_path):
    seed, options, steps = ROWS[name]
    error = hl.play(steps, options, seed, folder=tmp_path)
    assert error is None, f'{error} after {error.steps}'
