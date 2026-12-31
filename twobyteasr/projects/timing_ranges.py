"""Lossless range records for the external manual-timing log.

Project undo is independent of this diagnostic stream. Opening the timing
report may enumerate line changes; editing never requests their expansion.
"""
import json
from pathlib import Path


def encode_range(batch, root, checkpoint):
    from .timing_journal import _line_bytes
    before,after=batch.ids.before,batch.ids.after
    def entry(row):
        return None if row is None else (row.start_ms,row.end_ms,row.text[:24])
    ids=sorted(root.native_removed|root.native_inserted|root.native_modified)
    event=dict(t=batch.stamp,revision=batch.revision,action=batch.action,
               timing_range_v1=root.native_translate,
               boundary=[[key,entry(before.get_by_id(key)),entry(after.get_by_id(key))] for key in ids])
    if checkpoint:
        event["seed"]={row.id:entry(row) for row in before}
    return _line_bytes(event)[:-1]


def iter_changes(path):
    """Yield the same per-cue records in edit order for v1 and range journals."""
    rows=None
    with Path(path).open(encoding="utf8") as stream:
        for line in stream:
            event=json.loads(line)
            if 'timing_range_v1' not in event:
                rows=None
                yield event
                continue
            rows=event.pop('seed',rows)
            if rows is None:
                raise ValueError('timing range missing checkpoint')
            pivot,by=event.pop('timing_range_v1')
            touched={}
            for key,old,new in event.pop('boundary'):
                if key in touched or rows.get(key)!=old:
                    raise ValueError('timing history mismatch')
                touched[key]=new
            for key in sorted(rows.keys()|touched.keys()):
                old=rows.get(key)
                if key in touched:
                    new=touched[key]
                elif old[0]>=pivot:
                    new=[old[0]+by,old[1]+by,old[2]]
                else:
                    continue
                if new is None:
                    rows.pop(key)
                else:
                    rows[key]=new
                prior,following=(old[:2] if old else None),(new[:2] if new else None)
                if prior!=following:
                    yield dict(event,cue=key,before=prior,after=following,text=new[2] if new else '')

