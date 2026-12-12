"""Check LaMa erasing with the real model on pictures whose clean version is known (2026-12-09).

Needs the downloaded model (``scripts/prepare_lama_model.py``) and a Python with ONNX Runtime,
NumPy, OpenCV and Pillow (the RapidOCR runtime, or a development environment). Windows: the
text boxes come from the real Windows OCR, as in the app.

For each case a clean picture gets burned-in text (plain, with outline and shadow, over flat
colour, a procedural texture, an illustration, busy game art, and one line wider than the
frame is tall). The words are found by OCR and all pictures erased in one ``lama_inpaint.erase_frames``
call (timed against one ``erase_frame``). The pass mark is that no strokes are left: in the result,
the local contrast along the old strokes' outlines is at most 1.5 x (or 1.2 x the clean picture's
own ratio) the contrast in the rest of the hole, since a pixel-by-pixel comparison with the clean
picture also counts what the words hid and nothing can bring back. Also recorded: that share
(``residual``), the mean error around the words, the same for OpenCV's TELEA inpainting as a
baseline, whether pixels away from the words changed, and whether OCR can still read the words.
Then an 8-second video goes through the app's path (scan with OCR, join into items,
``erase_video``) and frames before, during and after the words are checked. Pictures side by
side (with text | LaMa | TELEA | clean) and ``result.json`` go to ``--output``. The checks are a
guard; look at the pictures too.

    python -X utf8 scripts/verify_lama_real.py --model <lama_fp32.onnx> --output <dir> [--python <exe>]
"""
from __future__ import annotations

import argparse
from difflib import SequenceMatcher
from functools import partial
import json
from pathlib import Path
import subprocess
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'scripts'))
SIZE = (1280, 720)
FONT = r'C:\Windows\Fonts\msyh.ttc'


def texture(seed=3):
    import numpy as np
    from PIL import Image
    rng = np.random.default_rng(seed)
    y, x = np.mgrid[0:SIZE[1], 0:SIZE[0]].astype(np.float32)
    base = np.stack([60 + 80 * x / SIZE[0], 90 + 60 * np.sin(y / 37.), 140 - 70 * y / SIZE[1]], axis=-1)
    base += 18 * np.sin(x / 23. + y / 41.)[..., None]
    base += rng.normal(0, 6, base.shape)
    return Image.fromarray(np.clip(base, 0, 255).astype('uint8'))


def picture_from(path):
    from PIL import Image
    with Image.open(ROOT / path) as image:
        return image.convert('RGB').resize(SIZE, Image.Resampling.LANCZOS)


def burn(clean, text, at, size, fill, stroke=0, shadow=False):
    from PIL import ImageDraw, ImageFont
    image = clean.copy()
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype(FONT, size)
    if shadow:
        draw.text((at[0] + 5, at[1] + 5), text, font=font, fill=(20, 20, 20), stroke_width=stroke, stroke_fill=(20, 20, 20))
    draw.text(at, text, font=font, fill=fill, stroke_width=stroke, stroke_fill=(0, 0, 0))
    return image


def cases():
    from PIL import Image, ImageDraw
    flat = Image.new('RGB', SIZE, (60, 60, 64))
    ImageDraw.Draw(flat).rectangle((0, 0, SIZE[0], 200), fill=(30, 70, 140))
    tex = texture()
    valley = picture_from('assets/cover-templates/original-valley.png')
    game = picture_from('assets/theme-references/balatro-crt-mult.png')
    return [
        ('flat', flat, burn(flat, 'LEVEL ONE 第一关', (120, 70), 44, (255, 255, 255)), ['LEVEL ONE 第一关']),
        ('texture-outline-shadow', tex, burn(tex, '今日のハイライト TOP 10', (300, 160), 56, (255, 255, 255), 4, True),
         ['今日のハイライト TOP 10']),
        ('illustration', valley, burn(valley, '第三章 · 山谷之战', (420, 120), 60, (255, 220, 60), 5), ['第三章 · 山谷之战']),
        ('game-art', game, burn(game, 'BOSS 来了！', (760, 420), 64, (255, 255, 255), 5, True), ['BOSS 来了！']),
        ('wide-line', tex, burn(tex, 'A very long burned-in caption across the frame 横跨画面的长字幕', (40, 560), 46,
                                (255, 255, 255), 3), ['A very long burned-in caption across the frame 横跨画面的长字幕']),
    ]


