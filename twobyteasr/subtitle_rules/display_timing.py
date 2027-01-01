"""Distinguish source acoustic overlap from editorial display tails.

Unknown evidence is retained for review. No text, speaker, or cue is removed.
"""
from __future__ import annotations

from twobyteasr.projects.document_read import read_cues, read_fields, read_records_only

import math
import re
import statistics
from copy import copy


def _speaker_view(project, speaker_id, views=None):
    """``project`` seeing only evidence rows of ``speaker_id`` (or unlabeled).

    ``views`` memoizes one view per speaker for a whole-project pass; building
    the filtered evidence for every cue was O(cues x evidence rows)."""
    if views is not None and speaker_id in views:
        return views[speaker_id]
    view = copy(project)
    from ..projects.document_read import root_of
    if root_of(project) is not None:
        view.cues = read_cues(project)
        view.studio_state = read_fields(project,'studio_state')
        view.generation_metadata = read_fields(project,'generation_metadata')
    view.asr_evidence = {ref: row for ref, row in project.asr_evidence.items()
                        if not row.get('speaker_id') or row['speaker_id'] == speaker_id}
    if views is not None:
        views[speaker_id] = view
    return view


def project_word_boundaries(project, cue, *, views=None, cue_by_id=None):
    """Read measured cue boundaries in the current display clock.

    A saved complete alignment can still prove an unchanged first/last token
    after a spelling edit in the middle. A lone raw word or estimated spacing
    cannot. This never writes back to the immutable recognition evidence.
    """
    if not all(hasattr(project, key) for key in ('render_settings', 'studio_state')) or (
            'cues' not in vars(project) and not getattr(project, '_caption_revision', None)
            and not hasattr(type(project), 'cues')):
        return None, None
    from ..recognition.cue_word_alignment import cue_words, content_positions
    from ..recognition.word_timing_provenance import estimated_word_timing
    view = _speaker_view(project, cue.speaker_id, views)
    # A display-tail suggestion is a read path, not an implicit alignment job.
    from ..timeline.studio_edit_sequence import source_cue_id_of
    canonical = cue_by_id.get(source_cue_id_of(cue.id), cue) if cue_by_id is not None else None
    words, reason = cue_words(view, cue, allow_realign=False, source_cue=canonical)
    if words and reason in ('exact_token_text', 'derived_term_source_span'):
        return min(w.start_ms for w in words), max(w.end_ms for w in words)
    receipt = read_fields(project, 'studio_state').get('caption_timeline', {}).get('instances', {}).get(cue.id, {})
    rows = receipt.get('words') or []
    if not rows or receipt.get('word_alignment') not in ('exact_token_text', 'derived_term_source_span'):
        return None, None
    if not receipt.get('acoustic_word_observation') and any(
            estimated_word_timing(view.asr_evidence.get(ref, {})) and not
            (view.asr_evidence.get(ref, {}).get('caption_arbitration') or {}).get('acoustic_words')
            for ref in cue.evidence_refs):
        return None, None
    normalize = lambda text: ''.join(c for _, c in content_positions(text))
    source = normalize(receipt.get('text', ''))
    if not source or ''.join(normalize(w['text']) for w in rows) != source:
        return None, None
    text = normalize(cue.text)
    first, last = normalize(rows[0]['text']), normalize(rows[-1]['text'])
    return (rows[0]['start_ms'] if first and text.startswith(first) else None,
            rows[-1]['end_ms'] if last and text.endswith(last) else None)


def project_frame_ms(project):
    rates=[float(asset.video_metadata.get("fps") or 0) for asset in project.media_pool]
    fps=next((rate for rate in rates if 1<=rate<=240),float(project.render_settings.get("fps") or 30))
    return 1000/max(1,min(240,fps))


def _evidence_points(project,cue,keys):
    points=[]
    for ref in cue.evidence_refs:
        row=project.asr_evidence.get(ref,{})
        if row.get('speaker_id') and row['speaker_id'] != cue.speaker_id:
            continue
        for key in keys:
            for item in row.get(key,[]) if isinstance(row.get(key),list) else []:
                if not isinstance(item,dict):continue
                try:
                    a=float(item['start_ms']) if 'start_ms' in item else float(item['start'])*1000
                    b=float(item['end_ms']) if 'end_ms' in item else float(item['end'])*1000
                except (KeyError,TypeError,ValueError):continue
                if math.isfinite(a+b) and b>a:points.append((round(a),round(b)))
    return sorted(set(points))


