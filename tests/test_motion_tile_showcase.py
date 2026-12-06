"""动效 cards keep playing their own loop, 16:9 pictures with the name below (2026-12-04)."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest

from tests.test_motion_workflow_ui import close, make_page


def _wait(app, condition, rounds=400):
    for _ in range(rounds):
        app.processEvents()
        if condition():
            return True
        QTest.qWait(10)
    return condition()


def test_frame_plan_loops_each_stage():
    from twobyteasr.caption_style import motion_inspector_ui as ui
    entry = ui.frame_plan('entry', 'fade', {'entry': {'duration': 650}, 'exit': {'type': 'none'}})
    assert entry[0][0] == 0 and entry[-1][0] is None and max(hold for _, hold in entry) >= 900
    exit_plan = ui.frame_plan('exit', 'fade', {'exit': {'duration': 500}, 'entry': {'type': 'none'}})
    assert exit_plan[0][1] >= 600 and exit_plan[-1][0] is None
    loop = ui.frame_plan('loop', 'float', {'loop': {'duration': 1200}})
    assert all(local is not None for local, _ in loop) and len(loop) <= ui.MAX_LOOP_FRAMES
    assert ui.frame_plan('words', 'none', {}) == [(1200.0, 1000)]


def test_cards_in_view_all_play_on_the_source_picture(tmp_path):
    from twobyteasr.caption_style import motion_inspector_ui as ui
    app, page = make_page(tmp_path)
    try:
        inspector = page.motion_inspector
        holder = inspector.parentWidget()
        inspector.setParent(None)
        inspector.resize(640, 900)
        inspector.show()
        assert _wait(app, lambda: len(inspector._cards) >= 6)
        # The source picture arrives: every card and the stage take it.
        picture = QImage(320, 180, QImage.Format.Format_RGB32)
        picture.fill(QColor('#3a7d44'))
        from twobyteasr.caption_style.motion_backdrop import still_for
        still = still_for(page)
        still.token, still.image, still.alternate = ('x', 1), picture, picture
        still.changed.emit()
        tiles = [tile for tile in inspector._cards.values() if tile.isVisible() and not tile.visibleRegion().isEmpty()]
        assert tiles and all(tile.backdrop_generation == ('x', 1) for tile in tiles)
        from twobyteasr.design import card_grid
        assert inspector.columns == card_grid.columns_for(inspector._grid_width()) == 3   # as 画面效果 at 640 px
        tile = tiles[0]
        assert abs(tile.preview.height() - card_grid.picture_size(tile.width() + ui.GRID_GAP)[1]) <= 1
        assert tile.height() == tile.preview.height() + card_grid.NAME_ROOM - ui.GRID_GAP
        # 2026-12-04 (pick C): the picture leaves room for the ring; the name is drawn under it and
        # the bar above the cards tells what it does (no tooltip over the cards).
        assert tile.preview.geometry().top() == card_grid.PICTURE_TOP and tile.caption.isHidden()
        assert tile.toolTip() == '' and tile.accessibleDescription()
        # Without hovering, the cards in view render their loops and move through them.
        assert _wait(app, lambda: sum(t.frames_ready() for t in tiles) >= min(3, len(tiles)), rounds=800)
        ready = next(t for t in tiles if t.frames_ready() and len(t._frames) > 2)
        seen = set()
        for _ in range(60):
            app.processEvents()
            QTest.qWait(30)
            seen.add(ready._shown)
        assert len(seen) > 2
        # The picture behind the caption is the source picture (green), not the grey stage.
        image = ready._frames[0][0].toImage()
        corner = image.pixelColor(image.width() // 2, 4)
        assert corner.green() > corner.red()
        inspector.hide()
        app.processEvents()
        inspector.setParent(holder)
    finally:
        close(page)
