import json
import os
import time
import pytest
from tests.test_unified_document import session
from twobyteasr.projects.version_vault import Vault,compare
from twobyteasr.projects.unified_background import capture_background
from twobyteasr.timeline.studio_commands import SetCueFieldsCommand

from twobyteasr.projects.version_vault import restore,inspect_file,mirror,external_vault,DEFAULTS
from twobyteasr.projects.studio_project import SubtitleProject,StudioCue,StudioMedia
from twobyteasr.projects.unified_document import bind,release

pytestmark=pytest.mark.skipif(not os.getenv("TWOBYTE_DOCUMENT_EXE"),reason="needs the isolated Rust worker")


def test_capture(session,tmp_path):
    page,p,core=session
    v=Vault(tmp_path)
    first=capture_background(page,p,0,storage=True)
    page.undo_stack.push(SetCueFieldsCommand(p,'a',{'text':'edit'},'edit'))
    a=v.capture(first,'test','first',True)
    b=v.capture(capture_background(page,p,1,storage=True),'test','second')
    raw,left=v.read(a)
    right=v.read(b)[1]
    assert left["cues"][0]["text"]=="alpha"
    assert right["cues"][0]["text"]=="edit"
    assert compare(left,right)
    assert v.read(v.archive(raw,"test","保存"))[1]==left



def test_recovery(session,tmp_path,monkeypatch):
    page,p,core=session
    v=Vault(tmp_path/'local')
    a=v.capture(capture_background(page,p,0,storage=True),'test','first',True)
    left=v.read(a)[0]
    page.undo_stack.push(SetCueFieldsCommand(p,'a',{'text':'edit'},'edit'))
    b=v.capture(capture_background(page,p,1,storage=True),'test','second')
    damaged=tmp_path/'torn.2byteproj'
    damaged.write_bytes(left+b'2BYTES01')
    c=inspect_file(v,damaged)
    assert v.read(c)[1]==v.read(a)[1]
    monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO','0')
    with pytest.raises(FileExistsError):
        restore(v,a,damaged)
    assert damaged.read_bytes()==left+b'2BYTES01'
    partial=restore(v,a,tmp_path/'part.2byteproj',base=b,field='cues',item='a')
    copy=SubtitleProject.from_dict(json.loads(partial.read_bytes()))
    assert copy.cues[0].text=='alpha' and copy.project_id!=p.project_id
    assert p.cues[0].text=='edit'
    mirror(v,a,tmp_path)
    assert external_vault(tmp_path).read(a)[1]==v.read(a)[1]
    with v.connect(True) as db:
        db.execute("UPDATE versions SET manifest=x'00' WHERE id=?",(b,))
    with pytest.raises(ValueError):
        v.read(b)
    assert v.read(a)[0]==left


def test_policy(session,tmp_path):
    page,p,core=session
    v=Vault(tmp_path)
    raw=v.read(v.capture(capture_background(page,p,0,storage=True),'test','first',True))[0]
    for i in range(80):
        v.archive(raw,'test','自动保存',str(i))
    v.archive(raw,'collision','自动保存')
    v.prune(dict(DEFAULTS,count=3))
    assert len(v.list())==5
    assert all(v.read(r["id"])[0]==raw for r in v.list())


@pytest.mark.parametrize("count",[1000,10000])
def test_ripple(count):
    def doc(delta):
        return dict(cues=[dict(id=str(i),start_ms=i*1000+delta,end_ms=i*1000+500+delta,text="test") for i in range(count)])
    assert compare(doc(0),doc(125))==[["时间平移",f"0–{count*1000-500} ms",f"{count} 条","+125 ms"]]


@pytest.mark.parametrize("count",[1000,10000])
def test_sizes(session,tmp_path,count):
    from PySide6.QtWidgets import QWidget
    from twobyteasr.studio.history_drawer_ui import HistoryStack
    from twobyteasr.projects.save_ownership import bind_studio_reader,own_loaded_project
    page=QWidget()
    p=page.project=SubtitleProject(StudioMedia("movie.mp4",duration_ms=count*1000,width=320,height=180),
        cues=[StudioCue(str(i),i*1000,i*1000+900,"字幕"+str(i)) for i in range(count)],
        asr_evidence={"independent":{"words":[os.urandom(32<<20).hex()]}}
        if os.getenv("VERSION_LARGE_TEST")=="1" else {},
        generation_metadata={"test_attachment":os.urandom(4<<20).hex()})
    p.validate()
    own_loaded_project(p)
    bind_studio_reader(p)
    page.undo_stack=HistoryStack(page)
    bind(p)
    try:
        v=Vault(tmp_path)
        full=0
        pins=[]
        for i in range(6):
            page.undo_stack.push(SetCueFieldsCommand(p,'0',{'text':f'edit{i}'},'edit'))
            start=time.perf_counter()
            frozen=capture_background(page,p,i,storage=True)
            pins.append(round((time.perf_counter()-start)*1000,1))
            key=v.capture(frozen,'sample','edit')
            raw,data=v.read(key)
            full+=len(raw)
            assert data['cues'][0]['text']==f'edit{i}'
        print("BACKUP",count,full,v.file.stat().st_size,pins,flush=True)
        assert v.file.stat().st_size<full/2
    finally:
        release(p)
        page.close()

