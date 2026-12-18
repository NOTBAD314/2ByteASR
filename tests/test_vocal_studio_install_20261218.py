"""Vocal Studio's ways of separating, installed from inside the app (2026-12-18).

The app carries the program (third_party/vocal-studio); a click downloads the weights a way needs and the few pure-Python
packages the app's own runtime lacks, and the app's runtime runs it.
"""
import hashlib
import http.server
import io
import json
import sys
import threading
import wave
import zipfile
from functools import partial
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from twobyteasr.media import vocal_studio_bridge as bridge
from twobyteasr.media import vocal_studio_install as install
from twobyteasr.recognition.service import CancelledError


def sha(data):
    return hashlib.sha256(data).hexdigest()


def test_each_way_downloads_only_what_it_needs():
    fast = install.parts('fast', Path('home'))
    assert [(part.folder.as_posix(), part.name) for part in fast] == [
        ('home/checkpoints/dbs', 'model.safetensors'), ('home/checkpoints/dbs', 'config.json'),
        ('home/site/.wheels', 'einops-0.8.1-py3-none-any.whl'), ('home/site/.wheels', 'rotary_embedding_torch-0.6.5-py3-none-any.whl')]
    assert sum(part.size for part in fast) == 4_111_836 + 957 + 64_359 + 5_454          # DBS imports rotary embeddings too
    general = install.parts('general', Path('home'))
    assert {'bs_roformer_vocals_resurrection_unwa.ckpt', 'melband_roformer_big_beta6x.ckpt',
            'audio_separator-0.48.0-py3-none-any.whl'} <= {part.name for part in general}
    assert {part.folder.as_posix() for part in general if part.name.endswith('.ckpt')} == {'home/roformer'}
    assert 1.90e9 < sum(part.size for part in general) < 1.92e9
    names = [part.name for part in install.parts('experiment', Path('home'))]
    assert len(names) == len(set(names)) and 'model.safetensors' in names           # each package once
    assert install.parts('extract', Path('home')) == []


def test_the_pins_are_the_ones_the_program_checks():
    catalog = json.loads((install.CODE / 'models.json').read_text('utf8'))
    for tag, (_sources, files) in install.WEIGHTS.items():
        pinned = {name: digest for name, _remote, _size, digest in files}
        assert pinned[catalog[tag]['weights']] == catalog[tag]['sha256']
        assert pinned[catalog[tag].get('config', 'config.json')] == catalog[tag]['config_sha256']


class Files(http.server.SimpleHTTPRequestHandler):
    def guess_type(self, path):
        return 'text/plain; charset=utf-8'          # what Hugging Face and hf-mirror send for every file


