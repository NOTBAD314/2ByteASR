"""When SAM 2.1 is loaded ahead of the first box.

2026-12-23 (user): after ten minutes in the workbench the first box still waited ten seconds under the
words 「暂缓预热」. The model was only loaded on a machine with nothing to do at that very moment: graphics
card under 35 %, no video being encoded, decoder under 5 %, 4 GB of video memory free, nothing moved for
five seconds. A browser tab, a screen recording or a game in the background answered "no" every time, the
panel never said why, and the mask tool itself got the same answer.

The schedule here has three steps. For the first while only a quiet machine will do. After that a busy
graphics card or an edit now and then no longer count, only missing room does, and the reason is kept and
shown. The mask tool, open or under the pointer, asks at once. No Qt and no waiting in here: the window's
timer asks, the clock is handed in.
"""
from __future__ import annotations

from time import monotonic

SMART, ENTER, DEMAND, SMALL = 'auto', 'enter', 'demand', 'low'
POLICIES = {SMART: '智能预热', ENTER: '优先速度', SMALL: '节省显存', DEMAND: '手动载入与释放'}
POLICY_HINTS = {SMART: '打开影片后，等电脑空下来就在后台载入；拿起蒙版工具会马上载入。',
                ENTER: '一进工作台就在后台载入，播放和剪辑时也照样载入，放得下就一直留着。',
                SMALL: '用到才载入，两分钟不用就让出显存，每次重新用都要等。',
                DEMAND: '按「载入」才载入，一直留到按「释放显存」。没载入时直接框选也会载入，那一次要等。'}
SETTING = 'object_mask/preheat'

STILL = 5.          # seconds in which nothing may have moved, at first
PATIENCE = 40.      # after this long an edit, a pointer or a busy graphics card no longer puts it off
LIMIT = 120.        # after this long neither does playback
RETRY = (5., 5., 10., 20., 30.)
SPEED_RETRY = 5.    # 优先速度: looks again this often while something is in the way

# What the model is doing, in the words the panel and the settings page show.
STATES = {'none': '未载入', 'loading': '准备中', 'ready': '已就绪', 'held': '因资源不足暂缓',
          'released': '已释放', 'failed': '载入失败'}
SHORTAGE = ('working', 'room', 'queue', 'busy', 'memory', 'video')


live = None         # weak reference to the open workbench's mask controller, for the settings page


def state_of(*, loaded, loading, released, reason):
    """One of ``STATES``. A reason is there only while something will ask again."""
    if loaded:
        return 'ready'
    if loading:
        return 'loading'
    if reason == 'failed':
        return 'failed'
    if released:
        return 'released'
    return 'held' if reason in SHORTAGE else 'none'

REASONS = {
    'moving': '等你停一下手再载入',
    'playing': '正在播放，停下来就载入',
    'working': '正在识别或导出，做完就载入',
    'room': '识别或别的模型正在用显卡，做完就载入',
    'queue': '别的显卡任务还没做完，做完就载入',
    'busy': '显卡正忙，空下来就载入',
    'memory': '空闲内存不够，腾出来就载入',
    'video': '空闲显存不够，腾出来就载入',
    'unknown': '读不到显卡状态，过一会儿直接载入',
    'failed': '上次没有载入成功，会再试',
    'missing': '',
}
SHORT = {'moving': '等空闲', 'playing': '等播放停下', 'working': '等识别或导出', 'room': '等显卡', 'queue': '等显卡', 'busy': '等显卡',
         'memory': '内存不够', 'video': '显存不够', 'unknown': '等空闲', 'failed': '会再试'}


def policy_of(value):
    """A stored or older choice as one of the four; anything unknown is the default."""
    return {'keep': ENTER}.get(value, value if value in POLICIES else SMART)


def _store():
    from PySide6.QtCore import QSettings
    return QSettings('2ByteASR', '2ByteASR')


_saved = None


def load_policy():
    """The stored choice, read once; the settings page and the mask panel both write through ``save_policy``."""
    global _saved
    if _saved is None:
        _saved = policy_of(_store().value(SETTING, SMART))
    return _saved


