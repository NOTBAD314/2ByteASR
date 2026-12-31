"""A hidden browser that draws small HTML pages for the program (2026-12-21).

兔白's drawings are HTML that an AI wrote a moment ago, so they must not run inside the program. They run in the
``chrome-headless-shell`` that already ships for the video renderer: its own sandboxed process, talked to over two
pipes (no port), without network, files, downloads or windows of its own. A page gives pictures back and takes
the mouse and the keyboard; it can ask for the two things ``ALLOWED`` names, and only just after the user
touched it.

No Qt in here: ``Page.heard`` is called on the reader thread and the caller moves it where it needs it.
"""
from __future__ import annotations

import base64
import itertools
import json
import math
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from ..i18n import tr

CSP = ("default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:; "
       "font-src https://tubai.invalid; form-action 'none'; base-uri 'none'; frame-src 'none'; webrtc 'block'")
FLAGS = ('--no-first-run', '--hide-scrollbars', '--disable-gpu', '--mute-audio', '--disable-extensions',
         '--disable-background-networking', '--disable-component-update', '--disable-sync', '--no-pings',
         '--host-resolver-rules=MAP * ~NOTFOUND', '--proxy-server=127.0.0.1:9', '--proxy-bypass-list=<-loopback>',
         '--force-webrtc-ip-handling-policy=disable_non_proxied_udp', '--js-flags=--max-old-space-size=256')
ALLOWED = ('jump', 'ask')          # what a page may ask the program for, see ``Page._bound``
FIRST_PICTURE_SECONDS = 8.0        # a page that shows nothing by then is stopped
STUCK_SECONDS = 5.0                # an unanswered page: its script is running in circles
TOUCH_SECONDS = 3.0                # how long after a click or a key a page may ask for something
IDLE_SECONDS = 60.0                # nobody has a page open: the browser goes away
MIN_HEIGHT, MAX_HEIGHT = 24, 1600

# Runs before the page's own code: says how tall it is, which cursor it wants, and takes away what it has no use for.
PRELUDE = """(()=>{const say=window.__app;const tell=(w,v)=>say(JSON.stringify([w,v]));
for(const n of ['RTCPeerConnection','webkitRTCPeerConnection','RTCDataChannel','Worker','SharedWorker','WebSocket','open','print'])
try{Object.defineProperty(window,n,{value:undefined,configurable:false,writable:false})}catch(e){}
window.__tell=tell;let last='';
addEventListener('mousemove',e=>{const c=e.target instanceof Element?getComputedStyle(e.target).cursor:'';
const t=c==='auto'&&e.target.closest&&e.target.closest('input:not([type=range]),textarea')?'text':c;if(t!==last){last=t;tell('cursor',t)}},true);})()"""
MEASURE = """(async()=>{const nap=ms=>new Promise(r=>setTimeout(r,ms));
try{await Promise.race([document.fonts.ready,nap(2500)])}catch(e){}
await Promise.race([new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r))),nap(120)]);
const b=document.body,wide=innerWidth;let over=0,seen=0,cut='';
for(const e of b.querySelectorAll('*')){if(['STYLE','SCRIPT','OPTION'].includes(e.tagName))continue;const r=e.getBoundingClientRect();
if(r.width<1||r.height<1)continue;const s=getComputedStyle(e);if(s.visibility==='hidden'||s.opacity==='0')continue;seen++;
if(r.right-wide>over&&!e.closest('svg svg')){over=r.right-wide;cut=(e.textContent||e.tagName).trim().slice(0,24)}}
new ResizeObserver(()=>__tell('height',Math.ceil(b.getBoundingClientRect().height))).observe(b);
return JSON.stringify({height:Math.ceil(b.getBoundingClientRect().height),over:Math.round(over),cut:cut,seen:seen})})()"""


class BrowserMissing(RuntimeError):
    """The browser is not in this installation or does not start on this computer."""


