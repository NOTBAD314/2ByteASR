"""Time-sorted clip and edge indexes for the editable timeline, including disabled lanes."""
from bisect import bisect_left, bisect_right
from ..playback.playback_plan import IntervalIndex


class LaneIndex:
    def __init__(self, clips):
        self.intervals = IntervalIndex(clips,lambda c:c.timeline_in_ms,lambda c:c.timeline_out_ms)
        self.edges = sorted((ms,i,k) for i,c in enumerate(clips)
                            for k,ms in enumerate((c.timeline_in_ms,c.timeline_out_ms)))
        self.clips = clips

    def window(self, start, end):
        index = self.intervals
        low = max(0,bisect_left(index.prefix_ends,start)-1)
        high = bisect_right(index.starts,end)+1
        return tuple(row for _,row,_ in sorted(index.rows[low:high]))

    def near(self, ms, tolerance):
        lo = bisect_left(self.edges,(ms-tolerance,))
        hi = bisect_right(self.edges,(ms+tolerance,float('inf')))
        return ((time,self.clips[index],end) for time,index,end in self.edges[lo:hi])


def index_for(project,track):
    from ..playback.playback_plan import playback_plan
    plan = playback_plan(project)
    indexes = getattr(plan,'_media_lane_indexes',None)
    if indexes is None or getattr(plan,'_media_lane_revision',None)!=plan.revision:
        plan._media_lane_revision = plan.revision
        indexes = plan._media_lane_indexes = {}
    key = id(track)
    if key not in indexes:
        indexes[key] = LaneIndex(track.clips)
    return indexes[key]
