"""Baseline and candidate share the old menu route. No player or model is needed."""
import json
import os
import shutil

import pytest
from pathlib import Path
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication, QWidget, QMenu
from PySide6.QtGui import QUndoStack
from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
from twobyteasr.studio.toolbar_more_menu import fill_audio_menu
from twobyteasr.studio import vocal_separation_ui

def test_creator_can_diagnose_before_writing(tmp_path):
    app=QApplication.instance() or QApplication([])
    source=tmp_path/'recording.wav'
    shutil.copyfile(Path(vocal_separation_ui.__file__).parents[2]/'assets/diagnostics/speech_en.wav',source)
    p=SubtitleProject(media=StudioMedia(path=str(source),duration_ms=5973))
    p.validate()
    host=QWidget()
    host.project,host.undo_stack,host.project_path=p,QUndoStack(host),None
    menu=QMenu(host)
    fill_audio_menu(host,menu)
    next(action for action in menu.actions() if action.text().startswith('BGM')).trigger()
    dlg=host._vocal_mix_dialog
    try:
        app.processEvents()
        tabs=[b.text() for b in dlg.tab_buttons.buttons()]
        assert [b.isChecked() for b in dlg.tab_buttons.buttons()] == [False, True]
        tabs.append(dlg.quality_button.text())
        proof=Path(os.getenv('TWOBYTE_UNIFIED_HOME',tmp_path))/'proof'
        proof.mkdir(exist_ok=True)
        result=dict(menu=[x.text() for x in menu.actions()],tabs=tabs,visible=dlg.isVisible(),index=dlg.tabs.currentIndex(),
                    original_button=dlg.smart_mix.text(),undo=host.undo_stack.count(),root=dlg.windowTitle())
        print(result)
        (proof/'entry.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')
        assert dlg.isVisible() and dlg.tabs.currentIndex()==1 and '混音检查' in tabs
        dlg.quality_button.click()
        assert dlg.tabs.currentIndex()==2 and not host.undo_stack.count()
        assert dlg.quality_button.isChecked() and not dlg.tab_buttons.checkedButton()
        dlg.quality_button.click()
        assert dlg.tabs.currentIndex()==1 and not dlg.quality_button.isChecked()
        assert [b.isChecked() for b in dlg.tab_buttons.buttons()] == [False, True]
    finally:
        dlg.reject()
        app.sendPostedEvents(None,QEvent.Type.DeferredDelete)
        host.close()
        host.deleteLater()
        app.sendPostedEvents(None,QEvent.Type.DeferredDelete)
        app.processEvents()

def _wait(app, condition, detail):
    from time import monotonic
    from PySide6.QtTest import QTest
    limit = monotonic()+15
    while not condition() and monotonic() < limit:
        app.processEvents()
        QTest.qWait(8)
    assert condition(), detail()


def test_private_preview_adoption_and_undo(app_host, tmp_path):
    from twobyteasr.timeline.audio_keyframes import track_curve
    from twobyteasr.timeline.studio_track_gain import gain_command
    app, host, dlg = app_host
    panel = dlg.quality
    before = host.project.to_dict()
    panel.check.click()
    _wait(app, lambda: dlg.job is None, dlg.status.text)
    assert panel.report and panel.model.rowCount(), dlg.status.text()
    assert panel.setup.selection() == {'A1':'voice','BGM':'music'}
    samples = []

    class Receiver:
        def room(self):
            return 960
        def write(self, pcm):
            samples.append(pcm.copy())
        def waiting(self):
            return 0
        def close(self):
            pass

    panel.player.open_output = Receiver
    panel.original.click()
    _wait(app, lambda: dlg.job is None and panel.player.playing, dlg.status.text)
    assert samples and panel.player.pair
    temp = panel.player.pair.files['A'].parent
    panel.processed.click()
    assert not dlg.job and panel.player.side == 'B' and panel.player.playing
    _wait(app, lambda: panel.player.weight == 1, dlg.status.text)
    panel.halt.click()
    assert not panel.player.playing and host.project.to_dict() == before
    panel.apply.click()
    _wait(app, lambda: host.undo_stack.count()==1, dlg.status.text)
    assert not temp.exists() and track_curve(host.project, 'BGM', 'duck').points
    assert panel.revert.isEnabled()
    panel.revert.click()
    assert not track_curve(host.project, 'BGM', 'duck').points
    assert panel.revert.text() == '恢复混音'
    panel.revert.click()
    assert track_curve(host.project, 'BGM', 'duck').points
    host.undo_stack.push(gain_command(host.project,'A1',-3))
    assert not panel.revert.isEnabled()
    panel.revert.click()
    assert host.undo_stack.index()==2


