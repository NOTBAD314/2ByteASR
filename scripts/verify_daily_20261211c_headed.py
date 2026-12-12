"""Real-window check of the third 12-11 daily: 兔白's model pairings and the FireRed silence fix.

Starts the real app (this source tree, or a packaged ``--exe``) on a private desktop with an
isolated data folder and runs ``twobyteasr/acceptance/daily_20261211c_audit.py`` on the home page.
Offline, no text AI and no recognition; the pointer and the user's desktop are not touched.

    python -X utf8 scripts/verify_daily_20261211c_headed.py --output <project>/tmp/<new folder> --timeout 300
    python -X utf8 scripts/verify_daily_20261211c_headed.py --output ... --exe <dist>/2ByteASR/2ByteASR.exe
"""
from __future__ import annotations

from verify_caption_transform_keyframes_headed import _fixture, main
from verify_daily_20261210_headed import _data_on_drive_letter


if __name__ == '__main__':
    import sys
    _data_on_drive_letter(sys.argv)
    raise SystemExit(main('daily-20261211c', _fixture, __doc__))
