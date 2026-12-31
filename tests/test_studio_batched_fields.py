"""The Rust writer accepts or rejects the whole gesture before Qt publishes."""
import pytest
from tests.test_unified_native_lifecycle import shell
from twobyteasr.projects.document_read import read_cue_by_id
from twobyteasr.projects.unified_document import verify_export,bind,release
from twobyteasr.projects.studio_project import save_project_revision,load_project
from twobyteasr.projects.save_ownership import bind_studio_reader
from twobyteasr.studio.native_intent import FieldCursor
from twobyteasr.timeline.studio_commands import (
    BatchReplaceTextCommand,SetCuePresentationCommand,SetCuesPresentationCommand)
from twobyteasr.timeline.studio_media_commands import AudioMasterCommand
from twobyteasr.timeline.studio_media_commands import MediaPoolAssetsCommand, MediaGraphCommand
from twobyteasr.timeline.audio_keyframes import edit_keyframe_command,Keyframe
from twobyteasr.timeline.clip_gain import clip_gains_command
from copy import deepcopy
from twobyteasr.studio.studio_speaker_roles import SetSpeakerRolesCommand
from twobyteasr.studio.studio_punctuation import SetPunctuationStyleCommand
from twobyteasr.subtitle_rules.punctuation_style import MODE_NONE


def no_apply():
    raise AssertionError('Python command should not mutate the document')


def batch(p):
    return BatchReplaceTextCommand(p,{'c5':'updated','c19':'also updated'})


def change_style(p):
    c=read_cue_by_id(p,'c7')
    return SetCuesPresentationCommand(p,['c7','c20'], style_id=c.style_id, effect_id=c.effect_id,
                                      appearance_override={'font_size':45},text='test')


def single(p):
    return SetCuePresentationCommand(p,'c1',cue_changes={'appearance_override':{'font_size':46}},text='size')


def geometry(p):
    tracks=deepcopy(p.video_tracks)
    tracks[0].clips[1].transform.scale_x=1.3
    return MediaGraphCommand(p,p.media_pool,tracks,p.audio_tracks,p.av_track_groups,'scale')


def catalog(p):
    assets=deepcopy(p.media_pool)
    assets[0].display_name='renamed'
    return MediaPoolAssetsCommand(p,assets)


@pytest.mark.parametrize('factory',[batch,change_style,single,geometry,catalog,
                         lambda p:clip_gains_command(p,{('A1','a0'):-4.0}),
                         lambda p:edit_keyframe_command(p,'A1',point=Keyframe(300,-3)),
                         lambda p:AudioMasterCommand(p,'V1'),
                         lambda p:SetSpeakerRolesCommand(p,{'roles':{}},'role'),
                         lambda p:SetPunctuationStyleCommand(p,MODE_NONE)])
def test_fields_without_provisional_writes(shell, tmp_path, factory,monkeypatch):
    page,core=shell
    p,stack=page.project,page.undo_stack
    before=core.client.request('studio_snapshot')
    cmd=factory(p)
    monkeypatch.setattr(cmd,'redo',no_apply)
    monkeypatch.setattr(cmd,'undo',no_apply)
    stack.push(cmd)
    assert isinstance(stack.command(0),FieldCursor)
    after=core.client.request('studio_snapshot')
    assert after!=before
    verify_export(p)
    stack.undo()
    assert core.client.request('studio_snapshot')==before
    verify_export(p)
    stack.redo()
    assert core.client.request('studio_snapshot')==after
    verify_export(p)
    from twobyteasr.projects.studio_save import capture_manual_save
    assert not vars(p)['_formal_owner'].legacy
    path,_=save_project_revision(capture_manual_save(page,p,3),tmp_path/'change.2byteproj',compact=True)
    copy=load_project(path,apply_annotations=False)
    bind_studio_reader(copy)
    try:
        other=bind(copy)
        assert other.head==core.head
        verify_export(copy)
        other.checkout('root')
        assert other.client.request('studio_snapshot')['cues']==before['cues']
    finally:
        release(copy)


def test_stale_sibling_refuses_entire_batch(shell):
    page,core=shell
    p=page.project
    earlier=batch(p)
    page.undo_stack.push(BatchReplaceTextCommand(p,{'c19':'branch'}))
    head=core.head
    with pytest.raises(ValueError,match='字幕已变化'):
        page.undo_stack.push(earlier)
    assert core.head==head and read_cue_by_id(p,'c5').text=='Line 5'
    assert core.client.request('get',id='cue:c19')['text']=='branch'


@pytest.mark.parametrize('case',['empty','mixed','gap','tag'])
def test_review_and_bin_receipt_stays_current(shell,monkeypatch,case,tmp_path):
    from types import SimpleNamespace
    from scripts.verify_document_matched import fixture
    from twobyteasr.projects.save_ownership import own_loaded_project
    from twobyteasr.projects.studio_save import capture_manual_save
    from twobyteasr.projects.studio_project import SubtitleProject
    from twobyteasr.studio.history_drawer_ui import HistoryStack
    from twobyteasr.timeline.speech_gap_commands import ConfirmNoSpeechCommand,KEY as coverage
    from twobyteasr.timeline.language_review_commands import ConfirmMixedLanguageCommand,KEY as languages
    from twobyteasr.exports.export_issues_ui import ConfirmEmptySourceCommand
    from twobyteasr.studio.studio_media_pool_ui import StudioMediaPoolPanel
    page,old=shell
    release(page.project)
    data=fixture(tmp_path/'source.mp4',50,3)
    data['cues'][0].update(original_text='former',text='')
    data['generation_metadata']={
        coverage:{'gaps':[dict(id='gap',start=.2,end=.4)],'identity':'a','duration':100},
        languages:{'observed_ranges':[dict(id='region',reason='language_guard_pending')]}
    }
    p=page.project=SubtitleProject.from_dict(data)
    own_loaded_project(p)
    bind_studio_reader(p)
    stack=page.undo_stack=HistoryStack(page)
    core=bind(p)
    before=core.client.request('studio_snapshot')
    if case=='tag':
        class Capture:
            def push(self,cmd):
                monkeypatch.setattr(cmd,'redo',no_apply)
                stack.push(cmd)
        ui=SimpleNamespace(page=SimpleNamespace(project=p,undo_stack=Capture()))
        StudioMediaPoolPanel.organize(ui,'tags','src',['test'])
    else:
        cmd={'empty':lambda:ConfirmEmptySourceCommand(p,'c0'),
             'gap':lambda:ConfirmNoSpeechCommand(p,['gap']),
             'mixed':lambda:ConfirmMixedLanguageCommand(p,'region')}[case]()
        monkeypatch.setattr(cmd,'redo',no_apply)
        stack.push(cmd)
    assert core.head!='root'
    saved=core.client.request('studio_snapshot')
    assert saved['cues']==before['cues'] and saved!=before
    verify_export(p)
    stack.undo()
    verify_export(p)
    assert core.client.request('studio_snapshot')==before
    stack.redo()
    verify_export(p)
    path,_=save_project_revision(capture_manual_save(page,p,3),tmp_path/'review.2byteproj',compact=True)
    copy=load_project(path,apply_annotations=False)
    bind_studio_reader(copy)
    try:
        owner=bind(copy)
        assert owner.head==core.head
        verify_export(copy)
    finally:
        release(copy)
