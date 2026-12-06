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
    edges = _word_edges(segment)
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


def merge_window_answers(segment, answers):
    """Keep child receipts in their local coordinate system and project edits onto the parent."""
    key = segment.segment_id
    detail = dict(input_text=segment.text, windows=[], accepted_edits=[], rejected_edits=[], new_suspects=[])
    parts = []
    failures = {}
    unassigned = []
    batches = 0
    for window, answer in answers:
        a, b = window.caption_arbitration['polish_request_span']
        original = segment.text[a:b]
        local = answer.details.get(key, {})
        text = answer.get(key, original) if key in answer.succeeded else original
        if text.strip() == original.strip():
            text = original
        else:
            text = original[:len(original)-len(original.lstrip())] + text.strip() + original[len(original.rstrip()):]
        parts.append(text)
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
        failures.update(answer.failures)
        unassigned.extend(dict(row, source_window=[a,b]) for row in answer.unassigned_new_suspects)
        batches += answer.batches
    detail['validated_text'] = ''.join(parts)
    detail['response_state'] = 'fallback' if failures else 'validated'
    return detail, failures, unassigned, batches
