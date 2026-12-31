"""A jump in the history goes where the document was, after everything a person does in between.

Each of these was refused, or left the history and the document apart, until 2026-12-24."""
import copy
import json
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtWidgets import QApplication, QWidget

from tests.test_managed_recognition_project_20261207 import STEP, recognised
from twobyteasr.projects.edit_journal import KEY
from twobyteasr.projects.save_ownership import bind_studio_reader
from twobyteasr.projects.studio_project import (AudioClip, AudioTrack, MediaAsset, StudioCue, StudioMedia, StudioSpeaker,
                                                SubtitleProject, VideoClip, VideoTrack, load_project, save_project)
from twobyteasr.projects.studio_revisions import StudioRevisionStore
from twobyteasr.projects.studio_runtime_state import state_for
from twobyteasr.studio import history_drawer_ui as history
from twobyteasr.timeline.managed_caption_splice import prepare_intervals
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
from twobyteasr.timeline.studio_commands import (BatchTimingCommand, SetCueFieldsCommand, SetSpeakerCommand,
                                                 merge_cues_command, split_cue_command)
from twobyteasr.timeline.studio_selection import ClipSelection, move_selection_command


@pytest.fixture(scope='module', autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


class Session:
    def __init__(self, path):
        self.project = load_project(path)
        bind_studio_reader(self.project)
        self.page = QWidget()
        self.page.project = self.project
        self.page._revision_store = StudioRevisionStore(self.project)
        state_for(self.project).subscribe(self.page._revision_store.consume)
        self.stack = self.page.undo_stack = history.HistoryStack(self.page)

    @property
    def graph(self):
        return history.readable(history.journal(self.project))

    @property
    def head(self):
        return self.graph['head']

    def text(self, cue, value):
        self.stack.push(SetCueFieldsCommand(self.project, cue, {'text': value}, 'Edit subtitle'))


def document(project):
    """Everything that is in the project, without what the program notes for itself."""
    data = json.loads(json.dumps(copy.deepcopy(project).to_dict()))
    data['studio_state'].pop(KEY, None)
    data.pop('updated_at', None)
    for cue in data['cues']:
        cue.pop('appearance_generation')
    records = data['generation_metadata'].get('translation_records') or {}
    records.pop('history', None)
    for record in records.get('records', {}).values():
        for key in history._NOTES:
            record.pop(key, None)
    return data


def film(count=70, overlaps=False):
    project = recognised(5, count)
    if not overlaps:
        project.generation_metadata['display_overlap_audit'] = {'status': 'user_undone'}
    project.media_pool.append(MediaAsset('b', 'b.mp4', duration_ms=60_000, video_metadata=dict(width=100, height=100)))
    project.validate()
    project.video_tracks.append(VideoTrack('V2', 'V2', [VideoClip('b1', 'b', 0, 20_000, 30_000, 50_000),
                                                       VideoClip('b2', 'b', 20_000, 40_000, 70_000, 90_000)], z_index=1))
    project.validate()
    for track in project.video_tracks:
        track.locked = False
    return project


def test_typing_undoing_and_jumping(tmp_path):
    session = Session(save_project(film(), tmp_path / 'a.2byteproj'))
    start = document(session.project)
    session.text('c8', '改过的字')
    typed, head = document(session.project), session.head
    for undone in (False, True, False):
        session.stack.undo()
        if undone:
            session.stack.redo(), session.stack.undo()
        session.stack.redo()
        assert session.stack.checkout('root') and document(session.project) == start
        assert session.stack.checkout(head) and document(session.project) == typed
        epoch = next(cue for cue in session.project.cues if cue.id == 'c8').appearance_generation
        session.stack.undo()
        assert next(cue for cue in session.project.cues if cue.id == 'c8').appearance_generation > epoch
        session.stack.redo()


EDITS = {
    'split': lambda p: split_cue_command(p, 'c8', 8 * STEP + 800, '今天我们来看', '这个游戏真的'),
    'merge': lambda p: merge_cues_command(p, ['c6', 'c7']),
    'move': lambda p: move_selection_command(p, ClipSelection(cue_ids={'c8'}), 300),
    'retime': lambda p: BatchTimingCommand(p, {'c8': (8 * STEP + 100, 8 * STEP + 1900)}),
    'ripple': lambda p: ripple_ranges_command(p, [(9000, 9700)]),
}


@pytest.mark.parametrize('name', EDITS)
def test_an_edit_is_undone_exactly_and_jumped_over_after_reopening(tmp_path, name):
    session = Session(save_project(film(), tmp_path / 'a.2byteproj'))
    session = Session(save_project(session.project, tmp_path / 'b.2byteproj'))
    start = document(session.project)
    session.stack.push(EDITS[name](session.project))
    made, head = document(session.project), session.head
    session.stack.undo()
    assert document(session.project) == start
    session.stack.redo()
    assert document(session.project) == made
    session = Session(save_project(session.project, tmp_path / 'c.2byteproj'))
    for target, expected in (('root', start), (head, made), ('root', start)):
        assert session.stack.checkout(target) and document(session.project) == expected


def test_a_clip_moved_past_another_is_written_where_it_ends_up(tmp_path):
    session = Session(save_project(film(), tmp_path / 'a.2byteproj'))
    start = document(session.project)
    session.stack.push(move_selection_command(session.project, ClipSelection(video_ids={'b1'}), 100_000))
    assert [clip.id for clip in session.project.video_tracks[1].clips] == ['b2', 'b1']
    made, head = document(session.project), session.head
    assert session.stack.checkout('root') and document(session.project) == start
    assert session.stack.checkout(head) and document(session.project) == made


def test_a_name_the_check_does_not_accept_leaves_no_step_behind(tmp_path):
    from twobyteasr.projects.speaker_names import initialize_speaker_names
    cues = [StudioCue(f'c{i}', i * 2000, i * 2000 + 1500, f'第{i}句', f'S0{1 + i % 2}') for i in range(20)]
    project = SubtitleProject(StudioMedia('a.mp4', duration_ms=50_000), cues=cues,
                              speakers=[StudioSpeaker('S01'), StudioSpeaker('S02')])
    initialize_speaker_names(project)
    project.validate()
    session = Session(save_project(project, tmp_path / 'a.2byteproj'))
    session.text('c3', '改过的字')
    before, wanted = document(session.project), session.head
    session.stack.push(SetSpeakerCommand(session.project, 'S01', {'name': 'S01'}, text='修改说话人名称'))
    assert session.project.speakers[0].name == 'S00' and session.head == wanted
    session.stack.push(SetSpeakerCommand(session.project, 'S01', {'name': '主持人'}, text='修改说话人名称'))
    named = document(session.project)
    session.stack.undo(), session.stack.redo()
    assert document(session.project) == named
    session.stack.checkout(wanted)
    assert document(session.project) == before


def test_a_role_change_that_was_put_back_is_no_step(tmp_path):
    from tests.test_candidate_roles_batch import _project
    from twobyteasr.recognition.speaker_recovery import apply_candidate_roles, load_candidate_snapshot
    from twobyteasr.timeline.studio_commands import SetCandidateRoleCommand
    project = _project()
    project.validate()
    session = Session(save_project(project, tmp_path / 'a.2byteproj'))
    session.text(session.project.cues[1].id, '改')
    before, head, calls = document(session.project), session.head, []

    def refresh():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError('the panel could not be drawn')
    roles = apply_candidate_roles(session.project, load_candidate_snapshot(session.project), [('API_S03', 'game')])
    command = SetCandidateRoleCommand(session.project, roles, refresh)
    session.stack.push(command)
    assert command.error and document(session.project) == before and session.head == head
    assert session.stack.checkout('root')


def test_words_found_again_on_opening_are_a_step_of_their_own(tmp_path):
    session = Session(save_project(film(), tmp_path / 'a.2byteproj'))
    session.stack.push(split_cue_command(session.project, 'c8', 8 * STEP + 800, '今天我们', '来看这个'))
    made, head = document(session.project), session.head
    session = Session(save_project(session.project, tmp_path / 'b.2byteproj'))
    assert session.graph['nodes'][session.head]['parent'] == head
    assert session.stack.checkout(head) and document(session.project) == made
    assert session.stack.checkout('root')


def test_caption_ends_shortened_on_opening_do_not_close_the_history(tmp_path):
    session = Session(save_project(film(overlaps=True), tmp_path / 'a.2byteproj'))
    start = document(session.project)
    assert any(cue['transform'].get('display_handoff') for cue in start['cues'])
    session.text('c30', '改过的字')
    head, made = session.head, document(session.project)
    assert session.stack.checkout('root') and document(session.project)['cues'] == start['cues']
    assert session.stack.checkout(head) and document(session.project)['cues'] == made['cues']
    again = Session(save_project(session.project, tmp_path / 'b.2byteproj'))
    assert again.stack.checkout('root') and document(again.project)['cues'] == start['cues']


def test_a_jump_that_cannot_be_undone_keeps_the_document_and_its_place_together(tmp_path, app):
    session = Session(save_project(film(), tmp_path / 'a.2byteproj'))
    session.text('c8', '第一次')
    session.text('c9', '第二次')
    first = next(key for key, node in session.graph['nodes'].items() if node['parent'] == 'root')
    session.stack.checkout('root')
    session.project.cues[8].text = '历史之外的改动'
    held = document(session.project)
    session.stack.undo()
    assert document(session.project) == held and session.head == 'root'
    app.processEvents()
    assert session.stack.count() == 0 and session.head == 'root' and first in session.graph['nodes']
    session.text('c10', '还能继续编辑')
    assert session.graph['nodes'][session.head]['parent'] == 'root'


@pytest.mark.parametrize('damage', ('letters', 'short', 'bytes', 'nothing', 'data', 'names', 'count', 'extra'))
def test_a_damaged_step_is_in_the_way_of_nothing_but_itself(tmp_path, damage):
    session = Session(save_project(film(200), tmp_path / 'a.2byteproj'))
    for number in range(5):
        session.stack.push(ripple_ranges_command(session.project, [(9000 + number * 5000, 9700 + number * 5000)]))
    path = save_project(session.project, tmp_path / 'b.2byteproj')
    saved = json.loads(path.read_text('utf-8'))
    nodes = saved['studio_state'][KEY]['nodes']
    key, record = next((key, node['delta'][0]) for key, node in nodes.items()
                       if node['delta'][0][0] == ['@packed'] and node['delta'][0][1][1])
    data, own = record[1][0], record[1][1]
    if damage == 'letters': record[1][1] = own[:20] + ' "\\' + own[23:]
    if damage == 'short': record[1][1] = own[:len(own) // 2]
    if damage == 'bytes': record[1][1] = own[:40] + ('1' if own[40] == '0' else '0') + own[41:]
    if damage == 'nothing': record[1][1] = None
    if damage == 'data': record[1][0] = data[:len(data) // 2]
    if damage == 'names': record[1][2] = ['nothing']
    if damage == 'count': record[2] = ['x']
    if damage == 'extra': record[1].append({'later': 1})
    kept = copy.deepcopy(nodes[key]['delta'])
    path.write_text(json.dumps(saved, ensure_ascii=False), encoding='utf-8', newline='\n')
    session = Session(path)
    before = document(session.project)
    try:
        session.stack.checkout('root')
    except ValueError as error:
        assert str(error) == history.DAMAGED and document(session.project) == before
    session = Session(path)
    session.text('c3', '改')
    again = json.loads(save_project(session.project, tmp_path / 'c.2byteproj').read_text('utf-8'))
    after = again['studio_state'][KEY]['nodes'][key]['delta']
    assert len(after[0][1][0]) > 100 and kept[0][1][0].startswith(after[0][1][0][:-5])      # what is left of it stays
    assert history.opening(session.graph['nodes'][key]['delta'], 5) is not None
    drawer = history.HistoryDrawer(session.page)
    drawer.rows.setCurrentRow(next(row for row, entry in enumerate(drawer.entries) if entry[0] == key))
    assert drawer.info.toPlainText()
    drawer.close()


@pytest.mark.parametrize('managed', [True, False])
def test_a_look_at_an_old_branch_of_an_old_project_keeps_the_newer_work_within_reach(tmp_path, managed):
    """Until 1.3.3 an undone move left where the caption had stood beside its words; the visit takes that away."""
    path = save_project(film(), tmp_path / 'p.2byteproj')
    first = Session(path)
    cue = first.project.cues[20]
    moved = dict(start_ms=cue.start_ms + 400, end_ms=cue.end_ms + 400)
    first.stack.push(SetCueFieldsCommand(first.project, cue.id, moved, 'Adjust timing'))
    old_step = first.head
    first.stack.undo()
    first.project.studio_state['caption_timeline']['instances'][cue.id]['display_interval'] = list(moved.values())
    save_project(first.project, path)

    again = Session(path)
    if not managed:
        again.project.cues
    again.stack.push(SetCueFieldsCommand(again.project, cue.id, dict(
        start_ms=cue.start_ms + 700, end_ms=cue.end_ms + 800), 'Adjust timing'))
    again.text(again.project.cues[30].id, 'later work')
    last, before = again.head, document(again.project)
    again.stack.checkout(old_step)
    again.stack.undo()
    assert again.head == last and again.stack.count() and document(again.project)['cues'] == before['cues']
    again.stack.checkout(old_step)
    again.stack.checkout(last)
    assert document(again.project)['cues'] == before['cues']


def test_the_open_project_can_be_copied_while_and_after_its_history_is_shortened(tmp_path, monkeypatch, app):
    """Loudness, AI line breaking, silence detection and others work on a copy; all of them failed after one cut."""
    import threading
    from tests.test_review_replay_and_window_bounds import _page
    from twobyteasr.projects import history_compaction
    _app, page = _page(tmp_path, monkeypatch, [StudioCue('a', 1000, 2500, '第一句')])
    go = threading.Event()

    def start(*_args):
        worker = threading.Thread(target=go.wait, args=(10,), daemon=True)
        worker.start()
        return worker
    monkeypatch.setattr(history_compaction, 'start', start)
    try:
        page._shorten_history()
        assert copy.deepcopy(page.project).cues[0].text == '第一句'
        go.set()
        page._history_shortening.join()
        assert copy.deepcopy(page.project).cues[0].text == '第一句'
    finally:
        go.set()
        page.close_page()
        page.deleteLater()
        app.processEvents()
