"""The hidden browser that draws 兔白's HTML (2026-12-21): real process, real pages, nothing gets out.

Needs the shipped ``chrome-headless-shell``. A source tree without the renderer's packages names one with
``TWOBYTEASR_DRAWING_BROWSER``; without any the file is skipped.
"""
from __future__ import annotations

import socket
import threading
import time

import pytest

from twobyteasr.rendering import page_browser


class Ear:
    """Everything a page says, in order."""

    def __init__(self):
        self.said, self.more = [], threading.Condition()

    def __call__(self, kind, value):
        with self.more:
            self.said.append((kind, value))
            self.more.notify_all()

    def all(self, kind):
        with self.more:
            return [value for name, value in self.said if name == kind]

    def wait(self, kind, seconds=12.0, count=1):
        end = time.monotonic() + seconds
        with self.more:
            while sum(name == kind for name, _ in self.said) < count:
                if not self.more.wait(max(0.0, end - time.monotonic())) and time.monotonic() >= end:
                    raise AssertionError(f'no {kind!r} within {seconds} s; heard {[name for name, _ in self.said]}')
            return [value for name, value in self.said if name == kind][count - 1]


def html(body, script=''):
    return (f'<!DOCTYPE html><html><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" '
            f'content="{page_browser.CSP}"><style>*{{margin:0}}</style><script>{page_browser.PRELUDE}</script></head>'
            f'<body>{body}<script>{script}</script></body></html>')


@pytest.fixture(scope='module')
def browser():
    try:
        one = page_browser.PageBrowser(page_browser.find_browser()).start()
    except page_browser.BrowserMissing as missing:
        pytest.skip(str(missing))
    yield one
    one.close()
    assert not one.profile.exists() and one.process.poll() is not None


def value(page, expression):
    got = threading.Event()
    box = []
    page.run(expression, lambda v: (box.append(v), got.set()))
    assert got.wait(6), expression
    return box[0]


def test_a_page_gives_its_picture_and_its_height(browser):
    ear = Ear()
    page = browser.open(html('<div style="height:210px;background:#8e2539"></div>'), 560, 1.0, ear)
    ready = ear.wait('ready')
    picture = ear.wait('picture')
    assert ready['height'] == 210 and not ready['errors'] and not ready['over'] and ready['seen'] == 1
    assert picture.startswith(b'\x89PNG') and int.from_bytes(picture[16:20], 'big') == 560
    assert [name for name, _ in ear.said[:3]] == ['height', 'picture', 'ready']
    page.close()


def test_a_click_reaches_the_page_and_a_taller_page_says_so(browser):
    ear = Ear()
    page = browser.open(html('<button style="width:100px;height:40px;cursor:pointer" onclick="this.style.height=\'300px\'">a</button>'),
                        560, 1.0, ear)
    ear.wait('ready')
    before = len(ear.all('picture'))
    page.mouse('move', 50, 20)
    assert ear.wait('cursor') == 'pointer'
    page.mouse('press', 50, 20, 'left', 1)
    page.mouse('release', 50, 20, 'left', 1)
    ear.wait('picture', count=before + 1)
    assert ear.wait('height', count=2) >= 300
    page.close()


def test_a_page_only_asks_after_it_was_touched(browser):
    ear = Ear()
    page = browser.open(html('<div style="height:80px" onmousedown="__tell(\'jump\',12.5);__tell(\'ask\',\'  再 短一点 \');__tell(\'jump\',-4);'
                             '__tell(\'jump\',\'1\');__tell(\'run\',1)"></div>', '__tell("jump",3);__tell("ask","偷偷问")'), 560, 1.0, ear)
    ear.wait('ready')
    assert not ear.all('jump') and not ear.all('ask')
    page.mouse('press', 20, 20, 'left', 1)
    assert ear.wait('ask') == '再 短一点' and ear.all('jump') == [12.5] and not ear.all('run')
    page.close()


