"""2026-12-20: the subtitle list's cards and the 「本片术语」 row (boards 6 and 10 甲).

User: 「左邊的字幕列表這些字幕白色框也有些單薄不過顯眼，字幕列表本身標題的字感覺也能大一些」,
「本片術語也應該在更重要的地方 現在卻很難找到」, and on picking 甲: 「改後要確定就算不收下也不會擋住字幕列表
這些預覽」.
"""
from __future__ import annotations

import json
import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QRect, QSettings, Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QStyle, QStyleOptionViewItem, QWidget


def _app():
    return QApplication.instance() or QApplication([])


def _own_number(service):
    """No background read may answer after the test set its own number.

    A page that took longer than the service's 700 ms debounce to build has already started one; its
    answer (no new names) arrived through the 90 ms poll right after ``_learned`` and hid the row, so the
    first test failed now and then."""
    service.debounce.stop()
    service.poll.stop()
    service.reading = None


@pytest.fixture
def page(tmp_path, monkeypatch):
    from tests.test_studio_cue_controller import _finish, _page
    from twobyteasr.design.theme_manager import apply_application_theme
    monkeypatch.setenv('2BYTEASR_USER_DATA_ROOT', str(tmp_path / 'local'))
    apply_application_theme(_app(), 'sand')
    page = _page(tmp_path, monkeypatch)
    page.resize(1500, 900)
    page._project_view_state = 'open'       # as after a project is opened
    page._set_hub_toolbar_mode(False)
    page.show()
    _app().processEvents()
    service = page._term_harvest
    service.sync()
    _own_number(service)                    # the tests set the number themselves
    try:
        yield page
    finally:
        if service.panel is not None:
            service.panel.close()
        _finish(page)


def _learned(page, count):
    """What the harvest service does when its background read finishes with ``count`` new names."""
    service = page._term_harvest
    _own_number(service)
    service.result = SimpleNamespace(cards=tuple(range(count)))
    service.loaded = True
    service.paint_badge()
    _app().processEvents()


def test_the_row_is_an_item_of_the_lists_layout_above_the_list_and_never_over_it(page):
    from twobyteasr.studio.term_strip import STRIP_HEIGHT
    strip, table = page.term_entry.strip, page.cue_table
    holder = strip.parentWidget()
    layout = holder.layout()
    # In the same column layout as the search row and the list: Qt gives it its own rectangle.
    assert holder is page.cue_filter_track.parentWidget() and layout.indexOf(strip) >= 0
    assert not strip.isWindow() and strip.parentWidget() is not table and strip.parentWidget() is not table.viewport()
    _learned(page, 3)
    assert strip.isVisible() and STRIP_HEIGHT <= 36 and strip.height() == STRIP_HEIGHT
    top_of_list = table.mapTo(holder, table.rect().topLeft()).y()
    search_bottom = page.cue_search.mapTo(holder, page.cue_search.rect().bottomLeft()).y()
    assert search_bottom < strip.geometry().top() and strip.geometry().bottom() < top_of_list
    assert '3' in strip.pill.text() and strip.title.text() == '本片术语'
    assert not strip.head.pixmap().isNull()          # her own picture
    before = table.height()
    QTest.mouseClick(strip.close_button, Qt.MouseButton.LeftButton)
    _app().processEvents()
    assert strip.isHidden() and table.height() > before     # the list takes the room back


def test_no_new_names_no_row_and_the_small_button_stays(page):
    entry = page.term_entry
    _learned(page, 0)
    assert entry.strip.isHidden() and not entry.chip.isHidden() and entry.chip.count == 0
    entry.chip.set_compact(False)
    assert entry.chip.text() == '术语'
    _learned(page, 2)
    assert not entry.strip.isHidden() and entry.chip.text() == '术语 2'
    entry.chip.set_compact(True)             # a narrow list: the book and the number
    assert entry.chip.text() == '2'
    # No project: neither shows.
    entry.show_count(0, None)
    assert entry.strip.isHidden() and entry.chip.isHidden()


def test_x_puts_the_row_away_for_this_project_until_the_number_changes(page):
    from twobyteasr.studio.term_strip import CLOSED_KEY
    entry, project_id = page.term_entry, page.project.project_id
    _learned(page, 3)
    QTest.mouseClick(entry.strip.close_button, Qt.MouseButton.LeftButton)
    assert entry.strip.isHidden() and not entry.chip.isHidden() and entry.chip.count == 3
    assert json.loads(QSettings('2ByteASR', '2ByteASR').value(CLOSED_KEY))[project_id] == 3
    _learned(page, 3)                         # the same number again (a re-read): still away
    assert entry.strip.isHidden()
    entry.show_count(0, project_id, settled=False)   # the project is being read again: not judged yet
    entry.show_count(3, project_id)
    assert entry.strip.isHidden()
    entry.show_count(3, 'another-project')
    assert not entry.strip.isHidden()         # only this project was put away
    _learned(page, 4)                         # a new name: the row is back
    assert not entry.strip.isHidden() and '4' in entry.strip.pill.text()
    assert project_id not in json.loads(QSettings('2ByteASR', '2ByteASR').value(CLOSED_KEY))


