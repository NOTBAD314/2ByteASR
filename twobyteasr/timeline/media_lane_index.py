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

    def linked_sounds(self, video_id):
        if not hasattr(self,'_sounds'):
            sounds={}
            for clip in self.clips:
                if clip.linked_video_clip_id:
                    sounds.setdefault(clip.linked_video_clip_id,[]).append(clip)
            self._sounds=sounds
        return self._sounds.get(video_id,())

    def by_id(self, key):
        if not hasattr(self,'_by_id'):
            self._by_id={c.id:c for c in self.clips}
        return self._by_id.get(key)


class LinkedLaneIndex:
    """Borrow the playback boundaries for one validated pair of disjoint lanes."""
    def __init__(self, clips, index):
        self.clips = clips
        self.starts = index.starts
        self.ends = index.prefix_ends

    def window(self, start, end):
        lo = max(0, bisect_left(self.ends, start) - 1)
        hi = bisect_right(self.starts, end) + 1
        return tuple(self.clips[lo:hi])

    def near(self, ms, tolerance):
        # A clip's end precedes the next start even when both share a time.
        lo, hi = ms - tolerance, ms + tolerance
        for i in range(bisect_left(self.ends, lo), bisect_right(self.starts, hi)):
            if self.starts[i] >= lo:
                yield self.starts[i], self.clips[i], 0
            if self.ends[i] <= hi:
                yield self.ends[i], self.clips[i], 1


def index_for(project,track):
    from ..playback.playback_plan import playback_plan
    plan = playback_plan(project)
    indexes = getattr(plan,'_media_lane_indexes',None)
    if indexes is None or getattr(plan,'_media_lane_revision',None)!=plan.revision:
        plan._media_lane_revision = plan.revision
        indexes = plan._media_lane_indexes = {}
    key = id(track)
    if key not in indexes:
        if plan.linked_preview is not None and (track is plan.tracks[0][0] or track is project.audio_tracks[0]):
            indexes[key] = LinkedLaneIndex(track.clips, plan.tracks[0][1])
        else:
            indexes[key] = LaneIndex(track.clips)
    return indexes[key]
