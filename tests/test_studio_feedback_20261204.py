"""2026-12-04 (user feedback on Studio): keyframes live in the 视频 page with a button beside each
value, edits of keyed values record themselves, the position reads as pixels, 文稿粗剪 stacks its
three methods at the docked width, and the loading card settles its bunny before the first frame."""
import pytest

from .test_w2e_object_mask_and_tracking import movie, studio_masks, await_gui, drag  # noqa: F401  (fixtures)


def _keys(page, field):
    clip = page._selected_video_clip()[1]
    return [(point[0], round(point[1], 3)) for point in clip.effects.get('video_keyframes', {}).get(field, ())]


def test_each_transform_value_has_its_own_keyframe_button_and_keyed_edits_record_themselves(studio_masks):
    from twobyteasr.studio.tool_panel_pages import load_tab_layout, show_tool_panel
    page, control = studio_masks
    track, clip = control.target[:2]
    page._video_clip_selected(track.id, clip.id)
    # No page of its own: asking for 关键帧 opens that section of 视频.
    panel = show_tool_panel(page, 'keyframes')
    assert panel is page.keyframe_page and page.video_clip_controls.isAncestorOf(panel)
    assert page.context_drawer.currentIndex() == page.video_transform_tab_index
    # 2026-12-10: 素材库 is drawer page 8; 关键帧's id (9) is never a page or a saved tab.
    from twobyteasr.studio.tool_panel_pages import page_index
    assert page_index('keyframes') not in load_tab_layout()[0] and page.context_drawer.count() == 9
    keys = page.video_property_keys
    assert set(keys) == {'position', 'scale', 'rotation', 'opacity'}
    await_gui(lambda: keys['position'].isVisible())
    # The position reads as canvas pixels and drives the percent value Studio stores.
    width, height = page.video_pixel_position.canvas()
    px_x, px_y = page.video_pixel_position.pixels
    assert (px_x.value(), px_y.value()) == (round(width / 2), round(height / 2))
    # One click keys both axes at the playhead.
    assert keys['position'].toggle()
    assert _keys(page, 'position_x') == [(0, .5)] and _keys(page, 'position_y') == [(0, .5)]
    assert keys['scale'].times(page._selected_video_clip()[1]) == []
    # Later, typing a pixel position records a key instead of changing a value the animation hides.
    page._seek(.6, cut_jump=True); page.timeline.set_playhead(600)
    undo = page.undo_stack.index()
    px_x.setValue(round(width * .75)); page._video_transform_control_committed()
    assert _keys(page, 'position_x') == [(0, .5), (600, .75)] and _keys(page, 'position_y') == [(0, .5), (600, .5)]
    assert page._selected_video_clip()[1].transform.position_x == .5 and page.undo_stack.index() == undo + 1
    assert _keys(page, 'scale_x') == []  # a value without keyframes stays a plain edit
    assert page._multitrack_preview_layers(300)[0]['transform']['position_x'] == pytest.approx(.625)
    # The boxes follow the playhead; previous / next move it; the clip stays selected.
    assert keys['position'].jump(-1) and page.timeline.playhead_ms == 0
    keys['position'].refresh(force=True)
    assert px_x.value() == round(width / 2) and page.timeline.selected_video_clip_id == clip.id
    page.undo_stack.undo(); assert _keys(page, 'position_x') == [(0, .5)]
    # Clicking the time scale above the strip moves the playhead.
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    bar = panel.ruler_bar
    await_gui(lambda: bar.isVisible() and bar.width() > 200)
    QTest.mouseClick(bar, Qt.MouseButton.LeftButton, pos=QPoint(round(panel.strip.coordinate(400)), 6))
    assert abs(page.timeline.playhead_ms - 400) <= 20


def test_rough_cut_methods_stack_at_the_docked_panel_width():
    from PySide6.QtWidgets import QApplication
    from twobyteasr.studio.cut_panel import CutPanel
    app = QApplication.instance() or QApplication([])
    bar = CutPanel()
    try:
        bar.resize(451, 600); bar.show(); app.processEvents()
        rows = [row.geometry() for row in bar.kinds.values() if row.isVisible()]
        assert len(rows) >= 3 and len({row.x() for row in rows}) == 1
        assert all(a.bottom() < b.top() for a, b in zip(rows, rows[1:]))
        assert all(0 < row.width() <= bar.width() for row in rows)
    finally:
        bar.close(); bar.deleteLater(); app.processEvents()


def test_loading_card_settles_which_bunny_it_shows_before_its_first_frame():
    from types import SimpleNamespace
    from twobyteasr.studio.studio_loading import StudioLoadingSession

    class View:
        live = None
        def set_live_bunny(self, seated): self.live = seated

    def session(visible):
        mascot = SimpleNamespace(isVisible=lambda: visible)
        fake = SimpleNamespace(view=View(), _bunny_errands=lambda: SimpleNamespace(mascot=mascot))
        StudioLoadingSession._one_bunny(fake)
        return fake.view.live
    assert session(True) is True and session(False) is False

