"""What went wrong with one translated caption, in words a person can act on.

The stored reason (``number_mismatch``, ``echo_source``, ``provider_error:…``) stays in the record for
diagnostics. This module turns it into a kind, a sentence and the actions that make sense, checks kept
candidates again without a request, and writes a candidate the person chose.
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping

from ..projects.document_read import read_records_only, read_value

REQUEST, MISSING, ECHO, LANGUAGE = 'request_failed', 'not_returned', 'copied_source', 'wrong_language'
NUMBER, UNSURE, TERM, MEANING = 'number_changed', 'number_unsure', 'term_mismatch', 'other_check'
MANUAL, STALE = 'manual_kept', 'source_changed'

_MISSING = frozenset({'missing', 'empty', 'malformed_response', 'malformed_translation_type', 'unknown_id',
                      'duplicate_id', 'misaligned', 'structured_output_truncated'})
_LANGUAGE = frozenset({'japanese_output', 'korean_output', 'english_output', 'chinese_output', 'no_chinese'})


def kind_of(reason: Any) -> str:
    """The kind of failure a stored reason stands for."""
    head = str(reason or '').split(':', 1)[0].strip()
    if head in ('provider_error', 'request_too_large', 'payload_too_large', 'transport_length'):
        return REQUEST
    if head in _MISSING:
        return MISSING
    if head == 'echo_source':
        return ECHO
    if head in _LANGUAGE or head.startswith('not_'):
        return LANGUAGE
    if head == 'number_mismatch':
        return NUMBER
    if head == 'number_unsure':
        return UNSURE
    if head in ('terminology_mismatch', 'entity_mismatch'):
        return TERM
    return MEANING


def candidate_of(record: Mapping | None) -> str:
    """The answer the model gave and the checks refused, or ''."""
    rejected = (record or {}).get('rejected_response') or {}
    return str(rejected.get('rejected_translation') or '') if isinstance(rejected, Mapping) else ''


TITLES = {REQUEST: '请求出错', MISSING: '模型没有给出这一条', ECHO: '模型照抄了原文', LANGUAGE: '译文不是所选语言',
          NUMBER: '数字和原文对不上', UNSURE: '数字没法自动判断对错', TERM: '没用词库里的译名', MEANING: '没有通过检查',
          MANUAL: '人工译文', STALE: '原文改过，要重新翻译'}
_NUMBER_TEXT = {
    'differs': '原文是「{original}」，译文写成了「{translated}」', 'unit': '原文是「{original}」，译文写成了「{translated}」，单位不同',
    'missing': '原文的「{original}」在译文里没有', 'added': '译文里的「{translated}」原文没有',
    'moved': '数字对到了别的对象上：原文「{original}」，译文「{translated}」'}
_UNSURE_TEXT = {
    'differs': '看看是不是同一个数：原文「{original}」，译文「{translated}」', 'unit': '看看是不是同一个数：原文「{original}」，译文「{translated}」',
    'missing': '译文里没有找到「{original}」，也许换了一种说法', 'added': '译文里的「{translated}」在原文里没有找到',
    'moved': '数字的先后和原文不同，看看有没有对错对象：原文「{original}」，译文「{translated}」'}
_CHECK_TEXT = {
    'too_long': '译文比原文长太多', 'timestamp': '译文里带了时间码', 'negation_mismatch': '原文说的是否定，译文里没有否定',
    'formula_lost': '译文丢了原文里的公式', 'entity_mismatch': '译文换成了另一个名字', 'duplicate_id': '同一条给了两种译文',
    'misaligned': '译文对到了别的字幕上', 'structured_output_truncated': '回答太长，被截断了',
    'malformed_response': '回答的格式不对', 'malformed_translation_type': '回答的格式不对', 'no_chinese': '译文里没有中文'}
_LEFT_IN = {'japanese_output': '日语', 'korean_output': '韩语', 'english_output': '英语', 'chinese_output': '中文'}
PASSES_NOW = '按现在的规则没有问题，重新检查就会写入'


def _number_text(found: Mapping, words: Mapping[str, str]) -> str:
    from ..i18n import tr
    text = words.get(str(found.get('why') or ''))
    return str(tr(text, original=str(found.get('source') or ''), translated=str(found.get('output') or ''))) if text else ''


def _detail(reason: str) -> str:
    """What a reason without amounts says beyond its title, '' when nothing."""
    from ..i18n import tr
    head, _, rest = reason.partition(':')
    head, rest = head.strip(), rest.strip()
    if head == 'terminology_mismatch':
        return str(tr('应该用 {names}', names=rest[:180])) if rest else ''
    if head == 'provider_error':                     # provider_error:<category>: <message of the service>
        return ' '.join((rest.partition(':')[2].strip() or rest).split())[:200]
    if head in _LEFT_IN:
        return str(tr('译文里还有没翻译的{language}', language=str(tr(_LEFT_IN[head]))))
    return str(tr(_CHECK_TEXT[head])) if head in _CHECK_TEXT else ''


class _Rules:
    """Today's checks for one project and target. Built once per question; the term library only when it is needed."""

    def __init__(self, project, target):
        from . import subtitle_translation as st
        from .math_text import project_enabled
        self.written = st.container_target(project)           # answers from before 2026-12-23 name no language
        self.project, self.target = project, st.normalize_target(target or self.written)
        self.language, self.math = st._translation_language(project), project_enabled(project)
        self._terms = self._names = None

    def names(self) -> frozenset:
        if self._names is None:
            from .translation_language import known_names
            self._names = known_names([cue.text for cue in read_records_only(self.project)],
                                      [speaker.name for speaker in getattr(self.project, 'speakers', None) or ()])
        return self._names

    def _policy(self):
        if self._terms is None:
            from ..glossary.translation_terms import effective_policy, freeze, policy_of
            from .subtitle_translation import normalize_glossary
            policy = freeze(policy_of(self.project))
            pairs = normalize_glossary(read_value(self.project, 'generation_metadata', 'translation_glossary', ()))
            self._terms = policy, pairs, effective_policy(policy, pairs, self.language, self.target)
        return self._terms

    def terms(self, text: str) -> list:
        from ..glossary.translation_terms import relevant
        return relevant(self._policy()[2], self.language, self.target, text)

    def term_version(self, text: str) -> str:
        from ..glossary.translation_terms import rule_version
        return rule_version(*self._policy()[:2], self.language, self.target, text)

    def passing(self, text: str, record: Mapping) -> str:
        """The kept answer when it may be written now, else ''."""
        from .subtitle_translation import kept_candidate
        rejected = record.get('rejected_response') or {}
        if not candidate_of(record) or (rejected.get('target') or self.written) != self.target:
            return ''
        return kept_candidate(text, rejected, self.target, self.language, terms=self.terms(text), math=self.math,
                              names=self.names())

    def numbers(self, text: str, output: str, *, doubts=False):
        from .math_text import mask_formulas
        from .subtitle_translation import number_detail, number_doubts
        if self.math:
            text, output = mask_formulas(text)[0], mask_formulas(output)[0]
        return (number_doubts if doubts else number_detail)(text, output, self.target, self.language, terms=self.terms(text))


