"""Build the mascot's lossless PCM assets from the authored sound recipes."""
from pathlib import Path
import sys
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from twobyteasr.app.bunny_sfx import NAMES, VARIANTS, _synthesize


def build(path):
    pitches = {name: [1000] for name in NAMES}
    pitches['clank'].append(1050)
    pitches['wipe'].append(1080)
    pitches['knock'].extend(1000 + index * 70 for index in range(1, 12))
    with ZipFile(path, 'w') as bank:
        for name, keys in pitches.items():
            for pitch in keys:
                for variant in range(VARIANTS):
                    pcm = _synthesize(name, variant, pitch / 1000)
                    if not pcm:
                        raise ValueError(f'Empty sound for {name}')
                    entry = ZipInfo(f'{name}/{variant}-{pitch}')
                    bank.writestr(entry, pcm, compress_type=ZIP_DEFLATED)


if __name__ == '__main__':
    build(root / 'assets' / 'mascot' / 'bunny' / 'sounds.pcm.zip')
