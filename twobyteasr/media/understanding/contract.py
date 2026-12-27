"""The content contract: what the understanding of one long video looks like as data.

Eight levels, from small to large::

    word → cue → turn → event → topic → round → chapter → video

``word`` holds only the words that carry meaning (names, terms), never a guessed word timing: a
mention is ``measured`` when the caption has word times and otherwise keeps its caption's interval.
Every node points back at caption ids, every judgement carries its reasons, and no node holds text
that is not either quoted from the captions or built from them (``titles.py``).

Other modules read this contract and nothing else. ``Understanding.to_dict`` / ``from_dict`` round
trip through JSON; ``schema()`` describes that JSON; ``problems()`` checks what a schema cannot
(references, order, coverage). Adding an optional field raises the minor version; removing or
re-meaning one raises the major version, and ``from_dict`` refuses another major version.
"""
from __future__ import annotations

from dataclasses import MISSING, asdict, dataclass, field, fields, is_dataclass
from functools import lru_cache
import hashlib
from typing import Any, Mapping, get_args, get_origin, get_type_hints

CONTRACT = 'twobyteasr.content-understanding'
VERSION = '1.0'
LEVELS = ('word', 'cue', 'turn', 'event', 'topic', 'round', 'chapter', 'video')
DETAILS = ('coarse', 'standard', 'fine')

CONTENT_TYPES = {
    'dex': '图鉴介绍', 'character_review': '角色评测', 'creature_intro': '精灵介绍', 'skill': '技能解析',
    'equipment': '装备分析', 'gacha': '抽卡', 'battle': '对战', 'ranked': '排位', 'multi_voice': '多人连麦',
    'tutorial': '游戏教学', 'story': '剧情', 'chat': '直播聊天', 'waiting': '等待及载入', 'qa': '观众问答',
}
# The eight steps of a goal story, in the order they are told, plus giving up.
PHASES = {
    'challenge': '提出挑战', 'goal': '设定目标', 'attempt': '开始尝试', 'fail': '失败', 'adjust': '调整策略',
    'retry': '再次尝试', 'success': '完成挑战', 'abandon': '放弃', 'review': '回顾',
}
EVENT_KINDS = {
    **PHASES,
    'match_start': '对局开始', 'match_end': '对局结束', 'gacha_pull': '开始抽卡', 'gacha_result': '抽卡结果',
    'rank_change': '段位变化', 'waiting': '等待载入', 'scene_change': '场景改变', 'question': '观众提问',
    'guest_join': '连麦加入', 'guest_leave': '连麦离开', 'thanks': '感谢礼物', 'joke': '笑点', 'reveal': '剧情揭示',
    'choice': '剧情选择', 'recap': '前情回顾', 'explain': '讲解',
}
RELATION_KINDS = {
    'prerequisite': '看懂目标节点前需要先看来源节点', 'follows': '同一目标的下一步', 'causes': '来源导致目标',
    'resolves': '目标是来源目标的结果', 'reviews': '来源回顾目标', 'callback': '来源回扣更早的笑点或内容',
    'repeats': '来源与目标讲的是同一段内容', 'returns_to': '来源回到目标的主题', 'answers': '来源回答目标',
}
CHAPTER_LINKS = {
    'new_topic': '换了话题', 'continues': '接着讲同一件事', 'returns_to': '回到之前的主题', 'result_of': '是前文目标的结果',
    'retry': '再次挑战同一目标', 'interlude': '插入的休息或闲聊',
}


class ContractError(ValueError):
    """The input or a stored result does not follow the contract."""


def key_of(*parts: Any, size: int = 5) -> str:
    """A short stable id for the given values (no time stamps, so a ripple edit keeps ids)."""
    return hashlib.blake2s('\x1f'.join(str(part) for part in parts).encode('utf-8'), digest_size=size).hexdigest()


# ---------------------------------------------------------------- input

