"""Every way out of an export gives back what the export took, without waiting for Python's collector.

The program keeps automatic collection off, so these tests do too: a thing still alive when the call returns is a leak here.
"""
from contextlib import contextmanager
import ctypes
import gc
import json
import queue
from types import SimpleNamespace
import weakref

import pytest

from twobyteasr.exports import cuda_drain, cuda_driver, cuda_effect_route as route, export_scratch, static_caption_cuda
from twobyteasr.exports.export_resources import let_go
from twobyteasr.exports.export_validation import record_completion
from twobyteasr.exports.studio_render import RenderJob, RenderSettings


class Encoder:
    pass


@pytest.fixture(autouse=True)
def no_collector():
    gc.collect()
    gc.disable()
    yield
    gc.enable()


# ---- the error an export ends with -------------------------------------------------------------------------------------------------------

def test_a_kept_error_and_its_causes_let_go_of_what_they_passed_through():
    seen = []

    def inner():
        encoder = Encoder()
        seen.append(weakref.ref(encoder))
        raise OSError(28, 'No space left on device')

    def outer():
        encoder = Encoder()
        seen.append(weakref.ref(encoder))
        try:
            inner()
        except OSError as error:
            raise RuntimeError('the export stopped') from error
    try:
        outer()
    except RuntimeError as error:
        kept = error
    assert [ref() is not None for ref in seen] == [True, True]
    let_go(kept, None)
    assert [ref() for ref in seen] == [None, None]
    assert isinstance(kept.__cause__, OSError) and kept.__traceback__ is not None


def test_an_error_that_leads_back_to_itself_is_walked_once():
    first, second = RuntimeError('a'), RuntimeError('b')
    first.__context__, second.__context__ = second, first
    let_go(first)


@pytest.mark.parametrize('error', [RuntimeError('the encoder stopped'), InterruptedError('cancelled')], ids=['failed', 'cancelled'])
def test_the_window_can_keep_the_error_of_an_export_without_keeping_its_encoder(tmp_path, monkeypatch, error):
    monkeypatch.setenv('TWOBYTEASR_TEST_ROOT', str(tmp_path / 'tests'))
    seen = []

    @record_completion
    def run(ffmpeg, job, **options):
        encoder = Encoder()
        seen.append(weakref.ref(encoder))
        raise error
    job = RenderJob('source.mp4', '', str(tmp_path / 'film.mp4'), RenderSettings(encoder='h264_nvenc'), start_seconds=0., duration_seconds=1.)
    with pytest.raises(type(error)) as kept:
        run('ffmpeg', job)
    assert kept.value is error
    assert seen[0]() is None


# ---- pictures lent to the encoder --------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize('taken', [0, 1, 2])
def test_a_refused_picture_comes_back_once(monkeypatch, taken):
    """FFmpeg renames each sheet it accepts and later calls its deleter; what it did not accept is ours to return."""
    import av
    back = []
    rename = ctypes.pythonapi.PyCapsule_SetName
    rename.argtypes = [ctypes.py_object, ctypes.c_char_p]

    def refuse(sheets, **options):
        for sheet in sheets[:taken]:
            pointer = ctypes.pythonapi.PyCapsule_GetPointer
            pointer.argtypes, pointer.restype = [ctypes.py_object, ctypes.c_char_p], ctypes.c_void_p
            address = pointer(sheet, b'dltensor')
            rename(sheet, b'used_dltensor')
            cuda_driver._returned(ctypes.cast(address, ctypes.POINTER(cuda_driver._DLManagedTensor)))
        raise MemoryError('no surface left')
    monkeypatch.setattr(av, 'VideoFrame', SimpleNamespace(from_dlpack=refuse))
    before = cuda_driver.lent_count()
    with pytest.raises(MemoryError):
        cuda_driver.lend_picture(4096, 64, 32, 64, lambda: back.append('back'), None)
    assert back == ['back'] and cuda_driver.lent_count() == before


# ---- a lane ------------------------------------------------------------------------------------------------------------------------------