def independent_overlap_verified(project,left,right):
    """MOSS overlap or mono VAD alone is not independent simultaneous speech."""
    spans=[]
    for cue,other in ((left,right),(right,left)):
        independent=[]
        for ref in cue.evidence_refs:
            row=project.asr_evidence.get(ref,{})
            if other.id in (row.get('verified_overlap_with') or []):
                return True
            if row.get('speaker_independent') is True:
                independent.extend(_evidence_points(project,cue,('independent_speech_intervals',)))
        spans.append(independent)
    return classify_overlap(*spans)=='acoustic' if all(spans) else False


def _verified_overlap_pairs(project, cues=None):
    """Overlapping cue pairs with independent simultaneous-speech evidence.

    Sweeps cues by start time: only time-overlapping pairs can qualify, so
    this is O(cues + overlaps) instead of checking every pair (50 million at
    10,000 captions). The check is symmetric; callers test both orders."""
    ordered = sorted(read_cues(project) if cues is None else cues, key=lambda c: (c.start_ms, c.end_ms))
    verified = set()
    for index, a in enumerate(ordered):
        for later in range(index+1, len(ordered)):
            b = ordered[later]
            if b.start_ms >= a.end_ms:
                break
            if (min(a.end_ms,b.end_ms) > max(a.start_ms,b.start_ms)
                    and independent_overlap_verified(project,a,b)):
                verified.add((a.id, b.id))
    return verified


def _overlapping_ids(project):
    """A cue intersects an earlier span or reaches past the next start.

    Keep the furthest end, including nested spans. A shared endpoint alone
    does not trigger protect_intervals. Hidden cues can only overestimate
    this set, never exclude a visible pair.
    """
    ordered = sorted(read_records_only(project), key=lambda row: row.start_ms)
    wanted = set()
    end = None
    for index, row in enumerate(ordered):
        if ((end is not None and end > row.start_ms)
                or (index + 1 < len(ordered) and ordered[index + 1].start_ms < row.end_ms)):
            wanted.add(row.id)
        if end is None or row.end_ms > end:
            end = row.end_ms
    return wanted


def project_display_tail_plan(project, *, editorial_only=False):
    from .display_continuity import visible_display_cues, boundary_blocked, continuity_successors, layout_cues
    candidates = _overlapping_ids(project)
    if not candidates:
        return _tail_result({}, [])
    receipts=read_fields(project, 'studio_state').get('caption_timeline',{}).get('instances',{})
    cues = list(read_cues(project))
    # Non-overlapping neighbours still participate in continuity and third
    # caption checks. Only the acoustic evidence is limited to candidates.
    visible=visible_display_cues(project, cues)
    successors=continuity_successors(layout_cues(project,visible),positions=False)
    by_visible={c.id:c for c in visible}
    rows=[dict(continuity_successor_start_ms=by_visible[successors[c.id]].start_ms if c.id in successors else None,
               id=c.id,start_ms=c.start_ms,end_ms=c.end_ms,speaker=c.speaker_id,text=c.text,
               timing_locked=boundary_blocked(c,receipts.get(c.id,{})) or c.speaker_id in read_fields(project, 'studio_state').get('locked_speakers',()),
               preserve_overlap=bool(c.transform.get('position_locked') or c.transform.get('preserve_overlap')
                                     or c.transform.get('protected_start') or receipts.get(c.id,{}).get('protected_start')),
               display_handoff=c.transform.get('display_handoff',{})) for c in visible]
    by_id={c.id:c for c in cues}
    overlapping = [cue for cue in visible if cue.id in candidates]
    views = {}
    boundaries = {} if editorial_only else {c.id: project_word_boundaries(project, c, views=views, cue_by_id=by_id) for c in overlapping}
    acoustic={c.id:project_acoustics(project,c,boundaries=boundaries.get(c.id,(None,None))) for c in overlapping}
    verified = set() if editorial_only else _verified_overlap_pairs(project, overlapping)
    changes,audit=protect_intervals(rows,acoustic,word_boundaries=boundaries,verified_pairs=verified)
    frame=project_frame_ms(project)
    labels={}  # the first speaker entry with that id names it
    for speaker in project.speakers:
        labels.setdefault(speaker.id, speaker.name or speaker.id)
    for pair in audit:
        left,right=by_id[pair['left']],by_id[pair['right']]
        pair.update(raw_labels=[left.speaker_id,right.speaker_id],
                    display_labels=[labels.get(c.speaker_id,c.speaker_id) for c in (left,right)],
                    cue_before=[[left.start_ms,left.end_ms],[right.start_ms,right.end_ms]],frame_ms=frame,
                    independently_verified=False if editorial_only else independent_overlap_verified(project,left,right))
        if pair['classification'] == 'acoustic' and not pair['independently_verified']:
            pair.update(classification='source_overlap_unverified', review_required=False)
        if left.id in changes:
            pair.update(boundary_ms=changes[left.id], boundary_source='incoming_cue_or_measured_speech_end')
    return _tail_result(changes, audit)


