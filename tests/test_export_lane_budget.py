"""How many lanes an export opens on computers of every size, and what it does when that was too many. Every reading is made up."""
from pathlib import Path
from types import SimpleNamespace

import pytest

from twobyteasr.exports import export_acceleration, export_bottleneck, lane_budget as budget, parallel_video_export as parallel, static_caption_cuda as cuda
from twobyteasr.exports.cuda_drain import DrainTimeout
from twobyteasr.exports.cuda_effect_route import Unsupported
from twobyteasr.exports.export_media import ExportMediaError

GIB, MIB = 1 << 30, 1 << 20
HD, QHD, UHD = 1920 * 1080, 2560 * 1440, 3840 * 2160
FILM = 65433            # 18 minutes at 60 pictures a second


def card(free, encoder=0, decoder=0, gpu=0):
    return dict(free_vram_bytes=int(free * GIB), encoder_percent=encoder, decoder_percent=decoder, gpu_percent=gpu)


def lanes(device, *, frames=FILM, pixels=HD, requested=0, memory=16, pictures=0):
    return cuda.capacity(frames, pixels, pictures, requested, device, int(memory * GIB))


@pytest.fixture(autouse=True)
def eight_cores(monkeypatch):
    monkeypatch.setattr(budget.os, 'cpu_count', lambda: 16)


# What a card of each size has left beside the screen, a browser and Studio's own player.
@pytest.mark.parametrize('size,free,expected', [(4, 1.4, 1), (4, 1.9, 2), (4, 2.6, 3), (6, 4.2, 4), (8, 6, 4), (12, 10, 4), (16, 11, 4)])
def test_cards_of_every_size_at_1080p(size, free, expected):
    assert lanes(card(free)) == expected


def test_no_single_reading_takes_more_than_one_lane_away():
    readings = [
        [lanes(card(free / 100)) for free in range(115, 1200)],
        [lanes(card(free / 100), pixels=UHD, requested=4) for free in range(210, 1200)],
        [lanes(card(12), memory=free / 100) for free in range(100, 1600)],
        [lanes(card(12, encoder=busy)) for busy in range(100, -1, -1)],
        [lanes(card(12, gpu=busy)) for busy in range(100, -1, -1)],
        [lanes(card(12), frames=count) for count in range(1, 24000, 7)]]
    for row in readings:
        assert row[0] == 1 and row[-1] == 4
        assert all(0 <= b - a <= 1 for a, b in zip(row, row[1:]))


def test_the_eight_gigabyte_line_is_gone():
    assert lanes(card(8.6)) == lanes(card(8.4)) == lanes(card(4)) == 4


@pytest.mark.parametrize('frames', [1, 599, 600, 3600, 18000, FILM])
def test_a_short_film_does_not_pay_for_lanes_it_cannot_use(frames):
    expected = 1 + (frames >= 600) + (frames >= 3600) + (frames >= 18000)
    assert lanes(card(12), frames=frames) == min(frames, expected)
    assert lanes(card(12), frames=frames, requested=4) == min(frames, 4)       # asked for by hand


@pytest.mark.parametrize('pixels,expected', [(1280 * 720, 4), (HD, 4), (1920 * 1200, 4), (2560 * 1080, 3), (QHD, 2), (UHD, 2)])
def test_a_large_picture_fills_the_encoders_with_fewer_lanes(pixels, expected):
    """Measured: a third lane at 1440p or 4K takes 0.5 to 2 GiB of the card and makes nothing faster."""
    assert lanes(card(12), pixels=pixels) == expected
    assert lanes(card(12), pixels=pixels, requested=4) == 4


# What was measured for each size has to fit into what the rule sets aside with its reserve.
@pytest.mark.parametrize('pixels,used', [(HD, (693, 1251, 1738, 2298)), (QHD, (1216, 1927, 2443, 3278)), (UHD, (1923, 2965, 5014, 6236))])
def test_the_figures_leave_room_for_what_was_measured(pixels, used):
    for count, mib in enumerate(used, 1):
        least = next(free for free in range(0, 9000, 5) if budget.card_lanes(pixels, 0, free * MIB) >= count
                     and (count == 1 or budget.own_contexts(count, pixels, 0, free * MIB)))
        assert least - mib >= (256 if count > 1 else 128)       # a single lane that does not fit after all is soon known


