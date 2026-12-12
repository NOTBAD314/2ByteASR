"""Real-window check of the third 2026-12-09 daily (on top of the daily of 17:13).

Starts the real app (this source tree, or a packaged ``--exe``) on a private desktop with an
isolated data folder and runs ``twobyteasr/acceptance/daily_20261209c_audit.py`` on the 3D demo
scene (``twobyteasr/acceptance/layer3d_demo.py``, 1280x720): the changed modules import, the 3D
engine loads from the package, the paused monitor is drawn in space, the transform card's 3D rows,
新建摄像机 and the 3D switch, and a film export with a main-track picture turning in space. Offline.

    python -X utf8 scripts/verify_daily_20261209c_headed.py --output <project>/tmp/<new folder> --timeout 420
"""
from __future__ import annotations

import os
from pathlib import Path

from verify_caption_transform_keyframes_headed import main


def _fixture(out: Path, tools: Path) -> Path:
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from PySide6.QtGui import QGuiApplication
    from make_layer3d_demo import main_film
    from twobyteasr.acceptance import layer3d_demo
    _fixture.app = QGuiApplication.instance() or QGuiApplication(['verify'])
    ffmpeg = next(p for p in (tools / 'ffmpeg/bin/ffmpeg.exe', tools / 'ffmpeg/ffmpeg.exe') if p.is_file())
    folder = out / 'projects' / 'daily-20261209c'
    folder.mkdir(parents=True)
    size = 1280, 720
    film = main_film(ffmpeg, folder / 'backdrop.mp4', layer3d_demo.DURATION_MS // 1000, size)
    path, _made = layer3d_demo.build(folder, film, size=size)
    return path


if __name__ == '__main__':
    raise SystemExit(main('daily-20261209c', _fixture, __doc__))
