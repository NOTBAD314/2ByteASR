"""Write the 3D demo project: five cards fanned out in depth, a flat title, and a camera on a
turning null that goes round them while it zooms in (12 seconds, 1920x1080).

    python -X utf8 scripts/make_layer3d_demo.py --output <a new folder>

Open the ``layer3d-demo.2byteproj`` it prints in the workbench (from this source tree: the
installed program has no 3D engine yet). The scene itself is in ``twobyteasr/acceptance/layer3d_demo.py``.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def find_ffmpeg(given=None):
    places = [Path(given)] if given else []
    for tools in (ROOT / 'tools', ROOT.parents[1] / 'tools'):
        places += [tools / 'ffmpeg/bin/ffmpeg.exe', tools / 'ffmpeg/ffmpeg.exe']
    found = next((place for place in places if place.is_file()), None)
    if found is None:
        raise FileNotFoundError('ffmpeg was not found; pass --ffmpeg <path to ffmpeg.exe>')
    return found


def main_film(ffmpeg, path, seconds, size=(1920, 1080)):
    """A dark, slowly shifting backdrop with a silent sound track."""
    partial = path.with_suffix('.partial.mp4')
    subprocess.run([str(ffmpeg), '-v', 'error', '-y',
                    '-f', 'lavfi', '-i', f'gradients=s={size[0]}x{size[1]}:r=30:d={seconds}:c0=0x14181f:c1=0x2a3140:speed=0.01',
                    '-f', 'lavfi', '-i', f'anullsrc=r=48000:cl=stereo:d={seconds}',
                    '-c:v', 'libx264', '-preset', 'veryfast', '-g', '60', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest',
                    str(partial)], check=True, timeout=180)
    partial.replace(path)
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--output', type=Path, required=True, help='a folder that does not exist yet')
    parser.add_argument('--ffmpeg', type=Path)
    args = parser.parse_args()
    out = args.output.resolve()
    if out.exists():
        raise ValueError(f'{out} exists already: name a new folder')
    out.mkdir(parents=True)
    sys.path.insert(0, str(ROOT))
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from PySide6.QtGui import QGuiApplication
    app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
    from twobyteasr.acceptance import layer3d_demo
    film = main_film(find_ffmpeg(args.ffmpeg), out / 'backdrop.mp4', layer3d_demo.DURATION_MS // 1000)
    path, made = layer3d_demo.build(out, film)
    print(json.dumps(dict(project=str(path), layers=made), ensure_ascii=False, indent=1))
    del app
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
