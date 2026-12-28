"""A saved project that something changes beside its edit history can still be walked back, caption by caption.

The history names a caption by its place in the list. The finished page, a retry, a recognition and the
cutting tool put captions in or take them out in the file itself. The steps made before then met other
captions: a jump wrote the old text of one caption into its neighbour, or was refused for good.
Synthetic projects only. TIMELINE_LAB_SOURCE names another source tree to test:

    python -m pytest native/timeline_lab/regressions/test_history_outside_edits.py -q
"""
import copy
import hashlib
import os
import sys
import tempfile
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, os.environ.get('TIMELINE_LAB_SOURCE', str(Path(__file__).resolve().parents[3])))
sys.path.insert(1, str(Path(__file__).resolve().parent))
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
HOME = tempfile.mkdtemp(prefix='history-outside-')
for name in ('HOME', 'USERPROFILE', 'LOCALAPPDATA', 'APPDATA', 'XDG_DATA_HOME', 'XDG_CONFIG_HOME', 'XDG_CACHE_HOME'):
    os.environ[name] = HOME

import pytest                                                                        # noqa: E402

import history_lab as hl                                                             # noqa: E402
from twobyteasr.app import completion_ai_repair as repair                            # noqa: E402
from twobyteasr.app import stage_retry_commit                                        # noqa: E402
from twobyteasr.projects import recognition_evidence_store, studio_project as sp     # noqa: E402
from twobyteasr.recognition import audio_lane_results, recognition_input             # noqa: E402
from twobyteasr.recognition.recognition_result import source_stat, stamp_result      # noqa: E402
from twobyteasr.timeline import cut_cli                                              # noqa: E402
from twobyteasr.timeline import studio_commands as commands                          # noqa: E402

SAME = '同一句话'


def opened(path):
    return hl.Page(hl.Lab.load(path), path)


def write(page, key, text):
    commands.seal_undo_merge(page.undo_stack)
    page.undo_stack.push(commands.SetCueFieldsCommand(page.project, key, {'text': text}, '编辑字幕'))


def steps(path):
    return hl.history.journal(sp.load_project(path))


def in_file(path):
    return hl.read(sp.load_project(path).to_dict())


def unequal(path, page):
    """Every part of the project in the window that is not as the file has it."""
    saved, shown = opened(path).payload(), page.payload()
    return [(name, str(saved.get(name))[:200], str(shown.get(name))[:200]) for name in saved.keys() | shown.keys()
            if name != 'updated_at' and saved.get(name) != shown.get(name)]


def edit(folder):
    """A saved project with a history of two branches: the file, and what every step of it looked like.

    兔白 had put the caption ``added`` between c0 and c1 before. Two neighbours were given the same words."""
    path = folder / 'project' / 'edited.2byteproj'
    path.parent.mkdir(parents=True)
    project = hl.film(6)
    project.studio_state['caption_timeline']['source_archive'] = [asdict(cue) for cue in project.cues]
    added = copy.deepcopy(project.cues[1])
    added.id, added.text, added.original_text, added.evidence_refs = 'added', '补上的一句', '补上的一句', []
    added.start_ms, added.end_ms = 1400, 1900
    project.cues.insert(1, added)
    sp.save_project(project, path)
    page, looked = opened(path), {}

    def note():
        looked[page.head] = hl.read(page.payload())
    note()
    write(page, 'c1', SAME)
    note()
    fork = page.head
    write(page, 'c4', '另一条分支')
    note()
    page.undo_stack.checkout(fork)
    write(page, 'c2', SAME)
    note()
    page.undo_stack.push(commands.SpliceCuesCommand(page.project, 5, 1, [], '删除字幕'))
    note()
    write(page, 'c3', SAME)
    note()
    page.write(path)
    return path, looked


@pytest.fixture
def edited(tmp_path):
    return edit(tmp_path)


def halves(cue, number=''):
    """One caption's saved row as two."""
    one, two = asdict(cue), asdict(cue)
    middle, cut = (cue.start_ms + cue.end_ms) // 2, len(cue.text) // 2
    one.update(end_ms=middle, text=cue.text[:cut], original_text=cue.text[:cut])
    two.update(id=cue.id + '-b' + number, start_ms=middle, text=cue.text[cut:], original_text=cue.text[cut:])
    return one, two


def caption(project, key):
    return next(cue for cue in project.cues if cue.id == key)


# ---------------------------------------------------------------- what changes the file beside the history

