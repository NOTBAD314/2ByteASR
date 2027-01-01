"""兔白处理: fix the completion page's open items without opening Studio.

2026-11-17 (user): 「让AI遇到这些问题后也能自主分析并修复……能在识别结束页
解决就别在工作台解决」. 2026-11-21 the user chose design 乙1 (a bunny bubble in
the result card). Decisions: D1 a button, counts and an estimate first; D2
changes are written directly, each can be undone and the whole run restored;
D3 heard-again speech uses another ready model, local first.

The program routes each kind of item to one known fix; the text AI only judges
inside a kind (which reading, is it speech, where to cut). Everything happens
on a detached copy of the saved project. Nothing is written until the run ends
uncancelled; the original file is copied byte for byte first, so 「还原到兔白
处理前」 gives back exactly the file that was there.

No Qt widgets here: the completion page runs :func:`run_repair` on a worker
thread and calls :func:`commit_repair` on the GUI thread.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import re
import shutil
import tempfile
import time
import unicodedata
import uuid
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

RECORD_KEY = 'completion_ai_repair'
DECISION_SOURCE = 'completion_ai_repair'

# (label, how it is fixed, icon, unit). Plain words, as on the draft cards.
CATEGORIES = {
    'stage': ('AI 校对没跑完', '只重跑没完成的批次，思考调高一级', 'fa5s.puzzle-piece', '段'),
    'speech': ('疑似有人说话但没有字幕', '换另一个模型再听一次，AI 判断是不是台词', 'fa5s.microphone', '处'),
    'boundary': ('句子开头或结尾可能没切准', '只让 AI 重挑这几条的断点，不改字', 'fa5s.cut', '条'),
    'short': ('字幕显示时间太短', '先用空档延长，不够就向旁边借一点或合成一行，不用 AI', 'fa5s.stopwatch', '条'),
    'fast': ('字幕太快，来不及读', '先用空档延长，不够就向旁边借一点或合成一行，不用 AI', 'fa5s.tachometer-alt', '条'),
    'text': ('几个模型听到的不一样', '再听一次，和几个模型的文字、词库一起对照', 'fa5s.balance-scale', '条'),
    'rejected': ('保护规则拒绝的 AI 建议', '再听一次，有第二个来源支持才改', 'fa5s.shield-alt', '处'),
    'speaker': ('说话人需要确认', 'AI 不猜是谁说的，留给你', 'fa5s.user-tag', '项'),
    'other': ('其他要你看一眼的', '兔白不会改这些，留给你', 'fa5s.eye', '项'),
}
STAGE_LABELS = {'grouping': 'AI 断句没跑完', 'translation': '翻译没跑完'}
ORDER = ('stage', 'speech', 'boundary', 'short', 'fast', 'text', 'rejected', 'speaker', 'other')
# The words first, then the time on screen: a line made of two captions can no longer be compared
# with what the models heard in each of them.
RUN_ORDER = ('stage', 'speech', 'boundary', 'text', 'rejected', 'short', 'fast', 'speaker', 'other')
MANUAL = frozenset({'speaker', 'other'})
LOCAL = frozenset({'short', 'fast'})
# Per-kind limits for one run; over the limit the first N are done and named.
# 2026-12-24: high enough for a film of two hours; a run says what it left out.
LIMITS = dict(stage=40, speech=160, boundary=160, text=300, rejected=200)
# 2026-12-24: what 兔白 already tried and could not settle (studio_state). It is counted as the
# user's from then on, until the models change or the caption does.
SEEN_KEY = 'completion_ai_repair_seen'
# 2026-11-22: rejected AI suggestions 兔白 has looked at again (studio_state).
REJECTED_KEY = 'completion_ai_repair_rejected'
# What the user locked, confirmed or wrote stays as it is, as the rest of the program treats it.
KEPT = '你锁住、确认过或自己写的，兔白不动'
# A rejection that left nothing to apply (the AI quoted text that is not there,
# or its edit changed nothing) is not offered again.
REJECTED_SKIP = frozenset({'invalid_or_no_effect', 'source_quote_not_found'})
REJECTED_REASONS = {
    'local_difference_without_two_sources': '只有一个来源支持这个改法',
    'length_change_without_support': '字数改变却没有其他来源支持',
    'ambiguous_single_character': '只改一个字，容易改错',
    'whole_sentence_safety': '改动的字太多',
    'phonetic_distance': '读音差太远',
    'protected_pronoun_or_colloquial_deletion': '删掉了口语或人称',
}
SPEECH_AUDIO_LIMIT = 900.0
CATEGORY_OF = {
    '边界待看': 'boundary', '断句约束待复核': 'boundary', '断句待复核': 'boundary', '断句索引待复核': 'boundary',
    '重叠来源断句待审': 'boundary', '超长字幕待重新断句': 'boundary', 'MAI 长句待确认': 'boundary',
    '显示过短': 'short', '阅读较快': 'fast',
    '多模型争议': 'text', '多模型文本冲突': 'text', '术语候选': 'text', '术语候选待确认': 'text',
    'ASR分歧': 'text', '新增疑似词待确认': 'text', 'FireRed 补字待试听': 'text', '识别占位待核对': 'text',
    '说话人需要确认': 'speaker',
}
TEXT_BATCH = 20
SPEECH_BATCH = 20
GAP_MS = 40          # kept between captions when a time is extended
BORROW_MS = 250      # most a neighbour gives up; more would show it away from its own words
JOIN_GAP_MS = 500    # two captions further apart are not one line
SPEECH_PAD_MS = 200
# The name a listening model has among the recognition evidence.
HEARD_LABEL = {'local': 'Qwen', 'api': 'Qwen', 'firered_llm': 'FireRedASR2-LLM', 'whisper_turbo': 'Whisper',
               'sensevoice': 'SenseVoice', 'funasr_nano': 'FunASR Nano'}
# A heard-again stretch with only these is a recognizer's habit, not speech.
HALLUCINATIONS = ('谢谢观看', '谢谢大家', '感谢观看', '字幕由', '请不吝点赞', '点赞订阅', '订阅', '转发', '打赏',
                  '明镜与点点', 'thank you for watching', 'subscribe')
# What Whisper answers to noise in a film that is not in English.
PHANTOM_ENGLISH = {'you', 'thankyou', 'thankyouverymuch', 'thanks', 'thanksforwatching', 'bye', 'byebye'}


class RepairCancelled(Exception):
    """The run was cancelled; nothing is written."""


@dataclass
class Category:
    key: str
    rows: list = field(default_factory=list)       # review rows, stage units or speech ranges
    blocked: str = ''                               # why this kind cannot run now
    requests: int = 0                               # estimated text AI requests
    audio_seconds: float = 0.0
    backend: str = ''
    capped: int = 0                                 # rows left out by the limit
    seen: int = 0                                   # already tried; the user's now

    @property
    def label(self):
        if self.key == 'stage':
            kinds = {row.get('stage') for row in self.rows}
            if kinds and 'polish' not in kinds:
                return STAGE_LABELS.get(next(iter(kinds))) if len(kinds) == 1 else '断句和翻译没跑完'
        return CATEGORIES[self.key][0]

    @property
    def method(self): return CATEGORIES[self.key][1]

    @property
    def icon(self): return CATEGORIES[self.key][2]

    @property
    def unit(self): return CATEGORIES[self.key][3]

    @property
    def count(self): return len(self.rows)

    @property
    def automatic(self): return bool(self.rows) and self.key not in MANUAL and not self.blocked


@dataclass
class Estimate:
    requests: int = 0
    audio_seconds: float = 0.0
    cost_low: float | None = None
    cost_high: float | None = None
    currency: str = 'USD'
    minutes: tuple[int, int] = (1, 2)
    priced: bool = True
    cloud: bool = False                             # sound goes to a paid recognizer, by the second

    def cost_text(self):
        if self.requests == 0 and not self.audio_seconds:
            return '不花钱'
        if self.requests == 0 and not self.priced:
            return '云端重听的音频按服务商计费'
        if self.requests == 0:
            return '本机重听，不花钱'
        if self.cloud:
            return '文字 AI 的花费，再加云端重听的音频，都按服务商计费'
        if self.cost_high is None or not self.priced:
            return '没有这个模型的价目，花多少以服务商账单为准'
        symbol = '$' if self.currency == 'USD' else '¥'
        if self.cost_high < 0.01:
            return f'大概不到 {symbol}0.01'
        return f'大概 {symbol}{self.cost_low:.2f}–{self.cost_high:.2f}'

    @property
    def small(self):
        """Known, and a few cents at most: the button on the page may start right away."""
        limit = .05 if self.currency == 'USD' else .35
        return not self.cloud and (self.priced or not self.requests and not self.audio_seconds) and (
            self.requests == 0 or self.cost_high is not None and self.cost_high <= limit)

    def time_text(self):
        low, high = self.minutes
        return '不到一分钟' if high <= 1 else f'{low}–{high} 分钟'


@dataclass
class RepairPlan:
    categories: list[Category]
    report: dict
    project_path: str
    settings: dict
    file_identity: dict
    record: dict | None = None       # her last run on this film, still in the file

    def category(self, key):
        return next((item for item in self.categories if item.key == key), None)

    @property
    def fixable(self):
        return sum(item.count for item in self.categories if item.automatic)

    @property
    def manual(self):
        return sum(item.count for item in self.categories if not item.automatic) + self.seen

    @property
    def seen(self):
        return sum(item.seen for item in self.categories)

    def estimate(self, selected=None):
        chosen = [item for item in self.categories if item.automatic
                  and (selected is None or item.key in selected)]
        return estimate_cost(chosen, self.settings)


@dataclass
class Change:
    change_id: str
    category: str
    before: list            # cue dicts replaced (empty for an inserted caption)
    after: list             # cue dicts written (empty for a removed caption)
    at_ms: int
    note: str = ''
    meta: dict = field(default_factory=dict)   # metadata the change touched, for undo
    undone: bool = False

    def describe(self):
        old = ' / '.join(row['text'] for row in self.before)
        new = ' / '.join(row['text'] for row in self.after)
        return old, new


@dataclass
class CategoryResult:
    key: str
    total: int = 0
    fixed: int = 0
    left: int = 0
    reasons: list = field(default_factory=list)   # [(count, reason)]
    changes: list = field(default_factory=list)
    status: str = 'pending'                        # pending running done partial skipped failed
    error: str = ''

    def leave(self, count, reason):
        if count <= 0:
            return
        self.left += count
        for index, (existing, text) in enumerate(self.reasons):
            if text == reason:
                self.reasons[index] = (existing + count, text)
                return
        self.reasons.append((count, reason))


@dataclass
class RepairResult:
    project: Any
    categories: dict
    resolved_issue_ids: set = field(default_factory=set)
    requests: int = 0
    started_at: str = ''
    elapsed: float = 0.0
    models: dict = field(default_factory=dict)
    seen: dict = field(default_factory=dict)       # key -> the state it was tried in

    @property
    def fixed(self):
        return sum(item.fixed for item in self.categories.values())

    @property
    def left(self):
        return sum(item.left for item in self.categories.values())

    @property
    def changes(self):
        return [change for item in self.categories.values() for change in item.changes]


# ---------------------------------------------------------------- planning

def file_identity(path):
    data = Path(path).read_bytes()
    return dict(size=len(data), sha256=hashlib.sha256(data).hexdigest())


def _settings():
    from ..storage.settings import load_runtime_settings
    loaded = load_runtime_settings()
    return loaded[0] if isinstance(loaded, tuple) else loaded


def text_ai_ready(settings, stage='polish'):
    try:
        from ..providers.llm_config import text_ai_key_missing
        return not text_ai_key_missing(settings, stage)
    except Exception:  # noqa: BLE001 - unknown is treated as not ready
        return False


def speech_backends(settings):
    """[(backend for transcribe_qwen_reference, plain name)]: the ready models other than the
    primary one, local first (D3).

    One that has not heard this film yet comes first: a third opinion settles
    more than the second one repeated (2026-12-24)."""
    models = dict((settings or {}).get('models') or {})
    primary = str(models.get('primary_asr_backend') or '')
    review = str(models.get('qwen_asr_backend') or 'off')
    names = dict(local='本机 Qwen3-ASR', api='云端 Qwen3-ASR', firered_llm='本机 FireRedASR2-LLM',
                 whisper_turbo='本机 Whisper', sensevoice='本机 SenseVoice', funasr_nano='本机 Fun-ASR-Nano')
    ready = {review} & {'firered_llm', 'whisper_turbo', 'sensevoice', 'funasr_nano'}
    try:
        from ..recognition.asr import (resolve_funasr_local_source, resolve_qwen_asr_local_source,
                                       resolve_whisper_local_source)
        from ..system.runtime_registry import resolve_runtime_python
        if resolve_runtime_python('main', register=False):
            ready |= {key for key, found in (('local', resolve_qwen_asr_local_source()),
                                             ('funasr_nano', resolve_funasr_local_source('funasr_nano')),
                                             ('sensevoice', resolve_funasr_local_source('sensevoice')),
                                             ('whisper_turbo', resolve_whisper_local_source())) if found}
    except Exception:  # noqa: BLE001 - not installed or not importable
        pass
    ready.discard('local' if primary == 'qwen_local' else primary)
    order = ('local', 'funasr_nano', 'firered_llm', 'sensevoice', 'whisper_turbo')
    found = [(key, names[key]) for key in sorted(ready, key=lambda key: (key == review, order.index(key)))]
    if not found and review == 'api' and primary != 'api':
        found = [('api', names['api'])]
    return found


def speech_backend(settings):
    """The first of them, or ('', why not)."""
    return next(iter(speech_backends(settings)),
                ('', '没有和主力转写不同、已经就绪的识别模型（可在模型工坊装一个本机 Qwen3-ASR）'))


def engine_of(settings):
    """Which models a run would use; what they could not settle is worth another try with others."""
    try:
        from ..providers.llm_config import endpoint_from_settings
        model = str(endpoint_from_settings(settings, 'polish').get('model') or '')
    except Exception:  # noqa: BLE001 - only a label
        model = ''
    return f'{model}|{speech_backend(settings)[0]}'


def _seen_key(kind, row):
    """(what was tried, the state it was in) of one open item."""
    if kind == 'speech':
        return 'gap:{}:{}:{}'.format(*_gap_key(row)[1:]), 'open'
    if kind == 'rejected':
        return 'edit:' + str(row['key']), str(row.get('text') or '')
    return 'issue:' + str(row.get('issue_id')), str(row.get('input_version') or '')


def _open_speech_rows(project, rows):
    from ..recognition.speech_coverage import subtract
    from ..recognition.speech_recovery_project import captioned_text_loss, overlapping_cues
    from ..timeline.studio_edit_sequence import projected_cues
    visible = projected_cues(project) if rows else []
    for row in rows:
        low, high = row['timeline_start_ms'], row['timeline_end_ms']
        overlaps = overlapping_cues(visible, low, high)
        context_start = row.get('context_start_ms', low)
        context_end = row.get('context_end_ms', high)
        if row.get('reason') == 'downstream_text_loss':
            context = overlaps if (low, high) == (context_start, context_end) else overlapping_cues(
                visible, context_start, context_end)
            if captioned_text_loss(row, context, context_start, context_end):
                continue
        occupied = [(cue.start_ms, cue.end_ms) for cue in overlaps]
        for start, end in subtract([(low, high)], occupied, minimum=300):
            yield dict(row, timeline_start_ms=int(start), timeline_end_ms=int(end),
                       context_start_ms=context_start, context_end_ms=context_end)


def _unit_requests(unit):
    """Text AI requests one unfinished unit takes; a whole range is asked 20 captions at a time."""
    if unit.get('status') == 'proposals_pending':
        return 0
    return 1 if unit.get('stage') == 'polish' else max(1, math.ceil(len(unit.get('cue_ids') or ()) / 20))


def plan_repair(project, report, project_path, *, settings=None):
    """What 兔白 can fix in the saved project, by kind, with an estimate."""
    from ..recognition.current_review import current_review
    from ..recognition.processing_recovery import TERMINAL, failure_summary, input_matches
    from ..recognition.speech_recovery_project import project_ranges
    settings = settings if settings is not None else _settings()
    report = report or {}
    groups = {key: Category(key) for key in ORDER}
    units = failure_summary(project, report)['units']
    for unit in units:
        if unit.get('status') == 'proposals_pending' and unit.get('input') and input_matches(project, unit['input']):
            groups['stage'].rows.append(unit)
        elif unit.get('status') not in TERMINAL and unit.get('retryable'):
            groups['stage'].rows.append(unit)
    current = current_review(project, report)
    for row in current.get('items') or ():
        groups[CATEGORY_OF.get(str(row.get('category') or ''), 'other')].rows.append(row)
    seen = set()
    for row in _open_speech_rows(project, project_ranges(project)):
        key = row['id'], row['timeline_start_ms'], row['timeline_end_ms']
        if key not in seen:
            seen.add(key)
            groups['speech'].rows.append(row)
    polish_ready = text_ai_ready(settings, 'polish')
    group_ready = text_ai_ready(settings, 'group')
    no_key = '还没设置文字 AI 的密钥（AI 模型与密钥）'
    stage = groups['stage']
    groups['rejected'].rows.extend(rejected_rows(project, report))
    tried = (project.studio_state or {}).get(SEEN_KEY) or {}
    if isinstance(tried, dict) and tried.get('items') and tried.get('engine') == engine_of(settings):
        for key in ('speech', 'boundary', 'short', 'fast', 'text', 'rejected'):
            rows = groups[key].rows
            groups[key].rows = [row for row in rows if tried['items'].get(_seen_key(key, row)[0]) != _seen_key(key, row)[1]]
            groups[key].seen = len(rows) - len(groups[key].rows)
    kept, untimed = _kept(project), _kept(project, text=False)
    for key in ('boundary', 'short', 'fast', 'text', 'rejected'):
        yours, rows = untimed if key in LOCAL else kept, groups[key].rows
        groups[key].rows = [row for row in rows if not yours.issuperset(
            map(str, row.get('cue_ids') or [row.get('cue_id')]))]
        groups[key].seen += len(rows) - len(groups[key].rows)
    cuts = [unit for unit in stage.rows if unit.get('stage') != 'translation' and unit.get('cue_ids')
            and kept.issuperset(map(str, unit['cue_ids']))]
    stage.rows, stage.seen = [unit for unit in stage.rows if unit not in cuts], len(cuts)
    if stage.rows:
        calls = sum(1 for unit in stage.rows if unit.get('status') != 'proposals_pending')
        needs = {unit.get('stage') for unit in stage.rows if unit.get('status') != 'proposals_pending'}
        if calls and not (polish_ready if 'grouping' not in needs else polish_ready and group_ready):
            stage.blocked = no_key
        stage.requests = sum(_unit_requests(unit) for unit in stage.rows[:LIMITS['stage']])
    backend, name = speech_backend(settings) if any(groups[k].rows for k in ('speech', 'text', 'rejected')) else ('', '')
    spoken = {str(cue.id): (cue.end_ms - cue.start_ms + 2 * SPEECH_PAD_MS) / 1000 for cue in project.cues}
    from .completion_ai_listen import CLOUD_GAP
    between = CLOUD_GAP if backend == 'api' else 0.      # billed too
    speech = groups['speech']
    if speech.rows:
        speech.backend = name
        if not backend:
            speech.blocked = name
        rows = speech.rows[:LIMITS['speech']]
        speech.audio_seconds = min(SPEECH_AUDIO_LIMIT, sum(
            (r['timeline_end_ms'] - r['timeline_start_ms'] + 2 * SPEECH_PAD_MS) / 1000 + between for r in rows))
        speech.requests = math.ceil(len(rows) / SPEECH_BATCH) if polish_ready else 0
        speech.capped = len(speech.rows) - len(rows)
    boundary = groups['boundary']
    if boundary.rows:
        if not group_ready:
            boundary.blocked = no_key
        boundary.requests = math.ceil(min(len(boundary.rows), LIMITS['boundary']) * 3 / 40)
    text = groups['text']
    if text.rows:
        if not polish_ready:
            text.blocked = no_key
        asked = {str(key) for row in text.rows[:LIMITS['text']] for key in row.get('cue_ids') or ()}
        text.requests = math.ceil(max(1, len(asked)) / TEXT_BATCH)
    rejected = groups['rejected']
    if rejected.rows:
        if not polish_ready:
            rejected.blocked = no_key
        rejected.requests = math.ceil(min(len(rejected.rows), LIMITS['rejected']) / TEXT_BATCH)
    room = max(0., SPEECH_AUDIO_LIMIT - speech.audio_seconds)
    for item in (text, rejected) if backend else ():      # these captions are heard once more too
        ids = {str(key) for row in item.rows[:LIMITS[item.key]] for key in row.get('cue_ids') or [row.get('cue_id')]}
        item.backend, item.audio_seconds = name, min(room, sum(spoken[key] + between for key in ids if key in spoken))
        room -= item.audio_seconds
    for key in ('stage', 'boundary', 'text', 'rejected'):
        groups[key].capped = max(groups[key].capped, len(groups[key].rows) - LIMITS[key])
    categories = [groups[key] for key in ORDER if groups[key].rows or groups[key].seen]
    return RepairPlan(categories, report, str(project_path), settings, file_identity(project_path),
                      read_record(project_path, project))


def _rejected_edits(report):
    from ..subtitle_rules.polish_disposition import unresolved_edit

    for event in (report or {}).get('events') or ():
        if not isinstance(event, dict) or event.get('event') != 'terminology_polish_final':
            continue
        record_id = event.get('cue_id')
        details = event.get('details')
        if record_id is None or not isinstance(details, dict):
            continue
        for edit in details.get('rejected_edits') or ():
            if not isinstance(edit, dict):
                continue
            rule = str(edit.get('rule_id') or edit.get('reason') or '')
            source, target = str(edit.get('from') or ''), str(edit.get('to') or '')
            if rule in REJECTED_SKIP or not unresolved_edit(edit):
                continue
            key = f'{record_id}:{source}:{target}:{edit.get("start")}'
            yield key, str(record_id), source, target, rule, edit.get('evidence')


def handled_rejected_count(project, report):
    handled = (project.studio_state or {}).get(REJECTED_KEY)
    if not isinstance(handled, dict) or not handled:
        return 0
    return len({key for key, *_ in _rejected_edits(report) if key in handled})


def rejected_rows(project, report):
    """AI suggestions the protection rules refused that still apply to one current caption.

    Each row names the polish record, the edit (``from`` → ``to``), why it was
    refused and the caption it now belongs to. Suggestions already looked at
    again (``REJECTED_KEY``) and ones with nothing to apply are left out."""
    handled = (project.studio_state or {}).get(REJECTED_KEY) or {}
    owners = {}
    for ref, record in (project.asr_evidence or {}).items():
        if not str(ref).startswith('segment:') or not isinstance(record, dict):
            continue
        identity = (record.get('caption_arbitration') or {}).get('processing_identity') or {}
        if identity.get('polish_record_id') is not None:
            owners.setdefault(str(identity['polish_record_id']), set()).add(str(ref))
    rows, seen = [], set()
    for key, record_id, source, target, rule, evidence in _rejected_edits(report):
        if key in handled or key in seen:
            continue
        refs = owners.get(record_id)
        if not refs:
            continue
        cues = [cue for cue in project.cues if refs.intersection(cue.evidence_refs) and cue.text.count(source) == 1]
        if len(cues) != 1:
            continue
        seen.add(key)
        rows.append(dict(key=key, record_id=record_id, cue_id=cues[0].id, text=cues[0].text, source=source,
                         target=target, rule=rule, reason=REJECTED_REASONS.get(rule, rule),
                         ai_reason=str(evidence if isinstance(evidence, str) else '')[:200]))
    return rows


def estimate_cost(categories, settings):
    """Requests, audio seconds, money and time, with the usage window's price table."""
    requests = sum(item.requests for item in categories)
    audio = sum(item.audio_seconds for item in categories)
    characters = sum(len(str(row.get('text') or '')) for item in categories for row in item.rows
                     if isinstance(row, dict))
    cloud_audio = any(item.audio_seconds and item.backend.startswith('云端') for item in categories)
    estimate = Estimate(requests=requests, audio_seconds=audio, cloud=cloud_audio)
    low_minutes = max(1, round((requests * 12 + audio * .25) / 60))
    estimate.minutes = (low_minutes, max(low_minutes + 1, round((requests * 30 + audio * .6) / 60)))
    if not requests:
        estimate.cost_low = estimate.cost_high = 0.0
        estimate.priced = not cloud_audio
        return estimate
    tokens_in = 1800 * requests + 4 * characters
    tokens_out = 300 * requests + 2 * characters
    try:
        from decimal import Decimal
        from datetime import timezone
        from ..providers.llm_config import endpoint_from_settings
        from ..providers.usage_ledger import price_snapshot
        endpoint = endpoint_from_settings(settings, 'polish')
        price = price_snapshot(str(endpoint.get('base_url') or ''), str(endpoint.get('model') or ''),
                               datetime.now(timezone.utc).isoformat())
        if not price.get('known'):
            estimate.priced = False
            return estimate

        def cost(rates):
            return float((Decimal(tokens_in) * Decimal(str(rates[1])) + Decimal(tokens_out) * Decimal(str(rates[2])))
                         / Decimal(1_000_000))
        estimate.cost_low = cost(price['rates_low'])
        estimate.cost_high = cost(price['rates_high']) * 1.5
        estimate.currency = str(price.get('currency') or 'USD')
    except Exception:  # noqa: BLE001 - an estimate is never a reason to fail
        estimate.priced = False
    return estimate


