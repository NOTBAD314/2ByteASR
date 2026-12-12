"""2026-12-09 (user): the transform list's numbers line up, and their dotted line is as long as the number.

The caption's transform list: every row's first number starts at the same x, 位置 / 缩放 share the
second column, the link and the blend chip never cover a number, and a wide numbers column keeps
them in columns. Checked on the rendered pixels, not only geometry. (The clip's 视频 list has
draft A3's layout since 12-09: ``tests/test_transform_card_a3.py``.)
"""
import pytest
from PySide6.QtCore import QPoint
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication

from tests.test_motion_list_split import lay_out, listing_of
from tests.test_motion_workflow_ui import close, make_page
from twobyteasr.studio.video_motion_list import NUMBER_GAP, VALUE_MAX, value_slots


def test_value_slots_keep_room_for_the_link_and_stop_growing():
    assert value_slots(150) == (50, 58)
    assert value_slots(176) == (63, 71)
    slot, second = value_slots(VALUE_MAX)
    assert slot == 72 and second == 72 + NUMBER_GAP
    assert value_slots(40)[0] == 40                     # never thinner than a number


def ink_columns(spin):
    """Leftmost and rightmost columns of the number's text, and of its dotted line (from pixels)."""
    image = spin.grab().toImage()
    back = QColor(image.pixel(image.width() - 1, 3))

    def differs(x, y):
        colour = QColor(image.pixel(x, y))
        return abs(colour.red() - back.red()) + abs(colour.green() - back.green()) + abs(colour.blue() - back.blue()) > 60

    text = [x for x in range(image.width()) if any(differs(x, y) for y in range(2, image.height() - 4))]
    line = [x for x in range(image.width()) if differs(x, image.height() - 2)]
    return (min(text), max(text)), (min(line), max(line)) if line else None


@pytest.mark.parametrize('which', ('caption',))
@pytest.mark.parametrize('value_width', (None, VALUE_MAX))
def test_numbers_line_up_and_lines_match_the_numbers(tmp_path, which, value_width):
    app, page = make_page(tmp_path)
    try:
        listing = listing_of(app, page, which)
        listing.reset_split()
        lay_out(listing, 900)
        if value_width:
            listing.set_value_width(value_width)
            lay_out(listing, 900)
        rows = listing.rows
        # The page has no clip: show the user's numbers without editing anything.
        for name, values in (('position', (960, 540)), ('scale', (100, 100)), ('rotation', (12.5,)),
                             ('opacity', (100,))):
            for spin, value in zip(rows[name].box.numbers, values):
                spin.blockSignals(True)
                spin.setValue(value)
                spin.blockSignals(False)
        lay_out(listing, 900)
        firsts, seconds = {}, {}
        for name, row in rows.items():
            numbers = row.box.numbers
            assert numbers, name
            firsts[name] = numbers[0].mapTo(listing, QPoint(0, 0)).x()
            if len(numbers) > 1:
                seconds[name] = numbers[1].mapTo(listing, QPoint(0, 0)).x()
            box_right = row.box.mapTo(listing, QPoint(row.box.width(), 0)).x()
            last_number = max(spin.mapTo(listing, QPoint(spin.width(), 0)).x() for spin in numbers)
            for extra in row.box.extras:
                if extra.isHidden():
                    continue
                left = extra.mapTo(listing, QPoint(0, 0)).x()
                assert left >= last_number, (name, 'an extra covers a number')
                assert left + extra.width() <= box_right + 1, (name, 'an extra sticks out of the column')
            for spin in numbers:
                (text_left, text_right), line = ink_columns(spin)
                assert line is not None, (name, 'no dotted line')
                assert abs(line[0] - text_left) <= 3, (name, spin.text(), line, text_left)
                assert abs(line[1] - text_right) <= 3, (name, spin.text(), line, text_right)
        assert len(set(firsts.values())) == 1, firsts
        assert set(seconds) == {'position', 'scale'} and len(set(seconds.values())) == 1, seconds
        # Wide or narrow, the numbers sit together: the second starts one slot after the first.
        slot, second = value_slots(rows['position'].box.width())
        assert seconds['position'] - firsts['position'] == second
    finally:
        close(page)


def test_the_line_follows_the_text_while_it_changes():
    from PySide6.QtWidgets import QDoubleSpinBox
    from twobyteasr.studio.video_motion_list import ValueGrid, style_number
    app = QApplication.instance() or QApplication([])
    spin = QDoubleSpinBox()
    spin.setRange(-10000, 10000)
    spin.setDecimals(1)
    style_number(spin, 'rotation')
    spin.setStyleSheet('QAbstractSpinBox { border: 0; font-size: 15px; font-weight: 600; padding: 0 2px; }')
    grid = ValueGrid([spin])
    grid.resize(300, 42)
    widths = []
    for value in (0.0, -1234.5):
        spin.setValue(value)
        app.processEvents()
        grid.grab()
        app.processEvents()
        (left, right), line = ink_columns(spin)
        assert abs(line[0] - left) <= 3 and abs(line[1] - right) <= 3, (value, line, (left, right))
        widths.append(line[1] - line[0])
    assert widths[1] > widths[0] + 15, widths
    assert spin.width() == value_slots(300)[0]
