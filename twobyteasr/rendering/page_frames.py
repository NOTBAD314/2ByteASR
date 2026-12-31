"""An HTML page as a film: what does it look like at this second? (2026-12-23)

A code clip is a small page that an AI or a person wrote. It has one function, ``frame(t)``, ``t`` in seconds of
the clip's own length. The page never runs by itself: its clock stands still and moves only when a picture is asked
for, so the same second always looks the same. ``Date``, ``performance.now``, ``Math.random``, CSS and SVG animations
follow ``t``; CSS transitions are off; ``setTimeout`` and ``requestAnimationFrame`` never ring, which ``Facts.timers``
tells the caller.

It runs in the browser of ``page_browser``, in a process of its own that ends with the drawing: no network, no files,
no windows. The stopped clock is there for equal pictures; what keeps the page in is that process.

Several pages draw at the same time, each a stretch of neighbouring pictures. Taking turns would be as fast, but the
browser smooths an edge a little differently after another picture, and that would shimmer from one to the next.

No Qt and no project in here. Slow (seconds): never on the GUI thread.
"""
from __future__ import annotations

import base64
import json
import re
import threading
import time
from dataclasses import dataclass, field

from ..i18n import tr
from .page_browser import CSP, PRELUDE, BrowserMissing, Page, PageBrowser

STRETCH = 300                      # pictures one page draws in a row
WAITING_BYTES = 400 * 1024 * 1024  # drawn ahead of their turn; past this only the next stretch goes on
PARAMS = re.compile(r'(<script\b[^>]*\bid\s*=\s*["\']?params["\']?[^>]*>)(.*?)(</script>)', re.S | re.I)

# The page's clock. ``__at(t)`` sets it, runs ``frame`` and waits until every image is there.
CLOCK = """(()=>{const now={t:0},base=Date.UTC(2026,0,1),Real=Date,seen=new Set();let s=1;
const random=()=>{s=s+0x6D2B79F5|0;let t=Math.imul(s^s>>>15,1|s);t=t+Math.imul(t^t>>>7,61|t)^t;return((t^t>>>14)>>>0)/4294967296};
window.Date=class extends Real{constructor(...a){if(a.length)super(...a);else super(base+now.t*1000)}static now(){return base+now.t*1000}};
Object.defineProperty(performance,'now',{value:()=>now.t*1000});Math.random=random;
crypto.getRandomValues=a=>{const b=new Uint8Array(a.buffer,a.byteOffset,a.byteLength);for(let i=0;i<b.length;i++)b[i]=random()*256;return a};
let id=1;for(const n of ['setTimeout','setInterval','requestAnimationFrame','requestIdleCallback'])window[n]=()=>{__tell('clock',n);return id++};
addEventListener('securitypolicyviolation',e=>__tell('blocked',e.blockedURI));
for(const n of ['clearTimeout','clearInterval','cancelAnimationFrame','cancelIdleCallback'])window[n]=()=>{};
const pictures=()=>Promise.all([...document.images].filter(i=>!i.complete).map(i=>i.decode().catch(()=>{})));
window.__ready=async()=>{document.body.offsetHeight;await Promise.all([...document.fonts].map(f=>f.load().catch(()=>{})));
await document.fonts.ready;await Promise.all([...document.images].map(i=>i.decode().catch(()=>{})));
for(const f of document.fonts)if(f.status==='error')__tell('missing','字体 '+f.family);
for(const i of document.images)if(!i.naturalWidth)__tell('missing','图片 '+(i.getAttribute('src')||'').slice(0,60));
return typeof frame==='function'};
window.__at=async t=>{now.t=t;s=Math.round(t*1e4)+1;const said=frame(t);if(said&&said.then)await said;
for(const a of document.getAnimations())seen.add(a);
for(const a of seen){if(a.playState==='idle'){seen.delete(a);continue}try{a.pause();a.currentTime=t*1000}catch(e){}}
for(const v of document.querySelectorAll('svg')){v.pauseAnimations();v.setCurrentTime(t)}
await pictures()};
window.__out=()=>{const W=innerWidth,H=innerHeight,out=[];for(const e of document.body.querySelectorAll('*')){
if(!['STYLE','SCRIPT'].includes(e.tagName)&&[...e.childNodes].some(n=>n.nodeType===3&&n.data.trim())){const r=e.getBoundingClientRect(),c=getComputedStyle(e);
if(r.width<1||r.height<1||c.visibility==='hidden'||+c.opacity<.05)continue;
if(r.right<0||r.bottom<0||r.left>W||r.top>H)continue;
if(r.left<-4||r.top<-4||r.right>W+4||r.bottom>H+4)out.push(e.textContent.trim().slice(0,20))}}return JSON.stringify(out.slice(0,4))}})()"""


class PageFailed(RuntimeError):
    """The page cannot become a film. The text says why, for the person who asked."""


