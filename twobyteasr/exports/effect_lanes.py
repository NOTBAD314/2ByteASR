"""Lanes of the keyframe and mask export that never wait for one another. TWOBYTEASR_EFFECT_LANES=0 goes back to the shared loop.

``cuda_effect_route.pump_frames`` composes every lane on one thread, in one CUDA context, so whatever one lane waits for holds up the others.
Here every lane has a context, a composing thread and a decoder of its own; the loop itself is the one of the static captions
(``static_caption_lanes.run_lanes``). The threads share one interpreter: this pays only as long as composing a picture asks nothing of Qt,
which gives the interpreter lock back at every call (``qt_affine``).

Kernels, poses, frame clock, captions, guards and NVENC settings are those of ``Lane``. The first lane still writes to the final FFmpeg while
it encodes, and the packets of the later ones follow.
"""
import os
from pathlib import Path

from .cuda_effect_route import Lane, Pump, Unsupported, _Decoder, caption_ranges, forced_lanes, frame_pose, picture_at
from .static_caption_lanes import OwnLoop, Pumps, own_contexts, run_lanes

SWITCH = 'TWOBYTEASR_EFFECT_LANES'


def enabled():
    return os.environ.get(SWITCH, '').strip() != '0'


def plan(spec, job, captions):
    """``lanes``, ``own_contexts``, ``shared_loop`` and what every resource ``allowed``, for this film on this computer at this moment.

    Lanes that must share a context are left to the shared loop: threads that take turns in one context are slower than one thread that
    serves them all (55 s of 4K: 21 against 17 seconds)."""
    import psutil
    from . import export_memory
    from .export_acceleration import device_observation
    from .export_run_log import note_export
    from .lane_budget import MOST, own_contexts, settled
    from .parallel_video_export import requested_segments
    from .static_caption_cuda import capacity
    pixels, requested, allowed = spec['width'] * spec['height'], requested_segments(job), {}
    pictures = sum(dark.nbytes + bright.nbytes for dark, bright in (captions or {}).get('pictures', {}).values())
    pictures += MOST * pixels * (len(spec['masks']) + 4 * len(spec.get('overlays') or ()))      # every lane has its own
    device = settled(device_observation, requested)
    available = psutil.virtual_memory().available
    if export_memory.enabled():
        from ..system.memory_budget import memory_status
        available = min(available, memory_status().get('commit_available', available))
    try:
        lanes = capacity(spec['count'], pixels, pictures, requested, device, available, allowed)
    except Unsupported:         # hardly any memory left: one lane finds out, and the route after this one needs more
        lanes = 1
    lanes = forced_lanes(spec) or lanes
    own = own_contexts(lanes, pixels, pictures, device.get('free_vram_bytes', 0))
    shared = lanes > 1 and not own
    note_export('effect_lanes', dict(lanes=lanes, allowed=allowed, own_contexts=own, shared_loop=shared, picture_bytes=pictures, available_memory=available,
                                     free_vram=device.get('free_vram_bytes'), gpu=device.get('gpu_percent'),
                                     encoder=device.get('encoder_percent'), decoder=device.get('decoder_percent')))
    return dict(lanes=lanes, own_contexts=own, shared_loop=shared, allowed=allowed)


class EffectLane(OwnLoop, Lane):
    def open_decoder(self, halted):
        try:
            self.first_pose = frame_pose(self.pump.spec, self.first)
            self.decoder = _Decoder(self.pump.spec['path'], picture_at(self.pump.spec, self.first), halted, self.pump.driver)
        except BaseException as error:      # noqa: BLE001 - raised by run_lanes
            self.failure.append(error)

    def _rewrites(self, index):
        """A shape that changes is drawn into the same memory again for every frame."""
        return any(overlay.pointer is not None and not (overlay.still or overlay.view) for overlay in self.overlays)

    def close(self):
        with self.pump.driver.current():
            super().close()


class EffectPumps(Pumps):
    def __init__(self, spec, captions, own, guard_ranges):
        super().__init__(spec, captions, own)
        self.guard_ranges = guard_ranges

    def pump(self, driver, first, last):
        return Pump(self.spec, self.captions, self.guard_ranges, driver=driver)     # a caption is uploaded when a frame shows it

    def lane(self, lane_type, first, last):
        own = self.open(first, last)
        with own.driver.current():
            return lane_type(own, first, last)


def pump_frames(spec, job, captions, sink, folder, lanes=1, cancelled=None, progress=None, dump=None, warming=None):
    """``cuda_effect_route.pump_frames`` with one composing thread per lane."""
    if warming is not None:
        warming.join()
    guard_ranges = caption_ranges(job) if any(mask.use == 'foreground' for mask in spec['masks']) else None
    count = spec['count']
    return run_lanes(EffectPumps(spec, captions, own_contexts(spec, lanes), guard_ranges), job,
                     [(k * count // lanes, (k + 1) * count // lanes) for k in range(lanes)],
                     [None, *(Path(folder) / f'cuda-lane-{k}.nut' for k in range(1, lanes))], EffectLane,
                     sink=sink, cancelled=cancelled, progress=progress, dump=dump)
