"""A page drawn into a video file, and what makes it refuse one (2026-12-23). Real browser, small stages."""
from __future__ import annotations

from fractions import Fraction

import numpy as np
import pytest

from twobyteasr.exports import code_render as cr
from twobyteasr.rendering import page_browser

SIZE = dict(width=160, height=90, fps=Fraction(30), duration_ms=1000)
# comes in from the left, stands, leaves; ``word`` and ``far`` can be changed
CARD = ('<script type="application/json" id="params">{"word":"36","far":60}</script>'
        '<div id="c" style="position:absolute;top:20px;width:50px;height:40px;background:rgba(255,0,0,.5);color:#fff"></div>'
        '<script>const P=JSON.parse(document.getElementById("params").textContent);c.textContent=P.word;'
        'function frame(t){const k=Math.min(1,t/.2,(29/30-t)/.2);c.style.left=-60+k*(P.far+60)+"px"}</script>')


@pytest.fixture(scope='module', autouse=True)
def browser():
    try:
        page_browser.find_browser()
    except page_browser.BrowserMissing as missing:
        pytest.skip(str(missing))


def pictures(path):
    import av
    with av.open(path) as film:
        stream = film.streams.video[0]
        return stream.codec_context.name, stream.average_rate, [frame.to_ndarray(format='bgra') for frame in film.decode(stream)]


def test_a_card_becomes_a_clear_film_with_every_picture(tmp_path):
    steps = []
    made = cr.render(CARD, {'word': '48'}, folder=tmp_path, progress=lambda done, all_: steps.append((done, all_)), **SIZE)
    codec, rate, film = pictures(made['path'])
    assert codec == 'ffv1' and rate == 30 and len(film) == 30 and steps[-1] == (30, 30)
    assert made['warnings'] == [] and made['digest'] in made['path'] and made['browser'][0].isdigit()
    b, g, r, a = (int(value) for value in film[15][55, 100])
    assert (b, g, a) == (0, 0, 128) and r >= 253                      # straight alpha: the red is not darkened
    assert film[0][..., 3].max() == 0 and film[15][5, 5, 3] == 0
    assert [path.name for path in tmp_path.iterdir()] == [made['digest'] + '.mkv']


def test_the_same_words_are_drawn_once(tmp_path, monkeypatch):
    first = cr.render(CARD, {}, folder=tmp_path, **SIZE)
    monkeypatch.setattr(cr.Studio, 'pictures', lambda *a, **k: pytest.fail('drawn again'))
    assert cr.render(CARD, {}, folder=tmp_path, **SIZE)['path'] == first['path']


def test_everything_that_changes_the_picture_changes_the_name():
    base = dict(source_sha='a', params={'w': 1}, width=160, height=90, fps=Fraction(30), duration_ms=1000, fonts={'f': b'1'}, browser='149')
    names = {cr.digest_of(**{**base, **other}) for other in (
        {}, dict(source_sha='b'), dict(params={'w': 2}), dict(width=162), dict(height=92), dict(fps=Fraction(30000, 1001)),
        dict(duration_ms=1001), dict(fonts={'f': b'2'}), dict(fonts={'g': b'1'}), dict(browser='150'))}
    assert len(names) == 10


@pytest.mark.parametrize('source, words', [
    ('', '空的'),
    ('<script>function frame(t){}</script>', '一个点都没有'),
    ('<i id="b" style="position:absolute;top:9px;width:9px;height:60px;background:#000"></i><script>let n=0;function frame(){b.style.left=(n+=3)+"px"}</script>', '画两次不一样'),
    ('<i id="b" style="position:absolute;width:9px;height:9px;background:#000"></i><script>let n=0;const go=()=>{b.style.left=n+++"px";requestAnimationFrame(go)};go();function frame(){}</script>', '不会自己走'),
    ('<img src="https://example.com/a.png" width="20" height="20"><b>x</b><script>function frame(){}</script>', '不能联网'),
    ('<style>@font-face{font-family:a;src:url(https://tubai.invalid/NoSuch.ttf)}</style><script>function frame(){}</script>', 'NoSuch.ttf'),
    ('<b>x</b><script>function frame(t){if(t>.5)oops()}</script>', 'ReferenceError'),
])
def test_a_useless_page_is_refused_and_leaves_no_file(tmp_path, source, words):
    with pytest.raises(cr.PageFailed, match=words):
        cr.render(source, {}, folder=tmp_path, **SIZE)
    assert not list(tmp_path.iterdir())


def test_what_may_be_meant_is_only_said(tmp_path):
    still = '<b style="position:absolute;left:130px;white-space:nowrap">这一句太长了</b><script>function frame(){}</script>'
    made = cr.render(still, {}, folder=tmp_path, **SIZE)
    assert [words[:3] for words in made['warnings']] == ['整段画', '第一帧', '最后一', '中间那']
    assert '这一句太长了' in made['warnings'][-1]


def test_words_that_wait_for_a_clock_are_said(tmp_path):
    """The card comes in and goes by ``frame``; its counter waits for a clock that never rings."""
    counting = CARD.replace('c.textContent=P.word;', 'let n=1;const go=()=>{c.textContent=n++;requestAnimationFrame(go)};go();')
    warnings = cr.render(counting, {}, folder=tmp_path, **SIZE)['warnings']
    assert len(warnings) == 1 and 'requestAnimationFrame' in warnings[0]


