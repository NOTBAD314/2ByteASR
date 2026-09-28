from types import SimpleNamespace

import pytest
from twobyteasr.studio_canvas_edit import StudioCanvasEditMixin
from twobyteasr.studio_project import StudioCue, StudioMedia, SubtitleProject


def page_at(position, *, paused=False, selected="old"):
    project = SubtitleProject(media=StudioMedia("synthetic.mp4", duration_ms=8000), cues=[
        StudioCue("old", 0, 1000, "旧字幕", "S1"),
        StudioCue("now", 1000, 3000, "当前字幕", "S1"),
        StudioCue("overlap", 2000, 3000, "第二轨", "S2"),
    ])
    calls = []
    page = SimpleNamespace(project=project, _review_mode=False, _canvas_editor=None,
        selected_cue_id=selected, _subtitle_track_visibility={},
        timeline=SimpleNamespace(hidden_speakers=set(), locked_speakers=set(), selected_track_header=None),
        video=SimpleNamespace(playback_position_snapshot=lambda: SimpleNamespace(presentation_media_ms=position, paused=paused),
                              set_paused=lambda value: calls.append(("pause", value))),
        _sync_play_button=lambda value: None,
        save_state=SimpleNamespace(setText=lambda text: calls.append(("status", text))))
    def select(cue_id):
        page.selected_cue_id = cue_id
        calls.append(("select", cue_id))
    page.select_cue = select
    page._begin_canvas_inline_edit = lambda: calls.append(("edit", page.selected_cue_id))
    return page, calls


@pytest.mark.parametrize("paused", [False, True])
@pytest.mark.parametrize("selected", ["old", ""])
def test_e_targets_clock_not_old_selection(paused, selected):
    page, calls = page_at(1500, paused=paused, selected=selected)
    StudioCanvasEditMixin._edit_subtitle_at_playhead(page)
    assert calls[-2:] == [("select", "now"), ("edit", "now")]
    assert (("pause", True) in calls) is not paused


@pytest.mark.parametrize("position,expected", [(999, "old"), (1000, "now"), (3000, None), (7000, None)])
def test_half_open_boundaries_and_gap_never_edit_old_cue(position, expected):
    page, calls = page_at(position)
    StudioCanvasEditMixin._edit_subtitle_at_playhead(page)
    assert [value for event, value in calls if event == "edit"] == ([expected] if expected else [])


def test_overlap_prefers_explicit_track_and_respects_hidden_locked():
    page, calls = page_at(2500)
    page.timeline.selected_track_header = ("subtitle", "S2")
    StudioCanvasEditMixin._edit_subtitle_at_playhead(page)
    assert calls[-1] == ("edit", "overlap")
    page.timeline.locked_speakers.add("S2")
    calls.clear()
    StudioCanvasEditMixin._edit_subtitle_at_playhead(page)
    assert not any(event == "edit" for event, value in calls)
    page.timeline.hidden_speakers.add("S2")
    StudioCanvasEditMixin._edit_subtitle_at_playhead(page)
    assert calls[-1] == ("edit", "now")


def test_review_keeps_locked_candidate_and_existing_editor_keeps_identity():
    for mode in ("review", "editor"):
        page, calls = page_at(2500)
        page._review_mode = mode == "review"
        page._canvas_editor = object() if mode == "editor" else None
        StudioCanvasEditMixin._edit_subtitle_at_playhead(page)
        assert calls == [("edit", "old")]


def test_cut_sequence_targets_project_time_not_source_time():
    from twobyteasr.studio_edit_sequence import delete_timeline_range, ensure_edit_sequence, replace_runtime_sequence, source_cue_id_of
    page, calls = page_at(500, paused=True)
    sequence = ensure_edit_sequence(page.project)
    replace_runtime_sequence(page.project, delete_timeline_range(sequence, 0, 1000))
    StudioCanvasEditMixin._edit_subtitle_at_playhead(page)
    assert source_cue_id_of(calls[-1][1]) == "now"


@pytest.mark.parametrize('position', [0, 1500, 3500, 7500])
@pytest.mark.parametrize('paused', [True, False])
def test_explicit_selection_precedes_playhead_even_in_gap(position, paused):
    page,calls=page_at(position,paused=paused,selected='old')
    page.cue_controller=SimpleNamespace(explicit_edit_target=lambda:page.project.cues[0])
    StudioCanvasEditMixin._edit_subtitle_at_playhead(page)
    assert calls==[('edit','old')]


def test_explicit_locked_target_never_falls_through_to_other_cue():
    page,calls=page_at(2500)
    page.cue_controller=SimpleNamespace(explicit_edit_target=lambda:page.project.cues[0])
    page.timeline.locked_speakers={'S1'}
    StudioCanvasEditMixin._edit_subtitle_at_playhead(page)
    assert not any(event=='edit' for event,value in calls)
