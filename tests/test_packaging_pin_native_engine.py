"""When a local daily is rebuilt on a verified package (TWOBYTEASR_PIN_PACKAGE_ROOT), compiled modules
are taken from that package, but the 3D engine module always ships as built from this commit.

The 12-11 01:14 daily packed the baseline's older engine because the exception only applied when the
baseline had no engine at all; shapes then drew nothing and the 12-10 engine changes were missing.
"""
import hashlib
import textwrap
from pathlib import Path

import pytest

SPEC = Path(__file__).resolve().parents[1] / 'packaging' / '2byteasr_main.spec'


def pinned_entry(pin_root):
    spec = SPEC.read_text('utf8')
    start = spec.index('    def pinned_entry(entry):')
    end = spec.index('    a.binaries = [pinned_entry(entry) for entry in a.binaries]', start)
    names = dict(_pin_root=pin_root, Path=Path, hashlib=hashlib)
    exec(textwrap.dedent(spec[start:end]), names)
    return names['pinned_entry']


@pytest.fixture
def baseline(tmp_path):
    root = tmp_path / 'baseline'
    for name in ('native/twobyte_gpu.cp310-win_amd64.pyd', 'cv2/cv2.pyd'):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(b'old')
    return root


def test_engine_ships_as_built_even_when_the_baseline_has_one(tmp_path, baseline):
    built = tmp_path / 'artifacts' / 'twobyte_gpu.cp310-win_amd64.pyd'
    built.parent.mkdir()
    built.write_bytes(b'new')
    entry = ('native/twobyte_gpu.cp310-win_amd64.pyd', str(built), 'BINARY')
    assert pinned_entry(baseline)(entry) == entry
    windows = ('native\\twobyte_gpu.cp310-win_amd64.pyd', str(built), 'BINARY')
    assert pinned_entry(baseline)(windows) == windows


def test_engine_ships_as_built_when_the_baseline_has_none(tmp_path):
    entry = ('native/twobyte_gpu.cp310-win_amd64.pyd', str(tmp_path / 'x.pyd'), 'BINARY')
    assert pinned_entry(tmp_path / 'empty')(entry) == entry


def test_other_modules_still_come_from_the_baseline(tmp_path, baseline):
    entry = ('cv2/cv2.pyd', str(tmp_path / 'dev-env-cv2.pyd'), 'BINARY')
    assert pinned_entry(baseline)(entry) == ('cv2/cv2.pyd', str(baseline / 'cv2/cv2.pyd'), 'BINARY')


def test_a_module_the_baseline_lacks_stops_the_build(tmp_path, baseline):
    with pytest.raises(RuntimeError, match='Baseline package lacks build dependency'):
        pinned_entry(baseline)(('somelib/new.pyd', str(tmp_path / 'new.pyd'), 'BINARY'))
