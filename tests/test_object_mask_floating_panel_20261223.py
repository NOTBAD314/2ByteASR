"""The panel beside a chosen object (2026-12-23, user): what is mostly wanted in one row, the uses as icon
tools with a plain chosen state, and never on the object while there is room elsewhere."""
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QRect, QSize

from .test_w2e_object_mask_and_tracking import await_gui, drag, movie, studio_masks  # noqa: F401


def picture(dock, size, name):
    """With MASK_PANEL_PICTURES=<folder>: the panel as it is painted, at 175 %, for looking at."""
    folder = os.environ.get('MASK_PANEL_PICTURES')
    if not folder:
        return
    from PySide6.QtGui import QColor, QImage, QPainter
    image = QImage(size*1.75, QImage.Format.Format_ARGB32_Premultiplied)
    image.setDevicePixelRatio(1.75)
    image.fill(QColor('#7f8f86'))
    painter = QPainter(image)
    dock.draw(painter)
    painter.end()
    image.save(os.path.join(folder, f'panel-painted-{name}.png'))


def test_the_panel_keeps_off_the_object_wherever_it_is():
    from twobyteasr.studio.object_mask_panel import CanvasDock
    room, size = QRect(8, 60, 1184, 560), QSize(300, 190)
    for left in range(0, 1200, 90):
        for top in range(0, 640, 70):
            for wide, tall in ((60, 60), (260, 300), (500, 260), (200, 620)):
                box = QRect(left, top, wide, tall).intersected(QRect(0, 0, 1200, 680))
                spot, side, covered = CanvasDock._spot(size, room, box)
                panel = QRect(spot, size)
                assert room.contains(panel)
                assert covered == 0 and not panel.intersects(box), (box, panel)
                if side is not None:                     # the arrow is only drawn where it points at the object
                    assert (panel.left() > box.right()) if side == 'left' else (panel.right() < box.left())
    # No free place at all: the corner that covers least, never outside the picture.
    spot, side, covered = CanvasDock._spot(size, room, QRect(100, 60, 1000, 500))
    assert room.contains(QRect(spot, size)) and side is None and 0 < covered < size.width()*size.height()


def test_common_actions_uses_fold_and_what_came_of_a_click(studio_masks):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    page, control = studio_masks
    control.set_tool('rect')
    drag(control, (30, 40), (70, 70))
    await_gui(lambda: control.selected is not None, control.panel.status.text)
    dock, canvas = control.canvas.dock, control.canvas
    big = QSize(1100, 700)

    def lay(box):
        dock.reflect(control.current(), control.tool, False)
        assert dock.place(big, box)
        return dock.islands['bubble'].geometry()
    from PySide6.QtCore import QRectF
    seen = lambda key: not dock.buttons[key].isHidden()
    bubble = lay(QRectF(700, 250, 200, 240))
    main = [dock.rect_of(key) for key in ('static', 'fixed', 'track')]
    assert len({rect.top() for rect in main}) == 1                              # one row
    kinds = [dock.buttons[key].kind for key in ('static', 'fixed', 'track')]
    assert kinds.count('pri') == 1 and kinds[0] == 'pri'
    for key, button in dock.buttons.items():                                    # nothing is cut off, everything says what it does
        if not button.isHidden() and button.parentWidget() is dock.islands['bubble']:
            assert button.toolTip(), key
            assert button.fixed_width or button.width() >= button.sizeHint().width() - 2, (key, button.width(), button.sizeHint())
            assert bubble.contains(dock.rect_of(key)), key
    assert dock.rect_of('trash').left() - dock.rect_of('fold').right() > dock.rect_of('fold').left() - dock.rect_of('eye').right()
    assert all(seen('use_' + use) for use in ('mosaic', 'blur', 'grade', 'cover', 'replace', 'foreground')) and seen('png')
    assert dock.tip_at(dock.centre('use_mosaic'))[0].startswith('打码')
    # An object that leaves room only for the short panel: it folds rather than lie on the object.
    tight = QRectF(0, 190, 1100, 510)
    folded = lay(tight)
    assert dock.folded_now and not seen('use_mosaic') and seen('static') and seen('fixed') and seen('track')
    assert not folded.intersects(tight.toRect())
    dock._toggle_fold()                                                         # asked for all the same
    lay(tight)
    assert not dock.folded_now and seen('use_mosaic')
    dock._toggle_fold()
    lay(QRectF(700, 250, 200, 240))
    assert dock.folded_now and not seen('png')
    dock.folded = None
    # A click on the picture: the use shows as chosen, and what came of it is said on the picture.
    control._guide_state = None
    control.paint_layers()
    dock.folded = False
    control._guide_state = None
    control.paint_layers()
    if canvas.dock_shown and seen('use_mosaic'):
        QTest.mouseClick(canvas, Qt.LeftButton, pos=dock.centre('use_mosaic'))
        assert control.current().use == 'mosaic'
        control.message('打码已经加上')
        control._guide_state = None
        control.paint_layers()
        assert dock.buttons['use_mosaic'].isChecked() and dock.hint.text() == '打码已经加上'
    dock._open_range()
    assert control.panel.tab == 'edge'


def test_the_open_panel_follows_a_theme_change(studio_masks, monkeypatch):
    """Its words kept the ink of the theme it was built under. MASK_PANEL_PICTURES=<folder> also keeps a picture."""
    from PySide6.QtCore import QRectF
    from twobyteasr.design import studio_theme
    from twobyteasr.design.ui_theme import theme_definition
    page, control = studio_masks
    control.set_tool('rect')
    drag(control, (30, 40), (70, 70))
    await_gui(lambda: control.selected is not None, control.panel.status.text)
    dock, size = control.canvas.dock, QSize(1100, 700)
    for key in ('matcha', 'grape_red'):
        monkeypatch.setattr(studio_theme, '_active_theme', lambda *_args, key=key: theme_definition(key))
        dock.reflect(control.current(), control.tool, False)
        assert dock.place(size, QRectF(700, 250, 200, 240))
        assert theme_definition(key).text.lower() in dock.styleSheet().lower(), key
        picture(dock, size, key)