def _tail_result(changes, audit):
    report=dict(policy_version=5,status='applied',pairs_before=audit,changed_ends=changes,
                counts={name:sum(p['classification']==name for p in audit) for name in
                        ('display_compensation','acoustic','uncertain','source_overlap_unverified','bounded_display_hold','editorial_handoff')},
                source='measured cue words before coarse source intervals; unknown overlap retained')
    return changes,report


def classify_overlap(left_spans, right_spans):
    if not left_spans or not right_spans:
        return "uncertain"
    if any(min(b, d) > max(a, c) for a, b in left_spans for c, d in right_spans):
        return "acoustic"
    if max(b for _, b in left_spans) <= min(a for a, _ in right_spans):
        return "display_compensation"
    if max(b for _, b in right_spans) <= min(a for a, _ in left_spans):
        return "display_compensation"
    return "uncertain"


def protect_intervals(rows, acoustic, *, word_boundaries=None, verified_pairs=()):
    """Return end-only changes and a pre-change cross-speaker overlap audit."""
    ends = {row["id"]: row["end_ms"] for row in rows}
    audit = []
    ordered = sorted(rows, key=lambda row: (row["start_ms"], row["end_ms"], row["id"]))
    import heapq
    active_ends=[]
    active_counts={}
    for row in ordered:
        while active_ends and active_ends[0] <= row['start_ms']:
            heapq.heappop(active_ends)
        heapq.heappush(active_ends,row['end_ms'])
        active_counts[row['id']]=len(active_ends)
    from .display_continuity import MAX_GAP_MS, VERSION
    successor_starts = {(row['speaker'],row['start_ms']) for row in rows}
    for index, left in enumerate(ordered):
        tail = left.get('display_handoff') or {}
        base = tail.get('base_display_interval_ms',[])
        held = (tail.get('version') == VERSION and len(base) == 2
                and tail.get('display_interval_ms') == [left['start_ms'],left['end_ms']]
                and 0 <= left['end_ms']-base[1] <= MAX_GAP_MS
                and (left['speaker'],left['end_ms']) in successor_starts)
        for later in range(index+1, len(ordered)):
            right = ordered[later]
            if right["start_ms"] >= left["end_ms"]:
                break
            if left.get('timing_locked'):
                continue
            a, b = acoustic.get(left["id"], []), acoustic.get(right["id"], [])
            kind = classify_overlap(a, b)
            left_word_end = (word_boundaries or {}).get(left['id'], (None, None))[1]
            right_word_start = (word_boundaries or {}).get(right['id'], (None, None))[0]
            measured = left_word_end is not None and right_word_start is not None
            if measured:
                kind = 'display_compensation' if left_word_end <= right_word_start else 'acoustic'
            verified = ((left['id'],right['id']) in verified_pairs or
                        (right['id'],left['id']) in verified_pairs)
            if verified:
                kind = 'acoustic'
            acoustic_kind = kind
            hold_only = held and right['start_ms'] >= base[1]
            if hold_only:
                kind = 'bounded_display_hold'
            third=(active_counts[right['id']]>2 or
                   later+1<len(ordered) and ordered[later+1]['start_ms']<left['end_ms'])
            same_flow = left.get('continuity_successor_start_ms') is not None
            handoff_reason = ('same_flow_continuation_preserved' if same_flow else
                              editorial_handoff_reason(left, right, third=third) if not held else '')
            ordered_speech = measured or (a and b and max(end for _, end in a) <= min(start for start, _ in b))
            if handoff_reason == 'bounded_tail_handoff' and kind == 'display_compensation' and ordered_speech and not verified:
                kind = 'editorial_handoff'
                ends[left['id']] = min(ends[left['id']], right['start_ms'])
            if left["speaker"] != right["speaker"]:
                audit.append({"left": left["id"], "right": right["id"], "classification": kind,
                              'source_classification': acoustic_kind,
                              'has_bounded_display_hold': held, 'hold_only_overlap':hold_only,
                              'display_decision': handoff_reason or 'retain_overlap',
                              'display_adjustment_ms': ends[left['id']]-left['end_ms'],
                              'review_required': False,
                              "left_acoustic": a, "right_acoustic": b,
                              "word_boundaries_ms": [left_word_end, right_word_start],
                              "evidence_kind": 'measured_cue_words' if measured else 'source_intervals',
                              "overlap_ms": min(left["end_ms"], right["end_ms"]) - right["start_ms"]})
            if held or same_flow:
                continue
            if kind == 'editorial_handoff':
                continue
            if kind == "display_compensation" and ordered_speech:
                if right["start_ms"] > left["start_ms"]:
                    # An incoming display can start before its actual speech.
                    # Remove reading tails without cutting the outgoing word.
                    boundary = max(right['start_ms'], left_word_end) if measured else right['start_ms']
                    ends[left["id"]] = min(ends[left["id"]], boundary)
            elif not verified and left_word_end is not None and left_word_end > left['start_ms']:
                # Even when voices really overlap, the outgoing caption need
                # not linger after its last measured word. The speech overlap
                # itself remains intact; only the added display tail is cut.
                boundary = max(right['start_ms'], left_word_end)
                ends[left['id']] = min(ends[left['id']], boundary)
    return {row["id"]: ends[row["id"]] for row in rows if ends[row["id"]] != row["end_ms"]}, audit


