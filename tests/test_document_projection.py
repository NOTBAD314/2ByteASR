"""Rendering, portable backup and imported history must not become second writers."""
from pathlib import Path
import json
import os
import time
import pytest

from twobyteasr.studio.document_client import DocumentClient, executable, native_file


@pytest.fixture
def source(tmp_path):
    if not executable().is_file():
        pytest.skip("Document worker required")
    file = tmp_path / "舊工程.2byteproj"
    graph = dict(head="first", nodes={
        "first": dict(label="文字",parent="root",delta=[[["cues",0,"text"],["old"],["hello"]]]),
        "second": dict(label="另一條分支",parent="root",delta=[[["cues",0,"text"],["old"],["world"]]]),
        "splice": dict(label="另一句",parent="second",delta=[[["cues"],[],[dict(
            id="b",start_ms=280,end_ms=410,text="next")],1]])
    })
    file.write_text(json.dumps(dict(schema_version=1,media={},studio_state={"editor_branch_journal_v1":graph},
        cues=[dict(id="a",text="hello",start_ms=0,end_ms=200,custom={"k":17})])),encoding="utf8")
    return file


def wait(fn):
    end=time.monotonic()+10
    while time.monotonic()<end:
        result=fn()
        if result is not None:
            return result
        time.sleep(.005)
    raise AssertionError("background job timed out")


def test_branch_projection_validates_and_never_mutates_current(source):
    old_bytes = source.read_bytes()
    with DocumentClient(source) as c:
        c.edit(op="text", id="cue:a", text="unsaved")
        response=c.request("audit_legacy")
        assert response["nodes"]==3 and response["states"]==4 and response["replayed_edges"]==6
        assert c.request("imported_history")["head"]=="first"
        other=source.with_name("branch.2byteproj")
        c.request("checkout_copy",id="splice",path=other)
        assert c.revision==1 and c.request("get",id="cue:a")["text"]=="unsaved"
        with DocumentClient(other) as b:
            assert b.request("imported_history")["head"]=="splice"
            assert [r["text"] for r in b.request("page")]==["world","next"]
        assert source.read_bytes()==old_bytes


def test_bad_precondition_never_replaces_a_row_or_creates_a_file(source):
    doc=json.loads(source.read_bytes())
    doc["cues"][0]["text"]="not the recorded value"
    source.write_text(json.dumps(doc))
    with DocumentClient(source) as c:
        dest=source.with_name("forbidden.2byteproj")
        with pytest.raises(RuntimeError,match="conflict"):
            c.request("checkout_copy",id="root",path=dest)
        assert not dest.exists()
        assert c.request("get",id="cue:a")["text"]=="not the recorded value"


def test_reversible_but_unopenable_node_is_not_reported_healthy(source):
    data=json.loads(source.read_bytes())
    data["studio_state"]["editor_branch_journal_v1"]["nodes"]["bad"]={
        "parent":"root","delta":[[["cues",0,"end_ms"],[200],[0]]]}
    source.write_text(json.dumps(data))
    with DocumentClient(source) as c:
        with pytest.raises(RuntimeError,match="invalid state bad"):
            c.request("audit_legacy")
        assert c.request("get",id="cue:a")["end"]==200


def test_render_is_revision_pinned(source):
    with DocumentClient(source) as c:
        path=source.with_name("render.json")
        c.edit(op="text",id="cue:a",text="frozen")
        assert c.request("start_render",path=path)==1
        c.edit(op="text",id="cue:a",text="newer")
        assert wait(lambda:c.request("poll_render"))["revision"]==1
        snap=json.loads(path.read_bytes())
        assert snap["_render_snapshot_only"] and snap["cues"][0]["text"]=="frozen"
        from twobyteasr.studio.document_window import _prepare_render_cues
        from twobyteasr.projects.studio_project import StudioCue
        with pytest.raises(RuntimeError):
            _prepare_render_cues(snap, lambda n: False)
        assert snap["cues"][0]["custom"] == {"k":17}
        _prepare_render_cues(snap, lambda n: n == 1)
        assert StudioCue(**snap["cues"][0]).text == "frozen"
        assert json.loads(path.read_bytes())["cues"][0]["custom"] == {"k":17}
        assert c.request("get",id="cue:a")["text"]=="newer"
        assert "editor_branch_journal_v1" not in snap["studio_state"]
        with pytest.raises(RuntimeError):
            DocumentClient(path)
        with pytest.raises(RuntimeError):
            c.request("render",path=source.with_name("render.2byteproj"))


def test_checkpoint_is_verified_without_changing_active_path(source):
    native=source.with_name("main.2byteproj")
    backup=source.with_name("checkpoint.2byteproj")
    with DocumentClient(source) as c:
        c.save(native)
        assert native_file(native)
        c.edit(op="text",id="cue:a",text="backup")
        c.start_checkpoint(backup)
        c.edit(op="text",id="cue:a",text="next")
        receipt=wait(c.poll_save)
        assert receipt["checkpoint"] and receipt["saved_revision"]==1
        assert c.path==native and c.revision==2 and c.saved_revision==0
        c.save()
    data=bytearray(native.read_bytes())
    data[30]^=1
    native.write_bytes(data)
    with pytest.raises(RuntimeError):
        DocumentClient(native)
    with DocumentClient(backup) as c:
        assert c.request("get",id="cue:a")["text"]=="backup"
        c.undo()
        assert c.request("get",id="cue:a")["text"]=="hello"


