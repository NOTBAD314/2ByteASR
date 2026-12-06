"""Right-click on the selected clip in the main canvas: 适应画布 / 铺满画布 (2026-12-05).

The 视频 page used to carry three 适配 buttons (完整显示 / 填满画布 / 拉伸) that the user could not
tell apart. They left the page; fitting is now a right-click on the picture. Both entries reset
position, scale, rotation and anchor and set the fit mode, as one undo step, through the page's
existing ``video_fit_mode`` + ``_video_fit_mode_committed`` route.
"""
from __future__ import annotations

FITS = (('适应画布', 'contain', '整个画面放进画布，可能留边'),
        ('铺满画布', 'cover', '画面铺满画布，多出的部分裁掉'))


def fit_menu(page, parent=None):
    from ..design.studio_theme import create_studio_menu
    menu = create_studio_menu(parent or page.video_compositor)
    for label, mode, tip in FITS:
        action = menu.addAction(label)
        action.setData(mode)
        action.setToolTip(tip)
        action.setStatusTip(tip)
    menu.setToolTipsVisible(True)
    return menu


def apply_fit(page, mode: str) -> bool:
    combo = getattr(page, 'video_fit_mode', None)
    if combo is None or combo.findData(mode) < 0:
        return False
    combo.setCurrentIndex(combo.findData(mode))
    page._video_fit_mode_committed()
    return True


def show_fit_menu(page, global_pos) -> None:
    chosen = fit_menu(page).exec(global_pos)
    if chosen is not None:
        apply_fit(page, chosen.data())


def install(page) -> None:
    page.video_compositor.context_menu_requested.connect(lambda pos: show_fit_menu(page, pos))
