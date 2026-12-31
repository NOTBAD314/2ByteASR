"""The published timeline is authoritative even if an edit leaves the decoder on the same sample."""
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication
from tests.test_clip_speed import Film
from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
from tests.test_event_retime_selection import desk, pick, apply, settle
from twobyteasr.timeline.studio_edit_sequence import timeline_duration_ms
from twobyteasr.studio.studio_ui import format_timeline_timecode


@pytest.fixture(params=['single', 'longer_music'])
def film(request, tmp_path):
    app = QApplication.instance() or QApplication([])
    if request.param == 'longer_music':
        # The shared three-cut fixture has an actual 60-second BGM clip.
        other = Film(tmp_path)
        yield other
        other.stack.clear()
    else:
        project = SubtitleProject(StudioMedia(str(tmp_path/'clip.mp4'),duration_ms=12000,width=320,height=180))
        project.validate()
        project.media_pool[0].video_metadata.update(has_video=True, fps=60, width=320, height=180)
        project.media_pool[0].audio_metadata.update(has_audio=True)
        yield SimpleNamespace(project=project, main=project.video_tracks[0].clips)
    app.processEvents()


def test_paused_project_clock_is_current_after_second_edit_undo_and_redo(desk):
    page, timeline, card, ids = desk
    timeline.set_playhead(384)
    pick(timeline, ids, linked=True)
    card.refresh()
    def check(duration):
        # Fixed-rate editing commits nearest ms independently at each cut,
        # as in test_retime_precision. One 12 s clip differs from 3 x 4 s.
        expected = [duration] if len(ids) == 1 else [500 if duration == 1500 else 2667] * 3
        clips = page.project.video_tracks[0].clips
        assert [c.timeline_out_ms-c.timeline_in_ms for c in clips] == expected
        assert clips[-1].timeline_out_ms == sum(expected)
        assert all(c.timeline_out_ms == d.timeline_in_ms for c, d in zip(clips, clips[1:]))
        total = duration if len(ids) == 1 else 60000
        assert timeline_duration_ms(page.project) == total
        assert page._timeline_duration_label_ms == total
        assert not page.session.runtime.subscriber_errors
        assert page.timecode_input.text() == format_timeline_timecode(timeline.playhead_ms)
    apply(card, 8.)
    check(1500)
    card.refresh()
    apply(card, 1.5)
    check(8000)
    page.undo_stack.undo()
    settle()
    check(1500)
    page.undo_stack.redo()
    settle()
    check(8000)


def test_expanding_a_clip_maps_the_cursor_past_its_previous_end(desk):
    page, t, card, ids = desk
    t.set_playhead(10560)
    pick(t, ids, linked=True)

    def at(ms):
        assert t.playhead_ms == ms
        assert page.timecode_input.text() == format_timeline_timecode(ms)
        assert page.position_label.text() == format_timeline_timecode(ms)
        assert not page.session.runtime.subscriber_errors

    for rate, expected in ((8., 1320), (1., 10560), (.5, 21120)):
        card.refresh()
        apply(card, rate)
        at(expected)
    page.undo_stack.undo()
    settle()
    at(10560)
    page.undo_stack.redo()
    settle()
    at(21120)
