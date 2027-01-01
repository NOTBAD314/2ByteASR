import pytest
from tests.test_unified_native_lifecycle import shell
from twobyteasr.timeline.studio_commands import (add_cue_command,delete_cues_command,merge_cues_command,
                                                 split_cue_command)
from twobyteasr.projects.studio_project import StudioCue
from twobyteasr.projects.unified_document import verify_export
from twobyteasr.projects.document_read import root_of
from twobyteasr.projects.save_ownership import access


@pytest.mark.parametrize('factory',[
    lambda p:add_cue_command(p,StudioCue('fresh',55900,56400,'A')),
    lambda p:delete_cues_command(p,['c4','c7']),
    lambda p:merge_cues_command(p,['c0','c1']),
    lambda p:split_cue_command(p,'c0',60200,'Li','ne 0')])
def test_structural_caption_admission(shell,monkeypatch,factory):
    page,session=shell
    p=page.project
    with access(p):cmd=factory(p)
    initial=root_of(p)
    expected=cmd.caption_roots[1]
    old=session.client.request('studio_snapshot')
    seen=[]
    real=session.commit
    def check(*args,**kw):
        assert root_of(p) is initial
        seen.append(True)
        return real(*args,**kw)
    monkeypatch.setattr(session,'commit',check)
    monkeypatch.setattr(cmd,'redo',lambda:pytest.fail('unadmitted edit'))
    page.undo_stack.push(cmd)
    assert root_of(p) is expected and seen==[True]
    verify_export(p)
    new=session.client.request('studio_snapshot')
    assert new!=old
    page.undo_stack.undo()
    assert session.client.request('studio_snapshot')==old
    verify_export(p)
    page.undo_stack.redo()
    assert session.client.request('studio_snapshot')==new
    verify_export(p)


def same_banks(p):
    """The two translation banks, read alone, and the state of the revision: as reading everything has them."""
    import marshal
    root=root_of(p)
    whole=root.field('generation_metadata')
    banks=root.translation_banks()
    if banks is not None:
        assert banks=={key:whole[key] for key in ('translations','translation_records') if key in whole}
    assert root._opened_state()==marshal.loads(root.base_state) if hasattr(root,'base_state') else True
    return banks


@pytest.mark.parametrize('op',['split','delete','merge'])
def test_translated_and_aligned_splices(shell,tmp_path,op):
    from tests.test_timing_proposal import payload,managed
    from twobyteasr.projects.studio_project import SubtitleProject,load_project,save_project_revision
    from twobyteasr.projects.studio_save import capture_manual_save
    from twobyteasr.studio.history_drawer_ui import HistoryStack
    from twobyteasr.projects.unified_document import bind,release
    from twobyteasr.subtitle_rules import subtitle_translation as st
    page,old=shell
    release(page.project)
    raw=payload()
    raw['studio_state'].pop('term_word_overrides')
    raw['generation_metadata']={'translations':{'c0':'one','c1':'two'},
        'translation_records':dict(st._empty_container(),records={
            'c0':st._record('one','Line 0',origin='manual'),
            'c1':st._record('two','Line 1',origin='manual')})}
    p=page.project=SubtitleProject.from_dict(raw)
    managed(p)
    page.undo_stack=HistoryStack(page)
    c=bind(p)
    original=c.client.request('studio_snapshot')
    cmd=(split_cue_command(p,'c0',60200,'Li','ne 0') if op=='split' else delete_cues_command(p,['c0']) if op=='delete'
         else merge_cues_command(p,['c0','c1']))
    page.undo_stack.push(cmd)
    verify_export(p)
    same_banks(p)
    new=c.client.request('studio_snapshot')
    assert new!=original
    path,_=save_project_revision(capture_manual_save(page,p,2),tmp_path/'saved.2byteproj',compact=True)
    disk=load_project(path,apply_annotations=False)
    try:
        bound=bind(disk)
        assert bound.head==c.head
        bound.checkout('root')
        assert bound.client.request('studio_snapshot')['cues']==original['cues']
    finally:
        release(disk)
    page.undo_stack.undo()
    verify_export(p)
    same_banks(p)
    assert c.client.request('studio_snapshot')==original
    page.undo_stack.redo()
    verify_export(p)
    same_banks(p)