def test_the_row_and_the_button_open_the_review_window(page, monkeypatch):
    service, entry = page._term_harvest, page.term_entry
    opened = []
    monkeypatch.setattr(service, 'open_panel', lambda focus=None: opened.append('open'))
    _learned(page, 2)
    QTest.mouseClick(entry.strip, Qt.MouseButton.LeftButton)
    QTest.mouseClick(entry.chip, Qt.MouseButton.LeftButton)
    assert opened == ['open', 'open']
    QTest.mouseClick(entry.strip.close_button, Qt.MouseButton.LeftButton)   # × is not an "open"
    assert opened == ['open', 'open']
    entry.strip.show()
    entry.strip.setFocus()
    QTest.keyClick(entry.strip, Qt.Key.Key_Return)
    assert opened == ['open', 'open', 'open']


def test_the_title_bar_no_longer_carries_the_entry(page):
    service = page._term_harvest
    _learned(page, 3)
    bar = page._studio_command_layout
    assert service.badge is page.term_entry.chip and bar.indexOf(service.badge) < 0
    assert page.findChild(QWidget, 'termHarvestBadge') is None
    words = [bar.itemAt(i).widget().text() for i in range(bar.count())
             if bar.itemAt(i).widget() is not None and hasattr(bar.itemAt(i).widget(), 'text')]
    assert not any('本片术语' in word or '专名' in word for word in words), words


def test_the_title_is_twenty_pixels_heavy(page):
    title = next(label for label in page.cue_list_panel.findChildren(QLabel, 'sectionTitle') if label.text() == '字幕列表')
    title.ensurePolished()
    assert title.font().pixelSize() == 20 and title.font().weight() >= 600


def _option(delegate, *, selected=False, width=420):
    from twobyteasr.studio.studio_cue_table import CueReadingDelegate
    option = QStyleOptionViewItem()
    option.font = _app().font()
    option.rect = QRect(0, 0, width, CueReadingDelegate.row_height(option.font))
    option.state = QStyle.StateFlag.State_Enabled | (QStyle.StateFlag.State_Selected if selected else QStyle.StateFlag.State_None)
    return option


def test_card_colours_come_from_the_theme_and_the_chosen_card_is_the_accent_wash():
    from twobyteasr.design.tray_colours import tray_colours
    from twobyteasr.design.ui_theme import theme_definition
    from twobyteasr.studio.studio_cue_table import CueReadingDelegate
    _app()
    delegate = CueReadingDelegate()
    seen = set()
    for key in ('sand', 'plum', 'bunny_day', 'bunny_night'):
        theme = theme_definition(key)
        c = tray_colours(theme)
        assert delegate.card_colors(_option(delegate), theme) == (c.card, c.card_line, 1.0, c.lip)
        assert delegate.card_colors(_option(delegate, selected=True), theme) == (c.accent_wash, c.accent, 1.5, c.accent_deep)
        seen.add((c.card, c.accent_wash, c.accent))
    assert len(seen) == 4                    # nothing hard-coded: every theme gives its own


def test_the_card_keeps_the_rows_height_and_its_lower_edge_stays_inside_the_row():
    from PySide6.QtGui import QFontMetrics
    from twobyteasr.studio.studio_cue_table import CueReadingDelegate
    _app()
    delegate = CueReadingDelegate()
    font = _app().font()
    meta = max(22, QFontMetrics(CueReadingDelegate.meta_font(font)).height() + 6)
    text = QFontMetrics(CueReadingDelegate.text_font(font)).lineSpacing()
    assert CueReadingDelegate.row_height(font) == 16 + meta + 4 + 2 * text       # as before 12-20
    option = _option(delegate)
    card = delegate.card_rect(option)
    assert delegate.CARD_RADIUS == 12 and delegate.LIP == 2
    assert card.bottom() + delegate.LIP <= option.rect.bottom() + 1 and card.top() >= option.rect.top()
    assert card.height() == option.rect.height() - 7                              # the face is as tall as before


