"""智能听校的待听清单：把工程里已有的各种提示，整理成一处一条、排好先后的清单。

来源只读，不改工程：句边字核对留下的清单（``speech_coverage['final_words']``）、识别
时程序已经去掉或移走的字（证据行的 ``recording_edit``）、还没补上的语音缺口、已经算好
的问题清单里和文字、断句有关的行、词级时间的异常、相邻两句首尾重复的字。同一句里声音
范围重叠的几条提示并成一条。

一条清单项是一个可以直接存成 JSON 的字典，字段见 ``docs/architecture/listen-check.md``。
用户的决定存在 ``studio_state['current_issue_decisions']`` 里，键就是清单项的 id；
这里只读它来算状态，不写。本模块不引入 Qt，也不启动任何检查或模型。
"""
from __future__ import annotations

import hashlib
import re
import time
from bisect import bisect_left, bisect_right

KINDS = ('extra_tail', 'extra_head', 'extra_inside', 'repeated', 'speech_gap', 'model_dispute', 'suspect_word',
         'wrong_owner', 'line_break', 'word_timing', 'low_support', 'non_speech', 'language_mismatch')
GROUPS = ('extra', 'missing', 'break', 'dispute', 'other')
FILTERS = (('top', '最值得确认'), ('extra', '疑似多字'), ('missing', '疑似漏字'), ('break', '断句异常'),
           ('dispute', '多模型争议'), ('done', '已处理'), ('open', '尚未处理'), ('skipped', '已跳过'),
           ('learned', '已学习'), ('unlearned', '不参与学习'))
DECISIONS = 'current_issue_decisions'       # subtitle_rules.current_issues.DECISIONS

_GROUP = {'extra_tail': 'extra', 'extra_head': 'extra', 'extra_inside': 'extra', 'repeated': 'extra',
          'speech_gap': 'missing', 'wrong_owner': 'break', 'line_break': 'break',
          'model_dispute': 'dispute', 'suspect_word': 'dispute',
          'word_timing': 'other', 'low_support': 'other', 'non_speech': 'other', 'language_mismatch': 'other'}
_LABELS = {'extra_tail': '句尾多字', 'extra_head': '句首多字', 'extra_inside': '句中多字', 'repeated': '重复的字',
           'speech_gap': '疑似漏字', 'model_dispute': '多模型争议', 'suspect_word': '疑似错字',
           'wrong_owner': '归错了句', 'line_break': '断句异常', 'word_timing': '字的时间异常',
           'low_support': '证据不足', 'non_speech': '可能不是人声', 'language_mismatch': '语种不符'}
_WHERE = {'tail': '句尾', 'head': '句首', 'inside': '停顿旁'}
# One template per reason code. No free prose, no percentage.
_REASONS = {
    'program_removed': '程序已去掉{where}的「{word}」：逐帧声音里没有这个字',
    'program_moved': '程序已把「{word}」移到下一句开头：声音在下一句',
    'program_deduped': '程序已去掉重复的「{word}」',
    'other_sentence': '{where}的「{word}」是另一句话的开头，已单独成句',
    'not_heard': '{where}的「{word}」只有主识别写了，本地识别没有听到',
    'weak_support': '{where}的「{word}」证据还不够，原文已保留',
    'heard_later': '「{word}」的声音在下一句开头',
    'repeated_next': '{where}的「{word}」和下一句开头重复',
    'repeated_boundary': '句尾的「{word}」和下一句开头重复',
    'duplicate_line': '这一句和相邻一句重复',
    'gap_heard': '这段没有字幕，本地识别听到「{heard}」',
    'gap_voice': '这段有人声，没有字幕',
    'models_differ': '几个模型在这一句写得不一样',
    'suspect_word': '「{word}」可能识别错了',
    'suspect_line': '这一句里有字可能识别错了',
    'term_mismatch': '「{word}」和词库的写法不同',
    'line_break': '这一句的断句可能不对',
    'source_clock_shift': '字幕起点比原词{direction} {amount} 毫秒，终点也向同一方向偏移。请对照原音。',
    'speaker_overlap': '同一说话人的相邻字幕重叠 {amount} 毫秒。请听两句接缝。',
    'unverified_window': 'FireRed 的词时未能核实。已保留原句，请按原音检查起止位置。',
    'overlapping_window': 'FireRed 在重叠范围听到「{reading}」，字时未能对齐。请核对原音。',
    'unmatched_window': '分窗复听多出「{reading}」，主稿无对应句。请定位原音。',
    'ambiguous_speaker_clock': '两位说话人同时出声，无法确定字时归属。请分别听校。',
    'cif_recheck': 'Paraformer 字时与原声或文字无法逐一核对。原文已保留，请听原声确认时间。',
    'cif_discontinuity': 'Paraformer 原字时跨越多段长停顿，字幕可能提前结束。请定位并对照前后句原音。',
    'word_overlong': '「{word}」一个字占了 {seconds} 秒',
    'word_too_short': '「{word}」只有 {seconds} 秒，短得不像读出来的',
    'one_char_row': '「{word}」单独成一行，紧贴上一句结尾',
    'low_support': '「{word}」证据不足',
    'non_speech': '「{word}」这里可能不是人声',
    'language_mismatch': '这一句可能不是所选语种',
    'decided_earlier': '这一处已经处理过，原来的提示已不在',
    'listen': '需要听一下确认',
}
_PROGRAM = frozenset(('remove', 'move', 'dedupe'))
_REMOVING = frozenset(('confirm_extra',))
_TIER_BASE = {1: 500.0, 2: 400.0, 3: 300.0, 4: 200.0, 5: 100.0}
_DECIDED_PENALTY = 1000.0
_ISSUE_KINDS = {
    'model_disagreement': ('model_dispute', 'models_differ'),
    'local_model_correction': ('model_dispute', 'models_differ'),
    'terminology_model_conflict': ('model_dispute', 'models_differ'),
    'current_projection_difference': ('model_dispute', 'models_differ'),
    'suspected_word': ('suspect_word', 'suspect_line'),
    'terminology_mismatch': ('suspect_word', 'term_mismatch'),
    'segmentation_difference': ('line_break', 'line_break'),
    'segmentation_semantic': ('line_break', 'line_break'),
    'segmentation_fallback': ('line_break', 'line_break'),
    'merge_fragment': ('line_break', 'line_break'),
    'consecutive_duplicate': ('repeated', 'duplicate_line'),
    'language_mismatch': ('language_mismatch', 'language_mismatch'),
}
_KIND_ORDER = {kind: index for index, kind in enumerate(KINDS)}
_GROUP_KEYS = frozenset(('extra', 'missing', 'break', 'dispute'))
_CJK = re.compile(r'[\u3400-\u9fff\uf900-\ufaff]')
_ID = re.compile(r'^listen:([a-z_]+):(.*):(-?\d+):(.*)$', re.S)
OVERLONG_S = 1.2
TOO_SHORT_S = 0.07
GLUED_S = 0.05
BOUNDARY_GAP_MS = 1500


def item_id(kind, cue_id, source_start_s, suspect):
    """'listen:<kind>:<cue_id>:<source_start_ms>:<suspect text>'; the same after reopening the project."""
    return f"listen:{kind}:{'' if cue_id is None else cue_id}:{round(float(source_start_s or 0)*1000)}:{suspect or ''}"


def text_version(text):
    """The decision record's ``cue_text_sha1``."""
    return hashlib.sha1(str(text or '').encode('utf-8')).hexdigest()


