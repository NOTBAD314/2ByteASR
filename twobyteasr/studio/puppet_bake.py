"""A puppet's sway chain baked into keyframes, and taken back; the curve of its swing for the timeline.

``bake``, ``restore`` and ``sway`` are called on the GUI thread and return at once. The positions come from
``picture.simulate``, which waits for the engine and so is called on a worker thread; the thread is given the clip's
puppet record and document, which nobody changes in place, and an event that tells it to stop, and neither the page
nor any Qt object: each may be gone before it ends. It leaves its result in a dictionary. A timer on the GUI thread
looks for it, and everything that reads or writes the project happens there.

Baking (``_Baking``). Cancelled, the page closed, or another project (or a nested sequence) opened in it: the thread is
told to stop, its result is never looked at and the project is as it was. The clip deleted, its puppet changed (any
key, another document; compared by value, so a change that was undone is none), its track locked, or the clip trimmed,
slipped or retimed so that it shows a frame that was not baked: nothing is written, and the page says so. Moved or
made shorter, it is written. It need not be the chosen clip any more. The core pack updated or removed meanwhile, or any
trouble with the engine: nothing is written, and a notice says why.

Baked keys say where the nodes are before they follow (``pose.unfollowed``): a baked chain goes along whole with the
pin it follows, also when that pin is given other keys afterwards. Baked are the frames the clip can show, those of a
transition at its ends included; a clip trimmed longer afterwards holds the first or the last position.
"""
from __future__ import annotations

import logging
import math
import threading
import weakref
from array import array
from collections import OrderedDict

from PySide6.QtCore import QCoreApplication, QObject, Qt, QTimer

from ..i18n import tr
from ..playback.puppet_layer import KEY
from ..timeline.studio_clip_edit import video_track_locked
from ..timeline.studio_media_pool import primary_video_track_id
from . import puppet_entry
from .puppet_session import LOCKED, LOST, ON_MAIN, REFUSALS

_log = logging.getLogger(__name__)

ASK_ABOVE_S = 300           # of keys: more is only baked once the user has seen what it does to the project file
KEY_BYTES = 290             # one baked key in a saved project: in the clip, and again in the undo history saved with it
KEPT = 16                   # clips whose curves are kept
_LOOK_MS = 30
_POSES = 512                # sampled between two looks at whether to stop
_RUNNING = '_puppet_baking'

CHANGED = '木偶在这期间改动过，请再烘焙一次'
CLIP_CHANGED = '片段在这期间改动过，请再烘焙一次'
OFF = '这条摆动链关着，先打开它再烘焙'
TROUBLE = '动画引擎刚才出了问题，过一会儿再试'
DEFECT = '出了意外的问题，详细情况已写进程序日志'
_BUSY = '这个组件正在安装或卸载，请等它结束'
WHY = {                     # what picture.SimulationFailed's codes mean to a person; any other code: TROUBLE
    'not_installed': '木偶动画核心包还没有下载完成',
    'outdated': '木偶动画核心包有新版本，要先更新',
    'entry_tampered': '木偶动画核心包的文件和登记的不一样，请重新下载',
    'node_missing': '程序自带的 Node 运行环境缺失或损坏，请修复安装后再试',
    'core_pack_busy': _BUSY, 'core_pack_changed': _BUSY, 'closed': _BUSY,
    'document': LOST, 'error': DEFECT,
    'protocol_mismatch': '木偶动画核心包和这一版程序配不上，要先更新',
    # The engine refuses what the document store let through, the same every time: no use in trying again later.
    **dict.fromkeys(('too_large', 'bad_document', 'newer_document', 'bad_pose', 'bad_request'), DEFECT)}


# ---------------------------------------------------------------- baking

