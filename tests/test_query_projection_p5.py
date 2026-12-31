"""Query acceptance against full recomputation, with an independent order/interval oracle."""
from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
import json
from types import SimpleNamespace as NS

import pytest

from scripts.verify_document_matched import fixture
from twobyteasr.projects.unified_document import _anchor
from twobyteasr.studio.document_client import DocumentClient, executable


def movie(n=1027):
    data = fixture("synthetic.mp4", n, 3)
    data['speakers'].append({"id":"B","name":"Guest"})
    for i,c in enumerate(data["cues"]):
        # Markers include overlaps, equal starts and ends, and duration order inversions.
        start = 60000 + i//5*40
        c.update(start_ms=start,end_ms=start+(260 if i%5==0 else 120),speaker_id='B' if i%3 else 'S00',
                 text=f'臺灣字幕第{i}行',original_text=f'臺灣字幕第{i}行',evidence_refs=[f'e{i}'])
    data['cues'].reverse()
    data['asr_evidence']={'e0': {'start_ms':60000, 'end_ms':60260, 'text':'臺灣字幕第0行'}}
    return data


@contextmanager
def worker(tmp_path, monkeypatch, data, indexed=True):
    if not executable().is_file():
        pytest.skip("requires the built TWOBYTE_DOCUMENT_EXE")
    monkeypatch.setenv('TWOBYTE_SUBTITLE_INDEX',str(int(indexed)))
    path=tmp_path/'test.2byteproj'
    raw=json.dumps(data,ensure_ascii=False).encode()
    path.write_bytes(raw)
    with DocumentClient(path) as client:
        client.request('studio_bind',head='root')
        yield client
    assert path.read_bytes()==raw


def query(c,head,term,layer='original',**extra):
    return c.request('studio_list_query',head=head,offset=0,text=term,smart=False,
                     layer=layer,names={'B':'Guest','S00':'Narrator'},**extra)


def hits(r):
    return int.from_bytes(bytes.fromhex(r['bits']),'little')