def kind_label(kind):
    return _LABELS.get(kind, '需要确认')


def reason_text(item):
    """One short sentence for the row, said through its template (a ``Worded``, so pages can translate it)."""
    from ..recognition.worded import Worded
    reason = item.get('reason') or {}
    template = _REASONS.get(reason.get('code')) or _REASONS['listen']
    values = dict(reason.get('params') or {})
    if 'where' in values:
        values['where'] = Worded(_WHERE.get(values['where'], '句中'))
    try:
        return Worded(template, values) if values else Worded(template)
    except (KeyError, IndexError):
        return Worded(_REASONS['listen'])


def context(project):
    """What the learning side wants to know about the recording (SPEC section 5); only values that exist."""
    from ..projects.document_read import read_value
    get = lambda key: read_value(project, 'generation_metadata', key, None)
    models = get('models') or {}
    api = models.get('primary_asr_backend') == 'api'
    language = get('language')
    if isinstance(language, dict):
        language = language.get('code') or language.get('language')
    result = dict(project_id=str(getattr(project, 'project_id', '') or ''), media_identity=get('media_identity') or None,
                  language=str(language or ''),
                  primary_model=str((models.get('qwen_asr_api_model') if api else models.get('primary_asr_backend')) or ''),
                  glossary_ids=list(getattr(project, 'glossary_ids', ()) or ()))
    from ..glossary import listen_learning
    options = listen_learning.settings()
    if options['enabled'] and options['use_streamer']:
        name = listen_learning.project_streamer(result['project_id'])
        if name:
            result['streamer'] = name
    version = models.get('primary_asr_version') or models.get('qwen_asr_api_version')
    if version:
        result['primary_version'] = str(version)
    lanes = _audio_lanes(project, result['media_identity'], get)
    if lanes:
        result['audio_lanes'] = lanes
    return result


def _audio_lanes(project, primary, get):
    """{track id: {stream, media_identity when the track is another file}} of captions recognised track by track."""
    from os.path import normcase
    sources = (getattr(project, 'studio_state', None) or {}).get('speaker_audio_sources')
    path, lanes = normcase(str((primary or {}).get('path') or '')), {}
    for row in sources.values() if isinstance(sources, dict) else ():
        if not isinstance(row, dict) or not row.get('lane_id') or row.get('ordinal') is None:
            continue
        lane = lanes[str(row['lane_id'])] = dict(stream=int(row['ordinal']))
        source = normcase(str(row.get('source_path') or ''))
        if source and path and source != path:
            lane['media_identity'] = next((dict(known) for name, known in (get('input_source_identities') or {}).items()
                                           if normcase(str(name)) == source and isinstance(known, dict)), None)
    return lanes


def _content(text):
    return ''.join(c for c in str(text or '') if c.isalnum())


def _state_of(value):
    return value.get('state') if isinstance(value, dict) else value


def _locate(text, locator, insert):
    """[start, end) of the suspect characters in ``text``; an empty range where a removed word would go; or None."""
    if not locator or not locator[1]:
        return None
    mode, word = locator[0], locator[1]
    size = len(word)
    if mode == 'issue':
        start, end = locator[2], locator[3]
        if text[start:end] == word:
            return [start, end]
        found = text.find(word)
        return [found, found+size] if found >= 0 else None
    places = [i for i, c in enumerate(text) if c.isalnum()]
    after = locator[4] if len(locator) > 4 else None
    untouched = insert and after is not None and _content(text) == after
    # A word the program removed, with the line it left on record: the line is still that line (the
    # word goes back here), or it is that line with the word back in its place. Any other line no
    # longer says where the word was, and a like character at the edge is not taken for it.
    known = insert and after is not None
    if insert and after is None and mode in ('tail', 'head', 'nth'):
        # Nothing on record says what this caption's line was once the word was out. A like character
        # at the edge may be a real one, and the edge may not be where the word stood: no place.
        return None
    if mode == 'at':
        offset = locator[2]
        at = places[offset] if 0 <= offset < len(places) else None
        if at is not None and text[at:at+size] == word:
            return [at, at+size]
        hits = [m.start() for m in re.finditer(re.escape(word), text)]
        return [hits[0], hits[0]+size] if len(hits) == 1 else None
    if mode == 'tail':
        end = places[-1]+1 if places else 0
        if known:
            if untouched:
                return [end, end]
            return [end-size, end] if _content(text) == after+word and text[end-size:end] == word else None
        if end >= size and text[end-size:end] == word:
            return [end-size, end]
        return [end, end] if insert else None
    if mode == 'head':
        start = places[0] if places else 0
        if known:
            if untouched:
                return [start, start]
            return [start, start+size] if _content(text) == word+after and text[start:start+size] == word else None
        if text[start:start+size] == word:
            return [start, start+size]
        return [start, start] if insert else None
    if mode == 'nth':
        count, offset = locator[2], locator[3]
        found = -1
        for _ in range(count+1):
            found = text.find(word, found+1)
            if found < 0:
                break
        if insert:
            at = (places[offset] if offset is not None and offset < len(places) else places[-1]+1 if places else 0)
            if known:
                if untouched:
                    return [at, at]
                back = offset is not None and _content(text) == after[:offset]+word+after[offset:]
                return [found, found+size] if back and found == at else None
            if found >= 0 and (offset is None or found == at):
                return [found, found+size]
            return [at, at]
        return [found, found+size] if found >= 0 else None
    if mode == 'near':
        # Only a rough time is known: the place is told when the word stands once in the line. With
        # two copies there is no saying which one was heard, so none is marked.
        hits = [m.start() for m in re.finditer(re.escape(word), text)]
        return [hits[0], hits[0]+size] if len(hits) == 1 else None
    return None


class _Cue:
    __slots__ = ('index', 'id', 'text', 'start_ms', 'end_ms', 'speaker', 'refs', 'low', 'high', 'clock', 'shift', 'begun')


def _own_clock(row, receipt):
    """Milliseconds to add to this caption's evidence times to get project time, when its evidence
    rows are NOT on the clock of the receipt's source times; else None.

    A stretch that was recognised again on its own keeps its evidence on the clock of that stretch
    (it starts at zero), while the receipt's source times are project time. Such results name their
    evidence ``range-...``; one without that name is known by lying well before its own source times."""
    offset = receipt.get('evidence_clock_offset_ms')
    try:
        offset, begins = int(offset), int(receipt.get('source_start_ms') or 0)
    except (TypeError, ValueError):
        return None
    if any(str(ref).startswith('range-') for ref in row.refs) or row.start_ms - offset < begins - 500:
        return offset if offset else None
    return None


def _runs(row):
    """The stretch recognitions this caption's evidence names (``range-<task>:segment:3``), else itself."""
    return {str(ref).split(':', 1)[0] for ref in row.refs if str(ref).startswith('range-')} or {row.id}


class _Draft:
    """One warning before merging."""
    __slots__ = ('kind', 'cue', 'low', 'high', 'word', 'locator', 'suggestion', 'reason', 'evidence', 'tier',
                 'source', 'whole', 'time_ms', 'key', 'merged', 'sources', 'clock', 'estimated')

    def __init__(self, kind, cue, low, high, word, locator, suggestion, reason, evidence, tier, source,
                 whole=False, time_ms=None, key=None, clock=None, estimated=False):
        self.kind, self.cue, self.low, self.high, self.word = kind, cue, float(low), float(high), word or ''
        self.locator, self.suggestion, self.reason, self.evidence = locator, suggestion, reason, evidence
        self.tier, self.source, self.whole, self.time_ms, self.key = tier, source, whole, time_ms, key
        self.merged, self.sources, self.clock, self.estimated = [kind], [source], clock, estimated


