"""Join one Rust playback sample to Studio's immutable per-revision media indexes.

Only the GUI owner queries the worker. The normal compositor still owns effects,
transition handles and mattes. Audio routing, stream offsets, envelopes and
decoder runs stay shared with export. No DocumentClient enters a project copy.
"""
from bisect import bisect_right
from collections import Counter
import threading
import weakref

from ..projects.unified_document import attached
from ..projects.worker_errors import WorkerBusy


class UnifiedPlayback:
    def __init__(self, project, session, plan):
        from ..timeline.studio_track_gain import track_gain_db
        self.session = weakref.ref(session)
        self.project = weakref.ref(project)
        self.gains = {lane.id: track_gain_db(project, lane.id) for lane in project.audio_tracks}
        self.clips = {}
        self.counts = Counter()
        self._sample = self._video_key = None
        self._sources = {}
        self.single = None
        if getattr(plan, 'linked_preview', None) is not None:
            track, index, _ = plan.tracks[0]
            self.single = track, index
            self.starts, self.ends = index.starts, index.prefix_ends
            return
        starts, ends = [], []
        for lane, (track, index, _) in enumerate(plan.tracks):
            for order, clip, end in index.rows:
                self.clips[track.id, clip.id] = lane, order, track, clip
                starts.append(clip.timeline_in_ms)
                ends.append(end)
        # Detect an omitted layer (e.g. a held tail beyond source_out) without
        # resolving all tracks a second time. Preserve Studio's tie order.
        self.starts, self.ends = sorted(starts), sorted(ends)

    def _key(self, plan, at):
        session, project = self.session(), self.project()
        if session is None or project is None or session.broken or attached(project) is not session:
            return None
        runtime = getattr(project, '_studio_state_runtime', None)
        if (runtime is None or runtime._active is not None or runtime._playback_plan is not plan
                or runtime.playback_revision != plan.revision or session.playback_revision != plan.revision
                or threading.get_ident() != session.client._thread or not isinstance(at, int)
                or not 0 <= at < 2**63 - 1):
            return None
        return session.client.revision, plan.revision, at

    def _read(self, plan, at):
        key = self._key(plan, at)
        if key is None:
            self.counts['python_uncommitted_or_unavailable'] += 1
            return None
        if self._sample is not None and self._sample[0] == key:
            return self._sample[1]
        self.counts['queries'] += 1
        try:
            # Playback has the Python plan to fall back on. It never waits for a worker that is slow.
            result = self.session().client.request('playback', at=at, within=.1)
        except WorkerBusy:
            self.counts['python_worker_busy'] += 1
            return None
        except (OSError, RuntimeError):
            self.counts['python_worker_error'] += 1
            return None
        if (not isinstance(result, dict) or result.get('revision') != key[0]
                or result.get('at') != at or self._key(plan, at) != key):
            self.counts['python_stale_reply'] += 1
            return None
        self._sample = key, result
        return result

    def video(self, plan, at):
        self._video_key = None
        # At a seam Studio may paint two extended clips on the same track.
        # An unrelated transition elsewhere must not disable Rust for the file.
        if plan.mattes is not None or (plan.windows and any(seams.at(at) for _, _, seams in plan.tracks)):
            self.counts['python_compositor'] += 1
            return None
        sample = self._read(plan, at)
        if sample is None:
            return None
        try:
            rows = sample['video']
            if len(rows) != bisect_right(self.starts, at) - bisect_right(self.ends, at):
                raise ValueError
            layers, sources = {}, {}
            for row in rows:
                key = row['track'], row['id']
                if self.single is None:
                    lane, order, track, clip = self.clips[key]
                else:
                    track, index = self.single
                    lane = 0
                    order, clip, _ = index.rows[bisect_right(self.starts, at) - 1]
                    if key != (track.id, clip.id):
                        raise ValueError
                authored = plan.edit_clips.get(key, clip)
                if (key in sources or row['asset'] != clip.asset_id or row['start'] != authored.timeline_in_ms
                        or row['end'] != authored.timeline_out_ms or row['source'] != authored.source_in_ms
                        or row['rate'] != clip.playback_rate or not row['start'] <= at < row['end']):
                    raise ValueError
                last = max(clip.source_in_ms, clip.source_out_ms - 1)
                source = min(round(row['source_us'] / 1000), last)
                # Floating rates can put a microsecond tick on the other side of a half-ms.
                expected = round(clip.source_in_ms + (at - clip.timeline_in_ms) * clip.playback_rate)
                if source != max(0, min(expected, last)):
                    raise ValueError
                sources[key] = source
                if lane not in layers or order > layers[lane][0]:
                    layers[lane] = order, track, clip
        except (KeyError, TypeError, ValueError, OverflowError):
            self.counts['python_video_geometry'] += 1
            return None
        self._video_key, self._sources = self._sample[0], sources
        self.counts['rust_video'] += 1
        return [layers[lane][1:] for lane in sorted(layers)]

    def source(self, plan, track, clip, at):
        if self._video_key is not None and self._video_key == self._key(plan, at):
            return self._sources.get((track.id, clip.id))
        return None

    def visible_cue_ids(self, plan, at, candidates):
        """Return Rust highlight IDs only for an equivalent Studio display projection.

        The UI still orders overlapping speakers, tracks manual choices and
        projects language companions, including a hidden original with a visible
        translation. During local timing previews these sets can differ.
        """
        sample = self._read(plan, at)
        if sample is None:
            return None
        try:
            rows = sample['cue']
            by_id = {cue.id: cue for cue in candidates}
            if len(rows) != len(by_id) or len(rows) != len(candidates):
                raise ValueError
            for row in rows:
                cue = by_id.pop(row['id'])
                if (cue.speaker_id != row['track'] or cue.start_ms != row['start']
                        or cue.end_ms != row['end'] or cue.text != row['text']):
                    raise ValueError
        except (KeyError, TypeError, ValueError):
            self.counts['python_cue_projection'] += 1
            return None
        self.counts['rust_cues'] += 1
        return frozenset(row['id'] for row in rows)

    def audio(self, plan, segments, at):
        sample = self._read(plan, at)
        if sample is None:
            return None
        try:
            rows = {(r['track'], r['id']): r for r in sample['audio']}
            if len(rows) != len(segments) or len(rows) != len(sample['audio']):
                raise ValueError
            clocks = []
            for segment in segments:
                lane = segment['audio_track_id']
                row = rows.pop((lane, segment['audio_clip_id']))
                start, end = segment['timeline_in_ms'], segment['timeline_out_ms']
                gain = self.gains[lane] + row['gain']
                # A mix segment may start later than its clip. Round elapsed
                # time relative to that segment, including banker rounding.
                base = segment['source_in_ms']
                source = base + round((row['source_us'] - 1000 * base) / 1000)
                if (row['asset'] != segment['asset_id'] or row['rate'] != segment['playback_rate']
                        or row['start'] > start or row['end'] < end or gain != segment['gain_db']
                        or source != base + round((at - start) * segment['playback_rate'])):
                    raise ValueError
                clocks.append((source, gain))
        except (KeyError, TypeError, ValueError, OverflowError):
            self.counts['python_audio_routing'] += 1
            return None
        self.counts['rust_audio'] += 1
        return clocks
