"""Constrained clustering for request-scoped ECAPA voiceprints."""
from __future__ import annotations

from collections import defaultdict
from itertools import combinations, product
from statistics import median

ANCHOR = dict(seed=.65, seed_lowest=.55, centroid=.56, median=.56,
              half_median=.44, support=.60, negative_max=.20, margin=.08, marginal_margin=.12,
              core_min=.55, core_relative=.15, core_support=.60,
              within_scope_centroid=.72, within_scope_lowest=.65,
              # Two voices heard at length in different requests, with nobody else near: one weak pair of
              # halves does not part them. A film in two parts has only this one pair to go by.
              long_seconds=20., long_centroid=.70, long_lowest=.45, long_lead=.15)
PROBE = dict(centroid=.64, median=.60, margin=.12, seconds=1.5,
             within_scope_centroid=.70, within_scope_median=.65, conflict_margin=.08)


def _centroid(labels, vectors):
    import numpy as np

    rows = np.stack([vectors[label] for label in sorted(labels)])
    center = rows.sum(axis=0)
    center /= max(float(np.linalg.norm(center)), 1e-9)
    if len(rows) >= 3:
        alignment = rows @ center
        core = rows[alignment >= max(ANCHOR['core_min'], float(np.median(alignment)) - ANCHOR['core_relative'])]
        if len(core) >= max(2, ANCHOR['core_support'] * len(rows)) and len(core) < len(rows):
            center = core.sum(axis=0)
            center /= max(float(np.linalg.norm(center)), 1e-9)
    return center


def _score(left, right, center_left, center_right, pairs):
    if len(center_left) != len(center_right):
        return None
    evidence = [pairs.get(tuple(sorted((a,b)))) for a,b in product(left, right)]
    if any(item is None for item in evidence):
        return None
    return {
        'centroid': round(float(center_left @ center_right), 4),
        'median': median(item['whole'] for item in evidence),
        'half_median': median(item['lowest'] for item in evidence),
        'support': sum(item['whole'] >= .56 and item['lowest'] >= .40 for item in evidence)/len(evidence),
        'negative': sum(item['whole'] < .38 or item['lowest'] < .25 for item in evidence)/len(evidence),
    }


def anchor_step(left, right, score, pairs, scopes, *, margin=None):
    score = dict(score, margin=margin)
    local_evidence = [pairs[tuple(sorted((a,b)))] for a,b in product(left,right) if scopes[a]==scopes[b]]
    if local_evidence:
        # A good centroid must not cover up a weak direct comparison in the
        # same request when two existing cross-request groups are joined.
        score['within_scope_whole'] = min(item['whole'] for item in local_evidence)
        score['within_scope_lowest'] = min(item['lowest'] for item in local_evidence)
    return dict(kind='anchor',left=left,right=right,score=score)


def probe_step(label, core, cosine, scores, seconds, scopes, *, margin=None):
    score = dict(centroid=cosine, median=median(scores.values()), seconds=seconds, margin=margin)
    if any(scopes[label]==scopes[a] for a in core):
        score['within_scope'] = True
    return dict(kind='probe',left=core,right=(label,),score=score)


def supported(step):
    """Shared acceptance criteria for clustering and persisted merge receipts."""
    score = step['score']
    margin = score['margin']
    if step['kind'] == 'probe':
        centroid = PROBE['within_scope_centroid'] if score.get('within_scope') else PROBE['centroid']
        core_median = PROBE['within_scope_median'] if score.get('within_scope') else PROBE['median']
        competing = score.get('competing_probe_margin')
        return (score['seconds'] >= PROBE['seconds'] and score['centroid'] >= centroid
                and score['median'] >= core_median and (margin is None or margin >= PROBE['margin'])
                and (competing is None or competing >= PROBE['conflict_margin']))
    if step['kind'] != 'anchor':
        return False
    if 'within_scope_whole' in score and (
            min(score['centroid'],score['within_scope_whole']) < ANCHOR['within_scope_centroid']
            or score['within_scope_lowest'] < ANCHOR['within_scope_lowest']):
        return False
    seed = score['centroid'] >= ANCHOR['seed']
    if len(step['left']) == len(step['right']) == 1:
        alone = (score.get('long_lead') is not None and score['long_lead'] >= ANCHOR['long_lead']
                 and score['centroid'] >= ANCHOR['long_centroid'])
        return (seed and score['half_median'] >= ANCHOR['long_lowest' if alone else 'seed_lowest']
                and (margin is None or margin >= ANCHOR['margin']))
    if not seed and max(len(step['left']),len(step['right'])) < 3:
        return False
    required_margin = ANCHOR['margin'] if seed else ANCHOR['marginal_margin']
    return (score['centroid'] >= ANCHOR['centroid'] and score['median'] >= ANCHOR['median']
            and score['half_median'] >= ANCHOR['half_median'] and score['support'] >= ANCHOR['support']
            and score['negative'] <= ANCHOR['negative_max'] and (margin is None or margin >= required_margin))


def _blocked(left, right, conflicts):
    return any(tuple(sorted((a,b))) in conflicts for a,b in product(left,right))


def _rival_scores(source, target, alternatives, conflicts):
    """Compare candidates that could match source but cannot be the target voice."""
    return [score for labels,score in alternatives
            if _blocked(target,labels,conflicts) and not _blocked(source,labels,conflicts)]


