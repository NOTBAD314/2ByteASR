"""One look for menus, open lists and controls in every theme (2026-12-23).

User: the home page looks designed, then the workbench shows default white dropdowns, white menus and
buttons of several kinds. ``design/control_tokens`` is now the one source. These tests open real menus and
boxes and look at their pixels, read the finished sheets of every theme, and read the source for a page
that starts to paint a menu or a list of its own again.
"""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import re
import sys
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, QSettings, Qt
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QComboBox, QDialog, QMenu, QPushButton, QVBoxLayout, QWidget

from twobyteasr.design import theme_manager
from twobyteasr.design.soft_qss import popup_tokens
from twobyteasr.design.ui_theme import THEMES, contrast_ratio

PACKAGE = Path(__file__).resolve().parents[1]/'twobyteasr'


@pytest.fixture
def app(tmp_path, monkeypatch):
    application = QApplication.instance() or QApplication(sys.argv[:1])
    ini = tmp_path/'settings.ini'
    monkeypatch.setattr(theme_manager, '_settings', lambda: QSettings(str(ini), QSettings.Format.IniFormat))
    theme_manager.apply_application_theme(app=application, key='matcha')
    yield application
    theme_manager.apply_application_theme(app=application, key='warm')


def _ground(widget, x, y):
    return widget.grab().toImage().pixelColor(x, y).name()


# ---- what the user saw ------------------------------------------------------------------------

