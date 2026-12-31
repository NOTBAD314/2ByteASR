"""Only synthetic data. Exercise manual provenance across multiple commands."""
import json
from types import SimpleNamespace as NS

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication
from twobyteasr.projects.studio_project import StudioSpeaker, StudioMedia, StudioCue, SubtitleProject, load_project, save_project
from twobyteasr.timeline.studio_commands import AssignSpeakerCommand, SetCueFieldsCommand, split_cue_command, merge_cues_command
from twobyteasr.timeline.caption_copy_command import capture_captions, PasteCaptionsCommand
from twobyteasr.projects.speaker_organization import speaker_edit_command, organization_command
from twobyteasr.studio.studio_bilingual import set_manual_translation
from twobyteasr.studio.studio_reasr import protected_reasr_ids
from twobyteasr.subtitle_rules import subtitle_translation as st

APP = QApplication.instance() or QApplication([])


def make():
    p = SubtitleProject(StudioMedia('', duration_ms=30000), speakers=[StudioSpeaker(k, k) for k in 'ABC'],
                        cues=[StudioCue(str(i), i*1200, i*1200+1000, t, 'A')
                              for i,t in enumerate(('甲乙','丙丁','戊己'))])
    p.validate()
    p.render_settings['_cue_domain'] = 'timeline'
    return p


def reply(p):
    s = st.translation_source(p)
    texts = {c.id:c.text for c in p.cues}
    r = st.TranslationResult(s.target_at_start,'lab','lab', project_instance=s.project_instance,
                             project_id=s.project_id, revisions=dict(s.revisions), baseline_records=dict(s.records),
                             target_at_start=s.target_at_start, requested=tuple(texts), sources=texts)
    for k,t in texts.items():
        r.translations[k] = st.TranslatedItem(k, 'machine', t, st.source_sha(t), '')
    return r


def answer(p):
    st.apply_translation_result(p,reply(p))
    return [p.generation_metadata.get('translations',{}).get(c.id,'') for c in p.cues]


def setup_chain(index):
    src,dst = make(),make()
    page = NS(project=src,session=NS(project=src,undo_stack=QUndoStack()))
    if index is not None:
        SetCueFieldsCommand(src,str(index),{'text':'手打'},'edit').redo()
    for c in src.cues:
        assert set_manual_translation(page,c.id,'first')
        assert set_manual_translation(page,c.id,'')
    payload = json.loads(json.dumps(capture_captions(src,['0','1','2'])))
    stack = QUndoStack()
    stack.push(PasteCaptionsCommand(dst,payload,6000))
    ids = [c.id for c in dst.cues[3:]]
    assert len(ids)==3
    stack.push(AssignSpeakerCommand(dst,ids,'B'))
    stack.push(speaker_edit_command(dst,{'B'},target='A'))
    stack.push(organization_command(dst,{'A'},'restore'))
    assert [c.speaker_id for c in dst.cues[3:]]==['B']*3
    return src,dst,stack,ids


def protected(p):
    return protected_reasr_ids(p,p.cues,())


def combine(p,stack,ids):
    stack.push(merge_cues_command(p,ids[:2]))
    stack.push(merge_cues_command(p,[ids[0],ids[2]]))
    assert len(p.cues)==4
    c=p.cues[-1]
    stack.push(split_cue_command(p,c.id,c.start_ms+1600,c.text[:3],c.text[3:]))
    assert len(p.cues)==5


@pytest.mark.parametrize('index',[0,1,2,None])
def test_chain(index,tmp_path):
    src,p,stack,ids=setup_chain(index)
    manual = index is not None
    orig = {ids[index]} if manual else set()
    assert protected(p)==orig
    combine(p,stack,ids)
    expected={c.id for c in p.cues[3:]} if manual else set()
    assert protected(p)==expected
    assert all(c.speaker_id=='B' for c in p.cues[3:])
    if manual:
        assert p.studio_state['manual_caption_text']=={c.id:c.text for c in p.cues[3:]}
    stack.setIndex(4)
    assert protected(p)==orig
    stack.setIndex(0)
    assert not protected(p) and len(p.cues)==3
    stack.setIndex(7)
    assert protected(p)==expected
    q=load_project(save_project(p,tmp_path/'after.2byteproj'))
    assert protected(q)==expected
    assert protected(src)==({str(index)} if manual else set())
    assert answer(q)==['machine']*3+['','']


