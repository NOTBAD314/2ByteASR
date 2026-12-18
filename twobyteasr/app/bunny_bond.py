"""How well 兔白 and this user know each other (2026-11-18, phase 4).

User (2026-11-18): she should feel alive and give something back emotionally. Part of that is that
she is not a stranger every time: the more they have done together, the more familiar she talks.

Counted on this computer only, never sent anywhere as numbers: questions asked, recognitions she saw
finish, the days they met. From these comes a level; the chat tells the AI the level in one line
(``inner_line``), her greeting changes with it (``greeting``), and reaching a new level is said once
(``bunny_events`` 「level_up」). No tasks, points or rewards are shown to the user.

Only while 「让兔白记住我的习惯」 is on (``bunny_permissions`` ``remember``); with it off nothing is
counted and she stays at the first level. No Qt.
"""
from __future__ import annotations

import random
import time

KEY = 'bunny_bond'
WEIGHTS = {'chat': 1, 'done': 5, 'day': 3}
LEVELS = (               # (points from, name, how she talks at this level)
    (0, '刚认识', '还有点客气，会认真自我介绍；逗人只是轻轻的。'),
    (15, '熟起来了', '说话放松了，可以多一点调皮和傲娇，会主动问一句最近在做什么。'),
    (60, '老搭档', '像老朋友：会翻旧账、互相吐槽，夸人更具体，偶尔撒娇要夸奖。'),
    (150, '最好的朋友', '最亲近：最放得开、最会接梗，也最会在对方累的时候先关心人；但从不越界、不黏人。'),
)
GREETINGS = (
    (('嗨，我是兔白。', '住在这软件里，改字幕、找按钮都能喊我。'),
     ('第一次见，小兔纸。', '有搞不定的地方直接甩过来，我手脚快得很。'),
     ('钥匙扣兔白报到！', '别看我平时爱乱逛，干正事还是靠谱的。'),
     ('刚打开软件吧？', '拖个视频进来试试，哪步卡壳了我指给你看。'),
     ('哟，新朋友。', '不会用就问，想聊两句也行，我就在窗口边上。')),
    (('哟，又来了。', '今天开新片，还是接着改上次那条？'),
     ('来得正好！', '刚把窗口转完一圈，正闲着呢，干哪摊？'),
     ('回来啦，小兔纸。', '有活就派，没活我先在旁边晃会儿。'),
     ('刚坐下吧？', '先听写还是直接进工作台，你说一声。'),
     ('嘿，今天也来了。', '上次那条弄完没？没弄完接着来。'),
     ('差点把边上按钮碰歪……', '咳，没事，先干正事吗？')),
    (('老搭档来了。', '说吧，今天盯着哪条片子？'),
     ('才没等你呢。', '~~其实往窗口这边看了两眼~~ 先开工吧。'),
     ('终于开机了！', '找词改句我熟得很，要干嘛直说。'),
     ('哟，气色不错嘛。', '今天速战速决，还是慢慢磨？'),
     ('准点报到。', '放心，真出岔子我肯定帮你接住。'),
     ('角落都巡完了，一切正常。', '小兔纸，开干？')),
    (('小兔纸，等你半天了。', '先干活，还是先聊两句？'),
     ('可算来了！', '__胡萝卜行动今天进度还是 0.01%__ 咳，正事要紧。'),
     ('老样子？', '跑新片、调样式还是查毛病，你点个头就行。'),
     ('^^哇^^，总算上线了。', '再不来我都要把窗口逛第三圈了。'),
     ('就知道你今天会来。', '位置留着呢，先打开哪个？'),
     ('先说好啊。', '今天不许熬太晚，我盯着时间呢。')),
)
SOFT_GREETINGS = (
    (('你好，我是兔白。', '有不会的地方，直接问我就好。'),
     ('初次见面，小兔纸。', '我就待在旁边，需要帮忙叫我一声。'),
     ('刚来吗？', '慢慢看没关系，卡住了随时问兔白。')),
    (('回来啦。', '今天想先弄哪一段？'),
     ('又见面了，小兔纸。', '有事叫我，没事我安静待着。'),
     ('来啦～', '今天也慢慢来，不着急。'),
     ('刚打开软件吗？', '我准备好了，随时可以开始。')),
    (('老搭档来了。', '今天要先做什么？'),
     ('刚好有空，没等多久。', '~~多看了几次时间~~ 开始吧。'),
     ('辛苦了，小兔纸。', '今天也一起把字幕理顺吧。'),
     ('又见面了～', '你定先做哪个，我跟着你。')),
    (('等到你了，小兔纸。', '今天想先工作，还是歇一会聊聊天？'),
     ('来啦。', '__秘密计划进度还是 0.01%__ 咳，先做字幕吧。'),
     ('又见面了，真好。', '累了就先停一停，我都在。'),
     ('辛苦了～', '先喝口水，等你想开始了再动。')),
)
LEVEL_UP = (
    '',
    '跟你混熟了不少……以后说话我就不客气了啊。',
    '一起做完这么多片子了，行吧，老搭档这名号我认了。',
    '^^欧耶^^，跟你待一块儿最自在。~~刚那句不算，别记着啊~~',
)
SOFT_LEVEL_UP = (
    '',
    '好像跟你熟起来了……以后说话可以随便一点吗？',
    '一起做过这么多字幕了，勉强承认你是老搭档。',
    '^^欧耶^^，小兔纸已经是兔白最好的朋友了。别笑啊。',
)
_LAST_GREETING: tuple = ()