def test_cancel_edit_and_switch_are_never_published(app_host):
    from twobyteasr.timeline.studio_track_gain import gain_command
    app, host, dlg = app_host
    panel = dlg.quality
    panel.check.click()
    dlg.stop.click()
    _wait(app, lambda: dlg.job is None, dlg.status.text)
    assert not panel.report and not host.undo_stack.count() and not panel.apply.isEnabled()
    panel.check.click()
    host.undo_stack.push(gain_command(host.project,'A1',-2))
    _wait(app, lambda: dlg.job is None, dlg.status.text)
    assert not panel.report and not panel.apply.isEnabled() and '改变' in dlg.status.text()
    assert host.undo_stack.count()==1
    panel.check.click()
    pending = dlg.job
    host.project = None
    _wait(app, lambda: host._vocal_mix_dialog is None, lambda: 'old panel visible after project replacement')
    _wait(app, pending.done, lambda: 'analysis retained after project replacement')
    assert host.undo_stack.count()==1


@pytest.fixture
def app_host(tmp_path):
    from tests.test_mix_quality_scan import add_bed, project_for
    app = QApplication.instance() or QApplication([])
    host = QWidget()
    p = project_for(tmp_path)
    add_bed(p, tmp_path, 0, 2400)
    host.project, host.undo_stack, host.project_path = p, QUndoStack(host), None
    window = vocal_separation_ui.open_panel(host, 2)
    try:
        yield app, host, window
    finally:
        if host._vocal_mix_dialog is not None:
            window.reject()
        app.sendPostedEvents(None,QEvent.Type.DeferredDelete)
        host.close()
        host.deleteLater()
        app.sendPostedEvents(None,QEvent.Type.DeferredDelete)
        app.processEvents()


def test_close_with_a_real_render_in_flight_reaps_only_the_owned_child(app_host, monkeypatch):
    """Make the close/cancel interleaving deterministic, including the process after the view has gone."""
    from threading import Event
    from shiboken6 import isValid
    from twobyteasr.exports import audio_delivery
    from twobyteasr.recognition.service import CancelledError
    from twobyteasr.runtime_paths import get_runtime_paths
    app, host, dialog = app_host
    original = audio_delivery.popen_hidden_subprocess
    began = Event()
    processes = []

    def launch(command, **kwargs):
        cmd = list(command)
        if '-/filter_complex' not in cmd:
            return original(cmd, **kwargs)
        cmd.insert(cmd.index('-i'), '-re')  # throttle the private PCM input to real time
        child = original(cmd, **kwargs)
        processes.append(child)
        began.set()
        return child

    monkeypatch.setattr(audio_delivery, 'popen_hidden_subprocess', launch)
    dialog.quality.check.click()
    future = dialog.job
    _wait(app, began.is_set, dialog.status.text)
    assert len(processes)==1 and processes[0].poll() is None
    dialog.reject()
    assert dialog.job is None and dialog.on_success is None and dialog.cancel_job is None
    app.sendPostedEvents(None,QEvent.Type.DeferredDelete)
    assert not isValid(dialog)
    _wait(app, future.done, lambda: 'cancelled process has not returned')
    assert isinstance(future.exception(), CancelledError)
    assert len(processes)==1 and processes[0].poll() is not None
    assert not host.undo_stack.count() and not host._vocal_mix_dialog
    assert not list((get_runtime_paths().cache_root/'mix-quality').glob('mix-*'))