@dataclass(frozen=True)
class Word:
    """A measured word of a caption. Leave ``Cue.words`` empty when the times were not measured."""
    text: str
    start_ms: int
    end_ms: int


@dataclass(frozen=True)
class Cue:
    id: str
    start_ms: int
    end_ms: int
    text: str
    speaker: str = ''
    words: tuple[Word, ...] = ()


@dataclass(frozen=True)
class Term:
    text: str
    category: str = 'other'
    aliases: tuple[str, ...] = ()


@dataclass(frozen=True)
class Signal:
    """Optional evidence from another module: ``scene_cut``, ``danmaku_peak`` or ``silence``."""
    kind: str
    start_ms: int
    end_ms: int
    value: float = 0.0


SIGNAL_KINDS = ('scene_cut', 'danmaku_peak', 'silence')


@dataclass(frozen=True)
class Source:
    """Everything the analysis reads. ``clock`` says whose time the captions use; it is never converted."""
    project_id: str
    cues: tuple[Cue, ...]
    duration_ms: int = 0
    title: str = ''
    game: str = ''
    genre: str = ''
    clock: str = 'timeline'
    terms: tuple[Term, ...] = ()
    signals: tuple[Signal, ...] = ()

    @classmethod
    def build(cls, project_id, cues, *, duration_ms=0, **rest) -> 'Source':
        """Sorted captions with words; unusable input is refused with the reason, never repaired silently."""
        rows, seen = [], set()
        for cue in cues:
            if not cue.text.strip():
                continue
            if not cue.id or cue.id in seen:
                raise ContractError(f'字幕 id 为空或重复：{cue.id!r}')
            if cue.start_ms < 0 or cue.end_ms <= cue.start_ms:
                raise ContractError(f'字幕 {cue.id} 的时间无效：{cue.start_ms}–{cue.end_ms}')
            seen.add(cue.id)
            rows.append(cue)
        rows.sort(key=lambda cue: (cue.start_ms, cue.end_ms, cue.id))
        for signal in rest.get('signals', ()):
            if signal.kind not in SIGNAL_KINDS:
                raise ContractError(f'未知的外部信号：{signal.kind}')
        last = max((cue.end_ms for cue in rows), default=0)
        return cls(str(project_id), tuple(rows), max(int(duration_ms or 0), last),
                   **{name: tuple(value) if name in ('terms', 'signals') else value for name, value in rest.items()})


# ---------------------------------------------------------------- output

@dataclass
class Reason:
    """Why: the rule that spoke, how much it counted and the caption it read."""
    rule: str
    weight: float = 0.0
    cue_id: str = ''
    detail: str = ''


@dataclass
class Line:
    """Caption level: the caption as analysed, so a stored result can be searched and shown by itself."""
    id: str
    start_ms: int
    end_ms: int
    speaker: str
    text: str


@dataclass
class Mention:
    """Word level: one name or term inside a caption."""
    cue_id: str
    text: str
    canonical: str
    category: str
    char_start: int
    start_ms: int
    end_ms: int
    timing: str = 'cue'             # 'measured' (word times) or 'cue' (the caption's own interval)


@dataclass
class Turn:
    id: str
    start_ms: int
    end_ms: int
    speaker: str
    first_cue: str
    last_cue: str
    exchange: str = ''              # turns of one back-and-forth between speakers share this id


@dataclass
class Event:
    id: str
    kind: str
    start_ms: int
    end_ms: int
    cue_ids: list[str]
    text: str                       # the decisive caption, quoted
    confidence: float
    terms: list[str] = field(default_factory=list)
    result: str = ''                # match_end / gacha_result / rank_change: win, loss, hit, miss, up, down
    context_cue_ids: list[str] = field(default_factory=list)    # a joke's set-up, a question's answer
    reasons: list[Reason] = field(default_factory=list)


