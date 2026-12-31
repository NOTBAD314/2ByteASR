"""AI 剪辑稿（cut sheet，2026-12-13）：AI 和人都能读写的一份 JSON，说明片子怎么剪。

一份剪辑稿挂在一个工程旁边（``<工程名>.aicut.json``），工程格式不变。时间轴上的东西都从它编出来
（``cut_compile``），时间轴改过后也能读回成同一种剪辑稿，人手改的地方下次 AI 再改时还在。

本模块只管格式：检查、时间码、锚点换算、把每一镜排到时间轴上的哪一段（``layout``）。纯 Python，
不碰 Qt，不读工程。

格式（``format`` = ``2byteasr-cut/1``）::

    {"format": "2byteasr-cut/1", "title": "...", "fps": 60, "size": [1920, 1080],
     "media": {"pv1": "D:/素材/PV1.mp4", "kv": {"path": "...", "note": "官方宣传图"}},
     "narration": {"drop": [{"cues": ["13", "15"], "why": "重录"},
                            {"vo_from": "03:11.40", "vo_to": "03:15.00", "why": "口误"}]},
     "shots": [
       {"id": "s01", "at": {"cue": "1", "offset": -0.3},
        "picture": [{"media": "pv1", "in": "01:27.0", "out": "01:48.0", "audio": "off"}],
        "layers": [{"kind": "title", "text": "无限速", "at": 0.5, "dur": 3},
                   {"kind": "image", "media": "kv", "at": 0, "dur": "shot", "pos": [0.5, 0.5], "scale": 0.6},
                   {"kind": "placeholder", "text": "待替换：北极熊惊讶", "at": 1, "dur": 2, "pos": [0.8, 0.75]},
                   {"kind": "box", "rect": [0.1, 0.2, 0.3, 0.2], "at": 2, "dur": 2}],
        "sounds": [{"media": "whoosh", "at": 0, "gain": -6}],
        "reason": "为什么这么剪", "quote": "这一镜对着的旁白"}],
     "music": [{"media": "bgm", "from": {"cue": "1"}, "to": {"cue": "21", "edge": "end"}, "gain": -20}],
     "end": {"cue": "256", "edge": "end", "offset": 1.0}}

时间：数字是秒；字符串可写 ``SS.s``、``MM:SS.mmm``、``HH:MM:SS.mmm``、``HH:MM:SS:FF``（帧）。时间轴上的边界
都对齐到 ``fps`` 的帧。

锚点（``at`` / ``from`` / ``to`` / ``end``）：``{"cue": id}`` 某句字幕、``{"quote": "原文片段"}`` 字幕里第一次
出现这段话的那句（从上一镜往后找）、``{"time": "01:23.4"}`` 时间轴时间；都可以加 ``offset``（秒）和
``edge``（``start`` 句首 / ``end`` 句尾）。字符串 ``"cue:12"``、``"quote:..."`` 和时间码是简写。

一镜从它的锚点开始，到下一镜开始为止；最后一镜到 ``end``（缺省：有画面时到最后一句字幕结束后 1 秒，没有画面
时到片子结束）。``picture``
从镜头开头依次铺：写了 ``out`` 或 ``dur`` 的照写，最后一段补满到镜头结束（素材不够长时往前取）。
``audio`` 是 PV 原声：``off`` 只要旁白、``duck`` 压低垫在旁白下、``full`` 原声照放；``opacity`` 小于 1 时画面
变暗（底下是黑的），给居中字卡当垫片。图层的 ``at`` 是从镜头开头算的秒数（也可以是锚点），``dur`` 是秒数、
``"shot"``（到镜头结束）或锚点；``image`` 图层也可以放一段视频（``in`` 是从视频第几秒开始），做分屏或画中画。

``narration.drop`` 删掉配音或录像里不要的段（重录、口误、导演口令）：``cues`` 是首尾两句的编号（含），
``vo_from`` / ``vo_to`` 是录像（配音文件）里的秒数，不是时间轴上的；整份剪辑稿只有这两个这样算。删掉后后面整体前移，
字幕跟着走（工作台原生的波纹删除）。只删段的稿不用写 ``shots``。删过的段留在稿里不会再删，从稿里拿掉也不会回来。

编号（2026-12-22）：每个画面、图层、音效、配乐都有 ``id``（``p1``、``l1``、``s1``、``m1``），由 ``with_ids`` 补上。
``镜头/角色/编号``（``s01/layer/l1``）是一个条目的键，再应用时靠它找回同一个片段。条目也可以写 ``reason``。
剪辑稿只管结构；``zoom``、``transition`` 这类字段不认识，``unknown_fields`` 会说该用哪个工具。
"""
from __future__ import annotations

import copy
import json
import math
import re
import unicodedata
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path

FORMAT = '2byteasr-cut/1'
AUDIO_MODES = ('off', 'duck', 'full')
LAYER_KINDS = ('title', 'image', 'placeholder', 'box')
DUCK_DB = -16.0
DEFAULT_TAIL_MS = 1000
MAX_SHOTS = 2000
MAX_ITEMS = 64                  # picture items, layers or sounds in one shot
# role -> (its list in a shot, the letter its ids begin with, what a person calls it)
ROLES = {'picture': ('picture', 'p', '画面'), 'layer': ('layers', 'l', '图层'), 'sound': ('sounds', 's', '音效')}
MUSIC = 'music'                 # both the shot and the role of a piece of music

_KEY = re.compile(r'[A-Za-z0-9_\-]{1,40}')
_ID = re.compile(r'[A-Za-z0-9_\-.]{1,40}')
_TIMECODE = re.compile(r'(?:(\d+):)?(?:(\d+):)?(\d+(?:\.\d+)?)')
_FRAMES = re.compile(r'(\d+):(\d{1,2}):(\d{1,2})[:;](\d{1,3})')


