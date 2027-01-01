"""Worker fault scope and borrowed document lifetime, with normal GC enabled."""

from dataclasses import asdict
import faulthandler
import gc
import io
import json
import sys

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QObject, QPoint
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import (
    ProjectValidationError, StudioCue, StudioMedia, SubtitleProject, borrowed_record, detached_snapshot_payload,
)


def test_each_worker_records_only_the_faulting_thread(tmp_path, monkeypatch):
    from twobyteasr.diagnostics import worker_faults
    from twobyteasr.recognition import queue_process, service

    calls = []
    monkeypatch.setattr(faulthandler, 'is_enabled', lambda: False)
    monkeypatch.setattr(faulthandler, 'enable', lambda *, file, all_threads: calls.append((file, all_threads)))
    monkeypatch.setattr(faulthandler, 'disable', lambda: None)
    monkeypatch.setattr(worker_faults, '_fault_stream', None)
    worker_faults.enable_worker_faults(tmp_path / 'worker.txt')
    try:
        app = QApplication.instance() or QApplication([])
        options = service.RunOptions(job_id='fault-thread-scope')
        request = dict(options=asdict(options), paths=[], cancel_path=str(tmp_path / 'cancel'))
        monkeypatch.setattr(sys, 'stdin', io.StringIO(json.dumps(request) + '\n'))
        monkeypatch.setattr(sys, 'stdout', io.StringIO())
        monkeypatch.setattr(sys, 'stderr', io.StringIO())
        monkeypatch.setattr(service, 'run_media_queue', lambda *a, **kw: options)
        assert queue_process.main() == 0
        assert [all_threads for file, all_threads in calls] == [False, False]
        assert not calls[0][0].closed and calls[1][0].closed
    finally:
        worker_faults._fault_stream.close()


def test_borrow_pins_record_membership_while_a_field_reenters():
    rows = []

    class ReentrantCue(StudioCue):
        def __getattribute__(self, key):
            if key == 'text':
                rows.clear()
                gc.collect()
            return super().__getattribute__(key)

    rows.extend([ReentrantCue('a', 0, 900, '一'), StudioCue('b', 900, 1900, '二')])
    assert [row['text'] for row in borrowed_record(rows)] == ['一', '二']
    assert not rows


def test_borrow_obeys_qt_boundary_even_after_cpp_owner_died():
    app = QApplication.instance() or QApplication([])
    owner = QObject()
    cue = StudioCue('a', 0, 900, '字幕')
    cue._decoder = owner
    cue.transient = QObject(owner)
    owner.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
    assert '_decoder' not in borrowed_record(cue)
    cue.evidence_refs.append(cue.transient)
    with pytest.raises(ProjectValidationError, match='live Qt object'):
        borrowed_record(cue)
    assert borrowed_record(QPoint(7, 8)) == [7, 8]


def test_serialized_rust_input_and_worker_snapshot_survive_owner_collection():
    from twobyteasr.projects.unified_document import _initial_bytes

    app = QApplication.instance() or QApplication([])
    project = SubtitleProject(StudioMedia('video.mp4', duration_ms=8000),
                              cues=[StudioCue(str(i), i * 100, i * 100 + 95, f'中文😀{i}') for i in range(80)])
    project.validate()
    owner = QObject()
    project.cues[-1]._decoder = owner
    project.studio_state['fixture'] = {'text': ['ok']}
    wire = _initial_bytes(project)
    payload = detached_snapshot_payload(project)
    project.studio_state['fixture']['text'][0] = 'changed'
    project.cues[-1].text = 'changed'
    owner.deleteLater()
    del project, owner
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
    gc.collect()
    for data in (payload, json.loads(wire)):
        assert data['studio_state']['fixture']['text'] == ['ok']
        assert data['cues'][-1]['text'] == '中文😀79'
        assert '_decoder' not in data['cues'][-1]
