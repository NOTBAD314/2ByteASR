"""Which step an export is really in: for its window, its log and the record of a standstill.

2026-12-23: the page said "0 %, caption 1/478, checking that the media can be decoded" for over a
minute while a worker was copying the project. The page shows what is entered here, by the code
that does the work, with how far it is and how long each finished step took.

The renderers do not have to know about this: their ordinary progress messages move an export from
one step to the next (``observe``). Code with work of its own before the first picture calls
``enter_step``; without an export around it that does nothing.
"""
from __future__ import annotations

from collections import OrderedDict
from contextlib import contextmanager
from contextvars import ContextVar
from threading import Lock
from time import monotonic

# Step -> (what the page says, the pipeline stage it belongs to).
STEPS = OrderedDict(
    capture=('读取工程', 'prepare_project'),
    snapshot=('建立渲染快照', 'prepare_project'),
    clips=('整理视频片段', 'prepare_project'),
    table=('读取源视频', 'prepare_project'),
    media=('检查源视频', 'prepare_project'),
    styles=('排好字幕样式', 'prepare_project'),
    ass=('生成字幕文件', 'prepare_project'),
    motion=('渲染字幕画面', 'advanced_render'),
    plan=('建立画面处理计划', 'prepare_project'),
    launch=('启动编码器', 'encode'),
    first_frame=('等待第一帧', 'encode'),
    encode=('正在编码', 'encode'),
    mux=('封装文件', 'mux'),
    validate=('检查成片', 'validate'),
)
# No percentage yet. Drawing captions in the browser takes minutes and counts its own pictures, so it has one.
BEFORE_ENCODING = frozenset(('capture', 'snapshot', 'clips', 'table', 'media', 'styles', 'ass', 'plan', 'launch', 'first_frame'))
# No "caption 1 of 478" yet either.
NOTHING_ENCODED = BEFORE_ENCODING | {'motion'}
_BY_STAGE = dict(prepare_subtitles='ass', advanced_render='motion', mux='mux', validate='validate', publish='mux')
REPORT_EVERY_S = .12

_CURRENT = ContextVar('studio_export_steps', default=None)


def _moving(payload):
    """An encoder message that carries at least one encoded picture."""
    from .studio_render import parse_ffmpeg_out_time_seconds
    try:
        if int(float(payload.get('frame') or 0)) > 0:
            return True
    except (TypeError, ValueError):
        pass
    return (parse_ffmpeg_out_time_seconds(payload) or 0) > 0 or float(payload.get('percent') or 0) > 0


def describe_step(payload):
    """What the page says under the stages: how far this step is. '' leaves the message alone."""
    from ..i18n import tr
    step, done, total = payload.get('step'), payload.get('step_done'), payload.get('step_total')
    if step == 'table' and total:
        return tr('正在读取源视频每一帧的位置：{done} / {total}', done=_clock(done), total=_clock(total))
    if step == 'media' and total:
        return tr('正在把源视频完整解码一遍，核对每一帧都能用：{done} / {total}（同一个文件只做这一次）',
                  done=_clock(done), total=_clock(total))
    if step == 'styles' and total:
        return tr('正在排第 {done} / {total} 条字幕', done=int(float(done or 0)), total=int(float(total)))
    if step == 'ass' and total:
        return tr('正在生成 {total} 条字幕的字幕文件', total=int(float(total)))
    return {'clips': tr('正在整理要用到的视频片段'), 'snapshot': tr('正在定格这次导出要用的内容，之后改工程不影响这部影片'),
            'launch': tr('正在启动编码器'), 'first_frame': tr('编码器已启动，正在等第一帧画面')}.get(step, '')


def _clock(seconds):
    seconds = max(0, int(float(seconds or 0)))
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f'{hours}:{minutes:02d}:{seconds:02d}' if hours else f'{minutes:02d}:{seconds:02d}'


