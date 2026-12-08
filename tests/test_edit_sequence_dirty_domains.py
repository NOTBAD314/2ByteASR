"""EditSequenceCommand marks MEDIA_POOL only when the media pool really changes.

MEDIA_POOL makes the Studio rescan every pool asset for waveforms
(``studio_ui`` -> ``_generate_project_waveforms``). A razor, ripple or
segment delete inside one recording changes V1 clips, not the pool.
"""

import copy

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.projects.studio_runtime_state import DirtyDomain, state_for
from twobyteasr.timeline import studio_edit_commands as se


def _project():
    project = SubtitleProject(
        StudioMedia("D:/game.mp4", duration_ms=60000),
        speakers=[StudioSpeaker("S1", "One")],
        cues=[StudioCue(f"c{i}", i * 3000, i * 3000 + 2000, f"第{i}句", "S1") for i in range(15)],
    )
    project.validate()
    state_for(project)
    return project


def _dirty_of(project, command, *, undo=False):
    command.redo()
    redo = state_for(project).last_delta.dirty
    command.undo()
    return redo, state_for(project).last_delta.dirty


def test_razor_ripple_and_segment_delete_do_not_touch_the_media_pool():
    project = _project()
    pool = copy.deepcopy(project.media_pool)
    razor = se.razor_video_command(project, 20000)
    redo, undo = _dirty_of(project, razor)
    for dirty in (redo, undo):
        assert dirty & DirtyDomain.VIDEO_TRACKS
        assert not dirty & DirtyDomain.MEDIA_POOL
    razor.redo()
    ripple = se.ripple_trim_command(project, "end", 10000)
    for dirty in _dirty_of(project, ripple):
        assert dirty & DirtyDomain.SEQUENCE_STRUCTURE
        assert not dirty & DirtyDomain.MEDIA_POOL
    segment = se.sequence_of(project).segments[0].id
    delete = se.delete_video_segments_command(project, [segment])
    for dirty in _dirty_of(project, delete):
        assert not dirty & DirtyDomain.MEDIA_POOL
    assert project.media_pool == pool


def test_a_sequence_that_brings_in_a_new_recording_marks_the_media_pool():
    project = _project()
    after = copy.deepcopy(se.sequence_of(project))
    after.segments[0].source_path = "D:/other-recording.mp4"
    assets = len(project.media_pool)
    command = se.EditSequenceCommand(project, after, None, "use another recording")
    command.redo()
    assert len(project.media_pool) == assets + 1
    assert state_for(project).last_delta.dirty & DirtyDomain.MEDIA_POOL
    command.undo()
    # Undo puts V1 back on the first recording: the assets V1 plays change.
    assert state_for(project).last_delta.dirty & DirtyDomain.MEDIA_POOL
