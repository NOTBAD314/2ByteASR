"""Update the dry, linked V1 decoder runs from one committed Rust patch.

No mutable edit history is kept here. The remaining rows are the exact
objects retained by native_projection. A changed row must prove its own A/V
pair and its neighbouring boundaries before it can join a decoder run.
"""
from bisect import bisect_left
from operator import attrgetter
from pathlib import Path
from time import perf_counter

from .linked_preview import LinkedPreview
from .playback_plan import IntervalIndex, PlaybackPlan


class _Rows:
    """Borrow the published clip lists. Only construct records on demand."""

    def __init__(self, video, audio, starts, ends):
        self.video, self.audio = video, audio
        self.starts, self.ends = starts, ends

    def __len__(self):
        return len(self.starts)

    def __getitem__(self, i):
        if isinstance(i, slice):
            return tuple(self[j] for j in range(*i.indices(len(self))))
        clip = self.video[i]
        if self.audio is None:
            return i, clip, self.ends[i]
        return (clip.id, self.audio[i].id, self.starts[i], self.ends[i],
                clip.source_in_ms, clip.source_out_ms)


def _patch_runs(previous, removed, added, shift_at, by):
    """Subtract the old boundaries, move complete runs, join continuous media."""
    pieces = list(added)
    for begin, end, source, _ in previous:
        cursor = begin
        for left, right in removed:
            if left >= end:
                break
            if right <= cursor:
                continue
            if left > cursor:
                pieces.append((cursor, left, source + cursor - begin, source + left - begin))
            cursor = right
        if cursor < end:
            pieces.append((cursor, end, source + cursor - begin, source + end - begin))

    def translate():
        for i, (left, right, source, out) in enumerate(pieces):
            if i < len(added) or shift_at is None or right <= shift_at:
                yield left, right, source, out
                continue
            if left < shift_at:
                yield left, shift_at, source, source + shift_at - left
                source += shift_at - left
                left = shift_at
            yield left + by, right + by, source, out

    runs = []
    for begin, end, source, out in sorted(translate()):
        if runs and runs[-1][1] > begin:
            return None
        if runs and runs[-1][1] == begin and runs[-1][3] == source:
            runs[-1][1], runs[-1][3] = end, out
        else:
            runs.append([begin, end, source, out])
    return runs


