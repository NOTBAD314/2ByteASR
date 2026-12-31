"""Short, offline structural/SQL benchmark. No supplied video, ASR model or user settings."""
import argparse
import json
import math
import os
from pathlib import Path
import sys
import time
from types import SimpleNamespace as NS

def distribution(values):
    v=sorted(values)
    return {"n":len(v),"p50":v[(len(v)-1)//2],"p95":v[math.ceil(.95*len(v))-1],"max":v[-1]}

def timed(samples, fn):
    start=time.perf_counter()
    result=fn()
    samples.append(round((time.perf_counter()-start)*1000,5))
    return result

def main(root):
    root.mkdir(parents=True,exist_ok=False)
    os.environ.update({"2BYTEASR_USER_DATA_ROOT":str(root),"LOCALAPPDATA":str(root),
                       "TWOBYTEASR_TEST_ROOT":str(root),"QT_QPA_PLATFORM":"offscreen"})
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    from PySide6.QtWidgets import QApplication,QWidget
    from twobyteasr.glossary.adaptive_memory import Store,path_for_memory
    from twobyteasr.glossary.adaptive_policy import Plan
    from twobyteasr.glossary.adaptive_service import engine,shutdown
    from twobyteasr.projects.save_ownership import bind_studio_reader
    from twobyteasr.projects.studio_project import StudioCue,StudioSpeaker,StudioMedia,SubtitleProject
    from twobyteasr.projects.studio_runtime_state import state_for
    from twobyteasr.projects.studio_revisions import StudioRevisionStore
    from twobyteasr.studio.history_drawer_ui import HistoryStack
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    from twobyteasr.projects.document_read import read_cue_by_id
    from twobyteasr.timeline.studio_edit_sequence import runtime_of
    app=QApplication.instance() or QApplication([])
    assert path_for_memory().is_relative_to(root)
    service=engine()
    service.ready.result(3)
    results=[]
    for count,depth in [(100,5),(1500,50),(5000,146),(10000,500)]:
        step = 2160 if count == 10000 else 2000
        project=SubtitleProject(StudioMedia('local.wav',duration_ms=count*step),
            cues=[StudioCue(f'c{i}',i*step,i*step+1200,'异色血买','S00') for i in range(count)],
            speakers=[StudioSpeaker('S00')])
        project.render_settings['_cue_domain']='timeline'
        project.generation_metadata.update(media_identity=dict(sha256="one"),language=dict(code="zh"))
        project.validate()
        runtime_of(project)
        bind_studio_reader(project)
        page=QWidget()
        page.project=project
        revisions=page._revision_store=StudioRevisionStore(project)
        state_for(project).subscribe(revisions.consume)
        stack=HistoryStack(page)
        # Synthetic branch depth, no copies of project rows at any ancestor.
        stack._bind()
        head=stack.graph["head"]
        for i in range(depth):
            key=f"a{i}"
            stack.graph["nodes"][key]=dict(parent=head,label="caption",delta=[],star=False)
            head=key
        stack.graph["head"]=head
        stack.route[0]=head
        for mode in ("off","observe"):
            service.submit("configure", {"mode":mode}).result(3)
            edits,undos,redos,overhead,queries=[],[],[],[],[]
            for i in range(21):
                key=f"c{count//2+i*2+(mode=='observe')}"
                obs=stack.memory_observer
                obs.timings.clear()
                def change():
                    stack.push(SetCueFieldsCommand(project,key,{"text":"异色血脉"},"编辑原文",None))
                timed(edits,change)
                overhead.append(round(sum(obs.timings),5))
                assert read_cue_by_id(project,key).text=="异色血脉"
                timed(undos,stack.undo)
                assert read_cue_by_id(project,key).text=="异色血买"
                timed(redos,stack.redo)
                assert read_cue_by_id(project,key).text=="异色血脉"
            runtime=state_for(project)
            for ix in [0,count//2,count-1,*range(0,count,max(1,count//20))]:
                t=ix*step
                found=timed(queries,lambda:runtime.cues_at(t))
                assert [c.id for c in found]==[f"c{ix}"]
                assert not runtime.cues_at(t+1200)
                assert [c.id for c in runtime.visible_cues(t,t+step)]==[f"c{ix}"]
            summary=service.submit("summary").result(5)
            assert obs.errors==service.failures==service.dropped==0
            if mode=="observe":assert summary["observed"]==21 and summary["high"]==0,summary
            results.append(dict(cues=count,depth=depth,mode=mode,duration_ms=count*step,
                          query=distribution(queries),observer=distribution(overhead),
                          push=distribution(edits),undo=distribution(undos),redo=distribution(redos)))
        print(results[-1],flush=True)
        service.submit("clear").result(3)
        page.close()
        stack.clear()
        page.deleteLater()
        app.processEvents()
    shutdown()
    context=dict(media="new",game="本作",language="zh",project="p",model="local")
    queries=[]
    with Store() as db:
        db.configure({"mode":"auto"})
        last=0
        for n in (100,1500,5000,10000):
            with db.transaction():
                # Synthetic rows for measuring retrieval, no assertion of recognition accuracy.
                for i in range(last,n):
                    src="这个"+chr(0x5500+i)+"异色血买"
                    key=db._rule(src,src[:-1]+"脉","correction",{"game":"本作","language":"zh"})
                    db.db.execute("UPDATE rules SET positive=3,direct=3 WHERE id=?",(key,))
            last=n
            cold,query,absent=[],[],[]
            p=timed(cold,lambda:Plan(db,context))
            for i in range(25):
                src="这个"+chr(0x5500+i)+"异色血买"
                hit=timed(query,lambda:p.evaluate(src))
                assert hit and hit["outcome"]=="applied"
                assert not timed(absent,lambda:p.evaluate("只需要守住中间这一条路"))
            queries.append(dict(rules=n,initial_ms=cold,hit=distribution(query),miss=distribution(absent)))
            print(queries[-1],flush=True)
    (root/"performance.json").write_text(json.dumps(dict(editor=results,query=queries),indent=2),encoding="utf8")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    main(parser.parse_args().output.resolve())