# ---------------------------------------------------------------- helpers

def _cue_row(cue):
    return asdict(cue)


def _kept(project, *, text=True):
    """Captions on a locked track, confirmed or timed by hand; with ``text`` also the hand-written ones."""
    from ..studio.studio_reasr import protected_reasr_ids
    return protected_reasr_ids(project, project.cues, (), keep_manual_text=text)


def _translations(project, ids):
    """What each caption is translated as: {(where, id): value}; None where there is nothing."""
    metadata = project.generation_metadata
    stores = dict(translation=metadata.get('translations') or {},
                  translation_record=(metadata.get('translation_records') or {}).get('records') or {})
    return {(where, key): copy.deepcopy(store.get(key)) for where, store in stores.items() for key in ids}


def _translation_paths(before, after):
    return [dict(where=where, id=key, before=before.get((where, key)), after=after.get((where, key)))
            for where, key in sorted(before.keys() | after.keys()) if before.get((where, key)) != after.get((where, key))]


def _worded(value):
    return str((value.get('text') if isinstance(value, dict) else value) or '')


def _translated_since(project, paths, side):
    """Whether somebody wrote another translation after the change (or its undo) was saved."""
    rows = [row for row in paths if row['where'] in {'translation', 'translation_record'}]
    now = _translations(project, {row['id'] for row in rows})
    return any(_worded(now.get((row['where'], row['id']))) != _worded(row[side]) for row in rows)