def bake(session, part_id: str) -> None:
    """Write the sway of the chain ``part_id`` of the session's clip into its keyframes, one undo step 「烘焙「左发」」,
    once it is worked out (see the module's text). One at a time on a page; a chain that is baked stays as it is."""
    from ..puppet import rig, store
    from ..puppet.clip_binding import frame_rate
    page, clip, record, document = session.page, session.clip(), session.record(), session.document()
    if clip is None or getattr(page, _RUNNING, False):
        return
    project = page.project
    track = _located(project, clip.id)[0]
    refused = LOST if document is None else _refused(project, track)
    if refused:
        return session.say(refused, **_folder(refused))
    try:
        part = rig.part_of(document, record, part_id)
    except rig.RigError as error:
        return session.say(REFUSALS[error.code])
    if part.kind != 'chain' or part.baked:
        return
    if part.off:
        return session.say(OFF)
    fps = frame_rate(record)
    first, last = shown_frames(project, track, clip, fps)
    seconds, keys = (last - first) / fps, (last - first + 1) * 2 * len(part.pins[1:])
    setattr(page, _RUNNING, True)                           # while it asks, too
    try:
        wanted = seconds <= ASK_ABOVE_S or _agreed(page, seconds, keys * KEY_BYTES)
    finally:
        setattr(page, _RUNNING, False)
    if wanted and page.project is project and not getattr(page, '_close_requested', False):
        _Baking(session, clip.id, part, document, record, first, last)


def shown_frames(project, track, clip, fps: float) -> tuple[int, int]:
    """The first and the last puppet frame the clip can show, a transition beyond its ends included. The last may be
    one too many: the film's frames fall anywhere before the clip's end."""
    from ..puppet.picture import frame_index
    from ..timeline.studio_transitions import transition_windows
    window = transition_windows(project, 'video').get((track.id, clip.id)) or {}
    start, end, low = (window.get(name, getattr(clip, name)) for name in ('timeline_in_ms', 'timeline_out_ms', 'source_in_ms'))
    return frame_index(low, fps), frame_index(low + (end - start) * float(clip.playback_rate or 1.), fps)


def _located(project, clip_id):
    """(track, clip), or (None, None)."""
    return next(((track, clip) for track in project.video_tracks for clip in track.clips if clip.id == clip_id), (None, None))


def _refused(project, track) -> str:
    """Why nothing may be written to a clip of this track, or ''."""
    if video_track_locked(project, track):
        return LOCKED
    if track.id == primary_video_track_id(project) and 'nestedEditor' not in (project.studio_state or {}):
        return ON_MAIN                                      # as ``set_puppet_command``
    return ''


def _folder(sentence) -> dict:
    from ..puppet.store import PROJECT_FOLDER
    return {'folder': PROJECT_FOLDER} if sentence is LOST else {}


def _agreed(page, seconds: float, size: int) -> bool:
    """Ask before a bake that makes the project file much larger."""
    from ..app.candy_message import CandyChoice, ask_candy
    return ask_candy(
        page, title=tr('木偶动画'), heading=tr('要烘焙 {minutes} 分钟的摆动吗？', minutes=round(seconds / 60)),
        detail=tr('每一帧都会写成关键帧，工程文件大约增加 {size} MB。', size=max(1, round(size / 1e6))),
        icon='fa5s.puzzle-piece', default='bake', cancel_value='cancel',
        choices=[CandyChoice('bake', str(tr('烘焙')), tone='save', icon='fa5s.gem'),
                 CandyChoice('cancel', str(tr('取消')), tone='back', icon='fa5s.times')]) == 'bake'


def _bake(document, record, part, first, last, stopped, outcome) -> None:
    """The baking thread. ``outcome`` gets 'record', or 'failed': a code of ``WHY``."""
    from ..puppet import physics, picture, rig
    from ..puppet.clip_binding import frame_rate
    from ..puppet.pose import unfollowed
    try:
        positions = picture.simulate({KEY: record}, last, cancelled=stopped.is_set)
        if stopped.is_set():
            return
        drawn = rig.drawn_document(document)
        own = unfollowed(drawn, record, {pin: positions[pin] for pin in part.pins[1:]}, first, last, frame_rate(record))
        if stopped.is_set():
            return
        outcome['record'] = physics.bake(drawn, record, own, first, last, chains=[part.id.partition(':')[2]])
    except picture.SimulationFailed as failed:
        outcome['failed'] = failed.code
        if failed.code != 'cancelled':
            _log.warning('a sway chain cannot be baked (%s): %r', failed.code, failed.__cause__)
    except Exception:
        _log.exception('baking a sway chain failed')
        outcome['failed'] = 'error'


