"""Which reviewing recognisers count as witnesses for a line, and what they may change.

A line is written by one recogniser. Two others may have heard the same stretch.
The rules (2026-12-26), each measured on recordings with human transcripts:

* A witness is another *model*, not another slot: the line's own writer, a second
  slot holding the same model, and a model that did not listen to this stretch
  are no witness.
* Nothing replaces a whole line. Only the exact characters on which two witnesses
  agree can change, and only in place.
* What is likely to go wrong is kept as written and listed for the user, with
  what each model heard: names, numbers, two people talking at once, a line that
  would change a lot, and a spelling the rest of the film uses consistently.
"""
from __future__ import annotations

from bisect import bisect_left
from collections import Counter

VERSION = 'review-decision-v1'
# The witness has to have listened to at least this share of the line.
MIN_WINDOW_SHARE = .5
TIME_SLACK_SECONDS = .3
# More of the line than this changing at once is another sentence, not a slip.
LARGE_CHANGE_SHARE = .4
LARGE_CHANGE_MIN_CHARACTERS = 3
NEGATIONS = frozenset('不没别无未非勿莫甭')
REASONS = {
    'overlap': '两个人同时在说话',
    'large_change': '这一行改动太多',
    'name': '涉及词库里的名字',
    'number': '数字听得不一样',
    'steady_spelling': '全片都这样写，可能是名字',
    'negation': '改动会把意思反过来',
}


def writer_family(segment):
    """The model that wrote the line, or None when the row does not say."""
    from ..subtitle_rules.polishing import _api_family, _recorded_family
    models = (getattr(segment, 'caption_arbitration', None) or {}).get('source_models')
    if models is not None:
        return _recorded_family(models.get('primary'))
    source = str(getattr(segment, 'primary_source', '') or '').split('+')[0]
    if source.startswith('moss'):
        return 'moss'
    if source.startswith('firered'):
        return 'firered'
    if source.endswith('-primary'):
        backend = source[:-len('-primary')]
        return _api_family() if backend == 'api' else _recorded_family(backend) or backend or None
    return _recorded_family(source) or ('moss' if getattr(segment, 'moss_text', '') else None)


def slot_families():
    """(model in the timeline slot, model in the review slot) as they really are."""
    import subtitle_core as core
    from ..subtitle_rules.polishing import _recorded_family, _review_family
    timeline = str(getattr(core, 'FIRERED_ASR_BACKEND', '') or '').strip()
    # 'local' is FireRed here and Qwen in the review slot; aligners repeat the
    # line's own text and never reach this slot as text.
    timeline = 'firered' if timeline in ('', 'local') else _recorded_family(timeline)
    return timeline, _review_family()


def evidence_families(segment, defaults=None):
    from ..subtitle_rules.polishing import _recorded_family
    models = (getattr(segment, 'caption_arbitration', None) or {}).get('source_models')
    if models is not None:
        return _recorded_family(models.get('timeline')), _recorded_family(models.get('review'))
    timeline, review = defaults or slot_families()
    coverage = (getattr(segment, 'caption_arbitration', None) or {}).get('source_coverage') or {}
    if len(coverage) == 1:
        review = _recorded_family(next(iter(coverage)))
    return timeline, review


def _window_share(segment):
    """Part of the line the reviewing model listened to; None when not recorded."""
    coverage = (getattr(segment, 'caption_arbitration', None) or {}).get('source_coverage') or {}
    left, right = segment.start * 1000, segment.end * 1000
    if not coverage or right <= left:
        return None
    best = 0.0
    for windows in coverage.values():
        covered, reached = 0.0, left
        for row in sorted(windows or (), key=lambda item: item.get('start_ms') or 0):
            begin = max(reached, float(row.get('start_ms') or 0))
            end = min(right, float(row.get('end_ms') or 0))
            if end > begin:
                covered += end - begin
                reached = end
        best = max(best, covered / (right - left))
    return best


