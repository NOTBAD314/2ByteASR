"""What the window shows around an edit: the corner of the timeline, the replace card, where the view stands (QA F04, F26-F28)."""
import json

import pytest

from tests.studio_layers import opened
from tests.test_everyday_actions import film, pump
from twobyteasr.projects.project_range import set_range


@pytest.fixture
def path(tmp_path):
    found = film(tmp_path)
    data = json.loads(found.read_text('utf-8'))
    data['studio_state']['center_playhead'] = True
    found.write_text(json.dumps(data, ensure_ascii=False), 'utf-8', newline='\n')
    return found


def test_the_range_is_not_written_over_the_buttons(path, monkeypatch):
    with opened(path, monkeypatch) as page:
        page.resize(1320, 880)
        pump(.3)
        line, buttons = page.timeline, (page.timeline_add_track_button, page.track_height_button)
        header = lambda: line.grab(line.rect().intersected(line.rect().adjusted(0, 0, line.TRACK_HEADER_WIDTH - line.width(), 0))).toImage()
        before = header()
        set_range(page.project, 2011, 6995, page.undo_stack)
        pump(.2)
        after, beside = header(), 0
        for button in buttons:
            area = button.geometry()
            changed = sum(before.pixelColor(x, y) != after.pixelColor(x, y)
                          for x in range(area.left(), area.right()) for y in range(area.top(), area.bottom()))
            assert changed < .02 * area.width() * area.height(), button.objectName()
        right = max(button.geometry().right() for button in buttons) + 1
        for x in range(right, line.TRACK_HEADER_WIDTH):
            beside += any(before.pixelColor(x, y) != after.pixelColor(x, y) for y in range(line.RULER_HEIGHT))
        assert beside > 20                      # the length is told there
        assert '00:00:02.011' in line.range_note() and '00:00:06.995' in line.range_note()


@pytest.mark.parametrize('width', [1320, 1000])
def test_the_replace_card_shows_its_whole_hint(path, monkeypatch, width):
    with opened(path, monkeypatch) as page:
        page.resize(width, 880)
        pump(.3)
        page._open_find_replace()
        pump(.8)
        card = page._find_dialog
        assert card._empty_hint.isVisible()
        assert card._empty_hint.height() >= card._empty_hint.heightForWidth(card._empty_hint.width())
        assert card._empty_row.geometry().bottom() <= card.result_card.contentsRect().bottom()


@pytest.mark.parametrize('centred', [True, False])
def test_the_same_time_typed_again_brings_the_view_back(path, monkeypatch, centred):
    with opened(path, monkeypatch) as page:
        page.resize(1320, 880)
        pump(.3)
        line = page.timeline
        page.selection_center_toggle.setChecked(centred)
        line.set_visible_window(0, 1500)
        page.timecode_input.setText('00:00:08.000')
        page._go_to_timecode()
        pump(.4)
        line.set_visible_window(0, 1500)        # as the wheel does
        line.hold_manual_view()
        pump(.2)
        assert line.visible_start_ms + line.visible_duration_ms < 8000
        page.timecode_input.setText('00:00:08.000')
        page._go_to_timecode()
        pump(.4)
        assert line.visible_start_ms <= 8000 <= line.visible_start_ms + line.visible_duration_ms


def test_the_whole_film_stays_in_view_after_fit(path, monkeypatch):
    with opened(path, monkeypatch) as page:
        page.resize(1320, 880)
        pump(.3)
        line = page.timeline
        page.selection_center_toggle.setChecked(True)
        page._seek(1.0)
        line.fit_all_time()
        for at in (1.0, 2.0, 5.0):
            page._seek(at)
            pump(.3)
            assert line.visible_start_ms == 0 and line.visible_duration_ms >= line._project_duration_ms
        line.set_visible_window(0, 3000)        # zoomed by hand again: the playhead is centred as before
        page._seek(6.0)
        pump(.3)
        assert abs(line.visible_start_ms + 1500 - 6000) < 200
