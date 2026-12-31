"""Regression for ownership loss between the pointer preview and release."""
import pytest

from tests.test_p8_core import desk, stamp
from twobyteasr.timeline.caption_revision import current
from twobyteasr.timeline.studio_clip_edit import preview_clip_edit


def test_drag_preserves_caption_owner_through_release(desk):
    project = desk.project
    root = current(project)
    owner = vars(project)["_formal_owner"]
    assert root is not None and not owner.legacy
    before = stamp(desk)
    drag = dict(track_id="V1", clip_id="v1", mode="trim_left",
                origin_in=4000, origin_out=8000, preview_out=8000)
    for start in (4100, 4250, 4400):
        videos, audios, _, _ = preview_clip_edit(project, dict(drag, preview_in=start))
        assert videos[0].clips[1].timeline_in_ms == start
        assert audios[0].clips[1].timeline_in_ms == start
        assert audios[1] == project.audio_tracks[1]
        assert current(project) is root and not owner.legacy
    with pytest.raises(ValueError):
        preview_clip_edit(project, dict(drag, preview_in=8100))
    assert current(project) is root and not owner.legacy
    assert stamp(desk) == before
    desk._video_clip_trim_committed("V1", "v1", 4400, 8000)
    assert desk.core.last_receipt["intent"] == "trim_start"
    assert current(project) is root and not owner.legacy
    assert desk.core.client.revision == desk.undo_stack.index() == 1
    desk.undo_stack.undo()
    assert desk.check() == before[5]
