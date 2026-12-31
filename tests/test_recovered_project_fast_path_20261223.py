"""A project restored from its autosave edits on the same fast path as one opened normally."""
import os
from types import SimpleNamespace

import pytest

from tests.test_managed_recognition_project_20261207 import recognised
from tests.test_managed_text_edits_20261207 import owner
from twobyteasr.projects import studio_project as sp
from twobyteasr.projects.document_read import root_of
from twobyteasr.projects.project_open_preparation import prepare
from twobyteasr.projects.save_ownership import bind_studio_reader
from twobyteasr.projects.studio_project_controller import StudioProjectController


def left_behind(tmp_path, sidecar):
    """What an unclean exit leaves: an autosave newer than the formal file."""
    path = sp.save_project(recognised(3), tmp_path / 'project.2byteproj')
    newer = sp.load_project(path)
    newer.cues[0].text = '恢复出来的文字'
    candidate = sp.save_autosave(newer, path)
    if not sidecar:                 # written by an older version
        candidate.with_name(candidate.stem + '.fingerprint.json').unlink()
    os.utime(path, ns=(path.stat().st_atime_ns, path.stat().st_mtime_ns - 10 ** 9))
    return path


def restored(path):
    """The Studio's own order: reader thread, bind, recovery decision, bind."""
    project = sp.load_project(path, defer_caption_index=True)
    prepare(project, recovery_path=path)
    inspection = project._recovery_inspection
    prepare(inspection.recovered)
    bind_studio_reader(project)
    page = SimpleNamespace(_studio_trace=lambda *a, **k: None, _studio_preferences=lambda: {'recovery_policy': 'auto'})
    result, recovered = StudioProjectController._resolve_project_recovery.__wrapped__(
        StudioProjectController(page, SimpleNamespace()), path, project, single_shot_fn=lambda *a: None)
    assert recovered
    bind_studio_reader(result)
    return result


@pytest.mark.parametrize('sidecar', [True, False])
def test_recovered_project_is_managed(tmp_path, sidecar):
    project = restored(left_behind(tmp_path, sidecar))
    assert not owner(project).legacy and owner(project).studio_bound
    assert root_of(project) is not None
    assert next(iter(root_of(project).tree)).text == '恢复出来的文字'


def test_a_project_borrowed_before_binding_can_still_be_taken_back(tmp_path):
    project = sp.load_project(sp.save_project(recognised(3), tmp_path / 'p.2byteproj'))
    project.cues                    # a plain reader came first
    assert owner(project).legacy
    bind_studio_reader(project)
    assert owner(project).studio_bound      # what studio/caption_ownership asks before it starts