class ReviewGate:
    """One film's review rules; build it once, ask it per line."""

    def __init__(self, segments, *, timeline_tokens=None, terms=None, families=None):
        from subtitle_core import content_exact, simplify_chinese
        from ..subtitle_rules.language_rules import is_japanese
        self._content = content_exact
        # Japanese kanji are not traditional Chinese: compare as written.
        self._simplify = (lambda text: text) if is_japanese() else simplify_chinese
        self.timeline_family, self.review_family = families or slot_families()
        self.film = '\n'.join(content_exact(row.text) for row in segments)
        self._counts = {}
        self.terms = tuple(term for term in (content_exact(value) for value in (
            confirmed_terms() if terms is None else terms)) if len(term) >= 2)
        self._terms_here = tuple(term for term in self.terms if term in self.film)
        self.characters, self.starts = self._timeline(timeline_tokens)

    # -- who heard this line ---------------------------------------------------
    def witnesses(self, segment, evidence):
        """({'firered': text or '', 'qwen': text or ''}, {slot: why it does not count})."""
        writer = writer_family(segment)
        texts, notes = {}, {}
        seen = {writer}
        families = evidence_families(segment, (self.timeline_family, self.review_family))
        for slot, family in zip(('firered', 'qwen'), families):
            text = str(evidence.get(slot) or '')
            if text and (not family or family in ('review', 'off')):
                notes[slot] = 'unverified_model'
                text = ''
            elif text and family in seen:
                notes[slot] = 'same_model_as_the_line' if family == writer else 'same_model_as_the_other_witness'
                text = ''
            elif text and slot == 'qwen':
                share = _window_share(segment)
                if share is not None and share < MIN_WINDOW_SHARE:
                    notes[slot] = 'did_not_listen_to_this_stretch'
                    text = ''
            if text:
                seen.add(family)
            texts[slot] = text
        return texts, notes

    # -- where the timeline model heard it -------------------------------------
    def _timeline(self, tokens):
        characters = []
        for token in tokens or ():
            if token.get('source') == 'qwen-forced-aligner':
                return [], []
            text = self._content(self._simplify(token.get('text', '')))
            try:
                start, end = float(token['start']), float(token['end'])
            except (KeyError, TypeError, ValueError):
                continue
            for index, character in enumerate(text):
                characters.append((start + (end - start) * (index + .5) / len(text), character))
        characters.sort(key=lambda row: row[0])
        return characters, [row[0] for row in characters]

    def _heard_elsewhere(self, segment, reference, first, last):
        """True when these characters of the timeline model lie outside the line."""
        if not self.characters or last <= first:
            return False
        left = bisect_left(self.starts, segment.start - 2.0)
        right = bisect_left(self.starts, segment.end + 2.0)
        near = self.characters[left:right]
        joined = ''.join(row[1] for row in near)
        reference = self._content(self._simplify(reference))
        middle = (segment.start + segment.end) / 2
        best, at = None, joined.find(reference) if reference else -1
        while at >= 0:
            distance = abs((near[at][0] + near[at + len(reference) - 1][0]) / 2 - middle)
            if best is None or distance < best[0]:
                best = (distance, at)
            at = joined.find(reference, at + 1)
        if best is None:
            return False                      # no place on record: no objection
        times = [row[0] for row in near[best[1] + first:best[1] + last]]
        return any(time < segment.start - TIME_SLACK_SECONDS or time > segment.end + TIME_SLACK_SECONDS
                   for time in times)

    # -- what may change -------------------------------------------------------
    def _count(self, piece):
        if piece not in self._counts:
            self._counts[piece] = self.film.count(piece) if piece else 0
        return self._counts[piece]

    def _steady_spelling(self, primary, edit):
        """The film writes this word the same way again and again, with its neighbour."""
        start, end, old, new = edit['start'], edit['end'], edit['from'], edit['to']
        left, right = primary[max(0, start - 1):start], primary[end:end + 1]

        def most(piece):
            grams = ([left + piece] if left else []) + ([piece + right] if right else [])
            return max([self._count(gram) for gram in grams + ([piece] if len(piece) >= 2 else [])] or [0])
        return most(old) >= most(new) + 2

    def _touches_name(self, primary, edit):
        """The change would alter a confirmed name, unless it writes one."""
        start, end = edit['start'], edit['end']
        corrected = primary[:start] + edit['to'] + primary[end:]
        for term in self.terms:
            at = corrected.find(term)
            while at >= 0:
                if at < start + len(edit['to']) and at + len(term) > start:
                    return False
                at = corrected.find(term, at + 1)
        for term in self._terms_here:
            at = primary.find(term)
            while at >= 0:
                if at < end and at + len(term) > start:
                    return True
                at = primary.find(term, at + 1)
        return False

    def judge(self, segment, primary, edits, references, alignments=()):
        """Split agreed changes into (apply, held for the user, reported although applied)."""
        from ..subtitle_rules.text_similarity import phonetic_text
        apply, held, report = [], [], []
        # 說 against 说 is the same word in the other script, not a disagreement.
        words = [row for row in edits if self._simplify(row['from']) != self._simplify(row['to'])]
        total = sum(row['end'] - row['start'] for row in words)
        large = total >= LARGE_CHANGE_MIN_CHARACTERS and total > len(primary) * LARGE_CHANGE_SHARE
        for edit in edits:
            if primary[edit['start']:edit['end']] != edit['from']:
                continue                      # not a place in this line
            first, last = _reference_span(alignments[0], edit) if alignments else (0, 0)
            if self._heard_elsewhere(segment, references[0], first, last):
                continue
            if edit not in words:
                apply.append(edit)
                continue
            reason = None
            if getattr(segment, 'overlapping_speaker_conflict', False):
                reason = 'overlap'
            elif large:
                reason = 'large_change'
            elif self._touches_name(primary, edit):
                reason = 'name'
            elif (phonetic_text(edit['from']) == phonetic_text(edit['to'])
                    and self._steady_spelling(primary, edit)):
                reason = 'steady_spelling'
            if reason:
                held.append(dict(edit, reason=reason, applied=False))
                continue
            apply.append(edit)
            if (set(edit['from']) & NEGATIONS) != (set(edit['to']) & NEGATIONS):
                report.append(dict(edit, reason='negation', applied=True))
        return apply, held, report

    def number_dispute(self, primary, texts):
        """Both witnesses give the same amounts and the line gives others."""
        from ..subtitle_rules.text_rules import numeral_token_keys
        if not (texts.get('firered') and texts.get('qwen')):
            return None
        heard = numeral_token_keys(texts['firered'])
        if heard != numeral_token_keys(texts['qwen']):
            return None
        written = numeral_token_keys(primary)
        if written == heard or not (written and heard):
            return None
        return {'reason': 'number', 'applied': False, 'from': '、'.join(sorted(written)), 'to': '、'.join(sorted(heard))}