class Card:
    """The driver's part a lane uses. ``broken`` names the calls that fail."""

    def __init__(self, broken=()):
        self.broken, self.streams, self.done = set(broken), 0, []

    def _step(self, name):
        self.done.append(name)
        if name in self.broken:
            raise cuda_driver.CudaUnavailable(name)

    def stream(self):
        self.streams += 1
        return self.streams

    def destroy_stream(self, stream):
        self._step('destroy_stream')
        self.streams -= bool(stream)

    def synchronize(self, stream=None):
        self._step('synchronize')


def _pump(card, room):
    def alloc(size):
        room[0] -= 1
        if room[0] < 0:
            raise MemoryError('CUDA_ERROR_OUT_OF_MEMORY')
        return 4096
    return SimpleNamespace(spec=dict(width=16, height=8, masks=[], overlays=[]), pitch=16, driver=card, buffers=SimpleNamespace(alloc=alloc),
                           edits=[])


@pytest.mark.parametrize('room', range(5))
def test_a_lane_that_finds_no_room_leaves_no_stream(room):
    card = Card()
    try:
        route.Lane(_pump(card, [room]), 0, 10)
    except MemoryError:
        assert card.streams == 0
    else:
        assert room == 4 and card.streams == 1


@pytest.mark.parametrize('kind', [route.Lane, static_caption_cuda.StaticLane], ids=['effects', 'captions'])
@pytest.mark.parametrize('broken', [(), ('synchronize',), ('decoder',), ('synchronize', 'decoder', 'destroy_stream')], ids=lambda b: '+'.join(b) or 'nothing')
def test_every_step_of_closing_is_taken_when_one_fails(kind, broken):
    card = Card(broken)
    lane = kind(_pump(card, [99]), 0, 10)
    decoder = SimpleNamespace(close=lambda: card._step('decoder'))
    lane.decoder = lane.active_decoder = decoder
    lane.calls, lane.prepared = {}, object()
    lane.overlays = [SimpleNamespace(lane=lane)]
    lane.ready.put((0, 4096))
    lane.failure.append(RuntimeError('this lane broke'))
    try:
        lane.close()
    except cuda_driver.CudaUnavailable as error:
        assert broken
        let_go(error)       # ``ExitStack`` and the error it raises hold each other; the end of every export does this
    else:
        assert not broken
    assert {'synchronize', 'decoder', 'destroy_stream'} <= set(card.done)
    assert card.done.index('synchronize') < card.done.index('decoder') < card.done.index('destroy_stream')
    assert not lane.failure and not lane.overlays and lane.decoder is None and lane.calls is None and lane.ready.empty()
    alive = weakref.ref(lane)
    del lane
    assert alive() is None


def test_the_lanes_go_before_the_memory_they_use_and_a_kept_picture_is_reported(monkeypatch):
    notes, steps = [], []
    monkeypatch.setattr('twobyteasr.exports.export_run_log.note_export', lambda name, detail: notes.append((name, detail)))
    lanes = [SimpleNamespace(worker=None, lent=n, close=lambda n=n: steps.append(n)) for n in (0, 2)]
    cuda_drain.release(SimpleNamespace(close=lambda: steps.append('memory')), lanes)
    assert steps == [0, 2, 'memory'] and notes == [('card_pictures_left', dict(before=2, after=2))]


# ---- the card's decoder ------------------------------------------------------------------------------------------------------------------

class Box:
    start_time = 0

    def __init__(self, broken=False):
        self.closed, self.broken = 0, broken
        stream = Encoder()
        stream.codec_context, stream.time_base = SimpleNamespace(), 1
        self.streams = SimpleNamespace(video=[stream])

    def seek(self, *_, **__):
        if self.broken:
            raise OSError('unreadable')

    def decode(self, _):
        return iter(())

    def close(self):
        self.closed += 1


