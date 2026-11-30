"""动效 tiles: bigger, two per row in a normal panel, rows in view play in turn (2026-11-30)."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtTest import QTest

from tests.test_motion_workflow_ui import close, make_page


def test_tiles_in_view_take_turns_playing(tmp_path):
    from twobyteasr.caption_style import motion_inspector_ui as ui
    app, page = make_page(tmp_path)
    try:
        # The workspace's context panel stays hidden offscreen; show the inspector on its own.
        inspector = page.motion_inspector
        holder = inspector.parentWidget()
        inspector.setParent(None)
        inspector.resize(400, 900)
        inspector.show()
        for _ in range(80):
            app.processEvents()
            QTest.qWait(10)
            if sum(tile._built for tile in inspector._cards.values()) >= 6:
                break
        app.processEvents()
        # About 400 px wide in a normal workspace: two tiles per row, three only when wide.
        assert inspector.columns == max(2, min(3, inspector.width() // 170))
        tile = next(iter(inspector._cards.values()))
        assert tile.height() == ui.TILE_HEIGHT and tile.preview.font_pixel_size == ui.TILE_FONT_PX
        assert inspector._showcase.isActive()

        inspector._showcase_next()
        first = list(inspector._showcase_tiles)
        assert first and all(t.showcasing and t.preview.timer.isActive() for t in first)
        inspector._showcase_next()
        second = list(inspector._showcase_tiles)
        assert second and second != first
        assert all(not t.showcasing for t in first)

        inspector.hide()
        app.processEvents()
        assert not inspector._showcase.isActive()
        inspector.setParent(holder)
    finally:
        close(page)
