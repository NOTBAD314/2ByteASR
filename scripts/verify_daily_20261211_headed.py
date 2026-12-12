"""Real-window check of the 12-11 daily (the branch since the 12-10 04:15 daily, f983449b).

Starts the real app (this source tree, or a packaged ``--exe``) on a private desktop with an
isolated data folder and runs ``twobyteasr/acceptance/daily_20261211_audit.py`` on the 3D demo scene
of ``daily-20261210``: nothing of the puppet engine loads, the changed modules import, the 3D engine
loads, no 形状图层 entry, automatic pre-rendering is off by default (and offered in the settings),
渲染工作区 renders 0–2 s, playback runs without a render. Offline; the pointer and the user's
desktop are not touched.

    python -X utf8 scripts/verify_daily_20261211_headed.py --output <project>/tmp/<new folder> --timeout 600
    python -X utf8 scripts/verify_daily_20261211_headed.py --output ... --exe <dist>/2ByteASR/2ByteASR.exe
"""
from __future__ import annotations

from verify_caption_transform_keyframes_headed import main
from verify_daily_20261210_headed import _data_on_drive_letter, _fixture


if __name__ == '__main__':
    import sys
    _data_on_drive_letter(sys.argv)
    raise SystemExit(main('daily-20261211', _fixture, __doc__))
