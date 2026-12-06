"""Bounded offline workload and optional real windows. Output belongs in root/tmp."""
import argparse
import json
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def main():
    p=argparse.ArgumentParser()
    p.add_argument('output',type=Path)
    p.add_argument('--headed',action='store_true')
    p.add_argument('--offscreen-ui',action='store_true')
    p.add_argument('--studio',action='store_true')
    p.add_argument('--baseline-root',type=Path,help='measure the same fixture with inline evidence')
    args=p.parse_args()
    out=args.output.resolve()
    out.mkdir(parents=True,exist_ok=True)
    if args.baseline_root:
        sys.path.insert(0,str(args.baseline_root.resolve()))
    os.environ['TWOBYTEASR_TEST_ROOT']=str(out/'profile')
    os.environ['QT_QPA_PLATFORM']='windows' if args.headed else 'offscreen'
    from twobyteasr.test_isolation import install,install_pytest_network_guard
    install()
    install_pytest_network_guard()
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QTimer
    from PySide6.QtTest import QTest
    from twobyteasr.projects.studio_project import SubtitleProject,StudioMedia,StudioSpeaker,StudioCue,save_project,load_project
    from twobyteasr.recognition import scoped_voiceprint as vp,reporting
    from twobyteasr.recognition.recognition_result import cue_identity
    import numpy as np
    app=QApplication.instance() or QApplication([])
    labels=[f'R{i//3+1:03}_S{i%3:02}' if i<144 else f'RECOVERY_{i*16000}_FIRERED' for i in range(174)]
    voices=np.eye(5)
    rows=[dict(start=n*3.,end=n*3.+2.65,speaker=labels[n%174],text=f'第{n}句') for n in range(4727)]
    metrics=dict(cues=len(rows),labels=len(labels))
    start=time.perf_counter()
    try:
        samples=vp.sample_windows(rows)
    except ValueError as exc:
        if not args.baseline_root:raise
        metrics['voiceprint_error']=str(exc)
    else:
        embeddings={'0|'+label+suffix:voices[i%5] for i,label in enumerate(labels) for suffix in ('#0','#1','#w')}
        review=vp.proposals(rows,samples,embeddings)
        groups=review['automatic_groups']
        assert {frozenset(g) for g in groups}=={frozenset(labels[i::5]) for i in range(5)}
        metrics.update(synthetic_groups=len(groups),cluster_ms=(time.perf_counter()-start)*1000)
    media=out/'source.wav'
    import wave
    # Header and short audible media for a synthetic long timeline. No long decode.
    with wave.open(str(media),'wb') as wav:
        wav.setparams((1,2,16000,0,'NONE',''))
        wav.writeframes(b'\x00'*64000)
    project=SubtitleProject(media=StudioMedia(str(media),duration_ms=14270000),
        speakers=[StudioSpeaker(label) for label in labels],
        cues=[StudioCue(str(n),round(r['start']*1000),round(r['end']*1000),r['text'],r['speaker']) for n,r in enumerate(rows)],
        asr_evidence={str(n):dict(text='甲'*1400) for n in range(4727)},
        generation_metadata={'speaker_recovery':{'raw_segments':rows,'diagnostic':'乙'*5400000},
                             'independent_asr_runs':[{'text':'甲'*2350000}]})
    start=time.perf_counter()
    path=save_project(project,out/'long.2byteproj',compact=True,**({} if args.baseline_root else dict(owned=True,cooperative=False)))
    metrics.update(project_bytes=path.stat().st_size,save_ms=(time.perf_counter()-start)*1000,
        evidence_bytes=sum(p.stat().st_size for p in out.glob('recognition_evidence.*.json.gz')))
    if not args.baseline_root:
        reopened=load_project(path)
        assert cue_identity(reopened)==cue_identity(project)
        metrics['lazy_asr_before_access']='_external_asr' in vars(reopened)
        assert reopened.asr_evidence==project.asr_evidence
    reporting.REPORT_ROOT=out
    reporting.begin_media_report(media,{},dict(models=dict(qwen_asr_model='offline',polish_model='mock',group_model='mock')))
    for n in range(4727):
        reporting.record_media_event('grouping_request_contract',row=n,text='词'*8400)
    report,_=reporting.finish_media_report('success',cue_count=4727)
    metrics['report_bytes']=Path(report).stat().st_size
    info=json.loads(Path(report).read_bytes())
    metrics['detail_rows']=info.get('detail_event_count',len(info['events']))
    assert metrics['detail_rows']==4727
    def save():
        (out/'metrics.json').write_text(json.dumps(metrics,ensure_ascii=False,indent=2),'utf8')
        print(metrics,flush=True)
    save()
    if not (args.headed or args.offscreen_ui):return
    from twobyteasr.app.ui import MainWindow
    from twobyteasr.recognition.service import MediaResult,QueueResult
    import subtitle_core,moss_firered_pipeline
    window=MainWindow([],subtitle_core,moss_firered_pipeline,None)
    window.resize(1200,850);window.show();window._switch_page(1);QTest.qWait(200)
    ticks=[]
    timer=QTimer();timer.setInterval(12);timer.timeout.connect(lambda:ticks.append(time.perf_counter()));timer.start()
    def timed(obj,name):
        fn=getattr(obj,name)
        def wrapped(*a,**k):
            t=time.perf_counter()
            try:return fn(*a,**k)
            finally:metrics[name+'_ms']=round((time.perf_counter()-t)*1000,2)
        setattr(obj,name,wrapped)
    for name in ('_select_completion_task','_prepare_completion_log','_switch_page','_completion_received','_handle_result'):
        timed(window,name)
    start=time.perf_counter();ticks.append(start)
    window._handle_result(QueueResult((MediaResult(str(media),'success',project_path=str(path),report_json_path=report),),1.0))
    metrics['completion_return_ms']=(time.perf_counter()-start)*1000
    assert window.pages.currentIndex()==2
    while not getattr(window,'_completion_tasks',[]) and time.perf_counter()-start<30:
        QTest.qWait(10)
    assert window._completion_tasks and window._completion_tasks[0][1] is not None
    QTest.qWait(60)
    metrics['completion_max_tick_ms']=1000*max(b-a for a,b in zip(ticks,ticks[1:]))
    window.grab().save(str(out/'completion.png'))
    save()
    from tests.test_speaker_manager_cards import _page
    from twobyteasr.studio.studio_speaker_manager import SpeakerManagerDialog
    from twobyteasr.studio.history_drawer_ui import HistoryStack
    if args.studio:
        from twobyteasr.studio.studio_ui import SubtitleStudioPage
        page=SubtitleStudioPage();page.resize(1250,850);page.show()
        page.open_project(path,skip_dirty_guard=True)
        end=time.monotonic()+20
        while (not page.project or len(page.project.cues)!=4727) and time.monotonic()<end:
            app.processEvents();time.sleep(.01)
        QTest.qWait(200)
        assert page.project and len(page.project.cues)==4727
        reopened=page.project
        metrics['studio_host']='SubtitleStudioPage'
    else:
        page=_page(reopened);page.undo_stack=HistoryStack(page)
        metrics['studio_host']='isolated speaker manager'
    board=SpeakerManagerDialog(page);board.resize(1200,850);board.show();QTest.qWait(120)
    keys=list(labels)
    t=time.perf_counter();valid,targets=board._mergeable(keys);metrics['target_ms']=(time.perf_counter()-t)*1000
    board._selection=set(keys);board._apply_selection();QTest.qWait(60)
    board.grab().save(str(out/'before.png'))
    import psutil
    for name in ('_sync_views','_layout_boxes','_refresh_box_actions','_show_inspector','_push','refresh'):
        timed(board,name)
    memory=psutil.Process().memory_info().rss
    import cProfile
    profiler=cProfile.Profile() if os.environ.get('LONG_RECORDING_PROFILE') else None
    if profiler:profiler.enable()
    ticks.clear();ticks.append(time.perf_counter())
    t=time.perf_counter();board.merge_panel.confirm_button.click();elapsed=(time.perf_counter()-t)*1000
    if profiler:
        profiler.disable();profiler.dump_stats(str(out/'confirm.prof'))
    QTest.qWait(100)
    metrics.update(confirm_ms=elapsed,merge_max_tick_ms=1000*max(b-a for a,b in zip(ticks,ticks[1:])),rss_change_mb=(psutil.Process().memory_info().rss-memory)/1048576,
        remaining_speakers=len(reopened.speakers),bridged=sum(a.end_ms==b.start_ms for a,b in zip(reopened.cues,reopened.cues[1:])))
    board.grab().save(str(out/'after.png'))
    save()
    assert len(reopened.speakers)==1 and metrics['bridged']==4726
    page.undo_stack.undo()
    assert len(reopened.speakers)==174 and reopened.cues[0].end_ms==2650
    metrics['undo_restored']=True
    save()
    timer.stop();board.close()
    if args.studio:
        page.video.set_paused(True)
        page.undo_stack.setClean()
        page.close_page()
        QTest.qWait(200)
    page.hide();window.hide()
    sys.stdout.flush()


if __name__=='__main__':
    main()