def test_two_lanes_share_a_context_where_two_of_them_would_not_fit():
    """Two lanes in one context: 0.85 GiB and 701 pictures a second; one lane alone: 0.5 GiB and 513."""
    assert [budget.own_contexts(2, HD, 0, int(free * GIB)) for free in (1.6, 1.9, 2, 8)] == [False, False, True, True]
    assert lanes(card(1.6)) == lanes(card(1.9)) == lanes(card(2)) == 2
    assert not budget.own_contexts(1, HD, 0, 12 * GIB)


def test_too_little_for_one_lane_is_still_refused():
    with pytest.raises(Unsupported, match='memory'):
        lanes(card(.9))
    with pytest.raises(Unsupported, match='memory'):
        lanes(card(12), memory=.9)
    with pytest.raises(Unsupported, match='memory'):
        lanes(card(1.2), pictures=300 * MIB)


def test_a_card_nobody_could_read_gets_one_lane_instead_of_none():
    found = {}
    assert cuda.capacity(FILM, HD, 0, 0, dict(unavailable=True), 16 * GIB, found) == 1
    assert export_bottleneck.limits(found, 1) == []         # and nobody is told that the card is full


def test_a_weak_processor_is_not_given_four_composing_threads(monkeypatch):
    monkeypatch.setattr(budget.os, 'cpu_count', lambda: 4)
    assert lanes(card(12)) == 2
    assert lanes(card(12), requested=3) == 3


def test_every_limit_is_told_apart():
    found = {}
    assert cuda.capacity(FILM, HD, 0, 0, card(1.9, encoder=60), 16 * GIB, found) == 2
    assert found == dict(card=2, memory=4, load=3, film=4, processor=4)


# ---------------------------------------------------------------- the reading itself
@pytest.fixture
def no_waiting(monkeypatch):
    waits = []
    monkeypatch.setattr(budget.time, 'sleep', waits.append)
    monkeypatch.setattr(export_acceleration, '_OBSERVATION', None)
    return waits


def test_the_end_of_the_previous_film_is_not_taken_for_load(no_waiting):
    readings = iter([card(8, encoder=90), card(8, encoder=5)])
    assert budget.settled(lambda: next(readings))['encoder_percent'] == 5
    assert no_waiting == [budget.PAUSE]


def test_an_idle_card_is_read_once_and_a_busy_one_never_waits_long(no_waiting):
    assert budget.settled(lambda: card(8)) == card(8) and not no_waiting
    assert budget.settled(lambda: card(8, encoder=95))['encoder_percent'] == 95
    assert len(no_waiting) == budget.READINGS - 1


def test_a_reading_that_fails_the_second_time_does_not_replace_the_first(no_waiting):
    readings = iter([card(8, encoder=90), dict(unavailable=True)])
    assert budget.settled(lambda: next(readings)) == card(8, encoder=90)


# ---------------------------------------------------------------- after a failure
def job(lanes_, **context):
    return SimpleNamespace(settings=SimpleNamespace(width=1920, height=1080, encoder='h264_nvenc'), direct_video_graph={}, completion_metadata={},
                           export_context=dict(parallel_decision=dict(segments=lanes_), **context))


def attempts(monkeypatch, made, failures, cancelled=None):
    """Runs the export with these failures in order; returns [(lanes, shared loop)] and the result."""
    tried, failures, said = [], iter(failures), []

    def segments(ffmpeg, job, **_):
        static = job.export_context.get('static_cuda') or {}
        tried.append((job.export_context['parallel_decision']['segments'], bool(static.get('shared_loop'))))
        error = next(failures, None)
        if error is not None:
            raise error
        return 'film'
    monkeypatch.setattr(parallel, '_render_segments', segments)
    try:
        result = parallel.render_parallel_native('ffmpeg', made, progress=said.append, cancelled=cancelled)
    except Exception as error:      # noqa: BLE001 - what the caller would get
        result = error
    return tried, result, [row['notice'] for row in said]


