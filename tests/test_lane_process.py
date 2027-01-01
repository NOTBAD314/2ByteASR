"""Two processes for the export speed 极速: who gets them, what comes back, and what happens when one of them fails.

Most tests start a real second process but give it lanes without a card. The last ones use the card and compare files byte for byte.
"""
from concurrent.futures import Future
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import pytest

from twobyteasr.exports import lane_budget, lane_process, static_caption_lanes as lanes
from twobyteasr.exports.studio_render import RenderSettings

GIB = 1024**3
HD = 1920*1080
COUNT = 400


def settings(**change):
    return RenderSettings(**dict(dict(width=1920, height=1080, fps=60., encoder='h264_nvenc', preset='p2'), **change))


# ------------------------------------------------------------------ who gets two
@pytest.mark.parametrize('change,lanes_,card,memory,expected', [
    ({}, 4, 12, 8, 2), ({}, 3, 12, 8, 2), (dict(encoder='hevc_nvenc'), 4, 12, 8, 2),
    (dict(preset='p4'), 4, 12, 8, 1), (dict(preset='p3'), 4, 12, 8, 1), (dict(preset='p1'), 4, 12, 8, 1), (dict(encoder='libx264'), 4, 12, 8, 1),
    ({}, 2, 12, 8, 1), ({}, 1, 12, 8, 1), ({}, 4, 2, 8, 1), ({}, 4, 12, 1.8, 1)])
def test_only_this_speed_with_enough_lanes_and_room_gets_two(change, lanes_, card, memory, expected, monkeypatch):
    monkeypatch.delenv(lane_process.SWITCH, raising=False)
    assert lane_process.count(settings(**change), lanes_, HD, 0, int(card*GIB), int(memory*GIB)) == expected
    monkeypatch.setenv(lane_process.SWITCH, '0')
    assert lane_process.count(settings(**change), lanes_, HD, 0, int(card*GIB), int(memory*GIB)) == 1


def test_the_same_lanes_need_more_of_the_card_in_two_processes():
    free = next(size for size in range(GIB, 8*GIB, 16*1024**2) if lane_budget.own_contexts(4, HD, 0, size))
    assert not lane_budget.second_process(4, HD, 0, free)
    assert lane_budget.second_process(4, HD, 0, free+lane_budget.CARD_PROCESS)


@pytest.mark.parametrize('change,count,expected', [
    ({}, 4, 2), ({}, 3, 2), ({}, 2, 2), (dict(processes=1), 4, 4), (dict(one_process=True), 4, 4), (dict(overlays=['shape']), 4, 4)])
def test_the_program_keeps_the_first_half(change, count, expected):
    assert lane_process.kept(dict(dict(processes=2), **change), count) == expected


