"""The waveform of a track is drawn at the volume it is heard at (2026-12-15, user: 「调整轨道音量后，对应的波形也能
变大变小，这样更方便观察和对比」): while the line is dragged, while the mixer tries a value, after undo."""
import time

import numpy as np
import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QImage, QPainterPath, QPolygonF, QUndoStack
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import AudioClip, AudioTrack, StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.studio import timeline_track_gain
from twobyteasr.studio.studio_timeline import WaveformTimeline
from twobyteasr.studio.timeline_waveform_lanes import WAVEFORM_FLOOR_DB, envelope_at_gain
from twobyteasr.timeline.studio_media_pool import add_media_asset
from twobyteasr.timeline.studio_track_gain import gain_command


def unit(*heights):
    top = [QPointF(x*10, -h) for x, h in enumerate(heights)]
    path = QPainterPath()
    path.addPolygon(QPolygonF(top+[QPointF(p.x(), -p.y()) for p in reversed(top)]))
    path.closeSubpath()
    return path


def tops(path):
    """The upper edge's height at each x."""
    found = {}
    for point in path.toFillPolygon():
        found[round(point.x())] = max(found.get(round(point.x()), 0.), -point.y())
    return [found[x] for x in sorted(found)]


def test_louder_is_taller_by_the_same_decibels_everywhere():
    path = unit(0., .5, .25, .9)
    assert envelope_at_gain(path, 0) is path
    assert tops(envelope_at_gain(path, 6)) == pytest.approx([0, .5+6/WAVEFORM_FLOOR_DB, .25+6/WAVEFORM_FLOOR_DB, 1.])
    assert tops(envelope_at_gain(path, -24)) == pytest.approx([0, 0, 0, .4])
    assert tops(envelope_at_gain(path, -60)) == pytest.approx([0, 0, 0, 0])


def test_hiss_at_the_floor_does_not_jump():
    raised = tops(envelope_at_gain(unit(0., .01, .05, .1, .15), 24))
    assert raised == sorted(raised) and raised[1] < .06 and raised[-1] == pytest.approx(.65)


class Reader:
    """A quarter-scale tone, read by the timeline as a decoded waveform is."""
    class Level:
        level, milliseconds_per_frame = 0, 10.

    class metadata:
        source_path, audio_stream, incomplete, coverage_end_ms, sample_timeline_origin_ms, levels = '', 0, False, 60_000, 0., ()

    def read_window(self, start, end, pixels):
        count = max(1, round((end-start)/10.))
        return self.Level, np.tile(np.array([[-.06, .06]], np.float32), (count, 1))


@pytest.fixture
def timeline(tmp_path, monkeypatch):
    QApplication.instance() or QApplication([])
    project = SubtitleProject(media=StudioMedia(str(tmp_path/'source.mp4'), duration_ms=60_000, width=160, height=90),
                              speakers=[StudioSpeaker('S1')], cues=[StudioCue('one', 0, 2000, '字幕', 'S1')])
    project.validate()
    asset = add_media_asset(project, tmp_path/'voice.wav', duration_ms=30_000, audio_metadata={'has_audio': True})
    asset.offline = False
    for name in ('AX', 'AY'):
        project.audio_tracks.append(AudioTrack(name, name, [AudioClip(name+'-1', asset.asset_id, 0, 30_000, 4000, 34_000)]))
    widget = WaveformTimeline()
    widget.resize(1400, 620)
    widget.set_project(project)
    widget.set_waveform_visible(True)
    widget.visible_start_ms, widget.visible_duration_ms = 0, 60_000
    reader = Reader()
    monkeypatch.setattr(widget, 'waveform_cache_for_source', lambda *a: reader)
    monkeypatch.setattr('twobyteasr.studio.waveform_tiles.window_complete', lambda *a: True)
    widget.show()
    end = time.monotonic()+10           # the tiles are built by a worker
    while time.monotonic() < end and len(getattr(widget, '_waveform_tile_cache', None) or ()) < 1:
        widget.update()
        QApplication.processEvents()
        time.sleep(.01)
    yield widget
    widget.close()


def drawn_height(timeline, track):
    """How many pixels the waveform covers, up and down, in the middle of the clip."""
    timeline.update()                   # as every step of the drag and every stored volume does
    for _ in range(3):
        image = QImage(timeline.size(), QImage.Format.Format_ARGB32)
        image.fill(Qt.GlobalColor.black)
        timeline.render(image)
        QApplication.processEvents()
    row = timeline._audio_track_rects()[track]
    x = round(timeline._time_to_x(20_000))
    column = [image.pixelColor(x, y).lightness() for y in range(round(row.top())+6, round(row.bottom())-6)]
    line = {round(piece.center().y())-round(row.top())-6 for piece in timeline_track_gain.segments(timeline, track, row)}
    card = column[1]
    return sum(abs(value-card) > 12 for index, value in enumerate(column) if not any(abs(index-y) <= 2 for y in line))


def test_the_lane_follows_the_drag_the_mixer_and_undo(timeline):
    before = drawn_height(timeline, 'AX')
    assert before > 4
    other = drawn_height(timeline, 'AY')
    timeline._track_gain_drag = dict(project=timeline.project, track='AX', before=0., value=12., y=0.)
    assert drawn_height(timeline, 'AX') > before and drawn_height(timeline, 'AY') == other
    timeline._track_gain_drag = None
    assert drawn_height(timeline, 'AX') == before
    timeline_track_gain.show_previews(timeline, {'AX': -14.})
    assert timeline_track_gain.shown_gain(timeline, 'AX') == -14.
    assert drawn_height(timeline, 'AX') < before
    timeline_track_gain.show_previews(timeline, None)
    assert drawn_height(timeline, 'AX') == before
    stack = QUndoStack()
    stack.push(gain_command(timeline.project, 'AX', 12.))
    louder = drawn_height(timeline, 'AX')
    assert louder > before
    stack.undo()
    assert drawn_height(timeline, 'AX') == before
    stack.push(gain_command(timeline.project, 'AX', -60.))
    assert drawn_height(timeline, 'AX') < before
