"""Fixed, offline Windows desktop checks for the legacy and SAM mask paths."""
from pathlib import Path
import json
import os
import sys
import time
import traceback

from .studio_acceptance_audit import require


def _wait(condition, seconds=8):
    from PySide6.QtWidgets import QApplication
    end = time.monotonic() + seconds
    while not condition():
        if time.monotonic() >= end:
            raise TimeoutError(condition.__name__)
        QApplication.processEvents()
        time.sleep(.012)


def _legacy_pixels(page, output):
    from PIL import Image
    import numpy as np
    screenshot = output / 'legacy-player.png'
    def visible():
        page.video.controller.screenshot_to_file(screenshot, mode='window')
        with Image.open(screenshot) as frame:
            pixels = np.asarray(frame.convert('RGB'))
        magenta = (pixels[...,0] > 215) & (pixels[...,1] < 50) & (pixels[...,2] > 205)
        visible.fraction = float(magenta.mean())
        return .04 < visible.fraction < .15
    _wait(visible)
    page.show_tool_panel('mask')
    _wait(lambda: page.mask_page.isAncestorOf(page.redaction_card) and page.redaction_card.isVisible())
    page.redaction_card.set_expanded(True)
    _wait(page.redaction_track.isVisible)
    page.grab().save(str(output/'legacy-editor.png'))
    return visible.fraction


