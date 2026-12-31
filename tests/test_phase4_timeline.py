"""A local publication must not turn a caption-only change into a media repaint."""
import pytest
from tests.test_timeline_static_damage import _project, _timeline, _full, _patched
from twobyteasr.projects.studio_project import save_project,load_project
from twobyteasr.projects.save_ownership import bind_studio_reader
from twobyteasr.projects.project_open_preparation import prepare
from twobyteasr.projects.studio_runtime_state import state_for
from twobyteasr.timeline.studio_commands import SetCueFieldsCommand,split_cue_command


@pytest.mark.parametrize("dpr", [1.0, 1.25, 1.75])
def test_damage_matches_full_for_local_edit_split_and_undo(tmp_path, monkeypatch, dpr):
    source=_project(160)
    project=load_project(save_project(source,tmp_path/"旧版.2byteproj"),defer_caption_index=True)
    prepare(project)
    bind_studio_reader(project)
    runtime=state_for(project)
    timeline=_timeline(project)
    def no_relayout():
        pytest.fail("plain text cannot remeasure track heights")
    try:
        _full(timeline,dpr)
        first=timeline._caption_tree
        assert first is not None
        edit=SetCueFieldsCommand(project,"c6",{"text":"第一行 mixed 字幕"},"编辑原文",None)
        for change in (edit.redo, edit.undo):
            change()
            delta=runtime.last_delta
            with monkeypatch.context() as m:
                m.setattr(timeline,"_sync_track_minimum_height",no_relayout)
                assert timeline.publish_caption_view(runtime,delta.affected_cue_ids)
                assert not getattr(timeline,'_caption_layout_pending',False)
                image=_patched(timeline,dpr)
            assert image==_full(timeline,dpr)
        from twobyteasr.playback.playback_plan import playback_plan
        from twobyteasr.timeline.studio_edit_sequence import runtime_of
        sequence_revision=runtime_of(project).revision
        media=playback_plan(project)
        split=split_cue_command(project,"c6",9600,"第6条", "字幕，中等长度",None)
        for change in (split.redo,split.undo,split.redo):
            change()
            delta=runtime.last_delta
            assert len(delta.local_geometry_ids)==2
            assert delta.preserves_media and playback_plan(project) is media
            assert delta.sequence_before is delta.sequence_after is None
            assert runtime_of(project).revision==sequence_revision
            assert timeline.publish_caption_view(runtime)
            image=_patched(timeline,dpr)
            assert image==_full(timeline,dpr)
    finally:
        timeline.close()
