"""2026-12-03 (user, design B): the ruler switches live in one 标尺 button (on the transport bar then; under the
picture since 2026-12-20, toolbar layout 甲)."""
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication


@pytest.fixture
def page():
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    app = QApplication.instance() or QApplication([])
    studio = SubtitleStudioPage()
    try:
        yield studio
    finally:
        studio.close_page(); studio.close(); studio.deleteLater(); app.processEvents()


def test_transport_ruler_button_panel_switches_and_shortcut(page):
    from twobyteasr.studio.canvas_rulers_guides import PRESETS
    rulers, button = page.canvas_guides, page.ruler_button
    # 2026-12-20 (user, toolbar layout 甲): the button stands in the bar under the picture, beside 截图, which
    # holds 保存当前帧 now; neither is on the timeline bar.
    foot = page.preview_foot_bar
    assert button.parentWidget().parentWidget() is foot and not button.isHidden()
    assert page.capture_menu_button.parentWidget() is foot
    assert page.save_frame_button.parentWidget() is page and page.save_frame_button.isHidden()
    assert not page._timeline_command_bar.isAncestorOf(button)
    host = page.video_overlay_host.parentWidget()
    assert not [tool for tool in host.findChildren(type(button)) if tool.text() in ('px', '吸附', *PRESETS)]
    actions = rulers.actions
    # 2026-12-04 (user): rulers start off; whoever needs them turns them on.
    assert not rulers.requested and not actions['shown'].isChecked() and not button.property('active')
    actions['shown'].trigger()
    assert rulers.requested and button.property('active')
    actions['shown'].trigger()
    assert not rulers.requested and not button.property('active')
    actions['percent'].trigger()
    assert rulers.percent and rulers.requested and actions['shown'].isChecked() and not actions['pixels'].isChecked()
    actions['pixels'].trigger(); assert not rulers.percent
    for name in PRESETS:
        actions[name].trigger(); assert rulers.preset_active(name) and actions[name].isChecked()
    actions['中心'].trigger(); assert not rulers.preset_active('中心') and not actions['中心'].isChecked()
    actions['shown'].trigger(); actions['B站安全区'].trigger()
    assert rulers.requested and rulers.preset_active('B站安全区')  # a hidden ruler shows its preset again
    actions['snap'].trigger(); assert not rulers.magnet
    actions['snap'].trigger(); assert rulers.magnet
    rulers.shortcut.activated.emit(); assert not rulers.requested and not actions['shown'].isChecked()
    rulers.shortcut.activated.emit(); assert rulers.requested and actions['shown'].isChecked()


def test_ticking_a_switch_keeps_the_panel_open(page):
    from PySide6.QtTest import QTest
    menu, rulers = page.canvas_guides.menu, page.canvas_guides
    panel = rulers.panel
    page.show(); menu.popup(page.mapToGlobal(page.rect().center()))
    QApplication.processEvents(); assert menu.isVisible() and panel.isVisible()
    QTest.mouseClick(panel.snap_switch, Qt.MouseButton.LeftButton)
    QApplication.processEvents()
    assert menu.isVisible() and not rulers.magnet and not rulers.actions['snap'].isChecked()
    # The card mirrors the model both ways: units, presets, the main switch.
    QTest.mouseClick(panel.unit_buttons[True], Qt.MouseButton.LeftButton)
    assert rulers.percent and panel.unit_buttons[True].isChecked() and not panel.unit_buttons[False].isChecked()
    QTest.mouseClick(panel.preset_boxes['抖音安全框'], Qt.MouseButton.LeftButton)
    assert rulers.preset_active('抖音安全框') and panel.preset_boxes['抖音安全框'].isChecked()
    rulers.shortcut.activated.emit(); QApplication.processEvents()
    assert not rulers.requested and not panel.shown_switch.isChecked() and menu.isVisible()
    menu.close()