def spread(raw):
    """Every fourth caption belongs to somebody who talks into the next one; the file is not in time order."""
    rows=raw['cues']
    for n in range(2,len(rows)-1,4):
        rows[n].update(speaker_id='S01',end_ms=rows[n+1]['start_ms']+120)
    raw['cues']=[*rows[20:],*rows[:20]]
    return raw


@pytest.mark.parametrize('op',['merge_before','merge_across','merge_after','delete','add','split'])
def test_a_document_with_overlaps_in_its_own_order_like_the_ordinary_commands(shell,monkeypatch,op):
    from tests.test_timing_proposal import payload,managed
    from twobyteasr.projects.studio_project import SubtitleProject
    from twobyteasr.studio.history_drawer_ui import HistoryStack
    from twobyteasr.studio import splice_proposal
    from twobyteasr.projects.unified_document import bind,release
    from twobyteasr.subtitle_rules import subtitle_translation as st
    page,_=shell
    release(page.project)
    raw=spread(payload())
    raw['studio_state'].pop('term_word_overrides')
    raw['generation_metadata']={'translations':{'c5':'five','c6':'six','c30':'other'},
        'translation_records':dict(st._empty_container(),records={
            key:st._record(text,f'Line {key[1:]}',origin='manual') for key,text in (('c5','five'),('c6','six'),('c30','other'))})}
    def make(p):
        return {'merge_before':lambda:merge_cues_command(p,['c5','c6']),
                'merge_across':lambda:merge_cues_command(p,['c6','c7']),
                'merge_after':lambda:merge_cues_command(p,['c7','c8']),
                'delete':lambda:delete_cues_command(p,['c7','c11']),
                'add':lambda:add_cue_command(p,StudioCue('fresh',p_time(p,'c6')-50,p_time(p,'c6')+400,'S00')),
                'split':lambda:split_cue_command(p,'c6',p_time(p,'c6')+200,'Li','ne 6')}[op]()
    def p_time(p,key):
        return next(c.start_ms for c in p.cues if c.id==key) if '_formal_owner' not in vars(p) else root_of(p).tree.get_by_id(key).start_ms
    plain=SubtitleProject.from_dict(raw)
    make(plain).redo()
    p=page.project=SubtitleProject.from_dict(raw)
    managed(p)
    page.undo_stack=HistoryStack(page)
    core=bind(p)
    original=core.client.request('studio_snapshot')
    asked=[]
    real=splice_proposal.prepare
    monkeypatch.setattr(splice_proposal,'prepare',lambda *a:asked.append(real(*a)) or asked[-1])
    page.undo_stack.push(make(p))
    assert asked and asked[-1] is not None                # the writer decides before the window shows it
    verify_export(p)
    root=root_of(p)
    order=[row.id for row in root.tree] if root.tree.original_order is None else list(root.tree.original_order)
    if op!='split':                                      # its new half has an ID of its own each time
        ours={c.id:c.to_dict() for c in map(root.tree.get_by_id,order)}
        theirs={c.id:c.to_dict() if hasattr(c,'to_dict') else dict(vars(c)) for c in plain.cues}
        assert ours.keys()==theirs.keys()
        for key,row in theirs.items():
            assert (ours[key]['start_ms'],ours[key]['end_ms'],ours[key]['text'])==(row['start_ms'],row['end_ms'],row['text']),key
        texts=plain.generation_metadata['translations']
        assert {key:root.translation_at(key) or '' for key in theirs}=={key:texts.get(key) or '' for key in theirs}
    assert not vars(p)['_formal_owner'].legacy
    after=core.client.request('studio_snapshot')
    page.undo_stack.undo()
    verify_export(p)
    assert core.client.request('studio_snapshot')==original
    page.undo_stack.redo()
    verify_export(p)
    assert core.client.request('studio_snapshot')==after
    assert not vars(p)['_formal_owner'].legacy


