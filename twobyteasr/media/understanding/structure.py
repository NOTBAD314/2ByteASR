"""From captions to turns, events, topics, rounds and chapter spans. Local, deterministic, in one pass.

The boundary between two topics is a score with named parts (a pause, a phrase that moves on, a round that
starts, words that change, evidence for another subject). Every strategy in ``strategies.py`` uses this
same score with other parts switched on, which is what makes them comparable and every cut explainable.
"""
from __future__ import annotations

from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass, field
import math

from .contract import CONTENT_TYPES, EVENT_KINDS as EVENT_LABEL, Event, Reason, Round, Source, Turn, key_of
from .rules_zh import DOMAINS, EVENTS, GENRES

@dataclass
class Reading:
    """One video, read once: what every later step works from."""
    source: Source
    feats: list
    genre: str
    genre_reasons: list[Reason]
    events: list[Event]
    rounds: list[Round]
    kinds: list[str]                # the content type at every caption
    position: dict[str, int]        # caption id -> index


def read(source, feats) -> Reading:
    genre, why = genre_of(source, feats)
    position = {cue.id: at for at, cue in enumerate(source.cues)}
    found = events(source, feats, genre)
    played = rounds(source, found, genre)
    return Reading(source, feats, genre, why, found, played, subjects(source.cues, feats, found, played, position, genre), position)


TURN_GAP_MS = 2_500
EXCHANGE_GAP_MS = 6_000
WINDOW_CUES, WINDOW_CHARS = 14, 170


# ---------------------------------------------------------------- turns and genre

def turns(cues) -> list[Turn]:
    """Runs of one speaker, and which of them answer each other (``exchange``)."""
    rows: list[Turn] = []
    for cue in cues:
        last = rows[-1] if rows else None
        if last and last.speaker == cue.speaker and cue.start_ms - last.end_ms <= TURN_GAP_MS:
            last.end_ms, last.last_cue = max(last.end_ms, cue.end_ms), cue.id
        else:
            rows.append(Turn(f'turn-{key_of(cue.id)}', cue.start_ms, cue.end_ms, cue.speaker, cue.id, cue.id))
    at = 0
    while at < len(rows):
        end = at + 1
        while (end < len(rows) and rows[end].speaker != rows[end - 1].speaker
               and rows[end].start_ms - rows[end - 1].end_ms <= EXCHANGE_GAP_MS):
            end += 1
        if end - at > 1:
            for row in rows[at:end]:
                row.exchange = f'talk-{key_of(rows[at].first_cue)}'
        at = end
    return rows


def genre_of(source, feats) -> tuple[str, list[Reason]]:
    """The kind of game, from the caller, else from the vocabulary with the captions that used it."""
    if source.genre in GENRES:
        return source.genre, [Reason('指定的游戏类型', 1.0, '', source.genre)]
    counts, first = Counter(), {}
    for cue, row in zip(source.cues, feats):
        for name in row.genres:
            counts[name] += 1
            first.setdefault(name, cue.id)
    if not counts or counts.most_common(1)[0][1] < max(3, len(feats) * .01):
        return 'talk', [Reason('没有足够的游戏用语', 0.0)]
    # The shares, not the counts: 「boss」 and 「装备」 turn up in every kind of game.
    ranked = counts.most_common()
    name, count = ranked[0]
    return name, [Reason('游戏用语', round(number / len(feats), 3), first[kind], f'{GENRES[kind].label} {number} 句')
                  for kind, number in ranked[:3]]


# ---------------------------------------------------------------- events

