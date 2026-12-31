"""Keyframe and mask films with a context and a composing thread per lane: the same pictures as the shared loop, and nothing left behind."""
from contextlib import contextmanager
from dataclasses import replace
from fractions import Fraction
import gc
import threading
from types import SimpleNamespace

import numpy as np
import pytest

from tests.test_card_memory_order import COUNT, H, W, driver, film, project, pytestmark as needs_card, qt      # noqa: F401 - fixtures
from twobyteasr.exports import cuda_effect_route as route, effect_lanes, lane_budget, static_caption_lanes
from twobyteasr.exports.studio_render import RenderJob, RenderSettings

GIB = 1 << 30


# ---------------------------------------------------------------- how many lanes, without a card
def film_spec(count=66000, width=1920, height=1080, **more):
    return dict(count=count, rate=Fraction(60), width=width, height=height, masks=[], path='film.mp4', **more)


def planned(monkeypatch, spec, captions=None, free=12 * GIB, memory=16 * GIB, requested=0, **busy):
    from twobyteasr.exports import export_acceleration
    from twobyteasr.system import memory_budget
    import psutil
    monkeypatch.setattr(export_acceleration, 'device_observation', lambda: dict(free_vram_bytes=free, **busy))
    monkeypatch.setattr(export_acceleration, 'forget_observation', lambda: None)
    monkeypatch.setattr(psutil, 'virtual_memory', lambda: SimpleNamespace(available=memory))
    monkeypatch.setattr(memory_budget, 'memory_status', dict)
    monkeypatch.setattr(lane_budget, 'PAUSE', 0)
    monkeypatch.setattr(lane_budget.os, 'cpu_count', lambda: 16)
    return effect_lanes.plan(spec, SimpleNamespace(export_context=dict(parallel_segments=requested)), captions)


def test_a_long_film_gets_every_lane_with_a_context_each(monkeypatch):
    found = planned(monkeypatch, film_spec())
    assert (found['lanes'], found['own_contexts']) == (4, True)


def test_a_short_film_stays_on_one(monkeypatch):
    assert planned(monkeypatch, film_spec(count=300))['lanes'] == 1


def test_scarce_card_memory_costs_a_lane_at_a_time_and_its_own_contexts_last(monkeypatch):
    """Two lanes that have to share a context go to the shared loop, where they are faster."""
    plans = [planned(monkeypatch, film_spec(), free=round(free * GIB)) for free in (4, 2.8, 2, 1.55, 1, .6)]
    seen = [(found['lanes'], found['own_contexts']) for found in plans]
    assert [found['shared_loop'] for found in plans] == [row == (2, False) for row in seen]
    assert seen[0] == (4, True) and seen[-1] == (1, False)
    lanes = [count for count, _ in seen]
    assert lanes == sorted(lanes, reverse=True) and max(a - b for a, b in zip(lanes, lanes[1:])) == 1
    assert (2, False) in seen


def test_captions_and_masks_count_as_card_memory(monkeypatch):
    captions = dict(pictures={n: (np.zeros(256 << 20, np.uint8), np.zeros(0, np.uint8)) for n in range(3)})
    free = round(2.6 * GIB)
    assert planned(monkeypatch, film_spec(), captions, free=free)['lanes'] < planned(monkeypatch, film_spec(), free=free)['lanes']


def test_hardly_any_main_memory_still_leaves_one_lane(monkeypatch):
    assert planned(monkeypatch, film_spec(), memory=200 << 20)['lanes'] == 1


def test_the_number_someone_chose_is_kept_and_another_program_is_not_crowded_out(monkeypatch):
    assert planned(monkeypatch, film_spec(), requested=2)['lanes'] == 2
    assert planned(monkeypatch, film_spec(), encoder_percent=70)['lanes'] == 2


def test_a_measurement_can_ask_for_its_lanes(monkeypatch):
    monkeypatch.setenv(route.SWITCH + '_LANES', '3')
    assert planned(monkeypatch, film_spec(count=600))['lanes'] == 3


