"""Measuring the layout of every caption takes minutes in a long project: whoever saves or opens meanwhile goes first."""
import os
import threading
import time
import weakref

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtWidgets import QApplication, QWidget

from tests.test_managed_recognition_project_20261207 import recognised
from twobyteasr.caption_style import bulk_transform_preparation as bulk
from twobyteasr.projects.studio_revisions import StudioRevisionStore
from twobyteasr.projects.studio_runtime_state import state_for
from twobyteasr.system import resident_worker
from twobyteasr.system.resident_worker import ResidentWorker

COUNT = 260


class Worker:
    """Answers like the worker process, 5 ms a caption by its own clock."""

    def __init__(self):
        self.asked, self.last_ms, self.before = [], 0., lambda: None

    def call(self, job, payload, **_how):
        self.before()
        self.asked.append(tuple(payload[1]))
        self.last_ms = 5. * len(payload[1])
        return getattr(bulk, job.rsplit(':', 1)[1])(payload)


@pytest.fixture(scope='module', autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


@pytest.fixture(scope='module')
def revision(app):
    project = recognised(3, COUNT)
    for index, cue in enumerate(project.cues):
        if index % 9 == 0:
            cue.transform = {'position_x': 300 + index, 'position_y': 700}
        if index % 13 == 0:
            cue.transform = {'layers': {'translation': {'position_x': 40. + index, 'scale_x': 80.}}}
        if index % 17 == 0:
            project.generation_metadata['translations'].pop(cue.id, None)
    state_for(project)
    return StudioRevisionStore(project).authoring_render()


@pytest.fixture
def worker(monkeypatch):
    worker = Worker()
    monkeypatch.setattr(resident_worker, 'shared_worker', lambda: worker)
    return worker


@pytest.fixture(scope='module')
def panel(app):
    yield QWidget()


def ids_of(revision):
    return tuple(cue.id for cue in revision.cues)


def wait(until, seconds=60):
    end = time.monotonic() + seconds
    while not until() and time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(.002)
    return until()


def test_the_worker_is_never_taken_for_all_captions_at_once(revision, worker, panel):
    answers = []
    bulk.queue_geometry_measurement(panel, revision, ids_of(revision), answers.append)
    assert wait(lambda: answers)
    assert max(map(len, worker.asked)) * .005 < 1
    assert [key for part in worker.asked for key in part] == list(ids_of(revision))
    assert answers == [bulk.prepare_geometry_job((bulk._geometry_revision(revision), ids_of(revision)))]
    assert len(answers[0]) == COUNT


@pytest.mark.parametrize('language', ('original', 'translation', 'linked'))
def test_a_summary_in_parts_is_the_summary_of_the_whole(revision, worker, panel, language):
    answers = []
    bulk.queue_geometry_summary(panel, revision, ids_of(revision), language, answers.append)
    assert wait(lambda: answers)
    assert max(map(len, worker.asked)) * .005 < 1
    assert answers == [bulk.prepare_summary_job((bulk._geometry_revision(revision), ids_of(revision), language))]


def test_a_cancelled_measurement_ends_with_the_part_it_is_in(revision, worker, panel):
    answers = []
    cancel = []
    worker.before = lambda: cancel[0]() if len(worker.asked) == 2 else wait_for(cancel)
    cancel.append(bulk.queue_geometry_measurement(panel, revision, ids_of(revision), answers.append))
    assert wait(lambda: not any(t.name == 'caption-transform-geometry' for t in threading.enumerate()))
    wait(lambda: False, .1)
    assert len(worker.asked) == 3 and not answers


def wait_for(filled, seconds=5):
    end = time.monotonic() + seconds
    while not filled and time.monotonic() < end:
        time.sleep(.001)


def test_whoever_waits_already_goes_before_the_next_part(monkeypatch):
    worker, order = ResidentWorker('fixture'), []
    monkeypatch.setattr(worker, '_ensure_process', lambda: order.append(threading.current_thread().name))
    worker._lock.acquire()
    save = threading.Thread(target=worker.call, args=('save', {}), name='save')
    save.start()
    end = time.monotonic() + 5
    while not worker._waiting and time.monotonic() < end:
        time.sleep(.001)
    part = threading.Thread(target=lambda: worker.call('part', {}, lets_others_first=True), name='part')
    part.start()
    time.sleep(.05)
    worker._lock.release()
    save.join(5)
    part.join(5)
    assert order == ['save', 'part'] and not worker._waiting


def test_without_the_worker_the_window_gets_python_back_in_between(revision, panel, monkeypatch):
    monkeypatch.setattr(resident_worker, 'shared_worker', lambda: None)
    clock, taken, slept = [0.], [], []
    monkeypatch.setattr(bulk, 'perf_counter', lambda: clock[0])
    monkeypatch.setattr(bulk, 'sleep', slept.append)
    job = bulk.prepare_geometry_job

    def slow(payload):
        taken.append(len(payload[1]))
        clock[0] += .005 * len(payload[1])
        return job(payload)
    monkeypatch.setattr(bulk, 'prepare_geometry_job', slow)
    answers = []
    bulk.queue_geometry_measurement(panel, revision, ids_of(revision), answers.append)
    assert wait(lambda: answers)
    assert max(taken) <= 16 and max(taken[1:]) <= 5 and len(slept) == len(taken)
    assert answers == [job((bulk._geometry_revision(revision), ids_of(revision)))]


def test_a_panel_may_go_while_it_is_measured(revision, worker):
    """Neither the timer nor the thread is the last to hold it."""
    entered, go_on = threading.Event(), threading.Event()
    worker.before = lambda: (entered.set(), go_on.wait(5))
    panel, answers = QWidget(), []
    gone = weakref.ref(panel)
    bulk.queue_geometry_measurement(panel, revision, ids_of(revision), answers.append)
    assert entered.wait(5)
    del panel
    assert gone() is None
    go_on.set()
    assert wait(lambda: not any(t.name == 'caption-transform-geometry' for t in threading.enumerate()))
    wait(lambda: False, .1)
    assert len(worker.asked) == 1 and not answers
