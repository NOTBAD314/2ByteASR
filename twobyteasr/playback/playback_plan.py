"""Revision-owned playback indexes. No Qt, transport, workers, or editable state.

The canonical project/runtime owns this derived plan. Edits (including undo)
invalidate it before notifying views. Sampling only visits active intervals;
time mapping and transition envelopes remain continuous, not frame-quantized.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
import copy
from time import perf_counter


class IntervalIndex:
    """Half-open intervals with stable input order, including overlaps."""
    def __init__(self, rows, start, end):
        ordered = sorted(enumerate(rows), key=lambda pair: (start(pair[1]), pair[0]))
        self.rows = tuple((order, row, int(end(row))) for order, row in ordered)
        self.starts = tuple(int(start(row)) for _, row in ordered)
        maximum = 0
        prefix = []
        for _, _, finish in self.rows:
            maximum = max(maximum, finish)
            prefix.append(maximum)
        self.prefix_ends = tuple(prefix)

    def at(self, milliseconds):
        index = bisect_right(self.starts, milliseconds) - 1
        found = []
        while index >= 0 and self.prefix_ends[index] > milliseconds:
            order, row, end = self.rows[index]
            if end > milliseconds:
                found.append((order, row))
            index -= 1
        return tuple(row for _, row in sorted(found))

    def splice_partition(self, index, count, replacements):
        """Replace one interval by a partition of it, or rejoin its pieces.

        The caller proved the union and ordering are unchanged. Pieces
        inherit their parent's precedence and cannot overlap each other.
        Prefix maxima after the partition therefore remain valid as well.
        """
        stop = index + count
        order = self.rows[index][0]
        rows = tuple((order, item, end) for item, start, end in replacements)
        starts = tuple(start for item, start, end in replacements)
        prefix = []
        high = self.prefix_ends[index-1] if index else 0
        for _, _, end in rows:
            high = max(high, end)
            prefix.append(high)
        result = object.__new__(IntervalIndex)
        result.rows = self.rows[:index] + rows + self.rows[stop:]
        result.starts = self.starts[:index] + starts + self.starts[stop:]
        result.prefix_ends = self.prefix_ends[:index] + tuple(prefix) + self.prefix_ends[stop:]
        return result


def project_fps(project):
    """Frame rate of the project's reference picture, 0 when its media does not say."""
    reference = next((asset for asset in project.media_pool if asset.canonical_source == project.media.path), None)
    if reference is None:
        used = {clip.asset_id for track in project.video_tracks for clip in track.clips}
        reference = next((asset for asset in project.media_pool if asset.asset_id in used), None)
    metadata = (reference.video_metadata or {}) if reference else {}
    return float(metadata.get('fps') or (25 if not project.media.path else 0))


def frame_duration_ms(fps):
    return 1000/(float(fps or 0) or 30.)


def project_frame_ms(project):
    return frame_duration_ms(project_fps(project))


def own_raster(clip):
    """True when mpv's own picture of the primary track cannot show this clip: the compositor decodes it too."""
    from . import layer_crop
    from .color_grading_engine import has_color
    from ..timeline import clip_matte
    from ..timeline.parenting import KEY as PARENT
    from ..timeline.keyframe_modifiers import moves_without_keys
    effects = clip.effects or {}
    curves = effects.get('video_keyframes') or {}
    if (clip_matte.any_in(effects) or effects.get('fxStack') or effects.get('object_masks') or effects.get(PARENT) or has_color(effects)
            or moves_without_keys(effects)
            or effects.get('blendMode', 'normal') != 'normal' or (effects.get('chromaKey') or {}).get('enabled')
            or layer_crop.of(effects) is not None):
        return True
    if curves:          # position and scale curves move the picture inside mpv
        return (any(v != 0 for _, v, _ in curves.get('rotation', ()))
                or any(v != 1 for _, v, _ in curves.get('opacity', ())))
    still = dict(position_x=.5, position_y=.5, scale_x=1., scale_y=1., rotation=0., opacity=1.,
                 anchor_x=.5, anchor_y=.5, fit_mode='contain')
    return any(getattr(clip.transform, name, value) != value for name, value in still.items())


