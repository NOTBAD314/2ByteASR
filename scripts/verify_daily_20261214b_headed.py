"""Real-window check of the 12-14b daily: See-through's runtime installs from the package; AI 拆层's modules import.

Starts the real app (this source tree, or a packaged ``--exe``) on a private desktop with an isolated data folder and runs
``twobyteasr/acceptance/daily_20261214b_audit.py``. The runtime install downloads about 160 MB (and uv's Python 3.12)
into the output folder; torch is copied from this machine's runtime cache, never downloaded here. Use an output folder
on a local disk (the runtime is about 4.7 GB); the pointer and the user's desktop are not touched.

    python -X utf8 scripts/verify_daily_20261214b_headed.py --output <project>/tmp/<new folder> --timeout 600
    python -X utf8 scripts/verify_daily_20261214b_headed.py --output ... --exe <dist>/2ByteASR/2ByteASR.exe
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from verify_caption_transform_keyframes_headed import main
from verify_daily_20261214_headed import _fixture as _project

# Read before main() isolates the environment: the machine's own cached torch wheel, copied (never moved) by the audit.
SEED = (Path(os.environ.get('LOCALAPPDATA', '')) / '2ByteASR' / 'runtimes' / 'download-cache' / '2byteasr-pytorch-wheels'
        / 'torch-2.11.0+cu128-cp312-cp312-win_amd64.whl')


def _fixture(out: Path, tools: Path) -> Path:
    (out / 'see-through-seed.json').write_text(json.dumps(dict(wheel=str(SEED)), ensure_ascii=False), 'utf-8')
    return _project(out, tools)


if __name__ == '__main__':
    raise SystemExit(main('daily-20261214b', _fixture, __doc__))
