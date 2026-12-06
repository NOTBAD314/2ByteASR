from types import SimpleNamespace

from PySide6.QtCore import QPersistentModelIndex,Qt
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.document_read import read_cues
from twobyteasr.projects.save_ownership import bind_studio_reader
from twobyteasr.projects.studio_project import StudioCue,StudioMedia,SubtitleProject,save_project,load_project
from twobyteasr.projects.studio_runtime_state import state_for
from twobyteasr.projects.studio_save import capture_manual_save
from twobyteasr.studio.published_caption_edit import install_table_root
from twobyteasr.studio.studio_cue_table import CueTableModel
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
from twobyteasr.timeline.studio_commands import split_cue_command

APP=QApplication.instance() or QApplication([])


def opened(path):
    p=SubtitleProject(StudioMedia('sample.mp4',duration_ms=125000),cues=[
        StudioCue(str(i),i*1000,i*1000+900,('字幕' if i%2 else '对白')+str(i)) for i in range(125)])
    p.render_settings['_cue_domain']='timeline'
    p.generation_metadata.update(translations={str(i):'译文'+str(i) for i in range(125)},opaque={'nested':['a']})
    p.validate()
    from twobyteasr.timeline.studio_edit_sequence import sequence_of
    p.video_tracks[0].locked=False;sequence_of(p).video_track_locked=False
    p=load_project(save_project(p,path))
    bind_studio_reader(p)
    return p


def test_filtered_and_unfiltered_indexes_survive_root_switch(tmp_path):
    p=opened(tmp_path/'filter.2byteproj')
    model=CueTableModel(p);model.set_query('字幕')
    runtime=state_for(p)
    resets=[];model.modelReset.connect(lambda:resets.append(True))
    def update(d):
        assert install_table_root(model,d.caption_revision)
    runtime.subscribe(update)
    shown=lambda:[model.cue_at(i).id for i in range(model.rowCount())]
    start=shown()
    index=QPersistentModelIndex(model.index(model.row_for_cue_id('101'),3))
    cmd=ripple_ranges_command(p,[(10000,35000)])
    assert getattr(cmd,'caption_roots',None) is not None
    cmd.redo()
    assert not runtime.subscriber_errors,runtime.subscriber_errors
    assert index.isValid() and index.data(Qt.ItemDataRole.UserRole)=='101'
    assert shown()==[str(i) for i in range(125) if i%2 and not 10<=i<35]
    cmd.undo();assert shown()==start and index.data(Qt.ItemDataRole.UserRole)=='101'
    model.set_query('');resets.clear()
    cmd.redo();assert model.rowCount()==100
    split=split_cue_command(p,'3',3440,'字','幕3')
    split.redo();assert model.rowCount()==101
    split.undo();assert model.rowCount()==100
    assert not resets and not runtime.subscriber_errors
    assert vars(p)['_formal_owner'].cue_borrows==0


def test_retained_metadata_and_explicit_legacy_cue_loan(tmp_path):
    p=opened(tmp_path/'leased.2byteproj')
    store=p._prepared_open[4]
    page=SimpleNamespace(_revision_store=store)
    def snap():return capture_manual_save(page,p,state_for(p).revision)
    held=p.generation_metadata['opaque']['nested']
    first=snap();held.append('b');second=snap()
    assert first.to_payload()['generation_metadata']['opaque']['nested']==['a']
    assert second.to_payload()['generation_metadata']['opaque']['nested']==['a','b']
    assert first.content_token is not second.content_token and second.content_token is snap().content_token
    assert read_cues(p)[0].text=='对白0'
    p.studio_state['scratch']='one';snap();del p.studio_state['scratch'];snap();p.studio_state['scratch']='one'
    assert snap().to_payload()['studio_state']['scratch']=='one'
    row=p.cues[0];assert vars(p)['_formal_owner'].legacy
    row.text='保留';row.start_ms=12;row.end_ms=777
    final=snap()
    assert final.content_token is None and final.cues[0].text=='保留'
    assert (final.cues[0].start_ms,final.cues[0].end_ms)==(12,777)


def test_local_interval_rebind_save_undo_preserves_words_and_entity(tmp_path):
    from twobyteasr.timeline.managed_caption_splice import prepare_intervals
    from twobyteasr.projects.studio_runtime_state import state_for
    p=opened(tmp_path/'fixture.2byteproj'); runtime=state_for(p)
    epochs=dict(runtime.entity_epochs)
    command=prepare_intervals(p,{'2':(2100,2900,'S00')},'调整字幕时间',None)
    assert command is not None
    command.redo()
    assert [(r.start_ms,r.end_ms) for r in read_cues(p) if r.id=='2']==[(2100,2900)]
    assert runtime.entity_epochs==epochs
    command.undo()
    assert [(r.start_ms,r.end_ms) for r in read_cues(p) if r.id=='2']==[(2000,2900)]
    command.redo()
    copy=load_project(save_project(p,tmp_path/'adjusted.2byteproj'))
    assert [(r.start_ms,r.end_ms) for r in read_cues(copy) if r.id=='2']==[(2100,2900)]


def test_same_rank_edits_publish_only_changed_row_and_crossings_remap(tmp_path):
    from twobyteasr.timeline.managed_caption_splice import prepare_intervals
    p=opened(tmp_path/'ordering.2byteproj'); model=CueTableModel(p)
    runtime=state_for(p)
    runtime.subscribe(lambda d: install_table_root(model,d.caption_revision))
    layouts=[];changes=[]
    model.layoutChanged.connect(lambda *a:layouts.append(True))
    model.dataChanged.connect(lambda a,b,*_:changes.append((a.row(),b.row())))
    idx=QPersistentModelIndex(model.index(2,3))
    first=prepare_intervals(p,{'2':(2060,2880,'S00')},'裁剪',None)
    first.redo();first.undo();first.redo()
    assert idx.isValid() and idx.row()==2 and changes==[(2,2)]*3 and not layouts
    cross=prepare_intervals(p,{'2':(620,680,'S00')},'移动',None)
    # This crosses an occupied cue, requiring the overlap reconciliation fallback.
    assert cross is None
    # Move into the clear gap before row one. Persistent identity travels with it.
    cross=prepare_intervals(p,{'2':(930,990,'S00')},'移动',None)
    assert cross is not None
    cross.redo()
    assert idx.isValid() and idx.row()==1 and model.cue_at(1).id=='2' and layouts
    cross.undo()
    assert idx.row()==2 and model.cue_at(2).id=='2'