@pytest.mark.parametrize('broken', [False, True], ids=['read', 'unreadable'])
def test_the_card_decoder_closes_its_file_and_forgets_its_stream(monkeypatch, broken):
    import av
    from fractions import Fraction
    box = Box(broken)
    stream = weakref.ref(box.streams.video[0])
    monkeypatch.setattr(av, 'open', lambda *a, **k: box)
    if broken:
        with pytest.raises(OSError) as kept:
            route._Decoder('film.mp4', Fraction(0), lambda: False)
        let_go(kept.value)
    else:
        decoder = route._Decoder('film.mp4', Fraction(0), lambda: False)
        decoder.close()
        assert decoder.stream is None and decoder.container is None and not decoder.thread.is_alive()
    assert box.closed == 1
    box.streams = None
    assert stream() is None


# ---- folders beside the film -------------------------------------------------------------------------------------------------------------

@contextmanager
def _notes(monkeypatch, folder):
    folder.mkdir()
    monkeypatch.setattr(export_scratch, '_notes', lambda: folder)
    yield folder


def test_a_folder_of_an_export_is_on_record_until_it_is_gone(tmp_path, monkeypatch):
    with _notes(monkeypatch, tmp_path / 'notes') as notes:
        with pytest.raises(RuntimeError):
            with export_scratch.scratch_folder('.parallel-video-', tmp_path) as folder:
                # parallel_video_export gives roughcut_windows a private folder per segment.
                from pathlib import Path
                from tempfile import mkdtemp
                private = Path(mkdtemp(dir=folder))
                (private / 'cuts.ffconcat').write_bytes(b'ffconcat version 1.0\n')
                record, = notes.glob('*.json')
                assert json.loads(record.read_text(encoding='utf-8'))['pid']
                raise RuntimeError('the export stopped')
        assert not folder.exists() and not list(notes.glob('*.json'))


def test_a_file_held_for_a_moment_does_not_leave_the_folder_behind(tmp_path, monkeypatch):
    real, tries = export_scratch._remove_owned, []

    def held(*args):
        tries.append(args)
        if len(tries) < 3:
            raise PermissionError(13, 'in use')
        return real(*args)
    monkeypatch.setattr(export_scratch, '_remove_owned', held)
    monkeypatch.setattr(export_scratch.time, 'sleep', lambda _: None)
    with _notes(monkeypatch, tmp_path / 'notes') as notes:
        with export_scratch.scratch_folder('.cuda-effects-', tmp_path) as folder:
            pass
        assert len(tries) == 3 and not folder.exists() and not list(notes.glob('*.json'))


def test_no_export_makes_a_folder_beside_the_film_that_nobody_records():
    """A program that is killed cannot clean up. Only folders on record are removed at the next start."""
    from pathlib import Path
    import re
    import twobyteasr
    root, loose = Path(twobyteasr.__file__).parent, []
    for area in ('exports', 'rendering'):
        for path in (root / area).glob('*.py'):
            text = path.read_text(encoding='utf-8')
            for made in re.finditer(r'TemporaryDirectory\(([^)]*)\)?', text):
                if re.search(r"prefix\s*=\s*['\"]\.?(cuda|parallel|static|gpu|native|export|studio-fast|2byteasr-(audio-'|advanced))", made[1]) and 'dir=' in made[1]:
                    loose.append(f'{path.name}: {made[0]}')
    assert not loose


# ------------------------------------------------------------------ programs of ours that do not go, folders that look like links
class _Stubborn:
    """A program that hangs in the disk: killed, and still there."""
    pid, returncode = 4, None

    def __init__(self, stdout=b''):
        import io
        self.stdout, self.stderr, self.killed = io.BytesIO(stdout), io.BytesIO(), 0

    def poll(self):
        return None

    def kill(self):
        self.killed += 1

    def wait(self, timeout=None):
        import subprocess
        raise subprocess.TimeoutExpired('ffmpeg', timeout)


def test_a_program_that_will_not_go_does_not_hide_the_cancel(monkeypatch):
    from twobyteasr.exports import audio_delivery
    stubborn, asked = _Stubborn(), []
    monkeypatch.setattr(audio_delivery, 'popen_hidden_subprocess', lambda *a, **k: stubborn)

    def cancelled():
        asked.append(1)
        return len(asked) > 1
    with pytest.raises(InterruptedError):
        audio_delivery.run_audio_process(['ffmpeg'], cancelled=cancelled)
    assert stubborn.killed and stubborn.stdout.closed and stubborn.stderr.closed


