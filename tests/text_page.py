"""A Studio page with a text layer on it, for the tests of the 「文字」 card and of typing on the picture."""
from __future__ import annotations

import os
from contextlib import contextmanager
from pathlib import Path

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QInputMethodEvent, QKeyEvent, QMouseEvent
from PySide6.QtWidgets import QApplication

from tests import text_kernel
from tests.layer_parity import SIZE
from twobyteasr.playback import text_fonts
from twobyteasr.timeline import content_text as ct

NONE = Qt.KeyboardModifier.NoModifier


def settle(times=6):
    for _ in range(times):
        QApplication.processEvents()


@contextmanager
def text_page(tmp_path, monkeypatch, text='周末爬山记'):
    """A page with a 480 × 270 text layer above the film, selected, its fonts read; (page, card, kernel)."""
    from tests.studio_layers import clip_with, select, studio, write
    from twobyteasr.timeline.media_generators import CreateGeneratorCommand, GeneratorSpec
    kernel = text_kernel.use(monkeypatch)
    with studio(tmp_path, monkeypatch) as page:
        before = {clip.id for track in page.project.video_tracks for clip in track.clips}
        page.undo_stack.push(CreateGeneratorCommand(page.project, GeneratorSpec('text', width=SIZE[0], height=SIZE[1], duration_ms=4000), 0, ''))
        track, clip = next((track, clip) for track in page.project.video_tracks for clip in track.clips if clip.id not in before)
        layer = ct.new_layer(*SIZE, text)
        clip_id = clip.id
        write(page, lambda project: vars(clip_with(project, clip_id)).update(
            effects=dict(clip_with(project, clip_id).effects, **{ct.KEY: layer})))
        track, clip = next((track, clip) for track in page.project.video_tracks for clip in track.clips if clip.id == clip_id)
        text_fonts._read(ct.fonts_of(layer))        # the page reads fonts on a worker; here they are read before
        card = page.text_card
        select(page, track, clip)
        card.refresh()
        page.undo_stack.clear()
        settle()
        yield page, card, kernel


def doc(card):
    return card.stored_layer()['doc']


def at(card, x, y):
    """Layer pixels → the picture's widget pixels."""
    return card.editor._space().point(x, y)


def between(card, position, line=None):
    """The screen point of the middle of the caret at ``position``."""
    top, foot = card.map().caret(position)
    return at(card, (top[0] + foot[0]) / 2, (top[1] + foot[1]) / 2)


def mouse(page, kind, point, modifiers=NONE, button=Qt.MouseButton.LeftButton):
    scene = page.video_compositor
    held = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseButtonRelease else button
    pressed = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseMove else button
    QApplication.sendEvent(scene, QMouseEvent(kind, QPointF(point), QPointF(scene.mapToGlobal(QPointF(point))), pressed, held, modifiers))


def click(page, point, modifiers=NONE):
    mouse(page, QEvent.Type.MouseButtonPress, point, modifiers)
    mouse(page, QEvent.Type.MouseButtonRelease, point, modifiers)


def double(page, point):
    click(page, point)
    mouse(page, QEvent.Type.MouseButtonDblClick, point)
    mouse(page, QEvent.Type.MouseButtonRelease, point)


def drag(page, start, end, steps=4):
    mouse(page, QEvent.Type.MouseButtonPress, start)
    for step in range(1, steps + 1):
        mouse(page, QEvent.Type.MouseMove, start + (end - start) * (step / steps))
    mouse(page, QEvent.Type.MouseButtonRelease, end)


def key(page, code, modifiers=NONE, text=''):
    """A key as a person presses it (sending the press makes Qt ask for the shortcut first, as it does then)."""
    scene = page.video_compositor
    ask = QKeyEvent(QEvent.Type.KeyPress, code, modifiers, text)
    QApplication.sendEvent(scene, ask)
    QApplication.sendEvent(scene, QKeyEvent(QEvent.Type.KeyRelease, code, modifiers, text))
    return ask.isAccepted()


def letters(page, text):
    for char in text:
        key(page, Qt.Key(ord(char.upper())) if char.isascii() else Qt.Key.Key_unknown, text=char)


def compose(page, unfinished='', commit='', caret=None):
    """An input method's event: ``unfinished`` letters, or ``commit``."""
    marks = [] if caret is None else [QInputMethodEvent.Attribute(QInputMethodEvent.AttributeType.Cursor, caret, 1, None)]
    event = QInputMethodEvent(unfinished, marks)
    if commit:
        event.setCommitString(commit)
    QApplication.sendEvent(page.video_compositor, event)


def shot(widget, name):
    """``widget`` as a PNG in TWOBYTEASR_TEXT_SHOTS, for a person to look at."""
    folder = os.environ.get('TWOBYTEASR_TEXT_SHOTS')
    if folder:
        settle(30)
        Path(folder).mkdir(parents=True, exist_ok=True)
        widget.grab().save(str(Path(folder) / f'{name}.png'))