class CutSheetError(ValueError):
    """The sheet cannot be used; ``problems`` lists every reason, in Chinese, one per line."""

    def __init__(self, problems):
        self.problems = list(problems) if isinstance(problems, (list, tuple)) else [str(problems)]
        super().__init__('\n'.join(self.problems))


# ---------------------------------------------------------------- time

def _preset(name, table):
    from . import text_presets
    text = str(name or '').strip()
    entries = getattr(text_presets, table)
    return next((key for key, entry in entries.items() if text.casefold() == key or text == entry[0]), '') if text else ''


def title_look(name) -> str:
    """A title's ``style``: a text look's key (``variety``) or its name (综艺); '' when it is neither."""
    return _preset(name, 'LOOKS')


def title_anim(name) -> str:
    """A title's ``anim``: a one-click entrance's key (``rise``) or its name (逐字上浮); '' when it is neither."""
    return _preset(name, 'ANIMS')


def preset_names(table) -> str:
    from . import text_presets
    return '、'.join(f'{key}（{entry[0]}）' for key, entry in getattr(text_presets, table).items())


def parse_time(value, fps=None, *, name='时间') -> int:
    """Milliseconds from seconds (number) or a timecode string; ``CutSheetError`` when it is not one."""
    if isinstance(value, bool):
        raise CutSheetError(f'{name} 不是时间：{value!r}')
    if isinstance(value, (int, float)):
        if not math.isfinite(value):
            raise CutSheetError(f'{name} 不是时间：{value!r}')
        return round(value * 1000)
    text = str(value or '').strip()
    negative = text.startswith('-')
    text = text.lstrip('+-').strip()
    frames = _FRAMES.fullmatch(text)
    if frames:
        if not fps:
            raise CutSheetError(f'{name} 用了帧号，但剪辑稿没写 fps')
        hours, minutes, seconds, frame = map(int, frames.groups())
        value_ms = (hours * 3600 + minutes * 60 + seconds) * 1000 + round(frame * 1000 / float(fps))
        return -value_ms if negative else value_ms
    match = _TIMECODE.fullmatch(text)
    if not match:
        raise CutSheetError(f'{name} 不是时间：{value!r}（写秒数或 MM:SS.mmm）')
    first, second, seconds = match.groups()
    hours, minutes = (int(first), int(second)) if second is not None else (0, int(first or 0))
    value_ms = round((hours * 3600 + minutes * 60) * 1000 + float(seconds) * 1000)
    return -value_ms if negative else value_ms


