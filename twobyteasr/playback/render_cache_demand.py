"""Decide per source interval, from original playback samples and a bounded estimate."""
from collections import OrderedDict

BUDGET=1000/60


def estimated_cost(rows,costs):
    """Unknown ordinary effects get measured live. Multiple spatial layers raise the estimate."""
    total=0.
    spatial=0
    for row,_ in rows:
        effects=row.get('effects') or {}
        space=effects.get('layer3d') or {}
        spatial+=bool(space.get('enabled') or (row.get('transform') or {}).get('space'))
        stack=tuple(e.get('id') for e in effects.get('fxStack',()) if e.get('enabled',True))
        total+=costs.get(stack,0.)
    return total+spatial*8.5


def measured(first,count,slow,fast):
    """True / False when live playback showed the section too slow / fast enough, None before that."""
    samples=range(first,first+count)
    if any(n in slow for n in samples):return True
    if sum(n in fast for n in samples)>=min(3,count):return False
    return None


def needed(first,count,estimate,slow,fast):
    seen=measured(first,count,slow,fast)
    return estimate>BUDGET if seen is None else seen


class Observations:
    def __init__(self):
        self.frames=OrderedDict()
        self.last=0.
        self.losses=0

    def collect(self,worker,fps):
        samples=tuple(worker.samples)
        latest=worker.live.quality_losses
        changed=False
        for sample in reversed(samples):
            if sample.get('compose_end',0)<=self.last:break
            if sample.get('render_chunk') or 'project_ms' not in sample:continue
            frame=int(max(0,sample['project_ms'])*fps/1000)
            slow=(sample.get('composition_ms',0)>BUDGET or sample.get('space_scale',1)<.999
                  or (sample is samples[-1] and latest>self.losses))
            prior=self.frames.get(frame)
            value=bool(prior or slow)
            if prior is None or prior!=value:
                self.frames[frame]=value
                changed=True
        if samples:self.last=max(self.last,samples[-1].get('compose_end',0))
        self.losses=latest
        while len(self.frames)>9600:self.frames.popitem(last=False)
        return changed

    def sets(self):
        return ({n for n,bad in self.frames.items() if bad},{n for n,bad in self.frames.items() if not bad})

    def invalidate(self,first,count):
        for n in range(first,first+count):self.frames.pop(n,None)
