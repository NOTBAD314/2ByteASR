"""Build the mascot's lossless PCM assets from the authored sound recipes.

2026-12-11: one entry per style's own sound (``bunny_sound_recipes.own``) as mono int16, keyed
``style/name/variant-pitch`` (``bunny_sfx.bank_key``); a sound a style borrows is read from the bunny's.
"""
from pathlib import Path
import sys
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from twobyteasr.app.bunny_sfx import bank_key, _synthesize  # noqa: E402
from twobyteasr.app.bunny_sound_recipes import NAMES, STYLES, VARIANTS, own  # noqa: E402


def entries():
    """(style, name, variant, pitch key) of every sound the bank holds."""
    for style in STYLES:
        for name in NAMES:
            if not own(name, style):
                continue
            pitches = [1000]
            if style == 'bunny' and name == 'clank':
                pitches.append(1050)
            if style == 'bunny' and name == 'wipe':
                pitches.append(1080)
            if style == 'bunny' and name == 'knock':
                pitches.extend(1000 + index * 70 for index in range(1, 12))
            for pitch in pitches:
                for variant in range(VARIANTS):
                    yield style, name, variant, pitch


def build(path):
    with ZipFile(path, 'w') as bank:
        for style, name, variant, pitch in entries():
            pcm = _synthesize(name, variant, pitch / 1000, style)
            if not pcm:
                raise ValueError(f'Empty sound for {style}/{name}')
            entry = ZipInfo(bank_key(name, style, variant, pitch))
            bank.writestr(entry, _mono(pcm), compress_type=ZIP_DEFLATED)


def _mono(stereo: bytes) -> bytes:
    import numpy as np
    return np.frombuffer(stereo, '<i2')[0::2].tobytes()


if __name__ == '__main__':
    build(root / 'assets' / 'mascot' / 'bunny' / 'sounds.pcm.zip')
