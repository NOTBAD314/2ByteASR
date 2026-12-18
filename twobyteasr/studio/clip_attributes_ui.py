"""右键「复制」 and 「粘贴属性…」 (2026-12-16, user: as in Premiere, choosing which attributes).

Copying remembers what the clip or the caption looks like now, so it may be changed or deleted afterwards. The
dialog ticks what the copied one really has; everything lands on all chosen clips or captions as one undo step.
"""
from __future__ import annotations

from PySide6.QtWidgets import QCheckBox, QLabel, QPushButton, QVBoxLayout, QWidget

from ..design.main_ui_dialogs import DialogSurface, SpringDialog
from ..design.presentation import button_role
from ..design.studio_theme import apply_secondary_surface_theme
from ..i18n import bind_text, tr

CLIP, CAPTION = 'clip', 'caption'


def _groups(kind):
    if kind == CLIP:
        from ..timeline.clip_attributes import GROUPS
        return tuple((row[0], row[1]) for row in GROUPS)
    from ..caption_style.caption_attributes import GROUPS
    return GROUPS


def key_of(page, command):
    """The command's key for a menu entry, empty when it has none."""
    return page._shortcut_key_text(command) if page._shortcut_values.get(command) else ''


def copied(page, kind):
    """What was copied last, when it is of this kind."""
    held = getattr(page, '_copied_attributes', None)
    return held[1] if held is not None and held[0] == kind else None


def copy_clip(page, clip_id=''):
    """Remember this video clip (the selected one without an id), and put it on the clipboard as before."""
    from ..timeline.clip_attributes import capture
    from .clipboard_history import copy_clip as to_clipboard
    if page.project is None:
        return False
    if not clip_id:
        _, clip = page._selected_video_clip()
        clip_id = clip.id if clip is not None else ''
    held = capture(page.project, clip_id) if clip_id else None
    if held is None:
        return False
    if page.timeline.selected_video_clip_id == clip_id:
        to_clipboard(page)
    page._copied_attributes = CLIP, held
    page._show_studio_hint(str(tr('已复制「{name}」。选中别的片段，右键「粘贴属性…」或按 {key}。', name=_short(held.name),
                                  key=key_of(page, 'paste_attributes') or '—')))
    return True


def copy_captions(page):
    from .caption_clipboard import copy_captions as to_clipboard
    if not to_clipboard(page):
        return False
    return remember_caption(page)


def remember_caption(page):
    from ..caption_style.caption_attributes import capture_caption
    ids = page.selected_cue_ids()
    held = capture_caption(page.project, page.selected_cue_id if page.selected_cue_id in ids else ids[0]) if ids else None
    if held is not None:
        page._copied_attributes = CAPTION, held
    return True


def _short(text, limit=18):
    text = ' '.join(str(text).split())
    return text if len(text) <= limit else text[:limit-1] + '…'


