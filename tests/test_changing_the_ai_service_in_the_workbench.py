"""換過 AI 服務之後，已完成的字幕不再重送，重試送到現在選的服務。

全部走真正的工作台頁面、設定頁的儲存函式和「重試失敗任務」視窗；收件的是測試自己開的兩個本機埠。
"""
import copy
import json
import time

import pytest
from PySide6.QtWidgets import QApplication

from tests.two_ai_ports import CAPTIONS, MODEL, TwoPorts, role
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, load_project, save_project

BOTH_AT_ONCE, LINE_BREAKING_FIRST, CORRECTION_FIRST = 'both at once', 'line breaking first', 'correction first'
REPORT = {'job_id': 'job', 'events': []}


def film(path):
    """Four captions with word times, so that each can be divided without an estimate."""
    evidence, cues = {}, []
    for index, (first, second) in enumerate(CAPTIONS):
        start = index * 5000
        evidence[f'segment:{index}'] = {'start_ms': start, 'end_ms': start + 4000, 'text': first + second, 'words': [
            {'text': first, 'start_ms': start, 'end_ms': start + 1800},
            {'text': second, 'start_ms': start + 2100, 'end_ms': start + 4000}]}
        cues.append(StudioCue(f'c{index}', start, start + 4000, first + second, evidence_refs=[f'segment:{index}']))
    project = SubtitleProject(media=StudioMedia(path=str(path.with_suffix('.mp4')), duration_ms=21000), cues=cues,
                              asr_evidence=evidence)
    project.generation_metadata['language'] = {'code': 'zh'}
    return save_project(project, path)


class Desk:
    """What the user does at the workbench, and what the two services saw of it."""

    def __init__(self, page, ports, path):
        self.page, self.ports, self.path, self.chosen = page, ports, path, None

    def wait(self, done, what):
        until = time.monotonic() + 30
        while not done():
            QApplication.processEvents()
            assert time.monotonic() < until, f'waited too long for {what}'
            time.sleep(.002)

    def settle(self):
        """Every line-breaking worker has ended and the page has its answer."""
        from twobyteasr.studio.studio_analysis_request import _running_workers
        self.wait(lambda: not _running_workers, 'line breaking')
        for _ in range(3):
            QApplication.processEvents()

    def choose(self, *, line_breaking, correction, order=BOTH_AT_ONCE):
        """Save the settings page; ``order`` when the user changes one role after the other."""
        import subtitle_core
        from twobyteasr.app.ui import persist_ai_configuration
        def save(group, polish):
            persist_ai_configuration(subtitle_core, role(self.ports.base(polish)), role(self.ports.base(group)),
                                     unified=False, share_key=False, require_ready=False)
        before = self.chosen or (line_breaking, correction)
        if order == LINE_BREAKING_FIRST:
            save(line_breaking, before[1])
        elif order == CORRECTION_FIRST:
            save(before[0], correction)
        save(line_breaking, correction)
        self.chosen = line_breaking, correction

    def start(self, *answers, retry=False):
        self.ports.answers.extend(answers)
        self.page.run_sentence_refine(whole_project=not retry, retry_failed=retry)

    def break_lines(self, *answers, retry=False):
        """All of it, or what the menu calls "retry only what failed"; returns what was sent."""
        before = len(self.ports.sent())
        self.start(*answers, retry=retry)
        self.settle()
        self.ports.answers.clear()
        return self.ports.sent(before)

    def cancelled_run(self):
        """A run that the user cancels while its first request is with the service."""
        before = len(self.ports.sent())
        self.ports.gate.clear()
        self.start()
        self.wait(lambda: self.ports.sent(before), 'the first request')
        self.page.cancel_sentence_refine()
        self.ports.gate.set()
        self.settle()

    def retry_window(self, monkeypatch, *, report=REPORT, options=None, answers=()):
        """The window "重试失败任务": opened, left alone until it is done, closed. Returns (what was sent, its receipt)."""
        from twobyteasr.app.stage_retry_ui import open_failed_stage_review
        from twobyteasr.studio.studio_find_replace import GlossaryReviewDialog
        seen = []
        def until_done(dialog):
            self.wait(lambda: getattr(dialog, '_glossary_review_worker', None) is None, 'the retry window')
            QApplication.processEvents()
            seen.append(dialog.status_label.toolTip())
        before = len(self.ports.sent())
        self.ports.answers.extend(answers)
        with monkeypatch.context() as patch:
            patch.setattr(GlossaryReviewDialog, 'exec', until_done)
            receipt = open_failed_stage_review(self.page, copy.deepcopy(report), options)
        self.ports.answers.clear()
        assert len(seen) == 1, 'the window did not open'
        return self.ports.sent(before), {**receipt, 'said': seen[0]}

    def save(self):
        done = []
        self.page.save(on_finished=lambda *values: done.append(values))
        self.wait(lambda: done, 'the save')

    def state(self, project=None):
        project = project or self.page.project
        refine = project.studio_state.get('ai_sentence_refine') or {}
        return dict(texts=[cue.text for cue in project.cues], status=refine.get('last_status'),
                    failed=list(refine.get('failed_cue_ids') or ()))


