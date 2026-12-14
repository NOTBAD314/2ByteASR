"""Puppet actions for the current selection, also in the compact new-layer menu."""
from ..design.studio_theme import create_studio_menu
from ..i18n import tr
from . import puppet_entry


def activate(page, clip_id, attempt=0):
    from PySide6.QtCore import QTimer
    from shiboken6 import isValid
    if not isValid(page) or page.project is None:
        return
    found = puppet_entry.located(page.project, clip_id)
    if not found or 'puppet' not in found[1].effects:
        return
    if not attempt:
        page._video_clip_selected(found[0].id, clip_id)
    elif page.timeline.selected_video_clip_id != clip_id:
        return
    card = page.puppet_card
    card.refresh()
    if card.ready:
        card.open_rig()
        card.editor.set_tool('position')
    elif attempt < 40:
        QTimer.singleShot(40, lambda: activate(page, clip_id, attempt+1))


def choose(page, action='pin'):
    _, clip = page._selected_video_clip()
    found = puppet_entry.located(page.project, clip.id) if clip else None
    if not found or (found[2].video_metadata or {}).get('generator'):
        page._show_studio_hint(tr('请先选中一段图片或视频'))
        return
    why = puppet_entry.refusal(page.project, found[0], found[2])
    if why:
        page._show_studio_hint(why)
    elif action != 'pin':
        from .puppet_decompose import open_dialog
        open_dialog(page, clip.id, auto_rig=action == 'rig')
    elif 'puppet' in clip.effects:
        activate(page, clip.id)
    else:
        puppet_entry.open_entry(page, clip.id)


def fill(page, menu):
    if puppet_entry.entry_visible():
        menu.addSeparator()
        for label, action in (('木偶图钉', 'pin'), ('AI 抠图拆层', 'split'), ('AI 自动绑骨 + 摆动链', 'rig')):
            menu.addAction(tr(label), lambda checked=False, way=action: choose(page, way))
        puppet_entry.add_import(page, menu)


def build(page):
    from ..design.tool_menu import set_hold_menu
    button = page._tool_button('fa5s.thumbtack', '木偶图钉 · 长按选择拆层、绑骨或导入角色', None)
    button.setProperty('puppetPinTool', True)
    menu = create_studio_menu(button)

    def prepare():
        menu.clear()
        fill(page, menu)
    set_hold_menu(button, menu, prepare, lambda: choose(page))
    return button
