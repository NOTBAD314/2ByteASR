"""Chapter titles and summaries built from what was said, never from a template alone.

A title names its subject: a character, a goal and how it went, a round and its result, the question that was
asked. ``empty_title`` decides whether anything is left once the words that fit every stream are taken
away; a title that fails it is replaced by a quotation. Every name in a title occurs in the chapter
(or is the goal the chapter belongs to), and every summary sentence lists the captions it rests on.
"""
from __future__ import annotations

from collections import Counter
import re

from .contract import PHASES, Sentence, key_of
from .lexicon import common_word, known_word, names_something
from .rules_zh import EMPTY_TITLE, RULES_VERSION

TITLE_LIMIT = 30
WORDING_VERSION = '1'
_VERBS = {'boss': '击败', 'rank': '升上', 'gacha': '抽', 'puzzle': '解开', 'collect': '收集', 'bet': '赌约', 'quest': '完成', 'other': '挑战'}
_LEAD = re.compile(r'^(?:好|行|那|来|诶|哎|啊|哦|嗯|就是|然后|所以|但是|而且|不是|其实|他说|她说|弹幕说|弹幕问|有人问|有人说|有弹幕问|问|对了|话说|吧|了|呢|\s|，|,)+')
_ASKING = re.compile(r'^.*?(?:有人|弹幕|观众|萌新|兄弟|朋友|这位|网友|他|她)?.{0,6}?(?:问的是|问我|问|说)\s*')


def empty_title(title: str) -> bool:
    """True when the title would fit any chapter of any stream."""
    return len(EMPTY_TITLE.sub('', title)) < 2


def _rarity(share: float) -> float:
    """How much a word tells about one part, by how much of the video uses it."""
    return .95 if share <= .08 else .8 if share <= .2 else .55 if share <= .4 else .3 if share <= .7 else .1


def clip(text: str, limit: int) -> str:
    """At most ``limit`` characters, cut at a pause when there is one."""
    text = text.strip(' ，,。.!！?？、')
    if len(text) <= limit:
        return text
    head = text[:limit]
    at = max(head.rfind(mark) for mark in (' ', '，', ',', '。', '、'))
    return head[:at] if at >= limit * .5 else head[:limit - 1] + '…'


def spoken(text: str, limit: int) -> str:
    """A caption without its filler, for quoting."""
    lead = _LEAD.match(text)
    body = text[lead.end():] if lead and len(text) - lead.end() >= 4 else text
    return clip(body, limit)