class Cancelled(RuntimeError):
    pass


@dataclass
class Limits:
    frame_s: float = 10.0          # one picture
    total_s: float = 600.0         # the whole film
    memory_mb: int = 3000          # the browser with all its pages


@dataclass
class Facts:
    errors: list[str] = field(default_factory=list)
    blocked: list[str] = field(default_factory=list)   # addresses it wanted from the network
    timers: list[str] = field(default_factory=list)    # clocks it tried to use
    missing: list[str] = field(default_factory=list)   # fonts and pictures that did not come: others stand in their place
    outside: list[str] = field(default_factory=list)   # words that reach over the edge, where ``look_out`` asked
    browser: str = ''


def waited_for(timers) -> list[str]:
    """The clocks a page may be waiting for. Libraries ask for an idle moment without needing it."""
    return [name for name in timers if name != 'requestIdleCallback']


def safe_json(value, indent=None) -> str:
    """JSON that cannot end the script tag it stands in."""
    return (json.dumps(value, ensure_ascii=False, allow_nan=False, indent=indent).replace('<', '\\u003c')
            .replace('\u2028', '\\u2028').replace('\u2029', '\\u2029'))


def values_in(source: str) -> dict:
    """The values the page itself was written with."""
    found = PARAMS.search(source)
    if not found:
        return {}
    try:
        values = json.loads(found[2])
    except ValueError as error:
        raise PageFailed(tr('id="params" 里不是有效的 JSON：{reason}', reason=str(error))) from error
    if not isinstance(values, dict):
        raise PageFailed(tr('id="params" 里要是一个 JSON 对象：名字和值'))
    return values


def with_values(source: str, params: dict, indent=None) -> str:
    """The page as somebody would have written it with these values."""
    values = values_in(source)
    if not params:
        return source
    found = PARAMS.search(source)
    if not found:
        raise PageFailed(tr('这一页没有 <script type="application/json" id="params">，改不了它的字'))
    return source[:found.start(2)] + safe_json({**values, **params}, indent) + source[found.end(2):]


def page_of(source: str, params: dict, width: int, height: int) -> str:
    """The whole page: ``source`` with ``params`` over its own values."""
    source = with_values(source, params)
    return (f'<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="{CSP}">'
            f'<style>html,body{{margin:0;width:{width}px;height:{height}px;overflow:hidden;background:transparent}}'
            f'*,*::before,*::after{{transition:none!important}}</style><script>{PRELUDE};{CLOCK}</script></head>'
            f'<body>{source}</body></html>')


class FramePage(Page):
    """A page of a fixed size that answers ``at(t)`` with one PNG. ``heard`` gets ``ready`` or ``failed`` once."""

    def __init__(self, browser, html, width, height, heard, limits):
        super().__init__(browser, html, width, 1, heard)
        self.height, self.limits, self.timers, self.missing = int(height), limits, [], []

    def _fill(self, result):
        self.call('Page.setDocumentContent', dict(frameId=result['frameTree']['frame']['id'], html=self.html),
                  done=lambda _r: self._ask('__ready()', self._looked))

    def _ask(self, expression, done):
        self.call('Runtime.evaluate', dict(expression=expression, awaitPromise=True, returnByValue=True),
                  done=lambda r: self._answer(r, done), lost=lambda _e: self._end(tr('网页中途把自己换掉了')))

    def _answer(self, result, done):
        """An error inside ``frame`` comes back here, not as an event."""
        if result.get('exceptionDetails'):
            detail = result['exceptionDetails']
            words = (detail.get('exception') or {}).get('description') or detail.get('text', '')
            return self._end(tr('网页报错：{reason}', reason=' '.join(words.split())[:240]))
        done(result.get('result', {}).get('value'))

    def _looked(self, value):
        if self.errors:
            return self._end(tr('网页报错：{reason}', reason=self.errors[0]))
        if not value:
            return self._end(tr('网页里没有 frame(t)。每一帧都由 frame(t) 画，t 是片段里的秒数'))
        self.shown = True
        self.heard('ready', None)

    def at(self, t: float, done):
        """``done(png)``, on the reader thread."""
        self._ask(f'__at({t:.6f})', lambda _v: self.call(
            'Page.captureScreenshot', dict(format='png', optimizeForSpeed=True), done=lambda r: done(base64.b64decode(r['data']))))

    def _bound(self, payload):
        """The page's clock tells what the page wanted. Anything can call this, so it is only ever shown."""
        try:
            what, value = json.loads(payload)
        except (TypeError, ValueError):
            return
        kept = {'clock': self.timers, 'blocked': self.blocked, 'missing': self.missing}.get(what)
        if kept is not None and isinstance(value, str) and value[:80] not in kept and len(kept) < 8:
            kept.append(value[:80])

    def _grow(self, height, tell=True):
        """The stage keeps its size."""

    def _check(self, now):
        late = min(self._asked.values(), default=now)
        if now - late > self.limits.frame_s:
            clocks = waited_for(self.timers)
            self._end(tr('网页卡住了：它在等 {clock}，这里的时钟不会自己走', clock=clocks[0]) if clocks else
                      tr('网页卡住了：里面有一段程序停不下来，或者一帧画得太久'))


