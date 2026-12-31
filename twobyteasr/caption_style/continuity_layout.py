"""Seek-independent slot leases for local continuous subtitle chains."""
from __future__ import annotations

import heapq
from bisect import bisect_left, bisect_right
from dataclasses import replace
from time import perf_counter
from PySide6.QtCore import QRectF

from ..subtitle_rules.display_continuity import continuity_successors, chain_key, MAX_DISPLAY_MS


def cue_key(cue):
    return str(getattr(cue,'id',getattr(cue,'cue_id','')))


def continuity_components(cues):
    rows=sorted(cues,key=lambda c:(c.start_ms,c.end_ms,cue_key(c)))
    successors=continuity_successors(rows)
    by_id={cue_key(c):c for c in rows}
    starts=[cue.start_ms for cue in rows]
    lane_starts={}
    for cue in rows:
        lane_starts.setdefault(chain_key(cue),[]).append(cue.start_ms)
    clusters,cluster=[],[]
    ending=(float('-inf'),False)
    for cue in rows:
        if cluster and (cue.start_ms>ending[0] or cue.start_ms==ending[0] and not ending[1]):
            clusters.append(cluster)
            cluster=[]
        cluster.append(cue)
        successor=by_id.get(successors.get(cue_key(cue)))
        if successor is not None:
            # A solo continuation can start a compact independent component.
            # Connect the lease across a gap only when a different owner
            # actually enters there. Real overlaps already connect naturally.
            lane=lane_starts[chain_key(cue)]
            all_entries=bisect_right(starts,successor.start_ms)-bisect_left(starts,cue.end_ms)
            same_entries=bisect_right(lane,successor.start_ms)-bisect_left(lane,cue.end_ms)
            if all_entries==same_entries:
                successor=None
        ending=max(ending,(cue.end_ms,False),
                   (successor.start_ms,True) if successor else (cue.end_ms,False))
    if cluster:
        clusters.append(cluster)
    return clusters


class ContinuityLayout:
    """Measure a bounded lookahead; replay events only once per revision."""
    def __init__(self,rows,snapshots_for,*,bounds_for=None,enabled=True):
        self.rows=sorted(rows,key=lambda c:(c.start_ms,c.end_ms,cue_key(c)))
        self.by_id={cue_key(c):c for c in self.rows}
        self.successors=continuity_successors(self.rows)
        self.predecessors={right:left for left,right in self.successors.items()}
        self.snapshots_for=snapshots_for
        self.bounds_for=bounds_for
        self.enabled=enabled
        self.cursor=0
        self.active={}
        self.endings=[]
        self.offsets={}
        self.warnings=[]
        self.members={}
        self.bounds={}

    def load(self,key):
        if key not in self.members:
            self.members[key]=tuple(self.snapshots_for(self.by_id[key]))
        return self.members[key]

    def bounds_of(self,key):
        if key not in self.bounds:
            from .collision_layout import visual_bounds
            box=QRectF()
            for snapshot in self.load(key):
                supplied=self.bounds_for(snapshot) if self.bounds_for else None
                value=supplied if supplied is not None else snapshot.collision_bounds
                value=visual_bounds(snapshot) if value is None else QRectF(*value) if not isinstance(value,QRectF) else value
                box=box.united(value)
            self.bounds[key]=box
        return QRectF(self.bounds[key])

    def reserved_snapshots(self,key):
        box=self.bounds_of(key)
        next_key=self.successors.get(key)
        horizon=self.by_id[key].start_ms+MAX_DISPLAY_MS
        measured=0
        while next_key and self.by_id[next_key].start_ms<=horizon and measured<64:
            box=box.united(self.bounds_of(next_key))
            next_key=self.successors.get(next_key)
            measured+=1
        return [replace(snapshot,collision_bounds=(box.x(),box.y(),box.width(),box.height()))
                for snapshot in self.load(key)]

    def ready_through(self, target):
        return self.cursor == len(self.rows) or self.rows[self.cursor].start_ms > target

    def advance(self,target,*,work_ms=None):
        from .collision_layout import solve_layout
        deadline = perf_counter() + work_ms / 1000 if work_ms is not None else None
        while not self.ready_through(target):
            at=self.rows[self.cursor].start_ms
            while self.endings and self.endings[0][0]<=at:
                _,key=heapq.heappop(self.endings)
                self.active.pop(key,None)
                self.members.pop(key,None)
            stop=self.cursor+1
            while stop<len(self.rows) and self.rows[stop].start_ms==at:
                stop+=1
            entering=[cue_key(row) for row in self.rows[self.cursor:stop]]
            fixed={snapshot.cue_id:self.offsets[snapshot.cue_id]
                   for values in self.active.values() for snapshot in values}
            new_snapshots=[]
            for key in entering:
                snapshots=self.reserved_snapshots(key)
                previous=self.predecessors.get(key)
                # Resume a lease before placing unrelated simultaneous entries.
                # A safe solo entry can compact after the other chain ended.
                if previous and (self.active or len(entering)>1):
                    prior=self.offsets.get(previous)
                    if prior is not None:
                        fixed.update((s.cue_id,prior) for s in snapshots)
                new_snapshots.extend(snapshots)
            layout=solve_layout([s for values in self.active.values() for s in values]+new_snapshots,
                                enabled=self.enabled,fixed_offsets=fixed)
            self.warnings.extend(layout.warnings)
            for key in entering:
                snapshots=tuple(s for s in new_snapshots if s.cue_id==key or s.cue_id==key+'#tr')
                self.active[key]=snapshots
                for snapshot in snapshots:
                    self.offsets[snapshot.cue_id]=layout.offsets.get(snapshot.cue_id,0.)
                successor=self.by_id.get(self.successors.get(key))
                end=successor.start_ms if successor else self.by_id[key].end_ms
                heapq.heappush(self.endings,(end,key))
            self.cursor=stop
            if deadline is not None and perf_counter() >= deadline:
                break
        return self.offsets

