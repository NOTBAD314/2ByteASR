'''P4-speed-audio-ui-01. Exercise the UI with a capability and undo spy.'''
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QUndoCommand, QUndoStack
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication

from tests.test_clip_speed_panel import Selection
from twobyteasr.projects.studio_project import AudioClip, AudioTrack
from twobyteasr.studio.clip_speed_panel import ClipSpeedCard
from twobyteasr.timeline import clip_speed

APP = QApplication.instance() or QApplication([])


def sound(key, at=0):
    return AudioClip(key, 'source', source_out_ms=4000, timeline_in_ms=at, timeline_out_ms=at+4000)


@pytest.fixture
def scene(monkeypatch):
    t = Selection()
    t.selected_segment_ids = set()
    t.selected_video_clip_id = ''
    t.selected_audio_clip_ids = {'speech'}
    t.selected_audio_track_id = 'A3'  # Focus is deliberately on the wrong lane.
    t.locked_speakers = set()
    film = SimpleNamespace(id='v', source_in_ms=0, source_out_ms=4000, timeline_in_ms=0,
                           timeline_out_ms=4000, playback_rate=1., effects={})
    linked = sound('sync')
    linked.linked_video_clip_id = 'v'
    linked.link_group_id = 'group'
    lanes = [AudioTrack('A1','同期声',[linked]), AudioTrack('A2','配音',[sound('speech'),sound('word',5000)]),
             AudioTrack('A3','BGM',[sound('music')])]
    project = SimpleNamespace(video_tracks=[SimpleNamespace(id='V1',clips=[film],locked=False)],
        audio_tracks=lanes, av_track_groups=[SimpleNamespace(id='group',linked=True,
        video_track_id='V1',audio_track_id='A1')],studio_state={})
    page = SimpleNamespace(project=project,timeline=t,undo_stack=QUndoStack())
    checks, calls = [], []
    def support(p, selections):
        assert p is project
        checks.append(list(selections))
        return True
    def command(p, selections, **kw):
        assert p is project
        calls.append((list(selections),kw))
        return QUndoCommand('audio timing')
    monkeypatch.setattr(clip_speed,'audio_timing_supported',support,raising=False)
    monkeypatch.setattr(clip_speed,'clip_timing_command',command)
    monkeypatch.setattr(clip_speed,'clip_speed_command',lambda *a,**k:pytest.fail('legacy video fallback'))
    card = ClipSpeedCard(page)
    card.show()
    card.set_expanded(True)
    APP.processEvents()
    try:
        yield card, page, calls, checks
    finally:
        # Finish this scene's queued inspector refresh before the next
        # fixture installs its own project-specific capability check.
        APP.processEvents()
        card.close()
        page.undo_stack.clear()


def test_explicit_same_lane_batch_and_focus(scene):
    c, p, calls, checks = scene
    t = p.timeline
    t.selected_audio_clip_ids.add('word')
    t.selection_count_changed.emit(2)
    APP.processEvents()
    expected = [('A2','speech'),('A2','word')]
    assert checks[-1] == expected
    assert c.rate.isEnabled() and not c.follow.isEnabled() and not c.ripple.isChecked()
    c.rate.setFocus()
    c.rate.setText('2')
    c.duration.setFocus()
    APP.processEvents()
    assert not calls and not p.undo_stack.count()
    c.ripple.setChecked(True)
    c.apply_button.click()
    assert len(calls)==1 and calls[0][0]==expected and calls[0][1]['rate']==2
    assert calls[0][1]['ripple'] and not calls[0][1]['follow_captions']
    assert p.undo_stack.count()==1
    assert all(k[1]!='music' for k in calls[0][0])


