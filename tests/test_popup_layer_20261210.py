"""Open lists and menus stand off the panel; the blend menu is grouped; bug report #245 (2026-12-10).

User: 「这下拉窗口颜色没跟背景区分 本身要多点区分和更醒目些」 — an open list had the colour of the
card it opened from. Lists and menus now have their own lifted sheet, a visible edge, a shadow and a
marked chosen row in every theme.

#245: ``AttributeError`` in ``popup_corners._RegionKeeper.eventFilter`` (line 87) when a project
opened on Windows 10: the garbage collector had emptied a keeper that Qt still called.
"""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import gc
import sys
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QObject, QPoint
from PySide6.QtWidgets import QApplication, QComboBox, QMenu, QWidget

from twobyteasr.design import combo_popup, popup_corners
from twobyteasr.design.soft_qss import build_soft_popup_qss, popup_tokens, soft_tokens
from twobyteasr.design.ui_theme import THEMES, contrast_ratio


@pytest.fixture(scope='module', autouse=True)
def app():
    return QApplication.instance() or QApplication(sys.argv[:1])


# ---- colours ---------------------------------------------------------------------------------

@pytest.mark.parametrize('key', sorted(THEMES))
def test_an_open_list_stands_off_the_panel_in_every_theme(key):
    theme = THEMES[key]
    lifted, soft = popup_tokens(theme), soft_tokens(theme)
    if theme.is_light:
        # 2026-12-23, on purpose: no longer white (user: menus are big white boxes). A soft ground of the
        # theme's own family, a shade off the panel, with a fine edge.
        assert lifted.sheet != '#ffffff'
        assert contrast_ratio(lifted.sheet, theme.panel) >= 1.05
        assert contrast_ratio(lifted.edge, lifted.sheet) >= 1.6
    else:
        # Before 2026-12-10 the sheet was the card colour itself (ratio 1.0).
        assert contrast_ratio(lifted.sheet, soft.card) >= 1.25
        assert contrast_ratio(lifted.sheet, theme.panel) >= 1.5
        assert contrast_ratio(lifted.edge, lifted.sheet) >= 1.6
    assert contrast_ratio(theme.text, lifted.sheet) >= 4.5
    assert contrast_ratio(lifted.current_text, lifted.current) >= 4.5
    assert contrast_ratio(lifted.hover, lifted.sheet) >= 1.1
    assert lifted.current != lifted.hover


@pytest.mark.parametrize('key', ('plum', 'warm'))
def test_every_popup_sheet_uses_the_lifted_colours(key):
    from twobyteasr.design.control_qss import build_control_qss
    theme = THEMES[key]
    lifted = popup_tokens(theme)
    for sheet in (combo_popup.popup_qss(theme), build_soft_popup_qss(theme), build_control_qss(theme)):
        assert lifted.sheet in sheet and lifted.edge in sheet
    menus = build_soft_popup_qss(theme)
    assert 'QMenu::indicator:checked' in menus and 'QMenu#blendModeMenu::item' in menus


# ---- the blend menu --------------------------------------------------------------------------

def _page():
    from twobyteasr.playback.blend_modes import LABELS, MODES
    combo = QComboBox()
    for value in MODES:
        combo.addItem(LABELS[value], value)
    committed = []
    return SimpleNamespace(video_blend_mode=combo, _video_effects_control_committed=lambda: committed.append(
        combo.currentData())), committed


def test_the_blend_menu_shows_the_groups_and_checks_the_mode_in_use():
    from twobyteasr.playback.blend_modes import GROUPS, LABELS
    from twobyteasr.studio.video_motion_list import blend_chip
    page, committed = _page()
    chip = blend_chip(page)
    menu = chip.menu()
    assert menu.objectName() == 'blendModeMenu'
    actions = menu.actions()
    assert sum(action.isSeparator() for action in actions) == len(GROUPS) - 1 == 5
    modes = [action for action in actions if not action.isSeparator()]
    assert [action.data() for action in modes] == [mode for group in GROUPS for mode in group]
    assert [action.text() for action in modes] == [LABELS[action.data()] for action in modes]
    assert all(action.isCheckable() for action in modes)
    assert [action.data() for action in modes if action.isChecked()] == ['normal']
    assert chip.text() == '正常 ▾'
    hue = next(action for action in modes if action.data() == 'hue')
    hue.trigger()
    assert committed == ['hue'] and page.video_blend_mode.currentData() == 'hue'
    assert [action.data() for action in modes if action.isChecked()] == ['hue'] and chip.text() == '色相 ▾'
    # A project opened with an old value: the chip and the check follow the combo.
    page.video_blend_mode.setCurrentIndex(page.video_blend_mode.findData('screen'))
    assert chip.text() == '滤色 ▾' and [action.data() for action in modes if action.isChecked()] == ['screen']
    hue.trigger()
    assert committed == ['hue', 'hue']
    hue.trigger()                                          # already in use: nothing to commit
    assert committed == ['hue', 'hue'] and hue.isChecked()


