"""Small pictures of the puppet for the card, the tools on the picture and the timeline: her faces, and how she stands now.

``of(page)`` gives the page's one. ``face(expression, height)`` and ``now(height)`` hand back what is there already (or
None) and have it drawn when it is not, or not that of the present puppet; ``drawn`` tells when one has come. A face is
kept, by the document and what the expression says; of ``now`` only the last.

They are drawn by the preview's own painter (``puppet/picture.py``), on a thread that asks for one after the other and
only while the painter is ready, so the picture on the canvas never waits for more than one of these, a few ms each.
Nothing sways in them: working out the swaying up to a late moment would take the painter long.
"""
from __future__ import annotations

import json
import threading
from collections import OrderedDict

import numpy as np
from PySide6.QtCore import QObject, QRect, Qt, Signal
from PySide6.QtGui import QImage

from ..playback.puppet_layer import KEY
from . import puppet_session

KEPT = 64                               # faces
FINER = 2                               # a small picture is drawn this many times as large and made smaller, or it is jagged
WAIT_S, TRIES = .2, 150                 # how often, and how many times, it looks whether the painter is ready


def of(page) -> PuppetPictures:
    found = getattr(page, '_puppet_pictures', None)
    if found is None:
        found = page._puppet_pictures = PuppetPictures(page)
    return found


class _Queue:
    """What is wanted, a slot's latest only, and the thread that has it drawn. Outlives the page, if only by a picture."""

    def __init__(self, tell):
        self.tell, self.wanted, self.lock = tell, OrderedDict(), threading.Lock()
        self.working = self.closed = False

    def ask(self, slot, what, record, ms, size):
        """``what`` comes back with the picture."""
        with self.lock:
            self.wanted.pop(slot, None)
            self.wanted[slot] = what, record, ms, size
            if self.working or self.closed:
                return
            self.working = True
        threading.Thread(target=self._work, name='puppet-pictures', daemon=True).start()

    def _next(self):
        with self.lock:
            if self.closed or not self.wanted:
                self.working = False
                return None
            return self.wanted.popitem(last=False)

    def _still(self, slot):
        """Whether nothing newer is wanted in its place."""
        with self.lock:
            return slot not in self.wanted

    def _work(self):
        from ..puppet import picture
        while (found := self._next()) is not None:
            slot, (what, record, ms, (width, height)) = found
            blank = pixels = picture.size_only(height, width)
            refused = 0
            for _try in range(TRIES):       # a painter that is being started hands the first ones back
                if self.closed or pixels is not blank or refused > 2 or not self._still(slot):
                    break
                state = picture.lane_state('preview')
                if state in ('ready', 'idle'):
                    refused += state == 'ready'
                    pixels = picture.puppet_picture(blank, {KEY: record}, ms, cancelled=lambda: self.closed)
                if pixels is blank:
                    threading.Event().wait(WAIT_S)
            image = None
            if pixels is not blank:
                pixels = np.ascontiguousarray(pixels)
                image = QImage(pixels.data, width, height, 4 * width, QImage.Format.Format_ARGB32).copy()
            if not self.closed:
                self.tell((slot[0], what), image)


class PuppetPictures(QObject):
    drawn = Signal()                    # another picture is there
    _came = Signal(object, object)      # from the thread

    def __init__(self, page):
        super().__init__(page)
        self.session = puppet_session.of(page)
        self._faces, self._asked = OrderedDict(), set()     # (document sha, what is said, height) -> the picture
        self._now = self._now_asked = None                  # (what it shows, the picture); what was asked for last
        self._came.connect(self._take)
        queue = self._queue = _Queue(self._came.emit)
        self.destroyed.connect(lambda: setattr(queue, 'closed', True))

    # ---- asking
    def face(self, expression: str | None, height: int, values: dict | None = None, *, whose=None) -> QImage | None:
        """Her face with one of the document's expressions (None: the plain one), or with an act's ``values``, about
        ``height`` px high. ``whose``: (document, record) of a puppet that is not the chosen clip's."""
        from ..puppet import acts, anatomy
        document, record = (self.session.document(), self.session.record()) if whose is None else whose
        if document is None:
            return None
        said = acts.values_of(document, {'expression': expression, 'values': values or {}})
        key = record['doc'], json.dumps(said, sort_keys=True), int(height)
        if key in self._faces:
            self._faces.move_to_end(key)
            return self._faces[key]
        box = anatomy.face_box(document)
        if box is None or key in self._asked:
            return None
        self._asked.add(key)
        stage = document['stage']
        whole = min(2000, round(FINER * height * stage['height'] / max(1., box[3] - box[1])))
        # Keys, so that she neither blinks nor breathes in it: the same picture every time.
        still = {f'param:{item["id"]}': [[0, item['default'], 'linear']] for item in document.get('parameters') or ()}
        act = {'id': 'a', 'start_ms': 0, 'end_ms': 1000, 'strength': 1., 'values': said}
        self._queue.ask(('face', key), (key, self._part(document, box)), {
            'id': record['id'], 'doc': record['doc'], 'keys': still, 'acts': [act], **self._unswaying(document)}, 0,
            self._size(document, whole))
        return None

    def now(self, height: int) -> tuple[QImage | None, bool]:
        """(how the whole stage looks at the playhead, or a moment ago, about ``height`` px high; whether it is that)."""
        session = self.session
        document, shown = session.document(), session.shown()
        if document is None:
            return None, False
        ms = session.source_ms()
        have, asked = self._now, self._now_asked
        fresh = have is not None and have[0][0] is shown and have[0][1:] == (ms, int(height))
        if not fresh and not (asked is not None and asked[0] is shown and asked[1:] == (ms, int(height))):
            self._now_asked = shown, ms, int(height)
            self._queue.ask(('now',), self._now_asked, {**shown, **self._unswaying(document)}, ms,
                            self._size(document, min(2000, FINER * height)))
        return (have[1] if have is not None and have[0][0]['doc'] == shown['doc'] else None), fresh

    @staticmethod
    def _unswaying(document) -> dict:
        return {'baked': [chain['id'] for chain in document.get('chains') or ()]}

    @staticmethod
    def _size(document, height) -> tuple[int, int]:
        stage = document['stage']
        return max(1, round(height * stage['width'] / stage['height'])), max(1, int(height))

    @staticmethod
    def _part(document, box) -> tuple:
        """A box of the canvas in fractions of the stage."""
        stage = document['stage']
        return ((box[0] - stage['x']) / stage['width'], (box[1] - stage['y']) / stage['height'],
                (box[2] - stage['x']) / stage['width'], (box[3] - stage['y']) / stage['height'])

    # ---- having them
    def _take(self, slot, image):
        kind, what = slot
        if kind == 'now':
            if image is None:
                self._now_asked = None                      # it may be asked for again
                return
            self._now = what, image.scaledToHeight(what[2], Qt.TransformationMode.SmoothTransformation)
        else:
            key, part = what
            self._asked.discard(key)
            if image is None:
                return
            left, top, right, bottom = (round(value * side) for value, side in zip(
                part, (image.width(), image.height(), image.width(), image.height())))
            face = image.copy(QRect(left, top, max(1, right - left), max(1, bottom - top)))
            self._faces[key] = face.scaledToHeight(key[2], Qt.TransformationMode.SmoothTransformation)
            while len(self._faces) > KEPT:
                self._faces.popitem(last=False)
        self.drawn.emit()
