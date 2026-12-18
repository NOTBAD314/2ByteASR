"""2026-12-09 (user): the caption's transform list has its numbers in columns, and nothing covers them.

Every row's first number starts at the same x, 位置 / 缩放 share the second column, the link stays in
the name cell, and the numbers are whole (two decimals get smaller, never cut) at the narrowest and
the widest left column. (The clip's list: ``tests/test_transform_card_a3.py``.)
"""
import pytest
from PySide6.QtCore import QPoint, QSettings
from PySide6.QtWidgets import QApplication

from tests.test_motion_list_split import KEY, lay_out, listing_of
from tests.test_motion_workflow_ui import close, make_page


@pytest.mark.parametrize('stage', (1, 2, 3))          # numbers only, short names, everything at full size
def test_numbers_line_up_and_are_whole(tmp_path, stage):
    QSettings('2ByteASR', '2ByteASR').remove(KEY)
    app, page = make_page(tmp_path)
    try:
        listing = listing_of(app, page, 'caption')
        lay_out(listing, 600)
        listing.set_left(listing.split_stages()[stage])
        listing.saved_left = listing.left
        rows = listing.rows
        # The page has no clip: show the user's numbers without editing anything.
        for name, values in (('position', (36.46, 83.33)), ('scale', (119.85, 119.85)), ('rotation', (-112.5,)),
                             ('opacity', (100,))):
            for spin, value in zip(rows[name].box.numbers, values):
                spin.blockSignals(True)
                spin.setValue(value)
                spin.blockSignals(False)
        for _ in range(3):
            lay_out(listing, 600)
            QApplication.processEvents()
        assert [spin.text() for row in rows.values() for spin in row.box.numbers] == [
            '36.46', '83.33', '119.85', '119.85', '-112.5', '100']               # no trailing zeros
        columns = {name: [spin.mapTo(listing, QPoint(0, 0)).x() for spin in row.box.numbers] for name, row in rows.items()}
        assert len({xs[0] for xs in columns.values()}) == 1, columns
        assert columns['position'][1] == columns['scale'][1]
        for name, row in rows.items():
            for spin in row.box.numbers:
                line = spin.lineEdit()
                assert line.fontMetrics().horizontalAdvance(line.text()) <= spin.width() - 4, (name, spin.text(), spin.width())
                assert spin.mapTo(row.box, QPoint(spin.width(), 0)).x() <= row.box.width(), name
        link = page.caption_transform_panel.link
        assert link.mapTo(listing, QPoint(link.width(), 0)).x() <= columns['scale'][0]
    finally:
        close(page)