class _Baking(QObject):
    """One baking: the thread, the progress window that shows itself when it takes long, and the undo step."""

    def __init__(self, session, clip_id, part, document, record, first, last):
        page = session.page
        super().__init__(page)
        from ..app.busy_dialog import BusyDialog
        self.session, self.page, self.project = session, page, page.project
        self.clip_id, self.name, self.before = clip_id, part.name or tr('摆动链'), record
        self.first, self.last = first, last
        setattr(page, _RUNNING, True)
        self.stopped, self.outcome = threading.Event(), {}
        stopped = self.stopped                              # not ``self``: the page's end is this object's too
        self.with_page = page.destroyed.connect(lambda *_: stopped.set())
        self.progress = BusyDialog(tr('正在烘焙「{name}」的摆动', name=self.name), tr('取消'), 0, 0, page)
        self.progress.setWindowModality(Qt.WindowModality.NonModal)
        self.progress.setMinimumDuration(500)
        self.progress.canceled.connect(self._end)
        self.timer = QTimer(self, interval=_LOOK_MS)
        self.timer.timeout.connect(self._look)
        self.worker = threading.Thread(target=_bake, name='puppet-baking', daemon=True,
                                       args=(document, record, part, first, last, self.stopped, self.outcome))
        self.worker.start()
        self.timer.start()

    def _look(self):
        if self.page.project is not self.project or getattr(self.page, '_close_requested', False):
            self._end()
        elif not self.worker.is_alive():
            self._end()
            self._finish()

    def _end(self):
        self.stopped.set()
        self.timer.stop()
        QObject.disconnect(self.with_page)                  # the page lives on
        self.progress.close()                               # gone before any notice
        self.progress.deleteLater()
        self.deleteLater()
        setattr(self.page, _RUNNING, False)

    def _holds(self, frames) -> bool:
        """Whether all the clip shows now is baked: it may have been trimmed, slipped, retimed or given a transition."""
        first, last = frames
        return self.first <= first and last <= self.last

    def _finish(self):
        if 'record' not in self.outcome:
            why = WHY.get(self.outcome.get('failed', 'error'), TROUBLE)
            puppet_entry.notice(self.page, tr('没有烘焙'), tr(why, **_folder(why)))
            return
        from ..puppet.clip_binding import binding, frame_rate
        from .puppet_commands import set_puppet_command
        track, clip = _located(self.project, self.clip_id)
        if clip is not None and binding(clip.effects) != self.before:
            refused = CHANGED
        elif clip is None or not self._holds(shown_frames(self.project, track, clip, frame_rate(self.before))):
            refused = CLIP_CHANGED
        else:
            refused = _refused(self.project, track)
        if refused:
            self.session.say(refused)
            return
        self.page.undo_stack.push(set_puppet_command(
            self.project, track.id, clip.id, self.outcome['record'], tr('烘焙「{name}」', name=self.name)))
        self.page._sync_video_compositor(int(self.page.timeline.playhead_ms))
        self.session.refresh()


# ---------------------------------------------------------------- taking it back

def restore(session, part_id: str) -> None:
    """The chain ``part_id`` sways again: it is no longer marked baked and the keys of its nodes, all but the root,
    are taken away, in one undo step. Keys those nodes had before they were baked do not come back (baking replaced
    them); undo brings everything back."""
    from ..puppet import rig

    def change(document, record):
        part = rig.part_of(document, record, part_id)
        if part.baked:
            record = rig._unbaked(rig._without_keys(record, part.pins[1:]), part_id.partition(':')[2])
        return document, record
    session.edit(tr('恢复「{name}」的摆动', name=_name(session, part_id)), change)


def _name(session, part_id: str) -> str:
    return next((part.name for part in session.parts() if part.id == part_id), '') or tr('摆动链')


# ---------------------------------------------------------------- how it swings, for the timeline

