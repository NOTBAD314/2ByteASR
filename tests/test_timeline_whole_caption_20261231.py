"""A caption block on the timeline is always whole (user report of 2026-12-31: "only half of the caption").

While playback is followed, or the wheel pans, the static picture is drawn wider than the widget. The subtitle
viewport measured for the widget's own width clipped the captions in it, so the part that scrolled into view had
its rows and grid but no captions, and the caption at the old edge was cut in half.
"""
import time

import pytest
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QUndoStack

from tests.test_timeline_static_damage import APP, _picture, _project, _timeline
from twobyteasr.projects.studio_project import StudioCue
from twobyteasr.timeline.selection_scope import SelectionScope

VIEWS = ((6000, 24000), (61_300, 24_000), (120_000, 9_000), (90_250, 70_000))


def _follow(timeline):
    timeline._thumbnails.paused = True
    timeline._follow_active_until = time.perf_counter() + 60


def _fresh(timeline):
    """The picture a timeline without any history draws for the same view."""
    timeline._static_timeline_cache = None
    timeline._retained_headers = None
    timeline.update()
    return _picture(timeline, 1.0)


def _same(timeline, start, *, exact=True):
    """The picture as it stands (patched or kept) against a fresh one from the same origin."""
    shown = _picture(timeline, 1.0)
    view = timeline._static_timeline_cache[3]
    now, timeline.visible_start_ms = timeline.visible_start_ms, view[0]
    try:
        whole = _fresh(timeline)
    finally:
        timeline.visible_start_ms = now
    assert shown.size() == whole.size()
    assert shown == whole, f'stale picture at {start}'
    return shown


def _caption_columns(image, timeline, cue):
    """Share of the block's width that carries its fill, in the picture's own coordinates."""
    view = timeline._static_timeline_cache[3]
    with timeline._in_picture(view):
        rect = timeline._active_cue_rect(cue.id).toAlignedRect()
    y = rect.top() + 6
    ground = image.pixelColor(rect.center().x(), rect.top() - 4)
    inside = range(rect.left() + 6, rect.right() - 6)
    return sum(image.pixelColor(x, y) != ground for x in inside) / max(1, len(inside))


@pytest.mark.parametrize('view', VIEWS)
@pytest.mark.parametrize('bilingual', (False, True))
def test_captions_reach_the_end_of_the_wider_picture(view, bilingual):
    project = _project()
    timeline = _timeline(project)
    try:
        timeline.set_bilingual(bilingual)
        timeline.set_visible_window(*view)
        timeline.update()
        _picture(timeline, 1.0)                 # the widget's own width is measured first, as in every session
        _follow(timeline)
        timeline.update()
        image = _picture(timeline, 1.0)
        start, duration, right, extra, _ = timeline._static_timeline_cache[3]
        assert extra > 0
        content = right - timeline.TRACK_HEADER_WIDTH
        end = start + duration * (content + extra) / content
        shown = [cue for cue in project.cues if cue.start_ms >= start and cue.end_ms <= end]
        assert len(shown) >= 5
        assert [cue.id for cue in shown if _caption_columns(image, timeline, cue) < 1] == []
    finally:
        timeline.close()


def _edits(project, timeline):
    """Every kind of edit that repaints part of the picture, as the controller announces it."""
    def cue(key):
        return next(c for c in project.cues if c.id == key)

    def near(offset):
        at = timeline.visible_start_ms + timeline.visible_duration_ms * offset
        return min(project.cues, key=lambda c: abs(c.start_ms - at))

    def ranged(before, changed):
        spans = [*before, *((c.start_ms, c.end_ms) for c in changed if c in project.cues)]
        timeline.reindex_project(repaint=False)
        timeline.invalidate_ranges(spans, {c.id for c in changed}, every_row=True)

    def text(offset):
        chosen = near(offset)
        chosen.text = '改过的字幕，长一点才能看出换行和省略的效果'
        timeline.invalidate_cue(chosen.id)

    def drag_end(offset):
        chosen = near(offset)
        before = [(chosen.start_ms, chosen.end_ms)]
        chosen.end_ms -= 500
        ranged(before, [chosen])

    def speaker(offset):
        chosen = near(offset)
        chosen.speaker_id = 'S01' if chosen.speaker_id == 'S00' else 'S00'
        ranged([(chosen.start_ms, chosen.end_ms)], [chosen])

    def merge(offset):
        first = near(offset)
        second = project.cues[project.cues.index(first) + 1]
        before = [(first.start_ms, first.end_ms), (second.start_ms, second.end_ms)]
        first.end_ms, first.text = second.end_ms, first.text + second.text
        project.cues.remove(second)
        ranged(before, [first])

    def ripple(offset):
        gone = near(offset)
        index, width = project.cues.index(gone), 1500
        project.cues.remove(gone)
        moved = project.cues[index:]
        last = timeline.visible_start_ms + timeline.visible_duration_ms * 2
        before = [(gone.start_ms, last)]
        for later in moved:
            later.start_ms -= width
            later.end_ms -= width
        ranged(before, [c for c in moved if c.start_ms < last])

    return dict(text=text, drag_end=drag_end, speaker=speaker, merge=merge, ripple=ripple)