@pytest.mark.parametrize('missing', ['checker','false','throws','command'])
def test_audio_without_permission_cannot_enter_either_video_path(scene,monkeypatch,missing):
    c, p, calls, _ = scene
    if missing=='checker':
        monkeypatch.delattr(clip_speed,'audio_timing_supported')
    elif missing=='command':
        monkeypatch.delattr(clip_speed,'clip_timing_command')
    elif missing=='throws':
        def reject(*args):
            raise ValueError('音频不可用')
        monkeypatch.setattr(clip_speed,'audio_timing_supported',reject)
    else:
        monkeypatch.setattr(clip_speed,'audio_timing_supported',lambda *a:False)
    c.refresh()
    assert not c.rate.isEnabled() and not c.apply_button.isEnabled()
    assert '音' in c.status.text()
    c._apply()
    assert not calls and not p.undo_stack.count()


@pytest.mark.parametrize('kind', ['locked','linked','stream','mixed','lanes','missing','duplicate','header','cue'])
def test_reject_entire_invalid_selection(scene,kind):
    c, p, calls, _ = scene
    t = p.timeline
    a = p.project.audio_tracks
    if kind=='locked':
        a[1].locked = True
    elif kind in ('linked','stream'):
        t.selected_audio_clip_ids = {'sync'}
        if kind=='stream':
            a[0].clips[0].link_group_id = ''
            a[0].stream_ordinal = 1
    elif kind=='mixed':
        t.selected_video_clip_id = 'v'
        t.selected_segment_ids = {'v'}
    elif kind=='lanes':
        t.selected_audio_clip_ids.add('music')
    elif kind=='missing':
        t.selected_audio_clip_ids.add('gone')
    elif kind=='duplicate':
        a[2].clips.append(sound('speech'))
    elif kind=='header':
        t.selected_track_header = ('audio','A3')
    else:
        t.selected_ids = {'caption'}
    c.refresh()
    assert not c.rate.isEnabled() and c.status.text()
    c.presets[2.].click()
    c.apply_button.click()
    assert not calls and not p.undo_stack.count()


def test_audio_header_does_not_reuse_a_retained_video_selection(scene):
    c, p, calls, _ = scene
    t = p.timeline
    t.selected_track_header = ('audio','A3')
    t.selected_audio_clip_ids.clear()
    t.selected_video_clip_id = 'v'
    t.selected_segment_ids = {'v'}
    c.refresh()
    c.presets[2.].click()
    c.apply_button.click()
    assert not c.rate.isEnabled() and not calls


def test_pair_uses_video_once_without_audio_service(scene,monkeypatch):
    c, p, calls, _ = scene
    monkeypatch.delattr(clip_speed,'audio_timing_supported')
    t = p.timeline
    t.selected_segment_ids = {'v'}
    t.selected_video_clip_id = 'v'
    t.selected_audio_clip_ids = {'sync'}
    c.refresh()
    c.presets[2.].click()
    c.apply_button.click()
    assert len(calls)==1 and calls[0][0]==[('V1','v')] and calls[0][1]['follow_captions']


@pytest.mark.parametrize('change', ['switch','lock','asset','service','link'])
def test_revalidate_before_push(scene,monkeypatch,change):
    c, p, calls, _ = scene
    c.presets[2.].click()
    assert c.apply_button.isEnabled()
    lane = p.project.audio_tracks[1]
    if change=='switch':
        p.timeline.selected_audio_clip_ids = {'music'}
    elif change=='lock':
        lane.locked=True
    elif change=='asset':
        lane.clips[0].asset_id='replacement'
    elif change=='link':
        lane.clips[0].linked_video_clip_id='v'
        lane.clips[0].link_group_id='group'
    else:
        monkeypatch.setattr(clip_speed,'audio_timing_supported',lambda *a:False)
    c.apply_button.click()
    assert not calls and not p.undo_stack.count()


