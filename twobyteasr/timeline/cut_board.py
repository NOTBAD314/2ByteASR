"""What the 「AI 剪辑」 window shows for a sheet (2026-12-14): one card per shot, which shots a round of the
AI changed, and short names for the footage. No Qt here; the window paints these."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path


IMAGE_SUFFIXES = ('.png', '.jpg', '.jpeg', '.webp', '.gif', '.bmp')
_SCRIPT = re.compile(r'^\s*(脚本\s*[0-9]+(?:\s*[^：:\s]{0,6})?)\s*[：:]\s*(.*)$', re.S)
_NUMBERED_KEY = re.compile(r'[A-Za-z]{1,4}[0-9]{1,2}')


def clock(ms) -> str:
    """``01:22.4``: a card has no room for milliseconds."""
    seconds = max(0, int(ms)) / 1000
    minutes, rest = divmod(seconds, 60)
    return f'{int(minutes):02d}:{rest:04.1f}'


def media_path(entry) -> str:
    return str(entry if isinstance(entry, str) else (entry or {}).get('path', ''))


def short_name(key, entry) -> str:
    """A name that fits on a thumbnail: ``pv1`` → ``PV1``; otherwise the last word of the file name
    (``官方图-驰骋路网.png`` → ``驰骋路网``)."""
    if _NUMBERED_KEY.fullmatch(key):
        return key.upper()
    stem = Path(media_path(entry)).stem
    tail = re.split(r'[-_\s]+', stem)[-1] if stem else ''
    return (tail or stem or key)[:6]


@dataclass
class Card:
    id: str
    start_ms: int
    end_ms: int
    script: str             # 「脚本 4」 from the reason, or ''
    what: str               # the rest of the reason
    quote: str
    media: str | None       # media key of the first picture; None when it is a placeholder
    path: str               # that file
    source_ms: int          # the moment of it the thumbnail shows
    source: str             # 「PV1 00:58.0」
    hole: str               # the first picture is a placeholder: what it should be
    more: int               # pictures after the first
    speed: float
    titles: list = field(default_factory=list)     # first line of each title layer
    holes: list = field(default_factory=list)      # what this shot still needs (placeholders, sounds)
    changed: bool = False

    @property
    def is_image(self) -> bool:
        return Path(self.path).suffix.lower() in IMAGE_SUFFIXES

    @property
    def duration_ms(self) -> int:
        return self.end_ms - self.start_ms


def cards(preview, changed=()) -> list:
    """One card per shot of ``preview`` (``cut_compile.Preview``), in order."""
    sheet = preview.sheet or {}
    media = sheet.get('media') or {}
    names = {key: short_name(key, entry) for key, entry in media.items()}
    by_shot = {}
    for placement in preview.placements:
        by_shot.setdefault(placement.shot, []).append(placement)
    holes = {}
    for shot_id, what in preview.report.missing:
        holes.setdefault(shot_id, []).append(what)
    changed = set(changed or ())
    result = []
    for shot_id, start, end, reason, quote, _text in preview.shots:
        placed = by_shot.get(shot_id, [])
        pictures = sorted((p for p in placed if p.role == 'picture'), key=lambda p: p.start_ms)
        first = pictures[0] if pictures else None
        found = _SCRIPT.match(str(reason or ''))
        script, what = (found.group(1).replace(' ', ''), found.group(2)) if found else ('', str(reason or ''))
        key = first.media if first is not None and first.media else None
        hole = '' if first is None or key else str(first.item.get('placeholder') or '').removeprefix('待替换：')
        source_ms = 0
        if key:
            # a little after the in point: the first frame of a range is often the last of the shot before
            length = max(0, first.end_ms - first.start_ms)
            source_ms = first.source_in_ms + int(min(400, length / 2) * (first.speed or 1))
        titles = [str(p.item.get('text') or '').splitlines()[0] for p in placed
                  if p.role == 'layer' and p.item.get('kind') == 'title' and str(p.item.get('text') or '').strip()]
        result.append(Card(
            id=shot_id, start_ms=start, end_ms=end, script=script, what=what.strip(), quote=str(quote or ''),
            media=key, path=media_path(media.get(key)) if key else '', source_ms=source_ms,
            source=f'{names.get(key, key)} {clock(first.source_in_ms)}' if key else '',
            hole=hole, more=max(0, len(pictures) - 1), speed=float(first.speed or 1) if first is not None else 1.,
            titles=titles, holes=list(dict.fromkeys(holes.get(shot_id, []))), changed=shot_id in changed))
    return result


def _shape(preview) -> dict:
    """Each shot as what it puts on the timeline, measured from the shot's start: two sheets that write the
    same cut differently (times as seconds or clock text, keys reordered) come out equal."""
    starts = {shot_id: (start, end) for shot_id, start, end, *_rest in preview.shots}
    shapes = {shot_id: [('length', end - start)] for shot_id, (start, end) in starts.items()}
    for p in preview.placements:
        if p.shot not in starts:
            continue
        origin = starts[p.shot][0]
        item = p.item or {}
        shapes[p.shot].append((
            p.role, p.start_ms - origin, p.end_ms - origin, p.media or '', p.source_in_ms, p.source_out_ms,
            round(float(p.speed or 1), 3), str(item.get('kind') or ''),
            str(item.get('text') or item.get('placeholder') or item.get('missing') or ''),
            repr(item.get('pos')), repr(item.get('scale')), repr(item.get('rect')), repr(item.get('opacity')),
            str(item.get('audio') or ''), repr(item.get('gain')), str(item.get('color') or ''),
            str(item.get('fit') or '')))
    return {shot_id: sorted(rows, key=repr) for shot_id, rows in shapes.items()}


def changed_shots(before, after) -> list:
    """The shots of ``after`` that put something different on the timeline than ``before`` (new shots
    included), in ``after``'s order. Both are ``cut_compile.Preview``."""
    old, new = _shape(before), _shape(after)
    return [shot_id for shot_id, *_rest in after.shots if old.get(shot_id) != new.get(shot_id)]


def removed_shots(before, after) -> list:
    kept = {shot_id for shot_id, *_rest in after.shots}
    return [shot_id for shot_id, *_rest in before.shots if shot_id not in kept]


def change_words(before, after) -> str:
    """What a round changed, when the AI did not say it in ``note``."""
    if before is None:
        return f'写了 {len(after.shots)} 镜'
    changed, removed = changed_shots(before, after), removed_shots(before, after)
    if not changed and not removed:
        return '镜头都没变'
    parts = []
    if changed:
        parts.append('改了 ' + '、'.join(changed[:12]) + ('…' if len(changed) > 12 else ''))
    if removed:
        parts.append('删了 ' + '、'.join(removed[:12]))
    return '；'.join(parts)


def history_text(conversation, *, most=8) -> str:
    """Earlier rounds for the AI: what the user asked and what came of it, newest last."""
    lines = []
    for turn in list(conversation or [])[-most * 2:]:
        text = ' '.join(str(turn.get('text') or '').split())
        if len(text) > 400:
            text = text[:400] + '…'
        lines.append(('用户：' if turn.get('who') == 'user' else 'AI：') + text)
    return '\n'.join(lines)