def format_time(ms) -> str:
    """``MM:SS.mmm`` (``H:MM:SS.mmm`` past an hour)."""
    ms = int(round(ms))
    sign = '-' if ms < 0 else ''
    ms = abs(ms)
    hours, rest = divmod(ms, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    seconds, millis = divmod(rest, 1000)
    if hours:
        return f'{sign}{hours}:{minutes:02d}:{seconds:02d}.{millis:03d}'
    return f'{sign}{minutes:02d}:{seconds:02d}.{millis:03d}'


def short_time(ms) -> str:
    """``00:12`` or ``00:12.5``: no more of the clock than a line of a list needs."""
    return format_time(ms).rstrip('0').rstrip('.')


def frame_rate(fps) -> Fraction:
    """23.976 / 29.97 / 59.94 as the NTSC fractions they stand for; other rates as written."""
    value = float(fps)
    for ntsc in (24, 30, 48, 60, 120):
        if abs(value - ntsc * 1000 / 1001) < 0.01:
            return Fraction(ntsc * 1000, 1001)
    return Fraction(value).limit_denominator(1001)


def snap(ms, fps) -> int:
    """``ms`` moved to the nearest frame boundary (whole milliseconds, as the project stores them)."""
    rate = frame_rate(fps)
    frames = round(Fraction(int(round(ms))) * rate / 1000)
    return int(round(frames * 1000 / rate))


# ---------------------------------------------------------------- checking

def load(path) -> dict:
    try:
        return json.loads(Path(path).read_text(encoding='utf-8-sig'))
    except (OSError, ValueError) as exc:
        raise CutSheetError(f'读不了剪辑稿 {path}：{exc}') from exc


def dump(sheet, path) -> None:
    target = Path(path)
    temporary = target.with_name(target.name + '.tmp')
    temporary.write_text(json.dumps(sheet, ensure_ascii=False, indent=1) + '\n', encoding='utf-8', newline='\n')
    temporary.replace(target)


def by_a_person(item) -> bool:
    """An entry the released versions wrote for a clip a person had added. A sheet holds only the AI's things now."""
    return isinstance(item, dict) and item.get('origin') == 'manual'


def _listed(value) -> list:
    return [item for item in value if not by_a_person(item)] if isinstance(value, list) else []


def _bare(item):
    """An item, or a shot with its items, without ids: what it says."""
    if not isinstance(item, dict):
        return item
    lists = {name for name, _letter, _word in ROLES.values()}
    return {name: [_bare(entry) for entry in value] if name in lists and isinstance(value, list) else value
            for name, value in item.items() if name != 'id'}


def _identity(item) -> str:
    return str(item.get('id') or '') if isinstance(item, dict) else ''


def _give_ids(items, old, letter, taken) -> tuple:
    """``(items with an id each, places of the new ones)``: an item keeps its id, or gets that of the same thing in
    ``old``, or one never used."""
    seen, result = set(), []
    for item in items:
        identity = _identity(item)
        result.append(_bare(item) if identity in seen else item)            # copied with its id: another thing
        seen.add(identity)
    seen.discard('')
    left = [item for item in old if _identity(item) not in seen]
    used, fresh = seen | {_identity(item) for item in old} | set(taken), []
    for place, item in enumerate(result):
        if not isinstance(item, dict) or _identity(item):
            continue
        twin = next((known for known in left if _bare(known) == _bare(item)), None)
        if twin is not None:
            left.remove(twin)
            identity = twin['id']
        else:
            fresh.append(place)
            number = 1
            while f'{letter}{number}' in used:
                number += 1
            identity = f'{letter}{number}'
            used.add(identity)
        result[place] = {'id': identity, **_bare(item)}
    return result, fresh


def _name_shots(shots, old) -> None:
    """Give a shot without an id that of the same shot in ``old``, else the one its place stands for."""
    used = {_identity(shot) for shot in shots}
    for shot in shots:
        shot['id'] = _identity(shot)
    left = [shot for shot in old if _identity(shot) not in used]
    for shot in shots:
        twin = next((known for known in left if _bare(known) == _bare(shot)), None) if not shot['id'] else None
        if twin is not None:
            left.remove(twin)
            shot['id'] = twin['id']
            used.add(twin['id'])
    for number, shot in enumerate(shots, 1):
        if not shot['id']:
            while f's{number:02d}' in used:
                number += 1
            shot['id'] = f's{number:02d}'
            used.add(shot['id'])


def with_ids(raw, previous=None, *, taken=()) -> tuple:
    """``(a copy in which every shot, picture, layer, sound and piece of music has an id, warnings)``.

    An id is how the next sheet finds the same clip again. What comes back without one gets the id it had in
    ``previous`` when it says the same; anything else without an id is new, and that is said where there were
    things before, because one of those may have been meant. ``taken``: keys (``shot/role/id``) used earlier,
    a deleted title's among them, which must not become the key of something else."""
    if not isinstance(raw, dict):
        return raw, []
    sheet, warnings = copy.deepcopy(raw), []
    sheet['shots'] = sheet.get('shots') or []           # a sheet that only cuts has none
    old = with_ids(previous)[0] if previous else {}
    old_shots = [shot for shot in old.get('shots') or () if isinstance(shot, dict)]
    shots = [shot for shot in sheet.get('shots') or () if isinstance(shot, dict)] if isinstance(sheet.get('shots'), list) else []
    _name_shots(shots, old_shots)
    known = {shot['id']: shot for shot in old_shots}

    def number(owner, name, role, letter, shot_id, before, where):
        if not isinstance(owner.get(name), list):
            return
        start = f'{shot_id}/{role}/'
        owner[name], fresh = _give_ids(_listed(owner[name]), before, letter,
                                     {key[len(start):] for key in taken if key.startswith(start)})
        if before:
            warnings.extend(f'{where} {place + 1} 没写 id，当作新加的（{start}{owner[name][place]["id"]}）；'
                            '改原来的条目要把它的 id 一起带回来' for place in fresh)
    for shot in shots:
        for role, (name, letter, word) in ROLES.items():
            number(shot, name, role, letter, shot['id'], _listed(known.get(shot['id'], {}).get(name)),
                   f'镜头 {shot["id"]} {word}')
    number(sheet, 'music', MUSIC, 'm', MUSIC, _listed(old.get('music')), 'music')
    return sheet, warnings


def item_keys(sheet) -> list:
    """``shot/role/id`` of everything in a sheet that went through ``with_ids``, in its order."""
    found = [f'{shot["id"]}/{role}/{item["id"]}' for shot in sheet.get('shots') or ()
             for role, (name, _letter, _word) in ROLES.items() for item in shot.get(name) or ()]
    return found + [f'{MUSIC}/{MUSIC}/{item["id"]}' for item in sheet.get('music') or ()]


def is_item_key(key) -> bool:
    """A key of the AI's table that a cut sheet gave, not one of another tool's."""
    parts = str(key).split('/')
    return len(parts) == 3 and (parts[1] in ROLES or parts[:2] == [MUSIC, MUSIC])


_NOTES = ('id', 'reason', 'note')
_CARD = ('kind', 'at', 'dur', 'pos', 'scale', 'opacity', 'text', 'size', 'color', 'style', *_NOTES)
_KNOWN = {
    'sheet': ('format', 'title', 'fps', 'size', 'media', 'narration', 'shots', 'music', 'end', 'note', 'brief',
              'conversation', 'compiled'),
    'drop': ('cues', 'vo_from', 'vo_to', 'why'),
    'shot': ('at', 'picture', 'layers', 'sounds', 'quote', *_NOTES),
    'picture': ('media', 'in', 'out', 'dur', 'speed', 'audio', 'gain', 'opacity', 'fit', 'placeholder', *_NOTES),
    'title': (*_CARD, 'anim'), 'placeholder': _CARD,
    'image': ('kind', 'media', 'fallback', 'in', 'at', 'dur', 'pos', 'scale', 'opacity', *_NOTES),
    'box': ('kind', 'rect', 'color', 'width', 'at', 'dur', *_NOTES),
    'sound': ('media', 'at', 'in', 'dur', 'gain', *_NOTES),
    'music': ('media', 'from', 'to', 'in', 'gain', *_NOTES)}
_INSTEAD = (
    (('zoom', 'camera', 'camera_move', 'pan', 'push', 'move', 'keyframes'), '推拉镜头请用 camera_move'),
    (('transition', 'transitions', 'transition_in', 'transition_out'), '转场请用 add_transition'),
    (('effect', 'effects', 'fx', 'fxstack', 'filter', 'filters', 'shake', 'blur', 'flash'), '效果请用 add_effect'),
    (('volume', 'db', 'gain_db'), '音量写 gain'), (('animation', 'enter', 'entrance'), '入场动画写 anim'))


def unknown_fields(raw) -> list:
    """One line for every field no part of the cut reads, with the tool or the field to use instead: they were
    dropped in silence, and the AI took its zoom for done. The same field in many places is one line."""
    found = {}

    def look(value, kind, where):
        if isinstance(value, dict):
            for name in value:
                if name not in _KNOWN[kind]:
                    found.setdefault((kind, str(name)), []).append(where)
    if not isinstance(raw, dict):
        return []
    look(raw, 'sheet', '剪辑稿')
    narration = raw.get('narration')
    for number, drop in enumerate(_listed(narration.get('drop')) if isinstance(narration, dict) else (), 1):
        look(drop, 'drop', f'narration.drop 第 {number} 条')
    for number, shot in enumerate(_listed(raw.get('shots')), 1):
        if not isinstance(shot, dict):
            continue
        shot_id = _identity(shot) or f's{number:02d}'
        look(shot, 'shot', f'镜头 {shot_id}')
        for role, (name, _letter, word) in ROLES.items():
            for index, item in enumerate(_listed(shot.get(name)), 1):
                kind = str(item.get('kind')) if role == 'layer' and isinstance(item, dict) else role
                if kind in _KNOWN:                          # an unknown kind is a problem ``clean`` names
                    look(item, kind, f'镜头 {shot_id} {word} {index}')
    for index, item in enumerate(_listed(raw.get('music')), 1):
        look(item, 'music', f'music 第 {index} 条')
    lines = []
    for (kind, name), places in found.items():
        where = '、'.join(places[:3]) + (f' 等 {len(places)} 处' if len(places) > 3 else '')
        instead = next((words for names, words in _INSTEAD if name.casefold() in names),
                       '能写的：' + '、'.join(_KNOWN[kind]))
        lines.append(f'{where} 的 {name} 不认识；{instead}')
    return lines


def _anchor(value, fps, name, problems):
    if value is None:
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return {'time': parse_time(value, fps, name=name), 'offset': 0, 'edge': 'start'}
    if isinstance(value, str):
        text = value.strip()
        if text.startswith('cue:'):
            value = {'cue': text[4:].strip()}
        elif text.startswith('quote:'):
            value = {'quote': text[6:].strip()}
        else:
            try:
                return {'time': parse_time(text, fps, name=name), 'offset': 0, 'edge': 'start'}
            except CutSheetError as exc:
                problems.append(f'{name}：{exc}')
                return None
    if not isinstance(value, dict):
        problems.append(f'{name} 不是锚点：{value!r}')
        return None
    result = {'offset': 0, 'edge': str(value.get('edge') or 'start')}
    if result['edge'] not in ('start', 'end'):
        problems.append(f'{name} 的 edge 只能是 start 或 end')
    try:
        result['offset'] = parse_time(value.get('offset', 0), fps, name=f'{name} 的 offset')
        kinds = [key for key in ('cue', 'quote', 'time') if value.get(key) not in (None, '')]
        if len(kinds) != 1:
            problems.append(f'{name} 要写 cue、quote、time 其中一个')
            return None
        if kinds[0] == 'time':
            result['time'] = parse_time(value['time'], fps, name=name)
        else:
            result[kinds[0]] = str(value[kinds[0]]).strip()
    except CutSheetError as exc:
        problems.extend(f'{name}：{line}' for line in exc.problems)
        return None
    return result


def _length(value, fps, name, problems, *, allow_shot=True):
    """Seconds → ms, ``'shot'`` → ``'shot'``, an anchor → the anchor; None when absent."""
    if value is None:
        return None
    if allow_shot and value == 'shot':
        return 'shot'
    if isinstance(value, dict) or (isinstance(value, str) and value.startswith(('cue:', 'quote:'))):
        anchor = _anchor(value, fps, name, problems)
        return {'until': anchor} if anchor else None
    try:
        length = parse_time(value, fps, name=name)
    except CutSheetError as exc:
        problems.extend(exc.problems)
        return None
    if length <= 0:
        problems.append(f'{name} 要大于 0')
        return None
    return length


def _time(value, fps, name, problems, default=0):
    try:
        return parse_time(value, fps, name=name) if value is not None else default
    except CutSheetError as exc:
        problems.extend(exc.problems)
        return default


def _pair(value, name, problems, low, high, default):
    if value is None:
        return list(default)
    if (not isinstance(value, (list, tuple)) or len(value) != 2
            or not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in value)):
        problems.append(f'{name} 要写成 [x, y]')
        return list(default)
    return [max(low, min(high, float(v))) for v in value]