@pytest.fixture
def served(tmp_path):
    root = tmp_path / 'www'
    root.mkdir()
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), partial(Files, directory=str(root)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield SimpleNamespace(root=root, url=f'http://127.0.0.1:{server.server_port}/')
    server.shutdown()
    server.server_close()


@pytest.fixture
def fake(served, tmp_path, monkeypatch):
    """The 极速 way's files, small and served from this computer."""
    weight, config = b'w' * 3000, b'{"c": 1}'
    (served.root / 'model.safetensors').write_bytes(weight)
    (served.root / 'config.json').write_bytes(config)
    package = io.BytesIO()
    with zipfile.ZipFile(package, 'w') as archive:
        archive.writestr('einops/__init__.py', 'FOUND = True\n')
        archive.writestr('einops-0.8.1.dist-info/METADATA', 'Metadata-Version: 2.1\nName: einops\nVersion: 0.8.1\n')
    package = package.getvalue()
    (served.root / 'pkg').mkdir()
    (served.root / 'pkg/einops-0.8.1-py3-none-any.whl').write_bytes(package)
    here = (dict(label='本机', url=served.url, official=True),)
    monkeypatch.setitem(install.WEIGHTS, 'dbs', (here, [('model.safetensors', 'model.safetensors', len(weight), sha(weight)),
                                                         ('config.json', 'config.json', len(config), sha(config))]))
    monkeypatch.setitem(install.WHEELS, 'einops', ('einops-0.8.1-py3-none-any.whl', 'pkg/einops-0.8.1-py3-none-any.whl',
                                                   len(package), sha(package)))
    rotary = io.BytesIO()
    with zipfile.ZipFile(rotary, 'w') as archive:
        archive.writestr('rotary_embedding_torch/__init__.py', 'FOUND = True\n')
        archive.writestr('rotary_embedding_torch-0.6.5.dist-info/METADATA', 'Metadata-Version: 2.1\nName: rotary-embedding-torch\n')
    rotary = rotary.getvalue()
    (served.root / 'pkg/rotary.whl').write_bytes(rotary)
    monkeypatch.setitem(install.WHEELS, 'rotary-embedding-torch', ('rotary_embedding_torch-0.6.5-py3-none-any.whl', 'pkg/rotary.whl',
                                                                   len(rotary), sha(rotary)))
    monkeypatch.setattr(install, 'wheel_sources', lambda: list(here))
    paths = SimpleNamespace(model_root=tmp_path / 'models')
    return SimpleNamespace(paths=paths, home=paths.model_root / 'vocal-studio', weight=weight,
                           total=len(weight) + len(config) + len(package) + len(rotary))


def test_installing_a_way_places_the_program_its_weights_and_packages(fake):
    assert install.missing_bytes('fast', paths=fake.paths) == fake.total
    heard = []
    install.install('fast', bridge.JobControl(), lambda *said: heard.append(said), paths=fake.paths)
    home = fake.home
    assert (home / 'vocal_avg_fft.py').read_bytes() == (install.CODE / 'vocal_avg_fft.py').read_bytes()
    assert (home / 'vendor/dbs/LICENSE').is_file()
    assert (home / 'checkpoints/dbs/model.safetensors').read_bytes() == fake.weight
    assert (home / 'site/einops/__init__.py').is_file() and (home / 'site/rotary_embedding_torch/__init__.py').is_file()
    assert not (home / 'site/.wheels').exists()
    assert heard and heard[-1][1] == fake.total and heard[-1][2] == '本机'
    assert install.missing_bytes('fast', paths=fake.paths) == install.missing_bytes('three', paths=fake.paths) == 0
    install.install('fast', bridge.JobControl(), lambda *said: None, paths=fake.paths)       # nothing to do twice


def test_someone_elses_vocal_studio_keeps_its_program(fake):
    fake.home.mkdir(parents=True)
    (fake.home / 'vocal_avg_fft.py').write_text('# mine\n')
    install.install('fast', bridge.JobControl(), lambda *said: None, paths=fake.paths)
    assert (fake.home / 'vocal_avg_fft.py').read_text() == '# mine\n'
    assert (fake.home / 'checkpoints/dbs/model.safetensors').is_file()


def test_a_stopped_install_stops(fake):
    with pytest.raises(CancelledError):
        install.install('fast', bridge.JobControl(cancel=lambda: True), lambda *said: None, paths=fake.paths)
    assert not (fake.home / 'checkpoints/dbs/model.safetensors').exists()


def test_the_apps_own_runtime_runs_an_installed_way(fake, tmp_path):
    install.install('fast', bridge.JobControl(), lambda *said: None, paths=fake.paths)
    python = tmp_path / 'python.exe'
    python.write_bytes(b'')
    runtime = bridge.discover(paths=fake.paths, legacy_root=tmp_path / 'none', fallback=False, main_python=lambda: str(python))
    assert runtime.python == python and runtime.site == fake.home / 'site'
    assert runtime.engines == {'fast': 'vocal-studio', 'quality': 'vocal-studio', 'three': 'vocal-studio', 'extract': 'copy'}
    assert '不可用' in runtime.reasons['general']
    assert bridge.job_environment(runtime) == {'PYTHONPATH': str(fake.home / 'site')}


def test_the_apps_copy_of_the_program_follows_the_app(fake, tmp_path):
    install.install('fast', bridge.JobControl(), lambda *said: None, paths=fake.paths)
    (fake.home / 'models.py').write_text('# an older copy\n')
    (fake.home / install.MARK).write_text(json.dumps({'stamp': 'older'}))
    bridge.discover(paths=fake.paths, legacy_root=tmp_path / 'none', fallback=False, main_python=lambda: '')
    assert (fake.home / 'models.py').read_bytes() == (install.CODE / 'models.py').read_bytes()
    assert (fake.home / 'librosa_mel.py').is_file()

def test_a_vocal_studio_with_its_own_runtime_gets_nothing_added(tmp_path):
    home = tmp_path / 'vocal-studio'
    (home / 'runtime/Scripts').mkdir(parents=True)
    (home / 'runtime/Scripts/python.exe').write_bytes(b'')
    runtime = bridge.discover(paths=SimpleNamespace(model_root=tmp_path), legacy_root=tmp_path / 'none', fallback=False,
                              main_python=lambda: str(tmp_path / 'other.exe'))
    assert runtime.python == home / 'runtime/Scripts/python.exe' and runtime.site is None
    assert bridge.job_environment(runtime) == {}


def pcm(path, frames):
    raw = (np.arange(frames * 2, dtype='<i4') * 997 % 8388608).view(np.uint8).reshape(-1, 4)[:, :3]
    with wave.open(str(path), 'wb') as stream:
        stream.setparams((2, 3, 48000, 0, 'NONE', 'not compressed'))
        stream.writeframes(raw.tobytes())
    return path


def test_extracting_the_track_needs_nothing_installed(tmp_path):
    runtime = bridge.discover(paths=SimpleNamespace(model_root=tmp_path), legacy_root=tmp_path / 'none', fallback=False,
                              main_python=lambda: '')
    assert runtime.engines == {'extract': 'copy'}
    source = pcm(tmp_path / 'input.wav', 4800)
    output, work = tmp_path / 'out', tmp_path / 'work'
    output.mkdir()
    work.mkdir()
    bridge.separate_pcm(runtime, source, 4800, 'extract', output, work, bridge.JobControl())
    assert (output / 'input_audio.wav').read_bytes() == source.read_bytes()


def test_a_job_sees_the_installed_packages(tmp_path):
    log = bridge.JobControl().run([sys.executable, '-c', 'import os; print(os.environ["PYTHONPATH"])'], tmp_path,
                                  extra={'PYTHONPATH': 'X:/site'})
    assert 'X:/site' in log.read_text('utf8')


# librosa 0.11.0 (ISC) filters.mel, SHA-256 of the float32 bytes; the Mel-Band RoFormer needs only this from librosa.
LIBROSA_MEL = {(44100, 2048, 60): 'fd3337243e2c5fb1effdb8847a5c293ccf82f82718a8d766d6efd5f22d8983ef',
               (44100, 2048, 128): 'ac731832a9c3585e15c48b96defd3923a4f98f90f61d298460d62923302c3f16',
               (48000, 1024, 40): 'cbb3f43a4d820f1aff0e5680b38de0c6e9cfc696cae51c4d92f9e09ba6454e29',
               (16000, 512, 80): '2676995a34afe980bc0392219c797ddd56c78e1809f84c387577c9e151664cec'}


def test_the_mel_filters_without_librosa_are_librosas_to_the_bit(monkeypatch):
    monkeypatch.syspath_prepend(str(install.CODE))
    import librosa_mel
    for (rate, n_fft, bands), digest in LIBROSA_MEL.items():
        weights = librosa_mel.mel(sr=rate, n_fft=n_fft, n_mels=bands)
        assert weights.dtype == np.float32 and weights.shape == (bands, n_fft // 2 + 1)
        assert sha(weights.tobytes()) == digest, (rate, n_fft, bands)


def test_the_roformer_loader_finds_mel_filters_where_librosa_is_missing(monkeypatch):
    monkeypatch.syspath_prepend(str(install.CODE))
    import librosa_mel
    monkeypatch.setitem(sys.modules, 'librosa', None)          # not installed, as in the app's runtime
    monkeypatch.setitem(sys.modules, 'librosa.filters', None)
    librosa_mel.provide()
    from librosa import filters
    assert filters.mel is librosa_mel.mel