def native_playback_plan(project, state, rows, translation, caption_end):
    """Return None for any unsupported shape. Normal playback then builds the full graph."""
    started = perf_counter()
    old = state._playback_plan
    if (old is None or old.project_identity != id(project)
            or old.revision + 1 != state.playback_revision or old.linked_preview is None
            or len(project.video_tracks) != 1 or len(project.audio_tracks) != 1
            or len(rows['video']) > 32):
        return None
    previous = old.linked_preview
    track, sound = project.video_tracks[0], project.audio_tracks[0]
    video, audio = track.clips, sound.clips
    if (len(video) < 64 or len(video) != len(audio)
            or track.id != previous.track or sound.id != previous.template['audio_track_id']):
        return None
    from ..projects.studio_project import VideoTransform
    from ..timeline.studio_edit_sequence import runtime_of, _SegmentColumns
    asset = old.assets[previous.template['asset_id']]
    removed, added = [], []
    old_audio, new_audio = set(), set()
    # A native patch shifts the same retained suffix of video and sequence.
    # Only the initial build proves full identity. Check additions below.
    runtime = runtime_of(project)
    columns = runtime._segment_index
    aligned = previous.aligned and isinstance(columns, _SegmentColumns) and len(columns) == len(video)
    starts = columns.starts if aligned else tuple(map(attrgetter('timeline_in_ms'), video))
    ends = columns.ends if aligned else tuple(map(attrgetter('timeline_out_ms'), video))
    for identity, (before, after) in rows['video'].items():
        if before is not None:
            i = bisect_left(previous.starts, before['timeline_in_ms'])
            if i >= len(previous.records):
                return None
            v, a, begin, end, src, out = previous.records[i]
            if (identity != v or (begin, end, src, out) !=
                    tuple(before[k] for k in ('timeline_in_ms', 'timeline_out_ms', 'source_in_ms', 'source_out_ms'))):
                return None
            old_audio.add(a)
            removed.append((begin, end))
        if after is None:
            continue
        i = bisect_left(starts, after['timeline_in_ms'])
        if i >= len(video):
            return None
        v, a = video[i], audio[i]
        begin, end, src, out = starts[i], ends[i], v.source_in_ms, v.source_out_ms
        if aligned and (columns.rows[i].id != v.id or (begin, end) != (v.timeline_in_ms, v.timeline_out_ms)):
            return None
        if (v.id != identity or v.asset_id != asset.asset_id or a.asset_id != v.asset_id
                or a.linked_video_clip_id != v.id or a.stream_index != 0
                or not v.enabled or not v.audio_enabled or not a.enabled or a.gain_db
                or a.playback_rate != 1 or v.playback_rate != 1 or v.transform != VideoTransform()
                or (v.effects.get('blendMode') or 'normal') != 'normal'
                or (v.effects.get('chromaKey') or {}).get('enabled')
                or (v.effects.keys() - {'blendMode', 'chromaKey'})
                or (i and ends[i-1] > begin) or (i+1 < len(video) and end > starts[i+1])
                or not 0 <= src < out <= asset.duration_ms or out-src != end-begin
                or (begin, end, src, out) != (a.timeline_in_ms, a.timeline_out_ms, a.source_in_ms, a.source_out_ms)):
            return None
        added.append((begin, end, src, out))
        new_audio.add(a.id)
    if (old_audio != {k for k, (before, _) in rows['audio'].items() if before is not None}
            or new_audio != {k for k, (_, after) in rows['audio'].items() if after is not None}
            or len(video) != len(previous.records) - len(removed) + len(added)):
        return None
    pivot, by = translation or (0, 0)
    j = bisect_left(previous.starts, pivot)
    shift_at = previous.starts[j] if by and j < len(previous.starts) else None
    runs = _patch_runs(previous.runs, sorted(removed), added, shift_at, by)
    if not runs or runs[-1][1] != ends[-1] or runs[0][0] != starts[0]:
        return None

    # Populate a fresh revision without inheriting caches keyed by stale IDs.
    plan = object.__new__(PlaybackPlan)
    plan.project_identity, plan.revision = id(project), state.playback_revision
    plan.primary_track_id, plan.frame_ms = old.primary_track_id, old.frame_ms
    plan.assets, plan.windows, plan.mattes = old.assets, old.windows, old.mattes
    plan.window_clips, plan.edit_clips = {}, {}
    plan.graph_duration_ms = ends[-1]
    plan.duration_ms = max(ends[-1], caption_end, runtime.sequence.timeline_duration_ms)
    plan.unified = plan._graph = None
    plan.upcoming = plan.upcoming_starts = ()
    plan.samples = 0
    index = object.__new__(IntervalIndex)
    index.starts, index.prefix_ends = starts, ends
    index.rows = _Rows(video, None, starts, ends)
    plan.tracks = [(track, index, old.tracks[0][2])]
    linked = plan.audio_index = plan.linked_preview = LinkedPreview()
    # The loop above validates every introduced clip and rejects any
    # effect other than the inert defaults. Preserve that proof, not the
    # old per-clip map (IDs and ranges can change at every cut).
    linked.plain=getattr(previous,'plain',False)
    if linked.plain:
        plan.fonts_asked=True
    linked.aligned = aligned
    linked.track, linked.template = previous.track, previous.template
    linked.starts, linked.records = starts, _Rows(video, audio, starts, ends)
    linked.runs, linked.run_starts = runs, [run[0] for run in runs]
    linked.prepare_cuts(plan, str(Path(linked.template['source_path'])))
    plan.build_ms = (perf_counter() - started) * 1000
    return plan
