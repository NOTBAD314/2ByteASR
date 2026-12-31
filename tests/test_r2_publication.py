"""Windows equivalents of timeline_lab D21 (stale hint) and D22 (competing saves)."""
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest

from tests.test_autosave_single_encode import _project
from twobyteasr.projects import studio_project as sp
from twobyteasr.projects.project_disk import writing
from twobyteasr.projects.project_read_cache import identity
from twobyteasr.projects.studio_revisions import StudioRevisionStore


@pytest.mark.parametrize('cut', [0, 300, -200, None])
def test_damaged_autosave_preserving_time_is_not_offered(tmp_path, cut):
    path = tmp_path / 'film.2byteproj'
    p = _project()
    sp.save_project(p, path)
    os.utime(path, (100, 100))
    kept = path.read_bytes()
    p.cues[0].text = 'new words'
    point, _ = sp.save_autosave_revision(StudioRevisionStore(p).refresh_persistence(2),
                                         path, session_id='check')
    assert sp.recoverable_autosave(path) == point
    data, at = point.read_bytes(), point.stat().st_mtime_ns
    point.write_bytes(data[:cut] if cut is not None else b'!' + data[1:])
    os.utime(point, ns=(at, at))
    assert sp.recoverable_autosave(path) is None
    assert point.exists() and path.read_bytes() == kept


def test_version_checked_inside_cross_process_lock(tmp_path):
    path = tmp_path / 'film.2byteproj'
    path.write_bytes(b'original')
    child = """
import sys
from pathlib import Path
from twobyteasr.projects.project_disk import writing, SaveConflictError
from twobyteasr.projects.project_read_cache import identity
p=Path(sys.argv[1])
old=identity(p)
p.with_suffix('.waiting').touch()
try:
    with writing(p, old):
        p.write_bytes(b'stale')
except SaveConflictError:
    sys.exit(0)
sys.exit(2)
"""
    process = None
    try:
        with writing(path, identity(path)):
            process = subprocess.Popen([sys.executable,'-B','-c',child,str(path)])
            until=time.monotonic()+12
            while not path.with_suffix('.waiting').exists() and time.monotonic()<until:
                assert process.poll() is None
                time.sleep(.02)
            assert path.with_suffix('.waiting').exists()
            time.sleep(.15)
            assert process.poll() is None
            path.write_bytes(b'updated by the first writer')
        assert process.wait(timeout=8) == 0
        assert path.read_bytes() == b'updated by the first writer'
    finally:
        if process and process.poll() is None:
            process.kill()
            process.wait(timeout=5)
