"""Real-window walk through the main flow of the puppet tools, by mouse and keyboard events sent to the widgets.

  C:/Users/Tubai2/2ByteASR-dev/.venv-main/Scripts/python.exe -X utf8 scripts/verify_puppet_tools_headed.py --out Z:/2ByteASR/tmp/puppet-animation/headed/tools

Builds the puppet core pack (scripts/build_puppet_pack.py, its local lock override, so no network) and starts one Studio
page from this source tree on a private Windows desktop, with its own data, model and settings folders in a temporary
folder on the local disk (removed at the end; ``--keep`` leaves it). The user's desktop, mouse and keyboard are never
touched. The window, its pictures and the export's painter are those of scripts/verify_puppet_timeline_headed.py.

The picture is the app's own (assets/2byteasr-icon-transparent.png, 1000 x 1000), on V2 over a generated 1080p film.

  1  「做成木偶」 picked in the clip's right-click menu.
  2  The tools in the column on the picture: a fixed pin on the chin, a bend pin named 「头」, a chain drawn along a
     strand of hair and one along an ear.
  3  「头」 turned by the dot of its ring at two times: two keys, hair and ear go with it and swing.
  4  In the timeline: the clip opened by its arrow, a key dragged, one deleted; 「头」 deleted after a click on the ruler.
     Each time the clip stays, also when Delete is pressed once more, and Ctrl+Z brings back what was there.
  5  Three seconds of playback.
  6  Saved with the button, opened in a new page: the same record, the same picture.
  7  Exported with the export page's own button; the paused preview against the decoded film at three times.

Prints ``PASS|FAIL <check>`` per check and ``INFO`` lines with the measurements, saves ``walk-*.png`` into --out and exits 0
only when every check passed. ``--until N`` stops after step N. The whole run is limited to --timeout seconds (at most
480); a child still running then is ended with its process tree. A picture still has to be looked at.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKOUT = ROOT.parents[1] if ROOT.parent.name == 'sources' else ROOT
sys.path.insert(0, str(ROOT))

from scripts import verify_puppet_timeline_headed as base  # noqa: E402

LONG = 8000                             # ms the picture lasts
PLACE = dict(position_x=.36, position_y=.53, scale_x=.9, scale_y=.9)
# Places on the picture, in its pixels.
CHIN, CROWN = (535, 850), (530, 480)
HAIR = [(800, 520), (816, 600), (824, 690), (822, 760), (814, 815)]
EAR = base.EARS['左耳']
HEAD = '头'
TURNED = {1000: 16., 3000: -18.}        # ms: how far the dot of the ring is dragged round there, degrees
DRAGGED = 2300                          # where the second key is dragged to
LOOKED_AT = (1700, 2600, 5200)          # the preview against the film; the caption ends at 1500
LAST = 7                                # steps
SWAYS = 300                             # pixels the swing must move for a comparison to mean something


class Walk(base.Window):
    """The window of the walk; what the hands do goes through the widgets' events."""

    def __init__(self, work, out):
        super().__init__('walk', work, out)
        self.shown_ms = LONG+1000
        self.said = []

    # ---- hands
    def mouse(self, widget, kind, at, button=None, held=None, modifiers=None):
        from PySide6.QtCore import QPointF, Qt
        from PySide6.QtGui import QMouseEvent
        none, left = Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton
        at = QPointF(at)
        self.app.sendEvent(widget, QMouseEvent(kind, at, QPointF(widget.mapToGlobal(at)), left if button is None else button,
                                               none if held is None else held, modifiers or Qt.KeyboardModifier.NoModifier))

    def click(self, widget, at, *, double=False):
        from PySide6.QtCore import QEvent, Qt
        left = Qt.MouseButton.LeftButton
        self.hover(widget, at)
        self.mouse(widget, QEvent.Type.MouseButtonPress, at, held=left)
        self.mouse(widget, QEvent.Type.MouseButtonRelease, at)
        if double:
            self.mouse(widget, QEvent.Type.MouseButtonDblClick, at, held=left)
            self.mouse(widget, QEvent.Type.MouseButtonRelease, at)
        self.rest(.05)

    def hover(self, widget, at):
        from PySide6.QtCore import QEvent, Qt
        self.mouse(widget, QEvent.Type.MouseMove, at, button=Qt.MouseButton.NoButton)

    def drag(self, widget, spots, *, before_release=None):
        """Pressed at the first, moved over the others a display frame apart, let go at the last. A spot is a point, or a
        function that says where it is when the hand gets there."""
        from PySide6.QtCore import QEvent, Qt
        left, none = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton
        self.hover(widget, spots[0]() if callable(spots[0]) else spots[0])
        self.mouse(widget, QEvent.Type.MouseButtonPress, spots[0]() if callable(spots[0]) else spots[0], held=left)
        for spot in spots[1:]:
            self.mouse(widget, QEvent.Type.MouseMove, spot() if callable(spot) else spot, button=none, held=left)
            self.rest(.017)
        if before_release is not None:
            self.rest(.25)
            before_release()
        self.mouse(widget, QEvent.Type.MouseButtonRelease, spots[-1]() if callable(spots[-1]) else spots[-1])
        self.rest(.1)

    def wheel(self, widget, at, notches):
        """``notches`` towards the user are negative."""
        from PySide6.QtCore import QPoint, QPointF, Qt
        from PySide6.QtGui import QWheelEvent
        for _notch in range(abs(notches)):
            self.app.sendEvent(widget, QWheelEvent(QPointF(at), QPointF(widget.mapToGlobal(QPointF(at))), QPoint(),
                                                   QPoint(0, 120 if notches > 0 else -120), Qt.MouseButton.NoButton,
                                                   Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False))
            self.rest(.1)

    def key(self, widget, key, modifiers=None):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        QTest.keyClick(widget, key, modifiers or Qt.KeyboardModifier.NoModifier)
        self.rest(.25)

    def undo(self):
        from PySide6.QtCore import Qt
        self.key(self.page.timeline, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
        self.rest(.3)

    def press_button(self, button):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)

    def recompose(self, seconds=15):
        """The same, and the page presents it: what was composed here and never shown would come up later, over playback."""
        found, scene = super().recompose(seconds), self.page.video_compositor
        scene.update()
        self.wait(lambda: scene._native_frames is None, 3)
        return found

    def still(self):
        """Until the canvas has had one place for half a second, and the line 「素材读取较慢」 is gone, which moves it."""
        slow, places = self.page.media_availability.banner, [None]

        def same():
            self.rest(.5)
            canvas = self.page.video_compositor
            places.append((canvas.mapToGlobal(canvas.rect().topLeft()), canvas.size()))
            return not slow.isVisible() and places[-1] == places[-2]
        return self.wait(same, 30)

    # ---- the timeline
    @property
    def rows(self):
        return self.page.timeline.puppet_rows

    @property
    def track(self):
        return next(track for track in self.page.project.video_tracks if track.id == 'V2')

    def clip(self):
        return next(iter(self.clips()), None)

    def lane(self, ms):
        """On the clip of V2, below its name."""
        from PySide6.QtCore import QPointF
        rect = self.page.timeline._video_track_rects()['V2']
        return QPointF(self.page.timeline._time_to_x(ms), rect.center().y())

    def seek(self, ms):
        """By a click on the ruler."""
        from PySide6.QtCore import QPointF
        timeline = self.page.timeline
        timeline.set_visible_window(0, self.shown_ms)
        self.app.processEvents()
        self.click(timeline, QPointF(timeline._time_to_x(ms), timeline.RULER_HEIGHT/2))
        self.wait(lambda: abs(timeline.playhead_ms-ms) <= 1000/base.FPS, 5)
        self.rest(1.)
        self.recompose()
        self.settle()
        return int(timeline.playhead_ms)

    def menu_item(self, words, name, note):
        """The clip's menu by the right button, photographed, then the item clicked. What the menu had."""
        from PySide6.QtCore import QEvent, QPoint, QTimer, Qt
        from PySide6.QtGui import QContextMenuEvent
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QApplication, QMenu
        seen, timeline, at = {}, self.page.timeline, self.lane(LONG/3)

        def choose():
            menu = QApplication.activePopupWidget()
            if not isinstance(menu, QMenu) or not menu.isVisible() or seen:
                return
            seen['items'] = [action.text() for action in menu.actions() if action.text()]
            self.rest(.2)
            self.shot(name, note)
            action = next((action for action in menu.actions() if action.text() == words), None)
            if action is None:
                menu.close()
            else:
                QTest.mouseClick(menu, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, menu.actionGeometry(action).center())
        poll = QTimer(interval=40)
        poll.timeout.connect(choose)
        poll.start()
        try:
            right = Qt.MouseButton.RightButton
            self.mouse(timeline, QEvent.Type.MouseButtonPress, at, button=right, held=right)
            self.mouse(timeline, QEvent.Type.MouseButtonRelease, at, button=right)
            spot = QPoint(round(at.x()), round(at.y()))
            self.app.sendEvent(timeline, QContextMenuEvent(QContextMenuEvent.Reason.Mouse, spot, timeline.mapToGlobal(spot)))
            self.wait(lambda: seen, 5)
        finally:
            poll.stop()
        return seen.get('items', [])

    # ---- the puppet
    @property
    def editor(self):
        return self.page.video_compositor.puppet_editor

    @property
    def session(self):
        from twobyteasr.studio import puppet_session
        return puppet_session.of(self.page)

    def record(self):
        clip = self.clip()
        return None if clip is None else (clip.effects or {}).get('puppet')

    def document(self):
        from twobyteasr.puppet import store
        return store.get_document(self.record()['doc'])

    def part(self, name):
        return next((part for part in self.session.parts() if part.name == name), None)

    def names(self):
        return [part.name for part in self.session.parts()]

    def turns(self):
        """[(ms, degrees)]: the keys 「头」 has."""
        part = self.part(HEAD)
        rows = (self.record().get('keys') or {}).get(f'pin:{part.pins[0]}.rotation', []) if part is not None else []
        return [(row[0], round(row[1], 1)) for row in rows]

    def on(self, x, y):
        """A place of the picture on the canvas widget."""
        return self.editor._space().point(x, y)

    def tool(self, name):
        column = self.editor.tools.column
        self.click(column, dict(column.cells())[name].center())
        return self.editor.tool == name

    def step(self):
        return self.page.undo_stack.index()

    def whole(self):
        """What must not be lost: the clips of every track."""
        return [(track.id, clip.id, clip.timeline_in_ms, clip.timeline_out_ms) for track in self.page.project.video_tracks for clip in track.clips]

    def windows(self):
        """Dialogs and messages that stand over the page."""
        from PySide6.QtWidgets import QApplication, QDialog
        return [f'{type(widget).__name__}: {widget.windowTitle()}' for widget in QApplication.topLevelWidgets()
                if isinstance(widget, QDialog) and widget.isVisible()]