def test_an_animation_can_be_switched_off_again(tmp_path):
    source = ('<style>@keyframes a{from{opacity:0}to{opacity:1}}#c{position:absolute;width:50px;height:40px;background:red;opacity:0}#c.in{animation:a .2s both}</style>'
              '<i id="c"></i><script>function frame(t){c.className=t>=.3&&t<.7?"in":""}</script>')
    made = cr.render(source, {}, folder=tmp_path, **SIZE)
    shown = [picture[..., 3].max() > 0 for picture in pictures(made['path'])[2]]
    assert made['warnings'] == [] and shown == [9 <= number < 21 for number in range(30)]


def test_a_film_that_grows_too_large_is_given_up(tmp_path, monkeypatch):
    monkeypatch.setattr(cr, 'MAX_BYTES', 200_000)
    grain = ('<canvas id="c" width="160" height="90"></canvas><script>const x=c.getContext("2d"),p=x.createImageData(160,90);'
             'function frame(t){for(let i=0;i<p.data.length;i++)p.data[i]=i%4==3?255:Math.random()*256;x.putImageData(p,0,0)}</script>')
    with pytest.raises(cr.PageFailed, match='太大'):
        cr.render(grain, {}, folder=tmp_path, **SIZE)
    assert not list(tmp_path.iterdir())


def striped(path, rate, count, size):
    """A film whose right half says by its grey which picture it is."""
    from twobyteasr.exports.lossless_video import FilmWriter
    writer = FilmWriter(path, *size, rate)
    try:
        for number in range(count):
            picture = np.zeros((size[1], size[0], 4), np.uint8)
            picture[:, size[0] // 2:] = (*[8 + number * 4] * 3, 255)
            writer.write(picture)
        writer.finish()
    finally:
        writer.stop()


@pytest.mark.parametrize('rate', [Fraction(24), Fraction(30000, 1001), Fraction(30), Fraction(60)])
def test_every_picture_of_an_exported_card_comes_once(tmp_path, rate):
    import av
    from PySide6.QtWidgets import QApplication
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings, run_render_job
    from twobyteasr.playback.audio_engine import studio_ffmpeg_path
    from . import layer_parity as lp
    app = QApplication.instance() or QApplication([])
    assert app
    base, card, out = tmp_path / 'film.mp4', tmp_path / 'card.mkv', tmp_path / 'out.mp4'
    count = int(rate)
    with av.open(str(base), 'w') as film:
        stream = film.add_stream('libx264', rate=rate)
        stream.width, stream.height, stream.pix_fmt = *lp.SIZE, 'yuv420p'
        for _ in range(count):
            film.mux(stream.encode(av.VideoFrame.from_ndarray(lp.pattern(0), format='rgb24')))
        film.mux(stream.encode())
    striped(card, rate, count, lp.SIZE)
    graph = lp.graph_of(base, [lp.clip('v'), lp.clip('c', asset_id='c', timeline_in_ms=0, timeline_out_ms=1000, source_out_ms=1000)])
    graph['media_pool'].append(dict(asset_id='c', canonical_source=str(card), duration_ms=1000,
                                    video_metadata=dict(width=lp.SIZE[0], height=lp.SIZE[1], fps=float(rate), has_video=True)))
    graph['fps'] = float(rate)
    run_render_job(studio_ffmpeg_path(), RenderJob(str(base), '', str(out), RenderSettings(
        width=lp.SIZE[0], height=lp.SIZE[1], fps=float(rate), encoder='libx264', audio_codec='none'), duration_seconds=1, video_graph=graph))
    seen = [round((float(np.median(picture[60:-60, lp.SIZE[0] * 5 // 8:lp.SIZE[0] * 7 // 8, 1])) - 8) / 4) for picture in pictures(out)[2]]
    assert seen[:count - 1] == list(range(count - 1))


def test_giving_up_leaves_nothing(tmp_path):
    seen = []
    with pytest.raises(cr.Cancelled):
        cr.render(CARD, {}, folder=tmp_path, progress=lambda done, _all: seen.append(done), cancelled=lambda: len(seen) >= 3, **SIZE)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize('change, words', [
    (dict(width=3840, height=2160), '1920'), (dict(width=4), '画面大小'), (dict(fps=120), '每秒'), (dict(duration_ms=0), '长度'), (dict(duration_ms=61000), '长度')])
def test_what_cannot_be_drawn_is_refused_before_the_browser_starts(tmp_path, monkeypatch, change, words):
    monkeypatch.setattr(cr.Studio, '__enter__', lambda _s: pytest.fail('started'))
    with pytest.raises(cr.PageFailed, match=words):
        cr.render(CARD, {}, folder=tmp_path, **{**SIZE, **change})


def test_the_apps_own_fonts_can_be_used(tmp_path):
    source = ('<style>@font-face{font-family:a;src:url(https://tubai.invalid/Orbitron-Variable.ttf)}b{font:40px a}</style><b>36</b>'
              '<script>function frame(){document.body.style.color=document.fonts.check("40px a")?"#0f0":"#f00"}</script>')
    shots, facts = cr.stills(source, {}, width=160, height=90, times=[0, .5])
    assert len(shots) == 2 and not facts.errors and not facts.missing
    ink = cr.decode(shots[0])
    ink = ink[ink[..., 3] > 200]
    assert np.median(ink[:, 1]) > 200 and np.median(ink[:, 2]) < 50
    assert 'Orbitron-Variable.ttf' in cr.font_names()
