"""Real-window check of the fourth 12-11 daily: review progress, 联网补充核验 and the rest since 17:30.

Starts the real app (this source tree, or a packaged ``--exe``) on a private desktop with an
isolated data folder and runs ``twobyteasr/acceptance/daily_20261211d_audit.py`` on the home page, the progress page and the 3D demo scene of ``daily-20261210``.
Offline, no text AI and no recognition; the pointer and the user's desktop are not touched.

    python -X utf8 scripts/verify_daily_20261211d_headed.py --output <project>/tmp/<new folder> --timeout 300
    python -X utf8 scripts/verify_daily_20261211d_headed.py --output ... --exe <dist>/2ByteASR/2ByteASR.exe
"""
from __future__ import annotations

from verify_caption_transform_keyframes_headed import main
from verify_daily_20261210_headed import _data_on_drive_letter, _fixture


if __name__ == '__main__':
    import sys
    _data_on_drive_letter(sys.argv)
    raise SystemExit(main('daily-20261211d', _fixture, __doc__))
