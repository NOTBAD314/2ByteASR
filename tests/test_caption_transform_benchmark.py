"""2026-12-04: 250 captions answer a position / scale change at once, with no progress window.

The numbers are printed and, with ``CAPTION_TRANSFORM_BENCH_REPORT=<file>``,
appended to that file as JSON lines (used for the before / after comparison).
"""
import json
import os
import statistics
from time import perf_counter

import pytest
from PySide6.QtCore import QEvent, QObject
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QProgressDialog

COUNT = 250
RESPONSE_MS = 5.0      # the user's target for one position / scale change
PLAN_MS = 1.0          # the arithmetic for 250 captions once their layout is known


class ProgressWindows(QObject):
    """Every progress window that is shown while it is installed."""

    def __init__(self):
        super().__init__()
        self.shown = []

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Show and (isinstance(watched, QProgressDialog)
                                            or watched.objectName() == 'studioBulkTransformProgress'):
            self.shown.append(watched.objectName() or type(watched).__name__)
        return False


def _report(name, **numbers):
    row = dict(case=name, **{key: round(value, 3) if isinstance(value, float) else value
                             for key, value in numbers.items()})
    print('BENCH', json.dumps(row, ensure_ascii=False))
    target = os.environ.get('CAPTION_TRANSFORM_BENCH_REPORT')
    if target:
        with open(target, 'a', encoding='utf-8') as handle:
            handle.write(json.dumps(row, ensure_ascii=False) + '\n')


def bulk_project(tmp_path, bilingual, count=COUNT):
    from twobyteasr.projects.studio_project import SubtitleProject, StudioCue, StudioMedia, StudioSpeaker
    cues = [StudioCue(f'c{i}', i * 2000, i * 2000 + 1800, f'这是第 {i} 条游戏实况字幕，内容各不相同 {i * 7919 % 1000}',
                      speaker_id='S01') for i in range(count)]
    metadata = {'translations': {f'c{i}': f'This is caption number {i}, all different {i * 31 % 977}'
                                 for i in range(count)}} if bilingual else {}
    state = {'bilingual': {'mode': 'bilingual', 'layout': 'ink_v1'}} if bilingual else {}
    return SubtitleProject(media=StudioMedia(str(tmp_path / 'missing.mp4'), duration_ms=count * 2000),
                           speakers=[StudioSpeaker('S01')], cues=cues, generation_metadata=metadata, studio_state=state)


def bulk_page(tmp_path, bilingual, count=COUNT):
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    app = QApplication.instance() or QApplication([])
    page = SubtitleStudioPage()
    page.project = bulk_project(tmp_path, bilingual, count)
    page.project_path = tmp_path / 'bench.2byteproj'
    page._cue_lookup = {cue.id: cue for cue in page.project.cues}
    page._manual_text_baselines = {cue.id: cue.text for cue in page.project.cues}
    page.cue_model.set_project(page.project)
    page.timeline.set_project(page.project)
    page._populate_speakers()
    page.resize(1500, 900)
    page.workspace_layers.setCurrentWidget(page.workspace_splitter)      # the editor, not the project library
    page.show()
    page.context_drawer.setCurrentIndex(page.video_transform_tab_index)
    page.select_cue('c0')
    page.undo_stack.clear()
    app.processEvents()
    page._cue_lookup = {cue.id: cue for cue in page.project.cues}        # the cues the editor writes to
    page.style_scope.setCurrentIndex(page.style_scope.findData('all'))
    settle(page)
    return app, page


def close(page):
    page.close_page()
    page.deleteLater()
    QApplication.instance().processEvents()


def busy(page):
    panel = page.caption_transform_panel
    summary = getattr(panel, '_geometry_summary', None)
    return (getattr(page, '_bulk_transform_busy', False) or getattr(panel, '_deferred', None) is not None
            or getattr(panel, '_warming', None) is not None or (summary is not None and summary[1] == 'pending'))


def settle(page, seconds=20.):
    """Let background preparation (summary, warm-up, a queued commit) finish."""
    app = QApplication.instance()
    deadline = perf_counter() + seconds
    app.processEvents()
    while busy(page) and perf_counter() < deadline:
        QTest.qWait(5)
    app.processEvents()
    assert not busy(page)


def change(page, changes, *, windows):
    """One edit through the 位置与变换 card: how long the GUI call took and when it was committed."""
    panel = page.caption_transform_panel
    undo = page.undo_stack.index()
    before = len(windows.shown)
    started = perf_counter()
    panel.apply(dict(changes))
    response = (perf_counter() - started) * 1000
    committed = wait_for_commit(page, undo, started)
    return response, committed, len(windows.shown) - before