def test_drawn_captions_end_their_program_and_keep_the_first_error():
    from twobyteasr.exports.gpu_caption_layers import drawn_pictures
    stubborn = _Stubborn(b'abcdef')
    drawn = drawn_pictures(stubborn, 3, 3, None)
    assert [next(drawn), next(drawn)] == [b'abc', b'def']
    with pytest.raises(OSError, match='libass stopped'):
        next(drawn)
    assert stubborn.killed and stubborn.stdout.closed


def test_a_cancel_reaches_captions_that_are_still_being_drawn():
    import sys
    import time
    from twobyteasr.exports.gpu_caption_layers import drawn_pictures
    from twobyteasr.system.processes import popen_hidden_subprocess
    import subprocess
    silent = popen_hidden_subprocess([sys.executable, '-c', 'import time; time.sleep(30)'], purpose='test', stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    began = time.monotonic()
    with pytest.raises(InterruptedError):
        next(drawn_pictures(silent, 8, 1, lambda: time.monotonic() - began > .5))
    assert time.monotonic() - began < 10 and silent.poll() is not None


def test_a_folder_a_sync_program_has_marked_is_still_removed(tmp_path, monkeypatch):
    """OneDrive gives its folders the reparse mark of a link; gigabytes of pieces stayed."""
    from types import SimpleNamespace
    folder = tmp_path / '.cuda-effects-x'
    folder.mkdir()
    (folder / 'cuda-lane-1.nut').write_bytes(b'x')
    info = folder.lstat()
    real = type(folder).lstat

    def marked(self):
        found = real(self)
        return SimpleNamespace(st_dev=found.st_dev, st_ino=found.st_ino, st_mode=found.st_mode, st_file_attributes=0x410) if self == folder else found
    monkeypatch.setattr(type(folder), 'lstat', marked)
    assert export_scratch._remove_owned(folder, '.cuda-effects-', [info.st_dev, info.st_ino])
    assert not folder.exists()


def test_no_room_for_the_sound_mix_is_a_disk_error(tmp_path, monkeypatch):
    """It kept the card out for ten minutes although the card had done nothing wrong."""
    from types import SimpleNamespace
    from twobyteasr.exports import audio_batches
    monkeypatch.setattr(audio_batches, 'mix_layout', lambda *a, **k: 'stereo')
    monkeypatch.setattr(audio_batches, 'shutil', SimpleNamespace(disk_usage=lambda _: SimpleNamespace(free=1)))
    job = SimpleNamespace(start_seconds=0, duration_seconds=8, settings=None)
    with pytest.raises(OSError) as met:
        audio_batches.grouped_layers('ffmpeg', job, [dict(timeline_in_ms=0, timeline_out_ms=1000, source_path='a.wav')], tmp_path)
    assert met.value.errno in route.DISK and 'Errno' not in str(met.value)


def test_a_lane_that_was_never_made_whole_goes_at_once(monkeypatch):
    """Its shape layers name the lane and the lane named them: the pair stayed until Python collected."""
    import gc
    import weakref
    from types import SimpleNamespace
    from twobyteasr.exports import cuda_shape_layers
    made = []

    class Overlay:
        def __init__(self, lane, clip):
            self.lane = lane
            made.append(weakref.ref(lane))
    monkeypatch.setattr(cuda_shape_layers, 'Overlay', Overlay)

    def full(size):
        raise cuda_driver.CudaUnavailable('cuMemAlloc: CUDA_ERROR_OUT_OF_MEMORY')
    pump = SimpleNamespace(spec=dict(width=16, height=8, overlays=[{}, {}]), driver=SimpleNamespace(stream=lambda: 1), buffers=SimpleNamespace(alloc=full))
    collecting = gc.isenabled()
    gc.disable()
    try:
        try:
            route.Lane(pump, 0, 10)
        except cuda_driver.CudaUnavailable as error:
            let_go(error)
        assert len(made) == 2 and made[0]() is None
    finally:
        if collecting:
            gc.enable()
