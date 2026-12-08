"""After a ripple the picture slides along at once; the settling redraw is exact again."""
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtGui import QUndoStack

from tests.test_managed_recognition_project_20261207 import app, opened, recognised  # noqa: F401
from tests.test_timeline_followed_damage_20261207 import _follow
from tests.test_timeline_static_damage import _picture, _timeline
from twobyteasr.projects.studio_project import AudioClip, AudioTrack, save_project
from twobyteasr.projects.studio_runtime_state import state_for
from twobyteasr.studio.timeline_static_ripple import _row_followed
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command

CUT = (12_000, 13_500)


def _opened(tmp_path, music=False):
    source = recognised(3)
    if music:
        source.audio_tracks.append(AudioTrack('M1', 'Music', clips=[
            AudioClip(f'm{i}', source.audio_tracks[0].clips[0].asset_id, 0, 3000, i*5000, i*5000+3000) for i in range(8)]))
    return opened(save_project(source, tmp_path/'slide.2byteproj'))


def _difference(a, b):
    """Share of sampled pixels that differ clearly."""
    assert a.size() == b.size()
    pairs = [(a.pixelColor(x, y), b.pixelColor(x, y)) for y in range(0, a.height(), 5) for x in range(0, a.width(), 3)]
    return sum(max(abs(p.red()-q.red()), abs(p.green()-q.green()), abs(p.blue()-q.blue())) > 60 for p, q in pairs) / len(pairs)


def _full(timeline, dpr):
    timeline.update()
    return _picture(timeline, dpr)


def _publish(timeline, project):
    assert timeline.publish_caption_view(state_for(project))


@pytest.mark.parametrize('followed', (False, True))
@pytest.mark.parametrize('dpr', (1.0, 1.25, 1.75))
@pytest.mark.parametrize('cut', (CUT, (3_000, 4_000)))         # in view, and before it
def test_picture_slides_and_settles(tmp_path, dpr, followed, cut):
    project = _opened(tmp_path)
    timeline, stack = _timeline(project), QUndoStack()
    try:
        if followed:
            _follow(timeline)
        timeline.reindex_project()
        original = _full(timeline, dpr)
        shown = round(timeline.width()*dpr)
        crop = lambda image: image.copy(0, 0, shown, image.height())
        stack.push(ripple_ranges_command(project, [cut]))
        _publish(timeline, project)
        slid = _picture(timeline, dpr)
        assert timeline._last_paint_stats.get('static_ripple_slide'), timeline._last_paint_stats
        assert timeline._ripple_settling and timeline._static_pan_settle.isActive()
        exact = _full(timeline, dpr)
        assert not timeline._ripple_settling
        assert _difference(crop(slid), crop(exact)) < .02 < _difference(crop(original), crop(exact))
        stack.undo()
        _publish(timeline, project)
        opened_again = _picture(timeline, dpr)
        assert timeline._last_paint_stats.get('static_ripple_slide'), timeline._last_paint_stats
        assert _difference(crop(opened_again), crop(original)) < .02
        assert _full(timeline, dpr) == original
    finally:
        timeline.close()


def test_independent_audio_stays_in_place(tmp_path):
    project = _opened(tmp_path, music=True)
    timeline = _timeline(project, size=(1180, 620))
    try:
        timeline.reindex_project()
        _full(timeline, 1.0)
        QUndoStack().push(ripple_ranges_command(project, [CUT]))
        _publish(timeline, project)
        slid = _picture(timeline, 1.0)
        assert timeline._last_paint_stats.get('static_ripple_slide'), timeline._last_paint_stats
        exact = _full(timeline, 1.0)
        row = timeline._audio_track_rects()['M1'].toAlignedRect()
        assert row.top() < timeline.height()
        inner = row.adjusted(0, 2, 0, -2)
        assert _difference(slid.copy(inner), exact.copy(inner)) < .02
    finally:
        timeline.close()


def test_locked_speaker_redraws_everything(tmp_path):
    project = _opened(tmp_path)
    timeline = _timeline(project)
    try:
        timeline.reindex_project()
        _full(timeline, 1.0)
        QUndoStack().push(ripple_ranges_command(project, [CUT], locked_speakers=('S01',)))
        _publish(timeline, project)
        _picture(timeline, 1.0)
        assert not timeline._last_paint_stats.get('static_ripple_slide')
    finally:
        timeline.close()


def test_row_followed():
    old = {0, 1000, 5000, 9000}
    assert _row_followed(old, {0, 1000, 2000, 4000, 8000}, 2000, 3000, False)        # split at the cut
    assert _row_followed({0, 1000, 2000, 4000, 8000}, old, 2000, 3000, True)
    assert not _row_followed(old, old, 2000, 3000, False)
    assert not _row_followed(old, {0, 1000, 4000, 8500}, 2000, 3000, False)


def test_reapplied_bilingual_mode_redraws_only_changed_translations(tmp_path):
    project = _opened(tmp_path)
    timeline = _timeline(project)
    try:
        timeline.reindex_project()
        _full(timeline, 1.0)
        timeline.set_bilingual(True)                # first look: everything is new to it
        _picture(timeline, 1.0)
        timeline.set_bilingual(True)
        assert timeline._static_damage is None and not timeline._static_timeline_dirty
        key = timeline.visible_cues()[3].id
        project.generation_metadata['translations'][key] = 'Changed without any notice'
        timeline.set_bilingual(True)
        assert timeline._static_damage.boundingRect().width() < 300
        patched = _picture(timeline, 1.0)
        assert patched == _full(timeline, 1.0)
        # Selecting a translation is redrawn together with the next change.
        timeline.active_subtitle_layer, timeline.translation_selected_ids = 'translation', {key}
        timeline.invalidate_cue(timeline.visible_cues()[6].id)
        patched = _picture(timeline, 1.0)
        assert timeline._last_paint_stats.get('static_damage_patch')
        assert patched == _full(timeline, 1.0)
    finally:
        timeline.close()
