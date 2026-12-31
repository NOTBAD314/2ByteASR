"""An autosave written from packed tracks still refuses a recovery that lost a clip."""
from __future__ import annotations

from uuid import uuid4

import pytest

from tests.test_unified_background import studio
from twobyteasr.projects import unified_storage as store
from twobyteasr.projects.media_graph_integrity import graph_counts, validate_autosave_integrity
from twobyteasr.projects.studio_project import load_project
from twobyteasr.projects.unified_background import capture_background


@pytest.fixture
def recovered(studio):
    page, project, core = studio
    snapshot = capture_background(page, project, 3, storage=True)
    path, phases = store.save_shutdown_recovery(snapshot, page.session.project_path, uuid4().hex)
    return page, project, core, path


def test_recovery_reopens_the_edited_project(recovered):
    page, project, core, path = recovered
    assert path != page.session.project_path
    copy = load_project(path)
    assert [c.start_ms for c in copy.cues] == [c.start_ms for c in project.cues]
    assert copy.video_tracks[0].clips[1].timeline_in_ms == 2000
    payload = store.decode(path.read_bytes())
    envelope = payload['autosave']['media_graph_integrity']
    assert envelope == dict(counts=graph_counts(payload), sealed=True)


def test_a_lost_clip_or_track_is_refused(recovered):
    payload = store.decode(recovered[3].read_bytes())
    assert validate_autosave_integrity(payload)['sealed']
    clip = payload['video_tracks'][0]['clips'].pop()
    with pytest.raises(ValueError, match='恢复快照'):
        validate_autosave_integrity(payload)
    payload['video_tracks'][0]['clips'].append(clip)
    payload['audio_tracks'].pop()
    with pytest.raises(ValueError, match='恢复快照'):
        validate_autosave_integrity(payload)


def test_a_changed_byte_in_the_checkpoint_is_refused(recovered):
    raw = bytearray(recovered[3].read_bytes())
    raw[len(raw) // 2] ^= 1
    with pytest.raises(ValueError):
        store.decode(bytes(raw))