def _shown_candidate(text: str, record: Mapping) -> str:
    """The refused answer as a person would read it: with its formulas, and only when it was made for ``text``."""
    from .math_text import has_placeholders, mask_formulas, unmask_formulas
    from .subtitle_translation import clean_translation, source_sha
    candidate = clean_translation(candidate_of(record))
    if not candidate or (record.get('rejected_response') or {}).get('source_sha') not in (None, '', source_sha(text)):
        return ''
    if has_placeholders(candidate):
        candidate = unmask_formulas(candidate, mask_formulas(text)[1]) or candidate
    return candidate


def _locked(project) -> set:
    """Caption tracks, and ``translation`` for the translation track, that nothing may write to."""
    return set((getattr(project, 'studio_state', None) or {}).get('locked_speakers') or ())


def failure_rows(project, *, target: str | None = None, attempted: Iterable[str] = ()) -> list[dict]:
    """One row per failed caption in timeline order.

    ``{id, reason, kind, title, detail, source, candidate, kept}``: ``title`` is the short name of the kind,
    ``detail`` says what differs (for a number: both values), ``candidate`` is the refused answer,
    ``kept`` the earlier translation that is still shown, if any. A caption whose text was edited since has
    the kind ``source_changed`` and no candidate: the answer was for the old text.
    """
    from .subtitle_translation import failed_translations, read_records, source_sha
    failed = failed_translations(project, target=target, attempted=attempted)
    if not failed:
        return []
    records, texts = read_records(project), {cue.id: str(cue.text) for cue in read_records_only(project)}
    rules, rows = None, []
    for cue_id, reason in failed.items():
        record, text, kind = records[cue_id], texts[cue_id], kind_of(reason)
        candidate = _shown_candidate(text, record)
        if (record.get('failed_source_sha') or record.get('source_sha')) != source_sha(text):
            kind, candidate, detail = STALE, '', ''
        elif candidate and kind not in (REQUEST, MISSING):
            rules = rules or _Rules(project, target)
            if rules.passing(text, record):
                detail = PASSES_NOW
            elif kind == NUMBER:
                stored = (record.get('rejected_response') or {}).get('number_detail')
                detail = _number_text(rules.numbers(text, candidate) or stored or {}, _NUMBER_TEXT)
            else:
                detail = _detail(reason)
        else:
            detail = _detail(reason)
        from ..i18n import tr
        rows.append(dict(id=cue_id, reason=reason, kind=kind, title=TITLES[kind], detail=str(tr(detail)) if detail else '', source=text,
                         candidate=candidate, kept=str(record.get('text') or '')))
    return rows