class PasteAttributesDialog(SpringDialog):
    def __init__(self, page, kind, held, ids):
        super().__init__(page, backdrop=False)
        self.kind = kind
        self.setObjectName('pasteAttributes')
        bind_text(self, '粘贴属性', property='windowTitle')
        apply_secondary_surface_theme(self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        surface = DialogSurface(self, title=str(tr('粘贴属性')), close_callback=self.reject)
        layout.addWidget(surface)
        where = tr('从「{name}」贴到 {count} 个片段', name=_short(held.name), count=len(ids)) if kind == CLIP else \
            tr('从「{name}」贴到 {count} 条字幕', name=_short(held.name), count=len(ids))
        note = QLabel(str(where))
        note.setObjectName('settingsDescription')
        note.setWordWrap(True)
        surface.body_layout.addWidget(note)
        rows = QWidget()
        column = QVBoxLayout(rows)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(6)
        self.boxes = {}
        on = set(held.groups) - ({'place'} if kind == CAPTION else set())      # where a line stands is its own, as with Ctrl+Shift+V
        for key, words in _groups(kind):
            box = QCheckBox()
            bind_text(box, words)
            box.setChecked(key in on)
            box.setMinimumHeight(30)
            column.addWidget(box)
            box.toggled.connect(self._changed)
            self.boxes[key] = box
        surface.body_layout.addWidget(rows)
        if kind == CLIP and len(on) < len(self.boxes):
            hint = QLabel()
            hint.setObjectName('settingsDescription')
            hint.setWordWrap(True)
            bind_text(hint, '没勾的几项原片段没改过，勾上会把目标恢复成默认。')
            surface.body_layout.addWidget(hint)
        surface.body_layout.addStretch(1)
        self.all_button = button_role(QPushButton(), 'secondary')
        self.all_button.clicked.connect(self._toggle_all)
        self.all_button.setAutoDefault(False)
        cancel = button_role(QPushButton(str(tr('取消'))), 'secondary')
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        self.paste_button = button_role(QPushButton(str(tr('粘贴'))), 'primary')
        self.paste_button.setDefault(True)
        self.paste_button.clicked.connect(self.accept)
        surface.footer_layout.addWidget(self.all_button)
        surface.footer_layout.addStretch(1)
        surface.footer_layout.addWidget(cancel)
        surface.footer_layout.addWidget(self.paste_button)
        self._changed()
        self.setMinimumWidth(460)
        self.adjustSize()

    def chosen(self):
        return {key for key, box in self.boxes.items() if box.isChecked()}

    def _toggle_all(self):
        on = len(self.chosen()) < len(self.boxes)
        for box in self.boxes.values():
            box.setChecked(on)

    def _changed(self, _on=False):
        self.paste_button.setEnabled(bool(self.chosen()))
        self.all_button.setText(str(tr('全部取消' if len(self.chosen()) == len(self.boxes) else '全选')))


def _targets(page, kind, ids):
    if ids:
        return [item for item in ids]
    return sorted(page.timeline.clip_selection().video_ids) if kind == CLIP else list(page.selected_cue_ids())


def paste(page, ids=(), kind=None, groups=None):
    """Ask which attributes and apply them. ``groups`` skips the question (tests and the quick search)."""
    held = getattr(page, '_copied_attributes', None)
    if page.project is None:
        return False
    if held is None or kind is not None and held[0] != kind:
        page._show_studio_hint(str(tr('先在一个片段或字幕上右键「复制」，再到别的上面粘贴属性')))
        return False
    kind, what = held
    ids = _targets(page, kind, ids)
    if not ids:
        page._show_studio_hint(str(tr('先选中要贴上属性的片段' if kind == CLIP else '先选中要贴上属性的字幕')))
        return False
    if groups is None:
        dialog = PasteAttributesDialog(page, kind, what, ids)
        agreed, groups = dialog.exec(), dialog.chosen()
        dialog.deleteLater()
        if not agreed:
            return False
    try:
        if kind == CLIP:
            from ..timeline.clip_attributes import paste_command
            command = paste_command(page.project, what, groups, ids)
            count = len(command.clip_ids)
        else:
            from ..caption_style.caption_attributes import paste_caption_command
            command = paste_caption_command(page.project, what, groups, ids, changed=page._changed)
            count = len(ids)
    except ValueError as error:
        page._show_studio_hint(str(tr(str(error))))
        return False
    page.undo_stack.push(command)
    text = tr('已把属性贴到 {count} 个片段', count=count) if kind == CLIP else tr('已把属性贴到 {count} 条字幕', count=count)
    if kind == CLIP and count < len(ids):
        text = f"{text}{tr('；{count} 个在锁定的轨道上，没有动', count=len(ids)-count)}"
    page._show_studio_hint(str(text))
    return True


def _add(page, menu, kind, copy, ids):
    menu.addAction(str(tr('复制')) + '    Ctrl+C', copy)
    key = key_of(page, 'paste_attributes')
    action = menu.addAction(str(tr('粘贴属性…')) + (f'    {key}' if key else ''), lambda: paste(page, ids, kind))
    action.setEnabled(copied(page, kind) is not None)
    return action


def add_clip_menu(page, menu, clip_id, chosen):
    """``chosen``: (video clip ids, caption ids) as they were before the menu selected the clicked clip."""
    ids = sorted(chosen[0]) if clip_id in chosen[0] else [clip_id]
    _add(page, menu, CLIP, lambda: copy_clip(page, clip_id), ids)
    menu.addSeparator()


def add_caption_menu(page, menu):
    _add(page, menu, CAPTION, lambda: copy_captions(page), list(page.selected_cue_ids()))
    menu.addSeparator()


def copy_selected(page):
    """Ctrl+C on the timeline: a chosen clip when no caption is chosen with it, else the captions."""
    selection = page.timeline.clip_selection()
    if selection.video_ids and not selection.cue_ids:
        return copy_clip(page)
    return False