def editorial_handoff_reason(left, right, *, third=False):
    """An editorial reading choice, independent of simultaneous-speech proof."""
    if left['speaker'] == right['speaker']:
        return ''
    if any(row.get('timing_locked') or row.get('preserve_overlap') for row in (left,right)):
        return 'manual_overlap_preserved'
    overlap = left['end_ms']-right['start_ms']
    if not 0 < overlap <= 200 or right['end_ms'] <= left['end_ms']:
        return 'sustained_or_contained_overlap'
    from .grouping_syntax import INDEPENDENT_RESPONSES
    texts=[re.sub(r'[\W_]+','',row.get('text',''),flags=re.UNICODE) for row in (left,right)]
    if any(not text or text in INDEPENDENT_RESPONSES or len(text)<=3 for text in texts):
        return 'independent_response_or_unknown_text'
    durations=[row['end_ms']-row['start_ms'] for row in (left,right)]
    if overlap > min(durations)*.2:
        return 'substantial_fraction_overlap'
    available=right['start_ms']-left['start_ms']
    # At most 200ms / 15% reading loss; the outgoing text keeps >=12 chars/s
    # with a 600ms floor. A short readable reply never borrows the next onset.
    if available < max(600,len(texts[0])*1000/12) or overlap > durations[0]*.15:
        return 'insufficient_outgoing_reading_time'
    if third:
        return 'third_caption_overlap'
    return 'bounded_tail_handoff'


_MEASURED_BOUNDARY_BASES = {"provider_word", "forced_aligner_word", "firered_word",
                            "firered_ctc_measured", "aligner_words", "provider_words"}


def begin_display_receipts(cues, grouped):
    if len(cues) != len(grouped) or any(
        (cue.speaker, cue.text) != (source.speaker, source.text) for cue, source in zip(cues, grouped)
    ):
        return
    for cue, source in zip(cues, grouped):
        pre_display = [round(source.start * 1000), round(source.end * 1000)]
        basis = [getattr(source, f"{edge}_timing_basis", "unknown") for edge in ("start", "end")]
        cue.display_timing_receipt = {
            "version": 1,
            "pre_display_ms": pre_display,
            "acoustic_ms": [stamp if kind in _MEASURED_BOUNDARY_BASES else None
                            for stamp, kind in zip(pre_display, basis)],
            "timing_basis": basis,
            "display_ms": pre_display,
            "adjustments": [],
        }
        words = getattr(source, "acoustic_word_spans", None)
        if words and words.get("text") == cue.text:
            from copy import deepcopy
            cue.display_timing_receipt["acoustic_word_spans"] = deepcopy(words)
    ordered = sorted(cues, key=lambda cue: (cue.start, cue.end, cue.speaker))
    last_by_speaker = {}
    for cue in ordered:
        previous = last_by_speaker.get(cue.speaker)
        if previous is not None:
            end = previous.display_timing_receipt["acoustic_ms"][1]
            start = cue.display_timing_receipt["acoustic_ms"][0]
            if end is not None and start is not None and start - end >= 180:
                previous.display_timing_receipt["measured_pause_after_ms"] = start - end
        last_by_speaker[cue.speaker] = cue


def record_display_receipts(cues, phase):
    for cue in cues:
        receipt = getattr(cue, "display_timing_receipt", None)
        if not receipt:
            continue
        before = receipt["display_ms"]
        after = [round(cue.start * 1000), round(cue.end * 1000)]
        if before != after:
            receipt["adjustments"].append({"phase": phase, "before_ms": before, "after_ms": after})
            receipt["display_ms"] = after
        receipt["net_adjustment_ms"] = [stamp - base for stamp, base in zip(after, receipt["pre_display_ms"])]


