"""Subtitle files as clocks: SRT and WebVTT count milliseconds, ASS counts hundredths."""
from __future__ import annotations

from fractions import Fraction
from pathlib import Path
import re

from .timebase import CEIL, CS, FLOOR, MS, NEAR_AWAY, to_int
from .timeline import Cue, Plan

_TIME = re.compile(r'(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{2,3})')


def _parse(text: str) -> Fraction:
    match = _TIME.search(text)
    if not match:
        raise ValueError(f'不是字幕時間：{text!r}')
    hours, minutes, seconds, part = match.groups()
    return int(hours or 0) * 3600 + int(minutes) * 60 + int(seconds) + Fraction(int(part), 10 ** len(part))


def read(path):
    """``(cues in file order, the format's tick)``."""
    path = Path(path)
    text = path.read_text('utf-8-sig')
    cues = []
    if path.suffix.lower() == '.ass':
        for line in text.splitlines():
            if line.startswith('Dialogue:'):
                part = line.split(':', 1)[1].split(',', 9)
                cues.append(Cue(_parse(part[1]), _parse(part[2]), len(cues), part[9]))
        return cues, CS
    blocks = re.split(r'\r?\n\s*\r?\n', text)
    for block in blocks:
        lines = block.strip().splitlines()
        for i, line in enumerate(lines):
            if '-->' in line:
                begin, end = line.split('-->')
                cues.append(Cue(_parse(begin), _parse(end), len(cues), '\n'.join(lines[i + 1:])))
                break
    return cues, MS


def stamp(seconds: Fraction, tick: Fraction, comma: str, rounding: str = NEAR_AWAY) -> str:
    count, digits = to_int(seconds / tick, rounding), 3 if tick == MS else 2
    whole, part = divmod(count, 10 ** digits)
    head = f'{whole // 3600:02d}' if digits == 3 else f'{whole // 3600}'
    return f'{head}:{whole // 60 % 60:02d}:{whole % 60:02d}{comma}{part:0{digits}d}'


def write_srt(plan: Plan, path, rounding: str = NEAR_AWAY):
    rows = [f'{i + 1}\n{stamp(c.begin - plan.start, MS, ",", rounding)} --> {stamp(c.end - plan.start, MS, ",", rounding)}'
            f'\n{c.text or c.index}\n' for i, c in enumerate(plan.cues)]
    Path(path).write_text('\n'.join(rows), 'utf8')


def write_ass(plan: Plan, path, rounding: str = NEAR_AWAY, size=(320, 180)):
    head = ('[Script Info]\nScriptType: v4.00+\nPlayResX: %d\nPlayResY: %d\n\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize, '
            'PrimaryColour, OutlineColour, BackColour, Bold, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV\n'
            'Style: Default,Arial,16,&H00FFFFFF,&H00000000,&H00000000,1,1,1,0,2,4,4,8\n\n[Events]\nFormat: Layer, Start, End, '
            'Style, Name, MarginL, MarginR, MarginV, Effect, Text\n') % size
    rows = [f'Dialogue: 0,{stamp(c.begin - plan.start, CS, ".", rounding)},{stamp(c.end - plan.start, CS, ".", rounding)},'
            f'Default,,0,0,0,,{c.text or c.index}' for c in plan.cues]
    Path(path).write_text(head + '\n'.join(rows) + '\n', 'utf8')


def stored_as_ass(time: Fraction) -> set:
    """The hundredths a writer may have chosen for ``time``."""
    return {to_int(time / CS, r) * CS for r in (FLOOR, CEIL, NEAR_AWAY)}