@pytest.mark.parametrize('action', ('text', 'drag_end', 'speaker', 'merge', 'ripple'))
@pytest.mark.parametrize('followed', (False, True))
@pytest.mark.parametrize('view', VIEWS)
def test_a_repaired_picture_equals_a_fresh_one(action, followed, view):
    project = _project()
    timeline = _timeline(project)
    try:
        timeline.set_visible_window(*view)
        timeline.update()
        _picture(timeline, 1.0)
        if followed:
            _follow(timeline)
            timeline.update()
            _picture(timeline, 1.0)
        for offset in (.3, .8, *((1.3,) if followed else ())):     # 1.3: in the part not on screen yet
            _edits(project, timeline)[action](offset)
            _same(timeline, view[0])
    finally:
        timeline.close()


@pytest.mark.parametrize('followed', (False, True))
@pytest.mark.parametrize('view', ((6000, 24000), (20_000, 11_000)))
def test_cut_split_undo_and_redo_leave_no_old_part(tmp_path, followed, view):
    """The same with the program's own ripple command, through the caption tree."""
    from tests.test_managed_recognition_project_20261207 import opened, recognised
    from twobyteasr.projects.studio_project import save_project
    from twobyteasr.projects.studio_runtime_state import state_for
    from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command

    project = opened(save_project(recognised(3), tmp_path / 'whole.2byteproj'))
    timeline, stack = _timeline(project), QUndoStack()
    try:
        timeline.set_visible_window(*view)
        timeline.reindex_project()
        _picture(timeline, 1.0)
        if followed:
            _follow(timeline)
            timeline.update()
            _picture(timeline, 1.0)
        first = timeline.visible_start_ms
        cuts = [(first + 4000, first + 5200), (first + 1000, first + 1700), (first + 9000, first + 9900)]
        steps = [*(lambda cut=cut: stack.push(ripple_ranges_command(project, [cut])) for cut in cuts),
                 stack.undo, stack.undo, stack.redo, stack.undo, stack.undo]
        for step in steps:
            step()
            assert timeline.publish_caption_view(state_for(project))
            _picture(timeline, 1.0)             # the sliding picture
            if timeline._ripple_settling:
                timeline._settle_static_pan()   # what the rest timer does
            _same(timeline, view[0])
    finally:
        timeline.close()


def test_a_wheel_pan_and_zoom_steps_settle_on_whole_captions():
    project = _project()
    timeline = _timeline(project)
    try:
        for start, duration in (*VIEWS, (6000, 24000), (7300, 24000), (9100, 24000), (9100, 17000), (12_000, 40_000)):
            timeline._wheel_pan_pending = duration == timeline.visible_duration_ms
            timeline._static_full_seconds = 1       # slow enough for the wider wheel picture
            timeline.set_visible_window(start, duration)
            image = _picture(timeline, 1.0)
            view = timeline._static_timeline_cache[3]
            if view[3]:
                inside = [c for c in project.cues if c.start_ms >= view[0]
                          and c.end_ms <= view[0] + view[1] * 1.55]
                assert [c.id for c in inside if _caption_columns(image, timeline, c) < 1] == []
            timeline._settle_static_pan()
            _same(timeline, start)
    finally:
        timeline.close()


def _ink_rows(image, rect, colour):
    def inked(y):
        return any(max(abs(p.red() - colour.red()), abs(p.green() - colour.green()), abs(p.blue() - colour.blue())) < 40
                   for x in range(rect.left(), rect.right() + 1) for p in (image.pixelColor(x, y),))
    rows = [y for y in range(rect.top(), rect.bottom() + 1) if inked(y)]
    return (rows[0], rows[-1]) if rows else (0, -1)


@pytest.mark.parametrize('height', (320, 350, 380, 420, 460, 520))
@pytest.mark.parametrize('text', ('我真搞不懂 这凭什么能坐4个人', '一句话', 'Why does this one get to seat four people',
                                  '这一句话特别长，长到三行也放不下，所以后面的部分只能省略掉，不能画到字幕块外面去'))
def test_the_words_fit_the_block_or_are_shortened(height, text):
    from PySide6.QtGui import QFontMetrics
    project = _project(4, 6000)
    for cue in project.cues:
        cue.speaker_id, cue.text, cue.end_ms = 'S00', text, cue.start_ms + 5000
    del project.speakers[1:]
    timeline = _timeline(project, (1180, height))
    try:
        for duration in (12_000, 20_000, 30_000, 45_000):
            timeline.set_visible_window(0, duration)
            timeline.update()
            image = _picture(timeline, 1.0)
            block = timeline._active_cue_rect('c1').toAlignedRect()
            label = timeline._text_layout_cache['c1'][1]
            if not label:
                continue
            colour = QColor(timeline._timeline_palette().clip_text)
            top, bottom = _ink_rows(image, block.adjusted(8, 2, -4, -2), colour)
            # Below the last glyph the block's own fill is seen: the words end inside it.
            assert block.top() + 2 < top <= bottom < block.bottom() - 2
            # Drawn alone, without a block, the same words are as tall: no line lost its lower half.
            row = timeline._track_layout()[0]['S00']
            font = timeline._timeline_text_font(round(row.height()), block.width())
            free = QImage(block.width(), 400, QImage.Format.Format_ARGB32_Premultiplied)
            free.fill(Qt.GlobalColor.black if colour.lightness() > 128 else Qt.GlobalColor.white)
            painter = QPainter(free)
            painter.setFont(font)
            painter.setPen(colour)
            painter.drawText(QRectF(11, 0, block.width() - 19, 400), int(
                Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap), label)
            painter.end()
            first, last = _ink_rows(free, free.rect(), colour)
            assert abs((bottom - top) - (last - first)) <= 1, (label, height, duration)
    finally:
        timeline.close()