def test_clear_only_after_reopen(tmp_path):
    src,p,stack,ids=setup_chain(1)
    combine(p,stack,ids)
    stack.undo()
    stack.redo()
    q=load_project(save_project(p,tmp_path/'again.2byteproj'))
    assert answer(q)==['machine']*3+['','']
    assert answer(src)==['']*3


def test_no_receipt_orphan_and_unrelated_manual_text(tmp_path):
    p=make()
    SetCueFieldsCommand(p,'1',{'text':'手打'},'type').redo()
    SetCueFieldsCommand(p,'2',{'text':'旁句'},'type').redo()
    before=dict(p.studio_state['manual_caption_text'])
    stack=QUndoStack()
    stack.push(merge_cues_command(p,['0','1']))
    assert protected(p)=={'0','2'}
    assert p.studio_state['manual_caption_text']=={'0':p.cues[0].text,'2':'旁句'}
    stack.undo()
    assert p.studio_state['manual_caption_text']==before
    stack.redo()
    q=load_project(save_project(p,tmp_path/'one.2byteproj'))
    assert protected(q)=={'0','2'}


def test_combined_history_and_reopen(tmp_path):
    from PySide6.QtWidgets import QWidget
    from twobyteasr.studio import history_drawer_ui as history
    src,p,previous,ids=setup_chain(1)
    host=QWidget()
    host.project=p
    stack=history.HistoryStack(host)
    combine(p,stack,ids)
    after=history.journal(p)['head']
    other=QWidget()
    other.project=q=load_project(save_project(p,tmp_path/'walk.2byteproj'))
    walker=history.HistoryStack(other)
    assert walker.checkout(history.ROOT)
    assert q.studio_state['manual_caption_text']=={ids[1]:'手打'}
    assert walker.checkout(after)
    assert q.studio_state['manual_caption_text']=={c.id:c.text for c in q.cues[3:]}
    assert answer(q)==['machine']*3+['','']


def test_three_at_once_and_reassign_after_split(tmp_path):
    src,p,stack,ids=setup_chain(2)
    stack.push(merge_cues_command(p,ids))
    row=p.cues[-1]
    assert protected(p)=={row.id}
    assert p.studio_state['manual_caption_text']=={row.id:row.text}
    stack.push(split_cue_command(p,row.id,row.start_ms+1500,row.text[:3],row.text[3:]))
    right=p.cues[-1].id
    stack.push(AssignSpeakerCommand(p,[right],'C'))
    stack.undo()
    assert p.cues[-1].speaker_id=='B'
    stack.redo()
    q=load_project(save_project(p,tmp_path/'moved.2byteproj'))
    assert q.cues[-1].speaker_id=='C'
    assert protected(q)=={row.id,right}
    assert answer(q)==['machine']*3+['','']
    assert protected(src)=={'2'}


def test_inflight_result_cannot_replace_a_new_clear(tmp_path):
    src,p,stack,ids=setup_chain(0)
    combine(p,stack,ids)
    page=NS(project=p,session=NS(project=p,undo_stack=stack))
    k=p.cues[-1].id
    assert set_manual_translation(page,k,'edited')
    pending=reply(p)
    assert set_manual_translation(page,k,'')
    stack.undo()
    assert p.generation_metadata['translations'][k]=='edited'
    stack.redo()
    st.apply_translation_result(p,pending)
    assert not p.generation_metadata['translations'].get(k)
    q=load_project(save_project(p,tmp_path/'pending.2byteproj'))
    assert q.generation_metadata[st.RECORDS_KEY]['records'][k]['cleared']
    assert answer(q)==['machine']*3+['','']
    assert answer(src)==['']*3
