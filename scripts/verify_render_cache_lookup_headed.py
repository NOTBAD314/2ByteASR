"""Real window, real worker: finished render-cache blocks survive an edit and a reopen with automatic rendering off.

Private desktop and a disposable project (``verify_prerender_headed.fixture``: one film and three overlays, the
last two given one clip per second here so an edit leaves other blocks alone). 「渲染工作区」 renders it once; then
a composition edit, a keyframe edit and a reopen must bring the untouched blocks back without rendering, and
playback must take its pictures from them. Offline; the pointer and the user's desktop are not touched.

    python -X utf8 scripts/verify_render_cache_lookup_headed.py --output <local tmp folder>/<new> --tools <tree>/tools
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]


def split_overlays(path):
    """Overlay tracks in one-second clips, each with its own rotation keys."""
    from copy import deepcopy
    from twobyteasr.projects.studio_project import load_project, save_project
    project = load_project(path)
    for track in project.video_tracks[1:]:
        whole = track.clips[0]
        track.clips = []
        for n in range(4):
            clip = deepcopy(whole)
            clip.id = f'{whole.id}-{n}'
            clip.timeline_in_ms = clip.source_in_ms = n * 1000
            clip.timeline_out_ms = clip.source_out_ms = (n + 1) * 1000
            clip.effects['video_keyframes'] = {'rotation': [[n * 1000, 0, 'linear'], [(n + 1) * 1000, 40, 'linear']]}
            track.clips.append(clip)
    return save_project(project, path)


def audit(out):
    import faulthandler
    faulthandler.enable()
    from twobyteasr.test_isolation import install
    install()
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtWidgets import QApplication
    from twobyteasr.projects.studio_project import studio_data_root
    from twobyteasr.studio import studio_prerender
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.timeline.clip_effect_command import property_command
    from twobyteasr.timeline.studio_media_commands import media_graph_command
    from verify_prerender_headed import fixture
    app = QApplication([])
    path = split_overlays(fixture(out, 'effects', 4))
    report, requests = dict(checks=[]), []

    def check(name, good, detail=None):
        report['checks'].append(dict(name=name, passed=bool(good), detail=detail))
        print(('ok   ' if good else 'FAIL ') + name, detail, flush=True)

    def until(fn, seconds):
        end = time.perf_counter() + seconds
        while time.perf_counter() < end:
            app.processEvents()
            if value := fn():
                return value
            time.sleep(.002)
        return None

    supervise = studio_prerender.supervise
    studio_prerender.supervise = lambda request, *rest: (requests.append(bool(request['lookup'])), supervise(request, *rest))

    def files():
        return {str(p.name): p.stat().st_mtime_ns for p in (studio_data_root() / 'render-cache').glob('*/*.mkv')}

    def opened():
        page = SubtitleStudioPage()
        page.resize(1100, 700)
        page.show()
        page.open_project(str(path), skip_dirty_guard=True)
        assert until(lambda: page.project and not page._readiness.active and page.video._startup_state == 'READY', 40), 'open'
        return page

    def blocks(area):
        return {n: bool(row['path']) for n, row in sorted(area.rows.items())}

    def quiet(edit, seconds=2.7):
        """Longest GUI pause after an edit that has nothing to look for: the comparison for ``looked``."""
        beats = []
        timer = QTimer(); timer.setTimerType(Qt.TimerType.PreciseTimer); timer.setInterval(4)
        timer.timeout.connect(lambda: beats.append(time.perf_counter()))
        edit()
        timer.start()
        until(lambda: False, seconds)
        timer.stop()
        return round(max((b - a for a, b in zip(beats, beats[1:])), default=0) * 1000, 1)

    def looked(area, label, edit):
        """Run ``edit`` and report how the index comes back."""
        before, began, beats = len(requests), time.perf_counter(), []
        timer = QTimer(); timer.setTimerType(Qt.TimerType.PreciseTimer); timer.setInterval(4)
        timer.timeout.connect(lambda: beats.append(time.perf_counter()))
        edit()
        edited = time.perf_counter()
        timer.start()
        done = until(lambda: len(requests) > before and area.complete, 40)
        timer.stop()
        return dict(step=label, done=bool(done), seconds=round(time.perf_counter() - edited, 2), edit_ms=round((edited - began) * 1000),
                    passes=requests[before:], blocks=blocks(area), runs=sum(bool(r.get('run')) for r in area.rows.values()),
                    gui_max_ms=round(max((b - a for a, b in zip(beats, beats[1:])), default=0) * 1000, 1))

    page = opened()
    try:
        area = page._render_work_area
        until(lambda: False, 4)
        check('a project nothing was rendered for starts no process', not requests, requests)

        def fade():
            def mutate(project):
                project.video_tracks[1].clips[0].transform.opacity = .5
            page.undo_stack.push(media_graph_command(page.project, 'opacity', mutate))
        plain = [quiet(step) for step in (fade, page.undo_stack.undo) * 2]
        check('the same edit and undo without blocks look for nothing', not requests, dict(gui_max_ms=plain))
        began = time.perf_counter()
        area.action.trigger()
        assert until(lambda: area.complete or area.error, 240), ('render timeout', area.starts)
        manual = blocks(area)
        stored = files()
        check('「渲染工作区」 rendered every block', not area.error and manual and all(manual.values()),
              dict(error=area.error, blocks=manual, seconds=round(time.perf_counter() - began, 1), codec=area.codec_info))

        track = page.project.video_tracks[1]
        clip = track.clips[0]

        state = looked(area, 'composition edit', fade)
        kept = [n for n, ready in state['blocks'].items() if ready]
        check('an edit in second 0 keeps seconds 1–3, without rendering',
              state['done'] and state['passes'] == [True] * len(state['passes']) and not state['blocks'].get(0, True)
              and kept == [n for n in manual if n >= 60] and files() == stored and state['runs'] == len(kept), state)

        state = looked(area, 'undo', page.undo_stack.undo)
        check('undo brings the first block back too', state['done'] and all(state['blocks'].values())
              and state['blocks'].keys() == manual.keys() and files() == stored, state)

        curve = clip.effects['video_keyframes']['rotation']

        def turn():
            keys = dict(clip.effects['video_keyframes'], rotation=[curve[0], [curve[1][0], 25, 'linear']])
            page.undo_stack.push(property_command(page.project, track.id, clip.id, 'video_keyframes',
                                                  clip.effects['video_keyframes'], keys, 'rotation'))
        state = looked(area, 'keyframe edit', turn)
        check('a keyframe edit keeps the others and joins them again', state['done'] and not state['blocks'].get(0, True)
              and state['runs'] == len(manual) - 1 and files() == stored, state)
        looked(area, 'undo', page.undo_stack.undo)
        until(lambda: False, 3)
        count = len(requests)
        until(lambda: False, 4)
        check('a paused studio does not look again by itself', len(requests) == count, requests)
    finally:
        page.close_page(); page.close(); app.processEvents()

    page = opened()
    try:
        area = page._render_work_area
        before = len(requests)
        until(lambda: area.complete and area.rows, 40)
        check('the reopened project finds its blocks', all(blocks(area).values()) and blocks(area).keys() == manual.keys()
              and set(requests[before - 1:]) <= {True} and files() == stored, dict(blocks=blocks(area), passes=requests))
        for row in area.rows.values():      # this short scene may play fast enough live; the check is about the route
            area.proven[row['key']] = True
        area.judge()
        page.video.set_paused(True)
        page._seek(.3)
        until(lambda: not page.video._seek_hold_active and not page.video.playback_position_snapshot().exact_seek_pending, 3)
        until(lambda: False, .6)
        began = time.perf_counter()
        page.video.set_paused(False)
        until(lambda: time.perf_counter() - began >= 2.2, 3)
        page.video.set_paused(True)
        worker = page.video_compositor._async_compositor       # made when playback first needs it
        samples = [s for s in list(getattr(worker, 'samples', ())) if s.get('submitted_at', 0) >= began]
        cached = sum(bool(s.get('render_chunk')) for s in samples)
        check('playback shows pictures from the blocks', cached > 0, dict(cached=cached, samples=len(samples)))
        page.grab().save(str(out / 'reopened.png'))
    finally:
        (out / 'result.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')
        page.close_page(); page.close(); app.processEvents()
    return 0 if all(row['passed'] for row in report['checks']) else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--tools', type=Path, required=True)
    parser.add_argument('--inside', action='store_true')
    args = parser.parse_args()
    out = args.output.resolve()
    sys.path.insert(0, str(ROOT))
    if args.inside:
        return audit(out)
    from isolated_windows_desktop import run_on_desktop
    if 'tmp' not in out.parts:
        raise ValueError('use a new directory under tmp')
    out.mkdir(parents=True, exist_ok=False)
    tools = args.tools.resolve()
    env = dict(os.environ, TWOBYTEASR_TEST_ROOT=str(out / 'data'), QT_QPA_PLATFORM='windows', QT_SCALE_FACTOR='1.75',
               TWOBYTEASR_MPV=str(next((tools / 'mpv').rglob('mpv.exe'))),
               TWOBYTEASR_FFMPEG=str(next((tools / 'ffmpeg').rglob('ffmpeg.exe'))))
    code = run_on_desktop([sys.executable, '-X', 'utf8', str(Path(__file__).resolve()), *sys.argv[1:], '--inside'],
                          cwd=ROOT, env=env, output=out / 'process', timeout=420)
    print((out / 'process' / 'stdout.log').read_text('utf8', 'replace'))
    print(f'private desktop exit: {code}', flush=True)
    return 0 if code == 0 else 1


if __name__ == '__main__':
    raise SystemExit(main())
