"""Recognition may analyze alternate wording. Only the source owns the draft.

2026-12-11 (user): confirmed, unambiguous glossary aliases are the user's own
decision and are written into the draft; everything else waits on the proofread page.
"""
from difflib import SequenceMatcher
from collections import Counter
from hashlib import sha256
import json
import re


VERSION = 'manual-source-review-v3-confirmed-aliases'
_PROPOSAL_ID_VERSION = 'manual-source-review-v1'


def proposal_identity(segment_id, text, start, end, replacement):
    revision = sha256(text.encode('utf-8')).hexdigest()
    key = [_PROPOSAL_ID_VERSION, str(segment_id), revision, start, end, replacement]
    return sha256(json.dumps(key, ensure_ascii=False).encode('utf-8')).hexdigest()[:24]


_KANA = re.compile(r'[ぁ-ゖァ-ヺー・]+')
_KATAKANA = re.compile(r'[ァ-ヺー]+')
_LATIN = re.compile(r'[A-Za-z0-9]')


def alias_review_reason(text, hit, snapshot):
    """Why a confirmed alias must wait for the user here; '' when it may be written."""
    from .proposal_safety import review_change_reason
    source, before, after = hit.source, text[:hit.start][-1:], text[hit.end:][:1]
    if source.casefold() == hit.canonical.casefold():
        return ''
    if _KANA.fullmatch(source):
        katakana = bool(_KATAKANA.fullmatch(source))
        # Hiragana has no visible word boundary, so it needs one more character.
        if len(source) < (3 if katakana else 4):
            return 'short_alias'
        if katakana and (_KATAKANA.fullmatch(before) or _KATAKANA.fullmatch(after)):
            return 'inside_longer_word'
    elif source.isascii():
        if len(source) < 3:
            return 'short_alias'
        if (_LATIN.match(source[0]) and _LATIN.fullmatch(before)
                or _LATIN.match(source[-1]) and _LATIN.fullmatch(after)):
            return 'inside_longer_word'
    elif len(source) < 2:
        return 'short_alias'
    return review_change_reason(text, (hit.start, hit.end), hit.canonical, snapshot=snapshot)


def _deliver_confirmed_aliases(segment, snapshot, scene, guard):
    """Write the safe aliases; return (written, waiting) with spans in the written text."""
    from ..recognition.language_guard import conflict
    from .terminology import Resolution, apply_resolution, prepared_resolver
    text = segment.text
    hits = prepared_resolver(snapshot).resolve(text, scene=scene).hits

    def render(chosen):
        parts, written, waiting, cursor, shift = [], [], [], 0, 0
        for hit in hits:
            replacement = hit.canonical if hit in chosen else hit.source
            parts.extend((text[cursor:hit.start], replacement))
            row = {'start': hit.start + shift, 'end': hit.start + shift + len(replacement),
                   'from': hit.source, 'to': hit.canonical}
            (written if hit in chosen else waiting).append(row)
            shift += len(replacement) - (hit.end - hit.start)
            cursor = hit.end
        return ''.join((*parts, text[cursor:])), written, waiting

    chosen = {hit for hit in hits if not alias_review_reason(text, hit, snapshot)}
    result, written, waiting = render(chosen)
    if guard['strict'] and written:
        foreign = conflict(result, guard['language'])
        if foreign and foreign != conflict(text, guard['language']):
            result, written, waiting = render(set())
    if written:
        apply_resolution(segment, Resolution(result, tuple(hit for hit in hits if hit in chosen)), snapshot)
    return written, waiting


def _withheld_glossary_edits(detail, text):
    """AI edits to a confirmed name that only lacked a second recognizer, located in ``text``."""
    rows = []
    for edit in detail.get('withheld_japanese_edits') or ():
        old, new = str(edit.get('from') or ''), str(edit.get('to') or '')
        if not edit.get('glossary_term') or not old or old == new:
            continue
        start = edit.get('start')
        if type(start) is not int or start < 0 or text[start:start+len(old)] != old:
            if text.count(old) != 1:
                continue
            start = text.index(old)
        rows.append({'start': start, 'end': start + len(old), 'from': old, 'to': new})
    return rows


