"""Voiceprint comparison of anonymous API speaker labels; never identify a person by label.

Provider labels belong to one request. Across requests, stable anchors use
an ECAPA centroid, several supporting comparisons and competing assignments.
A short observation can attach to a stable core but cannot move its centroid.
Within a request, nonoverlapping labels need stronger direct evidence.
Source speech overlap always rules out automatic merging.

Strong groups are merged when a new recognition project is created (the merged
label stays in ``cue_cache`` and can be split back in 说话人管理); weaker groups
stay candidates for listening. Thresholds come from six real projects (plan
2026-10-28-moss-pro-voiceprint-merge). Vectors are held only in memory and the
subprocess temporary directory.
"""
from __future__ import annotations

import math
import re
from collections import defaultdict

from .voiceprint_clustering import ANCHOR, PROBE, attach_probes, cluster_anchors, replay_steps

VERSION = 'scoped-ecapa-review-v7-request-local-evidence'
CLUSTER_REVIEWS = {VERSION, 'scoped-ecapa-review-v6-acoustic-centroids'}
READABLE_REVIEWS = CLUSTER_REVIEWS | {'scoped-ecapa-review-v5-long-recording', 'scoped-ecapa-review-v4-long-spans'}
_SCOPED = re.compile(r'^(?:R(\d+)|API|LOCAL|RECOVERY_\d+)_([^\s]+)$')
# Cosine of the two whole-label voiceprints, the lowest of the four
# half-to-half pairs, and each label's own speech in seconds.
REVIEW = {'whole': .45, 'lowest': .40, 'seconds': 4.0}
AUTOMATIC = {'whole': .65, 'lowest': .60, 'seconds': 6.0}
MIN_SELF = .45            # a label's halves must agree before it is compared
AUTOMATIC_SELF = .55
HALF_SECONDS = 10.0
MIN_PIECE = .6
MAX_PIECE = 6.0
MAX_PIECES = 8            # per half: bounds the per-piece decode in 说话人管理
TRIM = .08                # the worker drops this much at both piece ends


def label_scope(label):
    """(request number, provider label) for an anonymous API label, else None."""
    match = _SCOPED.fullmatch(str(label or ''))
    # LOCAL_* is the local recognizer's namespace, not a user-given name.
    # Hybrid long jobs can contain both LOCAL_* and request-scoped Rxxx_*
    # labels. Omitting LOCAL made that part permanently skip voice matching.
    if match and str(label).startswith('RECOVERY_'):
        return -1-int(str(label).split('_',2)[1]),match.group(2)
    return (0 if str(label).startswith('LOCAL_') else int(match.group(1) or 1), match.group(2)) if match else None


def cue_signature(rows):
    import hashlib
    import json
    result = []
    for row in rows:
        label, a, b = _read(row)
        if isinstance(row, dict):
            key, text = row.get('id', row.get('cue_id', '')), row.get('text', '')
        else:
            key = getattr(row, 'id', getattr(row, 'cue_id', ''))
            text = getattr(row, 'text', '')
        result.append([str(key), round(a*1000), round(b*1000), label, str(text or '')])
    blob = json.dumps(result, ensure_ascii=False, separators=(',',':')).encode('utf8')
    return hashlib.sha256(blob).hexdigest()


def _read(row):
    if isinstance(row, dict):
        return str(row.get('speaker') or ''), float(row.get('start', 0)), float(row.get('end', 0))
    if hasattr(row, 'start_ms'):
        return str(row.speaker_id or ''), float(row.start_ms)/1000, float(row.end_ms)/1000
    return str(getattr(row, 'speaker', '') or ''), float(row.start), float(row.end)


def _spans(rows):
    spans = []
    for row in rows:
        try:
            label, a, b = _read(row)
        except (TypeError, ValueError, AttributeError):
            continue
        if label and math.isfinite(a) and math.isfinite(b) and 0 <= a < b:
            spans.append((a, b, label))
    return sorted(set(spans))


def _field(row, name, default=None):
    return row.get(name, default) if isinstance(row, dict) else getattr(row, name, default)


def _acoustic_intervals(row, *, fallback):
    """Use measured speech and the pre-display boundary from existing receipts."""
    label, start, end = _read(row)
    transform = _field(row, 'transform') or {}
    receipt = _field(row, 'display_timing_receipt') or transform.get('display_timing_receipt') or {}
    measured = receipt.get('acoustic_ms') or ()
    if len(measured) == 2 and all(isinstance(x, (int,float)) for x in measured) and measured[1] > measured[0]:
        return [(measured[0]/1000, measured[1]/1000)]
    intervals = []
    for part in _field(row, 'source_spans') or ():
        times = part.get('source_time') or ()
        if (part.get('audible') is not False and part.get('speaker_id') == label
                and len(times) == 2 and all(isinstance(x,(int,float)) for x in times) and times[1] > times[0]):
            intervals.append(tuple(times))
    if intervals:
        return sorted(set(intervals))
    if fallback:
        handoff = _field(row, 'display_handoff') or transform.get('display_handoff') or {}
        before = receipt.get('pre_display_ms') or handoff.get('base_display_interval_ms') or ()
        if len(before) == 2 and before[1] > before[0]:
            return [(before[0]/1000, before[1]/1000)]
        return [(start,end)]
    return []


def acoustic_rows(rows):
    """Convert final cues into the source clock for local ECAPA sampling."""
    return [dict(start=a, end=b, speaker=_read(row)[0], words=_field(row, 'words', ()))
            for row in rows for a,b in _acoustic_intervals(row, fallback=True)]