# ---------------------------------------------------------------- which loop, and what follows a failure
@pytest.fixture
def export(tmp_path, monkeypatch):
    """``attempt`` with a card that fails as told. Gives the attempts as (lanes, shared loop) and what the page was told."""
    from twobyteasr.exports import studio_render
    path = tmp_path / 'film.mp4'
    path.write_bytes(b'film')
    status = path.stat()
    spec = film_spec(identity=(status.st_size, status.st_mtime_ns))
    spec['path'] = str(path)
    job = RenderJob(str(path), '', str(tmp_path / 'out.mp4'), RenderSettings())
    monkeypatch.setattr(route, 'eligible', lambda *_: dict(spec))
    monkeypatch.setattr(route, 'warm_up', lambda _: None)
    monkeypatch.setattr(route, 'plan_captions', lambda *_: None)
    monkeypatch.setattr(route, '_fitted_sound', lambda _ffmpeg, ready, *_: ready)
    monkeypatch.setattr(route, 'remember_failure', lambda _: None)
    monkeypatch.setattr(effect_lanes, 'plan', lambda *_: dict(lanes=4, own_contexts=True, allowed={}))
    monkeypatch.delenv(effect_lanes.SWITCH, raising=False)
    monkeypatch.delenv(route.SWITCH + '_LANES', raising=False)

    def run(errors, ffmpeg=None, cancelled=None):
        tried, said, waiting = [], [], list(errors)

        def loop(shared):
            def pump(spec, *_args, lanes, **_named):
                tried.append((lanes, shared))
                if waiting:
                    raise waiting.pop(0)
                return dict(lanes=lanes)
            return pump

        def render(_ffmpeg, ready, **_named):
            from twobyteasr.exports.video_export import composed_stream_feeder
            try:
                composed_stream_feeder(ready)(None)
            except BaseException as error:
                raise ffmpeg or error
            return 'film'
        monkeypatch.setattr(route, 'pump_frames', loop(True))
        monkeypatch.setattr(effect_lanes, 'pump_frames', loop(False))
        monkeypatch.setattr(studio_render, '_run_render_attempt', render)
        try:
            result = route.attempt('ffmpeg.exe', job, {}, progress=said.append, cancelled=cancelled)
        except InterruptedError as error:
            result = error
        return tried, result, [row['notice'] for row in said if row.get('notice')]
    run.job = job
    return run


def test_the_switch_brings_back_the_shared_loop(export, monkeypatch):
    assert export([])[:2] == ([(4, False)], 'film')
    monkeypatch.setenv(effect_lanes.SWITCH, '0')
    assert export([])[:2] == ([(2, True)], 'film')


def test_a_shortage_costs_one_lane_at_a_time_at_any_size(export):
    shortage = [RuntimeError('cuMemAlloc: CUDA_ERROR_OUT_OF_MEMORY') for _ in range(2)]
    tried, result, said = export(shortage)
    assert tried == [(4, False), (3, False), (2, False)] and result == 'film'
    assert said == ['显卡资源不足，改用 3 路重试。', '显卡资源不足，改用 2 路重试。']
    assert export.job.completion_metadata['lane_retries'] == [dict(segments=3, shortage=True), dict(segments=2, shortage=True)]


def test_a_passing_fault_costs_one_lane_and_a_second_one_the_new_loop(export):
    faults = [RuntimeError('CUDA_ERROR_UNKNOWN') for _ in range(9)]
    assert export(faults[:2])[:2] == ([(4, False), (3, False), (2, True)], 'film')
    tried, result, _ = export(faults)
    assert len(tried) == 3 and result is None       # the processor's route


@pytest.mark.parametrize('error', [OSError(28, 'No space left on device'), route.Unsupported('geometry'), ValueError('unexpected picture')])
def test_what_another_attempt_cannot_mend_goes_to_the_processor_at_once(export, error):
    assert export([error])[:2] == ([(4, False)], None)


def test_a_failure_of_ffmpeg_itself_is_not_blamed_on_the_lanes(export):
    broken = OSError(32, 'Broken pipe')
    assert export([broken] * 3, ffmpeg=RuntimeError('mix failed'))[:2] == ([(4, False)], None)