class Wording:
    """Titles and summaries for the chapters of one reading."""

    def __init__(self, reading, arcs, relations):
        self.reading = reading
        self.cues = reading.source.cues
        self.arcs = arcs
        self.events = {event.id: event for event in reading.events}
        self.named = {name for row in reading.feats for *_, name, _c in row.mentions}
        self.spread = Counter()
        self.block = 25
        for at in range(0, len(self.cues), self.block):
            self.spread.update({word for row in reading.feats[at:at + self.block] for word in row.words})
        self.repeat_of = {cue_id for rel in relations if rel.kind == 'repeats' for cue_id in rel.cue_ids}

    # ------------------------------------------------------------ facts

    def names(self, first, last) -> list[tuple[str, str, int]]:
        """(name, category, times) in the captions first..last-1, the most talked about first."""
        counts, order = Counter(), {}
        for at, row in enumerate(self.reading.feats[first:last]):
            for *_, name, category in row.mentions:
                counts[name, category] += 1
                order.setdefault((name, category), at)
        rows = sorted(counts, key=lambda key: (-counts[key], order[key]))
        return [(name, category, counts[name, category]) for name, category in rows]

    def keywords(self, first, last, size=6) -> list[str]:
        """Words this part uses and the rest of the video does not."""
        counts, seen = Counter(), Counter()
        blocks = max(1, -(-len(self.cues) // self.block))
        named = set()
        for row in self.reading.feats[first:last]:
            for word, weight in row.words.items():
                counts[word] += weight
                seen[word] += 1
            named.update(name for *_, name, _c in row.mentions)
        rows = []
        for word, weight in counts.items():
            if word not in named and (seen[word] < 2 and (common_word(word) or not known_word(word)) or not names_something(word) or re.search(r'[一二两三四五六七八九十百\d]', word)):
                continue
            rare = _rarity(self.spread[word] / blocks)
            rows.append((weight * (1 + .5 * (seen[word] - 1)) * rare, word))
        rows.sort(key=lambda row: (-row[0], row[1]))
        kept = []
        for _, word in rows:
            if not any(word in other or other in word for other in kept):
                kept.append(word)
            if len(kept) == size:
                break
        return kept

    def telling(self, first, last, size=2, avoid=()) -> list[int]:
        """The captions that say most about this part: they carry its words, are complete and quotable."""
        words = Counter()
        for row in self.reading.feats[first:last]:
            for word, weight in row.words.items():
                words[word] += weight
        rows = []
        for at in range(first, last):
            row, text = self.reading.feats[at], self.cues[at].text
            if len(text) < 6 or at in avoid:
                continue
            score = sum(min(4.0, words[word]) for word in row.words) / (3 + len(row.words))
            score *= 1.0 if 8 <= len(text) <= 26 else .75
            if row.unfinished or text.endswith(('吗', '呢', '?', '？')):
                score *= .6
            rows.append((score, -at))
        rows.sort(reverse=True)
        return sorted(-at for score, at in rows[:size] if score > 0)

    # ------------------------------------------------------------ goals

    def target(self, arc) -> str:
        """「击败潮骨公爵」: what the goal is about, in a few words."""
        verb = _VERBS.get(arc.domain, '挑战')
        if arc.domain == 'bet' or not arc.terms:
            return spoken(arc.goal, 16)
        return verb + arc.terms[0]

    def _arc_title(self, arc, steps, earlier, with_what='') -> str:
        phases = Counter(step.phase for step in steps)
        target = self.target(arc)
        quoted = arc.domain == 'bet' or not arc.terms
        fails = phases['fail']
        before = sum(step.phase == 'fail' for step in earlier)
        if phases['success']:
            lost = before + fails
            if quoted:
                return f'「{target}」做到了'
            return f'{target}成功' + (f'：此前至少失败{lost}次' if lost else '')
        if phases['abandon']:
            return f'放弃「{target}」' if quoted else f'放弃{target}'
        if fails:
            what = f'「{target}」' if quoted else target
            again = '再试' if before else '尝试'
            how = f'用{with_what}' if with_what else ''
            return f'{what}：{how}{again}' + (f'，失败{fails}次' if fails > 1 else '失败') + ('，换打法' if phases['adjust'] and not how else '')
        if phases['attempt'] or phases['retry']:
            return (f'「{target}」' if quoted else target) + ('：再次挑战' if before or phases['retry'] else '：开始尝试')
        if phases['goal'] or phases['challenge']:
            return f'定下目标：{target}'
        if phases['adjust']:
            return f'为{target}调整打法' if not quoted else f'换个办法：{target}'
        if phases['review']:
            return f'回顾{target}' if not quoted else f'回顾「{target}」'
        return ''

    # ------------------------------------------------------------ what a chapter's wording depends on

    def key(self, first, last, kind, detail) -> str:
        """Changes with everything the title and the summary of these captions read, and with nothing else.

        Not with the time: moving a chapter does not reword it. How common a word is counts in coarse steps,
        so an edit an hour away does not reword it either.
        """
        cues, feats = self.cues[first:last], self.reading.feats[first:last]
        blocks = max(1, -(-len(self.cues) // self.block))
        ids = {cue.id for cue in cues}
        words = sorted({word for row in feats for word in row.words})
        goals = [(arc.goal, arc.domain, arc.stated, arc.terms, [(step.phase, step.cue_ids) for step in arc.steps if step.cue_ids[0] in ids],
                  sum(step.phase == 'fail' and step.end_ms <= cues[0].start_ms for step in arc.steps))
                 for arc in self.arcs if any(step.cue_ids[0] in ids for step in arc.steps)]
        rounds = [(row.index, row.kind, row.result, row.first_cue, row.last_cue) for row in self.reading.rounds
                  if self.reading.position[row.first_cue] < last and self.reading.position[row.last_cue] >= first]
        events = [(event.kind, event.result, event.text, event.cue_ids) for event in self.reading.events if event.cue_ids[0] in ids]
        return key_of(WORDING_VERSION, RULES_VERSION, detail, kind, [(cue.id, cue.text) for cue in cues], [row.mentions for row in feats],
                      [_rarity(self.spread[word] / blocks) for word in words], goals, rounds, events, size=12)

    # ------------------------------------------------------------ titles

    def titles(self, first, last, kind) -> list[list]:
        """Every usable title, best first: [text, 'rule' or 'quote', caption ids it rests on]."""
        rows, seen = [], set()
        for text, cue_ids in self._candidates(first, last, kind):
            text = clip(text, TITLE_LIMIT)
            if not empty_title(text) and text not in seen:
                seen.add(text)
                rows.append([text, 'rule', list(cue_ids)])
        for text, _, cue_ids in rows[:1]:   # the same subject as an earlier chapter: say what is different this time
            rows.extend([f'{text}·{word}', 'rule', cue_ids] for word in self.keywords(first, last)
                        if word not in text and len(text) + len(word) < TITLE_LIMIT)
        telling = self.telling(first, last, 2) or [max(range(first, last), key=lambda at: len(self.cues[at].text))]
        rows.extend([f'「{spoken(self.cues[at].text, 22)}」', 'quote', [self.cues[at].id]] for at in telling)
        return rows

    def _candidates(self, first, last, kind):
        cues = self.cues
        names = self.names(first, last)
        words = self.keywords(first, last)
        inside = [event for event in self.reading.events if first <= self.reading.position[event.cue_ids[0]] < last]
        ids = {cue.id for cue in cues[first:last]}

        def where(*wanted):
            return [cues[at].id for at in range(first, last)
                    if any(word in self.reading.feats[at].words or word in cues[at].text for word in wanted)][:4]

        def top(*categories, size=2):
            return [name for name, category, _ in names if category in categories][:size]
        arcs = []
        for arc in self.arcs:
            steps = [step for step in arc.steps if step.cue_ids[0] in ids]
            if steps:
                weight = sum({'success': 4, 'abandon': 3, 'goal': 2, 'challenge': 2, 'fail': 1.5}.get(step.phase, 1) for step in steps)
                arcs.append((weight, arc, steps, [step for step in arc.steps if step.end_ms <= cues[first].start_ms]))
        arcs.sort(key=lambda row: (-row[0], row[1].id))
        tool = next((name for name, category, count in names if category in ('equipment', 'skill') and count > 1), '')
        arc_rows = [(self._arc_title(arc, steps, earlier, tool), [cue_id for step in steps for cue_id in step.cue_ids][:6])
                    for _, arc, steps, earlier in arcs]
        done = [row for row, (_, _, steps, _) in zip(arc_rows, arcs) if any(step.phase in ('success', 'abandon') for step in steps)]
        rounds = [row for row in self.reading.rounds if row.kind == 'match' and self.reading.position[row.last_cue] >= first
                  and self.reading.position[row.first_cue] < last]
        ended = [row for row in rounds if self.reading.position[row.last_cue] < last]

        # A goal reached or given up here is what people will look for, whatever else was said.
        for text, cue_ids in done:
            if text:
                yield text, cue_ids
        if kind == 'ranked' and rounds:
            yield self._rounds_title(ended or rounds, top('character', size=1)), [row.first_cue for row in rounds] + [row.last_cue for row in ended]
        if kind in ('battle', 'ranked', 'gacha', 'multi_voice', 'tutorial', 'equipment', 'dex', 'creature_intro'):
            if kind in ('battle', 'ranked', 'gacha'):
                for text, cue_ids in arc_rows:
                    if text:
                        yield text, cue_ids
        if kind == 'battle':
            boss = top('boss', size=1)
            result = next((event for event in reversed(inside) if event.kind in ('success', 'fail', 'match_end')), None)
            if boss:
                yield f'对战{boss[0]}' + ('' if not result else '：' + ('输了' if result.kind == 'fail' or result.result == 'loss' else '赢了')), where(*boss)
            fielded = top('creature', 'character', size=2)      # whose side they are on, the captions do not say
            if fielded:
                yield f'战斗：{"、".join(fielded)}上场', where(*fielded)
        elif kind == 'gacha':
            pool = top('character', 'equipment', 'creature', size=1)
            results = [event for event in inside if event.kind == 'gacha_result']
            ending = '' if not results else '：' + ('出货' if results[-1].result == 'hit' else '没出')
            pulls = next((match.group() for event in inside if event.kind in ('gacha_pull', 'gacha_result')
                          for match in [re.search(r'[一二两三四五六七八九十百\d]+抽', event.text)] if match), '')
            if pool or pulls or ending:
                yield f'{pool[0] if pool else ""}抽卡{ending or ("：" + pulls if pulls else "")}', where(*pool) or [event.cue_ids[0] for event in results][:3]
        elif kind in ('skill', 'equipment', 'creature_intro', 'character_review', 'dex'):
            yield from self._subject_titles(kind, top, words, where)
        elif kind == 'qa':
            asked = [event for event in inside if event.kind == 'question']
            gist = [spoken(_ASKING.sub('', event.text, count=1), 14) for event in asked]
            gist = [text for text in gist if len(text) >= 4]
            if gist:
                yield '观众问：' + '；'.join(gist[:2]), [event.cue_ids[0] for event in asked][:3]
            if words:
                yield '答观众：' + '、'.join(words[:3]), where(*words[:3])
        elif kind == 'waiting':
            why = next((label for label, pattern in _WAITING if any(pattern.search(self.reading.feats[at].folded) for at in range(first, last))), '等待')
            about = [word for word in words if word not in why][:2]
            yield f'{why}' + ('，聊' + '、'.join(about) if about else ''), where(*about) or [cues[first].id]
        elif kind == 'story':
            place = top('location', 'character', 'person', 'boss', size=2)
            yield (f'剧情：{"、".join(place)}' if place else '剧情：' + '、'.join(words[:3])), where(*(place or words[:3]))
        elif kind == 'tutorial':
            about = (top('skill', 'mode', 'creature', 'character', 'equipment', size=2) + words)[:2]
            yield '教学：' + '、'.join(about), where(*about)
        if kind in ('chat', 'multi_voice'):
            about = [word for word in words if word not in dict.fromkeys(name for name, category, _ in names if category == 'person')][:3]
            label = '连麦' if kind == 'multi_voice' else '闲聊'
            heard = kind == 'multi_voice' or any('chat' in row.activity for row in self.reading.feats[first:last])
            if about:               # a part with no evidence at all is not called small talk
                yield (f'{label}：' if heard else '') + '、'.join(about), where(*about)
        for text, cue_ids in arc_rows:
            if text:
                yield text, cue_ids
        about = [name for name, category, _ in names if category != 'person'][:2] or words[:2]
        if about:
            yield '、'.join(about), where(*about)

    def _subject_titles(self, kind, top, words, where):
        main = {'skill': ('character', 'creature', 'boss'), 'equipment': ('equipment', 'item'), 'creature_intro': ('creature',),
                'character_review': ('character', 'person'), 'dex': ('creature', 'item')}[kind]
        label = {'skill': '技能解析', 'equipment': '装备分析', 'creature_intro': '介绍', 'character_review': '评测', 'dex': '图鉴'}[kind]
        owner = top(*main, size=3 if kind in ('dex', 'equipment') else 1)
        if kind == 'skill':
            skills = top('skill', size=2)
            if skills:              # not whose skills they are: naming the wrong owner is worse than naming none
                yield f'{"、".join(skills)}：技能解析', where(*skills)
        if owner:
            extra = [word for word in words if word not in self.named][:1]
            yield f'{"、".join(owner)}{label}' + ('：' + extra[0] if extra and len(owner) == 1 else ''), where(*owner)
        if words:
            yield f'{label}：' + '、'.join(words[:3]), where(*words[:3])

    def _rounds_title(self, rows, hero):
        results = Counter(row.result for row in rows)
        numbers = [row.index for row in rows]
        name = f'第{numbers[0]}局' if len(numbers) == 1 else f'第{numbers[0]}–{numbers[-1]}局'
        hero = f'（{hero[0]}）' if hero else ""
        if len(rows) == 1:
            outcome = {'win': '赢', 'loss': '输'}.get(rows[0].result, '')
        else:
            outcome = ''.join(f'{results[key]}{word}' for key, word in (('win', '胜'), ('loss', '负')) if results[key])
        return name + (outcome and f'：{outcome}') + hero

    # ------------------------------------------------------------ summaries

    def summary(self, first, last, detail) -> list[Sentence]:
        """Two to four sentences: the goal, the rounds, what was talked about, and the lines that say it best."""
        ids = {cue.id: at for at, cue in enumerate(self.cues[first:last], first)}
        rows = []
        for arc in self.arcs:
            steps = [step for step in arc.steps if step.cue_ids[0] in ids]
            if not steps or len(rows) >= (3 if detail == 'coarse' else 2):
                continue
            counts = Counter(step.phase for step in steps)
            story = '、'.join(PHASES[phase] + (f'{counts[phase]}次' if counts[phase] > 1 else '')
                             for phase in dict.fromkeys(step.phase for step in steps))
            stated = f'目标「{spoken(arc.goal, 20)}」' if arc.stated else arc.goal
            rows.append(Sentence(f'{stated}：{story}。', [cue_id for step in steps for cue_id in step.cue_ids]))
        played = [row for row in self.reading.rounds if row.kind == 'match' and row.last_cue in ids and row.result]
        if played:
            parts = [f'第{row.index}局{"赢" if row.result == "win" else "输"}' for row in played]
            rows.append(Sentence('、'.join(parts) + '。', [row.last_cue for row in played]))
        names = [name for name, category, _ in self.names(first, last) if category != 'person'][:5]
        if names:
            rows.append(Sentence('谈到' + '、'.join(names) + '。', [self.cues[at].id for at in ids.values()
                                                                if any(name in names for *_, name, _c in self.reading.feats[at].mentions)][:8]))
        used = {ids[cue_id] for row in rows for cue_id in row.cue_ids if cue_id in ids}
        quotes = self.telling(first, last, 3 if detail == 'coarse' else 2, avoid=used) or self.telling(first, last, 1)
        if quotes:
            rows.append(Sentence('主要说法：' + '；'.join(f'「{spoken(self.cues[at].text, 24)}」' for at in quotes) + '。',
                                 [self.cues[at].id for at in quotes]))
        return rows


_WAITING = (('等更新', re.compile(r'更新|补丁|下完')), ('服务器维护', re.compile(r'维护|停服|开服|服务器')), ('排队', re.compile(r'排队|匹配|排不到|重新排')),
            ('加载', re.compile(r'加载|载入|读条|读盘|转圈')), ('掉线重连', re.compile(r'掉线|重连|重启|黑屏|闪退|卡(?:住|死)')), ('主播暂离', re.compile(r'厕所|倒.{0,2}水|稍等|回来')))