# ---------------------------------------------------------------- the steps

def made(walk):
    """1: the menu."""
    page = walk.page
    walk.seek(1700)
    walk.click(page.timeline, walk.lane(LONG/2))
    walk.seek(1700)
    plain = walk.canvas()
    items = walk.menu_item(base.MAKE, '01-menu', 'the clip\'s menu by the right button')
    began = time.monotonic()
    done = walk.wait(lambda: walk.record() is not None, 60)
    walk.info['made_in_s'] = round(time.monotonic()-began, 1)
    walk.recompose()
    tools = walk.wait(lambda: walk.editor is not None and walk.editor.tools.column.isVisible(), 10)
    walk.settle()
    puppet = walk.canvas()
    walk.shot('02-made', 'a puppet now: the tool column on the picture, the card at the right')
    walk.check('1 「做成木偶」 in the menu makes the puppet, one undo step, and the picture stays as it was',
               done and walk.step() == 1 and base.mean(plain, puppet) <= base.REDUCED,
               dict(menu=items, steps=walk.step(), difference=base.mean(plain, puppet), status=page.save_state.text()))
    walk.check('1 its tools stand on the picture', tools)
    return plain


def rigged(walk):
    """2: the pins and the chains."""
    from PySide6.QtGui import QInputMethodEvent
    from PySide6.QtCore import Qt
    scene, card = walk.page.video_compositor, walk.page.puppet_card

    def added(count):
        return walk.wait(lambda: len(walk.session.parts()) == count, 8)

    def stroke(places):
        """Along the places, wherever the picture is by then: the line 「素材读取较慢」 may move it in the middle."""
        way = [(a[0]+(b[0]-a[0])*k/8, a[1]+(b[1]-a[1])*k/8) for a, b in zip(places, places[1:]) for k in range(8)]
        return [lambda spot=spot: walk.on(*spot) for spot in (*way, places[-1])]

    def drawn(places, **photo):
        walk.still()
        size = scene.size()
        walk.drag(scene, stroke(places), **photo)
        if scene.size() != size:
            walk.info['the_canvas_changed_size_during_a_stroke'] = True
    walk.still()
    done = [walk.tool('fixed')]
    walk.click(scene, walk.on(*CHIN))
    done += [added(1), walk.tool('bend')]
    walk.click(scene, walk.on(*CROWN))
    done.append(added(2))
    bend = walk.names()[-1]
    walk.click(scene, walk.on(*CROWN), double=True)
    walk.wait(lambda: any(row.naming is not None for row in card.rows), 5)
    box = next((row.naming for row in card.rows if row.naming is not None), None)
    if box is not None:
        walk.shot('03-naming', 'the bend pin double-clicked on the picture: its name is being written in the card')
        typed = QInputMethodEvent('', [])
        typed.setCommitString(HEAD)                             # as an input method hands it over
        walk.app.sendEvent(box, typed)
        walk.key(box, Qt.Key.Key_Return)
    renamed = walk.wait(lambda: walk.part(HEAD) is not None, 5)
    walk.check('2 a fixed pin on the chin and a bend pin, renamed 「头」 in its row', all(done) and renamed,
               dict(done=done, first_name=bend, parts=walk.names()))
    done = [walk.tool('chain')]
    drawn(HAIR, before_release=lambda: walk.shot('04-drawing', 'a chain being drawn along a strand of hair'))
    done.append(added(3))
    drawn(EAR)
    done.append(added(4))
    walk.settle()
    walk.shot('05-rigged', 'two pins, a chain in the hair, one in the ear, which is chosen')
    parts = {part.name: (part.kind, part.follow) for part in walk.session.parts()}
    head, chains = walk.part(HEAD), [part for part in walk.session.parts() if part.kind == 'chain']
    pins = {pin['id']: pin['position'] for pin in walk.document()['pins']}
    off = [round(math.dist(pins[part.pins[0]], root), 1) for part, root in zip(chains, (HAIR[0], EAR[0]))]
    walk.check('2 a chain drawn on the hair and one on an ear, where they were drawn, both go with 「头」',
               all(done) and len(chains) == 2 and head is not None and all(part.follow == head.id for part in chains) and max(off) <= 3,
               dict(done=done, parts=parts, roots_off_px=off, said=walk.said))