def _allowed() -> bool:
    try:
        from . import bunny_permissions
        return bool(bunny_permissions.load().get('remember', True))
    except Exception:  # noqa: BLE001 - unreadable choices: count nothing
        return False


def load() -> dict:
    from .onboarding import load_state
    stored = load_state().get(KEY)
    values = {'chat': 0, 'done': 0, 'day': 0, 'last_day': '', 'told': 0, 'welcomed': ''}
    if isinstance(stored, dict):
        for name in ('chat', 'done', 'day', 'told'):
            try:
                values[name] = max(0, int(stored.get(name) or 0))
            except (TypeError, ValueError):
                pass
        values['last_day'] = str(stored.get('last_day') or '')
        values['welcomed'] = str(stored.get('welcomed') or '')
    return values


def _save(values: dict) -> None:
    from .onboarding import load_state, save_state
    save_state(dict(load_state(), **{KEY: values}))


def points(values: dict | None = None) -> int:
    values = load() if values is None else values
    return sum(values[name] * weight for name, weight in WEIGHTS.items())


def level(values: dict | None = None) -> int:
    score = points(values)
    return max(index for index, (start, _name, _how) in enumerate(LEVELS) if score >= start)


def note(kind: str, today: str | None = None) -> int:
    """One more ``chat`` or ``done``; a new day is counted with it. Returns the level now."""
    if kind not in ('chat', 'done') or not _allowed():
        return level()
    values = load()
    values[kind] += 1
    today = time.strftime('%Y-%m-%d') if today is None else today
    if values['last_day'] != today:
        values['last_day'] = today
        values['day'] += 1
    _save(values)
    return level(values)


def _style_name(style: str | None = None) -> str:
    if style in ('lively', 'soft'):
        return style
    try:
        from . import bunny_permissions
        return bunny_permissions.current_style()
    except Exception:  # noqa: BLE001
        return 'lively'


def level_up_line(style: str | None = None) -> str:
    """Her words for a level reached but not yet said ('' when there is none); saying it is recorded."""
    values = load()
    now = level(values)
    if now <= values['told'] or not _allowed():
        return ''
    values['told'] = now
    _save(values)
    lines = SOFT_LEVEL_UP if _style_name(style) == 'soft' else LEVEL_UP
    return lines[now]


def welcome_due(today: str | None = None) -> bool:
    """Once a day, from the second level on: she may greet the user back at the start. Recorded."""
    if not _allowed():
        return False
    values = load()
    today = time.strftime('%Y-%m-%d') if today is None else today
    if level(values) < 1 or values['welcomed'] == today:
        return False
    values['welcomed'] = today
    _save(values)
    return True


def greeting(rng=random, style: str | None = None) -> tuple:
    global _LAST_GREETING
    table = SOFT_GREETINGS if _style_name(style) == 'soft' else GREETINGS
    choices = list(table[level()])
    fresh = [item for item in choices if item != _LAST_GREETING] or choices
    picked = rng.choice(fresh)
    _LAST_GREETING = picked
    return picked


def inner_line() -> str:
    """One line for the AI about how familiar she is with this user."""
    index = level()
    _start, name, how = LEVELS[index]
    return f'- 和小兔纸的熟悉度：{name}（第 {index + 1} 级，共 {len(LEVELS)} 级）。{how}'


def clear() -> None:
    from .onboarding import load_state, save_state
    save_state({key: value for key, value in load_state().items() if key != KEY})


__all__ = ['GREETINGS', 'LEVELS', 'LEVEL_UP', 'SOFT_GREETINGS', 'SOFT_LEVEL_UP', 'clear', 'greeting',
           'inner_line', 'level', 'level_up_line', 'load', 'note', 'points', 'welcome_due']
