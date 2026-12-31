"""Put the isolated listen-check trial folder together (without the packaged program).

    python -X utf8 scripts/build_listen_trial.py <cases.json> <folder of the recordings> <empty output folder> [--practice]

Result: ``開始智慧聽校.bat``, ``README-試用.md``, ``備用 離線標註頁.html`` (the same cases without the program,
scripts/build_listen_page.py), ``label-set\\`` (the label-set project and its recording),
empty ``labels\\`` and ``data\\``. A packaged program goes into ``program\\`` (``program\\2ByteASR.exe`` with its
own ``tools\\``); without it the batch file starts this source tree. How the parts work together is
described in docs/architecture/listen-labels.md.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
TEMPLATES = ROOT / 'packaging' / 'listen_trial'
STARTER = '開始智慧聽校.bat'
PAGE = '備用 離線標註頁.html'


def build(cases, recordings, output, *, practice=False, ffmpeg):
    import build_listen_label_set
    import build_listen_page
    output = Path(output).resolve()
    if output.exists() and any(output.iterdir()):
        raise ValueError(f'{output} is not empty; a trial with answers in it is never written over')
    made = build_listen_label_set.build(cases, recordings, output / 'label-set', practice=practice, ffmpeg=ffmpeg)
    # Without program/2ByteASR.exe beside it the starter runs this source tree with this Python: the
    # template names neither, so nothing in the repository points at one machine's folders.
    starter = (TEMPLATES / 'start.bat').read_bytes()
    pythonw = Path(sys.executable).with_name('pythonw.exe')
    for mark, value in ((b'@SOURCE_TREE@', str(ROOT)), (b'@PYTHONW@', str(pythonw))):
        if starter.count(mark) != 1:
            raise ValueError(f'start.bat no longer has {mark.decode()} exactly once')
        starter = starter.replace(mark, value.encode('utf-8'))         # the starter runs under chcp 65001
    (output / STARTER).write_bytes(starter)
    shutil.copyfile(TEMPLATES / 'README-試用.md', output / 'README-試用.md')
    build_listen_page.build(next((output / 'label-set').glob('*.2byteproj')), output / PAGE, ffmpeg)
    for name in ('data', 'labels'):
        (output / name).mkdir()
    return dict(made, trial=str(output))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('cases', type=Path)
    parser.add_argument('recordings', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--practice', action='store_true')
    parser.add_argument('--tools', type=Path, default=ROOT / 'tools')
    args = parser.parse_args()
    ffmpeg = next(p for p in (args.tools / 'ffmpeg/bin/ffmpeg.exe', args.tools / 'ffmpeg/ffmpeg.exe') if p.is_file())
    print(json.dumps(build(args.cases, args.recordings, args.output, practice=args.practice, ffmpeg=ffmpeg),
                     ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