@pytest.fixture(scope='module')
def studio():
    """One page for the whole file; each test opens its own project in it."""
    QApplication.instance() or QApplication([])
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    page = SubtitleStudioPage()
    page.video.load = lambda *_args, **_kwargs: None
    page._generate_waveform = lambda *_args, **_kwargs: None
    yield page
    page.close_page()
    page.deleteLater()
    QApplication.processEvents()


@pytest.fixture
def desk(studio, tmp_path):
    import subtitle_core
    from twobyteasr.providers import llm_config, model_discovery
    from twobyteasr.storage.settings import save_runtime_settings
    settings = copy.deepcopy(subtitle_core.RUNTIME_SETTINGS)
    llm_config._discovered_service_models.clear()
    model_discovery._cache.clear()
    ports = TwoPorts()
    path = film(tmp_path / 'film.2byteproj')
    studio.open_project(path, skip_dirty_guard=True)
    QApplication.processEvents()
    assert studio.project is not None and studio.project_path == path
    desk = Desk(studio, ports, path)
    yield desk
    ports.gate.set()
    desk.settle()
    ports.close()
    save_runtime_settings(settings)
    subtitle_core.RUNTIME_SETTINGS = settings


HALVES = [phrase for pair in CAPTIONS for phrase in pair]


@pytest.mark.parametrize('order', [BOTH_AT_ONCE, LINE_BREAKING_FIRST, CORRECTION_FIRST])
@pytest.mark.parametrize('way', ['menu', 'window'])
def test_what_a_service_finished_is_not_sent_to_it_again_after_a_cancelled_run_on_another(desk, monkeypatch, order, way):
    """A finishes everything; the user tries B, cancels, and comes back to A."""
    desk.choose(line_breaking='A', correction='B', order=order)
    assert {port for port, _ in desk.break_lines()} == {'A'}
    assert desk.state() == {'texts': HALVES, 'status': 'completed', 'failed': []}
    desk.choose(line_breaking='B', correction='A', order=order)
    desk.cancelled_run()
    assert desk.state()['status'] == 'cancelled' and len(desk.state()['failed']) == len(HALVES)
    desk.choose(line_breaking='A', correction='B', order=order)
    sent = desk.break_lines(retry=True) if way == 'menu' else desk.retry_window(monkeypatch)[0]
    assert sent == [], f'{len(sent)} requests with {sum(len(ids) for _, ids in sent)} finished captions'
    assert desk.state() == {'texts': HALVES, 'status': 'completed', 'failed': []}
    desk.save()
    assert desk.state(load_project(desk.path)) == desk.state()


def test_what_no_service_finished_is_still_sent(desk):
    """The other side of it: failed on A, failed on B, back to A."""
    desk.choose(line_breaking='A', correction='B')
    desk.break_lines(*['half'] * 20)
    desk.choose(line_breaking='B', correction='A')
    desk.break_lines(*['half'] * 20, retry=True)
    assert len(desk.state()['failed']) == len(CAPTIONS)
    desk.choose(line_breaking='A', correction='B')
    assert desk.break_lines(retry=True) == [('A', ('c0', 'c1', 'c2', 'c3'))]
    assert desk.state() == {'texts': HALVES, 'status': 'completed', 'failed': []}