def wait_for_commit(page, undo, started):
    """Milliseconds from ``started`` until the edit is one more step on the undo stack."""
    deadline = perf_counter() + 30
    while page.undo_stack.index() == undo and perf_counter() < deadline:
        QApplication.instance().sendPostedEvents()
        if page.undo_stack.index() == undo:
            QTest.qWait(1)
    committed = (perf_counter() - started) * 1000
    assert page.undo_stack.index() == undo + 1
    return committed


@pytest.mark.parametrize('bilingual', [False, True], ids=['mono', 'bilingual'])
def test_250_captions_answer_a_position_or_scale_change_at_once_without_a_progress_window(tmp_path, bilingual):
    app, page = bulk_page(tmp_path, bilingual)
    windows = ProgressWindows()
    app.installEventFilter(windows)
    name = 'bilingual' if bilingual else 'mono'
    try:
        panel = page.caption_transform_panel
        assert len(panel.targets()) == COUNT and panel.isVisible()
        rows = {}
        for label, edits in (('position_x', [{'position_x': 900. + step * 6} for step in range(5)]),
                             ('position_xy', [{'position_x': 800. + step * 6, 'position_y': 880. - step * 4}
                                              for step in range(5)]),
                             ('scale_x', [{'scale_x': 104. + step * 3} for step in range(5)])):
            samples = []
            for edit in edits:
                samples.append(change(page, edit, windows=windows))
                settle(page)
            rows[label] = samples
            _report(f'{name}:{label}', response_ms=statistics.median(s[0] for s in samples),
                    response_max_ms=max(s[0] for s in samples), committed_ms=statistics.median(s[1] for s in samples),
                    committed_max_ms=max(s[1] for s in samples), progress_windows=sum(s[2] for s in samples))
        # Every caption got the last values, in one undo step per change.
        from twobyteasr.caption_style.caption_layer_transform import GeometryBatch
        batch = GeometryBatch(page.project)
        values = [batch.values(cue, 'original') for cue in page.project.cues]
        assert {round(value['position_x'], 3) for value in values} == {824.}
        assert {round(value['position_y'], 3) for value in values} == {864.}
        assert {round(value['scale_x'], 3) for value in values} == {116.}
        assert page.undo_stack.index() == 15
        assert not windows.shown, f'progress windows shown: {windows.shown}'
        # One call here is a whole edit (press, change, release). With a translation the
        # reference caption's two lines are laid out once for the preview (about 2 ms), so
        # that case gets twice the target; the continuous part of an edit, dragging, is
        # held to the target itself in the test below.
        limit = RESPONSE_MS * (2 if bilingual else 1)
        for label, samples in rows.items():
            assert statistics.median(s[0] for s in samples) < limit, (label, samples)
    finally:
        app.removeEventFilter(windows)
        close(page)


@pytest.mark.parametrize('bilingual', [False, True], ids=['mono', 'bilingual'])
def test_dragging_250_captions_previews_only_what_is_on_screen_and_commits_one_undo_step(tmp_path, bilingual):
    app, page = bulk_page(tmp_path, bilingual)
    windows = ProgressWindows()
    app.installEventFilter(windows)
    name = 'bilingual' if bilingual else 'mono'
    try:
        panel = page.caption_transform_panel
        undo = page.undo_stack.index()
        started = perf_counter()
        panel.begin_gesture()
        begin = (perf_counter() - started) * 1000
        assert panel.gesture is not None and len(panel._gesture_visible) <= 4      # only the captions on screen
        panel._gesture_mode = 'delta'
        current = dict(panel._gesture_current)
        steps = []
        for step in range(1, 61):
            started = perf_counter()
            panel.apply({'position_x': current['position_x'] + step * 3, 'position_y': current['position_y'] - step * 2})
            steps.append((perf_counter() - started) * 1000)
        assert page.undo_stack.index() == undo                                     # nothing is written while dragging
        started = perf_counter()
        panel.end_gesture()
        release = (perf_counter() - started) * 1000
        committed = wait_for_commit(page, undo, started)
        settle(page)
        _report(f'{name}:drag', begin_ms=begin, step_ms=statistics.median(steps), step_max_ms=max(steps),
                release_ms=release, committed_ms=committed, progress_windows=len(windows.shown))
        from twobyteasr.caption_style.caption_layer_transform import GeometryBatch
        batch = GeometryBatch(page.project)
        moved = [batch.values(cue, 'original') for cue in page.project.cues]
        assert {round(value['position_x'] - current['position_x'], 3) for value in moved} == {180.}
        assert {round(value['position_y'] - current['position_y'], 3) for value in moved} == {-120.}
        assert not windows.shown, f'progress windows shown: {windows.shown}'
        assert statistics.median(steps) < RESPONSE_MS and release < RESPONSE_MS
        page.undo_stack.undo()
        assert all(not cue.transform for cue in page.project.cues)
    finally:
        app.removeEventFilter(windows)
        close(page)