def test_the_check_reads_the_translations_without_the_other_metadata(shell,monkeypatch):
    from tests.test_timing_proposal import payload,managed
    from twobyteasr.projects.studio_project import SubtitleProject
    from twobyteasr.projects.studio_revisions import CaptionField
    from twobyteasr.studio.history_drawer_ui import HistoryStack
    from twobyteasr.projects.unified_document import bind,release
    from twobyteasr.subtitle_rules import subtitle_translation as st
    from twobyteasr.timeline import caption_revision
    page,_=shell
    release(page.project)
    raw=payload()
    raw['studio_state'].pop('term_word_overrides')
    raw['generation_metadata']={'heard':{'rows':[1]*50000},'translations':{'c0':'one'},
        'translation_records':dict(st._empty_container(),records={'c0':st._record('one','Line 0',origin='manual')})}
    p=page.project=SubtitleProject.from_dict(raw)
    managed(p)
    page.undo_stack=HistoryStack(page)
    bind(p)
    for step in (lambda:page.undo_stack.push(delete_cues_command(p,['c0'])),lambda:page.undo_stack.undo(),lambda:page.undo_stack.redo()):
        step()
        root=root_of(p)
        assert same_banks(p) is not None
        whole=[CaptionField(root,'generation_metadata',key).thaw() for key in ('translations','translation_records')]
        read=[]
        with monkeypatch.context() as m:
            real=caption_revision.marshal
            class Counted:
                dumps=staticmethod(real.dumps)
                @staticmethod
                def loads(data):
                    read.append(len(data))
                    return real.loads(data)
            m.setattr(caption_revision,'marshal',Counted)
            assert whole==[CaptionField(root,'generation_metadata',key).thaw() for key in ('translations','translation_records')]
        assert sum(read)<5000


def test_the_quality_check_gets_the_opened_document_once(shell):
    """Every edit makes a new view of the writer's document; its packet holds what differs, not the opened archive again."""
    import pickle
    from collections import OrderedDict
    from tests.test_timing_proposal import payload,managed
    from twobyteasr.projects.studio_project import SubtitleProject
    from twobyteasr.projects.unified_document import bind,release
    from twobyteasr.studio.history_drawer_ui import HistoryStack
    from twobyteasr.timeline import caption_revision_wire as wire
    page,_=shell
    release(page.project)
    raw=payload()
    raw['studio_state'].pop('term_word_overrides')
    raw['generation_metadata']={'heard':{'rows':list(range(50000))}}
    p=page.project=SubtitleProject.from_dict(raw)
    managed(p)
    page.undo_stack=HistoryStack(page)
    bind(p)
    def content(root):
        return ([row.to_dict() for row in root.tree],root.field('studio_state',history=False),
                root.field('generation_metadata'))
    names,sizes=OrderedDict(),[]
    wire._kept.clear()
    try:
        steps=(lambda:page.undo_stack.push(delete_cues_command(p,['c0'])),lambda:page.undo_stack.undo(),
               lambda:page.undo_stack.redo(),lambda:page.undo_stack.push(delete_cues_command(p,['c2'])))
        for step in steps:
            step()
            root=root_of(p)
            with wire.keeping(names),wire.qc_transport():
                packet=pickle.dumps(root)
            sizes.append(len(packet))
            assert content(pickle.loads(packet))==content(pickle.loads(pickle.dumps(root)))==content(root)
        assert max(sizes[1:])*5<sizes[0],sizes
        wire._kept.clear()                      # another process now: it must ask for the whole, not guess
        with wire.keeping(names),wire.qc_transport():
            packet=pickle.dumps(root)
        with pytest.raises(wire.MissingRoot):
            pickle.loads(packet)
    finally:
        wire._kept.clear()


