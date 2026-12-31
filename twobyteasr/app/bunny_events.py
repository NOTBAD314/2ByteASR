"""When 兔白 speaks up on her own, and what she says (2026-11-18, phase 3).

User (2026-11-18): she should be there by default, so people know she exists without looking for
「问问兔白」, and help more actively; and it must be possible to turn that off.

Everything here is decided on this computer from words written in this file: a hint never calls
the text AI. Only when the user presses one of a hint's buttons does the question go to the chat
(and from there to their AI, like any question they type).

* ``HINTS``: what can happen in the software -> her words and up to two buttons;
* ``decide``: whether a hint may be shown now (the user's level, cooldowns, a cap per start, and
  silence for a week after the same kind was closed twice);
* the user's choices (``load`` / ``save``): she stays in the window or not, hints for everything /
  only when something went wrong / never, and 「今天先别出来」.

No Qt. ``bunny_resident`` shows the hints and calls ``decide`` / ``dismissed``.
"""
from __future__ import annotations

import random
import time
from dataclasses import dataclass, field

KEY = 'bunny_hints'
MODES = ('all', 'errors', 'off')
MODE_LABELS = {'all': '全部（做完、出错、小窍门都说）', 'errors': '只在出错时', 'off': '关闭（不主动说话）'}
DEFAULTS = {'resident': True, 'hide_in_studio': True, 'animate': True, 'mode': 'all', 'quiet_day': '', 'intro': False, 'closed': {}, 'place': None}
MIN_GAP_S = 45.0             # between two hints of the everyday kind
SESSION_CAP = 8              # everyday hints per start of the software
CLOSED_TWICE_QUIET_S = 7 * 24 * 3600.0
CLOSES_BEFORE_QUIET = 2
SAID_LIMIT = 160             # of an error dialog's own words, in the question she is asked


@dataclass(frozen=True)
class Hint:
    key: str
    lines: tuple                      # variants; one is picked. ``{name}`` fields come from the event's facts
    buttons: tuple = ()               # ((label, question), …) at most two; the question goes to the chat
    urgent: bool = False              # something went wrong: shown at 「只在出错时」 too, no gap or cap
    cooldown_s: float = 600.0
    per_session: int = 2
    mood: str = 'happy'
    act: str = ''


HINTS = {hint.key: hint for hint in (
    Hint('first_run',
         ('你好小兔纸，我是 **兔白**，住在这软件里陪你做字幕。不会用、找不到按钮或出了错都可以问我；不想我待着，右键点我就能走开。',),
         (('带我看看怎么用', '我第一次用，怎么从头做一份字幕？'), ('先不用', '')),
         cooldown_s=0, per_session=1, act='hello'),
    Hint('recognition_done',
         ('识别好了，直接导出或者进工作台改都行。',
          '^^好耶^^，字幕出来了，要不要我先扫一遍有没有漏的？',
          '跑完了，我去边上歇会儿，结果点进去就能看。'),
         (('帮我检查字幕', '帮我检查一下这次的字幕'), ('接下来做什么？', '识别完成了，接下来该做什么？')),
         cooldown_s=120, per_session=4, mood='excited', act='cheer'),
    Hint('recognition_review',
         ('识别好了，有 {count} 处想让你确认一下，==不是出错==，按 **R** 进审核模式逐条看就行。',
          '跑完了！还有 {count} 处待复核，按 **R** 进审核模式，1–4 键很快能过完。'),
         (('带我去审核', '带我去审核模式，逐条确认需复核项'), ('为什么要复核？', '为什么会有需复核项？')),
         cooldown_s=120, per_session=4, mood='happy'),
    Hint('recognition_partial',
         ('字幕能用了，不过还有一小部分没补回来，结果页写了在哪几秒，点进去就能只重试那一段。',
          '识别只完成了一部分：结果页列着缺的位置，要我帮你看看怎么处理吗？'),
         (('还缺哪里？', '这次识别哪些地方没有字幕？该怎么处理？'), ('先不用', '')),
         cooldown_s=120, per_session=4, mood='happy'),
    Hint('recognition_unfinished',
         ('字幕能用了，不过有一步没有跑完，结果页写了是哪一步，点进去就能补做。',
          '字幕已经有了，还有一步没做完。要我帮你看看是哪一步吗？'),
         (('是哪一步？', '这次识别哪一步没有完成？该怎么补做？'), ('先不用', '')),
         cooldown_s=120, per_session=4, mood='happy'),
    Hint('recognition_failed',
         ('这次识别没跑成。先别急着再点一次，我翻下记录看看卡在哪了。',
          '识别失败了……不是你点错，要我帮你查下原因吗？'),
         (('帮我看看原因', '上次识别为什么失败？帮我查一下原因和解决办法'), ('知道了', '')),
         urgent=True, cooldown_s=60, per_session=6, mood='sorry', act='startled'),
    Hint('error_dialog',
         ('刚才弹了个提示：「{title}」。看不懂直接问我。',),
         (('这是什么意思？', '刚才弹出的提示「{said}」是什么意思，该怎么办？'), ('没事', '')),
         urgent=True, cooldown_s=90, per_session=6, mood='surprised', act='startled'),
    Hint('idle_page',
         ('{tip}',),
         (), cooldown_s=900, per_session=3),
    Hint('no_text_ai',
         ('我现在还没接文字 AI，只能帮你找按钮在哪。配好文字 AI 就能聊天、查问题和直接动手干活了。',),
         (('怎么设置？', '怎么设置文字 AI？'), ('以后再说', '')),
         cooldown_s=24 * 3600.0, per_session=1),
    Hint('welcome_back',
         ('回来啦。上次做到「{name}」，接着弄还是开新的？',
          '上次的「{name}」还留着呢，要我直接帮你打开吗？'),
         (('打开上次的工程', '帮我打开最近编辑的那个工程'), ('今天做新的', '')),
         cooldown_s=0, per_session=1, act='hello'),
    Hint('welcome_plain',
         ('来了？我就在边上，开工吧。', '又见面了，有事叫我，没事聊两句也行。',
          '兔白到位，今天做什么片子？'),
         (), cooldown_s=0, per_session=1, act='hello'),
    Hint('level_up',
         ('{line}',),
         (), cooldown_s=0, per_session=2, mood='shy', act='love'),
    Hint('mutter',
         ('__……胡萝卜行动，今日进度 +0.01%__　啊，你什么都没听见！',
          '__偷偷啃一小口 Token……__　咳，没偷吃，在待命。',
          '__要是全世界视频都用兔白字幕……__　没、没什么，走神了。',
          '刚数了下钥匙扣大军……好像还是只有我一个。',
          '__那排按钮好整齐，真想推倒一排……__ 咳，我乖着呢。',
          '__光标停着不动了，好想跳上去踩一下……__',
          '__等下忙完了，能顺手摸下头吗……__',
          '刚差点把设置齿轮拧反，还好及时拧回来了。',
          '__今天要是全搞定，多啃一口零食不过分吧……__'),
         (), cooldown_s=1800, per_session=2, mood='teasing', act='smirk'),
    Hint('late_night',
         ('这么晚了还在改啊……这段弄完早点睡，别熬太狠。',
          '夜深了，盯屏幕久了眼睛酸，做完这截去歇着吧。'),
         (), cooldown_s=24 * 3600.0, per_session=1, mood='comfort', act='sleepy'),
)}