def posed(walk):
    """3: the ring at two times."""
    from PySide6.QtCore import QPointF
    from twobyteasr.puppet import rig
    scene, editor = walk.page.video_compositor, walk.editor
    if walk.part(HEAD) is None:
        walk.check('3 there is a 「头」 to turn', False)
        return
    walk.tool('select')
    at, steps = [], walk.step()
    for number, (ms, degrees) in enumerate(TURNED.items(), 1):
        walk.seek(ms)
        walk.still()
        pin = walk.part(HEAD).pins[0]
        x, y = editor._handles()[pin][:2]
        walk.click(scene, walk.on(x, y))
        middle, _radius, dot, _square = editor._ring(editor._space(), pin)
        arm, way = dot-middle, [math.radians(degrees*k/12) for k in range(13)]
        walk.drag(scene, [middle+QPointF(arm.x()*math.cos(a)-arm.y()*math.sin(a), arm.x()*math.sin(a)+arm.y()*math.cos(a)) for a in way])
        at.append(walk.session.source_ms())
        walk.settle()
        walk.shot(f'06-turned-{number}', f'「头」 turned by its ring at {at[-1]} ms')
    turns = walk.turns()
    walk.info['turns'] = turns
    walk.check('3 「头」 turned by its ring at two times: two keys, two undo steps',
               [ms for ms, _turn in turns] == at and walk.step() == steps+2
               and abs(turns[0][1]-TURNED[1000]) < 2 and abs(turns[1][1]-turns[0][1]-TURNED[3000]) < 2,
               dict(turns=turns, at=at, steps=walk.step()-steps))
    tips = {part.name: part.pins[-1] for part in walk.session.parts() if part.kind == 'chain'}
    places = [rig.handles(walk.document(), walk.record(), ms) for ms in at]
    moved = {name: round(math.dist(places[0][pin][:2], places[1][pin][:2]), 1) for name, pin in tips.items()}
    walk.seek(LOOKED_AT[1])
    row = walk.against_export()
    walk.shot('07-swinging', 'between the keys: hair and ear go with the head and swing')
    walk.info['paused_against_the_painter'] = row
    walk.check('3 hair and ear go with the head and swing, in the window as the export paints it',
               min(moved.values()) > 20 and walk.like_the_export(row), dict(tips_moved_px=moved, **row))


