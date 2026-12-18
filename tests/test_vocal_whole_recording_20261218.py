"""Vocal separation without Vocal Studio: the model downloads in the app and whole recordings are separated."""
import functools
import hashlib
import http.server
import os
from pathlib import Path
import threading
from types import SimpleNamespace
import wave

import numpy as np
import pytest

from twobyteasr.media import htdemucs_recording as recording
from twobyteasr.media import vocal_enhancement as tool
from twobyteasr.media import vocal_model_download as model_download
from twobyteasr.media import vocal_separation_service as separation
from twobyteasr.media import vocal_studio_bridge as bridge
from twobyteasr.recognition.service import CancelledError

pytestmark = pytest.mark.skipif(os.name != 'nt', reason='the separation tool is a Windows program')
WINDOW, STRIDE = recording.WINDOW, recording.STRIDE


def noise(frames, seed=1):
    return np.random.default_rng(seed).integers(-12000, 12000, (frames, 2), '<i2')


def by_windows(sound):
    """What the tool does to a file: each window changes the sound by its place in the window, then they are blended."""
    weight = np.minimum(np.arange(1, WINDOW + 1), np.arange(WINDOW, 0, -1)).astype(np.float64)
    gain = np.linspace(.2, .8, WINDOW)
    total, weights = np.zeros((len(sound), 2)), np.zeros((len(sound), 1))
    for start in range(0, len(sound), STRIDE):
        part = sound[start:start + WINDOW]
        share = weight[:len(part), None]
        total[start:start + WINDOW] += part * gain[:len(part), None] * share
        weights[start:start + WINDOW] += share
    return np.round(total / weights).astype('<i2')


