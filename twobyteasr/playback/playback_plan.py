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


def _source_key(path):
    return str(path).replace("\\", "/").casefold()


class SourceRates:
    """Revision-local lookup of nominal source cadence and optional CFR grid."""

    def __init__(self, assets):
        self._missing = set()
        self._index(assets)

    def _index(self, assets):
        self.by_path = {}
        self.by_id = {}
        self.rates = {}
        for index, asset in enumerate(assets):
            self.by_path.setdefault(_source_key(asset.canonical_source), index)
            self.by_id[asset.asset_id] = index

    def lookup(self, pool, path, asset_id=None):
        # Keep indices, not detached asset objects. A freshly probed copy
        # at the same position can have a new fingerprint or updated FPS.
        key = _source_key(path)
        index = self.by_id.get(asset_id)
        asset = pool[index] if index is not None else None
        if asset is None or asset.asset_id != asset_id or _source_key(asset.canonical_source) != key:
            index = self.by_path.get(key)
            if index is None and key in self._missing:
                return None, None
            if index is None or _source_key(pool[index].canonical_source) != key:
                # A same-sized in-place reorder/relink can precede the
                # revision notification. Repair once, including a negative
                # result for a proxy path absent from the canonical pool.
                self._index(pool)
                index = self.by_id.get(asset_id)
                if index is None or _source_key(pool[index].canonical_source) != key:
                    index = self.by_path.get(key)
                if index is None:
                    self._missing.add(key)
                    return None, None
            asset = pool[index]
        metadata = asset.video_metadata or {}
        stamp = (getattr(asset, 'fingerprint', ''), metadata.get("frame_rate"), metadata.get("avg_frame_rate"),
                 metadata.get("fps"), metadata.get("vfr"), metadata.get("variable_frame_rate"))
        cached = self.rates.get(asset.asset_id)
        if cached is None or cached[0] != stamp:
            from ..timeline.media_edit_time import asset_frame_rate
            nominal = asset_frame_rate(asset)
            cfr = None if metadata.get("vfr") or metadata.get("variable_frame_rate") else nominal
            cached = self.rates[asset.asset_id] = (stamp, (nominal, cfr))
        return cached[1]


def source_rates(project, path, *, asset_id=None, mapping_revision=None):
    """Use the same media identity as the decoder. Never fall back to export settings."""
    runtime = getattr(project, "_studio_state_runtime", None)
    plan = getattr(runtime, "_playback_plan", None)
    revision = getattr(runtime, "playback_revision", 0)
    pool = getattr(project, "media_pool", ())
    if (plan is not None and plan.revision == revision and plan.project_identity == id(project)
            and len(plan.assets) == len(pool)):
        if mapping_revision is not None:
            if plan.rate_revision not in (None, mapping_revision):
                plan.source_rates = SourceRates(pool)
            plan.rate_revision = mapping_revision
        return plan.source_rates.lookup(pool, path, asset_id)
    # Before the first graph is ready, do not build a whole audio graph just
    # to sample a caption. This lightweight index retires with the mapping.
    stamp = id(project), id(pool), len(pool), revision
    cached = getattr(runtime, "_source_rates", None)
    if (cached is None or cached[0] != stamp
            or mapping_revision is not None and cached[2] != mapping_revision):
        cached = (stamp, SourceRates(pool), mapping_revision)
        if runtime is not None:
            runtime._source_rates = cached
    return cached[1].lookup(pool, path, asset_id)


def project_fps(project):
    """Frame rate of the project's reference picture, 0 when its media does not say."""
    reference = next((asset for asset in project.media_pool if asset.canonical_source == project.media.path), None)
    if reference is None:
        used = {clip.asset_id for track in project.video_tracks for clip in track.clips}
        reference = next((asset for asset in project.media_pool if asset.asset_id in used), None)
    # Use the same exact probe fields as the active picture. The export
    # settings still own any explicitly requested output cadence.
    from ..timeline.media_edit_time import asset_frame_rate
    return float(asset_frame_rate(reference) or (25 if not project.media.path else 0))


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


