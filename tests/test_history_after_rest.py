"""An opened project is edited, the user pauses, and it can still be saved (QA, 2026-12-26).

A recovered project hands its history on as plain records. 0.9 s after an edit the window takes the captions back
and packs the history again; a long step beside the way to the present content was then refused at every save:
「editor_branch_journal_v1.nodes.… 與 Rust 不一致，已停止保存」."""
import base64
import json
import shutil

import pytest

from tests.writer_desk import Desk, needs_writer, spoken
from twobyteasr.projects import compact_history, edit_journal, history_compaction, request_log
from twobyteasr.projects.studio_project import load_project
from twobyteasr.studio.history_drawer_ui import journal
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
from twobyteasr.timeline.studio_commands import SetCueFieldsCommand


@pytest.fixture
def desk(tmp_path):
    needs_writer()
    movie = tmp_path/'film.mp4'
    movie.write_bytes(b'x')
    desk = Desk(spoken(movie, [(f'c{i}', 100*i, 100*i+90, []) for i in range(120)]), tmp_path/'film.2byteproj', rust=True)
    yield desk
    desk.close()


def text(desk, key, words):
    desk.push(lambda project: SetCueFieldsCommand(project, key, {'text': words}, 'text'))


def test_a_project_can_be_saved_after_a_pause(desk):
    desk.stack.push(ripple_ranges_command(desk.project, [(500, 6500)], page=desk.page, include_independent_audio=True))
    desk.stack.undo()
    text(desk, 'c2', 'another way')                             # the long step now lies beside the way
    desk.save()
    desk.close()
    project = load_project(desk.path, defer_caption_index=True)
    project.cues[0]                                             # a recovered project was read before the editor had it
    desk._sit(project)
    assert max(len(node['delta']) for node in journal(desk.project)['nodes'].values() if type(node['delta']) is list) > 100
    for n in range(2):
        desk.project.cues[3]                                    # an old reader borrows the captions
        desk.rest()
        text(desk, 'c3', f'more {n}')
        desk.save()
    assert desk.rests['taken'] == 2
    desk.stack.undo()
    desk.save()


def beside_the_way(desk):
    desk.stack.undo()
    text(desk, 'c2', 'another way')


def test_a_damaged_step_beside_the_way_does_not_stop_the_saving(desk):
    desk.stack.push(ripple_ranges_command(desk.project, [(500, 6500)], page=desk.page, include_independent_audio=True))
    beside_the_way(desk)
    desk.save()
    desk.close()
    data = json.loads(desk.path.read_bytes()) if desk.path.read_bytes()[:1] == b'{' else None
    if data is None:                                            # the sealed form: write the readable one beside it
        project = load_project(desk.path)
        data = project.to_dict()
    nodes = data['studio_state']['editor_branch_journal_v1']['nodes']
    short = [node['delta'] for node in nodes.values() if compact_history.is_packed(node['delta'])]
    assert short
    raw = bytearray(base64.b85decode(short[0][0][1][0]))
    raw[len(raw)//2] ^= 0xff
    short[0][0][1][0] = base64.b85encode(bytes(raw)).decode()
    desk.path.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8', newline='\n')
    project = load_project(desk.path, defer_caption_index=True)
    project.cues[0]
    desk._sit(project)
    for n in range(2):
        text(desk, 'c3', f'more {n}')
        desk.save()
    desk.rest()
    text(desk, 'c3', 'end')
    desk.save()


def test_a_step_written_out_after_the_writer_was_lost_is_the_same_step(desk):
    desk.stack.beginMacro('both')
    desk.stack.push(ripple_ranges_command(desk.project, [(500, 6500)], page=desk.page, include_independent_audio=True))
    desk.stack.endMacro()
    beside_the_way(desk)
    desk.session.client.proc.kill()
    desk.session.client.proc.wait(5)
    text(desk, 'c3', 'after the loss')
    desk.save()
    history_compaction.compact(edit_journal.long_steps(journal(desk.project)), [], lambda: True, edit_journal.shorten_steps)
    text(desk, 'c4', 'more')
    desk.save()


def test_folders_made_ahead_that_were_tidied_away_do_not_stop_the_saving(desk):
    desk.save()
    assert request_log.flush()
    ahead = list(desk.session.log.parent.glob('studio-ticket-*'))
    assert len(ahead) >= 3
    for folder in ahead:
        shutil.rmtree(folder, ignore_errors=True)
    for n in range(4):
        text(desk, 'c3', f'more {n}')
        desk.save()