def _number(value, name, problems, low, high, default):
    if value is None:
        return default
    if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value):
        problems.append(f'{name} 要写数字')
        return default
    return max(low, min(high, float(value)))


def _media_key(value, media, name, problems):
    key = str(value or '').strip()
    if key not in media:
        problems.append(f'{name} 用了没登记的素材「{key}」（先写进 media）')
        return None
    return key


def _named(item, where, problems) -> dict:
    """What every item of a sheet may say about itself."""
    said = {name: str(item[name]) for name in ('id', 'reason') if item.get(name)}
    if not _ID.fullmatch(said.get('id', 'x')):
        problems.append(f'{where} 的 id 含特殊字符')
    return said


def _entries(owner, name, where, problems) -> list:
    """A list of the sheet without what a person had added; one thing written without its brackets is a problem."""
    value = owner.get(name) or []
    if not isinstance(value, list):
        problems.append(f'{where} 的 {name} 要写成列表 [ … ]')
    return _listed(value)


def _drops(narration, fps, problems) -> list:
    drops = []
    for number, entry in enumerate((narration or {}).get('drop') or [], 1):
        name = f'narration.drop 第 {number} 条'
        if not isinstance(entry, dict):
            problems.append(f'{name} 不是对象')
            continue
        why = str(entry.get('why') or '')
        if entry.get('cues') is not None:
            cues = entry['cues']
            if isinstance(cues, (str, int)):
                cues = [cues, cues]
            if not isinstance(cues, (list, tuple)) or len(cues) not in (1, 2):
                problems.append(f'{name} 的 cues 要写成 [首句, 尾句]')
                continue
            drops.append({'cues': [str(cues[0]), str(cues[-1])], 'why': why})
        else:
            try:
                start = parse_time(entry.get('vo_from'), fps, name=f'{name} 的 vo_from')
                end = parse_time(entry.get('vo_to'), fps, name=f'{name} 的 vo_to')
            except CutSheetError as exc:
                problems.extend(exc.problems)
                continue
            if end <= start:
                problems.append(f'{name} 的 vo_to 要晚于 vo_from')
                continue
            drops.append({'vo_from': start, 'vo_to': end, 'why': why})
    return drops