@pytest.mark.parametrize('same_session', [True, False], ids=['same session', 'opened again'])
def test_the_retry_window_sends_a_workbench_failure_to_the_service_chosen_now(desk, monkeypatch, same_session):
    """The recognition ran with line breaking on B; since then the user has chosen A."""
    import subtitle_core
    from twobyteasr.providers.asr_provider_snapshot import resolve_provider_snapshot
    from twobyteasr.recognition.service import RunOptions
    desk.choose(line_breaking='B', correction='A')
    recognised = copy.deepcopy(subtitle_core.RUNTIME_SETTINGS)
    events = [{'event': 'asr_provider_snapshot', 'stage': stage,
               **resolve_provider_snapshot(recognised, stage=name).public_identity()}
              for name, stage in (('group', 'grouped'), ('polish', 'polished'))]
    desk.choose(line_breaking='A', correction='A')
    assert {port for port, _ in desk.break_lines(*['half'] * 20)} == {'A'}
    options = RunOptions(settings_snapshot_json=json.dumps(recognised)) if same_session else None
    sent, receipt = desk.retry_window(monkeypatch, report={'job_id': 'job', 'events': events}, options=options)
    assert sorted(sent) == [('A', (f'c{index}',)) for index in range(len(CAPTIONS))], receipt['said']
    assert [unit['status'] for unit in receipt['units']] == ['completed'] * len(CAPTIONS)
    assert desk.state() == {'texts': HALVES, 'status': 'completed', 'failed': []}


@pytest.mark.parametrize('opened_again', [False, True])
def test_a_failure_that_was_finished_since_does_not_keep_the_retry_window_from_starting(desk, monkeypatch, opened_again):
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    desk.choose(line_breaking='A', correction='B')
    desk.break_lines(*['half'] * 20)
    desk.retry_window(monkeypatch, answers=['half'] * 20)
    desk.break_lines()                                          # finished from the menu meanwhile
    assert desk.state() == {'texts': HALVES, 'status': 'completed', 'failed': []}
    first, typed = desk.page.project.cues[0].id, '这句是我亲手改的'
    desk.page.undo_stack.push(SetCueFieldsCommand(desk.page.project, first, {'text': typed}, '编辑字幕', desk.page._changed))
    desk.break_lines(*['half'] * 20)
    assert desk.state()['failed'] == [first]
    if opened_again:
        desk.save()
        desk.page.open_project(desk.path, skip_dirty_guard=True)
        QApplication.processEvents()
    sent, receipt = desk.retry_window(monkeypatch)
    assert sent == [('A', (first,))], receipt['said']
    assert [unit['status'] for unit in receipt['units']] == ['completed']
    assert desk.state() == {'texts': [typed, *HALVES[1:]], 'status': 'completed', 'failed': []}


@pytest.mark.parametrize('line_breaking, other', ['AB', 'BA'])
def test_an_answer_counts_when_only_the_correction_service_changed_meanwhile(desk, line_breaking, other):
    desk.choose(line_breaking=line_breaking, correction=other)
    desk.ports.gate.clear()
    desk.start()
    desk.wait(desk.ports.sent, 'the first request')
    desk.choose(line_breaking=line_breaking, correction=line_breaking)
    desk.ports.gate.set()
    desk.settle()
    assert desk.state() == {'texts': HALVES, 'status': 'completed', 'failed': []}
    assert desk.break_lines() == [], 'the captions were sent, and paid for, a second time'


def test_an_answer_of_the_service_that_was_replaced_does_not_count(desk):
    """The other side of it: the line-breaking service itself changed."""
    desk.choose(line_breaking='A', correction='B')
    desk.ports.gate.clear()
    desk.start()
    desk.wait(desk.ports.sent, 'the first request')
    desk.choose(line_breaking='B', correction='B')
    desk.ports.gate.set()
    desk.settle()
    assert desk.state()['texts'] == [first + second for first, second in CAPTIONS]
    assert desk.state()['status'] != 'completed'


def test_captions_finished_before_an_update_of_the_app_are_not_sent_again(desk):
    """A finished caption used to be noted together with the correction service. Such a note still counts."""
    from twobyteasr.subtitle_rules.sentence_refine_ranges import input_version
    desk.choose(line_breaking='A', correction='B')
    desk.break_lines()
    page = desk.page
    earlier = getattr(page, '_refine_configuration_of_all_models', page._refine_configuration)()
    versions = page.project.studio_state['ai_sentence_refine']['processed_versions']
    versions.update({cue.id: input_version([cue], page.project, earlier) for cue in page.project.cues})
    assert desk.break_lines() == []