def final_display_overlaps(cues):
    from collections import Counter

    counts = Counter()
    pairs = []
    active = []
    for cue in sorted(cues, key=lambda row: (row.start, row.end, row.cue_id)):
        active = [left for left in active if left.end > cue.start + 1e-6]
        for left in active:
            left_end = getattr(left, "display_timing_receipt", {}).get("acoustic_ms", (None, None))[1]
            right_start = getattr(cue, "display_timing_receipt", {}).get("acoustic_ms", (None, None))[0]
            scope = "same_speaker" if left.speaker == cue.speaker else "different_speaker"
            evidence = ("unknown" if left_end is None or right_start is None
                        else "acoustic_overlap" if left_end > right_start else "display_only")
            counts[f"{scope}:{evidence}"] += 1
            if len(pairs) < 200:
                pairs.append({"left": left.cue_id, "right": cue.cue_id, "scope": scope, "evidence": evidence,
                              "review_required": scope == "same_speaker" and evidence == "unknown",
                              "overlap_ms": round((min(left.end, cue.end) - cue.start) * 1000)})
        active.append(cue)
    return {"counts": dict(counts), "pairs": pairs}


def project_acoustics(project, cue, *, boundaries=None):
    start, end = project_word_boundaries(project, cue) if boundaries is None else boundaries
    if start is not None and end is not None and end > start:
        return [(start, end)]
    spans = []
    for ref in cue.evidence_refs:
        row = project.asr_evidence.get(ref, {})
        # Evidence refs include temporally nearby turns from other speakers.
        # Those turns cannot become the selected cue's acoustic interval.
        if row.get('speaker_id') and row['speaker_id'] != cue.speaker_id:
            continue
        if row.get('speaker_independent') is True:
            independent = _evidence_points(project, cue, ('independent_speech_intervals',))
            if independent:
                spans.extend(independent)
                continue
        if "acoustic_start_ms" in row and "acoustic_end_ms" in row:
            a, b = row["acoustic_start_ms"], row["acoustic_end_ms"]
        elif (row.get("firered_end", 0) > row.get("firered_start", 0)
              and row.get("firered_alignment_confidence", 0) >= 0.65
              and "degraded" not in str(row.get("final_timing_owner", "")).lower()
              and not bounded_search_window(row)):
            a, b = round(row["firered_start"]*1000), round(row["firered_end"]*1000)
        elif row.get("moss_end", 0) > row.get("moss_start", 0):
            a, b = round(row["moss_start"]*1000), round(row["moss_end"]*1000)
        else:
            continue
        if b > a:
            spans.append((a, b))
    receipt = read_fields(project, 'studio_state').get('caption_timeline', {}).get('instances', {}).get(getattr(cue, 'id', ''), {})
    if getattr(project, 'render_settings', {}).get('_cue_domain') == 'timeline' and receipt:
        from ..timeline.studio_caption_timeline import CLOCK
        source_spans = receipt.get('source_spans') or []
        base = receipt.get('word_base_interval')
        if len(source_spans) == 1 and base:
            a, b = source_spans[0].get('source_start_ms'), source_spans[0].get('source_end_ms')
            offset = base[0] - (a or 0) + int(receipt.get('word_clock_offset_ms', 0))
        elif not source_spans and CLOCK in receipt and len(receipt.get('source_cue_ids') or ('',)) == 1:
            # Recognised on the home page: no task span was recorded, but the receipt
            # names the original interval and the clock its evidence was measured on.
            a, b, offset = receipt.get('source_start_ms'), receipt.get('source_end_ms'), int(receipt[CLOCK])
        else:
            return []  # Never compare task-clock evidence to edited timeline time.
        if a is None or b is None:
            return []
        spans = [(max(a,x)+offset,min(b,y)+offset) for x,y in spans if min(b,y)>max(a,x)]
    return sorted(set(spans))


def bounded_search_window(row):
    """A neighbourhood-clipped window is not independent word evidence.

    Older results did not name this provenance. Their exact ±80ms clipping
    signature can identify it without assuming every FireRed result is padded.
    """
    get = row.get if isinstance(row, dict) else lambda key, default=0: getattr(row, key, default)
    metadata = get('caption_arbitration', {}) or {}
    if metadata.get('timing_evidence', {}).get('kind') == 'bounded_search_window':
        return True
    try:
        a, b = float(get('moss_start', 0)), float(get('moss_end', 0))
        fa, fb = float(get('firered_start', 0)), float(get('firered_end', 0))
        return b > a and abs(fa - max(0, a - .08)) < .001 and abs(fb - b - .08) < .001
    except (TypeError, ValueError):
        return False


def protect_project_display_tails(project):
    changes,report=project_display_tail_plan(project)
    for cue in project.cues:
        if cue.id in changes:
            before=[cue.start_ms,cue.end_ms]
            cue.end_ms = changes[cue.id]
            decision=next((p for p in report['pairs_before'] if p['left']==cue.id
                           and p['classification']=='editorial_handoff'),None)
            if decision:
                cue.transform['display_handoff']=dict(version='editorial-handoff-v1',
                    base_display_interval_ms=before,display_interval_ms=[cue.start_ms,cue.end_ms],
                    reason='bounded_tail_handoff',adjustment_ms=cue.end_ms-before[1],
                    acoustic_overlap_claim='unchanged',successor_id=decision['right'])
    project.generation_metadata["display_overlap_audit"] = report
    return report['pairs_before']


