"""Measure real Qt filter clicks and Studio history dispatch with a matched writer in an isolated desktop."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
from math import ceil
import os
from pathlib import Path
import sys
from time import perf_counter
from types import SimpleNamespace


def summary(values):
    ordered = sorted(round(sample, 3) for sample in values)
    return dict(p50=ordered[ceil(.5 * len(values)) - 1], p95=ordered[ceil(.95 * len(values)) - 1],
                max=ordered[-1], samples=values)


def verify(options):
    sys.path.insert(0, str(options.tree))
    from PySide6.QtCore import QSettings, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QWidget
    from scripts.verify_document_matched import fixture
    from twobyteasr.glossary.glossary_proofread import GlossaryProofreadPage, _issue
    from twobyteasr.glossary.proofread_retention import REVIEW_KEY, row_record
    from twobyteasr.projects.document_read import read_cues, read_fields, published_root
    from twobyteasr.projects.save_ownership import bind_studio_reader, own_loaded_project
    from twobyteasr.projects.studio_project import SubtitleProject
    from twobyteasr.projects.unified_document import bind, release, verify_export
    from twobyteasr.studio.history_drawer_ui import HistoryStack

    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(options.output / 'settings'))
    app = QApplication.instance() or QApplication([])
    assert app.platformName() == 'windows'
    report = dict(tree=str(options.tree), worker_sha256=sha256(options.worker.read_bytes()).hexdigest(),
                  rows=options.rows, clips=options.clips, platform=app.platformName())
    out = options.output

    def capture(widget, name):
        app.processEvents()
        assert widget.windowHandle().isExposed()
        picture = widget.screen().grabWindow(widget.winId())
        assert not picture.isNull()
        pixels = picture.toImage()
        assert len({pixels.pixel(x, y) for x in range(0, pixels.width(), 12)
                    for y in range(0, pixels.height(), 12)}) > 2, f'blank {name}'
        assert picture.save(str(out / f'{name}.png'))

    def click(button, samples, action='filter'):
        assert button.isVisible() and button.isEnabled()
        profile = None
        if options.profile and not samples[0]:
            import cProfile
            profile = cProfile.Profile()
            profile.enable()
        start = perf_counter()
        if action == 'commit':
            QTest.keyClick(button, Qt.Key.Key_Return)
        else:
            QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        submitted = perf_counter()
        app.processEvents()
        app.processEvents()
        samples[0].append(round(1000 * (submitted - start), 3))
        samples[1].append(round(1000 * (perf_counter() - start), 3))
        if profile:
            profile.disable()
            profile.dump_stats(str(out / f'{action}.pstats'))

    data = fixture('w19.mp4', options.rows, options.clips)
    for n, cue in enumerate(data['cues']):
        cue['text'] = f'古龙和火龙来了 {n}' if n % 3 else f'下一句 {n}'
    page = GlossaryProofreadPage(SimpleNamespace(studio_page=None))
    page._project_path = str(out / 'proofread.2byteproj')
    project = page._project = SubtitleProject.from_dict(data)
    page.resize(1320, 760)
    page._build_rows(project, start_checks=False)
    saved = dict(version=1, round_id='w19', rows={})
    for row in page._rows:
        if row['base'].startswith('古龙'):
            row['issues'] = [_issue('term', (0, 2), '古龙', '骨龙', checked=False),
                             _issue('near', (3, 5), '火龙', '火笼', checked=False)]
            row['review_retained'] = True
            saved['rows'][row['cue_id']] = row_record(row)
    project.studio_state[REVIEW_KEY] = saved
    page._apply_filter(committed_rows=saved['rows'])
    page.show()
    assert QTest.qWaitForWindowExposed(page)
    QTest.qWait(80)
    capture(page, 'all')
    filters = [], []
    counts = dict(all=options.rows, suggested=len(saved['rows']))
    report['counts'] = counts
    try:
        for number in range(options.repeat * 2):
            key = ('suggested', 'all')[number % 2]
            click(page.filter_buttons[key], filters)
            assert page._filter_context[0] == key
            assert len(page.list.visible) == counts[key], (key, len(page.list.visible), counts[key])
            if not number:
                capture(page, 'suggested')
            QTest.qWait(15)
    finally:
        page.shutdown()
        page.close()
    report.update(filter_ms=summary(filters[0]), filter_two_turns_ms=summary(filters[1]))
    print(report, flush=True)
    data['studio_state'][REVIEW_KEY] = saved
    project = SubtitleProject.from_dict(data)
    own_loaded_project(project)
    bind_studio_reader(project)
    shell = QWidget()
    shell.project = project
    stack = shell.undo_stack = HistoryStack(shell)
    shell.session = SimpleNamespace(project=project, undo_stack=stack)
    shell._changed = lambda: None
    shell.project_path = str(out / 'bound.2byteproj')
    shell.cue_controller = None
    writer = bind(project)
    assert writer is not None and published_root(project) is not None
    if options.profile:
        import traceback
        owner = vars(project)['_formal_owner']
        previous = owner.on_retire

        def retired():
            (out / 'retired.txt').write_text(''.join(traceback.format_stack()), encoding='utf-8')
            if previous:
                previous()

        owner.on_retire = retired
    original = data['cues'][1]['text']
    page = GlossaryProofreadPage(SimpleNamespace(studio_page=shell))
    page._project_path = shell.project_path
    page._studio_project = project
    page._bind_stack(stack)
    page.resize(1320, 760)
    page._build_rows(project, start_checks=False)
    page._apply_filter(committed_rows=saved['rows'])
    page.show()
    assert QTest.qWaitForWindowExposed(page)
    QTest.qWait(80)
    timings = {name: ([], []) for name in ('commit', 'undo', 'redo')}
    try:
        before = writer.client.request('studio_snapshot')
        for index in range(options.repeat):
            for action in (0, 1, 2, 1):
                name = ('commit', 'undo', 'redo')[action]
                if not action:
                    page._edit('c1')
                    app.processEvents()
                    page.list.editor.setText(original.replace('古龙', '骨龙'))
                click((page.list.editor, page.undo_button, page.redo_button)[action], timings[name], name)
                expected = original if action == 1 else original.replace('古龙', '骨龙')
                assert page._by_id['c1']['base'] == read_cues(project)[1].text == expected
                report['managed'] = report.get('managed', True) and published_root(project) is not None
                rows = read_fields(project, 'studio_state')[REVIEW_KEY]['rows']
                assert rows['c1']['base'] == expected and len(rows) == counts['suggested']
                if not index:
                    capture(page, name)
                    actual = writer.client.request('studio_snapshot')
                    if action == 1:
                        assert actual == before
                    elif action == 0:
                        after = actual
                        assert after['cues'][1]['text'] == expected
                    else:
                        assert actual == after
                    verify_export(project)
        assert writer.client.request('studio_snapshot') == before
    finally:
        page.shutdown()
        page.close()
        release(project)
        shell.close()
    for name, (dispatch, shown) in timings.items():
        report[name + '_ms'] = summary(dispatch)
        report[name + '_two_turns_ms'] = summary(shown)
    (out / 'result.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(report, flush=True)
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tree', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--worker', type=Path, required=True)
    parser.add_argument('--rows', type=int, default=10_000)
    parser.add_argument('--clips', type=int, default=500)
    parser.add_argument('--repeat', type=int, default=5)
    parser.add_argument('--profile', action='store_true')
    parser.add_argument('--child', action='store_true')
    options = parser.parse_args()
    options.output = options.output.resolve()
    options.tree = options.tree.resolve()
    options.worker = options.worker.resolve(strict=True)
    if options.child:
        if os.environ.get('TWOBYTEASR_TEST_ROOT') != str(options.output / 'user'):
            parser.error('Start the launcher with an unused output directory')
        return verify(options)
    from isolated_windows_desktop import run_on_desktop
    out = options.output
    out.mkdir(parents=True, exist_ok=False)
    env = dict(os.environ, TWOBYTE_UNIFIED_STUDIO='1', TWOBYTE_UNIFIED_HOME=str(out / 'writer'),
               TWOBYTE_DOCUMENT_EXE=str(options.worker), TWOBYTEASR_TEST_ROOT=str(out / 'user'),
               LOCALAPPDATA=str(out / 'user'), QT_QPA_PLATFORM='windows', PYTHONDONTWRITEBYTECODE='1',
               **{'2BYTEASR_USER_DATA_ROOT': str(out / 'user')})
    command = [sys.executable, '-B', '-X', 'utf8', str(Path(__file__).resolve()), '--child', '--tree',
               str(options.tree), '--output', str(out), '--worker', str(options.worker),
               '--rows', str(options.rows), '--clips', str(options.clips), '--repeat', str(options.repeat)]
    return run_on_desktop(command + (['--profile'] if options.profile else []), cwd=options.tree, env=env,
                          output=out / 'process', timeout=300)


if __name__ == '__main__':
    raise SystemExit(main())
