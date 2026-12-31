"""The export under little free memory. Every reading is made up: nothing here fills the computer's memory."""
import pytest

from twobyteasr.exports import export_memory as memory, parallel_video_export as parallel, static_caption_cuda as cuda, static_caption_fallback as slow

MIB, GIB = 1 << 20, 1 << 30
HD, UHD = 1920 * 1080, 3840 * 2160
CARD = dict(free_vram_bytes=12 * GIB, encoder_percent=0, decoder_percent=0, gpu_percent=0)


@pytest.mark.parametrize('pixels', [1280 * 720, HD, 2560 * 1440, UHD])
@pytest.mark.parametrize('wanted', [1, 2, 4])
def test_less_free_memory_never_means_more_lanes(pixels, wanted):
    first, more = memory.lane_costs(pixels)
    before = None
    for available in range(0, 6 * GIB, 32 * MIB):
        choice = memory.decide(pixels, wanted, available)
        assert 0 <= choice['lanes'] <= wanted
        if choice['lanes']:
            # What is started fits, and something is left for the rest of the computer.
            assert choice['need'] == first + (choice['lanes'] - 1) * more
            assert available - choice['need'] >= memory.KEEP * choice['lanes']
        else:
            assert choice['step'] == 'none'
        assert before is None or before <= choice['lanes'] <= before + 1      # no step ever skips one
        before = choice['lanes']
    assert before == wanted


def test_every_step_is_reached_while_memory_fills_up():
    steps = []
    for available in range(4 * GIB, 0, -16 * MIB):
        step = memory.decide(HD, 4, available)['step']
        if not steps or steps[-1] != step:
            steps.append(step)
    assert steps == ['lanes', 'fewer', 'none']


def test_what_windows_can_promise_counts_when_it_is_scarcer():
    assert memory.decide(HD, 2, 8 * GIB, commit=600 * MIB)['step'] == 'none'
    assert memory.decide(HD, 2, 600 * MIB, commit=8 * GIB)['step'] == 'none'
    assert memory.decide(HD, 2, 8 * GIB, commit=8 * GIB)['lanes'] == 2