def undone_on_the_finished_page(path, again=False):
    """撤回这条, and 改回兔白的: the caption 兔白 had added goes, and comes back."""
    record = dict(project_path=str(path), saved_sha256='', _path=str(path.parent / 'record.json'), changes=[
        dict(change_id='x', category='speech', before=[], after=[repair._cue_row(caption(sp.load_project(path), 'added'))],
             undone=False, meta={})])
    assert repair.set_change_undone(record, 'x', True)
    if again:
        assert repair.set_change_undone(record, 'x', False)


def undone_and_put_back(path):
    undone_on_the_finished_page(path, again=True)


def repaired(path):
    """交给兔白 divides a caption and adds one."""
    plan = repair.RepairPlan([], {}, str(path), {}, repair.file_identity(path))
    project = sp.load_project(path)
    one, two = halves(caption(project, 'c0'))
    new = dict(one, id='heard', start_ms=1310, end_ms=1390, text='听到', original_text='听到')
    assert repair._swap(project, [repair._cue_row(caption(project, 'c0'))], [one, two, new])
    repair.commit_repair(plan, repair.RepairResult(project, {}))


def retried_and_closed(path):
    """A retry of the sentences writes the file at once. The window is then closed without saving."""
    page = opened(path)
    page.project_path = path
    unit = dict(key='u', project_id=str(page.project.project_id), stage='grouping', cue_ids=['c0'], status='completed',
                replacements={'c0': list(halves(caption(page.project, 'c0')))})
    stage_retry_commit.commit_unit_result(page, {}, unit)


def heard(path, captions):
    """A run on the project's sound: its snapshot, its result as a project of its own, and what it heard."""
    snapshot = recognition_input.capture_recognition_snapshot(sp.load_project(path), path)
    fresh, sound = hl.film(captions), path.parent / 'heard.wav'
    for cue in fresh.cues:
        cue.id = 'new-' + cue.id
        cue.text = cue.original_text = SAME
    sound.write_bytes(b'the sound')
    result = recognition_input.attach_timeline_result(fresh, snapshot)
    result.generation_metadata['media_identity'] = dict(
        fingerprint='f', path=str(sound), sha256=hashlib.sha256(b'the sound').hexdigest(), **source_stat(sound.stat()))
    target = path.parent / 'recognition-results' / 'run' / 'result.2byteproj'
    target.parent.mkdir(parents=True)
    return snapshot, result, target


def recognized(path, merge=None):
    """The whole recording is recognized again, and the result written into the project it came from."""
    snapshot, result, target = heard(path, 8)
    stamp_result(result, target, job_id='job', media_identity=result.generation_metadata['media_identity'])
    sp.save_project(result, target)
    recognition_input.adopt_timeline_result(target, snapshot, merge_saved=merge)


def one_track_recognized(path):
    """Only one sound track is recognized again: its captions join those of the others."""
    snapshot, result, target = heard(path, 1)
    snapshot['fingerprint'] = 'f'
    lane = path.parent / 'lane' / 'lane.2byteproj'
    lane.parent.mkdir()
    sp.save_project(result, lane)
    run = dict(audio_source=dict(source_key='another file', lane_id='A2', source_name='heard.wav', ordinal=0, record={}))
    audio_lane_results.combine_lane_results(snapshot, [(run, lane)], target, job_id='job')
    recognition_input.adopt_timeline_result(target, snapshot)


def recognized_and_merged(path):
    """As the open Studio page does: its own captions stay on the disk's project, the new ones are put into it."""
    def merge(saved, incoming):
        saved.cues, saved.speakers = copy.deepcopy(incoming.cues), copy.deepcopy(incoming.speakers)
        saved.asr_evidence = copy.deepcopy(incoming.asr_evidence)
        saved.studio_state['caption_timeline'] = copy.deepcopy(incoming.studio_state['caption_timeline'])
        for key in ('recognition_result', 'timeline_recognition', 'media_identity'):
            saved.generation_metadata[key] = copy.deepcopy(incoming.generation_metadata[key])
    recognized(path, merge)


def cut_with_the_tool(path):
    """``--ai-cut`` writes a project in place."""
    def change(project, _target):
        project.cues = [cue for cue in project.cues if cue.id != 'c0']
        return {}
    cut_cli._edit(SimpleNamespace(project=str(path), out=''), change)


FLOWS = [undone_on_the_finished_page, undone_and_put_back, repaired, retried_and_closed, recognized,
         one_track_recognized, recognized_and_merged, cut_with_the_tool]


