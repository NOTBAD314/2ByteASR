"""Measure eight production Studio handlers on isolated disposable projects."""
import argparse
import json
import os
from pathlib import Path
import sys
import time


def main():
    args = argparse.ArgumentParser()
    args.add_argument('source',type=Path)
    args.add_argument('output',type=Path)
    args.add_argument('count',type=int)
    args.add_argument('media',type=Path)
    args=args.parse_args()
    sys.path.insert(0,str(args.source.resolve()))
    out=args.output.resolve()
    out.mkdir(exist_ok=True,parents=True)
    os.environ.update(TWOBYTEASR_TEST_ROOT=str(out/'profile'),LOCALAPPDATA=str(out/'local'),
                      APPDATA=str(out/'roam'),TWOBYTEASR_SKIP_FIRST_RUN_WIZARD='1')
    os.environ['2BYTEASR_USER_DATA_ROOT']=str(out/'local')
    from twobyteasr.test_isolation import install
    install()
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import Qt
    from twobyteasr.projects.studio_project import SubtitleProject,StudioMedia,StudioCue,StudioSpeaker,save_project
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.timeline.timeline_cue_gesture import CueInterval
    from twobyteasr.studio import caption_clipboard
    from unittest.mock import patch
    from types import SimpleNamespace
    app=QApplication([])
    page=SubtitleStudioPage()
    page.resize(1280,800);page.show()
    n=args.count
    p=SubtitleProject(StudioMedia(str(args.media),duration_ms=258368),speakers=[StudioSpeaker('S00','主播')],
        cues=[StudioCue(f'c{i}',i*120,i*120+115,'测试，字幕？！','S00') for i in range(n)])
    # Every row is independent. A large unchanged recognition report catches
    # accidental document traversal even on a short timeline.
    p.generation_metadata['recognition_report']=[dict(i=i,observations=list(range(28))) for i in range(5000)]
    p.studio_state['punctuation']={'mode':'none'}
    p.validate()
    path=save_project(p,out/'fixture.2byteproj')
    ready=[]
    page.open_project(path,on_ready=lambda:ready.append(True))
    def wait(ms,check=None):
        end=time.monotonic()+ms/1000
        while time.monotonic()<end:
            app.processEvents()
            if check and check():return True
            time.sleep(.004)
    assert wait(24000,lambda:bool(ready)),'open timeout'
    wait(450)
    results={}
    def measure(key,fn,check):
        start=time.perf_counter()
        if os.getenv('STUDIO_EDIT_PROFILE'):
            import cProfile
            prof=cProfile.Profile()
            prof.runcall(fn)
            elapsed=time.perf_counter()-start
            prof.dump_stats(str(out/(key+'.prof')))
            # Exclusive time is additive. Inclusive time locates the callers.
            import pstats
            stats=pstats.Stats(prof)
            rows=[dict(file=Path(path).name,line=line,fn=name,calls=calls,self_ms=round(1000*own,3),total_ms=round(1000*total,3))
                  for (path,line,name),(_,calls,own,total,_) in stats.stats.items()]
            buckets={}
            for row in rows:
                file=row['file']
                group=('table' if file in ('studio_cue_table.py','published_caption_edit.py') else
                       'timeline_index' if file in ('studio_runtime_state.py','studio_timeline.py','caption_interval_tree.py') else
                       'revision' if file in ('studio_revisions.py','caption_revision.py','save_ownership.py') else
                       'journal' if file in ('history_drawer_ui.py','edit_journal_capture.py') else
                       'other')
                buckets[group]=round(buckets.get(group,0)+row['self_ms'],3)
            (out/(key+'-stages.json')).write_text(json.dumps(dict(exclusive_ms=buckets,
                    inclusive=sorted(rows,key=lambda r:-r['total_ms'])[:75],
                    exclusive=sorted(rows,key=lambda r:-r['self_ms'])[:45]),indent=2),'utf8')
        else:
            fn()
            elapsed=time.perf_counter()-start
        results[key]=round(elapsed*1000,2)
        assert check(),key
        (out/'ms.json').write_text(json.dumps(results),'utf8')
        wait(40)
    key='c7'
    cue=lambda:page.session._cue_lookup[key]
    measure('select_cue',lambda:page.select_cue(key),lambda:page.selected_cue_id==key)
    page.timeline.set_playhead(845)
    measure('Q',lambda:page.cue_controller.trim_to_playhead('start'),lambda:cue().start_ms==845)
    page.timeline.set_playhead(950)
    measure('W',lambda:page.cue_controller.trim_to_playhead('end'),lambda:cue().end_ms==950)
    measure('trim',lambda:page.cue_controller.set_timing(key,844,951),lambda:cue().end_ms==951)
    measure('drag_commit',lambda:page.cue_controller.commit_timeline_edit({key:CueInterval(848,955,'S00')}),lambda:cue().start_ms==848)
    page._open_caption_editor(key,layer='original')
    assert page._caption_draft is not None
    (out/'opening.txt').write_text(page.subtitle_edit_input.toPlainText(),'utf8')
    page.subtitle_edit_input.setPlainText('手打?!')
    measure('editor_commit',page._submit_caption_draft,lambda:cue().text=='手打?!')
    shown=page.cue_model.original_text(cue())
    (out/'display.txt').write_text(shown,'utf8')
    if os.environ.get('EXPECT_MANUAL_PUNCTUATION'):
        assert shown=='手打?!' and (out/'opening.txt').read_text('utf8')=='测试 字幕'

    page.select_cue(key)
    box=SimpleNamespace()
    box.setMimeData=lambda value:setattr(box,'value',value)
    box.mimeData=lambda:box.value
    with patch.object(caption_clipboard,'QApplication',SimpleNamespace(clipboard=lambda:box)):
        assert caption_clipboard.copy_captions(page)
        measure('paste',lambda:caption_clipboard.paste_captions(page),lambda:len(page.project.cues)==n+1)
    page.select_cue(key)
    measure('delete',page.cue_controller.delete_current,lambda:len(page.project.cues)==n)
    measure('undo',page.undo_stack.undo,lambda:len(page.project.cues)==n+1 and cue().text=='手打?!')
    wait(7500,lambda:bool(getattr(page.timeline,'_waveform_tile_shown',{})))
    pixels=[]
    for step in range(12):
        page.timeline._zoom_at(page.timeline.width()/2,1.035)
        app.processEvents()
        frame=page.timeline.grab()
        pixels.append(dict(step=step,wave_paths=sum(not path.isEmpty() for path in getattr(page.timeline,'_waveform_tile_shown',{}).values())))
        frame.save(str(out/f'zoom-{step}.png'))
    (out/'zoom.json').write_text(json.dumps(pixels),'utf8')
    page.grab().save(str(out/'studio.png'))
    if os.environ.get('EXPECT_MANUAL_PUNCTUATION'):
        assert shown=='手打?!',shown
        assert page.timeline._caption_display_text(cue(),cue().text)=='手打?!'
        from PySide6.QtTest import QTest
        from PySide6.QtCore import QPoint
        page.select_cue(key)
        page.timeline.set_visible_window(0,2400)
        page.timeline.set_tool_mode('selection')
        wait(100)
        before=cue().start_ms
        t=page.timeline
        rect=t._cue_band(cue(),t._track_layout()[0][cue().speaker_id])
        point=QPoint(round(t._time_to_x((before+cue().end_ms)//2)),round(rect.center().y()))
        dest=point+QPoint(42,0)
        QTest.mousePress(t,Qt.LeftButton,Qt.NoModifier,point)
        QTest.mouseMove(t,dest,20)
        QTest.mouseRelease(t,Qt.LeftButton,Qt.NoModifier,dest)
        wait(80)
        (out/'drag.json').write_text(json.dumps([before,cue().start_ms]),'utf8')
        assert cue().start_ms!=before,'pointer gesture did not commit'


    (out/"errors.json").write_text(json.dumps(page.project._studio_state_runtime.subscriber_errors,default=str),"utf8")
    assert not page.project._studio_state_runtime.subscriber_errors
    page.undo_stack.setClean()
    page.close_page()
    (out/"complete.txt").write_text("ok","utf8")
    os._exit(0)


if __name__=='__main__':
    main()