def test_menus_and_boxes_are_not_white_in_a_pale_theme(app):
    """Matcha, the user's theme: every way a menu is made in the program, and a box and a button at rest."""
    from twobyteasr.design.studio_theme import create_studio_menu
    theme = THEMES['matcha']
    window = QDialog()
    lines = QVBoxLayout(window)
    first, box, button = QPushButton('先'), QComboBox(), QPushButton('取消')
    box.addItems(['自动选择', '云端'])
    for widget in (first, box, button):
        lines.addWidget(widget)
    window.resize(320, 180)
    window.show()
    first.setFocus()
    app.processEvents()
    try:
        assert _ground(box, box.width()//2, 5) == theme.input_surface      # was #ffffff: ``:!editable`` outranked the theme
        assert QColor(_ground(button, 12, button.height()//2)).name() != '#ffffff'
        sheet = popup_tokens(theme).sheet
        assert sheet != '#ffffff'
        for menu in (QMenu(window), QMenu(), create_studio_menu(window), create_studio_menu(window, theme_on_show=True)):
            menu.addAction('工程音量 / 响度…')
            menu.popup(QPoint(20, 20))
            app.processEvents()
            assert _ground(menu, menu.width()//2, 4) == sheet
            menu.close()
    finally:
        window.close()


def test_the_keyboard_shows_where_it_is_and_only_there(app):
    from PySide6.QtGui import QIcon
    from twobyteasr.design.rich_menu import add_rich
    from twobyteasr.design.studio_theme import create_studio_menu
    host = QWidget()
    menu = create_studio_menu(host)
    done = []
    rows = [add_rich(menu, QIcon(), name, 'caption', lambda name=name: done.append(name)) for name in ('one', 'two')]
    menu.popup(QPoint(20, 20))
    app.processEvents()
    try:
        colours = popup_tokens(THEMES['matcha'])

        def lit():
            image = menu.grab().toImage()
            return [image.pixelColor(menu.actionGeometry(row).right() - 12, menu.actionGeometry(row).center().y()).name()
                    == colours.hover for row in rows]
        assert lit() == [False, False]
        QTest.keyClick(menu, Qt.Key.Key_Down)
        assert lit() == [True, False]            # was dark: only the pointer lit a two-line row up
        QTest.keyClick(menu, Qt.Key.Key_Down)
        assert lit() == [False, True]
        QTest.keyClick(menu, Qt.Key.Key_Return)
        assert done == ['two']
    finally:
        menu.close()


def test_a_menu_taller_than_the_screen_scrolls_in_one_column(app):
    """At 175 % the caption menu of the timeline broke into two columns, a longer one into three."""
    from twobyteasr.design.studio_theme import create_studio_menu
    host = QWidget()
    menu = create_studio_menu(host)
    for index in range(80):
        menu.addAction(f'{index} Copy every caption attribute')
    menu.popup(QPoint(20, 20))
    app.processEvents()
    try:
        assert menu.height() <= menu.screen().geometry().height()
        assert len({menu.actionGeometry(action).left() for action in menu.actions()}) == 1
        for _ in range(79):
            QTest.keyClick(menu, Qt.Key.Key_Down)
        QTest.keyClick(menu, Qt.Key.Key_Down)
        last = menu.actions()[-1]
        assert menu.activeAction() is last or menu.activeAction() == last
        assert menu.rect().contains(menu.actionGeometry(last).center())
    finally:
        menu.close()


# ---- every theme --------------------------------------------------------------------------------

@pytest.mark.parametrize('key', sorted(THEMES))
def test_every_row_can_be_read_and_told_apart(key):
    from twobyteasr.design.control_tokens import control_tokens
    theme = THEMES[key]
    controls = control_tokens(theme)
    p = controls.popup
    for ground in (p.sheet, p.hover):
        assert contrast_ratio(theme.text, ground) >= 4.0
    assert contrast_ratio(theme.text, p.sheet) >= 4.5 and contrast_ratio(p.heading, p.sheet) >= 4.5
    assert contrast_ratio(p.current_text, p.current) >= 4.5
    assert 3.0 <= contrast_ratio(p.disabled, p.sheet) < contrast_ratio(theme.text, p.sheet)      # quiet, still readable
    assert contrast_ratio(controls.disabled, theme.panel) >= 3.0
    assert contrast_ratio(p.edge, p.sheet) >= 1.6 and contrast_ratio(p.hover, p.sheet) >= 1.12
    assert contrast_ratio(p.ring, p.hover) >= 1.3 and contrast_ratio(p.check, p.sheet) >= 3.0
    assert len({p.sheet, p.hover, p.current}) == 3
    if key != 'graphite':                                    # grey on grey: its accent is a grey too
        assert QColor(p.current).hslHueF() != QColor(p.hover).hslHueF() or p.current_text != theme.text \
            or contrast_ratio(p.current, p.hover) >= 1.08
    if theme.is_light:
        # Soft ground of the theme's own family, never white; the buttons beside it neither.
        assert '#ffffff' not in {p.sheet, controls.raised, controls.second, controls.field, theme.surface_elevated}
        assert controls.raised == theme.surface_elevated                 # a new light theme: write this value there
        assert contrast_ratio(p.sheet, theme.panel) >= 1.05              # a menu is seen on the panel it opens over
        assert contrast_ratio(p.sheet, '#ffffff') >= 1.03


def _sheets(theme):
    from twobyteasr.design.cover_qss import build_cover_common_qss
    from twobyteasr.design.main_ui_theme import APP_QSS
    from twobyteasr.design.qss_retheme import retheme_qss
    from twobyteasr.design.studio_theme import build_secondary_surface_qss, build_studio_qss
    window = retheme_qss(APP_QSS, theme) + theme_manager._global_qss(theme) + build_secondary_surface_qss(theme)
    return dict(window=window, dialog=build_secondary_surface_qss(theme), studio=window + build_studio_qss(theme),
                cover=window + build_cover_common_qss('QDialog#coverEditor', theme))


def _rules(sheet):
    sheet = re.sub(r'/\*.*?\*/', '', sheet, flags=re.S)
    for selectors, body in re.findall(r'([^{}]+)\{([^{}]*)\}', sheet):
        ground = re.findall(r'(?<![-\w])background(?:-color)?:\s*([^;]+)', body)
        for selector in selectors.split(','):
            yield ' '.join(selector.split()), ground[-1].strip().lower() if ground else None


@pytest.mark.parametrize('key', sorted(THEMES))
def test_the_finished_sheets_know_one_menu_and_one_list(key):
    """Every rule about a menu or an open list, in every window's finished sheet, says the shared colours.
    A box or button at rest, hovered or open has no white rule left that could outrank them."""
    theme = THEMES[key]
    p = popup_tokens(theme)
    allowed = {None, 'transparent', p.sheet, p.hover, p.current, p.separator}
    for name, sheet in _sheets(theme).items():
        for selector, ground in _rules(sheet):
            last = selector.split(' ')[-1]
            if last.startswith('QMenu') or ('QComboBox' in selector and re.search(r'Q(AbstractItem|List|Tree)View', last)):
                assert ground in allowed, (name, selector, ground)
            if theme.is_light and re.match(r'(QComboBox|QPushButton)(:|$)', selector):
                assert ground != '#ffffff', (name, selector)
            assert not selector.startswith('QComboBox:!editable'), 'outranks every plain QComboBox rule after it'


# ---- the source -----------------------------------------------------------------------------------

# The two places that write the look of a menu or a list, and the drawn help card (its own translucent shape).
OWNERS = {'design/control_tokens.py', 'design/combo_popup.py', 'app/help_menu.py'}
# Still its own, in a file another task was editing on that day: move it to the shared look, then empty this.
WAITING = {'app/bunny_chat.py'}
# The rescue window works when the program's own styles may be what is broken.
PLAIN_WINDOWS = {'exports/subtitle_rescue_ui.py'}
_POPUP_RULE = re.compile(r'(QMenu(?:#\w+)?(?:::item|::separator)?(?::\w+)*|QComboBox[^{},]*?Q(?:AbstractItem|List|Tree)View'
                         r'(?:::item)?(?::\w+)*)(?:,[^{}();=]*)?\s*\{\{?([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}')
_COLOUR = re.compile(r'(?<![-\w])(background(?:-color)?|color|border|border-color)\s*:\s*(?!\s|transparent|0\b|none)')
_WHITE_BOX = re.compile(r'(QComboBox|QMenu)[^{}]*\{\{?[^{}]*(?<![-\w])background(?:-color)?\s*:\s*(#fff\b|#fff[c-f]..\b|white\b)', re.I)


def _sources():
    for path in sorted(PACKAGE.rglob('*.py')):
        name = path.relative_to(PACKAGE).as_posix()
        if not name.startswith('acceptance/') and name not in PLAIN_WINDOWS:
            yield name, path.read_text('utf-8')


def test_no_page_paints_a_menu_or_a_list_of_its_own():
    """Want a denser menu? Give it an object name and sizes. Its colours come from
    ``design/control_tokens.menu_qss`` / ``list_qss`` (a window with a whole sheet of its own passes its
    selector as ``scope``)."""
    found = []
    for name, text in _sources():
        if name not in OWNERS | WAITING and name != 'design/control_qss.py':
            for match in _POPUP_RULE.finditer(text):
                if _COLOUR.search(match[2]):
                    found.append(f'{name}:{text.count(chr(10), 0, match.start()) + 1} {match[1]}')
        for match in _WHITE_BOX.finditer(text):
            found.append(f'{name}:{text.count(chr(10), 0, match.start()) + 1} white {match[1]}')
        for line, row in enumerate(text.splitlines(), 1):
            if re.search(r'\bmenu\w*\.(setStyleSheet|setPalette)\(', row) and re.search(r'background|color|Palette', row):
                found.append(f'{name}:{line} {row.strip()[:80]}')
    assert found == [], 'take the shared look instead:\n' + '\n'.join(found)


def test_the_guard_sees_a_white_menu():
    for bad in ('x = "QMenu { background: #ffffff; }"', 'x = f"QMenu::item:selected {{ background: {t.selected}; }}"',
                'x = "QComboBox#a QAbstractItemView { color: #28261f; }"', 'x = f"QMenu, QMessageBox {{ background: {t.surface}; }}"'):
        assert any(_COLOUR.search(match[2]) for match in _POPUP_RULE.finditer(bad)), bad
    assert _WHITE_BOX.search('"QComboBox#workshopSourceCombo { background: #fffefa; }"')
    assert not any(_COLOUR.search(match[2]) for match in _POPUP_RULE.finditer('"QMenu#blend::item { min-height: 22px; border: 0; }"'))
