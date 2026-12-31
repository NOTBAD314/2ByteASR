"""Only configured workspaces offer the real proxy menu. Changing width must not hide its actions."""
from types import SimpleNamespace

from PySide6.QtWidgets import QApplication, QComboBox, QMenu, QToolButton, QWidget
from twobyteasr.studio.preview_foot_bar import PreviewFootBar
from twobyteasr.studio.toolbar_more_menu import fill_picture_menu


def test_configured_proxy_survives_toolbar_layout_and_stays_reachable_when_folded():
    app = QApplication.instance() or QApplication([])
    host = QWidget()
    scale = QComboBox()
    scale.setFixedWidth(110)
    button = QToolButton(host)
    button.setText('代理')
    button.hide()
    popup = QMenu(button)
    button.setMenu(popup)
    called = []
    popup.addAction('优先建立当前区段', lambda: called.append('fast'))
    page = SimpleNamespace(preview_scale_box=scale, proxy_preview=SimpleNamespace(button=button, menu=popup))
    foot = PreviewFootBar(page, host)
    foot.resize(850, 36)
    foot.fill()
    host.show()
    try:
        app.processEvents()
        assert button.isVisible() and button.parentWidget() is foot and button.menu() is popup
        foot.resize(142, 36)
        foot.refit()
        app.processEvents()
        assert button.isHidden() and foot.fold_button.isVisible()
        overflow = QMenu(host)
        fill_picture_menu(page, overflow)
        nested = next(a.menu() for a in overflow.actions() if a.menu() is popup)
        nested.actions()[0].trigger()
        assert called == ['fast']
        foot.resize(850, 36)
        foot.refit()
        app.processEvents()
        assert button.isVisible() and foot.fold_button.isHidden()
        fill_picture_menu(page, overflow)
        assert not any(a.menu() is popup for a in overflow.actions())
        fill_picture_menu(page, overflow, whole=True)
        assert sum(a.menu() is popup for a in overflow.actions()) == 1
    finally:
        host.close()
        app.processEvents()


def test_unconfigured_page_keeps_normal_controls_and_no_proxy():
    app = QApplication.instance() or QApplication([])
    page = SimpleNamespace()
    foot = PreviewFootBar(page)
    foot.fill()
    menu = QMenu()
    fill_picture_menu(page, menu, whole=True)
    assert not menu.actions() and foot.fold_button is None
    foot.close()
    app.processEvents()