def _find(project, cue_id):
    return next((cue for cue in project.cues if cue.id == cue_id), None)


def _sort(project):
    project.cues.sort(key=lambda cue: (cue.start_ms, cue.end_ms, cue.id))


def _norm(text):
    text = unicodedata.normalize('NFKC', str(text or '')).casefold()
    return ''.join(ch for ch in text if ch.isalnum())


def _neighbours(project, start_ms, end_ms):
    before = [cue for cue in project.cues if cue.end_ms <= start_ms + 50]
    after = [cue for cue in project.cues if cue.start_ms >= end_ms - 50]
    previous = max(before, key=lambda cue: cue.end_ms, default=None)
    following = min(after, key=lambda cue: cue.start_ms, default=None)
    return previous, following


def _free_span(project, cue, media_end):
    """(earliest start, latest end) the caption can take without touching another."""
    low, high = 0, media_end or (cue.end_ms + 60_000)
    for other in project.cues:
        if other.id == cue.id:
            continue
        if other.end_ms <= cue.start_ms:
            low = max(low, other.end_ms + GAP_MS)
        elif other.start_ms >= cue.end_ms:
            high = min(high, other.start_ms - GAP_MS)
        else:   # already overlapping: keep this side as it is
            if other.start_ms < cue.start_ms:
                low = max(low, cue.start_ms)
            else:
                high = min(high, cue.end_ms)
    return min(low, cue.start_ms), max(high, cue.end_ms)


def _media_end(project):
    duration = int(project.media.duration_ms or 0)
    if project.render_settings.get('_cue_domain') == 'timeline':
        from ..timeline.studio_edit_sequence import timeline_duration_ms
        duration = int(timeline_duration_ms(project) or duration)
    return duration


def _parse_json(content):
    text = str(content or '').strip()
    if text.startswith('```'):
        text = re.sub(r'^```[a-zA-Z]*\s*|\s*```$', '', text)
    try:
        value = json.loads(text)
    except ValueError:
        match = re.search(r'\{.*\}', text, re.S)
        if not match:
            raise ValueError('AI 的回复不是 JSON') from None
        value = json.loads(match.group(0))
    rows = value.get('results') if isinstance(value, dict) else value
    if not isinstance(rows, list):
        raise ValueError('AI 的回复缺少 results 列表')
    return [row for row in rows if isinstance(row, dict)]


class _Runner:
    """Shared state of one run: the copy, the cancel flag, progress, AI calls."""

    def __init__(self, plan, project, *, cancelled, progress, ask, transcribe, refine, stage_execute, ffmpeg):
        self.plan, self.project = plan, project
        self.cancelled, self.progress = cancelled, progress
        self.ask, self.transcribe, self.refine, self.stage_execute = ask, transcribe, refine, stage_execute
        self.ffmpeg = ffmpeg
        self.requests = 0
        self.resolved = set()
        self.models = {}
        self.seen = {}                    # items tried and not settled
        self.kept, self.untimed = _kept(project), _kept(project, text=False)
        self.joined = {}                  # caption id -> the caption it became part of
        self.open_rows = []               # missing-speech pieces, in the clock the captions use
        self.heard, self.unheard = {}, {}
        self.heard_by = self.heard_reason = ''

    def check(self):
        if self.cancelled():
            raise RepairCancelled()

    def emit(self, key, done, total, phase=''):
        if self.progress is not None:
            self.progress(dict(category=key, done=done, total=total, phase=phase))

    def ask_json(self, system, payload, *, stage='polish', max_tokens=2500):
        self.check()
        self.requests += 1
        return _parse_json(self.ask(system, payload, stage=stage, max_tokens=max_tokens, cancelled=self.cancelled))

    def ask_all(self, key, system, items, size, phase):
        """({id: answer}, {id: why it failed}) for all items, three requests at a time.

        Fields named ``cue`` stay here; one failed request leaves the others."""
        from contextvars import copy_context
        from concurrent.futures import ThreadPoolExecutor
        batches = [items[start:start + size] for start in range(0, len(items), size)]
        answers, failed, done = {}, {}, 0
        if not batches:
            return answers, failed
        self.emit(key, 0, len(items), phase)

        def one(batch):
            return self.ask_json(system, dict(items=[{k: v for k, v in item.items() if k != 'cue'} for item in batch]))
        with ThreadPoolExecutor(max_workers=3) as pool:
            waiting = [pool.submit(copy_context().run, one, batch) for batch in batches]
            for batch, future in zip(batches, waiting):
                try:
                    own, twice = {item['id'] for item in batch}, set()
                    for row in future.result():
                        name = str(row.get('id'))
                        if name in own and answers.setdefault(name, row) != row:
                            twice.add(name)         # two answers for one item are none
                    for name in twice:
                        answers.pop(name)
                except RepairCancelled:
                    raise
                except Exception as exc:  # noqa: BLE001 - this batch stays for a person
                    self.check()
                    failed.update((item['id'], _short(exc)) for item in batch)
                done += len(batch)
                self.emit(key, done, len(items), phase)
        return answers, failed

    def heard_text(self, key, near=''):
        """What the other model heard there, written like the film; '' nothing, None not heard again."""
        text = self.heard.get(key)
        return _in_style(text, self.project, self.plan.settings, near) if text else text

    def unsettled(self):
        """Captions whose words, break or speaker somebody still has to look at.

        One line made of two would take the question off the list without an answer."""
        from ..recognition.current_review import current_review
        rows = [row for row in current_review(self.project, self.plan.report).get('items') or ()
                if CATEGORY_OF.get(str(row.get('category') or ''), 'other') not in LOCAL
                and row.get('issue_id') not in self.resolved]
        return ({str(key) for row in rows for key in row.get('cue_ids') or ()}
                | {str(row['cue_id']) for row in rejected_rows(self.project, self.plan.report)})

    def leave_seen(self, result, kind, row, reason):
        """Left after a real try: not offered again as something 兔白 can fix."""
        result.leave(1, reason)
        key, state = _seen_key(kind, row)
        self.seen[key] = state

    def change(self, result, key, before, after, *, note='', meta=None, at=0):
        at = min([row['start_ms'] for row in (*before, *after)] or [at])
        result.changes.append(Change(uuid.uuid4().hex[:12], key, copy.deepcopy(before), copy.deepcopy(after),
                                     int(at), note, meta or {}))


def _default_ask(system, payload, *, stage, max_tokens, cancelled):
    from ..providers.ai_providers import provider_for_stage
    provider = provider_for_stage(_settings(), stage)
    return provider.complete(
        [{'role': 'system', 'content': system},
         {'role': 'user', 'content': json.dumps(payload, ensure_ascii=False)}],
        max_tokens=max_tokens, temperature=0.1, timeout=120.0, cancel_check=cancelled,
        response_format={'type': 'json_object'}, stage='completion_ai_repair')


def _default_ffmpeg():
    return Path(__file__).resolve().parents[2] / 'tools' / 'ffmpeg' / 'bin' / 'ffmpeg.exe'


# ---------------------------------------------------------------- kinds

def _fix_stage(runner, category, result):
    from ..recognition.processing_recovery import ACTIVE_KEYS
    from .stage_retry_commit import apply_unit
    units = category.rows[:LIMITS['stage']]
    if category.capped:
        result.leave(category.capped, f'超过一次最多处理 {LIMITS["stage"]} 段，先做了前 {LIMITS["stage"]} 段')
    project = runner.project
    for index, unit in enumerate(units, 1):
        runner.check()
        runner.emit('stage', index - 1, len(units), '重跑没完成的批次')
        if unit.get('status') == 'proposals_pending':
            executed = copy.deepcopy(unit)
        else:
            runner.requests += 1
            ACTIVE_KEYS.add(unit['key'])
            try:
                executed = runner.stage_execute(project, runner.plan.report, unit, runner.cancelled)
            except RepairCancelled:
                raise
            except Exception as exc:  # noqa: BLE001 - one unit failing leaves the rest
                runner.check()
                result.leave(1, '重跑还是没成功：' + _short(exc))
                continue
            finally:
                ACTIVE_KEYS.discard(unit['key'])
        runner.check()
        status = executed.get('status')
        if status == 'proposals_pending':
            before = {cue.id: copy.deepcopy(cue) for cue in project.cues}
            touched = []
            for row in executed.get('proposals') or ():
                cue = _find(project, str(row.get('cue_id')))
                if cue is None or cue.text != row.get('original') or cue.id in runner.kept:
                    continue
                cue.text = str(row.get('replacement') or cue.text)
                touched.append(cue.id)
            pending = executed.get('pending_projection') or []
            previous = copy.deepcopy((project.generation_metadata.get('processing_recovery') or {})
                                     .get('units', {}).get(executed['key']))
            executed.update(status='applied' if touched else 'completed_no_change',
                            reason='兔白已直接写入校对结果' if touched else '校对完成，无需修改当前文字')
            apply_unit(project, executed)
            meta = _meta('stage_unit', executed['key'], previous, _stage_unit(project, executed['key']))
            for cue_id in touched:
                runner.change(result, 'stage', [_cue_row(before[cue_id])], [_cue_row(_find(project, cue_id))],
                              note='AI 校对重跑结果', meta=meta)
            if pending:
                result.leave(1, '有改动跨了两条字幕，兔白不敢乱拼，留给你')
            else:
                result.fixed += 1
        elif status in {'completed', 'completed_no_change'}:
            _apply_stage(runner, result, executed, apply_unit)
            result.fixed += 1
        else:
            # Part of the range may have been cut: those captions are listed like any other change.
            _apply_stage(runner, result, executed, apply_unit)
            result.leave(1, str(executed.get('reason') or '重跑还是没成功')[:80])
        runner.emit('stage', index, len(units))


