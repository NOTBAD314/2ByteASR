"""Control and timeline tests with known measurements, independent of any audio device."""
from dataclasses import replace
import wave

import numpy as np
import pytest
from PySide6.QtCore import Qt, QPoint
from PySide6.QtGui import QUndoStack
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from tests.test_mix_quality import report, tone
from tests.test_mix_quality_scan import add_bed, project_for
from twobyteasr.studio.mix_quality_preview import ComparisonPlayer
from twobyteasr.studio.mix_quality_scan import freeze
from twobyteasr.studio.vocal_separation_ui import open_panel
from twobyteasr.timeline.studio_edit_sequence import sequence_of


class Scale(QWidget):
    TRACK_HEADER_WIDTH, RULER_HEIGHT = 140, 32
    visible_start_ms, visible_duration_ms, playhead_ms = 0, 4000, 0

    def _time_to_x(self, ms):
        return self.TRACK_HEADER_WIDTH + (ms-self.visible_start_ms)/5.

    def _x_to_time(self, x):
        return int((x-self.TRACK_HEADER_WIDTH)*5)+self.visible_start_ms

    def reveal_playhead(self, ms, *, force):
        self.playhead_ms = ms


@pytest.fixture
def workspace(tmp_path):
    app = QApplication.instance() or QApplication([])
    host = QWidget()
    project = host.project = project_for(tmp_path, 4000)
    add_bed(project, tmp_path, 0, 4000)
    seq = sequence_of(project)
    seq.in_point_ms, seq.out_point_ms = 1200, 2600
    host.timeline = Scale(host)
    host.resize(960, 180)
    host.timeline.resize(host.size())
    host.undo_stack = QUndoStack(host)
    host.project_path = None
    host.seeks = []
    host._seek = lambda t, accurate: host.seeks.append((t, accurate))
    host.show()
    dlg = open_panel(host, 2)
    try:
        p = dlg.quality
        v = tone(4000,.03)
        v[:24000] = 0
        m = tone(4000,.2,140)
        m[3*48000:,1] *= -1
        sample = report(dict(A1='voice', BGM='music'), A1=v, BGM=m)
        p.cache = replace(sample.measured, snapshot=freeze(project))
        p.publish()
        app.processEvents()
        yield p, host, dlg
    finally:
        dlg.reject()
        host.close()
        app.processEvents()


def test_mark_clicks_follow_view_and_first_selected_row(workspace):
    p, host, dlg = workspace
    marks = p.markers
    assert marks.isVisible() and p.model.rowCount() >= 2
    first = p.model.index(0)
    QTest.mouseClick(p.list.viewport(), Qt.LeftButton, Qt.NoModifier, p.list.visualRect(first).center())
    assert host.seeks[-1] == (.5, True)
    second = next(i for i,r in enumerate(p.model.rows) if r.kind == 'mono')
    x = round(host.timeline._time_to_x(3000)) - marks.x()
    QTest.mouseClick(marks, Qt.LeftButton, Qt.NoModifier, QPoint(x,3))
    assert p.list.currentIndex().row() == second and host.seeks[-1] == (3., True)
    assert host.timeline.playhead_ms == 3000 and '合并' in p.help.text()
    host.timeline.visible_start_ms = 2800
    host.timeline.update()
    QTest.qWait(70)
    assert 40 in marks._marks and x not in marks._marks
    host.timeline.visible_start_ms = 4000
    host.timeline.update()
    QTest.qWait(70)
    assert not marks.isVisible()
    host.timeline.visible_start_ms = 0
    host.timeline.update()
    QTest.qWait(70)
    assert marks.isVisible()


def test_adjust_preset_reassign_and_adopt_i_o_without_rescanning(workspace):
    p, host, dlg = workspace
    initial = p.cache
    p.setup.preset.setCurrentText('配音')
    p.setup.switch.click()
    p.setup.values['lift'].setValue(1.0)
    p.region.setCurrentIndex(1)
    QTest.qWait(210)
    assert not dlg.job and p.cache is initial
    assert p.proposal.region == (1200,2600)
    assert p.setup.choice().depth == 12 and p.setup.choice().lift == 1.
    assert all(c.at(750)==c.at(3200)==0 for c in p.proposal.curves.values())
    p.setup.switch.click()
    roles = p.setup.roles['BGM']
    roles.setCurrentIndex(roles.findData('other'))
    assert 'BGM' not in p.proposal.curves and not dlg.job and p.cache is initial
    roles.setCurrentIndex(roles.findData('music'))
    p.region.setCurrentIndex(1)
    QTest.qWait(210)
    p.apply.click()
    assert host.undo_stack.count()==1 and not p.markers.isVisible(), dlg.status.text()
    p.revert.click()
    assert host.undo_stack.index()==0
    p.revert.click()
    assert host.undo_stack.index()==1


