"""Check every presentation timestamp and compare boundary pixels to actual Studio shape placement."""
from fractions import Fraction
import json
import os
from pathlib import Path
import sys

import av
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def samples(path, count, indices):
    with av.open(str(path)) as mux:
        stream = mux.streams.video[0]
        assert (stream.width, stream.height, stream.average_rate) == (1920, 1080, 60)
        assert mux.streams.audio
        stream.thread_type = "AUTO"
        stream.thread_count = 6
        timestamps = sorted(p.pts for p in mux.demux(stream) if p.pts is not None)
        assert len(timestamps) == count and all(t * stream.time_base * 60 == i for i, t in enumerate(timestamps))
        last = -1000
        for n in sorted(indices):
            if n-last > 100:
                mux.seek(timestamps[n], stream=stream)
                decoder = mux.decode(stream)
            frame = next(f for f in decoder if f.pts >= timestamps[n])
            last = n
            assert frame.pts == timestamps[n]
            yield n, frame.to_ndarray(format='rgb24')


def verify(out):
    os.environ['TWOBYTEASR_TEST_ROOT'] = str(out / 'qa')
    from twobyteasr.test_isolation import install
    install()
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtWidgets import QApplication
    from twobyteasr.projects.studio_project import load_project
    from twobyteasr.playback.content_layer import layer_picture
    from twobyteasr.timeline.video_keyframes import sampled_transform
    from twobyteasr.exports.video_export import paint_layer
    from dataclasses import asdict
    app = QApplication.instance() or QApplication([])
    data = json.loads((out / 'result.json').read_text(encoding='utf8'))
    rows = {row['name']: row for row in data['exports']}
    assert rows['plain']['settings'] == rows['shapes']['settings']
    for row in rows.values():
        assert row['receipt']['caption_route']['route'] == 'card'
        assert row['receipt']['actual_encoder'] == 'h264_nvenc'
    project = load_project(out / 'shapes.2byteproj')
    count = round(project.media.duration_ms * 60 / 1000)
    indices = {0, count-1}
    clips = [asdict(c) for t in project.video_tracks for c in t.clips if 'contentLayer' in c.effects]
    assert len(clips) == 3
    for clip in clips:
        lo, hi = (clip[k]*60//1000 for k in ('timeline_in_ms', 'timeline_out_ms'))
        indices.update([lo-1, lo, (3*lo+hi)//4, (lo+hi)//2, (lo+3*hi)//4, hi-1, hi])
    report = {'frames': count, 'pts_exact': True, 'samples': []}
    for (n, actual), (index, plain) in zip(samples(rows['shapes']['output'], count, indices),
                                           samples(rows['plain']['output'], count, indices)):
        assert n == index
        stamp = Fraction(n*1000, 60)
        clip = next((c for c in clips if c['timeline_in_ms'] <= stamp < c['timeline_out_ms']), None)
        baseline = QImage(plain.data, 1920, 1080, 5760, QImage.Format_RGB888).convertToFormat(QImage.Format_ARGB32)
        if clip:
            ms = float(stamp - clip['timeline_in_ms'])
            fx = clip['effects']
            pose = sampled_transform(clip['transform'], fx, ms)
            picture = layer_picture(baseline, fx, ms, purpose='export', frame_ms=1000/60)
            assert picture is not baseline
            with QPainter(baseline) as painter:
                painter.setRenderHint(QPainter.SmoothPixmapTransform)
                paint_layer(painter, 1920, 1080, picture, dict(clip, transform=pose))
        reference = baseline.convertToFormat(QImage.Format_RGB888)
        rgb = np.frombuffer(reference.constBits(), np.uint8).reshape(1080, 1920, 3)
        diff = np.abs(rgb.astype(np.int16) - actual)
        border = max(diff[:4].mean(), diff[-4:].mean(), diff[:, :4].mean(), diff[:, -4:].mean())
        row = dict(frame=n, clip=clip and clip['id'], mae=float(diff.mean()), border=float(border))
        if clip:
            changed = np.max(np.abs(rgb.astype(np.int16)-plain), axis=2) > 50
            observed = np.max(np.abs(actual.astype(np.int16)-plain), axis=2) > 50
            row['iou'] = float((changed & observed).sum() / max(1, (changed | observed).sum()))
            row['shape_error'] = float(diff[changed].mean())
        report['samples'].append(row)
    (out / 'pixels.json').write_text(json.dumps(report, indent=2), encoding='utf8')
    print(count, len(indices), max(r['mae'] for r in report['samples']), max(r['border'] for r in report['samples']),
          min(r.get('iou', 1) for r in report['samples']))
    assert len(report['samples']) == len(indices)
    assert all(r['mae'] < 3 and r['border'] < 5 and r.get('iou', 1) > .94 for r in report['samples'])


if __name__ == '__main__':
    root = ROOT / 'tmp' / 'long-shape-export'
    out = (root / sys.argv[1]).resolve(strict=True)
    assert out.parent == root
    verify(out)