class _Builder:
    def __init__(self, project):
        from ..projects.document_read import read_cues, read_value
        self.project = project
        self.meta = lambda key, default=None: read_value(project, 'generation_metadata', key, default)
        self.state = lambda key, default=None: read_value(project, 'studio_state', key, default)
        settings = getattr(project, 'render_settings', None) or {}
        self.timeline_domain = settings.get('_cue_domain') == 'timeline'
        instances = ((self.state('caption_timeline') or {}).get('instances') or {}) if self.timeline_domain else {}
        rows = []
        for cue in read_cues(project):
            row = _Cue()
            row.id, row.text = str(cue.id), str(cue.text or '')
            row.start_ms, row.end_ms = int(cue.start_ms), int(cue.end_ms)
            row.speaker, row.refs = str(getattr(cue, 'speaker_id', '') or ''), tuple(getattr(cue, 'evidence_refs', ()) or ())
            row.shift = row.begun = None
            if self.timeline_domain:
                receipt = instances.get(row.id)
                if isinstance(receipt, dict) and receipt.get('source_end_ms') is not None:
                    row.low, row.high, row.clock = receipt.get('source_start_ms', 0)/1000, receipt['source_end_ms']/1000, 'source'
                    offset = _own_clock(row, receipt)
                    if offset is not None:
                        # Inside the builder the caption stays on the clock of its evidence rows; an
                        # item of it leaves on project time (see item()).
                        row.low, row.high, row.shift = (row.start_ms-offset)/1000, (row.end_ms-offset)/1000, offset/1000
                        row.begun = int(receipt.get('source_start_ms') or 0)-(row.start_ms-offset)
                else:
                    row.low, row.high, row.clock = row.start_ms/1000, row.end_ms/1000, 'timeline'
            else:
                row.low, row.high, row.clock = row.start_ms/1000, row.end_ms/1000, 'source'
            rows.append(row)
        rows.sort(key=lambda r: (r.start_ms, r.end_ms))
        for index, row in enumerate(rows):
            row.index = index
        self.cues = rows
        self.by_id = {row.id: row for row in rows}
        # The edge-word list is on the clock of the recognition that wrote it: normally the main one, and
        # a caption with a clock of its own is never matched to that by time. A project that had no
        # check of its own keeps the one of the stretch it had recognised again; that list counts
        # from the start of the stretch and belongs to the captions of that stretch only.
        coverage = self.meta('speech_coverage')
        listed_from = round((coverage.get('input_offset_ms') or 0) if isinstance(coverage, dict) else 0)
        # Where a stretch began is its captions' own source time less their evidence time; an edit made
        # later moves the captions, not these two. One caption that proves it speaks for its whole run.
        begun = {run for row in rows if row.begun is not None and abs(row.begun-listed_from) <= 2 for run in _runs(row)}
        mine = ((lambda row: row.shift is not None and not begun.isdisjoint(_runs(row))) if listed_from
                else lambda row: row.shift is None)
        self.sourced = sorted((row for row in rows if row.clock == 'source' and mine(row)), key=lambda r: r.low)
        self.sourced_starts = [row.low for row in self.sourced]
        self.by_ref = {}
        for row in rows:
            for ref in row.refs:
                self.by_ref.setdefault(ref, []).append(row)
        self.drafts = []
        self._evidence = None
        self._sequence = False
        lanes = self.state('speaker_audio_sources') or {}
        self.lanes = lanes if isinstance(lanes, dict) else {}
        self.identity = self.meta('media_identity') or None
        self.captured_timeline = bool(self.meta('timeline_recognition'))

    # -- lookups ---------------------------------------------------------------------------------
    def evidence(self):
        if self._evidence is None:
            rows = getattr(self.project, 'asr_evidence', None) if self.by_ref else None
            self._evidence = rows if isinstance(rows, dict) or hasattr(rows, 'get') else {}
        return self._evidence

    def near(self, low, high, *, word='', where='', reach=1.5):
        """The caption a word at this evidence time belongs to: nearest in time, the one that holds it first."""
        at = bisect_right(self.sourced_starts, high+reach)
        best = None
        for row in reversed(self.sourced[max(0, at-12):at]):
            distance = max(0.0, row.low-high, low-row.high)
            if distance > reach:
                continue
            holds = 0 if word and word in row.text else 1
            # A removed first word lies just before its caption, a removed last word just after.
            side = (row.low >= low) if where == 'head' else (row.low <= low)
            rank = (holds if distance <= 0.05 else 1, round(distance, 2), 0 if side else 1, row.low)
            if best is None or rank < best[0]:
                best = (rank, row)
        return best[1] if best else None

    def time_ms(self, cue):
        if self.timeline_domain:
            return cue.start_ms
        if self._sequence is False:
            self._sequence = None
            try:
                from ..timeline.studio_edit_sequence import sequence_of
                sequence = sequence_of(self.project)
                if not sequence.is_identity():
                    self._sequence = sequence
            except Exception:
                self._sequence = None
        if self._sequence is None:
            return cue.start_ms
        from ..timeline.studio_sequence_mapper import source_to_timeline
        mapped = source_to_timeline(self._sequence, cue.start_ms)
        return int(mapped.timeline_ms) if mapped is not None else cue.start_ms

    def add(self, *args, **more):
        draft = _Draft(*args, **more)
        self.drafts.append(draft)
        return draft

    # -- sources ---------------------------------------------------------------------------------
    def words_of(self, row):
        """(words in seconds, removed starts, measured kind) of one evidence row."""
        from ..recognition.timing_review import interval_ms, recorded_words
        from ..recognition.word_timing_provenance import ESTIMATED_TIME, UNVERIFIED_TIME
        values, kind = recorded_words(row)
        if kind in (ESTIMATED_TIME, UNVERIFIED_TIME):
            return [], kind
        if not isinstance(values, (list, tuple)):
            return [], kind
        result = []
        for word in values:
            bounds = interval_ms(word)
            if bounds:
                result.append(dict(word, text=word.get('text') or word.get('word', ''),
                                   start=bounds[0]/1000, end=bounds[1]/1000))
        provider = (row.get('caption_arbitration') or {}).get('provider_source') or {}
        label = 'provider' if values is provider.get('valid_word_times') else 'stored'
        return result, label

    def row_evidence(self, cue, low=None, high=None):
        """Real readings for the detail fold; an absent key means unknown."""
        result = {}
        evidence = self.evidence()
        for ref in cue.refs if cue is not None else ():
            row = evidence.get(ref)
            if not isinstance(row, dict):
                continue
            arbitration = row.get('caption_arbitration') or {}
            source = arbitration.get('provider_source') or {}
            raw = source.get('raw_sentence_text') or row.get('text')
            if raw and 'primary' not in result:
                primary = dict(text=str(raw))
                if self._model:
                    primary['model'] = self._model
                if self._version:
                    primary['version'] = self._version
                basis = source.get('timestamp_source') or (arbitration.get('word_timing') or {}).get('basis')
                if basis:
                    primary['timing_source'] = str(basis)
                result['primary'] = primary
            reused = (row.get('primary_source') == 'paraformer-primary'
                      and (self.meta('models') or {}).get('firered_asr_backend') == 'paraformer')
            if row.get('firered_text') and 'firered' not in result and not reused:
                result['firered'] = dict(text=str(row['firered_text']))
            others = result.setdefault('others', [])
            for key, model in (('moss_text', 'moss'), ('qwen_asr_text', 'qwen_asr'), ('firered_llm_text', 'firered_llm'),
                               ('alternate_text', 'alternate')):
                text = str(row.get(key) or '')
                if text and text != str(raw or '') and not any(o['text'] == text for o in others):
                    others.append(dict(model=model, text=text))
            if low is not None and 'words' not in result:
                words, basis = self.words_of(row)
                close = [w for w in words if w.get('end', 0) >= low-1.0 and w.get('start', 0) <= high+1.0][:12]
                if close:
                    result['words'] = [dict(text=str(w.get('text', '')), start=w['start'], end=w['end'],
                                            timing_source=str(w.get('source') or basis)) for w in close]
        if not result.get('others'):
            result.pop('others', None)
        return result

    def from_final_words(self):
        coverage = self.meta('speech_coverage') or {}
        listed = coverage.get('final_words') if isinstance(coverage, dict) else None
        self.coverage = coverage if isinstance(coverage, dict) else {}
        self.edits = {}                                    # (start ms, word) -> draft, for the row pass
        for entry in listed or ():
            if not isinstance(entry, dict) or entry.get('start') is None:
                continue
            word = str(entry.get('suffix') or '')
            action = str(entry.get('action') or 'review')
            if not word or action == 'keep':
                continue
            low, high = float(entry['start']), float(entry.get('end', entry['start']))
            where = {'final_word': 'tail', 'first_word': 'head', 'edge_word': 'inside'}.get(str(entry.get('where') or ''), 'tail')
            cue = self.near(low, high, word=word if action == 'review' else '', where=where)
            if cue is None:
                continue
            sound = dict(entry.get('sound') or {})
            facts = dict(entry.get('facts') or {})
            states = {_state_of(entry.get('main')), _state_of(entry.get('recheck'))} - {None}
            signs = list(entry.get('signs') or ())
            against = (bool(facts.get('no_voice') or facts.get('no_onset')) or bool(states & {'silent', 'other'})
                       or (sound.get('gain') is not None and sound['gain'] < 0))
            kind = entry.get('kind') if entry.get('kind') in _KIND_ORDER else None
            if action in _PROGRAM:
                tier = 1
                code = {'remove': 'program_removed', 'move': 'program_moved', 'dedupe': 'program_deduped'}[action]
                kind = kind or ('wrong_owner' if action == 'move' else 'repeated' if action == 'dedupe'
                                else {'tail': 'extra_tail', 'head': 'extra_head', 'inside': 'extra_inside'}[where])
                suggestion = dict(action='move_next' if action == 'move' else 'remove', text=word)
            elif action == 'voice':
                tier, code = 2, 'other_sentence'
                kind, suggestion = kind or 'wrong_owner', dict(action='none', text=word)
            else:
                tier = 2 if against else 5
                later = 'later' in states
                repeated = 'next_starts_with_it' in signs or bool(entry.get('repeated'))
                code = 'heard_later' if later else 'repeated_next' if repeated else 'not_heard' if against else 'weak_support'
                kind = kind or ('wrong_owner' if later else 'repeated' if repeated
                                else {'tail': 'extra_tail', 'head': 'extra_head', 'inside': 'extra_inside'}[where])
                suggestion = dict(action='move_next' if later else 'remove', text=word)
                if kind in ('low_support', 'non_speech', 'language_mismatch'):
                    code = kind
            evidence = {key: value for key, value in entry.items()
                        if key not in ('start', 'end', 'text', 'suffix', 'action', 'sound', 'facts', 'kind')}
            evidence['action'] = action
            vad = {key: facts.pop(key) for key in ('voiced', 'room', 'no_voice') if key in facts}
            if vad:
                evidence['vad'] = vad
            sound.update(facts)
            if sound:
                evidence['sound'] = sound
            locator = self.word_locator(cue, word, low, where)
            if action in _PROGRAM and locator[0] in ('tail', 'head'):
                # The entry holds the row's text with the word still in it: the line the program left.
                line = _content(entry.get('text'))
                left = (line[:-len(word)] if where == 'tail' and line.endswith(word)
                        else line[len(word):] if where == 'head' and line.startswith(word) else '')
                locator = (locator[0], word, None, None, left or None)
            draft = self.add(kind, cue, low, max(high, low), word, locator, suggestion,
                             dict(code=code, params=dict(word=word, where=where)), evidence, tier, 'final_words')
            self.edits[(round(low*1000), word)] = draft

    def word_locator(self, cue, word, low, where, *, gone=()):
        if where == 'tail':
            return ('tail', word)
        if where == 'head':
            return ('head', word)
        evidence = self.evidence()
        for ref in cue.refs:
            row = evidence.get(ref)
            if not isinstance(row, dict):
                continue
            words, _basis = self.words_of(row)
            taken = {round(float(w.get('start', -1)), 3) for w in
                     ((row.get('caption_arbitration') or {}).get('recording_edit') or {}).get('words') or ()}
            taken.update(round(float(x), 3) for x in gone)
            place = next((i for i, w in enumerate(words)
                          if abs(float(w.get('start', -9))-low) < 0.011 and _content(w.get('text')) == word), None)
            if place is None:
                continue
            before = ''.join(_content(w.get('text')) for w in words[:place]
                             if float(w.get('start', 0)) >= cue.low-0.021 and round(float(w.get('start', -1)), 3) not in taken)
            return ('nth', word, before.count(word), len(before))
        span = max(0.02, cue.high-cue.low)
        return ('near', word, min(1.0, max(0.0, (low-cue.low)/span)))

    def from_clocks(self):
        """A second voice may overlap intentionally. Check only the same speaker."""
        previous = {}
        for cue in self.cues:
            if not cue.speaker or not cue.text.strip():
                continue
            left = previous.get(cue.speaker)
            if left is not None and left.end_ms - cue.start_ms >= 250:
                overlap = min(cue.end_ms, left.end_ms) - cue.start_ms
                if overlap >= 250:
                    self.add('word_timing', cue, cue.low, cue.high, '', None,
                             dict(action='none', text=''), dict(code='speaker_overlap', params=dict(amount=overlap)),
                             dict(overlap_ms=overlap, previous_caption=left.id), 4, 'word_times', whole=True)
            if left is None or left.end_ms <= cue.end_ms:
                previous[cue.speaker] = cue

    def from_rows(self):
        """Words the program removed, and word times that cannot be right, in one pass over the used rows."""
        evidence = self.evidence()
        if not evidence:
            return
        from ..recognition.timing_review import clock_shift, unmatched_windows
        order = []
        short, long = TOO_SHORT_S-1e-6, OVERLONG_S+1e-6
        for ref, cues in self.by_ref.items():
            row = evidence.get(ref)
            if not isinstance(row, dict):
                continue
            arbitration = row.get('caption_arbitration') or {}
            edit = arbitration.get('recording_edit') or {}
            words, basis = self.words_of(row)
            for lo, hi, reading in unmatched_windows(arbitration):
                owner = max(cues, key=lambda c: c.high)
                self.add('word_timing', owner, lo/1000, hi/1000, '', None, dict(action='none', text=''),
                         dict(code='overlapping_window' if arbitration.get('firered_pause') else 'unmatched_window',
                              params=dict(reading=reading[:60])),
                         dict(unmatched_ms=[lo, hi], source_ref=ref, candidate=reading), 2, 'word_times')
            fire = arbitration.get('firered_pause') or {}
            if ((fire.get('estimated_window') or fire.get('unverified_words'))
                    and (arbitration.get('word_timing') or {}).get('basis') in ('unavailable', 'uniform_display_estimate')):
                for cue in cues:
                    self.add('word_timing', cue, cue.low, cue.high, '', None, dict(action='none', text=''),
                             dict(code='unverified_window', params={}), dict(source_ref=ref),
                             4, 'word_times', whole=True, estimated=True)
            if arbitration.get('ambiguous_speaker_timing'):
                for cue in cues:
                    self.add('word_timing', cue, cue.low, cue.high, '', None, dict(action='none', text=''),
                             dict(code='ambiguous_speaker_clock', params={}), dict(source_ref=ref),
                             4, 'word_times', whole=True, estimated=True)
            if len(cues) == 1 and len(cues[0].refs) == 1 and cues[0].clock == 'source':
                cue = cues[0]
                delta = clock_shift(row, cue.text, round(cue.low*1000), round(cue.high*1000))
                if delta:
                    shift = delta['start_delta_ms']
                    self.add('word_timing', cue, cue.low, cue.high, '', None, dict(action='none', text=''),
                             dict(code='source_clock_shift', params=dict(direction='晚' if shift > 0 else '早',
                                                                         amount=abs(shift))),
                             dict(delta, source_ref=ref), 2, 'word_times', whole=True)
            if row.get('primary_source') == 'paraformer-primary':
                # Older full-file CIF may pack whole sentences into silences
                # and leave several very long gaps around stretched syllables.
                gaps = [(a['end'], b['start']) for a, b in zip(words, words[1:])
                        if b['start'] - a['end'] >= 1.0]
                stretched = any(w['end'] - w['start'] >= .60 and _CJK.fullmatch(_content(w.get('text')))
                                for w in words)
                if (len(gaps) >= 2 and stretched) or arbitration.get('paraformer_clock_review'):
                    for cue in cues:
                        self.add('word_timing', cue, cue.low, cue.high, '', None,
                                 dict(action='none', text=''), dict(code='cif_recheck' if arbitration.get('paraformer_clock_review')
                                      else 'cif_discontinuity', params={}),
                                 dict(cif_gaps=gaps, source_ref=ref), 5, 'word_times', whole=True)
            start = row.get('start_ms')
            if start is not None:
                order.append((start, row.get('end_ms', start), ref, row))
            taken = set()
            if edit:
                taken = self.from_edit(cues, edit, words)
            for place, word in enumerate(words):
                try:
                    low, high = word['start'], word['end']
                    length = high-low
                except (KeyError, TypeError):
                    continue
                if short <= length <= long or length < 0:
                    continue                              # nearly every word: nothing else is read from it
                text = _content(word.get('text'))
                if len(text) != 1 or not _CJK.match(text):
                    continue
                low, high = float(low), float(high)
                if length < TOO_SHORT_S and word.get('source'):
                    continue                              # a measured 40 ms frame is not the provider's word length
                if round(low, 3) in taken:
                    continue
                code = 'word_overlong' if length > OVERLONG_S else 'word_too_short'
                where = 'tail' if place == len(words)-1 else 'head' if place == 0 else 'inside'
                if code == 'word_too_short' and where == 'inside':
                    continue                              # Qwen writes 40 ms words all through a line; only an edge word is a sign
                cue = self.cue_at(cues, low)
                locator = self.word_locator(cue, text, low, where if len(cues) == 1 else 'inside')
                self.add('word_timing', cue, low, high, text, locator, dict(action='none', text=text),
                         dict(code=code, params=dict(word=text, seconds=f'{length:.2f}')), {}, 5, 'word_times')
        order.sort(key=lambda item: (item[0], item[1]))
        previous = None
        for start, end, ref, row in order:
            text = row.get('text') or ''
            text = _content(text) if previous is not None and len(text) <= 4 and 0 <= start-previous[1] <= GLUED_S*1000 else ''
            if (previous is not None and len(text) == 1 and _CJK.match(text) and 0 <= start-previous[1] <= GLUED_S*1000
                    and previous[3].get('speaker_id') == row.get('speaker_id')):
                cue = self.cue_at(self.by_ref[ref], start/1000)
                self.add('word_timing', cue, start/1000, max(end, start)/1000, text, self.row_place(cue, ref, text),
                         dict(action='none', text=text), dict(code='one_char_row', params=dict(word=text)), {}, 5, 'word_times')
            previous = (start, end, ref, row)

    def row_place(self, cue, ref, word):
        """Where a whole one-character row stands in its caption: after the text of the caption's earlier rows."""
        evidence = self.evidence()
        earlier = []
        for other in cue.refs:
            if other == ref:
                break
            row = evidence.get(other)
            earlier.append((other, _content(row.get('text') if isinstance(row, dict) else '')))
        else:
            return ('near', word, 0.0)
        shared = [index for index, (other, _text) in enumerate(earlier) if len(self.by_ref.get(other) or ()) > 1]
        if not shared:
            return ('at', word, sum(len(text) for _other, text in earlier))
        if shared != [0]:
            return None                                    # a row in the middle is held in part: no telling
        # The caption's first row goes on from the caption before: only its end is in this one. How
        # much is read off the caption's own text; two possible readings mean no place.
        first, rest = earlier[0][1], ''.join(text for _other, text in earlier[1:])
        content = _content(cue.text)
        fits = [size for size in range(len(first)+1) if content.startswith(first[len(first)-size:]+rest+word)]
        return ('at', word, fits[0]+len(rest)) if len(fits) == 1 else None

    @staticmethod
    def cue_at(cues, low):
        if len(cues) == 1:
            return cues[0]
        return min(cues, key=lambda cue: (max(0.0, cue.low-low, low-cue.high), cue.low))

    def from_edit(self, cues, edit, words):
        """``recording_edit``: the words taken from this row. Returns their start times."""
        kind = str(edit.get('kind') or '')
        if not kind.startswith('remove_verified'):
            return set()
        taken = edit.get('words')
        if not taken and edit.get('start') is not None:
            before, after = _content(edit.get('before')), _content(edit.get('after'))
            taken = [dict(text=before[len(after):] if before.startswith(after) else '', start=edit['start'],
                          end=edit.get('end', edit['start']))]
        starts = {round(float(w.get('start', -1)), 3) for w in taken or ()}
        ordered = sorted(cues, key=lambda cue: cue.low)
        index_of = lambda at: next((i for i, w in enumerate(words) if abs(float(w.get('start', -9))-at) < 0.011), None)
        # Words removed one after the other at a caption's edge are one place: its item holds all of
        # them, so 「确实有说」 puts every character back (one item per word could restore only the first).
        runs = []
        for word in sorted((w for w in taken or () if isinstance(w, dict) and w.get('start') is not None),
                           key=lambda w: float(w['start'])):
            text = _content(word.get('text'))
            low, high = float(word['start']), float(word.get('end', word['start']))
            last = runs[-1] if runs else None
            edge = kind == 'remove_verified_tail' or index_of(low) in (0, len(words)-1) or (
                last is not None and index_of(last['low']) == 0)
            if (last is not None and text and last['text'] and 0 <= low-last['high'] < 0.011 and edge
                    and (round(low*1000), text) not in self.edits
                    and (round(last['low']*1000), last['text']) not in self.edits and not last['listed']):
                last['text'] += text
                last['high'] = max(last['high'], high)
                last['end_at'] = low
                continue
            runs.append(dict(text=text, low=low, high=high, end_at=low, word=word,
                             listed=(round(low*1000), text) in self.edits))
        for run in runs:
            text, low, high, word = run['text'], run['low'], run['high'], run['word']
            if not text:
                continue
            draft = self.edits.get((round(low*1000), text))
            place = index_of(low)
            where = ('tail' if kind == 'remove_verified_tail' or index_of(run['end_at']) == len(words)-1
                     else 'head' if place == 0 else 'inside')
            cue = ordered[-1] if where == 'tail' else ordered[0] if where == 'head' else self.cue_at(cues, low)
            after = _content(edit.get('after')) if len(cues) == 1 else None
            if where == 'inside':
                base = self.word_locator(cue, text, low, where, gone=starts)
                locator = (*base, after) if base[0] == 'nth' else base
            else:
                locator = (where, text, None, None, after)
            receipt = word.get('evidence') if isinstance(word.get('evidence'), dict) else edit.get('evidence') or {}
            program = dict(before=str(edit.get('before') or ''), after=str(edit.get('after') or ''))
            if edit.get('verified_by'):
                program['verified_by'] = str(edit['verified_by'])
            if draft is not None:
                # The same word from the list: the row says which caption and what the line was before.
                draft.cue, draft.locator = cue, locator
                draft.evidence.setdefault('program', program)
                if 'recording_edit' not in draft.sources:
                    draft.sources.append('recording_edit')
                continue
            evidence = dict(action='remove', program=program)
            sound = dict(receipt.get('sound') or {})
            facts = dict(receipt.get('facts') or {})
            vad = {key: facts.pop(key) for key in ('voiced', 'room', 'no_voice') if key in facts}
            sound.update(facts)
            for key, value in (('vad', vad), ('sound', sound), ('policy', receipt.get('policy') or edit.get('verified_by')),
                               ('signs', receipt.get('signs')), ('main', receipt.get('main'))):
                if value:
                    evidence[key] = value
            self.edits[(round(low*1000), text)] = self.add(
                {'tail': 'extra_tail', 'head': 'extra_head', 'inside': 'extra_inside'}[where], cue, low, max(high, low),
                text, locator, dict(action='remove', text=text),
                dict(code='program_removed', params=dict(word=text, where=where)), evidence, 1, 'recording_edit')
        return starts

    def from_boundaries(self):
        """The last character of a line said again as the first of the next one."""
        cues = self.cues
        heads = [_content(cue.text[:6]) for cue in cues]
        for index in range(len(cues)-1):
            first, second = cues[index], cues[index+1]
            if second.start_ms-first.end_ms > BOUNDARY_GAP_MS or first.speaker != second.speaker:
                continue
            head = heads[index+1]
            if not head or head[0] not in first.text[-6:]:
                continue
            tail = _content(first.text[-6:])
            if not tail or not head or tail[-1] != head[0] or not _CJK.match(tail[-1]):
                continue
            word = tail[-2:] if len(tail) > 2 and len(head) > 2 and tail[-2:] == head[:2] and _CJK.match(tail[-2]) else tail[-1]
            if _content(first.text) == word:
                continue                                  # 「对」「对」: two whole lines, not a stray copy
            low, high, estimated = max(first.low, first.high-0.2*len(word)-0.2), first.high, True
            evidence = self.evidence() if first.refs else {}
            for ref in first.refs:
                row = evidence.get(ref)
                words = self.words_of(row)[0] if isinstance(row, dict) else ()
                found = next((w for w in reversed(words) if _content(w.get('text')) == word
                              and first.low-0.05 <= float(w.get('start', -9)) <= first.high+0.3), None)
                if found is not None:
                    low, high, estimated = float(found['start']), float(found.get('end', found['start'])), False
                    break
            self.add('repeated', first, low, high, word, ('tail', word), dict(action='remove', text=word),
                     dict(code='repeated_boundary', params=dict(word=word)), {}, 5, 'boundary', estimated=estimated)

    def from_gaps(self):
        if not self.coverage.get('gaps'):
            return
        try:
            from ..recognition.speech_recovery_project import project_ranges
            ranges = project_ranges(self.project)
        except Exception:
            return
        pieces = {}
        shifts = {d.cue.id: d for d in self.drafts if d.reason.get('code') == 'source_clock_shift'}
        combined = set()
        starts = [cue.start_ms for cue in self.cues]
        for gap in ranges:
            low_ms, high_ms = int(gap.get('timeline_start_ms', 0)), int(gap.get('timeline_end_ms', 0))
            if high_ms <= low_ms:
                continue
            heard = str(((gap.get('evidence') or {}).get('independent_text') or {}).get('text') or
                        (gap.get('evidence') or {}).get('independent_hint') or '')
            number = pieces[gap.get('id')] = pieces.get(gap.get('id'), -1)+1
            evidence = dict(coverage={key: gap[key] for key in ('id', 'classification', 'status', 'reason', 'audio_lane')
                                      if gap.get(key) not in (None, '')})
            if heard:
                evidence['firered'] = dict(text=heard)
            at = bisect_left(starts, low_ms)
            draft = self.add('speech_gap', None, low_ms/1000, high_ms/1000, heard, None, dict(action='insert', text=heard),
                             dict(code='gap_heard', params=dict(heard=heard)) if heard else dict(code='gap_voice', params={}),
                             evidence, 4 if heard else 5, 'coverage', time_ms=low_ms,
                             key=(float(gap.get('start', low_ms/1000)), f"{gap.get('id', '')}/{number}"), clock='timeline')
            draft.whole = False
            draft.locator = (self.cues[at-1] if at else None, self.cues[at] if at < len(self.cues) else None)
            # A delayed subtitle can itself be the reason for an uncovered
            # interval. Keep the existing gap ID, with both sources of evidence.
            for neighbour in draft.locator:
                shift = shifts.get(neighbour.id) if neighbour else None
                if not shift or shift in combined or self.time_ms(neighbour) != neighbour.start_ms:
                    continue
                left, right = shift.evidence['word_span_ms']
                overlap = min(high_ms, right) - max(low_ms, left)
                if overlap * 2 >= min(right-left, high_ms-low_ms):
                    evidence.update(shift.evidence, clock_cue_id=neighbour.id)
                    draft.merged.append('word_timing')
                    draft.sources.append('word_times')
                    draft.suggestion = dict(action='none', text='')
                    combined.add(shift)
                    break
        if combined:
            self.drafts = [d for d in self.drafts if d not in combined]

    def from_issues(self):
        project = self.project
        if getattr(project, '_qc_result', None) is None:
            return
        try:
            from .current_issues import current_issue_view
            view = current_issue_view(project)
        except Exception:
            return
        qc = getattr(project, '_qc_result', None)
        for cue_id, rows in view.by_cue.items():
            cue = self.by_id.get(str(cue_id))
            if cue is None:
                continue
            for issue in rows:
                mapped = _ISSUE_KINDS.get(issue.kind)
                if mapped is None or issue.layer != 'original':
                    continue
                kind, code = mapped
                marks = [mark for mark in issue.suggestions if mark.original and mark.options]
                evidence = dict(issue=dict(kind=issue.kind, level=issue.level, label=str(issue.label)))
                readings = []
                for found in qc.for_cue(cue_id) if qc is not None else ():
                    if found.issue_type != issue.kind:
                        continue
                    for reading in found.evidence:
                        if reading.text and reading.label not in ('Current', '词库') and not reading.context_only:
                            readings.append(dict(model=str(reading.source or reading.label), text=str(reading.text)))
                if readings:
                    evidence['others'] = readings
                if marks:
                    mark = marks[0]
                    option = mark.options[0].text
                    word, locator = mark.original, ('issue', mark.original, mark.start, mark.end)
                    suggestion = dict(action='replace' if option else 'remove', text=str(option or mark.original))
                    if len(marks) > 1 or len(mark.options) > 1:
                        evidence['suggestions'] = [dict(span=[m.start, m.end], original=m.original,
                                                        options=[str(o.text) for o in m.options]) for m in marks[:6]]
                    params = dict(word=word)
                    code = 'suspect_word' if code == 'suspect_line' else code
                else:
                    word, locator, suggestion, params = '', None, dict(action='none', text=''), {}
                    code = 'suspect_line' if code in ('suspect_word', 'term_mismatch') else code
                self.add(kind, cue, cue.low, cue.high, word, locator, suggestion, dict(code=code, params=params),
                         evidence, 3 if kind in ('model_dispute', 'suspect_word') else 5, 'issue_view', whole=True)

    # -- merge, rank -----------------------------------------------------------------------------
    def merged(self):
        groups = {}
        loose = []
        for draft in self.drafts:
            if draft.cue is None:
                loose.append(draft)
            else:
                groups.setdefault(draft.cue.index, []).append(draft)
        result = list(loose)
        for index in sorted(groups):
            kept = []
            for draft in sorted(groups[index], key=lambda d: (d.whole, d.tier, _KIND_ORDER[d.kind], d.low, d.word)):
                target = next((other for other in kept if draft.whole or other.whole
                               or (other.low < draft.high+0.011 and draft.low < other.high+0.011)
                               or (draft.word and other.word == draft.word and draft.locator and other.locator
                                   and draft.locator[0] == other.locator[0] in ('tail', 'head'))), None)
                if target is None:
                    kept.append(draft)
                    continue
                for kind in draft.merged:
                    if kind not in target.merged:
                        target.merged.append(kind)
                for source in draft.sources:
                    if source not in target.sources:
                        target.sources.append(source)
                for key, value in draft.evidence.items():
                    target.evidence.setdefault(key, value)
                if target.estimated and not draft.estimated and not draft.whole:
                    target.low, target.high, target.estimated = draft.low, draft.high, False
                if target.locator is None and draft.locator is not None:
                    target.locator, target.word, target.suggestion = draft.locator, draft.word, draft.suggestion
                    if target.reason.get('code') == 'suspect_line':
                        target.reason = dict(code='suspect_word', params=dict(word=draft.word))
            result.extend(kept)
        return result

    def item(self, draft):
        cue = draft.cue
        evidence = draft.evidence
        if cue is not None:
            for key, value in self.row_evidence(cue, None if draft.whole else draft.low, draft.high).items():
                evidence.setdefault(key, value)
            previous = self.cues[cue.index-1] if cue.index else None
            following = self.cues[cue.index+1] if cue.index+1 < len(self.cues) else None
            identity, key, clock = item_id(draft.kind, cue.id, draft.low, draft.word), None, cue.clock
            if cue.shift is not None:
                clock = 'timeline'
            time_ms = self.time_ms(cue)
            lane = (self.lanes.get(cue.speaker) or {}).get('lane_id') or None
        else:
            previous, following = draft.locator if isinstance(draft.locator, tuple) and len(draft.locator) == 2 else (None, None)
            key = draft.key or (draft.low, draft.word)
            identity, clock, time_ms = item_id(draft.kind, None, key[0], key[1]), draft.clock or 'timeline', draft.time_ms or 0
            lane = (evidence.get('coverage') or {}).get('audio_lane') or None
        if len(draft.merged) > 1:
            evidence['merged'] = list(draft.merged)
        evidence['sources'] = list(draft.sources)
        if draft.estimated:
            evidence['range_basis'] = 'estimated'
        shift = cue.shift if cue is not None and cue.shift is not None else 0.0
        media = dict(identity=self.identity, lane=lane)
        if self.captured_timeline and clock == 'source':
            media['basis'] = 'captured_timeline'
        return dict(
            id=identity, kind=draft.kind, group=_GROUP[draft.kind], cue_id=cue.id if cue is not None else None,
            prev_cue_id=previous.id if previous is not None else None, next_cue_id=following.id if following is not None else None,
            text=cue.text if cue is not None else '', span=None, suggestion=dict(draft.suggestion), reason=draft.reason,
            source_range=[round(draft.low+shift, 3), round(max(draft.high, draft.low)+shift, 3)], clock=clock, media=media,
            priority=_TIER_BASE[draft.tier], evidence=evidence, state='open', decision=None, decision_name=None,
            tier=draft.tier, time_ms=int(time_ms), prev_text=previous.text if previous is not None else '',
            next_text=following.text if following is not None else '', learn='')

    def restored(self, known, decisions):
        """A decided place whose warning is gone (the text was corrected) stays listed as handled."""
        items = []
        for key, saved in decisions.items():
            if not isinstance(key, str) or not key.startswith('listen:') or key in known:
                continue
            if not isinstance(saved, dict) or not saved.get('decision'):
                continue
            match = _ID.match(key)
            if match is None or match.group(1) not in _KIND_ORDER:
                continue
            kind, cue_id, start, word = match.group(1), match.group(2), int(match.group(3))/1000, match.group(4)
            cue = self.by_id.get(cue_id) if cue_id else None
            if cue_id and cue is None:
                continue
            if cue is None:
                draft = _Draft(kind, None, start, start, word, None, dict(action='none', text=''),
                               dict(code='decided_earlier', params={}), dict(restored_from_decision=True), 5, 'decision',
                               time_ms=round(start*1000), key=(start, word), clock='timeline')
                draft.locator = (None, None)
            else:
                draft = _Draft(kind, cue, start, max(start, min(cue.high, start+1.0)), word, None,
                               dict(action='none', text=word), dict(code='decided_earlier', params={}),
                               dict(restored_from_decision=True), 5, 'decision')
            item = self.item(draft)
            if item['id'] != key:
                continue
            items.append((item, None))
        return items