def sway(session_or_effects, part: str, first: int, last: int, done, *, owner=None) -> None:
    """``done(values)``, on the GUI thread: how far the tip of the chain ``part`` (its part id) swings aside of where
    its keys and what it follows put it, for each puppet frame ``first..last`` (``picture.frame_index`` of a source
    time), in canvas pixels, across the line from the chain's root to that place: positive to the right of a chain
    that hangs down, to the left of one that stands up. A chain that only breathes along itself hardly shows.
    ``done(None)`` when there is no curve: no such chain, one that is baked or switched off, or the engine cannot
    tell now; asking again later tries again.

    ``owner`` is any hashable that names who asks: a timeline row, say (clip id, part id). It has one request at
    most. A newer one takes the older one's place, whose ``done`` is then never called; the same one again changes
    nothing while it waits, so a row may ask at every repaint until its curve is there (the last ``done`` given is
    the one told). Without an owner every request that differs in its data, chain or frames is one of its own.

    The numbers are worked out once for all chains of a clip (its document, its performance data, its frame rate and
    the engine that draws it) and kept for the last ``KEPT``; at hand, ``done`` is called before this returns.
    Otherwise one thread works them out, the newest owner's clip first. Clips do not interrupt each other: what is
    being worked out is finished unless nobody waits for it any more.

    A request ends with the page it comes from (the session's; else the Studio pages there are): from the moment the
    page closes the thread stops and no ``done`` is called, also not for a request made then (effects given while
    there is no page but a closed one, too). Nor is a ``done`` called whose QObject is deleted."""
    from ..puppet.clip_binding import binding
    if not 0 <= first <= last:
        raise ValueError(f'要的帧必须是 0 ≤ 第一帧 ≤ 最后一帧（现在是 {first!r}、{last!r}）')
    record = session_or_effects.record() if hasattr(session_or_effects, 'record') else binding(session_or_effects)
    kind, _colon, chain = part.partition(':')
    asked = _Request(record, chain if kind == 'chain' else '', first, last, done, _pages(session_or_effects))
    _sways().ask(asked.asks() if owner is None else owner, asked)


def _pages(given) -> tuple:
    """Weak references to the pages a request may come from. The app has one Studio page open at a time."""
    from shiboken6 import isValid
    from ..diagnostics.editor_diagnostics import _PAGES
    page = getattr(given, 'page', None)
    return tuple(weakref.ref(each) for each in (_PAGES if page is None else [page]) if isValid(each))


class _Request:
    """One ``sway``: what is asked for, and whom to tell."""

    def __init__(self, record, chain, first, last, done, pages):
        self.record, self.chain, self.first, self.last, self.done, self.pages = record, chain, first, last, done, pages
        self.key = None                                     # the clip's data and what draws it; None: no chain
        if record is not None and chain:
            from ..puppet.clip_binding import frame_rate, performance_digest
            from ..puppet.picture import renderer_identity
            self.key = record['doc'], performance_digest(record), frame_rate(record), renderer_identity()

    def asks(self):
        return self.key, self.chain, self.first, self.last

    def open(self) -> bool:
        """Whether the page it comes from is still there; True when it comes from none."""
        from shiboken6 import isValid
        pages = [page() for page in self.pages]
        return not pages or any(page is not None and isValid(page) and not getattr(page, '_close_requested', False)
                                for page in pages)

    def tell(self, curves) -> None:
        from shiboken6 import isValid
        owner = getattr(self.done, '__self__', None)
        if not self.open() or isinstance(owner, QObject) and not isValid(owner):
            return
        values = (curves or {}).get(self.chain)
        try:
            self.done(None if values is None else values[self.first:self.last + 1])
        except Exception:
            _log.exception('a sway curve could not be handed over')


class _Run:
    """The thread that works out the curves of one clip's chains, frames 0..``last``."""

    def __init__(self, key, record, last):
        self.key, self.last, self.stopped, self.outcome = key, last, threading.Event(), {}
        self.thread = threading.Thread(target=_work_out, name='puppet-sway', daemon=True,
                                       args=(record, last, self.stopped, self.outcome))
        self.thread.start()

    def serves(self, request) -> bool:
        return request.key == self.key and request.last <= self.last


