"""The process that writes the saves is not taken for a quality check of a whole long project."""
import os
import time

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.projects.studio_revisions import StudioRevisionStore
from twobyteasr.studio import studio_qc_worker
from twobyteasr.studio.studio_qc_worker import StudioQCWorker
from twobyteasr.subtitle_rules.qc_process import evaluate, resident_packet
from twobyteasr.subtitle_rules.studio_qc import SubtitleQCEngine
from twobyteasr.system import resident_worker


class SharedWorker:
    """Answers here; ``asked`` says how often a check took the shared process."""

    def __init__(self):
        self.asked = 0

    def call(self, job, packet, **_):
        self.asked += 1
        return resident_packet(packet)


@pytest.fixture(scope='module', autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


@pytest.fixture
def shared(monkeypatch):
    worker = SharedWorker()
    monkeypatch.setattr(resident_worker, 'shared_worker', lambda: worker)
    return worker


@pytest.fixture
def checker():
    worker = StudioQCWorker()
    worker.answers, worker.errors = [], []
    worker.ready.connect(lambda *answer: worker.answers.append(answer))
    worker.failed.connect(lambda *error: worker.errors.append(error))
    yield worker
    worker.close()


def snapshot(count):
    project = SubtitleProject(media=StudioMedia(path='', duration_ms=count * 1000 + 1000))
    project.cues = [StudioCue(f'c{n}', n * 1000, n * 1000 + 150 + n % 9 * 100, '重复重复重复' if n % 5 else f'第 {n} 句') for n in range(count)]
    project.validate()
    return StudioRevisionStore(project).qc_snapshot()


def wait(done, seconds=60):
    end = time.monotonic() + seconds
    while not done() and time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(.005)
    return done()


def issues(result):
    return {key: [issue.to_dict() for issue in found] for key, found in result.issues_by_cue.items()}


def test_a_long_project_is_checked_beside_the_shared_process(shared, checker, monkeypatch):
    monkeypatch.setattr(studio_qc_worker, 'OWN_PROCESS_FROM', 40, raising=False)
    long, config = snapshot(60), SubtitleQCEngine().config
    checker.submit(long, config, (), 'long')
    assert wait(lambda: checker.answers or checker.errors) and not checker.errors
    token, result, timings, _ = checker.answers[0]
    assert token == 'long' and shared.asked == 0 and timings['pid'] not in (None, os.getpid())
    assert issues(result) == issues(evaluate(long, config, ())['result']) != {}
    # Its copy of the project goes with it; the next check starts another one.
    assert not checker.snapshot()['alive']
    checker.submit(long, config, (), 'again')
    assert wait(lambda: len(checker.answers) > 1 or checker.errors) and not checker.errors
    assert issues(checker.answers[1][1]) == issues(result) and checker.answers[1][2]['pid'] != timings['pid']


def test_an_ordinary_project_still_uses_the_shared_process(shared, checker):
    assert studio_qc_worker.OWN_PROCESS_FROM > 2000
    checker.submit(snapshot(60), SubtitleQCEngine().config, (), 'short')
    assert wait(lambda: checker.answers or checker.errors) and not checker.errors
    assert shared.asked == 1 and checker.snapshot()['pid'] is None


def test_leaving_the_project_ends_its_check(shared, checker, monkeypatch):
    monkeypatch.setattr(studio_qc_worker, 'OWN_PROCESS_FROM', 40, raising=False)
    checker.submit(snapshot(12_000), SubtitleQCEngine().config, (), 'left')
    assert wait(lambda: checker.snapshot()['alive'])
    process = checker._process
    checker.close()
    assert process.wait(5) is not None
    wait(lambda: False, .2)
    assert not checker.answers and not checker.errors and shared.asked == 0


def test_the_list_says_the_same_about_the_problems_without_counting_every_kind(tmp_path, monkeypatch):
    """Its result comes back while someone may be editing: the summary asks one kind of problem only."""
    from tests.test_cue_summary_single_risk_pass import _page
    from twobyteasr.subtitle_rules import current_issues
    page = _page(tmp_path, monkeypatch, 60)
    kinds = 'segmentation_fallback', 'segmentation_semantic', 'suspected_word'
    dispositions = 'unmapped', 'actionable', 'verified', 'unmapped', 'actionable'
    rows = tuple(current_issues.CurrentIssue(f'i{n}', 'v', f'c{n}', 'S01', 'original', 'zh', kinds[n % 3], 'suggested', '', '', '', 0, 1,
                                             disposition=dispositions[n % 5]) for n in range(50))
    view = current_issues.CurrentIssueView({}, {}, rows, {})
    page.project._current_issue_view = (None, None, view)
    wanted = view.statistics()['segmentation_fallback']['unmapped']
    asked = []
    monkeypatch.setattr(current_issues.CurrentIssueView, 'statistics', lambda self: asked.append(self))
    page._refresh_cue_list_summary()
    assert wanted > 3 and page._current_issue_summary.endswith(f'，另有 {wanted} 个历史断句范围待定位') and not asked
    page.project._current_issue_view = (None, None, current_issues.CurrentIssueView({}, {}, rows[1:2], {}))
    page._refresh_cue_list_summary()
    assert '历史断句' not in page._current_issue_summary and page._current_issue_summary.startswith('1 条字幕')
    page.close_page()
    page.deleteLater()