# ---- the list's shadow ------------------------------------------------------------------------

def test_a_list_keeps_its_place_and_gets_a_soft_shadow_round_it():
    host = QWidget()
    host.resize(400, 300)
    combo = QComboBox(host)
    combo.addItems(['alpha', 'beta', 'gamma', 'delta'])
    combo.move(20, 20)
    host.show()
    combo_popup.prepare_combo(combo)
    combo.showPopup()
    QApplication.processEvents()
    container = combo.view().window()
    combo_popup.place_native_popup(container)
    QApplication.processEvents()
    try:
        from twobyteasr.app.ui_zoom import px
        margin = px(combo_popup.SHADOW)
        assert container.property(combo_popup.SHADOWED)
        frame = container.geometry()
        below = combo.mapToGlobal(QPoint(0, combo.height()))
        # The list (inside the margin) starts under the box and lines up with it, as before the
        # shadow; the window never reaches up over the box.
        assert frame.x() + margin == combo.mapToGlobal(QPoint(0, 0)).x()
        assert frame.y() == below.y() + px(combo_popup.GAP)
        assert frame.width() - 2 * margin >= combo.width()
        picture = container.grab().toImage()
        middle_y = picture.height() // 2
        assert picture.pixelColor(picture.width() // 2, middle_y).alpha() == 255       # the list
        assert 0 < picture.pixelColor(margin - 1, middle_y).alpha() < 255              # shadow, next to it
        assert picture.pixelColor(margin - 1, middle_y).alpha() > picture.pixelColor(1, middle_y).alpha()
        bottom = picture.height() - margin // 2
        assert 0 < picture.pixelColor(picture.width() // 2, bottom).alpha() < 255      # and below it
        assert picture.pixelColor(0, picture.height() - 1).alpha() <= 8                 # fades out
    finally:
        combo.hidePopup()
        host.close()


# ---- #245 ------------------------------------------------------------------------------------

def test_a_rounded_window_keeps_working_after_garbage_collection(monkeypatch):
    """The repro: a combo's list (a window Qt makes) shown, hidden and collected between shows, with
    the Windows 10 rounding on. Before the fix the second show raised AttributeError."""
    errors = []
    monkeypatch.setattr(sys, 'excepthook', lambda *details: errors.append(details))
    monkeypatch.setattr(sys, 'unraisablehook', lambda details: errors.append(details))
    monkeypatch.setenv('TWOBYTEASR_ROUND_REGION', '1')
    monkeypatch.setattr(popup_corners.sys, 'platform', 'win32')
    applied = []
    monkeypatch.setattr(popup_corners._RegionKeeper, 'apply',
                        lambda self, widget: applied.append(widget.metaObject().className()) or True)
    app = QApplication.instance()
    popup_corners.install_rounded_popups(app, '#444444')
    host = QWidget()
    combo = QComboBox(host)
    combo.addItems(['a', 'b', 'c'])
    menu = QMenu(host)
    menu.addAction('one')
    host.show()
    try:
        for _round in range(3):
            combo.showPopup()
            QApplication.processEvents()
            combo.hidePopup()
            menu.popup(QPoint(10, 10))
            QApplication.processEvents()
            menu.hide()
            QApplication.processEvents()
            gc.collect()
        assert errors == []
        container = combo.view().window()
        keepers = [child for child in container.children() if isinstance(child, popup_corners._RegionKeeper)]
        assert len(keepers) == 1, 'one keeper per window, however often it opens'
        assert len([child for child in menu.children() if isinstance(child, popup_corners._RegionKeeper)]) == 1
        combo.showPopup()
        QApplication.processEvents()
        before = len(applied)
        container.resize(container.width() + 7, container.height())      # the keeper's own filter
        QApplication.processEvents()
        assert len(applied) > before, 'the keeper still follows the window after a collection'
        combo.hidePopup()
        assert errors == []
    finally:
        host.close()
    # A destroyed window lets go of its keeper.
    import shiboken6
    key = shiboken6.getCppPointer(menu)[0]
    assert key in popup_corners._KEEPERS
    menu.setParent(None)
    shiboken6.delete(menu)
    assert key not in popup_corners._KEEPERS