def _label_intervals(rows, *, known_sources=()):
    spans = defaultdict(list)
    for row in rows:
        label, *_ = _read(row)
        if not label_scope(label):
            continue
        for start,end in _acoustic_intervals(row, fallback=label not in known_sources):
            if math.isfinite(start) and math.isfinite(end) and 0 <= start < end:
                spans[label].append((start,end))
    return {label:_joined_intervals(ranges) for label,ranges in spans.items()}


def _joined_intervals(ranges):
    # A syllable split into several adjacent cues is still continuous speech.
    joined = []
    for start,end in sorted(ranges):
        if joined and start <= joined[-1][1] + 1e-9:
            joined[-1] = (joined[-1][0],max(end,joined[-1][1]))
        else:
            joined.append((start,end))
    return joined


def _conflicting_pairs(spans):
    from itertools import combinations

    return {(a,b) for a,b in combinations(sorted(spans),2) if _overlapping(spans[a],spans[b])}


def speech_pieces(row):
    """Partition long ASR turns on measured word ends and pauses when available."""
    label, a, b = _read(row)
    if b-a <= MAX_PIECE:
        return [(a,b,label)]
    words = row.get('words', ()) if isinstance(row,dict) else getattr(row,'words', ())
    result = []
    start = end = None
    for word in words or ():
        get = word.get if isinstance(word,dict) else lambda k: getattr(word,k,None)
        try: x,y = max(a,float(get('start'))), min(b,float(get('end')))
        except (TypeError,ValueError): continue
        if not a <= x < y <= b: continue
        if start is not None and (x-end > .35 or y-start > MAX_PIECE):
            result.append((start,end,label))
            start = end = None
        start = x if start is None else start
        end = max(end or y,y)
    if start is not None:
        result.append((start,end,label))
    return result or [(a,b,label)]


def sample_windows(rows):
    """Each scoped label's own speech as two disjoint halves (alternate captions).

    Intervals shared with another label are left out: they may hold two voices.
    Every half keeps its longest pieces, up to ``HALF_SECONDS``.
    """
    rows = tuple(rows)
    spans = _spans(rows)
    blocked = defaultdict(list)
    for i,(a,b,label) in enumerate(spans):
        for j in range(i+1,len(spans)):
            c,d,other = spans[j]
            if c >= b: break
            if label != other and min(b,d)-c > .05:
                blocked[i].append((c,min(b,d)))
                blocked[j].append((c,min(b,d)))
    pieces = {}
    word_ends = defaultdict(list)
    for row in rows:
        try:
            label,a,b = _read(row)
            pieces[a,b,label] = speech_pieces(row)
            for word in _field(row, 'words', ()) or ():
                end = _field(word,'end')
                if isinstance(end,(int,float)) and a < end < b:
                    word_ends[label].append(end)
        except (TypeError,ValueError,AttributeError):
            continue
    clean = defaultdict(list)
    for i,(a,b,label) in enumerate(spans):
        if not label_scope(label): continue
        for left,right,_ in pieces[a,b,label]:
            start = left
            for x,y in sorted(blocked[i])+[(right,right)]:
                stop = min(right,x)
                while stop-start >= MIN_PIECE:
                    end = min(stop, start + MAX_PIECE)
                    clean[label].append((start,end))
                    start = end
                start = max(start,y)
    result = []
    for label, intervals in sorted(clean.items()):
        disjoint = []
        previous_end = 0.
        for a,b in sorted(set(intervals)):
            a = max(a, previous_end)
            if b-a >= MIN_PIECE:
                disjoint.append((a,b))
            previous_end = max(previous_end,b)
        if len(disjoint) == 1:
            a,b = disjoint[0]
            if b-a >= 2.8:
                middle = (a+b)/2
                cut = min((end for end in word_ends[label] if a+1.10 <= end <= b-1.10),
                          key=lambda end:abs(end-middle), default=middle)
                disjoint = [(a,cut),(cut,b)]
        for part in (0, 1):
            chosen, total = [], 0.
            for a, b in sorted(disjoint[part::2], key=lambda item: item[0]-item[1]):
                if total >= HALF_SECONDS or len(chosen) >= MAX_PIECES:
                    break
                chosen.append((a, b))
                total += b-a-2*TRIM
            for a, b in sorted(chosen):
                result.append({'id':f'OBS{len(result):04d}', 'label':label, 'part':part, 'start':a, 'end':b})
    return result


def _overlapping(left, right):
    a,b = left,right
    i = j = 0
    while i < len(a) and j < len(b):
        x,y = a[i]; u,v = b[j]
        if min(y,v)-max(x,u) > .20 + 1e-9:
            return True
        if y <= v:
            i += 1
        else:
            j += 1
    return False


def _passes(score, tier):
    return score.get('whole', -1) >= tier['whole'] and score.get('lowest', -1) >= tier['lowest']


def _average_link(labels, allowed):
    """Average linkage with a sparse heap. Missing cross-pairs veto a merge."""
    import heapq
    groups = {i: [label] for i, label in enumerate(sorted(labels))}
    ids = {part[0]: i for i, part in groups.items()}
    neighbours = {i: {} for i in groups}
    heap = []
    for (a,b), score in allowed.items():
        if a not in ids or b not in ids:
            continue
        i,j = ids[a],ids[b]
        value = score['whole']
        neighbours[i][j] = neighbours[j][i] = value
        heapq.heappush(heap, (-value,i,j))
    seq = len(groups)
    while heap:
        _,i,j = heapq.heappop(heap)
        if i not in groups or j not in groups:
            continue
        left,right = groups.pop(i),groups.pop(j)
        links = {}
        for k in neighbours[i].keys() & neighbours[j].keys() & groups.keys():
            value = (len(left)*neighbours[i][k]+len(right)*neighbours[j][k])/(len(left)+len(right))
            links[k] = neighbours[k][seq] = value
            heapq.heappush(heap,(-value,k,seq))
        neighbours[seq] = links
        del neighbours[i], neighbours[j]
        groups[seq] = left + right
        seq += 1
    return sorted(sorted(group) for group in groups.values() if len(group)>1)