# ------------------------------------------------------------------ a real second process, without a card
def _lanes_without_a_card(spec, job, captions, bounds, files, lane_type=None, *, cancelled=None, progress=None, counter=None, dump=None):
    """What both processes run here. ``kernels`` names what goes wrong in the helper."""
    from twobyteasr.exports.export_run_log import note_export
    away = os.environ.get('TWOBYTEASR_PROCESS_ROLE') == 'export-lanes'
    how = spec['kernels'][0] if away else ''
    note_export('lanes', dict(first=bounds[0][0], settings=job.settings.preset))
    if how == 'dies':
        os._exit(77)
    if how == 'shortage':
        error = RuntimeError('OpenEncodeSessionEx failed: out of memory (10)')
        error.while_opening, error.errno = True, 12
        raise error
    counter, cancelled = counter or lanes._Progress(spec['count'], progress, static=True), cancelled or bool
    for (first, last), file in zip(bounds, files):
        seen = []
        for index in range(first, last):
            if cancelled():
                raise InterruptedError('render cancelled')
            seen += [str(index)]
            if captions.get('stream') and index % 50 == 0:
                seen += [str(captions['stream'].pixels((index//50,), cancelled))]
            counter.add()
        Path(file).write_text('\n'.join(seen), encoding='utf8')
        while how == 'hangs' and not cancelled():
            time.sleep(.01)
    return dict(lanes=len(bounds), contexts=len(bounds), independent=True, start_seconds=.1, frames_seconds=1., encode_seconds=2.)


def _serve(pipe, stop):
    lanes.lanes_here = _lanes_without_a_card
    from twobyteasr.exports import static_caption_stream
    static_caption_stream.composite = lambda layers: layers
    lane_process._serve(pipe, stop)


@pytest.fixture
def export(monkeypatch, tmp_path):
    """Runs a film of 400 pictures in four lanes. Nothing of the second process may be left when it returns, however it does."""
    from twobyteasr.exports import static_caption_stream
    made, notes, told = [], [], []
    real = lane_process.Helper

    class Kept(real):
        def __init__(self, *args):
            super().__init__(*args)
            made.append(self)
    monkeypatch.setattr(lane_process, 'Helper', Kept)
    monkeypatch.setattr(lane_process.Helper, '__init__', Kept.__init__)
    monkeypatch.setattr(lane_process, '_serve', _serve)
    monkeypatch.setattr(lanes, 'lanes_here', _lanes_without_a_card)
    monkeypatch.setattr(static_caption_stream, 'composite', lambda layers: layers)
    monkeypatch.setattr('twobyteasr.exports.export_run_log.note_export', lambda event, payload: notes.append((event, payload)))
    before = set(threading.enumerate())

    def run(how='', captions=None, cancelled=None, **change):
        spec = dict(dict(count=COUNT, rate=60, kernels=(how,), processes=2, left_to_qt=[], workers=4), **change)
        files = [tmp_path/f'{i}.mp4' for i in range(4)]
        job = SimpleNamespace(settings=settings(), completion_metadata={})
        stats = lanes.pump_frames(spec, job, captions or dict(spans=[], bounds=(0, 0, 64, 64)), None, tmp_path, lanes=4, segment_files=files,
                                  cancelled=cancelled, progress=lambda payload: told.append(int(payload['frame'])))
        return stats, [file.read_text(encoding='utf8').split('\n') for file in files]
    yield SimpleNamespace(run=run, made=made, notes=notes, told=told)
    for helper in made:
        assert helper.process.exitcode is not None
    assert not [thread for thread in threading.enumerate() if thread not in before and thread.name.startswith('export-lanes')]


def every_picture(parts):
    return [int(row) for part in parts for row in part if row.isdigit()] == list(range(COUNT))


def test_both_halves_arrive_and_are_counted_once(export):
    stats, parts = export.run()
    assert every_picture(parts) and len(export.made) == 1
    assert (stats['lanes'], stats['contexts'], stats['processes'], stats['encode_seconds']) == (4, 4, 2, 4.)
    assert export.told[-1] == COUNT and export.told == sorted(export.told)
    assert ('lanes', dict(first=200, settings='p2', process='helper')) in export.notes


def test_another_speed_never_starts_a_process(export):
    stats, parts = export.run(processes=1)
    assert every_picture(parts) and not export.made and 'processes' not in stats


@pytest.mark.parametrize('painting', ['slow', 'done'])
def test_caption_pictures_reach_both_halves(export, painting):
    from twobyteasr.exports.static_caption_stream import CaptionStream
    layers = [None if number == 6 else dict(path=Path(f'{number}.png'), bounds=(number, 0, 9, 9), owner=threading.Lock()) for number in range(8)]
    stream = CaptionStream((), 1, 0, 64, 64, None)
    stream.future = Future()

    def paint():
        for number in (4, 0, 2, 6, 1, 3, 5, 7):
            if painting == 'slow':
                time.sleep(.1)
            stream.publish(number, layers[number])
        stream.future.set_result(None)
    painter = threading.Thread(target=paint)
    painter.start()
    if painting == 'done':
        painter.join()
    _stats, parts = export.run(captions=dict(spans=[], bounds=(0, 0, 64, 64), stream=stream))
    painter.join()
    assert every_picture(parts)
    for number in range(8):
        row = next(rows for rows in parts if str(number*50) in rows)
        drawn = row[row.index(str(number*50))+1]
        assert (drawn == '[]') if number == 6 else f"'{number}.png'" in drawn and f'({number}, 0, 9, 9)' in drawn


def test_a_caption_that_cannot_be_drawn_is_reported_as_itself(export):
    from twobyteasr.exports.static_caption_stream import CaptionStream
    stream = CaptionStream((), 1, 0, 64, 64, None)
    stream.future = Future()
    for number in range(4):
        stream.publish(number, None)        # the program's lanes have theirs
    stream.future.set_exception(ValueError('missing glyph'))
    with pytest.raises(ValueError, match='missing glyph'):
        export.run(captions=dict(spans=[], bounds=(0, 0, 64, 64), stream=stream))


def test_a_process_that_dies_costs_time_and_nothing_else(export):
    stats, parts = export.run('dies')
    assert every_picture(parts) and 'processes' not in stats and len(export.made) == 1
    assert [payload['error'] for event, payload in export.notes if event == 'export_helper_lost'] == ['the helper process ended with 77']


def test_a_process_that_does_not_start_costs_nothing(export, monkeypatch):
    import multiprocessing.context

    def refuse(self):
        raise OSError(1455, 'the paging file is too small')
    monkeypatch.setattr(multiprocessing.context.SpawnProcess, 'start', refuse)
    stats, parts = export.run()
    assert every_picture(parts) and 'processes' not in stats
    assert [event for event, _payload in export.notes if event == 'export_helper_lost']


def test_a_shortage_over_there_is_told_like_one_over_here(export):
    """The export then tries again with one lane fewer, and in one process."""
    from twobyteasr.exports.parallel_video_export import lane_step, opening_failure
    spec = dict(count=COUNT)
    with pytest.raises(RuntimeError, match='OpenEncodeSessionEx') as caught:
        export.run('shortage')
    caught.value.from_card_lanes = True
    assert caught.value.while_opening and caught.value.errno == 12
    assert opening_failure(caught.value) and lane_step(caught.value, 4, spec, 0) == (3, False)


def test_after_any_failure_there_is_one_process(export, tmp_path):
    spec = dict(count=COUNT, rate=60, kernels=('shortage',), processes=2, left_to_qt=[])
    job = SimpleNamespace(settings=settings(), completion_metadata={})
    for count in (4, 3):
        files = [tmp_path/f'{count}-{i}.mp4' for i in range(count)]
        try:
            lanes.pump_frames(spec, job, dict(spans=[], bounds=(0, 0, 64, 64)), None, tmp_path, lanes=count, segment_files=files)
        except RuntimeError:
            assert count == 4
    assert len(export.made) == 1 and all(file.exists() for file in files)


@pytest.mark.parametrize('how', ['', 'hangs'])
def test_a_cancel_stops_both(export, how):
    began = time.monotonic()
    with pytest.raises(InterruptedError):
        export.run(how, cancelled=lambda: bool(export.told) and time.monotonic() > began+1.5, count=COUNT if how else 40_000_000)
    assert time.monotonic() < began+lane_process.STOP_SECONDS+5


def test_an_error_that_cannot_travel_arrives_as_its_words():
    class Odd(Exception):
        def __init__(self, one, two):
            super().__init__(f'{one} {two}')
            self.errno, self.evidence = -22, dict(category='card')
    error = lane_process._error(*lane_process._packed(Odd('bad', 'session')))
    assert str(error) == 'Odd: bad session' and error.errno == -22 and error.evidence == dict(category='card')
    from twobyteasr.exports.cuda_drain import DrainTimeout
    try:
        hung = DrainTimeout('hung')
    except TypeError:
        hung = DrainTimeout.__new__(DrainTimeout)
    assert isinstance(lane_process._error(*lane_process._packed(hung)), lane_process.Lost)


PROGRAM = '''
import os, sys, threading, time
from types import SimpleNamespace
sys.path.insert(0, {root!r})
from tests import test_lane_process as t
from twobyteasr.exports import lane_process, static_caption_lanes as lanes
if __name__ == '__main__':
    lane_process._serve, lanes.lanes_here = t._serve, t._lanes_without_a_card
    real = lane_process.Helper.__init__
    def init(self, *args):
        real(self, *args)
        print(self.process.pid, flush=True)
    lane_process.Helper.__init__ = init
    spec = dict(count=40_000_000, rate=60, kernels=('',), processes=2, left_to_qt=[])
    job = SimpleNamespace(settings=t.settings(), completion_metadata={{}})
    began = time.monotonic()
    from pathlib import Path
    lanes.pump_frames(spec, job, dict(spans=[], bounds=(0, 0, 64, 64)), None, Path('.'), lanes=4, segment_files=[Path(f'{{i}}.mp4') for i in range(4)],
                      progress=lambda payload: time.monotonic() > began+3 and os._exit(5))
'''


@pytest.mark.skipif(os.name != 'nt', reason='asks Windows for the process')
def test_the_end_of_the_program_ends_the_other_process(tmp_path):
    import ctypes
    script = tmp_path/'program.py'
    script.write_text(PROGRAM.format(root=str(Path(__file__).parents[1])), encoding='utf8')
    program = subprocess.Popen([sys.executable, '-X', 'utf8', str(script)], cwd=tmp_path, stdout=subprocess.PIPE, text=True)
    lines = iter(program.stdout.readline, '')
    pid = next(int(line) for line in lines if line.strip().isdigit())
    kernel = ctypes.windll.kernel32
    kernel.OpenProcess.restype = ctypes.c_void_p
    kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = kernel.OpenProcess(0x00100000, False, pid)         # SYNCHRONIZE
    try:
        assert program.wait(60) == 5
        assert not handle or kernel.WaitForSingleObject(handle, 10_000) == 0
    finally:
        if handle:
            kernel.CloseHandle(handle)
        program.stdout.close()


# ------------------------------------------------------------------ the card
W, H = 640, 360


@pytest.fixture(scope='module')
def film(tmp_path_factory):
    import shutil
    from twobyteasr.exports.cuda_driver import Driver
    from twobyteasr.exports.export_media import probe_media
    from twobyteasr.system.platform_media import ffmpeg_tool
    ffmpeg = Path(ffmpeg_tool())
    if os.name != 'nt' or not shutil.which(ffmpeg):
        pytest.skip('the card route is built for Windows and needs an ffmpeg')
    try:
        Driver.shared()
    except Exception as error:      # noqa: BLE001 - no NVIDIA driver here
        pytest.skip(f'no CUDA driver: {error}')
    path = tmp_path_factory.mktemp('film')/'film.mp4'
    subprocess.run([str(ffmpeg), '-v', 'error', '-f', 'lavfi', '-i', f"testsrc2=s={W}x{H}:r=60:d=12,hue=h='7*n'", '-an', '-c:v', 'libx264', '-preset', 'veryfast',
                    '-g', '90', '-colorspace', 'bt709', '-color_primaries', 'bt709', '-color_trc', 'bt709', '-color_range', 'tv',
                    '-x264-params', 'colorprim=bt709:transfer=bt709:colormatrix=bt709', '-pix_fmt', 'yuv420p', str(path)], check=True, timeout=120)
    return probe_media(ffmpeg, str(path))


def segments(film, folder, processes, monkeypatch, *, encoder='h264_nvenc', streamed=False, unproven=False):
    """The four segments of a film with zooms, turns, cuts that Qt paints and captions, as bytes, and the counters."""
    from tests import test_static_caption_zoom as zooms
    from twobyteasr.exports import static_caption_cuda as cuda
    from twobyteasr.exports.studio_render import RenderJob
    folder.mkdir()
    monkeypatch.setenv('TWOBYTEASR_STATIC_ZOOM', '0' if unproven else '1')
    job = RenderJob(film.path, '', str(folder/'out.mp4'), settings(width=W, height=H, quality_mode='cq', quality=20, codec='hevc' if 'hevc' in encoder else 'h264',
                    encoder=encoder, audio_codec='none'), duration_seconds=zooms.COUNT/60)
    spec = dict(zooms.spec_for(film, folder), processes=processes)
    if streamed:
        from twobyteasr.exports.static_caption_stream import CaptionStream
        spans, bounds = spec['sparse']['spans'], spec['sparse']['bounds']
        stream = CaptionStream((), 1, 0, W, H, None)
        stream.rows, stream.future = spans, Future()
        spec['sparse'] = dict(spans=[(first, last, (number,)) for number, (first, last, _path) in enumerate(spans)], scenes=len(spans),
                              bounds=(0, 0, W, H), sparse=True, stream=stream)

        def paint():
            for number, (_first, _last, path) in enumerate(spans):
                time.sleep(.01)
                stream.publish(number, dict(path=path, bounds=bounds))
            stream.future.set_result(None)
        threading.Thread(target=paint).start()
    files = [folder/f'{i}.mp4' for i in range(4)]
    stats = cuda.encode(job, spec, files, None, None)
    return [file.read_bytes() for file in files], stats, job


@pytest.mark.parametrize('change', [{}, dict(encoder='hevc_nvenc'), dict(streamed=True), dict(unproven=True)])
def test_two_processes_write_the_same_files_as_one(film, tmp_path, monkeypatch, change):
    one, first, job_one = segments(film, tmp_path/'one', 1, monkeypatch, **change)
    two, second, job_two = segments(film, tmp_path/'two', 2, monkeypatch, **change)
    assert 'processes' not in first and second['processes'] == 2 and second['lanes'] == first['lanes'] == 4
    assert [len(part) for part in one] == [len(part) for part in two] and one == two
    assert job_one.completion_metadata.get('caption_route') == job_two.completion_metadata.get('caption_route')