class Tool:
    """Stands in for crispasr.exe at the process boundary."""

    def __init__(self):
        self.commands, self.broken, self.lock = [], set(), threading.Lock()

    def run(self, command, purpose, cancel_check, *, cwd, timeout, env, stderr, stdout):
        with self.lock:
            self.commands.append((command, env))
        if cancel_check:
            cancel_check()
        if 'cuda' in command and 'cuda' in self.broken:
            raise RuntimeError('exit 1')
        source, output = Path(command[command.index('-f') + 1]), Path(command[command.index('--sep-output-dir') + 1])
        with wave.open(str(source), 'rb') as stream:
            sound = np.frombuffer(stream.readframes(stream.getnframes()), '<i2').reshape(-1, 2)
        if 'cuda' in command:
            stdout.write(b'htdemucs: backend = CUDA0\n')
        stdout.write(b'htdemucs: separated 343980 samples\n' * -(-len(sound) // STRIDE))
        stdout.flush()
        with wave.open(str(output / (source.stem + '_vocals.wav')), 'wb') as stream:
            stream.setparams((2, 2, 44100, 0, 'NONE', 'not compressed'))
            stream.writeframes(by_windows(sound).tobytes())


@pytest.fixture
def computer(tmp_path, monkeypatch):
    """A packaged app without Vocal Studio: the bundled tool is there, the model is not."""
    paths = SimpleNamespace(install_root=tmp_path / 'app', model_root=tmp_path / 'models', user_data_root=tmp_path / 'user',
                            managed_runtime_root=tmp_path / 'user' / 'runtimes', cache_root=tmp_path / 'cache')
    paths.model_root.mkdir()
    for module in (tool, bridge, separation, model_download):
        monkeypatch.setattr(module, 'get_runtime_paths', lambda: paths)
    files = {}
    folder = paths.install_root / 'tools' / 'crispasr' / '0.8.55' / 'cpu'
    folder.mkdir(parents=True)
    for name in tool.shared_tool_files():
        (folder / name).write_bytes(name.encode())
        files[name] = hashlib.sha256(name.encode()).hexdigest()
    monkeypatch.setattr(tool, 'shared_tool_files', lambda: files)
    payload = bytes(range(256)) * 12000
    monkeypatch.setattr(tool, '_MODEL_SHA256', hashlib.sha256(payload).hexdigest())
    fake = Tool()
    monkeypatch.setattr(tool, '_run', fake.run)

    def install_model():
        target = paths.model_root / 'HTDemucs' / tool._MODEL_NAME
        target.parent.mkdir(exist_ok=True)
        target.write_bytes(payload)
    return SimpleNamespace(paths=paths, folder=folder, tool=fake, payload=payload, install_model=install_model)


# ---- the tool the app already ships
def test_the_bundled_tool_counts_once_the_model_is_there(computer):
    assert not tool.assets_present() and model_download.offered()
    computer.install_model()
    assert tool.assets_present() and not model_download.offered()
    (computer.folder / 'openblas.dll').unlink()
    assert not tool.assets_present()


def test_a_changed_tool_is_never_started(computer, tmp_path):
    computer.install_model()
    (computer.folder / 'msvcp140.dll').write_bytes(b'changed')
    (tmp_path / 'in.pcm').write_bytes(noise(STRIDE).tobytes())
    with pytest.raises(ValueError):
        recording.separate_recording(tmp_path / 'in.pcm', tmp_path / 'out.pcm', tmp_path, bridge.JobControl())
    assert not computer.tool.commands


# ---- whole recordings
@pytest.mark.parametrize('workers', [1, 3])
@pytest.mark.parametrize('frames', [1, STRIDE, 5 * STRIDE + 7, 61 * STRIDE + 100, 400 * STRIDE])
def test_parts_cover_everything_once_with_their_neighbours_around(frames, workers):
    parts = recording.parts(frames, workers)
    assert [parts[0][2], parts[-1][3]] == [0, frames]
    assert all(before[3] == after[2] for before, after in zip(parts, parts[1:]))
    for first, last, start, end in parts:
        assert first % STRIDE == 0 and start % STRIDE == 0
        assert first == max(0, start - STRIDE) and last == min(frames, end + WINDOW - STRIDE)
        assert end - start <= recording.LONGEST * STRIDE


def test_parts_give_exactly_what_one_run_over_the_whole_file_gives(computer, tmp_path, monkeypatch):
    computer.install_model()
    monkeypatch.setattr(recording, 'cpu_workers', lambda: 3)
    sound = noise(26 * STRIDE + 12345)
    (tmp_path / 'in.pcm').write_bytes(sound.tobytes())
    seen = []
    control = bridge.JobControl(progress=lambda percent, text: seen.append(percent))
    assert recording.separate_recording(tmp_path / 'in.pcm', tmp_path / 'out.pcm', tmp_path, control) == 'cpu'
    assert len(computer.tool.commands) == 3
    assert np.array_equal(np.fromfile(tmp_path / 'out.pcm', '<i2').reshape(-1, 2), by_windows(sound))
    assert seen and seen == sorted(seen) and 12 <= seen[0] and seen[-1] <= 92
    assert all(env['CRISPASR_HTDEMUCS_GGML'] == '1' for _command, env in computer.tool.commands)
    assert [path.name for path in tmp_path.iterdir() if path.name.startswith('part-')] == []


def test_a_folder_given_from_here_is_still_found_by_the_tool(computer, tmp_path, monkeypatch):
    computer.install_model()
    monkeypatch.chdir(tmp_path)
    Path('in.pcm').write_bytes(noise(STRIDE).tobytes())
    recording.separate_recording(Path('in.pcm'), Path('out.pcm'), Path('.'), bridge.JobControl())
    command, _env = computer.tool.commands[0]
    assert Path(command[command.index('-f') + 1]).is_absolute()            # the tool runs in its own folder


def test_a_graphics_card_that_fails_leaves_the_work_to_the_processor(computer, tmp_path, monkeypatch):
    computer.install_model()
    folder = computer.paths.user_data_root / 'studio-audio-tools' / 'crispasr-cuda'
    folder.mkdir(parents=True)
    (folder / 'crispasr.exe').write_bytes(b'gpu')
    monkeypatch.setattr(tool, '_CUDA_FILES', {'crispasr.exe': hashlib.sha256(b'gpu').hexdigest()})
    sound = noise(2 * STRIDE)
    (tmp_path / 'in.pcm').write_bytes(sound.tobytes())
    run = functools.partial(recording.separate_recording, tmp_path / 'in.pcm', tmp_path / 'out.pcm', tmp_path)
    assert run(bridge.JobControl()) == 'cuda'
    computer.tool.broken.add('cuda')
    assert run(bridge.JobControl()) == 'cpu'
    assert np.array_equal(np.fromfile(tmp_path / 'out.pcm', '<i2').reshape(-1, 2), by_windows(sound))
    computer.tool.commands.clear()
    assert run(bridge.JobControl(), cpu_only=True) == 'cpu'
    assert not any('cuda' in command for command, _env in computer.tool.commands)


def test_cancelling_is_not_a_failure_to_work_around(computer, tmp_path):
    computer.install_model()
    (tmp_path / 'in.pcm').write_bytes(noise(2 * STRIDE).tobytes())
    with pytest.raises(CancelledError):
        recording.separate_recording(tmp_path / 'in.pcm', tmp_path / 'out.pcm', tmp_path, bridge.JobControl(cancel=lambda: True))


def test_a_long_recording_comes_back_in_stereo_and_adds_up(computer, tmp_path):
    computer.install_model()
    runtime = bridge.discover(legacy_root=tmp_path / 'none')
    assert runtime.engines == {'fast': 'htdemucs', 'extract': 'copy'} and 'fast' not in runtime.reasons
    frames = 48000 * 41
    sound = noise(frames).astype('<i4') * 256
    source = tmp_path / 'long.wav'
    with wave.open(str(source), 'wb') as stream:
        stream.setparams((2, 3, 48000, 0, 'NONE', 'not compressed'))
        stream.writeframes(sound.view(np.uint8).reshape(-1, 4)[:, :3].tobytes())
    result = separation.SeparationService(runtime=runtime).separate(source, mode='fast')

    def read(path):
        (rate, channels, bits, count), start, _length = bridge._pcm_layout(path)
        assert (rate, channels, bits, count) == (48000, 2, 24, frames)
        raw = np.fromfile(path, np.uint8, count * 6, offset=start).reshape(-1, 3)
        return (np.pad(raw, ((0, 0), (1, 0))).view('<i4') >> 8).reshape(-1, 2)
    voice, rest = read(result.files['vocal']), read(result.files['other'])
    assert np.abs(voice + rest - sound).max() <= 4
    assert np.corrcoef(voice[:, 0], voice[:, 1])[0, 1] < .1            # left and right stay apart


def test_a_slow_computer_is_not_stopped_by_the_hour_long_limit(computer, tmp_path, monkeypatch):
    computer.install_model()
    runtime = bridge.discover(legacy_root=tmp_path / 'none')
    control = bridge.JobControl(timeout=60)
    work = recording.separate_recording

    def slow(*args, **options):
        assert control.check() is False
        control.deadline -= 3600            # as if an hour had gone by
        return work(*args, **options)
    monkeypatch.setattr(recording, 'separate_recording', slow)
    source = tmp_path / 'a.wav'
    with wave.open(str(source), 'wb') as stream:
        stream.setparams((2, 2, 48000, 0, 'NONE', 'not compressed'))
        stream.writeframes(noise(48000).tobytes())
    assert separation.SeparationService(runtime=runtime).separate(source, mode='fast', control=control).frames == 48000


# ---- the download
class Files(http.server.BaseHTTPRequestHandler):
    payload, requests, slow = b'', [], None

    def do_GET(self):
        type(self).requests.append((self.path, self.headers.get('Range')))
        if self.path.startswith('/missing'):
            self.send_error(404)
            return
        if self.path.startswith('/mirror/'):         # what hf-mirror.com answers; Python 3.10 does not follow it by itself
            self.send_response(308)
            self.send_header('Location', self.path.replace('/mirror/', '/files/'))
            self.send_header('Content-Length', '0')
            self.end_headers()
            return
        begin, _, end = self.headers['Range'].removeprefix('bytes=').partition('-')
        begin, end = int(begin), min(int(end or len(self.payload) - 1), len(self.payload) - 1)
        self.send_response(206)
        self.send_header('Content-Range', f'bytes {begin}-{end}/{len(self.payload)}')
        self.send_header('Content-Length', str(end - begin + 1))
        self.end_headers()
        try:
            for at in range(begin, end + 1, 65536):
                self.wfile.write(self.payload[at:min(at + 65536, end + 1)])
                if self.slow:
                    self.slow.wait(.2)
        except OSError:
            pass

    def log_message(self, *_):
        pass


@pytest.fixture
def server(computer, monkeypatch):
    handler = type('Handler', (Files,), dict(payload=computer.payload, requests=[], slow=None))
    host = http.server.ThreadingHTTPServer(('127.0.0.1', 0), handler)
    threading.Thread(target=host.serve_forever, daemon=True).start()
    address = f'http://127.0.0.1:{host.server_port}'
    monkeypatch.setattr(model_download, 'SIZE', len(computer.payload))
    monkeypatch.setattr(model_download, 'SOURCES', (dict(label='A', url=address + '/missing/', official=True),
                                                   dict(label='B', url=address + '/mirror/', official=False)))
    yield handler
    host.shutdown()
    host.server_close()


def test_the_mirror_takes_over_and_the_file_is_checked(computer, server):
    told = []
    model_download.fetch(bridge.JobControl(), lambda *row: told.append(row))
    target = computer.paths.model_root / 'HTDemucs' / tool._MODEL_NAME
    assert target.read_bytes() == computer.payload and tool.assets_present()
    assert told[-1][1] == len(computer.payload) and 'B' in {source for _phase, _done, source in told}
    assert [path.name for path in target.parent.iterdir()] == [tool._MODEL_NAME]
    assert all(wanted for path, wanted in server.requests if path.startswith('/files/'))        # still asks for a part


def test_a_stopped_download_goes_on_where_it_was(computer, server):
    server.slow = threading.Event()
    stop = threading.Event()
    with pytest.raises(CancelledError):
        model_download.fetch(bridge.JobControl(cancel=stop.is_set),
                             lambda phase, done, _source: stop.set() if phase == 'download' and done else None)
    partial = computer.paths.model_root / 'HTDemucs' / (tool._MODEL_NAME + '.partial')
    kept = partial.stat().st_size
    assert kept and not tool.assets_present()
    server.slow.set()
    server.requests.clear()
    model_download.fetch(bridge.JobControl(), lambda *_: None)
    assert tool.assets_present() and f'bytes={kept}-' in [wanted for _path, wanted in server.requests]


def test_a_wrong_file_is_not_kept(computer, server):
    server.payload = b'x' * len(computer.payload)
    with pytest.raises(RuntimeError):
        model_download.fetch(bridge.JobControl(), lambda *_: None)
    assert not tool.assets_present() and not any((computer.paths.model_root / 'HTDemucs').iterdir())


def test_both_addresses_name_the_same_pinned_file():
    hosts = [source['url'].split('/')[2] for source in model_download.SOURCES]
    assert hosts == ['huggingface.co', 'hf-mirror.com']
    assert len({source['url'].split('/', 3)[3] for source in model_download.SOURCES}) == 1
    assert 'resolve/e24b8c69380f69b5ad96d8fa5d0e01b1aa2867db/' in model_download.SOURCES[0]['url']


def test_the_downloader_also_works_without_a_console(monkeypatch):
    from twobyteasr.system import runtime_package_download
    monkeypatch.setattr(runtime_package_download.sys, 'stdout', None)       # the packaged window app has none
    runtime_package_download.write_line('anything')
