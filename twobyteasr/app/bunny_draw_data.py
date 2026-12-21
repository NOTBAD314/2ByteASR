"""What 兔白's drawings are made of (2026-12-21): the project's real numbers, the ready-made cards, the page itself.

An answer may carry one ready-made card (``card`` in her JSON). The AI only names the kind and writes the words;
every number about the project is filled in here, so a card cannot show a figure nobody counted. A drawing of her
own (``app/bunny_draw_ai``) gets the same numbers as ``tubai.data``. Subtitle text goes into the page on this
computer only; what an AI may read stays with ``bunny_permissions``.

Every card also has a plain-words version (``card_words``) for the chat's history, for copying, and for a computer
where the drawing browser does not run. No Qt.
"""
from __future__ import annotations

import base64
import json
import math
import re
import unicodedata
from functools import lru_cache

KINDS = ('map', 'lanes', 'numbers', 'steps', 'compare', 'chart', 'diff', 'check', 'size', 'style')
NEEDS_PROJECT = {'map', 'lanes', 'size'}
FONT_ADDRESSES = {f'https://tubai.invalid/sans-{weight}.woff': f'sans-{weight}.woff' for weight in (500, 800)}
MAX_CUES, CUE_CHARS = 6000, 60
KEPT_CHARS = 8000                                   # a card longer than this is kept with the chat as it was written
_COLOUR = re.compile(r'#[0-9a-fA-F]{6}')
# whose picture stands beside a model's name
_LOGOS = (('moss', 'openmoss'), ('qwen', 'qwen'), ('千问', 'qwen'), ('cohere', 'cohere'), ('firered', 'firered'),
          ('whisper', 'openai'), ('parakeet', 'nvidia'), ('canary', 'nvidia'), ('nemo', 'nvidia'), ('glm', 'zai'),
          ('vibevoice', 'microsoft'), ('mai-', 'microsoft'), ('paraformer', 'modelscope'), ('sensevoice', 'modelscope'),
          ('funasr', 'modelscope'), ('星火', 'iflytek-spark'), ('讯飞', 'iflytek-spark'), ('groq', 'groq'), ('omnilingual', 'meta'))


def _assets():
    from ..runtime_paths import detect_install_root
    return detect_install_root() / 'assets'