@pytest.fixture(autouse=True)
def away_from_the_window(monkeypatch, tmp_path):
    monkeypatch.setattr(repair, 'backup_root', lambda: tmp_path / 'backups')
    monkeypatch.setattr(recognition_input, '_graph_sources', lambda _graph: {})     # the film is not a real file
    monkeypatch.setattr(cut_cli, '_app', lambda: None, raising=False)


@pytest.mark.parametrize('flow', FLOWS, ids=lambda flow: flow.__name__)
def test_every_earlier_step_is_reached_with_its_own_captions(edited, flow):
    path, looked = edited
    flow(path)
    now = in_file(path)
    page = opened(path)
    last = page.head
    for node, wanted in reversed(looked.items()):
        page.undo_stack.checkout(node)
        assert page.head == node
        assert not hl.difference(wanted, hl.read(page.payload()))
    page.undo_stack.checkout(last)          # and what the flow made is not lost by it
    assert not hl.difference(now, hl.read(page.payload()))


def test_a_jump_away_and_back_leaves_every_field_as_the_file_has_it(tmp_path):
    found = {}
    for flow in FLOWS:
        path, looked = edit(tmp_path / flow.__name__)
        flow(path)
        page = opened(path)
        last = page.head
        for node in (*looked, last):
            page.undo_stack.checkout(node)
        if rows := unequal(path, page):
            found[flow.__name__] = rows
    assert found == {}


@pytest.mark.parametrize('flow', FLOWS, ids=lambda flow: flow.__name__)
def test_the_file_holds_what_the_flow_wrote_and_every_old_step(edited, flow):
    path, _looked = edited
    before = steps(path)
    flow(path)
    after = steps(path)
    assert before['nodes'].items() <= after['nodes'].items()
    new = after['nodes'].keys() - before['nodes'].keys()
    assert after['head'] in new                                             # what the flow did is a step of its own
    # In the form of the others. One that replaces every caption has no neighbour to name (pull request 115),
    # and only one sound track recognized again changes the speakers, which it names (pull request 117).
    may = {recognized: {'captions'}, recognized_and_merged: {'captions'}, one_track_recognized: {'rows'}}.get(flow, set())
    assert set(after['nodes'][after['head']]) ^ set(before['nodes'][before['head']]) <= may


@pytest.mark.parametrize('flow', FLOWS, ids=lambda flow: flow.__name__)
def test_a_project_without_a_history_gets_none(tmp_path, edited, flow):
    path, _looked = edited
    project = sp.load_project(path)
    project.studio_state.pop(hl.history.KEY)
    sp.save_project(project, path)
    flow(path)
    assert hl.history.KEY not in sp.load_project(path).studio_state


def taken_away(path, rows):
    """An older version, which does not know the history, takes the first caption or clip away and saves."""
    project = sp.load_project(path)
    del rows(project)[0]
    sp.save_project(project, path)


def test_a_caption_that_comes_back_stands_between_its_neighbours_after_an_older_version_edited(edited):
    path, looked = edited
    undone_on_the_finished_page(path)
    taken_away(path, lambda project: project.cues)
    page = opened(path)
    before = list(looked)[-1]
    page.undo_stack.checkout(before)
    assert [(row['id'], row['text']) for row in page.payload()['cues']] == [
        (row.key, row.text) for row in looked[before].captions if row.key != 'c0']


def test_the_clip_that_was_changed_beside_the_history_is_the_one_that_is_put_back(edited):
    """Two clips look alike in what was changed: by its place alone the step would change the other one."""
    path, _looked = edited
    project = sp.load_project(path)
    project.video_tracks[0].clips[2].enabled = False
    sp.save_project(project, path)
    before = steps(path)['head']

    def hide(project, _target):
        project.video_tracks[0].clips[1].enabled = False
        return {}
    cut_cli._edit(SimpleNamespace(project=str(path), out=''), hide)
    taken_away(path, lambda project: project.video_tracks[0].clips)
    page = opened(path)
    page.undo_stack.checkout(before)
    assert [(row['id'], row['enabled']) for row in page.payload()['video_tracks'][0]['clips']] == [('v1', True), ('v2', False)]


def test_the_window_goes_on_after_a_retry(edited):
    """The step in the file is for a window that closes. The open one has its own, and saves that."""
    path, looked = edited
    page = opened(path)
    page.project_path = path
    unit = dict(key='u', project_id=str(page.project.project_id), stage='grouping', cue_ids=['c0'], status='completed',
                replacements={'c0': list(halves(caption(page.project, 'c0')))})
    count, head = len(hl.history.journal(page.project)['nodes']), page.head
    stage_retry_commit.commit_unit_result(page, {}, unit)
    assert len(hl.history.journal(page.project)['nodes']) == count + 1
    page.undo_stack.undo()
    assert page.head == head and not hl.difference(looked[head], hl.read(page.payload()))
    page.undo_stack.redo()
    page.write(path)
    assert steps(path)['head'] == page.head and len(steps(path)['nodes']) == count + 1