def _on_network(path: Path) -> bool:
    """The browser's sandbox cannot start from a network drive; such an installation gets a local copy."""
    if sys.platform != 'win32':
        return False
    text = str(path.resolve())
    if text.startswith('\\\\'):
        return True
    import ctypes
    return ctypes.windll.kernel32.GetDriveTypeW(text[:3]) == 4


def _local_copy(executable: Path, cache: Path) -> Path:
    stat = executable.stat()
    folder = cache / f'browser-{stat.st_size:x}-{stat.st_mtime_ns // 10**9:x}'
    if not (folder / executable.name).is_file():
        cache.mkdir(parents=True, exist_ok=True)
        staged = cache / f'{folder.name}.{os.getpid()}.part'
        shutil.rmtree(staged, ignore_errors=True)
        shutil.copytree(executable.parent, staged)
        try:
            staged.rename(folder)
        except OSError:                        # another window of the program was quicker
            shutil.rmtree(staged, ignore_errors=True)
            if not (folder / executable.name).is_file():
                raise
        for old in cache.glob('browser-*'):
            if old != folder:
                shutil.rmtree(old, ignore_errors=True)
    return folder / executable.name


def cache_folder() -> Path:
    from ..runtime_paths import user_data_root
    return user_data_root() / 'cache' / 'drawing-browser'


def find_browser() -> Path:
    """The shipped browser, somewhere it can start from. Copying is slow (seconds): never on the GUI thread."""
    from .platform_browser import bundled_browser, dependency_root, launchable
    chosen = os.environ.get('TWOBYTEASR_DRAWING_BROWSER', '')
    if chosen:
        path = Path(chosen)
    else:
        from .renderer_environment import renderer_root
        path = bundled_browser(dependency_root(renderer_root()))
    if not path.is_file():
        raise BrowserMissing(tr('这个安装里没有画图用的浏览器'))
    if _on_network(path) or not launchable(path):
        path = _local_copy(path, cache_folder())
    return path


def _sweep(folder: Path) -> None:
    """Profiles of programs that were killed. One in use cannot be renamed on Windows; elsewhere ask for its owner."""
    for old in folder.glob('profile-*'):
        try:
            if sys.platform != 'win32':
                try:
                    os.kill(int(old.name.split('-')[1]), 0)
                    continue
                except (ProcessLookupError, ValueError, IndexError):
                    pass
            gone = old.with_name('gone-' + old.name)
            old.rename(gone)
            shutil.rmtree(gone, ignore_errors=True)
        except OSError:
            continue


