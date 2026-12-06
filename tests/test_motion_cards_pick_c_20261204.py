"""动效 cards, the user's pick C (2026-12-04): name-only cards and a bar that tells the card.

User (2026-12-04): the cards of 字幕动效 / 画面效果 / 过渡 should be harmonious, the point of each
clear, the description readable and the name prominent; of three drafts: 「用 C 版」.
"""
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtTest import QTest

from tests.test_motion_workflow_ui import close, make_page


def _wait(app, condition, rounds=400):
    for _ in range(rounds):
        app.processEvents()
        if condition():
            return True
        QTest.qWait(10)
    return condition()


def test_every_effect_and_transition_has_one_plain_sentence():
    from twobyteasr.playback.video_effects_catalog import CATALOG
    from twobyteasr.playback.video_effects_hints import HINTS
    assert set(HINTS) == set(CATALOG)
    assert all(0 < len(text) <= 20 for text in HINTS.values()), 'one short line in the bar'


def test_the_card_shows_the_chinese_name_and_the_bar_the_english_too():
    from twobyteasr.design.card_grid import split_title
    assert split_title('Jlitch 扫描撕裂') == ('扫描撕裂', 'Jlitch')
    assert split_title('3D Spin 立体旋转') == ('立体旋转', '3D Spin')
    assert split_title('Dip to Black 黑场') == ('黑场', 'Dip to Black')
    assert split_title('RGB 色散') == ('RGB 色散', '')         # a short capital prefix is the name
    assert split_title('磁头失锁') == ('磁头失锁', '')


def test_paint_card_rings_the_chosen_card_and_puts_its_name_on_an_accent_pill():
    from PySide6.QtCore import QRectF
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from twobyteasr.design import card_grid
    from twobyteasr.design.theme_manager import theme_key
    from twobyteasr.design.ui_theme import theme_definition
    theme = theme_definition(theme_key())
    pictures = {}
    for state in ('plain', 'hovered', 'selected'):
        image = QImage(200, 160, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.white)
        painter = QPainter(image)
        pill = card_grid.paint_card(painter, QRectF(20, 10, 160, 90), '扫描撕裂', theme=theme,
                                    hovered=state == 'hovered', selected=state == 'selected')
        painter.end()
        pictures[state] = (image, pill)
    image, pill = pictures['selected']
    accent = image.pixelColor(int(pill.left()) + 4, int(pill.center().y()))
    assert accent.name() == theme.accent.lower()
    ring = image.pixelColor(100, 10 - card_grid.RING_OFFSET)
    assert ring.name() == theme.accent.lower()
    plain = pictures['plain'][0].pixelColor(100, 10 - card_grid.RING_OFFSET)
    assert plain.name() == '#ffffff', 'no ring on a card at rest'
    hovered = pictures['hovered'][0].pixelColor(100, 10 - card_grid.RING_OFFSET)
    assert hovered.name() not in ('#ffffff', theme.accent.lower())


def test_caption_bar_tells_the_pointer_card_then_the_chosen_one_and_holds_at_the_top(tmp_path):
    app, page = make_page(tmp_path)
    try:
        inspector = page.motion_inspector
        holder = inspector.parentWidget()
        inspector.setParent(None)
        inspector.resize(480, 640)
        inspector.show()
        assert _wait(app, lambda: len(inspector._cards) >= 12)
        info = inspector.info
        assert _wait(app, lambda: info.isVisible())
        assert info.shown == ('entry', inspector.selected('entry'))
        inspector._hover('entry', 'float_up', True)
        assert info.name.text() == '上浮' and info.sentence() == '从下方轻轻浮上来'
        assert info.tag.text() == '入场 · 基础'
        inspector._hover('entry', 'float_up', False)
        assert info.shown == ('entry', inspector.selected('entry'))
        # Scrolled down through the cards, the bar holds at the top of the view.
        slot = inspector.info_slots['entry']
        bar = inspector.cards_scroll.verticalScrollBar()
        # (the rows below the first screen are still being made: scroll to wherever the end is now)
        assert _wait(app, lambda: bar.setValue(bar.maximum()) or (bar.maximum() > 200 and info.y() == 0
                                                                  and inspector.sticky.pinned))
        bar.setValue(0)
        assert _wait(app, lambda: info.y() == slot.mapTo(inspector.cards_scroll.viewport(), QPoint(0, 0)).y() > 0)
        inspector.hide()
        app.processEvents()
        inspector.setParent(holder)
    finally:
        close(page)


def test_effect_bar_tells_the_card_under_the_pointer(tmp_path):
    app, page = make_page(tmp_path)
    try:
        from twobyteasr.studio.tool_panel_pages import show_effects_library
        library = show_effects_library(page, 'effect')
        library.window().resize(1400, 900)
        app.processEvents()
        assert library.info.shown is None and library.info.sentence()        # an invitation to point
        item = library.cards.item(0)
        library.hover(item)
        assert library.info.shown == 'jlitch' and library.info.name.text() == '扫描撕裂'
        assert library.info.english.text() == 'Jlitch' and library.info.tag.text() == '效果 · 故障与信号'
        assert library.info.sentence() == '画面横向撕裂，颜色通道错位'
        assert item.data(Qt.ItemDataRole.ToolTipRole) in (None, '')
        library.rest()
        assert library.info.shown is None
        library.set_kind('transition')
        library.hover(library.cards.item(0))
        assert library.info.tag.text().startswith('过渡 · ') and library.info.name.text() == '推镜'
    finally:
        close(page)