def test_a_result_of_its_own_starts_without_the_steps_of_another_project(edited, tmp_path):
    """The result of a run is a new project with new captions: the steps it was given named others."""
    path, _looked = edited
    snapshot = recognition_input.capture_recognition_snapshot(sp.load_project(path), path)
    fresh = hl.film(8)
    result = recognition_input.attach_timeline_result(fresh, snapshot)
    assert not hl.history.journal(result)['nodes']
    assert hl.history.journal(sp.load_project(path))['nodes']        # the project it came from has them all


def test_a_part_recognized_again_starts_without_them_too(edited):
    path, _looked = edited
    snapshot = recognition_input.capture_recognition_snapshot(sp.load_project(path), path, range_ms=(2000, 6000))
    result = recognition_input.attach_timeline_result(hl.film(2), snapshot)
    assert result.cues and not hl.history.journal(result)['nodes']


def test_a_run_that_heard_nothing_keeps_the_steps(edited):
    """Its project has the same captions in the same places."""
    path, looked = edited
    snapshot = recognition_input.capture_recognition_snapshot(sp.load_project(path), path)
    empty = hl.film(2)
    empty.cues = []
    result = recognition_input.attach_timeline_result(empty, snapshot)
    target = path.parent / 'empty.2byteproj'
    sp.save_project(result, target)
    page = opened(target)
    for node, wanted in looked.items():
        page.undo_stack.checkout(node)
        assert not hl.difference(wanted, hl.read(page.payload()))


@pytest.fixture
def beside(edited, monkeypatch):
    """The project keeps its recognition evidence in a file beside it, as a long recording does.

    ``within`` takes it back in: editing such a project is another matter (pull request 88)."""
    path, _looked = edited

    def saved(smallest):
        monkeypatch.setattr(recognition_evidence_store, 'MIN_BYTES', smallest)
        sp.save_project(sp.load_project(path), path)
    usual = recognition_evidence_store.MIN_BYTES
    saved(1)
    assert vars(sp.load_project(path)).get('_external_asr')
    return SimpleNamespace(within=lambda: saved(usual))


@pytest.mark.parametrize('flow', FLOWS, ids=lambda flow: flow.__name__)
def test_the_same_with_the_recognition_kept_beside_the_project(edited, beside, flow):
    path, looked = edited
    evidence = sp.load_project(path).asr_evidence
    flow(path)
    beside.within()
    page, now = opened(path), in_file(path)
    last, heard_now = page.head, page.payload()['asr_evidence']
    for node, wanted in reversed(looked.items()):
        page.undo_stack.checkout(node)
        assert not hl.difference(wanted, hl.read(page.payload()))
    assert page.payload()['asr_evidence'] == evidence
    page.undo_stack.checkout(last)
    assert page.payload()['asr_evidence'] == heard_now
    assert not hl.difference(now, hl.read(page.payload()))


def test_a_damaged_attachment_does_not_stop_a_new_recognition(edited, beside, monkeypatch):
    """The result replaces the evidence that cannot be read. (No other flow can save such a project at all.)"""
    path, _looked = edited
    read, plain = recognition_evidence_store.read_field, sp.load_project(path).to_dict()
    files = {item.name for item in path.parent.rglob('*.gz')}
    assert files

    def broken(folder, ref):
        if recognition_evidence_store.field_path(folder, ref).name in files:
            raise ValueError('识别证据附件损坏')
        return read(folder, ref)
    monkeypatch.setattr(recognition_evidence_store, 'read_field', broken)
    # The snapshot is of the open project, which had read the evidence before.
    monkeypatch.setattr(recognition_input, 'capture_recognition_snapshot', lambda *_a: dict(
        project=plain, project_id=plain['project_id'], project_path=str(path), project_revision='r', fingerprint='f',
        duration_ms=hl.LONG, sequence=plain['edit_sequence']))
    before = steps(path)
    recognized(path)
    after = steps(path)
    assert before['nodes'].items() < after['nodes'].items() and after['head'] not in before['nodes']
    assert {cue.text for cue in sp.load_project(path).cues} == {SAME}