def review_rows(project, *, target: str | None = None) -> list[dict]:
    """Written translations whose numbers could not be judged: same row shape, kind ``number_unsure``.

    The note of the run is read again with today's rules, so a line they can judge now is not listed.
    """
    from .subtitle_translation import ORIGIN_MANUAL, FAILED, _source_cue_ids, normalize_target, read_records, source_sha
    records = read_records(project)
    noted = {key for key, record in records.items() if isinstance(record, Mapping) and record.get('number_review')
             and record.get('origin') != ORIGIN_MANUAL and record.get('status') != FAILED and str(record.get('text') or '').strip()
             and (not target or record.get('target') in (None, '', normalize_target(target)))}
    if not noted:
        return []
    eligible, rows, rules = _source_cue_ids(project), [], {}
    for cue in sorted(read_records_only(project), key=lambda cue: (cue.start_ms, cue.end_ms, cue.id)):
        if cue.id not in noted or cue.id not in eligible or records[cue.id].get('source_sha') != source_sha(cue.text):
            continue
        record = records[cue.id]
        language = record.get('target')
        rules[language] = rules.get(language) or _Rules(project, language)
        doubts = rules[language].numbers(cue.text, str(record['text']), doubts=True)
        if doubts:
            rows.append(dict(id=cue.id, reason=UNSURE, kind=UNSURE, title=TITLES[UNSURE], detail=_number_text(doubts[0], _UNSURE_TEXT),
                             source=str(cue.text), candidate='', kept=str(record['text'])))
    return rows


