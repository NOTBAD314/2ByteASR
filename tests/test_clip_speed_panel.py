'''Studio-only checks. The v1 service is a spy, the single-clip fallback is real.'''
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QObject, QPoint, QPointF, Qt, Signal
from PySide6.QtGui import QUndoCommand, QUndoStack, QWheelEvent
from PySide6.QtTest import QSignalSpy
from PySide6.QtWidgets import QApplication

from twobyteasr.studio.clip_speed_panel import ClipSpeedCard
from twobyteasr.timeline import clip_speed

APP = QApplication.instance() or QApplication([])


class Selection(QObject):
    selection_count_changed = Signal(int)
    segment_selection_changed = Signal(object)
    video_clip_selected = Signal(str, str)


@pytest.fixture
def setup(monkeypatch):
    t = Selection()
    t.selected_video_clip_id = 'a'
    t.selected_segment_ids = {'a'}
    t.locked_speakers = {'s2'}
    clips = [SimpleNamespace(id=k, timeline_in_ms=i*4000, timeline_out_ms=(i+1)*4000,
                             source_in_ms=0, source_out_ms=4000, playback_rate=1., effects={})
             for i,k in enumerate('ab')]
    track = SimpleNamespace(id='V1', clips=clips, locked=False)
    project = SimpleNamespace(video_tracks=[track], studio_state={})
    page = SimpleNamespace(project=project, timeline=t, undo_stack=QUndoStack())
    calls = []
    def spy(p, selections, **kw):
        assert p is project
        calls.append((selections, kw))
        return QUndoCommand('timing')
    monkeypatch.setattr(clip_speed, 'clip_timing_command', spy, raising=False)
    card = ClipSpeedCard(page)
    card.resize(330, 680)
    card.show()
    card.set_expanded(True)
    APP.processEvents()
    yield card, page, calls
    card.close()
    page.undo_stack.clear()


def test_multi_single_push_no_implicit_edits(setup):
    c, p, calls = setup
    t = p.timeline
    t.selected_segment_ids.add('b')
    t.selection_count_changed.emit(2)
    APP.processEvents()
    c.presets[2.].click()
    c.pitch.setCurrentIndex(c.pitch.findData('custom'))
    c.semitones.setValue(-2)
    c.cents.setValue(-25)
    c.formant.setChecked(True)
    c.ripple.setChecked(False)
    c.follow.setChecked(False)
    assert not calls and '4.000' in c.preview.text() and '-' in c.preview.text()
    signal = QSignalSpy(p.undo_stack.indexChanged)
    c.apply_button.click()
    assert signal.count() == 1
    assert calls == [([('V1','a'),('V1','b')], dict(rate=2.,duration_ms=None,preserve_pitch=True,
        pitch_cents=-225, formant=True, ripple=False, follow_captions=False, locked_speakers=('s2',)))]
    assert not c.apply_button.isEnabled()


def test_pitch_only_reset_and_natural(setup):
    c, p, calls = setup
    clip = p.project.video_tracks[0].clips[0]
    clip.effects = {'playbackPitchV1':dict(mode='custom',cents=-350,formant=True)}
    c.refresh()
    assert (c.semitones.value(),c.cents.value()) == (-3,-50)
    c.reset_pitch.click()
    assert not calls and not c.formant.isChecked()
    c.apply_button.click()
    opts = calls[-1][1]
    assert opts['rate'] is opts['duration_ms'] is None
    assert opts['preserve_pitch'] and opts['pitch_cents']==0
    c.pitch.setCurrentIndex(c.pitch.findData('natural'))
    c.apply_button.click()
    assert len(calls)==2 and not calls[-1][1]['preserve_pitch'] and not calls[-1][1]['formant']


def test_duration_and_original(setup):
    c, _, calls = setup
    c.rate.setText('2.25')
    c.duration.setText('0:00:03.200')
    assert not calls
    c.apply_button.click()
    assert calls[0][1]['duration_ms']==3200 and calls[0][1]['rate'] is None
    c.presets[.5].click()
    c.presets[1.].click()
    assert float(c.rate.text())==1. and len(calls)==1


@pytest.mark.parametrize('text', ['0.12499','0','8.001','nan','inf','-1','bad',''])
def test_out_of_range_is_not_clamped(setup,text):
    c, _, calls = setup
    c.rate.setText(text)
    assert c.rate.text()==text and not c.apply_button.isEnabled()
    c.apply_button.click()
    assert not calls


def test_slider_and_wheel_are_draft_only(setup):
    c, _, calls = setup
    c.slider.setValue(1750)
    assert float(c.rate.text())==1.75
    ev = QWheelEvent(QPointF(4,4),QPointF(4,4),QPoint(),QPoint(0,120),Qt.NoButton,
                     Qt.NoModifier,Qt.ScrollUpdate,False)
    APP.sendEvent(c.slider,ev)
    assert float(c.rate.text())==1.76 and not calls
    c.pitch.setCurrentIndex(c.pitch.findData('custom'))
    c.semitones.setValue(12)
    c.cents.setValue(1)
    assert not c.apply_button.isEnabled()
    c.duration.setText('0.001')
    c.reset_pitch.click()
    assert not c.apply_button.isEnabled()