def edited(walk):
    """4: the rows of the timeline."""
    from PySide6.QtCore import QPointF, Qt
    timeline, delete = walk.page.timeline, Qt.Key.Key_Delete
    if len(walk.turns()) != 2:
        walk.check('4 there are two keys to work with', False, walk.turns())
        return
    clips = walk.whole()
    walk.click(timeline, walk.rows.arrow(walk.track, walk.clip()).center())
    opened = walk.wait(lambda: walk.rows.rows('V2'), 5)

    def names():
        return [part.name for part, _rect in walk.rows.rows('V2') if part is not None]

    def row_of(name):
        """A row in view; the wheel brings it there when the window has no room for all."""
        for notches in (0, -1, -1, -1, 1, 1, 1, 1):
            if notches:
                walk.wheel(timeline, walk.rows.rows('V2')[0][1].center(), notches)
            if name in names():
                break
        return next(rect for part, rect in walk.rows.rows('V2') if part is not None and part.name == name)

    def lines():
        return len(walk.rows.curves) == 2 and all(curve.values is not None for curve in walk.rows.curves.values())
    seen = set(names())
    for name in walk.names():
        row_of(name)
        walk.rest(.3)
        seen |= set(names())
    walk.wait(lines, 15)
    walk.settle()
    walk.shot('08-rows', 'the clip opened by its arrow, the wheel turned to the last of its parts')
    walk.check('4 the arrow opens the clip: a row for each part, with the two lines of the swing',
               opened and seen == set(walk.names()) and lines(), dict(rows=sorted(seen), at_once=len(names()), curves=len(walk.rows.curves)))
    walk.info['rows_at_once'] = len(names())

    def key_at(ms):
        return QPointF(walk.rows.key_x(walk.clip(), ms), row_of(HEAD).center().y())

    # ---- a key dragged
    before, steps = walk.turns(), walk.step()
    start, end = key_at(before[1][0]), QPointF(timeline._time_to_x(DRAGGED), row_of(HEAD).center().y())
    walk.drag(timeline, [start+(end-start)*(k/15) for k in range(16)],
              before_release=lambda: walk.shot('09-dragging', f'the second key under the hand, at about {DRAGGED} ms'))
    walk.settle()
    after = walk.turns()
    walk.check('4 a key dragged to another time: that key alone, one undo step, the clip stays',
               len(after) == 2 and after[0] == before[0] and after[1][1] == before[1][1] and abs(after[1][0]-DRAGGED) <= 40
               and walk.step() == steps+1 and walk.whole() == clips, dict(before=before, after=after, steps=walk.step()-steps))

    # ---- a key deleted
    record, steps = walk.record(), walk.step()
    if len(after) == 2:
        walk.click(timeline, key_at(after[0][0]))
        walk.rest(.8)
        chosen, keyboard = walk.rows.chosen, timeline.hasFocus()
        walk.key(timeline, delete)
        left = walk.turns()
        walk.settle()
        walk.shot('10-key-deleted', 'the first key deleted: the other one, the part and the clip are there')
        walk.key(timeline, delete)
        walk.check('4 Delete on a chosen key takes that key; the clip and the part stay, also after a second Delete',
                   left == after[1:] and walk.turns() == left and walk.step() == steps+1 and walk.whole() == clips and len(walk.names()) == 4,
                   dict(chosen=chosen, timeline_has_the_keyboard=keyboard, left=left, now=walk.turns(), parts=walk.names(),
                        steps=walk.step()-steps, clips=walk.whole(), said=walk.said[-2:]))
        walk.undo()
        walk.check('4 Ctrl+Z brings the key back', walk.record() == record and walk.step() == steps and walk.whole() == clips,
                   dict(turns=walk.turns(), steps=walk.step()-steps))

    # ---- the part deleted
    record, steps = walk.record(), walk.step()
    walk.click(timeline, QPointF(70, row_of(HEAD).center().y()))
    walk.rest(.3)
    walk.seek(2600)                                             # the click on the ruler
    walk.shot('11-part-chosen', '「头」 chosen by its name, then the ruler clicked')
    chosen = walk.session.selected
    walk.key(timeline, delete)
    left = walk.names()
    walk.settle()
    walk.shot('12-part-deleted', '「头」 deleted: the clip and the other parts are there')
    walk.key(timeline, delete)
    walk.check('4 「头」 chosen, the ruler clicked, Delete: 「头」 goes; the clip and the other parts stay, also after a second Delete',
               HEAD not in left and len(left) == 3 and walk.names() == left and walk.step() == steps+1 and walk.whole() == clips,
               dict(chosen=chosen, left=left, now=walk.names(), steps=walk.step()-steps, clips=walk.whole(), said=walk.said[-2:]))
    walk.undo()
    walk.check('4 Ctrl+Z brings 「头」 back with its keys', walk.record() == record and walk.step() == steps and walk.whole() == clips,
               dict(parts=walk.names(), turns=walk.turns(), steps=walk.step()-steps))
    walk.click(timeline, walk.rows.arrow(walk.track, walk.clip()).center())
    walk.check('4 the arrow folds the clip again', walk.wait(lambda: not walk.rows.rows('V2'), 5) and walk.whole() == clips)


