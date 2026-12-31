"""Real worker tickets and the original export controls, isolated and offscreen."""
from __future__ import annotations

import os
import threading
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from scripts.verify_document_matched import fixture
from tests.test_studio_manual_save import _Page
from twobyteasr.exports import studio_export_ui
from twobyteasr.projects.save_ownership import bind_studio_reader, own_loaded_project
from twobyteasr.projects.studio_project import SubtitleProject
from twobyteasr.projects.unified_document import FrozenTicket, bind, release


def wait_for(predicate):
    end = time.monotonic() + 8
    while not predicate() and time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(.004)
    assert predicate()


@pytest.fixture
def workspace(tmp_path, monkeypatch, request):
    if not os.getenv('TWOBYTE_UNIFIED_HOME') or not os.getenv('TWOBYTE_DOCUMENT_EXE'):
        pytest.skip('requires unified_sandbox.py and the release worker')
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', '1')
    settings = QSettings(str(tmp_path / 'export.ini'), QSettings.IniFormat)
    monkeypatch.setattr(studio_export_ui, 'QSettings', lambda *args: settings)
    monkeypatch.setattr(studio_export_ui, 'encoder_choices_from_snapshot', lambda *args: ['libx264'])
    monkeypatch.setattr(studio_export_ui, 'load_encoder_capabilities', lambda *_: {})
    raw = fixture(str(tmp_path / 'movie.mp4'), 50, 3)
    raw['asr_evidence'] = {'words:c0': {'text': 'Line 0'}}
    raw['cues'][0]['evidence_refs'] = ['words:c0']
    raw['cues'][0]['appearance_override'] = {'original': {'font_size': 58}}
    if getattr(request, 'param', None) == 'empty':
        raw['cues'][0].update(text='', original_text='retained')
    project = SubtitleProject.from_dict(raw)
    page = _Page(project, tmp_path / 'input.2byteproj')
    own_loaded_project(project)
    bind_studio_reader(project)
    bind(project)
    try:
        ui = studio_export_ui.StudioExportWorkspace(project, '', parent=page)
        yield ui
    finally:
        for widget in page.findChildren(studio_export_ui.StudioExportWorkspace):
            widget.release_preview()
        release(project)
        page.deleteLater()
        app.processEvents()


def test_original_controls_open_before_ticket_and_supersede_old_settings(workspace, monkeypatch, tmp_path):
    started, resume = threading.Event(), threading.Event()
    gui = threading.get_ident()
    read = FrozenTicket.read
    calls = []

    def delayed(ticket):
        assert threading.get_ident() != gui
        calls.append(ticket.head)
        started.set()
        assert resume.wait(5)
        return read(ticket)

    monkeypatch.setattr(FrozenTicket, 'read', delayed)
    w = workspace
    try:
        wait_for(started.is_set)
        assert w._preflight.pending
        assert w.filename.isEnabled() and w.burn_captions.isEnabled()
        assert w.page.subtitles is None
        assert not any(b.isEnabled() for b in (w.queue_button, w.background_button,w.export_button))
        w.output_kind.setCurrentIndex(w.output_kind.findData('subtitles'))
        assert not w.subtitle_export_button.isEnabled()
        w.output_kind.setCurrentIndex(w.output_kind.findData('video'))
        w.filename.setText('output')
        w._start()
        assert not w._running and not w._enqueue()
        with pytest.raises(RuntimeError):
            w._request(tmp_path / 'pending.mp4')
        w.burn_captions.setChecked(False)
    finally:
        resume.set()
    wait_for(lambda: not w._preflight.pending)
    assert w._preflight.ready, w._preflight.error
    assert w.export_button.isEnabled() and not w._preflight.checked.source.cues
    assert len(calls) == 2
    w.burn_captions.setChecked(True)
    assert not w.export_button.isEnabled()
    wait_for(lambda: not w._preflight.pending)
    assert w._preflight.ready, w._preflight.error
    request = w._request(tmp_path / 'ready.mp4')
    assert request.project.cues[0].appearance_override['original']['font_size'] == 58
    assert request.project.asr_evidence['words:c0']['text'] == 'Line 0'
    assert request.project.audio_tracks[0].clips[0].linked_video_clip_id == 'v0'
    assert len(request.project.cues) == 50
    w.filename.setText('new')
    assert w._preflight.ready and len(calls) == 3
    job = request.build()
    assert request.project is not w._preflight.checked.source
    assert 'Line 0' in Path(job.ass_path).read_text(encoding='utf8')


def test_failed_ticket_is_not_a_successful_empty_preflight(workspace, monkeypatch):
    def broken(ticket):
        raise RuntimeError('bad ticket')
    workspace._preflight.stop()             # the check that began with the window may have read its ticket already
    monkeypatch.setattr(FrozenTicket, 'read', broken)
    workspace._target_changed()
    wait_for(lambda: not workspace._preflight.pending)
    assert str(workspace._preflight.error) == 'bad ticket'
    assert not workspace.export_button.isEnabled() and not workspace._enqueue()
    assert workspace.subtitle_issues_button.isEnabled()