def events(source, feats, genre: str) -> list[Event]:
    """What happens, decided from the caption and the captions around it."""
    cues, found = source.cues, []
    grammar = GENRES[genre]
    several = len({cue.speaker for cue in cues if cue.speaker}) > 1
    evidence = _running([row.activity for row in feats])
    for at, (cue, row) in enumerate(zip(cues, feats)):
        hits: dict[str, tuple] = {}
        for index, start, end in row.events:
            rule = EVENTS[index]
            if rule.kind not in hits or rule.confidence > hits[rule.kind][0].confidence:
                hits[rule.kind] = (rule, start, end)
        near = evidence(at - 8, at + 9)
        gacha, waiting = near.get('gacha', 0), near.get('waiting', 0)
        subject = any(category == 'boss' for *_, category in row.mentions)
        if 'fail' in hits:
            if hits['fail'][0].name == '差一点':
                hits.pop('success', None)
            elif 'success' in hits and hits['success'][0].name == '对手倒下' or subject and hits['fail'][0].name == '死亡':
                rule, start, end = hits.pop('fail')
                hits.setdefault('success', (rule, start, end))
        if gacha < 2:
            hits.pop('gacha_pull', None)
            hits.pop('gacha_result', None)
        if grammar.round_kind != 'match' and (genre != 'creature' or near.get('ranked', 0) < 2.5):
            for kind in ('match_start', 'match_end', 'rank_change'):
                hits.pop(kind, None)
        elif 'match_end' in hits:       # 「水晶没了」 ends the match; it is not one more death in it
            hits.pop('fail', None)
            hits.pop('success', None)
        if 'challenge' in hits:         # 「敢不敢不喝药把他过了」 has not beaten anybody yet
            for kind in ('success', 'fail', 'match_end'):
                hits.pop(kind, None)
        if 'review' in hits:
            hits.pop('fail', None)
        if at and hits.keys() & {'fail', 'success'} and near.get('battle', 0) + near.get('ranked', 0) + gacha < 1 and not subject:
            for kind in ('fail', 'success'):        # nothing is being played around here
                if kind in hits and hits[kind][0].name in ('死亡', '失误', '对手倒下'):
                    hits.pop(kind)
        if not several:
            hits.pop('guest_leave', None)
        for kind, (rule, start, end) in hits.items():
            confidence = rule.confidence
            if kind == 'waiting' and waiting < 2.5:
                confidence -= .25
            event = Event(f'ev-{kind}-{key_of(cue.id)}', kind, cue.start_ms, cue.end_ms, [cue.id], cue.text,
                          round(confidence, 2), [name for *_, name, _category in row.mentions],
                          rule.result, [], [Reason(rule.name, rule.confidence, cue.id, cue.text[start:end])])
            if kind == 'joke':
                event = _joke(cues, feats, at, event)
            elif kind in ('question', 'recap', 'explain'):
                event.context_cue_ids = [cues[index].id for index in _answer(cues, feats, at)]
            if event:
                found.append(event)
    found.extend(_boosts(source, found))
    return _merged(found)


def _running(rows):
    """Sums of evidence over any caption range in O(kinds)."""
    totals = [Counter()]
    for row in rows:
        total = Counter(totals[-1])
        total.update(row)
        totals.append(total)

    def between(start, end):
        low, high = totals[max(0, start)], totals[min(len(rows), max(0, end))]
        return {kind: high[kind] - low[kind] for kind in high if high[kind] - low[kind] > 1e-6}
    return between


def _joke(cues, feats, at, event):
    """The laugh is not the joke: the line before it is, and the lines before that set it up."""
    laugh = cues[at]
    bare = not feats[at].words or feats[at].folded.startswith(('哈哈哈', '笑死'))
    punch = at - 1 if bare and at and laugh.start_ms - cues[at - 1].end_ms < 6_000 else at
    while punch and not feats[punch].words and laugh.start_ms - cues[punch - 1].end_ms < 10_000:
        punch -= 1
    setup = []
    for index in range(punch - 1, max(-1, punch - 7), -1):
        if cues[index + 1].start_ms - cues[index].end_ms > 9_000 or cues[punch].start_ms - cues[index].start_ms > 30_000:
            break
        setup.append(cues[index].id)
        if feats[index].shift >= .5:
            break
    if not setup:
        return None
    line = cues[punch]
    event.id = f'ev-joke-{key_of(line.id)}'
    event.start_ms, event.end_ms, event.text = line.start_ms, laugh.end_ms, line.text
    event.cue_ids = list(dict.fromkeys(cue.id for cue in cues[punch:at + 1]))
    event.context_cue_ids = setup[::-1]
    event.reasons[0].detail = laugh.text[:20]
    return event