class _Film:
    """Pages share the pictures out in stretches; ``pictures()`` gives them back in order."""

    def __init__(self, browser, html, width, height, times, limits, pages):
        self.browser, self.html, self.size, self.times, self.limits = browser, html, (width, height), times, limits
        self.more = threading.Condition()
        self.got: dict[int, bytes] = {}
        self.held = 0                      # bytes in ``got``
        self.next = 0                      # the picture the caller waits for
        self.wrong = ''
        size = max(1, min(STRETCH, -(-len(times) // max(1, pages))))
        self.stretches = [range(at, min(at + size, len(times))) for at in range(0, len(times), size)]
        self.pages = []
        self.parked = []                   # pages that wait for the caller to catch up
        for _ in range(min(pages, len(self.stretches))):
            self.pages.append(self._page())

    def _page(self):
        page = FramePage(self.browser, self.html, *self.size, None, self.limits)
        page.heard = lambda kind, value: self._heard(page, kind, value)
        return self.browser.show(page)

    def _heard(self, page, kind, value):
        if kind == 'ready':
            self._go(page)
        elif kind == 'failed':
            with self.more:
                self.wrong = self.wrong or value
                self.more.notify_all()

    def _go(self, page, left=()):
        """The next picture of this page's stretch, or the next stretch."""
        with self.more:
            if self.wrong or page.closed:
                return
            if not left:
                if not self.stretches:
                    return
                left = self.stretches.pop(0)
            if self.held > WAITING_BYTES and self.next not in left:
                self.parked.append((page, left))
                return
        page.at(self.times[left[0]], lambda png: self._take(page, left, png))

    def _take(self, page, left, png):
        with self.more:
            self.got[left[0]] = png
            self.held += len(png)
            self.more.notify_all()
        self._go(page, left[1:])

    def pictures(self, cancelled=None):
        end = time.monotonic() + self.limits.total_s
        for number in range(len(self.times)):
            with self.more:
                self.next = number
                parked, self.parked = self.parked, []
            for page, left in parked:
                self._go(page, left)
            with self.more:
                while number not in self.got:
                    if self.wrong:
                        raise PageFailed(self.wrong)
                    if cancelled is not None and cancelled():
                        raise Cancelled
                    if time.monotonic() > end:
                        raise PageFailed(tr('画了 {minutes} 分钟还没画完，先停了', minutes=f'{self.limits.total_s / 60:.0f}'))
                    self.more.wait(0.2)
                png = self.got.pop(number)
                self.held -= len(png)
            yield png

    def close(self):
        for page in self.pages:
            page.close()


def decode(png: bytes):
    """Straight B, G, R, A."""
    import cv2
    import numpy as np
    return cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_UNCHANGED)


class Studio:
    """One browser for one job: open, draw as often as needed, close. ``resources`` as in ``PageBrowser``."""

    def __init__(self, resources=None, limits: Limits | None = None):
        self.limits = limits or Limits()
        self.browser = PageBrowser(resources=resources, memory_mb=self.limits.memory_mb)
        self.facts = Facts()

    def __enter__(self):
        self.browser.start()
        answered = threading.Event()

        def told(result):
            self.facts.browser = str(result.get('product', '')).rpartition('/')[2]
            answered.set()
        self.browser.send('Browser.getVersion', done=told, lost=lambda _e: answered.set())
        if not answered.wait(20):
            self.browser.close()
            raise BrowserMissing(tr('画图用的浏览器没有反应'))
        return self

    def __exit__(self, *_):
        self.browser.close()

    def pictures(self, source, params, *, width, height, times, cancelled=None, pages=1, look_out=False):
        """The PNG of every second in ``times``, in that order. ``look_out`` asks the last page for words outside."""
        film = _Film(self.browser, page_of(source, params, width, height), width, height, list(times), self.limits, pages)
        try:
            yield from film.pictures(cancelled)
            if look_out:
                self._look_out(film.pages[-1])
        finally:
            for page in film.pages:
                self._note(page)
            film.close()

    def _look_out(self, page):
        heard = threading.Event()

        def told(value):
            self.facts.outside = json.loads(value or '[]')
            heard.set()
        page._ask('__out()', told)
        heard.wait(5)

    def _note(self, page):
        for have, new in ((self.facts.errors, page.errors), (self.facts.blocked, page.blocked), (self.facts.timers, page.timers),
                          (self.facts.missing, page.missing)):
            have.extend(item for item in new if item not in have)
