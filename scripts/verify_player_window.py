"""The real player in a real window on a private desktop: seams, seeks, edits, speeds, uneven media, a busy card.

python scripts/verify_player_window.py --name first [--pressure | --stall] [--tree main]
One run ends within five minutes. ``--pressure`` loads the card with 2.5 GB and constant work for 45 s.
``--stall`` stops the core thread of this run's own mpv for three seconds, four times: what a full card does to it.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time

SCRIPTS = Path(__file__).resolve().parent
CORE = SCRIPTS.parents[2]
LIMIT_S = 290
SEAMS = 48


def media(folder):
    folder.mkdir(parents=True, exist_ok=True)
    plain, uneven, bed = folder/'plain.mp4', folder/'uneven.mkv', folder/'bed.m4a'
    def make(target, *args):
        if not target.is_file():
            part = target.with_name('part-'+target.name)
            subprocess.run(['ffmpeg', '-nostdin', '-y', '-loglevel', 'error', *args, str(part)], check=True, timeout=500,
                           creationflags=subprocess.CREATE_NO_WINDOW)
            part.replace(target)
    make(plain, '-f', 'lavfi', '-i', 'testsrc2=s=1920x1080:r=60:d=100', '-f', 'lavfi', '-i', 'sine=440:r=48000:d=100',
         '-c:v', 'libx264', '-preset', 'ultrafast', '-g', '120', '-c:a', 'aac', '-ac', '2')
    # Every third and fifth frame missing, and nothing before 7 s.
    make(uneven, '-f', 'lavfi', '-i', 'testsrc=s=1280x720:r=60:d=40', '-f', 'lavfi', '-i', 'sine=660:r=48000:d=40',
         '-vf', r"select='mod(n\,3)*mod(n\,5)'", '-fps_mode', 'vfr', '-c:v', 'libx264', '-preset', 'ultrafast', '-g', '60',
         '-c:a', 'aac', '-ac', '2', '-output_ts_offset', '7')
    make(bed, '-f', 'lavfi', '-i', 'sine=220:r=48000:d=100', '-c:a', 'aac', '-ac', '2')
    return plain, uneven, bed


def project(home, files):
    from verify_document_matched import fixture
    plain, uneven, bed = files
    p = fixture(plain, 80, 40)
    p['media'].update(width=1920, height=1080, duration_ms=100000)
    p['edit_sequence']['source_duration_ms'] = 100000
    p['media_pool'][0].update(duration_ms=100000, video_metadata=dict(width=1920, height=1080, fps=60, vfr=False))
    p['media_pool'] += [
        dict(asset_id='uneven', canonical_source=str(uneven), duration_ms=40000,
             video_metadata=dict(width=1280, height=720, fps=60, vfr=True),
             audio_metadata=dict(has_audio=True, sample_rate=48000, channels=2)),
        dict(asset_id='bed', canonical_source=str(bed), duration_ms=100000, video_metadata=dict(has_video=False),
             audio_metadata=dict(has_audio=True, sample_rate=48000, channels=2))]
    video, sound, segments = [], [], []
    at = 0
    pieces = [('src', plain, (i*17 % 90)*1000, 1000) for i in range(SEAMS)]
    pieces += [('uneven', uneven, 2000+i*9000, 5000) for i in range(3)] + [('src', plain, 60000, 30000)]
    for i, (asset, path, start, length) in enumerate(pieces):
        times = dict(timeline_in_ms=at, timeline_out_ms=at+length, source_in_ms=start, source_out_ms=start+length)
        video.append(dict(id=f'v{i}', asset_id=asset, **times))
        sound.append(dict(id=f'a{i}', asset_id=asset, linked_video_clip_id=f'v{i}', link_group_id='av1', **times))
        segments.append(dict(id=f'v{i}', source_path=str(path), **times))
        at += length
    p['video_tracks'][0]['clips'], p['audio_tracks'][0]['clips'], p['edit_sequence']['segments'] = video, sound, segments
    p['audio_tracks'].append(dict(id='A2', name='BGM', clips=[dict(id='bed', asset_id='bed', source_in_ms=0,
        source_out_ms=at, timeline_in_ms=0, timeline_out_ms=at)]))
    fade = dict(media='audio', track_id='A2', left_clip_id='', right_clip_id='bed', edge='in', duration_ms=3000, id='fade')
    p['studio_state'].update(audio_master_mode='mix_all', audio_track_gain_db={'A1': -12., 'A2': -18.},
                             clip_transitions=[fade])
    p['project_id'] = 'player-'+home.name
    path = home/'player.2byteproj'
    path.write_text(json.dumps(p), encoding='utf8')
    return path


def load_card(seconds, bytes_):
    """Hold memory on the card and keep it copying. Freed with this process whatever happens."""
    import ctypes
    threading.Timer(seconds+10, lambda: os._exit(3)).start()
    cuda = ctypes.WinDLL('nvcuda.dll')
    def ok(code):
        if code:
            raise OSError(f'CUDA {code}')
    ok(cuda.cuInit(0))
    context, device = ctypes.c_void_p(), ctypes.c_int()
    ok(cuda.cuDeviceGet(ctypes.byref(device), 0))
    ok(cuda.cuCtxCreate_v2(ctypes.byref(context), 0, device))
    memory = ctypes.c_uint64()
    ok(cuda.cuMemAlloc_v2(ctypes.byref(memory), ctypes.c_size_t(bytes_)))
    end = time.perf_counter()+seconds
    while time.perf_counter() < end:
        for _ in range(24):
            ok(cuda.cuMemsetD8Async(memory, ctypes.c_ubyte(7), ctypes.c_size_t(bytes_), None))
        ok(cuda.cuCtxSynchronize())
    os._exit(0)


class Core:
    """mpv's core thread: the one without which a property goes unanswered."""

    def __init__(self, controller):
        import ctypes
        import psutil
        from twobyteasr.playback.platform_mpv import WindowsIPCStream
        self.kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        self.kernel.OpenThread.restype = ctypes.c_void_p
        self.kernel.SuspendThread.argtypes = self.kernel.ResumeThread.argtypes = [ctypes.c_void_p]
        self.kernel.GetThreadDescription.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        self.path = controller._pipe_path
        self.pipe = WindowsIPCStream(self.path)
        self.ask('disable_event', 'all')
        self.handles = []
        for thread in psutil.Process(controller._process.pid).threads():
            handle, name = self.kernel.OpenThread(0x0842, False, thread.id), ctypes.c_wchar_p()
            self.kernel.GetThreadDescription(handle, ctypes.byref(name))
            if not name.value:
                self.handles.append(handle)

    def ask(self, *command, limit=1.):
        self.pipe.write((json.dumps(dict(command=command, request_id=1))+'\n').encode())
        end = time.perf_counter()+limit
        while time.perf_counter() < end:
            if self.pipe.read_ready(.01):
                return True
        return False

    def stop(self):
        # A core caught idle still lets others read its properties: try until it is caught at work.
        end = time.perf_counter()+20
        while time.perf_counter() < end:
            for handle in self.handles:
                self.kernel.SuspendThread(handle)
                if not self.ask('get_property', 'pause', limit=.08):
                    self.handles = [handle]
                    return True
                self.kernel.ResumeThread(handle)
        return False

    def others(self):
        """Do connections answer by themselves, an old one and one made now?"""
        from twobyteasr.playback.platform_mpv import WindowsIPCStream
        while self.pipe.read_ready(.02):
            pass
        rows = []
        try:
            for pipe in (self.pipe, WindowsIPCStream(self.path)):
                self.pipe, kept = pipe, self.pipe
                rows.append(self.ask('get_time_us', limit=.2))
                self.pipe = kept
            pipe.close()
        except OSError as error:
            rows.append(str(error))
        return rows

    def go(self):
        self.kernel.ResumeThread(self.handles[0])
        for _ in range(100):
            try:
                if self.pipe.read_ready(.01):
                    break
            except OSError:                      # the player has been replaced
                break