def _review_groups(labels, pairs, automatic):
    """Review edges must support every original cross-pair between automatic groups."""
    from itertools import combinations, product
    from statistics import mean

    blocks = {group[0]:group for group in automatic}
    used = {label for group in automatic for label in group}
    blocks.update((label,[label]) for label in labels if label not in used)
    allowed = {}
    for a,b in combinations(sorted(blocks),2):
        scores = [pairs.get(tuple(sorted((x,y)))) for x,y in product(blocks[a],blocks[b])]
        if all(score is not None and _passes(score,REVIEW) for score in scores):
            allowed[a,b] = {'whole':mean(score['whole'] for score in scores)}
    merged = _average_link(blocks, allowed)
    used = {label for group in merged for label in group}
    return sorted([sorted(label for key in group for label in blocks[key]) for group in merged]
                  + [list(group) for group in automatic if group[0] not in used])


def proposals(rows, samples, embeddings):
    """Score acoustic evidence and record the steps that support each merge."""
    import numpy as np
    from collections import Counter
    from itertools import combinations

    def vector(key):
        raw = embeddings.get('0|' + key)
        if raw is None:
            return None
        value = np.asarray(raw, dtype=float)
        if value.ndim != 1 or not len(value) or not np.isfinite(value).all():
            return None
        length = float(np.linalg.norm(value))
        return value/length if length > 1e-9 else None

    seconds = defaultdict(float)
    for sample in samples:
        seconds[sample['label']] += max(0., float(sample['end'])-float(sample['start'])-2*TRIM)
    spans = _label_intervals(rows)
    scopes = {label:label_scope(label)[0] for label in spans}
    voices, excluded, consistency, probes, anchors = {}, {}, {}, {}, {}
    for label in sorted(spans):
        whole, *halves = (vector(label + suffix) for suffix in ('#w', '#0', '#1'))
        if whole is None:
            excluded[label] = 'insufficient_samples'
            continue
        if any(item is not None and len(item) != len(whole) for item in halves):
            excluded[label] = 'embedding_dimension'
            continue
        valid_halves = all(item is not None for item in halves)
        if valid_halves:
            consistency[label] = round(float(halves[0] @ halves[1]), 4)
            if consistency[label] < MIN_SELF:
                excluded[label] = 'inconsistent_samples'
                continue
            if seconds[label] >= REVIEW['seconds']:
                voices[label] = (whole,halves)
        if seconds[label] >= AUTOMATIC['seconds'] and consistency.get(label,0) >= AUTOMATIC_SELF:
            anchors[label] = whole
        elif MIN_PIECE - 2*TRIM <= seconds[label] < AUTOMATIC['seconds']:
            probes[label] = whole
        if label not in voices:
            excluded[label] = 'insufficient_samples'

    blocked = _conflicting_pairs(spans)
    conflicts = [dict(labels=list(pair), reason='overlap') for pair in sorted(blocked)]
    pairs, anchor_pairs = {}, {}
    for a,b in combinations(sorted(voices),2):
        if (a,b) in blocked:
            continue
        if len(voices[a][0]) != len(voices[b][0]):
            conflicts.append(dict(labels=[a,b], reason='embedding_dimension'))
            continue
        score = dict(whole=round(float(voices[a][0] @ voices[b][0]), 4),
                     lowest=round(min(float(x @ y) for x in voices[a][1] for y in voices[b][1]), 4),
                     same_request=scopes[a]==scopes[b], tier='review')
        if a in anchors and b in anchors:
            anchor_pairs[a,b] = score
        if _passes(score, REVIEW):
            pairs[a,b] = score

    cores, steps = cluster_anchors(anchors, anchor_pairs, blocked, scopes)
    attachments, probe_pairs = attach_probes(cores, anchors, probes, seconds, blocked, scopes)
    steps.extend(attachments)
    automatic = replay_steps(steps, spans.keys(), blocked)
    pairs.update((pair,score) for pair,score in probe_pairs.items() if pair not in pairs)
    for step in attachments:
        label = step['right'][0]
        if not any(label in group for group in automatic):
            continue
        excluded.pop(label,None)
        for a in step['left']:
            item = pairs.get(tuple(sorted((a,label))))
            if item is not None:
                item.update(tier='automatic', basis='short_probe_whole_to_anchor')
    for group in automatic:
        for pair in combinations(group,2):
            if pair in anchor_pairs and _passes(anchor_pairs[pair], AUTOMATIC):
                pairs[pair]['tier'] = 'automatic'

    counts = Counter(s['label'] for s in samples)
    return {'version':VERSION, 'cue_signature':cue_signature(rows),
            'groups':_review_groups(spans,pairs,automatic), 'automatic_groups':automatic,
            'automatic_support':steps, 'excluded':excluded, 'conflicts':conflicts,
            'sample_counts':{label:counts[label] for label in sorted(spans)},
            'sample_seconds':{label:round(value, 2) for label,value in sorted(seconds.items())},
            'self_consistency':consistency,
            'sample_intervals':[{'label':s['label'],'part':s['part'],'start':round(float(s['start']),3),
                                 'end':round(float(s['end']),3)} for s in samples],
            'pair_scores':[{'labels':list(pair), **score} for pair,score in sorted(pairs.items())],
            'thresholds':{'review':dict(REVIEW), 'automatic':dict(AUTOMATIC), 'self':MIN_SELF,
                          'automatic_self':AUTOMATIC_SELF,'anchor':dict(ANCHOR),'probe':dict(PROBE)},
            'meaning':'strong groups merged automatically on new projects; others are candidates for listening'}