def _interact(page, output, record):
    import numpy as np
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QImage
    from PySide6.QtTest import QTest

    page.show_tool_panel('mask')
    c = page.video.object_masks
    anchor = 0 if record['mode'] == 'soft' else 500
    _wait(lambda: c.frame is not None and c.paused and c.target and c.frame.ms == anchor)
    def point(x, y):
        rect, mapping = c.mapping()
        return mapping.map(QPointF(rect.left()+rect.width()*x, rect.top()+rect.height()*y)).toPoint()
    def click(x, y):
        QTest.mouseClick(c.canvas, Qt.LeftButton, pos=point(x,y))
    def drag(x,y,u,v):
        QTest.mousePress(c.canvas, Qt.LeftButton, pos=point(x,y))
        for i in range(1,11):
            p = point(x+(u-x)*i/10, y+(v-y)*i/10)
            QTest.mouseMove(c.canvas.window().windowHandle(), c.canvas.mapTo(c.canvas.window(),p))
        QTest.mouseRelease(c.canvas, Qt.LeftButton, pos=point(u,v))
    def settled():
        try:
            _wait(lambda: c.seg_job is None and c.seg_queue is None, 60)
        except TimeoutError as exc:
            raise TimeoutError(c.panel.status.text()) from exc
        require(c.current() is not None and 'SAM 2.1' in c.panel.status.text(), c.panel.status.text())
    if record['mode'] == 'soft':
        from PIL import Image
        from ..studio.object_mask_ui import GUIDE_SLOT
        def capture(name):
            path = output/(name+'.png')
            page.video.controller.screenshot_to_file(path, mode='window', fast=True)
            return np.asarray(Image.open(path).convert('RGB'), dtype=int)
        original = capture('before')
        c.set_tool('box')
        for name, gesture in [('point', lambda: click(.50,.62)),
                              ('box', lambda: drag(.37,.425,.602,.918))]:
            gesture()
            settled()
            _wait(lambda: c._contours and c._contours[0] is c.current() and not c._outlines_busy)
            def visible():
                guide = c.rasters.get(GUIDE_SLOT)
                if guide is None: return False
                guide.save(str(output/(name+'-guide.png')))
                alpha = np.asarray(Image.open(output/(name+'-guide.png')).convert('RGBA'))[:,:,3]
                filled = (alpha>75) & (alpha<120) & (np.indices(alpha.shape)[0]>alpha.shape[0]*.35)
                current = capture(name)
                diff = np.abs(original-current).max(axis=2)
                filled = np.asarray(Image.fromarray(filled).resize(diff.shape[::-1]))
                if int(filled.sum()) < 150: return False
                record[name+'_pixel_delta'] = float(np.median(diff[filled]))
                return record[name+'_pixel_delta'] > 12
            _wait(visible, 8)
            levels = len(np.unique(c.current().alpha(anchor,c.frame.rgb.shape[1::-1],styled=False)))
            record[name+'_alpha_levels'] = levels
            require(levels > 40, 'soft SAM alpha')
        return
    c.set_tool('box')
    drag(.27,.64,.73,.985)
    settled()
    original = c.selected
    first = c.current().alpha(500,(256,144),styled=False)
    c.set_tool('box')
    drag(.46,.18,.78,.84)
    settled()
    changed_box = c.current().alpha(500,(256,144),styled=False)
    require(original == c.selected and np.any(first!=changed_box), 'original == c.selected and np.any(first!=changed_box)')
    c.set_tool('positive')
    click(.602,.52)
    settled()
    c.set_tool('negative')
    click(.76,.84)
    settled()
    refined = c.current().alpha(500,(256,144),styled=False)
    require(original == c.selected and np.any(changed_box!=refined), 'original == c.selected and np.any(changed_box!=refined)')
    record['sam_refined'] = original
    for use in ('blur','mosaic'):
        c.panel.controls[use].click()
        require(c.current().use == use, 'c.current().use == use')
    c.panel.controls['mosaic'].click()
    require(c.current().use == 'none', "c.current().use == 'none'")
    c.new_mask()
    c.set_tool('pen')
    click(.52,.39)
    drag(.65,.33,.69,.37)
    drag(.72,.64,.68,.70)
    click(.56,.73)
    click(.52,.39)
    pen = c.current()
    require(pen and pen.keys[0].shape.kind == 'pen', "pen and pen.keys[0].shape.kind == 'pen'")
    anchor = c.frame.ms
    c.set_range('start_ms', 160)
    c.set_range('end_ms', 950)
    require(c.track_step == 3, 'c.track_step == 3')
    c.track('both')
    _wait(lambda: c.tracking is None,30)
    pen = c.current()
    times = [k.ms for k in pen.keys]
    status = c.panel.status.toolTip()
    record.update(anchor=anchor, keys=times, tracking_status=status)
    require(min(times) < anchor < max(times) and 'SAM 2.1' in status, (times,status))
    page.grab().save(str(output/'pen-tracked.png'))
    track, clip, _ = c.target
    page.select_cue('cue-r2')
    page.show_tool_panel('style')
    page._video_clip_selected(track.id, clip.id)
    page.cue_controller.sync_playhead_target(anchor, rule='edit', force=True)
    require(c.opened and page.context_drawer.currentIndex() == page.mask_tab_index, 'c.opened and page.context_drawer.currentIndex() == page.mask_tab_index')
    require(not page.cue_table.selectionModel().selectedRows() and not page.timeline.selected_id, 'not page.cue_table.selectionModel().selectedRows() and not page.timeline.selected_id')
    record['restored_mask_page_without_cue_selection'] = True
    page._seek(anchor/1000)
    page.timeline.set_playhead(anchor)
    c.refresh()
    _wait(lambda: c.target and c.target[1].id==clip.id and c.paused and c.frame and c.frame.ms==anchor)
    c.select(pen.id)
    _wait(lambda: c.current() and c.current().id==pen.id and c.editable())
    c.extract()
    require(len(page.project.video_tracks) == 2, 'len(page.project.video_tracks) == 2')
    page.timeline.set_visible_window(0,1200)
    page.timeline.update()
    cache = page.timeline._thumbnails
    _wait(lambda: any(abs(k[-1]-anchor)<120 and not v.isNull() for k,v in cache._cutout_images.items())
          and any(v.isNull() for v in cache._cutout_images.values()) and any(cache.samples.values()), 10)
    samples = []
    for key, image in list(cache._cutout_images.items()):
        stamp = key[-1]
        if image.isNull():
            require(not pen.active_at(stamp), 'not pen.active_at(stamp)')
            samples.append([stamp,'checker'])
        else:
            require(pen.active_at(stamp), 'pen.active_at(stamp)')
            rgba = image.convertToFormat(QImage.Format_RGBA8888)
            alpha = np.frombuffer(rgba.constBits(),dtype='u1').reshape(rgba.height(),rgba.bytesPerLine())[:,3::4]
            if alpha.max()>127 and alpha.min()==0:
                samples.append([stamp,'subject_on_checker'])
    require({s[1] for s in samples} == {'subject_on_checker','checker'}, "{s[1] for s in samples} == {'subject_on_checker','checker'}")
    record.update(cutout_samples=samples, original_samples=sum(len(v) for v in cache.samples.values()))
    timeline = page.timeline
    def painted():
        pixmap = timeline.grab()
        image = pixmap.toImage().convertToFormat(QImage.Format_RGBA8888)
        ratio = pixmap.devicePixelRatio()
        rgb = np.frombuffer(image.constBits(), dtype='u1').reshape(image.height(),image.bytesPerLine())[:, :4*image.width()].reshape(image.height(),image.width(),4)[...,:3].astype('i2')
        def area(track_id, lo, hi):
            row = timeline._video_track_rect(track_id)
            ys = slice(round((row.top()+row.height()*.30)*ratio), round((row.top()+row.height()*.75)*ratio))
            xs = slice(round(timeline._time_to_x(lo)*ratio),round(timeline._time_to_x(hi)*ratio))
            return rgb[ys,xs]
        original_track, cutout_track = page.project.video_tracks
        inside = area(cutout_track.id,525,855)
        outside = area(cutout_track.id,1000,1100)
        original_pixels = area(original_track.id,525,855)
        def colored(a):return int(np.count_nonzero(np.ptp(a,axis=2)>30))
        def checker(a):return int(sum(np.count_nonzero(np.all(a==v,axis=2)) for v in ((100,99,106),(130,129,137))))
        record['painted_pixels'] = dict(inside_subject=colored(inside), inside_checker=checker(inside),
            outside_subject=colored(outside), outside_checker=checker(outside),original_color=colored(original_pixels))
        pixmap.save(str(output/'cutout-timeline.png'))
        return (colored(inside)>15 and checker(inside)>30 and checker(outside)>30 and
                colored(outside)<max(5, colored(inside)//10) and colored(original_pixels)>colored(inside))
    _wait(painted, 6)
    page.grab().save(str(output/'cutout-editor.png'))


def start(window, output):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    from ..test_isolation import require_isolated_paths
    require_isolated_paths('mask-perf-r2')
    app = QApplication.instance()
    expected = (output/'legacy.2byteproj').resolve()
    require(expected.is_file(), 'expected.is_file()')
    record = dict(passed=False,shutdown=False,pid=os.getpid(),exe=sys.executable,
                  frozen=bool(getattr(sys,'frozen',False)),mode=os.environ['TWOBYTEASR_MASK_R2_MODE'])
    def save():
        draft = output/'result.pending'
        draft.write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding='utf8')
        draft.replace(output/'result.json')
    def shutdown():
        record['shutdown'] = True
        save()
    app.aboutToQuit.connect(shutdown)
    deadline = time.monotonic() + 23
    def check():
        page = window.built_page('studio')
        services = window.legacy.services
        warm_finished = bool(window.__dict__.get('_startup_has_painted') and services.modules is not None and not services._warming)
        if time.monotonic()<deadline and (not warm_finished or page is None or not page.project or page._project_view_state!='open'
                or getattr(page._readiness,'loading',None) and page._readiness.loading.active):
            QTimer.singleShot(45,window,check)
            return
        try:
            require(page and page.project and page._project_view_state=='open' and Path(page.project_path).resolve()==expected, "page and page.project and page._project_view_state=='open' and Path(page.project_path).resolve()==expected")
            require(not window.__dict__.get('_wait_for_startup_project'), "not window.__dict__.get('_wait_for_startup_project')")
            require(warm_finished, 'Startup recognition prewarm did not finish in the running GUI')
            record['recognition_warm_finished'] = True
            record['project'] = str(expected)
            import cv2
            import tkinter
            import tkinter.messagebox
            import numpy as np
            import numpy.core.multiarray
            record.update(cv2=cv2.__version__,cv2_file=cv2.__file__,tk_version=tkinter.Tcl().eval('info patchlevel'),numpy=np.__version__)
            if record['frozen']:
                require(Path(cv2.__file__).resolve().is_relative_to(Path(sys.executable).parent.resolve()), 'Path(cv2.__file__).resolve().is_relative_to(Path(sys.executable).parent.resolve())')
            require(cv2.cvtColor(np.zeros((4,6,3),dtype='u1'), cv2.COLOR_RGB2GRAY).shape==(4,6), "cv2.cvtColor(np.zeros((4,6,3),dtype='u1'), cv2.COLOR_RGB2GRAY).shape==(4,6)")
            if record['mode']=='legacy':
                require(page.project.video_tracks[0].clips[0].effects['redactions'][0]['id']=='saved-box-1', "page.project.video_tracks[0].clips[0].effects['redactions'][0]['id']=='saved-box-1'")
                record['magenta_fraction'] = _legacy_pixels(page,output)
                record['legacy_controls'] = True
            elif record['mode'] in ('pen','soft'):
                _interact(page,output,record)
            else:
                raise ValueError('Unknown isolated mask check')
            record['passed'] = True
        except Exception:
            record['error'] = traceback.format_exc()
        finally:
            save()
            if page and page.project and Path(page.project_path).resolve()==expected:
                page.undo_stack.setClean()
            window.close()
            QTimer.singleShot(100,app.quit)
    QTimer.singleShot(0,window,check)