def _apply_stage(runner, result, executed, apply_unit):
    """Write one finished unit and list each caption it cut as its own change.

    Only the captions that were cut: a kept caption on the 「before」 side alone
    read as deleted text, asked for an approval and made 撤回 refuse (2026-12-12)."""
    project, key = runner.project, executed['key']
    # What the user wrote, confirmed or timed stays in one piece.
    executed['replacements'] = {cue_id: rows for cue_id, rows in (executed.get('replacements') or {}).items()
                                if cue_id not in runner.kept}
    before = {cue.id: _cue_row(cue) for cue in project.cues if cue.id in executed['replacements']}
    previous = _stage_unit(project, key)
    touched = {cue_id: {cue_id, *(row['id'] for row in rows)} for cue_id, rows in executed['replacements'].items()}
    everyone = {str(cue_id) for cue_id in executed.get('cue_ids') or ()}.union(*touched.values())
    said = _translations(project, everyone)
    _, replacements, translation = apply_unit(project, executed)
    now = _translations(project, everyone)
    unit = _meta('stage_unit', key, previous, _stage_unit(project, key))['paths']

    def reworded(ids):
        return _translation_paths(*({at: value for at, value in side.items() if at[1] in ids} for side in (said, now)))
    for cue_id, rows in replacements.items():
        after = [_cue_row(_find(project, row['id'])) for row in rows]
        # Undoing the only cut offers the range again; undoing one of several is a choice about that caption.
        runner.change(result, 'stage', [before[cue_id]], after, note='AI 断句重跑结果',
                      meta={'paths': reworded(touched[cue_id]) + (unit if len(replacements) == 1 else [])})
    if translation is not None and not replacements:
        paths = reworded(everyone)
        if paths:
            first = min((cue.start_ms for cue in project.cues if cue.id in {row['id'] for row in paths}), default=0)
            runner.change(result, 'stage', [], [], note='补上了没翻完的译文', meta={'paths': paths + unit}, at=first)


def _stage_unit(project, key):
    return copy.deepcopy((project.generation_metadata.get('processing_recovery') or {}).get('units', {}).get(key))


def _meta(where, key, before, after):
    """Metadata one change touched: undo writes ``before`` back, redo ``after``."""
    return {'paths': [dict(where=where, id=key, before=copy.deepcopy(before), after=copy.deepcopy(after))]}


def _meta_set(project, where, key, value):
    from ..recognition.speech_coverage import KEY
    if where == 'stage_unit':
        target = project.generation_metadata.setdefault(
            'processing_recovery', {'version': 1, 'units': {}}).setdefault('units', {})
    elif where == 'rejected_edit':
        target = project.studio_state.setdefault(REJECTED_KEY, {})
    elif where == 'translation':
        target = project.generation_metadata.setdefault('translations', {})
    elif where == 'translation_record':
        target = (project.generation_metadata.get('translation_records') or {}).get('records')
        if target is None:
            return
    else:
        state = project.generation_metadata.get(KEY)
        if not isinstance(state, dict):
            return
        if where == 'speech_gap':
            for index, gap in enumerate(state.get('gaps', [])):
                if gap.get('id') == key and value is not None:
                    state['gaps'][index] = copy.deepcopy(value)
            return
        target = state.setdefault('decisions', {})
    if value is None:
        target.pop(key, None)
    else:
        target[key] = copy.deepcopy(value)


def _short(exc):
    text = ' '.join(str(exc).split())
    return (text[:70] + '…') if len(text) > 70 else (text or type(exc).__name__)


def _usual_length(project, measure):
    """How long a caption of this film normally gets; joining two never makes a longer one."""
    lengths = sorted(measure(cue.text) for cue in project.cues)
    return min(26, max(12, lengths[min(len(lengths) - 1, int(len(lengths) * .9))])) if lengths else 12


def _overlapping(project, start_ms, end_ms, skip=()):
    return {cue.id for cue in project.cues if cue.id not in skip and cue.start_ms < end_ms and start_ms < cue.end_ms}


def _touching(project, cue):
    """The captions right before and after this one, when nothing else is on screen with it."""
    if _overlapping(project, cue.start_ms, cue.end_ms, (cue.id,)):
        return None, None
    previous = max((c for c in project.cues if c.id != cue.id and c.end_ms <= cue.start_ms),
                   key=lambda c: c.end_ms, default=None)
    following = min((c for c in project.cues if c.id != cue.id and c.start_ms >= cue.end_ms),
                    key=lambda c: c.start_ms, default=None)
    return previous, following


def _borrow(project, cue, span, need, comfortable, kept=()):
    """Take the missing time from a neighbour that has more than it needs.

    ``comfortable(cue)`` is the shortest time the neighbour may keep. Returns the
    neighbours that changed (the caption itself is set too), or None."""
    start, end = span
    previous, following = _touching(project, cue)
    moves = []
    for near, side in ((following, 'end'), (previous, 'start')):
        if near is None or need <= 0 or near.id in kept:
            continue
        gap = near.start_ms - end if side == 'end' else start - near.end_ms
        take = min(need, BORROW_MS, near.end_ms - near.start_ms - comfortable(near))
        if gap > GAP_MS + 5 or take <= 0:
            continue
        taken = (near.start_ms, near.start_ms + take) if side == 'end' else (near.end_ms - take, near.end_ms)
        if _overlapping(project, *taken, (cue.id, near.id)):
            continue                     # somebody else speaks over that part of the neighbour
        moves.append((near, side, take))
        need -= take
    if need > 0:
        return None
    before = [_cue_row(near) for near, _side, _take in moves]
    for near, side, take in moves:
        if side == 'end':
            near.start_ms, end = near.start_ms + take, end + take
        else:
            near.end_ms, start = near.end_ms - take, start - take
    cue.start_ms, cue.end_ms = int(start), int(end)
    return before, [near for near, _side, _take in moves]


def _join(project, cue, measure, fast_limit, kept=()):
    """Put the caption into the neighbouring one of the same speaker when the line stays readable.

    Returns (rows before, merged caption) or None. Every word is kept."""
    from ..subtitle_rules.language_rules import project_language
    from ..timeline.studio_commands import merge_cues_command
    if (project.generation_metadata.get('translations') or project.generation_metadata.get('translation_records')):
        return None                      # each line has its own translation
    if cue.id in kept:
        return None
    limit, choices = _usual_length(project, measure), []
    for near in _touching(project, cue):
        if near is None or near.id in kept or near.speaker_id != cue.speaker_id or near.style_id != cue.style_id:
            continue
        first, second = sorted((near, cue), key=lambda c: c.start_ms)
        gap = second.start_ms - first.end_ms
        length = measure(first.text) + measure(second.text)
        if (gap > JOIN_GAP_MS or length > limit or '\n' in first.text + second.text
                or re.search(r'[。！？!?…]["”’」』]?\s*$', first.text)
                or length / max(.001, (second.end_ms - first.start_ms) / 1000) > fast_limit):
            continue
        same_sentence = bool(set(first.evidence_refs) & set(second.evidence_refs))
        choices.append((not same_sentence, gap, first, second))
    if not choices:
        return None
    _apart, _gap, first, second = min(choices, key=lambda row: row[:2])
    before, texts = [_cue_row(first), _cue_row(second)], (first.text.strip(), second.text.strip())
    merge_cues_command(project, (first.id, second.id)).redo()
    merged = _find(project, first.id)
    if merged is None:
        return None
    if project_language(project) in ('zh', 'ja', 'yue', '') and not re.search(r'[，、；：,]$', texts[0]):
        merged.text = ' '.join(texts)    # two breaths on one line, as recognition writes them
    return before, merged


def _fix_timing(runner, category, result, *, fast):
    """More time on screen: free room first, then a neighbour's spare time, then one line of both."""
    from ..recognition.current_review import SHORT_SECONDS, reading_limits
    project = runner.project
    measure, fast_limit = reading_limits(project)
    media_end = _media_end(project)
    rows = category.rows
    alone = runner.kept | runner.unsettled()

    def least(cue):
        """The shortest time in which this caption is not a problem."""
        if not fast:
            return round(SHORT_SECONDS * 1000) + 20
        return max(round(SHORT_SECONDS * 1000) + 20, math.ceil(measure(cue.text) / max(.1, fast_limit) * 1000) + 10)

    def comfortable(cue):
        return max(900, math.ceil(measure(cue.text) / max(.1, fast_limit * .85) * 1000))

    for index, row in enumerate(rows, 1):
        runner.check()
        runner.emit(category.key, index - 1, len(rows), '用前后的空档延长')
        ids = list(row.get('cue_ids') or ())
        cue = _find(project, ids[0]) if len(ids) == 1 else None
        if cue is None:
            if ids and ids[0] in runner.joined:
                result.fixed += 1        # it already went into the line beside it
            else:
                result.leave(1, '字幕已经变了，找不到原来那条')
            continue
        if cue.id in runner.untimed:
            result.leave(1, KEPT)
            continue
        duration, minimum = cue.end_ms - cue.start_ms, least(cue)
        wanted = max(minimum, 600) if not fast else minimum + 50
        if duration >= minimum:
            result.fixed += 1
            continue
        low, high = _free_span(project, cue, media_end)
        before = _cue_row(cue)
        end = min(high, cue.end_ms + wanted - duration)
        start = max(low, cue.start_ms - max(0, wanted - (end - cue.start_ms)))
        note = '显示 {:.2f} 秒 → {:.2f} 秒'
        if end - start >= minimum:
            cue.start_ms, cue.end_ms = int(start), int(end)
            cue.validate()
            runner.change(result, category.key, [before], [_cue_row(cue)],
                          note=note.format(duration / 1000, (end - start) / 1000))
            result.fixed += 1
            continue
        borrowed = (_borrow(project, cue, (start, end), wanted - (end - start), comfortable, runner.kept)
                    or _borrow(project, cue, (start, end), minimum - (end - start), comfortable, runner.kept))
        if borrowed is not None:
            others, moved = borrowed
            for item in (cue, *moved):
                item.validate()
            runner.change(result, category.key, [before, *others], [_cue_row(cue), *map(_cue_row, moved)],
                          note=note.format(duration / 1000, (cue.end_ms - cue.start_ms) / 1000) + '，向旁边那条借了一点')
            result.fixed += 1
            continue
        joined = _join(project, cue, measure, fast_limit, alone)
        if joined is not None:
            both, merged = joined
            merged.validate()
            runner.joined.update({item['id']: merged.id for item in both if item['id'] != merged.id})
            runner.change(result, category.key, both, [_cue_row(merged)], note='和旁边那条合成一行，字没少')
            result.fixed += 1
            continue
        runner.leave_seen(result, category.key, row, '话说得就这么快，前后也没有多的时间' if fast else
                          '前后贴着别人的话或很长的字幕，延不长也合不了')
    _sort(project)
    runner.emit(category.key, len(rows), len(rows))