def _shift_spans(rows, before, after):
    """Follow spans through the number formatting; a span it touched is dropped."""
    if before == after:
        return rows
    from .recognition_review_import import equal_span
    moved = []
    for row in rows:
        span = equal_span(before, after, row['start'], row['end'])
        if span:
            moved.append(dict(row, start=span[0], end=span[1]))
    return moved


def _deliver_numbers(segment, *, names=None):
    """The number format is a local rule on the source's own words, so it needs no AI receipt.

    2026-12-23 (user, a two-hour MOSS PRO recording in Chinese numerals): it was delivered only
    where AI proofreading was on and had confirmed the same number. With proofreading off, or in
    any batch that failed, the source came back in Chinese; a model that writes digits itself
    hid that. A quantity the AI changed is still only a suggestion: this reads the source alone.
    ``names``: the numerals this film uses as names (``film_names``); 五条 stays 五条 in every line.
    """
    from ..subtitle_rules.language_rules import is_english, is_european, is_japanese, is_korean
    from ..subtitle_rules.number_fidelity import format_segment
    if (is_japanese() or is_english() or is_korean() or is_european()
            or (segment.caption_arbitration or {}).get('background_music_evidence')):       # sung lines keep their words
        return []
    before = len(segment.caption_arbitration.get('numeric_formatting', ()))
    format_segment(segment, names=names)
    receipts = segment.caption_arbitration.get('numeric_formatting', ())
    return [event for receipt in receipts[before:] for event in receipt['events']]


