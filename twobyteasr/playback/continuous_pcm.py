"""An edited plan takes over from the running sound at one sample.

An edit during playback (W, Q, undo, redo) changes one lane of the mix. The
other lanes, an independent BGM above all, are still right. Fencing the whole
endpoint for it made every lane silent for the time of the native buffer.
Here the running stream plays on while the new plan is decoded beside it, and
the PCM that Qt has not taken yet is exchanged at one project sample.

What is where, from the ear backwards:

* played, or in the native buffer: cannot be taken back (at most 80 ms);
* at another speed, in the filter behind the ring: the same, up to one of its
  windows (``project_pcm.LiveTempo``);
* in the Python ring: replaced by ``_PcmRingDevice.splice``; a lane that the
  edit makes wrong is silenced there at once (``gate_lanes``);
* not decoded yet: never appears, the old feeder ends with its generation.

The ring holds the film's own rate, also when it is heard at another speed, so
nothing here knows about speeds. Only streams whose first frame has a known
project time take part. Everything else keeps the endpoint's fence.
"""
from __future__ import annotations

import threading
import time

import numpy as np

#: New sound that must lie ready behind the splice.
AHEAD_SECONDS = .1


class Refused(Exception):
    """This plan needs the ordinary decoder start."""


def content_key(request):
    """The samples a request stands for, whatever its position and its labels are."""
    if request.get('project_pcm'):
        return ('plan', request.get('source_path'), request.get('source_out_ms'))
    return tuple(
        (x.get('track_id'), x.get('audio_track_id'), x.get('source_path'), x.get('stream_index', 0),
         int(x.get('source_ms') or 0) - int(x.get('project_ms') or 0), x.get('source_out_ms'),
         x.get('playback_rate', 1.), repr(x.get('audio_envelopes', ())))
        for x in (request.get('mix_layers') or (request,)))


class Continuation:
    """One plan on its way into the ring."""

    def __init__(self, request, offset_ms):
        self.request = request          # the newest request for this plan; only its labels may change
        self.key = content_key(request)
        self.offset_ms = offset_ms      # whole move of project time since the stream was started
        self.stop = threading.Event()
        self.thread = self.handle = self.generation = None
        self.gate = None                # the ring's gate this plan lifts
        self.layers = ()
        self.ids = ()
        self.ended = False


class PlanLanes:
    """The lanes of a request from one project frame on, as interleaved float PCM."""

    def __init__(self, request, layers, cache, spec, frame, phase_ms, decode_input, rejected=()):
        from .av_audio_decoder import AvLane
        self.cache, self.spec = cache, spec
        self.sources, self.lanes, self.pads = [], [], []
        self.plan = None
        rate = spec.sample_rate
        # Edits and decoder starts are whole milliseconds. Ten of them are a whole
        # number of samples at every rate: in step with the running stream, both
        # round alike and a lane that stays the same is the same to the sample.
        at = frame * 1000 // rate
        at -= (at - phase_ms) % 10
        self.first = round(at * rate / 1000)
        try:
            if request.get('project_pcm'):
                from .project_pcm import ProjectPcm
                self.plan = ProjectPcm(request['source_path'], cache, spec, at,
                                       request['source_out_ms'], by_track=True)
                self.ids = self.plan.tracks
                return
            self.ids = tuple(x.get('audio_track_id') or x.get('track_id', '') for x in layers)
            from .audio_envelope import envelope_filter
            from .audio_engine import stream_lead_filter
            for x in layers:
                source_ms = int(x.get('source_ms') or 0) + at - int(x.get('project_ms') or 0)
                pad = max(0, int(x.get('timeline_in_ms', at)) - at)
                if pad:
                    source_ms = int(x.get('source_in_ms') or 0)
                lead = float(x.get('stream_start_ms') or 0.)
                if (source_ms < 0 or abs(float(x.get('playback_rate') or 1.) - 1.) > 1e-6
                        or envelope_filter(x.get('audio_envelopes', ()), origin_ms=at, clock_rate=1., channels=spec.channels)
                        or stream_lead_filter(lead, source_ms)):
                    raise Refused('lane')
                path, seek_ms, index = decode_input(x['source_path'], source_ms, int(x.get('stream_index') or 0),
                                                    x.get('decode_source'))
                if str(path) in rejected:
                    raise Refused('file')
                source = cache.acquire(str(path), int(index))
                self.sources.append(source)
                stop = x.get('source_out_ms')
                self.lanes.append(AvLane(source, source_ms=source_ms, seek_ms=int(seek_ms) if source_ms >= 250 else None,
                                         duration_ms=None if stop is None else max(0, int(stop) - source_ms),
                                         sample_rate=rate, channels=spec.channels, stream_start_ms=lead))
                self.pads.append(round(pad * rate / 1000))
        except BaseException:
            self.close(broken=True)
            raise

    def read(self, count):
        """(frames, lanes, channels), or None at the end."""
        if self.plan is not None:
            block = self.plan.read(count)
            return block.reshape(len(block), len(self.ids), self.spec.channels) if len(block) else None
        blocks = []
        for i, lane in enumerate(self.lanes):
            silent = min(count, self.pads[i])
            self.pads[i] -= silent
            block = lane.read(count - silent) if count > silent else np.empty((0, self.spec.channels), dtype='<f4')
            blocks.append((silent, block))
        frames = max(silent + len(block) for silent, block in blocks)
        if not frames:
            return None
        out = np.zeros((frames, len(blocks), self.spec.channels), dtype='<f4')
        for i, (silent, block) in enumerate(blocks):
            out[silent:silent + len(block), i] = block
        return out

    def close(self, broken=False):
        if self.plan is not None:
            self.plan.close(broken=broken)
        for source in self.sources:
            self.cache.release(source, broken=broken)
        self.sources = []