def _settle(item, locator, text, decisions):
    """State, saved decision and where the suspect characters are now."""
    program = item['evidence'].get('action') in _PROGRAM
    span = _locate(text, locator, program) if item['cue_id'] is not None else None
    present = span is not None and span[1] > span[0]
    saved = decisions.get(item['id'])
    name = saved.get('decision') if isinstance(saved, dict) else None
    if name:
        current = saved.get('input_version') in (None, '', text_version(text))
        if not current and (present or (locator is None and item['cue_id'] is not None
                                        and not item['evidence'].get('restored_from_decision'))):
            name = None                                   # the line changed after the decision and the place is still there
        elif current and name in _REMOVING and not program:
            span = None                                   # what is found now is another copy of the same character
    item['span'] = span
    if name:
        item['decision'], item['decision_name'] = saved.get('decision_id') or name, name
        item['state'] = 'skipped' if name == 'skip' else 'done'
        item['learn'] = 'learned' if saved.get('learned') else 'unheard' if saved.get('unverified') else 'excluded'
    else:
        item['decision'] = item['decision_name'] = None
        item['state'] = 'done' if program and not present else 'open'
        item['learn'] = ''
    learned = item['evidence'].get('learned') or {}
    item['priority'] = (_TIER_BASE[item['tier']]+max(-50.0, min(50.0, float(learned.get('rank_delta') or 0)))
                        - (_DECIDED_PENALTY if name else 0.0))


