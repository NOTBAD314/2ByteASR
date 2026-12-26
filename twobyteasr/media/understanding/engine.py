"""One call from captions to a finished ``Understanding``.

    from twobyteasr.media.understanding.engine import analyze
    result = analyze(source)

Local and deterministic. After an edit, call it again with the same ``cache``: the cheap passes over the
whole video run again (that is what keeps an incremental result equal to a full one), captions and chapter
wording that did not change are reused. ``strategies.py`` adds vectors or a model to the same steps.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

from . import chapters, relations
from .cache import Cache
from .contract import CONTRACT, DETAILS, VERSION, Arc, ContractError, Line, Mention, Relation, Source, Understanding, Video, key_of
from .features import read_all
from .lexicon import ROLE_CATEGORIES, TermIndex, known_game, shipped_terms
from .rules_zh import GENRES
from .structure import WELL_READ, Boundary, Reading, Weights, boundaries, coverage, read, turns
from .titles import Wording


# What a result may warn of (``Understanding.warnings``), by name for a caller that acts on one.
NOT_CHINESE = '多数字幕不是中文：只有停顿和用词参与分段，事件、目标和内容类型不可靠'
POORLY_READ = '规则只看懂少数字幕的内容：目标、失败和成功多半会漏，内容类型主要靠游戏类型推断；需要这些时请用模型策略'
NO_TERMS = '没有游戏术语：认不出角色、技能和装备的名称，标题会更笼统'
NO_SPEAKERS = '字幕没有说话人：不判断多人连麦和谁说了什么'


@dataclass
class Prepared:
    """The analysis up to where chapters start. A strategy may move the cuts and hand it to ``finish``."""
    reading: Reading
    scores: list[Boundary]
    cuts: dict[str, list[int]]      # level -> caption indexes where a part starts
    arcs: list[Arc]
    story: list[Relation]           # inside and between those goals
    links: list[Relation]           # everything else
    wording: Wording
    cache: Cache


def with_terms(source: Source) -> Source:
    """The caller's terms, or the names this repository ships when the video names a game it knows."""
    if source.terms:
        return source
    game = known_game(source.game, source.title)
    terms = shipped_terms(game) if game else ()
    return replace(source, game=source.game or game, terms=terms) if terms else source


def source_key(source: Source) -> str:
    """Changes with anything the analysis reads."""
    return key_of(source.game, source.genre, source.duration_ms, *((cue.id, cue.start_ms, cue.end_ms, cue.text, cue.speaker) for cue in source.cues),
                  *source.terms, *source.signals, size=16)


def analyze(source: Source, *, cache: Cache | None = None) -> Understanding:
    return finish(prepare(source, cache=cache))


def prepare(source: Source, *, weights: Weights | None = None, vectors=None, cache: Cache | None = None) -> Prepared:
    """``vectors``: one vector per caption, used when ``weights.vector`` is not 0."""
    if not source.cues:
        raise ContractError('没有字幕，无法理解内容')
    source = with_terms(source)
    cache = cache or Cache()
    reading = read(source, read_all(source.cues, TermIndex(source.terms), key_of(*source.terms, size=8), cache))
    scores = boundaries(reading, weights or Weights(), vectors)
    arcs, story = relations.arcs(reading)
    links = [*relations.callbacks(reading), *relations.repeats(reading), *relations.answers(reading)]
    return Prepared(reading, scores, chapters.cuts(source, scores), arcs, story, links, Wording(reading, arcs, _once([*story, *links])), cache)


def finish(work: Prepared, *, strategy='lexical', starts=None, words=None, goals=None, warnings=()) -> Understanding:
    """``starts``: standard chapters begin at these captions instead. ``words``: see ``chapters.build``.
    ``goals``: ``(goal, [(phase, caption index)])`` found by somebody who read the captions; they replace the local ones."""
    reading, source = work.reading, work.reading.source
    if goals:
        work.arcs, work.story = relations.told(reading, goals)
        work.wording = Wording(reading, work.arcs, _once([*work.story, *work.links]))
    cuts = work.cuts if starts is None else chapters.recut(source, work.scores, work.cuts, starts)
    topics, back = relations.topics(reading, cuts['topic'], work.scores)
    links = _once([*work.story, *work.links, *back])
    levels = {detail: chapters.build(reading, detail, cuts[detail], work.scores, topics, work.arcs, links, work.wording, work.cache,
                                     words if detail == 'standard' else None) for detail in DETAILS}
    work.cache.save()
    return Understanding(CONTRACT, VERSION, source.project_id, source.clock, source_key(source), strategy, _video(reading, levels, work.wording),
                         [Line(cue.id, cue.start_ms, cue.end_ms, cue.speaker, cue.text) for cue in source.cues], _mentions(reading), turns(source.cues), reading.events, topics, reading.rounds,
                         work.arcs, links, levels, [*_warnings(reading), *warnings])


def _once(links):
    rows = {}
    for row in links:
        if row.id not in rows or row.confidence > rows[row.id].confidence:
            rows[row.id] = row
    return list(rows.values())


def _mentions(reading):
    """Names and terms, with a measured time only where the caption has measured words."""
    rows = []
    for cue, row in zip(reading.source.cues, reading.feats):
        for start, end, name, category in row.mentions:
            begins, ends, timing = _measured(cue, start, end) or (cue.start_ms, cue.end_ms, 'cue')
            rows.append(Mention(cue.id, cue.text[start:end], name, category, start, begins, ends, timing))
    return rows


def _measured(cue, start, end):
    at, covered = 0, []
    for word in cue.words:
        found = cue.text.find(word.text, at)
        if found < 0:
            return None             # the words are not the ones of this text any more
        at = found + len(word.text)
        if found < end and at > start:
            covered.append(word)
    return (covered[0].start_ms, covered[-1].end_ms, 'measured') if covered else None


def _video(reading, levels, wording):
    source = reading.source
    share = {}
    for row in levels['fine']:
        share[row.content_type] = share.get(row.content_type, 0) + (row.end_ms - row.start_ms) / source.duration_ms
    names = wording.names(0, len(source.cues))
    return Video(source.duration_ms, source.title, source.game, reading.genre, GENRES[reading.genre].label, reading.genre_reasons,
                 wording.summary(0, len(source.cues), 'coarse'), list(dict.fromkeys(cue.speaker for cue in source.cues if cue.speaker)),
                 [name for name, category, _ in names if category in ROLE_CATEGORIES][:12],
                 {kind: round(value, 4) for kind, value in sorted(share.items(), key=lambda item: -item[1])})


def _warnings(reading):
    rows, source = [], reading.source
    chinese = sum(1 for cue in source.cues if any('\u4e00' <= char <= '\u9fff' for char in cue.text))
    if chinese < len(source.cues) * .5:
        rows.append(NOT_CHINESE)
    if coverage(reading.feats) < WELL_READ and chinese >= len(source.cues) * .5:
        rows.append(POORLY_READ)
    if not source.terms:
        rows.append(NO_TERMS)
    if not any(cue.speaker for cue in source.cues):
        rows.append(NO_SPEAKERS)
    return rows
