"""Annotated stream scripts: test data that says where the chapters, goals and jokes really are.

One file is one stream, written as lines anybody can read and correct (the format is described in
``tests/fixtures/long_video/README.md``). ``read`` turns it into the same ``Source`` every other input
becomes, plus the ``Gold`` the evaluation compares with. The tags never reach the analysis.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import re

from .contract import CONTENT_TYPES, PHASES, ContractError, Cue, Signal, Source, Term

CHARS_PER_SECOND = 5.5
_PAUSE = re.compile(r'^\((?:(\d+)m)?(?:(\d+)s)?\)$')
_TAG = re.compile(r'\s*\{(\w+):(\w+)\}')
_LINE = re.compile(r'^([^:：]{1,16})[:：]\s*(.+)$')


@dataclass
class GoldChapter:
    first: int                      # index of its first caption
    content_type: str
    keywords: list[str]
    description: str
    resumes: int = -1               # index of the chapter whose subject it returns to


@dataclass
class Gold:
    genre: str
    chapters: list[GoldChapter] = field(default_factory=list)
    arcs: dict[str, list[tuple[str, int]]] = field(default_factory=dict)        # arc -> (phase, caption index)
    jokes: dict[str, dict[str, list[int]]] = field(default_factory=dict)        # joke -> role -> caption indexes
    repeats: dict[str, list[int]] = field(default_factory=dict)


@dataclass
class Stream:
    source: Source
    gold: Gold


def parse(text: str) -> Stream:
    header, gold, cues, clock = {}, None, [], 0
    for number, raw in enumerate(text.lstrip('\ufeff').splitlines(), 1):
        line = raw.strip()
        if not line:
            continue

        def bad(why):
            return ContractError(f'第 {number} 行{why}：{line[:40]}')
        if line.startswith('#'):
            name, _, value = line[1:].partition(':')
            header[name.strip()] = value.strip()
            continue
        if gold is None:
            gold = Gold(header.get('genre', ''))
        if line.startswith('=='):
            parts = [part.strip() for part in line[2:].split('|')]
            if len(parts) < 3 or parts[0].split()[0] not in CONTENT_TYPES:
                raise bad('的章节标注无法读取')
            again = re.search(r'resumes=(\d+)', parts[3]) if len(parts) > 3 else None
            gold.chapters.append(GoldChapter(len(cues), parts[0].split()[0], re.split(r'\s*[,，]\s*', parts[1]), parts[2],
                                             int(again.group(1)) - 1 if again else -1))
        elif match := _PAUSE.match(line):
            clock += int(match.group(1) or 0) * 60_000 + int(match.group(2) or 0) * 1000
        elif match := _LINE.match(line):
            speaker, body = match.groups()
            at = len(cues)
            for role, name in _TAG.findall(body):
                if role in PHASES:
                    gold.arcs.setdefault(name, []).append((role, at))
                elif role in ('setup', 'punch', 'callback'):
                    gold.jokes.setdefault(name, {}).setdefault(role, []).append(at)
                elif role == 'repeat':
                    gold.repeats.setdefault(name, []).append(at)
                else:
                    raise bad(f'有未知的标注 {role}')
            body = _TAG.sub('', body).strip()
            length = round(len(body) / CHARS_PER_SECOND * 1000) + 100
            cues.append(Cue(f'c{at + 1:04d}', clock, clock + length, body, speaker))
            clock += length + 250
        else:
            raise bad('无法读取')
    if gold is None or not cues or not gold.chapters or gold.chapters[0].first:
        raise ContractError('没有字幕，或第一句字幕之前没有章节标注')
    terms = [Term(name.strip(), category.strip()) for name, sep, category in
             (part.partition('=') for part in re.split(r'[,，]', header.get('terms', ''))) if sep and name.strip()]
    source = Source.build(header.get('id', 'stream'), cues, duration_ms=clock, title=header.get('title', ''),
                          game=header.get('game', ''), terms=terms,
                          signals=[Signal(kind, int(at) * 1000, int(at) * 1000 + 3000, 1.0) for kind, _, at in
                                   (part.strip().partition('@') for part in header.get('signals', '').split(',')) if at])
    return Stream(source, gold)


def read(path) -> Stream:
    return parse(Path(path).read_text(encoding='utf-8'))


def read_folder(folder) -> list[Stream]:
    return [read(path) for path in sorted(Path(folder).glob('*.stream.txt'))]