def test_timing_shift_rejects_broken_word_evidence(source):
    d=json.loads(source.read_bytes())
    d['studio_state']['caption_timeline']={'instances':{'a':{'words':[{'start_ms':1}]}}}
    source.write_text(json.dumps(d))
    with DocumentClient(source) as c:
        with pytest.raises(RuntimeError):
            c.edit(op='move', ids=['cue:a'], by=50)
        assert c.revision==0


def test_repeated_text_does_not_serialize_unchanged_blob(source):
    data=json.loads(source.read_bytes())
    data['cues'][0]['opaque']=os.urandom(32*1024).hex()
    source.write_text(json.dumps(data))
    dest=source.with_name('reused.2byteproj')
    with DocumentClient(source) as c:
        c.save(dest)
        for i in range(120):
            c.edit(op='text',id='cue:a',text=str(i))
        save=c.save()
        assert save["growth"] < 16384
    with DocumentClient(dest) as c:
        assert c.request("stats")["live_bytes"] < 2*1024*1024
        assert c.request('get',id='cue:a')['text']=='119'
        c.undo()
        assert c.request('get',id='cue:a')['text']=='118'


def test_partial_move_cannot_overlap_unselected_media(source):
    data=json.loads(source.read_bytes())
    data['video_tracks']=[dict(id='V1', locked=False, clips=[
        dict(id=k,asset_id='src',source_in_ms=0,source_out_ms=100,timeline_in_ms=t,timeline_out_ms=t+100)
        for k,t in [('a',0),('b',100)]])]
    source.write_text(json.dumps(data))
    with DocumentClient(source) as c:
        with pytest.raises(RuntimeError, match="overlap"):
            c.edit(op='move',ids=['video:a'],by=50)
        assert c.revision==0
        c.edit(op='move',ids=['video:a','video:b'],by=50)
        c.undo()
        assert c.request('get',id='video:a')['start']==0


@pytest.mark.parametrize("policy", ["speaker", "group", "speaker_eye", "layer", "projection", "translation"])
def test_language_layers_respect_visibility_and_source_locks(source, policy):
    data=json.loads(source.read_bytes())
    state=data['studio_state']
    data['speakers']=[dict(id='S1',hidden=policy=='speaker')]
    cue=data['cues'][0]
    cue.update(id='c43#seg-100',speaker_id='S1')
    if policy=='group':
        state.update(speaker_roles={'grouped':True,'manual':{'S1':'secondary'}},
                     subtitle_track_visibility={'@secondary':False})
    if policy=='speaker_eye':
        state.update(subtitle_track_visibility={'speaker:S1':False})
    if policy=='projection':
        data['generation_metadata']={'translations':{'c43':'source translation'}}
    if policy=='layer':
        state.update(locked_cue_ids=['c43'])
    if policy=='translation':
        state.update(locked_speakers=['translation'])
        cue['id']='c43#tr'
    source.write_text(json.dumps(data))
    with DocumentClient(source) as c:
        if policy in ('speaker','group','speaker_eye'):
            assert c.request('playback',at=10)['cue']==[]
            assert len(c.request('page'))==1
        else:
            with pytest.raises(RuntimeError):
                c.edit(op='text',id='cue:'+cue['id'],text='bypass')
            assert c.revision==0


@pytest.mark.parametrize("case", ["old_lock", "eye", "split", "merge", "suffix"])
def test_independent_translation_track(source, case):
    data=json.loads(source.read_bytes())
    state=data['studio_state']
    cue=data['cues'][0]
    cue.update(id='c43#tr',speaker_id='S1')
    if case in ('old_lock','suffix'):
        state['subtitle_track_locks']=['translation']
    if case=='eye':
        state['subtitle_track_visibility']={'S1':False,'translation':True}
    if case=='suffix':
        data['cues']=[dict(cue,id=f'c{i}#tr',start_ms=500+i*300,end_ms=700+i*300) for i in range(150)]
    if case=='merge':
        data['cues'].append(dict(cue,id='orig',start_ms=200,end_ms=410))
    source.write_text(json.dumps(data))
    with DocumentClient(source) as c:
        if case=='eye':
            assert [r['id'] for r in c.request('playback',at=10)['cue']]==['c43#tr']
            return
        cmd={'old_lock':dict(op='text',id='cue:c43#tr',text='bypass'),
             'split':dict(op='split',id='cue:c43#tr',at=100,new_id='child',offset=2),
             'merge':dict(op='merge',id='cue:c43#tr',other='cue:orig'),
             'suffix':dict(op='ripple',start=0,end=100)}[case]
        with pytest.raises(RuntimeError):
            c.edit(**cmd)
        assert c.revision==0


def test_rejected_gapped_branch_stays_intact(source):
    # Switching a branch cannot borrow a child identifier from an ancestor.
    p=json.loads(source.read_bytes())
    p['video_tracks']=[dict(id='V1',locked=False,clips=[
        dict(id='V',asset_id='s',source_in_ms=0,source_out_ms=1000,
             timeline_in_ms=0,timeline_out_ms=1000)])]
    source.write_text(json.dumps(p))
    with DocumentClient(source) as c:
        c.edit(op='split',id='video:V',new_id='P',at=100)
        c.edit(op='split',id='video:P',new_id='C',at=300)
        c.edit(op='delete',ids=['video:P'])
        prior=c.revision
        with pytest.raises(RuntimeError):
            c.edit(op='split',id='video:C',new_id='P',at=400)
        assert c.revision==prior
        out=source.with_suffix('.json')
        c.request('render',path=out)
        assert json.loads(out.read_bytes())['edit_sequence']['segment_lineage']['C']==['P','V']
