"""Exercise the real Windows Studio list and inspectors on an isolated project copy."""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import shutil
import sys
from time import perf_counter, sleep


def main(args):
    out = args.output.resolve()
    if 'tmp' not in out.parts:
        raise ValueError("Choose a fresh directory in tmp")
    out.mkdir(parents=True)
    os.environ.update(TWOBYTEASR_TEST_ROOT=str(out), LOCALAPPDATA=str(out),
                      **{'2BYTEASR_USER_DATA_ROOT': str(out)})
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    path = out / 'views.2byteproj'
    shutil.copyfile(args.project, path)
    for source in args.project.parent.glob('recognition_evidence.*.json.gz'):
        shutil.copyfile(source, out / source.name)
    from PySide6.QtWidgets import QApplication, QScrollArea
    from PySide6.QtCore import QObject, QEvent
    from PySide6.QtTest import QTest
    from twobyteasr.app.ui import apply_application_theme
    from twobyteasr.diagnostics.editor_diagnostics import install_gui
    from twobyteasr.playback.playback_gc_budget import install_gui_thread_collector
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.projects.document_read import read_cues, read_cue_by_id
    from twobyteasr.caption_style.scoped_style import effective_layer_style

    app = QApplication([])
    assert app.platformName() == 'windows'
    install_gui(app)
    gc_owner = install_gui_thread_collector(app)
    apply_application_theme(app)
    page = SubtitleStudioPage()
    page.resize(1450, 900)
    page.show()
    painted = set()

    class Paint(QObject):
        def eventFilter(self, obj, event):
            if event.type() == QEvent.Paint:
                painted.add(obj)
            return False

    probe = Paint(page)
    results = {'switches': [], 'notifications': Counter()}

    def wait(test, timeout=3):
        until = perf_counter() + timeout
        while not test():
            if perf_counter() > until:
                raise TimeoutError('Studio verification')
            app.processEvents()
            sleep(.002)

    def capture(name):
        assert page.screen().grabWindow(int(page.winId())).save(str(out / (name + '.png')))

    def reveal(widget):
        parent = widget.parentWidget()
        while parent is not None and not isinstance(parent, QScrollArea):
            parent = parent.parentWidget()
        if parent is not None:
            parent.ensureWidgetVisible(widget, 0, 30)
            app.processEvents()

    def observe(name):
        def record(*_):
            results['notifications'][name] += 1
        return record

    def switch(tab):
        widget = page.context_drawer.widget(tab)
        painted.clear()
        start = perf_counter()
        page._toggle_drawer(tab)
        wait(lambda: widget in painted and widget.isVisible())
        app.processEvents()
        elapsed = round((perf_counter() - start) * 1000, 2)
        print('switch', tab, elapsed, flush=True)
        results['switches'].append((tab, elapsed))

    try:
        ready = []
        page.open_project(path, on_ready=lambda: ready.append(True))
        wait(lambda: ready and page.cue_model.rowCount(), 24)
        QTest.qWait(450)
        project = page.project
        model = page.cue_model
        stack = page.undo_stack
        rows = read_cues(project)
        assert len(rows) >= 6
        index = len(rows) // 3
        first, second = rows[index], rows[index + 1]
        page._toggle_drawer(page.video_transform_tab_index)
        page.select_cue(first.id)
        QTest.qWait(100)
        results['rows'] = len(rows)
        for owner, names in ((stack, ('captionsIndexChanged', 'inspectorIndexChanged', 'documentIndexChanged')),
                             (model, ('modelReset', 'dataChanged', 'layoutChanged'))):
            for name in names:
                getattr(owner, name).connect(observe(name))
        before = stack.index(), page.session.runtime.revision
        page.select_cue(second.id)
        app.processEvents()
        assert before == (stack.index(), page.session.runtime.revision)
        assert page.selected_cue_id == second.id
        assert page.caption_transform_panel.motion_list.cue.id == second.id
        assert page.cue_controller.set_text(second.id, second.text + '测')
        for suffix, action in (('测', None), ('', stack.undo), ('测', stack.redo), ('', stack.undo)):
            if action:
                action()
            app.processEvents()
            app.processEvents()
            text = second.text + suffix
            assert read_cue_by_id(project, second.id).text == text
            assert model.cue_at(model.row_for_cue_id(second.id)).text == text
            assert page.cue_text.toPlainText() == text
        assert not results['notifications']['modelReset']
        assert not page.session.runtime.subscriber_errors
        capture('transform')
        for tab in (1, 2):
            page.context_drawer.widget(tab).installEventFilter(probe)
        if args.profile:
            import cProfile
            profile = cProfile.Profile()
            profile.enable()
        for i in range(args.switches):
            switch(1 + i % 2)
        if args.profile:
            profile.disable()
            profile.dump_stats(out / 'switch.prof')
        page._toggle_drawer(1)
        page.select_cue(first.id)
        QTest.qWait(100)
        wait(lambda: not page._style_selection_refresh.pending)
        expected = effective_layer_style(project, first, page.style_layer.currentData())
        assert abs(page.style_font_size.value() - expected.font_size) < 1
        assert page.style_controller._control_baseline['cue_id'] == first.id
        selected = page.cue_table.selectionModel().selectedRows()
        assert [model.cue_at(i.row()).id for i in selected] == [first.id]
        results['visible_selection_rows'] = [i.row() for i in selected]
        results['scope'] = page.style_scope_summary.text()
        reveal(page.style_font_size)
        capture('style')
        page._toggle_drawer(2)
        QTest.qWait(120)
        assert page.motion_panel.isVisible()
        inspector = page.motion_inspector
        stage = inspector.stages[inspector.tabs.currentIndex()]
        wait(lambda: stage in inspector._tiles_built and stage not in inspector._tiles_pending, 5)
        from twobyteasr.caption_style.motion_inspector_ui import CHOICES
        assert all((stage, key) in inspector._cards for key, _ in CHOICES[stage])
        results['tiles'] = len(CHOICES[stage])
        assert inspector.grids[stage].count() == len(CHOICES[stage])
        reveal(inspector._cards[stage, CHOICES[stage][0][0]])
        QTest.qWait(180)
        capture('motion')
        assert not page.session.runtime.subscriber_errors
        results['passed'] = True
    finally:
        (out / 'views.json').write_text(json.dumps(results, indent=2), encoding='utf8')
        page.begin_close_page()
        worker = getattr(page, '_close_thread', None)
        if worker:
            wait(lambda: not worker.is_alive(), 12)
        gc_owner.stop()
        page.hide()
        app.processEvents()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--project', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--switches', type=int, default=20, choices=range(2, 31))
    parser.add_argument('--profile', action='store_true')
    main(parser.parse_args())
