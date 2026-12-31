"""From the export button to the first encoded picture, in the real window, on a finished project.

    python -X utf8 scripts/benchmark_export_start_headed.py --project X.2byteproj --output <new folder on C:>
        [--source <tree>] [--encoder h264_nvenc] [--range START END (seconds)] [--whole] [--advanced]

The project is copied into the test's own library first. The window lives on its own desktop.
"""
import argparse
import collections
import json
import os
from pathlib import Path
import shutil
import sys
import threading
import time
import traceback

HERE = Path(__file__).resolve().parents[1]


def run(options):
    folder, source = Path(options.output), Path(options.source).resolve()
    sys.path.insert(0, str(source))
    os.chdir(source)
    from twobyteasr.test_isolation import install, install_pytest_network_guard
    install()
    install_pytest_network_guard()
    from PySide6.QtCore import QSettings, Qt, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from twobyteasr import i18n
    from twobyteasr.design import transitions
    from twobyteasr.design.theme_manager import apply_application_theme
    from twobyteasr.playback import playback_gc_budget as gc_budget
    from twobyteasr.projects import studio_project as sp
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    assert sp.studio_data_root().resolve().is_relative_to(folder.resolve())
    i18n._CURRENT_LANGUAGE_CACHE = 'zh-Hans'
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(folder / 'qsettings'))
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    gc_budget.install_gui_thread_collector(app)
    apply_application_theme(app)
    transitions.install(app)
    errors = []

    def failure(*args):
        traceback.print_exception(*args)
        errors.append(str(args[1]))
    sys.excepthook = failure
    # Who ends the managed document, if anybody does.
    from twobyteasr.projects.save_ownership import SaveOwner
    retired, retire = [], SaveOwner.retire

    def noted(self):
        if not self.legacy:
            retired.append(dict(phase=phase[0], stack=[f'{Path(row.filename).name}:{row.lineno}:{row.name}'
                                                       for row in traceback.extract_stack(limit=14)[:-1]][::-1]))
        return retire(self)
    SaveOwner.retire = noted
    given = Path(options.project)
    path = sp.project_library_root() / 'bench' / given.name
    path.parent.mkdir(parents=True, exist_ok=True)
    for item in (given, *given.parent.glob('recognition_evidence*')):
        shutil.copy2(item, path.parent / item.name)
    phase = ['open']
    page = SubtitleStudioPage()
    page.resize(1700, 980)
    page.show()
    page.activateWindow()
    beats, last = [], [time.perf_counter()]
    pulse = QTimer()
    pulse.setTimerType(Qt.PreciseTimer)
    pulse.setInterval(4)

    def beat():
        now = time.perf_counter()
        beats.append((now, (now - last[0]) * 1000))
        last[0] = now
    pulse.timeout.connect(beat)
    pulse.start()
    stops, main_id = [], threading.get_ident()

    def sample():
        while True:
            time.sleep(.015)
            late = time.perf_counter() - last[0]
            frame = sys._current_frames().get(main_id) if late >= .05 else None
            stack = []
            while frame is not None and len(stack) < 12:
                name = Path(frame.f_code.co_filename).name
                if name != Path(__file__).name:
                    stack.append(f'{name}:{frame.f_lineno}:{frame.f_code.co_name}')
                frame = frame.f_back
            if not stack:
                continue
            if stops and stops[-1]['beat'] == last[0]:
                stops[-1]['ms'] = late * 1000
                stops[-1]['stacks'][' < '.join(stack[:7])] += 1
            else:
                stops.append(dict(beat=last[0], phase=phase[0], ms=late * 1000,
                                  stacks=collections.Counter([' < '.join(stack[:7])])))
    threading.Thread(target=sample, daemon=True).start()

    def wait(predicate, name, timeout=60):
        end = time.monotonic() + timeout
        while not predicate():
            app.processEvents()
            if errors or time.monotonic() > end:
                raise AssertionError((name, errors, page.save_state.text()))
            time.sleep(.001)

    def settle(seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            app.processEvents()
            time.sleep(.001)

    def longest(since, until=None):
        return round(max((gap for at, gap in beats if at >= since and (until is None or at <= until)), default=0), 1)

    result = dict(retired=retired, options=vars(options), project_bytes=path.stat().st_size, actions={})
    ready, began = [], time.perf_counter()
    page.open_project(path, on_ready=lambda: ready.append(True))
    wait(lambda: ready, 'open', 300)
    settle(3)
    result['open_s'] = round(time.perf_counter() - began, 2)
    from twobyteasr.projects.document_read import read_records_only
    owner = vars(page.project).get('_formal_owner')
    result['captions'] = len(read_records_only(page.project))
    if options.range:
        from twobyteasr.projects.project_range import set_range
        set_range(page.project, int(options.range[0] * 1000), int(options.range[1] * 1000), page.undo_stack)
        settle(1)
    result['legacy_before'] = getattr(owner, 'legacy', None)

    def action(name, call, done=lambda: True, rest=1.5, timeout=240):
        phase[0] = name
        mark = time.perf_counter()
        call()
        returned = time.perf_counter()
        wait(done, name, timeout)
        shown = time.perf_counter()
        settle(rest)
        result['actions'][name] = dict(returned_ms=round((returned - mark) * 1000, 1), ready_ms=round((shown - mark) * 1000, 1),
                                       longest_stop_ms=longest(mark))
        print(name, result['actions'][name], flush=True)
    action('open export page', lambda: QTest.mouseClick(page.studio_render_button, Qt.LeftButton),
           lambda: page.export_workspace is not None and page.export_workspace.isVisible())
    space = page.export_workspace
    result['legacy_page_open'] = getattr(owner, 'legacy', None)
    out = folder / 'exports'
    out.mkdir(exist_ok=True)
    space.directory.setText(str(out))
    space.filename.setText('film')
    settle(1)
    wait(lambda: space.encoder.findData(options.encoder) >= 0, 'encoder offered', 90)      # the scan runs in the background
    settle(1)
    index = space.encoder.findData(options.encoder)
    action('choose encoder', lambda: space.encoder.setCurrentIndex(index))
    action('burn off', lambda: space.burn_captions.setChecked(False))
    action('burn on', lambda: space.burn_captions.setChecked(True))
    page.grab().save(str(folder / 'setup.png'))
    timeline, first, finished = [], {}, []
    mark = [0.]

    def progress(_generation, payload):
        now = time.perf_counter() - mark[0]
        label = payload.get('step') or payload.get('stage_label') or payload.get('stage') or ''
        if not timeline or timeline[-1]['label'] != label:
            timeline.append(dict(label=str(label), at=round(now, 2), message=str(payload.get('message') or '')[:80]))
        timeline[-1]['until'] = round(now, 2)
        done = str(payload.get('out_time_us') or payload.get('out_time_ms') or '0')
        if 'encoded' not in first and (str(payload.get('frame') or '0').strip() not in ('0', '') and done.lstrip('-').isdigit() and int(done) > 0):
            first['encoded'] = round(now, 2)
    space.progress_updated.connect(progress)
    space.render_succeeded.connect(lambda path: finished.append(('ok', str(path))))
    space.render_failed.connect(lambda text: finished.append(('failed', str(text))))
    phase[0] = 'start'
    shots = [.3, 1.5, 4.]
    mark[0] = time.perf_counter()
    QTest.mouseClick(space.export_button, Qt.LeftButton)
    result['start_returned_ms'] = round((time.perf_counter() - mark[0]) * 1000, 1)
    texts = []
    end = time.monotonic() + options.limit

    def said():
        running = space.exporting_page
        words = [space.processing_title.text(), space.processing_info.text(), space.current_stage_title.text(), running.roll_count.text(),
                 getattr(running, 'roll_title', space.processing_title).text()]
        now = round(time.perf_counter() - mark[0], 2)
        if not texts or texts[-1]['text'] != words:
            texts.append(dict(at=now, text=words))
    encoded_until = None
    while time.monotonic() < end and not finished and not errors:
        app.processEvents()
        said()
        now = time.perf_counter() - mark[0]
        if shots and now >= shots[0]:
            page.grab().save(str(folder / f'at-{shots.pop(0)}s.png'))
        if 'encoded' in first and encoded_until is None:
            encoded_until = time.monotonic() + 4
            page.grab().save(str(folder / 'first-encoded.png'))
        if encoded_until and not options.whole and not options.range and time.monotonic() > encoded_until:
            break
        time.sleep(.002)
    page.grab().save(str(folder / 'encoding.png'))
    result.update(first_encoded_s=first.get('encoded'), steps=timeline, said=texts[:60], finished=finished, longest_stop_ms=longest(mark[0]),
                  total_s=round(time.perf_counter() - mark[0], 2), errors=errors, legacy_after=getattr(owner, 'legacy', None))
    result['stops'] = [dict(phase=row['phase'], ms=round(row['ms']), stacks=row['stacks'].most_common(2))
                       for row in sorted(stops, key=lambda row: -row['ms'])[:14] if row['phase'] != 'open']
    if not finished:
        space._cancelled.set()
        cancelled = time.perf_counter()
        wait(lambda: space._worker is None or not space._worker.is_alive(), 'cancel', 60)
        result['cancel_s'] = round(time.perf_counter() - cancelled, 2)
        settle(1)
        result['left_after_cancel'] = [p.name for p in out.iterdir()]
    (folder / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps({key: value for key, value in result.items() if key not in ('stops', 'said', 'options')}, ensure_ascii=False), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--project', required=True)
    parser.add_argument('--output', required=True)
    parser.add_argument('--source', default=str(HERE))
    parser.add_argument('--encoder', default='h264_nvenc')
    parser.add_argument('--range', nargs=2, type=float)
    parser.add_argument('--whole', action='store_true')
    parser.add_argument('--limit', type=int, default=240)
    parser.add_argument('--timeout', type=int, default=560)
    parser.add_argument('--child', action='store_true')
    options = parser.parse_args()
    if options.child:
        code = 0
        try:
            run(options)
        except BaseException:
            traceback.print_exc()
            code = 1
        sys.stdout.flush()
        sys.stderr.flush()
        import ctypes
        kernel = ctypes.WinDLL('kernel32')
        kernel.GetCurrentProcess.restype = ctypes.c_void_p
        kernel.TerminateProcess(ctypes.c_void_p(kernel.GetCurrentProcess()), code)
    folder = Path(options.output).resolve()
    (folder / 'tmp').mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(HERE))
    from scripts.isolated_windows_desktop import run_on_desktop
    env = dict(os.environ, TWOBYTEASR_TEST_ROOT=str(folder), TEMP=str(folder / 'tmp'), TMP=str(folder / 'tmp'),
               PYTHONUTF8='1', QT_QPA_PLATFORM='windows')
    command = [sys.executable, '-X', 'utf8', str(Path(__file__).resolve()), *sys.argv[1:], '--child']
    code = run_on_desktop(command, cwd=options.source, env=env, output=folder, timeout=options.timeout)
    print((folder / 'stdout.log').read_text('utf-8', 'replace')[-5000:])
    if code:
        print((folder / 'stderr.log').read_text('utf-8', 'replace')[-4000:])
    return code


if __name__ == '__main__':
    sys.exit(main())