def run(mode, out):
    home = Path(os.environ['TWOBYTE_UNIFIED_HOME'])
    assert (home/f'roots-{os.getpid()}.json').is_file()
    out = Path(out)
    threading.Thread(target=lambda: (time.sleep(LIMIT_S), os._exit(124)), daemon=True).start()
    os.environ.update(TWOBYTE_UNIFIED_STUDIO='1', TUBAI_JOURNAL_MODE='native', QT_QPA_PLATFORM='windows',
                      TWOBYTEASR_MPV=str(CORE/'tools/mpv/mpv.exe'), TWOBYTEASR_DISABLE_UPDATE_CHECK='1')
    from twobyteasr.app.settings_profile import configure_gui_settings_profile
    assert configure_gui_settings_profile()
    from PySide6.QtCore import QEventLoop, QTimer, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QMainWindow
    try:
        from twobyteasr.playback import card_pressure
    except ImportError:                          # a tree to compare with
        card_pressure = None
    from twobyteasr.playback.playback_gc_budget import install_gui_thread_collector
    from twobyteasr.projects.unified_document import attached, release
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    clock = time.perf_counter
    app = QApplication([])
    install_gui_thread_collector(app)
    path = project(home, media(CORE/'tmp/player/lab/media'))
    began, messages, hints, report, gaps, status = clock(), [], [], [], [], []

    def pump(ms):
        loop = QEventLoop()
        QTimer.singleShot(max(1, int(ms)), loop.quit)
        loop.exec()

    def wait(test, limit):
        end = clock()+limit
        while not test():
            if clock() > end:
                return False
            pump(10)
        return True

    window, page = QMainWindow(), SubtitleStudioPage()
    window.setCentralWidget(page)
    timeline, video = page.timeline, page.video
    video.error.connect(lambda text: messages.append((round(clock()-began, 1), text)))
    shown = page._show_studio_hint
    page._show_studio_hint = lambda text: (hints.append((round(clock()-began, 1), text)), shown(text))[1]
    last, step = clock(), 'open'

    def tick():
        nonlocal last
        now = clock()
        if now-last > .1:
            gaps.append((step, round((now-last)*1000)))
        last = now
    beat = QTimer()
    beat.timeout.connect(tick)
    waits = []

    def watch(main=threading.get_ident()):
        """Where the window's thread stands whenever it has not answered for 0.3 s."""
        while True:
            time.sleep(.1)
            if beat.isActive() and clock()-last > .3:
                frame, rows = sys._current_frames().get(main), []
                while frame and len(rows) < 9:
                    rows.append(f'{Path(frame.f_code.co_filename).name}:{frame.f_lineno} {frame.f_code.co_name}')
                    frame = frame.f_back
                waits.append((step, round(clock()-last, 1), rows))
    threading.Thread(target=watch, daemon=True).start()

    def key(k, mods=Qt.NoModifier):
        timeline.setFocus()
        QTest.keyClick(timeline, k, mods)

    def seen():
        observed = video.controller.observed_properties() if video.controller else {}
        return timeline.playhead_ms, observed.get('time-pos')

    def playing(seconds, rate=1.):
        """How much the playhead and the decoder moved in this time, as a share of what they should."""
        start, stamp = seen(), clock()
        pump(seconds*1000)
        end, spent = seen(), clock()-stamp
        audio = page.audio_engine._telemetry
        return dict(playhead=round((end[0]-start[0])/1000/spent/rate, 2),
                    decoder=round(((end[1] or 0)-(start[1] or 0))/spent/rate, 2), drift=audio.get('drift_ms'),
                    underruns=audio.get('underruns'))

    def scene(name, action, *, good=lambda value: True):
        nonlocal step
        step = name
        t = clock()
        value = action()
        actor = video.controller.actor_status() if video.controller else {}
        row = dict(scene=name, seconds=round(clock()-t, 2), value=value, good=bool(good(value)),
                   instance=getattr(video.controller, 'instance_id', None), state=video._startup_state,
                   failures=actor.get('transport_failures'), busy=actor.get('busy'), exhausted=actor.get('recovery_exhausted'), messages=list(messages))
        report.append(row)
        print(json.dumps(row, ensure_ascii=False, default=str), flush=True)

    def play():
        t = clock()
        if video._paused and not video.playback_intended:
            key(Qt.Key_Space)
        start = seen()
        moved = wait(lambda: not video._paused and seen()[0] > start[0]+40, 10)
        return round((clock()-t)*1000) if moved else None

    def pause():
        if video.playback_intended or not video._paused:
            key(Qt.Key_Space)
        done = wait(lambda: video._paused, 5)
        a = seen()
        pump(400)
        return done and abs(seen()[0]-a[0]) < 40

    def seek(ms):
        page._seek(ms/1000)
        timeline.set_playhead(ms)

    def seeks(paused):
        for i in range(30):
            seek(1500+(i*7919) % 45000)
            pump(60 if i % 5 else 180)
        target = 40500
        seek(target)
        settled = wait(lambda: not video._playback_clock.exact_seek_pending and not video._seek_hold_active, 5)
        return dict(settled=settled, off=round(timeline.playhead_ms-target), paused=bool(video._paused), wanted=paused)

    def edits(count):
        """Q or W while playing, then taken back: playback has to go on after each."""
        shares, refused = [], 0
        for i in range(count):
            head = core.head
            key(Qt.Key_Q if i % 2 else Qt.Key_W)
            refused += core.head == head
            pump(350)
            if core.head != head:
                key(Qt.Key_Z, Qt.ControlModifier)
            pump(150)
            if video._paused and not video.playback_intended:
                play()
            wait(lambda: not video._paused, 8)
            shares.append(playing(.8)['playhead'])
        return dict(shares=shares, refused=refused, paused=bool(video._paused))

    # mpv's own clock changes its meaning when a new edit list takes over: read, not judged.
    fine = lambda v: v['playhead'] > .8
    code = 1
    try:
        page.open_project(path)
        window.resize(1440, 925)
        window.show()
        window.activateWindow()
        assert wait(lambda: page.project and attached(page.project) and video.controller and video.controller.running
                    and getattr(getattr(page, '_readiness', None), 'ready', True), 60)
        pump(1500)
        core = attached(page.project)
        beat.start(16)
        last = clock()
        first = video.controller.instance_id
        scene('first play', play, good=lambda v: v is not None and v < 5000)
        if mode == '--stall':
            core_thread = Core(video.controller)
            log = []
            def stall(action):
                if video.controller._process.poll() is not None or video.controller.instance_id != first:
                    return 'replaced'
                assert core_thread.stop(), 'core thread not found'
                try:
                    at = clock()
                    print('others answer:', core_thread.others(), flush=True)
                    action()
                    while clock()-at < 3:
                        s = video.controller.actor_status() if video.controller else {}
                        row = [s.get(k) for k in ('transport_failures', 'busy', 'degraded', 'recovery_exhausted', 'last_error')]
                        if not log or log[-1][1:] != row:
                            log.append([round(clock()-at, 2), *row])
                        pump(50)
                finally:
                    core_thread.go()
                print('stopped for', round(clock()-at, 2), log, flush=True)
                log.clear()
                came = wait(lambda: not video._playback_clock.exact_seek_pending and not video._seek_hold_active, 6)
                pump(1500)
                at = timeline.playhead_ms
                moved = playing(1.5)
                return dict(moved, settled=came, at=at, paused=bool(video._paused))
            going = lambda v: v != 'replaced' and v['settled'] and not v['paused'] and v['playhead'] > .8
            scene('core stands still', lambda: stall(lambda: None), good=going)
            scene('seek meanwhile', lambda: stall(lambda: seek(20500)),
                  good=lambda v: going(v) and 20500 <= v['at'] < 26500)
            scene('many cuts meanwhile', lambda: stall(lambda: [(seek(3000+i*700), pump(60)) for i in range(12)]),
                  good=lambda v: going(v) and 10700 <= v['at'] < 16700)
            scene('pause meanwhile', lambda: stall(lambda: key(Qt.Key_Space)), good=lambda v: v != 'replaced' and v['paused'])
        elif mode == '--pressure':
            child = subprocess.Popen([sys.executable, str(SCRIPTS/'verify_player_window.py'), '--load', '45',
                                      str(2500 << 20)], creationflags=subprocess.CREATE_NO_WINDOW)
            try:
                for i in range(9):
                    pump(1200)
                    card = card_pressure and card_pressure.current()
                    status.append(card and (round(clock()-began), card.load, (card.free or 0) >> 20, card.short))
                    if i == 3:
                        scene('seeks on a busy card', lambda: seeks(False))
                        play()
                    elif i == 5:
                        scene('edits on a busy card', lambda: edits(3))
                    else:
                        scene('playing on a busy card', lambda: playing(2))
            finally:
                code_of_load = child.wait(60)
            print('load ended', code_of_load, 'card', status, flush=True)
            wait(lambda: card_pressure is None or not card_pressure.current().short, 20)
        else:
            scene('playing over seams', lambda: playing(9), good=fine)
            scene('pause', pause, good=bool)
            scene('fast seeks, paused', lambda: seeks(True), good=lambda v: v['settled'] and abs(v['off']) < 60 and v['paused'])
            scene('play after seeks', play, good=lambda v: v is not None and v < 5000)
            scene('fast seeks, playing', lambda: seeks(False), good=lambda v: v['settled'])
            wait(lambda: not video._paused, 8)
            scene('playing after seeks', lambda: playing(2), good=fine)
            seek(12300)
            wait(lambda: not video._paused, 8)
            scene('Q and W while playing', lambda: edits(8), good=lambda v: not v['paused'] and min(v['shares'][1:]) >= 0)
            for rate in (2., .5, 1.):
                page._set_speed(rate)
                wait(lambda: not video._paused, 8)
                pump(500)
                scene(f'speed {rate}', lambda: playing(3, rate), good=fine)
            seek(46500)
            wait(lambda: not video._paused, 8)
            pump(500)
            scene('uneven media with a late start', lambda: playing(13), good=fine)
            scene('pause in uneven media', pause, good=bool)
            seek(0)
            pump(400)
            play()
            scene('two tracks and a fade', lambda: playing(4), good=fine)
        scene('playing at the end', lambda: (play(), playing(3))[1], good=fine)
        scene('last pause', pause, good=bool)
        window.grab().save(str(out/'window.png'))
        same = video.controller.instance_id == first
        summary = dict(same_player=same, messages=messages, hints=hints, gaps_over_100ms=gaps, card=status,
                       failed=[r['scene'] for r in report if not r['good']], seconds=round(clock()-began),
                       audio={k: page.audio_engine._telemetry.get(k) for k in ('state', 'underruns', 'drift_ms')})
        (out/'report.json').write_text(json.dumps(dict(summary=summary, scenes=report, waits=waits), indent=1, ensure_ascii=False,
                                                  default=str), encoding='utf8')
        print('SUMMARY', json.dumps(summary, ensure_ascii=False, default=str), flush=True)
        code = 0 if same and not messages and not summary['failed'] else 1
    except BaseException:
        import traceback
        traceback.print_exc()
    finally:
        beat.stop()
        window.hide()
        if page.project:
            current = page.project
            page.close_page()
            release(current)
        pump(300)
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(code)