def _fix_boundary(runner, category, result):
    from ..subtitle_rules.sentence_refine_ranges import build_range_replacement
    from ..timeline.sentence_refine_command import RefineCuesCommand
    project = runner.project
    rows = category.rows[:LIMITS['boundary']]
    if category.capped:
        result.leave(category.capped, f'超过一次最多处理 {LIMITS["boundary"]} 条，先做了前 {LIMITS["boundary"]} 条')
    order = {cue.id: index for index, cue in enumerate(sorted(project.cues, key=lambda c: (c.start_ms, c.end_ms, c.id)))}
    ordered = sorted(project.cues, key=lambda c: (c.start_ms, c.end_ms, c.id))
    wanted, owners = set(), {}
    for row in rows:
        ids = [key for key in row.get('cue_ids') or () if key in order]
        if not ids:
            result.leave(1, '字幕已经变了，找不到原来那条')
            continue
        for key in ids:
            position = order[key]
            for near in ordered[max(0, position - 1):position + 2]:
                wanted.add(near.id)
            owners.setdefault(key, []).append(row)
    cues = [cue for cue in ordered if cue.id in wanted]
    if not cues:
        return
    runner.emit('boundary', 0, len(rows), '请 AI 重挑断点')
    runner.check()
    outcome = runner.refine(cues, project, runner.cancelled)
    runner.requests += len(outcome.requests or ()) or 1
    runner.check()
    actions = {action.cue_id: action for action in outcome.actions}
    positions = {cue.id: index for index, cue in enumerate(project.cues)}
    used = {cue.id for cue in project.cues}
    replacements, handled, changes = [], set(), []
    for unit in outcome.ranges:
        action = actions.get(unit.cue.id)
        originals = [_find(project, cue.id) for cue in unit.originals]
        ids = {cue.id for cue in unit.originals}
        if action is None or any(cue is None for cue in originals):
            continue
        if action.action == 'keep':
            handled |= ids
            continue
        if ids & runner.kept:
            continue
        try:
            replacement = build_range_replacement(unit, action, project, used)
        except Exception:  # noqa: BLE001 - this range keeps its captions
            replacement = None
        if not replacement:
            continue
        if [(c.text, c.start_ms, c.end_ms) for c in replacement] == [(c.text, c.start_ms, c.end_ms) for c in originals]:
            handled |= ids
            continue
        replacements.append((positions[originals[0].id], len(originals), replacement))
        changes.append(([_cue_row(c) for c in originals], [_cue_row(c) for c in replacement]))
        handled |= ids
    if replacements:
        touched = [{row['id'] for row in (*before, *after)} for before, after in changes]
        said = [_translations(project, ids) for ids in touched]
        RefineCuesCommand(project, replacements).redo()
        for (before, after), ids, was in zip(changes, touched, said):
            runner.change(result, 'boundary', before, after, note='AI 重挑断点（字没改）',
                          meta={'paths': _translation_paths(was, _translations(project, ids))})
    for row in rows:
        ids = [key for key in row.get('cue_ids') or () if key in order]
        if not ids:
            continue
        if all(key in handled for key in ids):
            result.fixed += 1
            runner.resolved.add(row.get('issue_id'))
        else:
            runner.leave_seen(result, 'boundary', row, KEPT if runner.kept.intersection(ids) else
                              'AI 这几条的断点没通过校验（没对上字的时间），保留原样')
    runner.emit('boundary', len(rows), len(rows))


TEXT_SYSTEM = (
    '你在帮忙检查游戏实况字幕。每一项是一条字幕：current 是现在的文字，candidates 是几个识别模型听到的写法，'
    'heard_again 是刚才换一个模型单独再听这一句的结果（可能没有），before/after 是前后字幕，terms 是词库里的写法。'
    '为每一项找出最可能是实际说出的那句话，看读音、前后文和词库：choice=-1 表示保留 current；'
    'choice=编号 表示整句用那个候选；几个写法各对一部分时用 choice=-3，并在 text 写出拼好的整句，'
    '只能用 current、candidates、heard_again、terms 里出现过的字，不要自己编。实在分不出就 choice=-2。'
    '标点和数字写法不同不算错。只返回 JSON：{"results":[{"id":"…","choice":0,"text":"","reason":"一句话"}]}')

SPEECH_SYSTEM = (
    '你在帮忙检查游戏实况字幕里没字幕的片段。每一项是另一个识别模型重新听到的文字 heard，'
    'before/after 是前后字幕，overlapping 是原范围内已有的字幕。只判断当前空隙，已有台词不要重复补录。判断 heard 是不是这段里主播或游戏角色真的说的话：'
    'verdict 只能是 "speech"（真台词）、"not_speech"（音效、背景音乐、识别器常见的幻觉如「谢谢观看」、'
    '只是重复前后字幕）或 "unsure"。speech 时给出 text：只能删去 heard 里明显的重复或幻觉字，不要改写或补字。'
    '只返回 JSON：{"results":[{"id":"…","verdict":"speech","text":"…","reason":"一句话"}]}')

_MARKS = '，。！？、；：…,!?;'


def _in_style(text, project, settings, near=''):
    """Another model's words as this film writes them: script, digits, with or without punctuation."""
    from ..subtitle_rules.chinese_script import for_project
    from ..subtitle_rules.language_rules import project_language
    from ..subtitle_rules.number_fidelity import format_numbers
    text = ' '.join(for_project(str(text or ''), project).split())
    if project_language(project) not in ('zh', 'yue', ''):
        return text
    text = format_numbers(text, enabled=bool((settings.get('switches') or {}).get('prefer_arabic_numbers', True)))[0]
    marked = [cue for cue in project.cues if any(mark in cue.text for mark in _MARKS)]
    if not any(mark in near for mark in _MARKS) and len(marked) * 5 < len(project.cues):
        text = ' '.join(re.sub(r'(?<!\d)[,]|[,](?!\d)|[，。！？、；：…!?;]+', ' ', text).split())
    elif not re.search(r'[，。！？、；：…,!?;]$', near):
        text = re.sub(r'[，。、；：…,;]+$', '', text)
    return text


def _words(text):
    """What was said: without punctuation, spacing, letter case and the way a number is written."""
    from ..subtitle_rules.chinese_script import to_simplified
    from ..subtitle_rules.number_fidelity import format_numbers
    return _norm(format_numbers(to_simplified(str(text or '')))[0])


def _made_of(new, current, readings, terms=()):
    """True when every changed place of ``new`` stands in a reading beside the same words, or is a glossary name.

    Where words are only taken away, the reading has to go on over the gap; at the start or the end of
    the caption it has to start or end there as well (2026-12-24: 不要过去 lost its 不 to any 「要」)."""
    from difflib import SequenceMatcher
    a, b, sources, names = _words(current), _words(new), [_words(r) for r in readings], [_words(t) for t in terms]
    if not b:
        return False
    for tag, _i1, _i2, j1, j2 in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == 'equal' or (j2 > j1 and any(b[j1:j2] in name and name in b for name in names)):
            continue
        if j1 == j2:
            around = b[max(0, j1 - 2):j1 + 2]
            found = [source for source in sources if (source.startswith(around) if j1 == 0 else
                     source.endswith(around) if j1 == len(b) else around in source)]
        else:
            around = b[max(0, j1 - 1):j2 + 1]
            found = [source for source in sources if around in source]
        if not found:
            return False
    return True


def _too_much(text, milliseconds):
    """More words than anybody says in that time: a recognizer made them up, or they are the neighbours'."""
    words = _norm(text)
    wide = sum(ord(character) > 0x2e80 for character in words)
    return (wide / 14 + (len(words) - wide) / 32) * 1000 > milliseconds


def _spills(text, cue, *near):
    """A whole sentence that brings along what the caption beside it already says."""
    words, now = _words(text), _words(cue.text)
    beside = [_words(item.text) for item in near if item is not None]
    return any(len(other) >= 3 and other in words and other not in now for other in beside)


_NOT = re.compile(r"[不没沒別别未无無莫]|\b(?:not?|never|cannot|(?:do|does|did|is|are|was|were|wo|ca|could|should|would|have"
                  r"|has|had|must|ai)n['’]?t)\b|な[いくか]|ません|[ずぬ](?![ぁ-ん])", re.I)


def _denies(text):
    text = ' '.join(str(text or '').casefold().split())
    for word in HALLUCINATIONS:
        text = text.replace(word, ' ')
    return bool(_NOT.search(text))


def _trimmed(final, heard):
    """Whether ``final`` is what was heard without a repeat or something made up at an end.

    Words may go, but not any word: 我们不要去 without its 不 says the opposite."""
    from difflib import SequenceMatcher
    a, b = _words(heard), _words(final)
    made_up = [_norm(word) for word in HALLUCINATIONS]
    if a == b:
        return True
    if _denies(final) != _denies(heard):
        return False
    if len(b) * 2 < len(a) and not any(word in a for word in made_up):
        return False
    for tag, i1, i2, _j1, _j2 in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == 'equal':
            continue
        gone, size = a[i1:i2], i2 - i1
        if tag != 'delete':
            return False
        if a[max(0, i1 - size):i1] == gone or a[i2:i2 + size] == gone or any(word and word in gone for word in made_up):
            continue
        if size < 3 or i1 != 0 and i2 != len(a) or set(gone) & set('不没沒别別未无無莫'):
            return False
    return True


def _said(answer):
    """The wording an AI answer proposes; anything but text is no answer."""
    text = answer.get('text')
    return text if isinstance(text, str) else ''


def _readings(project, cue, settings):
    """([(text, who heard it)] whose words differ from the caption, True when a model heard the caption itself)."""
    from ..subtitle_rules.studio_qc import review_candidates
    now, found, confirmed = _words(cue.text), {}, False
    for item in review_candidates(project, cue):
        models = {str(s) for s in item.sources if str(s).casefold() != 'current'}
        if item.context_only or not item.text or not models:
            continue
        words = _words(item.text)
        if words == now:
            confirmed = True
        elif words:
            text, who = found.setdefault(words, (_in_style(item.text, project, settings, cue.text), set()))
            who.update(models)
    return [(text, sorted(who)) for text, who in found.values()], confirmed


def _glossary(project):
    from ..subtitle_rules.studio_qc import terminology_from_project
    try:
        return terminology_from_project(project)
    except Exception:  # noqa: BLE001 - glossary is help, not a requirement
        return ()


def _fix_text(runner, category, result):
    """One caption at a time: a recognizer's sentence may have become several captions."""
    project, settings = runner.project, runner.plan.settings
    rows = category.rows[:LIMITS['text']]
    if category.capped:
        result.leave(category.capped, f'超过一次最多处理 {LIMITS["text"]} 条，先做了前 {LIMITS["text"]} 条')
    terms = _glossary(project)
    verdicts, items, about = {}, [], {}     # caption id -> '' settled, or why not
    owners = []
    for row in rows:
        ids = [key for key in dict.fromkeys(row.get('cue_ids') or ()) if _find(project, key) is not None]
        owners.append((row, ids))
        for key in ids:
            if key in verdicts or key in about:
                continue
            if key in runner.kept:
                verdicts[key] = KEPT
                continue
            cue = _find(project, key)
            readings, confirmed = _readings(project, cue, settings)
            heard = runner.heard_text(('cue', key), near=cue.text)
            names = []
            for term in terms:
                forms = [str(term.canonical or ''), *(str(a) for a in term.wrong_forms or ())]
                if any(form and form in ' '.join([cue.text, heard or '', *(text for text, _who in readings)]) for form in forms):
                    names.append(forms[0])
            same = bool(heard) and _words(heard) == _words(cue.text)
            if not readings and (confirmed or same):
                verdicts[key] = ''                       # they only wrote the same words differently
                continue
            if same and all(name in cue.text for name in names):
                verdicts[key] = ''                       # a further model hears what the caption says
                continue
            if heard and not same and _words(heard) not in {_words(text) for text, _who in readings}:
                extra = [heard]
            else:
                extra = []
            if not readings and not extra:
                verdicts[key] = '没有别的模型写法可以对照' if not runner.heard_reason else runner.heard_reason
                continue
            previous, following = _neighbours(project, cue.start_ms, cue.end_ms)
            name = f'i{len(items)}'
            about[key] = (cue, readings, heard, extra, names)
            items.append(dict(id=name, cue=key, current=cue.text,
                              candidates=[dict(index=i, text=text, models=len(who)) for i, (text, who) in enumerate(readings)],
                              heard_again=heard or '', before=previous.text if previous else '',
                              after=following.text if following else '', terms=names[:8],
                              category=row.get('category')))
    answers, failed = runner.ask_all('text', TEXT_SYSTEM, items, TEXT_BATCH, '请 AI 对照几个模型的写法')
    for item in items:
        key, answer = item['cue'], answers.get(item['id']) or {}
        cue, readings, heard, extra, names = about[key]
        if item['id'] in failed:
            verdicts[key] = 'AI 这一批没回好：' + failed[item['id']]
            continue
        try:
            choice = int(answer.get('choice'))
        except (TypeError, ValueError, OverflowError):
            choice = -2
        reason = str(answer.get('reason') or '')
        text = ''
        if 0 <= choice < len(readings):
            text = readings[choice][0]
        elif choice == -3:
            text = _in_style(_said(answer), project, settings, cue.text)
            if not _made_of(text, cue.text, [*(t for t, _who in readings), *extra], names):
                text = ''
        elif choice != -1 and heard:
            # The AI cannot tell, but two recognizers heard the same thing on their own.
            agreed = [t for t, who in readings if _words(t) == _words(heard) and set(who) - {runner.heard_by}]
            text = agreed[0] if agreed else ''
            reason = '两个模型分别都听到这句' if text else ''
        if text and (_too_much(text, cue.end_ms - cue.start_ms + 2 * SPEECH_PAD_MS)
                     or _spills(text, cue, *_neighbours(project, cue.start_ms, cue.end_ms))):
            text = ''
        if choice == -1 or text and _words(text) == _words(cue.text):
            verdicts[key] = ''
        elif text:
            before = _cue_row(cue)
            cue.text = text
            runner.change(result, 'text', [before], [_cue_row(cue)], note=(reason or '对照几个模型后改用这个写法')[:80])
            verdicts[key] = ''
        else:
            verdicts[key] = 'AI 也拿不准，留给你听'
    for row, ids in owners:
        reasons = [verdicts[key] for key in ids if verdicts.get(key)]
        if not ids:
            result.leave(1, '字幕已经变了，找不到原来那条')
        elif reasons:
            runner.leave_seen(result, 'text', row, reasons[0])
        else:
            result.fixed += 1
            runner.resolved.add(row.get('issue_id'))