def fault(error=None):
    error = error or RuntimeError('CUDA_ERROR_UNKNOWN: unknown error')
    error.from_card_lanes = True
    return error


SESSIONS = 'OpenEncodeSessionEx failed: out of memory (10): (no details)'


def test_the_session_limit_costs_one_lane_at_a_time(monkeypatch):
    tried, result, said = attempts(monkeypatch, job(4, static_cuda=dict(count=FILM, workers=4)), [RuntimeError(SESSIONS)] * 2)
    assert tried == [(4, False), (3, False), (2, False)] and result == 'film'
    assert said == ['显卡资源不足，改用 3 路重试。', '显卡资源不足，改用 2 路重试。']


def test_a_passing_fault_costs_one_lane_and_a_second_one_the_new_loop(monkeypatch):
    made = job(4, static_cuda=dict(count=FILM, workers=4))
    tried, result, said = attempts(monkeypatch, made, [fault(), fault()])
    assert tried == [(4, False), (3, False), (2, True)] and result == 'film'
    assert made.completion_metadata['lane_retries'] == [dict(segments=3, shortage=False), dict(segments=2, shortage=False)]
    assert made.completion_metadata['caption_route']['segments'] == 2
    assert said == ['显卡合成中断，改用 3 路重试。', '显卡合成中断，改用 2 路重试。']


def test_a_single_lane_gets_the_older_loop_before_the_film_leaves_the_card(monkeypatch):
    tried, result, _ = attempts(monkeypatch, job(1, static_cuda=dict(count=FILM, workers=1)), [fault()] * 5)
    assert tried == [(1, False), (1, True)] and isinstance(result, RuntimeError)


def test_a_shortage_with_one_lane_also_gets_the_loop_that_needs_less(monkeypatch):
    tried, result, _ = attempts(monkeypatch, job(2, static_cuda=dict(count=FILM, workers=2)), [RuntimeError(SESSIONS)] * 9)
    assert tried == [(2, False), (1, False), (1, True)] and isinstance(result, RuntimeError)


def test_a_session_that_did_not_open_is_a_shortage_whatever_its_words(monkeypatch):
    """PyAV reports a failed open as "Generic error in an external library", without FFmpeg's reason."""
    def opening():
        error = fault(OSError(542398533, 'Generic error in an external library'))
        error.while_opening = True
        return error
    tried, result, _ = attempts(monkeypatch, job(4, static_cuda=dict(count=FILM, workers=4)), [opening(), opening(), opening()])
    assert tried == [(4, False), (3, False), (2, False), (1, False)] and result == 'film'
    tried, result, _ = attempts(monkeypatch, job(4, static_cuda=dict(count=FILM, workers=4)), [opening()] * 9)
    assert tried[-1] == (1, True) and len(tried) == 5 and isinstance(result, OSError)


def test_an_invalid_argument_of_the_driver_is_not_mistaken_for_one_of_ours(monkeypatch):
    av = pytest.importorskip('av')
    error = av.error.ArgumentError(22, 'Invalid argument')
    assert isinstance(error, ValueError)
    tried, result, _ = attempts(monkeypatch, job(4, static_cuda=dict(count=FILM, workers=4)), [fault(error)])
    assert tried == [(4, False), (3, False)] and result == 'film'
    broken = fault(av.error.InvalidDataError(1094995529, 'Invalid data found when processing input'))
    assert attempts(monkeypatch, job(4, static_cuda=dict(count=FILM, workers=4)), [broken])[1] is broken       # the source is damaged


def test_a_broken_card_is_not_tried_for_ever(monkeypatch):
    tried, result, _ = attempts(monkeypatch, job(4, static_cuda=dict(count=FILM, workers=4)), [fault()] * 9)
    assert len(tried) == 3 and 'unknown error' in str(result)