class Page:
    """One HTML page. ``heard(kind, value)`` gets, on the reader thread:

    ``picture`` PNG bytes, ``height`` CSS pixels, ``ready`` a dict (height, over, cut, seen, errors) once after the
    first picture, ``jump`` seconds, ``ask`` a sentence, ``cursor`` a CSS cursor, ``failed`` why it ended.
    """

    def __init__(self, browser, html: str, width: int, scale: float, heard):
        self.browser, self.heard = browser, heard
        self.html, self.width, self.scale, self.height = html, max(1, int(width)), float(scale), 300
        self.target = self.session = None
        self.closed, self.shown, self.paused = False, False, False
        self.errors: list[str] = []
        self.blocked: list[str] = []
        self._touched = 0.0
        self._down = False
        self._asked: dict[int, float] = {}
        self._born = time.monotonic()
        self._stopped = 0.0

    # -- setting up (each step answers on the reader thread)
    def _open(self):
        self.browser.send('Target.createTarget', dict(url='about:blank', width=self.width, height=self.height),
                          done=self._made, lost=lambda e: self._end(tr('浏览器没有打开这一页')))

    def _made(self, result):
        self.target = result['targetId']
        if self.closed:
            self.browser.send('Target.closeTarget', dict(targetId=self.target))
            return
        self.browser.send('Target.attachToTarget', dict(targetId=self.target, flatten=True),
                          done=self._attached, lost=lambda e: self._end(tr('浏览器没有打开这一页')))

    def _attached(self, result):
        self.session = result['sessionId']
        self.browser.sessions[self.session] = self
        for method, params in (('Page.enable', {}), ('Runtime.enable', {}),
                               ('Fetch.enable', dict(patterns=[dict(urlPattern='*')])),
                               ('Runtime.addBinding', dict(name='__app')),
                               ('Emulation.setDefaultBackgroundColorOverride', dict(color=dict(r=0, g=0, b=0, a=0)))):
            self.call(method, params)
        self._size()
        self.call('Page.getFrameTree', done=self._fill)

    def _fill(self, result):
        # the observer and the cursor come first, so a page that stops half way still has a height
        self.call('Runtime.evaluate', dict(expression='1'))
        self.call('Page.setDocumentContent', dict(frameId=result['frameTree']['frame']['id'], html=self.html),
                  done=lambda _r: self.call('Runtime.evaluate', dict(expression=MEASURE, awaitPromise=True, returnByValue=True),
                                            done=self._measured))

    def _measured(self, result):
        try:
            self._facts = json.loads(result['result']['value'])
        except (KeyError, TypeError, ValueError):
            self._facts = dict(height=self.height, over=0, cut='', seen=0)
        self._grow(self._facts['height'], tell=False)
        self.call('Page.captureScreenshot', dict(format='png'), done=self._first)
        self.call('Page.startScreencast', dict(format='png', everyNthFrame=1))

    def _first(self, result):
        self.shown = True
        self.heard('height', self.height)
        self.heard('picture', base64.b64decode(result['data']))
        self.heard('ready', dict(self._facts, height=self.height, errors=list(self.errors)))

    # -- the caller's side
    def call(self, method, params=None, done=None, lost=None):
        if not self.session or self.closed:
            return
        number = self.browser.send(method, params, session=self.session, done=done, lost=lost)
        self._asked[number] = time.monotonic()

    def _size(self):
        self.call('Emulation.setDeviceMetricsOverride', dict(width=self.width, height=self.height,
                                                             deviceScaleFactor=self.scale, mobile=False))

    def _grow(self, height, tell=True):
        height = max(MIN_HEIGHT, min(MAX_HEIGHT, int(height)))
        if height == self.height:
            return
        self.height = height
        self._size()
        if tell:
            self.heard('height', height)
            self.still()

    def still(self):
        """A picture now: a page that does not move sends none by itself after its size changed."""
        self.call('Page.captureScreenshot', dict(format='png'),
                  done=lambda r: self.heard('picture', base64.b64decode(r['data'])))

    def resize(self, width: int, scale: float):
        if (int(width), float(scale)) == (self.width, self.scale) or width < 1:
            return
        self.width, self.scale = int(width), float(scale)
        self._size()
        if self.shown:
            self.still()

    def pause(self, paused: bool):
        """Nobody looks at it: no pictures, no timers, no work."""
        if paused == self.paused or not self.shown:
            return
        self.paused = paused
        if paused:
            self.call('Page.stopScreencast')
            self.call('Emulation.setFocusEmulationEnabled', dict(enabled=False))
            self.call('Page.setWebLifecycleState', dict(state='frozen'))
        else:
            self.call('Page.setWebLifecycleState', dict(state='active'))
            # a thawed page stays "hidden", without timers, until it believes it has the focus
            self.call('Emulation.setFocusEmulationEnabled', dict(enabled=True))
            self.call('Page.startScreencast', dict(format='png', everyNthFrame=1))
            self.still()

    def mouse(self, kind: str, x: float, y: float, button='none', clicks=0, modifiers=0):
        """``kind``: press, move, release, leave."""
        if kind in ('press', 'release'):
            self._down = kind == 'press'
        if self._down or kind == 'release':
            self._touched = time.monotonic()
        if kind == 'leave':
            x = y = -9
        name = dict(press='mousePressed', release='mouseReleased').get(kind, 'mouseMoved')
        self.call('Input.dispatchMouseEvent', dict(type=name, x=x, y=y, button=button if name != 'mouseMoved' or self._down else 'none',
                                                   buttons=1 if self._down else 0, clickCount=clicks, modifiers=modifiers))

    def key(self, down: bool, key: str, code: int, text='', modifiers=0):
        self._touched = time.monotonic()
        self.call('Input.dispatchKeyEvent', dict(type='keyDown' if down else 'keyUp', key=key, text=text if down else '',
                                                 windowsVirtualKeyCode=code, modifiers=modifiers))

    def text(self, words: str):
        self._touched = time.monotonic()
        self.call('Input.insertText', dict(text=words))

    def run(self, expression: str, done=None):
        self.call('Runtime.evaluate', dict(expression=expression, returnByValue=True, awaitPromise=True),
                  done=(lambda r: done(r.get('result', {}).get('value'))) if done else None)

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.browser.forget(self)

    # -- what comes back
    def _end(self, why):
        if not self.closed:
            self.close()
            self.heard('failed', why)

    def _event(self, name, params):
        if name == 'Page.screencastFrame':
            self.call('Page.screencastFrameAck', dict(sessionId=params['sessionId']))
            if self.shown:
                self.heard('picture', base64.b64decode(params['data']))
        elif name == 'Runtime.bindingCalled':
            self._bound(params.get('payload', ''))
        elif name == 'Fetch.requestPaused':
            self._wants(params)
        elif name == 'Runtime.exceptionThrown':
            detail = params['exceptionDetails']
            words = (detail.get('exception') or {}).get('description') or detail.get('text', '')
            if len(self.errors) < 8:
                self.errors.append(' '.join(words.split())[:240])
        elif name == 'Page.javascriptDialogOpening':
            self.call('Page.handleJavaScriptDialog', dict(accept=False))
        elif name in ('Inspector.targetCrashed', 'Target.detachedFromTarget'):
            self._end(tr('这张图的程序停了'))

    def _bound(self, payload):
        try:
            what, value = json.loads(payload)
        except (TypeError, ValueError):
            return
        if what == 'height' and isinstance(value, (int, float)) and math.isfinite(value) and self.shown:
            self._grow(value)
        elif what == 'cursor' and isinstance(value, str):
            self.heard('cursor', value[:20])
        elif what in ALLOWED and time.monotonic() - self._touched <= TOUCH_SECONDS:
            if what == 'jump' and isinstance(value, (int, float)) and math.isfinite(value) and value >= 0:
                self.heard('jump', float(value))
            elif what == 'ask' and isinstance(value, str) and value.strip():
                self.heard('ask', ' '.join(value.split())[:200])

    def _wants(self, params):
        url = params['request']['url']
        given = self.browser.resources.get(url)
        if given:
            mime, data = given
            self.call('Fetch.fulfillRequest', dict(requestId=params['requestId'], responseCode=200, body=data, responseHeaders=[
                dict(name='Content-Type', value=mime), dict(name='Access-Control-Allow-Origin', value='*')]))
            return
        if len(self.blocked) < 20:
            self.blocked.append(url[:80])
        self.call('Fetch.failRequest', dict(requestId=params['requestId'], errorReason='Aborted'))

    def _check(self, now):
        """From the watch thread: a page that does not answer is running in circles."""
        late = min(self._asked.values(), default=now)
        if not self.shown and now - self._born > FIRST_PICTURE_SECONDS:
            self.call('Runtime.terminateExecution')
            self._end(tr('这张图一直没有画出来'))
        elif self.shown and now - late > STUCK_SECONDS:
            if not self._stopped:
                self._stopped = now
                self.call('Runtime.terminateExecution')
            elif now - self._stopped > STUCK_SECONDS:
                self._end(tr('这张图的程序卡住了'))
        elif self._stopped and now - late < STUCK_SECONDS:
            self._stopped = 0.0
            self.errors.append('有一段程式跑了太久，已经停掉')


