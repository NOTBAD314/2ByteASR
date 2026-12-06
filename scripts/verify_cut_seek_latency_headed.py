"""Short Windows A/B audit in a disposable profile; reports desktop frame IDs."""
import argparse
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--mpv', required=True)
    parser.add_argument('--decoder-only', action='store_true')
    parser.add_argument('--source-root', type=Path)
    parser.add_argument('--private-desktop', action='store_true')
    parser.add_argument('--silent', action='store_true')
    args = parser.parse_args()
    root = args.source_root or Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root))
    output = args.output.resolve()
    if 'tmp' not in [part.lower() for part in output.parts]:
        parser.error('output must be a new directory under tmp')
    if args.private_desktop:
        from isolated_windows_desktop import run_on_desktop
        command = [sys.executable, str(Path(__file__).resolve()),
                   *[arg for arg in sys.argv[1:] if arg != '--private-desktop']]
        process = output.with_name(output.name+'-process')
        result = run_on_desktop(command, cwd=root, env=dict(os.environ), output=process, timeout=65)
        for name in ('stdout.log', 'stderr.log'):
            print((process/name).read_text(encoding='utf8', errors='replace'), end='')
        raise SystemExit(result)
    output.mkdir(parents=True, exist_ok=False)
    os.environ['TWOBYTEASR_TEST_ROOT'] = str(output)
    from twobyteasr.test_isolation import install
    install()
    os.environ.update(LOCALAPPDATA=str(output/'local'), APPDATA=str(output/'roaming'),
                      **{'2BYTEASR_USER_DATA_ROOT': str(output/'local')},
                      TEMP=str(output), TMP=str(output), QT_QPA_PLATFORM='windows',
                      QT_SCALE_FACTOR='1', TWOBYTEASR_MPV=args.mpv)
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QApplication
    from twobyteasr.acceptance.visible_playback_audit import ScreenPixels
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.timeline.studio_edit_sequence import (
        delete_timeline_range, ensure_edit_sequence, replace_runtime_sequence, split_at_playhead,
    )
    from twobyteasr.timeline.studio_media_pool import sync_primary_video_track_from_sequence

    source = output/'frames.mp4'
    boxes = ','.join(f"drawbox=x={32+bit*48}:y=72:w=36:h=48:c=white:t=fill:enable='bitand(n,{1<<bit})'"
                     for bit in range(9))
    subprocess.run(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i','color=black:s=480x270:r=30:d=14',
                    '-f','lavfi','-i','sine=f=440:r=48000:d=14','-vf',boxes,'-c:v','libx264',
                    '-g','240','-sc_threshold','0','-c:a','aac',str(source)],check=True,timeout=25)
    targets = (1.2, 7.1, 3.2, 8.6, 1.6, 6.4, 2.8, 9.2)
    cues = []
    for index, target in enumerate(targets):
        start_ms = round((target + (3 if target >= 4 else 0)) * 1000)
        cues.append(StudioCue(f'cue{index}', start_ms, start_ms + 250, 'Seek fixture'))
    project = SubtitleProject(media=StudioMedia(path=str(source), duration_ms=14000, width=480, height=270),
                              cues=sorted(cues, key=lambda cue: cue.start_ms))
    project.validate()
    sequence = delete_timeline_range(ensure_edit_sequence(project), 4000, 7000)
    sequence = split_at_playhead(sequence, 2000)
    replace_runtime_sequence(project, sequence)
    sync_primary_video_track_from_sequence(project, sequence)
    project_path = output/'fixture.2byteproj'
    save_project(project, project_path)
    app = QApplication([])
    page = SubtitleStudioPage()
    page.resize(1180, 800)
    page.show()
    page.raise_()
    page.activateWindow()
    page.open_project(str(project_path), skip_dirty_guard=True)
    capture = None

    def until(predicate, seconds):
        deadline = time.perf_counter()+seconds
        while time.perf_counter() < deadline:
            app.processEvents()
            result = predicate()
            if result:
                return result
            time.sleep(.003)
        return None

    def frame():
        if capture is None:
            if canvas.controller.observed_property('seeking', True):
                return -1
            pts = canvas.controller.observed_property('time-pos', None)
            if pts is None:
                return -1
            if page._playback_mode == 'cut_preview' and pts >= 4:
                pts += 3
            return round(pts*30)
        pixels = capture.grab()
        return sum(1 << bit for bit in range(9) if pixels[4, centers[bit], :3].mean() > 150)

    summary = {}
    try:
        if not until(lambda: page.video._startup_state == 'READY' and not page._readiness.active, 22):
            raise RuntimeError(f'player not ready: {page.video._startup_state}')
        until(lambda: page.video.width() > 80, 2)
        canvas = page.video
        widget = canvas
        width, height = widget.width(), widget.height()
        scale = min(width/480, height/270)
        left, top = (width-480*scale)/2, (height-270*scale)/2
        origin = widget.mapToGlobal(QPoint(0,round(top+96*scale)-4))
        centers = [round(left+(50+bit*48)*scale) for bit in range(9)]
        if not args.decoder_only:
            capture = ScreenPixels(origin.x(),origin.y(),width,9)
        cut = getattr(page,'_cut_preview',None)
        if cut is not None:
            until(lambda: bool(getattr(cut,'ready',None)) or getattr(cut,'worker',None) is None, 20)
        changes = []
        seen = None
        def sample():
            nonlocal seen
            value = frame()
            if value >= 0 and value != seen:
                seen = value
                now = time.perf_counter()
                audio = page.audio_engine.clock_observation()
                delta = None
                sampled_at = audio.get('clock_perf_counter_ts', 0)
                if (0 <= now-sampled_at <= .050 and audio.get('processed_us', 0) > 0
                        and audio.get('sink_state') == 'ActiveState'
                        and (audio.get('transport_generation') or [None])[0]
                        == canvas.playback_position_snapshot().playback_generation):
                    audio_ms = audio['estimated_source_ms'] + (now-sampled_at)*1000*audio['effective_rate']
                    video_ms = value*1000/30 - (3000 if page._playback_mode == 'cut_preview' and value >= 210 else 0)
                    delta = abs(audio_ms-video_ms)
                changes.append((value,now,delta))
            return value >= 224 and len(changes)>10
        until(lambda: not canvas._seek_hold_active and not canvas._buffered_play_pending, 3)
        if canvas._seek_hold_active or canvas._buffered_play_pending:
            canvas.set_paused(True)
        if args.silent:
            page._select_silent_preview()
            canvas.set_paused(True)
            until(lambda: canvas.playback_position_snapshot().paused, .8)
        page._toggle_playback()
        until(sample, 9)
        summary['route'] = page._playback_mode
        summary['silent'] = args.silent
        summary['transport'] = dict(visible=canvas._navigation_visible, paused=canvas._paused,
                                    buffering=canvas._buffered_play_pending,
                                    audio=str(page.audio_engine.playback_readiness()))
        summary['evidence'] = 'mpv observed time-pos (not presentation)' if args.decoder_only else 'desktop pixels'
        summary['changes'] = len(changes)
        summary['frame_range'] = [min((row[0] for row in changes), default=-1), seen]
        for name, low, high in [('razor',55,65),('delete',114,216)]:
            before = [row for row in changes if low <= row[0] <= (59 if name=='razor' else 119)]
            after = [row for row in changes if (60 if name=='razor' else 210) <= row[0] <= high]
            if before and after:
                window = before[-5:] + after[:5]
                summary[name] = dict(bridge_ms=1000*(after[0][1]-before[-1][1]),
                    max_gap_ms=1000*max(two[1]-one[1] for one,two in zip(window,window[1:])),
                    av_clock_max_ms=max((row[2] for row in window if row[2] is not None),default=None),
                    av_clock_samples=sum(row[2] is not None for row in window),
                    bridge_frames=[before[-1][0],after[0][0]])
        summary['deleted_frames_seen'] = sorted({row[0] for row in changes if 120 <= row[0] < 210})
        canvas.set_paused(True)
        until(lambda: canvas.playback_position_snapshot().paused,.8)
        drag_times = []
        for kind in ('click','scrub_release','cue_start','shortcut_command'):
            times = []
            posts = []
            for target in targets:
                if kind in ('cue_start', 'shortcut_command'):
                    projected = [cue for cue in page.timeline._cues_by_start if cue.start_ms == round(target * 1000)]
                    if len(projected) != 1:
                        raise RuntimeError(f'Expected one projected subtitle at {target}, found {len(projected)}')
                    cue_id = projected[0].id
                    page.select_cue(cue_id)
                if kind == 'scrub_release':
                    page.timeline._scrub_drag = True
                    for step in range(7):
                        drag_target = target-.3+.04*step
                        drag_expected = round((drag_target+(3 if drag_target>=4 else 0))*30)
                        drag_started = time.perf_counter()
                        page.timeline.seek_requested.emit(drag_target)
                        if step < 6:
                            until(lambda: False,.010)
                    drag_observed = until(lambda: time.perf_counter() if abs(frame()-drag_expected)<=1 else None,.160)
                    if drag_observed:
                        drag_times.append((drag_observed-drag_started)*1000)
                expected = round((target+(3 if target>=4 else 0))*30)
                started = time.perf_counter()
                page.timeline._scrub_drag = False
                if kind == 'cue_start':
                    page.timeline.cue_start_requested.emit(cue_id)
                elif kind == 'shortcut_command':
                    page._jump_current_subtitle_boundary()
                else:
                    page.timeline.scrub_finished.emit(target)
                observed = until(lambda: time.perf_counter() if abs(frame()-expected)<=1 else None,1.8)
                if observed:
                    times.append((observed-started)*1000)
                trace = canvas._active_seek_trace or {}
                post = trace.get('markers',{}).get('T3_seek_command_posted')
                if post and post >= started:
                    posts.append((post-started)*1000)
            summary[kind] = dict(attempts=len(targets), hits=len(times), p50_ms=percentile(times,.5), p95_ms=percentile(times,.95),
                                 post_p50_ms=percentile(posts,.5), post_p95_ms=percentile(posts,.95))
        summary['drag_latest'] = dict(hits=len(drag_times), budget_ms=160,
            p50_ms=percentile(drag_times,.5), p95_ms=percentile(drag_times,.95))
        print(json.dumps(summary, indent=2), flush=True)
        (output/'metrics.json').write_text(json.dumps(summary,indent=2),encoding='utf8')
        if not {'razor', 'delete'} <= summary.keys() or summary['deleted_frames_seen']:
            raise RuntimeError('did not verify both cut boundaries without deleted frames')
    finally:
        if capture is not None:
            capture.close()
        page.close_page()
        app.processEvents()


def percentile(values, fraction):
    return round(sorted(values)[math.ceil(len(values)*fraction)-1],2) if values else None


if __name__ == '__main__':
    main()
