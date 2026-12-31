"""Real-window latency of everyday Studio edits on a long, much-edited project.

Generated media and captions only. The window lives on its own desktop, keys go through Qt's
normal shortcut path, and an operation ends when the edited timeline has painted. A 4 ms
heartbeat then keeps watching the GUI thread, so work an edit leaves for later is counted too.

    python -X utf8 scripts/benchmark_studio_editing_headed.py --output <new folder on C:>
        [--source <tree>] [--open normal|recovered] [--cues 890] [--minutes 48] [--speakers 1]
        [--history 60] [--samples 20]
"""
import argparse
import json
import os
from pathlib import Path
import random
import sys
import time
import traceback

HERE = Path(__file__).resolve().parents[1]


def build(cues, minutes, speakers, words, seed=7, movie=''):
    from twobyteasr.projects import studio_project as sp
    from twobyteasr.subtitle_rules import subtitle_translation as st   # noqa: F401  (registers record rules)
    rng = random.Random(seed)
    span = minutes * 60_000
    step = span // cues
    bank = '这个是我们今天要看的新精灵然后它的种族值非常高所以你可以带它去打比赛'
    rows, evidence = [], {}
    for i in range(cues):
        start = i * step + rng.randint(0, 200)
        length = int(step * rng.uniform(.55, .9))
        text = ''.join(rng.choice(bank) for _ in range(rng.randint(6, 18)))
        key = f'segment:{i}'
        speaker = f'S{0 if speakers == 1 or rng.random() < .82 else rng.randrange(1, speakers):02d}'
        rows.append(sp.StudioCue(f'c{i}', start, start + length, text, speaker_id=speaker, evidence_refs=[key]))
        size = length / len(text)
        evidence[key] = dict(id=key, text=text, start_ms=start, end_ms=start + length, speaker_id=speaker,
                             provider='moss', words=[dict(text=c, start_ms=round(start + k * size),
                                                          end_ms=round(start + (k + 1) * size), confidence=.9)
                                                     for k, c in enumerate(text)])
        for extra in range(words):      # the other models' readings of the same stretch
            evidence[f'candidate:{i}:{extra}'] = dict(evidence[key], id=f'candidate:{i}:{extra}', provider='qwen')
    project = sp.SubtitleProject(media=sp.StudioMedia(str(movie), duration_ms=span, width=1280, height=720),
                                 cues=rows, speakers=[sp.StudioSpeaker(f'S{i:02d}', f'说话人{i + 1}') for i in range(speakers)],
                                 asr_evidence=evidence)
    project.validate()
    return project


def many_speakers(project, labels=135, seed=5):
    """A recording the speaker service cut into far too many labels: two people, the rest a few short lines each."""
    from twobyteasr.projects import studio_project as sp
    from twobyteasr.projects.speaker_organization import apply_new_project_policy
    from twobyteasr.recognition.speaker_recovery import candidate_snapshot
    rng, names = random.Random(seed), [f'S{i:02d}' for i in range(labels)]
    small = names[:1] + names[2:4] + names[5:]
    few = {i: rng.choice(small) for i in rng.sample(range(len(project.cues)), 283)}
    for i, label in zip(few, small):
        few[i] = label                                      # every label has at least one caption
    second = set(rng.sample([i for i in range(len(project.cues)) if i not in few], 60))
    raw = []
    for i, cue in enumerate(project.cues):
        cue.speaker_id = few.get(i, 'S01' if i in second else 'S04')
        words = project.asr_evidence[f'segment:{i}']['words']
        raw.append(dict(start=cue.start_ms / 1000, end=cue.end_ms / 1000, text=cue.text, speaker=cue.speaker_id, utterance_id=i,
                        words=[dict(word=w['text'], start=w['start_ms'] / 1000, end=w['end_ms'] / 1000) for w in words]))
    project.speakers = [sp.StudioSpeaker(name, name) for name in names]
    evidence = candidate_snapshot(raw, source='filetrans')
    evidence.update(allow_raw_recovery=False, processing=dict(mode='filetrans', status='completed'))
    project.generation_metadata['speaker_recovery'] = evidence
    apply_new_project_policy(project)
    project.validate()


def percentiles(values):
    data = sorted(values)
    pick = lambda q: round(data[min(len(data) - 1, int(q * len(data)))], 1) if data else None
    return dict(n=len(data), p50=pick(.5), p95=pick(.95), p99=pick(.99), max=round(data[-1], 1) if data else None,
                raw=[round(v, 1) for v in values])


