"""An explicit save keeps the manually corrected failed line with its own service."""
from pathlib import Path

from tests.test_changing_the_ai_service_in_the_workbench import HALVES, desk, studio
from twobyteasr.projects.studio_project import load_project
from twobyteasr.timeline.studio_commands import SetCueFieldsCommand


def test_retry_requires_a_clean_head_and_resumes_only_the_outstanding_sentence(desk, monkeypatch):
    desk.choose(line_breaking='A', correction='B')
    desk.break_lines(*['half'] * 20)
    desk.retry_window(monkeypatch, answers=['half'] * 20)
    desk.break_lines()
    assert desk.state() == {'texts': HALVES, 'status': 'completed', 'failed': []}
    project = desk.page.project
    first = project.cues[0].id
    typed = '这句是我亲手改的'
    stack = desk.page.undo_stack
    stack.push(SetCueFieldsCommand(project, first, {'text': typed}, '编辑字幕', desk.page._changed))
    desk.break_lines(*['half'] * 20)
    assert desk.state()['failed'] == [first]
    assert not stack.isClean()
    stamp, version = Path(desk.path).read_bytes(), stack.index()
    sent, result = desk.retry_window(monkeypatch)
    assert not sent and not result['units'] and not result['saved'] and '保存' in result['said']
    assert stack.index() == version and not stack.isClean()
    assert stamp == Path(desk.path).read_bytes()
    desk.save()
    assert stack.isClean() and load_project(desk.path).cues[0].text == typed
    sent, result = desk.retry_window(monkeypatch)
    assert sent == [('A', (first,))], result['said']
    assert [x['status'] for x in result['units']] == ['completed']
    assert desk.state() == {'texts': [typed, *HALVES[1:]], 'status': 'completed', 'failed': []}
    assert desk.state(load_project(desk.path)) == desk.state()
