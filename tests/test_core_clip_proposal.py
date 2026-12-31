"""Check content and cursor together for bound composition edits."""
import pytest
from tests.test_unified_native_lifecycle import shell
from twobyteasr.timeline.clip_composition_edit import edited_clips
from twobyteasr.timeline.clip_effect_command import property_command
from twobyteasr.projects.unified_document import verify_export
from twobyteasr.projects.save_ownership import access

def group(p,scale=1.25):
    def update(temp):
        for c in temp.video_tracks[0].clips[:2]:
            c.transform.scale_x=scale
            c.effects['probe']={'x':scale}
    return edited_clips(p,{'v0','v1'},'group',update)

def one(p):
    return property_command(p,'V1','v1','probe',None,{'x':7},'effect')

def mask(p):
    from tests.test_mask_motion import moving
    from twobyteasr.timeline.object_masks import mask_command
    return mask_command(p,'V1','v0','m',moving(),'mask')

def key_batch(p):
    from twobyteasr.studio.video_keyframe_editor import batch_command
    return batch_command([one(p),property_command(p,'V1','v0','probe',None,{'x':3},'effect')],'batch')

def pip(p):
    from twobyteasr.timeline.pip_keyframes import _ChangeKeys
    track=p.video_tracks[0]
    return _ChangeKeys(p,track,track.clips[1],[dict(ms=5000,opacity=.7)],'pip')

def paste(p):
    from twobyteasr.timeline.clip_attributes import capture,paste_command
    copied=capture(p,'v0')
    copied.transform['scale_x']=1.25
    copied.gain_db=-6
    return paste_command(p,copied,{'place','volume'},['v1'])

def graph(p):
    from twobyteasr.timeline.studio_media_commands import MediaGraphCommand
    return MediaGraphCommand(p,p.media_pool,p.video_tracks,p.audio_tracks,p.av_track_groups,'state',
                             after_state={**p.studio_state,'test_order':['V1']})

def relink(p):
    from twobyteasr.timeline.studio_media_commands import media_graph_command
    from twobyteasr.timeline.studio_media_pool import relink_media_asset
    return media_graph_command(p,'relink',lambda w:relink_media_asset(w,'src',p.media.path+'.new'))

@pytest.mark.parametrize('factory',[group,one,mask,key_batch,pip,paste,graph,relink])
def test_propose_before_live_write(shell,monkeypatch,factory):
    page,c=shell
    p=page.project
    with access(p):
        cmd=factory(p)
        keep=p.video_tracks[0].clips[2]
    base=c.client.request('studio_snapshot')
    monkeypatch.setattr(cmd,'redo',lambda:pytest.fail('speculative redo'))
    page.undo_stack.push(cmd)
    after=c.client.request('studio_snapshot')
    assert base!=after
    verify_export(p)
    page.undo_stack.undo()
    verify_export(p)
    assert c.client.request('studio_snapshot')==base
    page.undo_stack.redo()
    verify_export(p)
    assert c.client.request('studio_snapshot')==after
    if factory not in (paste,graph,relink):
        with access(p):
            assert p.video_tracks[0].clips[2] is keep

def test_whole_stale_gesture_rejected(shell):
    page,c=shell
    p=page.project
    with access(p):
        stale,other=group(p),one(p)
    page.undo_stack.push(other)
    head=c.head
    with pytest.raises(ValueError):
        page.undo_stack.push(stale)
    assert c.head==head and page.undo_stack.count()==1
    verify_export(p)