def clock(seconds) -> str:
    seconds = max(0, int(seconds))
    hours, minutes = divmod(seconds // 60, 60)
    return f'{hours}:{minutes:02d}:{seconds % 60:02d}' if hours else f'{minutes:02d}:{seconds % 60:02d}'


def seconds_of(value) -> float | None:
    """``17:42``, ``1:02:03``, ``95`` or ``95.5`` as seconds."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value) if math.isfinite(value) and value >= 0 else None
    parts = str(value or '').strip().replace('：', ':').split(':')
    try:
        numbers = [float(part) for part in parts]
    except ValueError:
        return None
    if not 1 <= len(numbers) <= 3 or any(not math.isfinite(n) or n < 0 for n in numbers):
        return None
    total = 0.0
    for number in numbers:
        total = total * 60 + number
    return total


# ------------------------------------------------------------------ the project's numbers
EMPTY = dict(title='', seconds=0.0, speakers=[], cues=[], cue_count=0, per_minute=[], issues=[],
             video=dict(width=0, height=0, fps=0))


def project_data(project, title: str = '') -> dict:
    """``tubai.data``: what the open project really holds. GUI thread; a few milliseconds for a long one."""
    if project is None:
        return dict(EMPTY)
    from ..projects.document_read import read_cues
    from ..timeline.studio_edit_sequence import timeline_duration_ms
    cues = sorted((cue for cue in read_cues(project) if str(cue.text or '').strip()), key=lambda cue: (cue.start_ms, cue.end_ms))
    total = max(int(timeline_duration_ms(project) or 0), max((cue.end_ms for cue in cues), default=0)) / 1000
    names = {str(speaker.id): str(speaker.name or speaker.id) for speaker in getattr(project, 'speakers', ()) or ()}
    talk: dict[str, float] = {}
    minutes = [0.0] * max(1, math.ceil(total / 60)) if total else []
    for cue in cues:
        name = names.get(str(cue.speaker_id), str(cue.speaker_id or ''))
        talk[name] = talk.get(name, 0.0) + max(0, cue.end_ms - cue.start_ms) / 1000
        at = cue.start_ms
        while at < cue.end_ms and at // 60000 < len(minutes):
            until = min(cue.end_ms, (at // 60000 + 1) * 60000)
            minutes[at // 60000] += (until - at) / 1000
            at = until
    media = getattr(project, 'media', None)
    return dict(
        title=title or str(getattr(project, 'name', '') or ''), seconds=round(total, 2),
        speakers=[dict(name=name, talk_seconds=round(spoken, 1)) for name, spoken in
                  sorted(talk.items(), key=lambda pair: -pair[1])],
        cue_count=len(cues),
        cues=[dict(start=round(cue.start_ms / 1000, 2), end=round(cue.end_ms / 1000, 2),
                   speaker=names.get(str(cue.speaker_id), str(cue.speaker_id or '')),
                   text=' '.join(str(cue.text).split())[:CUE_CHARS]) for cue in cues[:MAX_CUES]],
        per_minute=[round(min(60.0, spoken), 1) for spoken in minutes], issues=_issues(project),
        video=dict(width=int(getattr(media, 'width', 0) or 0), height=int(getattr(media, 'height', 0) or 0),
                   fps=round(float(getattr(media, 'fps', 0) or 0), 3)))


def _issues(project) -> list:
    if getattr(project, '_qc_result', None) is None:         # not looked through yet: say nothing rather than "none"
        return []
    from ..subtitle_rules.current_issues import current_issue_view
    rows = [row for row in current_issue_view(project).records if row.disposition == 'actionable']
    return [dict(at=round(row.start_ms / 1000, 2), kind=str(row.label or row.kind)[:24], text=' '.join(str(row.text or '').split())[:CUE_CHARS])
            for row in sorted(rows, key=lambda row: row.start_ms)][:2000]


def shape(data: dict, *, with_text: bool, samples: int = 12) -> str:
    """What an AI is told about the numbers before it draws: how many there are, and a few lines if it may read."""
    if not data['cue_count'] and not data['seconds']:
        return '现在没有打开工程，tubai.data 里的列表都是空的；画跟工程无关的内容，不要用它。'
    rows = [f'- 全长 {clock(data["seconds"])}（{data["seconds"]} 秒），{data["cue_count"]} 条字幕，{len(data["speakers"])} 个说话人，'
            f'{len(data["issues"])} 处要检查；per_minute 有 {len(data["per_minute"])} 个数']
    kinds: dict[str, int] = {}
    for issue in data['issues']:
        kinds[issue['kind']] = kinds.get(issue['kind'], 0) + 1
    if kinds:
        rows.append('- 要检查的种类：' + '、'.join(f'{kind} {count}' for kind, count in sorted(kinds.items(), key=lambda p: -p[1])[:8]))
    if with_text:
        rows.append('- 说话人：' + '、'.join(f'{one["name"]}（{round(one["talk_seconds"])} 秒）' for one in data['speakers'][:8]))
        rows.append('- 前几条字幕：' + '；'.join(f'{clock(cue["start"])} {cue["speaker"]}：{cue["text"]}' for cue in data['cues'][:samples]))
    else:
        rows.append('- 用户没有让兔白读字幕：说话人的名字和字幕文字你看不到，画的时候从 tubai.data 里取')
    return '\n'.join(rows)


# ------------------------------------------------------------------ the ready-made cards
def _words(value, most: int) -> str:
    text = ' '.join(str(value if value is not None else '').split())
    for mark in ('==', '~~', '^^', '__', '%%', '`'):
        text = text.replace(mark, '')
    if len(text) <= most:
        return text
    room = most - 1.0                                # ``most`` counts Chinese characters; Latin letters take half the room
    for index, letter in enumerate(text):
        room -= 1.0 if unicodedata.east_asian_width(letter) in 'WF' else 0.5
        if room < 0 or index >= 2 * most:
            return text[:index].rstrip() + '…'
    return text


def _rows(raw, most: int) -> list:
    return [item if isinstance(item, dict) else {'text': item} for item in raw if item not in (None, '')][:most] if isinstance(raw, list) else []


def _number(value) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        value = value.strip().replace(',', '')
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and abs(number) < 1e12 else None


def _index(value, count: int, start: int = 0) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return start - 1
    return number if start <= number < count + start else start - 1


def _logo(name: str) -> str:
    lowered = name.casefold()
    for word, picture in _LOGOS:
        if word in lowered:
            return _picture(picture)
    return ''


@lru_cache(maxsize=32)
def _picture(name: str) -> str:
    try:
        return 'data:image/png;base64,' + base64.b64encode((_assets() / 'model_logos' / f'{name}.png').read_bytes()).decode()
    except OSError:
        return ''


def card_from(raw, data: dict | None = None) -> dict | None:
    """One checked card out of what the AI wrote, with the project's own numbers in it; ``None`` when nothing is left."""
    if isinstance(raw, str):
        raw = {'kind': raw}
    if not isinstance(raw, dict):
        return None
    data = data or EMPTY
    kind = str(raw.get('kind') or '').strip()
    if kind not in KINDS or (kind in NEEDS_PROJECT and not data['seconds']):
        return None
    title, note, small = _words(raw.get('title'), 24), _words(raw.get('note'), 160), _words(raw.get('small'), 30)
    make = globals()[f'_{kind}']
    card = make(raw, data)
    return dict(card, kind=kind, title=card.get('title') or title, note=note, small=small) if card else None


def _map(raw, data):
    if not data['issues']:
        return None
    step = next(step for step in (10, 30, 60, 120, 240, 300, 600, 900, 1800, 3600, 7200)
                if data['seconds'] / step <= 16 or step == 7200)
    parts = [[] for _ in range(max(1, math.ceil(data['seconds'] / step)))]
    for issue in data['issues']:
        parts[min(len(parts) - 1, int(issue['at'] // step))].append(issue)
    return dict(step=step, parts=parts, at=max(range(len(parts)), key=lambda index: len(parts[index])))


def _lanes(raw, data):
    begin, end = seconds_of(raw.get('from')), seconds_of(raw.get('to'))
    if begin is None:
        return None
    end = begin + 8 if end is None or end <= begin else min(end, begin + 60)
    shown = [cue for cue in data['cues'] if cue['end'] > begin and cue['start'] < end][:40]
    if not shown:
        return None
    lanes: dict[str, list] = {}
    for cue in shown:
        lanes.setdefault(cue['speaker'] or '字幕', []).append(dict(cue, hot=any(
            other is not cue and other['speaker'] != cue['speaker'] and other['start'] < cue['end'] and other['end'] > cue['start']
            for other in shown)))
    return {'from': begin, 'to': end, 'lanes': [dict(name=name, cues=cues) for name, cues in list(lanes.items())[:5]]}


def _numbers(raw, data):
    items = [dict(value=_words(row.get('value'), 12), label=_words(row.get('label') or row.get('text'), 12)) for row in _rows(raw.get('items'), 4)]
    items = [item for item in items if item['value'] and item['label']]
    if not items and data['cue_count']:                       # "numbers" alone: the project's own
        items = [dict(value=str(data['cue_count']), label='条字幕'), dict(value=str(len(data['speakers'])), label='个人在说话'),
                 dict(value=str(len(data['issues'])), label='处要看')]
    return dict(items=items) if len(items) >= 2 else None


def _steps(raw, data):
    items = [dict(text=_words(row.get('text') or row.get('name'), 60), note=_words(row.get('note'), 60)) for row in _rows(raw.get('items'), 9)]
    items = [item for item in items if item['text']]
    return dict(items=items, now=_index(raw.get('now'), len(items) + 1, 1) or 1) if len(items) >= 2 else None


def _compare(raw, data):
    items = []
    for row in _rows(raw.get('items'), 3):
        rows = [dict(name=_words(one.get('name') or one.get('text'), 40), note=_words(one.get('note'), 50)) for one in _rows(row.get('rows'), 6)]
        rows = [dict(one, logo=_logo(one['name'])) for one in rows if one['name']]
        name = _words(row.get('title') or row.get('text'), 20)
        if name and rows:
            items.append(dict(title=name, badge=_words(row.get('badge'), 8), best=row.get('best') is True, rows=rows,
                              ask=_words(row.get('ask'), 60), button=_words(row.get('button'), 8)))
    best = [item for item in items if item['best']]
    for item in best[1:]:
        item['best'] = False
    return dict(items=items) if len(items) >= 2 else None


def _chart(raw, data):
    items = []
    for row in _rows(raw.get('items'), 24):
        value, label = _number(row.get('value')), _words(row.get('label') or row.get('name'), 16)
        if value is not None and value >= 0 and label:
            items.append(dict(label=label, value=value))
    if len(items) < 2:
        return None
    hot = _index(raw.get('hot'), len(items))
    return dict(items=items, unit=_words(raw.get('unit'), 6),
                hot=hot if hot >= 0 else max(range(len(items)), key=lambda index: items[index]['value']))


def _diff(raw, data):
    before, after = _words(raw.get('before'), 120), _words(raw.get('after'), 120)
    return dict(before=before, after=after, ask=_words(raw.get('ask'), 60)) if before and after and before != after else None


def _check(raw, data):
    items = [dict(text=_words(row.get('text') or row.get('name'), 50), done=row.get('done') is True) for row in _rows(raw.get('items'), 10)]
    items = [item for item in items if item['text']]
    return dict(items=items) if len(items) >= 2 else None


def _size(raw, data):
    mbps = _number(raw.get('mbps')) or 8
    return dict(mbps=int(max(2, min(60, round(mbps)))), audio=0.192)


STYLES = (dict(name='现在的白字', color='#ffffff', stroke='', ground=''), dict(name='黄字黑边', color='#ffd83d', stroke='#1b1b1b', ground=''),
          dict(name='白字加底', color='#ffffff', stroke='', ground='#121214'))


def _style(raw, data):
    def colour(value, other=''):
        value = str(value or '')
        return value if _COLOUR.fullmatch(value) else other
    items = [dict(name=_words(row.get('name') or row.get('text'), 10), color=colour(row.get('color'), '#ffffff'),
                  stroke=colour(row.get('stroke')), ground=colour(row.get('ground'))) for row in _rows(raw.get('items'), 6)]
    items = [item for item in items if item['name']]
    middle = next((cue['text'] for cue in data['cues'][len(data['cues']) // 2:] if 4 <= len(cue['text']) <= 14), '')
    return dict(items=items if len(items) >= 2 else [dict(one) for one in STYLES], now=_index(raw.get('now'), len(items) or 3),
                sample=_words(raw.get('sample'), 14) or middle or '静静听雾里的声音')


def card_words(card: dict, data: dict | None = None) -> list:
    """The card in plain rows: the chat's history, 复制, and a computer that cannot draw."""
    data, kind = data or EMPTY, card['kind']
    rows = [f'**{card["title"]}**'] if card.get('title') else []
    if kind == 'map':
        busiest = sorted(range(len(card['parts'])), key=lambda index: -len(card['parts'][index]))[:4]
        rows += [f'· {clock(i * card["step"])} 起的 {card["step"] // 60 or 1} 分钟：{len(card["parts"][i])} 处' for i in sorted(busiest) if card['parts'][i]]
    elif kind == 'lanes':
        rows += [f'· {clock(cue["start"])} {lane["name"]}：{cue["text"]}' for lane in card['lanes'] for cue in lane['cues']]
    elif kind == 'numbers':
        rows.append('，'.join(f'**{item["value"]}** {item["label"]}' for item in card['items']))
    elif kind == 'steps':
        rows += [f'{index}. {item["text"]}' + (f'（{item["note"]}）' if item['note'] else '') for index, item in enumerate(card['items'], 1)]
    elif kind == 'compare':
        for item in card['items']:
            rows.append(f'**{item["title"]}**' + (f'（{item["badge"]}）' if item['badge'] else ''))
            rows += [f'· {row["name"]}' + (f'：{row["note"]}' if row['note'] else '') for row in item['rows']]
    elif kind == 'chart':
        rows += [f'· {item["label"]}：{item["value"]:g}{card["unit"]}' for item in card['items']]
    elif kind == 'diff':
        rows += [f'原来：{card["before"]}', f'现在：{card["after"]}']
    elif kind == 'check':
        rows += [f'{"✓" if item["done"] else "·"} {item["text"]}' for item in card['items']]
    elif kind == 'size':
        size = (card['mbps'] + card['audio']) * data['seconds'] * 125000
        rows.append(f'画面码率 {card["mbps"]} Mbps 时，大约 ' + (f'{size / 1e9:.1f} GB' if size >= 1e9 else f'{max(1, round(size / 1e6))} MB'))
    elif kind == 'style':
        rows += [f'· {item["name"]}' for item in card['items']]
    return rows + ([card['note']] if card.get('note') else [])


def kept_card(card: dict, raw) -> str:
    """A card for the saved chat: with the numbers it showed, or as it was written when that is too long."""
    text = json.dumps({'checked': card}, ensure_ascii=False)
    return text if len(text) <= KEPT_CHARS else json.dumps({'raw': raw}, ensure_ascii=False)


def card_back(text: str, data: dict | None = None) -> dict | None:
    """The card of a saved chat; ``None`` when it cannot be read."""
    try:
        kept = json.loads(text)
        if isinstance(kept.get('checked'), dict):
            card_words(kept['checked'], data)             # complete enough to be told in words: complete enough to draw
            return kept['checked']
        return card_from(kept.get('raw'), data)
    except (ValueError, TypeError, KeyError, AttributeError, IndexError):
        return None


def picture_words(text: str) -> str:
    """A saved card in words, for 「复制」."""
    card = card_back(text)
    return '\n'.join(card_words(card)) if card else ''


def picture_note(who: str, text: str):
    """What later questions still know of a picture she showed."""
    try:
        kept = json.loads(text)
        if who == 'draw':
            return str(kept.get('task') or '')[:200]
        card = kept.get('checked') or kept.get('raw') or {}
        return {key: card[key] for key in ('kind', 'title') if card.get(key)}
    except (ValueError, AttributeError, TypeError):
        return ''


# ------------------------------------------------------------------ the page
def _script(value) -> str:
    return json.dumps(value, ensure_ascii=False).replace('<', '\\u003c').replace('\u2028', '\\u2028').replace('\u2029', '\\u2029')


@lru_cache(maxsize=8)
def _part(name: str) -> str:
    return (_assets() / 'bunny-draw' / name).read_text(encoding='utf-8')


def resources() -> dict:
    """The two fonts, the only thing a drawing may load."""
    found = {}
    for address, name in FONT_ADDRESSES.items():
        try:
            found[address] = ('font/woff', (_assets() / 'bunny-draw' / name).read_bytes())
        except OSError:
            continue
    return found


def page(colours: str, data: dict, *, card: dict | None = None, fragment: str = '') -> str:
    """The whole HTML page of one drawing: a checked ``card``, or a ``fragment`` an AI wrote."""
    from ..rendering.page_browser import CSP, PRELUDE
    helper = ('window.tubai={data:' + _script(data) + ',jump:s=>__tell("jump",+s),ask:t=>__tell("ask",String(t))};')
    body = f'<script>const CARD={_script(card)};</script><script>{_part("cards.js")}</script>' if card else fragment
    return (f'<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="{CSP}">'
            f'<style>{colours}{_part("base.css")}{_part("cards.css") if card else ""}</style>'
            f'<script>{PRELUDE};{helper}</script></head><body>{body}</body></html>')
