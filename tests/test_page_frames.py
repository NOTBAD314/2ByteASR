"""A page as a film (2026-12-23): its clock stands still, every second looks the same however it is reached.

Real browser, small stages. Skipped where the browser is not installed, like ``test_page_browser``.
"""
from __future__ import annotations

import time

import numpy as np
import pytest

from twobyteasr.rendering import page_browser
from twobyteasr.rendering import page_frames as pf

W, H = 160, 90
BAR = ('<style>#b{position:absolute;top:20px;width:20px;height:20px;background:#f00}</style><div id="b"></div>'
       '<script>const B=document.getElementById("b");function frame(t){B.style.left=t*40+"px"}</script>')


@pytest.fixture(scope='module')
def studio():
    try:
        page_browser.find_browser()
        with pf.Studio(limits=pf.Limits(frame_s=3)) as one:
            yield one
    except page_browser.BrowserMissing as missing:
        pytest.skip(str(missing))
    assert not one.browser.profile.exists() and one.browser.process.poll() is not None


def draw(studio, source, times, params=None, **more):
    studio.facts = pf.Facts(browser=studio.facts.browser)
    return [pf.decode(png) for png in studio.pictures(source, params or {}, width=W, height=H, times=times, **more)]


def left(picture):
    """Where the painted part begins."""
    return int(np.nonzero(picture[..., 3].max(axis=0) > 128)[0][0])


def test_every_second_is_what_frame_draws_and_the_rest_is_clear(studio):
    pictures = draw(studio, BAR, [0, 1, 2.5])
    assert [left(picture) for picture in pictures] == [0, 40, 100]
    assert pictures[1].shape == (H, W, 4) and tuple(pictures[1][30, 45]) == (0, 0, 255, 255)
    assert pictures[1][30, 80, 3] == 0 and studio.facts.browser[0].isdigit()


def test_any_order_and_several_pages_give_the_same_pictures(studio):
    times = [number / 30 for number in range(40)]
    straight = draw(studio, BAR, times)
    for other in (draw(studio, BAR, times[::-1])[::-1], draw(studio, BAR, times, pages=3)):
        assert all(np.array_equal(one, two) for one, two in zip(straight, other)) and len(other) == 40


def test_clocks_chance_and_animations_follow_the_asked_second(studio):
    source = ('<style>@keyframes go{to{transform:translateX(100px)}}i{position:absolute;width:10px;height:10px;background:#00f}'
              '#c{animation:go 1s linear}</style><i id="c"></i><i id="d" style="top:40px"></i><i id="r" style="top:70px"></i>'
              '<script>function frame(t){d.style.left=(Date.now()-Date.UTC(2026,0,1))/20+performance.now()/20+"px";r.style.left=Math.random()*100+"px"}</script>')
    first = draw(studio, source, [.5, .9, .5])
    again = draw(studio, source, [.9, .2, .5])
    row = lambda picture, y: int(np.nonzero(picture[y, :, 3])[0][0])      # noqa: E731
    assert abs(row(first[0], 5) - 50) <= 1 and row(first[0], 45) == 50
    assert np.array_equal(first[0], first[2]) and np.array_equal(first[0], again[2]) and np.array_equal(first[1], again[0])
    assert row(first[0], 75) != row(first[1], 75)


def test_a_finished_animation_comes_back_when_an_earlier_second_is_asked(studio):
    source = ('<style>@keyframes go{from{left:0}to{left:100px}}i{position:absolute;width:10px;height:10px;background:#00f;left:140px;animation:go 1s linear}</style>'
              '<i></i><script>function frame(t){}</script>')
    assert [abs(left(picture) - want) <= 1 for picture, want in zip(draw(studio, source, [.5, 2, .5]), (50, 140, 50))] == [True] * 3


def test_frame_may_wait_for_its_pictures(studio):
    source = ('<canvas id="c" width="4" height="4" hidden></canvas><img id="i"><script>const x=c.getContext("2d");'
              'async function frame(t){x.fillStyle=t<1?"#f00":"#0f0";x.fillRect(0,0,4,4);i.src=c.toDataURL();i.width=i.height=40;await 0}</script>')
    red, green = draw(studio, source, [0, 1])
    assert tuple(red[10, 10]) == (0, 0, 255, 255) and tuple(green[10, 10]) == (0, 255, 0, 255)


def test_values_replace_the_pages_own_and_cannot_end_the_script(studio):
    source = ('<script type="application/json" id="params">{"w":10,"say":"a"}</script><i id="b" style="position:absolute;height:10px;background:#000"></i>'
              '<script>const P=JSON.parse(document.getElementById("params").textContent);function frame(){b.style.width=P.w+P.say.length+"px"}</script>')
    assert pf.values_in(source) == {'w': 10, 'say': 'a'}
    wide = lambda picture: int((picture[5, :, 3] > 0).sum())              # noqa: E731
    assert wide(draw(studio, source, [0])[0]) == 11
    assert wide(draw(studio, source, [0], {'say': '</script><script>frame=0//'})[0]) == 10 + 26


@pytest.mark.parametrize('source, words', [
    ('<p>x</p>', '没有 frame'),
    ('<script>function frame(){nothing.here=1}</script>', '报错：ReferenceError'),
    ('<script>let a=;function frame(){}</script>', '报错'),
    ('<script>function frame(t){for(;;);}</script>', '停不下来'),
    ('<script>const nap=()=>new Promise(r=>setTimeout(r,9));async function frame(t){await nap()}</script>', 'setTimeout'),
    ('<script type="application/json" id="params">{oops}</script><script>function frame(){}</script>', 'JSON'),
])
def test_a_page_that_cannot_be_a_film_says_why(studio, source, words):
    began = time.monotonic()
    with pytest.raises(pf.PageFailed, match=words):
        draw(studio, source, [0, .1])
    assert time.monotonic() - began < 8 and studio.browser.alive()


def test_values_without_a_place_for_them_are_refused(studio):
    with pytest.raises(pf.PageFailed, match='params'):
        draw(studio, BAR, [0], {'each': 40})


def test_what_the_page_tried_is_told(studio):
    draw(studio, '<img src="https://example.com/a.png"><p style="position:absolute;left:120px;margin:0;white-space:nowrap">很长很长的一句话</p>'
                 '<script>requestAnimationFrame(()=>{});function frame(){}</script>', [0], look_out=True)
    assert studio.facts.blocked == ['https://example.com/a.png'] and studio.facts.timers == ['requestAnimationFrame']
    assert studio.facts.outside == ['很长很长的一句话']


def test_a_font_or_picture_that_does_not_come_is_told(studio):
    draw(studio, '<style>@font-face{font-family:Big;src:url(Some.woff2)}</style><b style="font-family:Big">1</b><img src="her.png"><script>function frame(){}</script>', [0])
    assert studio.facts.missing == ['字体 Big', '图片 her.png'] and not studio.facts.errors


def test_it_can_be_given_up(studio):
    with pytest.raises(pf.Cancelled):
        draw(studio, BAR, [number / 60 for number in range(600)], cancelled=lambda: True)
    assert len(draw(studio, BAR, [0])) == 1


def test_pages_that_are_far_ahead_wait(studio, monkeypatch):
    monkeypatch.setattr(pf, 'WAITING_BYTES', 1)
    monkeypatch.setattr(pf, 'STRETCH', 5)
    pictures = draw(studio, BAR, [number / 10 for number in range(23)], pages=3)
    assert [left(picture) for picture in pictures] == [number * 4 for number in range(23)]
