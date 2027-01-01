"""W5: a model response never stands in for an actual edit, approval or durable undo."""
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace

from PySide6.QtGui import QUndoStack
import pytest

from twobyteasr.app import bunny_mcp, bunny_native, completion_ai_repair as repair
from twobyteasr.glossary.studio_glossary_service import preview_glossary_correction
from twobyteasr.glossary.terminology import snapshot_from_pairs
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, load_project, save_project
from twobyteasr.studio.studio_find_replace import PreviewBinding, apply_occurrences


def test_chat_keeps_edit_ids_but_not_the_local_paths_used_to_verify_them(monkeypatch):
    answer = dict(project_path='private-workspace', project_id='p', revision=3,
                  result=[dict(preferences_path='private-settings', edits=[dict(id='edit1', state='on')])])
    original = deepcopy(answer)
    sent = []

    def execute(*args):
        sent.append(True)
        return answer

    monkeypatch.setattr(bunny_mcp, 'execute', execute)
    worker = SimpleNamespace(session=SimpleNamespace(), isInterruptionRequested=lambda: False)
    args = dict(name='list_edits', arguments={})
    reply = json.loads(bunny_native.worker_call(worker, 'local_mcp', args))
    assert reply == dict(project_id='p', revision=3, result=[dict(edits=[dict(id='edit1', state='on')])])
    assert answer == original
    worker.isInterruptionRequested = lambda: True
    with pytest.raises(RuntimeError):
        bunny_native.worker_call(worker, 'local_mcp', args)
    assert len(sent) == 1


def test_normalized_whole_term_can_be_adopted_once_at_each_position_and_undone(tmp_path):
    # W5 72-line review: local_confirmed and local_review converged only after
    # a character diff expanded to the whole spelling. Both blocked each other.
    lines = ['通知星湖港，还有201秒。', '星弧港收到202条消息。', '星湖港到星湖港共203米。']
    p = SubtitleProject(media=StudioMedia(path='demo.mp4', duration_ms=9500),
                        cues=[StudioCue(str(i), i*3000, i*3000+2000, line, original_text=line)
                              for i, line in enumerate(lines)])
    p.generation_metadata['language'] = dict(code='zh')
    p.validate()
    snapshot = snapshot_from_pairs([('星湖港', '星弧港')])
    result = preview_glossary_correction(p, [c.id for c in p.cues], snapshot, {}, use_ai=False, write_diagnostic=False)
    assert [c.text for c in p.cues] == lines
    assert [(x.cue_id, x.span) for x in result.hits] == [('0', (2, 5)), ('2', (0, 3)), ('2', (4, 7))]
    assert result.receipt['proposed_cues'] == 2 and result.receipt['proposed_changes'] == 3
    assert [len(r['final_diff']) for r in result.receipt['segments']] == [1, 0, 2]
    stack = QUndoStack()
    page = SimpleNamespace(session=SimpleNamespace(project=p, undo_stack=stack), _changed=lambda: None)
    counts = apply_occurrences(page, list(result.hits), title='采用', binding=PreviewBinding.capture(p),
                               glossary_ids=['explicit-pairs'], review_receipt=result.receipt)
    assert sorted(counts) == [2, 3] and stack.count() == 1
    again = load_project(save_project(p, tmp_path/'edit.2byteproj'))
    assert [c.text for c in again.cues] == [s.replace('星湖港', '星弧港') for s in lines]
    stack.undo()
    assert [c.text for c in p.cues] == lines


@pytest.fixture
def done(tmp_path, monkeypatch):
    monkeypatch.setattr(repair, 'backup_root', lambda: tmp_path/'backups')
    p = SubtitleProject(media=StudioMedia(path='demo.wav', duration_ms=5000),
                        cues=[StudioCue('short', 1000, 1200, '好')])
    path = save_project(p, tmp_path/'apply.2byteproj')
    original = path.read_bytes()
    plan = repair.plan_repair(load_project(path), {}, path, settings={'models': {}})
    result = repair.run_repair(plan, {'short'})
    assert path.read_bytes() == original
    record = repair.commit_repair(plan, result)
    assert record['changes']
    return path, original, record


def test_immediate_undo_does_not_depend_on_rereading_the_receipt(done):
    path, original, record = done
    assert record == repair.read_record(path)
    assert '_path' not in json.loads(Path(record['_path']).read_bytes())
    key = record['changes'][0]['change_id']
    assert repair.set_change_undone(record, key, True)
    assert load_project(path).cues[0].end_ms == 1200
    assert repair.set_change_undone(record, key, False)
    assert load_project(path).cues[0].end_ms > 1200
    repair.restore_before_repair(record)
    assert path.read_bytes() == original


@pytest.mark.parametrize('target', ['record', 'project'])
def test_failed_full_restore_keeps_project_and_receipt_in_step(done, monkeypatch, target):
    path, _, record = done
    receipt = Path(record['_path'])
    files = path.read_bytes(), receipt.read_bytes()
    before = deepcopy(record)
    write = repair._write_atomic

    def fail(name, data):
        if Path(name) == (receipt if target == 'record' else path):
            raise OSError('busy')
        return write(name, data)

    monkeypatch.setattr(repair, '_write_atomic', fail)
    with pytest.raises(OSError, match='busy'):
        repair.restore_before_repair(record)
    assert (path.read_bytes(), receipt.read_bytes()) == files
    assert record == before


def test_local_error_text_cannot_forward_a_path_or_credential(monkeypatch):
    from twobyteasr.app import bunny_permissions, bunny_tools
    path = str(Path('private-fixture')/'private-file')
    value = 'secret' + '-placeholder'

    def failed(*_):
        raise ValueError('access_token=' + value + ' file=' + '/home/' + path)

    monkeypatch.setattr(bunny_native, 'worker_call', failed)
    monkeypatch.setattr(bunny_permissions, 'load', lambda: dict(bunny_permissions.DEFAULTS))
    error, = bunny_tools.run_background([('local_mcp', dict(name='list_edits'))])
    assert '未确认成功' in error and 'private-file' not in error and value not in error