def drops_of(sheet) -> list:
    """The ``narration.drop`` of an earlier sheet as ``clean`` writes it, whatever has become of the rest."""
    return _drops(sheet.get('narration'), sheet.get('fps') or 30, [])


def clean(sheet, *, base_dir=None) -> dict:
    """The sheet checked and filled in (times in ms, paths absolute). ``CutSheetError`` lists every problem."""
    problems = []
    if not isinstance(sheet, dict):
        raise CutSheetError('剪辑稿不是 JSON 对象')
    if sheet.get('format') != FORMAT:
        problems.append(f'format 要写 "{FORMAT}"')
    fps = sheet.get('fps', 30)
    if not isinstance(fps, (int, float)) or isinstance(fps, bool) or not 1 <= fps <= 240:
        problems.append('fps 要在 1 到 240 之间')
        fps = 30
    size = sheet.get('size', [1920, 1080])
    if (not isinstance(size, (list, tuple)) or len(size) != 2
            or not all(isinstance(v, int) and 16 <= v <= 8192 for v in size)):
        problems.append('size 要写成 [宽, 高]（整数像素）')
        size = [1920, 1080]
    base = Path(base_dir) if base_dir else None
    media = {}
    raw_media = sheet.get('media') or {}
    if not isinstance(raw_media, dict):
        problems.append('media 要写成 {"名字": "路径"}')
        raw_media = {}
    for key, entry in raw_media.items():
        if not _KEY.fullmatch(str(key)):
            problems.append(f'素材名「{key}」只能用英文字母、数字、- 和 _')
            continue
        record = {'path': entry} if isinstance(entry, str) else dict(entry) if isinstance(entry, dict) else None
        if not record or not str(record.get('path') or '').strip():
            problems.append(f'素材「{key}」没有路径')
            continue
        path = Path(str(record['path']).strip())
        if not path.is_absolute() and base is not None:
            path = base / path
        media[key] = {'path': str(path), 'note': str(record.get('note') or '')}
    before = len(problems)
    drops = _drops(sheet.get('narration'), fps, problems)
    shots, seen = [], set()
    raw_shots = sheet.get('shots') or []
    if not isinstance(raw_shots, list) or not raw_shots and not drops and len(problems) == before:
        problems.append('shots 至少要有一镜；只删段、不放画面时可以不写 shots，把要删的段写进 narration.drop')
        raw_shots = []
    if len(raw_shots) > MAX_SHOTS:
        problems.append(f'镜头太多（最多 {MAX_SHOTS}）')
        raw_shots = raw_shots[:MAX_SHOTS]
    for number, raw in enumerate(raw_shots, 1):
        if not isinstance(raw, dict):
            problems.append(f'第 {number} 镜不是对象')
            continue
        shot_id = str(raw.get('id') or f's{number:02d}')
        name = f'镜头 {shot_id}'
        if not _ID.fullmatch(shot_id) or shot_id in seen:
            problems.append(f'{name} 的 id 重复或含特殊字符')
        seen.add(shot_id)
        at = _anchor(raw.get('at'), fps, f'{name} 的 at', problems)
        if at is None and number > 1:
            problems.append(f'{name} 没写 at（从哪句旁白开始）')
        shot = {'id': shot_id, 'at': at, 'picture': [], 'layers': [], 'sounds': [],
                'reason': str(raw.get('reason') or ''), 'quote': str(raw.get('quote') or '')}
        for index, item in enumerate(_entries(raw, 'picture', name, problems)[:MAX_ITEMS]):
            where = f'{name} 画面 {index + 1}'
            if not isinstance(item, dict):
                problems.append(f'{where} 不是对象')
                continue
            if item.get('placeholder'):
                shot['picture'].append({**_named(item, where, problems), 'placeholder': str(item['placeholder'])[:200],
                                        'dur': _length(item.get('dur'), fps, f'{where} 的 dur', problems,
                                                       allow_shot=False)})
                continue
            key = _media_key(item.get('media'), media, where, problems)
            try:
                source_in = parse_time(item.get('in', 0), fps, name=f'{where} 的 in')
                source_out = parse_time(item['out'], fps, name=f'{where} 的 out') if item.get('out') is not None else None
            except CutSheetError as exc:
                problems.extend(exc.problems)
                continue
            if source_in < 0 or (source_out is not None and source_out <= source_in):
                problems.append(f'{where} 的 out 要晚于 in')
                continue
            audio = str(item.get('audio') or 'off')
            if audio not in AUDIO_MODES:
                problems.append(f'{where} 的 audio 只能是 off、duck、full')
                audio = 'off'
            if key:
                shot['picture'].append({
                    **_named(item, where, problems), 'media': key, 'in': source_in, 'out': source_out,
                    'dur': _length(item.get('dur'), fps, f'{where} 的 dur', problems, allow_shot=False),
                    'speed': _number(item.get('speed'), f'{where} 的 speed', problems, .1, 8., 1.),
                    'audio': audio, 'gain': _number(item.get('gain'), f'{where} 的 gain', problems, -60., 24., None),
                    'opacity': _number(item.get('opacity'), f'{where} 的 opacity', problems, 0., 1., 1.),
                    'fit': str(item.get('fit') or 'cover') if item.get('fit') in (None, 'cover', 'contain', 'stretch')
                    else 'cover'})
        for index, item in enumerate(_entries(raw, 'layers', name, problems)[:MAX_ITEMS]):
            where = f'{name} 图层 {index + 1}'
            if not isinstance(item, dict) or item.get('kind') not in LAYER_KINDS:
                problems.append(f'{where} 的 kind 只能是 {"、".join(LAYER_KINDS)}')
                continue
            kind = item['kind']
            layer = {**_named(item, where, problems), 'kind': kind,
                     'at': (_anchor(item['at'], fps, f'{where} 的 at', problems)
                            if isinstance(item.get('at'), dict) or (isinstance(item.get('at'), str)
                                                                     and item['at'].startswith(('cue:', 'quote:')))
                            else _time(item.get('at'), fps, f'{where} 的 at', problems)),
                     'dur': _length(item.get('dur', 'shot'), fps, f'{where} 的 dur', problems) or 'shot',
                     'pos': _pair(item.get('pos'), f'{where} 的 pos', problems, -1., 2., (.5, .5)),
                     'scale': _number(item.get('scale'), f'{where} 的 scale', problems, .02, 10., 1.),
                     'opacity': _number(item.get('opacity'), f'{where} 的 opacity', problems, 0., 1., 1.)}
            if kind in ('title', 'placeholder'):
                text = str(item.get('text') or '').strip()
                if not text:
                    problems.append(f'{where} 没写 text')
                layer.update(text=text[:500], size=_number(item.get('size'), f'{where} 的 size', problems, 8., 600.,
                                                           None),
                             color=str(item.get('color') or ''), style=str(item.get('style') or ''))
                if kind == 'title':
                    layer['anim'] = str(item.get('anim') or '')
            if kind == 'image':
                layer['media'] = _media_key(item.get('media'), media, where, problems)
                layer['fallback'] = str(item.get('fallback') or '')
                layer['in'] = _time(item.get('in'), fps, f'{where} 的 in', problems)   # a video shown as a picture
            if kind == 'box':
                rect = item.get('rect')
                if (not isinstance(rect, (list, tuple)) or len(rect) != 4
                        or not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in rect)):
                    problems.append(f'{where} 的 rect 要写成 [x, y, 宽, 高]（画面比例 0–1）')
                    rect = [.25, .25, .5, .5]
                layer.update(rect=[float(v) for v in rect], color=str(item.get('color') or '#ff3b30'),
                             width=_number(item.get('width'), f'{where} 的 width', problems, 1., 80., 8.))
            shot['layers'].append(layer)
        for index, item in enumerate(_entries(raw, 'sounds', name, problems)[:MAX_ITEMS]):
            where = f'{name} 音效 {index + 1}'
            if not isinstance(item, dict):
                problems.append(f'{where} 不是对象')
                continue
            key = str(item.get('media') or '').strip()
            shot['sounds'].append({
                **_named(item, where, problems), 'media': key if key in media else None,
                'missing': '' if key in media else (str(item.get('note') or '') or key),
                'at': _time(item.get('at'), fps, f'{where} 的 at', problems),
                'in': _time(item.get('in'), fps, f'{where} 的 in', problems),
                'dur': _length(item.get('dur'), fps, f'{where} 的 dur', problems, allow_shot=False),
                'gain': _number(item.get('gain'), f'{where} 的 gain', problems, -60., 24., 0.)})
        shots.append(shot)
    music = []
    for index, item in enumerate(_entries(sheet, 'music', '剪辑稿', problems), 1):
        where = f'music 第 {index} 条'
        if not isinstance(item, dict):
            problems.append(f'{where} 不是对象')
            continue
        key = str(item.get('media') or '').strip()
        music.append({**_named(item, where, problems), 'media': key if key in media else None,
                      'missing': '' if key in media else (str(item.get('note') or '') or key),
                      'from': _anchor(item.get('from', 0), fps, f'{where} 的 from', problems),
                      'to': _anchor(item.get('to'), fps, f'{where} 的 to', problems),
                      'in': _time(item.get('in'), fps, f'{where} 的 in', problems),
                      'gain': _number(item.get('gain'), f'{where} 的 gain', problems, -60., 24., -18.)})
    end = _anchor(sheet.get('end'), fps, 'end', problems)
    if problems:
        raise CutSheetError(problems)
    return {'format': FORMAT, 'title': str(sheet.get('title') or ''), 'fps': fps, 'size': list(size),
            'media': media, 'narration': {'drop': drops}, 'shots': shots, 'music': music, 'end': end}


