"""Real Studio state deltas, per-frame demand and interruption boundaries."""
from copy import deepcopy

from .test_render_cache_lookup import area, block, settle
from .test_w2b_effects_render_and_drag import app, sample, studio


def test_ack_delay_gap_and_rejected_stale_frames():
    from twobyteasr.playback.render_cache_demand import Observations
    o=Observations()
    def ack(ms,at,delay=.004,**more):
        return dict(project_ms=ms,compose_start=at-delay,applied_at=at,accepted=True,**more)
    rows=[ack(0,1),ack(67,1.067),ack(101,1.11,.041),ack(133,1.16,.045,render_chunk='hit'),
          ack(166,1.22,.05,frame_replay=True),ack(6100,1.28),dict(ack(6200,1.39,.1),accepted=False)]
    assert o.acknowledgements(rows,30)
    assert o.sets()[0]=={2,3} and o.hits==1
    assert not o.acknowledgements(rows,30)
    o.cut(2)
    assert not o.acknowledgements([ack(200,2.02,.1)],30)


def test_only_observed_blocks_are_encoded(tmp_path,monkeypatch):
    from twobyteasr.exports import render_cache_worker as worker
    from twobyteasr.projects import studio_project
    from .test_render_chunks import fixture
    monkeypatch.setattr(studio_project,'studio_data_root',lambda:tmp_path/'cache')
    result=[]
    request=dict(graph=fixture(tmp_path),range=(0,400),position=0,profile='exact',
                 automatic=True,slow_frames=[6],effect_costs=[([],100)])
    worker.run(request,result.append,lambda:False)
    assert [r['processing'] for r in result if 'processing' in r]==[6]
    assert [r['first'] for r in result if r.get('path')]==[6]


def test_local_edits_and_undo_retire_only_dependent_blocks(area,tmp_path):
    from twobyteasr.timeline.clip_speed import clip_speed_command
    from twobyteasr.timeline.studio_clip_edit import clip_edit_command
    p=area.page
    paths=[tmp_path/f'{n}.mkv' for n in range(2)]
    for f in paths:f.write_bytes(b'present')
    rows=[block(0,'left',paths[0],editor_ids=['red-1'],fps=30),
          block(90,'right',paths[1],editor_ids=['blue'],fps=30)]
    area.answer=lambda request:(deepcopy(rows),True)
    def render():
        area.request()
        settle(area,lambda:area.complete and len(area.rows)==2)
        assert area.layer(200) and area.layer(3200)
    render()
    assert p.cue_controller.set_text('c1','字幕独立绘制')
    assert area.layer(200) and area.layer(3200)
    p.undo_stack.undo()
    for command in (lambda:clip_speed_command(p.project,'V2','red-1',2),
                    lambda:clip_edit_command(p.project,'V2','split',clip_id='red-1',time_ms=1300,page=p)):
        old=area.retire
        p.undo_stack.push(command())
        assert old.is_set()
        area._progress(old,deepcopy(rows[0]))
        assert area.layer(200) is None and area.layer(3200)
        p.undo_stack.undo()
        assert area.layer(3200)
        render()
    paths[0].unlink()
    assert not area.layer(200)
    area._file_changed(str(paths[0]))
    assert area.layer(3200) and not area.layer(200)


def test_manual_in_out_full_and_auto_pause(area):
    from twobyteasr.projects.project_range import set_range
    from twobyteasr.playback import render_cache_settings
    from twobyteasr.timeline.studio_edit_sequence import timeline_duration_ms
    p=area.page.project
    set_range(p,400,1300)
    render_cache_settings.configure({'render_cache_auto':True})
    area.pause_auto.setChecked(True)
    area.action.trigger()
    settle(area,lambda:area.complete)
    assert area.requests[-1]['range']==(400,1300)
    area.full_action.trigger()
    settle(area,lambda:area.complete)
    assert area.requests[-1]['range']==(0,timeline_duration_ms(p))
    assert all(not req['automatic'] for req in area.requests)
    area.manual=False
    area.running=True
    area.cancel.clear()
    area.pause_auto.setChecked(False)
    area.pause_auto.trigger()
    assert area.cancel.is_set()
    area.running=False