def similar(a, b):
    a, b = ''.join(a.split()), ''.join(b.split())
    return SequenceMatcher(None, a, b).ratio() if a and b else 0.


def measure(result, burned, clean, squares, boxes=()):
    """``residual``: share of text pixels still far from the clean picture (also counts what the
    words hid and nothing can bring back); ``glyph``: in the result alone, the local contrast along
    the strokes' outlines over the local contrast in the rest of the hole. Leftover or ghost strokes
    put edges exactly there (well above 1); a fill, right or wrong about what was hidden, does not
    follow the letters (about 1). ``glyph_clean`` is the same for the clean picture."""
    import cv2
    import numpy as np
    r, w, c = (np.asarray(image, dtype=np.int16) for image in (result, burned, clean))
    text = np.abs(w - c).sum(axis=2) > 60                       # every pixel the words changed
    error = np.abs(r - c).sum(axis=2)
    glyph = glyph_clean = None
    if boxes:
        from twobyteasr.recognition import lama_inpaint as lama
        hole = np.zeros(text.shape, np.uint8)
        height, width = text.shape
        for x, y, bw, bh in boxes:
            margin = max(2, round(bh*height*lama.GROW))
            hole[max(0, round(y*height) - margin):round((y+bh)*height) + margin,
                 max(0, round(x*width) - margin):round((x+bw)*width) + margin] = 1
        gray = lambda a: cv2.GaussianBlur(a.astype(np.float32).mean(axis=2), (0, 0), .8)
        detail = lambda a: np.abs(gray(a) - cv2.GaussianBlur(gray(a), (0, 0), 3))
        mask = text.astype(np.uint8)
        outline = (cv2.dilate(mask, np.ones((3, 3), np.uint8)) > 0) & ~(cv2.erode(mask, np.ones((3, 3), np.uint8)) > 0)
        rest = (hole > 0) & ~(cv2.dilate(mask, np.ones((9, 9), np.uint8)) > 0)
        if rest.any():
            ratio = lambda a: round(float(detail(a)[outline & (hole > 0)].mean() / max(.5, detail(a)[rest].mean())), 2)
            glyph, glyph_clean = ratio(r), ratio(c)
    ys, xs = np.nonzero(text)
    pad = 12
    top, bottom, left, right = max(0, ys.min() - pad), ys.max() + pad, max(0, xs.min() - pad), xs.max() + pad
    around = (slice(top, bottom), slice(left, right))
    inside = np.zeros(text.shape, bool)
    for x0, y0, size, *_ in squares:
        inside[y0:y0 + size, x0:x0 + size] = True
    changed = np.abs(r - w).sum(axis=2) > 0
    return dict(residual=round(float((error > 60)[text].mean()), 4), glyph=glyph, glyph_clean=glyph_clean,
                mae_around=round(float(np.abs(r - c)[around].mean()), 2),
                changed_outside_regions=int((changed & ~inside).sum())), (left, top, right, bottom)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--python', default=sys.executable)
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    import cv2
    import numpy as np
    from PIL import Image
    from twobyteasr.recognition import lama_inpaint as lama
    from twobyteasr.recognition import onscreen_text as ot
    from twobyteasr.recognition import visual_ocr as ocr
    from lama_inpaint_worker import regions
    erase = partial(lama.erase_frames, python=args.python, model=args.model)
    backend = ocr.WinRTOcr()
    cancel = threading.Event()
    checks, rows = [], []

    def check(name, ok, **detail):
        checks.append(dict(name=name, passed=bool(ok), **detail))

    try:
        prepared = []
        for name, clean, burned, words in cases():
            source = out / f'{name}-text.png'
            burned.save(source)
            lines = [line for line in ocr.read_area(backend, source, cancel) if line.box is not None]
            boxes = [line.box for line in lines if max(similar(line.text, word) for word in words) > .3]
            row = dict(case=name, ocr=[line.text for line in lines], boxes=len(boxes))
            check(f'{name}: OCR finds the words', bool(boxes), **row)
            if boxes:
                prepared.append((name, clean, burned, words, source, boxes, row))
        # every picture in one call, as the video path does: the model loads once
        started = time.monotonic()
        erase([(source, boxes, out / f'{name}-lama.png') for name, _c, _b, _w, source, boxes, _r in prepared])
        batch_seconds = round(time.monotonic() - started, 2)
        started = time.monotonic()
        name, _c, _b, _w, source, boxes, _r = prepared[0]
        lama.erase_frame(source, boxes, out / 'single.png', python=args.python, model=args.model)
        single_seconds = round(time.monotonic() - started, 2)
        check(f'{len(prepared)} pictures in one call take less than {len(prepared)} single calls would',
              batch_seconds < single_seconds*len(prepared)*.6, batch_seconds=batch_seconds, single_seconds=single_seconds)
        for name, clean, burned, words, source, boxes, row in prepared:
            result_path = out / f'{name}-lama.png'
            result = Image.open(result_path).convert('RGB')
            squares = regions(boxes, *SIZE, lama.SIDE)
            row['squares'] = len(squares)
            row['lama'], crop = measure(result, burned, clean, squares, boxes)
            mask = np.zeros((SIZE[1], SIZE[0]), np.uint8)
            for x, y, w, h in boxes:
                grow = max(2, round(h * SIZE[1] * lama.GROW))
                cv2.rectangle(mask, (round(x * SIZE[0]) - grow, round(y * SIZE[1]) - grow),
                              (round((x + w) * SIZE[0]) + grow, round((y + h) * SIZE[1]) + grow), 255, -1)
            telea = Image.fromarray(cv2.cvtColor(cv2.inpaint(cv2.cvtColor(np.asarray(burned), cv2.COLOR_RGB2BGR), mask, 5,
                                                             cv2.INPAINT_TELEA), cv2.COLOR_BGR2RGB))
            row['telea'], _ = measure(telea, burned, clean, [(0, 0, max(SIZE))], boxes)
            after = [line.text for line in ocr.read_area(backend, result_path, cancel)]
            row['ocr_after'] = after
            reread = max([similar(text, word) for text in after for word in words] or [0.])
            left, top, right, bottom = crop
            strip = [image.crop((left, top, right, bottom)) for image in (burned, result, telea, clean)]
            sheet = Image.new('RGB', (sum(s.width for s in strip) + 30, strip[0].height), (255, 255, 255))
            x = 0
            for piece in strip:
                sheet.paste(piece, (x, 0))
                x += piece.width + 10
            sheet.save(out / f'{name}-compare.png')
            rows.append(row)
            check(f'{name}: no strokes left (contrast along the old strokes ≤ 1.5 x the rest of the hole)',
                  row['lama']['glyph'] <= max(1.5, 1.2*row['lama']['glyph_clean']), **row)
            check(f'{name}: OCR no longer reads the words', reread < .5, reread=round(reread, 2), after=after)
            check(f'{name}: nothing changes away from the words', row['lama']['changed_outside_regions'] == 0,
                  outside=row['lama']['changed_outside_regions'])

        # the app's video path: OCR scan → items → erase_video
        from twobyteasr.providers.nex_multimodal import media_tool
        ffmpeg = media_tool('ffmpeg')
        frames_dir = out / 'video-frames'
        frames_dir.mkdir(exist_ok=True)
        clean = texture(seed=8)
        burned = burn(clean, '限定イベント開催中 第2弾', (360, 140), 54, (255, 255, 255), 4, True)
        clean.save(frames_dir / 'clean.png')
        burned.save(frames_dir / 'text.png')
        video = out / 'video-source.mp4'
        graph = ("[0:v][1:v]overlay=0:0:enable='between(t,2,6)'[v]")
        subprocess.run([ffmpeg, '-hide_banner', '-loglevel', 'error', '-loop', '1', '-framerate', '25', '-t', '8', '-i',
                        str(frames_dir / 'clean.png'), '-loop', '1', '-framerate', '25', '-t', '8', '-i', str(frames_dir / 'text.png'),
                        '-f', 'lavfi', '-i', 'sine=frequency=440:duration=8', '-filter_complex', graph, '-map', '[v]',
                        '-map', '2:a', '-c:v', 'libx264', '-crf', '12', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest',
                        '-y', str(video)], check=True, timeout=120)
        index = ocr.scan_video(str(video), 0, 8000, cache=out / 'ocr-cache', step_ms=500, backend=backend,
                               cancel=cancel, require_boxes=True)
        from types import SimpleNamespace          # visual_context gives the app timeline frames like these
        items = ot.collect([SimpleNamespace(time_ms=frame.at_ms, last_ms=frame.last_ms, thumbnail=frame.thumbnail,
                                            lines=frame.lines) for frame in index.frames], 500)
        check('video: OCR scan gives one item from 2 s to 6 s',
              len(items) == 1 and abs(items[0].start_ms - 2000) <= 500 and abs(items[0].end_ms - 6000) <= 500,
              items=[(item.text, item.start_ms, item.end_ms) for item in items])
        started = time.monotonic()
        erased = lama.erase_video(video, items, out / 'video-erased.mp4', erase=erase)
        seconds = round(time.monotonic() - started, 2)

        def frame(path, at):
            target = frames_dir / f'{Path(path).stem}-{at}.png'
            subprocess.run([ffmpeg, '-hide_banner', '-loglevel', 'error', '-ss', str(at), '-i', str(path), '-frames:v', '1',
                            '-y', str(target)], check=True, timeout=60)
            return Image.open(target).convert('RGB')
        squares = regions([item.box for item in items], *SIZE, lama.SIDE)
        during = {at: measure(frame(erased, at), burned, clean, squares, [item.box for item in items])[0]
                  for at in (2.2, 4.0, 5.8)}
        frame(erased, 4.0).crop((300, 100, 1000, 240)).save(out / 'video-erased-4s.png')
        outside = {at: round(float(np.abs(np.asarray(frame(erased, at), np.int16) - np.asarray(frame(video, at), np.int16)).mean()), 2)
                   for at in (1.0, 7.0)}
        check('video: no strokes left while the words are on screen',
              all(row['glyph'] <= max(1.5, 1.2*row['glyph_clean']) for row in during.values()),
              during={str(k): v for k, v in during.items()}, seconds=seconds)
        check('video: frames without words are left as they were', all(value < 2.5 for value in outside.values()),
              mean_difference={str(k): v for k, v in outside.items()})
        probe = subprocess.run([ffmpeg, '-hide_banner', '-i', str(erased)], capture_output=True, timeout=60).stderr.decode('utf-8', 'replace')
        check('video: same length, audio kept', 'Audio:' in probe and 'Duration: 00:00:08' in probe,
              probe=[line.strip() for line in probe.splitlines() if 'Duration' in line or 'Stream' in line])
    except Exception as exc:  # noqa: BLE001
        import traceback
        check('no exception', False, error=repr(exc), trace=traceback.format_exc())
    finally:
        close = getattr(backend, 'close', None)
        if callable(close):
            close()
    passed = all(row['passed'] for row in checks)
    (out / 'result.json').write_text(json.dumps(dict(passed=passed, checks=checks, cases=rows), ensure_ascii=False, indent=2),
                                     'utf-8')
    print(json.dumps(dict(passed=passed, failed=[row['name'] for row in checks if not row['passed']]), ensure_ascii=False))
    return 0 if passed else 1


if __name__ == '__main__':
    raise SystemExit(main())