def _answer(cues, feats, at):
    """The captions that belong to a question or an explanation: until a pause or the next subject."""
    rows = []
    for index in range(at + 1, min(len(cues), at + 9)):
        if cues[index].start_ms - cues[index - 1].end_ms > 7_000 or feats[index].shift >= .7:
            break
        rows.append(index)
    return rows


def _boosts(source, found):
    """Another module saw the picture change or the chat explode: scene cuts become events of their own."""
    rows, starts = [], [cue.start_ms for cue in source.cues]
    for signal in source.signals:
        at = min(max(0, bisect_right(starts, signal.start_ms) - 1), len(starts) - 1)
        cue = source.cues[at]
        if signal.kind == 'scene_cut':
            rows.append(Event(f'ev-scene_change-{key_of(cue.id, signal.start_ms)}', 'scene_change', signal.start_ms, signal.end_ms,
                              [cue.id], cue.text, .5, [], '', [], [Reason('画面切换', .5, cue.id, '来自外部信号')]))
        elif signal.kind == 'danmaku_peak':
            for event in found:
                if -20_000 <= event.end_ms - signal.start_ms <= 5_000:
                    event.confidence = round(min(1.0, event.confidence + .1), 2)
                    event.reasons.append(Reason('弹幕同时变多', .1, cue.id))
    return rows


def _merged(found):
    """「死了死了」 over three captions is one event."""
    rows: list[Event] = []
    last: dict[str, Event] = {}
    for event in sorted(found, key=lambda row: (row.start_ms, row.kind)):
        before = last.get(event.kind)
        if (before and event.start_ms - before.end_ms < 7_000 and event.result == before.result
                and event.kind not in ('question', 'goal', 'challenge')):
            before.end_ms = max(before.end_ms, event.end_ms)
            before.cue_ids = list(dict.fromkeys((*before.cue_ids, *event.cue_ids)))
            before.terms = list(dict.fromkeys((*before.terms, *event.terms)))
            if event.confidence > before.confidence:
                before.confidence, before.text = event.confidence, event.text
            before.reasons.extend(event.reasons)
            continue
        rows.append(event)
        last[event.kind] = event
    return rows


# ---------------------------------------------------------------- boundaries

@dataclass
class Weights:
    """How much each part of the boundary score counts. A part at 0 is not computed."""
    gap: float = .2
    shift: float = 1.0
    opens: float = 1.1
    closes: float = .65
    words: float = .75
    vector: float = 0.0
    subject: float = 1.1
    names: float = .4
    inside: float = .85


@dataclass
class Boundary:
    at: int                         # index of the caption that starts the new part
    score: float
    reasons: list[Reason] = field(default_factory=list)