def preserve_source_for_delivery(baseline, analysis, *, record, summary=None):
    """Deliver confirmed aliases and verified number formats; queue other wording for review."""
    from ..recognition.language_guard import conflict, settings_policy
    from ..recognition.run_context import get_runtime_context
    context = get_runtime_context()
    guard = settings_policy(context.asr_settings_snapshot, context.requested_language)
    analyzed = {segment.segment_id: segment for segment in analysis}
    switches = context.asr_settings_snapshot.get('switches', {})
    allow_numbers = switches.get('prefer_arabic_numbers', True)
    from ..recognition.content_scene import runtime_content_scene
    from .terminology import runtime_snapshot
    snapshot, scene = runtime_snapshot(), runtime_content_scene()
    from ..subtitle_rules.number_fidelity import film_names
    names = film_names((segment.text for segment in baseline), snapshot.numeral_names[1]) if allow_numbers else None
    total = body_edits = alias_edits = 0
    for segment in baseline:
        result = analyzed.get(segment.segment_id)
        if result is None:
            continue
        detail = dict(result.caption_arbitration.get('terminology_polish') or {})
        aliases, waiting = _deliver_confirmed_aliases(segment, snapshot, scene, guard)
        alias_edits += len(aliases)
        body_edits += len(aliases)
        source_text = segment.text
        numbers = _deliver_numbers(segment, names=names) if allow_numbers else []
        body_edits += len(numbers)
        before = segment.text
        alternatives = []
        for tag, start, end, left, right in SequenceMatcher(
                None, before, result.text, autojunk=False).get_opcodes():
            if tag != 'equal':
                alternatives.append(dict(start=start, end=end, **{
                    'from': before[start:end], 'to': result.text[left:right],
                }))
        aliases = _shift_spans(aliases, source_text, before)
        # Whole names, not the characters that differ (スカ→スカー is only an inserted ー).
        named = []
        for row, evidence in (
                *((row, '词库别名较短或像普通词，请试听确认') for row in _shift_spans(waiting, source_text, before)),
                *((row, 'AI 按词库提出，没有第二份识别佐证，请试听确认') for row in _withheld_glossary_edits(detail, before))):
            if not any(row['start'] < other['end'] and other['start'] < row['end'] for other in (*named, *aliases)):
                named.append(dict(row, confirmed_alias=True, evidence=evidence))
        alternatives = [edit for edit in alternatives
                        if not any(row['start'] <= edit['start'] and edit['end'] <= row['end'] for row in named)]
        alternatives = sorted((*alternatives, *named), key=lambda edit: (edit['start'], edit['end']))
        if not detail and not alternatives and not aliases:
            continue
        analyzed_edits = detail.pop('accepted_edits', [])
        prior_input = detail.get('input_text')
        detail.update(analysis_input_text=prior_input, analysis_final_text=result.text,
                      analysis_accepted_edits=analyzed_edits, accepted_edits=[],
                      input_text=before, validated_text=before, final_text=before,
                      review_policy=VERSION, base_text_revision=sha256(before.encode('utf-8')).hexdigest())
        if prior_input is not None and prior_input != before:
            # Existing span receipts belong to the draft that was analyzed.
            for field in ('rejected_edits', 'new_suspects', 'suspect_results'):
                detail['analysis_' + field] = detail.pop(field, [])
        # Preserve the verified term as a whole in the review UI (专五→专武).
        # A character diff alone would display only 五→武 and lose the evidence.
        for row in analyzed_edits:
            if row.get('rule_id') not in {'two_source_firered_spelling', 'two_source_title_homophone'}:
                continue
            old, new = row['from'], row['to']
            if before.count(old) != 1 or result.text.count(new) != 1:
                continue
            start = before.index(old)
            end = start + len(old)
            inside = [e for e in alternatives if start <= e['start'] < e['end'] <= end]
            preview = old
            for e in reversed(inside):
                preview = preview[:e['start']-start] + e['to'] + preview[e['end']-start:]
            if inside and preview == new:
                alternatives = [e for e in alternatives if e not in inside]
                alternatives.append(dict(start=start, end=end, **{'from': old, 'to': new},
                                         evidence_rule=row['rule_id'],
                                         independent_text_support=row['actual_independent_exact_support']))
        proposals = []
        foreign_candidate = conflict(result.text, guard['language']) if guard['strict'] else None
        for edit in alternatives:
            start, end = edit['start'], edit['end']
            matching = next((row for row in analyzed_edits if all(row.get(k) == edit[k]
                for k in ('start', 'end', 'from', 'to'))), None)
            proof = edit.get('confirmed_alias') or bool(matching and (matching.get('acoustic_verified') or matching.get('terminology_evidence')))
            if foreign_candidate and foreign_candidate != conflict(before, guard['language']):
                detail.setdefault('draft_rejections', []).append(dict(edit, reason='language_guard'))
                continue
            # Keep larger or disputed draft rewrites in diagnostics. No user
            # is asked to approve a patch without a sensible, visible anchor.
            if end == start or not edit['to'] or max(end-start, len(edit['to'])) > 4 and not proof:
                detail.setdefault('draft_rejections', []).append(dict(edit, reason='unverified_or_unanchored_rewrite'))
                continue
            proposals.append(dict({'evidence': '识别校对建议 · 等待采用'}, **edit, source='recognition_analysis',
                                  proposal_id=proposal_identity(segment.segment_id, before, start, end, edit['to'])))
        if 'number_events' in detail:
            detail['analysis_number_events'] = detail['number_events']
            detail['number_events'] = numbers
        if numbers:
            detail['source_text_before_formatting'] = source_text
        detail['proposed_edits'] = proposals
        detail['delivered_aliases'] = aliases
        detail['disposition'] = 'pending' if proposals or detail.get('rejected_edits') else 'applied' if numbers or aliases else (
            'not_sent' if detail.get('response_state') == 'not_sent' else 'unchanged')
        segment.caption_arbitration['terminology_polish'] = detail
        total += len(proposals)
    if isinstance(summary, dict) and (summary or body_edits or total):
        summary['analysis_disposition_counts'] = summary.get('disposition_counts', {})
        summary['disposition_counts'] = dict(Counter(
            segment.caption_arbitration.get('terminology_polish', {}).get('disposition', 'unprocessed')
            for segment in baseline))
        term_context = summary.get('term_context')
        if isinstance(term_context, dict):
            term_context['analysis_accepted_edits'] = term_context.get('accepted_edits', 0)
            term_context['accepted_edits'] = 0
        summary['review_policy'] = VERSION
        summary['proposed_text_edits'] = total
        summary['body_edits_applied'] = body_edits
        summary['alias_edits_applied'] = alias_edits
    record('recognition_text_proposals', actor='background_analysis', policy=VERSION,
           proposal_count=total, body_edits_applied=body_edits, alias_edits_applied=alias_edits,
           shard_id=str(getattr(context, 'shard_id', '') or ''))
    return baseline