@pytest.mark.parametrize('error', [
    OSError(28, 'No space left on device'), InterruptedError('render cancelled'), parallel.SourceChanged('changed'),
    parallel.NativeSegmentMismatch('headers'), Unsupported('geometry'), ValueError('unexpected NVDEC frame or presentation time'),
    FileNotFoundError(2, 'scene-0001.png'), ExportMediaError('decode', {}, ''), RuntimeError('[h264_nvenc] No capable devices found'),
    DrainTimeout('显卡编码线程')])       # its threads are still using the card
def test_what_another_attempt_cannot_mend_ends_the_export_of_this_route(monkeypatch, error):
    tried, result, said = attempts(monkeypatch, job(4, static_cuda=dict(count=FILM, workers=4)), [fault(error)] * 3)
    assert tried == [(4, False)] and result is error and not said


def test_a_failure_of_the_sound_or_the_join_is_not_blamed_on_the_card(monkeypatch):
    tried, result, _ = attempts(monkeypatch, job(4, static_cuda=dict(count=FILM, workers=4)), [RuntimeError('mix failed')])
    assert tried == [(4, False)] and str(result) == 'mix failed'


def test_cancelling_never_starts_another_attempt(monkeypatch):
    tried, result, _ = attempts(monkeypatch, job(4, static_cuda=dict(count=FILM, workers=4)), [fault(RuntimeError(SESSIONS))], cancelled=lambda: True)
    assert len(tried) == 1 and isinstance(result, RuntimeError)


@pytest.mark.parametrize('context,expected', [
    ({}, [4, 3, 2]),                                                        # its caller has a single-session encode of its own
    (dict(native_windows=dict(windows={(0, 9): 'cut'})), [4, 3, 2, 1]),     # a rough cut has none
    (dict(transition_cuda=dict(count=9)), [4, 3, 2, 1])])
def test_the_other_card_routes_also_give_up_one_lane_at_a_time(monkeypatch, context, expected):
    tried, result, _ = attempts(monkeypatch, job(4, **context), [RuntimeError(SESSIONS)] * 9)
    assert [count for count, _ in tried] == expected and isinstance(result, RuntimeError)


# ---------------------------------------------------------------- the captions of long films
def test_the_pictures_of_a_long_film_are_read_one_by_one(tmp_path):
    import numpy as np
    from PIL import Image
    from twobyteasr.exports.static_caption_stream import PictureFiles
    path = tmp_path / 'one.png'
    Image.new('RGBA', (40, 10), (9, 8, 7, 200)).save(path)
    files = PictureFiles((100, 900, 140, 910))
    assert files.future.done() and files.finish() is None
    place, pixels = files.pixels(Path(path), lambda: False)
    assert place == (100, 900, 40, 10) and pixels.shape == (10, 40, 4) and np.all(pixels == (9, 8, 7, 200))
    with pytest.raises(ValueError):
        PictureFiles((0, 0, 41, 10)).pixels(path, lambda: False)
    with pytest.raises(InterruptedError):
        files.pixels(path, lambda: True)


# ---------------------------------------------------------------- the routes beside the static captions
@pytest.mark.parametrize('answers,expected', [
    (['ok'], 4), (['capacity', 'ok'], 3), (['unavailable', 'ok'], 3), (['unverified'], 1), (['timeout'], 2), (['capacity', 'timeout'], 2), (['capacity'] * 3, 1)])
def test_a_slow_check_of_the_sessions_is_not_taken_for_a_refusal(monkeypatch, tmp_path, answers, expected):
    from twobyteasr.exports import cut_sessions
    answers = iter(answers)
    monkeypatch.setattr(cut_sessions, '_probe', lambda *_: next(answers))
    made = SimpleNamespace(output_path=str(tmp_path / 'film.mp4'), completion_metadata={})
    assert cut_sessions.negotiate('ffmpeg', made, 4, None) == expected


@pytest.mark.parametrize('memory,windows,on_card', [
    (.8, {(0, 60): ('native', {}, {}), (60, 120): ('native', {}, {})}, True),     # one session after another
    (.8, None, False)])
