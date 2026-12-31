"""How long an editor waits: every everyday action in the real Studio window, for one project of one size.

python scripts/measure_editing.py NAME --captions 10000 --clips 5000 [--rounds 20] [--project FILE] [--label quiet]

Opens a private desktop, a private profile and a private copy of the project. A made project shows a film whose every
picture carries its own number, so the picture on the screen after a cut or a jump is read and not assumed. With
``--project`` a real project is copied; its pictures carry no number and only the player's own position is read.

For each action, from the key or click on:
  sent     the writer has accepted it (edits only)
  shown    the window has drawn it (the timeline and the list)
  frame    the right picture is there
  after    the longest time the window stood still in the half second after it
While it plays: ``stop`` is the longest time the position stood still around the edit, less the longest one in the
second before it. ``play``/``pause``: until the player runs or stands. ``halt`` is the player's own account of the same
edit: from the last picture that followed its neighbour to the next one that does, less the longest such wait before.

``--player`` measures only that part, many times, and says when each step between the key and the film happened.

Writes measure.json (every sample) and measure.md under tmp/rust10/measure-NAME.
"""
import argparse
import json
import math
import os
from pathlib import Path
import shutil
import sys
import threading
import time

TARGETS = {     # what the brief asks for at P95, in ms: (up to 2,500 captions, 10,000)
    'caption select': (16, 25), 'Q': (35, 50), 'W': (35, 50), 'split': (35, 50), 'delete': (35, 50), 'ripple': (35, 50),
    'caption text': (35, 50), 'caption trim': (35, 50), 'undo': (50, 50), 'redo': (50, 50), 'play': (50, 50),
    'pause': (50, 50), 'seek': (100, 100)}


def rank(values, p):
    values = sorted(values)
    return round(values[max(0, math.ceil(p*len(values)/100)-1)], 1) if values else None


def tables(report):
    size = 1 if report['captions'] >= 10000 else 0
    lines = [f"# {report['name']}: {report['captions']} captions, {report['clips']} clips, {report['label']}", '',
             f"open: {report['open_ms']} ms until the project can be edited, picture after {report['picture_ms']} ms, "
             f"longest hold {report['open_hold_ms']} ms", '',
             '| action | n | measured | P50 | P95 | P99 | max | wanted P95 |', '|---|---|---|---|---|---|---|---|']
    for name in dict.fromkeys(row['name'] for row in report['rows']):
        rows = [row for row in report['rows'] if row['name'] == name]
        for part in ('sent', 'shown', 'frame', 'state', 'after', 'stop', 'halt'):
            values = [row[part] for row in rows if row.get(part) is not None]
            if values:
                wanted = TARGETS.get(name)
                main = part == ('frame' if name == 'seek' else 'state' if name in ('play', 'pause') else 'shown')
                goal = wanted[size] if wanted and main else 50 if part in ('stop', 'halt') else ''
                p95 = rank(values, 95)
                verdict = '' if goal == '' else f"{goal} {'ok' if p95 <= goal else 'MISSED'}"
                lines.append(f'| {name} | {len(values)} | {part} | {rank(values, 50)} | {p95} | {rank(values, 99)} | '
                             f'{round(max(values), 1)} | {verdict} |')
    if report.get('steps'):
        from player_stages import table
        lines += table(report['steps'])
    lines += ['', f"wrong: {report['wrong'] or 'nothing'}", f"load: {report['load']}"]
    return '\n'.join(lines)+'\n'