@dataclass
class Topic:
    id: str
    start_ms: int
    end_ms: int
    first_cue: str
    last_cue: str
    content_type: str
    key_terms: list[str]
    thread: str                     # topics about the same thing share a thread, however far apart
    reasons: list[Reason] = field(default_factory=list)         # why it starts here


@dataclass
class Round:
    id: str
    kind: str                       # match / attempt / gacha
    index: int
    start_ms: int
    end_ms: int
    first_cue: str
    last_cue: str
    result: str = ''                # win / loss / hit / miss / '' (not said)
    event_ids: list[str] = field(default_factory=list)


@dataclass
class ArcStep:
    phase: str
    event_id: str
    cue_ids: list[str]
    start_ms: int
    end_ms: int
    confidence: float
    reason: str = ''                # why this step belongs to this goal


@dataclass
class Arc:
    """One goal followed over the whole video, however much came in between."""
    id: str
    goal: str
    domain: str                     # boss / rank / gacha / puzzle / collect / bet / quest / other
    status: str                     # completed / abandoned / open
    start_ms: int
    end_ms: int
    terms: list[str]
    steps: list[ArcStep]
    attempts: int = 0
    stated: bool = True             # False: nobody said the goal, repeated attempts imply it

    @property
    def ending(self) -> ArcStep | None:
        """The step that says how it came out, None while that is open.

        The last ``success`` or ``abandon``. But giving up what is left right after it was reached, 「这个先不要了」,
        takes nothing back: only after another try does an ``abandon`` count more than the success before it.
        """
        end, tried = None, False
        for step in self.steps:
            if step.phase in ('attempt', 'retry', 'fail'):
                tried = True
            elif step.phase == 'success' or step.phase == 'abandon' and (end is None or end.phase == 'abandon' or tried):
                end, tried = step, False
        return end


@dataclass
class Relation:
    id: str
    kind: str
    source: str
    target: str
    confidence: float
    reason: str
    cue_ids: list[str] = field(default_factory=list)


@dataclass
class ChapterLink:
    chapter_id: str
    kind: str
    reason: str = ''


@dataclass
class KeyMoment:
    ms: int
    label: str
    cue_id: str
    kind: str


@dataclass
class ClipCandidate:
    """A range for a cover frame or a teaser. Text only: a person still has to look at the picture."""
    kind: str                       # cover / teaser
    start_ms: int
    end_ms: int
    score: float
    reason: str
    cue_ids: list[str]
    spoiler: bool = False           # it shows how the chapter ends
    needs_visual_check: bool = True


@dataclass
class Sentence:
    """One sentence of a summary with the captions that support it."""
    text: str
    cue_ids: list[str]


@dataclass
class Chapter:
    id: str
    detail: str
    index: int
    start_ms: int
    end_ms: int
    title: str
    summary: list[Sentence]
    content_type: str
    secondary_types: list[str]
    people: list[str]               # speakers heard in the chapter
    roles: list[str]                # characters, creatures and bosses named in it
    terms: list[str]
    keywords: list[str]
    event_ids: list[str]
    topic_ids: list[str]
    round_ids: list[str]
    arc_ids: list[str]
    cue_ids: list[str]
    previous: ChapterLink | None
    next: ChapterLink | None
    related: list[ChapterLink]
    key_moments: list[KeyMoment]
    clips: list[ClipCandidate]
    title_source: str = 'rule'      # rule / quote / model
    content_key: str = ''           # same key: title and summary did not have to be written again
    reasons: list[Reason] = field(default_factory=list)

    @property
    def summary_text(self) -> str:
        return ''.join(row.text for row in self.summary)


@dataclass
class Video:
    duration_ms: int
    title: str
    game: str
    genre: str
    genre_label: str
    genre_reasons: list[Reason]
    summary: list[Sentence]
    people: list[str]
    roles: list[str]
    type_share: dict[str, float]    # share of the video per content type, largest first