def canvas_leases(project, snapshots):
    """One vertical lease per bilingual owner. Never evict an active caption."""
    from .collision_layout import CollisionLayout, visual_bounds
    from .canvas_flow import protected_boxes, safe_area
    from .bilingual_layout import is_companion

    pins = project.studio_state.get('portrait_canvas',{}).get('pins',{})
    groups = {}
    warnings = []
    for s in snapshots:
        key = s.cue_id[:-3] if is_companion(s.cue_id) else s.cue_id
        groups.setdefault(key, []).append(s)
    rows = []
    for key, group in groups.items():
        bounds = QRectF()
        parts = []
        for s in group:
            if s.resolved_caption.requires_split:
                warnings.append(f'{key} 文字超出画布，请拆句')
            if s.style_recipe.get('webTheme') and s.collision_bounds is None:
                warnings.append(f'{key} 请先量测主题边界')
            box = QRectF(*s.collision_bounds) if s.collision_bounds is not None else visual_bounds(s)
            if any(box.intersects(p) for p in parts):
                warnings.append(f'{key} 双语间距不足，请调整两行间距')
            parts.append(box)
            bounds = bounds.united(box)
        rows.append((key not in pins and not any(s.position_locked for s in group),group[0].start_ms,key,bounds,group))
    offsets, placed, previous = {}, [], {}
    # Reserve manual locks before earlier automatic captions which overlap them.
    for movable,start,key,box,group in sorted(rows,key=lambda row:row[:3]):
        first = group[0]
        end = first.end_ms
        w,h = first.playres_x,first.playres_y
        safe = safe_area(w,h)
        gap = max(2.,8*h/1080)
        occupied = list(protected_boxes(project,start,end,w,h))
        occupied.extend(other for a,b,other in placed if a<end and b>start)
        relevant = [r for r in occupied if box.left()<r.right()+gap and box.right()>r.left()-gap]
        lane = (first.speaker,first.continuity_track)
        prior = previous.get(lane)
        target = box.bottom()
        if movable and prior and 0 <= start-prior[0] <= 250 and not first.continuity_break:
            target = prior[1]
        candidates = {box.bottom()-pins.get(key,0.)*h}
        if movable:
            candidates.update([target,safe.bottom(),safe.top()+box.height()])
            for other in relevant:
                candidates.update([other.top()-gap,other.bottom()+gap+box.height()])
        result = None
        for bottom in sorted(candidates,key=lambda y:(abs(y-target),y)):
            test = box.translated(0,bottom-box.bottom())
            if (safe.adjusted(-.001,-.001,.001,.001).contains(test)
                    and all(test.bottom()<=r.top()-gap+.001 or test.top()>=r.bottom()+gap-.001 for r in relevant)):
                result = test
                break
        if result is None:
            reason = '锁定位置冲突，请解除锁定' if not movable else '没有安全空位，请拆句或改用全景'
            warnings.append(f'{key} {reason}')
            result = box
        placed.append((start,end,result))
        previous[lane] = (end,result.bottom())
        offsets.update((s.cue_id,box.top()-result.top()) for s in group)
    return CollisionLayout(offsets,tuple(dict.fromkeys(warnings)))
