"""Read-only windows of a source segment for bounded cloud proofreading requests."""
from bisect import bisect_right
from dataclasses import replace
from difflib import SequenceMatcher

MAX_SECONDS = 55
MAX_CHARACTERS = 240
_SENTENCE_END = frozenset('。！？；，、.!?;,')


def needs_windows(segment):
    return (len(segment.text.strip()) > 1 and
            (len(segment.text) > MAX_CHARACTERS or segment.end - segment.start > MAX_SECONDS))


def _word_edges(segment):
    """Each cut records a text offset, source time, next word index and pause length."""
    text, words = segment.text, segment.words
    edges, cursor = [], 0
    for index, word in enumerate(words):
        token = word.text.strip()
        offset = text.find(token, cursor) if token else -1
        if offset < 0 or any(c.isalnum() for c in text[cursor:offset]):
            return []
        if index:
            left, right = words[index-1].end, word.start
            if segment.start < left <= right < segment.end:
                edges.append((offset, (left+right)/2, index, right-left))
        cursor = offset + len(token)
    return edges if not any(c.isalnum() for c in text[cursor:]) else []


def _cuts(segment, edges, word_count):
    positions = [edge[0] for edge in edges]
    times = [edge[1] for edge in edges]
    text = segment.text
    cuts = [(0, segment.start, 0, 0.)]
    while edges:
        offset, at, _, _ = cuts[-1]
        if len(text)-offset <= MAX_CHARACTERS and segment.end-at <= MAX_SECONDS:
            break
        first = bisect_right(positions, offset)
        stop = min(bisect_right(times, at+MAX_SECONDS), bisect_right(positions, offset+MAX_CHARACTERS))
        if first == len(edges):
            break
        # Prefer pauses and punctuation in the latter half of the available window.
        candidates = edges[first+max(0, stop-first)//2:max(first+1, stop)]
        cuts.append(max(candidates, key=lambda edge: (edge[3] >= .25, text[edge[0]-1] in _SENTENCE_END,
                                                       text[edge[0]-1].isspace(), edge[3], edge[0])))
    return [*cuts, (len(text), segment.end, word_count, 0.)]


def request_windows(segment):
    """Partition only the request view. The project retains its original record and words."""
    if not needs_windows(segment):
        return [segment]
    # A request may partition on source words, never on interpolated
    # display glyphs. Keep the parent and its editing timeline untouched.
    parent = segment
    timing = segment.caption_arbitration.get('word_timing') or {}
    degradation = segment.caption_arbitration.get('timing_degradation') or {}
    if timing.get('basis') in {'uniform_display_estimate', 'unavailable'} or degradation.get('display_estimates'):
        segment = replace(segment, words=[])
    elif timing.get('display_subdivision') == 'even_within_word':
        from .transcript_data import WordUnit
        units = [WordUnit(w['start_ms']/1000, w['end_ms']/1000, w['text'], segment.confidence)
                 for w in timing.get('measured_words') or ()]
        segment = replace(segment, words=units)
    edges = _word_edges(segment)
    if not edges:
        # An impossible density without word anchors must not fan out into
        # hundreds of chargeable guesses. Let the ordinary input-budget check
        # admit the intact row or isolate it, keeping its neighbours usable.
        from subtitle_core import MIN_SUBTITLE_SECONDS
        needed = (len(segment.text) + MAX_CHARACTERS - 1) // MAX_CHARACTERS
        if needed * MIN_SUBTITLE_SECONDS > segment.end - segment.start:
            return [parent]
    cuts = _cuts(segment, edges, len(segment.words))
    if not edges or any(right[0]-left[0] > MAX_CHARACTERS for left, right in zip(cuts, cuts[1:])):
        # Missing or conflicting word evidence supplies no acoustic cut. Estimate
        # positions only for the temporary request, leaving measured words untouched.
        text = segment.text
        first = len(text)-len(text.lstrip())+1
        edges = [(i, segment.start+(segment.end-segment.start)*i/len(text), 0, 0.)
                 for i in range(first, len(text.rstrip())) if not (text[i-1].isspace() and text[i].isspace())]
        cuts = _cuts(segment, edges, 0)
    if len(cuts) == 2:
        return [segment]
    fields = ('moss_text', 'firered_text', 'alternate_text', 'qwen_text', 'qwen_asr_text', 'firered_llm_text')
    matches = {name: SequenceMatcher(None, segment.text, getattr(segment, name),
                                     autojunk=len(segment.text) > 4096).get_matching_blocks()
               for name in fields if getattr(segment, name) and getattr(segment, name) != segment.text}
    windows = []
    for (a, left_time, first, _), (b, right_time, last, _) in zip(cuts, cuts[1:]):
        part = segment.text[a:b]
        values = {}
        for name in fields:
            reference = getattr(segment, name)
            if reference == segment.text:
                values[name] = part
                continue
            blocks = matches.get(name, ())
            left = 0 if a == 0 else next((j+a-i for i,j,n in blocks if i <= a < i+n), None)
            right = len(reference) if b == len(segment.text) else next((j+b-i for i,j,n in blocks if i < b <= i+n), None)
            values[name] = (reference[left:right] if left is not None and right is not None
                            and 0 <= right-left <= 2*MAX_CHARACTERS else '')
        windows.append(replace(segment, text=part, start=left_time, end=right_time,
            words=segment.words[first:last], moss_context='', alternate_context='',
            qwen_asr_context='', firered_llm_context='', final_text=part,
            caption_arbitration={'polish_request_span': (a, b),
                                 'polish_request_clock': 'source_word_intervals' if last > first else 'request_only_estimate'}, **values))
    return windows


def _window_binding(parent, span, start, end, receipt):
    from .task_journal import digest
    return digest([parent.segment_id, parent.speaker, list(span), round(start*1000), round(end*1000),
                   receipt.get('input_text'), receipt.get('response_state'), receipt.get('failure_category')])


def previous_proposal(text, receipt):
    """Only reproducible, non-overlapping edits may reappear as a suggestion."""
    from ..providers.response_json import reasoning_markup
    candidate = receipt.get('validated_text')
    if not isinstance(candidate, str) or not candidate.strip() or candidate == text or reasoning_markup(candidate):
        return text
    edits = []
    for item in receipt.get('accepted_edits') or ():
        if not isinstance(item, dict):
            return text
        span = item.get('actual_span') or (item.get('start'), item.get('end'))
        if not isinstance(span, (list, tuple)) or len(span) != 2:
            return text
        a, b = span
        target = item.get('to')
        if (type(a) is not int or type(b) is not int or not 0 <= a < b <= len(text)
                or text[a:b] != item.get('from') or not isinstance(target, str) or not target.strip()):
            return text
        edits.append((a,b,target))
    out, cursor = [], 0
    for a, b, replacement in sorted(edits):
        if a < cursor:
            return text
        out.extend((text[cursor:a], replacement))
        cursor = b
    out.append(text[cursor:])
    return candidate if ''.join(out) == candidate else text


def merge_window_answers(segment, answers):
    """Keep child receipts in their local coordinate system and project edits onto the parent."""
    key = segment.segment_id
    detail = dict(input_text=segment.text, window_speaker=segment.speaker, windows=[], accepted_edits=[], rejected_edits=[], new_suspects=[])
    parts = []
    failures = {}
    unassigned = []
    batches = 0
    for window, answer in answers:
        a, b = window.caption_arbitration['polish_request_span']
        original = segment.text[a:b]
        local = dict(answer.details.get(key) or {})
        text = answer.get(key, original) if key in answer.succeeded else original
        if text.strip() == original.strip():
            text = original
        else:
            text = original[:len(original)-len(original.lstrip())] + text.strip() + original[len(original.rstrip()):]
        parts.append(text)
        if key in answer.succeeded and key not in answer.failures:
            local.setdefault('response_state', 'validated')
        else:
            local.update(response_state='fallback', failure_category=answer.failures.get(key, 'coverage_mismatch'))
            # Never let a later malformed reply hide a possibly accepted request.
            if failures.get(key) not in UNCERTAIN or local['failure_category'] == 'submission_uncertain':
                failures[key] = local['failure_category']
        local['validated_text'] = text
        local.setdefault('input_text', original)
        local['window_binding'] = _window_binding(segment, (a,b), window.start, window.end, local)
        detail['windows'].append(dict(span=[a,b], start=window.start, end=window.end,
                                      clock=window.caption_arbitration['polish_request_clock'], receipt=local))
        for field in ('unreviewed_suspects', 'suspect_results', 'recall_gaps'):
            for item in local.get(field, ()):
                if isinstance(item, dict):
                    item = dict(item, source_window=[a,b])
                    if type(item.get('start')) is int and type(item.get('end')) is int:
                        item.update(start=a+item['start'], end=a+item['end'])
                detail.setdefault(field, []).append(item)
        for field in ('retrieved_candidates', 'sent_candidates'):
            for candidate in local.get(field, ()):
                # Match offsets of alternate recognizers belong to the local
                # input, which the full window receipt above keeps verbatim.
                entry = {k:v for k,v in candidate.items() if k != 'matches'}
                entry['source_window'] = [a,b]
                entry['matches'] = [dict(m, start=a+m['start'], end=a+m['end'])
                                    for m in candidate.get('matches', ())
                                    if m.get('asr_source') == 'text' and m.get('cue_id') == key
                                    and type(m.get('start')) is int and type(m.get('end')) is int
                                    and 0 <= m['start'] < m['end'] <= len(original)]
                detail.setdefault(field, []).append(entry)
        # Local edit offsets address the cleaned request text. Rebase only spans
        # whose original quote is still at that position in the parent's text.
        for field in ('accepted_edits', 'rejected_edits', 'new_suspects'):
            for row in local.get(field, ()):
                edit = dict(row)
                start, end = row.get('start'), row.get('end')
                quote = row.get('from') or row.get('surface') or row.get('quote')
                if not isinstance(quote, str) or not quote:
                    continue
                if not (type(start) is int and type(end) is int and 0 <= start < end <= len(original)
                        and original[start:end] == quote):
                    if original.count(quote) != 1:
                        continue
                    start = original.index(quote)
                    end = start + len(quote)
                edit.update(start=a+start, end=a+end, source_window=[a,b])
                if 'actual_span' in edit:
                    edit['window_actual_span'] = edit.pop('actual_span')
                detail[field].append(edit)
        unassigned.extend(dict(row, source_window=[a,b]) for row in answer.unassigned_new_suspects)
        batches += answer.batches
    detail['validated_text'] = ''.join(parts)
    detail['response_state'] = 'fallback' if failures else 'validated'
    if failures:
        detail['failure_category'] = failures[key]
    return detail, failures, unassigned, batches


# Only these failures prove that a new dispatch is safe on an ordinary resume.
UNSENT = frozenset({'connect_timeout', 'queue_timeout', 'provider_busy', 'rate_limit', 'rate_limited'})
UNCERTAIN = frozenset({'submission_uncertain', 'request_in_progress', 'transport_error', 'read_idle_timeout',
                       'read_timeout', 'timeout', 'total_timeout', 'connection', 'server_error', 'transient',
                       'provider_total_timeout', 'provider_inactivity_timeout', 'first_response_timeout',
                       'idle_timeout', 'connection_error', 'connection_reset', 'connection_aborted',
                       'chunkedencodingerror', 'connectionerror', 'timeouterror'})


def recorded_windows(parent, detail):
    """Check the saved partition before reusing even one child or rebuilding a request.

    A completed project can have no word grid. In that case the saved ranges
    still address the *same* text, never an edited or rescaled replacement.
    No previous proposal supplies request text or acoustic observations.
    """
    from math import isfinite
    previous = detail.get('windows')
    if (detail.get('input_text') != parent.text or detail.get('analysis_input_text', parent.text) != parent.text
            or not isinstance(previous, list) or len(previous) < 2
            or detail.get('window_speaker', parent.speaker) != parent.speaker):
        return []
    cursor, last, result = 0, parent.start, []
    seen, legacy = set(), set()
    for entry in previous:
        if not isinstance(entry, dict) or not isinstance(entry.get('receipt'), dict):
            return []
        span, begin, end = entry.get('span'), entry.get('start'), entry.get('end')
        if (not isinstance(span, (tuple, list)) or len(span) != 2 or any(type(v) is not int for v in span)
                or span[0] != cursor or not 0 < span[1] - cursor <= MAX_CHARACTERS or span[1] > len(parent.text)
                or any(type(v) not in (int, float) or not isfinite(v) for v in (begin, end))
                or abs(begin - last) > .001 or not 0 < end - begin <= MAX_SECONDS + .001
                or end > parent.end + .001):
            return []
        text = parent.text[cursor:span[1]]
        prior = entry['receipt']
        state, category = prior.get('response_state'), prior.get('failure_category')
        if (not text.strip() or prior.get('input_text') != text or prior.get('analysis_input_text', text) != text
                or state not in ('validated', 'validated_with_pending_optional_metadata', 'fallback')
                or category is not None and not isinstance(category, str)
                or (state == 'fallback') != bool(category)):
            return []
        if 'window_binding' in prior:
            if prior['window_binding'] != _window_binding(parent, span, begin, end, prior):
                return []
        else:
            legacy.add(text)
        if text in seen and text in legacy:
            return []  # identical old phrases without their own unique receipt
        seen.add(text)
        result.append(replace(parent, text=text, final_text=text, start=begin, end=end, words=[],
            moss_context='', alternate_context='', qwen_asr_context='', firered_llm_context='',
            moss_text=text, firered_text='', alternate_text='', qwen_text='', qwen_asr_text='', firered_llm_text='',
            caption_arbitration={'polish_request_span': tuple(span), 'polish_request_clock': 'request_only_estimate'}))
        cursor, last = span[1], end
    return result if cursor == len(parent.text) and abs(last - parent.end) <= .001 else []
