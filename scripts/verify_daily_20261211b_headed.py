"""Real-window check of the second 12-11 daily (the branch since the 01:14 daily, 684bc975).

Starts the real app (this source tree, or a packaged ``--exe``) on a private desktop with an
isolated data folder and runs ``twobyteasr/acceptance/daily_20261211b_audit.py`` on the 3D demo scene
of ``daily-20261210``: nothing of the puppet engine loads, the changed modules import, the 3D engine
loads, shape layers either drawn from 「新建 → 形状图层 → 矩形」 or not offered (whichever this build
does), 兔白's sound bank / audio process / sound-style setting, playback moves. Offline; the pointer
and the user's desktop are not touched.

    python -X utf8 scripts/verify_daily_20261211b_headed.py --output <project>/tmp/<new folder> --timeout 600
    python -X utf8 scripts/verify_daily_20261211b_headed.py --output ... --exe <dist>/2ByteASR/2ByteASR.exe
"""
from __future__ import annotations

from verify_caption_transform_keyframes_headed import main
from verify_daily_20261210_headed import _data_on_drive_letter, _fixture


if __name__ == '__main__':
    import sys
    _data_on_drive_letter(sys.argv)
    raise SystemExit(main('daily-20261211b', _fixture, __doc__))