def played(walk):
    """5: three seconds."""
    from twobyteasr.playback.studio_mpv import VIDEO_TRANSFORM_OVERLAY_ID
    page = walk.page
    walk.seek(500)
    marks = lambda: page.video.controller.overlay_may_show(VIDEO_TRANSFORM_OVERLAY_ID)       # noqa: E731
    paused = marks()
    since, first, began = len(walk.hooks), page.timeline.playhead_ms, time.monotonic()
    walk.press_button(page.play_button)
    started = walk.wait(lambda: page.timeline.playhead_ms > first+60, 10)
    waited, clock = time.monotonic()-began, time.monotonic()-(page.timeline.playhead_ms-first)/1000
    walk.rest(1.5)
    playing = marks()
    walk.shot('13-playing', 'playing, about 2 s')
    walk.rest(max(0., clock+3-time.monotonic()))
    playhead, lasted = int(page.timeline.playhead_ms-first), time.monotonic()-clock
    walk.press_button(page.play_button)
    walk.wait(lambda: getattr(page.video, '_paused', True), 5)
    rows = [row for row in walk.hooks[since:] if row[1] == 'video-raster-compositor']
    plain = sum(not row[3] for row in rows)
    walk.info['played'] = dict(seconds=round(lasted, 2), playhead_ms=playhead, to_the_first_frame_s=round(waited, 2), pictures=len(rows),
                               times=len({row[2] for row in rows}), plain_picture_instead=plain)
    walk.check('5 three seconds of playback: the playhead keeps time and every picture is the puppet\'s',
               started and abs(playhead-1000*lasted) < 600 and len(rows) >= 30 and plain <= len(rows)*.02, walk.info['played'])
    walk.check('5 the marks of the parts are there paused, gone while it plays, and there again', paused and not playing and walk.wait(marks, 3),
               dict(paused=paused, playing=playing, again=marks()))


