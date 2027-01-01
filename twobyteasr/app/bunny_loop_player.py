"""兔白 keeps breathing while a project opens: her resting loop played by a process of its own (2026-12-04).

User (2026-12-04): she froze whenever a project opened (2026-12-03, because she stuttered: the
loading holds the GUI thread she is drawn on); asked for a fix, then: 「做兔白獨立繪製吧」.

``BunnyAway`` (this process) draws her resting loop into pictures while she rests
(``design/bunny_loop``) and keeps a helper process of the app (``--bunny-loop``) loaded with them.
When a project starts loading, ``BunnyMascot.hold_still(True, 'loading')`` asks ``begin``: the
helper shows her loop in a layered window of its own exactly over her, on the frame her own clock
is at, and only once that picture is up does the widget stop drawing her. When the loading is over
she draws herself again on the frame the helper is showing and the helper's window goes (``end``).

The helper (``child_main``) is plain Win32 through ctypes — no Qt, its own interpreter — so no
busy moment here can hold it up (the launch screen learnt this: a thread of this process got
5–8 pictures a second while the start held Python's lock). Each beat it follows her layer's
window (the bunny carrier) for place, visibility and stacking: just above it, hidden while it is
hidden or the main window is minimised. It ends with this process (its stdin closes).

Windows only; ``TWOBYTEASR_BUNNY_AWAY=0`` turns it off. Without it, or whenever the loop does not
match her (a move, a sticker, another size...), she stands still as on 2026-12-03.
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time

SHOW_WAIT_S = .025            # the longest the GUI thread waits for the helper's first picture
ENV = 'TWOBYTEASR_BUNNY_AWAY'


def enabled() -> bool:
    if sys.platform != 'win32' or os.environ.get(ENV, '1') == '0':
        return False
    try:
        from PySide6.QtGui import QGuiApplication
        return QGuiApplication.platformName() == 'windows'
    except Exception:  # noqa: BLE001
        return False


class BunnyAway:
    """The big 兔白's player: prepares her loop while she rests, shows it while a project loads."""

    def __init__(self, puck):
        self.puck = puck
        self.loop = None             # bunny_loop.Loop, finished
        self.render = None           # bunny_loop.LoopRender under way
        self.helper = None           # _Helper
        self.showing = False

    # ------------------------------------------------------------ while she rests
    def prepare(self, mascot) -> None:
        from ..design import bunny_loop
        if not enabled() or not getattr(self.puck, 'floating', False) or not bunny_loop.drawable(mascot):
            return
        if mascot.parentWidget() is not self.puck.carrier:
            return
        key = bunny_loop.loop_key(mascot)
        if self.loop is not None and self.loop.key == key:
            if self.helper is None or not self.helper.alive():
                self.helper = _Helper()
                self.helper.load(self.loop)
            return
        if self.render is not None and self.render.key == key:
            return                                   # under way
        self.render = bunny_loop.LoopRender(mascot)
        self._next_slice()

    def _next_slice(self, ms: int | None = None) -> None:
        from PySide6.QtCore import QTimer
        from ..design import bunny_loop
        pending = self.render
        QTimer.singleShot(bunny_loop.SLICE_GAP_MS if ms is None else ms, self.puck.carrier,
                          lambda: self._slice() if pending is self.render else None)

    def _slice(self) -> None:
        from ..design import bunny_loop
        render = self.render
        if render is None:
            return
        try:
            if render.stale():
                self.render = None                   # another size or side: the next rest starts again
                return
            if render.mascot.drawn_away or render.mascot.held_still or not bunny_loop.drawable(render.mascot):
                self._next_slice(250)                # not while she stands still, is away or holds something
                return
            from ..design.transitions import recent_transition
            if recent_transition(.1):
                self._next_slice(110)
                return
            loop = render.step()
        except RuntimeError:
            self.render = None
            return
        if loop is None:
            self._next_slice()
            return
        self.render = None
        self.loop = loop
        if self.helper is None or not self.helper.alive():
            self.helper = _Helper()
        self.helper.load(loop)

    # ------------------------------------------------------------ while a project loads
    def ready_for(self, mascot) -> bool:
        """Never stop the live widget for an old pose, size, DPI or pending load."""
        from ..design import bunny_loop
        loop, helper, carrier = self.loop, self.helper, getattr(self.puck, 'carrier', None)
        return bool(enabled() and loop is not None and helper is not None and carrier is not None
                    and helper.ready(loop.key) and mascot.parentWidget() is carrier
                    and carrier.isVisible() and bunny_loop.loop_key(mascot) == loop.key
                    and bunny_loop.drawable(mascot))

    def begin(self, mascot) -> bool:
        """Her loop is up in the helper's window, on her clock's frame (True), or nothing changed."""
        from ..design import bunny_loop
        if not self.ready_for(mascot) or not bunny_loop.settle(mascot):
            return False
        loop, helper, carrier = self.loop, self.helper, self.puck.carrier
        ratio = carrier.devicePixelRatioF()
        at = mascot.mapTo(carrier, loop.crop.topLeft())
        offset = time.perf_counter() - (mascot.clock() - mascot._started)
        self.showing = helper.show(int(carrier.winId()), round(at.x() * ratio), round(at.y() * ratio), offset)
        if self.showing:
            from ..diagnostics.editor_diagnostics import record
            record('bunny.loading.away', frames=len(loop.frames))
        return self.showing

    def end(self) -> None:
        self.showing = False
        if self.helper is not None:
            self.helper.hide()

    def close(self) -> None:
        self.render = None
        self.showing = False
        helper, self.helper = self.helper, None
        if helper is not None:
            helper.close()