def oracle(client, head, rows):
    """No session snapshot, cache, or production sort/filter prepares the answers."""
    chronological=sorted(rows,key=lambda r:(r['start_ms'],r['end_ms'],r['id']))
    def record(i):
        r=chronological[i]
        return (i,r['id'],r['start_ms'],r['end_ms'],r['speaker_id'],r['text'])
    def shown(items):
        return [(x['index'],x['id'],x['start'],x['end'],x['track'],x['text']) for x in items]
    for start in (0,253,len(rows)//2,len(rows)-3,len(rows)+1):
        assert shown(client.request('page',offset=start,limit=19))==[
            record(i) for i in range(start,min(start+19,len(rows)))]
    for a,b in [(58000,58040),(59999,60001),(60000,60180),(60120,60121),(60259,60260),
                (60260,60260),(65000,65360),(98000,100000)]:
        indexes=[i for i,x in enumerate(chronological)
                 if a<b and x['start_ms']<b and x['end_ms']>a]
        assert shown(client.request('range',start=a,end=b))==[record(i) for i in indexes]
        assert shown(client.request('range',start=a,end=b,track='B'))==[
            record(i) for i in indexes if chronological[i]['speaker_id']=='B']
        at=client.request('playback',at=a)['cue']
        assert sorted(x['id'] for x in at)==sorted(
            x['id'] for x in rows if x['start_ms']<=a<x['end_ms'])
    for text in ('字幕','第49','手改','guest','no match'):
        r=query(client,head,text)
        want=sum(1<<i for i,c in enumerate(chronological) if text in c['text'].casefold()
                 or text=='guest' and c['speaker_id']=='B')
        assert r['total']==len(rows) and hits(r)==want
    snapshot=client.request('studio_snapshot')
    assert snapshot['asr_evidence']==movie(1)['asr_evidence']
    assert [x['id'] for x in snapshot['cues']]==[x['id'] for x in rows]


def cut(client,key='cut'):
    return client.request('studio_native',parent='root',target=key,
                          command=dict(op='ripple',start=0,end=2000))


@pytest.mark.parametrize('indexed',[False,True])
def test_full_projection_on_cut_undo_branch_and_reorder(tmp_path,monkeypatch,indexed):
    data=movie()
    rows=data['cues']
    with worker(tmp_path,monkeypatch,data,indexed) as c:
        oracle(c,'root',rows)
        cut(c)
        changed=sorted([dict(r,start_ms=r['start_ms']-2000,end_ms=r['end_ms']-2000)
                        for r in rows],key=lambda r:(r['start_ms'],r['end_ms'],r['id']))
        oracle(c,'cut',changed)
        assert c.request('page',kind='video',limit=1)[0]['source']==2000
        c.request('studio_checkout',parent='cut',target='root')
        oracle(c,'root',rows)
        assert c.request('page',kind='video',limit=1)[0]['source']==0
        edited=deepcopy(rows)
        edited[0]['text']='手改'
        c.request('studio_edit',parent='root',target='other',
                  targets=[['cues',0,rows[0]['id']]],
                  delta=[[['cues',0,'text'],[rows[0]['text']],['手改']]])
        oracle(c,'other',edited)
        c.request('studio_checkout',parent='other',target='cut')
        oracle(c,'cut',changed)
        c.request('studio_checkout',parent='cut',target='other')
        oracle(c,'other',edited)
        with pytest.raises(RuntimeError,match='stale'):
            query(c,'cut','字幕')
        with pytest.raises(RuntimeError,match='stale'):
            c.request('page',revision=1,limit=1)


def test_restore_cannot_reuse_previous_content_at_same_revision(tmp_path,monkeypatch):
    data=movie(31)
    staged=deepcopy(data)
    staged['cues']=staged['cues'][1:]
    with worker(tmp_path,monkeypatch,data) as c:
        assert query(c,'root','字幕')['total']==31
        assert len(c.request('range',start=0,end=90000))==31
        c.request('studio_restore',anchor=_anchor('root',json.dumps(staged).encode()),
                  path_edges=[],accepted=True)
        assert c.revision==0
        assert query(c,'root','字幕')['total']==30
        oracle(c,'root',staged['cues'])


def test_search_uses_existing_index_and_avoids_bilingual_rescan(tmp_path,monkeypatch):
    data=movie(128)
    data['generation_metadata']={'translations':{r['id']:'English 字幕 テスト' for r in data['cues']}}
    with worker(tmp_path,monkeypatch,data) as c:
        r=query(c,'root','english','bilingual')
        assert hits(r)==(1<<128)-1
        assert r['verify']==[]
        assert c.request('studio_indexes')['builds']==1
        cut(c)
        assert hits(query(c,'cut','english','bilingual'))==(1<<128)-1
        assert c.request('studio_indexes')['builds']==1


def test_pinned_order_negotiation_only_on_direct_reverse(tmp_path,monkeypatch):
    data=movie()
    with worker(tmp_path,monkeypatch,data) as c:
        cut(c)
        # A wrong pin cannot suppress the authoritative order.
        plain=c.request('studio_checkout',parent='cut',target='root',known_order='elsewhere')
        assert plain['patch']['order']==[r['id'] for r in data['cues']]
        c.request('studio_checkout',parent='root',target='cut')
        fast=c.request('studio_checkout',parent='cut',target='root',known_order='root')
        assert fast['patch'].get('order_from')=='root'
        assert 'order' not in fast['patch']
        oracle(c,'root',data['cues'])


def test_rejected_edit_does_not_advance_filter(tmp_path,monkeypatch):
    data=movie(56)
    data['studio_state']['locked_speakers']=['B']
    with worker(tmp_path,monkeypatch,data) as c:
        prior=query(c,'root','字幕')
        with pytest.raises(RuntimeError,match='locked'):
            c.request('studio_edit',parent='root',target='forbidden',
                      delta=[[['cues',0,'text'],[data['cues'][0]['text']],['手改']]])
        assert c.revision==0
        assert hits(query(c,'root','字幕'))==hits(prior)
        assert not hits(query(c,'root','手改'))


@pytest.mark.parametrize('failure',['unavailable','replaced','changed_owner','new_project'])
def test_provider_never_publishes_a_foreign_page(failure,monkeypatch):
    from twobyteasr.studio import caption_list_provider as provider
    from twobyteasr.projects import unified_document
    project=NS(render_settings={'_cue_domain':'timeline'},speakers=[])
    model=NS(project=project,text_layer='original',query='原:字',review_anchor_id='')
    root=NS(tree=['a','b'])
    owner=NS(head='h',broken=False,_suspect=False)
    bound=[owner]
    def request(*a,**kw):
        if failure=='unavailable':
            raise RuntimeError('read refused')
        if failure=='replaced':
            owner.client=NS(revision=1)
        if failure=='changed_owner':
            bound[0]=NS(client=owner.client,head='h',broken=False,_suspect=False)
        if failure=='new_project':
            model.project=NS(render_settings={'_cue_domain':'timeline'},speakers=[])
        return dict(total=2,offset=0,size=2,head='h',revision=1,bits='03',verify=[])
    owner.client=NS(revision=1,request=request)
    monkeypatch.setattr(unified_document,'attached',lambda _:bound[0])
    monkeypatch.setattr(provider,'published_root',lambda _:root)
    assert provider._scan(model,root) is None


def test_recovery_epoch_and_same_head_cache_ownership(monkeypatch):
    from twobyteasr.studio import caption_list_provider as provider
    from twobyteasr.projects import unified_document
    model=NS(project=NS(render_settings={'_cue_domain':'timeline'},speakers=[]),
             text_layer='original',query='原:字',review_anchor_id='')
    root=NS(tree=['a','b'])
    def request(*a,**kw):
        return dict(total=2,offset=0,size=2,head='h',revision=0,
                    bits='01' if client.query_epoch==1 else '02',verify=[])
    client=NS(revision=0,query_epoch=1,request=request,lost=False)
    owner=NS(client=client,head='h',broken=False,_suspect=False)
    monkeypatch.setattr(unified_document,'attached',lambda _:owner)
    monkeypatch.setattr(provider,'published_root',lambda _:root)
    assert provider._scan(model,root).bits==1
    client.query_epoch+=1
    assert provider._scan(model,root).bits==2
    client.lost=True
    assert provider._scan(model,root) is None


def test_same_size_translation_and_ties_require_exact_clock_order(tmp_path,monkeypatch):
    data=movie(16)
    data['generation_metadata']={'translations':{'c0':'Hello! World','c1':'Mixed 片假名 テスト','c2':'Straße'}}
    with worker(tmp_path,monkeypatch,data) as client:
        order=sorted(data['cues'],key=lambda c:(c['start_ms'],c['end_ms'],c['id']))
        reply=query(client,'root','mixed','bilingual')
        assert [c['id'] for i,c in enumerate(order) if hits(reply)>>i&1]==['c1']
        assert {order[i]['id'] for i in reply['verify']}=={'c0','c2'}
        # Even with a duplicate timestamp the tracked lane skip is in filtered order.
        expected=[(i,c['id']) for i,c in enumerate(order) if c['speaker_id']=='S00'][1:4]
        assert [(r['index'],r['id']) for r in client.request('page',track='S00',offset=1,limit=3)]==expected


def test_pin_not_reused_on_other_branch_or_other_client(monkeypatch):
    import weakref
    from twobyteasr.projects import accepted_caption_order as pin
    from twobyteasr.projects.save_ownership import bind_studio_reader, own_loaded_project
    from twobyteasr.projects.studio_project import SubtitleProject
    from twobyteasr.projects.document_read import published_root
    from twobyteasr.timeline.native_projection import _caption_view
    monkeypatch.setenv('TWOBYTE_QUERY_PIN','1')
    monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO','1')
    data=movie(20)
    data['studio_state']['caption_timeline']=dict(version=1,instances={})
    data.pop('asr_evidence')
    for row in data['cues']:
        row.pop('evidence_refs')
    project=SubtitleProject.from_dict(data)
    own_loaded_project(project)
    bind_studio_reader(project)
    root=published_root(project)
    names=root.identities()
    client=NS(revision=0,query_epoch=1)
    session=NS(client=client,head='root',_suspect=False,_project_ref=weakref.ref(project))
    held,hint=pin.prepare(session,'studio_native',dict(command={'op':'ripple'},parent='root',target='a'))
    assert hint is None and held.ids is root.tree.original_order
    assert held.identities is names
    client._accepted_order=held
    session.head='a'
    client.revision=1
    assert pin.prepare(session,'studio_checkout',dict(parent='a',target='root'))[1]=='root'
    assert pin.prepare(session,'studio_checkout',dict(parent='a',target='other'))[1] is None
    assert pin.prepare(session,'studio_checkout',dict(parent='a',target='root',route=[]))[1] is None
    client.revision=2
    session.head='root'
    patch={'reverse':True,'order_from':'root'}
    result={'head':'root','revision':2}
    assert pin.received(session,project,result,patch) is held
    with pytest.raises(ValueError):
        pin.received(session,object(),result,patch)
    with pytest.raises(ValueError):
        pin.received(session,project,dict(result,revision=1),patch)
    client.query_epoch+=1
    with pytest.raises(ValueError):
        pin.received(session,project,result,patch)
    session.client=NS(revision=2,query_epoch=1)
    with pytest.raises(ValueError):
        pin.received(session,project,result,patch)
    # The restored projection must contain the right file order, payloads and exact
    # identities without walking or reconstructing all caption objects.
    after,count=_caption_view(root,{},(2000,-2000))
    assert count==20
    chronological=tuple(sorted(names,key=lambda pair: (
        root.tree.get_by_id(pair[0]).start_ms,root.tree.get_by_id(pair[0]).end_ms,pair[0])))
    assert chronological!=names and after.identities()==chronological
    restored,count=_caption_view(after,{},(0,2000),dict(patch,_accepted_order=held))
    assert restored.tree.original_order is held.ids
    assert restored.identities() is names
    assert list(restored.tree)==list(root.tree)
    # After a real reader consumed the chronological IDs, a direct reverse
    # followed by another ripple need not re-enumerate that projection.
    from twobyteasr.timeline.managed_caption_fields import with_rows
    from twobyteasr.projects.studio_project import StudioCue
    key=chronological[0][0]
    row=restored.tree.get_by_id(key)
    text_only=with_rows(restored,[StudioCue(**dict(row.to_dict(),text="new"))])
    reordered=with_rows(restored,[StudioCue(**dict(row.to_dict(),start_ms=90000,end_ms=90100))])
    for source,want in ((restored,chronological),(text_only,chronological),
                        (reordered,chronological[1:]+chronological[:1])):
        again,_=_caption_view(source,{},(2000,-2000))
        if source is not reordered:
            assert again.known('_identities')==want
        assert again.identities()==want
    with pytest.raises(ValueError):
        _caption_view(after,{},(0,2000),patch)


def test_small_splice_rebinds_lookup_without_rebuilding(tmp_path,monkeypatch):
    data=movie(600)
    # Deliberately work on the first FILE row, not time rank zero.
    first=data['cues'][0]
    second=dict(first,id='new',start_ms=first['start_ms']+60,text='乙')
    block=[dict(first,end_ms=second['start_ms'],text='甲'),second]
    with worker(tmp_path,monkeypatch,data) as client:
        oracle(client,'root',data['cues'])
        client.request('studio_edit',parent='root',target='split',
                       delta=[[['cues'],[first],block,0]])
        oracle(client,'split',block+data['cues'][1:])
        client.request('studio_edit',parent='split',target='join',
                       delta=[[['cues'],block,[first],0]])
        oracle(client,'join',data['cues'])
        client.request('studio_checkout',parent='join',target='split')
        oracle(client,'split',block+data['cues'][1:])
        client.request('studio_checkout',parent='split',target='root')
        oracle(client,'root',data['cues'])
        # Reorder only in payload, same IDs, same total, different chronological ranks.
        moved=dict(first,start_ms=55555,end_ms=55566)
        client.request('studio_edit',parent='root',target='moved',
                       delta=[[['cues'],[first],[moved],0]])
        oracle(client,'moved',[moved]+data['cues'][1:])
        assert client.request('studio_indexes')['builds']==1


def test_group_replacement_must_not_keep_a_partial_order(tmp_path,monkeypatch):
    data=movie(400)
    restored=[dict(r,id='new-'+r['id'],start_ms=r['start_ms']+2500,end_ms=r['end_ms']+2500)
              for r in data['cues']]
    with worker(tmp_path,monkeypatch,data) as client:
        oracle(client,'root',data['cues'])
        client.request('studio_edit',parent='root',target='wide',
                       delta=[[['cues'],data['cues'],restored,0]])
        oracle(client,'wide',restored)
        client.request('studio_checkout',parent='wide',target='root')
        oracle(client,'root',data['cues'])


@pytest.mark.parametrize('already_present',[False,True])
def test_manual_map_presence_after_checkout_and_branch(tmp_path,monkeypatch,already_present):
    data=movie(12)
    if already_present:
        data['studio_state']['manual_caption_text']={}
    with worker(tmp_path,monkeypatch,data) as c:
        def type_word(parent,target,index,expected):
            key=f'c{index}'
            reply=c.request('studio_native',parent=parent,target=target,
                command=dict(op='manual_text',id='cue:'+key,text='手改'+target,
                             original=f'臺灣字幕第{index}行',epoch=0))
            _,before,after=reply['patch']['rows'][0]
            assert before['_manual_container'] is expected
            assert after['_manual_container'] is True
            assert after['_manual']=='手改'+target
        type_word('root','first',1,already_present)
        type_word('first','second',2,True)
        c.request('studio_checkout',parent='second',target='first')
        assert c.request('studio_snapshot')['studio_state']['manual_caption_text']=={'c1':'手改first'}
        answer=c.request('studio_checkout',parent='first',target='root')
        assert answer['patch']['rows'][0][2]['_manual_container'] is already_present
        assert ('manual_caption_text' in c.request('studio_snapshot')['studio_state'])==already_present
        type_word('root','branch',3,already_present)
        c.request('studio_checkout',parent='branch',target='second')
        assert c.request('studio_snapshot')['studio_state']['manual_caption_text']=={
            'c1':'手改first','c2':'手改second'}

@pytest.mark.parametrize("lanes", [1, 3, 12])
def test_identity_projection_does_not_thaw_shifted_payloads(monkeypatch,lanes):
    from dataclasses import replace
    from twobyteasr.timeline.caption_interval_tree import CaptionTree
    from twobyteasr.projects.studio_project import StudioCue
    from twobyteasr.projects.studio_revisions import RenderCueDTO
    rows=[RenderCueDTO.capture(StudioCue(f"j{i}", i//4*60, i//4*60+90+(i%5), "test",
                                        speaker_id=f"S{i%lanes}")) for i in range(1700)]
    base=CaptionTree.capture(reversed(rows))
    assert base.original_order is not None
    # Stagger lanes and leave one stationary. Reorder one row, remove two,
    # and check order again independently of every production iterator.
    shifted=base.open_gap(720,37,{"S2"})
    changed=replace(rows[8],start_ms=9990,end_ms=10031,speaker_id="S0")
    result=shifted.with_visible_rows({"j8","j64","j65"},[changed])
    expected=[replace(c,start_ms=c.start_ms+37,end_ms=c.end_ms+37)
              if c.start_ms>=720 and c.speaker_id!="S2" else c for c in rows]
    expected=[r for r in expected if r.id not in ("j8","j64","j65")]+[changed]
    expected.sort(key=lambda r:(r.start_ms,r.end_ms,r.id))
    def no_thaw(*a):
        raise AssertionError("a shifted caption was materialized for its ID")
    monkeypatch.setattr(RenderCueDTO,"with_interval",no_thaw)
    assert result.identities_in_order()==tuple((r.id,r.speaker_id) for r in expected)
    assert base.identities_in_order()==tuple((r.id,r.speaker_id) for r in reversed(rows))


@pytest.mark.parametrize('case', ['phrase', 'translation', 'offline', 'offline_smart', 'punctuation'])
def test_literal_matches_full_display_projection_without_thawing(tmp_path, monkeypatch, case):
    """Raw inputs are not the oracle: use the existing displayed-text policy."""
    from PySide6.QtWidgets import QApplication
    from twobyteasr.projects import unified_document
    from twobyteasr.projects.document_read import published_root
    from twobyteasr.projects.save_ownership import bind_studio_reader, own_loaded_project
    from twobyteasr.projects.studio_project import SubtitleProject, StudioCue
    from twobyteasr.studio.studio_cue_table import CueTableModel
    from twobyteasr.studio.caption_list_provider import RankMask
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO','1')
    monkeypatch.setenv('TWOBYTE_LIST_QUERY','1')
    data = movie(260)
    data.pop('asr_evidence')
    data['studio_state']['caption_timeline']=dict(version=1,instances={})
    translations={}
    for i,row in enumerate(data['cues']):
        row.pop('evidence_refs')
        row['text']=row['original_text']=f'臺灣，玩家！第{i}場'
        if i%3:
            translations[row['id']]=f'Final Quest {i}！ 日本語'
    data['generation_metadata']={'translations': translations}
    project=SubtitleProject.from_dict(deepcopy(data))
    own_loaded_project(project)
    bind_studio_reader(project)
    root=published_root(project)
    assert root is not None
    with worker(tmp_path,monkeypatch,data) as client:
        owner=NS(head='root',client=client,broken=False,_suspect=False)
        monkeypatch.setattr(unified_document,'attached',lambda _:owner)
        model=CueTableModel(project)
        model.set_text_layer('translation' if case=='translation' else 'bilingual', explicit=True)
        query_text={'phrase':'Final Quest', 'punctuation':'玩家','translation':'Quest',
                    'offline':'第7場','offline_smart':'~台湾 玩家'}[case]
        model.query=query_text
        ordered=sorted(data['cues'],key=lambda r:(r['start_ms'],r['end_ms'],r['id']))
        wanted=[row['id'] for row in ordered if model.matches_query(StudioCue(**row))]
        assert wanted
        calls=[]
        ask=client.request
        def request(op,**kw):
            if case.startswith('offline'):
                raise RuntimeError('unavailable')
            result=ask(op,**kw)
            calls.append(result)
            return result
        monkeypatch.setattr(client,'request',request)
        model.set_query(query_text)
        assert [model.record_at(j).id for j in range(model.rowCount())]==wanted
        assert isinstance(model._view_cues.tree,RankMask)
        if not case.startswith('offline'):
            assert calls and not calls[0]['verify']
        assert app is QApplication.instance()


@pytest.mark.parametrize("lanes", [1, 4])
def test_leaf_stream_matches_frozen_journal_and_order_after_shifts(monkeypatch, tmp_path, lanes):
    from dataclasses import replace
    from twobyteasr.timeline import caption_interval_tree as intervals
    from twobyteasr.projects.studio_project import StudioCue
    from twobyteasr.projects.studio_revisions import RenderCueDTO
    from twobyteasr.projects.timing_ranges import encode_range

    rows = [RenderCueDTO.capture(StudioCue(
        f"j{i}", 50*(i//3), 50*(i//3)+100+i%9, "翻譯測試\n0123456789"*3,
        speaker_id=f"S{i%lanes}")) for i in range(1200)]
    original = intervals.CaptionTree.capture(reversed(rows))
    before = original.open_gap(450, 72, {"S2"}).open_gap(6000, 37, {"S1"})
    after = before.open_gap(1000, 101, ())
    expected = []
    for row in rows:
        jump = 72 if row.start_ms >= 450 and row.speaker_id != "S2" else 0
        if row.start_ms + jump >= 6000 and row.speaker_id != "S1":
            jump += 37
        expected.append(replace(row, start_ms=row.start_ms+jump, end_ms=row.end_ms+jump))
    expected.sort(key=lambda r: (r.start_ms, r.end_ms, r.id))
    batch = NS(ids=NS(before=before, after=after), stamp=123, revision=7, action="gap")
    root = NS(native_removed=set(), native_inserted=set(), native_modified=set(),
              native_translate=[1000, 101])
    # Full reads should visit only leaf blocks. Partial queries are allowed
    # to descend through the interval cursor.
    def no_window(*args):
        raise AssertionError("full read went through the interval cursor")
    monkeypatch.setattr(intervals, "_walk", no_window)
    assert list(original) == list(reversed(rows))
    assert list(before) == expected
    expected_seed = {c.id: [c.start_ms, c.end_ms, c.text[:24]] for c in expected}
    # encode_range produces a fragment. The writer appends the destination
    # field and line ending when the project path becomes available.
    from collections import deque
    from twobyteasr.projects import timing_journal
    target = tmp_path / "sample.jsonl"
    monkeypatch.setattr(timing_journal, "journal_path", lambda path: target)
    writer = NS(_pending=deque([(None, encode_range(batch, root, True))]))
    timing_journal.TimingJournal._persist(writer, "test.2byteproj")
    record = json.loads(target.read_bytes())
    assert record["project"] == "test.2byteproj"
    assert record["seed"] == expected_seed
    assert list(record["seed"]) == list(expected_seed)
    assert {k: [a, b, s[:24]] for k, a, b, s in before.timing_rows()} == expected_seed
    assert list(intervals.CaptionTree.capture([])) == []


@pytest.mark.parametrize("manual_first", [False, True])
def test_splice_then_first_keystroke_preserves_container_and_reverses(
        tmp_path, monkeypatch, manual_first):
    data = movie(175)
    first = data['cues'][0]
    left = dict(first, end_ms=first['start_ms']+40, text='甲')
    right = dict(first, id='split-extra', start_ms=left['end_ms'], text='乙')
    with worker(tmp_path, monkeypatch, data) as client:
        def type_on(parent, target, index):
            return client.request('studio_native', parent=parent, target=target,
                command=dict(op='manual_text', id=f'cue:c{index}', text=f'校改{index}',
                             original=f'臺灣字幕第{index}行', epoch=0))

        head = 'root'
        if manual_first:
            type_on('root', 'word', 3)
            head = 'word'
        before = client.request('studio_snapshot')
        client.request('studio_edit', parent=head, target='split',
                       delta=[[['cues'], [first], [left, right], 0]])
        split = client.request('studio_snapshot')
        reply = type_on('split', 'typed', 4)
        _, old, new = reply['patch']['rows'][0]
        assert old['_manual_container'] is manual_first
        assert new['_manual_container'] and new['_manual'] == '校改4'
        typed = client.request('studio_snapshot')
        expected = {'c4': '校改4'}
        if manual_first:
            expected['c3'] = '校改3'
        assert typed['studio_state']['manual_caption_text'] == expected
        for source, target, want in [('typed', 'split', split), ('split', head, before),
                                     (head, 'split', split), ('split', 'typed', typed)]:
            client.request('studio_checkout', parent=source, target=target)
            assert client.request('studio_snapshot') == want


def test_pair_membership_swap_invalidates_previous_persistent_index(monkeypatch):
    """Two following lines change. Neither is itself in the results."""
    from PySide6.QtCore import QPersistentModelIndex
    from PySide6.QtWidgets import QApplication
    from twobyteasr.projects.studio_project import StudioCue
    from twobyteasr.projects.studio_revisions import RenderCueDTO
    from twobyteasr.studio import caption_list_provider as provider
    from twobyteasr.studio.published_caption_edit import install_table_root
    from twobyteasr.studio.studio_cue_table import CueTableModel
    from twobyteasr.timeline.caption_interval_tree import CaptionTree

    app = QApplication.instance() or QApplication([])
    def root_for(phrases):
        rows = [RenderCueDTO.capture(StudioCue(f"r{i}", i*100, i*100+50, text))
                for i, text in enumerate(phrases)]
        return NS(tree=CaptionTree.capture(rows), parent=None)
    first = root_for(["甲", "乙", "甲", "丙"])
    second = root_for(["甲", "丙", "甲", "乙"])
    project = NS()
    live = [first]
    model = CueTableModel()
    model.project, model.query, model.text_layer = project, "跨:甲乙", "original"
    monkeypatch.setenv("TWOBYTE_LIST_QUERY", "1")
    monkeypatch.setattr(provider, "published_root", lambda _: live[0])
    monkeypatch.setattr(provider, "_scan", lambda model, root: None)
    assert provider.install_query(model, first)
    assert model.rowCount() == 1 and model.record_at(0).id == "r0"
    old = QPersistentModelIndex(model.index(0, 0))
    assert old.isValid()
    reset, changed = [], []
    model.modelReset.connect(lambda: reset.append(True))
    model.layoutChanged.connect(lambda *args: changed.append(True))
    for source, target, key in [(first, second, "r2"), (second, first, "r0")]:
        assert live[0] is source
        idx = QPersistentModelIndex(model.index(0, 0))
        live[0] = target
        ids = frozenset({"r1", "r3"})
        assert install_table_root(model, target, ids=ids)
        assert model.rowCount() == 1 and model.record_at(0).id == key
        assert not idx.isValid(), "the old selected result now addresses a different subtitle"
    assert len(changed) == 2 and not reset and not old.isValid()
    assert app is QApplication.instance()


@pytest.mark.parametrize("needle", ["譯:target", "target"])
def test_translation_of_source_refreshes_only_inheriting_instances(monkeypatch, needle):
    from PySide6.QtGui import QUndoStack
    from PySide6.QtWidgets import QApplication
    from twobyteasr.projects.document_read import published_root
    from twobyteasr.projects.save_ownership import own_loaded_project, bind_studio_reader
    from twobyteasr.projects.studio_project import SubtitleProject
    from twobyteasr.studio.published_caption_edit import install_table_root
    from twobyteasr.studio.studio_bilingual import set_manual_translation
    from twobyteasr.studio.studio_cue_table import CueTableModel

    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv("TWOBYTE_LIST_QUERY", "1")
    monkeypatch.setenv("TWOBYTE_UNIFIED_STUDIO", "1")
    data = movie(50)
    data.pop("asr_evidence")
    for row in data["cues"]:
        row.pop("evidence_refs")
        if row["id"] in ("c2", "c3"):
            row["id"] = "c1#" + row["id"]
    data["studio_state"]["caption_timeline"] = dict(version=1, instances={})
    data["generation_metadata"] = {"translations": {"c1": "old", "c1#c3": "own"}}
    project = SubtitleProject.from_dict(data)
    own_loaded_project(project)
    bind_studio_reader(project)
    model = CueTableModel(project)
    model.set_text_layer("bilingual", explicit=True)
    full = CueTableModel(project)
    full.set_text_layer("bilingual", explicit=True)
    invalidated = set()
    full.dataChanged.connect(lambda a, b, *args: invalidated.update(
        full.record_at(i).id for i in range(a.row(), b.row()+1)))
    model.set_query(needle)
    assert model.rowCount() == 0
    stack = QUndoStack()
    page = NS(project=project, session=NS(project=project, undo_stack=stack))
    def check(want):
        root = published_root(project)
        assert root is not None
        invalidated.clear()
        assert install_table_root(full, root, ids=frozenset({"c1"}))
        assert {"c1", "c1#c2"} <= invalidated and "c4" not in invalidated
        assert install_table_root(model, root, ids=frozenset({"c1"}))
        assert [model.record_at(i).id for i in range(model.rowCount())] == want
        assert model.row_for_cue_id("c1#c3") < 0
    assert set_manual_translation(page, "c1", "target")
    check(["c1", "c1#c2"])
    stack.undo()
    check([])
    stack.redo()
    check(["c1", "c1#c2"])
    assert app is QApplication.instance()


def test_untranslated_uses_sparse_text_bank_without_visiting_each_record(monkeypatch):
    import marshal
    from twobyteasr.projects.document_read import published_root
    from twobyteasr.projects.save_ownership import own_loaded_project, bind_studio_reader
    from twobyteasr.projects.studio_project import SubtitleProject
    from twobyteasr.timeline.caption_revision import CaptionRevision, editable
    from twobyteasr.timeline.managed_caption_fields import with_rows

    monkeypatch.setenv("TWOBYTE_UNIFIED_STUDIO", "1")
    data = movie(410)
    data.pop("asr_evidence")
    for row in data["cues"]:
        row.pop("evidence_refs")
        if row["id"] in ("c2", "c3", "c4", "c5"):
            row["id"] = "c1#" + row["id"]
    bank = {"c1": "text", "c1#c3": "own", "c1#c4": "", "c1#c5": None,
            "c6": "", "c7": "active", "not-in-film": "unused"}
    data["generation_metadata"] = {"translations": bank}
    data["studio_state"]["caption_timeline"] = dict(version=1, instances={})
    project = SubtitleProject.from_dict(data)
    own_loaded_project(project)
    bind_studio_reader(project)
    root = published_root(project)
    assert root is not None
    original = CaptionRevision.translation_at
    calls = []
    def count(*args, **kwargs):
        calls.append(1)
        return original(*args, **kwargs)
    monkeypatch.setattr(CaptionRevision, "translation_at", count)
    def check(revision, values):
        def actual(key):
            value = values.get(key)
            return value if value is not None else values.get(key.split("#")[0])
        want = {row["id"] for row in data["cues"] if not actual(row["id"])}
        unseen = revision.untranslated()
        assert unseen == want and revision.untranslated() is unseen

    check(root, bank)
    updated = {"c1": "", "c7": None, "c9": "added"}
    changed = with_rows(root, [editable(root.tree.get_by_id(key)) for key in updated],
                        translations=marshal.dumps((updated, {}, None), 4))
    check(changed, {**bank, **updated})
    check(root, bank)
    assert len(calls) <= 2*len(updated)
    # A removed override can inherit. An explicitly empty value cannot.
    switch = {"c1#c4": None, "c1#c5": ""}
    child = with_rows(root, [editable(root.tree.get_by_id(key)) for key in switch],
                      translations=marshal.dumps((switch, {}, None), 4))
    check(child, {**bank, **switch})
    assert "c1#c4" not in child.untranslated() and "c1#c5" in child.untranslated()


def test_display_page_matches_casefolded_fields_and_boundaries(tmp_path, monkeypatch):
    """Compare all membership bits to the UI, including exceptional spellings."""
    from PySide6.QtWidgets import QApplication
    from twobyteasr.projects import unified_document
    from twobyteasr.projects.save_ownership import own_loaded_project, bind_studio_reader
    from twobyteasr.projects.studio_project import SubtitleProject, StudioCue
    from twobyteasr.studio.studio_cue_table import CueTableModel
    from twobyteasr.studio.caption_list_provider import RankMask

    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv("TWOBYTE_LIST_QUERY", "1")
    monkeypatch.setenv("TWOBYTE_UNIFIED_STUDIO", "1")
    data = movie(36)
    data.pop("asr_evidence")
    data["studio_state"]["caption_timeline"] = dict(version=1, instances={})
    original = ["玩家！你好", "ＡＢＣ", "The DOG", "甲？乙", "İstanbul", "👋🏽 English",
                "URL https://example.com/a?b=1", "a\nb", "tag.2", "Straße", "한글", "「Test」"]
    texts = ["English caption #7 • テスト", "ßeta", "HELLO！world", "日本語 01", "one two", ""]
    bank = {}
    for i, row in enumerate(data["cues"]):
        row.pop("evidence_refs")
        row["text"] = row["original_text"] = original[i % len(original)]
        if i % 4 == 1:
            row["id"] = "c35#" + row["id"]
        if i % 4 != 1:
            bank[row["id"]] = texts[i % len(texts)]
    data["generation_metadata"] = {"translations": bank}
    project = SubtitleProject.from_dict(deepcopy(data))
    own_loaded_project(project)
    bind_studio_reader(project)
    ordered = sorted([StudioCue(**r) for r in data["cues"]], key=lambda c: (c.start_ms, c.end_ms, c.id))
    with worker(tmp_path, monkeypatch, data) as client:
        session = NS(head="root", client=client, broken=False, _suspect=False)
        monkeypatch.setattr(unified_document, "attached", lambda _: session)
        model = CueTableModel(project)
        terms = ["玩家 你好", "甲 乙", "English caption", "caption #7 •", "甲？乙", "i\u0307st",
                 "dog", "TEST", "Ｓ", "abc", "a\nb", "StraSSe", "한글", "hello world",
                 "s00", "👋🏽", "test」 B", "靜", "URL https://", "one two one",
                 "テスト English", "玩家！你好 B", "乙 甲", "s00 ", "b guest", "01  日本語"]
        for layer in ("original", "translation", "bilingual"):
            model.set_text_layer(layer, explicit=True)
            for text in terms:
                model.query = text
                want = [c.id for c in ordered if model.matches_query(c)]
                model.set_query(text)
                assert isinstance(model._view_cues.tree, RankMask)
                assert [model.record_at(i).id for i in range(model.rowCount())] == want, (layer, text)
    assert app is QApplication.instance()


@pytest.mark.parametrize("change", ["epoch", "query", "scope", "status", "head", "root", "owner"])
def test_reentrant_display_validation_cannot_publish_the_last_stale_page(monkeypatch, change):
    from twobyteasr.projects import unified_document
    from twobyteasr.projects.studio_project import StudioCue
    from twobyteasr.studio import caption_list_provider as provider
    from twobyteasr.timeline.caption_interval_tree import CaptionTree
    source = CaptionTree.capture([StudioCue("k", 0, 200, "Straße")])
    root = NS(tree=source)
    model = NS(project=NS(render_settings={'_cue_domain': 'timeline'}, speakers=[]),
               text_layer="original", query="strasse", review_anchor_id="",
               scope_ids=None, filter_status="all")
    def request(*a, **kw):
        return dict(total=1, offset=0, size=1, head='h', revision=1,
                    bits="00", verify=[0], literal_display=True)
    client = NS(revision=1, query_epoch=1, request=request, lost=False)
    owner = NS(client=client, head="h", broken=False, _suspect=False)
    live, bound = [root], [owner]
    monkeypatch.setattr(unified_document, "attached", lambda _: bound[0])
    monkeypatch.setattr(provider, "published_root", lambda _: live[0])
    def verify(cue):
        assert cue.id == "k"
        if change == "epoch":
            client.query_epoch += 1
        if change == "query":
            model.query = "else"
        if change == "scope":
            model.scope_ids = ()
        if change == "status":
            model.filter_status = "priority"
        if change == "head":
            owner.head = "next"
        if change == "root":
            live[0] = NS(tree=source)
        if change == "owner":
            bound[0] = None
        return True
    model.matches_query = verify
    assert provider._scan(model, root) is None
    assert not model._query_results
    if change in ("scope", "status"):
        assert provider._local_mask(model, root) is None