def _drawn_on_the_picture(clip):
    """True for a layer above the primary track that needs the picture under it: that then joins the raster."""
    effects = clip.effects or {}
    return bool(effects.get('fxLayer') == 'adjustment' or effects.get('fxStack') or effects.get('blendMode', 'normal') != 'normal')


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
        self.unified = None
        self.assets = {asset.asset_id: asset for asset in project.media_pool}
        self.source_rates = SourceRates(self.assets.values())
        self.rate_revision = None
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
        self.edit_clips = {}
        from .linked_preview import LinkedPreview
        self.linked_preview = LinkedPreview.build(project, self) if not transitions else None
        if self.linked_preview is not None:
            # LinkedPreview has already validated monotonically ordered,
            # nonoverlapping A/V pairs and every source interval. Reuse that
            # proof instead of sorting the same media for each consumer.
            track = project.video_tracks[0]
            index = object.__new__(IntervalIndex)
            index.starts = tuple(self.linked_preview.starts)
            index.rows = tuple((i, clip, clip.timeline_out_ms) for i, clip in enumerate(track.clips))
            index.prefix_ends = tuple(row[2] for row in index.rows)
            self.tracks.append((track, index, IntervalIndex((), None, None)))
            self.upcoming = self.upcoming_starts = ()
            self.audio_index = self.linked_preview
            self._graph = None
            self.build_ms = (perf_counter() - began) * 1000
            self.samples = 0
            return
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
                    self.edit_clips[track.id, original.id] = original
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
        self.audio_index = IntervalIndex(self.audio_graph['segments'],
                                        lambda x: x['timeline_in_ms'], lambda x: x['timeline_out_ms'])
        self.build_ms = (perf_counter() - began) * 1000
        self.samples = 0

    @property
    def audio_graph(self):
        if self._graph is None:
            self._graph=self.linked_preview.graph()
        return self._graph

    @audio_graph.setter
    def audio_graph(self, graph):
        self._graph=graph

    def video_at(self, milliseconds):
        self.samples += 1
        if self.unified is not None:
            layers = self.unified.video(self, milliseconds)
            if layers is not None:
                return layers
        matches = []
        for track, clips, seams in self.tracks:
            active = clips.at(milliseconds)
            seam_ids = {key for seam in seams.at(milliseconds)
                        for key in (seam['left_clip_id'], seam['right_clip_id'])}
            seam_clips = [clip for clip in active if clip.id in seam_ids]
            matches.extend((track, clip) for clip in (seam_clips or active[-1:]))
        return matches

    def video_source_ms(self, track, clip, milliseconds):
        if self.unified is not None:
            source = self.unified.source(self, track, clip, milliseconds)
            if source is not None:
                return source
        from ..timeline.clip_time_mapper import map_project_time
        mapped = map_project_time(clip, int(milliseconds))
        return mapped.source_ms if mapped.active else int(clip.source_in_ms)

    def next_video_boundary(self, milliseconds):
        if self.linked_preview is not None:
            index = self.tracks[0][1]
            return min((edges[i] for edges in (index.starts, index.prefix_ends)
                        if (i := bisect_right(edges, milliseconds)) < len(edges)), default=self.duration_ms)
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
        if decoder_spans and self.linked_preview is None and not hasattr(self, '_decoder_audio_runs'):
            self._decoder_audio_runs = self._build_audio_runs()
        active = []
        rows = self.audio_index.at(milliseconds)
        clocks = self.unified.audio(self, rows, milliseconds) if self.unified is not None else None
        for i, row in enumerate(rows):
            if clocks is None:
                source = row['source_in_ms'] + round((milliseconds-row['timeline_in_ms'])*row['playback_rate'])
                gain = row['gain_db']
            else:
                source, gain = clocks[i]
            layer = dict(row, project_ms=int(milliseconds), source_ms=source, gain_db=gain)
            if decoder_spans:
                span = (self.linked_preview.span(milliseconds) if self.linked_preview is not None
                        else self._decoder_audio_runs.get(id(row)))
                if span is not None:
                    layer['decoder_span'] = span
            active.append(layer)
        return active

    def _build_audio_runs(self):
        """Index each resolved lane independently, including splits made by another lane."""
        tails, groups = {}, []
        for row in self.audio_graph['segments']:
            key = tuple(row[k] for k in ('source_path', 'asset_id', 'track_id', 'audio_track_id',
                        'stream_index', 'stream_start_ms', 'gain_db', 'project_gain_db', 'playback_rate'))
            start, end = row['timeline_in_ms'], row['timeline_out_ms']
            if (row.get('effects') or row['audio_envelopes'] or end <= start or
                    round((end-start)*row['playback_rate']) != row['source_out_ms']-row['source_in_ms']):
                continue
            run = tails.pop((key, start, row['source_in_ms']), None)
            if run is None:
                run = []
                groups.append(run)
            run.append(row)
            tails[key, end, row['source_out_ms']] = run
        spans = {}
        for run in groups:
            first, last = run[0], run[-1]
            span = (first['timeline_in_ms'], last['timeline_out_ms'], first['source_in_ms'],
                    last['source_out_ms'], first['asset_id'], first['stream_index'], first['stream_start_ms'])
            for row in run:
                spans[id(row)] = span
        return spans

    def prewarm_at(self, milliseconds, horizon_ms=1500):
        first = bisect_right(self.upcoming_starts, milliseconds)
        last = bisect_right(self.upcoming_starts, milliseconds + horizon_ms)
        warm = list(self.upcoming[first:last])
        # The primary track plays in mpv. Look ahead for what mpv cannot show by itself: clips with
        # effects, the two sides of a transition (the outgoing clip from the transition's first frame) and the
        # picture under a coming effect layer (2026-12-23: decoded late, an effect of .45 s never showed in playing).
        layers = [start for start, _track, clip, _asset in warm if _drawn_on_the_picture(clip)]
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
                starts += [start for start in layers if clip.timeline_in_ms <= start < end]
                if not starts:
                    continue
                entry, start = clip, min(starts)
                if start > clip.timeline_in_ms:
                    rate = float(getattr(clip, 'playback_rate', 1.) or 1.)
                    entry = copy.copy(clip)
                    entry.source_in_ms = clip.source_in_ms + round((start-clip.timeline_in_ms)*rate)
                    entry.timeline_in_ms = start
                warm.append((start, track, entry, self.assets[clip.asset_id]))
        return tuple(sorted(warm, key=lambda row: (row[0], row[1].id != self.primary_track_id)))    # the picture first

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

    def piece_end(self, track_id, milliseconds):
        """(file, place in it, place in the film) where what this lane plays now ends, if another piece follows at once.

        ``decoder_cut_stops`` answers only for films the prepared preview can draw. One changed speed, one zoom or a music
        lane, and no piece had an end: every seam showed what was cut out behind it, up to 0.23 s (2026-12-26).
        A razor cut keeps the snapshot: it does not change where a run of the recording ends.
        """
        lanes = self.__dict__.setdefault('_piece_ends', {})
        if track_id not in lanes:
            lanes[track_id] = self._runs_of_lane(track_id)
        starts, runs = lanes[track_id]
        position = bisect_right(starts, milliseconds) - 1
        if position < 0 or position + 1 >= len(runs):
            return None
        path, _rate, source_out, timeline_out, windowed = runs[position]
        if windowed or milliseconds >= timeline_out or starts[position + 1] != timeline_out:
            return None
        return path, source_out, timeline_out

    def _runs_of_lane(self, track_id):
        starts, runs = [], []
        for track, index, _seams in self.tracks:
            for _order, clip, _end in index.rows if track.id == track_id else ():
                path, rate = str(self.assets[clip.asset_id].canonical_source), float(clip.playback_rate)
                windowed = (track_id, clip.id) in self.windows or clip.id in self.windows      # a transition reads on behind the end
                if runs and runs[-1][:4] == [path, rate, clip.source_in_ms, clip.timeline_in_ms]:
                    runs[-1][2:] = clip.source_out_ms, clip.timeline_out_ms, windowed or runs[-1][4]
                else:
                    starts.append(clip.timeline_in_ms)
                    runs.append([path, rate, clip.source_out_ms, clip.timeline_out_ms, windowed])
        return starts, runs

    def splice_linked_razor(self, index, removed, video_track, audio_track, inserted):
        """Publish a local replacement only for a one-to-one linked, audible primary lane."""
        if self.linked_preview is not None:
            return None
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
                if (row['clip_id'] != old_clip.id or row.get('effects') or row['audio_envelopes']
                        or any(row[name] != getattr(old_clip,name) for name in geometry)):
                    return None
        clips = video_track.clips[index:index+inserted]
        sounds = audio_track.clips[index:index+inserted]
        if (len(clips)!=inserted or len(sounds)!=inserted
                or any('playbackPitchV1' in (c.effects or {}) for c in clips)):
            return None
        def replace_rows(template):
            return [dict(template, clip_id=clip.id, audio_clip_id=sound.id,
                         **{name:getattr(clip,name) for name in geometry}) for clip,sound in zip(clips,sounds)]
        replaced_layers = replace_rows(layers[index])
        replaced_segments = replace_rows(segments[index])
        plan = copy.copy(self)
        plan.unified = None  # the splice replaces clip identities, including on undo
        vars(plan).pop("_decoder_audio_runs", None)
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
    # Studio can bind after preview initialization or release before the view closes.
    from ..projects.unified_document import attached
    session = attached(project)
    if session is None:
        plan.unified = None
    elif plan.unified is None or plan.unified.session() is not session:
        from .unified_plan import UnifiedPlayback
        plan.unified = UnifiedPlayback(project, session, plan)
    return plan


def visible_cue_ids_at(project, milliseconds, candidates):
    """Highlight the observed frame without changing the editor's selection."""
    from ..projects.unified_document import attached
    session = attached(project)
    runtime = getattr(project, '_studio_state_runtime', None)
    if (session is not None and not session.broken and runtime is not None
            and runtime._active is None and runtime.playback_revision == session.playback_revision):
        plan = playback_plan(project)
        ids = plan.unified.visible_cue_ids(plan, milliseconds, candidates)
        if ids is not None:
            return ids
    return frozenset(cue.id for cue in candidates)


def invalidate_playback_plan(project, reason):
    from ..projects.studio_runtime_state import state_for
    runtime = state_for(project)
    runtime.playback_revision = getattr(runtime, 'playback_revision', 0) + 1
    runtime.composition_revision = getattr(runtime, 'composition_revision', 0) + 1
    runtime.playback_invalidation = str(reason)
    runtime._playback_plan = None