def _moved(item, following_text):
    """Where a word the program moved to the next line stands now."""
    if item['evidence'].get('action') != 'move' or not item['next_cue_id']:
        item.pop('moved', None)
        return
    word = item['suggestion'].get('text') or ''
    start = next((i for i, c in enumerate(following_text) if c.isalnum()), 0)
    if word and following_text[start:start+len(word)] == word:
        item['moved'] = dict(cue_id=item['next_cue_id'], span=[start, start+len(word)])
    else:
        item.pop('moved', None)


class ListenItems:
    """The ranked list. The order stays as built while the user decides; ``refresh`` only updates rows."""

    def __init__(self, items=(), locators=(), build_ms=0.0):
        self.items = list(items)
        self.by_id = {item['id']: item for item in self.items}
        self.build_ms = build_ms
        self._locators = dict(locators)
        self._own, self._beside = {}, {}
        for index, item in enumerate(self.items):
            if item['cue_id'] is not None:
                self._own.setdefault(item['cue_id'], []).append(index)
            for key in (item['prev_cue_id'], item['next_cue_id']):
                if key is not None:
                    self._beside.setdefault(key, []).append(index)
        self._selected = {}
        self._counts = None

    @staticmethod
    def _matches(item, key):
        decided = item['decision_name'] is not None
        if key == 'top':
            return not decided and item['tier'] <= 4
        if key == 'open':
            return not decided
        if key == 'done':
            return decided and item['decision_name'] != 'skip'
        if key == 'skipped':
            return item['decision_name'] == 'skip'
        if key == 'learned':
            return decided and item['learn'] == 'learned'
        if key == 'unlearned':
            return decided and item['learn'] in ('excluded', 'unheard')
        return key in _GROUP_KEYS and item['group'] == key

    def select(self, key):
        found = self._selected.get(key)
        if found is None:
            match = self._matches
            found = self._selected[key] = [index for index, item in enumerate(self.items) if match(item, key)]
        return found

    def counts(self):
        """How many items each filter holds. One pass (the same rules as ``_matches``): this runs
        after every decision, and ten passes over ten thousand items were 50 ms."""
        if self._counts is None:
            totals = {key: 0 for key, _label in FILTERS}
            for item in self.items:
                name = item['decision_name']
                if name is None:
                    totals['open'] += 1
                    if item['tier'] <= 4:
                        totals['top'] += 1
                else:
                    totals['skipped' if name == 'skip' else 'done'] += 1
                    learn = item['learn']
                    if learn == 'learned':
                        totals['learned'] += 1
                    elif learn in ('excluded', 'unheard'):
                        totals['unlearned'] += 1
                group = item['group']
                if group in _GROUP_KEYS:
                    totals[group] += 1
            self._counts = totals
        return self._counts

    def sync_learning(self, active_samples, changed=None):
        """Overlay local receipts without rewriting any saved project decisions or the undo history."""
        rows = (self.items if changed is None else
                [self.by_id[key] for key in changed if key in self.by_id])
        decided = [item for item in rows if item.get('decision')]
        if not decided or active_samples is None:
            return []
        live = active_samples(item['decision'] for item in decided)
        updated = []
        for item in decided:
            status = ('learned' if item['decision'] in live else
                      'unheard' if item['learn'] == 'unheard' else 'excluded')
            if item['learn'] != status:
                item['learn'] = status
                updated.append(item['id'])
        if updated:
            self._selected, self._counts = {}, None
        return updated

    def refresh(self, project, cue_ids=None):
        from ..projects.document_read import find_cue, read_cues, read_value
        if cue_ids is None:
            indexes = range(len(self.items))
            wanted = None
        else:
            wanted = {str(key) for key in cue_ids}
            indexes = sorted({index for key in wanted for index in (*self._own.get(key, ()), *self._beside.get(key, ()))})
            if not indexes:
                return []
        rows = read_cues(project)
        decisions = read_value(project, 'studio_state', DECISIONS, None) or {}
        texts = {}
        if wanted is None or len(indexes) > 8:
            texts = {str(cue.id): (str(cue.text or ''), int(cue.start_ms)) for cue in rows}
            lookup = texts.get
        else:
            def lookup(key):
                if key not in texts:
                    cue = find_cue(rows, key)
                    texts[key] = (str(cue.text or ''), int(cue.start_ms)) if cue is not None else None
                return texts[key]
        timeline = (getattr(project, 'render_settings', None) or {}).get('_cue_domain') == 'timeline'
        changed = []
        for index in indexes:
            item = self.items[index]
            before = (item['text'], item['span'], item['prev_text'], item['next_text'], item['state'], item['decision'],
                      item['learn'], item.get('moved'), item.get('gone'))
            if item['cue_id'] is not None:
                own = lookup(item['cue_id'])
                if own is None:
                    item['text'], item['gone'] = '', True
                else:
                    item['text'] = own[0]
                    item.pop('gone', None)
                    if timeline:
                        item['time_ms'] = own[1]
            for field, key in (('prev_text', item['prev_cue_id']), ('next_text', item['next_cue_id'])):
                if key is not None:
                    near = lookup(key)
                    item[field] = near[0] if near is not None else ''
            _settle(item, self._locators.get(item['id']), item['text'], decisions)
            _moved(item, item['next_text'])
            after = (item['text'], item['span'], item['prev_text'], item['next_text'], item['state'], item['decision'],
                     item['learn'], item.get('moved'), item.get('gone'))
            if after != before:
                changed.append(item['id'])
        if changed:
            self._selected, self._counts = {}, None
        return changed