REJECTED_SYSTEM = (
    '你在帮忙复查游戏实况字幕。每一项是一条字幕 current，以及之前 AI 提出、但被保护规则拦下的改法：'
    '把 source 改成 target；reason 是被拦下的原因，ai_reason 是当时 AI 的理由。candidates 是几个识别模型听到的写法，'
    'heard_again 是刚才换一个模型单独再听这一句的结果（可能没有），'
    'terms 是词库里的写法，before/after 是前后字幕。判断这个改法对不对：decision 只能是 "apply"（确实该改）、'
    '"keep"（保留 current）或 "unsure"。只能判断这个改法本身，不要提出别的改法。'
    '只返回 JSON：{"results":[{"id":"…","decision":"keep","reason":"一句话"}]}')


def _fix_rejected(runner, category, result):
    """Second look at refused AI suggestions; applied only with a second source.

    The rule that refused most of them asks for two independent sources. The
    text AI is asked again with the reason; an "apply" is written only when a
    recognizer (also the one that just heard the caption again) or the glossary
    has the target wording too."""
    project, settings = runner.project, runner.plan.settings
    rows = category.rows[:LIMITS['rejected']]
    if category.capped:
        result.leave(category.capped, f'超过一次最多处理 {LIMITS["rejected"]} 处，先做了前 {LIMITS["rejected"]} 处')
    terms = _glossary(project)
    handled = project.studio_state.setdefault(REJECTED_KEY, {})
    items, lookup, open_rows = [], {}, []
    for index, row in enumerate(rows):
        cue = _find(project, row['cue_id'])
        if cue is None or cue.text.count(row['source']) != 1:
            result.leave(1, '字幕已经变了，找不到原来那条')
            continue
        if cue.id in runner.kept:
            result.leave(1, KEPT)
            continue
        readings = [text for text, _who in _readings(project, cue, settings)[0]]
        heard = runner.heard_text(('cue', row['cue_id']), near=cue.text)
        names = [term.canonical for term in terms if term.canonical == row['target']]
        previous, following = _neighbours(project, cue.start_ms, cue.end_ms)
        key = f'r{index}'
        lookup[key] = (row, cue, readings, heard, names)
        items.append(dict(id=key, current=cue.text, source=row['source'], target=row['target'], reason=row['reason'],
                          ai_reason=row['ai_reason'], candidates=readings[:5], heard_again=heard or '', terms=names[:5],
                          before=previous.text if previous else '', after=following.text if following else ''))

    def decide(row, cue, status, note):
        previous = copy.deepcopy(handled.get(row['key']))
        handled[row['key']] = dict(status=status, cue_id=cue.id, decided_by=DECISION_SOURCE, note=note[:80],
                                   at=datetime.now().isoformat(timespec='seconds'))
        return _meta('rejected_edit', row['key'], previous, handled[row['key']])

    def keep(row, cue, reason):
        meta = decide(row, cue, 'kept', reason)
        result.changes.append(Change(uuid.uuid4().hex[:12], 'rejected', [], [], cue.start_ms,
                                     f'保留「{row["source"]}」：' + reason, meta))
        result.fixed += 1

    answers, failed = runner.ask_all('rejected', REJECTED_SYSTEM, items, TEXT_BATCH, '请 AI 再看一次被拦下的改法')
    for item in items:
        row, cue, readings, heard, names = lookup[item['id']]
        if item['id'] in failed:
            result.leave(1, 'AI 这一批没回好：' + failed[item['id']])
            continue
        answer = answers.get(item['id']) or {}
        decision, reason = str(answer.get('decision') or 'unsure'), str(answer.get('reason') or '')
        # What a model heard speaks for the edit when it has the new words where the old ones stood. The
        # words alone say nothing: 可以 is also in 不可以, and an edit of punctuation is in everything.
        edited = cue.text.replace(row['source'], row['target'], 1)
        differs = _words(edited) != _words(cue.text)
        speaks = lambda text, wanted, other: differs and bool(_words(text)) and _made_of(wanted, other, [text])
        ear = ''
        if heard and speaks(heard, edited, cue.text) != speaks(heard, cue.text, edited):
            ear = 'target' if speaks(heard, edited, cue.text) else 'source'
        read = any(speaks(text, edited, cue.text) for text in readings)
        if decision == 'keep':
            keep(row, cue, reason or 'AI 复查后觉得原文对')
        elif ear == 'source' and not read:
            keep(row, cue, '再听一次，还是这几个字')
        elif decision == 'apply' and ear != 'source' and (read or ear == 'target' or names) or decision == 'unsure' and read and ear == 'target':
            if cue.text.count(row['source']) != 1:
                result.leave(1, '同一条字幕的另一处已经改过，这处要你看')
                continue
            before = _cue_row(cue)
            cue.text = cue.text.replace(row['source'], row['target'], 1)
            meta = decide(row, cue, 'applied', reason or '有第二个来源支持')
            runner.change(result, 'rejected', [before], [_cue_row(cue)],
                          note=(reason or '复查后改用') + ('（再听一次也是这样）' if ear == 'target' else '（另有模型或词库支持）'), meta=meta)
            result.fixed += 1
        else:
            open_rows.append((row, cue))
            runner.leave_seen(result, 'rejected', row, '只有 AI 一个来源支持这个改法，留给你听' if decision == 'apply'
                              else 'AI 也拿不准，留给你听')
    for row, cue in open_rows:       # another edit may have changed the same caption since
        runner.seen[_seen_key('rejected', row)[0]] = cue.text
    runner.emit('rejected', len(items), len(items))


def _clip(runner, project, start_ms, end_ms, path, speaker_id=None):
    from ..system.processes import run_hidden_subprocess
    from ..studio.studio_reasr import build_clip_command, speaker_stream
    media = Path(project.media.path)
    duration = (end_ms - start_ms) / 1000
    if project.render_settings.get('_cue_domain') == 'timeline':
        from types import SimpleNamespace
        from ..exports.audio_export import audio_mix_arguments, capture_audio_mix
        job = SimpleNamespace(start_seconds=start_ms / 1000, duration_seconds=duration,
                              video_graph={'duration_ms': end_ms})
        arguments = audio_mix_arguments(str(runner.ffmpeg), job, capture_audio_mix(project))
        if arguments == ['-an']:
            raise RuntimeError('这一段没有启用的素材音频')
        command = [str(runner.ffmpeg), '-hide_banner', '-nostdin', '-loglevel', 'error', '-y',
                   '-f', 'lavfi', '-i', f'anullsrc=r=16000:cl=mono:d={duration:.6f}',
                   *arguments, '-t', f'{duration:.6f}', '-ac', '1', '-ar', '16000', str(path)]
    else:
        if not media.is_file():
            raise FileNotFoundError(media)
        command = build_clip_command(runner.ffmpeg, media, path, start_ms, end_ms,
                                     speaker_stream(project, speaker_id, media))
    completed = run_hidden_subprocess(command, purpose='ffmpeg completion repair clip', capture_output=True,
                                      text=True, encoding='utf-8', errors='replace', timeout=60)
    if completed.returncode != 0 or not path.is_file() or path.stat().st_size <= 44:
        raise RuntimeError('取这段音频失败：' + str(completed.stderr or '')[-200:])


class _Stop:
    """「停下」 as the recognizers ask for it: they look between two stretches, not after all of them."""

    def __init__(self, cancelled):
        self._cancelled = cancelled

    @property
    def is_cancelled(self):
        return bool(self._cancelled())

    def raise_if_cancelled(self):
        if self._cancelled():
            raise RepairCancelled()


@contextmanager
def _spoken_language(project, settings, cancelled):
    """The listening model is told the film's language instead of guessing it from two seconds of sound."""
    from dataclasses import replace
    from ..recognition.run_context import get_runtime_context, local_runtime_context
    from ..subtitle_rules.language_rules import normalize_language
    from ..subtitle_rules.segmentation_profiles import project_language_tag
    context = get_runtime_context()
    language = normalize_language(context.requested_language)
    if language == 'auto':
        language = normalize_language(project_language_tag(project))
    with local_runtime_context(replace(context, requested_language=language, cancellation_token=_Stop(cancelled),
                                       asr_settings_snapshot=context.asr_settings_snapshot or settings)):
        yield


def _gap_key(row):
    return 'gap', str(row.get('id')), int(row['timeline_start_ms']), int(row['timeline_end_ms'])


