from copy import deepcopy

import pytest
from PySide6.QtWidgets import QApplication

from tests.test_studio_clip_edit import project, add_v2
from tests.test_bulk_transform_journal import _stack
from twobyteasr.studio import history_drawer_ui as h
from twobyteasr.studio.video_keyframe_editor import MOTION, property_command, batch_command
from twobyteasr.timeline.studio_clip_edit import playhead_edit_command, clip_edit_command
from twobyteasr.timeline.studio_edit_sequence import sequence_of
from twobyteasr.timeline.razor_splice import RazorSplice


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


def test_repeated_multi_lane_split_and_checkout(app, monkeypatch):
    p = project()
    p.render_settings['_cue_domain'] = 'timeline'
    add_v2(p)
    before = h._capture(p)
    page, stack = _stack(p)
    monkeypatch.setattr(h, '_capture', lambda *_: pytest.fail('unexpected full capture'))
    for point in (7000, 8000):
        command = playhead_edit_command(p, 'split', point)
        assert isinstance(command, RazorSplice)
        stack.push(command)
    assert all(len(t.clips) == 3 for t in p.video_tracks)
    for lane in p.video_tracks:
        ids = [c.id for c in lane.clips]
        assert sequence_of(p).segment_lineage[ids[2]] == [ids[1], ids[0]]
    head = h.journal(p)['head']
    assert stack.checkout(h.ROOT)
    for k in ('video_tracks','audio_tracks','edit_sequence'):
        assert h._plain(p,k) == before[k]
    assert stack.checkout(head)
    assert all(len(t.clips) == 3 for t in p.video_tracks)


def test_fast_media_and_batch_key_journal(app, monkeypatch):
    p = project()
    p.render_settings['_cue_domain'] = 'timeline'
    page, stack = _stack(p)
    control = deepcopy(p.video_tracks)
    track = p.video_tracks[0]
    clip = track.clips[0]
    mono = dict(position_x=[[1500,.6,'linear']])
    cmd = property_command(p, track.id, clip.id, MOTION, None, mono, '位置')
    other = property_command(p, track.id, clip.id, 'fxStack', None, [], '滤镜')
    monkeypatch.setattr(h, '_capture', lambda *_: pytest.fail('unexpected full capture'))
    stack.push(batch_command([cmd, other], '两步'))
    assert h.journal(p)['nodes'][h.journal(p)['head']]['delta'][0][0][0] == 'video_tracks'
    stack.undo()
    assert p.video_tracks == control
    stack.redo()
    assert p.video_tracks[0].clips[0].effects[MOTION] == mono


def test_clip_and_media_commands_replay_exactly(app):
    from twobyteasr.timeline.studio_media_commands import MediaGraphCommand
    p = project()
    p.render_settings['_cue_domain'] = 'timeline'
    page, stack = _stack(p)
    cut = clip_edit_command(p,'V1','split',clip_id=p.video_tracks[0].clips[0].id,time_ms=1000)
    stack.push(cut)
    before = h._capture(p)
    video = deepcopy(p.video_tracks)
    video[0].locked = True
    stack.push(MediaGraphCommand(p,p.media_pool,video,p.audio_tracks,p.av_track_groups,'锁轨'))
    delta = h.journal(p)['nodes'][h.journal(p)['head']]['delta']
    for row in delta: h._replay(before,row,False)
    assert before == h._capture(p)