def _overlap_receipts(report):
    return {tuple(sorted(item['labels'])) for item in report.get('conflicts', ())
            if item.get('reason') in {'overlap','final_overlap'}}


def constrain_to_final_cues(review, cues, *, source_rows=()):
    """Recheck evidence against final speaker identities and acoustic intervals."""
    present = {label for a,b,label in _spans(cues) if label_scope(label)}
    spans = _label_intervals(source_rows)
    final = _label_intervals(cues, known_sources=spans)
    for label, ranges in final.items():
        spans[label] = _joined_intervals(spans.get(label,[]) + ranges)
    already_blocked = _overlap_receipts(review)
    checked = _conflicting_pairs({label:ranges for label,ranges in spans.items() if label in present})
    blocked = already_blocked | checked
    conflicts = list(review.get('conflicts', []))
    conflicts.extend(dict(labels=list(pair),reason='final_overlap') for pair in sorted(checked-already_blocked))
    pairs = {}
    for item in review.get('pair_scores', []):
        pair = tuple(sorted(item['labels']))
        if set(pair) <= present and pair not in blocked:
            pairs[pair] = item
    group_ids = {label:i for i,group in enumerate(review.get('automatic_groups',())) for label in group}
    if review.get('version') not in CLUSTER_REVIEWS:
        edges = {key:value for key,value in pairs.items() if value['tier']=='automatic'
                 and key[0] in group_ids and group_ids[key[0]]==group_ids.get(key[1])}
        return dict(review, cue_signature=cue_signature(cues), conflicts=conflicts,
                    pair_scores=list(pairs.values()), groups=_average_link(present,pairs),
                    automatic_groups=_average_link(present,edges))
    steps = [step for step in review.get('automatic_support',())
             if step['left'][0] in group_ids
             and all(group_ids.get(label)==group_ids[step['left'][0]] for label in (*step['left'],*step['right']))]
    automatic = replay_steps(steps,present,blocked)
    return dict(review, cue_signature=cue_signature(cues), conflicts=conflicts, pair_scores=list(pairs.values()),
                groups=_review_groups(present,pairs,automatic), automatic_groups=automatic,
                automatic_support=steps)


def segment_windows(rows):
    """Only uncontested source speech can vote. Bound work per source track."""
    spans = _spans(rows)
    confidence = {_read(r):r.get('confidence') if isinstance(r,dict) else getattr(r,'confidence',None) for r in rows}
    clean = defaultdict(list)
    last_end = 0.
    for i,(a,b,label) in enumerate(spans):
        overlap = last_end > a+.015 or (i+1<len(spans) and spans[i+1][0]<b-.015)
        last_end = max(last_end,b)
        if overlap or not label_scope(label) or label.startswith('LOCAL_'): continue
        if b-a >= 1.8:
            score = confidence.get((label,a,b))
            if score is None or score < .72: continue
            kind = 'anchor'
        elif b-a >= .515: kind = 'probe'
        else: continue
        clean[label,kind].append((a,b))
    result=[]
    for (label,kind),pieces in sorted(clean.items()):
        for a,b in sorted(pieces,key=lambda p:p[0]-p[1])[:(16 if kind=='anchor' else 64)]:
            # Store the original interval so the result can be matched against
            # source provenance after grouping, independent of display tails.
            result.append(dict(id=f"SEG{len(result)}",label=label,kind=kind,start=a,end=min(b,a+5.),source_end=b))
    # Independent temporal support for borderline matches. Select samples
    # before seeing their scores. Never enroll either half as a reference.
    checks=[]
    for w in result:
        length=w['source_end']-w['start']
        if 1.6<=length<=2.5:
            mid=w['start']+length/2
            for side,(a,b) in enumerate(((w['start'],mid),(mid,w['source_end']))):
                checks.append(dict(w,id=f"VERIFY{w['id']}_{side}",kind='check',parent=w['id'],start=a,end=b))
    return result+checks