def full_display_end_ms(cue, receipt=None):
    """Where the caption ends without giving way to the next speaker; its own end when it does not."""
    from .display_continuity import boundary_blocked
    tail=cue.transform.get('display_handoff') or {}
    base=tail.get('base_display_interval_ms') or ()
    if (tail.get('version')=='editorial-handoff-v1' and len(base)==2
            and tail.get('display_interval_ms')==[cue.start_ms,cue.end_ms]
            and base[0]==cue.start_ms and base[1]>cue.end_ms
            and not boundary_blocked(cue,receipt or {})):
        return base[1]
    return cue.end_ms


def handoff_mark(transform, before, end, successor_id):
    """The note of a caption that is shown as ``before`` and now ends at ``end`` for the next speaker."""
    mark=dict(version='editorial-handoff-v1',
        base_display_interval_ms=list(before),display_interval_ms=[before[0],end],
        reason='bounded_tail_handoff',adjustment_ms=end-before[1],
        acoustic_overlap_claim='unchanged',successor_id=successor_id)
    # The full length may have a note of its own (the end was drawn out over a short
    # pause). It is true again as soon as the caption no longer gives way.
    earlier=transform.get('display_handoff') or {}
    if earlier.get('version')!=mark['version'] and earlier.get('display_interval_ms')==list(before):
        mark['covered_handoff']=earlier
    return mark


def apply_project_editorial_handoffs(project, *, editorial_only=False, may_give_way=None):
    """Shorten every short overlap the rule accepts, starting from the full lengths.

    ``may_give_way(caption at full length, next caption)`` limits it to some of them."""
    receipts=project.studio_state.get('caption_timeline',{}).get('instances',{})
    for cue in project.cues:
        end=full_display_end_ms(cue,receipts.get(cue.id))
        if end!=cue.end_ms:
            cue.end_ms=end
            cue.transform=dict(cue.transform)
            covered=cue.transform.pop('display_handoff').get('covered_handoff')
            if covered:
                cue.transform['display_handoff']=covered
    ends,report=project_display_tail_plan(project,editorial_only=editorial_only)
    by_id={c.id:c for c in project.cues}
    for pair in report['pairs_before']:
        if pair['classification'] != 'editorial_handoff':
            continue
        cue=by_id[pair['left']]
        if may_give_way is not None and not may_give_way(cue,by_id[pair['right']]):
            continue
        before=[cue.start_ms,cue.end_ms]
        cue.end_ms=ends[cue.id]
        # The caller may share this dictionary with the document it plans for.
        cue.transform=dict(cue.transform,display_handoff=handoff_mark(cue.transform,before,cue.end_ms,pair['right']))
    if any(p['classification']=='editorial_handoff' for p in report['pairs_before']):
        project.generation_metadata['display_overlap_audit']=report
    return report


_OVERLAP_MS = 200       # the longest overlap that is given way to (editorial_handoff_reason)
_FOLLOWING_MS = 200     # the longest pause before the same speaker's next caption still counts as one flow


def _merged(spans):
    result=[]
    for low,high in sorted(spans):
        if result and low<=result[-1][1]:
            result[-1]=(result[-1][0],max(high,result[-1][1]))
        else:
            result.append((low,high))
    return result


def _captions_in(cues, spans):
    """Captions of a plain list that reach into one of these separate, ordered spans."""
    from bisect import bisect_left
    lows=[low for low,_ in spans]
    return [cue for cue in cues if (at:=bisect_left(lows,cue.end_ms))
            and cue.start_ms<spans[at-1][1]]


