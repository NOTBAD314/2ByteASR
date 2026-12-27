"""Object clipboard shortcuts; text controls retain their native key handling."""
import json

from PySide6.QtCore import QMimeData, QEvent
from PySide6.QtGui import QKeySequence, QKeyEvent
from PySide6.QtWidgets import QApplication

from ..storage.half_characters import loads, whole

MIME = 'application/x-2byteasr-caption-objects+json'


def copy_captions(page):
    if not page.project:
        return False
    from ..timeline.caption_copy_command import capture_captions
    timeline = page.timeline
    layer = timeline.active_subtitle_layer
    ids = timeline.translation_selected_ids if layer == 'translation' else page.selected_cue_ids()
    payload = whole(capture_captions(page.project, ids, layer=layer))
    if not payload['rows']:
        return False
    mime = QMimeData()
    mime.setData(MIME, json.dumps(payload, ensure_ascii=False).encode('utf8'))
    mime.setText('\n\n'.join(row['cue']['text'] for row in payload['rows']))
    QApplication.clipboard().setMimeData(mime)
    return True


def paste_captions(page):
    if not page.project:
        return False
    mime = QApplication.clipboard().mimeData()
    if mime is None or not mime.hasFormat(MIME):
        return False
    from .nested_sequence_ui import captions_belong_to_parent
    if captions_belong_to_parent(page):
        return True
    try:
        payload = loads(bytes(mime.data(MIME)))
        from ..timeline.caption_copy_command import PasteCaptionsCommand
        command = PasteCaptionsCommand(page.project, payload, page.timeline.playhead_ms,
                                       changed=getattr(page, '_changed', None))
    except (ValueError, TypeError, KeyError) as exc:
        page.save_state.setText(str(exc))
        return True
    page.timeline.set_subtitle_layer('original')
    outcome = command.outcome
    page.undo_stack.push(command)
    if not outcome['applied']:
        page.save_state.setText(outcome['error'] or '字幕复制未提交')
        return True
    page.timeline._publish_clip_selection(command.copied_selection)
    return True


def ripple_binding(page, event):
    # Windows also maps Shift+Delete to StandardKey.Cut. Both native MSG
    # and Qt dispatch consult the clipboard before Studio's command table.
    from .shortcut_registry import normalize
    key = normalize(QKeySequence(event.keyCombination()).toString(QKeySequence.PortableText))
    return getattr(page, '_shortcut_lookup', {}).get(key) == 'ripple_delete'


def handle_key(page, event):
    if event.matches(QKeySequence.StandardKey.Cut) or event.matches(QKeySequence.StandardKey.Copy):
        if page._editing_has_focus() or getattr(page, '_studio_ime_composing', False):
            return False
        from .media_clipboard import copy_media
        cut = event.matches(QKeySequence.StandardKey.Cut)
        if ripple_binding(page, event):
            return False
        if copy_media(page, cut=cut):
            return True
        if cut:
            return False
        from . import clip_attributes_ui
        return not page._editing_has_focus() and (clip_attributes_ui.copy_selected(page) or clip_attributes_ui.copy_captions(page))
    if event.matches(QKeySequence.StandardKey.Paste):
        if page._editing_has_focus() or getattr(page, '_studio_ime_composing', False):
            return False
        from .media_clipboard import paste_media
        return paste_media(page) or paste_captions(page)
    return False


def handle_sequence(page, sequence):
    keys = QKeySequence(sequence)
    if keys.count() != 1:
        return False
    key = keys[0]
    return handle_key(page, QKeyEvent(QEvent.KeyPress, key.key(), key.keyboardModifiers()))