def main():
    if '--load' in sys.argv:
        return load_card(float(sys.argv[2]), int(sys.argv[3]))
    if '--inside' in sys.argv:
        return run(sys.argv[2], sys.argv[-1])
    sys.path.insert(0, str(SCRIPTS))
    from isolated_windows_desktop import run_on_desktop
    media(CORE/'tmp/player/lab/media')           # its encoding does not count against the run
    out = CORE/'tmp/player/window'/sys.argv[sys.argv.index('--name')+1]
    out.mkdir(parents=True, exist_ok=False)
    env = {**os.environ, 'TWOBYTEASR_TEST_ROOT': str(out/'tmp'),
           'TWOBYTE_DOCUMENT_EXE': str(CORE/'target/release/twobyte-document.exe'),
           'PATH': str(CORE/'tools/ffmpeg/bin')+os.pathsep+os.environ['PATH']}
    env.pop('PYTHONPATH', None)
    tree = CORE/'sources'/sys.argv[sys.argv.index('--tree')+1] if '--tree' in sys.argv else SCRIPTS.parent
    command = [sys.executable, '-B', '-X', 'utf8', tree/'scripts/unified_sandbox.py', SCRIPTS/'verify_player_window.py',
               '--inside', next((m for m in ('--pressure', '--stall') if m in sys.argv), '--ordinary'), out]
    code = run_on_desktop(command, cwd=tree, env=env, output=out/'log', timeout=LIMIT_S+10)
    print((out/'log/stdout.log').read_text('utf8', 'replace'))
    print((out/'log/stderr.log').read_text('utf8', 'replace')[-3000:])
    raise SystemExit(code)


if __name__ == '__main__':
    main()