# ---------------------------------------------------------------- anchors

def _plain(text) -> str:
    """Text without spaces, punctuation or case, for finding a quote in a caption."""
    return ''.join(ch for ch in unicodedata.normalize('NFKC', str(text)).casefold()
                   if not unicodedata.category(ch).startswith(('P', 'Z', 'S', 'C')))


@dataclass(frozen=True)
class Cue:
    id: str
    start_ms: int
    end_ms: int
    text: str


class Anchors:
    """Turns anchors into timeline milliseconds against the captions as they stand on the timeline."""

    def __init__(self, cues, fps):
        self.cues = sorted((Cue(str(c.id), int(c.start_ms), int(c.end_ms), str(c.text)) for c in cues),
                           key=lambda c: (c.start_ms, c.end_ms))
        self.index = {cue.id: number for number, cue in enumerate(self.cues)}
        self.plain = [_plain(cue.text) for cue in self.cues]
        self.fps = fps
        self.cursor = 0                         # where the next quote search starts (the last shot's caption)

    def cue_at(self, anchor):
        """The caption an anchor names, or None (a time anchor, or a caption that is gone)."""
        if 'cue' in anchor:
            number = self.index.get(anchor['cue'])
            return None if number is None else self.cues[number]
        if 'quote' in anchor:
            number = self._find(anchor['quote'])
            return None if number is None else self.cues[number]
        return None

    def _find(self, quote):
        wanted = _plain(quote)
        if not wanted:
            return None
        for order in (range(self.cursor, len(self.cues)), range(0, self.cursor)):
            for number in order:
                if wanted in self.plain[number]:
                    return number
        # Across two captions: the quote may span a line break the recogniser made.
        for number in range(len(self.cues) - 1):
            if wanted in self.plain[number] + self.plain[number + 1]:
                return number
        return None

    def resolve(self, anchor, name='锚点', *, advance=False) -> int:
        if 'time' in anchor:
            return snap(anchor['time'] + anchor.get('offset', 0), self.fps)
        if 'cue' in anchor:
            number = self.index.get(anchor['cue'])
            if number is None:
                raise CutSheetError(f'{name}：找不到第 {anchor["cue"]} 句字幕（可能已随配音删掉）')
        else:
            number = self._find(anchor['quote'])
            if number is None:
                raise CutSheetError(f'{name}：字幕里找不到「{anchor["quote"]}」')
        if advance:
            self.cursor = number
        cue = self.cues[number]
        edge = cue.end_ms if anchor.get('edge') == 'end' else cue.start_ms
        return snap(max(0, edge + anchor.get('offset', 0)), self.fps)


