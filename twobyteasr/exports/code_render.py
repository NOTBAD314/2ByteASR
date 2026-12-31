"""A page an AI or a person wrote, drawn into a transparent video file (2026-12-23).

``render`` draws every picture (``rendering.page_frames``), writes FFV1 with alpha and looks for what makes a clip
useless: nothing in it, nothing moving although it wanted a clock, another picture each time. Those stop it with one
sentence (``PageFailed``) and leave no file. What may be meant that way comes back as ``warnings``: a clip that is
there at once, or gone at once, and words that reach over the edge.

The file is named after everything that goes into the picture: the page, its values, size, rate, length, the fonts it
names and the browser. The same words are never drawn twice, and Ctrl+Z finds the old file. Nothing here runs when a
project opens: the caller has to ask (``studio.code_trust`` says whether it may).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import uuid
from fractions import Fraction
from pathlib import Path

from ..i18n import tr
from ..rendering.page_frames import Cancelled, Facts, Limits, PageFailed, Studio, decode, waited_for  # noqa: F401 - the callers' names too

FORMAT = 2                         # 2: times rounded down
MAX_SOURCE = 2_000_000             # characters; pictures inside the page count
MAX_SECONDS = 60
MAX_FPS = 60
MAX_BYTES = 1500 * 1024 * 1024      # of one film. A clear card takes 1-20 MB; grain over the whole picture 4 MB a picture
MAX_SIZE = (1920, 1080)            # a larger film gets this one enlarged
PAGES = 3                          # 1080p, 12-23: one page 22 pictures a second, two 43, three 60, four 63-72
FONTS = {'.woff2': 'font/woff2', '.woff': 'font/woff', '.ttf': 'font/ttf', '.otf': 'font/otf'}
FONT_NAME = re.compile(r'https://tubai\.invalid/([\w.-]+)')
_ONE = threading.Lock()            # one film at a time on this computer: it already uses three pages
SEEN = 8                           # of 255: a difference below this is the browser's smoothing


def _assets() -> Path:
    from ..runtime_paths import detect_install_root
    return detect_install_root() / 'assets'


def font_names() -> list[str]:
    """The fonts a page may use, by the name after ``https://tubai.invalid/``."""
    return sorted(path.name for path in (_assets() / 'fonts').iterdir() if path.suffix in FONTS)


def fonts_of(source: str) -> dict[str, bytes]:
    """The fonts this page names. An unknown one is refused: it would silently be drawn in another."""
    found, folder = {}, _assets() / 'fonts'
    for name in dict.fromkeys(FONT_NAME.findall(source)):
        path = folder / name
        if path.suffix not in FONTS or not path.is_file():
            raise PageFailed(tr('没有「{name}」这个字体。可以用的有：{names}', name=name, names='、'.join(font_names())))
        found[name] = path.read_bytes()
    return found


def sha_of(text: str) -> str:
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def digest_of(source_sha, params, width, height, fps, duration_ms, fonts, browser) -> str:
    """``fonts``: name -> bytes."""
    identity = dict(format=FORMAT, source=source_sha, params=params, width=int(width), height=int(height), fps=str(Fraction(fps)),
                    duration_ms=int(duration_ms), browser=browser,
                    fonts={name: hashlib.sha256(data).hexdigest() for name, data in fonts.items()})
    return hashlib.sha256(json.dumps(identity, sort_keys=True, ensure_ascii=False, allow_nan=False).encode('utf-8')).hexdigest()


def _studio(source, limits):
    if not source.strip():
        raise PageFailed(tr('源代码是空的'))
    if len(source) > MAX_SOURCE:
        raise PageFailed(tr('源代码有 {count} 个字符，最多 {most}', count=len(source), most=MAX_SOURCE))
    fonts = fonts_of(source)
    resources = {f'https://tubai.invalid/{name}': (FONTS[Path(name).suffix], data) for name, data in fonts.items()}
    return Studio(resources, limits), fonts


def _measures(width, height, fps, duration_ms) -> tuple[Fraction, int]:
    """The rate and how many pictures; refuses what cannot be drawn."""
    if not (16 <= width <= MAX_SIZE[0] and 16 <= height <= MAX_SIZE[0]) or width * height > MAX_SIZE[0] * MAX_SIZE[1]:
        raise PageFailed(tr('画面大小 {width}×{height} 不行，最大 1920×1080 或 1080×1920', width=width, height=height))
    rate = Fraction(fps).limit_denominator(1001)
    if not 1 <= rate <= MAX_FPS:
        raise PageFailed(tr('每秒 {rate} 张不行，要在 1 到 {most} 之间', rate=f'{float(rate):g}', most=MAX_FPS))
    if not 0 < duration_ms <= MAX_SECONDS * 1000:
        raise PageFailed(tr('长度要在 0 到 {most} 秒之间', most=MAX_SECONDS))
    return rate, max(1, round(duration_ms * rate / 1000))


def _seen(pixels):
    """What the eye gets: colour times alpha, and the alpha. A nearly clear pixel has any colour it likes."""
    import numpy as np
    shown = pixels.astype(np.uint16)
    shown[..., :3] = shown[..., :3] * shown[..., 3:] // 255
    return shown.astype(np.int16)


def _apart(one, other) -> float:
    """The share of pixels that look different."""
    import numpy as np
    return float((np.abs(_seen(one) - _seen(other)).max(axis=2) > 4 * SEEN).mean())


