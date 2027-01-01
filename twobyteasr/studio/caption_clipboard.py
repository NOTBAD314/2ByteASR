"""Object clipboard shortcuts; text controls retain their native key handling.

Windows lends its clipboard to one program at a time. While another one has it open (Remote Desktop, a list of
copied things) a copy fails, and Qt has thrown away what we put there before: the caption formats are still named,
with nothing behind them. So Ctrl+V did nothing and nobody said why (2026-12-30). What was copied last is
therefore also kept on the page (``put_captions``), and is offered again until the clipboard takes it.
"""
import ctypes
import json
import os
from types import SimpleNamespace

from PySide6.QtCore import QMimeData, QEvent, QTimer
from PySide6.QtGui import QGuiApplication, QKeySequence, QKeyEvent
from PySide6.QtWidgets import QApplication

from ..i18n import tr
from ..storage.half_characters import loads, whole

MIME = 'application/x-2byteasr-caption-objects+json'


def _user32():
    """Windows' clipboard calls; None where Qt's clipboard is not the one of Windows."""
    return ctypes.windll.user32 if os.name == 'nt' and QGuiApplication.platformName() == 'windows' else None


def _changes():
    """How often the clipboard has changed, as Windows counts it; None when nobody can say."""
    user32 = _user32()
    return user32.GetClipboardSequenceNumber() or None if user32 else None


def _captions_in(mime):
    return bytes(mime.data(MIME)) if mime is not None and mime.hasFormat(MIME) else b''


def put_captions(page, raw, text=''):
    """Captions as the clipboard carries them, for this page and for other programs (``text``)."""
    page._copied_captions = held = SimpleNamespace(raw=raw, text=text, changes=None)
    if not _offer(held):
        _offer_later(page, held)


def _offer(held):
    mime = QMimeData()
    mime.setData(MIME, held.raw)
    if held.text:
        mime.setText(held.text)
    clipboard = QApplication.clipboard()
    clipboard.setMimeData(mime)
    held.changes = _changes()
    held.pending = _captions_in(clipboard.mimeData()) != held.raw
    return not held.pending


def _offer_later(page, held, tries=50):
    """Ask every 100 ms whether the clipboard is free. Setting it without asking stops the page 0.2 s each time."""
    def again():
        user32 = _user32()
        if user32 is None or page._copied_captions is not held or held.changes != _changes():
            return      # something else was copied meanwhile
        if user32.OpenClipboard(None):
            user32.CloseClipboard()
            if _offer(held):
                return
        if tries:
            _offer_later(page, held, tries - 1)
        else:
            page.save_state.setText(tr('剪贴板被其他程序占用，字幕只能在兔白里粘贴'))
    QTimer.singleShot(100, page, again)


def _copied_last(page):
    """The captions Ctrl+V means; empty when something else has been copied since."""
    held = getattr(page, '_copied_captions', None)
    if held is not None and held.changes is not None and held.changes == _changes():
        return held.raw     # nothing has been copied since, whether or not the clipboard took these
    mime = QApplication.clipboard().mimeData()
    raw = _captions_in(mime)
    if raw or held is None or mime is None:
        return raw
    # An unsuccessful Windows offer can leave our format named but empty.
    # Text alone carries no object identity, even when every character matches.
    if getattr(held, 'pending', False) and mime.hasFormat(MIME) and not mime.text():
        return held.raw
    return b''


def _say_replaced(page):
    """Ctrl+V found neither clips nor captions, though captions were copied here before."""
    from ..media.link_choices import find_video_link
    if (getattr(page, '_copied_captions', None) is not None and page.timeline.active_subtitle_layer != 'translation'
            and not find_video_link(QApplication.clipboard().text())):
        page.save_state.setText(tr('请重新复制字幕：剪贴板里已是别的内容'))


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
    put_captions(page, json.dumps(payload, ensure_ascii=False).encode('utf8'),
                 '\n\n'.join(row['cue']['text'] for row in payload['rows']))
    if getattr(page, 'save_state', None) is not None:
        page.save_state.setText(tr('已复制 {count} 条字幕，在播放头处按 Ctrl+V 粘贴', count=len(payload['rows'])))
    return True


def refused_by_a_lock(page, command):
    """A locked track takes no copy in; the page then says which one."""
    from ..timeline.caption_locks import command_blocked
    if not command_blocked(page.project, command, page):
        return False
    page.save_state.setText(tr('轨道已锁定，请先解锁'))
    return True


def paste_captions(page):
    if not page.project:
        return False
    raw = _copied_last(page)
    if not raw:
        return False
    from .nested_sequence_ui import captions_belong_to_parent
    if captions_belong_to_parent(page):
        return True
    try:
        payload = loads(raw)
        from ..timeline.caption_copy_command import PasteCaptionsCommand
        command = PasteCaptionsCommand(page.project, payload, page.timeline.playhead_ms,
                                       changed=getattr(page, '_changed', None))
    except (ValueError, TypeError, KeyError) as exc:
        page.save_state.setText(str(exc))
        return True
    if refused_by_a_lock(page, command):
        return True
    page.timeline.set_subtitle_layer('original')
    outcome = command.outcome
    page.undo_stack.push(command)
    if not outcome['applied']:
        page.save_state.setText(str(outcome['error'] or '字幕复制未提交'))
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
        if event.isAutoRepeat():
            return True     # the key is still down: once is enough
        if copy_media(page, cut=cut):
            return True
        if cut:
            return False
        from . import clip_attributes_ui
        return not page._editing_has_focus() and (clip_attributes_ui.copy_selected(page) or clip_attributes_ui.copy_captions(page))
    if event.matches(QKeySequence.StandardKey.Paste):
        if page._editing_has_focus() or getattr(page, '_studio_ime_composing', False):
            return False
        if event.isAutoRepeat():
            return True
        from .media_clipboard import paste_media
        if paste_media(page) or paste_captions(page):
            return True
        _say_replaced(page)
    return False


def handle_sequence(page, sequence):
    keys = QKeySequence(sequence)
    if keys.count() != 1:
        return False
    key = keys[0]
    return handle_key(page, QKeyEvent(QEvent.KeyPress, key.key(), key.keyboardModifiers()))