class _Sways(QObject):
    """The curves at hand, the requests that wait and the run for one clip's; GUI thread only."""

    def __init__(self):
        super().__init__(QCoreApplication.instance())
        self.known = OrderedDict()          # key -> (the last frame, {chain id: an offset per frame from 0 on})
        self.waiting = OrderedDict()        # owner -> _Request, the newest last
        self.run = None                     # the _Run whose thread works, or has ended since the last look
        self.timer = QTimer(self, interval=_LOOK_MS)
        self.timer.timeout.connect(self._look)

    def ask(self, owner, request):
        waits = self.waiting.get(owner)
        if waits is not None and waits.asks() == request.asks():
            waits.done = request.done
            return
        self.waiting.pop(owner, None)
        reached, curves = self.known.get(request.key, (-1, None))
        at_hand = request.key is None or reached >= request.last
        if not at_hand:
            self.waiting[owner] = request
        elif curves is not None:
            self.known.move_to_end(request.key)
        self._settle()
        self._next()
        if at_hand:
            request.tell(curves)

    def _settle(self):
        """Requests of a page that is gone go too, and a run nobody waits for is told to stop."""
        for owner in [owner for owner, request in self.waiting.items() if not request.open()]:
            del self.waiting[owner]
        if self.run is not None and not any(map(self.run.serves, self.waiting.values())):
            self.run.stopped.set()

    def _next(self):
        if self.run is None and self.waiting:
            newest = next(reversed(self.waiting.values()))
            self.run = _Run(newest.key, newest.record, max(
                request.last for request in self.waiting.values() if request.key == newest.key))
        if self.run is None:
            self.timer.stop()
        elif not self.timer.isActive():
            self.timer.start()

    def _look(self):
        self._settle()
        run = self.run
        if run.thread.is_alive():
            return
        self.run, curves, served = None, run.outcome.get('curves'), []
        if curves is not None:
            self.known[run.key] = run.last, curves
            self.known.move_to_end(run.key)
            while len(self.known) > KEPT:
                self.known.popitem(last=False)
        if curves is not None or not run.stopped.is_set():  # else whoever wants it again by now waits for its turn
            served = [self.waiting.pop(owner) for owner, request in list(self.waiting.items()) if run.serves(request)]
        self._next()                                        # before the answers, which may bring new requests
        for request in served:
            request.tell(curves)


_kept: _Sways | None = None


def _sways() -> _Sways:
    global _kept
    from shiboken6 import isValid
    if _kept is None or not isValid(_kept):
        _kept = _Sways()
    return _kept


def _work_out(record, last, stopped, outcome) -> None:
    """The thread of a ``_Run``. ``outcome`` gets 'curves', or nothing."""
    try:
        from ..puppet import physics, picture, rig, store
        document = rig.drawn_document(store.get_document(record['doc']))
        chains = physics.active_chains(document, record)
        positions = picture.simulate({KEY: record}, last, cancelled=stopped.is_set) if chains else {}
        curves = _curves(document, record, chains, positions, last, stopped)
        if curves is not None:
            outcome['curves'] = curves
    except Exception as exc:                                # the lane has logged what is wrong with the engine
        if getattr(exc, 'code', '') != 'cancelled':
            _log.info('no sway curve of puppet %s: %r', record['doc'], exc)


def _curves(document, record, chains, positions, last, stopped) -> dict[str, array] | None:
    """``{chain: the offset of its tip at frames 0..last}`` as ``sway`` describes it; None when told to stop."""
    from ..puppet import pose
    from ..puppet.clip_binding import frame_rate
    nodes = {chain['id']: chain['nodes'] for chain in document['chains'] if chain['id'] in chains}
    rest, above = pose._rest_positions(document), pose.links(document)
    # Only the keys that move the roots, the tips and what they follow are sampled.
    read, left = set(), [pin for ends in nodes.values() for pin in (ends[0], ends[-1])]
    while left:
        pin = left.pop()
        if pin not in read:
            read.add(pin)
            left += [above[pin]] if pin in above else []
    keys = {name: rows for name, rows in (record.get('keys') or {}).items()
            if name.startswith('pin:') and name[len('pin:'):].rpartition('.')[0] in read}
    out = {chain: array('d') for chain in nodes}
    for start in range(0, last + 1, _POSES):
        if stopped.is_set():
            return None
        end = min(start + _POSES - 1, last)
        poses = (pose._poses(document, {'keys': keys}, frame_rate(record), start, end) if keys
                 else [{'pins': {}}] * (end - start + 1))
        for chain, (root, *_between, tip) in nodes.items():
            drawn = positions[tip]
            for n, at in enumerate(poses, start):
                x, y = _place(at['pins'], tip, rest)
                from_x, from_y = _place(at['pins'], root, rest)
                down, right = y - from_y, x - from_x
                length = math.hypot(down, right)
                # Across the chain: (down, -right) / length; a chain of no length: how far to the right.
                out[chain].append(((drawn[2 * n] - x) * down - (drawn[2 * n + 1] - y) * right) / length
                                  if length > 1e-6 else drawn[2 * n] - x)
    return out


def _place(pins, pin, rest) -> tuple[float, float]:
    at = pins.get(pin)
    return rest[pin] if at is None else (at['x'], at['y'])