class _Helper:
    """The ``--bunny-loop`` process, its frame files and its replies."""

    def __init__(self):
        import tempfile
        self._directory = tempfile.TemporaryDirectory(prefix='2byteasr-bunny-loop-', ignore_cleanup_errors=True)
        self.folder = self._directory.name
        self.process = None
        self._keys = {}              # load number -> loop key
        self._loaded = None          # the key of the loop the helper holds
        self._number = 0
        self._shown = threading.Event()
        self.last_presentation_ms = ()
        self._lock = threading.Lock()
        self._writing = threading.Lock()
        self._closed = threading.Event()

    def alive(self) -> bool:
        process = self.process
        return not self._closed.is_set() and (process is None or process.poll() is None)

    def ready(self, key) -> bool:
        process = self.process
        return process is not None and self.alive() and self._loaded == key

    def _start(self) -> None:
        import subprocess
        if getattr(sys, 'frozen', False):
            command = [sys.executable, '--bunny-loop', self.folder]
        else:
            python = sys.executable
            windowless = os.path.join(os.path.dirname(python), 'pythonw.exe')
            entry = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                                 'quick_start.py')
            command = [windowless if os.path.isfile(windowless) else python, entry, '--bunny-loop', self.folder]
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, creationflags=0x08000000)    # NO_WINDOW
        self.process = process
        # A shutdown may end our daemon reaper before the helper exits.
        from ..system.process_job import end_with_this_program
        end_with_this_program(process)

        def listen():
            try:
                for line in process.stdout:
                    words = line.decode('ascii', 'replace').split()
                    if not words:
                        continue
                    if words[0] == 'loaded' and len(words) > 1:
                        number = int(words[1])
                        self._loaded = self._keys.get(number)
                        for old in [n for n in self._keys if n < number]:
                            self._keys.pop(old, None)
                            for suffix in ('.bin', '.json'):
                                try:
                                    os.remove(os.path.join(self.folder, f'loop-{old}{suffix}'))
                                except OSError:
                                    pass
                    elif words[0] == 'frames':
                        self.last_presentation_ms = tuple(map(float, words[1:]))
                    elif words[0] == 'shown':
                        self._shown.set()
            except (OSError, ValueError):
                pass
            finally:
                self._loaded = None
                process.stdout.close()

        threading.Thread(target=listen, name='bunny-loop-helper', daemon=True).start()

    def _send(self, line: str) -> bool:
        process = self.process
        if process is None or process.poll() is not None:
            return False
        try:
            with self._lock:
                process.stdin.write((line + '\n').encode('ascii'))
                process.stdin.flush()
            return True
        except (OSError, ValueError, AttributeError):
            return False

    def load(self, loop) -> None:
        """Write the pictures (on a thread) and have the helper read them."""
        if self._closed.is_set():
            return
        from ..design import bunny_loop
        self._number += 1
        number = self._number
        self._keys[number] = loop.key
        frames, blinks = list(loop.frames), dict(loop.blinks)
        meta = dict(width=loop.size[0], height=loop.size[1], frames=len(frames), blinks=sorted(blinks),
                    fps=bunny_loop.FPS, loop_s=bunny_loop.LOOP_S)

        def write_files():
            try:
                base = os.path.join(self.folder, f'loop-{number}')
                with open(base + '.bin', 'wb') as handle:
                    for picture in frames:
                        if self._closed.is_set():
                            return
                        handle.write(picture)
                    for k in meta['blinks']:
                        handle.write(blinks[k])
                with open(base + '.json', 'w', encoding='utf-8') as handle:
                    json.dump(meta, handle)
                if self._closed.is_set():
                    return
                if self.process is None:
                    self._start()
                return True
            except Exception:  # noqa: BLE001 - without the helper she stands still while loading
                self.process = self.process or _Dead()

        def write():
            # Do not race two launches, or leave a new helper behind after
            # close() observed an in-progress Popen with no process yet.
            with self._writing:
                if self._closed.is_set() or number != self._number or not write_files():
                    return
            if not self._closed.is_set() and number == self._number:
                self._send(f'load {number}')

        threading.Thread(target=write, name='bunny-loop-write', daemon=True).start()

    def show(self, owner: int, dx: int, dy: int, offset: float) -> bool:
        self._shown.clear()
        if not self._send(f'show {owner} {dx} {dy} {offset!r}'):
            return False
        if self._shown.wait(SHOW_WAIT_S):
            return True
        self._send('hide')
        return False

    def hide(self) -> None:
        self._send('hide')

    def close(self) -> None:
        if self._closed.is_set():
            return
        self._closed.set()
        threading.Thread(target=self._reap, name='bunny-loop-reap', daemon=True).start()

    def _reap(self) -> None:
        import subprocess
        with self._writing:
            process = self.process
        try:
            if process is None or isinstance(process, _Dead):
                return
            # EOF also releases the child's blocking stdin reader during
            # interpreter shutdown. Never wait on a wedged writer in the UI.
            if self._lock.acquire(timeout=.05):
                try:
                    process.stdin.close()
                except (OSError, ValueError):
                    pass
                finally:
                    self._lock.release()
            try:
                process.wait(timeout=.5)
            except (subprocess.TimeoutExpired, OSError):
                from ..system.processes import stop_process_tree
                stop_process_tree(process, deadline_monotonic=time.monotonic() + 3)
        finally:
            self._directory.cleanup()