class ExportSteps:
    """One export's steps. The worker enters them; any thread may read ``state``."""

    def __init__(self, report=None, *, log=None, clock=monotonic):
        self._report, self._log, self._clock = report, log, clock
        self._lock = Lock()
        self.current = ''
        self.began = self.beat = clock()
        self.done = self.total = None
        self.media = ''
        self.finished = []                  # (step, seconds), in the order they ended
        self.run_log = None                 # the export's own log directory, once it has one
        self._told = 0.
        self._mark = None

    # -- what the work says --------------------------------------------------------------

    def enter(self, step, message='', *, done=None, total=None, media=None, quiet=False):
        label, stage = STEPS[step]
        now = self._clock()
        with self._lock:
            changed = step != self.current
            if changed:
                self._end(now)
                self.current, self.began = step, now
            self.beat, self.done, self.total = now, done, total
            if media is not None:
                self.media = media
            speak = changed or now - self._told >= REPORT_EVERY_S
            if speak:
                self._told = now
        if speak and not quiet and self._report is not None:
            from .studio_render import export_progress
            # Only a step that takes long has a percentage of its own; the short ones just say what they do.
            share = 100. * min(done or 0, total) / total if total and step in ('table', 'media') else None
            where = {} if total is None else dict(step_done=done or 0, step_total=total)
            self._report(export_progress(stage, message=message, percent=share, step=step, stage_label=label, **where))

    def _end(self, now):
        if self.current:
            row = self.current, round(now - self.began, 3)
            self.finished.append(row)
            if self._log is not None:
                self._log(*row)

    def alive(self):
        """The work goes on, with nothing new to say."""
        self.beat = self._clock()

    def observe(self, payload):
        """A renderer's own progress message, with the step it belongs to filled in."""
        if not isinstance(payload, dict) or payload.get('step') or not payload.get('stage'):
            return payload
        stage = payload['stage']
        if stage == 'encode' or stage == 'compose_video':
            if _moving(payload) or self.current == 'encode':
                step = 'encode'
            elif stage == 'encode':
                step = 'first_frame' if self.current == 'first_frame' else 'launch'
            else:
                step = 'plan'
        elif stage == 'prepare_project':
            step = self.current if STEPS.get(self.current, ('', ''))[1] == 'prepare_project' else 'plan'
        else:
            step = _BY_STAGE.get(stage, self.current or 'plan')
        if step == 'ass' and self.current == 'encode':
            step = 'encode'                 # pieces of one film are prepared while others encode
        # FFmpeg reports every half second whether or not a picture came out: only news counts as a beat.
        mark = stage, *(payload.get(key) for key in ('frame', 'out_time_us', 'out_time', 'percent', 'message'))
        if step != self.current:
            self.enter(step, quiet=True)
        elif mark != self._mark:
            self.alive()
        self._mark = mark
        payload = dict(payload, step=step)
        if step in BEFORE_ENCODING:
            payload['stage_label'] = STEPS[step][0]
        return payload

    def close(self):
        with self._lock:
            self._end(self._clock())
            self.current = ''

    # -- what others read ----------------------------------------------------------------

    def state(self):
        with self._lock:
            now = self._clock()
            return dict(step=self.current, step_seconds=round(now - self.began, 3), beat_age_s=round(now - self.beat, 3),
                        done=self.done, total=self.total, media=self.media, finished=list(self.finished))


def current_steps():
    return _CURRENT.get()


def enter_step(step, message='', **where):
    steps = _CURRENT.get()
    if steps is not None:
        steps.enter(step, message, **where)


def encoder_started():
    """The final encoder's process exists; its first picture is still to come."""
    steps = _CURRENT.get()
    if steps is not None and steps.current != 'encode':
        steps.enter('first_frame')


@contextmanager
def export_steps(steps):
    """``steps`` belong to everything this thread does inside."""
    token = _CURRENT.set(steps)
    try:
        yield steps
    finally:
        _CURRENT.reset(token)
        steps.close()