def reopened(walk, path):
    """6: saved by its button, opened in a page of its own."""
    from twobyteasr.puppet import picture as puppet_picture
    page = walk.page
    walk.seek(LOOKED_AT[1])
    record, document, clips, before = walk.record(), walk.document(), walk.whole(), walk.canvas()
    stamp = path.stat().st_mtime_ns
    walk.press_button(page.save_button)
    saved = walk.wait(lambda: path.stat().st_mtime_ns != stamp and page.undo_stack.isClean(), 30)
    walk.rest(1)
    walk.shot('14-saved', 'saved by the button')
    walk.close()
    puppet_picture.close_all()                                  # nothing of the first page's frames is left to show
    opened = walk.open(path, silent=True)
    walk.click(walk.page.timeline, walk.lane(LONG/2))
    walk.seek(LOOKED_AT[1])
    walk.wait(lambda: walk.editor is not None and walk.editor.tools.column.isVisible(), 10)
    walk.shot('15-reopened', 'the project opened in a new page')
    after = walk.canvas()
    same = walk.record() == record and walk.document() == document and walk.whole() == clips
    walk.info['reopened'] = dict(difference=base.mean(before, after), canvases=[before.shape[:2], after.shape[:2]], record=record)
    walk.check('6 saved and opened in a new page: the same clips, record and parts', saved and opened and same,
               dict(saved=saved, opened=opened, before=record, after=walk.record()))
    walk.check('6 and the same picture', base.mean(before, after) <= base.SAME, walk.info['reopened'])


def exported(walk):
    """7: the film of the export page against the paused preview."""
    import numpy as np
    from twobyteasr.acceptance.caption_layout_audit import select_combo_value
    page, target, paused = walk.page, walk.work / 'film', {}
    for ms in LOOKED_AT:
        at = walk.seek(ms)
        paused[at] = walk.canvas()
    # What the film must show, from the export's painter: where the puppet is, and where the swing moves it.
    puppet, swing = {}, {}
    for ms, shown in paused.items():
        whole, still = walk.exported(ms, shown.shape), walk.exported(ms, shown.shape, swing=False)
        puppet[ms] = np.abs(whole-without_the_puppet(walk, ms, shown.shape)).sum(-1) > 60
        swing[ms] = np.abs(whole-still).sum(-1) > 60, still
    walk.press_button(page.studio_render_button)
    if not walk.check('7 the export page opens', walk.wait(lambda: page.export_workspace is not None and page.export_workspace.isVisible(), 20)):
        return
    work = page.export_workspace
    work.directory.setText(str(target))
    work.filename.setText('walk')
    for combo, value in ((work.quality, 'very_high'), (work.fps, 30.), (work.audio, 'none')):
        select_combo_value(combo, value)
    walk.rest(1.)
    walk.shot('16-export-page', 'the export page as it starts')
    began = time.monotonic()
    walk.press_button(work.export_button)
    walk.wait(lambda: work._running, 5)
    walk.wait(lambda: not work._running, 200)
    walk.rest(.5)
    walk.shot('17-exported', 'the export page when it is done')
    film = next(iter(sorted(target.glob('*.mp4'))), None)
    walk.info['export'] = dict(seconds=round(time.monotonic()-began, 1), file=str(film), bytes=film.stat().st_size if film else None,
                                encoder=str(getattr(getattr(work._last_job, 'settings', None), 'encoder', None)))
    if not walk.check('7 「开始导出」 writes the film', film is not None, dict(walk.info['export'], failure=str(work._last_failure)[:600])):
        return
    rows = []
    for ms, shown in paused.items():
        frame, at = decoded(film, ms, shown.shape)
        inside, (swung, still) = puppet[ms], swing[ms]

        def far(one, other, where):
            return round(float(np.abs(one-other)[where].mean()), 2) if where.any() else None
        rows.append(dict(ms=ms, film_frame_ms=round(at*1000), everywhere=far(shown, frame, np.ones_like(inside)), puppet_pixels=int(inside.sum()),
                         puppet=far(shown, frame, inside), pixels_the_swing_moves=int(swung.sum()), there=far(shown, frame, swung),
                         there_without_the_swing=far(frame, still, swung)))
        pair(shown, frame, walk, ms)
    walk.info['preview_against_film'] = rows
    for row in rows:
        walk.check(f'7 at {row["ms"]} ms the paused preview shows the puppet as the film has it, swing and all',
                   abs(row['film_frame_ms']-row['ms']) <= 2 and row['puppet'] <= base.LIKE_EXPORT and row['pixels_the_swing_moves'] >= SWAYS
                   and row['there'] < row['there_without_the_swing']/2, row)