def test_selection_recheck_lock_and_missing_core(setup,monkeypatch):
    c, p, calls = setup
    c.presets[2.].click()
    p.timeline.selected_segment_ids = {'b'}
    c.apply_button.click()
    assert not calls
    p.project.video_tracks[0].locked = True
    c.refresh()
    assert not c.apply_button.isEnabled() and not c.rate.isEnabled()
    p.project.video_tracks[0].locked = False
    monkeypatch.delattr(clip_speed,'clip_timing_command')
    c.refresh()
    assert not c.pitch.isEnabled() and not c.duration.isEnabled()
    assert not c.ripple.isEnabled() and not c.follow.isEnabled() and c.rate.isEnabled()
    p.timeline.selected_segment_ids.add('a')
    c.refresh()
    assert not c.rate.isEnabled() and not c.apply_button.isEnabled()
    assert not calls


def test_single_real_legacy_undo(tmp_path,monkeypatch):
    from tests.test_clip_speed import Film
    monkeypatch.delattr(clip_speed,'clip_timing_command',raising=False)
    f = Film(tmp_path)
    t = Selection()
    t.selected_segment_ids = {f.main[1].id}
    t.selected_video_clip_id = f.main[1].id
    t.locked_speakers = set()
    c = ClipSpeedCard(SimpleNamespace(project=f.project,timeline=t,undo_stack=f.stack))
    try:
        c.set_expanded(True)
        index = f.stack.index()
        c.presets[2.].click()
        assert f.stack.index()==index and f.main[1].playback_rate==1.
        c.apply_button.click()
        assert f.stack.index()==index+1 and f.main[1].playback_rate==2.
        f.stack.undo()
        assert f.main[1].playback_rate==1.
    finally:
        c.close()
        f.stack.clear()


def test_visible_rate_labels_without_duration_inference():
    from twobyteasr.studio.timeline_media_lanes import _visible_effects
    from twobyteasr.studio.studio_video_track import speed_label
    clips = [SimpleNamespace(id=str(i),timeline_in_ms=10*i,timeline_out_ms=10*i+9,
                            effects={},playback_rate=1.25 if i==5 else 1.) for i in range(200)]
    rates = {}
    _visible_effects(clips,clips[4:7],rates)
    assert rates=={'5':1.25}
    assert speed_label('film',rates['5'])=='1.25×  film'
    assert speed_label('film',1.)=='film'


def test_rejected_v1_never_retries_as_legacy(setup, monkeypatch):
    c, p, calls = setup
    def reject(*args, **kwargs):
        raise ValueError('轨道冲突')
    monkeypatch.setattr(clip_speed, 'clip_timing_command', reject)
    monkeypatch.setattr(clip_speed, 'clip_speed_command', lambda *a, **kw: pytest.fail('unsafe fallback'))
    c.refresh()
    c.presets[2.].click()
    c.apply_button.click()
    assert not calls and not p.undo_stack.count()
    assert '轨道冲突' in c.status.text()


def test_video_inspector_context_and_wheel(tmp_path, monkeypatch):
    from tests.test_motion_workflow_ui import make_page, close
    from tests.test_studio_transform_controls import video_graph
    monkeypatch.delattr(clip_speed,'clip_timing_command',raising=False)
    app, page = make_page(tmp_path)
    try:
        track, clip = video_graph(page)
        track.locked = False
        page.context_drawer.setCurrentIndex(page.video_transform_tab_index)
        page.timeline.selected_segment_ids = {clip.id}
        page.timeline.video_clip_selected.emit(track.id,clip.id)
        card = page.clip_speed_card
        assert page.video_clip_controls.isAncestorOf(card)
        assert not card.is_expanded()
        card.set_expanded(True)
        assert card.rate.isEnabled() and card.slider not in page._wheel_scroll_owners
        assert not card.pitch.isEnabled()
        idx = page.undo_stack.index()
        card.presets[2.].click()
        assert card.apply_button.isEnabled() and idx == page.undo_stack.index()
        page.select_cue('b')
        assert page.video_clip_controls.isHidden()
    finally:
        close(page)


def test_mark_on_real_timeline_and_undo(tmp_path, monkeypatch):
    from tests.test_clip_speed import Film
    from twobyteasr.studio import media_clip_folder
    from twobyteasr.studio.studio_timeline import WaveformTimeline
    f = Film(tmp_path)
    timeline = WaveformTimeline()
    timeline.resize(1200,440)
    timeline.thumbnail_requests_enabled = False
    labels = []
    original = media_clip_folder.paint_clip_name
    def observe(painter, shape, colors, label, *a, **kw):
        labels.append(label)
        return original(painter, shape, colors, label, *a, **kw)
    monkeypatch.setattr(media_clip_folder, 'paint_clip_name', observe)
    def render():
        labels.clear()
        timeline.set_project(f.project)
        timeline.set_visible_window(0,12000)
        timeline.ensurePolished()
        with timeline._timeline_paint_pass():
            timeline._static_picture(timeline._timeline_palette(),1.25)
        return tuple(labels)
    try:
        assert all('×' not in label for label in render())
        f.speed(f.main[1].id, 2.)
        assert sum(label.startswith('2×  ') for label in render()) == 1
        f.stack.undo()
        assert all('×' not in label for label in render())
    finally:
        timeline.close()
        f.stack.clear()
