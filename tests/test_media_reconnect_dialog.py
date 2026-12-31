"""P9's workbench mapping path. Only synthetic tmp files and offscreen Qt events."""
import copy
import os
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget

from twobyteasr.studio import media_dependencies as hub
from twobyteasr.studio.media_dependencies_ui import DependencyDialog
from twobyteasr.projects.studio_project import SubtitleProject, StudioMedia, StudioCue


def pump(app, check):
    end = time.monotonic() + 4
    while not check() and time.monotonic() < end:
        app.processEvents()
        time.sleep(.002)
    assert check()


@pytest.fixture
def fixture(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    page = QWidget()
    page.project_path = str(tmp_path/'synthetic.2byteproj')
    old = tmp_path/'D-drive'/'take.mov'
    p = page.project = SubtitleProject(StudioMedia(str(old), duration_ms=4000, width=96, height=64),
                                       cues=[StudioCue('u', 0, 300, '人工保留')])
    p.validate()
    asset = p.media_pool[0]
    asset.offline = True
    asset.relink_state = 'offline'
    page.undo_stack = QUndoStack(page)
    page.media_availability = SimpleNamespace(cancel_relink=lambda: None, refresh=lambda: None, _probe_generation=8)
    page.media_pool_panel = SimpleNamespace(refresh=lambda: None)
    new = tmp_path/'F-drive'/'移動'/'take.mov'
    new.parent.mkdir(parents=True)
    new.write_bytes(b'A'*48)
    choice = hub.Candidate(str(new), hub._identity(new), dict(path=str(new), status='available', identity=dict(
        duration_ms=4000, has_video=True, has_audio=True, width=96, height=64, fingerprint='chosen')), False)
    mapping = hub.Mapping(copy.deepcopy(asset), (choice,), ())
    monkeypatch.setattr(DependencyDialog, 'refresh', lambda self, *args: None)
    monkeypatch.setattr(QMessageBox, 'exec', lambda self: QMessageBox.Yes)
    dialog = DependencyDialog(page)
    dialog.folder = new.parent
    dialog.render([mapping])
    assert dialog.choices[0][1].currentIndex() == 0
    dialog.choices[0][1].setCurrentIndex(1)
    try:
        yield app, page, dialog, old, new
    finally:
        if dialog.busy:
            dialog.reject()
            pump(app, lambda: not dialog.busy)
        dialog.close()
        page.close()
        page.deleteLater()
        app.processEvents()


@pytest.mark.parametrize('finish', ['success', 'cancel', 'replace', 'project', 'device'])
def test_confirm_never_waits_for_disk_and_never_commits_an_obsolete_selection(fixture, monkeypatch, finish):
    app, page, dialog, old, new = fixture
    p = page.project
    entered, release = threading.Event(), threading.Event()
    owner = threading.get_ident()
    calls, beats = [], []
    original = hub.available

    def stall(path):
        calls.append(threading.get_ident())
        entered.set()
        release.wait(.2 if calls[-1] == owner else 2.)
        return original(path)

    monkeypatch.setattr(hub, 'available', stall)
    QTimer.singleShot(0, lambda: beats.append((dialog.busy, release.is_set())))
    started = time.perf_counter()
    dialog.confirm()
    ms = (time.perf_counter()-started)*1000
    print('confirm', finish, 'return_ms', round(ms, 2), 'foreground_io', owner in calls)
    try:
        assert entered.wait(1.)
        pump(app, lambda: bool(beats))
        assert owner not in calls and beats == [(True, False)]
        assert page.undo_stack.count() == 0
        if finish == 'cancel':
            dialog.reject()
        elif finish == 'replace':
            other = new.with_name('replacement.mov')
            other.write_bytes(b'B'*48)
            ns = new.stat().st_mtime_ns
            os.utime(other, ns=(ns, ns))
            os.replace(other, new)
        elif finish == 'project':
            page.project = None
        elif finish == 'device':
            page.media_availability._probe_generation += 1
    finally:
        release.set()
    pump(app, lambda: not dialog.busy)
    if finish == 'success':
        assert p.media.path == str(new) and page.undo_stack.count() == 1
        assert dialog.last == page.undo_stack.index()
        dialog.revert()
        assert p.media.path == str(old) and p.media_pool[0].offline
    else:
        assert p.media.path == str(old) and p.media_pool[0].offline and page.undo_stack.count() == 0
    assert p.cues[0].text == '人工保留'


def test_retired_dialog_callback_cannot_consume_another_scan(fixture):
    _, _, dialog, _, _ = fixture
    retired = threading.Event()
    active = threading.Event()
    consumed = []
    dialog.busy = True
    dialog.stop = active
    dialog.consume = consumed.append
    dialog.finish('old', retired)
    try:
        assert not consumed and dialog.busy
    finally:
        dialog.busy = False


@pytest.mark.parametrize('changed', ['first_byte', 'version', 'timecode'])
def test_batch_rechecks_the_preview_receipt_before_committing(fixture, monkeypatch, changed):
    app, page, dialog, old, new = fixture
    mapping, box = dialog.choices[0]
    preview = mapping.candidates[0].result
    preview.update(signature=[new.stat().st_size, new.stat().st_mtime_ns], file_revision='first')
    original = Path.open
    calls = []

    def open_file(path, *args, **kwargs):
        if path == new and changed == 'first_byte':
            raise PermissionError('simulated denial')
        return original(path, *args, **kwargs)

    def probe(paths, **kwargs):
        assert paths == [str(new)]
        calls.append(threading.get_ident())
        updated = copy.deepcopy(preview)
        if changed == 'version':
            updated['file_revision'] = 'second'
        else:
            updated['identity']['video_first_pts_ms'] = 2750
        return {str(new): updated}

    monkeypatch.setattr(Path, 'open', open_file)
    monkeypatch.setattr(hub, 'probe_sources', probe)
    dialog.confirm()
    pump(app, lambda: not dialog.busy)
    assert page.project.media.path == str(old) and page.undo_stack.count() == 0
    assert page.project.media_pool[0].offline and box.currentIndex() == 1
    if changed != 'first_byte':
        assert calls and threading.get_ident() not in calls


@pytest.mark.parametrize('when', ['before_scan', 'after_scan'])
def test_existing_but_rejected_take_stays_relinkable_and_cannot_be_copied(tmp_path, monkeypatch, when):
    """A pathname still present on disk cannot overrule a negative Studio verdict."""
    from twobyteasr.media.media_availability import apply_availability

    app = QApplication.instance() or QApplication([])
    page = QWidget()
    source = tmp_path/'take.mov'
    source.write_bytes(b'another take at the same name')
    p = page.project = SubtitleProject(StudioMedia(str(source), duration_ms=4000, width=96, height=64))
    p.validate()
    page.project_path = str(tmp_path/'owned.2byteproj')
    page.undo_stack = QUndoStack(page)
    attempted = []

    def reject():
        apply_availability(p, {str(source): dict(path=str(source), status='identity_changed', reason='wrong PTS')})

    if when == 'before_scan':
        reject()
    monkeypatch.setattr(hub, 'deliver', lambda *a, **k: attempted.append('copied'))
    dialog = DependencyDialog(page)
    try:
        pump(app, lambda: not dialog.busy)
        if when == 'after_scan':
            assert dialog.copy.isEnabled()
            reject()
            dialog.deliver(str(tmp_path/'never-created'))
            pump(app, lambda: not dialog.busy)
        print('reader verdict, offline IDs, attempted', p._media_availability[str(source)], dialog.offline, attempted)
        assert not attempted and not (tmp_path/'never-created').exists()
        assert dialog.offline == [p.media_pool[0].asset_id] and dialog.map.isEnabled()
        assert not dialog.copy.isEnabled() and p.media_pool[0].offline
    finally:
        dialog.close()
        page.close()
        page.deleteLater()
        app.processEvents()