def segment_decisions(windows, vectors, audit=None):
    """Score uncontested turns against mutually consistent, independent references.

    A 1.8–2.5 s turn can be both a reference and a probe, but never votes
    for itself. A missing rival centroid still contributes its individual
    references to the veto. Raw comparisons are confined to one recording.
    """
    from itertools import combinations
    import numpy as np
    anchors=defaultdict(list)
    probes=[]; checks=defaultdict(list)
    for w in windows:
        v=np.asarray(vectors.get('0|'+w['id'],()),dtype=float)
        if v.ndim!=1 or not v.size or not np.isfinite(v).all():continue
        norm=np.linalg.norm(v)
        if norm<1e-8:continue
        v=v/norm
        if w['kind']=='check':
            checks[w['parent']].append(v);continue
        if w['kind']=='anchor':anchors[w['label']].append((w['id'],v))
        if w['kind']=='probe' or ('source_end' in w and w['source_end']-w['start']<=2.5):
            probes.append((w,v))
    def reference(entries):
        if len(entries)<3:return None
        vs=np.stack([v for _,v in entries])
        sim=vs@vs.T
        # Pick the tightest independent triple, then include only observations
        # agreeing with every seed. A mixed input label need not be homogeneous.
        group=max(combinations(range(len(vs)),3),key=lambda g:min(sim[i,j] for i,j in combinations(g,2)))
        if min(sim[i,j] for i,j in combinations(group,2))<REVIEW['lowest']:return None
        keep=np.all(sim[:,list(group)]>=REVIEW['lowest'],axis=1)
        core=vs[keep]; c=core.sum(axis=0)
        # AUTOMATIC_SELF is an aggregate reference threshold. Compare each
        # independent anchor with a centroid that excludes its own vector.
        held=c-core
        consistency=np.sum(core*held,axis=1)/np.maximum(1e-9,np.linalg.norm(held,axis=1))
        if np.median(consistency)<AUTOMATIC_SELF or min(consistency)<REVIEW['whole']:return None
        return c/np.linalg.norm(c),core
    centers={label:reference(entries) for label,entries in anchors.items()}
    out=[]
    for w,v in probes:
        source=w['label']
        refs=centers.copy()
        if w['kind']=='anchor':
            refs[source]=reference([(key,x) for key,x in anchors[source] if key!=w['id']])
        scores={label:float(v@ref[0]) for label,ref in refs.items() if ref is not None}
        ordered=sorted(scores.items(),key=lambda p:-p[1])
        target,score=ordered[0] if ordered else (None,0.)
        rival=max((s for k,s in ordered[1:]),default=-1.)
        # A minority voice in the original label or a sparse third label must
        # not be forced into the closest of only two complete centroids.
        own=[float(v@x) for key,x in anchors.get(source,()) if key!=w['id']]
        alternatives=[float(v@x) for label,items in anchors.items() if label!=target and refs.get(label) is None for key,x in items if key!=w['id']]
        strongest=max([rival,*alternatives])
        margin=score-strongest
        support=0 if target is None else int(np.sum(refs[target][1]@v>=REVIEW['whole']))
        # A short sample has less phonetic coverage than a whole-track
        # embedding. Require a larger lead and independent agreeing anchors
        # at the lower threshold. Borderline full-turn scores additionally
        # need two disjoint acoustic windows to identify the same winner.
        strong=score>=AUTOMATIC['whole'] and support>=3 and margin>=.12
        corroborated=score>=AUTOMATIC_SELF and support>=2 and margin>=.18
        halves=[]
        for h in checks[w['id']]:
            ranked=sorted(((float(h@ref[0]),lab) for lab,ref in refs.items() if ref is not None),reverse=True)
            if len(ranked)>=2:
                halves.append(dict(label=ranked[0][1],score=round(ranked[0][0],4),
                                   margin=round(ranked[0][0]-ranked[1][0],4)))
        verified=(score>=REVIEW['whole'] and margin>=.10 and len(halves)==2 and
                  all(h['label']==target and h['score']>=REVIEW['lowest'] and h['margin']>=.10 for h in halves))
        # Possibly related track centroids do not establish distinct identities.
        between=(float(refs[source][0]@refs[target][0]) if target and source in scores and target!=source else None)
        reason=('no_centroid' if not target else 'original' if target==source else
                'confusable_tracks' if between is not None and between>=REVIEW['whole'] else
                'no_source_support' if source not in scores and (len(own)<2 or not strong or margin<.18) else
                'conflicting_windows' if any(h['label']!=target and h['score']>=REVIEW['whole'] and h['margin']>=.12 for h in halves) else
                'reassigned' if strong or corroborated or verified else
                'ambiguous' if score>=REVIEW['whole'] else 'weak_match')
        details=dict(start=w['start'],old=source,candidates=[[k,round(s,4)] for k,s in ordered],
                     has_current_centroid=source in scores,margin=round(margin,4),support=support,
                     strongest_rival=round(strongest,4),source_target_cosine=round(between,4) if between is not None else None,temporal_checks=halves,result=reason)
        if audit is not None:audit.append(details)
        if reason=='reassigned':
            out.append(dict(start=w['start'],end=w['source_end'],old=source,new=target,
                       score=round(score,4),margin=round(margin,4),source='local_ecapa',
                       evidence='strong' if strong else 'corroborated' if corroborated else 'two_windows'))
    return out


