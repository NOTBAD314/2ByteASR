"""Recorded and stand-in answers for the Chinese line-break request (2026-12-23).

Chinese grouping sends the text and expects the lines back; the recordings and
the offline stand-ins keep content offsets. These two helpers translate.
"""
import json

from ..subtitle_rules.text_rules import content_exact, display_length


def full_request(body, events):
    """The local request (segments, offsets, constraints) behind a wire request."""
    if 'text' not in body:
        return body
    wanted = content_exact(body['text'])
    for event in reversed(events):
        request = event.get('request_body')
        if event.get('event') == 'grouping_request_contract' and content_exact(request['source_text']) == wanted:
            return request
    raise LookupError('no recorded request for this text')


def recorded_cuts(batches, segments):
    """{segment id: cuts inside or at the end of it, from its first character}.

    The recordings were made when every 32nd or 40th row ended a batch; batches
    now end at a pause, so an answer is put together row by row.
    """
    length = {row['segment_id'] if 'segment_id' in row else row['id']: display_length(row['text']) for row in segments}
    found = {}
    for batch in batches:
        cursor = 0
        for key in batch['source_segment_ids']:
            found[key] = [cut-cursor for cut in batch['model_boundaries'] if cursor < cut <= cursor+length[key]]
            cursor += length[key]
    return found


def replayed(request, cuts_by_row):
    """The recorded cuts of the rows in ``request``, closing one included."""
    cuts, cursor = set(), 0
    for row in request['segments']:
        cuts.update(cursor+cut for cut in cuts_by_row[row['id']])
        cursor += display_length(row['text'])
    return sorted(cuts | {cursor})


def answer(body, boundaries):
    """``boundaries`` (content offsets, closing one included) in the form ``body`` asks for."""
    if 'text' not in body:
        return json.dumps(dict(boundaries=list(boundaries)), separators=(',', ':'))
    cuts, lines, count = set(boundaries), [''], 0
    for char in body['text']:
        if char in '\n／':
            continue
        if count in cuts and lines[-1] and display_length(char):
            lines.append('')
        lines[-1] += char
        count += display_length(char)
    return json.dumps(dict(lines=lines), ensure_ascii=False)