class PlaybackPlan:
    def __init__(self, project, revision):
        from ..timeline.studio_edit_sequence import timeline_duration_ms
        from ..timeline.studio_media_pool import primary_video_track_id, media_graph_duration_ms
        from ..timeline.studio_transitions import transition_records, transition_windows
        from .audio_graph import capture_audio_graph
        from ..timeline import clip_matte

        began = perf_counter()
        self.revision = revision
        self.project_identity = id(project)
        self.assets = {asset.asset_id: asset for asset in project.media_pool}
        self.primary_track_id = primary_video_track_id(project)
        self.frame_ms = project_frame_ms(project)
        self.duration_ms = timeline_duration_ms(project)
        self.graph_duration_ms = media_graph_duration_ms(project)
        self.windows = transition_windows(project, 'video')
        transitions = transition_records(project, 'video')
        # Which layer cuts which (轨道遮罩); None in a project without mattes.
        self.mattes = mattes = clip_matte.links(project.video_tracks, lambda clip: (
            (asset := self.assets.get(clip.asset_id)) is not None and not asset.offline))
        self.tracks = []
        self.window_clips = {}
        upcoming = []
        for track in sorted(project.video_tracks, key=lambda item: item.z_index):
            if not track.enabled and mattes is None:
                continue
            clips = []
            for original in track.clips:
                asset = self.assets.get(original.asset_id)
                if asset is None or asset.offline:
                    continue
                if not (track.enabled and original.enabled) and (mattes is None or not mattes.behind(original.id)):
                    continue        # a hidden layer stays only while another is cut by it
                window = self.windows.get((track.id, original.id), self.windows.get(original.id))
                clip = original
                if window:
                    clip = copy.copy(original)
                    self.window_clips[original.id] = clip
                    for name in ('source_in_ms', 'source_out_ms', 'timeline_in_ms', 'timeline_out_ms'):
                        setattr(clip, name, window[name])
                clips.append(clip)
                if track.id != self.primary_track_id:
                    upcoming.append((clip.timeline_in_ms, track, clip, asset))
            index = IntervalIndex(clips, lambda x: x.timeline_in_ms, lambda x: x.timeline_out_ms)
            seams = IntervalIndex([x for x in transitions if x.get('track_id') == track.id and x.get('edge') == 'seam'],
                                  lambda x: x['start_ms'], lambda x: x['end_ms'])
            self.tracks.append((track, index, seams))
        self.upcoming = tuple(sorted(upcoming, key=lambda x: x[0]))
        self.upcoming_starts = tuple(row[0] for row in self.upcoming)
        self.audio_graph = capture_audio_graph(project)
        self._single_linked_audio = (len(project.video_tracks)==len(project.audio_tracks)==len(project.av_track_groups)==1
                                     and project.av_track_groups[0].linked)
        self.audio_index = IntervalIndex(self.audio_graph['segments'],
                                        lambda x: x['timeline_in_ms'], lambda x: x['timeline_out_ms'])
        self.build_ms = (perf_counter() - began) * 1000
        self.samples = 0

    def video_at(self, milliseconds):
        self.samples += 1
        matches = []
        for track, clips, seams in self.tracks:
            active = clips.at(milliseconds)
            seam_ids = {key for seam in seams.at(milliseconds)
                        for key in (seam['left_clip_id'], seam['right_clip_id'])}
            seam_clips = [clip for clip in active if clip.id in seam_ids]
            matches.extend((track, clip) for clip in (seam_clips or active[-1:]))
        return matches

    def next_video_boundary(self, milliseconds):
        cached=getattr(self,'_video_edges',None)
        if cached is None or cached[0]!=self.revision:
            edges={self.duration_ms}
            for _,index,seams in self.tracks:
                for grid in (index,seams):
                    edges.update(grid.starts)
                    edges.update(row[2] for row in grid.rows)
            cached=self._video_edges=self.revision,sorted(edges)
        edges=cached[1]
        i=bisect_right(edges,milliseconds)
        return edges[i] if i<len(edges) else self.duration_ms

    def audio_at(self, milliseconds, *, decoder_spans=False):
        active = [{**row, 'project_ms': int(milliseconds),
                 'source_ms': row['source_in_ms'] + round((milliseconds-row['timeline_in_ms'])*row['playback_rate'])}
                for row in self.audio_index.at(milliseconds)]
        if decoder_spans and len(active)==1 and self._single_linked_audio:
            if not hasattr(self,'_decoder_audio_runs'):
                self._decoder_audio_runs = self._build_audio_runs()
            stops,runs = self._decoder_audio_runs
            i = bisect_right(stops,milliseconds)
            if i<len(runs) and runs[i][0]<=milliseconds:
                active[0]['decoder_span'] = runs[i]
        return active

    def _build_audio_runs(self):
        """One decoder may span adjacent clips only while every PCM input remains identical."""
        rows=self.audio_graph['segments']
        if self.audio_graph['clip_transitions'] or len(self.audio_graph['mix_order'])!=1:
            return (),()
        runs=[]
        previous=None
        for row in rows:
            start,end=row['timeline_in_ms'],row['timeline_out_ms']
            if (row['playback_rate']!=1 or row['audio_envelopes']
                    or end-start!=row['source_out_ms']-row['source_in_ms'] or runs and start<runs[-1][1]):
                return (),()
            identity=tuple(row[k] for k in ('source_path','asset_id','track_id','audio_track_id','stream_index',
                                             'stream_start_ms','gain_db','project_gain_db'))
            if runs and identity==previous and start==runs[-1][1] and row['source_in_ms']==runs[-1][3]:
                runs[-1]=(runs[-1][0],end,runs[-1][2],row['source_out_ms'],row['asset_id'],row['stream_index'],row['stream_start_ms'])
            else:
                runs.append((start,end,row['source_in_ms'],row['source_out_ms'],row['asset_id'],row['stream_index'],row['stream_start_ms']))
            previous=identity
        return tuple(r[1] for r in runs),tuple(runs)

    def prewarm_at(self, milliseconds, horizon_ms=1500):
        first = bisect_right(self.upcoming_starts, milliseconds)
        last = bisect_right(self.upcoming_starts, milliseconds + horizon_ms)
        warm = list(self.upcoming[first:last])
        # The primary track plays in mpv. Look ahead for what mpv cannot show by itself: clips with
        # effects and the two sides of a transition (the outgoing clip from the transition's first frame).
        for track, index, _ in self.tracks:
            if track.id != self.primary_track_id:
                continue
            lo = bisect_right(index.starts, milliseconds)
            hi = bisect_right(index.starts, milliseconds + horizon_ms)
            for position in range(max(0, lo-2), hi):
                _, clip, end = index.rows[position]
                if end <= milliseconds:
                    continue
                starts = [env['start_ms'] for env in self.windows.get((track.id, clip.id), {}).get('envelopes', ())
                          if milliseconds < env['start_ms'] <= milliseconds + horizon_ms]
                if position >= lo and own_raster(clip):
                    starts.append(clip.timeline_in_ms)
                if not starts:
                    continue
                entry, start = clip, min(starts)
                if start > clip.timeline_in_ms:
                    rate = float(getattr(clip, 'playback_rate', 1.) or 1.)
                    entry = copy.copy(clip)
                    entry.source_in_ms = clip.source_in_ms + round((start-clip.timeline_in_ms)*rate)
                    entry.timeline_in_ms = start
                warm.append((start, track, entry, self.assets[clip.asset_id]))
        return tuple(sorted(warm, key=lambda row: row[0]))

    def next_video_start(self, milliseconds):
        """In-point of the first enabled clip after a gap, or None."""
        starts = []
        for _track, index, _seams in self.tracks:
            following = bisect_right(index.starts, milliseconds)
            if following < len(index.starts):
                starts.append(index.starts[following])
        return min(starts, default=None)

    def decoder_cut_stops(self, project):
        # A retained razor inherits this snapshot: it partitions one
        # continuous source interval without changing any media out-point.
        if not hasattr(self,'_decoder_cut_stops'):
            from .cut_preview import describe_primary_cut_preview, single_source_cut_stops
            self._decoder_cut_stops = single_source_cut_stops(describe_primary_cut_preview(project,self))
        return self._decoder_cut_stops

    def splice_linked_razor(self, index, removed, video_track, audio_track, inserted):
        """Publish a local replacement only for a one-to-one linked, audible primary lane."""
        began = perf_counter()
        if len(self.tracks) != 1 or self.mattes or self.windows or self.upcoming or self.audio_graph['clip_transitions']:
            return None
        old_track, video_index, seams = self.tracks[0]
        layers = self.audio_graph['inputs']
        segments = self.audio_graph['segments']
        length = len(old_track.clips)
        if (old_track.id != video_track.id or seams.rows or index+len(removed)>length
                or any(len(rows)!=length for rows in (video_index.rows, layers, segments, self.audio_index.rows))):
            return None
        stop = index + len(removed)
        for intervals in (video_index,self.audio_index):
            if ((index and intervals.prefix_ends[index-1] > removed[0].timeline_in_ms)
                    or (stop < length and intervals.starts[stop] < removed[-1].timeline_out_ms)):
                return None
        geometry = ('source_in_ms','source_out_ms','timeline_in_ms','timeline_out_ms')
        for offset, old_clip in enumerate(removed, index):
            if video_index.rows[offset][1] is not old_clip or self.audio_index.rows[offset][1] is not segments[offset]:
                return None
            for row in (layers[offset], segments[offset]):
                if (row['clip_id'] != old_clip.id or row['audio_envelopes']
                        or any(row[name] != getattr(old_clip,name) for name in geometry)):
                    return None
        clips = video_track.clips[index:index+inserted]
        sounds = audio_track.clips[index:index+inserted]
        if len(clips)!=inserted or len(sounds)!=inserted:
            return None
        def replace_rows(template):
            return [dict(template, clip_id=clip.id, audio_clip_id=sound.id,
                         **{name:getattr(clip,name) for name in geometry}) for clip,sound in zip(clips,sounds)]
        replaced_layers = replace_rows(layers[index])
        replaced_segments = replace_rows(segments[index])
        plan = copy.copy(self)
        video = video_index.splice_partition(index,len(removed),
            [(c,c.timeline_in_ms,c.timeline_out_ms) for c in clips])
        plan.tracks = [(video_track,video,seams)]
        plan.audio_graph = dict(self.audio_graph,inputs=layers[:index]+replaced_layers+layers[stop:],
                                segments=segments[:index]+replaced_segments+segments[stop:])
        plan.audio_index = self.audio_index.splice_partition(index,len(removed),
            [(r,r['timeline_in_ms'],r['timeline_out_ms']) for r in replaced_segments])
        plan.samples = 0
        plan.build_ms = (perf_counter()-began)*1000
        return plan


def playback_plan(project):
    """O(1) revision check. Never hash or deep-compare the project on a tick."""
    from ..projects.studio_runtime_state import ProjectStateRuntime, state_for
    # Command/session boundaries own cue-index validation. The legacy repair
    # in state_for scans every cue and must not run for every video frame.
    runtime = getattr(project, '_studio_state_runtime', None)
    if not isinstance(runtime, ProjectStateRuntime):
        runtime = state_for(project)
    plan = getattr(runtime, '_playback_plan', None)
    revision = getattr(runtime, 'playback_revision', 0)
    if plan is None or plan.revision != revision or plan.project_identity != id(project):
        plan = runtime._playback_plan = PlaybackPlan(project, revision)
        runtime.playback_plan_builds = getattr(runtime, 'playback_plan_builds', 0) + 1
    return plan


def invalidate_playback_plan(project, reason):
    from ..projects.studio_runtime_state import state_for
    runtime = state_for(project)
    runtime.playback_revision = getattr(runtime, 'playback_revision', 0) + 1
    runtime.playback_invalidation = str(reason)
    runtime._playback_plan = None