def boundaries(reading: Reading, weights: Weights, vectors=None) -> list[Boundary]:
    """A score for starting something new at every caption but the first."""
    cues, feats, position, kinds = reading.source.cues, reading.feats, reading.position, reading.kinds
    count = len(cues)
    grammar = GENRES[reading.genre]
    opening, closing = defaultdict(list), defaultdict(list)
    for event in reading.events:
        at = position[event.cue_ids[0]]
        if grammar.opens.get(event.kind):
            opening[at].append((grammar.opens[event.kind] * event.confidence, event))
        if event.kind in ('match_end', 'success', 'abandon', 'gacha_result'):
            closing[position[event.cue_ids[-1]]].append((event.confidence, event))
    words = [row.words for row in feats]
    if weights.words:
        faded = _fading(words)
        words = [{word: weight * faded.get(word, 1.0) for word, weight in row.items()} for row in words]
    lexical = _depths(cues, words, _bag, _cosine) if weights.words else None
    dense = _depths(cues, vectors, _mean, _dot) if weights.vector and vectors else None
    spans = [(position[row.first_cue], position[row.last_cue]) for row in reading.rounds if row.kind == 'match']
    rows = []
    for at in range(1, count):
        reasons, cue = [], cues[at]

        def add(rule, value, weight, detail='', ref=None):
            if abs(value * weight) >= .03:
                reasons.append(Reason(rule, round(value * weight, 3), ref or cue.id, detail))
        gap = max(0, cue.start_ms - max(row.end_ms for row in cues[max(0, at - 3):at])) / 1000
        playing = any(first < at <= last for first, last in spans) and not opening.get(at)
        if weights.gap and gap > 1.5:       # silence during a match is concentration, not a new subject
            add('停顿', min(1.0, math.log1p(gap / 4) / math.log1p(12)), weights.gap * (.3 if playing else 1.0), f'{gap:.0f} 秒')
        if weights.shift:
            if feats[at].shift:
                add(feats[at].shift_rule, feats[at].shift, weights.shift, cue.text[:16])
            elif feats[at - 1].shift and gap < 3 and feats[at - 1].shift_rule == '收尾':
                add('上一句收尾', feats[at - 1].shift, weights.shift * .5, cues[at - 1].text[:16], cues[at - 1].id)
        if weights.opens and opening.get(at):
            strength, event = max(opening[at], key=lambda row: row[0])
            add('开始：' + EVENT_LABEL[event.kind], strength, weights.opens, event.text[:16])
        if weights.closes:
            ended = [(strength * (1 - .25 * (at - 1 - back)), event) for back in range(max(0, at - 4), at)
                     for strength, event in closing.get(back, ())]
            if ended:
                strength, event = max(ended, key=lambda row: row[0])
                add('前面刚结束：' + EVENT_LABEL[event.kind], strength, weights.closes, event.text[:16], event.cue_ids[-1])
        if lexical:
            add('用词改变', lexical[at], weights.words)
        if dense:
            add('语义改变', dense[at], weights.vector)
        if weights.subject and kinds[at] != kinds[at - 1]:
            add('内容类型改变', 1.0, weights.subject, f'{CONTENT_TYPES[kinds[at - 1]]} → {CONTENT_TYPES[kinds[at]]}')
        if weights.names:
            left = {name for row in feats[max(0, at - 10):at] for *_, name, _c in row.mentions}
            fresh = {name for row in feats[at:at + 2] for *_, name, _c in row.mentions}
            right = {name for row in feats[at:at + 10] for *_, name, _c in row.mentions}
            if left and fresh and not left & right:
                add('谈到的对象改变', 1.0, weights.names, '、'.join(sorted(fresh)[:3]))
        if weights.inside:
            if gap < 1.0 and feats[at - 1].unfinished:
                add('上一句没说完', -1.0, weights.inside, cues[at - 1].text[-8:], cues[at - 1].id)
            if playing:
                add('还在同一局里', -1.0, weights.inside)
        rows.append(Boundary(at, round(sum(reason.weight for reason in reasons), 4), reasons))
    return rows


def _fading(rows):
    """Words that run through the whole video say little about where a topic changes."""
    blocks = [set().union(*(row.keys() for row in rows[at:at + 20])) for at in range(0, len(rows), 20)]
    if len(blocks) < 5:
        return {}
    counts = Counter(word for block in blocks for word in block)
    return {word: .15 if share > .5 else .45 if share > .3 else .75 for word, number in counts.items()
            if (share := number / len(blocks)) > .18}


def _bag(rows):
    total = Counter()
    for row in rows:
        for word, weight in row.items():
            total[word] += weight
    return total


def _cosine(left, right):
    if not left or not right:
        return None
    dot = sum(weight * right.get(word, 0) for word, weight in left.items())
    norm = math.sqrt(sum(v * v for v in left.values()) * sum(v * v for v in right.values()))
    return dot / norm if norm else None


def _mean(rows):
    total = [0.0] * len(rows[0]) if rows else []
    for row in rows:
        for at, value in enumerate(row):
            total[at] += value
    return total


def _dot(left, right):
    if not left or not right:
        return None
    norm = math.sqrt(sum(v * v for v in left) * sum(v * v for v in right))
    return sum(a * b for a, b in zip(left, right)) / norm if norm else None