def test_nothing_leaves_the_page(browser):
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(('127.0.0.1', 0))
    listener.listen(4)
    listener.settimeout(1.0)
    udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    udp.bind(('127.0.0.1', 0))
    udp.settimeout(1.0)
    tcp_at, udp_at = listener.getsockname()[1], udp.getsockname()[1]
    ear = Ear()
    page = browser.open(html('<iframe id="f"></iframe><div style="height:50px">x</div>', f"""
        window.tries=[];const u='http://127.0.0.1:{tcp_at}/leak';
        fetch(u).then(()=>tries.push('fetch'),()=>tries.push('no fetch'));
        new Image().src=u;navigator.sendBeacon(u,'x');
        try{{new WebSocket('ws://127.0.0.1:{tcp_at}/');tries.push('socket')}}catch(e){{tries.push('no socket')}}
        try{{const w=document.getElementById('f').contentWindow;const p=new w.RTCPeerConnection({{iceServers:[{{urls:'stun:127.0.0.1:{udp_at}'}}]}});
             p.createDataChannel('a');p.createOffer().then(o=>p.setLocalDescription(o));tries.push('rtc')}}catch(e){{tries.push('no rtc')}}
        try{{const w=document.getElementById('f').contentWindow;w.open('http://127.0.0.1:{tcp_at}/window')}}catch(e){{}}
        const l=document.createElement('link');l.rel='prefetch';l.href=u;document.head.append(l);
        const d=document.createElement('link');d.rel='dns-prefetch';d.href='//example.invalid';document.head.append(d);
        const a=document.createElement('a');a.href=u;a.click();
        fetch('file:///C:/Windows/win.ini').then(r=>r.text()).then(t=>tries.push('file '+t.length),()=>tries.push('no file'));"""), 560, 1.0, ear)
    ear.wait('ready')
    time.sleep(1.2)
    tries = value(page, 'tries.join()')
    assert 'no fetch' in tries and 'no socket' in tries and 'no file' in tries
    with pytest.raises(TimeoutError):
        listener.accept()
    with pytest.raises(TimeoutError):
        udp.recvfrom(100)
    assert value(page, 'document.body.children.length') > 0      # the link did not take the page away
    listener.close()
    udp.close()
    page.close()


def test_only_the_given_addresses_load(browser):
    browser.resources['https://tubai.invalid/a.woff'] = ('font/woff', 'AAAA')
    ear = Ear()
    page = browser.open(html('<p style="font-family:A">x</p><p style="font-family:B">x</p>',
                             "for(const n of 'ab'){const f=new FontFace(n.toUpperCase(),`url(https://tubai.invalid/${n}.woff)`);document.fonts.add(f);f.load().catch(()=>0)}"),
                        560, 1.0, ear)
    ear.wait('ready')
    assert page.blocked == ['https://tubai.invalid/b.woff']
    page.close()


def test_a_broken_page_says_what_broke(browser):
    ear = Ear()
    page = browser.open(html('<div style="width:700px;height:30px">太宽的一行</div>', 'nothing.here()'), 560, 1.0, ear)
    ready = ear.wait('ready')
    assert ready['over'] == 140 and ready['cut'] == '太宽的一行' and 'nothing' in ready['errors'][0]
    page.close()


def test_a_page_that_never_ends_is_stopped(browser, monkeypatch):
    monkeypatch.setattr(page_browser, 'FIRST_PICTURE_SECONDS', 2.0)
    ear, other = Ear(), Ear()
    browser.open(html('<p>a</p>', 'while(true){}'), 560, 1.0, ear)
    page = browser.open(html('<div style="height:60px">b</div>'), 560, 1.0, other)
    assert other.wait('ready')['height'] == 60                    # the others go on
    assert '没有画出来' in ear.wait('failed', 8)
    page.close()


def test_a_page_that_gets_stuck_later_comes_back(browser, monkeypatch):
    monkeypatch.setattr(page_browser, 'STUCK_SECONDS', 1.5)
    ear = Ear()
    page = browser.open(html('<div id="a" style="height:60px" onmousedown="while(true){}">b</div>'), 560, 1.0, ear)
    ear.wait('ready')
    page.mouse('press', 20, 20, 'left', 1)
    time.sleep(0.2)
    assert value(page, '1+1') == 2                                # its script was ended, the page lives
    assert not ear.all('failed')
    page.close()


def test_a_paused_page_does_nothing(browser):
    ear = Ear()
    page = browser.open(html('<div id="a" style="height:60px">0</div>', 'let n=0;setInterval(()=>{a.textContent=++n},30)'), 560, 1.0, ear)
    beside = Ear()
    second = browser.open(html('<div id="a" style="height:60px">0</div>', 'let n=0;setInterval(()=>{a.textContent=++n},30)'), 560, 1.0, beside)
    beside.wait('picture', count=4)
    page.pause(True)
    time.sleep(0.4)
    seen = len(ear.all('picture'))
    at = value(page, 'n')
    time.sleep(0.8)
    assert len(ear.all('picture')) == seen and value(page, 'n') == at
    page.pause(False)
    ear.wait('picture', seconds=3, count=seen + 6)
    page.pause(True)                                              # and once more
    time.sleep(0.3)
    at = value(page, 'n')
    time.sleep(0.3)
    assert value(page, 'n') == at
    page.pause(False)
    ear.wait('picture', seconds=3, count=len(ear.all('picture')) + 6)
    beside.wait('picture', seconds=3, count=len(beside.all('picture')) + 6)       # the other one never stopped
    page.close()
    second.close()


def test_the_browser_dying_is_told(browser):
    one = page_browser.PageBrowser(page_browser.find_browser()).start()
    ear = Ear()
    one.open(html('<p>a</p>'), 560, 1.0, ear)
    ear.wait('ready')
    one.process.kill()
    assert '停' in ear.wait('failed', 6) and not one.alive()
    one.close()
    assert not one.profile.exists()