def test_cancelling_starts_nothing_more(export):
    tried, result, _ = export([RuntimeError('CUDA_ERROR_UNKNOWN')], cancelled=lambda: True)
    assert len(tried) == 1 and isinstance(result, InterruptedError)


# ---------------------------------------------------------------- the packets of the later lanes
@pytest.mark.parametrize('count,late', [(6, 2), (6, 0), (2, 2), (1, 1)])
def test_packets_without_decoding_times_get_those_the_encoder_gave_them(count, late):
    step, base = Fraction(1, 60), Fraction(1, 61440)
    right = [1000 + 1024 * n for n in range(count)]
    packets = [SimpleNamespace(size=9, pts=time + 2048, dts=None if n < late else time, time_base=base) for n, time in enumerate(right)]
    seen = list(route._with_dts([*packets, SimpleNamespace(size=0)], step))
    assert seen == packets and all(packet.dts <= packet.pts for packet in packets)
    times = [packet.dts for packet in packets]
    assert {b - a for a, b in zip(times, times[1:])} <= {1024}
    assert late == count or times == right


# ---------------------------------------------------------------- on a card
@pytest.fixture
def clean(monkeypatch, driver):         # noqa: F811
    """No thread and no context may outlive the test."""
    monkeypatch.delenv(effect_lanes.SWITCH, raising=False)
    monkeypatch.delenv(static_caption_lanes.CONTEXTS, raising=False)
    kind, made = type(driver), []
    own = kind.own.__func__

    def kept(cls):
        made.append(own(cls))
        return made[-1]
    monkeypatch.setattr(kind, 'own', classmethod(kept))
    before = set(threading.enumerate())
    collecting = gc.isenabled()
    gc.disable()        # the program collects rarely: nothing may depend on it
    try:
        yield made
        assert [thread.name for thread in threading.enumerate() if thread not in before and thread.name != 'process-window-diagnostics'] == []
        assert all(one.context is None and not one.devices and not one.users for one in made) and not kind._late
    finally:
        if collecting:
            gc.enable()


