"""Time Studio edit handlers and sample real window pixels on an isolated project copy."""
import argparse
import cProfile
import json
import os
from pathlib import Path
import shutil
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('project', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--play', action='store_true')
    parser.add_argument('--play-only', action='store_true')
    parser.add_argument('--trace-owner', action='store_true')
    parser.add_argument('--profile-click', action='store_true')
    parser.add_argument('--profile-play', action='store_true')
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    path = out / 'working.2byteproj'
    shutil.copyfile(args.project, path)
    os.environ.update(TWOBYTEASR_TEST_ROOT=str(out/'profile'), LOCALAPPDATA=str(out/'local'),
                      APPDATA=str(out/'roaming'), QT_QPA_PLATFORM='windows',
                      TWOBYTEASR_SKIP_FIRST_RUN_WIZARD='1', PYTHONUTF8='1',
                      PATH=str(ROOT/'tools/mpv') + os.pathsep + os.environ['PATH'])
    os.environ['2BYTEASR_USER_DATA_ROOT'] = str(out/'local')
    from twobyteasr.test_isolation import install
    install()
    from PySide6.QtCore import QPoint, Qt, QEvent
    from PySide6.QtWidgets import QApplication
    from PySide6.QtTest import QTest
    from PySide6.QtGui import QImage
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.studio.tool_panel_pages import show_tool_panel
    from twobyteasr.studio.video_keyframe_editor import property_command, MOTION
    import numpy as np
    class TimedApplication(QApplication):
        watch = None
        playback_start = None
        slow_events = []
        def notify(self, target, event):
            if self.watch and target is self.watch[0] and event.type() in self.watch[1]:
                start = time.perf_counter_ns()
                try:
                    return super().notify(target,event)
                finally:
                    self.watch[1][event.type()].append(round((time.perf_counter_ns()-start)/1e6,3))
            if self.playback_start is not None:
                start = time.perf_counter()
                pr = None
                if (args.profile_play and start-self.playback_start < 3 and not getattr(self, '_profiling', False)
                        and event.type() in (QEvent.UpdateRequest, QEvent.Timer)):
                    pr = cProfile.Profile()
                    self._profiling = True
                    pr.enable()
                try:
                    return super().notify(target,event)
                finally:
                    if pr:
                        pr.disable()
                        self._profiling = False
                    dt = time.perf_counter()-start
                    if pr and dt > .03:
                        pr.dump_stats(str(out/f"play-{int((start-self.playback_start)*1000)}-{int(dt*1000)}.prof"))
                    if dt > .030:
                        try:
                            parent = target.parent()
                            self.slow_events.append([round(start-self.playback_start,3),round(dt*1000,2),
                                type(target).__name__,target.objectName(),type(parent).__name__,event.type().name])
                        except RuntimeError:
                            pass
            return super().notify(target,event)
    app = TimedApplication([])
    retirement = []
    if args.trace_owner:
        import traceback
        from twobyteasr.projects.save_ownership import SaveOwner
        retire = SaveOwner.retire
        def observed_retire(owner):
            if not owner.legacy:
                retirement.append(dict(bound=owner.studio_bound, trace=traceback.format_stack(limit=15)))
            return retire(owner)
        SaveOwner.retire = observed_retire
    page = SubtitleStudioPage()
    page.resize(1440, 900)
    page.show()
    page.activateWindow()
    def wait(ms, ready=None):
        end = time.perf_counter() + ms/1000
        while time.perf_counter() < end:
            app.processEvents()
            if ready and ready(): return True
            time.sleep(.002)
        return False
    data = json.loads(path.read_bytes())
    result = dict(project=dict(duration_ms=data['media']['duration_ms'], cues=len(data['cues']),
                  evidence_records=len(data['asr_evidence']),
                  evidence_json_bytes=len(json.dumps(data['asr_evidence'], ensure_ascii=False).encode())))
    del data
    def record():
        if args.trace_owner: result['owner_retirement'] = retirement
        (out/'metrics.json').write_text(json.dumps(result, indent=2), 'utf8')
    try:
        opened = []
        page.open_project(path, on_ready=lambda: opened.append(True))
        assert wait(45000, lambda: opened and page.video._startup_state == 'READY'), page.video._startup_state
        track = page.project.video_tracks[0]
        page._video_clip_selected(track.id, track.clips[0].id)
        show_tool_panel(page, 'video')
        wait(900)
        for kind in (() if args.play_only else ('shortcut', 'razor', 'diamond')):
            times = result[kind] = []
            page.timeline.set_tool_mode('razor' if kind == 'razor' else 'selection')
            def forbidden_calls():
                return len(getattr(page.video, '_key_latency_seeks', ()))
            if kind == 'shortcut':
                old_seek = page.video.seek
                page.video._key_latency_seeks = []
                def counted_seek(*args, **kwargs):
                    page.video._key_latency_seeks.append(kwargs.get('accurate', False))
                    return old_seek(*args, **kwargs)
                page.video.seek = counted_seek
            for i in range(20 if kind == 'diamond' else 5):
                stamp = 30000 + (i + (5 if kind == 'razor' else 0)) * 1000 if kind != 'diamond' else 41000 + (i % 10)*120
                page._seek(stamp/1000, cut_jump=True)
                wait(360)
                page.timeline.set_playhead(stamp)
                track = page.project.video_tracks[0]
                clip = next(c for c in track.clips if c.timeline_in_ms <= stamp < c.timeline_out_ms)
                if kind == 'diamond' and page.timeline.selected_video_clip_id != clip.id:
                    page._video_clip_selected(track.id, clip.id)
                    wait(180)
                    page.timeline.set_playhead(stamp)
                page.timeline.setFocus()
                if kind == 'razor':
                    page.timeline.center_playhead(stamp,force=True)
                    rect = page.timeline._video_track_rect(track.id)
                    hit = QPoint(round(page.timeline._time_to_x(stamp)), round(rect.center().y()))
                    QTest.mouseMove(page.timeline, hit)
                    wait(45)
                if kind == 'diamond':
                    button = page.video_motion_list.rows['position'].keys.diamond
                    app.watch = (button,{QEvent.MouseButtonRelease:result.setdefault('diamond_dispatch',[]),
                                         QEvent.MouseButtonPress:result.setdefault('diamond_press',[])})
                before = page.undo_stack.index()
                profile = cProfile.Profile() if args.profile_click and kind == 'diamond' and i in (0,3,7) else None
                if profile: profile.enable()
                seeks = forbidden_calls()
                start = time.perf_counter_ns()
                if kind == 'shortcut':
                    QTest.keyClick(page.timeline, Qt.Key_K, Qt.ControlModifier, delay=0)
                elif kind == 'razor':
                    QTest.mouseClick(page.timeline, Qt.LeftButton, pos=hit, delay=0)
                else:
                    QTest.mouseClick(button, Qt.LeftButton, delay=0)
                times.append(round((time.perf_counter_ns()-start)/1e6,3))
                app.watch = None
                if profile:
                    profile.disable()
                    profile.dump_stats(str(out/f"click-{i}.prof"))
                result.setdefault('edit_seek_calls',[]).append(forbidden_calls()-seeks)
                record()
                assert page.undo_stack.index() == before + 1, (kind, i, page.save_state.text())
                if kind == 'diamond':
                    assert button.text() == ('◆' if i < 10 else '◇')
                    assert (stamp in [k[0] for k in clip.effects.get(MOTION, {}).get('position_x', ())]) == (i < 10)
                wait(65)
            if max(times) > (10 if kind == 'diamond' else 15):
                pr = cProfile.Profile()
                pr.enable()
                if kind == 'diamond': page.video_motion_list.rows['position'].keys.diamond.click()
                elif kind == 'shortcut':
                    page.timeline.set_playhead(43200)
                    QTest.keyClick(page.timeline, Qt.Key_K, Qt.ControlModifier, delay=0)
                else: page._razor_video_at(42500)
                pr.disable()
                pr.dump_stats(str(out/(kind+'.prof')))
        if args.play or args.play_only:
            # One continuous motion across a split. Undo all test edits first.
            while page.undo_stack.canUndo(): page.undo_stack.undo()
            track = page.project.video_tracks[0]
            clip = track.clips[0]
            page._video_clip_selected(track.id, clip.id)
            k = lambda a,b: [[20000,a,'linear'],[38000,b,'linear']]
            motion = {'scale_x':k(1,1.25),'scale_y':k(1,1.25),'position_x':k(.5,.54)}
            page.undo_stack.push(property_command(page.project,track.id,clip.id,MOTION,clip.effects.get(MOTION),motion,'验收'))
            page._razor_video_clip_at(track.id,clip.id,29000)
            page._seek(21.,cut_jump=True)
            wait(1200)
            import subprocess
            scene = page.video_compositor
            # Capture the canvas with a separate process. A synchronous Qt
            # screen grab on every GUI tick substantially distorts cadence.
            rect = scene.rect().adjusted(8,8,-8,-8)
            ratio = scene.devicePixelRatioF()
            pixels_path = out/'canvas.gray'
            relative = scene.mapTo(page,rect.topLeft())
            x,y = round(relative.x()*ratio),round(relative.y()*ratio)
            w,h = round(rect.width()*ratio),round(rect.height()*ratio)
            result['capture_rect'] = [x,y,w,h, page.width(),page.height(),ratio]
            page.video.controller.screenshot_to_file(out/'mpv-before.png', mode='window',fast=True)
            ff = subprocess.Popen(['ffmpeg','-nostdin','-v','error','-y','-f','lavfi',
                '-i',f'gfxcapture=hwnd={int(page.winId())}:max_framerate=60:capture_cursor=0',
                '-t','17','-vf',f'hwdownload,format=bgra,crop={w}:{h}:{x}:{y},scale=160:90',
                '-pix_fmt','gray','-fps_mode','vfr','-f','rawvideo',str(pixels_path)],
                creationflags=subprocess.CREATE_NO_WINDOW)
            guards = {'relayout':0, 'unpolish':0}
            strip = page.keyframe_page.strip
            style = page.video_motion_list.rows['position'].keys.diamond.style()
            def guard(obj, name):
                original = getattr(obj,name)
                def wrapped(*args,**kwargs):
                    guards[name] += 1
                    return original(*args,**kwargs)
                setattr(obj,name,wrapped)
            guard(strip,'relayout')
            guard(style,'unpolish')
            if not wait(4000,lambda: pixels_path.is_file() and pixels_path.stat().st_size > 0):
                ff.kill()
                ff.wait(timeout=5)
                raise RuntimeError("WGC did not deliver the first frame")
            app.playback_start = time.perf_counter()
            page._toggle_playback()
            positions, pixels, epochs, interval = [], [], [], []
            start = time.perf_counter()
            last = 0
            while time.perf_counter()-start < 15:
                app.processEvents()
                now = time.perf_counter()-start
                stamp = page.timeline.playhead_ms
                if not positions or positions[-1][1] != stamp:
                    positions.append([round(now,4),stamp])
                if now-last >= .016:
                    interval.append(round((now-last)*1000,2))
                    last = now
                    epochs.append(page.video._video_overlay_epoch)
                time.sleep(.001)
            app.playback_start = None
            result['gui_events_over_30ms'] = app.slow_events
            page.video.set_paused(True)
            wait(180)
            page.video.controller.screenshot_to_file(out/'mpv-after.png', mode='window', fast=True)
            try:
                assert ff.wait(timeout=10) == 0
            finally:
                if ff.poll() is None:
                    ff.kill()
                    ff.wait()
            samples = np.fromfile(pixels_path, np.uint8).reshape(-1,160*90)
            pixels = samples.mean(axis=1).round(2).tolist()
            for index in (0, len(samples)//2, len(samples)-1):
                if len(samples)>index:
                    from PIL import Image
                    Image.fromarray(samples[index].reshape(90,160)).save(out/f'canvas-{index}.png')
            from PIL import Image
            correlations = []
            for ref, sample in [('mpv-before.png',samples[0]),('mpv-after.png',samples[-1])]:
                with Image.open(out/ref) as full:
                    inset = round(8*ratio)
                    ref_image = full.convert('L').crop((inset,inset,full.width-inset,full.height-inset))
                    reference = np.asarray(ref_image.resize((160,90))).ravel()
                correlations.append(float(np.corrcoef(reference,sample)[0,1]))
            result['window_source_correlations'] = correlations
            result['capture_verified'] = min(correlations) > .7
            pixels_path.unlink()
            result['panels'] = guards
            result['play'] = dict(positions=positions,means=pixels,epochs=epochs,sampling_ms=interval,
                    geometry=getattr(page.video.controller,'_requested_geometry',None),
                    worker=bool(scene._async_compositor),
                    mpv_properties={key: page.video.controller.get_property(key) for key in
                                    ('video-scale-x','video-scale-y','video-pan-x','video-pan-y')})
        result['view_errors'] = page.project._studio_state_runtime.subscriber_errors
        record()
    finally:
        page.undo_stack.setClean()
        page.close_page()
        page.close()
        app.processEvents()


if __name__ == '__main__':
    main()