def child(args):
    import gc
    import psutil
    home, tree = Path(os.environ['TWOBYTE_UNIFIED_HOME']), Path(__file__).resolve().parents[1]
    core = tree.parents[1]
    out = Path(os.environ['MEASURE_OUT'])
    os.environ.update(TWOBYTE_UNIFIED_STUDIO='1', TUBAI_JOURNAL_MODE='native', QT_QPA_PLATFORM='windows',
                      TWOBYTEASR_MPV=str(core/'tools/mpv/mpv.exe'), TWOBYTEASR_DISABLE_UPDATE_CHECK='1')
    limit = threading.Timer(args.limit, lambda: os._exit(124))
    limit.daemon = True
    limit.start()
    from twobyteasr.app.settings_profile import configure_gui_settings_profile
    configure_gui_settings_profile()
    from PySide6.QtCore import QEvent, QEventLoop, QObject, QPoint, Qt, QTimer
    from PySide6.QtGui import QImage
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QMainWindow
    import verify_document_matched as matched
    from twobyteasr.playback.playback_gc_budget import install_gui_thread_collector
    from twobyteasr.projects.document_read import read_cue_by_id, read_cues
    from twobyteasr.projects.unified_document import Unified, attached
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.timeline.studio_selection import ClipSelection
    clock = time.perf_counter
    accepted = [0.]
    send = Unified._send

    def told(self, op, **values):
        answer = send(self, op, **values)
        if op in ('studio_native', 'studio_edit', 'studio_checkout', 'studio_cut'):
            accepted[0] = clock()
        return answer
    Unified._send = told
    stages = None
    if args.player:
        from player_stages import Stages
        stages = Stages().install()

    app = QApplication([])
    install_gui_thread_collector(app)
    barcode = args.project is None
    if barcode:
        movie = Path(shutil.copyfile(matched.media(), home/'movie.mp4'))
        raw = matched.fixture(movie, args.captions, args.clips)
        for n, cue in enumerate(raw['cues']):
            cue['text'] = f'Line {n}'
        path = home/'measure.2byteproj'
        path.write_text(json.dumps(raw), encoding='utf8')
    else:
        path = home/Path(args.project).name
        shutil.copyfile(args.project, path)
    report = dict(name=args.name, label=args.label, project=Path(args.project).name if args.project else 'made', rows=[], wrong=[])
    painted, last, holds = {}, clock(), []

    class Painted(QObject):
        def eventFilter(self, widget, event):
            if event.type() == QEvent.Type.Paint:
                painted[widget] = clock()
            return False
    seen = Painted()

    def beat():
        nonlocal last
        now = clock()
        holds.append((now, (now-last)*1000))
        last = now
    timer = QTimer()
    timer.setInterval(4)
    timer.setTimerType(Qt.TimerType.PreciseTimer)
    timer.timeout.connect(beat)
    timer.start()

    def pump(ms):
        loop = QEventLoop()
        QTimer.singleShot(max(1, int(ms)), loop.quit)
        loop.exec()

    def longest(since):
        return round(max((held for at, held in holds if at >= since), default=0), 1)

    def wait(test, seconds):
        end = clock()+seconds
        while not test():
            if clock() > end:
                return False
            pump(2)
        return True

    window, page = QMainWindow(), SubtitleStudioPage()
    window.setCentralWidget(page)
    window.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
    window.resize(1440, 925)
    window.show()
    window.activateWindow()
    pump(600)
    said = []
    page.video.error.connect(said.append)
    began = clock()
    page.open_project(path)
    if not wait(lambda: page.project is not None and attached(page.project) and page.cue_model.rowCount(), 90):
        raise SystemExit('did not open')
    report['open_ms'] = round((clock()-began)*1000)
    player = page.video

    def asked(name):
        try:
            return player.controller.get_property(name)
        except (AttributeError, OSError, RuntimeError, TimeoutError):
            return None                                             # no film in the player yet

    def told_by_player(name):
        """What the player has said by itself. Asking makes the window's thread wait 5 to 36 ms for the answer,
        in the middle of what is measured."""
        return player.controller.observed_property(name)
    wait(lambda: player.controller and player.controller.running and asked('time-pos') is not None, 40)
    report['picture_ms'] = round((clock()-began)*1000)
    pump(3000)
    report['open_hold_ms'] = longest(began)
    player.set_paused(True)
    page.timeline.installEventFilter(seen)
    page.cue_table.viewport().installEventFilter(seen)
    project, timeline, stack = page.project, page.timeline, page.undo_stack
    writer, model = attached(project), page.cue_model
    ids = [cue.id for cue in read_cues(project)]
    report.update(captions=len(ids), clips=sum(len(track.clips) for track in project.video_tracks))
    rows, load, wrong = report['rows'], [], report['wrong']
    ending = threading.Event()

    def machine():
        psutil.cpu_percent()
        while not ending.wait(1):
            load.append((psutil.cpu_percent(), psutil.virtual_memory().available >> 20))
    threading.Thread(target=machine, daemon=True).start()

    def number():
        """The number painted into the picture that is on the screen now."""
        width = min(player.width(), round(player.height()*16/9))
        at = player.mapToGlobal(QPoint((player.width()-width)//2, player.height()//2))-player.screen().geometry().topLeft()
        return matched.decode(player.screen().grabWindow(0, at.x(), at.y(), width, 2).toImage())

    def shot():
        name = home/'shot.png'
        try:
            player.controller.screenshot_to_file(name, mode='video', fast=True)
        except (OSError, RuntimeError, TimeoutError):
            return None
        return matched.decode(QImage(str(name)))

    def source_at(ms):
        track = project.video_tracks[0]
        clip = next((c for c in track.clips if c.timeline_in_ms <= ms < c.timeline_out_ms), None)
        return None if clip is None else clip.source_in_ms+ms-clip.timeline_in_ms

    def picture(began):
        """Until the picture at the playhead is the one the edited film has there."""
        source = source_at(timeline.playhead_ms)
        if not barcode or source is None:
            return None
        wanted, end, found = source//40, clock()+3, None
        while clock() < end:
            found = number()
            if found is None:
                found = shot()
            if found == wanted:
                return round((clock()-began)*1000, 1)
            pump(3)
        wrong.append(f'picture {found} instead of {wanted} at {timeline.playhead_ms}')
        return None

    def act(name, action, *, step=0, frame=False, record=True):
        painted.clear()
        accepted[0], before, head = 0., stack.index(), writer.head
        began = clock()
        action()
        app.processEvents()
        app.processEvents()
        drawn = max(painted.values(), default=clock())
        row = dict(name=name, shown=round((max(drawn, clock())-began)*1000, 1))
        if step:
            if writer.head == head or stack.index() != before+step:
                wrong.append(f'{name}: not done ({page.save_state.text()[:80]})')
                return False
            row['sent'] = round((accepted[0]-began)*1000, 1) if accepted[0] else None
        if frame:
            row['frame'] = picture(began)
        ended = clock()
        pump(450)
        row['after'] = longest(ended)
        if record:
            rows.append(row)
        return True

    def key(code, modifiers=Qt.KeyboardModifier.NoModifier):
        timeline.setFocus()
        QTest.keyClick(timeline, code, modifiers)
    ctrl, shift = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier

    def view(at):
        timeline.set_tool_mode('selection')
        left = max(0, at-6000)
        timeline.set_visible_window(left, (timeline._content_right()-timeline.TRACK_HEADER_WIDTH)*10)
        timeline.setFocus()

    def prepare(at):
        page.cue_controller.cancel_selection()
        timeline._publish_clip_selection(ClipSelection())
        page._seek(at/1000)
        view(at)
        pump(220)

    def there_and_back(name, action, frame):
        if act(name, action, step=1, frame=frame):
            act('undo', lambda: key(Qt.Key.Key_Z, ctrl), step=-1, frame=frame)
            act('redo', lambda: key(Qt.Key.Key_Y, ctrl), step=1, frame=frame)
            act('undo', lambda: key(Qt.Key.Key_Z, ctrl), step=-1, frame=frame)

    def click(at, ruler=False):
        spot = QPoint(round(timeline._time_to_x(at)), 8 if ruler else round(timeline._video_track_rect(project.video_tracks[0].id).center().y()))
        QTest.mouseClick(timeline, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, spot)

    def place(turn):
        """A clip of at least 1.5 s somewhere in the film: near the start, in the middle, near the end in turn."""
        clips = project.video_tracks[0].clips
        share = (.02, .5, .9, .25, .75)[turn % 5]
        for step in range(len(clips)):
            index = (int(len(clips)*share)+turn+step) % len(clips)
            if 0 < index < len(clips)-1 and clips[index].timeline_out_ms-clips[index].timeline_in_ms >= 1500:
                return clips[index]
        return clips[0]

    def moving():
        return told_by_player('time-pos')

    def playing_edit(name, action):
        """The longest time the position stood still: in the second before the edit, and in the second and a half around it."""
        def still(seconds, act_at=None):
            worst, at, old, end, done = 0., clock(), moving(), clock()+seconds, act_at is None
            while clock() < end:
                if not done and clock() >= act_at:
                    done = True
                    action()
                pump(3)
                now = moving()
                if now != old:
                    worst, at, old = max(worst, clock()-at), clock(), now
            return max(worst, clock()-at)*1000
        page.play_button.setFocus() if hasattr(page, 'play_button') else None
        before, head = still(1.), writer.head
        pressed = [0.]
        made, began = action, clock()

        def action():
            pressed[0] = clock()
            made()
        around = still(1.6, clock()+.1)
        if writer.head == head:
            wrong.append(f'playing {name}: not done ({page.save_state.text()[:80]})')
            return
        row = dict(name=f'playing {name}', stop=round(max(0., around-before), 1), before=round(before, 1), around=round(around, 1))
        if stages is not None:
            usual, halt = stages.halt(began-1., pressed[0]), stages.halt(pressed[0]-.1, clock())
            row.update(halt=round(max(0., halt-usual), 1))
            steps('edit', name, pressed[0], row['halt'])
        rows.append(row)

    def steps(kind, name, at, took):
        if stages is None:
            return
        from player_stages import milestones
        log = stages.since(at)
        report.setdefault('steps', []).append(dict(kind=kind, name=name, took=took, steps=milestones(kind, log), log=log))

    def player_only():
        """Play after a jump, an edit while it runs, pause, play again at once, pause."""
        def play(name):
            began_playing = clock()
            key(Qt.Key.Key_Space)
            if not wait(lambda: running(True), 5):
                wrong.append(f'{name}: the player did not start')
                return False
            took = round((clock()-began_playing)*1000, 1)
            start = moving()
            wait(lambda: moving() != start, 3)
            rows.append(dict(name=name, state=took))
            rows.append(dict(name=name+' until it moves', state=round((clock()-began_playing)*1000, 1)))
            steps(name, name, began_playing, took)
            return True

        def pause():
            began_playing = clock()
            key(Qt.Key.Key_Space)
            if not wait(lambda: running(False), 5):
                wrong.append('pause: the player did not stop')
            took = round((clock()-began_playing)*1000, 1)
            rows.append(dict(name='pause', state=took))
            pump(60)
            steps('pause', 'pause', began_playing, took)
            pump(150)
            source = source_at(timeline.playhead_ms)
            if barcode and source is not None:
                found = shot()
                if found is None or abs(found-source//40) > 1:
                    wrong.append(f'paused on picture {found}, the film has {source//40} at {timeline.playhead_ms}')
        for turn in range(args.rounds):
            if clock()-began > args.limit-25:
                report['cut_short'] = turn
                break
            clip = place(turn+1)
            view(clip.timeline_in_ms)
            pump(120)
            click(clip.timeline_in_ms+400, True)
            pump(450+60*(turn % 4))
            depth = stack.index()
            if not play('play'):
                continue
            pump(400)
            name, action = (('Q', lambda: key(Qt.Key.Key_Q)), ('W', lambda: key(Qt.Key.Key_W)))[turn % 2]
            if turn % 8 == 6:
                name, action = 'split', lambda: key(Qt.Key.Key_K, ctrl)
            pressed_at = [0, 0.]
            pressing = action

            def action():
                pressed_at[:] = int(timeline.playhead_ms), clock()
                pressing()
            playing_edit(name, action)
            # The film goes on from the cut: Q takes the clip's head away, everything else leaves the time as it was.
            target = clip.timeline_in_ms if name == 'Q' else pressed_at[0]
            ahead = timeline.playhead_ms-target
            if not -100 <= ahead <= (clock()-pressed_at[1])*1000+300:
                wrong.append(f'playing {name}: went on {ahead} ms from the cut')
            pause()
            pump(250)
            if play('play again'):
                pump(300)
                pause()
            while stack.index() > depth:
                key(Qt.Key.Key_Z, ctrl)
                pump(150)
            pump(150)

    def running(wanted):
        return bool(player._paused) != wanted and told_by_player('pause') is (not wanted)

    try:
        if args.player:
            player_only()
        for turn in range(0 if args.player else args.rounds):
            if clock()-began > args.limit-60:
                report['cut_short'] = turn
                break
            index = int(len(ids)*((.01, .5, .93, .27, .74)[turn % 5]))+turn*3
            row = model.row_for_cue_id(ids[index % len(ids)])
            cell = model.index(row, 3)
            page.cue_table.scrollTo(cell)
            pump(120)
            spot = page.cue_table.visualRect(cell).center()
            act('caption select', lambda: QTest.mouseClick(page.cue_table.viewport(), Qt.MouseButton.LeftButton, pos=spot))
            cue = read_cue_by_id(project, ids[index % len(ids)])
            there_and_back('caption text', lambda: page.cue_controller.set_text(cue.id, cue.text+'。'), False)
            if cue.end_ms-cue.start_ms > 200:
                there_and_back('caption trim', lambda: page._timeline_timing_changed(cue.id, cue.start_ms, cue.end_ms-90), False)
            for name, action, lead in (('Q', lambda: key(Qt.Key.Key_Q), .5), ('W', lambda: key(Qt.Key.Key_W), .5),
                                       ('split', lambda: key(Qt.Key.Key_K, ctrl), .5),
                                       ('delete', lambda: key(Qt.Key.Key_Delete), .3),
                                       ('ripple', lambda: key(Qt.Key.Key_Delete, shift), .3)):
                clip = place(turn)
                at = int(clip.timeline_in_ms+(clip.timeline_out_ms-clip.timeline_in_ms)*lead)//40*40
                prepare(at)
                if name in ('delete', 'ripple'):
                    act('clip select', lambda: click(at))
                there_and_back(name, action, name != 'delete')
            clip = place(turn+1)
            view(clip.timeline_in_ms)
            pump(120)
            act('seek', lambda: click(clip.timeline_in_ms+400, True), frame=True)
            began_playing = clock()
            key(Qt.Key.Key_Space)
            if not wait(lambda: running(True), 5):
                wrong.append('play: the player did not start')
                continue
            start = moving()
            rows.append(dict(name='play', state=round((clock()-began_playing)*1000, 1)))
            wait(lambda: moving() != start, 3)
            rows.append(dict(name='play until it moves', state=round((clock()-began_playing)*1000, 1)))
            pump(500)
            steps = stack.index()
            name, action = (('Q', lambda: key(Qt.Key.Key_Q)), ('W', lambda: key(Qt.Key.Key_W)), ('split', lambda: key(Qt.Key.Key_K, ctrl)),
                            ('caption text', lambda: page.cue_controller.set_text(cue.id, cue.text+'！')))[turn % 4]
            playing_edit(name, action)
            began_playing = clock()
            key(Qt.Key.Key_Space)
            if not wait(lambda: running(False), 5):
                wrong.append('pause: the player did not stop')
            rows.append(dict(name='pause', state=round((clock()-began_playing)*1000, 1)))
            pump(200)
            while stack.index() > steps:
                key(Qt.Key.Key_Z, ctrl)
                pump(120)
        outcome = []
        started = clock()
        page.project_controller.save(on_finished=lambda name, error: outcome.append(error))
        wait(lambda: outcome, 60)
        report['save_ms'] = round((clock()-started)*1000)
        report['save_hold_ms'] = longest(started)
        if not outcome or outcome[0]:
            wrong.append(f'save: {outcome}')
        report['errors'] = said
        report['restarts'] = getattr(getattr(player, 'controller', None), 'actor_status', dict)()
    finally:
        ending.set()
        cpu, free = [row[0] for row in load], [row[1] for row in load]
        report['load'] = dict(cpu_mean=round(sum(cpu)/max(1, len(cpu))), cpu_peak=max(cpu, default=0), free_mb_low=min(free, default=0))
        (out/'measure.json').write_text(json.dumps(report, default=str, ensure_ascii=False), encoding='utf8')
        (out/'measure.md').write_text(tables(report), encoding='utf8', newline='\n')
        print('measured', len(rows), 'wrong', len(wrong), flush=True)
    page.close_page()
    gc.collect()
    os._exit(0)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('name')
    parser.add_argument('--captions', type=int, default=500)
    parser.add_argument('--clips', type=int, default=0, help='default: half as many as captions')
    parser.add_argument('--rounds', type=int, default=20)
    parser.add_argument('--project')
    parser.add_argument('--player', action='store_true', help='only play, pause and edits while it plays, step by step')
    parser.add_argument('--label', default='as the machine is')
    parser.add_argument('--limit', type=int, default=540)
    parser.add_argument('--child', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    args.clips = args.clips or max(4, args.captions//2)
    if args.child:
        child(args)
        return
    from isolated_windows_desktop import run_on_desktop
    from unified_sandbox import ROOT, TREE
    out = ROOT/'tmp/rust10'/f'measure-{args.name}'
    out.mkdir(parents=True, exist_ok=False)
    env = {**os.environ, 'MEASURE_OUT': str(out), 'LOCALAPPDATA': str(out/'local'), 'APPDATA': str(out/'roaming'),
           '2BYTEASR_USER_DATA_ROOT': str(out/'data'), 'PYTHONUTF8': '1'}
    code = run_on_desktop([sys.executable, '-B', '-X', 'utf8', TREE/'scripts/unified_sandbox.py', Path(__file__).resolve(),
                           *sys.argv[1:], '--child'], cwd=TREE, env=env, output=out, timeout=args.limit+60)
    for name in ('local', 'roaming', 'data'):
        shutil.rmtree(out/name, ignore_errors=True)
    print((out/'measure.md').read_text('utf8') if (out/'measure.md').is_file() else
          (out/'stderr.log').read_text('utf8', 'replace')[-3000:])
    sys.exit(code)


if __name__ == '__main__':
    main()
