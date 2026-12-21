"""Exercise the default Track Entire Clip button with two 32-second 1080p60 excerpts.
Run with the main Python, --still PATH --moving PATH --model .../sam2.1_hiera_base_plus.pt.
Uses an isolated Windows desktop, production Studio, and an isolated cold mask cache.
"""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def start(window, out):
    import traceback
    import numpy as np
    from PySide6.QtCore import Qt, QTimer, QEventLoop
    from PySide6.QtWidgets import QApplication, QScrollArea
    from PySide6.QtTest import QTest
    from tests.test_w2e_object_mask_and_tracking import on_canvas
    from twobyteasr.media import sam2_engine as engine
    from twobyteasr.timeline.object_masks import raster
    from twobyteasr.studio.tool_panel_pages import show_tool_panel

    app = QApplication.instance()
    report = {'platform':app.platformName(), 'cases':{}}
    engine.model_path = lambda: Path(os.environ['MASK_TEST_MODEL'])
    engine.worker_script = lambda: ROOT/'scripts/sam2_mask_worker.py'
    engine.runtime_python = lambda: sys.executable

    def save():
        (out/'result.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),'utf8')

    def wait(condition, limit=20):
        loop = QEventLoop()
        end = perf_counter()+limit
        timer = QTimer()
        timer.timeout.connect(lambda: loop.quit() if condition() or perf_counter()>end else None)
        timer.start(12)
        loop.exec()
        timer.stop()
        if not condition():
            raise TimeoutError(str(report.get('stage')))

    def shot(name):
        assert window.windowHandle().isExposed()
        window.grab().scaledToWidth(1420).save(str(out/(name+'.png')))

    def run():
        try:
            window.showMaximized()
            report['hwnd'] = int(window.winId())
            assert app.platformName()=='windows'
            for name, box in [('still',(.12,.10,.36,.91)),('moving',(.366,.466,.57,.918))]:
                report['stage'] = name+' open'
                save()
                page = window.studio_page
                previous = page.project
                window.open_studio_project(str(out/(name+'.2byteproj')), mode='edit', source='nvdec-test')
                wait(lambda: page.project and page.project is not previous and page.isVisible()
                     and getattr(page._readiness,'ready',False))
                page.video.set_paused(True)
                track = page.project.video_tracks[0]
                page._video_clip_selected(track.id,track.clips[0].id)
                page._seek(0.)
                show_tool_panel(page,'video')
                QTest.qWait(700)
                page.object_mask_button.setChecked(True)
                c = page.video.object_masks
                report['stage'] = name+' mask canvas'
                report[name+'-state'] = [c.opened, str(c.target_token), str(page._readiness.ready)]
                save()
                wait(lambda: c.canvas and c.canvas.isVisible() and c.frame is not None,8)
                assert c.track_profile=='standard' and c.tool=='box'
                report['stage'] = name+' SAM box'
                save()
                x,y,r,b=box
                p,q=on_canvas(c,144*x,88*y),on_canvas(c,144*r,88*b)
                QTest.mousePress(c.canvas,Qt.LeftButton,pos=p)
                QTest.mouseMove(c.canvas,q)
                QTest.mouseRelease(c.canvas,Qt.LeftButton,pos=q)
                wait(lambda: c.current() and not c.seg_job,45)
                assert engine.loaded() and 'SAM' in c.panel.status.text(), c.panel.status.text()
                button=c.panel.controls['both']
                wait(lambda: button.isVisible() and button.isEnabled())
                parent=button.parentWidget()
                while parent:
                    if isinstance(parent,QScrollArea):
                        parent.ensureWidgetVisible(button)
                    parent=parent.parentWidget()
                QTest.qWait(200)
                assert not button.visibleRegion().isEmpty(), button.geometry()
                shot(name+'-seed')
                stamp=c.frame.ms
                runtime=engine.shared()
                runtime.stream_metrics=[]
                report['stage']=name+' tracking'
                save()
                progress=[]
                def observe():
                    if c.tracking and c.track_span:
                        progress.append([round((perf_counter()-begin)*1000), c.track_span[-1]])
                c.tracking_changed.connect(observe)
                begin=perf_counter()
                QTest.mouseClick(button,Qt.LeftButton,pos=button.rect().center())
                assert c.tracking, c.panel.status.text()
                wait(lambda: not c.tracking,35)
                wall=perf_counter()-begin
                c.tracking_changed.disconnect(observe)
                mask=c.current()
                times=[k.ms for k in mask.keys]
                elapsed=times[-1]-times[0]
                sizes=[int((raster(k.shape,(270,152))>127).sum()) for k in mask.keys]
                row=dict(device=runtime.device, wall=wall, speed=elapsed/1000/wall,span=elapsed,
                         seed=stamp, keys=len(times), largest_gap=max(np.diff(times),default=0).item() if len(times)>1 else None,
                         areas=[sizes[0],min(sizes),max(sizes)],absent=sizes.count(0),ticks=progress,
                         message=c.panel.status.text(),metrics=runtime.stream_metrics)
                report['cases'][name]=row
                save()
                print(name,row,flush=True)
                (out/(name+'-keys.json')).write_text(json.dumps(mask.to_dict()),'utf8')
                shot(name+'-result')
                assert elapsed>=30000 and all(a<b for a,b in zip(times,times[1:]))
                assert row['metrics'] and all('error' not in m for m in row['metrics'])
                assert '缓存' not in row['message']
                page.undo_stack.undo()
                page.undo_stack.undo()
                page.undo_stack.setClean()
                page.object_mask_button.setChecked(False)
            report['stage']='done'
        except Exception:
            report['error']=traceback.format_exc()
            if 'c' in locals():
                report['state']=[c.opened, str(c.target_token), bool(c.frame), str(c.canvas),
                                 c.panel.status.text() if c.panel else 'no panel']
            shot('failure')
        finally:
            save()
            engine.shutdown()
            window.close()
            QTimer.singleShot(500,app.quit)
    QTimer.singleShot(1600,run)


def main():
    from isolated_windows_desktop import run_on_desktop
    parser=argparse.ArgumentParser()
    for arg in ('still','moving','model'):
        parser.add_argument('--'+arg,type=Path,required=True)
    args=parser.parse_args()
    root=ROOT/'tmp'
    root.mkdir(exist_ok=True)
    out=Path(tempfile.mkdtemp(dir=root,prefix='mask-window-'))
    print(out,flush=True)
    os.environ['TWOBYTEASR_TEST_ROOT']=str(out/'runtime')
    from twobyteasr.test_isolation import install
    install()
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject, save_project, hydrate_media_contract
    from twobyteasr.studio.studio_helpers import probe_media_identity
    for name in ('still','moving'):
        src=getattr(args,name).resolve(strict=True)
        p=SubtitleProject(media=StudioMedia(str(src),duration_ms=32000,width=1920,height=1080))
        hydrate_media_contract(p,probe_media_identity(str(src)))
        p.validate()
        assert 30000<=p.media.duration_ms<=34000, p.media.duration_ms
        save_project(p,out/(name+'.2byteproj'))
    env=dict(os.environ, TWOBYTEASR_ACCEPTANCE_SCENARIO='export-page',TWOBYTEASR_ACCEPTANCE_DIR=str(out),
             TWOBYTEASR_STARTUP_PROJECT=str(out/'still.2byteproj'),TWOBYTEASR_SKIP_FIRST_RUN_WIZARD='1',
             TWOBYTEASR_INVOKER_CWD=str(ROOT),QT_QPA_PLATFORM='windows',PYTHONUTF8='1',
             MASK_TEST_MODEL=str(args.model.resolve(strict=True)))
    code=run_on_desktop([sys.executable,'-B',__file__,'--worker'],cwd=ROOT,env=env,output=out/'process',timeout=125)
    result=json.loads((out/'result.json').read_text('utf8'))
    print(result)
    assert not code and result['stage']=='done' and not result.get('error')
    assert all(row['speed']>=10 for row in result['cases'].values())


if __name__=='__main__':
    if sys.argv[1:]==['--worker']:
        import quick_start
        from twobyteasr.acceptance import export_page_audit
        export_page_audit.start=start
        sys.argv[:]=[str(ROOT/'quick_start.py')]
        raise SystemExit(quick_start.main())
    main()
