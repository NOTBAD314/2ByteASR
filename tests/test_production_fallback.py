"""Recovery without a Rust receipt must respect the same file boundaries."""
import json

import pytest

from tests.test_project_file_survives import desk, pump, recovery, retype, saved, seal, words
from twobyteasr.diagnostics.save_trace import SaveTrace
from twobyteasr.projects.persistence_queue import SaveRequest, queue_for
from twobyteasr.projects.studio_project import load_project, save_autosave_revision
from twobyteasr.projects.unified_background import BackgroundRevision, capture_recovery
from twobyteasr.projects.unified_storage import save_shutdown_recovery
from twobyteasr.storage.studio_checkpoint import NewerProject
from twobyteasr.studio.document_client import WorkerLost


def _fallback(desk, monkeypatch, route):
    def lost(*args, **kwargs):
        raise WorkerLost('worker unavailable')



    if route == 'lost':
        monkeypatch.setattr(desk.session, 'freeze', lost)
    else:
        monkeypatch.setattr(BackgroundRevision, 'resolve', lost)
    snapshot = capture_recovery(desk.page, desk.project, 200)
    if route == 'lost':
        assert not isinstance(snapshot, BackgroundRevision)
        return save_autosave_revision(snapshot, desk.path, session_id='one')[0]
    if route == 'shutdown':
        return save_shutdown_recovery(snapshot, desk.path, 'one')[0]
    outcomes = []
    queue_for(desk.page).submit(SaveRequest('recovery', snapshot, desk.path, SaveTrace(),
                                            session_id='one'), outcomes.append)
    assert pump(6, until=lambda: bool(outcomes))
    if outcomes[0].error:
        raise outcomes[0].error
    return outcomes[0].path


@pytest.mark.parametrize('route', ['lost', 'shutdown', 'queue'])
def test_projection_does_not_replace_a_newer_recovery(desk, monkeypatch, route):
    saved(desk, 'one')
    point = recovery(desk, 100)
    original = point.read_bytes()
    later = b'2BYTES02' + original[8:] if route == 'lost' else seal(original, min_reader=2)
    point.write_bytes(later)
    with pytest.raises(NewerProject):
        _fallback(desk, monkeypatch, route)
    assert point.read_bytes() == later


@pytest.mark.parametrize('route', ['lost', 'shutdown', 'queue'])
def test_projection_preserves_opened_extensions(desk, monkeypatch, route):
    path = saved(desk, 'one')
    desk.close()
    source = seal(path.read_bytes(), fields={'mood': 'happy'}, weather={'monday': 'rain'})
    path.write_bytes(source)
    desk._sit(load_project(path))
    desk.push(lambda project: retype(project, 0, 'unsaved change'))
    point = _fallback(desk, monkeypatch, route)
    assert path.read_bytes() == source
    assert json.loads(point.read_bytes())['autosave']['unverified_projection'] is True
    restored = load_project(point)
    assert words(restored)[0] == 'unsaved change'
    assert json.loads(restored._checkpoint_extensions) == {
        'fields': {'mood': 'happy'}, 'weather': {'monday': 'rain'}}


@pytest.mark.parametrize("failure", ["error", "short_digest", "timeout"])
@pytest.mark.parametrize("route", ["shutdown", "queue"])
def test_rejected_receipt_leaves_previous_point_untouched(desk, monkeypatch, tmp_path, failure, route):
    from twobyteasr.projects.unified_document import FrozenTicket
    saved(desk, 'one')
    point = recovery(desk, 100)
    original = point.read_bytes()
    desk.push(lambda project: retype(project, 0, 'new proposed text'))
    snapshot = capture_recovery(desk.page, desk.project, 200)
    bad = tmp_path / "bad"
    bad.mkdir()
    if failure == "timeout":
        def expired(self):
            raise TimeoutError("fixture")
        monkeypatch.setattr(FrozenTicket, "read", expired)
    else:
        (bad / ("error" if failure == "error" else "sha256")).write_text("bad")
        monkeypatch.setattr(snapshot.ticket, "_path", bad)
    expected = {"error": OSError, "timeout": TimeoutError, "short_digest": ValueError}[failure]
    if route == "shutdown":
        with pytest.raises(expected):
            save_shutdown_recovery(snapshot, desk.path, 'one')
    else:
        outcomes = []
        queue_for(desk.page).submit(SaveRequest('recovery', snapshot, desk.path, SaveTrace(),
                                               session_id='one'), outcomes.append)
        assert pump(6, until=lambda: bool(outcomes))
        assert isinstance(outcomes[0].error, expected)
    assert point.read_bytes() == original