def test_interrupted_commit_and_full_disk(session,tmp_path,monkeypatch):
    import subprocess,sys
    from twobyteasr.projects import version_vault as module
    page,p,_=session
    vault=Vault(tmp_path)
    key=vault.capture(capture_background(page,p,0,storage=True),"sample","kept")
    raw=vault.read(key)[0]
    for n in range(3):
        code="""import os,sqlite3,sys
db=sqlite3.connect(sys.argv[1])
db.execute('BEGIN IMMEDIATE')
db.execute('DELETE FROM versions')
db.execute("INSERT INTO blocks VALUES('bad',1,zeroblob(3000000))")
os._exit(17)
"""
        assert subprocess.run([sys.executable,'-c',code,str(vault.file)],timeout=15).returncode==17
        assert vault.read(key)[0]==raw
    def full(**request):
        raise OSError(28,"disk full")
    monkeypatch.setattr(module,"worker",full)
    with pytest.raises(OSError):
        vault.archive(raw,"sample","new")
    assert len(vault.list())==1 and vault.read(key)[0]==raw
    with pytest.raises(OSError):
        mirror(vault,key,tmp_path/'offline')
    assert vault.read(key)[0]==raw


def test_native_categories():
    a=dict(cues=[dict(id="cue",start_ms=0,end_ms=80,text="old",speaker_id="Alice",style_id="red")],
           studio_state=dict(audio_track_gain_db={"a":0},audio_keyframes={"a":[1]},ai_edits=[1]),
           generation_metadata=dict(translations={"cue":"old"}),
           audio_tracks=[dict(id="a",muted=False,clips=[dict(id="clip",timeline_in_ms=20)])],
           media={"path":"old"})
    b=json.loads(json.dumps(a))
    b["cues"][0].update(text="new",speaker_id="Bob",style_id="blue")
    b["studio_state"].update(audio_track_gain_db={"a":1},audio_keyframes={"a":[2]},ai_edits=[2])
    b["generation_metadata"]["translations"]["cue"]="new"
    b["audio_tracks"][0].update(muted=True,clips=[dict(id="clip",timeline_in_ms=30)])
    b["media"]["path"]="new"
    assert {"音量","关键帧","AI 操作","字幕文字","说话人","样式","译文","轨道状态","素材","剪辑片段"} <= {r[0] for r in compare(a,b)}


def test_track_and_identity(session,tmp_path,monkeypatch):
    page,p,_=session
    v=Vault(tmp_path)
    a=v.capture(capture_background(page,p,0,storage=True),"project","first")
    raw,data=v.read(a)
    track=data["audio_tracks"][0]["id"]
    b=v.archive(raw,"other","other")
    monkeypatch.setenv("TWOBYTE_UNIFIED_STUDIO","0")
    target=tmp_path/"track.2byteproj"
    with pytest.raises(ValueError,match="跨工程"):
        restore(v,a,target,base=b,field="audio_tracks",item=track)
    assert not target.exists()
    from twobyteasr.projects.unified_storage import _Encoder
    from twobyteasr.storage.studio_checkpoint import _scan
    idx,blocks,_,_=_scan(raw)
    encoder=_Encoder({})
    for k,(start,size,n) in blocks.items():
        encoder.data.extend(raw[start:start+size])
        encoder.blocks[k]=(size,n)
    idx["studio_state"]["audio_track_gain_db"]=encoder.put({track:-8})
    idx["fields"]["audio_tracks"]=encoder.put([dict(r,muted=True) for r in data["audio_tracks"]])
    idx["live_bytes"]=len(encoder.data)
    changed=v.archive(encoder.frame(idx,bytes(32)),"project","gain")
    restore(v,changed,target,base=a,field="audio_tracks",item=track)
    assert json.loads(target.read_bytes())["studio_state"]["audio_track_gain_db"][track]==-8
    data["audio_tracks"][0]["muted"]=True
    assert json.loads(target.read_bytes())["audio_tracks"]==data["audio_tracks"]
    with v.connect(True) as db:
        db.execute("UPDATE blocks SET data=x'00' WHERE k=(SELECT k FROM refs WHERE id=? LIMIT 1)",(a,))
    with pytest.raises(ValueError):
        restore(v,a,tmp_path/"corrupt.2byteproj")
    assert not (tmp_path/"corrupt.2byteproj").exists()