def test_comparison_switch_has_a_continuous_short_ramp(tmp_path):
    app = QApplication.instance() or QApplication([])
    files = {}
    for name, sign in [('A',1),('B',-1)]:
        files[name] = tmp_path / (name+'.wav')
        values = np.full((4800,2), sign*4194304, '<i4')
        with wave.open(str(files[name]), 'wb') as out:
            out.setparams((2,3,48000,0,'NONE','not compressed'))
            out.writeframes(values.view('u1').reshape(-1,4)[:,:3].tobytes())
    player = ComparisonPlayer()
    player.load(files)
    try:
        player.side = 'B'
        player.hear(('B',))
        heard = np.concatenate([player.mix(0,120), player.mix(120,880)])[:,0]
        assert .49 < heard[0] < .5 and abs(heard[383]+.5) < 1e-6
        assert np.abs(np.diff(heard)).max() < .003 and np.all(heard[384:]==-.5)
    finally:
        player.unload()
        app.processEvents()


def test_retiring_dialog_disconnects_the_stack(workspace):
    p, host, dlg = workspace
    p.region.setCurrentIndex(2)
    QTest.qWait(220)
    p.apply.click()
    assert host.undo_stack.count() == 1
    dlg.reject()
    assert dlg._history_connection is None
    assert not p.bind_timer.isActive()
    host.undo_stack.clear()  # signal from the retired project's own history
    assert not p.refresh_timer.isActive()


def test_second_disjoint_selection_and_manual_intervention(workspace):
    from twobyteasr.timeline.audio_keyframes import Keyframe, edit_keyframe_command, track_curve
    p, host, dlg = workspace
    p.region.setCurrentIndex(1)
    QTest.qWait(200)
    p.apply.click()
    project = host.project
    first = track_curve(project, 'BGM', 'duck')
    assert first.at(1800) < 0 and first.at(3100) == 0
    seq = sequence_of(project)
    seq.in_point_ms, seq.out_point_ms = 2800, 3600
    p.cache = replace(p.cache, snapshot=freeze(project))
    p.publish()
    p.region.setCurrentIndex(1)
    QTest.qWait(200)
    p.apply.click()
    second = track_curve(project, 'BGM','duck')
    assert host.undo_stack.index() == 2
    assert second.at(1800) == first.at(1800) and second.at(3100) < 0
    p.revert.click()
    assert track_curve(project, 'BGM', 'duck') == first
    p.revert.click()
    assert track_curve(project, 'BGM', 'duck') == second
    host.undo_stack.push(edit_keyframe_command(project,'BGM',kind='duck',point=Keyframe(3800,-2.)))
    p.cache = replace(p.cache, snapshot=freeze(project))
    p.publish()
    assert 'BGM' not in p.proposal.curves and not p.revert.isEnabled()


def test_mono_is_only_a_monitoring_choice(workspace):
    from types import SimpleNamespace
    panel, host, dialog = workspace
    original = host.project.to_dict()
    samples = np.tile(np.array([.25,-.25],dtype='f'),(960,1))
    player = panel.player
    player.stems = {'A':SimpleNamespace(read=lambda start,count:samples[start:start+count],close=lambda:None)}
    player.hear(('A',))
    assert np.array_equal(player.mix(0,960),samples)
    panel.mono.click()
    mono = player.mix(0,960)
    assert not mono[384:].any()
    assert np.max(np.abs(np.diff(mono,axis=0)))<.001
    panel.mono.click()
    assert np.array_equal(player.mix(0,960)[384:],samples[384:])
    assert host.project.to_dict()==original and not host.undo_stack.count()


def test_long_plan_is_off_thread_and_visual_only_changes_retain_results(workspace, monkeypatch):
    import threading
    import time
    from twobyteasr.studio import mix_quality_panel as panel
    p, host, dlg = workspace
    base = p.report
    host.project.studio_state['selected_tool'] = 'layers'
    p.changed()
    assert p.report is base
    ran = []
    origin = panel.plan

    def record(*args, **kwargs):
        ran.append(threading.get_ident())
        return origin(*args, **kwargs)

    monkeypatch.setattr(panel, 'plan', record)
    monkeypatch.setattr(panel, 'BACKGROUND_MS', 0)
    p.setup.switch.click()
    p.setup.values['lift'].setValue(3.)
    limit = time.monotonic()+5.
    while (p.proposal is None or dlg.job is not None) and time.monotonic()<limit:
        QTest.qWait(20)
    assert p.proposal and ran and threading.get_ident() not in ran, dlg.status.text()
    assert not host.undo_stack.count()
    p.setup.switch.click()
    roles = p.setup.roles['BGM']
    roles.setCurrentIndex(roles.findData('other'))
    limit = time.monotonic()+5.
    while (p.proposal is None or dlg.job is not None) and time.monotonic()<limit:
        QTest.qWait(20)
    assert p.report and p.proposal and 'BGM' not in p.proposal.curves, dlg.status.text()


def test_scheme_identity_is_independent_of_translated_labels(workspace):
    from twobyteasr.studio.mix_quality_plan import PRESETS
    panel, _, _dialog = workspace
    preset = panel.setup.preset
    for i, name in enumerate(PRESETS):
        preset.setItemText(i, f'方案 {i+1}')
        preset.setCurrentIndex(i)
        panel.setup.load()
        assert panel.setup.choice() == PRESETS[name]
