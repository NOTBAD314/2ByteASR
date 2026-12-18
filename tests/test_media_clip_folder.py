"""Media clips (draft D 「压痕线＋无框名字」, 2026-12-17) and no-blank waveform tiles."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication

from twobyteasr.design.timeline_theme import timeline_palette
from twobyteasr.studio.media_clip_folder import (
    INK_LINE, clip_outline, clip_shape, media_colors, paint_cut_crease, thumbnail_cells,
)


def test_cells_keep_16_by_9_fill_the_card_and_pin_first_and_last_frames():
    shape = clip_shape(100, 900, 0, 70, 0, 1200)
    cells = thumbnail_cells(shape, 10_000, 30_000, 0, 1200, 1000)
    assert len(cells) >= 3
    for rect, ms in cells:
        assert rect.width() / rect.height() <= 16 / 9 + 1e-6   # cropped, never stretched
        assert rect.top() == 0 and abs(rect.height() - (70 - INK_LINE)) < 1e-6
        assert 10_000 <= ms < 30_000 and ms % 1000 == 0
    assert abs(cells[-1][0].width() / cells[-1][0].height() - 16 / 9) < 1e-6
    gaps = [b[0].left() - a[0].right() for a, b in zip(cells, cells[1:])]
    assert all(-1 - 1e-6 <= gap <= 1e-6 for gap in gaps)       # side by side: a line between them would read as a cut
    assert abs(cells[0][0].left() - 100) < 1e-6
    assert abs(cells[-1][0].right() - 900) < 1e-6
    assert cells[0][1] == 10_000 and cells[-1][1] == 29_000
    assert [ms for _rect, ms in cells] == sorted(ms for _rect, ms in cells)


def test_short_clip_has_no_light_bars_between_frames():
    shape = clip_shape(100, 280, 0, 50, 0, 1200)          # 180 px, cells ~82 px wide
    cells = thumbnail_cells(shape, 0, 6_000, 0, 1200, 500)
    assert len(cells) == 3
    assert all(b[0].left() - a[0].right() <= 1e-6 for a, b in zip(cells, cells[1:]))
    assert abs(cells[-1][0].right() - 280) < 1e-6


def test_short_clip_shows_one_cropped_first_frame():
    shape = clip_shape(100, 160, 0, 70, 0, 1200)
    cells = thumbnail_cells(shape, 5_000, 6_000, 0, 1200, 500)
    assert len(cells) == 1 and cells[0][1] == 5_000


def test_cells_outside_the_view_are_not_requested():
    shape = clip_shape(-20_000, 20_000, 0, 70, 0, 800)
    cells = thumbnail_cells(shape, 0, 400_000, 0, 800, 10_000)
    assert cells and all(rect.right() >= 0 and rect.left() <= 800 for rect, _ms in cells)


def test_clips_that_meet_touch_with_square_ends_and_no_gap():
    # 2026-12-17 (user): a gap or a notch at a cut reads as if a piece were missing.
    left = clip_shape(100, 400, 0, 70, 0, 1000, flush_right=True)
    right = clip_shape(400, 700, 0, 70, 0, 1000, flush_left=True)
    assert left.body.right() == 400 and right.body.left() == 400
    assert left.path().contains(QPointF(399.5, 69.5)) and right.path().contains(QPointF(400.5, 0.5))
    assert not left.path().contains(QPointF(100.2, 69.8))          # an end nothing touches is a little round


def test_selection_outline_is_the_rounded_card_not_a_box():
    outline = clip_outline(100, 400, 10, 60, 0, 1000)
    assert not outline.contains(QPointF(101.2, 11.2)) and not outline.contains(QPointF(398.8, 68.8))
    box = outline.boundingRect()      # inside the card: a neighbour drawn later covers none of its two pixels
    assert (box.left(), box.top(), box.right(), box.bottom()) == (101, 11, 399, 69)
    assert outline.contains(QPointF(250, 40))


def test_a_cut_is_one_dark_and_one_light_hairline():
    QApplication.instance() or QApplication([])
    palette = timeline_palette("grape")

    def line(thin):
        image = QImage(60, 40, QImage.Format_ARGB32)
        image.fill(QColor("#808080"))
        painter = QPainter(image)
        paint_cut_crease(painter, palette, 30.2, 5, 30, thin=thin)
        painter.end()
        return [image.pixelColor(x, 20).lightness() for x in range(26, 35)], image.pixelColor(30, 2).lightness()
    row, above = line(False)
    plain = QColor("#808080").lightness()
    assert row[3] < plain < row[4] and above == plain
    assert [value for k, value in enumerate(row) if k not in (3, 4)] == [plain] * 7       # nothing else around it
    assert plain < line(True)[0][4] < row[4]                                              # fainter between narrow clips


def test_source_colours_are_stable_and_the_name_text_is_dark_on_light_themes():
    QApplication.instance() or QApplication([])
    palette = timeline_palette("warm")
    first = media_colors(palette, "D:/clips/a.mp4")
    assert first.tint == media_colors(palette, "D:/clips/a.mp4").tint
    # Light enough to read the waveform, tinted enough to pair with the video.
    assert 195 < first.tint.lightness() < 232
    assert first.text.lightness() < 80          # on an audio card; over a picture the name is always light
    offline = media_colors(palette, "D:/clips/a.mp4", offline=True)
    assert offline.ink != first.ink


def test_video_clip_paints_its_name_duration_and_thumbnail_cells():
    QApplication.instance() or QApplication([])
    from twobyteasr.studio.studio_video_track import paint_folder_media_clip

    calls, texts = [], []

    class Filmstrip:
        def paint(self, painter, rect, source, left, right, source_in, source_out, cells, radius, placeholder):
            calls.append((source, len(cells)))

    class Painter(QPainter):
        def drawText(self, *args):
            texts.append(str(args[-1]))
            return super().drawText(*args)

    image = QImage(900, 80, QImage.Format_ARGB32_Premultiplied)
    image.fill(0)
    painter = Painter(image)
    try:
        paint_folder_media_clip(
            painter, timeline_palette("warm"), left=240, right=860, top=4, height=70,
            header_width=228, content_right=900, source="clip.mp4", source_in=0, source_out=20_000,
            label="clip.mp4", duration_ms=20_000, selected=True, offline=False, thumbnails=Filmstrip())
    finally:
        painter.end()
    assert calls and calls[0][0] == "clip.mp4" and calls[0][1] >= 3
    assert "clip.mp4" in texts and "20.0s" in texts


def test_names_belong_to_the_lane_that_owns_them(tmp_path):
    """Linked sound leaves the name to its picture; once apart each sound carries its own."""
    from PySide6.QtGui import QUndoStack

    from twobyteasr.projects.studio_project import AudioClip, AudioTrack, StudioMedia, SubtitleProject, VideoTrack
    from twobyteasr.studio import media_clip_folder
    from twobyteasr.studio.studio_timeline import WaveformTimeline
    from twobyteasr.timeline.studio_media_pool import add_media_asset, add_video_clip
    app = QApplication.instance() or QApplication([])
    project = SubtitleProject(StudioMedia("", duration_ms=0))
    for name in ("film.mp4", "song.wav"):
        (tmp_path / name).write_bytes(b"0")
    film = add_media_asset(project, tmp_path / "film.mp4", duration_ms=20_000,
                           video_metadata={"has_video": True, "width": 320, "height": 180, "fps": 30},
                           audio_metadata={"has_audio": True, "streams": [{}]})
    song = add_media_asset(project, tmp_path / "song.wav", duration_ms=20_000, audio_metadata={"has_audio": True},
                           materialize_audio=False)
    project.video_tracks.append(VideoTrack("V1", "V1"))
    add_video_clip(project, "V1", film.asset_id, timeline_in_ms=5_000, source_in_ms=0, source_out_ms=10_000)
    project.audio_tracks.append(AudioTrack("AX", "音乐", [AudioClip("m", song.asset_id, 0, 8_000, 1_000, 9_000)]))
    drawn = []
    original = media_clip_folder.paint_clip_name

    def spy(painter, shape, colors, label, *rest, **options):
        drawn.append((label, options.get("shade", True)))
        return original(painter, shape, colors, label, *rest, **options)
    timeline = WaveformTimeline()
    timeline.resize(1400, 420)
    timeline.thumbnail_requests_enabled = False
    media_clip_folder.paint_clip_name = spy
    try:
        timeline.set_project(project)
        timeline.set_waveform_visible(True)
        timeline.set_visible_window(0, 12_000)
        timeline.show()
        app.processEvents()
        timeline.grab()
        assert ("film.mp4", True) in drawn and ("song.wav", False) in drawn and ("film.mp4", False) not in drawn
        # A grid line crossing a picture would read as a cut in it: it runs behind the clips.
        image = timeline.grab().toImage()
        ratio = image.devicePixelRatio() or 1.0
        from twobyteasr.studio.timeline_geometry import adaptive_timeline_ticks
        major, _ = adaptive_timeline_ticks(12_000, timeline._content_right() - timeline.TRACK_HEADER_WIDTH)
        lane = timeline._video_track_rects()["V1"]
        y = round((lane.center().y() + 8) * ratio)

        def stands_out(at_ms):
            x = round(timeline._time_to_x(at_ms))
            line, beside = (image.pixelColor(round(place * ratio), y) for place in (x, x + 6))
            return line != beside
        ticks = range(major, 12_000, major)
        assert all(stands_out(tick) for tick in ticks if tick < 5_000)
        inside = [tick for tick in ticks if tick > 5_000]
        assert inside and not any(stands_out(tick) for tick in inside)
        for group in project.av_track_groups:
            group.linked = False
        drawn.clear()
        timeline._static_timeline_dirty = True
        timeline.grab()
        assert ("film.mp4", False) in drawn
    finally:
        media_clip_folder.paint_clip_name = original
        timeline.close()


class _Meta:
    def __init__(self, source):
        self.source_path = source
        self.audio_stream = 0
        self.incomplete = True
        self.coverage_end_ms = 60_000
        self.sample_timeline_origin_ms = 0.0


class _Cache:
    def __init__(self, source="a.wav"):
        self.metadata = _Meta(source)
        self.calls = 0

    def read_window(self, start_ms, end_ms, pixel_width):
        from twobyteasr.playback.waveform_cache import WaveformLevel

        self.calls += 1
        index = np.arange(int(start_ms // 10), int(end_ms // 10))
        values = (0.2 + 0.6 * np.abs(np.sin(index * 0.37))).astype("float32")
        return WaveformLevel(0, 1, 10.0, "fixture"), np.stack([-values, values], axis=1)


def test_new_progressive_cache_keeps_the_previous_tiles_on_screen():
    QApplication.instance() or QApplication([])
    from twobyteasr.studio.studio_timeline import WaveformTimeline

    timeline = WaveformTimeline()
    rect = QRectF(0, 100, 1600, 40)
    try:
        first = timeline._waveform_envelope_tiles(_Cache(), 10_000, 15_000, 228, 1028, rect, 0, 60_000)
        assert first
        # A newer publication of the same source, painted the asynchronous
        # way (misses become worker jobs): the old tiles stay visible.
        timeline._paint_geometry_cache = {}
        timeline._waveform_tile_jobs = {}
        newer = _Cache()
        second = timeline._waveform_envelope_tiles(newer, 10_000, 15_000, 228, 1028, rect, 0, 60_000)
        assert [x for _path, x in second] == [x for _path, x in first]
        assert newer.calls == 0 and timeline._waveform_tile_jobs
        # A different source never borrows another file's picture.
        other = timeline._waveform_envelope_tiles(_Cache("b.wav"), 10_000, 15_000, 228, 1028, rect, 0, 60_000)
        assert other == []
    finally:
        timeline._paint_geometry_cache = None
        timeline.deleteLater()


def test_twelve_zoom_frames_keep_cached_wave_and_filmstrip_pixels(tmp_path):
    from PySide6.QtGui import QColor,QImage,QPixmap,QPainter
    from twobyteasr.studio.studio_timeline import WaveformTimeline
    from twobyteasr.studio.video_filmstrip import FilmstripCache
    app=QApplication.instance() or QApplication([])
    t=WaveformTimeline()
    film=FilmstripCache(cache_root=tmp_path/'thumbs')
    cache=_Cache()
    wave=QRectF(0,40,200,30)
    try:
        assert t._waveform_envelope_tiles(cache,0,2000,0,200,wave,0,6000)
        t._paint_geometry_cache={}; t._waveform_tile_jobs={}
        pix=QPixmap(128,72);pix.fill(QColor('red'))
        film.identities['fixture']=(None,'media')
        film.memory['red']=pix
        film.samples['media']={(100,100,'red')}
        film._suspended=True
        for step in range(12):
            width=200+step*7
            parts=t._waveform_envelope_tiles(cache,0,2000,0,width,wave,0,6000)
            image=QImage(width,80,QImage.Format_RGB32);image.fill(QColor('black'))
            painter=QPainter(image)
            for path,x in parts:
                painter.save();painter.translate(x,55);painter.fillPath(path,QColor('lime'));painter.restore()
            cell=QRectF(0,0,width,36)
            film.paint(painter,cell,'fixture',0,width,0,2000,cells=[(cell,1600)],radius=2)
            painter.end()
            assert image.pixelColor(width//2,18).red()>230
            assert sum(image.pixelColor(x,55).green()>180 for x in range(1,width-1))>width*.89
        assert not film._cell_rasters
    finally:
        t._paint_geometry_cache=None
        film.close();film.thread.join(2);t.deleteLater()