def test_a_rough_cut_with_one_session_stays_on_the_card(monkeypatch, tmp_path, memory, windows, on_card):
    """Leaving opened every cut at once, needed more memory, took longer and came out a shade darker."""
    from twobyteasr.exports import delta_export, studio_render
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings
    source = tmp_path / 'a.mp4'
    source.write_bytes(b'a')
    native = dict(width=1920, height=1080, **({'windows': windows} if windows else {}))
    made = RenderJob(str(source), '', str(tmp_path / 'out.mp4'), RenderSettings(encoder='h264_nvenc', width=1920, height=1080, fps=60.), duration_seconds=2.,
                     export_context=dict(native_windows=native, effects_prepared=True))
    seen = []

    def supported(job, ffmpeg):
        job.export_context['parallel_decision'] = dict(segments=1, free_disk_bytes=10 * GIB, required_bytes=GIB,
                                                       available_memory_bytes=int(memory * GIB), required_memory_bytes=3 * GIB)
        return False

    class Single(Exception):
        pass

    def single(*_, **__):
        raise Single
    monkeypatch.setattr(parallel, 'parallel_native_supported', supported)
    monkeypatch.setattr(parallel, 'render_parallel_native', lambda ffmpeg, job, **_: seen.append(job) or Path(job.output_path))
    monkeypatch.setattr(delta_export, 'plan', lambda *_: None)
    monkeypatch.setattr(studio_render, 'build_render_command', single)
    try:
        studio_render.run_render_job('ffmpeg', made)
    except Exception as error:      # noqa: BLE001 - the ordinary single encode, which this test does not run
        assert not on_card, error
    assert bool(seen) == on_card


def test_transitions_on_the_card_get_one_two_or_three_lanes_instead_of_none():
    from twobyteasr.exports.transition_cuda import lanes_that_fit
    fits = lambda free, memory=16., **load: lanes_that_fit(card(free, **load), int(memory * GIB), 3 * GIB, 0)
    assert [fits(free) for free in (1.9, 2, 3.5, 4.9, 5)] == [0, 1, 2, 2, 3]
    assert [fits(12, memory) for memory in (1.5, 1.7, 2.4, 3)] == [0, 1, 2, 3]
    assert [fits(12, encoder=busy) for busy in (74, 75, 84, 85)] == [2, 2, 2, 1]
    assert fits(12) == 6            # five and six can still be asked for
    values = [fits(12, memory / 50) for memory in range(50, 800)]
    assert all(0 <= b - a <= 1 for a, b in zip(values, values[1:]))


@pytest.mark.parametrize('memory,free,load,expected', [
    (16, 12, {}, 4), (2.4, 12, {}, 2), (2.9, 12, {}, 3), (16, 1.6, {}, 4), (16, 1.2, {}, 3), (16, .8, {}, 2), (16, 12, dict(encoder=70), 2),
    (16, 12, dict(encoder=90), 1), (1.9, 12, {}, 1), (16, .7, {}, 1)])
def test_native_routes_step_down_one_session_at_a_time(monkeypatch, tmp_path, memory, free, load, expected):
    """Below 3 GiB of free main memory, or at 75% encoder load, every native export used to be a single session at once."""
    import psutil
    from twobyteasr.exports.parallel_export_policy import parallel_decision
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings
    source = tmp_path / 'a.mp4'
    source.write_bytes(b'a')
    monkeypatch.setattr(psutil, 'virtual_memory', lambda: SimpleNamespace(available=int(memory * GIB)))
    monkeypatch.setattr(export_acceleration, 'device_observation', lambda: dict(card(free, **load), device='card', driver='1'))
    monkeypatch.setattr(export_acceleration, 'read_history', lambda _: {})
    monkeypatch.setattr(budget.time, 'sleep', lambda _: None)
    made = RenderJob(str(source), '', str(tmp_path / 'out.mp4'), RenderSettings(encoder='h264_nvenc', width=1920, height=1080, fps=60.), duration_seconds=120.,
                     export_context=dict(native_windows=dict(width=1920, height=1080, geometry=False)))
    assert parallel_decision(made, str(source))['segments'] == expected
