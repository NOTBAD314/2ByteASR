"""Dense mask keys on the actual Studio section. Set QT_QPA_PLATFORM=windows for screenshots."""
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from .test_keyframe_section_draft_a_20261206 import section, _row
from .test_w2e_object_mask_and_tracking import await_gui, movie, studio_masks
from twobyteasr.timeline.object_masks import ObjectMask
from twobyteasr.timeline.studio_media_pool import create_video_track, add_video_clip


def test_dense_contours(section):
    page, control, editor, clip = section
    strip = editor.strip
    mask = next(row.mask for row in editor.rows if row.mask)
    keys = tuple(replace(mask.keys[0], ms=ms, manual=ms == 0) for ms in range(0, 361, 10))
    mask = replace(mask, keys=keys)
    clip.effects = dict(clip.effects, object_masks=[mask.to_dict()])
    track = create_video_track(page.project)
    other = add_video_clip(page.project, track.id, clip.asset_id, timeline_in_ms=0, source_out_ms=900,
                           audio_enabled=False)
    other.effects = {'object_masks': [replace(mask, id='second', keys=keys[:1]).to_dict()],
                     'fxStack': [dict(instance='other', id='mono', params={'mix': .5})]}
    editor.invalidate()
    page.activateWindow()
    QTest.qWait(150)

    def point(at, dy=0):
        _, (_, _, top, height) = _row(editor, lambda row: row.mask is not None)
        return QPoint(round(strip.coordinate(at)), top + height // 2 + dy)

    def drag(start, end):
        QTest.mousePress(strip, Qt.LeftButton, pos=start)
        QTest.mouseMove(strip, end, 10)
        QTest.mouseRelease(strip, Qt.LeftButton, pos=end)
        QApplication.processEvents()

    def capture(name):
        if QApplication.platformName() == 'windows':
            QTest.qWait(60)
            folder = Path('tmp/dense-keys')
            folder.mkdir(parents=True, exist_ok=True)
            assert page.screen().grabWindow(int(page.winId())).save(str(folder / (name + '.png')))

    def stamps(c):
        return [p['ms'] for p in c.effects['object_masks'][0]['keys']]

    playhead = page.timeline.playhead_ms
    before = editor.ms
    QTest.mouseClick(strip, Qt.LeftButton, pos=point(680))
    assert editor.ms == before
    QTest.mouseClick(strip, Qt.LeftButton, pos=point(180))
    assert len(editor.selection) == 1
    assert page.timeline.playhead_ms == playhead and editor.playhead_stamp == before
    assert abs(editor.ms - 180) < 10
    editor.close_detail()
    original = stamps(clip)
    drag(point(180), point(550))
    assert page.timeline.playhead_ms == playhead and editor.playhead_stamp == before
    assert len(set(stamps(clip)) - set(original)) == 1
    page.undo_stack.undo()
    assert stamps(clip) == original
    editor.invalidate()
    drag(point(80, -11), point(190, 6))
    count = len(editor.selection)
    assert 3 < count < len(keys)
    capture('box')
    old = stamps(clip)
    undo = page.undo_stack.index()
    drag(point(140), point(600))
    assert page.undo_stack.index() == undo + 1 and stamps(clip) != old
    assert sum(ms > 360 for ms in stamps(clip)) == count
    assert not ObjectMask.from_dict(clip.effects['object_masks'][0]).keys[-1].manual
    capture('moved')
    page.undo_stack.undo()
    assert stamps(clip) == old
    page.undo_stack.redo()
    editor.invalidate()
    assert QApplication.focusWidget() is strip, QApplication.focusWidget()
    QTest.keyClick(strip, Qt.Key_C, Qt.ControlModifier)
    assert editor.clipboard and len(editor.clipboard[0][2]) == count
    page._video_clip_selected(track.id, other.id)
    editor.invalidate()
    assert editor.clip_id == other.id
    QTest.mouseClick(strip, Qt.LeftButton, pos=point(600))
    ruler = editor.ruler_bar
    QTest.mouseClick(ruler, Qt.LeftButton, pos=QPoint(round(ruler._x(strip.coordinate(450))), 12))
    assert abs(editor.ms - 450) <= 10
    assert QApplication.focusWidget() is strip, QApplication.focusWidget()
    QTest.keyClick(strip, Qt.Key_V, Qt.ControlModifier)
    assert len(stamps(other)) == count + 1
    capture('pasted')
    assert QApplication.focusWidget() is strip, QApplication.focusWidget()
    QTest.keyClick(strip, Qt.Key_Delete)
    assert stamps(other) == [0]
    page.undo_stack.undo()
    assert len(stamps(other)) == count + 1
    page.undo_stack.redo()
    assert stamps(other) == [0]
    # A different instance of the same effect can receive the selection.
    page._video_clip_selected(page.project.video_tracks[0].id, clip.id)
    editor.invalidate()
    def mix_point(at, dy=0):
        _, (_, _, top, height) = _row(editor, lambda row: row.group == 'effect' and row.field.key == 'mix')
        return QPoint(round(strip.coordinate(at)), top + height // 2 + dy)
    drag(mix_point(40, -11), mix_point(445, 5))
    assert len(editor.selection) == 2
    drag(mix_point(100), mix_point(235))
    assert len(editor.selection) == 2 and min(ms for _, ms in editor.selection) > 200
    QTest.keyClick(strip, Qt.Key_C, Qt.ControlModifier)
    page._video_clip_selected(track.id, other.id)
    editor.invalidate()
    QTest.mouseClick(strip, Qt.LeftButton, pos=mix_point(200))
    QTest.mouseClick(ruler, Qt.LeftButton, pos=QPoint(round(ruler._x(strip.coordinate(200))), 12))
    QTest.keyClick(strip, Qt.Key_V, Qt.ControlModifier)
    assert len(other.effects['fxStack'][0]['source_keys']['mix']) == 2
    QTest.keyClick(strip, Qt.Key_Delete)
    assert not other.effects['fxStack'][0].get('source_keys', {}).get('mix')
    print(QApplication.platformName(), 'dense', len(keys), 'box / move / paste / delete', count)
