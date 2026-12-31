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
        self.last=self.since=0.
        self.losses=0
        self.ack_time=0.
        self.previous=None
        self.hits=0

    def acknowledgements(self, uploads, fps):
        """Measure accepted original rasters. An mpv ACK is not a GPU timestamp."""
        if not uploads:
            return False
        fresh=[]
        from itertools import islice
        # Bound work even if a disconnected player rejected its whole queue.
        for row in tuple(islice(reversed(uploads),240)):
            at=row.get('applied_at') or 0.
            if at and at<=self.ack_time:
                break
            if at and row.get('accepted') and 'project_ms' in row:
                fresh.append(row)
        changed=False
        budget=1000/float(fps)
        for row in reversed(fresh):
            at=self.ack_time=row['applied_at']
            start=row.get('compose_start')
            if not start or start<self.since or row.get('still') or row.get('frame_replay'):
                self.previous=None
                continue
            if row.get('render_chunk'):
                self.hits+=1
                self.previous=None
                continue
            ms=row['project_ms']
            frame=int(max(0,ms)*fps/1000)
            epoch=(row.get('epoch'),tuple((l.get('clip_id'),l.get('generation')) for l in row.get('layers',())))
            slow=(at-start)*1000>budget
            if self.previous:
                last,position,prior=self.previous
                # A seek, pause or actor change must not mark the skipped region.
                gap=(at-last)*1000
                slow |= (epoch==prior and 1.6*budget<gap<350 and
                         1.5*budget<ms-position<min(350,2*gap))
            self.previous=at,ms,epoch
            if slow and not self.frames.get(frame):
                self.frames[frame]=True
                changed=True
        while len(self.frames)>9600:self.frames.popitem(last=False)
        return changed

    def cut(self, now):
        self.last=self.since=self.ack_time=now
        self.previous=None

    def collect(self,worker,fps):
        samples=tuple(worker.samples)
        latest=worker.live.quality_losses
        changed=False
        for sample in reversed(samples):
            if sample.get('compose_end',0)<=self.last:break
            if sample.get('render_chunk') or sample.get('still') or sample.get('frame_replay') or 'project_ms' not in sample:continue
            frame=int(max(0,sample['project_ms'])*fps/1000)
            slow=(sample.get('composition_ms',0)>1000/float(fps) or sample.get('space_scale',1)<.999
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
