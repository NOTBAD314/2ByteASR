"""Read-only shortlist and transcript planning. Apply through the normal sequence command."""
from collections import Counter
from copy import deepcopy
from dataclasses import dataclass, replace
import re

from ..media.danmaku_binding import normalized_source
from ..timeline.studio_edit_sequence import HighlightCandidate, sequence_of
from .highlight_evidence import source_project, stable_id
from .highlight_quality import SETUP, TURN


def _terms(text):
    for word in re.findall(r'[a-z0-9]+|[\u3400-\u9fff]+', text.casefold()):
        if word.isascii() or len(word) < 2:
            yield word
        else:
            yield from (word[i:i+2] for i in range(len(word)-1))


def _score(item, query):
    text = ' '.join([item.title, item.clip_reason, item.hook] +
                    [r['text'] for r in item.evidence if r['kind']=='subtitle'
                     and item.source_in_ms <= r['start_ms'] < item.source_out_ms])
    match = len(query.intersection(_terms(text)))
    if query and not match:
        return 0
    return (1 + item.score + 2*match/max(1, len(query))
            + .25*bool(SETUP.search(text)) + .25*bool(TURN.search(text)))


def shortlist(project, target_ms, theme=''):
    """Bounded search, never truncate a story or re-add an ignored candidate."""
    media = source_project(project).media
    source = normalized_source(media.path)
    options = [c for c in sequence_of(project).clip_candidates
               if c.status != 'ignored' and c.clip_range and source
               and normalized_source(c.source_path or media.path) == source
               and c.source_out_ms <= media.duration_ms]
    pool = [c for c in options if c.status == 'accepted'] or options
    query = set(_terms(theme))
    states = [(0, 0., 0, ())]
    for item in sorted(pool, key=lambda c: c.source_in_ms):
        value = _score(item, query)
        if not value:
            continue
        length = item.source_out_ms-item.source_in_ms
        extra = [(used+length, score+value, item.source_out_ms, cuts+(item,))
                 for used, score, end, cuts in states
                 if end <= item.source_in_ms and used+length <= target_ms]
        # Keep short alternatives so a late match can still enter the programme.
        best = {}
        for state in states+extra:
            key = (state[0]//250, state[2])
            if key not in best or state[1] > best[key][1]:
                best[key] = state
        ordered = sorted(best.values(), key=lambda s: -s[1])
        states = ordered[:192]+sorted(ordered[192:], key=lambda s: s[0])[:64]
    winner = max(states, key=lambda s: s[0]/max(1, target_ms) + s[1]/max(1, len(s[3]))*.35)
    if not winner[3]:
        raise ValueError('没有符合主题且能完整放入目标时长的片段')
    return deepcopy(list(winner[3]))


def text_cuts(view, selected):
    """Input is a list of source transcript row indices, never timeline offsets."""
    rows = sorted(set(selected))
    if not rows or rows[0] < 0 or rows[-1] >= len(view.cues):
        raise ValueError('请重新选择原片字幕')
    output = []
    previous = -2
    for index in rows:
        cue = view.cues[index]
        if not 0 <= cue.start_ms < cue.end_ms <= view.media.duration_ms:
            raise ValueError('字幕超出当前素材')
        if output and index == previous+1 and cue.start_ms-output[-1].source_out_ms < 2000:
            output[-1].source_out_ms = max(output[-1].source_out_ms, cue.end_ms)
        else:
            if output and cue.start_ms < output[-1].source_out_ms:
                raise ValueError('所选不同段落在时间上重叠')
            output.append(HighlightCandidate('', cue.text[:36], cue.start_ms, cue.end_ms,
                          source_path=view.media.path, source_duration_ms=view.media.duration_ms,
                          origin='manual', range_status='manual', status='accepted'))
        previous = index
    for item in output:
        item.id = stable_id(view.media.path, item.source_in_ms, item.source_out_ms)
        item.validate()
        if not item.clip_range:
            raise ValueError('选择的字幕太短')
    return output


# Only arrange already accepted cuts. No new candidates, generated speech or media writes.
ROLE_NAMES = ("前因", "目标", "尝试", "转折", "结果", "反应")
_ROLE_PATTERNS = (
    ("反应", re.compile(r"哈哈|笑死|太好了|我靠|吓死|嚇死|天啊|天哪|难以置信|難以置信|[哇啊]{2,}|\b(?:wow|haha|omg)\b", re.I)),
    ("前因", re.compile(r"因为|因為|起因|之前|由于|由於|先前|如果|只要|本來|原先|because\b", re.I)),
    ("目标", re.compile(r"目标|目標|任务|任務|为了|為了|打算|计划|計畫|我要|我们要|我們要|要先|必须|必須|\b(?:goal|need to)\b", re.I)),
    ("尝试", re.compile(r"尝试|嘗試|试着|試著|试一试|試一試|再试|再試|试试|試試|第一次|开始试|先把|\btry(?:ing)?\b", re.I)),
    ("结果", re.compile(r"终于|終於|得手|通关|通關|赢了|贏了|输了|輸了|成功|失败|失敗|做到了|完成了|拿到了|最终|最終|结束了|結束了|\b(?:won|lost|finally)\b", re.I)),
    ("转折", re.compile(r"沒想到|沒料到|意外|偏偏|發現|結果|轉折|卻|原來|竟然|不料|反倒", re.I)),
    ("转折", TURN),
    ("前因", SETUP),
)
_TOPIC_NOISE = re.compile(
    r"没有|沒有|我们|我們|你们|自己|这个|這個|那个|那個|就是|这次|這次|目标|目標|想要|哈哈+|[啊哦哇！]+|"
    r"以为|以為|结果|結果|终于|終於|原来|原來|竟然|突然|如果|因为|因為|没想到|沒想到|其实|尝试|試著|试着|"
    r"成功|失败|失敗|还是|然後|然后|太好了|起来|起來|怎么|怎麼|片段|精彩|高光|候选|候選|录播|錄播|"
    r"\b(?:i|we|you|and|when|but|then|this|that|the|it|an?|is|was|to|of|in|my|for|with|it|not|at)\b", re.I)


@dataclass(frozen=True)
class StoryBeat:
    candidate: HighlightCandidate
    event: str
    roles: tuple[str, ...]
    requires: tuple[str, ...]
    reason: str
    context: str
    pinned: bool


@dataclass(frozen=True)
class StoryPlan:
    project_id: str
    source: str
    duration: int
    beats: tuple[StoryBeat, ...]
    omitted: dict[str, str]
    problems: tuple[str, ...]

    @property
    def duration_ms(self):
        return sum(b.candidate.source_out_ms-b.candidate.source_in_ms for b in self.beats)

    def candidates(self):
        if self.problems:
            raise ValueError(self.problems[0])
        return [deepcopy(b.candidate) for b in self.beats]


def _clues(lines):
    # Retain the original lines. A category is a review hint, never a transcript edit.
    roles = []
    for line in lines:
        role = next((role for role, pattern in _ROLE_PATTERNS if pattern.search(line)), None)
        if role and role not in roles:
            roles.append(role)
    return tuple(roles)


def _topic_terms(text):
    return {t for t in _terms(_TOPIC_NOISE.sub(" ", text)) if len(t) >= 2 and not t.isdecimal()}


def _group_events(items, cues):
    """Index actual source cues once, then trace recurring subjects across adjacent cuts."""
    from ..timeline.studio_edit_sequence import TemporalIntervalIndex
    from .highlight_quality import clean
    from .highlight_semantics import contrast

    index = TemporalIntervalIndex((c.start_ms, c.end_ms, c) for c in cues)
    last_seen, last_role, groups, copies = {}, {}, {}, {}
    duplicate_of = {}
    previous = last_line = None
    for item in items:
        start, end = item.clip_range
        transcript = [cue for cue in index.query(start, end)
                      if cue.text.strip() and start <= cue.start_ms < cue.end_ms <= end]
        lines = [cue.text.strip() for cue in transcript]
        paired = None
        if (last_line is not None and transcript
                and 0 <= transcript[0].start_ms-last_line.end_ms < 2000):
            paired = contrast(last_line.text,lines[0])
        last_line = transcript[-1] if transcript else None
        roles = _clues(lines)
        if paired and not roles:
            roles = ("转折",)
        text = " ".join(lines)
        # Titles may help link two corroborated clips, never supply a spoken quote.
        tokens = _topic_terms(text)
        labels = _topic_terms(item.title) if lines else set()
        links = Counter()
        for word in tokens | labels:
            if word not in last_seen:
                continue
            event, seen_end, spoken = last_seen[word]
            if start - seen_end <= 120000 and (spoken or word in tokens):
                links[event] += 2 if spoken and word in tokens else 1
        best = max(links, key=lambda key:(links[key], groups[key][-1].candidate.source_out_ms), default=None)
        event = best if best is not None and links[best] >= 2 else None
        has_context = False
        if paired and previous is not None:
            event = previous.event
            if not previous.roles:
                previous = replace(previous, roles=("前因",),
                                   reason="对话反差的上句 · "+previous.reason)
                groups[event][-1] = previous
                last_role[event]["前因"] = previous.candidate.id
        if previous is not None:
            gap = start-previous.candidate.source_out_ms
            has_context = (item.context_in_ms is not None and
                           item.context_in_ms <= previous.candidate.source_in_ms < start)
            # A short reaction can lean on the preceding result. A title alone cannot invent a link.
            if event is None and ((has_context and roles) or
                                  (roles == ("反应",) and not tokens and
                                   {"结果","转折"}.intersection(previous.roles) and 0 <= gap <= 2500)):
                event = previous.event
        event = event or item.id
        group = groups.setdefault(event, [])
        found = last_role.setdefault(event, {})
        clause = "".join(clean(line) for line in lines)
        # Multiple windows over the same material, or the very same distinctive payoff.
        signature = (event, roles, clause)
        repeat = copies.get(("range", start, end))
        if repeat is None and len(clause) >= 7 and tokens:
            repeat = copies.get(signature)
        if repeat is not None:
            duplicate_of[item.id] = repeat
        else:
            copies[signature] = item.id
            copies[("range", start, end)] = item.id
        before = []
        if roles:
            # Do not infer a result or goal from a later subtitle.
            for role in ROLE_NAMES[:min(ROLE_NAMES.index(r) for r in roles)]:
                if role in found and found[role] not in before:
                    before.append(found[role])
        if (has_context and previous.event == event and previous.candidate.id not in before
                and not previous.roles and not repeat):
            before.append(previous.candidate.id)
        if lines:
            quote = next((line for line in lines if _clues([line])),lines[0])
            reason = ("、".join(roles) if roles else "原片对白，作用待核") + " · 「" + quote[:72] + "」"
            if paired:
                reason += " · "+paired.reason
        else:
            reason = "本人已选，片内无可核对字幕，内容待核"
        beat = StoryBeat(item, event, roles, tuple(before), reason, "", False)
        group.append(beat)
        for role in roles:
            if not repeat:
                found[role] = item.id
        for word in tokens | labels:
            last_seen[word] = event, end, word in tokens
        previous = beat
    return groups, duplicate_of


def _duration(beat):
    return beat.candidate.source_out_ms-beat.candidate.source_in_ms


def _budget(groups, limit):
    """Choose whole events, retaining every protected group even if the budget is impossible."""
    protected = set()
    options = []
    for event, members in groups.items():
        if any(b.pinned for b in members):
            protected.add(event)
            limit -= sum(map(_duration, members))
        elif members:
            covered = {role for b in members for role in b.roles}
            complete = int(bool(covered & {"前因", "目标"}) and bool(covered & {"结果", "反应"}))
            options.append((event, sum(map(_duration, members)), complete, len(covered),
                            max(b.candidate.score for b in members)))
    # Bounded duration search like shortlist(). Evidence coverage precedes score.
    states = [(0, 0, 0, 0., ())]
    for event, span, complete, roles, score in options:
        added = [(ms+span, done+complete, clues+roles, value+score, chosen+(event,))
                 for ms, done, clues, value, chosen in states if ms+span <= limit]
        best = {}
        for row in states+added:
            ms = row[0]
            if ms not in best or row[1:4] > best[ms][1:4]:
                best[ms] = row
        states = sorted(best.values(), key=lambda row: (row[1:4],row[0]), reverse=True)[:256]
    return protected.union(states[0][-1])


def arrange(project, *, mode="bin", target_ms=None, pins=(), excluded=(), order=None, restored=(), suggestions=()):
    """Arrange the accepted bin without mutating its candidates or the current sequence."""
    from .highlight_evidence import clock

    if mode not in {"bin", "time", "event", "target"}:
        raise ValueError("未知的故事线排列方式")
    if mode == "target" and (type(target_ms) is not int or target_ms <= 0):
        raise ValueError("请设置正数目标时长")
    view = source_project(project)
    path = normalized_source(view.media.path)
    from .highlight_drafts import selected as selected_rows, group_traced
    rows, parents = selected_rows(project,suggestions,view=view)
    chosen = deepcopy(rows)
    if not chosen:
        raise ValueError("先把想保留的片段加入待生成清单")
    by_id = {c.id:c for c in chosen}
    if not path or any(normalized_source(c.source_path or view.media.path) != path for c in chosen):
        raise ValueError("清单里有其他录播，请先核对来源")
    if any(not c.clip_range or c.source_out_ms > view.media.duration_ms for c in chosen):
        raise ValueError("有片段未确认起止或超出素材，请先调整")
    keys = list(by_id) if order is None else list(order)
    pins, excluded, restored = set(pins), set(excluded), set(restored)
    pins.update(c.id for c in chosen if c.origin == "manual" or c.user_adjusted or c.user_confirmed)
    if (not all(by_id) or len(by_id) != len(chosen) or Counter(keys) != Counter(by_id.keys())
            or not (pins | excluded | restored).issubset(by_id)):
        raise ValueError("清单已变化，请重新打开")
    if excluded & pins:
        raise ValueError("已钉选或人工确认的片段不能自动去掉")
    ordered = sorted(chosen, key=lambda c: c.clip_range)
    traced, groups, repeats = group_traced(ordered, parents)
    other = [c for c in ordered if c.id not in traced]
    if other:
        legacy, copies = _group_events(other, view.cues)
        groups.update(legacy)
        repeats.update(copies)
        groups = dict(sorted(groups.items(),key=lambda item:item[1][0].candidate.source_in_ms))
    omit = {k:"手动移出本次片单" for k in excluded}
    families = {}
    for key, first in repeats.items():
        families.setdefault(first,[first]).append(key)
    aliases = {}
    for family in families.values():
        available = [k for k in family if k not in excluded]
        if not available:
            continue
        keep = next((k for k in available if k in pins), available[0])
        for key in available:
            if key == keep or key in pins or key in restored:
                continue
            aliases[key] = keep
            omit[key] = f"重复片段，已保留「{by_id[keep].title}」"
    role_lookup = {b.candidate.id:b.roles for members in groups.values() for b in members}
    active = {}
    for event, members in groups.items():
        active[event] = []
        for beat in members:
            key = beat.candidate.id
            if key in omit:
                continue
            refs = tuple(dict.fromkeys(aliases.get(k,k) for k in beat.requires if aliases.get(k,k) != key))
            if refs:
                details = []
                for k in refs:
                    item = by_id[k]
                    roles = role_lookup[k] or ("选中上下文，作用待核",)
                    details.append(f"{'、'.join(roles)} {clock(item.source_in_ms)}「{item.title[:24]}」")
                context = "前文交代" + "、".join(details)
            elif "前因" in beat.roles and {"转折","结果","反应"}.intersection(beat.roles):
                context = "本段已包含前因和后续"
            elif {"转折","结果","反应"}.intersection(beat.roles):
                context = "未找到可核对的前文，建议检查铺垫"
            else:
                context = "本段交代事件起点" if beat.roles else "未推断前后关系，请看原片"
            active[event].append(replace(beat, pinned=key in pins, requires=refs, context=context))
    if mode == "target":
        selected = _budget(active, target_ms)
        for event, members in active.items():
            if event not in selected:
                omit.update({b.candidate.id:"目标时长内放不下完整事件" for b in members})
    selected = {b.candidate.id:b for members in active.values() for b in members if b.candidate.id not in omit}
    ranks = {c.id:n for n,c in enumerate(ordered)} if mode == "time" else {
        k:n for n,k in enumerate(selected)}
    # Anchors partition the authored order. A sort cannot cross or silently drop them.
    result, between = [], []
    def flush():
        if mode != "bin":
            between.sort(key=lambda b:ranks[b.candidate.id])
        result.extend(between)
        between.clear()

    for key in keys:
        if key not in selected:
            continue
        beat = selected[key]
        if beat.pinned:
            flush()
            result.append(beat)
        else:
            between.append(beat)
    flush()
    problems = []
    if not result:
        problems.append("没有可用的完整事件，请增加时长或恢复片段")
    seen = set()
    for index, beat in enumerate(result, 1):
        missing = [ref for ref in beat.requires if ref not in seen]
        if missing:
            problems.append(f"第 {index} 段需要先交代「{by_id[missing[0]].title[:24]}」，请检查顺序、钉选或移出项")
        seen.add(beat.candidate.id)
    if mode=="target" and sum(map(_duration,result)) > target_ms:
        problems.append("钉选及关联事件已超过目标，请延长时长")
    return StoryPlan(project.project_id, path, view.media.duration_ms, tuple(result), omit, tuple(problems))

def timeline_chapters(project):
    """Read the live V1 clock, including cuts, split descendants and authored speed."""
    from ..timeline.studio_edit_sequence import timeline_duration_ms
    from .chapter_plan_ai import renumber

    seq = sequence_of(project)
    view = source_project(project)
    source = normalized_source(view.media.path)
    selected = sorted((c for c in seq.clip_candidates if c.status=="accepted" and c.clip_range
                       and normalized_source(c.source_path or view.media.path)==source), key=lambda c:c.clip_range)
    if not seq.segments or seq.is_identity():
        raise ValueError("请先从清单采用故事线，或在成片设置里打开独立分章稿")
    from .highlight_links import context_clip, event_trace, file_identity
    # An explicit auto-plan commit need not mutate the bin. Attribute only
    # source intervals actually present in the edit, never a suggested range
    # from another recording or a stale file. Legacy bin matching is unchanged.
    stamped = file_identity(view.media.path)
    spans = {(s.source_in_ms,s.source_out_ms) for s in seq.segments}
    traced = {}
    for c in seq.clip_candidates:
        trace = event_trace(c)
        if (not trace or c.status=="ignored" or normalized_source(c.source_path)!=source
                or trace.get("stamp")!=stamped or c.source_duration_ms!=view.media.duration_ms):
            continue
        item = c
        if c.status!="accepted" and c.clip_range not in spans:
            # The preview can move a boundary through measured silence. A
            # unique, bounded match still has to cover all required evidence.
            lo,hi = c.clip_range
            options = [(a,b) for a,b in spans if 0<=lo-a<=750 and 0<=b-hi<=750]
            if len(options)!=1 or trace.get("prior_ref"):
                continue
            item = replace(c,source_in_ms=options[0][0],source_out_ms=options[0][1])
        extra = context_clip(item)
        event = extra.id if extra else item.id
        if extra:
            traced[extra.id] = StoryBeat(extra,event,("前因",),(),"","",False)
        traced[item.id] = StoryBeat(item,event,(),(),"","",False)
    legacy = [c for c in selected if not event_trace(c)]
    if not legacy and not traced:
        raise ValueError("请先从清单采用故事线，或在成片设置里打开独立分章稿")
    events, _ = _group_events(legacy,view.cues)
    beats = [*traced.values(), *(beat for group in events.values() for beat in group)]
    rows = []
    previous = None
    for s in seq.segments:
        matches = [b for b in beats if b.candidate.source_in_ms<=s.source_in_ms
                   and b.candidate.source_out_ms>=s.source_out_ms]
        exact = [b for b in matches if b.candidate.clip_range==(s.source_in_ms,s.source_out_ms)]
        if normalized_source(s.source_path or seq.source_path)!=source or len(exact or matches)!=1:
            raise ValueError("有片段无法唯一对应到清单，请改用主轨切点或手动分章")
        beat = (exact or matches)[0]
        if beat.event!=previous:
            if rows:
                rows[-1]["end_ms"] = s.timeline_in_ms
            rows.append(dict(id=f"story-{s.id}",start_ms=s.timeline_in_ms if rows else 0,
                             end_ms=s.timeline_out_ms,title=beat.candidate.title[:40]))
            previous = beat.event
    rows[-1]["end_ms"] = timeline_duration_ms(project)
    return renumber(rows)


def fingerprint(project):
    from .highlight_links import file_identity
    view = source_project(project)
    return (id(project), view.media.path, view.media.duration_ms, file_identity(view.media.path),
            tuple((r.id, r.text, r.start_ms, r.end_ms, r.speaker_id) for r in view.cues),
            tuple(repr(c) for c in sequence_of(project).clip_candidates),
            tuple((s.id, s.source_path, s.source_in_ms, s.source_out_ms, s.timeline_in_ms, s.timeline_out_ms)
                  for s in sequence_of(project).segments), sequence_of(project).video_track_locked)


def open_planner(page, *, story=False):
    from PySide6.QtWidgets import (QAbstractItemView, QDialog, QLabel, QLineEdit, QListWidget,
                                   QPushButton, QSpinBox, QTabWidget, QVBoxLayout, QWidget)
    from ..design.studio_theme import apply_secondary_surface_theme
    from .highlight_workflow import open_source_preview
    from .highlight_evidence import clock
    project = page.project
    if project is None:
        return
    state = fingerprint(project)
    view = source_project(project)
    dialog = QDialog(page)
    from PySide6.QtCore import Qt
    dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    dialog.setWindowTitle('按主题或字幕组片')
    apply_secondary_surface_theme(dialog)
    outer = QVBoxLayout(dialog)
    tabs = QTabWidget()
    outer.addWidget(tabs)
    legacy = QWidget()
    tabs.addTab(legacy, '主题与字幕')
    layout = QVBoxLayout(legacy)
    theme = QLineEdit()
    theme.setPlaceholderText('主题词（留空按完整度和评分）')
    target = QSpinBox()
    target.setRange(1, 86400)
    target.setValue(60)
    target.setSuffix(' 秒以内')
    auto = QPushButton('从清单组片（清单为空时使用未忽略的建议）')
    transcript = QListWidget()
    transcript.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
    def fill_transcript():
        transcript.addItems([f'{clock(c.start_ms)}  {c.text}' for c in view.cues])

    if not story:
        fill_transcript()
    manual = QPushButton('按选中的字幕连剪（Ctrl 或 Shift 多选）')
    results = QListWidget()
    note = QLabel('预览后再生成，Ctrl+Z 整批撤销')
    preview = QPushButton('预览所选原片段')
    apply = QPushButton('生成以上片段')
    for widget in (theme, target, auto, transcript, manual, results, note, preview, apply):
        layout.addWidget(widget)
    plan = []

    def clear():
        plan.clear()
        results.clear()
        apply.setEnabled(False)
        preview.setEnabled(False)

    def run(action):
        if page.project is not project or fingerprint(project) != state:
            clear()
            note.setText('素材、字幕或清单已变化，请重新打开')
            return
        try:
            action()
        except ValueError as error:
            note.setText(str(error))

    def show(items):
        plan.extend(items)
        results.addItems([f'{clock(c.source_in_ms)} – {clock(c.source_out_ms)}  {c.title}' for c in plan])
        results.setCurrentRow(0)
        duration = sum(c.source_out_ms-c.source_in_ms for c in plan)
        note.setText(f'{len(plan)} 段，共 {duration/1000:.2f} 秒 · Ctrl+Z 整批撤销')
        apply.setEnabled(True)
        preview.setEnabled(True)

    def generate():
        if page._apply_highlight_plan(plan):
            dialog.accept()

    clear()
    theme.textChanged.connect(clear)
    target.valueChanged.connect(clear)
    transcript.itemSelectionChanged.connect(clear)
    auto.clicked.connect(lambda: (clear(), run(lambda: show(shortlist(project, target.value()*1000, theme.text())))))
    manual.clicked.connect(lambda: (clear(), run(lambda: show(text_cuts(view, [i.row() for i in transcript.selectedIndexes()])))))
    def audition():
        if results.currentRow() < 0:
            return
        item = plan[results.currentRow()]
        page.video.set_paused(True)
        page._sync_play_button(True)
        page._highlight_preview = None
        open_source_preview(page, item, *item.clip_range, play=True, temporary=True)

    preview.clicked.connect(lambda: run(audition))
    apply.clicked.connect(lambda: run(generate))
    story_tab = QWidget()
    story_layout = QVBoxLayout(story_tab)
    story_layout.setContentsMargins(0,0,0,0)
    tabs.addTab(story_tab, '精华故事线')

    def switch_tab(index):
        if index == 1 and not hasattr(dialog, 'story_editor'):
            from .highlight_story_editor import StoryEditor
            dialog.story_editor = StoryEditor(dialog, page, state)
            story_layout.addWidget(dialog.story_editor)
        elif index == 0 and not transcript.count():
            fill_transcript()

    tabs.currentChanged.connect(switch_tab)
    if story:
        tabs.setCurrentWidget(story_tab)
    dialog.resize(680 if story else 560, 720 if story else 680)
    dialog.show()
    return dialog
