"""Choosing, clearing or restoring a clip paints its outline over the kept picture; it never draws the lanes again."""
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from tests.test_unified_timeline_locality import timeline  # noqa: F401
from twobyteasr.timeline.selection_scope import SelectionScope
from twobyteasr.timeline.studio_selection import ClipSelection


def _settle():
    for _ in range(3):
        QApplication.processEvents()


def _on_screen(timeline):
    """What the backing store holds, so an area nobody repainted shows up."""
    _settle()
    return timeline.screen().grabWindow(timeline.winId()).toImage()


def _full(timeline):
    timeline.update()
    return _on_screen(timeline)


def _draws(timeline, monkeypatch):
    drawn, real = [], timeline._render_static
    monkeypatch.setattr(timeline, '_render_static', lambda *a, **k: (drawn.append(1), real(*a, **k))[1])
    return drawn


def _ready(timeline):
    _click(timeline, 65)            # the first click also picks the project's target language
    timeline._publish_clip_selection(ClipSelection())
    first = _full(timeline)
    assert not first.isNull()
    return first


def _click(timeline, number, modifier=Qt.KeyboardModifier.NoModifier):
    point = QPoint(round(timeline._time_to_x(number * 4000 + 2000)), round(timeline._video_track_rect('V1').center().y()))
    QTest.mouseClick(timeline, Qt.MouseButton.LeftButton, modifier, point)


def test_clicks_never_draw_the_lanes_again(timeline, monkeypatch):  # noqa: F811
    before = _ready(timeline)
    drawn = _draws(timeline, monkeypatch)
    for number, modifier in ((65, Qt.KeyboardModifier.NoModifier), (64, Qt.KeyboardModifier.NoModifier),
                             (66, Qt.KeyboardModifier.ControlModifier)):
        _click(timeline, number, modifier)
        shown = _on_screen(timeline)
        assert not drawn, number
        assert shown != before
        before = shown
        assert _full(timeline) == shown, number
        drawn.clear()


def test_a_restored_and_a_cleared_choice_keep_the_picture(timeline, monkeypatch):  # noqa: F811
    empty = _ready(timeline)
    drawn = _draws(timeline, monkeypatch)
    timeline._publish_clip_selection(ClipSelection(video_ids={'v65'}, audio_ids={'a65'}))
    chosen = _on_screen(timeline)
    assert not drawn and chosen != empty
    timeline._publish_clip_selection(ClipSelection())
    assert _on_screen(timeline) == empty
    assert not drawn
    timeline._publish_clip_selection(ClipSelection(video_ids={'v65'}, audio_ids={'a65'}))
    assert _on_screen(timeline) == chosen
    assert not drawn
    assert _full(timeline) == chosen


def test_choosing_a_caption_takes_the_outline_away(timeline, monkeypatch):  # noqa: F811
    empty = _ready(timeline)
    timeline._publish_clip_selection(ClipSelection(video_ids={'v65'}, audio_ids={'a65'}))
    chosen = _on_screen(timeline)
    # As the caption list does it: the clips are let go first, then the caption is chosen.
    timeline.selected_video_clip_id = timeline.selected_segment_id = ''
    timeline.selected_segment_ids.clear()
    timeline.selected_audio_clip_ids.clear()
    cue = next(c for c in timeline.project.cues if c.start_ms >= 258000)
    timeline.set_selection_scope(SelectionScope.explicit([cue.id], cue.id))
    shown = _on_screen(timeline)
    assert shown not in (empty, chosen)
    assert _full(timeline) == shown


def test_a_change_announced_for_another_place_still_takes_the_outline_away(timeline):  # noqa: F811
    empty = _ready(timeline)
    timeline._publish_clip_selection(ClipSelection(video_ids={'v65'}, audio_ids={'a65'}))
    assert _on_screen(timeline) != empty
    timeline.selected_video_clip_id = timeline.selected_segment_id = ''
    timeline.selected_segment_ids.clear()
    timeline.selected_audio_clip_ids.clear()
    timeline.update(QRect(0, 0, timeline.width(), 10))
    assert _on_screen(timeline) == empty


def test_an_overview_draws_a_chosen_clip_as_its_own_card(timeline, monkeypatch):  # noqa: F811
    _ready(timeline)
    timeline.set_visible_window(0, 512000)
    _full(timeline)
    assert timeline._last_paint_stats['video_dense_lod']
    drawn = _draws(timeline, monkeypatch)
    timeline._publish_clip_selection(ClipSelection(video_ids={'v65'}, audio_ids={'a65'}))
    shown = _on_screen(timeline)
    assert drawn
    assert _full(timeline) == shown
    timeline._publish_clip_selection(ClipSelection())
    shown = _on_screen(timeline)
    assert _full(timeline) == shown


def test_the_outline_stays_on_its_card_while_the_picture_slides(timeline, monkeypatch):  # noqa: F811
    """Followed playback shows the kept picture moved by whole pixels: 10 ms each in this window."""
    import time
    _ready(timeline)
    _click(timeline, 66)
    timeline._thumbnails.paused = True
    timeline._follow_active_until = time.perf_counter() + 60
    _full(timeline)
    assert timeline._static_timeline_cache[3][3] > 0        # drawn wider than the view
    drawn = _draws(timeline, monkeypatch)
    timeline.visible_start_ms += 370
    timeline.repaint()
    slid = _on_screen(timeline)
    assert not drawn
    # The ruler and the edges of the view differ with and without a choice; the chosen card in the middle must not.
    left = round(timeline._time_to_x(264000))
    card = timeline._video_track_rect('V1').toRect()
    card.setLeft(left - 20)
    card.setRight(left + 420)
    assert _full(timeline).copy(card) == slid.copy(card)
