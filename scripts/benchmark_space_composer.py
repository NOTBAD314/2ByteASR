"""How long a frame with 3D layers takes to compose, by output size.

Runs the composer the preview, the playback thread and the export share (``playback.space_composer``)
on made-up pictures, without a window: a full-canvas base and ``--layers`` 3D layers that turn a
little every frame. ``moving`` gives every 3D layer a new picture each frame (video layers);
``still`` keeps the pictures (images, captions), so only the first frame uploads them.

    python -X utf8 scripts/benchmark_space_composer.py --layers 4 --frames 120

Prints one JSON object: the graphics adapter the engine opened, and for each output size the mean
and 95th-percentile milliseconds of a frame and the frames per second that mean allows. The numbers
are those of the adapter named in the output; they say nothing about another one.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')


def pictures(count, width, height, variants):
    """``variants`` different pictures for each of ``count`` layers (premultiplied, with see-through corners)."""
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QImage, QPainter
    made = []
    for index in range(count):
        row = []
        for variant in range(variants):
            image = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
            image.fill(Qt.GlobalColor.transparent)
            painter = QPainter(image)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor.fromHsv((index*67+variant*9) % 360, 200, 230, 235))
            painter.drawRoundedRect(QRectF(0, 0, width, height), width*.06, width*.06)
            painter.setBrush(QColor(255, 255, 255, 200))
            painter.drawEllipse(QRectF(width*(.1+.6*variant/max(1, variants)), height*.3, height*.3, height*.3))
            painter.end()
            row.append(image)
        made.append(row)
    return made


def run(layers, frames, width, height, scales, moving):
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QColor, QImage, QTransform
    from twobyteasr.playback import gpu_engine, space_composer
    from twobyteasr.timeline import layer3d, space_math

    engine = gpu_engine.shared()
    if engine is None:
        return dict(error=gpu_engine.status().get('error') or 'the engine is not available')
    base = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
    base.fill(QColor(24, 28, 36))
    cards = pictures(layers, width//2, height//2, 8 if moving else 1)
    rows = {}
    for scale in scales:
        out_w, out_h = max(2, round(width*scale)), max(2, round(height*scale))
        composer = space_composer.Composer(f'bench{scale}', wait=True)
        target = QImage(out_w, out_h, QImage.Format.Format_ARGB32_Premultiplied)
        fit = QTransform.fromScale(out_w/width, out_h/height)
        before = engine.texture_stats()
        took = []
        for number in range(frames+5):                         # the first five warm the pipeline up
            started = time.perf_counter()
            target.fill(0)
            frame = composer.frame(width, height, opaque=True)
            frame.add(dict(clip_id='base', transform={}, effects={}), base, QRectF(0, 0, width, height), fit, opacity=1.)
            for index in range(layers):
                picture = cards[index][number % len(cards[index])]
                place = dict(position_x=.2+.6*index/max(1, layers-1), position_y=.5, rotation=0.)
                place[layer3d.SPACE] = dict(z=.15*index, rx=8., ry=-40.+number*.5+index*20., q=space_math.NO_TURN)
                local = QRectF(-picture.width()/2, -picture.height()/2, picture.width(), picture.height())
                matrix = QTransform.fromTranslate(place['position_x']*width, place['position_y']*height)*fit
                frame.add(dict(clip_id=f'card{index}', transform=place, effects={}), picture, local, matrix, opacity=.95,
                          stamp=number if moving else 0)
            report = frame.finish(target)
            if number >= 5:
                took.append((time.perf_counter()-started)*1000)
        if not report.get('engine'):
            return dict(error=f"drawn flat: {report.get('reason')}")
        after = engine.texture_stats()
        took.sort()
        mean = sum(took)/len(took)
        rows[f'{out_w}x{out_h}'] = dict(scale=scale, mean_ms=round(mean, 2), p95_ms=round(took[int(len(took)*.95)-1], 2),
                                         fps=round(1000/mean, 1), uploads=after['uploads']-before['uploads'],
                                         reuses=after['reuses']-before['reuses'])
        composer.release()
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--layers', type=int, default=4)
    parser.add_argument('--frames', type=int, default=120)
    parser.add_argument('--size', default='1920x1080')
    parser.add_argument('--scales', default='1,0.5,0.25')
    args = parser.parse_args()
    from PySide6.QtGui import QGuiApplication
    app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
    from twobyteasr.playback import gpu_engine
    width, height = (int(value) for value in args.size.split('x'))
    scales = [float(value) for value in args.scales.split(',')]
    result = dict(canvas=[width, height], layers_3d=args.layers, frames=args.frames)
    for name, moving in (('moving', True), ('still', False)):
        result[name] = run(args.layers, args.frames, width, height, scales, moving)
    result['adapter'] = gpu_engine.status().get('adapter')
    print(json.dumps(result, ensure_ascii=False, indent=1, default=str))
    gpu_engine.shutdown()
    del app
    return 0 if 'error' not in result['moving'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