def analyze_samples(rows, samples, parts, *, model_dir, main_python, worker_path, cancel_check=None, segment_samples=()):
    """Evaluate selected speech; the compact waveform and vectors are temporary."""
    import tempfile
    from pathlib import Path
    import numpy as np
    from ..model_integrity import verify_model_files
    from ..system.processes import run_speaker_embed_worker
    if len(samples) != len(parts) or len({item['label'] for item in samples}) < 2:
        return {'version':VERSION,'groups':[], 'automatic_groups':[], 'excluded':{}, 'conflicts':[],
                'sample_counts':{}, 'pair_scores':[], 'reason':'insufficient_samples'}
    packed, segments, length = [], [], 0
    for sample, part in zip(samples, parts):
        part = np.asarray(part, dtype=np.float32)
        if part.ndim != 1 or len(part) < int(16000*MIN_PIECE*.9) or not np.isfinite(part).all():
            raise ValueError('声纹样本不足或音频采样无效')
        span = {'start':length/16000, 'end':(length+len(part))/16000}
        # One decoded piece feeds its half and the label's whole voiceprint.
        segments += [dict(span, speaker=f"{sample['label']}#{sample['part']}"),
                     dict(span, speaker=f"{sample['label']}#w")]
        packed.append(part)
        length += len(part)
    for sample, part in segment_samples:
        if len(part)/16000 < .51: continue
        segments.append(dict(start=length/16000,end=(length+len(part))/16000,speaker=sample['id']))
        packed.append(part)
        length += len(part)
    pcm = np.concatenate(packed)
    if cancel_check and cancel_check():
        from .service import CancelledError
        raise CancelledError('声纹分析已取消')
    verify_model_files('speaker_embedding', Path(model_dir))
    with tempfile.TemporaryDirectory(prefix='2byte-voiceprint-') as folder:
        path = Path(folder)/'audio.npy'
        np.save(path, pcm, allow_pickle=False)
        manifest = {'audio_npy':str(path),'sample_rate':16000,'model_dir':str(model_dir),
                    'max_audio_seconds':2*HALF_SECONDS+MAX_PIECE,'chunk_overlap_seconds':0,
                    'audio_seconds':len(pcm)/16000,'threads':4,'batch_size':12,
                    'piece_normalization':'robust_rms',
                    'chunks':[{'offset':0,'duration':len(pcm)/16000,'segments':segments}]}
        vectors = run_speaker_embed_worker(worker_path=str(worker_path),main_python=str(main_python),
                                           manifest=manifest,cancel_check=cancel_check)
    result = proposals(rows,samples,vectors)
    if segment_samples:
        result['segment_policy']=dict(version=2,anchor_min_seconds=1.8,anchor_min_pair=REVIEW['lowest'],
            anchor_median_self=AUTOMATIC_SELF,strong_score=AUTOMATIC['whole'],strong_margin=.12,
            corroborated_score=AUTOMATIC_SELF,corroborated_margin=.18,verified_score=REVIEW['whole'],
            verified_margin=.10,temporal_min_score=REVIEW['lowest'])
        result['segment_scores']=[]
        result['segment_decisions']=segment_decisions([s for s,_ in segment_samples],vectors,result['segment_scores'])
        result['segment_pending']=[dict(start=r['start'],old=r['old'],candidate=r['candidates'][0][0],
                                       score=r['candidates'][0][1],margin=r['margin'],reason=r['result'])
            for r in result['segment_scores'] if r['result']=='ambiguous' and r['margin']>0]
    return result


def analyze_audio(rows, audio, *, model_dir, main_python, worker_path, cancel_check=None, segment_review=False):
    """Compute candidates from the current frozen 16 kHz mono waveform."""
    import numpy as np
    pcm = np.asarray(audio, dtype=np.float32)
    if pcm.ndim != 1 or not len(pcm):
        raise ValueError('音频不是有效的 16 kHz 单声道采样')
    samples = sample_windows(rows)
    parts = [pcm[int(s['start']*16000):int(s['end']*16000)] for s in samples]
    extra = [(s,pcm[round(s['start']*16000):round(s['end']*16000)]) for s in segment_windows(rows)] if segment_review else []
    return analyze_samples(rows,samples,parts,model_dir=model_dir,main_python=main_python,segment_samples=extra,
                           worker_path=worker_path,cancel_check=cancel_check)


def decode_sample_windows(media_path, samples, *, ffmpeg, cancel_check=None):
    """Decode only selected pieces from the original single audio source."""
    import subprocess
    import time
    import numpy as np
    from ..system.processes import popen_hidden_subprocess, stop_process_tree
    from .service import CancelledError
    parts = []
    for sample in samples:
        if cancel_check and cancel_check():
            raise CancelledError('声纹分析已取消')
        command = [str(ffmpeg),'-v','error','-nostdin','-ss',f"{sample['start']:.6f}",
                   '-i',str(media_path),'-t',f"{sample['end']-sample['start']:.6f}",
                   '-vn','-ac','1','-ar','16000','-f','f32le','pipe:1']
        process = popen_hidden_subprocess(command,purpose='speaker sample decode',stdout=subprocess.PIPE,
                                          stderr=subprocess.PIPE)
        deadline = time.monotonic()+60
        try:
            while True:
                try:
                    output,error = process.communicate(timeout=.2)
                    break
                except subprocess.TimeoutExpired:
                    if cancel_check and cancel_check():
                        raise CancelledError('声纹分析已取消')
                    if time.monotonic()>deadline:
                        raise RuntimeError('声纹音频采样超时')
            if process.returncode:
                raise RuntimeError('声纹音频采样失败：'+error.decode('utf8',errors='replace')[-300:])
            part = np.frombuffer(output,dtype='<f4').copy()
            if len(part)<int(16000*MIN_PIECE*.9):
                raise ValueError('声纹音频样本太短，请检查素材或轨道。')
            parts.append(part)
        finally:
            if process.poll() is None:
                stop_process_tree(process)
    return parts


def _decided(project, state, label):
    """A person chose this speaker's use, name, colour, visibility or host flag."""
    speaker = next((item for item in project.speakers if item.id == label), None)
    if speaker is None:
        return True
    entry = project.generation_metadata.get('speaker_names', {}).get('entries', {}).get(label) or {}
    return bool((state.get('roles') or {}).get(label) != 'unconfirmed' or speaker.is_host or speaker.hidden
                or speaker.color or (entry and ((entry.get('automatic') is False and speaker.name not in ('',label))
                                                or entry.get('name') != speaker.name))
                or (not entry and speaker.name not in ('',label)))


