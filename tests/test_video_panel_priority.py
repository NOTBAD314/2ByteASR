"""Video tool panel: motion first, transition defaults last; honest empty state."""
from __future__ import annotations

import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from types import SimpleNamespace

from PySide6.QtWidgets import QApplication, QGroupBox, QScrollArea, QWidget

from twobyteasr.design.soft_widgets import FoldCard
from twobyteasr.studio.studio_ui import SubtitleStudioPage
from twobyteasr.studio.studio_video_flow import StudioVideoFlowMixin


def _app():
    return QApplication.instance() or QApplication([])


def _panel(page) -> QWidget:
    area = page.context_drawer.widget(page.video_transform_tab_index)
    return area.widget() if isinstance(area, QScrollArea) else area


def _order(panel):
    layout = panel.layout()
    names = []
    for index in range(layout.count()):
        widget = layout.itemAt(index).widget()
        if widget is None:
            continue
        if widget.objectName() == "videoClipControls":
            # 2026-10-24: the clip cards share one host, swapped with the
            # caption card when a caption is selected.
            names.extend(_order(widget))
        elif isinstance(widget, QGroupBox):
            names.append(widget.title())
        elif isinstance(widget, FoldCard) and widget.objectName() != "videoDefaultsSection":
            names.append(widget.title.text())
        else:
            names.append(widget.objectName())
    return names


def test_motion_controls_come_first_and_the_moved_cards_live_on_their_new_pages():
    _app()
    page = SubtitleStudioPage()
    try:
        names = _order(_panel(page))
        # 2026-12-05: opacity and blend mode are rows of the 变换 list; no card of their own.
        assert "透明度与叠加" not in names
        assert names.index("变换") < names.index("蒙版与效果关键帧")  # 2026-12-04: keyframes are a section of this page
        # 2026-12-05 (user): 默认转场 → 动效 (under 过渡), 画布背景 → 「•••」设置.
        for moved in ("videoDefaultsSection", "画布背景", "默认转场时长"):
            assert moved not in names
        # 2026-12-06 (user): the 蒙版 page is withdrawn; 对象蒙版 and 绿幕抠像 follow 变换 on 视频.
        assert names.index("变换") < names.index("对象蒙版") < names.index("绿幕抠像")
        assert page.video_clip_controls.isAncestorOf(page.video_chroma_card)
        motion = page.motion_page
        assert motion.isAncestorOf(page.default_transition_card) and motion.transition_footer is page.default_transition_card
        motion.show_segment(0)
        assert not page.default_transition_card.isVisibleTo(motion)
        motion.show_segment(2)
        assert page.default_transition_card.isVisibleTo(motion)
        assert page.default_transition_content.isHidden()
        summary = page.default_transition_card.summary.text()
        assert "500 ms" in summary and "300 ms" in summary
        page.default_transition_toggle.setChecked(True)
        assert not page.default_transition_content.isHidden()
        groups = dict(page._studio_overflow_groups)
        assert page.canvas_background_button in groups["设置"]
        assert not _panel(page).isAncestorOf(page.canvas_background_card)
        page.canvas_background_button.click()
        dialog = page._canvas_background_dialog
        assert dialog.isVisible() and dialog.isAncestorOf(page.canvas_background_card)
        assert page.canvas_background_card.is_expanded()
        dialog.close()
    finally:
        page.close_page()
        page.deleteLater()


def test_no_selected_clip_shows_blank_fields_not_one_or_zero_percent():
    _app()
    page = SubtitleStudioPage()
    try:
        page._refresh_video_transform_panel()
        for control in (page.video_scale_x, page.video_scale_y, page.video_opacity, page.video_position_x):
            assert control.specialValueText() == "—"
            assert control.value() == control.minimum()
            assert not control.isEnabled()
        assert page.video_fit_mode.currentIndex() == -1
        # Leaving the empty state restores ordinary numbers.
        page._show_video_transform_placeholders(False)
        page._set_video_transform_controls({"scale_x": 1.0, "scale_y": 1.0, "opacity": 1.0})
        assert page.video_scale_x.specialValueText() == "" and page.video_scale_x.value() == 100.0
        assert page.video_opacity.value() == 100.0
    finally:
        page.close_page()
        page.deleteLater()


def test_focus_out_without_edit_pushes_no_undo_step():
    transform = SimpleNamespace(position_x=.5, position_y=.5, scale_x=1.234567, scale_y=1.234567,
                                rotation=0.0, opacity=1.0, anchor_x=.5, anchor_y=.5, fit_mode="contain")
    clip = SimpleNamespace(id="clip-1", transform=transform)
    committed, synced = [], []
    fake = SimpleNamespace(
        _updating_video_transform_ui=False,
        _selected_video_clip=lambda: (SimpleNamespace(id="V1", locked=False), clip),
        # The fields show two decimals of percent: 123.46 %.
        _video_transform_values_from_controls=lambda: {
            "position_x": .5, "position_y": .5, "scale_x": 1.2346, "scale_y": 1.2346, "rotation": 0.0,
            "opacity": 1.0, "anchor_x": .5, "anchor_y": .5, "fit_mode": "contain"},
        _video_transform_preview_overrides={"clip-1": {"scale_x": 1.2346}},
        _video_transform_committed=lambda *args: committed.append(args),
        _sync_video_compositor=lambda ms: synced.append(ms),
        _carried_captions_moved=lambda: None,
        timeline=SimpleNamespace(playhead_ms=1234),
    )
    StudioVideoFlowMixin._video_transform_control_committed(fake)
    assert committed == [] and synced == [1234] and fake._video_transform_preview_overrides == {}
    # A real edit is committed.
    fake._video_transform_values_from_controls = lambda: {
        "position_x": .5, "position_y": .5, "scale_x": 1.5, "scale_y": 1.5, "rotation": 0.0,
        "opacity": 1.0, "anchor_x": .5, "anchor_y": .5, "fit_mode": "contain"}
    StudioVideoFlowMixin._video_transform_control_committed(fake)
    assert len(committed) == 1 and committed[0][2]["scale_x"] == 1.5


def test_narrow_drawer_keeps_x_and_y_side_by_side():
    """2026-10-23 (design C): the value boxes shrink with the drawer instead
    of stacking Y under X; at the narrowest drawer each still shows 100.00."""
    app = _app()
    page = SubtitleStudioPage()
    try:
        page.resize(1600, 900)
        page.show()
        page.context_drawer.setCurrentIndex(page.video_transform_tab_index)
        panel = _panel(page)
        panel.setFixedWidth(360)
        for _ in range(5):
            app.processEvents()
        # 2026-12-05: X and Y sit in one row of the 变换 list by construction (12-09, A3: the row's
        # ``NumberLine`` places its numbers by hand, in this order).
        x_box, y_box = page.video_scale_x, page.video_scale_y
        row = x_box.parentWidget()
        assert y_box.parentWidget() is row and row.numbers.index(y_box) == row.numbers.index(x_box) + 1
        metrics = page.video_scale_x.fontMetrics()
        assert page.video_scale_x.parentWidget().width() >= 2 * metrics.horizontalAdvance("100.0")
    finally:
        page.close_page()
        page.deleteLater()