def _reference_span(alignment, edit):
    """Character range of the reference that stands at an edit of the line."""
    position, first, last = 0, None, None
    for start, end, _old, new in alignment or ():
        inside = start < edit['end'] and end > edit['start']
        if new:
            if inside:
                first = position if first is None else first
                last = position + 1
            position += len(new)
    return (first or 0, last or 0) if first is not None else (0, 0)


def confirmed_terms():
    """Names the user confirmed for this task."""
    try:
        from ..glossary.terminology import runtime_snapshot
        return tuple(getattr(runtime_snapshot(), 'canonical_terms', ()) or ())
    except Exception:
        return ()


def replace_in_place(text, edits):
    """Apply content-character edits to a line without touching anything else in it."""
    from ..subtitle_rules.text_rules import _CONTENT_RE
    places = [index for match in _CONTENT_RE.finditer(text) for index in range(*match.span())]
    pieces, reached = [], 0
    for edit in sorted(edits, key=lambda row: row['start']):
        start, end = places[edit['start']], places[edit['end'] - 1] + 1
        pieces += [text[reached:start], edit['to']]
        reached = end
    return ''.join(pieces) + text[reached:]


def heard_note(evidence, limit=40):
    """「另外两个模型听到…」 for a review item; '' when nobody else heard anything."""
    texts = [str(evidence.get(slot) or '').strip() for slot in ('firered', 'qwen')]
    texts = [text if len(text) <= limit else text[:limit] + '…' for text in texts if text]
    if not texts:
        return ''
    if len(texts) == 2 and texts[0] == texts[1]:
        return f'另外两个模型都听到「{texts[0]}」'
    return '另外的模型听到' + '、'.join(f'「{text}」' for text in texts)


def pending_items(segments):
    """[(line, detail)] for the user's list; the same change is listed once with its count."""
    groups = {}
    for row in segments:
        for item in (row.caption_arbitration or {}).get('pending_review') or ():
            key = (item['reason'], item['from'], item['to'], row.segment_id if item['reason'] in ('large_change', 'overlap', 'number') else None)
            groups.setdefault(key, []).append(row)
    items = []
    for (reason, old, new, _line), rows in groups.items():
        first = rows[0]
        evidence = (first.caption_arbitration or {}).get('independent_input_evidence') or {}
        change = f'「{old}」已改成「{new}」' if reason == 'negation' else f'字幕写「{old}」，另外两个模型听成「{new}」'
        detail = f'{change}（{REASONS[reason]}）。{heard_note(evidence)}'
        if len(rows) > 1:
            detail += f'。全片还有 {len(rows) - 1} 处一样的'
        items.append((first, detail))
    return items


def pending_counts(segments):
    return dict(Counter(item['reason'] for row in segments
                        for item in (row.caption_arbitration or {}).get('pending_review') or ()))