def replan_editorial_handoffs(spans, pick, receipt_of, view_of, gave_way):
    """``{caption id: (end, transform)}`` the rule wants after an edit within ``spans``.

    ``pick(spans)`` reads captions by time, ``receipt_of(id)`` one receipt, and
    ``view_of(rows)`` gives a project that holds just ``rows`` and may be changed.

    An edit never shortens a caption by itself. Only captions that give way already are
    looked at: recognition or the user made them do so, and the note on them says how
    long they are. One that gets its full length back carries no note any more, yet undo
    has to find it giving way again. ``gave_way`` remembers that while the project is
    open, for exactly that caption, that length and that place of the next caption.

    Two circles are read. The edit can only change what the captions around it do.
    What one of those does also depends on the captions it reaches into, and the one
    it already gives way to starts exactly where it ends: outside the edit's reach,
    that caption has to be read as well, or the handoff looks unfounded.
    """
    spans=_merged((low-_OVERLAP_MS-_FOLLOWING_MS-1,high+_OVERLAP_MS) for low,high in spans)
    # Each caption by itself, not by its id: a faulty edit may bring an id a second time.
    # It is refused with that reason when the edit is checked, which comes after this.
    near=[(c,full_display_end_ms(c,receipt_of(c.id))) for c in pick(spans)]
    giving=set()
    for cue,full in near:
        if full!=cue.end_ms:
            giving.add(cue.id)
            gave_way.setdefault((cue.id,cue.start_ms,full),set()).add(
                (cue.transform['display_handoff'].get('successor_id'),cue.end_ms))
    if not giving and not any((c.id,c.start_ms,c.end_ms) in gave_way for c,_ in near):
        return {}
    rows=pick(_merged((c.start_ms-_OVERLAP_MS,full+_FOLLOWING_MS+1) for c,full in near))
    looked_at={c.id for c,_ in near}
    view=view_of(rows)
    view.cues=[copy(c) for c in rows]
    # Only this private audit is rebuilt; immutable acoustic evidence is shared.
    view.generation_metadata=dict(view.generation_metadata)
    apply_project_editorial_handoffs(view,may_give_way=lambda cue,successor:cue.id in giving or
        (successor.id,successor.start_ms) in gave_way.get((cue.id,cue.start_ms,cue.end_ms),()))
    return {now.id:(now.end_ms,now.transform) for now,was in zip(view.cues,rows)
            if now.id in looked_at and (now.end_ms,now.transform)!=(was.end_ms,was.transform)}


def handoffs_seen(project):
    """What ``replan_editorial_handoffs`` remembers for this open project; never saved."""
    return vars(project).setdefault('_handoffs_seen',{})


def reconcile_editorial_handoffs(project, cue_ids=(), previous_cues=None, *, apply=True):
    """Replan only the edit's local display neighbourhood, without saving."""
    from ..timeline.studio_caption_timeline import independent_captions
    keys=set(cue_ids)
    cues=project.cues
    owned=[c for c in cues if c.id in keys or
           c.transform.get('display_handoff',{}).get('successor_id') in keys]
    owned.extend(c for key,c in (previous_cues or {}).items() if key in keys)
    if keys and not owned:
        return set() if apply else {}
    receipts=project.studio_state.get('caption_timeline',{}).get('instances',{})

    def view_of(rows):
        view=copy(project)
        if independent_captions(project):
            view.asr_evidence=evidence_of(rows,receipts.get,project.asr_evidence)
        return view

    changes=replan_editorial_handoffs(
        [(c.start_ms,c.end_ms) for c in owned] or [(-math.inf,math.inf)],
        lambda spans:_captions_in(cues,spans),receipts.get,view_of,handoffs_seen(project))
    if apply:
        for cue in cues:
            if cue.id in changes:
                cue.end_ms,cue.transform=changes[cue.id]
        return set(changes)
    return changes


def evidence_of(rows, receipt_of, evidence):
    """The recognition rows these captions and their measured words refer to."""
    refs=dict.fromkeys(ref for cue in rows for ref in cue.evidence_refs)
    for cue in rows:
        refs.update(dict.fromkeys(word.get('evidence_ref') for word in (receipt_of(cue.id) or {}).get('words') or ()))
    return {ref:row for ref in refs if (row:=evidence.get(ref)) is not None}