def test_formal_save_after_local_edits(app,tmp_path):
    from twobyteasr.projects.studio_project import StudioCue, save_project, load_project
    from twobyteasr.projects.save_ownership import bind_studio_reader
    from twobyteasr.projects.studio_save import capture_manual_save
    p = project()
    p.cues = [StudioCue(f'c{i}',i*1000,i*1000+500,'保存') for i in range(80)]
    p.render_settings['_cue_domain'] = 'timeline'
    p.asr_evidence = {'sentinel': {'text':'不能丢'}}
    p = load_project(save_project(p,tmp_path/'before.2byteproj'))
    bind_studio_reader(p)
    owner = vars(p)['_formal_owner']
    assert owner.studio_bound and not owner.legacy
    evidence = owner.snapshot.asr_evidence
    page, stack = _stack(p)
    page._revision_store = p._prepared_open[4]
    stack.push(playhead_edit_command(p,'split',1000))
    t = p.video_tracks[0]
    stack.push(property_command(p,t.id,t.clips[1].id,MOTION,None,dict(position_x=[[1100,.6,'linear']]),'位置'))
    target = h.journal(p)['head']
    revision = capture_manual_save(page,p,2)
    assert not owner.legacy and revision.asr_evidence is evidence
    payload = revision.to_payload()
    assert len(payload['cues']) == 80
    assert payload['video_tracks'][0]['clips'][1]['effects'][MOTION]['position_x'][0][0] == 1100
    assert payload['studio_state'][h.KEY]['head'] == target
    assert len(payload['edit_sequence']['segments']) == 2


def test_handle_removal_preserves_queued_picture(app):
    from twobyteasr.studio.studio_video_canvas import MpvCanvas, _RasterMailbox
    canvas = MpvCanvas()
    before = canvas._video_overlay_epoch
    canvas.remove_compositor_overlay(canvas.VIDEO_TRANSFORM_OVERLAY_ID, force=True)
    assert canvas._video_overlay_epoch == before
    q = _RasterMailbox()
    for item in [(0,0,'image'),(0,3,'old handle'),(0,3,'handle')]: q.put(item)
    assert q.get()[-1] == 'image' and q.get()[-1] == 'handle'
    canvas.close()

@pytest.mark.parametrize('kind', ['move','ripple_end'])
def test_clip_edit_records_replay_forward_and_backward(app, kind):
    p = project()
    p.render_settings['_cue_domain'] = 'timeline'
    page, stack = _stack(p)
    before = h._capture(p)
    command = (playhead_edit_command(p,kind,1000000) if kind == 'ripple_end'
               else clip_edit_command(p,'V1',kind,clip_id=p.video_tracks[0].clips[0].id,start=20000))
    stack.push(command)
    after = h._capture(p)
    delta = h.journal(p)['nodes'][h.journal(p)['head']]['delta']
    working = deepcopy(before)
    for record in delta: h._replay(working,record,False)
    assert working == after
    for record in reversed(delta): h._replay(working,record,True)
    assert working == before


@pytest.mark.parametrize('paused', [True, False])
def test_pending_software_cut_keeps_painted_frame_until_replacement(app, paused):
    """The next clip has no picture yet: the screen keeps the last one, nothing black, nothing taken off."""
    from types import SimpleNamespace
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QWidget
    from twobyteasr.playback.video_compositor import VideoCompositionScene, VIDEO_OVERLAY_ID
    screen = []
    class Player(QWidget):
        def publish_compositor_overlay(self, slot, frame, *_args, **_kwargs):
            if slot == VIDEO_OVERLAY_ID: screen.append(frame.pixelColor(96,54).blue())
            return True
        def remove_compositor_overlay(self, slot, **_kwargs):
            if slot == VIDEO_OVERLAY_ID: screen.append('removed')
    player = Player()
    player.resize(192,108)
    scene = VideoCompositionScene(player)
    scene.resize(192,108)
    player.show()
    scene.show()
    app.processEvents()
    scene._native_publish_timer.stop()
    screen.clear()
    scene._composes_base, scene._paused = True, paused
    scene._layers = [dict(clip_id='left',source_ms=1000,transform={},effects={})]
    image = QImage(192,108,QImage.Format_ARGB32)
    image.fill(0xff2499be)
    scene._players = {'left':SimpleNamespace(image=image,pts_ms=1000,generation=1,frame_age_ms=0)}
    scene._render_composition()
    scene._publish_native_frames()
    assert screen == [190]
    scene._layers = [dict(scene._layers[0],clip_id='right')]
    scene._players.clear()
    scene._render_composition()
    scene._publish_native_frames()
    assert screen == [190]
    scene._layers.clear()
    scene._render_composition()
    scene._publish_native_frames()
    assert screen == [190, 'removed']
    player.close()
    scene.close()