def reviewable_groups(project, groups):
    """Undecided labels of each group; one decided 主要 speaker leads its group.

    That speaker keeps its name and role and receives the others, so naming
    the host first does not stop the host's other labels from joining it.
    """
    state = project.generation_metadata.get('speaker_recovery') or {}
    roles = state.get('roles') or {}
    present = {speaker.id for speaker in project.speakers}
    result = []
    for group in groups or ():
        group = [label for label in group if label in present]
        decided = [label for label in group if _decided(project, state, label)]
        open_labels = [label for label in group if label not in decided]
        anchor = decided if len(decided) == 1 and roles.get(decided[0]) in ('main', 'unconfirmed') else []
        if open_labels and len(anchor + open_labels) > 1:
            result.append(anchor + open_labels)
    return result


def _members(report):
    return {str(key):[str(item) for item in value] for key,value in (report.get('members') or {}).items()}


def _check_groups(project, report, groups, tier):
    """Revalidate the same acoustic conflicts and group evidence before applying."""
    from itertools import combinations, product

    members = _members(report)
    intervals = _label_intervals(project.cues)
    conflicts = _overlap_receipts(report)
    present = {cue.speaker_id for cue in project.cues if label_scope(cue.speaker_id)}
    original = {label for key in present for label in members.get(key,[key])}
    certificates = (replay_steps(report.get('automatic_support',()),original,conflicts)
                    if report.get('version') in CLUSTER_REVIEWS else [])
    certified = {label:index for index,group in enumerate(certificates) for label in group}
    allowed = {tuple(sorted(item.get('labels') or ())):item for item in report.get('pair_scores') or ()
               if _passes(item, tier) and (tier is REVIEW or item.get('tier') == 'automatic')}
    for group in groups:
        if len(group) < 2 or len(set(group)) != len(group):
            raise ValueError('声纹候选不完整或存在冲突，未应用。')
        for a,b in combinations(group,2):
            for x,y in product(members.get(a,[a]), members.get(b,[b])):
                pair = tuple(sorted((x,y)))
                if pair in conflicts:
                    raise ValueError('重叠发言存在身份冲突，未应用。')
                proven = x in certified and certified[x]==certified.get(y)
                accepted = proven if tier is AUTOMATIC and report.get('version') == VERSION else proven or pair in allowed
                if not accepted:
                    raise ValueError('声纹候选不完整或存在冲突，未应用。')
            if _overlapping(intervals.get(a,()),intervals.get(b,())):
                raise ValueError('重叠发言存在身份冲突，未应用。')


def _merge(project, report, groups, *, reviewed_by):
    """One project copy with each group folded into its first label."""
    import copy
    from dataclasses import asdict, fields
    from ..projects.studio_project import SubtitleProject
    state = project.generation_metadata.get('speaker_recovery') or {}
    labels = [label for group in groups for label in group]
    roles = state.get('roles') or {}
    if len(labels) != len(set(labels)) or any(not label_scope(label) for label in labels):
        raise ValueError('说话人用途已变化，请重新分析。')
    # Per label, not per project: a role the user chose for another speaker
    # does not block voices nobody has decided yet. In a reviewed group the
    # first label may be the 主要 speaker a person already chose (the target).
    for group in groups:
        for index, label in enumerate(group):
            if (index == 0 and reviewed_by == 'user' and roles.get(label) in ('main', 'unconfirmed')
                    and label in {speaker.id for speaker in project.speakers}):
                continue
            if roles.get(label) != 'unconfirmed':
                raise ValueError('候选包含已人工确认用途的说话人，请使用手动合并。')
            if _decided(project, state, label):
                raise ValueError('候选包含人工设置的说话人，请使用手动合并。')
    tier = AUTOMATIC if reviewed_by == 'automatic' else REVIEW
    _check_groups(project, report, groups, tier)
    if reviewed_by == 'automatic':
        # This is a new, unpublished recognition project. The merge changes
        # only identities and their reversible metadata, never acoustic
        # evidence/media/styles. Avoid serializing, reconstructing and
        # repeatedly validating the whole evidence tree on this hot path.
        result = SubtitleProject(**{field.name:getattr(project,field.name) for field in fields(SubtitleProject)})
        result.cues=copy.deepcopy(project.cues)
        result.speakers=copy.deepcopy(project.speakers)
        result.generation_metadata=dict(project.generation_metadata)
        for key in ('speaker_organization','speaker_names'):
            if key in result.generation_metadata:
                result.generation_metadata[key]=copy.deepcopy(result.generation_metadata[key])
        result.studio_state=copy.deepcopy(project.studio_state)
    else:
        result = SubtitleProject.from_dict(project.to_dict())
    if reviewed_by=='automatic':
        state = dict(state,roles=dict(state.get('roles',{})),display_labels=dict(state.get('display_labels',{})),
                     cue_cache={k:list(v) for k,v in state.get('cue_cache',{}).items()})
    else:
        state = copy.deepcopy(state)
    saved = state.setdefault('cue_cache', {})
    display = state.setdefault('display_labels', {})
    organization = result.generation_metadata.setdefault('speaker_organization', {})
    originals = organization.setdefault('original_speakers', {})
    sources = {}
    for group in groups:
        target = group[0]
        for label in group[1:]:
            sources[label] = target
            state['roles'][label] = 'merge:' + target
    for speaker in result.speakers:
        if speaker.id in sources:
            from ..projects.studio_project import speaker_record
            originals[speaker.id] = speaker_record(speaker)
            display[speaker.id] = speaker.name or speaker.id
    from ..timeline.set_aside_captions import left_out
    for entry in left_out(result):          # a highlight left these out; they are on their way back
        if entry['cue']['speaker_id'] in sources:
            saved.setdefault(entry['cue']['speaker_id'], []).append(dict(entry['cue']))
    for cue in result.cues:
        if cue.speaker_id in sources:
            label = cue.speaker_id
            saved.setdefault(label, []).append(asdict(cue))
            cue.speaker_id = sources[label]
    # Existing cache entries are retained but a cue may only appear once.
    for label in sources:
        saved[label] = list({row['id']:row for row in saved.get(label, []) if isinstance(row,dict) and row.get('id')}.values())
    result.speakers = [speaker for speaker in result.speakers if speaker.id not in sources]
    order = [item for item in result.studio_state.get('speaker_track_order', []) if item not in sources]
    if order or 'speaker_track_order' in result.studio_state:
        result.studio_state['speaker_track_order'] = order
    members = _members(report)
    for label, target in sources.items():
        members[target] = sorted(set(members.get(target, [target])) | set(members.pop(label, [label])))
    return result, state, display, members