def protect_runtime_display_tails(cues, segments):
    # Key by position: content recovery may append cues whose ids repeat an
    # existing cue's id until the final renumbering (2026-10-11 688 s run).
    keys = [str(index) for index in range(len(cues))]
    rows = [dict(id=key, start_ms=round(cue.start*1000), end_ms=round(cue.end*1000), speaker=cue.speaker,
                 text=cue.text, timing_locked=bool(getattr(cue, 'timing_locked', False)),
                 preserve_overlap=bool(getattr(cue,'preserve_overlap',False)),
                 display_handoff=getattr(cue,'display_handoff',{}))
            for key, cue in zip(keys, cues)]
    acoustic = {}
    from types import SimpleNamespace
    from .display_continuity import continuity_successors
    proxies=[SimpleNamespace(id=row['id'],start_ms=row['start_ms'],end_ms=row['end_ms'],speaker=row['speaker'],
                             transform=getattr(cue,'transform',{}) or {},timing_locked=row['timing_locked'])
             for row,cue in zip(rows,cues)]
    follows=continuity_successors(proxies,positions=False)
    starts={row['id']:row['start_ms'] for row in rows}
    for row in rows:
        row['continuity_successor_start_ms']=starts.get(follows.get(row['id']))
    evidence = {}
    for index, segment in enumerate(segments):
        row = {key: getattr(segment, key, None) for key in
               ('primary_source', 'final_timing_owner', 'caption_arbitration',
                'speaker_independent', 'independent_speech_intervals')}
        row['speaker_id'] = segment.speaker
        row['words'] = [dict(word) if isinstance(word, dict) else dict(
            text=getattr(word, 'text', getattr(word, 'word', '')),
            start=getattr(word, 'start', 0), end=getattr(word, 'end', 0))
            for word in getattr(segment, 'words', ()) or ()]
        evidence[str(index)] = row
    view = SimpleNamespace(asr_evidence=evidence, render_settings={}, studio_state={}, cues=[])
    for key, cue in zip(keys, cues):
        view.cues.append(SimpleNamespace(id=key, text=cue.text,
            start_ms=round(cue.start*1000), end_ms=round(cue.end*1000), speaker_id=cue.speaker,
            evidence_refs=[str(i) for i,s in enumerate(segments) if s.speaker==cue.speaker
                           and s.end>cue.start and s.start<cue.end]))
    by_id = {c.id: c for c in view.cues}
    views = {}
    boundaries = {c.id: project_word_boundaries(view, c, views=views, cue_by_id=by_id) for c in by_id.values()}
    for key, cue in zip(keys, cues):
        spans = []
        for segment in segments:
            if segment.speaker != cue.speaker or segment.end <= cue.start or segment.start >= cue.end:
                continue
            firered = (getattr(segment, "firered_alignment_confidence", 0) >= .65
                       and "degraded" not in str(getattr(segment, "final_timing_owner", "")).lower()
                       and getattr(segment, "firered_end", 0) > getattr(segment, "firered_start", 0)
                       and not bounded_search_window(segment))
            a = getattr(segment, "firered_start", 0) if firered else getattr(segment, "moss_start", 0)
            b = getattr(segment, "firered_end", 0) if firered else getattr(segment, "moss_end", 0)
            if b > a:
                spans.append((round(a*1000), round(b*1000)))
        acoustic[key] = spans
    verified = _verified_overlap_pairs(view)
    changes, audit = protect_intervals(rows, acoustic, word_boundaries=boundaries, verified_pairs=verified)
    for pair in audit:
        pair.update(cue_before=[
            [rows[int(pair['left'])]['start_ms'], rows[int(pair['left'])]['end_ms']],
            [rows[int(pair['right'])]['start_ms'], rows[int(pair['right'])]['end_ms']]],
            adjusted_end_ms=changes.get(pair['left'], rows[int(pair['left'])]['end_ms']))
        independently_verified = ((pair['left'], pair['right']) in verified or
                                  (pair['right'], pair['left']) in verified)
        pair.update(left=str(cues[int(pair['left'])].cue_id), right=str(cues[int(pair['right'])].cue_id),
                    independently_verified=independently_verified)
        # Mono source boundaries alone do not prove simultaneous speakers.
        if pair['classification'] == 'acoustic' and not independently_verified:
            pair.update(classification='source_overlap_unverified', review_required=False)
        if pair['evidence_kind'] != 'measured_cue_words':
            pair['evidence_kind'] = 'source_intervals_without_editorial_or_search_padding'
    for key, cue in zip(keys, cues):
        if key in changes:
            before=[round(cue.start*1000),round(cue.end*1000)]
            cue.end = changes[key] / 1000
            decision=next((p for p in audit if p['left']==str(cue.cue_id)
                           and p['classification']=='editorial_handoff'),None)
            if decision:
                cue.display_handoff=dict(version='editorial-handoff-v1',base_display_interval_ms=before,
                    display_interval_ms=[before[0],changes[key]],reason='bounded_tail_handoff',
                    adjustment_ms=changes[key]-before[1],acoustic_overlap_claim='unchanged',
                    successor_id=decision['right'])
    from ..recognition.run_context import get_runtime_context
    context=get_runtime_context()
    context._display_overlap_audit = audit
    context._display_overlap_signature = runtime_display_signature(cues,segments)
    return audit


def runtime_display_signature(cues,segments):
    return (id(segments),tuple((c.cue_id,c.start,c.end,c.text,c.speaker) for c in cues))


from .display_continuity import MAX_GAP_MS as SHORT_GAP_BRIDGE_MS


def short_gap_bridges(rows, threshold, *, full_track=True, same_speaker=True, max_duration=None,
                      micro_threshold=None, keys=None, blocked=(), continuous=()):
    """Shared display-only handoffs, with explicit evidence for larger gaps."""
    from .display_continuity import handoff_ends
    return handoff_ends(rows, threshold, micro=micro_threshold, full_track=full_track,
        same_speaker=same_speaker,max_duration=max_duration,keys=keys,blocked=blocked,continuous=continuous)
