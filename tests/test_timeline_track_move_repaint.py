"""A caption moved to another speaker's track leaves nothing behind on the track it left.

2026-12-13 (user video): lines dragged to another track and back, then Ctrl+Z, showed on both
tracks until something redrew the whole timeline. After a reindexing edit the timeline redrew
only the row each caption is on now, so the cached picture kept the old row's drawing.
"""
import numpy as np
from PySide6.QtWidgets import QApplication

from tests.layer_parity import SIZE, write_movie
from tests.studio_layers import opened


def _subtitle_rows(timeline):
    """The subtitle rows of the timeline as an RGB array (video and sound rows load on their own)."""
    QApplication.processEvents()
    rows = list(timeline._track_layout()[0].values())
    top, bottom = int(min(r.top() for r in rows)), int(max(r.bottom() for r in rows))
    image = timeline.grab().toImage()
    ratio = image.devicePixelRatio()
    image = image.copy(0, int(top*ratio), image.width(), int((bottom-top)*ratio)).convertToFormat(image.Format.Format_RGB888)
    return np.frombuffer(image.constBits(), np.uint8, image.sizeInBytes()).reshape(
        image.height(), image.bytesPerLine())[:, :image.width()*3].reshape(image.height(), image.width(), 3).copy()


def _stale_pixels(timeline):
    shown = _subtitle_rows(timeline)
    timeline.update()               # the whole widget: the cached picture is drawn anew
    return int((shown != _subtitle_rows(timeline)).any(axis=2).sum())


def test_moving_lines_between_tracks_and_undo_leave_no_ghost(tmp_path, monkeypatch):
    from twobyteasr.projects.document_read import read_cues
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
    from twobyteasr.projects.studio_project_controller import save_project
    from twobyteasr.timeline.timeline_cue_gesture import CueInterval
    movie = write_movie(tmp_path/'film.mkv', frames=250)
    cues = [StudioCue(f'c{i}', 200+i*800, 980+i*800, f'字幕{i}', speaker_id='S00' if i % 3 == 0 else 'S01')
            for i in range(10)]
    project = SubtitleProject(media=StudioMedia(str(movie), movie.name, 10000, 'tracks', width=SIZE[0], height=SIZE[1]),
                              cues=cues, speakers=[StudioSpeaker('S00', '甲'), StudioSpeaker('S01', '乙')])
    project.validate()
    with opened(save_project(project, tmp_path/'tracks.2byteproj'), monkeypatch) as page:
        timeline = page.timeline
        assert _stale_pixels(timeline) == 0
        rows = {row.id: row for row in read_cues(page.project)}
        def move(ids, speaker):
            page.cue_controller.commit_timeline_edit(
                {key: CueInterval(rows[key].start_ms, rows[key].end_ms, speaker) for key in ids})
        def speakers(ids):
            shown = {cue.id: cue.speaker_id for cue in timeline._cues_intersecting(0, 10000)}
            return [shown[key] for key in ids]
        steps = []
        move(['c1', 'c2'], 'S00')
        steps.append(('to the other track', speakers(['c1', 'c2']), _stale_pixels(timeline)))
        move(['c1', 'c2'], 'S01')
        steps.append(('back', speakers(['c1', 'c2']), _stale_pixels(timeline)))
        page.undo_stack.undo()
        steps.append(('undo', speakers(['c1', 'c2']), _stale_pixels(timeline)))
        page.undo_stack.redo()
        steps.append(('redo', speakers(['c1', 'c2']), _stale_pixels(timeline)))
        page.undo_stack.undo()
        page.undo_stack.undo()
        steps.append(('undo both', speakers(['c1', 'c2']), _stale_pixels(timeline)))
        assert [(name, where) for name, where, _ in steps] == [
            ('to the other track', ['S00', 'S00']), ('back', ['S01', 'S01']), ('undo', ['S00', 'S00']),
            ('redo', ['S01', 'S01']), ('undo both', ['S01', 'S01'])]

        assert not [(name, stale) for name, _, stale in steps if stale], steps
