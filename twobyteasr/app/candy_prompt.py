"""A small question window in the candy style (2026-11-15).

User (2026-11-15): the 「保存工程修改」 and 「发现未保存的自动恢复版本」 questions were plain Windows
message boxes; redraw them cute and rounded, with buttons that stand apart. From the drafts they
picked 「三颗糖」 for saving and 「两张卡片」 for recovery. Both share this base: the candy windows'
own round frame (``CandyChrome``, no maximize), 兔白 when her pictures are there, modal, Esc
cancels, and a style sheet of its own so it looks the same wherever it opens.

The interface zoom (2026-12-10). A window is built with its fonts and margins still at 100 %: the
zoom pass scales them when the window is shown (``ui_zoom.window_shown``, from the theme manager's
Show hook). So the window fits itself twice: once when built, and again in ``showEvent``, which runs
right after that pass, from what its content measures then. The frame's width is this class's own
(``uiZoomOwnSize``): the pass used to take the ``px(WIDTH)`` written while building for a 100 % size
and scale it a second time (750 px became 1125 at 150 %).
"""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QDialog, QLabel, QLayout, QWidget

from .candy_chrome import CandyChrome


def _screen_width(dialog: QWidget) -> int:
    """The free width of the screen ``dialog`` opens on (its parent's, when it has one)."""
    parent = dialog.parentWidget()
    screen = (parent.window() if parent is not None else dialog).screen() or QGuiApplication.primaryScreen()
    return screen.availableGeometry().width() if screen is not None else (1 << 24) - 1


class CandyPrompt(QDialog):
    WIDTH = 520
    # Optional: a function giving the frame's width in px, for a window as wide as its content needs
    # (``local_models/removal_prompts``). Called at every fit, so it measures the content as it is then.
    fit_width = None

    def __init__(self, parent, *, object_name: str, title: str, icon: str):
        super().__init__(parent)
        self.setObjectName(object_name)
        self.setModal(True)
        self.chrome = CandyChrome(self, title, icon, maximizable=False)
        self.chrome.root.setProperty('uiZoomOwnSize', True)     # finish_layout sets it, at the zoom
        self.body = self.chrome.layout
        self.body.setContentsMargins(24, 2, 24, 20)
        self.body.setSpacing(8)
        self._zoom_refit = QTimer(self)                          # a zoom step while the window is open
        self._zoom_refit.setSingleShot(True)
        self._zoom_refit.setInterval(0)
        self._zoom_refit.timeout.connect(self._fit_after_zoom)
        self.restyle()

    def restyle(self):
        from ..design.candy_prompt_qss import build_candy_prompt_qss
        from ..design.theme_manager import theme_definition, theme_key
        self.setStyleSheet(build_candy_prompt_qss('QDialog#' + self.objectName(), theme_definition(theme_key())))

    def room_on_screen(self) -> int:
        """px the frame may be wide: the screen's free width less the shadow either side."""
        return max(1, _screen_width(self) - 2 * self.chrome.window.margin())

    def remeasure(self):
        """Forget every cached size in the window. Qt passes a changed size up one parent per turn of
        the event loop; a fit wants the sizes now (while building, in ``showEvent``, in a click)."""
        for child in self.findChildren(QWidget):
            child.updateGeometry()
        for layout in self.findChildren(QLayout):
            layout.invalidate()

    def finish_layout(self):
        """Fix the width (plus the frame's shadow) and let the height follow the content. Called when
        the window is built and whenever its content changed size since: a list opened, the zoom pass."""
        from .ui_zoom import px
        largest = (1 << 24) - 1                      # QWIDGETSIZE_MAX
        self.remeasure()
        width = self.fit_width() if callable(self.fit_width) else px(self.WIDTH)
        self.chrome.root.setFixedWidth(max(1, min(int(width), self.room_on_screen())))
        self.remeasure()
        self.setMinimumSize(0, 0)
        self.setMaximumSize(largest, largest)
        self.adjustSize()
        self.setFixedSize(self.sizeHint())

    def showEvent(self, event):  # noqa: N802 - Qt override
        # The zoom pass has just run (the application's Show hook comes before this): fit again, and
        # stay centred where Qt put the window for the size it had before.
        self._zoom_refit.stop()
        size, centre = self.size(), self.frameGeometry().center()
        self.finish_layout()
        if self.size() != size:
            self._centre_on(centre)
        super().showEvent(event)

    def apply_ui_zoom(self, _factor):
        """``ui_zoom.apply_to`` is scaling this window (its children come after this call)."""
        self._zoom_refit.start()

    def _fit_after_zoom(self):
        if self.isVisible():
            self.finish_layout()

    def _centre_on(self, centre):
        frame = self.frameGeometry()
        frame.moveCenter(centre)
        parent = self.parentWidget()
        screen = (parent.window() if parent is not None else self).screen() or QGuiApplication.primaryScreen()
        if screen is not None:
            area = screen.availableGeometry()
            frame.moveLeft(max(area.left(), min(frame.left(), area.right() - frame.width() + 1)))
            frame.moveTop(max(area.top(), min(frame.top(), area.bottom() - frame.height() + 1)))
        moved = self.testAttribute(Qt.WidgetAttribute.WA_Moved)
        self.move(frame.topLeft())
        self.setAttribute(Qt.WidgetAttribute.WA_Moved, moved)    # not a place the user chose

    def bunny(self, height: int, mood: str = '') -> QWidget | None:
        """兔白 (swinging gently), or None when her pictures are missing."""
        from . import ui_zoom
        try:
            from ..design.bunny_mascot import BunnyMascot
            mascot = BunnyMascot(self, height=ui_zoom.px(height), motion='swing')
        except Exception:  # noqa: BLE001 - no pictures: no bunny
            return None
        if not mascot.available:
            mascot.deleteLater()
            return None
        mascot.setProperty('uiZoomOwnSize', True)                # drawn at the zoom already: px(height) above
        mascot.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        if mood:
            mascot.set_mood(mood)
        return mascot

    @staticmethod
    def label(text: str, name: str, *, wrap: bool = False) -> QLabel:
        label = QLabel(text)
        label.setObjectName(name)
        label.setWordWrap(wrap)
        label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        return label

    def icon_label(self, icon: str, color: str, size: int, name: str = 'candyIcon') -> QLabel:
        from ..design.themed_icons import cached_icon_pixmap
        from .ui_zoom import px, set_size
        label = QLabel()
        label.setObjectName(name)
        label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        ratio = self.devicePixelRatioF() or 1.0
        # The picture at the zoom, in a box of the same size (it used to be a 100 % picture in a box
        # the zoom pass had grown around it).
        pixmap = cached_icon_pixmap(icon, color, QSize(px(size), px(size)), device_pixel_ratio=ratio)
        label.setPixmap(pixmap)
        set_size(label, fixed_w=size, fixed_h=size)
        return label

    def keyPressEvent(self, event):  # noqa: N802 - Qt override
        if event.key() == Qt.Key.Key_Escape:
            self.reject()
            return
        super().keyPressEvent(event)


__all__ = ['CandyPrompt']