@pytest.mark.parametrize('bilingual', [False, True], ids=['mono', 'bilingual'])
def test_the_arithmetic_for_250_captions_stays_under_a_millisecond_once_their_layout_is_known(tmp_path, bilingual):
    from twobyteasr.caption_style.layer_geometry import MISS, geometry_of
    app, page = bulk_page(tmp_path, bilingual)
    name = 'bilingual' if bilingual else 'mono'
    try:
        panel = page.caption_transform_panel
        panel.apply({'position_x': 900.})
        edit = dict(panel._deferred)                       # what the card asks for, as it asks for it
        settle(page)
        cache, project = geometry_of(page), page.project
        options = dict(mode=edit['mode'], reference_id=edit['reference_id'], reset=edit['reset'])
        rows = {}
        for label, changes in (('position', {'position_x': 912., 'position_y': 870.}), ('scale', {'scale_x': 118.})):
            samples = []
            for step in range(40):
                started = perf_counter()
                plan = cache.plan(project, edit['ids'], edit['language'], changes, **options)
                samples.append((perf_counter() - started) * 1000)
                assert plan is not MISS and len(plan) == COUNT
            rows[label] = statistics.median(samples)
            _report(f'{name}:plan:{label}', plan_ms=rows[label], plan_max_ms=max(samples))
        assert max(rows.values()) < PLAN_MS, rows
    finally:
        close(page)


@pytest.mark.parametrize('bilingual', [False, True], ids=['mono', 'bilingual'])
def test_writing_the_undo_step_copies_nothing_whole_and_the_journal_stays_out_of_the_picture(
        tmp_path, monkeypatch, bilingual):
    """The write that follows an edit (it runs after the picture is already right).

    Reported: how long the write holds the GUI thread, and how much of the 150 ms after it
    the GUI thread is busy (repaints plus waiting for caption threads). Held to structure,
    not to a stopwatch: no whole-project copy, the edit journal not in the render revision,
    no full caption rebuild caused by the journal.
    """
    from time import sleep
    from twobyteasr.studio import history_drawer_ui as history
    app, page = bulk_page(tmp_path, bilingual)
    name = 'bilingual' if bilingual else 'mono'
    copies = []
    original = history._capture
    monkeypatch.setattr(history, '_capture', lambda project: (copies.append(1), original(project))[1])
    try:
        panel = page.caption_transform_panel
        for step in range(3):                               # layouts measured, caches warm
            panel.apply({'position_x': 880. + step})
            settle(page)
        copies.clear()
        writes, after, longest = [], [], []
        for step in range(12):
            panel.apply({'position_x': 900. + step * 6})
            assert panel.committing()
            started = perf_counter()
            panel.flush_commit()
            writes.append((perf_counter() - started) * 1000)
            turns, until = [], perf_counter() + .15
            while perf_counter() < until:
                started = perf_counter()
                app.processEvents()
                turns.append((perf_counter() - started) * 1000)
                sleep(.003)
            after.append(sum(turns))
            longest.append(max(turns))
            settle(page)
        _report(f'{name}:undo_write', write_ms=statistics.median(writes), write_first4_ms=statistics.median(writes[:4]),
                write_last4_ms=statistics.median(writes[-4:]), write_max_ms=max(writes),
                busy_after_ms=statistics.median(after), busy_after_last4_ms=statistics.median(after[-4:]),
                longest_turn_ms=statistics.median(longest), longest_turn_last4_ms=statistics.median(longest[-4:]),
                whole_project_copies=len(copies))
        from twobyteasr.projects.studio_revisions import EDIT_JOURNAL_KEY
        assert page.undo_stack.index() == 15 and len(history.journal(page.project)['nodes']) == 15
        assert not copies, 'a bulk transform must not deep-copy the project to write its undo step'
        assert EDIT_JOURNAL_KEY in page.project.studio_state
        assert EDIT_JOURNAL_KEY not in dict(page._revision_store.render.studio_state.items)
        cache = getattr(page, '_caption_playback_cache', None)
        assert not [reason for reason in (cache.full_rebuilds if cache else []) if EDIT_JOURNAL_KEY in reason]
        # Still one step each way, through the journal as well.
        page.undo_stack.undo()
        settle(page)
        values = {round(cue.transform.get('position_x', 0.), 3) for cue in page.project.cues}
        assert len(values) == 1 and page.undo_stack.index() == 14
    finally:
        close(page)
