"""Headed standard tracking, actual six-stage timings. Run from the source tree."""
from collections import defaultdict
import json
import os
from pathlib import Path
import sys
from time import perf_counter as now
import tempfile

if __name__ == '__main__':
    sys.path.insert(0,str(Path.cwd()))
    root = Path(tempfile.mkdtemp(dir='tmp')).resolve()
    os.environ.update(QT_QPA_PLATFORM='windows', LOCALAPPDATA=str(root), TWOBYTEASR_HANG_DUMP='0',
                      **{'2BYTEASR_USER_DATA_ROOT':str(root)})
    from PySide6.QtWidgets import QApplication
    from PySide6.QtTest import QTest
    import numpy as np
    from twobyteasr.media import sam2_engine as engine, smart_object_mask as sm, mask_track_cache as cache
    from twobyteasr.studio import object_mask_ui as ui
    from twobyteasr.timeline.object_masks import Shape, raster
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject, save_project
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from tests.test_w2e_object_mask_and_tracking import await_gui

    engine.model_path = lambda: Path(sys.argv[1]).resolve()
    engine.worker_script = lambda: Path("scripts/sam2_mask_worker.py").resolve()
    engine.runtime_python = lambda: sys.executable
    stats = defaultdict(list)

    def instrument(owner, method, stage):
        orig = getattr(owner,method)
        def timed(*args,**kwargs):
            start = now()
            try:
                return orig(*args,**kwargs)
            finally:
                stats[stage].append(now()-start)
        setattr(owner,method,timed)

    decode = sm.VideoFrames._decode
    def frames(*args, **kwargs):
        it = decode(*args, **kwargs)
        while True:
            start = now()
            frame = next(it, None)
            if frame is None:
                break
            stats['decode'].append(now()-start)
            yield frame

    sm.VideoFrames._decode = frames

    rgb = sm._DeferredFrame.rgb
    def pixels(self):
        if self._convert is None:
            return rgb.fget(self)
        start = now()
        value = rgb.fget(self)
        stats['rgb'].append(now()-start)
        return value
    sm._DeferredFrame.rgb = property(pixels)
    instrument(engine.Engine,'next_batch','gpu_ipc')
    instrument(engine.Engine,'seed','seed')
    instrument(sm._Sam2Track,'alpha','contour')
    instrument(sm.AlphaRegion,'bitmap','compress')
    instrument(cache,'write','cache')
    instrument(ui.MaskController,'_progress','ui')
    cache.read = lambda *a: None
    app = QApplication([])
    print(root,flush=True)

    def run(name,path,ms,box):
        p = SubtitleProject(media=StudioMedia(str(path), path.name, ms, name, width=1920, height=1080))
        p.validate()
        p.media_pool[0].video_metadata.update(has_video=True,width=1920,height=1080,fps=60)
        dest = save_project(p,root/(name+'.2byteproj'))
        page = SubtitleStudioPage()
        page.video.load = lambda *a,**kw: None
        page._generate_waveform = lambda *a,**kw: None
        try:
            page.resize(1460,900)
            page.show()
            loaded = []
            page.open_project(dest, on_ready=lambda: loaded.append(True))
            await_gui(lambda: loaded and page.object_mask_button.isVisible() and page.windowHandle().isExposed(),seconds=25)
            page.object_mask_button.click()
            c = page.video.object_masks
            await_gui(lambda: c.frame is not None and c.canvas.isVisible(),seconds=12)
            c.track_step, c.track_profile = 1,'standard'
            rgb = c.frame.rgb
            seed = sm.Segmenter().segment(rgb,[],tuple(round(v*n) for v,n in zip(box,rgb.shape[1::-1]*2)))
            print(name,'seed',seed.backend,rgb.shape,c.frame.ms, int((seed.alpha>127).sum()))
            c.commit_shape(Shape.bitmap(seed.alpha))
            QTest.qWait(120)
            stats.clear()
            start = now()
            c.track('forward')
            assert c.tracking is not None, c.panel.status.text()
            from PySide6.QtCore import QEventLoop, QTimer
            loop = QEventLoop()
            timer = QTimer()
            timer.timeout.connect(lambda: loop.quit() if c.tracking is None else None)
            log = QTimer()
            log.timeout.connect(lambda: print(c.panel.status.text()[:72], {k:len(v) for k,v in stats.items()},flush=True))
            log.start(6000)
            timer.start(10)
            QTimer.singleShot(79000, loop, loop.quit)
            loop.exec()
            timer.stop()
            log.stop()
            assert c.tracking is None
            wall = now()-start
            keys = c.current().keys
            elapsed = keys[-1].ms-keys[0].ms
            print(name,wall,c.panel.status.text(),engine.shared().tracking_label)
            sizes = [int((raster(k.shape, (540,304))>127).sum()) for k in keys]
            report = dict(name=name, wall=wall, speed=elapsed/1000/wall,elapsed=elapsed,keys=len(keys),
                          area=[sizes[0],min(sizes),max(sizes)], backend=engine.shared().tracking_label,
                          stream=getattr(engine.shared(), 'stream_metrics', []),
                          stages_ms={k:[len(v),round(sum(v)*1000,2),round(max(v)*1000,2)] for k,v in stats.items()})
            print(json.dumps(report))
            (root/(name+'.json')).write_text(json.dumps(report))
            page.grab().save(str(root/(name+'.png')))
            assert elapsed >= ms-34 and stats['cache'] and (report['stream'] or stats['gpu_ipc'])
            if name == 'action':
                def track_until(action):
                    await_gui(lambda: c.frame is not None and not getattr(c.frame,'proxy',False),
                              c.panel.status.text, seconds=6)
                    c.track('backward')
                    assert c.tracking is not None, c.panel.status.text()
                    local_loop = QEventLoop()
                    check = QTimer()
                    check.timeout.connect(lambda: local_loop.quit() if c.tracking is None else None)
                    check.start(10)
                    def when_advanced():
                        if c.tracking and c._track_latest and c._track_latest[1].ms < c._track_anchor - 250:
                            check.timeout.disconnect(when_advanced)
                            action()
                    check.timeout.connect(when_advanced)
                    QTimer.singleShot(12000, local_loop, local_loop.quit)
                    local_loop.exec()
                    check.stop()
                    assert c.tracking is None
                    QTest.qWait(150)
                    if not c.frame or getattr(c.frame, 'proxy', False):
                        await_gui(lambda: c.frame and not getattr(c.frame,'proxy',False),seconds=5)
                QTest.qWait(200)
                track_until(c.pause)
                anchor = c.frame.ms
                assert 0 < anchor < elapsed, (anchor, c.panel.status.text())
                print('paused', anchor)
                corrected = c.current().alpha(anchor,c.frame.rgb.shape[1::-1],styled=False)
                # Make a small but real manual correction at the top of the silhouette.
                rows = np.flatnonzero((corrected > 127).any(axis=1))
                assert rows.size
                corrected[:rows[0]+2] = 0
                c.commit_shape(Shape.bitmap(corrected))
                manual = c.current()
                assert any(k.manual and k.ms == anchor for k in manual.keys)
                track_until(c.abandon_tracking)
                QTest.qWait(450)
                assert c.current() == manual
                print('manual key preserved on cancel', anchor)
                track_until(c.pause)
                print('resume', c.frame.ms, c.panel.status.text())
                assert c.frame.ms < anchor and any(k.manual and k.ms == anchor for k in c.current().keys)
        finally:
            page.close_page()
            page.close()
            page.deleteLater()
            app.processEvents()

    try:
        assert engine.warm(), engine.status()
        print(engine.shared().device)
        if '--action-only' not in sys.argv:
            run('still',Path(sys.argv[2]).resolve(),31000,(.13,.11,.35,.85))
        if '--moving' in sys.argv:
            run('action',Path(sys.argv[3]).resolve(),32000,(.366,.466,.57,.918))
        else:
            run('action',Path(sys.argv[3]).resolve(),5000,(.44,.44,.60,.98))
    finally:
        engine.shutdown()