def build(project, *, advise=None):
    """Read the project's existing warnings into one ranked list. Nothing is written, nothing is started."""
    started = time.perf_counter()
    if project is None:
        return ListenItems()
    builder = _Builder(project)
    models = builder.meta('models') or {}
    api = models.get('primary_asr_backend') == 'api'
    builder._model = str((models.get('qwen_asr_api_model') if api else models.get('primary_asr_backend')) or '')
    builder._version = str(models.get('primary_asr_version') or models.get('qwen_asr_api_version') or '')
    builder.from_final_words()
    builder.from_rows()
    builder.from_clocks()
    builder.from_boundaries()
    builder.from_gaps()
    builder.from_issues()
    decisions = builder.state(DECISIONS) or {}
    pairs = []
    seen = set()
    for draft in builder.merged():
        item = builder.item(draft)
        if item['id'] in seen:
            continue
        seen.add(item['id'])
        pairs.append((item, draft.locator if draft.cue is not None else None))
    pairs.extend(builder.restored(seen, decisions))
    for item, locator in pairs:
        _settle(item, locator, item['text'], decisions)
        _moved(item, item['next_text'])
    if advise is not None and pairs:
        locator_of = {item['id']: locator for item, locator in pairs}
        try:
            advice = advise([item for item, _locator in pairs], context(project)) or {}
        except Exception:
            advice = {}
        for item, _locator in pairs:
            learned = advice.get(item['id'])
            if isinstance(learned, dict):
                item['evidence']['learned'] = {key: learned[key] for key in ('rank_delta', 'protect', 'basis', 'shadow', 'hints', 'similar', 'correction')
                                               if learned.get(key) is not None}
                _settle(item, locator_of[item['id']], item['text'], decisions)
    pairs.sort(key=lambda pair: (-pair[0]['priority'], pair[0]['time_ms'], pair[0]['source_range'][0], pair[0]['id']))
    return ListenItems([item for item, _locator in pairs], {item['id']: locator for item, locator in pairs},
                       (time.perf_counter()-started)*1000)
