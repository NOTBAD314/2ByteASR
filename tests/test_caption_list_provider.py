"""Search paging, stable IDs, field updates and rejected revision replies."""
from types import SimpleNamespace as NS
import json
import random
import pytest

from twobyteasr.projects.studio_project import StudioCue
from twobyteasr.timeline.caption_interval_tree import CaptionTree
from twobyteasr.studio import caption_list_provider as provider
from twobyteasr.studio.published_caption_edit import TableRows


def tree(n):
    return CaptionTree.capture([StudioCue(f'k{i}', i*100, i*100+80, '臺灣字幕')
                                for i in reversed(range(n))])


@pytest.mark.parametrize("n", [0,1,255,256,257,2049])
def test_seek_by_rank_and_id(n):
    src=tree(n)
    rand=random.Random(71)
    for bits in [0,(1<<n)-1,rand.getrandbits(n)]:
        mask=provider.RankMask(src,bits)
        selected=[i for i in range(n) if (bits>>i)&1]
        assert list(mask.ranks(0))==selected
        assert len(mask)==len(selected)
        rows=TableRows(mask)
        for j in range(0,len(selected),13):
            r=rows.record(j)
            assert r.id==f'k{selected[j]}'
            assert mask.row_number(r.id)==j
            assert mask.starts_before(r.start_ms)==j
        assert len(rows.pages)<=8
        assert mask.get_by_id('unknown') is None
        with pytest.raises(IndexError):
            mask.at_rank(len(selected))


def test_text_change_and_lazy_suffix():
    src=tree(100)
    old=NS(tree=src)
    model=NS(query='字幕',text_layer='original',review_anchor_id='',matches_query=lambda c:'字幕' in c.text)
    result=provider.QueryRoot(old,provider.RankMask(src,(1<<100)-1))
    modified=CaptionTree.capture([StudioCue(f'k{i}',i*100,i*100+80,'別字' if i==2 else '字幕') for i in range(100)])
    next_root=NS(tree=modified)
    view=result.move_fields(model,next_root,{'k2'})
    assert len(view)==99 and view.at_rank(2).id=='k3'
    cut=CaptionTree.capture([StudioCue(f'k{i}',(i-(i>1))*100,(i-(i>1))*100+80,'別字' if i==2 else '字幕')
                             for i in range(100) if i!=1])
    root=NS(tree=cut,native_previous_tree_id=id(modified),native_translate=(200,-100),
            native_removed={'k1'},native_modified=set(),native_inserted=set())
    view=result.move(model,root)
    assert len(view)==98 and view.at_rank(1).id=='k3'
    assert view.at_rank(1).start_ms==200


def test_stale_reply_never_replaces_current_list(monkeypatch):
    from twobyteasr.projects import unified_document
    source=NS(tree=tree(3))
    model=NS(project=NS(render_settings={'_cue_domain':'timeline'},speakers=[]),
             text_layer='original',query='原:示例',review_anchor_id='')
    client=NS(revision=2,request=lambda *a,**kw:dict(revision=1,head='base',total=3,offset=0,size=3,bits='07',verify=[]))
    session=NS(client=client,head='base',broken=False,_suspect=False)
    monkeypatch.setattr(provider,'published_root',lambda _:source)
    monkeypatch.setattr(unified_document,'attached',lambda _:session)
    assert provider._scan(model,source) is None


def test_read_only_worker_query(tmp_path):
    from twobyteasr.studio.document_client import DocumentClient, executable
    if not executable().is_file():
        pytest.skip('build the matching rust-document worker')
    path=tmp_path/'worker.json'
    n=32771
    cues=[dict(id=f'c{i}',start_ms=i*100,end_ms=i*100+85,text='臺灣，長句。'*8+'hello',
               speaker_id='A',style_id='s') for i in reversed(range(n))]
    path.write_text(json.dumps(dict(schema_version=1,project_id='p',media={'path':'test.mp4','duration_ms':n*100},
                    speakers=[{'id':'A','name':'張'}],styles=[{'id':'s'}],cues=cues,
                    studio_state={},generation_metadata={'translations':{'c4':'Bonjour'}}),ensure_ascii=False),encoding='utf8')
    with DocumentClient(path) as doc:
        before=doc.request('studio_bind',head='base')
        def read(term,layer='original',offset=0,smart=True,head='base'):
            r=doc.request('studio_list_query',head=head,offset=offset,text=term,smart=smart,layer=layer,names={'A':'張'})
            assert r['total']==n and len(r['bits'])<=8192
            return int.from_bytes(bytes.fromhex(r['bits']),'little')
        assert read('hello',smart=False).bit_count()==32768
        assert read('hello',offset=32768)==7
        assert read('長句 hello').bit_count()==32768
        assert read('Bonjour','translation')==16
        assert read('張','speaker').bit_count()==32768
        assert read('hello臺灣','pair',32768)==3
        if provider.sys.platform=='win32':
            assert read('台湾 长句').bit_count()==32768
        with pytest.raises(RuntimeError,match='stale'):
            read('hello',head='stale')
        assert doc.request('studio_status')==before


@pytest.mark.parametrize("bad", [
    {"bits": "zz"}, {"bits": "ff"}, {"bits": ""}, {"verify": [-1]}, {"verify": [3]}, {"verify": [True]},
    {"head": "earlier"}, {"offset": 1}, {"total": 2}, {"size": 5}])
def test_broken_rank_reply_never_drives_a_selection_or_a_replace(monkeypatch, bad):
    from twobyteasr.projects import unified_document
    source = NS(tree=tree(3))
    model = NS(project=NS(render_settings={'_cue_domain':'timeline'},speakers=[]),
               text_layer='original',query='needle',review_anchor_id='')
    reply = dict(revision=2,head='base',total=3,offset=0,size=3,bits='07',verify=[])
    reply.update(bad)
    client = NS(revision=2,request=lambda *a,**kw:reply)
    owner = NS(client=client,head='base',broken=False,_suspect=False)
    monkeypatch.setattr(provider,'published_root',lambda _:source)
    monkeypatch.setattr(unified_document,'attached',lambda _:owner)
    monkeypatch.setattr(provider,'parse',lambda *args: ('original','needle',True))
    assert provider._scan(model,source) is None


def test_repeated_queries_are_capped_and_not_cross_revision(monkeypatch):
    from types import SimpleNamespace as NS
    from twobyteasr.projects import unified_document
    from twobyteasr.studio import caption_list_provider as provider
    tree=CaptionTree.capture([StudioCue("a",0,100,"abc")])
    root=NS(tree=tree)
    model=NS(project=NS(render_settings={'_cue_domain':'timeline'},speakers=[]),
             text_layer='original',query='原:abc',review_anchor_id='')
    calls=[]
    def request(*a,**kw):
        calls.append(kw['text'])
        return dict(revision=client.revision,head='base',total=1,offset=0,size=1,bits='01',verify=[])
    client=NS(revision=2,request=request)
    session=NS(client=client,head='base',broken=False,_suspect=False)
    monkeypatch.setattr(provider,'published_root',lambda _:root)
    monkeypatch.setattr(unified_document,'attached',lambda _:session)
    for _ in range(100):
        assert len(provider._scan(model,root))==1
    assert len(calls)==1
    client.revision+=1
    provider._scan(model,root)
    assert len(calls)==2
    for i in range(20):
        model.query='原:'+str(i)
        provider._scan(model,root)
    assert len(model._query_results)==8