def test_a_painted_card_has_an_edge_a_lower_edge_and_the_chosen_ones_bar(tmp_path, monkeypatch):
    from tests.test_bilingual_cuelist import _monolingual_project
    from twobyteasr.design.theme_manager import apply_application_theme, theme_definition, theme_key
    from twobyteasr.design.tray_colours import tray_colours
    from twobyteasr.studio.studio_cue_table import CueReadingDelegate, CueTableModel
    monkeypatch.setenv('2BYTEASR_USER_DATA_ROOT', str(tmp_path / 'local'))
    apply_application_theme(_app(), 'sand')
    c = tray_colours(theme_definition(theme_key()))
    model = CueTableModel()
    model.set_project(_monolingual_project())
    delegate = CueReadingDelegate()

    def painted(selected):
        option = _option(delegate, selected=selected)
        image = QImage(option.rect.size(), QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(QColor(c.ground))
        painter = QPainter(image)
        delegate.paint(painter, option, model.index(0, 3))
        painter.end()
        return option, image

    def colour(image, x, y):
        return image.pixelColor(int(x), int(y)).name()

    option, image = painted(False)
    card = delegate.card_rect(option)
    middle = int(card.center().x())
    assert colour(image, card.right() - 30, card.bottom() - 6) == c.card            # the face
    assert colour(image, middle, card.bottom() + 1) == c.lip                         # the darker lower edge,
    assert colour(image, middle, card.bottom() + 2) == c.lip                         # two whole pixels of it
    assert colour(image, middle, option.rect.bottom()) == c.ground                  # then the ground again
    option, image = painted(True)
    assert colour(image, card.right() - 30, card.bottom() - 6) == c.accent_wash
    assert colour(image, card.left() + 2, card.center().y()) == c.accent             # the bar on the left
    assert colour(image, middle, card.bottom() + 2) == c.accent_deep
    assert colour(image, 0, 0) == c.ground and colour(image, option.rect.right(), 0) == c.ground   # no square behind it


def test_the_chosen_filter_segment_is_filled_with_the_accent(tmp_path, monkeypatch):
    from twobyteasr.design.studio_qss import build_studio_component_qss
    from twobyteasr.design.tray_colours import tray_colours
    from twobyteasr.design.ui_theme import theme_definition
    from twobyteasr.studio.studio_workspace import CountChip
    _app()
    for key in ('sand', 'plum'):
        theme = theme_definition(key)
        c = tray_colours(theme)
        sheet = build_studio_component_qss(theme)
        assert f'QPushButton#filterChip:checked {{ background: {c.accent}; color: {c.on_accent};' in sheet
        assert f'QFrame#cueListPanel {{ background: {c.ground}; }}' in sheet
        chip = CountChip('全部', 'all')
        chip.setCheckable(True)
        assert chip.pill_colors(theme, '5') == ('', c.ink_mute)       # a bare number
        chip.setChecked(True)
        assert chip.pill_colors(theme, '5') == ('', c.on_accent)      # on the accent
        busy = CountChip('需要检查', 'critical')
        busy.setCheckable(True)
        assert busy.pill_colors(theme, '3')[0] == theme.danger         # a waiting count keeps its warning pill
        assert busy.pill_colors(theme, '0') == ('', c.ink_mute)


@pytest.mark.parametrize('language', ('zh', 'en', 'ja'))
@pytest.mark.parametrize('width', (240, 268, 401))
def test_the_filter_buttons_show_their_words_in_a_narrow_list(monkeypatch, language, width):
    """F22: four equal widths cut 「全部 20」 off while 「听校」 beside it had room."""
    from PySide6.QtWidgets import QApplication, QFrame, QSizePolicy
    from twobyteasr import i18n
    from twobyteasr.studio.studio_workspace import ChipRow, CountChip
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(i18n, '_CURRENT_LANGUAGE_CACHE', language)
    track = QFrame()
    row = ChipRow(track)
    row.setContentsMargins(3, 3, 3, 3)
    row.setSpacing(3)
    chips = [CountChip(i18n.tr(words)+count, key) for words, count, key in (
        ('全部', ' 20', 'all'), ('建议确认', ' 0', 'priority'), ('需要检查', ' 0', 'critical'), ('听校', '', 'listen'))]
    track.setObjectName('cueFilterTrack')
    for chip in chips:
        chip.setObjectName('filterChip')
        chip.setProperty('flexibleWidth', True)         # as in the list: the text pass pins no width
        chip.setMinimumWidth(0)
        chip.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        row.addWidget(chip, 1)
    track.resize(width, 34)
    track.show()
    app.processEvents()
    lefts = [chip.x() for chip in chips]
    assert lefts == sorted(lefts) and all(a.geometry().right() < b.x() for a, b in zip(chips, chips[1:]))
    assert chips[-1].geometry().right() <= width - 3
    room = width - 6 - 9
    short = [chip.need(3) for chip in chips]
    if sum(short) <= room:
        assert all(chip.width() >= need for chip, need in zip(chips, short)), (short, [chip.width() for chip in chips])
    else:                                       # only the widest are cut, down to the same width
        most = max(chip.width() for chip in chips)
        assert all(chip.width() >= min(need, most - 1) for chip, need in zip(chips, short))
    before = [chip.width() for chip in chips]
    chips[0].setText(i18n.tr('全部') + ' 12345')
    app.processEvents()
    assert chips[0].width() > before[0] or sum(short) > room
    track.deleteLater()