def without_the_puppet(walk, ms, shape):
    """The export's painter at ``ms`` with V2 left out."""
    import copy
    import numpy as np
    from PySide6.QtGui import QImage
    from tests.test_puppet_timeline_edit import graph_at
    from twobyteasr.exports.frame_export import effect_still
    graph = copy.deepcopy(graph_at(walk.page.project, ms))
    graph['video_tracks'] = [track for track in graph['video_tracks'] if track['id'] != 'V2']
    image = effect_still(graph, graph, {}, ms, shape[1], shape[0])[0].convertToFormat(QImage.Format.Format_RGB888)
    data = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())
    return data[:, :image.width()*3].reshape(image.height(), image.width(), 3).astype(np.int16)


def decoded(film, ms, shape):
    """(the film's frame at ``ms`` at the canvas's size, its time in seconds), read as BT.709, which is what an HD film's
    colours are to a player whether its stream says so or not."""
    import av
    import numpy as np
    from PIL import Image
    with av.open(str(film)) as container:
        for frame in container.decode(video=0):
            if frame.time is not None and frame.time >= ms/1000-2e-3:
                at = float(frame.time)
                frame = frame.reformat(format='rgb24', src_colorspace='ITU709', dst_colorspace='ITU709')
                picture = Image.fromarray(frame.to_ndarray()).resize((shape[1], shape[0]), Image.Resampling.LANCZOS)
                return np.asarray(picture).astype(np.int16), at
    raise ValueError(f'{film} ends before {ms} ms')


def pair(shown, frame, walk, ms):
    """The preview, the film and four times their difference side by side."""
    import numpy as np
    from PIL import Image
    apart = np.clip(np.abs(shown-frame)*4, 0, 255)
    target = walk.out / f'walk-18-against-film-{ms}.png'
    Image.fromarray(np.concatenate([shown, frame, apart], 1).astype(np.uint8)).save(target)
    walk.result['screenshots'].append(dict(path=str(target), note=f'at {ms} ms: the paused preview, the exported film, their difference x 4'))


def walk_through(walk, until):
    folder = walk.work / 'project'
    folder.mkdir()
    path = Path(base.build_project(folder, 'walk', film_s=LONG/1000+1, pictures=[(base.character(folder), 0, LONG, PLACE, {})]))
    if not walk.check('the project opens', walk.open(path, silent=True)):
        return
    hint = walk.page._show_studio_hint
    walk.page._show_studio_hint = lambda words, *rest, **named: (walk.said.append(str(words)), hint(words, *rest, **named))[1]
    walk.page.activateWindow()
    for number, step in enumerate((made, rigged, posed, edited, played, lambda walk: reopened(walk, path), exported), 1):
        if number > until:
            break
        began = time.monotonic()
        step(walk)
        walk.info[f'step_{number}_s'] = round(time.monotonic()-began)
        walk.check(f'{number} no message window came up', walk.windows() == [], walk.windows())
    walk.info['hints'] = walk.said


# ---------------------------------------------------------------- the child and the parent

def run_walk(work, out, until):
    from twobyteasr.test_isolation import require_isolated_paths
    walk, printed = Walk(work, out), []
    try:
        require_isolated_paths('walk', emit=printed.append)
    except SystemExit as stop:
        walk.check('data, model and settings folders are isolated', False, [str(stop), *printed])
        return walk.result
    from twobyteasr.local_models import optional_components
    optional_components.install(base.CORE)
    walk.check('the core pack is installed', optional_components.status(base.CORE) == 'ready', optional_components.status(base.CORE))
    try:
        walk_through(walk, until)
    except Exception:
        import traceback
        walk.check('the walk runs to its end', False, traceback.format_exc()[-1600:])
        try:
            walk.shot('99-stopped', 'where it stopped')
        except Exception:
            pass
    return walk.finish()