@dataclass
class Understanding:
    contract: str
    version: str
    project_id: str
    clock: str
    source_key: str                 # hash of the captions this was made from
    strategy: str
    video: Video
    cues: list[Line]
    mentions: list[Mention]
    turns: list[Turn]
    events: list[Event]
    topics: list[Topic]
    rounds: list[Round]
    arcs: list[Arc]
    relations: list[Relation]
    chapters: dict[str, list[Chapter]]
    warnings: list[str] = field(default_factory=list)

    @property
    def cue_ids(self) -> list[str]:
        return [cue.id for cue in self.cues]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> 'Understanding':
        if not isinstance(payload, Mapping) or payload.get('contract') != CONTRACT:
            raise ContractError('不是内容理解结果')
        if str(payload.get('version', '')).split('.')[0] != VERSION.split('.')[0]:
            raise ContractError(f'内容理解结果的版本是 {payload.get("version")}，这里只能读 {VERSION}')
        try:
            return _load(cls, payload)
        except (KeyError, TypeError, AttributeError) as exc:
            raise ContractError(f'内容理解结果缺少或多出字段：{exc}') from None

    def find(self, node_id: str):
        """The event, topic, round, arc, turn or chapter with this id, else None."""
        for rows in (self.events, self.topics, self.rounds, self.arcs, self.turns, *self.chapters.values()):
            for row in rows:
                if row.id == node_id:
                    return row
        return None


# ---------------------------------------------------------------- dataclasses <-> JSON

@lru_cache(maxsize=None)
def _hints(cls):
    return get_type_hints(cls)


def _parts(hint):
    """(base type, item type, optional) of the few shapes this contract uses."""
    args = get_args(hint)
    if type(None) in args:
        return next(arg for arg in args if arg is not type(None)), None, True
    return get_origin(hint) or hint, args[-1] if args else None, False


def _load(hint, value):
    base, item, optional = _parts(hint)
    if optional:
        return None if value is None else _load(base, value)
    if is_dataclass(base):
        hints = _hints(base)
        extra = set(value) - set(hints)
        if extra:
            raise KeyError(sorted(extra)[0])
        return base(**{name: _load(hints[name], value[name]) for name in value})
    if base is list:
        return [_load(item, row) for row in value]
    if base is dict:
        return {str(key): _load(item, row) for key, row in value.items()}
    return value


def _schema(hint, definitions):
    base, item, optional = _parts(hint)
    if optional:
        return {'anyOf': [_schema(base, definitions), {'type': 'null'}]}
    if is_dataclass(base):
        if base.__name__ not in definitions:
            definitions[base.__name__] = {}         # reserves the name for a type that refers to itself
            hints = _hints(base)
            definitions[base.__name__] = {
                'type': 'object', 'additionalProperties': False,
                'required': [row.name for row in fields(base)
                             if row.default is MISSING and row.default_factory is MISSING],
                'properties': {row.name: _limits(base, row.name, _schema(hints[row.name], definitions))
                               for row in fields(base)}}
        return {'$ref': f'#/$defs/{base.__name__}'}
    if base is list:
        return {'type': 'array', 'items': _schema(item, definitions)}
    if base is dict:
        return {'type': 'object', 'additionalProperties': _schema(item, definitions)}
    return {'type': {str: 'string', int: 'integer', float: 'number', bool: 'boolean'}[base]}


def _limits(cls, name, node):
    allowed = {(Event, 'kind'): EVENT_KINDS, (ArcStep, 'phase'): PHASES, (Relation, 'kind'): RELATION_KINDS,
               (ChapterLink, 'kind'): CHAPTER_LINKS, (Chapter, 'detail'): DETAILS,
               (Chapter, 'content_type'): CONTENT_TYPES, (Topic, 'content_type'): CONTENT_TYPES,
               (Round, 'kind'): ('match', 'attempt', 'gacha'), (Mention, 'timing'): ('measured', 'cue'),
               (Arc, 'status'): ('completed', 'abandoned', 'open'), (ClipCandidate, 'kind'): ('cover', 'teaser'),
               (Chapter, 'title_source'): ('rule', 'quote', 'model')}.get((cls, name))
    if allowed:
        return dict(node, enum=list(allowed))
    if name.endswith('_ms') or name in ('ms', 'char_start', 'index', 'attempts'):
        return dict(node, minimum=0)
    if name == 'confidence':
        return dict(node, minimum=0, maximum=1)
    return node