def run(worker, task, shift_frames, phase_ms):
    """Feeder thread of a continuation: decode ahead, take over, then feed on."""
    from .av_audio_decoder import BLOCK_FRAMES
    from .audio_engine import _decode_input
    from ..timeline.studio_track_gain import gain_amplitude
    device, spec, request = worker.device, worker._output_spec, task.request
    lanes, failed = None, False
    try:
        layers = task.layers = tuple(x for x in (request.get('mix_layers') or (request,)) if worker._has_audio(x))
        if not layers:
            raise Refused('no sound')
        position = device.timeline_position()
        if position is None:
            raise Refused('no timeline')
        lanes = PlanLanes(request, layers, worker._av_cache, spec, position + shift_frames, phase_ms,
                          _decode_input, worker._av_rejected)
        task.ids = lanes.ids
        gains = ([1.] * len(lanes.ids) if request.get('project_pcm')
                 else [gain_amplitude(x.get('gain_db', 0.)) for x in layers])
        chunks, frames = [], 0
        while task.generation is None:
            block = None if task.stop.is_set() else lanes.read(BLOCK_FRAMES)
            if task.stop.is_set():
                return
            if block is None:
                task.ended = True
            else:
                chunks.append(block.tobytes())
                frames += len(block)
            position = device.timeline_position()
            if position is None:
                raise Refused('no timeline')
            if task.ended or lanes.first + frames - position - shift_frames >= device.frames_for(AHEAD_SECONDS):
                task.generation = device.splice(lanes.first, chunks, lanes.ids, gains, shift_frames, task.stop, task.gate)
                if task.generation is None:
                    raise Refused('ring')
        worker.continuation_ready.emit(task)
        while not task.ended and not task.stop.is_set():
            block = lanes.read(BLOCK_FRAMES)
            if block is None:
                task.ended = True
            elif not device.append(block.tobytes(), task.generation, task.stop):
                return
            else:
                device.last_pcm_write_at = time.monotonic()
    except Exception as error:      # av.error.*, OSError, ValueError, Refused
        failed = True
        task.error = f'{type(error).__name__}: {error}'[:300]
        if task.generation is None:
            if not task.stop.is_set():
                worker.continuation_ready.emit(task)
        elif worker.process is task.handle:
            worker._decoder_error = task.error
    finally:
        if lanes is not None:
            lanes.close(broken=failed)
        task.handle.returncode = 1 if failed else 0
        if task.generation is not None and (task.ended or failed):
            with device._condition:
                current = device._generation == task.generation
                if current:
                    device.end_of_stream = True
            if current and worker.process is task.handle:
                worker._decoder_eof = True
                worker._decoder_returncode = task.handle.returncode
                device.data_available.emit()