def child(work, out, until):
    import ctypes
    import faulthandler
    from ctypes import wintypes
    crash_log = (work / 'python-stack-on-crash.log').open('w', encoding='utf-8')
    faulthandler.enable(crash_log, all_threads=True)
    from twobyteasr.test_isolation import install
    install()
    try:
        result = run_walk(work, out, until)
    except Exception as error:
        import traceback
        result = dict(passed=False, checks=[], error=f'{type(error).__name__}: {error}', traceback=traceback.format_exc())
    (work / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), 'utf-8')
    try:                                                        # its own descendants first: an engine's Node, ffmpeg
        import psutil
        family = psutil.Process().children(recursive=True)
        for process in family:
            try:
                process.kill()
            except psutil.Error:
                pass
        psutil.wait_procs(family, timeout=5)
    except Exception:
        pass
    # End at once: mpv's threads may still wait for events (as in verify_nested_restore_headed.py).
    code, kernel = 0 if result.get('passed') else 1, ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel.TerminateProcess(kernel.GetCurrentProcess(), code)
    os._exit(code)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--out', type=Path, required=True, help='folder for the PNGs, under the checkout\'s tmp/')
    parser.add_argument('--timeout', type=int, default=480, help='whole run, seconds (at most 480)')
    parser.add_argument('--until', type=int, default=LAST, choices=range(1, LAST+1), help='the last step to take')
    parser.add_argument('--keep', type=Path, help='an existing folder to leave the project, the film and the data in')
    parser.add_argument('--child', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--work', type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    out = args.out.resolve()
    if args.child:
        child(args.work.resolve(), out, args.until)
        return 1                                                # not reached
    if not out.is_relative_to(CHECKOUT / 'tmp'):
        raise SystemExit(f'--out must be under {CHECKOUT / "tmp"}')
    if os.name != 'nt':
        raise SystemExit('the private desktop needs Windows')
    began = time.monotonic()
    deadline = began+max(30, min(480, args.timeout))
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob('walk-[0-9][0-9]-*.png'):
        old.unlink()
    run = Path(tempfile.mkdtemp(prefix='puppet-walk-', dir=args.keep)) / 'tmp'      # test_isolation wants a folder of that name
    try:
        return take(args, out, run, began, deadline)
    finally:
        if not args.keep:
            shutil.rmtree(run.parent, ignore_errors=True)


def take(args, out, run, began, deadline):
    """Build the pack, run the window, print what came of it; 0 when all is well."""
    work = run / 'walk'
    (run / 'pack').mkdir(parents=True)
    work.mkdir()
    lock = base.build_pack(run / 'pack', 60)
    sys.path.insert(0, str(ROOT / 'scripts'))
    from isolated_windows_desktop import run_on_desktop
    env = {key: value for key, value in os.environ.items()
           if key != base.LOCK_ENV and not key.upper().startswith(('2BYTEASR_', 'TWOBYTEASR_'))}
    env.update(QT_QPA_PLATFORM='windows', QT_SCALE_FACTOR='1', PYTHONUTF8='1', TWOBYTEASR_TEST_ROOT=str(work / 'data'),
               TWOBYTEASR_SKIP_FIRST_RUN_WIZARD='1', TWOBYTEASR_RUNTIME_REGISTRY_READ_ONLY='1', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
    env[base.LOCK_ENV] = str(lock)
    command = [sys.executable, '-X', 'utf8', str(Path(__file__).resolve()), '--out', str(out), '--child', '--work', str(work),
               '--until', str(args.until)]
    lines, code = [], None
    try:
        code = run_on_desktop(command, cwd=ROOT, env=env, output=work / 'process', timeout=deadline-time.monotonic())
    except TimeoutError as stop:
        lines.append(f'FAIL walk: finished within the time limit ({stop})')
    found, crash = work / 'result.json', work / 'python-stack-on-crash.log'
    last = '\n'.join(log.read_text('utf-8', 'replace')[-1500:] for log in (crash, work / 'process' / 'stderr.log') if log.is_file())
    result = (json.loads(found.read_text('utf-8')) if found.is_file()
              else dict(checks=[], error=f'no result (exit code {code})', traceback=last))
    for item in result['checks']:
        lines.append(f"{'PASS' if item['passed'] else 'FAIL'} {item['name']}")
        if not item['passed']:
            lines.append(f"     {json.dumps(item.get('detail'), ensure_ascii=False, default=str)[:1800]}")
    if result.get('error'):
        lines += [f"FAIL walk: {result['error']}", result.get('traceback', '')[-3000:]]
    lines += [f'INFO {key}: {json.dumps(value, ensure_ascii=False, default=str)[:1800]}' for key, value in (result.get('info') or {}).items()]
    lines += [f"     picture: {row['path']}  ({row['note']})" for row in result.get('screenshots', [])]
    print('\n'.join(lines))
    print(f'exit code {code}; {time.monotonic()-began:.0f} s' + (f'; data under {run}' if args.keep else ''))
    return 0 if code == 0 and not any(line.startswith('FAIL') for line in lines) else 1


if __name__ == '__main__':
    raise SystemExit(main())