def schema() -> dict[str, Any]:
    """JSON Schema (2020-12) of ``Understanding.to_dict()``, read off the dataclasses so it cannot drift."""
    definitions: dict[str, Any] = {}
    root = _schema(Understanding, definitions)
    return {'$schema': 'https://json-schema.org/draft/2020-12/schema', '$id': f'{CONTRACT}/{VERSION}',
            'title': '长影片内容理解', **root, '$defs': definitions}


def problems(result: Understanding) -> list[str]:
    """What is wrong with a result, in words; empty when every reference, order and span holds."""
    found = []
    cue_ids = result.cue_ids
    order = {cue_id: at for at, cue_id in enumerate(cue_ids)}
    ids: set[str] = set()

    def cues(owner, rows):
        missing = [cue_id for cue_id in rows if cue_id not in order]
        if missing:
            found.append(f'{owner} 引用了不存在的字幕 {missing[0]}')

    for name in ('turns', 'events', 'topics', 'rounds', 'arcs', 'relations'):
        for row in getattr(result, name):
            if row.id in ids:
                found.append(f'{name} 的 id 重复：{row.id}')
            ids.add(row.id)
            if hasattr(row, 'start_ms') and row.end_ms < row.start_ms:
                found.append(f'{row.id} 的结束早于开始')
            if hasattr(row, 'first_cue'):
                cues(row.id, (row.first_cue, row.last_cue))
            if hasattr(row, 'cue_ids'):
                cues(row.id, row.cue_ids)
    for detail, chapters in result.chapters.items():
        if detail not in DETAILS:
            found.append(f'未知的章节详细程度 {detail}')
        covered = [cue_id for chapter in chapters for cue_id in chapter.cue_ids]
        if covered != cue_ids:
            found.append(f'{detail} 章节没有刚好覆盖每一句字幕一次')
        for at, chapter in enumerate(chapters):
            if chapter.id in ids:
                found.append(f'章节 id 重复：{chapter.id}')
            ids.add(chapter.id)
            begins = 0 if at == 0 else chapters[at - 1].end_ms
            if chapter.start_ms != begins or chapter.end_ms <= chapter.start_ms:
                found.append(f'{chapter.id} 与前一章不相接')
            for row in (*chapter.key_moments, *chapter.clips, *chapter.summary):
                cues(chapter.id, [row.cue_id] if isinstance(row, KeyMoment) else row.cue_ids)
        if chapters and chapters[-1].end_ms != result.video.duration_ms:
            found.append(f'{detail} 的最后一章没有到影片结尾')
    for chapters in result.chapters.values():
        known = {chapter.id for chapter in chapters}
        for chapter in chapters:
            for link in (chapter.previous, chapter.next, *chapter.related):
                if link is not None and link.chapter_id not in known:
                    found.append(f'{chapter.id} 连到不存在的章节 {link.chapter_id}')
            for name in ('event_ids', 'topic_ids', 'round_ids', 'arc_ids'):
                gone = [node for node in getattr(chapter, name) if node not in ids]
                if gone:
                    found.append(f'{chapter.id} 引用了不存在的节点 {gone[0]}')
    for row in result.relations:
        for end in (row.source, row.target):
            if end not in ids:
                found.append(f'{row.id} 连到不存在的节点 {end}')
    for arc in result.arcs:
        for step in arc.steps:
            if step.event_id not in ids:
                found.append(f'{arc.id} 引用了不存在的事件 {step.event_id}')
    return found
