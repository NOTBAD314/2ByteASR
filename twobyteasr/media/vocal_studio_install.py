"""Install Vocal Studio's ways of separating from inside the app, for people who do not have Vocal Studio.

The app carries the program (third_party/vocal-studio). Installing a way copies it to the model folder, downloads the
weights that way needs and unpacks the few pure-Python packages the app's own runtime lacks into ``site``; the app's
runtime then runs it (``vocal_studio_bridge.discover``). Every file is checked against its SHA-256 before it is used.
"""
from __future__ import annotations

import functools
import hashlib
import json
import os
import shutil
import zipfile
from dataclasses import dataclass
from pathlib import Path

from ..runtime_paths import get_runtime_paths

CODE = Path(__file__).resolve().parents[2] / 'third_party' / 'vocal-studio'
MARK = '.from-2byteasr.json'       # the program here is the app's copy and may be replaced by a newer one


def _hugging_face(repository, revision):
    files = f'{repository}/resolve/{revision}/'
    return (dict(label='Hugging Face', url='https://huggingface.co/' + files, official=True),
            dict(label='hf-mirror', url='https://hf-mirror.com/' + files, official=False))


# tag -> (sources, [(name here, name at the source, bytes, SHA-256)]). DBS-TIGER is Apache-2.0. The two RoFormer
# repositories state no licence: the app does not carry them, the user's click fetches them from the author.
WEIGHTS = {
    'dbs': (_hugging_face('JusperLee/DBS-TIGER-DnR', '22da7d4cd3ea63f9365181008bff1c0d2ab6fb2b'), [
        ('model.safetensors', 'model.safetensors', 4_111_836, '3d8205743f2a6f5a6704f5d4104d7cf5bf7bf02dab2fd728da31f4c69225cadb'),
        ('config.json', 'config.json', 957, 'c7f7893323e78f9b99747a13090558a13c4f4b77383a38acb9979709fd04d1d8')]),
    'resurrection': (_hugging_face('pcunwa/BS-Roformer-Resurrection', '8fc1a62f765e3e738db8394d7e87e379acc4c675'), [
        ('bs_roformer_vocals_resurrection_unwa.ckpt', 'BS-Roformer-Resurrection.ckpt', 204_510_749,
         '9dbfe5cb572e4ed32a15ec727d7bd06c8d7aba97509e6fda5bc008bb1e0b2dd5'),
        ('config_bs_roformer_vocals_resurrection_unwa.yaml', 'BS-Roformer-Resurrection-Config.yaml', 2_633,
         '79c65b6158c8e9236c9f02247cbb2fb6eb0007c42c47799e9de8e86f474556c6')]),
    'beta6x': (_hugging_face('pcunwa/Mel-Band-Roformer-big', '1508d1ed7c54cb0017b2cbfaabdaf3ca87d2cf74'), [
        ('melband_roformer_big_beta6x.ckpt', 'big_beta6x.ckpt', 1_708_527_586,
         'e16d702f4e20f13d60b293541c1dea75cb4414a5846b36780e28ef70352a4e5c'),
        ('config_melbandroformer_big_beta6x.yaml', 'big_beta6x.yaml', 1_724,
         '42a037e9d80dc1dbc91005047cd20f4afe7c1267163fc878a9fbaf6be21959f3')]),
}
# package -> (wheel, path below a PyPI file host, bytes, SHA-256); all pure Python.
WHEELS = {
    'einops': ('einops-0.8.1-py3-none-any.whl',
               'packages/87/62/9773de14fe6c45c23649e98b83231fffd7b9892b6cf863251dc2afa73643/einops-0.8.1-py3-none-any.whl',
               64_359, '919387eb55330f5757c6bea9165c5ff5cfe63a642682ea788a6d472576d81737'),
    'beartype': ('beartype-0.18.5-py3-none-any.whl',
                 'packages/64/43/7a1259741bd989723272ac7d381a43be932422abcff09a1d9f7ba212cb74/beartype-0.18.5-py3-none-any.whl',
                 917_762, '5301a14f2a9a5540fe47ec6d34d758e9cd8331d36c4760fc7a5499ab86310089'),
    'rotary-embedding-torch': ('rotary_embedding_torch-0.6.5-py3-none-any.whl',
                               'packages/10/1a/d78ef65d18ed5b9b8d04e68c69ef393adecc36f189186e250089ed432d7d/'
                               'rotary_embedding_torch-0.6.5-py3-none-any.whl',
                               5_454, '96c0b27b688820cbde652dd7869cf035b4f653eee53ddaf78133cf7cdd4aab19'),
    'audio-separator': ('audio_separator-0.48.0-py3-none-any.whl',
                        'packages/83/50/29d83017f8efc049a9db683b20467083e3130256a98ea24237eb3eb6d016/'
                        'audio_separator-0.48.0-py3-none-any.whl',
                        447_552, 'c97b3bedcd54b401c22df7d518284a9ed143f66071496347e9f8da9d32ca7aec'),
}
PACKAGES = {'dialogue': ('einops', 'rotary-embedding-torch'), 'roformer': ('einops', 'beartype', 'rotary-embedding-torch', 'audio-separator')}