def apply_reviewed(project, report):
    """Prepare one undoable project update after the user reviews proposals."""
    import copy
    from ..projects.speaker_names import ensure_speaker_names
    if (report.get('version') not in READABLE_REVIEWS or report.get('cue_signature') != cue_signature(project.cues)):
        raise ValueError('字幕或说话人已变化，请重新分析声纹。')
    groups = report.get('groups') or []
    if not groups:
        raise ValueError('没有可应用的声纹候选。')
    result, state, display, members = _merge(project, report, groups, reviewed_by='user')
    display.update(ensure_speaker_names(result))
    pending = [label for label,role in state['roles'].items() if role == 'unconfirmed']
    state.update(needs_confirmation=bool(pending), confirmed_by='user', unconfirmed_candidates=pending)
    state['voiceprint_review'] = {
        key:copy.deepcopy(report.get(key)) for key in
        ('version','groups','cue_signature','sample_counts','sample_intervals','pair_scores','conflicts','meaning')}
    state['voiceprint_review'].update(reviewed_by='user', members=members)
    result.generation_metadata['speaker_recovery'] = state
    result.validate()
    return result


def apply_automatic(project):
    """New recognition projects only: merge strong groups in place; True when merged.

    Captions, times and translations are untouched; only their speaker moves.
    The decision is per label, so caption text normalised after the
    comparison does not matter. Remaining candidates are re-stamped for
    说话人管理 against the merged captions.
    """
    import copy
    from ..projects.speaker_names import default_names, initialize_speaker_names
    state = project.generation_metadata.get('speaker_recovery') or {}
    processing = state.get('processing') or {}
    report = processing.get('voiceprint_review')
    if processing.get('preserve_detected_tracks'): return False
    if (not isinstance(report, dict) or report.get('version') != VERSION or state.get('confirmed_by')
            or not report.get('automatic_groups')):
        return False
    present = {speaker.id for speaker in project.speakers}
    groups = [list(group) for group in report['automatic_groups'] if set(group) <= present]
    if not groups:
        return False
    try:
        result, state, display, members = _merge(project, report, groups, reviewed_by='automatic')
    except ValueError as exc:
        processing['voiceprint_automatic_skipped'] = str(exc)
        return False
    # Nobody has named anyone yet: number the remaining voices S00, S01… again,
    # and give each merged label the next free number (reserved), so its card
    # and a later split never show a name another speaker already has.
    initialize_speaker_names(result)
    entries = result.generation_metadata['speaker_names']['entries']
    first = {}
    for cue in sorted(project.cues, key=lambda item: (item.start_ms, item.end_ms)):
        first.setdefault(cue.speaker_id, cue.start_ms)
    merged = sorted((label for group in groups for label in group[1:]), key=lambda label: (first.get(label, 0), label))
    originals = result.generation_metadata['speaker_organization']['original_speakers']
    for label, name in default_names(merged, [entry['name'] for entry in entries.values()]).items():
        entries[label] = dict(name=name, automatic=True, raw_label=label, scope=result.project_id,
                              backend=state.get('source', 'unknown'))
        display[label] = name
        if isinstance(originals.get(label), dict):
            originals[label]['name'] = name
    targets = {label:target for target,labels in members.items() for label in labels}
    remaining = []
    for group in report.get('groups') or ():
        mapped = sorted(set(targets.get(label, label) for label in group))
        if len(mapped) > 1 and set(mapped) <= {speaker.id for speaker in result.speakers}:
            remaining.append(mapped)
    review = copy.deepcopy(report)
    review.update(groups=remaining, members=members, cue_signature=cue_signature(result.cues))
    state['processing'] = dict(copy.deepcopy(processing), voiceprint_review=review)
    state['voiceprint_automatic'] = {'version':VERSION, 'groups':groups, 'reviewed_by':'automatic',
                                     'pair_scores':copy.deepcopy(report.get('pair_scores') or []),
                                     'automatic_support':copy.deepcopy(report.get('automatic_support') or [])}
    several = len(result.speakers) > 1
    state['needs_confirmation'] = several
    state['unconfirmed_candidates'] = [label for label,role in state['roles'].items() if role == 'unconfirmed']
    result.generation_metadata['speaker_recovery'] = state
    result.generation_metadata.setdefault('speaker_organization', {})['needs_manual_host_selection'] = several
    project.cues, project.speakers = result.cues, result.speakers
    project.generation_metadata, project.studio_state = result.generation_metadata, result.studio_state
    return True
