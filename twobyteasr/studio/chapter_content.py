"""「本机分析」 of the 章节向导: chapters and key moments from the captions, worked out on this computer.
No AI and no network.

``media/understanding`` does the reading. This module hands it the wizard's captions with the names in the
project's glossaries, and turns its result into the chapter rows and the key moments step ① shows. Plain data
in and out, no Qt: ``source_of`` belongs on the thread that owns the project, ``analyze`` may run off it.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re

from ..media.understanding import engine, exports
from ..media.understanding.contract import EVENT_KINDS, PHASES, Source, Term, Understanding
from ..media.understanding.lexicon import known_game, shipped_terms
from ..media.understanding.sources import from_project
from ..subtitle_rules.chinese_script import to_simplified, to_traditional
from .chapter_plan_ai import renumber

LEVELS = (('coarse', '粗略'), ('standard', '标准'), ('fine', '细分'))
MOST_CHAPTERS = 20                  # more than this is no first proposal for a bar (AI 分章 offers at most 13–20)
# The kinds of moment the list can be narrowed to. Every kind of the contract is in exactly one.
FAMILIES = (
    ('goal', '目标和挑战', tuple(PHASES)),
    ('match', '对局', ('match_start', 'match_end', 'rank_change')),
    ('gacha', '抽卡', ('gacha_pull', 'gacha_result')),
    ('story', '剧情', ('scene_change', 'reveal', 'choice', 'recap')),
    ('fun', '笑点和问答', ('joke', 'question')),
    ('other', '其他', ('guest_join', 'guest_leave', 'explain', 'thanks', 'waiting')),
)
FAMILY_OF = {kind: family for family, _label, kinds in FAMILIES for kind in kinds}
_LONG_QUOTE = re.compile(r'「([^」]{8})[^」]{3,}」')
_KANA = re.compile(r'[\u3041-\u30ff]')


@dataclass(frozen=True)
class Moment:
    ms: int
    text: str                       # the caption, as written
    kinds: tuple[str, ...]          # keys of ``EVENT_KINDS``: one caption can be a failure and a change of plan
    goal: str = ''                  # the goal it is a step of, in the streamer's words

    @property
    def families(self) -> set[str]:
        return {FAMILY_OF[kind] for kind in self.kinds}

    @property
    def labels(self) -> list[str]:
        return [EVENT_KINDS[kind] for kind in self.kinds]


def source_of(project, cues) -> Source:
    """The wizard's captions with the names the project's glossaries hold. The project is not changed."""
    from ..subtitle_rules.studio_qc import terminology_from_project
    path = project.media.path
    game = known_game(*project.glossary_ids, Path(path).stem if path else '')
    names = {term.text: term for term in (shipped_terms(game) if game else ())}
    for entry in terminology_from_project(project):
        names.setdefault(entry.canonical, Term(entry.canonical, 'other', tuple(entry.wrong_forms)))
    return from_project(project, game=game, terms=tuple(names.values()), words=False, cues=cues)


def analyze(source: Source) -> Understanding:
    return engine.analyze(source)


def in_chinese(result: Understanding) -> bool:
    """False when the rules cannot name anything: their titles would be loose words of another language."""
    kana = sum(1 for cue in result.cues if _KANA.search(cue.text))
    return engine.NOT_CHINESE not in result.warnings and kana < len(result.cues) * .2


def poorly_read(result: Understanding) -> bool:
    return engine.POORLY_READ in result.warnings


def without_names(result: Understanding) -> bool:
    return engine.NO_TERMS in result.warnings


def first_level(result: Understanding) -> str:
    return 'standard' if len(result.chapters['standard']) <= MOST_CHAPTERS else 'coarse'


def _script(result):
    """The rules write simplified Chinese around the captions' own words. The title is shown in the picture:
    with traditional captions all of it is traditional."""
    text = '\n'.join(cue.text for cue in result.cues)
    changed = [sum(a != b for a, b in zip(text, convert(text))) for convert in (to_simplified, to_traditional)]
    return to_traditional if changed[0] > changed[1] else str


def chapters_of(result: Understanding, level: str, duration_ms: int) -> list[dict]:
    """Rows for the chapter bar: they touch, start at a caption and cover the film."""
    named, script = in_chinese(result), _script(result)

    def titled(text):
        # A goal is quoted in full; on a bar the rest of the title (how it went) would never be seen.
        return script(_LONG_QUOTE.sub(lambda found: f'「{found[1]}…」', text))
    rows = [dict(row, id=chapter.id, title=titled(row['title']) if named else '', summary=script(row['summary']) if named else '')
            for row, chapter in zip(exports.chapter_bar(result, level), result.chapters[level]) if row['start_ms'] < duration_ms]
    if rows:
        rows[-1]['end_ms'] = int(duration_ms)
    return renumber(rows)


def moments(result: Understanding) -> list[Moment]:
    """Where to look first: the best moments of every part, and every step of a goal however far apart."""
    goals = {step.event_id: arc.goal for arc in result.arcs for step in arc.steps}
    best = {(moment.cue_id, moment.kind) for chapter in result.chapters['fine'] for moment in chapter.key_moments}
    rows: dict[tuple[int, str], Moment] = {}
    for event in sorted(result.events, key=lambda row: (row.start_ms, row.id)):
        if event.id not in goals and (event.cue_ids[0], event.kind) not in best:
            continue
        key = event.start_ms, ' '.join(event.text.split())
        known = rows.get(key, Moment(*key, ()))
        rows[key] = Moment(*key, tuple(dict.fromkeys((*known.kinds, event.kind))), known.goal or goals.get(event.id, ''))
    return list(rows.values())


def moment_at(rows: list[Moment], ms: int) -> int:
    """Index of the last moment at or before ``ms``; -1 before the first."""
    return max((index for index, row in enumerate(rows) if row.ms <= ms), default=-1)