# ---------------------------------------------------------------- layout

@dataclass
class Placement:
    """One thing on the timeline: where it goes and what it shows."""
    shot: str
    role: str                   # picture / layer / sound / music
    index: int
    start_ms: int
    end_ms: int
    media: str | None = None    # media key
    source_in_ms: int = 0
    source_out_ms: int = 0
    speed: float = 1.
    item: dict = field(default_factory=dict)

    @property
    def key(self) -> str:
        """``shot/role/id``: how the AI's table names it."""
        return f'{self.shot}/{self.role}/{self.item.get("id") or self.index + 1}'


@dataclass
class Layout:
    shots: list                 # [(shot id, start ms, end ms)]
    placements: list
    end_ms: int
    warnings: list
    missing: list               # [(shot id, what)] media the sheet wants but does not have
    sheet: dict = field(default_factory=dict)           # the checked sheet this is the layout of


def _kept(item, words) -> dict:
    """A placeholder card in the place of ``item``, still that item."""
    return {**{name: item[name] for name in ('id', 'reason') if name in item}, 'placeholder': words}


def _starts(sheet, anchors, problems) -> list:
    """Where each shot begins, in the sheet's order."""
    starts = []
    for shot in sheet['shots']:
        try:
            start = anchors.resolve(shot['at'], f'镜头 {shot["id"]}', advance=True) if shot['at'] else 0
        except CutSheetError as exc:
            problems.extend(exc.problems)
            start = starts[-1] if starts else 0
        if starts and start < starts[-1]:
            problems.append(f'镜头 {shot["id"]} 开始于 {format_time(start)}，早于上一镜 {format_time(starts[-1])}')
        starts.append(start)
    return starts


def shot_starts(sheet, cues) -> dict:
    """``{shot id: ms}`` for a checked sheet on these captions; empty when one of its anchors is gone."""
    problems = []
    starts = _starts(sheet, Anchors(cues, sheet['fps']), problems)
    return {} if problems else {shot['id']: start for shot, start in zip(sheet['shots'], starts)}


