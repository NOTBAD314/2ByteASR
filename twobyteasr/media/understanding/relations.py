"""What belongs together over a whole video: goals and their attempts, subjects that come back, old jokes.

Nothing here looks at a window. A goal stays open until somebody reaches it, gives it up or the video ends,
so 「今晚不上天穹我不下播」 and the promotion an hour later are one story whatever was talked about in between.
Each step says why it was put there.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
import math
import re

from .contract import Arc, ArcStep, Event, PHASES, Reason, Relation, Topic, key_of
from .lexicon import ROLE_CATEGORIES, common_word, does_something, fold, names_something
from .rules_zh import GENRES, REACHED, asserted
from .structure import Reading, domain_of, turns

SAME_STEP_MS = 45_000
FIT = .35
_NUMBERED = re.compile(r'[一二两三四五六七八九十百\d]')
# Subjects in which 「挂了」 is about a driving test until a shared name says otherwise.
ASIDE = {'chat', 'qa', 'waiting', 'story', 'dex'}


# ---------------------------------------------------------------- goals

@dataclass
class _Goal:
    said: object = None             # the event that states it; None when only attempts imply it
    names: dict = field(default_factory=dict)       # term -> category
    domain: str = ''
    steps: list = field(default_factory=list)
    last_ms: int = 0
    status: str = 'open'
    weak: bool = False              # only counts once something came of it
    parent: '_Goal | None' = None


def arcs(reading: Reading) -> tuple[list[Arc], list[Relation]]:
    goals: list[_Goal] = []
    feats, position = reading.feats, reading.position
    match_game = GENRES[reading.genre].round_kind == 'match'
    ladder = match_game or any(event.kind == 'match_start' for event in reading.events)

    def names_of(event, reach=0):
        first, last = position[event.cue_ids[0]], position[event.cue_ids[-1]]
        return {name: category for row in feats[max(0, first - reach):last + 1 + reach] for *_, name, category in row.mentions
                if category != 'person'}

    def fit(goal, event, names, domain, recent):
        shared = set(names) & set(goal.names)
        score, why = 0.0, []
        if shared:
            score += .55
            why.append('同样提到' + '、'.join(sorted(shared)[:2]))
        if domain and goal.domain:
            score += .35 if domain == goal.domain else -.4
            if domain == goal.domain:
                why.append('同一类目标')
        elif names and goal.names and not shared and set(names.values()) & set(goal.names.values()) & {'boss', 'creature'}:
            score -= .3             # another boss is another goal
        elif goal.said is not None:
            same = [word for word in feats[position[event.cue_ids[0]]].words
                    if word in feats[position[goal.said.cue_ids[0]]].words and not common_word(word)]
            if same:
                score += .3
                why.append('用了同样的词：' + same[0])
        gone = max(0, event.start_ms - goal.last_ms) / 60_000
        score += .25 * math.exp(-gone / 20)
        if goal is recent:
            score += .15
            why.append('正在进行的目标')
        if reading.kinds[position[event.cue_ids[0]]] in ('battle', 'ranked', 'gacha', 'equipment'):
            score += .08
        return score, '；'.join(why) or f'{gone:.0f} 分钟内没有别的目标'

    def add(goal, phase, event, why):
        last = goal.steps[-1] if goal.steps else None
        if last and _SAME.get(last.phase, last.phase) == _SAME.get(phase, phase) and event.start_ms - last.end_ms < SAME_STEP_MS and phase not in ('goal', 'challenge'):
            last.end_ms = max(last.end_ms, event.end_ms)
            last.cue_ids = list(dict.fromkeys((*last.cue_ids, *event.cue_ids)))
            return
        goal.steps.append(ArcStep(phase, event.id, list(event.cue_ids), event.start_ms, event.end_ms, event.confidence, why))
        goal.last_ms = max(goal.last_ms, event.end_ms)

    def tried(goal):
        return any(step.phase in ('attempt', 'retry', 'fail') for step in goal.steps)

    used = set()
    for event in sorted(reading.events, key=lambda row: (row.start_ms, _ORDER.get(row.kind, 9))):
        at = position[event.cue_ids[0]]
        phase = _phase(event, match_game)
        if phase is None or (at, phase) in used:
            continue
        used.add((at, phase))
        names = names_of(event)
        domain = domain_of([event.text]) or {'match_start': 'rank', 'match_end': 'rank', 'rank_change': 'rank',
                                             'gacha_pull': 'gacha', 'gacha_result': 'gacha'}.get(event.kind, '')
        if not domain and 'boss' in names.values():
            domain = 'boss'
        if ladder and phase in ('goal', 'challenge') and domain in ('', 'quest') and 'mode' in names.values():
            domain = 'rank'
        alive = [goal for goal in goals if goal.status == 'open']
        recent = max(alive, key=lambda goal: goal.last_ms, default=None)

        if phase in ('goal', 'challenge'):
            # 「敢不敢」 and the answer a minute later state one goal, not two.
            near = next((goal for goal in reversed(alive) if goal.said and event.start_ms - goal.said.start_ms < 90_000
                         and not any(step.phase in ('attempt', 'retry') for step in goal.steps) and (not domain or not goal.domain or domain == goal.domain or set(names) & set(goal.names))), None)
            weak = event.confidence < .65
            if near:
                if not weak:
                    add(near, phase, event, '紧接着提出的同一目标')
                    near.names = {**names, **near.names}
                    near.domain = near.domain or domain
                    near.weak = False
                continue
            again = next((goal for goal in reversed(alive) if domain and goal.domain == domain and set(names) & set(goal.names)), None)
            if again:               # said once more, not a second goal
                continue
            goal = _Goal(event, names or names_of(event, 2), domain, weak=weak)
            if event.reasons[0].rule == '先弄到' and recent and recent.said and tried(recent):
                goal.parent = recent
                add(recent, 'adjust', event, '先去做准备再回来')
            add(goal, phase, event, '说出了目标')
            goals.append(goal)
            continue

        if event.kind in ('match_start', 'match_end'):      # one match can serve a promotion and a bet at once
            for goal in goals:
                if goal.status == 'abandoned' and goal.domain == 'rank' and phase == 'attempt' and event.start_ms - goal.last_ms < 900_000:
                    goal.status = 'open'        # 「不玩了」 was about the character: the next match is on
                    goal.steps = [step for step in goal.steps if step.phase != 'abandon']
                if goal.status != 'open' or goal.domain not in ('rank', 'bet') or phase == 'success' and goal.domain == 'rank':
                    continue
                add(goal, 'retry' if phase == 'attempt' and tried(goal) else phase, event, '同一局对局')
                if phase == 'success':
                    goal.status = 'completed'
            continue

        aside = reading.kinds[at] in ASIDE and not match_game or reading.kinds[at] in ('chat', 'waiting') and event.kind not in ('match_start', 'match_end', 'rank_change')
        pool = alive + [goal for goal in goals if goal.status != 'open'
                        and (phase == 'review' or event.start_ms - goal.last_ms < (600_000 if goal.status == 'abandoned' else 150_000))]
        ranked = []
        for goal in pool:
            score, why = fit(goal, event, names, domain, recent)
            if goal.status != 'open' and phase in ('attempt', 'fail', 'success', 'adjust') and not set(names) & set(goal.names):
                score -= .3
            if (match_game and goal.domain == 'bet' or ladder and goal.domain == 'rank') and phase in ('attempt', 'retry', 'fail'):
                continue            # a death is not a lost match, a fight is not a new one
            if goal.domain == 'rank' and phase == 'success' and not (event.kind == 'rank_change' and set(names) & set(goal.names)
                                                                    or _reached(goal, reading, at)):
                continue
            if aside and not set(names) & set(goal.names) and phase != 'review':
                continue
            if phase == 'adjust' and not tried(goal):
                continue
            ranked.append((score, -goals.index(goal), why, goal))
        best = max(ranked, default=None, key=lambda row: row[:2])
        if best and best[0] >= FIT:
            _, _, why, goal = best
            if phase == 'attempt' and tried(goal):
                phase = 'retry'
            elif phase == 'retry' and not tried(goal):
                phase = 'attempt'
            if phase == 'review' and goal.status == 'open' and not tried(goal):
                continue
            if goal.status != 'open' and phase in ('retry', 'fail', 'attempt'):
                goal.status = 'open'            # it was not over after all
                goal.steps = [step for step in goal.steps if step.phase != 'success' or event.start_ms - step.end_ms > 150_000]
            add(goal, phase, event, why)
            if phase == 'success':
                goal.status = 'completed'
            elif phase == 'abandon':
                goal.status = 'abandoned'
        elif phase in ('attempt', 'retry', 'fail') and not aside and not match_game and ('boss' in names.values() or phase != 'attempt'):
            goal = _Goal(None, names_of(event, 2), domain, weak=True)
            add(goal, 'attempt' if phase == 'retry' else phase, event, '没有说出目标，由反复尝试推断')
            goals.append(goal)

    _late_success(goals, reading, add)
    return _finish(goals, reading)


_SAME = {'retry': 'attempt'}
TOLD = .7                       # confidence of a step a model pointed at
_ORDER = {'challenge': 0, 'goal': 1, 'review': 2, 'match_end': 3, 'fail': 3, 'success': 4, 'adjust': 5, 'retry': 6, 'attempt': 7, 'match_start': 7}


def _phase(event, match_game):
    kind = event.kind
    if kind in PHASES:
        return None if event.confidence < .55 else kind
    if kind == 'match_start':
        return 'attempt'
    if kind == 'match_end':
        return {'loss': 'fail', 'win': 'success'}.get(event.result)
    if kind == 'gacha_pull':
        return 'attempt'
    if kind == 'gacha_result':
        return {'miss': 'fail', 'hit': 'success'}.get(event.result)
    if kind == 'rank_change' and event.result == 'up':
        return 'success'
    return None


def _reached(goal, reading, at):
    """The caption says it is done and the target is named in it or right beside it."""
    if not REACHED.search(reading.feats[at].folded):
        return False
    near = {name for row in reading.feats[max(0, at - 1):at + 2] for *_, name, _c in row.mentions}
    return bool(near & set(goal.names))


def _late_success(goals, reading, add):
    """「上了 天穹 上了」 matches no rule for winning. It names the target and says it is done, which is enough."""
    cues, feats = reading.source.cues, reading.feats
    by_cue = {row.cue_ids[0]: row for row in reading.events if row.kind in ('success', 'rank_change', 'attempt', 'match_end')}
    for goal in goals:
        if goal.status != 'open' or goal.said is None or not goal.names:
            continue
        for at in range(len(cues) - 1, 0, -1):
            if cues[at].start_ms <= goal.last_ms - 60_000 or cues[at].start_ms <= goal.said.end_ms + 60_000:
                break
            row = feats[at]
            if REACHED.search(row.folded) and {name for *_, name, _c in row.mentions} & set(goal.names) and not _not_yet(row.folded):
                event = by_cue.get(cues[at].id)
                if event is None:
                    event = Event(f'ev-success-{key_of(cues[at].id)}', 'success', cues[at].start_ms, cues[at].end_ms, [cues[at].id],
                                  cues[at].text, .7, [name for *_, name, _c in row.mentions], '', [], [Reason('目标达成', .7, cues[at].id)])
                    if any(known.id == event.id for known in reading.events):
                        break
                    reading.events.append(event)
                add(goal, 'success', event, '说出目标已经达到')
                goal.status = 'completed'
                break


def _not_yet(folded):
    match = REACHED.search(folded)
    return not asserted(folded, match.start(), match.end())


def _finish(goals, reading):
    reading.events.sort(key=lambda row: (row.start_ms, row.kind, row.id))
    rows, links = [], []
    ids = {}
    roles = list(dict.fromkeys(name for row in reading.feats for *_, name, category in row.mentions if category in ('boss', 'creature', 'character')))
    for goal in goals:
        goal.steps.sort(key=lambda step: (step.start_ms, list(PHASES).index(step.phase)))
        phases = Counter(step.phase for step in goal.steps)
        acted = sum(phases[name] for name in ('attempt', 'retry', 'fail', 'success', 'abandon', 'adjust'))
        if goal.said is None and (phases['fail'] + phases['retry'] < 2 or not goal.names) or goal.weak and goal.said and acted < 2:
            continue
        end = 'success' if phases['success'] else 'abandon' if phases['abandon'] else ''
        status = {'success': 'completed', 'abandon': 'abandoned'}.get(end, 'open')
        target = sorted(goal.names, key=lambda name: (goal.names[name] not in ROLE_CATEGORIES + ('mode',), -len(name)))
        if goal.said is not None:       # name only what the goal itself says, in full where it says it in short
            stated = ''.join(reading.feats[reading.position[cue_id]].folded for step in goal.steps if step.phase in ('goal', 'challenge') for cue_id in step.cue_ids)
            own = [name for name in target if name in names_in(reading, goal.steps)]
            short = [name for name in roles if len(name) > 3 and (fold(name)[-2:] in stated or fold(name)[:2] in stated)]
            target = own or short[:1]
        goal_text = goal.said.text if goal.said else '反复尝试' + (target[0] if target else '')
        ids[id(goal)] = arc = Arc(f'arc-{key_of(goal.steps[0].event_id, "goal")}', goal_text, goal.domain or 'other', status,
                                  goal.steps[0].start_ms, max(step.end_ms for step in goal.steps), target, goal.steps,
                                  max(phases['attempt'] + phases['retry'], phases['fail'] + phases['success']), goal.said is not None)
        rows.append(arc)
        links.extend(_story_links(arc))
    for goal in goals:
        if goal.parent is not None and id(goal) in ids and id(goal.parent) in ids:
            child, parent = ids[id(goal)], ids[id(goal.parent)]
            later = next((step for step in parent.steps if step.phase in ('retry', 'success') and step.start_ms > child.end_ms), None)
            if later and later.event_id != child.steps[-1].event_id:
                links.append(_relation('prerequisite', child.steps[-1].event_id, later.event_id, .7, '先准备好才回来再试',
                                       [*child.steps[-1].cue_ids, *later.cue_ids]))
    rows.sort(key=lambda arc: (arc.start_ms, arc.id))
    return rows, links


def told(reading: Reading, goals) -> tuple[list[Arc], list[Relation]]:
    """Goals from ``(goal, [(phase, caption index)])``: the same data ``arcs`` finds, each step an event of its caption."""
    known = {(event.kind, cue_id): event for event in reading.events for cue_id in event.cue_ids}
    rows, links = [], []
    for text, marks in goals:
        steps, tried = [], False
        for at, phase in sorted({(at, phase) for phase, at in marks}, key=lambda row: (row[0], list(PHASES).index(row[1]))):
            phase = 'attempt' if phase == 'retry' and not tried else phase
            tried = tried or phase == 'attempt'
            cue = reading.source.cues[at]
            event = known.get((phase, cue.id))
            if event is None:
                event = known[phase, cue.id] = Event(f'ev-{phase}-{key_of(cue.id)}', phase, cue.start_ms, cue.end_ms, [cue.id], cue.text, TOLD,
                                                     [name for *_, name, _c in reading.feats[at].mentions], '', [], [Reason('模型标出', TOLD, cue.id, text[:20])])
                reading.events.append(event)
            if all(step.event_id != event.id for step in steps):
                steps.append(ArcStep(phase, event.id, list(event.cue_ids), event.start_ms, event.end_ms, event.confidence, '模型归在这个目标下'))
        phases = Counter(step.phase for step in steps)
        if len(steps) < 2 or len(phases) < 2:
            continue
        end = next((step.phase for step in reversed(steps) if step.phase in ('success', 'abandon')), '')
        names = list(dict.fromkeys(name for step in steps if step.phase in ('challenge', 'goal') or step is steps[0] for cue_id in step.cue_ids
                                   for *_, name, category in reading.feats[reading.position[cue_id]].mentions if category != 'person'))
        said = [name for name in dict.fromkeys(name for row in reading.feats for *_, name, _c in row.mentions) if fold(name) in fold(text)]
        arc = Arc(f'arc-{key_of(steps[0].event_id, text)}', text, domain_of([text]) or 'other', {'success': 'completed', 'abandon': 'abandoned'}.get(end, 'open'),
                  steps[0].start_ms, max(step.end_ms for step in steps), said or names, steps,
                  max(phases['attempt'] + phases['retry'], phases['fail'] + phases['success']), bool(phases['goal'] + phases['challenge']))
        rows.append(arc)
        links.extend(_story_links(arc))
    reading.events.sort(key=lambda row: (row.start_ms, row.kind, row.id))
    return sorted(rows, key=lambda arc: (arc.start_ms, arc.id)), links


def names_in(reading, steps):
    """The names in the captions that state a goal."""
    return {name for step in steps if step.phase in ('goal', 'challenge') for cue_id in step.cue_ids
            for *_, name, _c in reading.feats[reading.position[cue_id]].mentions}


def _relation(kind, source, target, confidence, reason, cue_ids=()):
    return Relation(f'rel-{kind}-{key_of(source, target)}', kind, source, target, round(confidence, 2), reason, list(dict.fromkeys(cue_ids)))


def _story_links(arc):
    links = []
    for before, step in zip(arc.steps, arc.steps[1:]):
        if before.event_id == step.event_id:
            continue
        kind = 'causes' if before.phase == 'fail' and step.phase == 'adjust' else 'reviews' if step.phase == 'review' else 'follows'
        pair = (step, before) if kind == 'reviews' else (before, step)
        links.append(_relation(kind, pair[0].event_id, pair[1].event_id, min(before.confidence, step.confidence),
                               f'{PHASES[before.phase]} → {PHASES[step.phase]}', [*before.cue_ids, *step.cue_ids]))
    said = next((step for step in arc.steps if step.phase in ('goal', 'challenge')), None)
    end = next((step for step in reversed(arc.steps) if step.phase in ('success', 'abandon')), None)
    if said and end and said.event_id != end.event_id:
        links.append(_relation('resolves', said.event_id, end.event_id, .8, f'目标{"完成" if end.phase == "success" else "放弃"}', [*said.cue_ids, *end.cue_ids]))
        links.append(_relation('prerequisite', said.event_id, end.event_id, .8, '不知道目标就看不懂结果', [*said.cue_ids, *end.cue_ids]))
    if end and end.phase == 'success':      # the change that made the difference
        change = next((step for step in reversed(arc.steps) if step.phase == 'adjust' and step.end_ms <= end.start_ms), None)
        if change and change.event_id != end.event_id:
            links.append(_relation('prerequisite', change.event_id, end.event_id, .6, '最后一次成功用的是这里调整的办法', [*change.cue_ids, *end.cue_ids]))
    return links


# ---------------------------------------------------------------- subjects that come back

def topics(reading: Reading, starts: list[int], scores) -> tuple[list[Topic], list[Relation]]:
    """One topic per part, and which earlier topic each one returns to."""
    cues, feats = reading.source.cues, reading.feats
    why = {row.at: row.reasons for row in scores}
    spans = list(zip(starts, [*starts[1:], len(cues)]))
    spread = Counter(word for first, last in spans for word in {word for row in feats[first:last] for word in row.words})
    rows, bags, links = [], [], []
    seen: dict[str, int] = {}
    for index, (first, last) in enumerate(spans):
        bag = Counter()
        for row in feats[first:last]:
            for word, weight in row.words.items():
                bag[word] += weight
        for word in bag:
            bag[word] = math.sqrt(bag[word]) * math.log((len(spans) + 1) / spread[word]) if len(spans) > 2 else bag[word]
        named = Counter(name for row in feats[first:last] for *_, name, _c in row.mentions)
        kind = Counter(reading.kinds[first:last]).most_common(1)[0][0]
        best, thread = 0.0, None
        for earlier in range(len(rows)):
            score = _alike(bag, bags[earlier])
            if named and rows[earlier].content_type == kind:
                score *= 1.2
            if score > best:
                best, thread = score, earlier
        row = Topic(f'tp-{key_of(cues[first].id)}', cues[first].start_ms, cues[last - 1].end_ms, cues[first].id, cues[last - 1].id, kind,
                    [word for word, _ in sorted(bag.items(), key=lambda item: (-item[1], item[0]))[:6]], '', list(why.get(first, ())))
        if best >= .3:
            row.thread = rows[thread].thread
            before = seen[row.thread]
            if index - before > 1 and row.start_ms - rows[before].end_ms > 60_000:
                shared = sorted(set(row.key_terms) & set(rows[thread].key_terms), key=lambda word: -bag[word])
                links.append(_relation('returns_to', row.id, rows[before].id, min(.95, .4 + best),
                                       '又谈到' + ('、'.join(shared[:3]) or '同一批词'), [row.first_cue, rows[before].first_cue]))
        else:
            row.thread = f'th-{key_of(row.id)}'
        seen[row.thread] = index
        rows.append(row)
        bags.append(bag)
    return rows, links


def _alike(a, b):
    small, large = (a, b) if len(a) < len(b) else (b, a)
    dot = sum(value * large.get(word, 0) for word, value in small.items())
    norm = math.sqrt(sum(v * v for v in a.values()) * sum(v * v for v in b.values()))
    return dot / norm if norm else 0.0


# ---------------------------------------------------------------- old jokes and repeated explanations

def callbacks(reading: Reading) -> list[Relation]:
    """A word that so far only a joke used comes back much later."""
    cues, feats = reading.source.cues, reading.feats
    named = {name for row in feats for *_, name, _c in row.mentions}
    where: dict[str, list[int]] = {}
    turn_of = _turn_ids(reading)
    links, used = [], set()
    for joke in (event for event in reading.events if event.kind == 'joke'):
        own = {reading.position[cue_id] for cue_id in (*joke.context_cue_ids, *joke.cue_ids)}
        first, last = min(own), max(own)
        words = {word for at in own for word in feats[at].words
                 if not common_word(word, 800) and not _NUMBERED.search(word) and (names_something(word) or does_something(word))}
        for word in sorted(words):
            if word in named:
                continue
            if word not in where:       # by characters: a word splitter cuts an unusual word differently each time
                where[word] = [at for at, row in enumerate(feats) if word in row.folded]
            places = where[word]
            later = [at for at in places if cues[at].start_ms - cues[last].end_ms > 120_000]
            near = [at for at in places if first - 12 <= at <= last + 12]
            if not later or len(near) + len(later) < len(places) or len(later) > 4:
                continue            # used elsewhere too: an ordinary word
            for at in later:
                if at not in used:
                    used.add(at)
                    links.append(_relation('callback', turn_of[at], joke.id, .6, f'又提到「{word}」', [cues[at].id, *joke.cue_ids]))
    return links


def repeats(reading: Reading) -> list[Relation]:
    """The same explanation given again: two stretches minutes apart that share most of their rarer words."""
    cues, feats = reading.source.cues, reading.feats
    size = 4
    spread = Counter(word for row in feats for word in row.words)
    windows, index = [], defaultdict(list)
    for at in range(0, max(0, len(cues) - size + 1)):
        words = {word for row in feats[at:at + size] for word in row.words if spread[word] <= max(4, len(feats) * .03)}
        windows.append(words)
        for word in words:
            index[word].append(at)
    pairs = []
    for at, words in enumerate(windows):
        if len(words) < 4:
            continue
        shared = Counter(before for word in words for before in index[word]
                         if at - before > 3 * size and cues[at].start_ms - cues[before].end_ms > 180_000)
        for before, count in shared.items():
            score = count / min(len(words), max(4, len(windows[before])))
            if count >= 4 and score >= .45:
                pairs.append((score, at, before))
    pairs.extend(_same_sentence(cues, feats))
    turn_of, links, taken = _turn_ids(reading), [], set()
    for score, at, before in sorted(pairs, key=lambda row: (-row[0], row[1], row[2])):
        cell = at // 12, before // 12
        if any((cell[0] + down, cell[1] + across) in taken for down in (-1, 0, 1) for across in (-1, 0, 1)):
            continue                # the same place, found again one caption later
        taken.add(cell)
        if turn_of[at] != turn_of[before]:
            both = sorted(windows[min(at, len(windows) - 1)] & windows[min(before, len(windows) - 1)])
            links.append(_relation('repeats', turn_of[at], turn_of[before], min(.95, score + .2), '再次讲到' + '、'.join(both[:4]),
                                   [cues[row].id for start in (before, at) for row in range(start, min(len(cues), start + size))]))
    return links


def _same_sentence(cues, feats):
    """One sentence said again nearly word for word, minutes later."""
    grams, index = [], defaultdict(list)
    for at, row in enumerate(feats):
        text = ''.join(char for char in row.folded if char.isalnum())
        own = {text[start:start + 3] for start in range(len(text) - 2)} if len(text) >= 9 else set()
        grams.append(own)
        for gram in own:
            index[gram].append(at)
    pairs = []
    for at, own in enumerate(grams):
        shared = Counter(before for gram in own if len(index[gram]) < 12 for before in index[gram] if cues[at].start_ms - cues[before].end_ms > 180_000)
        for before, count in shared.items():
            score = count / min(len(own), len(grams[before]))
            if count >= 5 and score >= .5:
                pairs.append((min(1.0, score), at, before))
    return pairs


def answers(reading: Reading) -> list[Relation]:
    turn_of = _turn_ids(reading)
    return [_relation('answers', turn_of[reading.position[event.context_cue_ids[0]]], event.id, event.confidence, '紧接着的回答',
                      [*event.cue_ids, *event.context_cue_ids])
            for event in reading.events if event.kind == 'question' and event.context_cue_ids]


def _turn_ids(reading):
    ids, at = [], 0
    for turn in turns(reading.source.cues):
        last = reading.position[turn.last_cue]
        while at <= last:
            ids.append(turn.id)
            at += 1
    return ids