def _depths(cues, rows, combine, similarity):
    """How deep the likeness of what is before and after dips at each caption, 0..1 (TextTiling)."""
    count = len(rows)
    likeness = [1.0] * count
    for at in range(1, count):
        first, chars = at, 0
        while first and at - first < WINDOW_CUES and chars < WINDOW_CHARS:
            first -= 1
            chars += len(cues[first].text)
        last, chars = at, 0
        while last < count and last - at < WINDOW_CUES and chars < WINDOW_CHARS:
            chars += len(cues[last].text)
            last += 1
        value = similarity(combine(rows[first:at]), combine(rows[at:last]))
        likeness[at] = likeness[at - 1] if value is None else value
    depths = [0.0] * count
    top = sorted(likeness[1:])[int(.95 * (count - 1))] if count > 2 else 1.0
    for at in range(1, count):
        left = right = likeness[at]
        for back in range(at - 1, max(0, at - WINDOW_CUES), -1):
            if likeness[back] < left - .02:
                break
            left = max(left, likeness[back])
        for ahead in range(at + 1, min(count, at + WINDOW_CUES)):
            if likeness[ahead] < right - .02:
                break
            right = max(right, likeness[ahead])
        # Only the bottom of a dip is a boundary; its slopes are not.
        lowest = min(likeness[max(1, at - 3):at + 4])
        if likeness[at] <= lowest + 1e-9:
            depths[at] = min(1.0, max(0.0, (left + right) / 2 - likeness[at]) / max(.15, top) * 1.3)
    return depths


NEAR_NAME, BACKGROUND, WELL_READ = 4, .2, .2


def coverage(feats) -> float:
    """The share of captions in which the rules recognize play. Under ``WELL_READ`` this streamer talks past them."""
    return sum(sum(value for kind, value in row.activity.items() if kind not in ('chat', 'qa', 'waiting')) >= .5 for row in feats) / max(1, len(feats))


def _ladder(genre, feats) -> bool:
    """Matches that count for a rank. A team game may also be played for fun or for loot."""
    said = sum(1 for row in feats if any(kind == 'ranked' and name in ('段位', '胜负星', '段位名') for kind, name, _ in row.activity_rules))
    return GENRES[genre].round_kind == 'match' and said >= 3


def subjects(cues, feats, found, rounds, position, genre, switch: float = 2.0) -> list[str]:
    """The content type at every caption, as the cheapest explanation of all evidence (Viterbi).

    A single caption proves little: 「装备」 in the middle of a fight is not an equipment section. Staying
    costs nothing and changing costs ``switch``, so the type only moves when enough evidence nearby agrees.
    """
    kinds = list(CONTENT_TYPES)
    match = _ladder(genre, feats)
    main = GENRES[genre].main
    main = 'ranked' if match and main == 'battle' else main
    named = [any(category != 'person' for *_, category in row.mentions) for row in feats]
    about_game = [any(named[max(0, at - NEAR_NAME):at + NEAR_NAME + 1]) for at in range(len(feats))] if coverage(feats) < WELL_READ else [False] * len(feats)
    playing = {at for row in rounds if row.kind != 'gacha' for at in range(position[row.first_cue], position[row.last_cue] + 1)}
    happened = defaultdict(list)
    for event in found:
        for cue_id in event.cue_ids:
            happened[position[cue_id]].append(event.kind)
    best, back = {kind: 0.0 for kind in kinds}, []
    for at, row in enumerate(feats):
        gain = Counter()
        for kind, value in row.activity.items():
            gain[kind] += min(2.4, value)
        for kind in happened.get(at, ()):
            for name, value in _EVENT_TYPES.get(kind, ()):
                gain[name] += value
        silent = at + 1 < len(feats) and cues[at + 1].start_ms - cues[at].end_ms > 20_000
        if at in playing or silent and genre not in ('talk', 'story'):
            gain['battle'] += .35       # inside a round, or too busy to talk
        if match:                       # in a team game the fighting is the match
            gain['ranked'] += gain.pop('battle', 0.0)
        if about_game[at]:              # its names keep coming up: this is the game, whatever words are used
            gain[main] += BACKGROUND
        elif not row.mentions and at not in playing and not silent and sum(gain.values()) < .3:
            gain['chat'] += .2          # talking without a break about nothing in the game
        top = max(kinds, key=lambda name: best[name])
        came, now = {}, {}
        for kind in kinds:
            stay, move = best[kind], best[top] - switch
            came[kind] = kind if stay >= move else top
            now[kind] = max(stay, move) + gain.get(kind, 0.0)
        best = now
        back.append(came)
    path, kind = [], max(kinds, key=lambda name: best[name])
    for came in reversed(back):
        path.append(kind)
        kind = came[kind]
    return path[::-1]