PLACE_RULE = 2


def load() -> dict:
    from .onboarding import load_state
    stored = load_state().get(KEY)
    merged = dict(DEFAULTS, closed={})
    if isinstance(stored, dict):
        for key in ('resident', 'hide_in_studio', 'animate'):
            if isinstance(stored.get(key), bool):
                merged[key] = stored[key]
        if stored.get('mode') in MODES:
            merged['mode'] = stored['mode']
        merged['quiet_day'] = str(stored.get('quiet_day') or '')
        merged['intro'] = stored.get('intro') is True
        closed = stored.get('closed')
        if isinstance(closed, dict):
            merged['closed'] = {str(key): [int(row[0]), float(row[1])] for key, row in closed.items()
                                if isinstance(row, (list, tuple)) and len(row) == 2 and key in HINTS}
        # 2026-11-19: a place kept before PLACE_RULE 2 may be where a wrong jump between screens
        # left her (the upper left), not where the user put her: she starts in her corner again.
        place = stored.get('place') if stored.get('place_rule') == PLACE_RULE else None
        if isinstance(place, (list, tuple)) and len(place) == 2 and all(isinstance(v, (int, float)) for v in place):
            merged['place'] = [int(place[0]), int(place[1])]
    return merged


def save(values: dict) -> None:
    from .onboarding import load_state, save_state
    kept = {name: values[name] for name in DEFAULTS if name in values}
    save_state(dict(load_state(), **{KEY: dict(load(), **kept, place_rule=PLACE_RULE)}))


def today() -> str:
    return time.strftime('%Y-%m-%d')


def auto_visible(window, values=None) -> bool:
    """Only project loading and the editor opt out. The library is a normal page."""
    prefs = load() if values is None else values
    if not resident_wanted(prefs):
        return False
    if not prefs.get('hide_in_studio', True):
        return True
    loading = getattr(window, '_studio_loading_session', None)
    if getattr(loading, 'state', '') in ('preparing', 'finishing', 'failed'):
        return not getattr(loading, 'path', '')
    studio = getattr(window, '_studio_page_instance', None)
    pages = getattr(window, 'pages', None)
    if studio is None or pages is None or pages.currentWidget() is not studio:
        return True
    layers = getattr(studio, 'workspace_layers', None)
    if layers is not None:
        return layers.currentWidget() is getattr(studio, 'studio_empty', None)
    return getattr(studio, 'project', None) is None


def resident_wanted(values: dict | None = None) -> bool:
    """She stays in the window: the switch is on and it is not a 「今天先别出来」 day."""
    values = load() if values is None else values
    return bool(values['resident']) and values['quiet_day'] != today()


@dataclass
class Session:
    """What this start of the software has already shown."""
    shown: dict = field(default_factory=dict)          # key -> [count, last time]
    last_everyday: float = -1e9
    everyday: int = 0


