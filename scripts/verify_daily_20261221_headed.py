"""Real-window check of the 12-21 daily: the new looks, the library shelf and local translation ship and open.

Starts the real app (this source tree, or a packaged ``--exe``) on a private desktop with an isolated data folder and
runs ``twobyteasr/acceptance/daily_20261221_audit.py``. Offline; the pointer and the user's desktop are not touched.

    python -X utf8 scripts/verify_daily_20261221_headed.py --output <checkout on C:>/tmp/<new folder> --timeout 400
    python -X utf8 scripts/verify_daily_20261221_headed.py --output ... --exe <dist>/2ByteASR/2ByteASR.exe
"""
from __future__ import annotations

import sys

from verify_caption_transform_keyframes_headed import _fixture, main
from verify_daily_20261210_headed import _data_on_drive_letter


if __name__ == '__main__':
    _data_on_drive_letter(sys.argv)
    raise SystemExit(main('daily-20261221', _fixture, __doc__))
