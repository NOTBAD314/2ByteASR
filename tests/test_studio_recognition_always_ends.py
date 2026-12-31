"""2026-12-31 (user): a recognition failed at its last step, the Studio kept saying 「识别中」 for 13 minutes,
「查看详细进度」 did nothing, and 「取消识别」 said 「正在安全取消」 for five more."""
import json
from types import SimpleNamespace

import pytest

from tests.test_completion_recovery import completion_shell  # noqa: F401
from twobyteasr.app.ui import MainWindow
from twobyteasr.recognition.service import MediaResult, QueueResult

REASON = '不能覆盖旧版工程，请另存 2.0 副本。'


def report(tmp_path, status):
    path = tmp_path/'report.json'
    path.write_text(json.dumps({'status': status, 'result': {'cue_count': 995}}), 'utf8')
    return str(path)


@pytest.mark.parametrize('status', ['partial_recovery', 'success', 'failed'])
def test_a_failed_file_ends_the_wait_whatever_its_report_says(completion_shell, monkeypatch, tmp_path, status):  # noqa: F811
    told, cards = [], []
    shell = completion_shell
    shell.studio_page = SimpleNamespace(fail_recognition_runtime=told.append)
    monkeypatch.setattr(shell, '_show_task_notification', lambda *a: cards.append(a))
    shell._studio_recognition_context = {'media_path': 'film.mp4', 'project_path': str(tmp_path/'film.2byteproj')}
    shell._handle_result(QueueResult((MediaResult('timeline.wav', 'failed', error=REASON,
                                                  report_json_path=report(tmp_path, status)),), 87.0))
    assert told == [REASON]
    (title, *_), = cards
    assert '失败' in title
    assert shell._recognition_terminal == 'failed'
    shell.studio_page = None


class Page(SimpleNamespace):
    def __init__(self, running=True):
        super().__init__(_recognition_running=running, said=[])
        self.set_recognition_cancelling = lambda: self.said.append('cancelling')
        self.fail_recognition_runtime = lambda text: self.said.append(text)
        self.show_subtitle_tasks = lambda: self.said.append('tasks')


def host(page, **state):
    found = SimpleNamespace(**dict(dict(_run_in_progress=False, _studio_recognition_context={'snapshot': {}}, token=None,
                                        studio_page=page, built_page=lambda _name: page,
                                        _active_recognition_job=lambda: '', _open_active_recognition=lambda job: bool(job)),
                                   **state))
    found._stop_waiting_for_recognition = lambda: MainWindow._stop_waiting_for_recognition(found)
    return found


def test_cancel_after_the_run_has_ended_stops_the_wait_at_once():
    page = Page()
    main = host(page)
    MainWindow._cancel_run(main)
    assert page.said[0] == 'cancelling' and '已经结束' in page.said[1]
    assert main._studio_recognition_context is None         # a late result does not open by itself


@pytest.mark.parametrize('state', [dict(_run_in_progress=True), dict(page=Page(running=False))])
def test_cancel_leaves_a_starting_run_and_a_finished_one_alone(state):
    page = state.pop('page', None) or Page()
    main = host(page, **state)
    MainWindow._cancel_run(main)
    assert page.said == [] and main._studio_recognition_context is not None


def test_details_open_the_task_window_when_no_progress_page_exists():
    page = Page()
    MainWindow._show_studio_recognition_detail(host(page))
    assert page.said == ['tasks']
    page.said.clear()
    MainWindow._show_studio_recognition_detail(host(page, _active_recognition_job=lambda: 'job'))
    assert page.said == []