class _Dead:
    """A helper that could not start: never ready, never restarted for this loop."""

    stdin = None

    def poll(self):
        return 1


# ================================================================ the helper process
def child_main(folder: str) -> int:
    """``--bunny-loop <folder>``: play the loop files the main process writes there, as told on stdin.

    ``load N``: read ``loop-N.json`` / ``loop-N.bin`` (answers ``loaded N``). ``show OWNER DX DY
    OFFSET``: play over window OWNER at (DX, DY) physical pixels from its top-left, frame for
    ``perf_counter() - OFFSET`` (answers ``shown`` once the first picture is up). ``hide``.
    ``quit``, or stdin closing, ends it."""
    import ctypes
    import queue
    from ctypes import wintypes
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))   # physical pixels
    except (AttributeError, OSError):
        pass
    user = ctypes.WinDLL('user32', use_last_error=True)
    gdi = ctypes.WinDLL('gdi32')
    kernel = ctypes.WinDLL('kernel32')
    winmm = None
    try:
        winmm = ctypes.WinDLL('winmm')
        winmm.timeBeginPeriod(1)
    except OSError:
        winmm = None
    HANDLE = ctypes.c_void_p
    for name, restype, argtypes in (
            ('DefWindowProcW', ctypes.c_ssize_t, [HANDLE, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]),
            ('CreateWindowExW', HANDLE, [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                         ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                         HANDLE, HANDLE, HANDLE, HANDLE]),
            ('ShowWindow', wintypes.BOOL, [HANDLE, ctypes.c_int]),
            ('IsWindow', wintypes.BOOL, [HANDLE]),
            ('IsWindowVisible', wintypes.BOOL, [HANDLE]),
            ('IsIconic', wintypes.BOOL, [HANDLE]),
            ('GetAncestor', HANDLE, [HANDLE, ctypes.c_uint]),
            ('GetWindow', HANDLE, [HANDLE, ctypes.c_uint]),
            ('GetWindowRect', wintypes.BOOL, [HANDLE, ctypes.POINTER(wintypes.RECT)]),
            ('GetWindowLongW', ctypes.c_long, [HANDLE, ctypes.c_int]),
            ('SetWindowPos', wintypes.BOOL, [HANDLE, HANDLE, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                             ctypes.c_uint]),
            ('UpdateLayeredWindow', wintypes.BOOL, [HANDLE, HANDLE, ctypes.POINTER(wintypes.POINT),
                                                    ctypes.POINTER(wintypes.SIZE), HANDLE,
                                                    ctypes.POINTER(wintypes.POINT), wintypes.DWORD, ctypes.c_void_p,
                                                    wintypes.DWORD]),
            ('PeekMessageW', wintypes.BOOL, [ctypes.c_void_p, HANDLE, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint]),
            ('TranslateMessage', wintypes.BOOL, [ctypes.c_void_p]),
            ('DispatchMessageW', ctypes.c_ssize_t, [ctypes.c_void_p]),
            ('RegisterClassExW', wintypes.ATOM, [ctypes.c_void_p]),
            ('DestroyWindow', wintypes.BOOL, [HANDLE])):
        function = getattr(user, name)
        function.restype, function.argtypes = restype, argtypes
    gdi.CreateCompatibleDC.restype, gdi.CreateCompatibleDC.argtypes = HANDLE, [HANDLE]
    gdi.CreateDIBSection.restype = HANDLE
    gdi.CreateDIBSection.argtypes = [HANDLE, ctypes.c_void_p, ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p),
                                     HANDLE, wintypes.DWORD]
    gdi.SelectObject.restype, gdi.SelectObject.argtypes = HANDLE, [HANDLE, HANDLE]
    gdi.DeleteObject.restype, gdi.DeleteObject.argtypes = wintypes.BOOL, [HANDLE]
    kernel.GetModuleHandleW.restype, kernel.GetModuleHandleW.argtypes = HANDLE, [wintypes.LPCWSTR]

    class WNDCLASSEXW(ctypes.Structure):
        _fields_ = [('cbSize', ctypes.c_uint), ('style', ctypes.c_uint), ('lpfnWndProc', ctypes.c_void_p),
                    ('cbClsExtra', ctypes.c_int), ('cbWndExtra', ctypes.c_int), ('hInstance', HANDLE),
                    ('hIcon', HANDLE), ('hCursor', HANDLE), ('hbrBackground', HANDLE),
                    ('lpszMenuName', wintypes.LPCWSTR), ('lpszClassName', wintypes.LPCWSTR), ('hIconSm', HANDLE)]

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [('biSize', wintypes.DWORD), ('biWidth', ctypes.c_long), ('biHeight', ctypes.c_long),
                    ('biPlanes', wintypes.WORD), ('biBitCount', wintypes.WORD), ('biCompression', wintypes.DWORD),
                    ('biSizeImage', wintypes.DWORD), ('biXPelsPerMeter', ctypes.c_long),
                    ('biYPelsPerMeter', ctypes.c_long), ('biClrUsed', wintypes.DWORD),
                    ('biClrImportant', wintypes.DWORD)]

    class BLENDFUNCTION(ctypes.Structure):
        _fields_ = [('BlendOp', ctypes.c_ubyte), ('BlendFlags', ctypes.c_ubyte),
                    ('SourceConstantAlpha', ctypes.c_ubyte), ('AlphaFormat', ctypes.c_ubyte)]

    instance = kernel.GetModuleHandleW(None)
    klass = WNDCLASSEXW()
    klass.cbSize = ctypes.sizeof(WNDCLASSEXW)
    klass.lpfnWndProc = ctypes.cast(user.DefWindowProcW, ctypes.c_void_p).value
    klass.hInstance = instance
    klass.lpszClassName = '2ByteASRBunnyLoop'
    if not user.RegisterClassExW(ctypes.byref(klass)):
        return 1
    ex_style = 0x00080000 | 0x00000020 | 0x00000080 | 0x08000000    # LAYERED, TRANSPARENT, TOOLWINDOW, NOACTIVATE
    hwnd = user.CreateWindowExW(ex_style, klass.lpszClassName, '2ByteASR bunny', 0x80000000,   # WS_POPUP
                                0, 0, 1, 1, None, None, instance, None)
    if not hwnd:
        return 1
    # 2026-12-10 (user: opening a project, 兔白 vanished, came back and vanished again): where
    # Windows animations are on, Windows fades a new window in and out (DWM transitions). She
    # stopped drawing herself at "shown" while this window was only starting to fade in, and at the
    # hand-back it faded out over her as she changed size. It is put up and taken down at once,
    # like the app's other picture windows (floating_anchor.no_system_animation).
    try:
        dwm = ctypes.WinDLL('dwmapi')
        dwm.DwmSetWindowAttribute.argtypes = [HANDLE, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
        dwm.DwmSetWindowAttribute.restype = ctypes.c_long
        off = ctypes.c_int(1)
        dwm.DwmSetWindowAttribute(hwnd, 3, ctypes.byref(off), ctypes.sizeof(off))     # TRANSITIONS_FORCEDISABLED
    except (OSError, AttributeError):
        pass
    memory = gdi.CreateCompatibleDC(None)
    blend = BLENDFUNCTION(0, 0, 255, 1)                  # AC_SRC_OVER, AC_SRC_ALPHA
    message = (ctypes.c_byte * 64)()
    commands: queue.Queue = queue.Queue()

    def listen():
        try:
            for line in sys.stdin.buffer:
                commands.put(line.decode('ascii', 'replace').split())
        except (OSError, ValueError):
            pass
        commands.put(['quit'])

    threading.Thread(target=listen, daemon=True).start()
    sys.stdout.write('ready\n')
    sys.stdout.flush()

    frames, blinks, size = [], {}, (0, 0)
    fps, loop_s = 60, 2.4
    # Diagnostic evidence for native submissions, independent of Qt timer callbacks.
    trace = os.environ.get('TWOBYTEASR_NAVIGATION_TRACE') == '1'
    submitted = []
    bitmap = bits = None
    playing = None                   # (owner, dx, dy, offset)
    shown = False
    last = None                      # (picture index, blink, x, y) last put up
    stacked_at = 0.0
    try:
        while True:
            while user.PeekMessageW(message, None, 0, 0, 1):          # PM_REMOVE
                user.TranslateMessage(message)
                user.DispatchMessageW(message)
            try:
                words = commands.get(timeout=.004 if playing else .05)
            except queue.Empty:
                words = None
            if words:
                word = words[0]
                if word == 'quit':
                    break
                if word == 'load' and len(words) == 2:
                    base = os.path.join(folder, f'loop-{int(words[1])}')
                    with open(base + '.json', encoding='utf-8') as handle:
                        meta = json.load(handle)
                    width, height = int(meta['width']), int(meta['height'])
                    one = width * height * 4
                    count = int(meta['frames'])
                    with open(base + '.bin', 'rb') as handle:
                        def picture_bytes():
                            picture = handle.read(one)
                            if len(picture) != one:
                                raise ValueError('incomplete mascot frame')
                            return picture
                        frames = [picture_bytes() for _ in range(count)]
                        blinks = {int(k): picture_bytes() for k in meta['blinks']}
                    fps, loop_s = int(meta['fps']), float(meta['loop_s'])
                    if (width, height) != size:
                        if bitmap:
                            gdi.DeleteObject(bitmap)
                        header = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), width, -height, 1, 32, 0)
                        bits = ctypes.c_void_p()
                        bitmap = gdi.CreateDIBSection(memory, ctypes.byref(header), 0, ctypes.byref(bits), None, 0)
                        gdi.SelectObject(memory, bitmap)
                        size = (width, height)
                    last = None
                    sys.stdout.write(f'loaded {int(words[1])}\n')
                    sys.stdout.flush()
                elif word == 'show' and len(words) == 5 and frames:
                    playing = (int(words[1]), int(words[2]), int(words[3]), float(words[4]))
                    last, stacked_at = None, 0.0
                    submitted.clear()
                elif word == 'hide':
                    playing = None
                    if trace and submitted:
                        sys.stdout.write('frames ' + ' '.join(map(str, submitted)) + '\n')
                        sys.stdout.flush()
                        submitted.clear()
                    if shown:
                        user.ShowWindow(hwnd, 0)
                        shown = False
            if playing is None:
                continue
            owner, dx, dy, offset = playing
            if not user.IsWindow(owner):
                playing = None
                if shown:
                    user.ShowWindow(hwnd, 0)
                    shown = False
                continue
            root = user.GetAncestor(owner, 3)                         # GA_ROOTOWNER: the main window
            if not user.IsWindowVisible(owner) or (root and user.IsIconic(root)):
                if shown:
                    user.ShowWindow(hwnd, 0)
                    shown = False
                    last = None
                continue
            t = time.perf_counter() - offset
            cycle, phase = divmod(t, loop_s)
            index = int(phase * fps) % len(frames)
            blink = int(cycle) % 2 == 1 and index in blinks            # every other cycle, 4.8 s apart
            rect = wintypes.RECT()
            user.GetWindowRect(owner, ctypes.byref(rect))
            x, y = rect.left + dx, rect.top + dy
            if (index, blink, x, y) != last:
                picture = blinks[index] if blink else frames[index]
                ctypes.memmove(bits, picture, len(picture))
                point, origin = wintypes.POINT(x, y), wintypes.POINT(0, 0)
                extent = wintypes.SIZE(*size)
                drawn = user.UpdateLayeredWindow(hwnd, None, ctypes.byref(point), ctypes.byref(extent), memory,
                                                 ctypes.byref(origin), 0, ctypes.byref(blend), 2)  # ULW_ALPHA
                if not drawn:
                    # No picture on screen yet. Do not acknowledge the handoff.
                    # The command queue's bounded wait paces any retries.
                    continue
                if trace and len(submitted) < 1800:
                    submitted.append(round(time.perf_counter() * 1000, 3))
                last = (index, blink, x, y)
            now = time.perf_counter()
            if not shown or now - stacked_at > .1:
                # Just above her layer's window (below whatever is above it), never topmost.
                above = user.GetWindow(owner, 3)                      # GW_HWNDPREV
                if above != hwnd:
                    topmost = above and user.GetWindowLongW(above, -20) & 0x8   # WS_EX_TOPMOST
                    after = above if above and not topmost else None           # None: HWND_TOP
                    user.SetWindowPos(hwnd, after, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)   # NOSIZE NOMOVE NOACTIVATE
                stacked_at = now
            if not shown:
                user.ShowWindow(hwnd, 4)                              # SW_SHOWNOACTIVATE
                shown = True
                sys.stdout.write('shown\n')
                sys.stdout.flush()
    except Exception:  # noqa: BLE001 - the main process draws her itself again
        return 1
    finally:
        user.DestroyWindow(hwnd)
        if winmm is not None:
            try:
                winmm.timeEndPeriod(1)
            except OSError:
                pass
    return 0


__all__ = ['BunnyAway', 'child_main', 'enabled']