@pytest.mark.parametrize('workspace', ['empty'], indirect=True)
def test_blocking_issue_stays_actionable(workspace):
    wait_for(lambda: not workspace._preflight.pending)
    assert workspace._preflight.error is None
    assert any(i.code == 'empty_source' for i in workspace._preflight_issues)
    assert workspace.subtitle_issues_button.isEnabled()
    assert not workspace._preflight.ready and not workspace._enqueue()


def test_old_ticket_rejected_on_release_and_session_change(workspace):
    wait_for(lambda: not workspace._preflight.pending)
    assert workspace._preflight.ready, workspace._preflight.error
    release(workspace.project)
    workspace._start()
    assert not workspace._running and not workspace.export_button.isEnabled()
    workspace.release_preview()
    assert not workspace._preflight.pending and not workspace._preflight.timer.isActive()


def test_alias_recheck_distinguishes_reads_from_mutations_without_gui(monkeypatch):
    from types import SimpleNamespace as NS
    from twobyteasr.exports.unified_preflight import Checked, Preflight
    from twobyteasr.projects.unified_background import capture_background
    if not os.getenv('TWOBYTE_UNIFIED_HOME') or not os.getenv('TWOBYTE_DOCUMENT_EXE'):
        pytest.skip('requires unified_sandbox.py and the release worker')
    monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', '1')
    raw = fixture('movie.mp4', 50, 3)
    raw['studio_state']['view_test'] = {'selected': 1}
    project = SubtitleProject.from_dict(raw)
    own_loaded_project(project)
    bind_studio_reader(project)
    page = NS(project=project)
    traces = []
    w = NS(project=project, parentWidget=lambda: page,
           _export_trace=lambda event, **kw: traces.append(kw),
           _plan_preview=NS(stop=lambda: None))
    gate = NS(parent=lambda: w, key=NS(revision=(0, 0, 0, 0, 1)), rechecks=0,
              _status=lambda *_: None, _buttons=lambda: None, timer=NS(start=lambda _: None))
    bind(project)
    try:
        revision = capture_background(page, project, 1)
        result = Checked(revision, None, None, (), False, 0)
        alias = project.studio_state['view_test']
        assert not revision.current(project) and revision.stamp.current(project)
        checked = Preflight._verify(gate, result)
        if checked is None:  # First access can also install the entire state directory.
            checked = Checked(gate._recaptured, None, None, (), False, 0)
        assert checked.revision.current(project)
        alias['selected'] = 2
        assert Preflight._verify(gate, checked) is None
        assert gate.pending and 'studio_state' in traces[-1]['changed_fields']
        assert gate._recaptured.current(project)
        release(project)
        with pytest.raises(RuntimeError, match='工程版本已切换'):
            Preflight._verify(gate, checked)
    finally:
        release(project)


def test_a_new_capture_of_the_same_content_does_not_drop_the_press(workspace, monkeypatch):
    """Captures after an edit hold new ``CaptionField`` objects, which compare by identity: 导出字幕 then did nothing."""
    from dataclasses import replace
    from twobyteasr.exports import unified_preflight
    from twobyteasr.projects.studio_revisions import CaptionField, thaw_json
    from twobyteasr.projects.unified_background import BackgroundRevision
    check = workspace._preflight
    wait_for(lambda: not check.pending)
    capture = unified_preflight.capture_background

    class Root:
        def __init__(self, value):
            self.value = value

        def field(self, name, **_):
            return self.value

    def lazy(revision, **more):
        held = dict(thaw_json(revision.snapshot.generation_metadata), **more)
        return replace(revision, snapshot=replace(revision.snapshot, generation_metadata=CaptionField(Root(held), 'generation_metadata')))

    monkeypatch.setattr(BackgroundRevision, 'current', lambda *a: False)
    held = replace(check.checked, revision=lazy(check.checked.revision))
    monkeypatch.setattr(unified_preflight, 'capture_background', lambda *a: lazy(capture(*a)))
    assert check._verify(held) is not None and check.rechecks == 0
    monkeypatch.setattr(unified_preflight, 'capture_background', lambda *a: lazy(capture(*a), speaker_names={'s1': 'New'}))
    assert check._verify(held) is None and check.rechecks == 1


def test_a_recovery_point_between_the_check_and_the_press_does_not_drop_the_press(workspace):
    """播一下預覽再按「開始導出」: the recovery point had stored the new playhead, and the press did nothing."""
    from twobyteasr.projects.save_ownership import capture_view_fields
    check, settings = workspace._preflight, workspace._render_settings(commit=False)
    wait_for(lambda: not check.pending)
    for at in (400, 800, 1200, 1600):       # the third one used to end in 预检失败
        capture_view_fields(workspace.project, dict(playhead_ms=at, scroll_ms=at, zoom=at / 100, layout={'upper_sizes': [at]}))
        assert not check.checked.revision.current(workspace.project)
        assert check.authorize(settings) and check.ready and check.rechecks == 0 and check.error is None
    capture_view_fields(workspace.project, dict(bilingual_mode=True))
    assert not check.authorize(settings) and check.pending and check.rechecks == 1