def _hear(runner, chosen):
    """Listen to everything the chosen kinds need, once, before anything is changed.

    A gap needs a second model to say whether there are words; a disputed
    caption is easier to settle when a model hears that one sentence alone."""
    from ..projects.studio_project import studio_data_root
    from ..timeline.studio_caption_timeline import ensure_independent_captions, independent_captions
    from ..timeline.studio_edit_sequence import sequence_of
    from .completion_ai_listen import listen
    project = runner.project
    backend, name = speech_backend(runner.plan.settings)
    kinds = {item.key: item for item in chosen}
    spans, speakers = [], {}
    if 'speech' in kinds:
        runner.open_rows = list(_open_speech_rows(project, kinds['speech'].rows))
        if runner.open_rows and not independent_captions(project) and not sequence_of(project).is_identity():
            # Old source-clock projects may have since been cut or reordered. Use
            # the same project-clock conversion as Studio range recognition before
            # extracting audio or authoring cues against the projected intervals.
            ensure_independent_captions(project)
        spans += [(_gap_key(row), row['timeline_start_ms'], row['timeline_end_ms'])
                  for row in runner.open_rows[:LIMITS['speech']]]
    wanted = [key for kind in ('text', 'rejected') if kind in kinds for row in kinds[kind].rows[:LIMITS[kind]]
              for key in (row.get('cue_ids') or [row.get('cue_id')])]
    for key in dict.fromkeys(wanted):
        cue = _find(project, key)
        if cue is not None:
            speakers['cue', key] = cue.speaker_id
            spans.append((('cue', key), cue.start_ms, cue.end_ms))
    if not spans:
        return
    if not backend:
        runner.heard_reason = '没有别的识别模型可以再听一次'
        return
    media_end, seconds, kept = _media_end(project), 0.0, []
    for key, start, end in spans:
        start = max(0, start - SPEECH_PAD_MS)
        end = min(media_end or end + SPEECH_PAD_MS, end + SPEECH_PAD_MS)
        if seconds + (end - start) / 1000 > SPEECH_AUDIO_LIMIT:
            continue
        seconds += (end - start) / 1000
        kept.append((key, int(start), int(end)))
    owner = {(start, end): speakers.get(key) for key, start, end in kept}
    stage = 'speech' if 'speech' in kinds else 'text' if 'text' in kinds else 'rejected'
    folder = studio_data_root() / 'reasr'
    folder.mkdir(parents=True, exist_ok=True)
    # A model can be on the disk and still not start; the next local one takes over then.
    others = [item for item in speech_backends(runner.plan.settings)
              if item[0] not in {backend, 'api'}] if backend != 'api' else []
    for backend, name in [(backend, name), *others]:
        runner.models['speech'], runner.heard_by = name, HEARD_LABEL.get(backend, '')
        phase = f'用{name}再听一次'
        runner.emit(stage, 0, len(kept), phase)
        try:
            with _spoken_language(project, runner.plan.settings, runner.cancelled):
                runner.heard, runner.unheard = listen(
                    kept, cut=lambda start, end, path: _clip(runner, project, start, end, path, owner.get((start, end))),
                    transcribe=runner.transcribe, backend=backend, folder=str(folder), check=runner.check,
                    progress=lambda done, phase=phase: runner.emit(stage, done, len(kept), phase))
            runner.heard_reason = ''
            return
        except RepairCancelled:
            raise
        except Exception as exc:  # noqa: BLE001 - what needs no second hearing still runs
            runner.check()
            runner.heard_reason = runner.heard_reason or f'{name}没能再听一次：' + _short(exc)


def _overlap_contains(text, overlapping):
    compact = _norm(text)
    by_speaker = {}
    for cue in overlapping:
        by_speaker.setdefault(cue.speaker_id, []).append(_norm(cue.text))
    return bool(compact) and any(compact in ''.join(parts) for parts in by_speaker.values())


def _speech_local_verdict(heard, previous, following, overlapping=(), *, english=False):
    """'not_speech' for what needs no AI, else ''."""
    compact = _norm(heard)
    if _overlap_contains(heard, overlapping):
        return 'covered', '重听内容已有字幕'
    if not compact:
        return 'not_speech', '另一个模型也没听到字'
    if (not english and compact in PHANTOM_ENGLISH
            or any(_norm(word) and _norm(word) in compact and len(compact) <= len(_norm(word)) + 4 for word in HALLUCINATIONS)):
        return 'not_speech', '只听到识别器常见的幻觉字（像「谢谢观看」）'
    if len(compact) >= 4 and len(set(compact)) <= 2:
        return 'not_speech', '只是同一个字一直重复'
    for near in (previous, following):
        if near is not None and len(compact) >= 2 and compact in _norm(near.text):
            return 'not_speech', '和旁边那条字幕重复，已经有字了'
    return '', ''


def _fix_speech(runner, category, result):
    from ..projects.studio_project import StudioCue
    from ..recognition.speech_coverage import KEY
    from ..recognition.speech_recovery_project import audio_version, merge_project_range, overlapping_cues
    project, settings = runner.project, runner.plan.settings
    name = runner.models.get('speech', '')
    rows = runner.open_rows
    if not rows:
        result.leave(category.count, '已有字幕覆盖，跳过补录')
        return
    state = project.generation_metadata.get(KEY) or {}
    version = audio_version(project, state) if state else ''
    pieces, quiet = {}, {}
    for row in rows:
        pieces.setdefault(row['id'], []).append(row)

    def settle(row, reason):
        """Nothing to add here. The gap leaves the list once every open piece of it says so."""
        quiet.setdefault(row['id'], []).append(reason)
        if len(quiet[row['id']]) < len(pieces[row['id']]):
            return
        decisions = state.setdefault('decisions', {})
        previous = copy.deepcopy(decisions.get(row['id']))
        reason = quiet[row['id']][0]
        decisions[row['id']] = dict(status='non_speech', audio_version=version, source_identity=state.get('identity'),
                                    start=row['start'], end=row['end'], decided_by=DECISION_SOURCE, reason=reason)
        project.generation_metadata[KEY] = state
        result.changes.append(Change(uuid.uuid4().hex[:12], 'speech', [], [], int(pieces[row['id']][0]['timeline_start_ms']),
                                     '不用补：' + reason,
                                     _meta('speech_decision', row['id'], previous, decisions[row['id']])))
        result.fixed += len(pieces[row['id']])

    from ..subtitle_rules.language_rules import project_language
    english = project_language(project) == 'en'
    ask, items = [], []
    for row in rows:
        key = _gap_key(row)
        heard = runner.heard_text(key)
        if heard is None:
            if key in runner.unheard:
                result.leave(1, '再听一次没成功：' + runner.unheard[key][:70])
            elif runner.heard_reason:
                result.leave(1, runner.heard_reason)
            elif key in runner.heard:
                runner.leave_seen(result, 'speech', row, '复听没有返回可核对的结果，保留待试听')
            else:
                result.leave(1, f'超过一次最多重听 {int(SPEECH_AUDIO_LIMIT // 60)} 分钟，先做了前面的')
            continue
        previous, following = _neighbours(project, row['timeline_start_ms'], row['timeline_end_ms'])
        overlapping = overlapping_cues(project.cues, row['context_start_ms'], row['context_end_ms'])
        verdict, reason = _speech_local_verdict(heard, previous, following, overlapping, english=english)
        if verdict:
            settle(row, reason)
            continue
        ask.append((row, heard, previous, following, overlapping))
        items.append(dict(id=f's{len(items)}', heard=heard, before=previous.text if previous else '',
                          after=following.text if following else '', overlapping=[c.text for c in overlapping]))
    if items and not text_ai_ready(settings, 'polish'):
        result.leave(len(items), '听到了字，但没设置文字 AI，没法判断是不是台词')
        ask, items = [], []
    answers, failed = runner.ask_all('speech', SPEECH_SYSTEM, items, SPEECH_BATCH, '判断是不是台词')
    from ..timeline.studio_caption_timeline import locked_caption_speakers
    inserted, locked = {}, locked_caption_speakers(project)
    for item, (row, text, previous, following, overlap) in zip(items, ask):
        if item['id'] in failed:
            result.leave(1, 'AI 这一批没回好：' + failed[item['id']])
            continue
        answer = answers.get(item['id']) or {}
        verdict = str(answer.get('verdict') or 'unsure')
        if verdict == 'speech':
            alike = {(at['timeline_start_ms'], at['timeline_end_ms']) for at, other, *_rest in ask
                     if _words(other) == _words(text)}
            if len(alike) > 2 and len(_words(text)) > 5:      # a shout may come back, a sentence does not
                runner.leave_seen(result, 'speech', row, '好几处都听成同一句话，不像真的台词，留给你听')
                continue
            if _too_much(text, row['timeline_end_ms'] - row['timeline_start_ms'] + 2 * SPEECH_PAD_MS):
                runner.leave_seen(result, 'speech', row, '这么短的声音说不完听到的那些字，留给你听')
                continue
        if verdict == 'not_speech':
            settle(row, str(answer.get('reason') or 'AI 判断不是台词')[:60])
            continue
        if verdict != 'speech':
            runner.leave_seen(result, 'speech', row, 'AI 也拿不准是不是人声，留给你听')
            continue
        final = _in_style(_said(answer) or text, project, settings)
        # Only a repeat or made-up words may go from what was heard; nothing is ever added.
        if not _trimmed(final, text):
            final = text
        low = max(int(row['timeline_start_ms']), (previous.end_ms + GAP_MS) if previous else 0)
        high = min(int(row['timeline_end_ms']), (following.start_ms - GAP_MS) if following else 10 ** 12)
        if not _norm(final) or _overlap_contains(final, overlap):
            settle(row, '重听内容已有字幕')
            continue
        if high - low < 300:
            runner.leave_seen(result, 'speech', row, '这段夹在两条字幕之间太窄，放不下新字幕')
            continue
        neighbour = previous or following
        if neighbour is not None and neighbour.speaker_id in locked:
            runner.leave_seen(result, 'speech', row, KEPT)
            continue
        cue = StudioCue(id='ai-' + uuid.uuid4().hex[:10], start_ms=low, end_ms=high, text=final,
                        speaker_id=neighbour.speaker_id if neighbour else (project.speakers[0].id if project.speakers else 'S00'),
                        style_id=neighbour.style_id if neighbour else 'default', original_text=final)
        cue.validate()
        if any(other.start_ms < cue.end_ms and cue.start_ms < other.end_ms for other in project.cues):
            result.leave(1, '已有字幕覆盖，跳过补录')
            continue
        project.cues.append(cue)
        inserted.setdefault(row['id'], []).append(cue)
        result.fixed += 1
    if inserted:
        _sort(project)
        from types import SimpleNamespace
        gaps = lambda: {gap['id']: copy.deepcopy(gap) for gap in (project.generation_metadata.get(KEY) or {}).get('gaps', [])}
        # Clips on either side of an occupied interval resolve one receipt.
        # Undo their captions and coverage together.
        for cues in inserted.values():
            before = gaps()
            merge_project_range(project, SimpleNamespace(cues=cues, inserted_ids=[c.id for c in cues]))
            paths = [dict(where='speech_gap', id=key, before=before[key], after=value)
                     for key, value in gaps().items() if value != before[key]]
            runner.change(result, 'speech', [], [_cue_row(c) for c in cues],
                          note=f'AI 补录（{name} 听到）', meta={'paths': paths})
    # A piece that was quiet beside one that was not: the gap itself stays open.
    for key, reasons in quiet.items():
        if len(reasons) < len(pieces[key]):
            result.leave(len(reasons), reasons[0])
    runner.emit('speech', len(rows), len(rows))


def _default_transcribe(clip, regions, backend):
    from ..recognition.asr import transcribe_qwen_reference
    return transcribe_qwen_reference(clip, regions, None, backend_override=backend)


def _default_refine(cues, project, cancelled):
    from ..subtitle_rules.sentence_refine import refine_cues_with_llm
    return refine_cues_with_llm(cues, project=project, runtime_settings=_settings(), cancel_check=cancelled,
                                boundary_only=True, batch_size=40, max_attempts=2)


def _default_stage_execute(project, report, unit, cancelled):
    from .stage_retry import execute_unit

    return execute_unit(project, report, None, unit, _Stop(cancelled))


