"""Inspector order after every lazy video card is mounted."""
from pathlib import Path

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QScrollArea

from .test_w2e_object_mask_and_tracking import await_gui, movie, studio_masks


def test_shot_detection_last(studio_masks):
    from twobyteasr.studio.tool_panel_pages import show_tool_panel
    page, controller = studio_masks
    track, clip = controller.target[:2]
    page.object_mask_button.setChecked(False)
    page._video_clip_selected(track.id, clip.id)
    show_tool_panel(page, 'video')
    button = page.shot_review_button
    await_gui(button.isVisible)
    inspector = button.parentWidget()
    layout = inspector.layout()
    index = layout.indexOf(button)
    print('button', index, 'of', layout.count(), [layout.itemAt(i).widget().objectName()
          if layout.itemAt(i).widget() else 'space' for i in range(layout.count())])
    assert index == layout.count() - 2 and layout.itemAt(index+1).spacerItem()
    area = inspector.parentWidget()
    while area is not None and not isinstance(area, QScrollArea):
        area = area.parentWidget()
    assert area
    area.ensureWidgetVisible(button)
    QTest.qWait(250)
    assert button.visibleRegion().boundingRect().height() >= button.height() - 2
    if QApplication.platformName() == 'windows':
        out = Path('tmp/shots')
        out.mkdir(parents=True, exist_ok=True)
        assert page.windowHandle().isExposed()
        assert page.screen().grabWindow(int(page.winId())).save(str(out / 'inspector.png'))
