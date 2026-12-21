"""Verify both edges with held mouse and Windows window captures on five picture lanes."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OUT = ROOT / 'tmp' / 'trim-ui'
os.environ['LOCALAPPDATA'] = os.environ['2BYTEASR_USER_DATA_ROOT'] = str(OUT / 'local')
os.environ['QT_QPA_PLATFORM'] = 'windows'

from PySide6.QtCore import QPoint, QRectF, Qt
from PySide6.QtGui import QImage, QColor
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest

from twobyteasr.projects.studio_project import SubtitleProject, StudioMedia
from twobyteasr.timeline.studio_media_pool import add_media_asset, add_video_clip, create_video_track
from twobyteasr.timeline.object_masks import ObjectMask, Key, Shape
from twobyteasr.studio.studio_timeline import WaveformTimeline
from twobyteasr.design.timeline_theme import timeline_palette
from twobyteasr.playback.playback_plan import playback_plan


def fixture(folder):
    def picture(i):
        frame = QImage(320, 180, QImage.Format_ARGB32)
        frame.fill(QColor(['', '#519ccd', '#648170', 'transparent', '#ecaa38', '#8365db'][i]))
        path = folder / f'picture-{i}.png'
        assert frame.save(str(path))
        return str(path)
    p = SubtitleProject(media=StudioMedia(path=picture(1), duration_ms=54000))
    p.validate()
    for i in range(2, 6):
        asset = add_media_asset(p, picture(i), duration_ms=54000)
        lane = create_video_track(p, f'V{i}')
        clip = add_video_clip(p, lane.id, asset.asset_id, timeline_in_ms=5000, source_out_ms=45500,
                              audio_enabled=False)
        if i == 3:
            asset.display_name = '形状图层'
            clip.effects = {'contentLayer': {'kind': 'shape'}}
            narrow = add_video_clip(p, lane.id, asset.asset_id, timeline_in_ms=51000,
                                    source_out_ms=650, audio_enabled=False)
            narrow.effects = clip.effects.copy()
        if i == 4:
            mask = ObjectMask('cut', (Key(0, Shape.box('ellipse', (.1, .1, .9, .9))),), use='cutout')
            clip.effects = {'object_masks': [mask.to_dict()]}
    for asset in p.media_pool:
        asset.offline = False
    return p


def check(t, folder):
    t.resize(1250, 760)
    t.set_project(fixture(folder))
    t.set_visible_window(0, 54000)
    t.set_snap_enabled(False)
    t.show()
    t.raise_()
    assert QTest.qWaitForWindowExposed(t)
    for _ in range(50):
        QTest.qWait(100)
        if t._thumbnails._cutout_images and not t._thumbnails._cutout_jobs:
            break
    assert any(not image.isNull() for image in t._thumbnails._cutout_images.values()), 'cutout never ready'

    def capture():
        t.repaint()
        QApplication.processEvents()
        return t.screen().grabWindow(int(t.winId())).toImage()

    def point(lane, ms):
        return QPoint(round(t._time_to_x(ms)), round(t._video_track_rect(lane).center().y()))

    def region(lane):
        rect = t._video_track_rect(lane).toAlignedRect()
        rect.setLeft(t.TRACK_HEADER_WIDTH + 12)
        return rect.adjusted(0, 2, -12, -2)

    print('viewport', t.size(), t._video_track_rects(), flush=True)
    for theme in ('warm', 'plum'):
        t._timeline_palette_cache = timeline_palette(theme)
        t.update()
        for state, ms in [('plain', 100), ('hover', 18000), ('selected', 18000), ('narrow', 51300)]:
            pt = point('V3', ms)
            QTest.mouseMove(t, pt, 5)
            if state in ('selected', 'narrow'):
                QTest.mouseClick(t, Qt.LeftButton, Qt.NoModifier, pt)
            frame = capture()
            assert frame.save(str(folder / f'{theme}-{state}.png'))
            scale = frame.devicePixelRatio()
            y = round(point('V3', 0).y() * scale)
            def color(at):
                return frame.pixelColor(round(t._time_to_x(at)*scale), y)
            for at in (18000, 51300):
                assert abs(color(at).lightness() - color(3200).lightness()) > 45
        QTest.mouseClick(t, Qt.LeftButton, Qt.NoModifier, point('V5', 18000))

    for edge, start, values in [('right', 50500, (28400, 45000, 34000, 49000)),
                                ('left', 5000, (17500, 6500, 25000, 9400))]:
        pt = point('V5', start)
        QTest.mousePress(t, Qt.LeftButton, Qt.NoModifier, pt)
        assert t._clip_drag and t._clip_drag['mode'] == 'trim_' + edge
        base = capture()
        base.save(str(folder / f'{edge}-base.png'))
        scale = base.devicePixelRatio()
        rows = [region(lane) for lane in ('V1', 'V2', 'V3', 'V4')]
        rows = [QRectF(r.x()*scale, r.y()*scale, r.width()*scale, r.height()*scale).toAlignedRect()
                for r in rows]
        previous = [base.copy(r) for r in rows]
        assert all(not im.isNull() for im in previous)
        serial = t._thumbnails._cutout_serial
        failures = [0] * len(rows)
        mismatch = 0
        for i, ms in enumerate(values * 8):
            pt = point('V5', ms)
            QTest.mouseMove(t, pt, 5)
            frame = capture()
            drag = t._clip_drag
            assert drag['snapshot'] and drag['track_id'] == 'V5' and not drag['invalid']
            if i in (0, 3, 31):
                frame.save(str(folder / f'{edge}-{i}.png'))
            for j, row in enumerate(rows):
                failures[j] += frame.copy(row) != previous[j]
            rect = next(r for k, key, r in t._selection_items(t.clip_selection())
                        if k == 'video' and key == drag['clip_id'])
            from twobyteasr.studio.media_clip_folder import selection_color
            for x, direction in ((rect.left(), 1), (rect.right(), -1)):
                # The active edge has a gold trim grip above the outline.
                active = (edge == 'left') == (direction == 1)
                expected = QColor('#FFD04D').rgb() if active else selection_color(t._timeline_palette()).rgb()
                assert any(frame.pixel(round(x*scale) + direction*dx, round(rect.center().y()*scale)) == expected
                           for dx in range(4)), (edge, i, x)
            mismatch += abs(rect.left()-t._time_to_x(drag['preview_in'])) > 1 or abs(
                rect.right()-t._time_to_x(drag['preview_out'])) > 1
        print(edge, 'changed frames', failures, 'outline', mismatch, 'cutout refreshes',
              t._thumbnails._cutout_serial-serial, 'indexes', len(playback_plan(t.project)._media_lane_indexes),
              flush=True)
        QTest.mouseRelease(t, Qt.LeftButton, Qt.NoModifier, pt)
        assert not any(failures) and not mismatch and t._thumbnails._cutout_serial == serial


if __name__ == '__main__':
    app = QApplication([])
    assert app.platformName() == 'windows'
    out = OUT / ('before' if '--before' in sys.argv else 'after')
    out.mkdir(parents=True, exist_ok=True)
    widget = WaveformTimeline()
    try:
        check(widget, out)
    finally:
        widget._thumbnails.close()
        widget.close()