def recheck(project, *, target: str | None = None, commit=True) -> tuple[dict, dict, tuple[str, ...]]:
    """Check every kept candidate again with today's rules, without a request.

    Returns ``(before, after, ids)`` like ``apply_translation_result`` (one undo step); ``ids`` passed now and
    were written as AI translations. The source text must still be the one the candidate was made for.
    Manual translations and captions on a locked track stay as they are. ``commit=False`` as in ``set_manual``.
    """
    from . import subtitle_translation as st
    before, records, locked = st.snapshot(project), st.read_records(project), _locked(project)
    waiting = [cue for cue in read_records_only(project) if candidate_of(records.get(cue.id)) and records[cue.id].get('origin') != st.ORIGIN_MANUAL
               and (records[cue.id].get('status') == st.FAILED or st._kept_failure(records[cue.id], cue.text))
               and not locked & {'translation', cue.speaker_id}]
    if not waiting:
        return before, before, ()
    rules, eligible = _Rules(project, target), st._source_cue_ids(project)
    if rules.target != rules.written:                # the window shows another language than the project holds
        return before, before, ()
    found = {cue.id: text for cue in waiting if cue.id in eligible and (text := rules.passing(cue.text, records[cue.id]))}
    if not found:
        return before, before, ()
    into = project if commit else st.draft(project)
    container, around = st._ensure_container(into), st.translation_context_source(project)
    records = container['records']
    for cue in waiting:
        if cue.id not in found:
            continue
        old, text = records[cue.id], found[cue.id]
        records[cue.id] = st._record(
            text, cue.text, origin=st.ORIGIN_AI, target=rules.target, previous=st._pushed_previous(old),
            **{key: str(old.get(name) or '') for key, name in (('model', 'model'), ('provider', 'provider'),
                                                               ('prompt_version', 'prompt_version'), ('glossary', 'glossary_digest'))},
            terminology_version=rules.term_version(cue.text), number_review=rules.numbers(cue.text, text, doubts=True) or None,
            **st._context_note(around, cue.id, 'rechecked_candidate'))
    ids = tuple(cue.id for cue in sorted(waiting, key=lambda cue: (cue.start_ms, cue.end_ms, cue.id)) if cue.id in found)
    st._append_history(container, {'kind': 'recheck', 'target': rules.target, 'applied': len(ids), 'rule_version': st.VALIDATION_VERSION})
    st._rebuild_view(into)
    return before, st.snapshot(into), ids


def keep_present(project, cue_ids: Iterable[str], *, commit=True) -> tuple[dict, dict, tuple[str, ...]]:
    """The earlier translation stays and the failed attempt is forgotten: free, and it stays an AI translation.

    ``(before, after, ids)`` like ``recheck``. Only finished captions that note a failed attempt at their present
    text; nothing on a locked track is touched.
    """
    from . import subtitle_translation as st
    before, records, locked, wanted = st.snapshot(project), st.read_records(project), _locked(project), set(map(str, cue_ids))
    ids = tuple(cue.id for cue in sorted(read_records_only(project), key=lambda cue: (cue.start_ms, cue.end_ms, cue.id))
                if cue.id in wanted and not locked & {'translation', cue.speaker_id} and st._kept_failure(records.get(cue.id), cue.text)
                and records[cue.id].get('status') != st.FAILED and str(records[cue.id].get('text') or '').strip())
    if not ids:
        return before, before, ()
    into = project if commit else st.draft(project)
    container = st._ensure_container(into)
    for cue_id in ids:
        container['records'][cue_id] = {key: value for key, value in container['records'][cue_id].items()
                                        if key not in ('last_error', 'rejected_response')}
    st._append_history(container, {'kind': 'keep_present', 'applied': len(ids)})
    st._rebuild_view(into)
    return before, st.snapshot(into), ids


def adopt(project, cue_id: str, text: str | None = None, *, commit=True) -> tuple[dict, dict]:
    """The person takes the candidate (or ``text``, their own wording of it) as it is: a manual translation.

    Without ``text`` the caption's refused answer is taken, or its present translation when only the numbers
    were in doubt. Nothing is written (``before`` twice) when the source text was edited since that answer, or
    when the caption's track is locked.
    """
    from . import subtitle_translation as st
    before = st.snapshot(project)
    cue = next((cue for cue in read_records_only(project) if cue.id == str(cue_id)), None)
    if cue is None:
        raise KeyError(cue_id)
    if _locked(project) & {'translation', cue.speaker_id}:
        return before, before
    if text is None:
        record = st.read_records(project).get(cue.id) or {}
        text = _shown_candidate(cue.text, record)
        if not text and record.get('number_review') and record.get('source_sha') == st.source_sha(cue.text):
            text = str(record.get('text') or '')
    if not st.clean_translation(text):
        return before, before
    return st.set_manual(project, cue.id, text, commit=commit)
