"""Makes the two small fonts 兔白's drawings are written in (``assets/bunny-draw``), 2026-12-21.

Her drawings run in a browser without network or files, so the program hands each one its font. The full
思源黑体 is 12-17 MB a weight; these keep the characters an interface really shows (GB 2312, the common half of
Big5, kana, Latin, punctuation) under a name of their own, as the OFL asks of a changed font.

    python scripts/build_bunny_draw_fonts.py            # needs fontTools (not part of the program)
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FONTS, OUT = ROOT / 'assets' / 'fonts', ROOT / 'assets' / 'bunny-draw'
WEIGHTS = {500: 'SourceHanSansSC-Medium.otf', 800: 'SourceHanSansSC-Heavy.otf'}
NAME = 'Tubai Drawing Sans'


def characters() -> set[int]:
    found = set(range(0x20, 0x7f)) | set(range(0xa0, 0x180)) | set(range(0x2010, 0x2040)) | set(range(0x3000, 0x3100))
    found |= set(range(0xff01, 0xff66)) | {0x20ac, 0x2122, 0x2190, 0x2191, 0x2192, 0x2193, 0x2713, 0x2717, 0x25b6, 0x25cf, 0x00b7}
    for codec, leads in (('gb2312', range(0xa1, 0xf8)), ('big5', range(0xa1, 0xc7))):
        for lead in leads:
            for trail in range(0x40, 0xff):
                try:
                    found.add(ord(bytes((lead, trail)).decode(codec)))
                except (UnicodeDecodeError, TypeError):
                    continue
    return found


def main() -> None:
    from fontTools import subset
    from fontTools.ttLib import TTFont
    OUT.mkdir(parents=True, exist_ok=True)
    options = subset.Options()
    options.hinting, options.notdef_outline, options.layout_features = False, True, ['kern', 'mark', 'ccmp']
    options.name_IDs, options.drop_tables = [0, 1, 2, 3, 4, 5, 6, 13, 14], ['vhea', 'vmtx', 'VORG', 'BASE', 'DSIG']
    for weight, file in WEIGHTS.items():
        font = TTFont(FONTS / file)
        cutter = subset.Subsetter(options)
        cutter.populate(unicodes=characters())
        cutter.subset(font)
        for record in font['name'].names:
            if record.nameID in (1, 3, 4, 6):
                record.string = NAME.replace(' ', '') + str(weight) if record.nameID in (3, 6) else f'{NAME} {weight}'
        top = font['CFF '].cff
        top.fontNames = [NAME.replace(' ', '') + str(weight)]
        for key in ('FamilyName', 'FullName'):
            if hasattr(top.topDictIndex[0], key):
                setattr(top.topDictIndex[0], key, f'{NAME} {weight}')
        font.flavor = 'woff'
        path = OUT / f'sans-{weight}.woff'
        font.save(path)
        print(path.name, f'{path.stat().st_size / 1e6:.2f} MB', len(font.getBestCmap()), 'characters')


if __name__ == '__main__':
    main()
