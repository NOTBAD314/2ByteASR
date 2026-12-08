"""2026-12-08 (user, draft C): 绿幕抠像 shows before and after side by side, and the colour to key out
is picked on the picture."""
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest

from .test_w2e_object_mask_and_tracking import await_gui, movie, studio_masks  # noqa: F401


def _picture():
    image = QImage(160, 90, QImage.Format_RGB32)
    image.fill(QColor('#10c828'))
    for y in range(30, 60):
        for x in range(60, 100):
            image.setPixelColor(x, y, QColor('#c03020'))
    return image


def test_a_colour_is_the_average_of_the_few_pixels_under_the_click():
    from twobyteasr.studio.chroma_key_card import sample_colour
    image = _picture()
    assert sample_colour(image, 10, 10).name() == '#10c828'
    assert sample_colour(image, 80, 45).name() == '#c03020'
    assert sample_colour(image, 0, 0).name() == '#10c828'                # at the corner: the pixels there are
    edge = sample_colour(image, 60, 45, 2)                               # half and half
    assert 0x10 < edge.red() < 0xc0 and 0x30 < edge.green() < 0xc8
    assert sample_colour(image, 400, 10) is None and sample_colour(None, 1, 1) is None


def test_the_comparison_has_a_handle_to_drag_and_takes_a_colour_when_picking():
    from PySide6.QtWidgets import QApplication
    from twobyteasr.playback.video_compositor import apply_chroma_key
    from twobyteasr.studio.chroma_key_card import ChromaCompare
    app = QApplication.instance() or QApplication([])
    compare = ChromaCompare()
    compare.resize(320, 180)
    compare.show()
    app.processEvents()
    assert compare.height() == compare.heightForWidth(compare.width())
    assert not compare.grab().toImage().isNull()                         # nothing chosen: a line of words
    frame = _picture()
    keyed = apply_chroma_key(frame.convertToFormat(QImage.Format_ARGB32), dict(color='#10c828', similarity=.3, smoothness=.1))
    compare.set_pictures(frame, keyed)
    area = compare._picture_rect()
    shot = compare.grab().toImage()
    left = shot.pixelColor(int(area.left()+area.width()*.1), int(area.center().y()))
    right = shot.pixelColor(int(area.left()+area.width()*.9), int(area.top()+area.height()*.9))
    assert left.green() > 150 and left.red() < 60                        # before: the green is there
    assert abs(right.red()-right.green()) < 12 and right.red() > 200     # after: gone (the checkerboard shows)
    QTest.mousePress(compare, Qt.LeftButton, pos=QPoint(int(area.left()+area.width()*.5), 40))
    QTest.mouseMove(compare, QPoint(int(area.left()+area.width()*.95), 40))
    QTest.mouseRelease(compare, Qt.LeftButton, pos=QPoint(int(area.left()+area.width()*.95), 40))
    assert .9 < compare.split <= 1
    after = compare.grab().toImage().pixelColor(int(area.left()+area.width()*.9), int(area.top()+area.height()*.9))
    assert after.green() > 150 and after.red() < 60
    picked = []
    compare.picked.connect(picked.append)
    compare.set_picking(True)
    assert compare.cursor().shape() == Qt.CrossCursor
    QTest.mouseClick(compare, Qt.LeftButton, pos=area.center().toPoint())
    assert [colour.name() for colour in picked] == ['#c03020'] and compare.split > .9     # a pick moves no handle
    compare.close()


def test_the_card_shows_the_selected_clip_and_picks_its_colour_on_the_preview(studio_masks):
    from twobyteasr.exports.frame_export import decode_frame
    from twobyteasr.playback.video_compositor import layer_geometry
    page, control = studio_masks
    page._set_timeline_tool('selection')
    track, clip = page.project.video_tracks[0], page.project.video_tracks[0].clips[0]
    page._video_clip_selected(track.id, clip.id)
    preview, compare, pick = page.video_key_preview, page.video_key_compare, page.video_key_pick
    assert page.video_chroma_card.isAncestorOf(compare) and page.video_chroma_card.isAncestorOf(pick)
    # The values are the page's own controls: nothing about the card's data changed.
    assert page.video_key_similarity.value() == 32 and not page.video_key_enabled.isChecked()

    def shown():
        preview.refresh()
        return compare.frame is not None and compare.keyed is not None
    await_gui(shown, lambda: compare.note, seconds=8)
    assert pick.isEnabled() and compare.frame.width() <= 480
    before = compare.keyed
    page.video_key_similarity.setValue(60)                               # a control moved: keyed again, same frame
    preview.refresh()
    assert compare.keyed is not before and compare.frame is not None
    # Picking on the preview: a click on the clip's picture takes the colour under it.
    index = page.undo_stack.index()
    pick.click()
    overlay = preview.overlay
    assert pick.isChecked() and compare.picking and overlay.isVisible()
    assert overlay.geometry() == page.video_compositor.geometry() and '吸取颜色' in page.save_state.text()
    layer = next(item for item in page._multitrack_preview_layers(int(page.timeline.playhead_ms)) if item['clip_id'] == clip.id)
    local, matrix = layer_geometry(overlay.width(), overlay.height(), layer, 144, 88)
    spot = matrix.map(QPointF(local.left()+local.width()*.8, local.top()+local.height()*.8))
    full, _ = decode_frame(str(page.project.media_pool[0].canonical_source), 0)
    expected = full.pixelColor(int(full.width()*.8), int(full.height()*.8))
    QTest.mouseClick(overlay, Qt.LeftButton, pos=spot.toPoint())
    assert not pick.isChecked() and not overlay.isVisible() and not compare.picking
    picked = QColor(page.video_key_color_hex.text())
    assert all(abs(a-b) <= 12 for a, b in zip(picked.getRgb()[:3], expected.getRgb()[:3])), (picked.name(), expected.name())
    assert page.undo_stack.index() == index + 1                          # one step: the colour and the switch
    chroma = page.project.video_tracks[0].clips[0].effects['chromaKey']
    assert chroma['enabled'] and chroma['color'].lower() == picked.name() and chroma['similarity'] == .6
    assert page.video_key_enabled.isChecked() and '已吸取' in page.save_state.text()
    # Outside the picture nothing is taken; Esc leaves.
    pick.click()
    QTest.mouseClick(preview.overlay, Qt.LeftButton, pos=QPoint(1, 1))
    outside = not local.contains(matrix.inverted()[0].map(QPointF(1, 1)))
    assert page.undo_stack.index() == index + (1 if outside else 2)
    if pick.isChecked():
        QTest.keyClick(preview.overlay, Qt.Key_Escape)
    assert not pick.isChecked() and not preview.overlay.isVisible()
    page.undo_stack.setIndex(index)
    assert not page.project.video_tracks[0].clips[0].effects.get('chromaKey', {}).get('enabled')
    # No clip selected: nothing to compare, nothing to pick.
    page._video_clip_selected('', '')
    preview.refresh()
    if page._selected_video_clip()[1] is None:
        assert compare.frame is None and not pick.isEnabled() and '选中' in compare.note
