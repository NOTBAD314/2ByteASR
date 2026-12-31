"""Check a captured sequence of visible frame IDs against actual post-edit source intervals.

One numbered file per run. The capture includes unreadable changes. No decoded
player screenshot is substituted for a missing presentation.
"""
from bisect import bisect_left
from fractions import Fraction
import json
from pathlib import Path
import sys


def times(table):
    base = Fraction(table['time_base'])
    start = Fraction(str(table.get('start') or 0))
    pts = [(p*base-start)*1000 for p in table['pts']]
    if not pts or any(a>=b for a,b in zip(pts,pts[1:])):
        raise ValueError('non-monotonic or empty presentation table')
    return pts


def audit(pts, pictures, inputs, edits):
    if not pictures or not edits or len(inputs)!=2*len(edits):
        raise ValueError('incomplete edit sequence')
    if any(t1>t2 for (t1,_),(t2,_) in zip(pictures,pictures[1:])):
        raise ValueError('non-monotonic capture')
    results = []
    for i, edit in enumerate(edits):
        at = inputs[2*i]['at']
        end = inputs[2*i+2]['at'] if i+1<len(edits) else float('inf')
        clips=edit['after']
        if clips == edit['before'] or not clips:
            raise ValueError('edit did not take effect')
        stems = {c[4] for c in clips}
        if len(stems)!=1:
            raise ValueError('multi-source checks require a source marker')
        ranges = [(s, s+(b-a)*Fraction(str(speed))) for a,b,s,speed,_ in clips]
        def valid(frame):
            return any(pts[frame] < hi and pts[frame+1] > lo for lo,hi in ranges)
        pre = [frame for t,frame in pictures if t<at]
        after = [(round((t-at)*1000,3),n) for t,n in pictures if at<=t<end]
        if not pre:
            raise ValueError('no pre-edit presentation')
        bad, unknown, regressions = [], [], []
        previous = pre[-1]
        # These fixtures have increasing source order with forward jumps.
        for t, n in after:
            if not isinstance(n,int) or not 0<=n<len(pts)-1:
                unknown.append(t)
                continue
            if not valid(n):
                bad.append((t,n))
            if previous is not None and n < previous:
                regressions.append((t,previous,n))
            previous = n
        eof=inputs[2*i+1]['eof']
        if eof:
            source=ranges[-1][1]
            wanted=bisect_left(pts,source)-1
        else:
            # The actual left edge of the successor is derived from the accepted edit,
            # independent of the Qt cursor's paint time.
            kept={tuple(row) for row in edit['before']}
            successors=[row for row in clips if tuple(row) not in kept and
                        any(row[2:]==old[2:] and row[0]!=old[0] for old in edit['before'])]
            if successors:
                source=successors[0][2]
                wanted=bisect_left(pts,source)
            elif (clips[-1][1] == inputs[2*i+1].get('head')
                  and clips[-1][1] < edit['before'][-1][1]):
                # Independent music can outlive the picture. A barcode cannot
                # prove this gap was actually cleared, so never count it as a pass.
                source=ranges[-1][1]
                wanted=None
            else:
                raise ValueError('no successor at the new seam')
        first=next((t for t,n in after if wanted is not None and n==wanted),None)
        results.append(dict(index=i,expected=wanted,source_ms=float(source),first_ms=first,
                            picture_gap_unverified=wanted is None,
                            previous=pre[-1],changes=len(after),removed=bad,unreadable=unknown,
                            backwards=regressions,tail=previous,eof=eof,
                            retained_before=pre[-1] is not None and 0<=pre[-1]<len(pts)-1 and valid(pre[-1]),
                            max_change_gap_ms=max((b[0]-a[0] for a,b in zip(after,after[1:])),default=None)))
    return results


def evaluate(folder, tables):
    def read(key):
        return json.loads((folder/key).read_bytes())
    table = json.loads((tables/(read('case.jsonl')['name']+'.json')).read_bytes())
    clocks=[json.loads(line) for line in (folder/'w-input.jsonl').read_bytes().splitlines()]
    rows=audit(times(table),read('all_frames.jsonl'),clocks,read('edits.jsonl')['edits'])
    status=read('exit.jsonl')
    restored=json.loads((folder/'volume.jsonl').read_bytes().splitlines()[-1]).get('verified')
    good=bool(status['one_worker'] and not status['gui'] and not any(status['workers'].values()) and restored)
    return dict(process_ok=good,changes=len(read('all_frames.jsonl')),edits=rows)


if __name__=='__main__':
    print(json.dumps(evaluate(Path(sys.argv[1]), Path(sys.argv[2])),indent=2))
