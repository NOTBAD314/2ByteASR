"""Before pool reuse kept the marker, an earlier placement could be identifiable only by its media."""
from copy import deepcopy

import pytest

from .test_nested_instances import make_nest, renderer, source
from twobyteasr.projects.studio_project import VideoClip, VideoTrack
from twobyteasr.timeline import nested_instances as ops, nested_sequences as nests


def older_project(folder):
    project, sid = make_nest(folder)
    old = VideoClip('old-reuse', source(project, sid).asset_id, 0, 2000, 2400, 4400, audio_enabled=False)
    project.video_tracks.append(VideoTrack('old', '副画面', [old]))
    project.validate()
    return project, sid, old


def test_picture_only_legacy_use_is_counted_without_mutating_the_original(tmp_path):
    project, sid, old = older_project(tmp_path)
    effects = deepcopy(old.effects)
    rows, _ = ops.impact(project, sid)
    assert len(rows) == 2 and rows[-1][1].id == old.id
    assert ops.host(project, 'old', old.id)[2] == sid
    assert len(nests.host_clips(project, sid)) == 2
    assert old.effects == effects and not nests.nest_id(old.effects)


def test_unmarked_locked_placement_cannot_be_replaced_by_a_shared_edit(tmp_path):
    project, sid, old = older_project(tmp_path)
    project.video_tracks[-1].locked = True
    child = nests.subproject(project, sid)
    child.video_tracks[-1].clips[0].transform.opacity = .2
    with pytest.raises(ValueError, match='锁定'):
        nests.write_back_command(project, sid, child, render=renderer(tmp_path))
    project.video_tracks[-1].locked = False
    command, _ = ops.unique(project, 'old', old.id)
    command.redo()
    assert ops.host(project, 'old', old.id)[2] != sid
    command.undo()
    assert not nests.nest_id(project.video_tracks[-1].clips[0].effects)