def save_policy(policy):
    global _saved
    _saved = policy_of(policy)
    _store().setValue(SETTING, _saved)


class Schedule:
    """Answers "load it now, and how carefully?" and remembers why not."""

    def __init__(self, clock=monotonic):
        self.clock = clock
        self.film = None
        self.began = self.next = 0.
        self.reason = self.detail = ''
        self.tries = 0
        self.urgent = False
        self._sample, self._since = None, 0.

    def enter(self, film):
        """The film the workbench shows; another one starts the wait again."""
        if film != self.film:
            self.film, self.began = film, self.clock()
            self.next = 0.
            self.reason = self.detail = ''
            self.tries, self.urgent, self._sample = 0, False, None

    def hurry(self):
        """The mask tool is open, or the pointer rests on it."""
        if not self.urgent:
            self.urgent, self.next = True, 0.

    def relax(self):
        """It was closed, or the pointer went on."""
        self.urgent = False

    def stage(self, policy, sample, *, playing=False, working=False, held=False, room=False):
        """'still' / 'patient' / 'urgent' when the model may be asked for now, else None.

        ``sample`` is what an edit or a seek changes; ``held``: a button or a dialog is in use;
        ``working``: recognition or an export runs (not passed when the user just opened the mask tool).
        ``room``: a large model needs the card (``gpu_room``). Not even the open tool loads ahead then; a box does.
        """
        now = self.clock()
        if sample != self._sample:
            self._sample, self._since = sample, now
        if policy in (DEMAND, SMALL) or self.film is None or now < self.next:
            return None
        if working:                                 # the app's own heavy work ends, and must not be slowed
            return self._not('working')
        if room:
            return self._not('room')
        if self.urgent:
            return 'urgent'
        waited = now - self.began
        if policy == ENTER:                         # nothing but a real shortage or the app's own heavy work
            return 'patient'
        if playing and waited < LIMIT:
            return self._not('playing')
        if waited < PATIENCE:
            if held or now - self._since < STILL:
                return self._not('moving')
            return 'still'
        return 'patient'

    def by_hand(self, room=False):
        """「载入」 was pressed: only the card being needed elsewhere, or a try a moment ago, puts it off."""
        if room:
            return self._not('room')
        return 'urgent' if self.clock() >= self.next else None

    def _not(self, reason):
        self.reason, self.detail = reason, ''
        return None

    def refused(self, reason, detail='', policy=SMART):
        """Asked, and something was in the way: it is asked again, a little later each time."""
        self.reason, self.detail = reason, detail
        delay = (min(600., 60. * 2**self.tries) if reason == 'failed' else
                 SPEED_RETRY if policy == ENTER else RETRY[0] if self.urgent else RETRY[min(self.tries, len(RETRY)-1)])
        self.next = self.clock() + delay
        self.tries += 1

    def done(self):
        self.reason = self.detail = ''
        self.tries, self.next, self.urgent = 0, 0., False

    def words(self):
        """Why it has not been loaded yet, for the tooltip, in the interface language."""
        from ..i18n import tr
        text = str(tr(REASONS.get(self.reason, '')))
        return str(tr('{reason}（{detail}）', reason=text, detail=self.detail)) if text and self.detail else text

    def short(self):
        from ..i18n import tr
        return str(tr(SHORT.get(self.reason, '等空闲')))


class FrameTries:
    """How often the frame on screen is prepared again after it did not work: later each time, then not until
    another frame is there (2026-12-23: a frame that failed was sent to the graphics card every 1.2 seconds)."""

    WAITS = (1., 5., 15.)

    def __init__(self, clock=monotonic):
        self.clock = clock
        self.frame, self.failures, self.next = None, 0, 0.

    def allowed(self, frame):
        if frame != self.frame:
            self.frame, self.failures, self.next = frame, 0, 0.
        return self.failures <= len(self.WAITS) and self.clock() >= self.next

    def failed(self, frame):
        """The seconds until the next try, or None when this frame is left alone."""
        self.allowed(frame)
        self.failures += 1
        if self.failures > len(self.WAITS):
            return None
        wait = self.WAITS[self.failures-1]
        self.next = self.clock() + wait
        return wait
