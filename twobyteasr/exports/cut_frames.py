"""Which output frame a cut starts on, and which source picture it shows.

Cuts are stored in whole milliseconds; the frame edge they were made on usually is not one
(frame 2 at 30 fps starts at 66.667 ms and is stored as 67). A cut within half a millisecond of
a frame edge is that edge. Any other cut stays where it is, and every output frame shows the
picture that is on screen when the frame starts.

Every part of one export has to count this way: a layer or an effect that starts one frame
after its own clip leaves a frame without it at the cut.
"""
from fractions import Fraction
import math

HALF = Fraction(1, 2000)
# FFmpeg rounds a seek to half a tick (33 us at 1/15360): an exact tie must not flicker.
GUARD = Fraction(1, 25000)


def frame_index(milliseconds, start, fps):
    """First output frame at or after a stored cut. ``start`` is the output's first instant, in seconds."""
    return math.ceil((Fraction(milliseconds)/1000 - HALF - start)*fps)


def frame_count(duration, fps):
    return max(1, math.ceil((Fraction(str(duration)) - HALF)*fps))


def snap_subframe_gap(first: int, cursor: int, timeline_in_ms: int, start: Fraction, fps: Fraction) -> int:
    """Pull a clip's first output frame back over a gap shorter than a frame.

    Output frames sample the timeline at ``start + n/fps`` with half-open
    clip windows (``ceil``). When a clip begins less than one frame after the
    previous boundary (``cursor``), that rule leaves exactly one frame of
    nothing: an export whose timeline starts with a picture began with a
    black frame. Only a one-frame, sub-frame-duration gap is absorbed; a real
    gap of one frame or more stays black.
    """
    if first != cursor + 1:
        return first
    gap = Fraction(int(timeline_in_ms), 1000) - (start + Fraction(cursor) / fps)
    return cursor if 0 < gap < 1 / fps else first


def without_slivers(graph, start, fps):
    """The graph with those gaps closed on its lowest track, for the painters: they show what the graph says."""
    tracks = [track for track in graph['video_tracks'] if track.get('enabled', True)]
    if not tracks:
        return graph
    lowest = min(tracks, key=lambda track: (track.get('z_index', 0), str(track.get('id', ''))))
    moved, cursor = {}, 0
    for clip in sorted(lowest['clips'], key=lambda clip: clip['timeline_in_ms']):
        if not clip.get('enabled', True):
            continue
        first = max(0, frame_index(clip['timeline_in_ms'], start, fps))
        if snap_subframe_gap(first, cursor, clip['timeline_in_ms'], start, fps) != first:
            moved[clip['id']] = dict(clip, timeline_in_ms=round((start + cursor/fps)*1000))
        cursor = max(cursor, frame_index(clip['timeline_out_ms'], start, fps))
    if not moved:
        return graph
    return dict(graph, video_tracks=[dict(track, clips=[moved.get(clip['id'], clip) for clip in track['clips']])
                                     if track is lowest else track for track in graph['video_tracks']])


def _origin(clip, asset, fps):
    """(project time, source time) of the clip's first picture, each back on its own frame grid."""
    begin, opens = Fraction(clip['timeline_in_ms'], 1000), Fraction(clip['source_in_ms'], 1000)
    near = round(begin*fps)/fps
    near = near if abs(near-begin) <= HALF else begin
    edge, ahead = opens, HALF + GUARD
    told = float((asset.get('video_metadata') or {}).get('fps') or 0)
    grid = Fraction(told).limit_denominator(1001) if told else 0
    if grid and grid.denominator in (1, 1001) and abs(float(grid)-told) < 1e-4:
        frame = round(opens*grid)/grid
        if abs(frame-opens) <= HALF:
            edge = frame
            # Matroska and FLV round every picture to a millisecond.
            if not str(asset.get('canonical_source')).lower().endswith(('.mkv', '.webm', '.flv')):
                ahead = GUARD
    return near, edge, ahead


def snapped_source(clip, asset, at, fps, rate, begun=None):
    """Source time shown at project time ``at``, and how far ahead of it a picture may start.

    Both ends of the cut are put back on their own grid once; every later frame is exact.
    ``begun``: when the clip's first output frame started, if that was before ``at``. A clip that
    fills a gap shorter than a frame starts early and runs on from there.
    """
    near, edge, ahead = _origin(clip, asset, fps)
    begun = at if begun is None else begun
    return edge + (at-near + max(near-begun, 0))*rate, ahead


class PictureClock:
    """The source time a painter asks its decoder for at one output frame of a clip.

    ``window`` is the clip as painted: a transition lengthens it beyond the cut it was made from.
    """
    def __init__(self, clip, window, asset, start, fps):
        self.start, self.fps, self.window = start, fps, window
        self.rate = Fraction(str(clip.get('playback_rate') or 1))
        self.near, self.edge, self.ahead = _origin(clip, asset, fps)
        longer = window['timeline_in_ms'] < clip['timeline_in_ms']
        self.first = Fraction(window['timeline_in_ms'], 1000) if longer else self.near

    def stamp(self, index):
        at = max(self.start + index/self.fps, self.first)
        source = self.edge + (at-self.near)*self.rate
        if self.window.get('hold_tail'):
            source = min(source, Fraction(self.window['source_out_ms']-1, 1000))
        return max(Fraction(0), source) + self.ahead


def painted_by_cut(plan, graph):
    """A composition plan whose layers, masks and pictures follow the rule above.

    The painter asks which layer is on screen, which mask covers it and how far an animation is
    at one instant per frame. Half a millisecond into the frame answers all of them alike.
    ``late`` takes a drawing that runs on the project clock itself back to the frame's start.
    """
    start, fps = Fraction(str(plan['start'])), Fraction(str(plan['fps']))
    cuts = {(track['id'], clip['id']): clip for track in graph['video_tracks'] for clip in track.get('clips') or ()}
    clocks = {}
    for window in plan['clips']:
        key = window['track_id'], window['id']
        clocks[key] = PictureClock(cuts[key], window, plan['assets'][window['asset_id']], start, fps)
    return dict(plan, start=start + HALF, late=HALF, cut_clocks=clocks)
