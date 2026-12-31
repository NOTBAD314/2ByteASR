"""Effects use independent process pairs, never repeated events as independent launches."""
from statistics import median


def per_pair(check, a, b, values, interval):
    state=check['status']
    if state in ('load','diagnostic','incomparable','environment'):
        return [state]
    reasons=[]
    grouped=[(values(x),values(y)) for x,y in zip(a,b)]
    first=[y[0]-x[0] for x,y in grouped]
    budget=max(2, .10*median(x[0] for x,y in grouped))
    bounds,confidence=interval(first)
    check['first_ms']=bounds
    if sum(v>budget for v in first)==1 and len(first)>1:
        reasons.append('single-launch')
    if confidence=='95%' and bounds[0]>budget:
        reasons.append('process-start' if check['op'] in ('open','startup') else 'first-action')
    if all(len(x)>=6 for x,y in grouped):
        def shift(rows):
            # Discard the very first invocation and compare equal-sized blocks.
            n=(len(rows)-1)//3
            return median(rows[-n:])-median(rows[1:1+n])
        diffs=[shift(y)-shift(x) for x,y in grouped]
        check['drift_ms'],kind=interval(diffs)
        if kind=='95%' and check['drift_ms'][0]>max(2,.1*check['a']['p50']):
            reasons.append('accumulating')
    if state=='regression':
        reasons.append('stable')
    if state in ('existing-tail','new-tail','review-tail'):
        reasons.append(state)
    return reasons or [state]


def shapes(checks, runs, interval):
    # Compare change in slopes for the last three measured sizes with
    # identical settings. Clip count covaries; this is a fixture-level effect.
    for c in checks:
        if c['status'] in ('load','diagnostic','environment','incomparable'):
            continue
        series=[x for x in checks if all(x[k]==c[k] for k in ('group','left','right','op'))
                and x['size'] in 'ACDE' and x['size']<=c['size']]
        series.sort(key=lambda x:x['size'])
        if len(series)<3 or any(x.get('interval')!='95%' or x['status'] in
                                 ('load','diagnostic','environment','incomparable') for x in series[-3:]):
            continue
        levels=[]
        envs=set()
        for row in series[-3:]:
            points={}
            for r in runs:
                if r['group']!=c['group'] or r['size']!=row['size'] or r['arm'] not in (c['left'],c['right']):
                    continue
                env=r['env']
                envs.add(tuple(repr(env.get(key)) for key in ('dpr','depth','lab','machine','protocol',
                    'window','repeat','qt','python','mpv','media_sha256','method','script_sha256')))
                points[r['turn'],r['arm']]=(env['cues'],median(v['ms'] for v in r['rows'] if v['op']==c['op']),
                                             r.get('commit'),r.get('worker'))
            levels.append(points)
        if len(envs)!=1 or any(set(d)!=set(levels[0]) for d in levels):
            continue
        extra=[]
        for t,arm in levels[0]:
            if arm!=c['left']:
                continue
            def bend(key):
                p,q,s=[level[t,key] for level in levels]
                if p[2:]!=q[2:] or q[2:]!=s[2:] or not p[0]<q[0]<s[0]:
                    return None
                return s[1]-q[1]-(q[1]-p[1])*(s[0]-q[0])/(q[0]-p[0])
            left,right=bend(arm),bend(c['right'])
            if left is not None and right is not None:
                extra.append(right-left)
        if len(extra)==c['pairs']:
            c['bend_ms'],kind=interval(extra)
            if kind=='95%' and c['bend_ms'][0]>max(2,.1*c['a']['p50']):
                c['signals'].append('nonlinear')
                c['status']='regression'