def decide(event: str, values: dict, session: Session, now: float | None = None) -> Hint | None:
    """The hint for ``event`` when she may say it now, else None. Nothing is recorded here."""
    hint = HINTS.get(event)
    now = time.time() if now is None else now
    if hint is None or values['mode'] == 'off' or not resident_wanted(values):
        return None
    if values['mode'] == 'errors' and not hint.urgent:
        return None
    if event == 'first_run' and values['intro']:
        return None
    closes, until = values['closed'].get(event, (0, 0.0))
    if closes >= CLOSES_BEFORE_QUIET and now < until:
        return None
    count, last = session.shown.get(event, (0, -1e9))
    if count >= hint.per_session or now - last < hint.cooldown_s:
        return None
    if not hint.urgent and event != 'first_run':
        if session.everyday >= SESSION_CAP or now - session.last_everyday < MIN_GAP_S:
            return None
    return hint


def shown(event: str, session: Session, now: float | None = None) -> None:
    hint = HINTS[event]
    now = time.time() if now is None else now
    count, _last = session.shown.get(event, (0, 0.0))
    session.shown[event] = [count + 1, now]
    if not hint.urgent:
        session.everyday += 1
        session.last_everyday = now
    if event == 'first_run':
        save({'intro': True})


def dismissed(event: str, now: float | None = None) -> None:
    """The user closed this hint with ×: the second time, that kind is quiet for a week."""
    if event not in HINTS:
        return
    now = time.time() if now is None else now
    values = load()
    closes, until = values['closed'].get(event, (0, 0.0))
    closes = 1 if (closes >= CLOSES_BEFORE_QUIET and now >= until) else closes + 1
    values['closed'][event] = [closes, now + CLOSED_TWICE_QUIET_S if closes >= CLOSES_BEFORE_QUIET else 0.0]
    save({'closed': values['closed']})


def used(event: str) -> None:
    """A button was pressed: that kind of hint is welcome, forget earlier closes."""
    values = load()
    if values['closed'].pop(event, None) is not None:
        save({'closed': values['closed']})


# ---- what just happened (2026-11-18, phase 5) ---------------------------------------------------
# A short memory of this start of the software: an error box that was closed, a recognition that
# finished or failed. The chat hands it to the AI with the next question (「最近发生的事」), so
# "what was that just now?" needs no explaining. In memory only; gone when the app closes.
RECENT_KEEP, RECENT_S, RECENT_CHARS = 6, 1800.0, 150
_recent: list = []           # [time, words]


def remember(words: str, now: float | None = None) -> None:
    words = _clean(words, RECENT_CHARS)
    if not words:
        return
    now = time.time() if now is None else now
    if _recent and _recent[-1][1] == words and now - _recent[-1][0] < 30:
        return                                       # the same box twice in a row
    _recent.append([now, words])
    del _recent[:-RECENT_KEEP]


def recent_text(now: float | None = None) -> str:
    """The last half hour's happenings, oldest first, as one line ('' when there were none)."""
    now = time.time() if now is None else now
    rows = []
    for at, words in _recent:
        age = now - at
        if 0 <= age <= RECENT_S:
            when = '刚才' if age < 90 else f'{int(age // 60)} 分钟前'
            rows.append(f'{when}{words}')
    return '；'.join(rows)


def forget_recent() -> None:
    del _recent[:]


def _clean(text, limit: int) -> str:
    text = ' '.join(str(text or '').split()).replace('{', '（').replace('}', '）')
    return text if len(text) <= limit else text[:limit - 1] + '…'


def wording(hint: Hint, facts: dict | None = None) -> tuple:
    """(her line, ((label, question), …)) with the event's facts filled in."""
    facts = {name: _clean(value, SAID_LIMIT) for name, value in (facts or {}).items()}
    try:
        line = random.choice(hint.lines).format(**facts)
        buttons = tuple((label, question.format(**facts)) for label, question in hint.buttons)
    except (KeyError, IndexError):
        return '', ()
    return line, buttons


def outcome_event(status: str, review_count: int = 0, *, missing: bool = True) -> tuple:
    """A finished recognition's report status -> (event, facts) or ('', {}).

    ``missing``: words are missing somewhere; else a step (AI proofreading, …) did not finish.
    """
    status = str(status or '')
    if status in ('failed', 'interrupted', 'needs_recovery', 'empty_result'):
        return 'recognition_failed', {}
    if status in ('partial', 'partial_recovery'):
        return 'recognition_partial' if missing else 'recognition_unfinished', {}
    if status in ('completed', 'ok', 'success', 'done'):
        return ('recognition_review', {'count': int(review_count)}) if review_count else ('recognition_done', {})
    return '', {}


__all__ = ['DEFAULTS', 'HINTS', 'Hint', 'MODES', 'MODE_LABELS', 'Session', 'decide', 'dismissed', 'forget_recent',
           'load', 'outcome_event', 'recent_text', 'remember', 'resident_wanted', 'save', 'shown', 'today', 'used',
           'wording']