def draw(pump, parts, folder, lanes, enough=None, **more):
    kept = {}
    if enough:
        more['cancelled'] = lambda: len(kept) >= enough

    def look(index, lane, pointer):
        pixels = np.empty((H * 3 // 2, lane.pump.pitch), np.uint8)
        lane.pump.driver.download(pointer, pixels)
        kept[index] = pixels[:, :W].tobytes()
    spec, job, captions = parts
    with open(folder / 'frames.nut', 'wb') as sink:
        stats = pump(spec, job, captions, sink, folder, lanes=lanes, dump=look, **more)
    return kept, stats


@pytest.mark.parametrize('kind', ['masks', 'shapes'])
@needs_card
def test_every_picture_is_the_one_of_the_shared_loop(kind, qt, film, tmp_path, clean):          # noqa: F811
    if kind == 'shapes':
        from twobyteasr.playback import content_layer
        if not content_layer.available():
            pytest.skip('the engine that draws shapes has not been built')
    import av
    parts = project(kind, film, tmp_path)
    right, _ = draw(route.pump_frames, parts, tmp_path, 1)
    assert len(right) == COUNT and len(set(right.values())) == COUNT
    for lanes in (1, 2, 3, 4):
        seen, stats = draw(effect_lanes.pump_frames, parts, tmp_path, lanes)
        assert [n for n in range(COUNT) if seen[n] != right[n]] == []
        assert (stats['lanes'], stats['contexts']) == (lanes, lanes)
        with av.open(str(tmp_path / 'frames.nut')) as box:
            shown = [round(frame.pts * frame.time_base * 30) for frame in box.decode(video=0)]
        assert [n - shown[0] for n in shown] == list(range(COUNT))
        assert not list(tmp_path.glob('cuda-lane-*'))
    assert len(clean) == 2 + 3 + 4


@needs_card
@pytest.mark.parametrize('pump', [route.pump_frames, effect_lanes.pump_frames])
def test_a_fault_in_one_lane_ends_them_all_and_leaves_nothing(pump, qt, film, tmp_path, clean, monkeypatch):          # noqa: F811
    parts = project('masks', film, tmp_path)
    pose = route.frame_pose

    def fails(spec, index):
        if index == COUNT // 3 + 5:
            raise RuntimeError('CUDA_ERROR_UNKNOWN: this lane')
        return pose(spec, index)
    monkeypatch.setattr(route, 'frame_pose', fails)
    with pytest.raises(RuntimeError, match='this lane') as caught:
        draw(pump, parts, tmp_path, 3)
    assert not getattr(caught.value, 'while_opening', False)


@needs_card
def test_cancelling_leaves_nothing(qt, film, tmp_path, clean):          # noqa: F811
    parts = project('masks', film, tmp_path)
    for enough in (1, 14, COUNT - 1):
        with pytest.raises(InterruptedError):
            draw(effect_lanes.pump_frames, parts, tmp_path, 3, enough=enough)
    for asked in (0, 3, 12):        # while the lanes open
        left = iter(range(10 ** 9))
        with pytest.raises(InterruptedError):
            draw(effect_lanes.pump_frames, parts, tmp_path, 3, cancelled=lambda: next(left) >= asked)


@needs_card
@pytest.mark.parametrize('what', ['a context', 'a picture'])
def test_card_memory_that_ends_is_a_shortage_and_leaves_nothing(what, qt, film, tmp_path, clean, monkeypatch):          # noqa: F811
    from twobyteasr.exports.cuda_driver import Driver
    from twobyteasr.exports.parallel_video_export import lane_step, opening_failure
    parts = project('masks', film, tmp_path)
    if what == 'a context':
        own = Driver.own.__func__

        def refused(cls):
            if len(clean) == 2:
                raise RuntimeError('cuCtxCreate: CUDA_ERROR_OUT_OF_MEMORY')
            return own(cls)
        monkeypatch.setattr(Driver, 'own', classmethod(refused))
    else:
        alloc, room = Driver.alloc, [40]

        def scarce(self, size):
            room[0] -= 1
            if room[0] < 0:
                raise RuntimeError('cuMemAlloc: CUDA_ERROR_OUT_OF_MEMORY')
            return alloc(self, size)
        monkeypatch.setattr(Driver, 'alloc', scarce)
    with pytest.raises(RuntimeError, match='OUT_OF_MEMORY') as caught:
        draw(effect_lanes.pump_frames, parts, tmp_path, 3)
    assert opening_failure(caught.value) and lane_step(caught.value, 3, {}, 0, own=True) == (2, False)


@needs_card
def test_a_whole_film_through_ffmpeg_is_the_shared_loops_with_as_many_lanes(qt, film, tmp_path, clean, monkeypatch):          # noqa: F811
    """The packets, the sound and the length: everything but the way there."""
    import subprocess
    from tests.test_card_memory_order import FFMPEG
    spec, job, _ = project('masks', film, tmp_path)
    monkeypatch.setattr(route, 'eligible', lambda *_: dict(spec))
    for module in (route, effect_lanes):        # a second of film would get one
        monkeypatch.setattr(module, 'forced_lanes', lambda _: 2)
    films = []
    for name, switch in (('old', '0'), ('new', '1')):
        monkeypatch.setenv(effect_lanes.SWITCH, switch)
        ready = replace(job, output_path=str(tmp_path / f'{name}.mp4'), completion_metadata={})
        assert route.attempt(str(FFMPEG), ready, ready.video_graph) and ready.completion_metadata['effects_route'] == dict(route='cuda')
        done = subprocess.run([str(FFMPEG), '-v', 'error', '-i', ready.output_path, '-map', '0:v', '-c', 'copy', '-f', 'framemd5', '-'], capture_output=True, text=True, timeout=60, check=True)
        films.append([line for line in done.stdout.splitlines() if not line.startswith('#')])
    assert len(films[0]) == COUNT and films[0] == films[1]
    assert not list(tmp_path.glob('.cuda-effects-*')) and len(clean) == 2
