"""2026-12-25: a mark on the timeline goes away with the thing it marked. The picture on screen after a click is
compared with the same state drawn from nothing."""
import os
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from tests.writer_desk import needs_writer

PLAIN, CTRL = Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.ControlModifier


def turn(ms=0):
    for _ in range(4):
        QApplication.processEvents()
    if ms:
        QTest.qWait(ms)


@pytest.fixture
def timeline(monkeypatch):
    needs_writer()
    from scripts.verify_document_matched import fixture
    from twobyteasr.projects.save_ownership import bind_studio_reader, own_loaded_project
    from twobyteasr.projects.studio_project import SubtitleProject
    from twobyteasr.projects.unified_document import bind, release
    from twobyteasr.studio.studio_timeline import WaveformTimeline
    QApplication.instance() or QApplication([])
    data = fixture(Path(os.environ['TWOBYTE_UNIFIED_HOME'])/'no-decode.mp4', 60, 30)
    data['video_tracks'].append(dict(id='V2', name='V2', locked=False, clips=[
        dict(id=f'o{i}', asset_id='src', timeline_in_ms=9000*i+1000, timeline_out_ms=9000*i+6000, source_in_ms=0, source_out_ms=5000)
        for i in range(10)]))
    project = SubtitleProject.from_dict(data)
    own_loaded_project(project)
    bind_studio_reader(project)
    bind(project)
    widget = WaveformTimeline()
    widget.resize(1300, 460)
    widget.thumbnail_requests_enabled = False
    widget.set_project(project)
    widget.set_tool_mode('selection')
    widget.set_visible_window(0, 24_000)
    widget.show()
    turn(300)
    yield widget
    widget.close()
    release(project)


def click(timeline, at_ms, y, keys=PLAIN):
    QTest.mouseClick(timeline, Qt.MouseButton.LeftButton, keys, QPoint(round(timeline._time_to_x(at_ms)), round(y)))
    turn()


def lane(timeline, name):
    return timeline._video_track_rects()[name].center().y()


def choose_caption(timeline, index):
    cue = timeline.project.cues[index]
    click(timeline, (cue.start_ms + cue.end_ms)/2, timeline._track_layout()[0][cue.speaker_id].center().y())
    assert timeline.selected_ids == {cue.id}


def picture_is_true(timeline):
    import numpy as np
    from PySide6.QtGui import QImage

    def shown():
        turn()
        image = timeline.screen().grabWindow(timeline.winId()).toImage().convertToFormat(QImage.Format.Format_RGB32)
        return np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), -1, 4)[:, :image.width(), :3].astype(int)
    seen = shown()
    timeline._partition_repaint = False
    timeline.update()
    off = abs(seen - shown()).max(axis=2) > 24
    assert off.sum() <= 8, (int(off.sum()), timeline.selected_gap, timeline.selected_ids, timeline.selected_segment_id)


@pytest.mark.parametrize('then', ['clip', 'caption', 'another gap', 'one more clip'])
def test_the_mark_of_a_gap_goes_with_the_gap(timeline, then):
    click(timeline, 8000, lane(timeline, 'V2'))
    assert timeline.selected_gap
    if then == 'caption':
        choose_caption(timeline, 2)
    elif then == 'another gap':
        click(timeline, 17_000, lane(timeline, 'V2'))
        assert timeline.selected_gap
    else:
        click(timeline, 14_000, lane(timeline, 'V1'), CTRL if then == 'one more clip' else PLAIN)
        assert not timeline.selected_gap and timeline.selected_segment_id
    picture_is_true(timeline)


@pytest.mark.parametrize('name, at_ms', [('V1', 14_000), ('V2', 11_000)])
def test_the_frame_of_a_caption_goes_when_a_clip_is_chosen(timeline, name, at_ms):
    choose_caption(timeline, 2)
    click(timeline, at_ms, lane(timeline, name))
    assert timeline.selected_segment_id and not timeline.selected_ids and not timeline.selected_id
    picture_is_true(timeline)