def layout(sheet, cues, *, durations, narration_end_ms) -> Layout:
    """Where every picture, layer and sound of a checked sheet goes on the timeline.

    ``cues`` are the captions in timeline time (after the narration edits), ``durations`` the
    length in ms of each media key (0 for a still picture: any length), ``narration_end_ms`` where the
    narration ends on the timeline."""
    fps = sheet['fps']
    anchors = Anchors(cues, fps)
    problems, warnings, missing = [], [], []
    starts = _starts(sheet, anchors, problems)
    tail = DEFAULT_TAIL_MS if sheet['shots'] and sheet['shots'][-1]['picture'] else 0        # without one it is black
    try:
        end = (anchors.resolve(sheet['end'], 'end') if sheet.get('end')
               else snap(max([narration_end_ms] + [c.end_ms for c in anchors.cues]) + tail, fps))
    except CutSheetError as exc:
        problems.extend(exc.problems)
        end = snap(narration_end_ms + tail, fps)
    if starts and end <= starts[-1]:
        problems.append(f'片尾 {format_time(end)} 不晚于最后一镜开始 {format_time(starts[-1])}')
    if problems:
        raise CutSheetError(problems)
    spans = [(shot['id'], start, starts[i + 1] if i + 1 < len(starts) else end)
             for i, (shot, start) in enumerate(zip(sheet['shots'], starts))]
    placements = []
    for shot, (shot_id, start, stop) in zip(sheet['shots'], spans):
        pictures = _picture(shot, start, stop, durations, fps, warnings)
        missing.extend((shot_id, p.item['placeholder'].removeprefix('待替换：')) for p in pictures
                       if 'placeholder' in p.item)
        placements.extend(pictures)
        for index, layer in enumerate(shot['layers']):
            try:
                begin = (anchors.resolve(layer['at'], f'镜头 {shot_id} 图层 {index + 1}')
                         if isinstance(layer['at'], dict) else snap(start + layer['at'], fps))
                length = layer['dur']
                finish = (stop if length == 'shot'
                          else anchors.resolve(length['until'], f'镜头 {shot_id} 图层 {index + 1}')
                          if isinstance(length, dict) else snap(begin + length, fps))
            except CutSheetError as exc:
                problems.extend(exc.problems)
                continue
            begin, finish = max(0, begin), min(end, finish)
            if finish <= begin:
                warnings.append(f'镜头 {shot_id} 图层 {index + 1} 落在镜头外或长度为 0，没放')
                continue
            item = dict(layer)
            if layer['kind'] == 'image' and (not layer.get('media') or durations.get(layer['media']) is None):
                what = layer.get('fallback') or (sheet['media'].get(layer.get('media') or '', {}).get('note')
                                                 or layer.get('media') or '图片')
                item = dict(layer, kind='placeholder', text=f'待替换：{what}')
            if item['kind'] == 'title':
                for name, known, table in (('style', title_look, 'LOOKS'), ('anim', title_anim, 'ANIMS')):
                    if item.get(name) and not known(item[name]):
                        warnings.append(f'镜头 {shot_id} 图层 {index + 1} 的 {name}「{item[name]}」不认识，按默认字卡做；'
                                        f'能用的：{preset_names(table)}')
            if item['kind'] == 'placeholder':
                missing.append((shot_id, item['text'].removeprefix('待替换：')))
            source_in = item.get('in', 0) if item['kind'] == 'image' else 0
            length = durations.get(item.get('media')) if item['kind'] == 'image' else 0
            if length and source_in + (finish - begin) > length:
                source_in = max(0, length - (finish - begin))
                finish = begin + min(finish - begin, length)
            placements.append(Placement(shot_id, 'layer', index, begin, finish, item.get('media'), source_in,
                                        source_in + finish - begin, item=item))
        for index, sound in enumerate(shot['sounds']):
            begin = snap(start + sound['at'], fps)
            if not sound['media'] or durations.get(sound['media']) is None:
                missing.append((shot_id, f'音效：{sound["missing"] or "未命名"}'))
                continue
            available = max(0, durations[sound['media']] - sound['in'])
            length = min(available, sound['dur'] if isinstance(sound['dur'], int) else available)
            if length <= 0:
                warnings.append(f'镜头 {shot_id} 音效 {index + 1} 起点超出文件长度，没放')
                continue
            finish = min(end, snap(begin + length, fps))
            placements.append(Placement(shot_id, 'sound', index, begin, finish, sound['media'], sound['in'],
                                        sound['in'] + finish - begin, item=dict(sound)))
    for index, track in enumerate(sheet['music']):
        try:
            begin = anchors.resolve(track['from'], f'music 第 {index + 1} 条') if track['from'] else 0
            finish = anchors.resolve(track['to'], f'music 第 {index + 1} 条') if track['to'] else end
        except CutSheetError as exc:
            problems.extend(exc.problems)
            continue
        if not track['media'] or durations.get(track['media']) is None:
            missing.append((MUSIC, f'配乐：{track["missing"] or "未命名"}'))
            continue
        available = max(0, durations[track['media']] - track['in'])
        finish = min(finish, begin + available, end)
        if finish > begin:
            placements.append(Placement(MUSIC, MUSIC, index, begin, finish, track['media'], track['in'],
                                        track['in'] + finish - begin, item=dict(track)))
    if problems:
        raise CutSheetError(problems)
    return Layout(spans, placements, end, warnings, missing, sheet)


def _picture(shot, start, stop, durations, fps, warnings):
    """Lay the shot's picture items end to end from ``start``; the last one fills up to ``stop``."""
    span = stop - start
    if span <= 0 or not shot['picture']:
        return []
    items, cursor, result = shot['picture'], start, []
    for index, item in enumerate(items):
        if cursor >= stop:
            warnings.append(f'镜头 {shot["id"]} 画面 {index + 1} 放不下（镜头只有 {span / 1000:.2f} 秒），没放')
            break
        last = index == len(items) - 1
        speed = item.get('speed', 1.)
        if 'placeholder' in item:
            want = stop - cursor if last or not item.get('dur') else item['dur']
            finish = min(stop, snap(cursor + want, fps))
            result.append(Placement(shot['id'], 'picture', index, cursor, finish, None,
                                    item=_kept(item, item['placeholder'])))
            cursor = finish
            continue
        media_length = durations.get(item['media'])
        if media_length is None:
            warnings.append(f'镜头 {shot["id"]} 画面 {index + 1} 的素材「{item["media"]}」打不开，换成占位卡')
            finish = stop if last else min(stop, snap(cursor + (item.get('dur') or 3000), fps))
            result.append(Placement(shot['id'], 'picture', index, cursor, finish, None,
                                    item=_kept(item, f'待替换：素材 {item["media"]} 打不开')))
            cursor = finish
            continue
        if item.get('dur'):
            length = item['dur']
        elif item['out'] is not None:
            length = round((item['out'] - item['in']) / speed)
        else:
            length = stop - cursor
        if last:
            length = stop - cursor
        finish = min(stop, snap(cursor + length, fps))
        need = round((finish - cursor) * speed)
        source_in = item['in']
        if media_length and source_in + need > media_length:
            if need > media_length:
                warnings.append(f'镜头 {shot["id"]} 画面 {index + 1} 素材只有 {media_length / 1000:.1f} 秒，'
                                f'不够铺满 {need / 1000:.1f} 秒，后面留空')
                need = media_length
                finish = cursor + round(need / speed)
            source_in = max(0, media_length - need)
            if source_in != item['in']:
                warnings.append(f'镜头 {shot["id"]} 画面 {index + 1} 从 {format_time(item["in"])} 往后不够长，'
                                f'改从 {format_time(source_in)} 开始')
        result.append(Placement(shot['id'], 'picture', index, cursor, finish, item['media'], source_in,
                                source_in + need, speed, item=dict(item)))
        cursor = finish
    return result
