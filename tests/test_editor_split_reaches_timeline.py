"""A split made in the caption editor reaches a timeline that was reading the caption tree."""
from PySide6.QtWidgets import QApplication

APP = QApplication.instance() or QApplication([])


def _tree_timeline(count=400, step=1500):
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
    from twobyteasr.projects.studio_runtime_state import state_for
    from twobyteasr.timeline.caption_revision import CaptionRevision
    from twobyteasr.timeline.studio_caption_timeline import ensure_independent_captions
    from twobyteasr.studio.studio_timeline import WaveformTimeline
    cues = [StudioCue(f'c{i}', i * step, i * step + 1200, f'第{i}条字幕，中等长度', speaker_id='S00')
            for i in range(count)]
    project = SubtitleProject(StudioMedia('unavailable.mp4', duration_ms=count * step + 2000),
                              speakers=[StudioSpeaker('S00', '主播')], cues=cues)
    ensure_independent_captions(project)
    root = CaptionRevision.capture(project)
    root.install(project)
    state_for(project).reindex_cues(project)
    timeline = WaveformTimeline()
    timeline.resize(1180, 420)
    timeline.thumbnail_requests_enabled = False
    timeline.set_project(project)
    timeline.set_visible_window(6000, 24000)
    return project, timeline


def test_editor_split_adds_the_second_half_to_a_tree_timeline():
    from twobyteasr.timeline.studio_commands import _splice_split
    project, timeline = _tree_timeline()
    try:
        assert timeline._caption_tree is not None
        assert not isinstance(timeline._timeline_cue_by_id, dict)
        cue = next(c for c in project.cues if c.id == 'c10')
        command = _splice_split(project, cue, cue.start_ms + 600, cue.text[:3], cue.text[3:], None)
        command.redo()
        right = next(c for c in project.cues if c.id.startswith('c10-split-'))
        timeline.patch_caption_index({'c10', right.id})
        index = timeline._timeline_cue_by_id
        assert right.id in index
        assert index['c10'].end_ms == cue.start_ms + 600
        assert index[right.id].start_ms == cue.start_ms + 600
        assert len(index) == len(project.cues) == 401
        assert [c.id for c in timeline._cues_by_start][10:12] == ['c10', right.id]
        # A second edit patches the list the first one made.
        later = next(c for c in project.cues if c.id == 'c20')
        command = _splice_split(project, later, later.start_ms + 500, later.text[:2], later.text[2:], None)
        command.redo()
        second = next(c for c in project.cues if c.id.startswith('c20-split-'))
        timeline.patch_caption_index({'c20', second.id})
        assert second.id in timeline._timeline_cue_by_id and len(timeline._timeline_cue_by_id) == 402
    finally:
        timeline.close()