_EVENT_TYPES = {
    'attempt': (('battle', .7),), 'fail': (('battle', .8),), 'retry': (('battle', .8),), 'success': (('battle', .7),),
    'match_start': (('ranked', 1.6),), 'match_end': (('ranked', 1.2),), 'rank_change': (('ranked', 1.0),),
    'gacha_pull': (('gacha', 1.2),), 'gacha_result': (('gacha', 1.2),), 'question': (('qa', 1.4),), 'waiting': (('waiting', 1.0),),
    'guest_join': (('multi_voice', 1.0),), 'reveal': (('story', .4),), 'choice': (('story', .4),),
}


# ---------------------------------------------------------------- choosing the cuts

@dataclass(frozen=True)
class Grain:
    """How fine a partition is: what a cut has to be worth and how long a part may be."""
    cost: float
    shortest_ms: int
    longest_ms: int                 # not a limit: beyond it, cuts get cheaper
    pull: float = .5


GRAINS = {
    'topic': Grain(.6, 25_000, 150_000),
    'fine': Grain(.8, 60_000, 240_000),
    'standard': Grain(.9, 90_000, 420_000),
    'coarse': Grain(1.4, 300_000, 900_000),
}


def choose(source, scores: list[Boundary], grain: Grain, among=None) -> list[int]:
    """The caption indexes where a part starts, best total score first and always including 0.

    A cut must earn its cost. The cost is fixed per grain and never a target count, so an edit in one place
    does not move the cuts an hour away. ``among`` limits the choice to the cuts of a finer grain: that is
    what makes the three levels of detail nest.
    """
    cues, duration = source.cues, source.duration_ms
    if len(cues) < 2:
        return [0] if cues else []
    if among is None:
        keep = {}
        for row in scores:              # the best cut of any 12 seconds is enough to choose from
            slot = cues[row.at].start_ms // 12_000
            if row.score > .1 and (slot not in keep or row.score > keep[slot].score):
                keep[slot] = row
        rows = sorted(keep.values(), key=lambda row: row.at)
    else:
        allowed = set(among)
        rows = [row for row in scores if row.at in allowed]
    points = [(0, 0.0, 0)] + [(row.at, row.score, cues[row.at].start_ms) for row in rows]

    def stretch(length):
        return grain.pull * math.log2(length / grain.longest_ms) if length > grain.longest_ms else 0.0
    best = [0.0] + [-math.inf] * (len(points) - 1)
    came = [0] * len(points)
    for here in range(1, len(points)):
        _, score, start = points[here]
        if duration - start < grain.shortest_ms:
            continue
        for before in range(here - 1, -1, -1):
            length = start - points[before][2]
            if length < grain.shortest_ms or best[before] == -math.inf:
                continue
            total = best[before] + score - grain.cost - stretch(length)
            if total > best[here]:
                best[here], came[here] = total, before
            if length > grain.longest_ms * 6:
                break
    last = max((at for at in range(len(points)) if best[at] > -math.inf),
               key=lambda at: best[at] - stretch(duration - points[at][2]))
    cuts = []
    while last:
        cuts.append(points[last][0])
        last = came[last]
    return [0, *reversed(cuts)]


# ---------------------------------------------------------------- what a part is about