def _long_lead(i, j, active, links, scopes, seconds):
    """How far two long single voices of different requests are ahead of everybody else in those requests."""
    a, b = active[i], active[j]
    if len(a) != 1 or len(b) != 1 or scopes[a[0]] == scopes[b[0]]:
        return None
    if min(seconds.get(a[0], 0), seconds.get(b[0], 0)) < ANCHOR['long_seconds']:
        return None
    others = [score['centroid'] for source, target in ((i, j), (j, i)) for k, score in links[source].items()
              if k != target and any(scopes[label] == scopes[active[target][0]] for label in active[k])]
    return round(links[i][j]['centroid'] - max(others, default=0.), 4)


def cluster_anchors(vectors, pairs, conflicts, scopes, seconds=None):
    """Join strong anchors, then attach marginal groups supported by their core."""
    active = {i: (label,) for i,label in enumerate(sorted(vectors))}
    centers = {i: vectors[labels[0]] for i,labels in active.items()}
    links = {i: {} for i in active}
    steps = []

    def link(i,j):
        if _blocked(active[i], active[j], conflicts):
            return
        score = _score(active[i], active[j], centers[i], centers[j], pairs)
        if score is not None:
            links[i][j] = links[j][i] = score

    for i,j in combinations(active,2):
        link(i,j)
    sequence = len(active)
    while True:
        best = None
        quality = (-1., -1.)
        for i, neighbours in links.items():
            for j, score in neighbours.items():
                rank = (score['centroid'], score['median'])
                if i >= j or rank <= quality:
                    continue
                step = anchor_step(active[i],active[j],score,pairs,scopes)
                lead = _long_lead(i, j, active, links, scopes, seconds or {})
                if lead is not None:
                    step['score']['long_lead'] = lead
                if not supported(step):
                    continue
                rivals = []
                for source,target in ((i,j),(j,i)):
                    alternatives = ((active[k],candidate['centroid']) for k,candidate in links[source].items() if k!=target)
                    rivals.extend(_rival_scores(active[source],active[target],alternatives,conflicts))
                if rivals:
                    step['score']['margin'] = round(score['centroid'] - max(rivals), 4)
                if supported(step):
                    best = (i,j,step)
                    quality = rank
        if best is None:
            break
        i,j,step = best
        steps.append(step)
        labels = tuple(sorted(active.pop(i) + active.pop(j)))
        for old in (i,j):
            for k in links.pop(old):
                links[k].pop(old)
            centers.pop(old)
        active[sequence] = labels
        links[sequence] = {}
        centers[sequence] = _centroid(labels, vectors)
        for k in sorted(links.keys() - {sequence}):
            link(k,sequence)
        sequence += 1
    return list(active.values()), steps


def attach_probes(anchors, vectors, probes, seconds, conflicts, scopes):
    """Compare short tokens only against frozen cores, even after other attachments."""
    cores = [tuple(group) for group in anchors]
    centers = [_centroid(group, vectors) for group in cores]
    groups = [list(group) for group in cores]
    preliminary = []
    review = {}
    for label,vector in sorted(probes.items()):
        ranked = sorted(((round(float(vector @ center),4), i) for i,center in enumerate(centers)
                         if len(vector)==len(center)), reverse=True)
        if not ranked:
            continue
        value,i = ranked[0]
        core = cores[i]
        rivals = _rival_scores((label,),core,((cores[k],score) for score,k in ranked[1:]),conflicts)
        margin = round(value-max(rivals),4) if rivals else None
        if value < .55 or _blocked((label,),core,conflicts):
            continue
        if seconds[label] < PROBE['seconds'] and (value < .68 or margin is not None and margin < PROBE['margin']):
            continue
        scores = {a:round(float(vectors[a] @ vector),4) for a in core}
        for a,score in scores.items():
            if score >= .50:
                review[tuple(sorted((a,label)))] = dict(whole=score, lowest=score, tier='review',
                                                       basis='short_probe_listen', centroid=value)
        step = probe_step(label,core,value,scores,seconds[label],scopes,margin=margin)
        if supported(step):
            preliminary.append((value,i,label,step))
    by_core = defaultdict(list)
    for value,i,label,step in preliminary:
        by_core[i].append((label,value))
    steps = []
    for value,i,label,step in sorted(preliminary,reverse=True):
        rivals = _rival_scores(cores[i],(label,),(((other,),score) for other,score in by_core[i]),conflicts)
        if rivals:
            step['score']['competing_probe_margin'] = round(value-max(rivals),4)
        if supported(step) and not _blocked(groups[i],(label,),conflicts):
            groups[i].append(label)
            steps.append(step)
    return steps, review


def replay_steps(steps, present, conflicts):
    """Rebuild only supported groups when final cues remove a label or add a conflict."""
    groups = {label: {label} for label in present}
    for step in steps:
        left, right = set(step['left']), set(step['right'])
        if not left or not right or left & right or not (left | right) <= groups.keys():
            continue
        if not supported(step):
            continue
        existing_left, existing_right = groups[min(left)], groups[min(right)]
        if step['kind'] == 'anchor' and existing_left != left:
            continue
        if not left <= existing_left or existing_right != right or _blocked(existing_left, right, conflicts):
            continue
        merged = existing_left | right
        for label in merged:
            groups[label] = merged
    return [list(group) for group in sorted({tuple(sorted(g)) for g in groups.values() if len(g) > 1})]