def run_repair(plan, selected, *, cancelled=lambda: False, progress=None, ask=None, transcribe=None,
               refine=None, stage_execute=None, ffmpeg=None):
    """Fix the chosen kinds on a copy of the saved project. Raises RepairCancelled."""
    from ..projects.studio_project import load_project
    started, clock = datetime.now().isoformat(timespec='seconds'), time.monotonic()
    if file_identity(plan.project_path) != plan.file_identity:
        raise ValueError('工程在你打开兔白之后被改过；请关掉再点一次「交给兔白」')
    project = load_project(plan.project_path)
    if project.generation_metadata.get('translations'):
        # An old project notes which wording was translated only now: a changed line then says so.
        from ..subtitle_rules.subtitle_translation import migrate
        migrate(project)
    runner = _Runner(plan, project, cancelled=cancelled, progress=progress, ask=ask or _default_ask,
                     transcribe=transcribe or _default_transcribe, refine=refine or _default_refine,
                     stage_execute=stage_execute or _default_stage_execute, ffmpeg=ffmpeg or _default_ffmpeg())
    results = {item.key: CategoryResult(item.key, total=item.count) for item in plan.categories}
    _hear(runner, [item for item in plan.categories if item.automatic and item.key in selected])
    for category in sorted(plan.categories, key=lambda item: RUN_ORDER.index(item.key)):
        result = results[category.key]
        if not category.rows:
            result.status = 'skipped'      # everything here was tried before
            continue
        if category.key in MANUAL:
            result.status = 'skipped'
            result.leave(category.count, '说话人是谁要你来定' if category.key == 'speaker' else '兔白不会改这类，留给你')
            continue
        if category.key not in selected:
            result.status = 'skipped'
            result.leave(category.count, '这次你没让兔白处理这类')
            continue
        if category.blocked:
            result.status = 'skipped'
            result.leave(category.count, category.blocked)
            continue
        result.status = 'running'
        runner.emit(category.key, 0, category.count, '开始')
        try:
            if category.key == 'stage':
                _fix_stage(runner, category, result)
            elif category.key == 'speech':
                _fix_speech(runner, category, result)
            elif category.key == 'boundary':
                _fix_boundary(runner, category, result)
            elif category.key in LOCAL:
                _fix_timing(runner, category, result, fast=category.key == 'fast')
            elif category.key == 'text':
                _fix_text(runner, category, result)
            elif category.key == 'rejected':
                _fix_rejected(runner, category, result)
        except RepairCancelled:
            raise
        except Exception as exc:  # noqa: BLE001 - one kind failing keeps the others
            runner.check()
            result.status = 'failed'
            result.error = _short(exc)
            result.fixed = max(result.fixed, min(len(result.changes), category.count))
            done = result.fixed + result.left
            result.leave(max(0, category.count - done), '这一类出错停下了：' + result.error)
            continue
        handled = result.fixed + result.left
        if handled < category.count:
            result.leave(category.count - handled, '没有处理到')
        result.status = 'done' if not result.left else 'partial'
    runner.check()
    for cue in project.cues:
        cue.validate()
    return RepairResult(project, results, set(filter(None, runner.resolved)), runner.requests,
                        started, time.monotonic() - clock, runner.models, runner.seen)


# ---------------------------------------------------------------- saving

def backup_root():
    from ..projects.studio_project import studio_data_root
    return studio_data_root() / 'ai-repair'


def _resolve_decisions(project, report, issue_ids):
    """The issues 兔白 checked and kept stay off the list for this exact caption state."""
    from ..recognition.current_review import DECISIONS_KEY, current_review
    if not issue_ids:
        return
    decisions = project.studio_state.setdefault(DECISIONS_KEY, {})
    for row in current_review(project, report).get('items') or ():
        if row.get('issue_id') in issue_ids:
            decisions[row['issue_id']] = dict(status='resolved', input_version=row['input_version'],
                                              decided_by=DECISION_SOURCE, at=datetime.now().isoformat(timespec='seconds'))


def _write_atomic(path, data):
    target = Path(path)
    temporary = target.with_name(target.name + f'.{uuid.uuid4().hex[:6]}.tmp')
    try:
        temporary.write_bytes(data)
        os.replace(temporary, target)
    except OSError:
        temporary.unlink(missing_ok=True)
        raise


def _remember_seen(project, plan, seen):
    """What was tried and stays open, with the state each item is saved in."""
    from ..recognition.current_review import current_review
    if not seen:
        return
    engine = engine_of(plan.settings)
    kept = project.studio_state.get(SEEN_KEY) or {}
    items = dict(kept.get('items') or {}) if kept.get('engine') == engine else {}
    versions = {'issue:' + str(row.get('issue_id')): str(row.get('input_version') or '')
                for row in current_review(project, plan.report).get('items') or ()}
    items.update((key, versions.get(key, state)) for key, state in seen.items())
    project.studio_state[SEEN_KEY] = dict(engine=engine, items=items)


def commit_repair(plan, result):
    """Back up the original bytes, then save the repaired copy. Returns the record.

    2026-12-24: written at once again, as the user decided on 2026-11-21 (D2): every
    change is listed, can be undone on its own, and the whole run can be taken back."""
    from ..projects.recognition_evidence_store import publish_staged
    from ..projects.studio_project import PROJECT_SUFFIX, save_project
    from ..storage.atomic_files import replace_atomic
    path = Path(plan.project_path)
    original = path.read_bytes()
    if dict(size=len(original), sha256=hashlib.sha256(original).hexdigest()) != plan.file_identity:
        raise ValueError('兔白处理期间工程被改过，结果没有写入；可以再交给兔白一次')
    project = result.project
    _resolve_decisions(project, plan.report, result.resolved_issue_ids)
    _remember_seen(project, plan, result.seen)
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
    folder = backup_root() / str(project.project_id) / (stamp + '-' + uuid.uuid4().hex)
    folder.mkdir(parents=True)
    backup = folder / ('before' + PROJECT_SUFFIX)
    backup.write_bytes(original)
    record = dict(version=1, at=result.started_at, project_path=str(path), project_id=str(project.project_id),
                  backup=str(backup), backup_sha256=plan.file_identity['sha256'], backup_size=plan.file_identity['size'],
                  requests=result.requests, elapsed_seconds=round(result.elapsed, 1), models=result.models,
                  categories={key: dict(total=item.total, fixed=item.fixed, left=item.left, status=item.status,
                                        error=item.error, reasons=[list(r) for r in item.reasons])
                              for key, item in result.categories.items()},
                  changes=[asdict(change) for change in result.changes])
    project.generation_metadata[RECORD_KEY] = dict(record=str(folder / 'record.json'), at=result.started_at,
        fixed=result.fixed, left=result.left, changes=len(result.changes))
    # Prepare the exact bytes and the matching undo record before publishing
    # a project that points at that record. The rename stays on one volume.
    try:
        with tempfile.TemporaryDirectory(prefix='.ai-repair-', dir=path.parent) as staging:
            from ..projects.durable_proposal import checkpoint_source,save_detached
            staged = (save_detached(project,path,Path(staging)/path.name)
                      if checkpoint_source(path,project) else save_project(project, Path(staging) / path.name))
            record['saved_sha256'] = file_identity(staged)['sha256']
            _write_record(folder / 'record.json', record)
            if file_identity(path) != plan.file_identity:
                raise ValueError('兔白保存前工程被改过，结果没有写入')
            publish_staged(staging, path)     # first: the project refers to these files
            from ..projects import before_upgrade
            before_upgrade.keep(path)
            replace_atomic(staged, path)
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)       # it can be tried again
        raise
    _log('completion.ai_repair.saved', project, record)
    # The page keeps this return value when an immediate read-back is
    # unavailable. Give it the same undo handle as read_record, in memory only.
    record['_path'] = str(folder / 'record.json')
    return record


def _write_record(path, record):
    _write_atomic(path, json.dumps(record, ensure_ascii=False, indent=1).encode('utf-8'))


def _log(event, project, record):
    try:
        from ..diagnostics.event_log import emit
        emit(event, project_id=str(project.project_id), fixed=sum(c['fixed'] for c in record['categories'].values()),
             left=sum(c['left'] for c in record['categories'].values()), changes=len(record['changes']),
             requests=record.get('requests', 0), record=str(record.get('backup', '')))
    except Exception:  # noqa: BLE001 - logging never blocks the result
        pass


def read_record(project_path, project=None):
    """The latest 兔白处理 record of this project file, if its backup still exists."""
    from ..projects.studio_project import load_project
    try:
        project = project if project is not None else load_project(project_path)
    except (OSError, ValueError, TypeError):
        return None
    pointer = project.generation_metadata.get(RECORD_KEY) or {}
    path = Path(str(pointer.get('record') or ''))
    try:
        record = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    if Path(record.get('project_path') or '') != Path(project_path) or not Path(record.get('backup') or '').is_file():
        return None
    record['_path'] = str(path)
    return record


def result_of(record):
    """A finished run read back from its record: the list and the way back outlive the window and the program."""
    kinds = {key: CategoryResult(key, int(row.get('total') or 0), int(row.get('fixed') or 0), int(row.get('left') or 0),
                                 [tuple(reason) for reason in row.get('reasons') or ()], [],
                                 str(row.get('status') or 'done'), str(row.get('error') or ''))
             for key, row in (record.get('categories') or {}).items() if key in CATEGORIES}
    for row in record.get('changes') or ():
        if row.get('category') in kinds:
            kinds[row['category']].changes.append(Change(**row))
    return RepairResult(None, kinds, requests=int(record.get('requests') or 0), started_at=str(record.get('at') or ''),
                        elapsed=float(record.get('elapsed_seconds') or 0), models=record.get('models') or {})


def edited_since(record):
    """Was the project file changed after the last 兔白 save (by Studio, proofreading…)?"""
    try:
        return (record.get('later_edits', False)
                or file_identity(record['project_path'])['sha256'] != record.get('saved_sha256'))
    except OSError:
        return True


def changed_since(plan):
    """Was the project file written after this plan was made?"""
    try:
        return file_identity(plan.project_path) != plan.file_identity
    except OSError:
        return False


def restore_before_repair(record):
    """Put back exactly the bytes that were there before 兔白处理."""
    record_path = record['_path']
    data = Path(record['backup']).read_bytes()
    if hashlib.sha256(data).hexdigest() != record['backup_sha256']:
        raise ValueError('备份文件对不上，没有还原')
    # A receipt write can fail independently of the project drive. Do it
    # first so a failure cannot silently replace the file being edited.
    current = file_identity(record['project_path'])
    previous = Path(record_path).read_bytes()
    stamp = datetime.now().isoformat(timespec='seconds')
    public = {k: v for k, v in record.items() if not k.startswith('_')}
    _write_record(record_path, dict(public, restored_at=stamp))
    try:
        if file_identity(record['project_path']) != current:
            raise ValueError('还原期间工程已改变，未覆盖')
        _write_atomic(record['project_path'], data)
    except (OSError, ValueError):
        _write_atomic(record_path, previous)
        raise
    record['restored_at'] = stamp


def _swap(project, remove, insert):
    current = {cue.id: cue for cue in project.cues}
    for row in remove:
        cue = current.get(row['id'])
        if cue is None or _cue_row(cue) != row:
            return False
    if any(row['id'] in current and row['id'] not in {r['id'] for r in remove} for row in insert):
        return False
    from ..projects.studio_project import StudioCue
    removed = {row['id'] for row in remove}
    project.cues = [cue for cue in project.cues if cue.id not in removed]
    for row in insert:
        cue = StudioCue(**row)
        cue.validate()
        project.cues.append(cue)
    _sort(project)
    return True


def set_change_undone(record, change_id, undone):
    """撤回这条 / 改回兔白的 for one change; False when the captions were edited since."""
    from ..projects.studio_project import load_project, save_project
    change = next((row for row in record['changes'] if row['change_id'] == change_id), None)
    if change is None or bool(change.get('undone')) == bool(undone):
        return False
    path, record_path = record['project_path'], record['_path']
    original = Path(path).read_bytes()
    before_save = dict(size=len(original), sha256=hashlib.sha256(original).hexdigest())
    project = load_project(path)
    remove, insert = (change['after'], change['before']) if undone else (change['before'], change['after'])
    paths = (change.get('meta') or {}).get('paths', ())
    if _translated_since(project, paths, 'after' if undone else 'before'):
        return False
    if (remove or insert) and not _swap(project, remove, insert):
        return False
    for row in paths:
        _meta_set(project, row['where'], row['id'], row['before'] if undone else row['after'])
    if file_identity(path) != before_save:
        return False
    noted = {key: record.get(key) for key in ('later_edits', 'saved_sha256')}
    save_project(project, path)
    change['undone'] = bool(undone)
    record['later_edits'] = bool(noted['later_edits']) or before_save['sha256'] != noted['saved_sha256']
    record['saved_sha256'] = file_identity(path)['sha256']
    try:
        _write_record(record_path, {k: v for k, v in record.items() if not k.startswith('_')})
    except OSError:
        # The list would go on offering what is already undone.
        change['undone'] = not undone
        record.update(noted)
        _write_atomic(path, original)
        raise
    return True


def changed_again(record, change_id):
    """The latest change of hers that touched the same captions after this one and still stands."""
    rows = record['changes']
    index = next((at for at, row in enumerate(rows) if row['change_id'] == change_id), len(rows))
    ids = lambda row: {cue['id'] for cue in (*row['before'], *row['after'])}
    mine = ids(rows[index]) if index < len(rows) else set()
    return next((row for row in reversed(rows[index + 1:]) if not row.get('undone') and ids(row) & mine), None)
