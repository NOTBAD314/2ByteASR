from pathlib import Path
import shutil
import sys

import pytest

LAB = Path(__file__).resolve().parent.parent
if str(LAB) not in sys.path:
    sys.path.insert(0, str(LAB))


@pytest.fixture(scope='session')
def media(tmp_path_factory):
    from mtlab import ff
    try:
        ff.tool('ffmpeg'), ff.tool('ffprobe')
    except FileNotFoundError as error:
        pytest.skip(f'未執行：{error}')
    folder = tmp_path_factory.mktemp('media')
    yield folder
    shutil.rmtree(folder, ignore_errors=True)