def test_the_list_of_a_document_in_its_own_order_follows_edits_row_by_row(shell):
    """The list shows the order of time; it used to be built anew, twice through every caption, after each splice."""
    from PySide6.QtCore import QPersistentModelIndex
    from tests.test_timing_proposal import payload,managed
    from twobyteasr.projects.studio_project import SubtitleProject
    from twobyteasr.projects.unified_document import bind,release
    from twobyteasr.studio.history_drawer_ui import HistoryStack
    from twobyteasr.studio.published_caption_edit import install_table_root
    from twobyteasr.studio.studio_cue_table import CueTableModel
    page,_=shell
    release(page.project)
    raw=spread(payload())
    raw['studio_state'].pop('term_word_overrides')
    p=page.project=SubtitleProject.from_dict(raw)
    managed(p)
    page.undo_stack=HistoryStack(page)
    bind(p)
    assert root_of(p).tree.original_order is not None
    model=CueTableModel(p)
    seen=[]
    model.modelReset.connect(lambda:seen.append('reset'))
    model.rowsRemoved.connect(lambda _,a,b:seen.append(('gone',b-a+1)))
    model.rowsInserted.connect(lambda _,a,b:seen.append(('new',b-a+1)))
    held=QPersistentModelIndex(model.index(model.row_for_cue_id('c30'),0))
    def shown():
        root=root_of(p)
        rows=[model.cue_at(i) for i in range(model.rowCount())]
        assert [c.id for c in rows]==[r.id for r in root.tree.query_range(float('-inf'),float('inf'))]
        assert [c.start_ms for c in rows]==sorted(c.start_ms for c in rows)
        assert all(model.row_for_cue_id(c.id)==i for i,c in enumerate(rows))
        assert held.isValid() and held.row()==model.row_for_cue_id('c30')
    shown()
    for step in (lambda:page.undo_stack.push(delete_cues_command(p,['c7'])),lambda:page.undo_stack.undo(),
                 lambda:page.undo_stack.redo(),lambda:page.undo_stack.push(delete_cues_command(p,['c11','c12']))):
        step()
        assert install_table_root(model,root_of(p))
        shown()
    assert 'reset' not in seen and seen[:3]==[('gone',1),('new',1),('gone',1)],seen


def test_undoing_the_first_translation_reads_only_the_translations(shell,monkeypatch):
    from tests.test_timing_proposal import payload,managed
    from twobyteasr.projects.document_read import root_of as root_now
    from twobyteasr.projects.studio_project import SubtitleProject
    from twobyteasr.projects.unified_document import bind,release
    from twobyteasr.studio.history_drawer_ui import HistoryStack
    from twobyteasr.timeline.caption_revision import CaptionRevision
    from twobyteasr.studio.studio_bilingual import ManualTranslationCommand
    from twobyteasr.projects.document_read import read_cue_by_id
    page,_=shell
    release(page.project)
    raw=payload()
    raw['studio_state'].pop('term_word_overrides')
    raw['generation_metadata']={'heard':{'rows':list(range(50000))}}
    p=page.project=SubtitleProject.from_dict(raw)
    managed(p)
    page.undo_stack=HistoryStack(page)
    bind(p)
    real=CaptionRevision.field
    def field(self,name,**options):
        assert name!='generation_metadata','the whole metadata for two banks'
        return real(self,name,**options)
    page.undo_stack.push(ManualTranslationCommand(p,read_cue_by_id(p,'c3'),'three'))
    for step,text in ((page.undo_stack.undo,None),(page.undo_stack.redo,'three')):
        with monkeypatch.context() as m:
            m.setattr(CaptionRevision,'field',field)
            step()
        verify_export(p)
        assert root_now(p).translation_at('c3')==text