def content_type(reading: Reading, first, last, inside, *, speakers=1, quiet=0.0) -> tuple[str, list[str], list[Reason]]:
    """(type, other types in it, why) of the captions first..last-1.

    Most of the answer is how long ``subjects`` stayed with each type; the evidence inside the part decides
    between close ones. Two speakers are a call only when the talk is about the call itself.
    """
    feats, kinds = reading.feats[first:last], reading.kinds[first:last]
    counts, parts, totals = Counter(), defaultdict(list), Counter()
    for row in feats:
        for kind, name, weight in row.activity_rules:
            counts[kind, name, weight] += 1
    match = _ladder(reading.genre, reading.feats)
    for (kind, name, weight), number in counts.items():
        kind = 'ranked' if match and kind == 'battle' else kind
        value = weight * math.sqrt(number)       # the tenth 「技能」 says less than the first
        totals[kind] += value
        parts[kind].append((value, name, number))
    for event in inside:
        for kind, value in _EVENT_TYPES.get(event.kind, ()):
            kind = 'ranked' if match and kind == 'battle' else kind
            totals[kind] += .5 * value
            parts[kind].append((.5 * value, EVENT_LABEL[event.kind], 1))
    whole = sum(totals.values()) or 1.0
    share = Counter(kinds)
    score = Counter({kind: .65 * share[kind] / max(1, len(kinds)) + .35 * totals[kind] / whole for kind in {*share, *totals}})
    if speakers < 2:
        score['multi_voice'] *= .3
    if quiet > .6 and not match and score['battle']:
        score['battle'] += .05          # long silence is play, not talk
    ranked = sorted(((value, kind) for kind, value in score.items() if value > 0), key=lambda row: (-row[0], row[1]))
    if not ranked:
        return 'chat', [], [Reason('没有明显的内容线索', 0.0)]
    top, kind = ranked[0]
    others = [name for value, name in ranked[1:4] if value >= .45 * top]
    best = Counter()
    number = Counter()
    for value, name, count in parts[kind]:
        best[name] += value
        number[name] += count
    why = [Reason(name, round(value, 2), '', f'{number[name]} 处') for name, value in best.most_common(3)]
    return kind, others, why or [Reason('前后都在讲这个', round(top, 2))]


# ---------------------------------------------------------------- rounds

def rounds(source, found, genre) -> list[Round]:
    """Matches, attempts and pulls: from what starts one to what ends it."""
    cues = source.cues
    position = {cue.id: at for at, cue in enumerate(cues)}
    kind = GENRES[genre].round_kind
    rows = []
    if kind == 'match' or genre == 'creature':      # a creature game has a ladder next to its adventure
        rows += _rounds('match', ('match_start',), ('match_end',), found, cues, position, 45 * 60_000)
    if kind == 'attempt' or genre == 'gacha_rpg':
        rows += _rounds('attempt', ('attempt', 'retry'), ('fail', 'success', 'abandon'), found, cues, position, 12 * 60_000)
    rows += _rounds('gacha', ('gacha_pull',), ('gacha_result',), found, cues, position, 8 * 60_000)
    rows.sort(key=lambda row: (row.start_ms, row.kind))
    counter: Counter = Counter()
    for row in rows:
        counter[row.kind] += 1
        row.index = counter[row.kind]
    return rows


def _rounds(kind, opens, closes, found, cues, position, longest):
    rows, start = [], None
    for event in found:
        if event.confidence < .55:
            continue
        if event.kind in opens:
            if start is not None and event.start_ms - start.start_ms > 240_000 and kind == 'match':
                last = max(position[start.cue_ids[-1]], position[event.cue_ids[0]] - 1)     # nobody said how it ended
                rows.append(Round(f'rd-{kind}-{key_of(start.id)}', kind, 0, start.start_ms, cues[last].end_ms,
                                  start.cue_ids[0], cues[last].id, '', [start.id]))
                start = None
            if start is None or kind != 'match' and event.start_ms - start.start_ms > 90_000:
                start = event
        elif event.kind in closes and start is not None and event.start_ms >= start.end_ms:
            if event.start_ms - start.start_ms <= longest:
                result = {'fail': 'loss', 'success': 'win', 'abandon': 'loss'}.get(event.kind, event.result)
                last = event.cue_ids[-1]
                rows.append(Round(f'rd-{kind}-{key_of(start.id)}', kind, 0, start.start_ms, cues[position[last]].end_ms,
                                  start.cue_ids[0], last, result, [start.id, event.id]))
            start = None
    return rows


def domain_of(texts) -> str:
    """Which of several open goals a line belongs to, by its vocabulary; '' when it does not say."""
    joined = ' '.join(texts)
    scores = {name: len(pattern.findall(joined)) for name, pattern in DOMAINS.items()}
    best = max(scores, key=scores.get)
    return best if scores[best] else ''