def test_switched_off_the_old_threshold_stands(monkeypatch):
    monkeypatch.setenv(memory.SWITCH, '0')
    assert cuda.capacity(36000, HD, 0, 4, CARD, 5 * GIB // 2) == 3
    with pytest.raises(cuda.Unsupported, match='memory'):
        cuda.capacity(36000, HD, 0, 1, CARD, 5 * GIB // 4)


def test_one_lane_stays_on_the_card_and_protection_remains(monkeypatch):
    monkeypatch.delenv(memory.SWITCH, raising=False)
    assert cuda.capacity(36000, HD, 0, 4, CARD, 5 * GIB // 4) == 1
    assert cuda.capacity(36000, HD, 0, 4, CARD, 8 * GIB) == 4
    with pytest.raises(cuda.Unsupported, match='memory'):
        cuda.capacity(36000, HD, 0, 1, CARD, GIB // 2)
    # The card's own memory is still a separate limit.
    with pytest.raises(cuda.Unsupported, match='memory'):
        cuda.capacity(36000, HD, 0, 1, dict(CARD, free_vram_bytes=GIB // 2), 8 * GIB)


@pytest.mark.parametrize('text,expected', [
    ('[fc#0] Error while filtering: Cannot allocate memory', True), ('Failed to begin frame: 0x8007000e', True),
    ('CUDA_ERROR_OUT_OF_MEMORY: out of memory', True), ('MemoryError', True), ("can't start new thread", True), ('[WinError 1455] 頁面檔太小', True),
    ('No space left on device', False), ('Invalid data found when processing input', False)])
def test_a_failed_allocation_is_recognised(text, expected):
    assert memory.ran_out(RuntimeError(text)) is expected


class Job:
    """As much of an export as the retry looks at."""
    def __init__(self, lanes, static=True):
        from types import SimpleNamespace
        self.settings = SimpleNamespace(width=1920, height=1080, encoder='h264_nvenc')
        self.export_context = dict(parallel_decision=dict(segments=lanes), **({'static_cuda': dict(workers=lanes)} if static else {}))
        self.direct_video_graph, self.completion_metadata = {}, {}


def run_until_it_fits(monkeypatch, lanes, fits, error):
    """Every try with more than ``fits`` lanes runs out. Returns the lanes that were tried."""
    tried, job = [], Job(lanes)

    def segments(ffmpeg, job, **_):
        tried.append(job.export_context['parallel_decision']['segments'])
        if tried[-1] > fits:
            raise error
        return 'film'
    monkeypatch.setattr(parallel, '_render_segments', segments)
    try:
        result = parallel.render_parallel_native('ffmpeg', job)
    except type(error):
        result = None
    return tried, result


@pytest.mark.parametrize('error', [RuntimeError('Cannot allocate memory'), MemoryError(), OSError('[WinError 1455] the paging file is too small')])
def test_running_out_on_the_way_takes_one_lane_fewer(monkeypatch, error):
    monkeypatch.delenv(memory.SWITCH, raising=False)
    assert run_until_it_fits(monkeypatch, 4, 2, error) == ([4, 3, 2], 'film')
    # One lane that does not fit is not tried for ever.
    assert run_until_it_fits(monkeypatch, 2, 0, error) == ([2, 1], None)
    monkeypatch.setenv(memory.SWITCH, '0')
    assert run_until_it_fits(monkeypatch, 4, 2, error) == ([4], None)


@pytest.mark.parametrize('error', [OSError('No space left on device'), InterruptedError('render cancelled'), RuntimeError('Invalid data: out of memory')])
def test_other_failures_are_not_tried_again(monkeypatch, error):
    monkeypatch.delenv(memory.SWITCH, raising=False)
    assert run_until_it_fits(monkeypatch, 4, 2, error) == ([4], None)


# ---------------------------------------------------------------- the processor's route in batches
def test_the_slow_route_opens_everything_while_it_fits_and_batches_after_that():
    assert memory.open_at_once(HD, 64, 16 * GIB) == 64
    assert memory.open_at_once(HD, 64, 2 * GIB) == memory.BATCH
    # Few cuts are never split: it would not save anything.
    assert memory.open_at_once(HD, memory.BATCH, 0) == memory.BATCH
    assert memory.open_at_once(HD, 3, 0) == 3
    for cuts in (9, 32, 200):
        opened = [memory.open_at_once(HD, cuts, free * MIB) for free in range(0, 16000, 100)]
        assert opened == sorted(opened)


@pytest.mark.parametrize('firsts,count,expected', [
    ([0, 10, 20, 30, 40], 50, [(0, 20), (20, 40), (40, 50)]),
    ([5, 10, 20], 50, [(0, 20), (20, 50)]),          # black before the first cut belongs to the first batch
    ([0, 10], 50, [(0, 50)]),
    ([0, 10, 50], 50, [(0, 50)])])
def test_batches_cover_every_frame_once(firsts, count, expected):
    assert memory.batches(firsts, count, 2) == expected


@pytest.fixture
def many_cuts(tmp_path, monkeypatch):
    """An export of 20 cuts on the processor's route, up to the moment at which its ranges are encoded."""
    import psutil
    from fractions import Fraction
    from types import SimpleNamespace
    clips = [dict(asset_id='a', id=f'c{n}', timeline_in_ms=n * 1000, timeline_out_ms=(n + 1) * 1000, source_in_ms=5000 + n * 1000, source_out_ms=6000 + n * 1000) for n in range(20)]
    settings = parallel_settings(audio_codec='aac')
    from twobyteasr.exports.studio_render import RenderJob
    job = RenderJob(media_path='film.mp4', ass_path='', output_path=str(tmp_path / 'out.mp4'), settings=settings, start_seconds=0., duration_seconds=20.,
                    direct_video_graph=dict(video_tracks=[dict(id='V1', clips=clips)], audio_mix=[], fps=60, width=1920, height=1080, media_pool=[dict(asset_id='a', canonical_source='film.mp4')]))
    monkeypatch.setattr(slow, 'cfr_source', lambda path, stamp, fps: (stamp, Fraction(100)))
    monkeypatch.setattr(slow.shutil, 'disk_usage', lambda path: SimpleNamespace(free=100 * GIB))
    seen = {}

    def run(free):
        monkeypatch.setattr(psutil, 'virtual_memory', lambda: SimpleNamespace(available=free))
        seen.clear()
        monkeypatch.setattr(parallel, 'render_parallel_native', lambda ffmpeg, ready, **_: seen.update(ready.export_context) or 'film')
        result = slow.attempt(job, 'ffmpeg', dict(), '', None, None, None)
        return result, seen.get('_batched_ranges'), job.completion_metadata.get('parallel_segments')
    return run


def parallel_settings(**change):
    from twobyteasr.exports.studio_render import RenderSettings
    return RenderSettings(width=1920, height=1080, fps=60, encoder='h264_nvenc', preset='p4', **change)


def test_short_memory_draws_a_long_film_in_batches(many_cuts, monkeypatch):
    monkeypatch.delenv(memory.SWITCH, raising=False)
    assert many_cuts(900 * MIB) == ('film', [(0, 480), (480, 960), (960, 1200)], 1)
    assert many_cuts(16 * GIB)[1] is None
    monkeypatch.setenv(memory.SWITCH, '0')
    assert many_cuts(900 * MIB)[:2] == (None, None)