def test_pitch_only_undo_redo_and_duration(scene,monkeypatch):
    c, p, calls, _ = scene
    clip = p.project.audio_tracks[1].clips[0]
    clip.effects = {'playbackPitchV1':{'mode':'custom','cents':-125,'formant':True}}
    class Change(QUndoCommand):
        def redo(self):
            clip.effects = {}
        def undo(self):
            clip.effects = {'playbackPitchV1':{'mode':'custom','cents':-125,'formant':True}}
    def timing(project, targets, **kw):
        calls.append((targets,kw))
        return Change()
    monkeypatch.setattr(clip_speed,'clip_timing_command',timing)
    c.refresh()
    assert (c.semitones.value(),c.cents.value())==(-1,-25)
    spy = QSignalSpy(p.undo_stack.indexChanged)
    c.reset_pitch.click()
    assert not calls
    c.apply_button.click()
    assert spy.count()==1 and calls[0][0]==[('A2','speech')]
    options = calls[0][1]
    assert options['duration_ms'] is options['rate'] is None and not options['pitch_cents']
    assert not options['ripple'] and not options['follow_captions']
    p.undo_stack.undo()
    APP.processEvents()
    assert c.pitch.currentData()=='custom' and c.formant.isChecked()
    p.undo_stack.redo()
    APP.processEvents()
    assert c.pitch.currentData()=='preserve' and len(calls)==1
    c.duration.setText('2.000')
    c.apply_button.click()
    assert calls[-1][1]['duration_ms']==2000 and calls[-1][1]['rate'] is None


def test_real_waveform_selection_and_marker(tmp_path,monkeypatch):
    from tests.test_motion_workflow_ui import make_page, close
    from twobyteasr.studio import media_clip_folder
    from twobyteasr.timeline.studio_media_pool import add_media_asset, add_audio_clip, create_audio_track
    app, page = make_page(tmp_path)
    try:
        project, t = page.project, page.timeline
        lane = create_audio_track(project)
        asset = add_media_asset(project,tmp_path/'voice.wav',duration_ms=4000,
            video_metadata={'has_video':False},audio_metadata={'has_audio':True},materialize_audio=False)
        add_audio_clip(project,lane.id,asset.asset_id,timeline_in_ms=0)
        item = lane.clips[0]
        item.playback_rate=2.
        item.timeline_out_ms=2000
        t.set_project(project)
        t.resize(1100,480)
        t.set_visible_window(0,6000)
        t.set_tool_mode('selection')
        accepted = [(lane.id,item.id)]
        monkeypatch.setattr(clip_speed,'audio_timing_supported',lambda p,keys: keys==accepted,raising=False)
        page.context_drawer.setCurrentIndex(page.video_transform_tab_index)
        pt = QPoint(round(t._time_to_x(1000)),round(t._audio_track_rects()[lane.id].center().y()))
        QTest.mouseClick(t,Qt.LeftButton,Qt.NoModifier,pt)
        app.processEvents()
        assert t.selected_audio_clip_ids=={item.id} and not t.selected_segment_ids
        c = page.clip_speed_card
        c.set_expanded(True)
        assert not page.video_clip_controls.isHidden() and c.rate.isEnabled()
        assert float(c.rate.text())==2.
        assert page.context_drawer.currentIndex()==page.video_transform_tab_index
        assert not c.rate.hasFocus() and not c.duration.hasFocus()
        names = []
        original = media_clip_folder.paint_clip_name
        def record(painter,shape,colors,label,*a,**kw):
            names.append(label)
            return original(painter,shape,colors,label,*a,**kw)
        monkeypatch.setattr(media_clip_folder,'paint_clip_name',record)
        t.set_track_height('audio',64)
        t.update()
        with t._timeline_paint_pass():
            t._static_picture(t._timeline_palette(),1.25)
        assert any(label.startswith('2×') for label in names)
        # A short card has no name line. The compact mark must still be
        # painted, and a return to original speed must remove it.
        from twobyteasr.studio import timeline_waveform_lanes as waves
        markers = []
        original_badge = waves._compact_speed
        def badge(painter, body, colors, rate, *args):
            markers.append(rate)
            return original_badge(painter, body, colors, rate, *args)
        monkeypatch.setattr(waves,'_compact_speed',badge)
        t.set_track_height('audio',24)
        with t._timeline_paint_pass():
            t._static_picture(t._timeline_palette(),1.25)
        assert markers == [2.]
        markers.clear()
        item.playback_rate = 1.
        item.timeline_out_ms = 4000
        t.update()
        with t._timeline_paint_pass():
            t._static_picture(t._timeline_palette(),1.25)
        assert not markers
    finally:
        close(page)
