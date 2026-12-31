"""Optional Windows x64 fence for confirmed two-lane terminal cuts. No PCM crosses IPC."""
import ctypes
import math
import mmap
import os
import re
import sys
import uuid

import numpy as np


BED = 1 << 31  # Low word is source ms and a preserve-music flag.


def enabled():
    return (sys.platform == 'win32' and ctypes.sizeof(ctypes.c_void_p) == 8
            and os.environ.get('TWOBYTE_DUAL_CUT') == '1')


class Slot:
    def __init__(self, token, memory):
        self.token = token
        self.memory = memory
        self.word = ctypes.c_uint64.from_buffer(memory)

    @classmethod
    def open(cls, token=None):
        if not enabled():
            return None
        if token is None:
            token = uuid.uuid4().hex
        if not isinstance(token, str) or not re.fullmatch('[0-9a-f]{32}', token):
            return None
        try:
            return cls(token, mmap.mmap(-1, 8, tagname='Local\\StudioDualCut-' + token))
        except OSError:
            return None

    def limit(self, ring, size):
        word = self.word.value
        if not word or word & BED or word >> 32 != ring._generation:
            return size
        origin = ring.stream_source_start_ms
        spec = ring._mix_spec
        if origin is None or spec is None:
            return size
        stop = word & 0xffffffff
        samples = math.ceil((stop - origin) * spec.sample_rate / 1000)
        return min(size, max(0, samples * spec.bytes_per_frame - ring.consumed_bytes))

    def music(self, ring, mixed, values, ramp):
        word = self.word.value
        start = ring.stream_source_start_ms
        if not (word & BED) or word >> 32 != ring._generation or start is None:
            return
        spec = ring._mix_spec
        end = math.ceil(((word & (BED - 1)) - start) * spec.sample_rate / 1000)
        offset = max(0, end - ring.consumed_bytes // spec.bytes_per_frame)
        if offset >= len(values):
            return
        gain = ring._mix_gains[1]
        mixed[offset:] = values[offset:, 1] * gain
        if offset < ramp and ring._mix_previous[1] != gain:
            fade = np.linspace(1., 0., ramp, dtype=np.float32)[offset:, None]
            mixed[offset:ramp] += values[offset:ramp, 1] * fade * (ring._mix_previous[1] - gain)


def layout(project):
    if len(project.video_tracks) != 1 or len(project.audio_tracks) != 2:
        return None
    video, left, right = project.video_tracks[0], *project.audio_tracks
    if (left.id == right.id or any(not g.linked for g in project.av_track_groups)
            or any(t.locked or t.muted or getattr(t, "soloed", False) or not getattr(t, 'enabled', True) or len(t.clips) != 1
                   for t in (video, left, right))):
        return None
    v, a, b = (t.clips[0] for t in (video, left, right))
    bounds = (v.source_in_ms, v.timeline_in_ms, v.source_out_ms, v.timeline_out_ms)
    music = not right.linked_video_track_id
    if music and (b.linked_video_clip_id or b.asset_id == v.asset_id
                  or b.source_out_ms - b.source_in_ms != b.timeline_out_ms - b.timeline_in_ms):
        return None
    linked = ((left, a),) if music else ((left, a), (right, b))
    if (not getattr(v, 'audio_enabled', True) or (not music and a.stream_index == b.stream_index)
            or v.source_out_ms - v.source_in_ms != v.timeline_out_ms - v.timeline_in_ms
            or any(not getattr(c, 'enabled', True) or c.playback_rate != 1 for c in (v, a, b))
            or any(t.linked_video_track_id != video.id or c.linked_video_clip_id != v.id
                   or c.asset_id != v.asset_id
                   or (c.source_in_ms, c.timeline_in_ms, c.source_out_ms, c.timeline_out_ms) != bounds
                   for t, c in linked)):
        return None
    bed = (b.asset_id, b.source_in_ms, b.timeline_in_ms, b.source_out_ms, b.timeline_out_ms) if music else None
    return ((video.id, v.id, v.asset_id, left.id, a.id, a.stream_index,
             right.id, b.id, b.stream_index, bed), *bounds)


def owner(state):
    return tuple(state.get(k) for k in (
        'dual_cut_token', 'endpoint_pid', 'endpoint_generation', 'device_endpoint_generation',
        'session_generation', 'source_generation', 'ring_generation', 'source_path',
    )) + (tuple(state.get('transport_generation') or ()),)


def matches(state, before):
    rows = state.get('active_sources') or ()
    if (len(rows) != 2 or state.get('state') not in ('PLAYING', 'SYNCED')
            or not state.get('endpoint_alive') or state.get('paused', True)
            or state.get('effective_rate') != 1 or state.get('retiring_output')
            or state.get('underruns') or state.get('sink_error') != 'NoError'):
        return False
    ids = before[0]
    for row, offset in zip(rows, (3, 6)):
        bed = ids[9] if offset == 6 else None
        bounds = bed[1:] if bed else before[1:]
        start, at = bounds[:2]
        if ((row.get('audio_track_id'), row.get('audio_clip_id'), row.get('stream_index'))
                != ids[offset:offset+3] or row.get('asset_id') != (bed[0] if bed else ids[2])
                or row.get('clip_id') != (ids[7] if bed else ids[1])
                or not row.get('source_path') or (row['source_path'] != state.get('source_path')) != bool(bed)
                or row.get('playback_rate') != 1
                or (row.get('source_in_ms'), row.get('timeline_in_ms'), row.get('source_out_ms'),
                    row.get('timeline_out_ms')) != bounds
                or row.get('source_ms') is None or row.get('project_ms') is None
                or row['source_ms'] - row['project_ms'] != start - at
                or any(row.get(k) for k in ('decode_source', 'av_sync_map', 'audio_envelopes',
                                             'project_pcm', 'stream_start_ms', 'effects', 'transition_active', 'one_frame'))):
            return False
    return True


def observe(engine, state):
    """Remember the acknowledged ring before a pause replaces the desired transport."""
    detach(engine)
    cached = getattr(engine, "_dual_cut", None)
    engine._dual_cut = None
    page = engine.parent()
    project = getattr(page, 'project', None)
    runtime = getattr(project, '_studio_state_runtime', None)
    prior = engine._last_payload
    if (runtime is None or engine._shutdown_requested or engine._draining or engine._av_sync_map_payload
            or engine._output_suppressed or not state.get('dual_cut_token') or not state.get('endpoint_pid')
            or not state.get('endpoint_generation') or not state.get('device_endpoint_generation')
            or not state.get('source_generation') or not 0 < (state.get('ring_generation') or 0) < 2**32
            or prior.get('paused', True) or not prior.get('audible') or not prior.get('source_path')
            or prior.get('source_path') != state.get('source_path') or prior.get('source_path') != page.video._media_path
            or prior.get('clip_rate') != 1 or prior.get('transport_rate') != 1 or prior.get('av_sync_map')
            or prior.get('control_epoch') != engine._worker._control_epoch
            or prior.get('session_generation') != engine._session_generation
            or not prior.get('transport_generation')
            or tuple(prior['transport_generation']) != tuple(state.get('transport_generation') or ())
            or prior['transport_generation'][0] != page.video._playback_clock.generation):
        return
    before = layout(project)
    if (not before or not matches(state, before)
            or not matches(dict(state, active_sources=prior.get('mix_layers')), before)):
        return
    slot = cached[-1] if cached and cached[3] == owner(state) else Slot.open(state['dual_cut_token'])
    if slot and before[0][9]:
        watch_music(engine, runtime, project, slot, before, owner(state), prior['control_epoch'])
    elif slot:
        engine._dual_cut = (id(project), runtime.revision, before, owner(state), slot)


def _w_action(until, previous_end):
    # ProjectStateRuntime.transaction normalizes the command text before publication.
    from ..projects.studio_runtime_state import _action_id
    return _action_id(f'W 波纹删除 {until/1000:.3f}–{previous_end/1000:.3f} 秒')


def confirm(engine):
    """A queued pause alone is never a cut. Only constrain this old ring after publication."""
    identity, revision, before, key, slot = engine._dual_cut
    page = engine.parent()
    project = getattr(page, 'project', None)
    runtime = getattr(project, '_studio_state_runtime', None)
    delta = getattr(runtime, 'last_delta', None)
    request = engine._pending_sync
    state = engine._telemetry
    if (not engine._sync_inflight or engine._shutdown_requested or engine._draining
            or engine._output_suppressed or engine._av_sync_map_payload or not request
            or runtime is None or id(project) != identity or delta is None
            or runtime.revision != revision + 1 or delta.revision != runtime.revision
            or request.get('av_sync_map') or request.get('project_pcm')
            or request.get('transport_rate') != 1 or request.get('clip_rate') != 1
            or not request.get('paused') or not request.get('audible')
            or request.get('session_generation') != engine._session_generation
            or state.get('session_generation') != engine._session_generation
            or request.get('control_epoch') != engine._worker._control_epoch
            or request.get('source_path') != state.get('source_path')
            or not request.get('transport_generation')
            or request['transport_generation'][0] != page.video._playback_clock.generation
            or not engine._endpoint_observation_current(state) or owner(state) != key
            or not matches(state, before) or state['source_path'] != page.video._media_path):
        return
    after = layout(project)
    if (not after or before[:3] != after[:3]
            or not matches(dict(state, active_sources=request.get('mix_layers')), after)):
        return
    stop, until = after[-2:]
    if (not before[1] < stop < before[3] or type(stop) is not int or not 0 < stop < BED
            or request.get('source_out_ms') != stop
            or delta.action_id != _w_action(until, before[4])):
        return
    slot.word.value = state['ring_generation'] << 32 | stop
    engine._dual_cut = None


def detach(engine):
    watch = getattr(engine, '_music_watch', None)
    if watch:
        engine._music_watch = None
        watch[0].unsubscribe(watch[1])


def watch_music(engine, runtime, project, slot, before, key, epoch):
    # There is no queued pause between a fixed-bed edit and the next read.
    # Only the committed transaction can authorize a per-lane restriction.
    revision = runtime.revision

    def committed(delta):
        if getattr(engine, '_music_watch', None) != (runtime, committed):
            return
        detach(engine)
        page = engine.parent()
        state = engine._telemetry
        if (getattr(page, "project", None) is not project or runtime is not project._studio_state_runtime
                or runtime.last_delta is not delta or delta.revision != runtime.revision
                or delta.revision != revision + 1 or engine._shutdown_requested
                or engine._draining or engine._output_suppressed or engine._av_sync_map_payload
                or engine._worker._control_epoch != epoch or not engine._endpoint_observation_current(state)
                or engine._session_generation != state.get('session_generation') or owner(state) != key
                or key[-1][0] != page.video._playback_clock.generation or not matches(state, before)
                or page.video._media_path != state['source_path']):
            return
        after = layout(project)
        if not after or before[:3] != after[:3]:
            return
        stop, until = after[-2:]
        bed = after[0][9]
        if (type(stop) is int and 0 < stop < BED and before[1] < stop < before[3]
                and bed[2] <= until < bed[4]
                and delta.action_id in ('native_ripple', _w_action(until, before[4]))):
            slot.word.value = state['ring_generation'] << 32 | BED | stop

    engine._music_watch = (runtime, committed)
    runtime.subscribe(committed)