@pytest.mark.parametrize('op,typed_id', [('merge', 'c0'), ('merge', 'c1'), ('split', 'c0')])
def test_typed_words_follow_the_same_children_in_the_writer_page_and_reopened_file(
        shell, monkeypatch, tmp_path, op, typed_id):
    from twobyteasr.diagnostics.native_ownership import capabilities
    from twobyteasr.projects.document_read import read_value
    from twobyteasr.projects.studio_project import load_project, save_project_revision
    from twobyteasr.projects.studio_save import capture_manual_save
    from twobyteasr.projects.unified_document import bind, release
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand

    page, session = shell
    project, stack = page.project, page.undo_stack
    key = 'manual_caption_text'
    for cue_id, text in [('c7', 'keep this'), (typed_id, 'typed')]:
        stack.push(SetCueFieldsCommand(project, cue_id, {'text': text}, 'manual'))
    before = session.client.request('studio_snapshot')
    original = dict(read_value(project, 'studio_state', key))
    assert original == {typed_id: 'typed', 'c7': 'keep this'}
    assert before['studio_state'][key] == original
    root = root_of(project)
    with access(project):
        command = (merge_cues_command(project, ['c0', 'c1']) if op == 'merge' else
                   split_cue_command(project, 'c0', 60200, 'ty', 'ped'))
    assert command.hand_typed
    commits = capabilities(page)['accepted']['delta']
    submit = session.commit

    def inspect(head, target, records, *args):
        assert root_of(project) is root and read_value(project, 'studio_state', key) == original
        manual_paths = [path for path, *_ in records if path[:2] == ['studio_state', key]]
        assert manual_paths and all(len(path) == 3 and path[2] in command.ids for path in manual_paths)
        assert {path[2] for path in manual_paths} == set(command.hand_typed.after)
        assert all('c7' not in path for path in manual_paths)
        return submit(head, target, records, *args)

    with monkeypatch.context() as patch:
        patch.setattr(session, 'commit', inspect)
        stack.push(command)
    assert capabilities(page)['accepted']['delta'] == commits + 1
    actual = dict(read_value(project, 'studio_state', key))
    children = [root_of(project).tree[i] for i in range(1 if op == 'merge' else 2)]
    assert all(actual[cue.id] == cue.text for cue in children)
    assert actual['c7'] == 'keep this'
    if op == 'merge':
        assert 'typed' in children[0].text and children[0].text != 'typed'
    else:
        assert [cue.text for cue in children] == ['ty', 'ped']
    after = session.client.request('studio_snapshot')
    assert after['studio_state'][key] == actual
    verify_export(project)
    path, _ = save_project_revision(capture_manual_save(page, project, 4), tmp_path / 'merged.2byteproj', compact=True)
    disk = load_project(path, apply_annotations=False)
    try:
        assert read_value(disk, 'studio_state', key) == actual
        assert bind(disk).client.request('studio_snapshot')['studio_state'][key] == actual
    finally:
        release(disk)
    stack.undo()
    assert session.client.request('studio_snapshot') == before
    assert read_value(project, 'studio_state', key) == original
    stack.redo()
    assert session.client.request('studio_snapshot') == after
    assert read_value(project, 'studio_state', key) == actual
    assert not vars(project)['_formal_owner'].legacy


def test_refused_typed_merge_never_publishes_a_new_manual_entry(shell, monkeypatch):
    from twobyteasr.projects.document_read import read_value
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand

    page, session = shell
    p, stack = page.project, page.undo_stack
    stack.push(SetCueFieldsCommand(p, 'c0', {'text': 'hand typed'}, 'manual'))
    initial = root_of(p)
    before = session.client.request('studio_snapshot')
    count = stack.count()
    seen = []
    def refuse(head, target, records, *args):
        seen.extend(row for row in records if row[0][:2] == ['studio_state', 'manual_caption_text'])
        assert read_value(p, 'studio_state', 'manual_caption_text') == {'c0': 'hand typed'}
        raise ValueError('reject this splice')
    monkeypatch.setattr(session, 'commit', refuse)
    with pytest.raises(ValueError, match='reject this splice'):
        stack.push(merge_cues_command(p, ['c0', 'c1']))
    assert seen and stack.count() == count
    assert root_of(p) is initial
    assert session.client.request('studio_snapshot') == before
    assert read_value(p, 'studio_state', 'manual_caption_text') == {'c0': 'hand typed'}