@dataclass(frozen=True)
class Part:
    folder: Path
    name: str
    remote: str
    size: int
    sha256: str
    sources: tuple
    wheel: bool = False

    @property
    def present(self):
        if self.wheel:              # unpacked: the wheel itself is gone
            return (self.folder.parent / ('-'.join(self.name.split('-')[:2]) + '.dist-info')).is_dir()
        target = self.folder / self.name
        return target.is_file() and target.stat().st_size == self.size


def wheel_sources():
    from ..download_sources import _runtime_sources
    from ..system.runtime_package_download import pypi_sources
    return pypi_sources(_runtime_sources().get('pypi_mirrors') or [])


def _catalog():
    return [json.loads((CODE / name).read_text(encoding='utf-8')) for name in ('settings.json', 'models.json')]


def parts(mode, home):
    """Every file installing ``mode`` into ``home`` involves, weights first."""
    from .vocal_studio_bridge import mode_tags
    settings, catalog = _catalog()
    found, families = [], []
    for tag in mode_tags(settings)[mode]:
        family = catalog[tag]['family']
        folder = home / 'roformer' if family == 'roformer' else home / 'checkpoints' / tag
        sources, files = WEIGHTS[tag]
        found += [Part(folder, name, remote, size, digest, sources) for name, remote, size, digest in files]
        families.append(family)
    packages = dict.fromkeys(package for family in families for package in PACKAGES[family])
    found += [Part(home / 'site' / '.wheels', *WHEELS[package], (), wheel=True) for package in packages]
    return found


def missing_bytes(mode, *, paths=None):
    home = (paths or get_runtime_paths()).model_root / 'vocal-studio'
    return sum(part.size for part in parts(mode, home) if not part.present)


def needs_runtime():
    """The app could install these ways here once the local recognition runtime is prepared."""
    return os.name == 'nt' and (CODE / 'vocal_avg_fft.py').is_file() and not _main_python()


def offered():
    return os.name == 'nt' and (CODE / 'vocal_avg_fft.py').is_file() and bool(_main_python())


def _main_python():
    from ..system.runtime_registry import resolve_runtime_python
    return resolve_runtime_python('main')


@functools.lru_cache(maxsize=1)
def _stamp():           # the program the app carries does not change while it runs
    digest = hashlib.sha256()
    for path in sorted(CODE.rglob('*')):
        if path.is_file() and '__pycache__' not in path.parts:
            digest.update(path.relative_to(CODE).as_posix().encode() + b'\0' + path.read_bytes())
    return digest.hexdigest()


def refresh(home):
    """Bring the app's copy in ``home`` up to the program the app carries now; leave anything else alone."""
    if (home / MARK).is_file() and (CODE / 'vocal_avg_fft.py').is_file():
        try:
            place_code(home)
        except OSError:
            pass            # the old copy still runs; the next look tries again


def place_code(home):
    """Copy the program into ``home``, unless someone's own Vocal Studio is there; return whether it is the app's."""
    mark = home / MARK
    if (home / 'vocal_avg_fft.py').is_file() and not mark.is_file():
        return False
    stamp = _stamp()
    try:
        if json.loads(mark.read_text(encoding='utf-8')).get('stamp') == stamp:
            return True
    except (OSError, ValueError, AttributeError):
        pass
    for path in sorted(CODE.rglob('*')):
        if path.is_file() and '__pycache__' not in path.parts:
            target = home / path.relative_to(CODE)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
    mark.write_text(json.dumps({'stamp': stamp}), encoding='utf-8')
    return True


def _unpack(wheel, site):
    with zipfile.ZipFile(wheel) as archive:
        for member in archive.namelist():
            target = (site / member).resolve()
            if site.resolve() not in target.parents:
                raise ValueError('套件里有放到别处的文件：' + member)
        archive.extractall(site)
    wheel.unlink()


def install(mode, control, report, *, paths=None):
    """Download and place what ``mode`` still lacks. ``report(phase, bytes so far, source)`` comes about once a second.

    A stopped download keeps what it has and goes on from there next time.
    """
    from ..repository_download import preparation_lock
    from ..system.runtime_package_download import WheelDownload, rank_sources
    from .vocal_model_download import _open
    models = (paths or get_runtime_paths()).model_root
    home = models / 'vocal-studio'
    models.mkdir(parents=True, exist_ok=True)
    with preparation_lock(models / '.studio-audio-prepare.lock', timeout=0):
        control.check()
        place_code(home)
        todo = [part for part in parts(mode, home) if not part.present]
        ranked, done = {}, 0
        for part in todo:
            control.check()
            sources = part.sources or tuple(wheel_sources())
            key = tuple(source['url'] for source in sources)
            if key not in ranked:       # once per host: by the time it takes to read the start of its biggest file
                biggest = max((item for item in todo if item.wheel == part.wheel and item.sources == part.sources),
                              key=lambda item: item.size)
                ranked[key] = rank_sources(list(sources), biggest.remote, opener=_open)[0]
                control.check()

            def heard(download, phase, now, _speed, before=done):
                if phase == 'download':
                    control.check()
                report(phase, before + now, download.sources[download.reading]['label'])
            WheelDownload(part.folder, part.name, [part.sha256], ranked[key], path=part.remote, family='Vocal Studio',
                          reporter=heard, quiet=True, opener=_open).fetch()
            if part.wheel:
                _unpack(part.folder / part.name, part.folder.parent)
            done += part.size
        shutil.rmtree(home / 'site' / '.wheels', ignore_errors=True)