def stills(source, params, *, width, height, times, cancelled=None, limits=None) -> tuple[list[bytes], Facts]:
    """One PNG for each second, and what the page did."""
    studio, _fonts = _studio(source, limits)
    with studio:
        pictures = list(studio.pictures(source, params, width=width, height=height, times=times, cancelled=cancelled, look_out=True))
    _refuse(studio.facts)
    return pictures, studio.facts


def _refuse(facts):
    if facts.errors:
        raise PageFailed(tr('网页报错：{reason}', reason=facts.errors[0]))
    if facts.blocked:
        raise PageFailed(tr('网页想从外面拿东西，这里不能联网：{address}。图片要用 data: 写在网页里', address=facts.blocked[0]))


def render(source, params, *, width, height, fps, duration_ms, folder, cancelled=None, progress=None, limits=None) -> dict:
    """Draw the clip, or find it already drawn in ``folder``. Slow: on a worker thread. Waits for another drawing to end."""
    while not _ONE.acquire(timeout=.2):
        if cancelled is not None and cancelled():
            raise Cancelled
    try:
        return _render(source, params, width, height, fps, duration_ms, folder, cancelled, progress, limits)
    finally:
        _ONE.release()


def _render(source, params, width, height, fps, duration_ms, folder, cancelled, progress, limits) -> dict:
    from .lossless_video import FilmWriter
    rate, count = _measures(width, height, fps, duration_ms)
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    studio, fonts = _studio(source, limits)
    temporary = folder / (uuid.uuid4().hex + '.tmp')
    with studio:
        digest = digest_of(sha_of(source), params, width, height, rate, duration_ms, fonts, studio.facts.browser)
        path = folder / (digest + '.mkv')
        result = dict(path=str(path), digest=digest, width=width, height=height, fps=str(rate),
                      duration_ms=int(duration_ms), browser=studio.facts.browser, warnings=[])
        if path.is_file():
            return result
        times = [float(number / rate) for number in range(count)]
        look = sorted({0, count // 4, count // 2, count * 3 // 4, count - 1})
        kept, covered = {}, []
        writer = FilmWriter(temporary, width, height, rate, name='code-encode')
        try:
            for number, png in enumerate(studio.pictures(source, params, width=width, height=height, times=times,
                                                         cancelled=cancelled, pages=PAGES)):
                pixels = decode(png)
                if pixels.shape[2] == 3:                 # no clear pixel in it: the PNG has no alpha
                    import cv2
                    pixels = cv2.cvtColor(pixels, cv2.COLOR_BGR2BGRA)
                covered.append(float(pixels[::4, ::4, 3].mean()) / 255)
                if number in look:
                    kept[number] = pixels
                writer.write(pixels)
                if number % 10 == 9 and temporary.stat().st_size > MAX_BYTES:
                    raise PageFailed(tr('画出来的文件太大了，先停了。整幅都是颗粒或噪点的画面会这样，把它画小一块或画短一点'))
                if progress is not None:
                    progress(number + 1, count)
            _refuse(studio.facts)
            result['warnings'] = _judge(studio, source, params, width, height, times, look, kept, covered, cancelled)
            writer.finish()
            os.replace(temporary, path)
        finally:
            writer.stop()
            temporary.unlink(missing_ok=True)
    return result


def _judge(studio, source, params, width, height, times, look, kept, covered, cancelled) -> list[str]:
    """Draws a few pictures again, out of order and on a fresh page. Raises for a useless clip."""
    import cv2
    most = max(covered)
    if most == 0:
        raise PageFailed(tr('画出来是空的，一个点都没有'))
    middle = look[len(look) // 2]
    order = [*(number for number in reversed(look) if number != middle), middle]      # never the way it was drawn
    again = list(studio.pictures(source, params, width=width, height=height, times=[times[n] for n in order],
                                 cancelled=cancelled, look_out=True))
    for number, png in zip(order, again):
        pixels = decode(png)
        if pixels.shape[2] == 3:
            pixels = cv2.cvtColor(pixels, cv2.COLOR_BGR2BGRA)
        share = _apart(kept[number], pixels)
        if share > .002:
            raise PageFailed(tr('第 {second} 秒画两次不一样（{share} 的画面不同）。frame(t) 只能看 t，不能靠上一帧留下的东西',
                                second=f'{times[number]:.2f}', share=f'{share:.1%}'))
    still = all(_apart(kept[look[0]], kept[number]) == 0 for number in look[1:])
    clocks = waited_for(studio.facts.timers)
    if still and clocks:
        raise PageFailed(tr('画面一直不动，而网页在等 {clock}。这里的时钟不会自己走，动画要写在 frame(t) 里', clock=clocks[0]))
    warnings = []
    if clocks:
        warnings.append(f'网页用了 {"、".join(clocks)}，这里的时钟不会自己走：等它才出现或才变的字和画面不会来，要写进 frame(t)')
    if studio.facts.missing:
        warnings.append('没有载入：' + '、'.join(studio.facts.missing) + '。字体的地址写 https://tubai.invalid/文件名，图片用 images 传')
    if still and len(times) > 1:
        warnings.append('整段画面都不动')
    if len(times) > 2 and covered[0] > .25 * most:
        warnings.append('第一帧就已经在画面上，会突然跳出来；要淡入或滑进来，就让 frame(0) 是空的')
    if len(times) > 2 and covered[-1] > .25 * most:
        warnings.append('最后一帧还在画面上，会突然消失；要收尾，就让最后一帧是空的')
    if studio.facts.outside:
        warnings.append('中间那一刻有字超出画面：' + '、'.join(f'「{words}」' for words in studio.facts.outside))
    return warnings