class PageBrowser:
    """The process and its two pipes. ``resources`` maps the only addresses a page may load to (mime, bytes).
    ``memory_mb`` limits the browser with all its pages (Windows only)."""

    def __init__(self, executable: Path | None = None, resources=None, memory_mb: int | None = None):
        self.memory_mb = memory_mb
        self.executable = Path(executable) if executable else None
        self.resources = {url: (mime, base64.b64encode(data).decode()) for url, (mime, data) in (resources or {}).items()}
        self.sessions: dict[str, Page] = {}
        self.pages: list[Page] = []
        self.process = None
        self.lost = False
        self._numbers = itertools.count(1)
        self._waiting: dict[int, tuple] = {}
        self._lock = threading.RLock()
        self._out: queue.Queue = queue.Queue()
        self._over = threading.Event()
        self._quiet_since = time.monotonic()
        self.on_idle = None

    # -- the process
    def start(self) -> 'PageBrowser':
        executable = self.executable or find_browser()
        folder = cache_folder()
        folder.mkdir(parents=True, exist_ok=True)
        _sweep(folder)
        self.profile = folder / f'profile-{os.getpid()}-{time.time_ns():x}'
        arguments = [*FLAGS, f'--user-data-dir={self.profile}', '--remote-debugging-pipe', 'about:blank']
        to_child, write = os.pipe()
        read, from_child = os.pipe()
        try:
            self.process = self._spawn(executable, arguments, to_child, from_child)
        except OSError as error:
            for handle in (write, read):
                os.close(handle)
            raise BrowserMissing(tr('画图用的浏览器没有启动：{reason}', reason=str(error))) from error
        finally:
            os.close(to_child)
            os.close(from_child)
        self._pipe_out, self._pipe_in = open(write, 'wb', buffering=0), open(read, 'rb', buffering=0)
        for work, name in ((self._write, 'draw-write'), (self._read, 'draw-read'), (self._watch, 'draw-watch')):
            threading.Thread(target=work, daemon=True, name=name).start()
        self.send('Target.setDiscoverTargets', dict(discover=True))
        self.send('Browser.setDownloadBehavior', dict(behavior='deny'))
        return self

    def _spawn(self, executable, arguments, to_child, from_child):
        from ..system.processes import hidden_subprocess_kwargs, popen_hidden_subprocess
        if sys.platform == 'win32':
            import msvcrt
            handles = [msvcrt.get_osfhandle(to_child), msvcrt.get_osfhandle(from_child)]
            for handle in handles:
                os.set_handle_inheritable(handle, True)
            options = hidden_subprocess_kwargs()
            options['startupinfo'].lpAttributeList = {'handle_list': handles}
            command = [str(executable), f'--remote-debugging-io-pipes={handles[0]},{handles[1]}', *arguments]
            return popen_hidden_subprocess(command, purpose='bunny drawings', own_process_tree=True, close_fds=True,
                                           tree_memory_mb=self.memory_mb, **options)
        # elsewhere the browser reads descriptor 3 and writes descriptor 4
        shell = ['/bin/sh', '-c', f'exec "$0" "$@" 3<&{to_child} 4>&{from_child}', str(executable), *arguments]
        return popen_hidden_subprocess(shell, purpose='bunny drawings', pass_fds=(to_child, from_child))

    def alive(self) -> bool:
        return self.process is not None and not self.lost and self.process.poll() is None

    def close(self, seconds=3.0):
        """Asks it to leave, then makes sure of it. Safe to call twice, and from any thread but the reader."""
        with self._lock:
            pages, self.pages = list(self.pages), []
            self.sessions.clear()
        for page in pages:
            page.closed = True
        if self.process is None:
            return
        self.send('Browser.close')
        try:
            self.process.wait(seconds)
        except subprocess.TimeoutExpired:
            pass
        self._over.set()
        self._out.put(None)
        job = getattr(self.process, '_request_job', None)
        if job is not None:
            try:
                job.close()
            except (OSError, TimeoutError):
                pass
        if self.process.poll() is None:
            from ..system.processes import stop_process_tree
            stop_process_tree(self.process)
        for attempt in range(10):
            shutil.rmtree(self.profile, ignore_errors=True)
            if not self.profile.exists():
                break
            time.sleep(0.1)

    # -- pages
    def open(self, html: str, width: int, scale: float, heard) -> Page:
        return self.show(Page(self, html, width, scale, heard))

    def show(self, page: Page) -> Page:
        with self._lock:
            self.pages.append(page)
        page._open()
        return page

    def forget(self, page: Page):
        with self._lock:
            if page in self.pages:
                self.pages.remove(page)
            self.sessions.pop(page.session, None)
            self._quiet_since = time.monotonic()
        if page.target:
            self.send('Target.closeTarget', dict(targetId=page.target))

    # -- the two pipes
    def send(self, method, params=None, session=None, done=None, lost=None) -> int:
        number = next(self._numbers)
        message = dict(id=number, method=method, params=params or {})
        if session:
            message['sessionId'] = session
        with self._lock:
            self._waiting[number] = (session, done, lost)
        self._out.put(message)
        return number

    def _write(self):
        while (message := self._out.get()) is not None:
            try:
                data = memoryview(json.dumps(message).encode('utf-8') + b'\0')
                while data:
                    data = data[self._pipe_out.write(data):]
            except (OSError, ValueError):
                break
        try:
            self._pipe_out.close()
        except OSError:
            pass

    def _read(self):
        parts: list[bytes] = []
        while True:
            try:
                part = self._pipe_in.read(1 << 20)
            except (OSError, ValueError):
                part = b''
            if not part:
                break
            *whole, rest = part.split(b'\0')
            for one in whole:
                parts.append(one)
                self._take(b''.join(parts))
                parts = []
            parts.append(rest)
        self._pipe_in.close()
        self.lost = True
        with self._lock:
            pages, self.pages = list(self.pages), []
            self.sessions.clear()
        for page in pages:
            page._end(tr('画图的浏览器停了'))

    def _take(self, data):
        try:
            message = json.loads(data)
        except ValueError:
            return
        if 'id' in message:
            with self._lock:
                session, done, lost = self._waiting.pop(message['id'], (None, None, None))
                page = self.sessions.get(session)
            if page is not None:
                page._asked.pop(message['id'], None)
            if 'error' in message:
                if lost:
                    lost(message['error'])
            elif done and (page is None or not page.closed):
                done(message.get('result') or {})
            return
        name, params = message.get('method', ''), message.get('params') or {}
        if name == 'Target.targetCreated' and params['targetInfo'].get('openerId'):
            self.send('Target.closeTarget', dict(targetId=params['targetInfo']['targetId']))   # a page opened a window
            return
        with self._lock:
            page = self.sessions.get(message.get('sessionId') or params.get('sessionId'))
        if page is not None and not page.closed:
            page._event(name, params)

    def _watch(self):
        beat = 0
        while not self._over.wait(1.0):
            if self.lost:
                return
            now, beat = time.monotonic(), beat + 1
            with self._lock:
                pages = list(self.pages)
                quiet = not pages and now - self._quiet_since > IDLE_SECONDS
            for page in pages:
                page._check(now)
                if page.shown and not page.paused and beat % 4 == 0 and not page._asked:
                    page.call('Runtime.evaluate', dict(expression='1'))
            if quiet and self.on_idle is not None:
                self.on_idle(self)
                return


_shared: PageBrowser | None = None
_shared_lock = threading.Lock()
_failures: list[float] = []


def shared(resources=None) -> PageBrowser:
    """The one browser of this program, started when first needed. Slow the first time: call it off the GUI thread."""
    global _shared
    with _shared_lock:
        if _shared is not None and _shared.alive():
            return _shared
        now = time.monotonic()
        _failures[:] = [at for at in _failures if now - at < 60]
        if _shared is not None:
            _failures.append(now)
            _shared.close(0.2)
            _shared = None
        if len(_failures) >= 3:
            raise BrowserMissing(tr('画图用的浏览器一直停掉，先不画了'))
        browser = PageBrowser(resources=resources).start()
        browser.on_idle = _leave
        _shared = browser
        return browser


def _leave(browser):
    global _shared
    with _shared_lock:
        if browser.pages or browser is not _shared:
            return
        _shared = None
    browser.close()


def close_shared():
    """The program is closing."""
    global _shared
    with _shared_lock:
        browser, _shared = _shared, None
    if browser is not None:
        browser.close(1.0)
