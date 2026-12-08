"""An edit while playback is followed patches the wider picture to exactly the full redraw."""
import time

import pytest

from tests.test_timeline_static_damage import _picture, _project, _timeline

DPRS = (1.0, 1.25, 1.75)


def _follow(timeline):
    timeline._thumbnails.paused = True
    timeline._follow_active_until = time.perf_counter() + 60


def _full(timeline, dpr):
    timeline.update()
    image = _picture(timeline, dpr)
    assert 'static_damage_patch' not in timeline._last_paint_stats
    assert timeline._static_timeline_cache[3][3] > 0        # drawn with overscan
    return image


def _moved_then_edited(timeline, dpr, edit, moved):
    """(patched picture, full redraw at the same start) after playback moved ``moved`` ms."""
    start = timeline.visible_start_ms
    _full(timeline, dpr)
    timeline.visible_start_ms = start + moved
    edit()
    patched = _picture(timeline, dpr)
    assert timeline._last_paint_stats.get('static_damage_patch'), timeline._last_paint_stats
    timeline.visible_start_ms = start
    return patched, _full(timeline, dpr)


@pytest.mark.parametrize('dpr', DPRS)
@pytest.mark.parametrize('moved', (0, 1234, 6000))
@pytest.mark.parametrize('key', ('c9', 'c24'))         # in view, and still in the overscan
def test_caption_edit_while_followed(dpr, moved, key):
    project = _project()
    timeline = _timeline(project)
    try:
        _follow(timeline)

        def edit():
            cue = next(c for c in project.cues if c.id == key)
            cue.text = '改过的文字'
            project.generation_metadata['translations'][key] = 'Edited'
            timeline.invalidate_cue(key)
        patched, full = _moved_then_edited(timeline, dpr, edit, moved)
        assert patched == full
    finally:
        timeline.close()


@pytest.mark.parametrize('dpr', DPRS)
def test_widget_update_is_moved_into_the_picture(dpr):
    project = _project()
    timeline = _timeline(project)
    try:
        _follow(timeline)

        def edit():
            cue = next(c for c in project.cues if c.id == 'c10')
            cue.text = '另一句'
            timeline._text_layout_cache.pop('c10', None)
            left, right = timeline._time_to_x(cue.start_ms), timeline._time_to_x(cue.end_ms)
            from PySide6.QtCore import QRectF
            viewport = timeline._track_viewport()
            timeline.update(QRectF(left - 8, viewport.top(), right - left + 16, viewport.height()).toAlignedRect())
        patched, full = _moved_then_edited(timeline, dpr, edit, 3210)
        assert patched == full
    finally:
        timeline.close()


def test_geometry_is_restored():
    timeline = _timeline(_project())
    try:
        _follow(timeline)
        _full(timeline, 1.0)
        timeline.visible_start_ms += 900
        before = timeline.visible_start_ms, timeline.visible_duration_ms, timeline._content_right()
        timeline.invalidate_cue('c9')
        _picture(timeline, 1.0)
        assert before == (timeline.visible_start_ms, timeline.visible_duration_ms, timeline._content_right())
    finally:
        timeline.close()