def run(options):
    folder = Path(options.output)
    source = Path(options.source).resolve()
    sys.path.insert(0, str(source))
    os.chdir(source)
    from twobyteasr.test_isolation import install, install_pytest_network_guard
    install()
    install_pytest_network_guard()
    from PySide6.QtCore import QEvent, QObject, QSettings, Qt, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from twobyteasr.projects import studio_project as sp
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.system.processes import run_hidden_subprocess
    from twobyteasr.design.theme_manager import apply_application_theme
    from twobyteasr.design import transitions
    from twobyteasr.playback import playback_gc_budget as gc_budget
    assert sp.studio_data_root().resolve().is_relative_to(folder.resolve())
    from twobyteasr import i18n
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

    movie = Path(options.movie) if options.movie else folder / 'film.mp4'
    if not movie.is_file():
        run_hidden_subprocess([str(source / 'tools/ffmpeg/bin/ffmpeg.exe'), '-v', 'error', '-nostdin', '-f', 'lavfi',
                               '-i', f'testsrc2=s=1280x720:r=10:d={options.minutes * 60}', '-f', 'lavfi', '-i',
                               f'sine=f=220:r=48000:d={options.minutes * 60}', '-c:v', 'libx264', '-preset', 'ultrafast',
                               '-g', '20', '-crf', '36', '-c:a', 'aac', '-b:a', '64k', '-shortest', str(movie)],
                              purpose='studio editing benchmark film', check=True, timeout=400)
    if options.project:
        import shutil
        given = Path(options.project)
        shutil.copytree(given.parent, sp.project_library_root() / 'bench', dirs_exist_ok=True)
        path, project = sp.project_library_root() / 'bench' / given.name, None
    else:
        project = build(options.cues, options.minutes, options.speakers, options.evidence, movie=movie)
        if options.mode == 'speakers':
            many_speakers(project)
        path = sp.save_project(project, sp.project_library_root() / 'bench' / 'bench.2byteproj')
    if options.open == 'recovered':
        # What an unclean exit leaves behind: an autosave newer than the formal file.
        time.sleep(1.1)
        newer = sp.load_project(path)
        newer.cues[3].text = '恢复出来的较新文字'
        sp.save_autosave(newer, path)
    del project
    page = SubtitleStudioPage()
    page.resize(1700, 980)
    page.show()
    page.activateWindow()
    transitions.install_stage_cover(page)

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

    # Where the GUI thread is whenever its heartbeat is late.
    import collections
    import threading
    stops, phase, main_id = [], ['open'], threading.get_ident()

    def sample():
        while True:
            time.sleep(.012)
            late = time.perf_counter() - last[0]
            if late < .05:
                continue
            frame = sys._current_frames().get(main_id)
            stack = []
            while frame is not None and len(stack) < 40:
                name = Path(frame.f_code.co_filename).name
                if name != Path(__file__).name:
                    stack.append(f'{name}:{frame.f_lineno}:{frame.f_code.co_name}')
                frame = frame.f_back
            if stops and stops[-1]['beat'] == last[0]:
                stops[-1]['ms'] = late * 1000
                stops[-1]['stacks'][' < '.join(stack[:9])] += 1
            else:
                stops.append(dict(beat=last[0], phase=phase[0], ms=late * 1000,
                                  stacks=collections.Counter([' < '.join(stack[:9])])))
    threading.Thread(target=sample, daemon=True, name='stop-sampler').start()

    painted = []

    class Paints(QObject):
        def eventFilter(self, watched, event):
            if event.type() == QEvent.Type.Paint:
                painted.append(time.perf_counter())
            return False
    paints = Paints()

    def wait(predicate, name, timeout=60):
        end = time.monotonic() + timeout
        while not predicate():
            app.processEvents()
            if errors or time.monotonic() > end:
                raise AssertionError((name, errors, page.save_state.text(),
                                      getattr(getattr(page, '_readiness', None), 'last_error_detail', '')))
            time.sleep(.001)

    def settle(seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            app.processEvents()
            time.sleep(.001)

    result = dict(options=vars(options), source=str(source))
    ready = []
    opened = time.perf_counter()
    page.open_project(path, on_ready=lambda: ready.append(True))
    wait(lambda: ready, 'open', 120)
    result['open_ms'] = round((time.perf_counter() - opened) * 1000)
    settle(2.5)
    page.timeline.installEventFilter(paints)

    def owner():
        held = vars(page.project).get('_formal_owner')
        return dict(owned=held is not None, legacy=getattr(held, 'legacy', None), bound=getattr(held, 'studio_bound', None))

    def rows():
        from twobyteasr.projects.document_read import read_records_only
        return [(c.id, c.start_ms, c.end_ms, c.text, c.speaker_id) for c in read_records_only(page.project)]

    def graph():
        from twobyteasr.studio.history_drawer_ui import journal
        return journal(page.project)

    result['owner_open'] = owner()
    result['recovered_text'] = rows()[3][3]

    def to(ms):
        page.timeline.set_playhead(int(ms))
        page._seek(ms / 1000)

    def clip_length():
        return max((c.timeline_out_ms for t in page.project.video_tracks for c in t.clips), default=0)

    def act(key, modifiers=Qt.NoModifier, call=None, after=1.0, wait_ms=30_000):
        """(until the edit is painted, longest later stop of the GUI thread)"""
        painted.clear()
        phase[0] = f'{phase[0].split(":")[0]}:{len(beats)}'
        started = time.perf_counter()
        if call is None:
            QTest.keyClick(page, key, modifiers)
        else:
            call()
        end = time.monotonic() + wait_ms / 1000
        while not any(t > started for t in painted) and time.monotonic() < end:
            app.processEvents()
        # A command that paints nothing has only its own running time.
        shown = next((t for t in painted if t > started), None)
        if shown is None:
            result['unpainted'] = result.get('unpainted', 0) + 1
            shown = time.perf_counter()
        first = (shown - started) * 1000
        returned = time.perf_counter()
        settle(after)
        later = max((gap for at, gap in beats if at > returned + .001 and at - gap / 1000 >= returned - .002), default=0)
        return first, later

    series = {}

    def note(name, pair):
        series.setdefault(name, ([], []))
        for held, value in zip(series[name], pair):
            held.append(value)

    rng = random.Random(11)
    timeline = page.timeline

    def split_and_ripple(edge):
        """Cut the film a little away from the playhead, then trim back to that cut."""
        at = rng.randint(30_000, max(60_000, clip_length() - 60_000))
        to(at)
        settle(.12)
        note('split', act(Qt.Key_B, Qt.ControlModifier) if options.split_key else act(
            None, call=lambda: page._commit_playhead_edit('split'), after=.35))
        to(at + (900 if edge == Qt.Key_Q else -900))
        settle(.12)
        before = clip_length()
        pair = act(edge)
        if clip_length() >= before:
            raise AssertionError(('Q/W changed nothing', page.save_state.text(), at))
        return pair

    # The history a real session has collected by now.
    phase[0] = 'history'
    began = time.perf_counter()
    for i in range(options.history):
        at = rng.randint(30_000, clip_length() - 60_000)
        to(at)
        page._commit_playhead_edit('split')
        to(at + 700)
        page._ripple_video_to_playhead('start')
        app.processEvents()
    result['history_ms'] = round((time.perf_counter() - began) * 1000)
    settle(4)
    result['owner_before'] = owner()
    result['journal_nodes'] = len(graph()['nodes'])

    measured_from = time.perf_counter()
    if options.mode != 'edit':
        from types import SimpleNamespace
        bench = SimpleNamespace(page=page, app=app, options=options, act=act, note=note, settle=settle, wait=wait, to=to, rows=rows,
                                rng=rng, phase=phase, beats=beats, stops=stops, owner=owner, result=result, Qt=Qt,
                                QTest=QTest, clip_length=clip_length, folder=folder, sp=sp, painted=painted)
        if options.profile and options.mode != 'speakers':      # its times are too long; what matters is where they go
            import cProfile
            profile = cProfile.Profile()
            profile.runcall(globals()[options.mode], bench)
            profile.dump_stats(str(folder / 'gui.prof'))
        else:
            globals()[options.mode](bench)
        result['series'] = {name: dict(shown=percentiles(a), later=percentiles(b)) for name, (a, b) in series.items()}
        result['longest_stops'] = [dict(phase=row['phase'], ms=round(row['ms']), stacks=row['stacks'].most_common(3))
                                   for row in sorted(stops, key=lambda row: -row['ms']) if row['beat'] > measured_from][:40]
        page.grab().save(str(folder / 'end.png'))
        (folder / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding='utf-8')
        if errors:
            raise AssertionError(errors)
        return
    for i in range(options.samples):
        phase[0] = 'qw'
        note('Q/W', split_and_ripple(Qt.Key_Q if i % 2 else Qt.Key_W))
        phase[0] = 'undo'
        note('undo', act(Qt.Key_Z, Qt.ControlModifier))
        phase[0] = 'redo'
        note('redo', act(Qt.Key_Y, Qt.ControlModifier))
    for i in range(options.samples):
        ids = [row[0] for row in rows()]
        target = ids[rng.randrange(20, len(ids) - 20)]
        start = next(row[1] for row in rows() if row[0] == target)
        to(start + 40)
        settle(.1)
        phase[0] = 'select'
        note('select', act(None, call=lambda: page.select_cue(target), after=.2))
        phase[0] = 'text'
        note('caption text', act(None, call=lambda: page.cue_controller.set_text(target, f'改过的字幕{i}')))
    kept = rows()
    for i in range(max(3, options.samples // 2)):
        target = rows()[rng.randrange(20, len(rows()) - 20)][0]
        page.select_cue(target)
        settle(.1)
        phase[0] = 'delete'
        note('delete caption', act(None, call=page._delete_current))
        note('undo delete', act(Qt.Key_Z, Qt.ControlModifier))
    if rows() != kept:
        raise AssertionError('undo did not bring the captions back exactly')

    saves = []
    phase[0] = 'save'
    from twobyteasr.projects.persistence_queue import queue_for
    for i in range(3):
        page.cue_controller.set_text(rows()[5 + i][0], f'保存前{i}')
        settle(.05)
        queue, jobs = queue_for(page), queue_for(page).jobs_started
        mark = time.perf_counter()
        page.studio_save_button.click()
        clicked = (time.perf_counter() - mark) * 1000
        wait(lambda: queue.jobs_started > jobs and not queue.busy, 'save', 120)
        finished = time.perf_counter()
        stop = max((gap for at, gap in beats if at >= mark), default=0)
        saves.append(dict(click_ms=round(clicked, 1), total_ms=round((finished - mark) * 1000, 1), longest_stop_ms=round(stop, 1)))
        settle(.6)
    result['saves'] = saves
    result['project_bytes'] = Path(page.project_path).stat().st_size
    result['owner_after'] = owner()
    disk = sp.load_project(page.project_path)
    result['disk_matches'] = [(c.id, c.start_ms, c.end_ms, c.text, c.speaker_id) for c in disk.cues] == rows()
    result['series'] = {name: dict(shown=percentiles(a), later=percentiles(b)) for name, (a, b) in series.items()}
    everything = [gap for at, gap in beats if at > measured_from]
    result['longest_stops'] = [dict(phase=row['phase'], ms=round(row['ms']), stacks=row['stacks'].most_common(3))
                               for row in sorted(stops, key=lambda row: -row['ms']) if row['beat'] > measured_from][:25]
    result['stops'] = {f'>{limit}': sum(gap > limit for gap in everything) for limit in (50, 100, 500, 1000)}
    result['private_mb'] = round((gc_budget.private_bytes() or 0) / 1e6)
    page.grab().save(str(folder / 'end.png'))
    (folder / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps({k: v for k, v in result.items() if k not in ('series', 'longest_stops', 'options')}, ensure_ascii=False), flush=True)
    for name, row in result['series'].items():
        print(f"{name:16s} shown p50 {row['shown']['p50']:8} p95 {row['shown']['p95']:8} max {row['shown']['max']:8}"
              f"   later p50 {row['later']['p50']:8} max {row['later']['max']:8}  n={row['shown']['n']}", flush=True)


def walk(bench):
    """Everyday commands one after another: which of them leave the fast caption path, and for how long."""
    from twobyteasr.projects.save_ownership import SaveOwner
    page, log = bench.page, []
    original = SaveOwner.retire

    def retire(self):
        if not self.legacy:
            frame, stack = sys._getframe(1), []
            while frame is not None and len(stack) < 14:
                stack.append(f'{Path(frame.f_code.co_filename).name}:{frame.f_lineno}:{frame.f_code.co_name}')
                frame = frame.f_back
            log.append(dict(step=bench.phase[0], stack=stack))
        return original(self)
    SaveOwner.retire = retire
    lines = lambda n=1: [row[0] for row in bench.rows()[60:60 + n]]

    def step(name, call, after=.5):
        bench.phase[0] = name
        began = time.perf_counter()
        first, later = bench.act(None, call=call, after=after, wait_ms=1500)
        state = bench.owner()
        entry = dict(step=name, shown=round(first, 1), later=round(later, 1), legacy=state['legacy'],
                     said=page.save_state.text()[:60])
        if state['legacy']:
            end = time.monotonic() + 8
            while bench.owner()['legacy'] and time.monotonic() < end:
                bench.settle(.05)
            entry['back_after'] = round(time.perf_counter() - began, 2) if not bench.owner()['legacy'] else None
        bench.result.setdefault('walk', []).append(entry)
        print(json.dumps(entry, ensure_ascii=False), flush=True)
    commands = page._command_callbacks
    at = bench.rows()[60][1]
    bench.to(at + 60)
    page.select_cue(lines()[0])
    bench.settle(.3)
    from twobyteasr.timeline.selection_scope import SelectionScope
    drawer = page.context_drawer
    for index in range(drawer.count()):
        step('panel ' + (drawer.tabToolTip(index) or str(index)), lambda index=index: drawer.setCurrentIndex(index), after=.8)
        step('  next cue there', commands['next_cue'], after=.8)
        step('  click clip there', lambda: page._video_clip_selected(page.project.video_tracks[0].id, page.project.video_tracks[0].clips[0].id), after=.8)
    drawer.setCurrentIndex(3)
    bench.to(at + 60)
    page.select_cue(lines()[0])
    bench.settle(.5)
    if bench.options.panels_only:
        SaveOwner.retire = original
        bench.result['retired'] = log
        return
    step('merge next', commands['merge_next'])
    step('undo', commands['undo'])
    step('split caption', lambda: page.cue_controller.split_at(lines()[0], at + (bench.rows()[60][2] - at) // 2))
    step('undo', commands['undo'])
    step('nudge', lambda: page.cue_controller.nudge(40))
    step('timing', lambda: page.cue_controller.set_timing(lines()[0], at + 10, bench.rows()[60][2] - 20))
    step('translation', lambda: page.cue_controller.set_translation(lines()[0], 'A translated line'))
    step('text', lambda: page.cue_controller.set_text(lines()[0], '新的一句字幕'))
    step('delete one', commands['delete'])
    step('undo', commands['undo'])
    step('select 5', lambda: page.selection_model.set_scope(SelectionScope.explicit(lines(5), lines()[0])))
    step('ripple delete', commands['ripple_delete'])
    step('undo', commands['undo'])
    step('split video', commands['split_at_playhead'])
    clip = next(c for t in page.project.video_tracks for c in t.clips if c.timeline_in_ms <= page.timeline.playhead_ms < c.timeline_out_ms)
    track = next(t.id for t in page.project.video_tracks if clip in t.clips)
    step('select clip', lambda: page._video_clip_selected(track, clip.id))
    step('delete clip', commands['delete'])
    step('undo', commands['undo'])
    step('ripple delete clip', commands['ripple_delete'])
    step('undo', commands['undo'])
    step('Q', commands['trim_start'])
    step('undo', commands['undo'])
    step('style whole project', lambda: page.cue_controller.apply_style_to_all() if hasattr(page.cue_controller, 'apply_style_to_all') else None)
    step('mark in', commands['mark_in'])
    step('marker', commands['add_marker'])
    step('add subtitle', commands['add_subtitle'])
    step('end typing', page._cancel_canvas_inline_edit)
    step('undo', commands['undo'])
    step('play', commands['play_pause'], after=4)
    step('pause', commands['play_pause'])
    step('next cue', commands['next_cue'])
    step('find', commands['find'], after=1)
    step('save', commands['save'], after=3)
    SaveOwner.retire = original
    bench.result['retired'] = log


def follow(bench):
    """Play, pause and seek across captions on every tool page. What did the program change by itself?"""
    from collections import Counter
    page, result, said = bench.page, bench.result, []
    drawer, told, doing = page.context_drawer, Counter(), ['']

    def stack(skip=2):
        frame, names = sys._getframe(skip), []
        while frame is not None and len(names) < 12:
            name = Path(frame.f_code.co_filename).name
            if name != Path(__file__).name:
                names.append(f'{name}:{frame.f_lineno}:{frame.f_code.co_name}')
            frame = frame.f_back
        return ' < '.join(names)

    def watch(owner, name, label):
        kind = type(owner)              # the controllers have slots: watch their classes
        original = getattr(kind, name, None)
        if original is None:
            print('not watched', kind.__name__, name)
            return

        def wrapped(*args, **kwargs):
            if doing[0]:
                told[label] += 1
                if told[label] <= 3:
                    said.append(dict(during=doing[0], what=label, stack=stack()))
            return original(*args, **kwargs)
        setattr(kind, name, wrapped)
    watch(page.cue_controller, '_select_cue_ui', 'caption selected')
    watch(page.cue_controller, '_load_selected_style', 'style panel filled')
    watch(page, '_load_style_inspector', 'style panel loaded')
    watch(page.caption_transform_panel, 'refresh', 'position panel refreshed')
    watch(page, '_refresh_video_transform_panel', 'clip panel refreshed')
    watch(page.selection_model, 'set_scope', 'selection written')
    drawer.currentChanged.connect(lambda index: doing[0] and (told.update(['tool page switched']), said.append(
        dict(during=doing[0], what=f'tool page switched to {index}', stack=stack()))))
    scrolls = lambda: [bar.value() for bar in drawer.findChildren(__import__('PySide6.QtWidgets', fromlist=['QScrollBar']).QScrollBar)
                       if bar.isVisible()]
    state = lambda: dict(caption=page.session.selected_cue_id, scope=repr(page.selection_model.scope)[:120],
                         clip=page.timeline.selected_video_clip_id, page=drawer.currentIndex(), undo=page.undo_stack.index(),
                         focus=type(page.window().focusWidget()).__name__, scroll=scrolls())
    lines = bench.rows()
    from PySide6.QtCore import QPoint
    for case in ('nothing', 'caption', 'clip'):
        for index in range(drawer.count()):
            if not drawer.isTabVisible(index):
                continue
            at = lines[200 + index * 7][1]
            bench.to(at + 60)
            page.cue_controller.cancel_selection()
            page.timeline.selected_video_clip_id = ''
            if case == 'caption':
                page._timeline_cue_clicked(lines[200 + index * 7][0])
            elif case == 'clip':
                clip = page.project.video_tracks[0].clips[0]
                page._video_clip_selected(page.project.video_tracks[0].id, clip.id)
            bench.settle(.3)
            drawer.setCurrentIndex(index)
            bench.settle(.6)
            before, name = state(), f'{case} / {drawer.tabText(index)}'
            for what, call, after in (('play', page._command_callbacks['play_pause'], 7.5),
                                      ('pause', page._command_callbacks['play_pause'], .8),
                                      ('seek', lambda: bench.to(lines[230 + index * 7][1] + 60), .8)):
                doing[0] = f'{name} / {what}'
                bench.phase[0] = what
                told.clear()
                mark = len(bench.beats)
                call()
                bench.settle(after)
                gaps = sorted(gap for _at, gap in bench.beats[mark:])
                if what == 'play' and case != 'clip' and index == 1:
                    page.cue_table.scrollTo(page.cue_model.index(page.cue_model.row_for_cue_id(page.session.active_cue_id), 3))
                    page.grab().save(str(bench.folder / f'playing-{case}.png'))
                now = state()
                row = dict(case=doing[0], changed={k: (before[k], now[k]) for k in now if now[k] != before[k]},
                           calls=dict(told), worst=round(gaps[-1], 1), p99=round(gaps[int(len(gaps) * .99)], 1),
                           playing=sorted(page.session.active_cue_ids))
                doing[0] = ''
                result.setdefault('follow', []).append(row)
                print(json.dumps(row, ensure_ascii=False), flush=True)
                before = now
    result['said'] = said


def pages(bench):
    """With 样式 in front: which everyday command brings another tool page to the front?"""
    from PySide6.QtCore import QPointF
    page, commands, drawer, said = bench.page, bench.page._command_callbacks, bench.page.context_drawer, []

    def told(index):
        frame, names = sys._getframe(1), []
        while frame is not None and len(names) < 10:
            names.append(f'{Path(frame.f_code.co_filename).name}:{frame.f_lineno}:{frame.f_code.co_name}')
            frame = frame.f_back
        said.append(' < '.join(name for name in names if not name.startswith('benchmark_')))
    drawer.currentChanged.connect(told)
    timeline, line = page.timeline, bench.rows()[200]

    def click(ms, y, button=bench.Qt.LeftButton):
        from PySide6.QtCore import QPoint
        bench.QTest.mouseClick(timeline, button, bench.Qt.NoModifier, QPoint(int(timeline._time_to_x(ms)), int(y)))
    row_y = lambda: timeline._active_cue_rect(line[0]).center().y()
    clip_y = lambda: timeline._video_track_rect(page.project.video_tracks[0].id).center().y()
    steps = [('play', commands['play_pause'], 4), ('pause', commands['play_pause'], .5),
             ('click ruler', lambda: click(line[1] + 1500, 8), .5), ('click caption', lambda: click(line[1] + 200, row_y()), .5),
             ('play', commands['play_pause'], 4), ('pause', commands['play_pause'], .5),
             ('split', commands['split_at_playhead'], .5), ('Q', commands['trim_start'], .5), ('undo', commands['undo'], .5),
             ('W', commands['trim_end'], .5), ('undo', commands['undo'], .5), ('redo', commands['redo'], .5),
             ('undo', commands['undo'], .5), ('click clip', lambda: click(line[1] + 900, clip_y()), .5),
             ('play', commands['play_pause'], 4), ('pause', commands['play_pause'], .5),
             ('next cue', commands['next_cue'], .5), ('delete', commands['delete'], .5), ('undo', commands['undo'], .5),
             ('razor tool', commands['razor_tool'], .3), ('razor click', lambda: click(line[1] + 1300, clip_y()), .5),
             ('selection tool', commands['selection_tool'], .3), ('undo', commands['undo'], .5),
             ('escape', commands['deselect'] if 'deselect' in commands else page.cue_controller.cancel_selection, .5)]
    for case in (1, 0):
        bench.to(line[1] + 700)
        page.select_cue('')
        for name, call, after in steps:
            if drawer.currentIndex() != case:
                drawer.setCurrentIndex(case)
                bench.settle(.3)
            said.clear()
            timeline.ensure_time_visible(line[1]) if hasattr(timeline, 'ensure_time_visible') else None
            call()
            bench.settle(after)
            row = dict(step=name, front=case, page=drawer.currentIndex(), said=list(said), clip=timeline.selected_video_clip_id,
                       caption=page.session.selected_cue_id, tool=timeline.tool_mode, note=page.save_state.text()[:40])
            bench.result.setdefault('pages', []).append(row)
            print(json.dumps(row, ensure_ascii=False), flush=True)


def wear(bench):
    """The same edits over and over: does an edit cost more once hundreds of others came before it?

    At each checkpoint the same probes run (hover the razor, Q/W, delete, ripple delete, split and
    merge a caption, change its text, undo, redo, save); between checkpoints a mixed run of the same
    commands wears the project on. ``--wear-keep`` leaves the worn project for the control runs
    (``--project``: reopen it, in a new process or without its history)."""
    import gc
    from PySide6.QtCore import QPoint
    from twobyteasr.playback import playback_gc_budget as gc_budget
    from twobyteasr.projects.persistence_queue import queue_for
    page, act, rng, Qt, QTest = bench.page, bench.act, bench.rng, bench.Qt, bench.QTest
    timeline, commands, phase = page.timeline, page._command_callbacks, bench.phase
    collected, began_gc = dict(count=0, ms=0., longest=0.), [0.]

    def watch_gc(state, _info):
        if state == 'start':
            began_gc[0] = time.perf_counter()
        else:
            spent = (time.perf_counter() - began_gc[0]) * 1000
            collected['count'] += 1
            collected['ms'] += spent
            collected['longest'] = max(collected['longest'], spent)
    gc.callbacks.append(watch_gc)
    timeline.setMouseTracking(True)
    done, points = [0], bench.result.setdefault('wear', [])
    autosaved = dict(during=[], idle=[])

    def spot():
        at = rng.randint(30_000, max(60_000, bench.clip_length() - 60_000))
        bench.to(at)
        return at

    def edited(name, call, into=None, after=.0, key=None):
        phase[0] = name
        saving = queue_for(page).busy
        pair = act(key, call=call, after=after, wait_ms=20_000)
        done[0] += 1
        if into is not None:
            into.setdefault(name, []).append(pair[0])
            into.setdefault(name + ' later', []).append(pair[1])
            autosaved['during' if saving else 'idle'].append(pair[0])
        return pair

    def ripple(edge, into=None, after=.0):
        at = spot()
        edited('cut film', lambda: page._commit_playhead_edit('split'), into, after)
        bench.to(at + (900 if edge == Qt.Key_Q else -900))
        before = bench.clip_length()
        edited('Q/W', None, into, after, key=edge)
        if bench.clip_length() >= before:
            raise AssertionError(('Q/W changed nothing', page.save_state.text(), at))

    def caption():
        rows = bench.rows()
        row = rows[rng.randrange(20, len(rows) - 20)]
        bench.to(row[1] + 40)
        page.select_cue(row[0])
        return row

    def caption_edits(number, into=None, after=.0):
        kind = number % 4
        row = caption()
        if kind == 0:
            edited('delete caption', page._delete_current, into, after)
        elif kind == 1:
            edited('ripple delete', commands['ripple_delete'], into, after)
        elif kind == 2:
            edited('caption text', lambda: page.cue_controller.set_text(row[0], f'第{number}次改过的字幕'), into, after)
        else:
            edited('split caption', lambda: page.cue_controller.split_at(row[0], row[1] + (row[2] - row[1]) // 2), into, after)
            edited('merge caption', commands['merge_next'], into, after)

    def hover(into):
        """The pointer crosses captions with the razor in hand, as the window receives it."""
        phase[0] = 'razor'
        spot()
        timeline.set_tool_mode('razor')
        bench.settle(.1)
        track = next(iter(timeline._track_layout()[0].values()))
        left, width = timeline.TRACK_HEADER_WIDTH + 20, timeline._content_right() - timeline.TRACK_HEADER_WIDTH - 40
        for index in range(30):
            point = QPoint(int(left + width * index / 30), int(track.center().y()))
            started = time.perf_counter()
            top = timeline.window()
            QTest.mouseMove(top.windowHandle(), timeline.mapTo(top, point))
            bench.app.processEvents()
            into.setdefault('razor hover', []).append((time.perf_counter() - started) * 1000)
        timeline.set_tool_mode('selection')

    def save(into, name):
        queue = queue_for(page)
        bench.wait(lambda: not queue.busy, 'earlier save', 180)
        jobs, mark = queue.jobs_started, time.perf_counter()
        page.studio_save_button.click()
        clicked = (time.perf_counter() - mark) * 1000
        bench.wait(lambda: queue.jobs_started > jobs and not queue.busy, 'save', 240)
        total = (time.perf_counter() - mark) * 1000
        stop = max((gap for at, gap in bench.beats if at >= mark), default=0)
        into[name] = dict(click=round(clicked, 1), total=round(total, 1), longest_stop=round(stop, 1),
                          **_save_counts(page))
        bench.result.setdefault('save_stages', []).append([done[0], name, _save_stages(page)])

    def checkpoint(label):
        probes, saves = {}, {}
        measured = time.perf_counter()
        gc_before = dict(collected)
        for index in range(bench.options.probes):
            hover(probes)
            ripple(Qt.Key_Q if index % 2 else Qt.Key_W, probes, .3)
            for number in range(4):
                caption_edits(number, probes, .3)
            edited('undo', commands['undo'], probes, .3)
            edited('redo', commands['redo'], probes, .3)
        phase[0] = 'save'
        save(saves, 'after edits')
        save(saves, 'unchanged')
        row = caption()
        page.cue_controller.set_text(row[0], f'只改一个字{done[0]}')
        bench.settle(.6)                # its own redraw is not the save's
        save(saves, 'one text')
        gaps = [gap for at, gap in bench.beats if at > measured]
        graph = __import__('twobyteasr.studio.history_drawer_ui', fromlist=['journal']).journal(page.project)
        gc.collect(0)
        point = dict(ops=label, done=done[0], revision=page.session.runtime.revision, undo=page.undo_stack.count(),
                     captions=len(bench.rows()), journal_nodes=len(graph['nodes']),
                     project_bytes=Path(page.project_path).stat().st_size, objects=len(gc.get_objects()),
                     private_mb=round((gc_budget.private_bytes() or 0) / 1e6),
                     gc={key: round(collected[key] - (gc_before[key] if key != 'longest' else 0), 1) for key in collected},
                     longest_stop=round(max(gaps, default=0), 1), over_100=sum(gap > 100 for gap in gaps),
                     legacy=bench.owner()['legacy'], saves=saves,
                     probes={name: percentiles(values) for name, values in probes.items()})
        points.append(point)
        print(json.dumps({**{k: v for k, v in point.items() if k != 'probes'},
                          'p50': {k: v['p50'] for k, v in point['probes'].items() if 'later' not in k},
                          'p95': {k: v['p95'] for k, v in point['probes'].items() if 'later' not in k}},
                         ensure_ascii=False), flush=True)
    marks = [int(value) for value in bench.options.checkpoints.split(',')]
    limit = time.monotonic() + bench.options.timeout - 60
    for mark in marks:
        while done[0] < mark:
            if time.monotonic() > limit:
                break
            number = done[0]
            if number % 3 == 0:
                ripple(Qt.Key_Q if number % 2 else Qt.Key_W)
            else:
                caption_edits(rng.randrange(4))
            if number % 7 == 0:
                edited('undo', commands['undo'])
                edited('redo', commands['redo'])
        if time.monotonic() > limit:
            bench.result['stopped_at'] = done[0]
            break
        checkpoint(mark)
    bench.result['autosave'] = {key: percentiles(values) for key, values in autosaved.items()}
    if bench.options.reopen:
        ready = []
        phase[0] = 'reopen'
        page.open_project(Path(page.project_path), on_ready=lambda: ready.append(True))
        bench.wait(lambda: ready, 'reopen', 120)
        bench.settle(3)
        checkpoint('reopened')
    gc.callbacks.remove(watch_gc)


def speakers(bench):
    """The speaker manager with 135 labels: what each action on all the small ones costs."""
    from twobyteasr.studio.studio_speaker_manager import SpeakerManagerDialog
    from PySide6.QtWidgets import QMessageBox
    page, result, app = bench.page, bench.result, bench.app
    from twobyteasr.studio import studio_speaker_manager as manager
    manager.studio_message_box = lambda *a, **k: QMessageBox.StandardButton.Yes
    result['speakers'] = table = []

    def measure(name, call, after=1.2):
        bench.phase[0] = name
        mark, before = len(bench.beats), page.undo_stack.index()
        profile = None
        if bench.options.profile:
            import cProfile
            profile = cProfile.Profile()
            profile.enable()
        began = time.perf_counter()
        call()
        returned = (time.perf_counter() - began) * 1000
        bench.settle(after)
        if profile is not None:
            profile.disable()
            profile.dump_stats(str(bench.folder / f'{name}.prof'))
        gaps = [(at, gap) for at, gap in bench.beats[mark:]]
        late = [at for at, gap in gaps if gap > 50]
        row = dict(action=name, returned=round(returned), longest_stop=round(max(gap for _at, gap in gaps)),
                   quiet_after=round((late[-1] - began) * 1000) if late else 0, legacy=bench.owner()['legacy'], undo_steps=page.undo_stack.index() - before,
                   boxes={kind: len(dialog._box_keys(kind)) for kind in dialog.boxes} if dialog is not None else None,
                   speakers=len(page.project.speakers), captions=len(page.project.cues))
        table.append(row)
        print(json.dumps(row, ensure_ascii=False), flush=True)
        return row
    dialog = None

    def open_it():
        nonlocal dialog
        dialog = SpeakerManagerDialog(page, defer_board=True)
        dialog.resize(1100, 860)
        dialog.show()
        bench.wait(lambda: dialog._data, 'board', 60)
    measure('open', open_it, 2)
    state = lambda: (bench.rows(), json.dumps(page.project.generation_metadata['speaker_recovery']['roles'], sort_keys=True),
                     [(s.id, s.name) for s in page.project.speakers])
    measure('organise', lambda: dialog._organize(None))
    dialog.grab().save(str(bench.folder / 'grouped.png'))
    small = lambda: dialog._box_keys('secondary')
    first = state()
    for name, call in (('ignore all', dialog.group_ignore_button.click),
                       ('game all', lambda: dialog._apply_move(small(), 'game')),
                       ('merge all into the first', lambda: dialog._merge_many(small(), small()[0])),
                       ('delete 40', lambda: dialog._delete_speakers(small()[:40], confirm=True))):
        measure(name, call, 2)
        dialog.grab().save(str(bench.folder / f'{name}.png'))
        done = state()
        measure('undo ' + name, page.undo_stack.undo, 2)
        if state() != first:
            raise AssertionError((name, 'undo did not bring everything back'))
        measure('redo ' + name, page.undo_stack.redo, 2)
        if state() != done:
            raise AssertionError((name, 'redo'))
        page.undo_stack.undo()
        bench.settle(1)
    measure('ignore one', lambda: dialog._apply_move(small()[:1], 'ignore'))
    measure('undo ignore one', page.undo_stack.undo)
    dialog.group_ignore_button.click()
    bench.settle(1)
    measure('restore 30', lambda: dialog._apply_move(dialog._box_keys('ignore')[:30], 'secondary'))
    dialog.close()


def _save_stages(page):
    timeline = getattr(page, '_last_save_timeline', None) or {}
    return dict(events=[{key: value for key, value in event.items() if key != 'thread_id'}
                        for event in timeline.get('events') or ()], counters=timeline.get('counters'))


def _save_counts(page):
    timeline = getattr(page, '_last_save_timeline', None) or {}
    counters = timeline.get('counters') or {}
    return {key: counters[key] for key in ('pieces_encoded', 'pieces_reused') if key in counters}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--output', required=True)
    parser.add_argument('--source', default=str(HERE))
    parser.add_argument('--mode', choices=('edit', 'walk', 'wear', 'follow', 'pages', 'speakers'), default='edit')
    parser.add_argument('--open', choices=('normal', 'recovered'), default='normal')
    for name, value in (('cues', 890), ('minutes', 48), ('speakers', 1), ('history', 60), ('samples', 12), ('evidence', 1)):
        parser.add_argument('--' + name, type=int, default=value)
    parser.add_argument('--movie', default='')
    parser.add_argument('--project', default='', help='a finished project of an earlier run instead of a new one')
    parser.add_argument('--checkpoints', default='0,10,25,50,100,200,300')
    parser.add_argument('--probes', type=int, default=3)
    parser.add_argument('--reopen', action='store_true')
    parser.add_argument('--profile', action='store_true')
    parser.add_argument('--split-key', action='store_true')
    parser.add_argument('--panels-only', action='store_true')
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
    print((folder / 'stdout.log').read_text('utf-8', 'replace')[-6000:])
    if code:
        print((folder / 'stderr.log').read_text('utf-8', 'replace')[-4000:])
    return code


if __name__ == '__main__':
    sys.exit(main())
