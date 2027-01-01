"""The W9 native branch is opt-in. As in production, choose the style before creating the window."""
from __future__ import annotations

import os

import pytest
from PySide6.QtCore import QRect, QSettings, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPalette
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFrame, QGroupBox, QLabel, QLineEdit, QMenu, QPlainTextEdit,
    QProxyStyle, QPushButton, QScrollBar, QSlider, QSpinBox, QStackedWidget, QStyle, QTabBar,
    QStyleOptionSpinBox, QStyleOptionTab, QTabWidget, QTextEdit, QToolButton, QVBoxLayout, QWidget,
)

from twobyteasr.app import ui_zoom
from twobyteasr.design import theme_manager, theme_scopes
from twobyteasr.design.control_tokens import control_tokens
from twobyteasr.design.plate_paint import plain_font
from twobyteasr.design.ui_theme import THEMES, contrast_ratio


@pytest.fixture
def app(monkeypatch, tmp_path):
    assert os.environ['TWOBYTEASR_TEST_ROOT']
    monkeypatch.setenv('TWOBYTEASR_NATIVE_STYLE', '1')
    def settings():
        return QSettings(str(tmp_path / 'style.ini'), QSettings.IniFormat)

    monkeypatch.setattr(theme_manager, '_settings', settings)
    monkeypatch.setattr(ui_zoom, '_settings', settings)
    monkeypatch.setitem(ui_zoom._state, 'percent', 100)
    monkeypatch.setitem(ui_zoom._state, 'touched', False)
    application = QApplication.instance() or QApplication([])
    theme_manager.apply_theme('grape', application)
    yield application
    for w in application.topLevelWidgets():
        w.close()
    application.processEvents()


def settle(app):
    for _ in range(4):
        app.processEvents()


def test_one_proxy_no_window_sheet_and_no_full_rescan(app, monkeypatch):
    from twobyteasr.design import studio_theme
    style = app.style()
    assert isinstance(style, QProxyStyle)
    window = QWidget()
    window.setObjectName('applicationSettings')
    window.setStyleSheet(theme_scopes.SHELL_QSS)
    layout = QVBoxLayout(window)
    studio = QWidget()
    studio.setObjectName('subtitleStudio')
    layout.addWidget(studio)
    local = QLabel('独立颜色', studio)
    local.setStyleSheet('color: #0b7222;')
    theme_scopes.refresh(window)
    theme_scopes.refresh(studio)
    window.show()
    settle(app)
    assert not app.styleSheet() and not window.styleSheet() and not studio.styleSheet()
    def fail(*args):
        pytest.fail('native switch used a global sheet or scanned widgets')

    for owner, attr in ((app, 'allWidgets'), (app, 'setStyleSheet'), (window, 'setStyleSheet'),
                        (studio, 'setStyleSheet'), (app, 'setStyle'), (studio_theme, 'build_studio_qss'),
                        (theme_manager, '_global_qss')):
        monkeypatch.setattr(owner, attr, fail)
    for key in ('warm', 'slate', 'grape'):
        active = theme_manager.apply_theme(key, app)
        settle(app)
        assert app.style() is style and style.t.accent == QColor(active.accent)
        assert window.palette().color(QPalette.Window) == QColor(active.app_background)
        assert studio.palette().color(QPalette.WindowText) == QColor(active.text)
        assert local.styleSheet() == 'color: #0b7222;'
        assert local.palette().color(QPalette.WindowText) == QColor('#0b7222')
        assert window._theme_component_key[0] == key
    window.close()


def test_latest_only_and_hidden_page_catches_up_once(app, monkeypatch):
    refreshes, requests = [], []

    class Late(QLabel):
        def refresh_theme_palette(self):
            refreshes.append(theme_manager.theme_key())

    stack = QStackedWidget()
    stack.addWidget(QLabel('visible'))
    hidden = Late('hidden')
    hidden.setObjectName('muted')
    stack.addWidget(hidden)
    stack.show()
    settle(app)
    real = theme_manager.apply_theme

    def record(key, target):
        requests.append(key)
        return real(key, target)

    monkeypatch.setattr(theme_manager, 'apply_theme', record)
    for key in ('slate', 'sand', 'warm'):
        theme_manager.request_theme(key, app)
    settle(app)
    assert requests == ['warm'] and not app._theme_update_pending
    assert not refreshes
    stack.setCurrentWidget(hidden)
    settle(app)
    assert refreshes == ['warm']
    assert hidden.palette().color(QPalette.WindowText) == QColor(THEMES['warm'].text_muted)
    theme_manager.apply_theme('slate', app)
    settle(app)
    assert hidden.palette().color(QPalette.WindowText) == QColor(THEMES['slate'].text_muted)


def test_inherited_text_zoom_and_studio_exclusion_no_multiplication(app):
    root, stack, current, late = QWidget(), QStackedWidget(), QWidget(), QWidget()
    root.setObjectName('applicationSettings')
    QVBoxLayout(root).addWidget(stack)
    stack.addWidget(current)
    stack.addWidget(late)
    layout = QVBoxLayout(current)
    plain = QLabel('Automatic')
    layout.addWidget(plain)
    group = QGroupBox('explicit')
    font = group.font()
    font.setPixelSize(20)
    group.setFont(font)
    nested = QLabel('Nested')
    QVBoxLayout(group).addWidget(nested)
    layout.addWidget(group)
    studio = QWidget()
    studio.setObjectName('subtitleStudio')
    theme_scopes.refresh(studio)
    layout.addWidget(studio)
    studio_label = QLabel('Studio', studio)
    hidden = QLabel('Late', late)
    root.show()
    settle(app)
    assert plain.font().pixelSize() == 14
    for zoom in (120, 150, 110):
        ui_zoom.set_zoom_percent(zoom)
        ui_zoom.apply_to(root, defer_pages=True)
        settle(app)
        assert plain.font().pixelSize() == round(14 * zoom / 100)
        assert nested.font().pixelSize() == round(20 * zoom / 100)
        assert studio_label.font().pixelSize() == 13
        assert hidden.font().pixelSize() == 14
        assert not root.styleSheet() and not studio.styleSheet()
    stack.setCurrentWidget(late)
    settle(app)
    assert hidden.font().pixelSize() == 15
    ui_zoom.set_zoom_percent(100)
    ui_zoom.apply_to(root, defer_pages=True)
    stack.setCurrentWidget(current)
    settle(app)
    assert plain.font().pixelSize() == 14 and nested.font().pixelSize() == 20


def test_visual_tokens_across_catalog_and_mutable_font_ownership(app):
    style = app.style()
    for theme in THEMES.values():
        theme_manager.apply_theme(theme.key, app)
        assert style.c.field == QColor(control_tokens(theme).field)
        assert style.t.on == QColor(theme.text_on_accent)
        assert contrast_ratio(style.t.warning_ink.name(), theme.warning) >= 4.5
        assert contrast_ratio(style.t.text.name(), style.t.selected.name()) >= 4.5
        assert app.palette().color(QPalette.Disabled, QPalette.ButtonText) == style.c.disabled
    one = plain_font(15, heavy=True)
    one.setPixelSize(28)
    assert plain_font(15, heavy=True).pixelSize() == 15


@pytest.mark.parametrize('key', ['warm', 'slate'])
def test_interactive_controls_follow_native_style(app, key):
    theme = theme_manager.apply_theme(key, app)
    panel = QFrame()
    panel.setObjectName('settingTile')
    layout = QVBoxLayout(panel)
    button = QPushButton('按钮')
    button.setCheckable(True)
    check = QCheckBox('开关')
    check.setProperty('softSwitch', True)
    combo = QComboBox()
    combo.addItems(['甲', '乙'])
    combo.setEditable(True)
    tab = QTabBar()
    tab.addTab('选择一')
    tab.addTab('选择二')
    slider = QSlider(Qt.Horizontal)
    slider.setTickPosition(QSlider.TicksBelow)
    slider.setRange(0, 100)
    slider.setValue(30)
    scroll = QScrollBar(Qt.Vertical)
    scroll.setValue(20)
    line = QFrame()
    line.setFrameShape(QFrame.HLine)
    tool = QToolButton()
    tool.setText('工具')
    for control in (button, check, combo, tab, slider, scroll, line, tool, QSpinBox(),
                    QLineEdit('输入'), QPlainTextEdit('正文'), QTextEdit('多行')):
        layout.addWidget(control)
    panel.show()
    settle(app)
    assert check.style().pixelMetric(QStyle.PM_IndicatorWidth, None, check) > 18
    QTest.keyClick(check, Qt.Key_Space)
    assert check.isChecked()
    QTest.mouseClick(button, Qt.LeftButton)
    assert button.isChecked()
    QTest.keyClick(slider, Qt.Key_Right)
    assert slider.value() == 31
    QTest.keyClick(scroll, Qt.Key_Down)
    assert scroll.value() == 21
    QTest.keyClick(combo, Qt.Key_Down)
    assert combo.currentIndex() == 1
    QTest.mouseClick(tab, Qt.LeftButton, pos=tab.tabRect(1).center())
    assert tab.currentIndex() == 1
    settle(app)
    shot = button.grab().toImage()
    assert shot.pixelColor(8, shot.height() // 2) == QColor(theme.selected)
    assert not panel.grab().isNull()
    menu = QMenu(panel)
    item = menu.addAction('前往下一句\tCtrl+N')
    menu.addSeparator()
    menu.addMenu('更多').addAction('子项')
    menu.popup(panel.mapToGlobal(panel.rect().center()))
    menu.setActiveAction(item)
    settle(app)
    assert not menu.grab().isNull()
    menu.close()


def test_warning_button_text_on_grape_and_startup_font_order(app):
    from twobyteasr.design.typography import CONTENT_FONT_FAMILIES, UI_FONT_FAMILIES, install_application_fonts
    theme_manager.apply_theme('grape', app)
    install_application_fonts(app)
    assert app.font().pixelSize() == 14
    assert app.font().families()[0] == UI_FONT_FAMILIES[0]
    for widget in (QLineEdit(), QTextEdit(), QPlainTextEdit()):
        assert widget.font().pixelSize() == 14
        assert widget.font().families()[0] == CONTENT_FONT_FAMILIES[0]
    button = QPushButton('全部标为已检查')
    button.setObjectName('bulkReviewButton')
    button.resize(160, 34)
    button.show()
    settle(app)
    image = button.grab().toImage()
    ink = app.style().t.warning_ink
    assert any(image.pixelColor(x, y) == ink for x in range(10, 150) for y in range(5, 29))
    assert contrast_ratio(ink.name(), image.pixelColor(8, 16).name()) >= 4.5


def test_tab_label_retains_original_geometry_after_selected_shape(app):
    option = QStyleOptionTab()
    rect = QRect(0, 0, 140, 34)
    option.rect = rect
    option.state = QStyle.State_Selected | QStyle.State_Enabled
    image = QImage(140, 34, QImage.Format_ARGB32_Premultiplied)
    image.fill(Qt.transparent)
    with QPainter(image) as painter:
        app.style().drawControl(QStyle.CE_TabBarTabShape, option, painter)
    assert option.rect == rect
    assert image.pixelColor(60, 32) == app.style().t.accent


def test_source_tabs_fit_next_to_the_pane_menu(app):
    tabs = QTabWidget()
    tabs.setObjectName('studioSourceTabs')
    corner = QToolButton()
    corner.setFixedSize(28, 28)
    tabs.setCornerWidget(corner)
    for title in ('字幕列表', 'AI', '源素材', '专名与方案'):
        tabs.addTab(QWidget(), title)
    tabs.resize(275, 300)
    tabs.show()
    settle(app)
    bar = tabs.tabBar()
    for i in range(tabs.count()):
        rect = bar.tabRect(i)
        assert bar.rect().contains(rect)
        assert rect.width() >= bar.fontMetrics().horizontalAdvance(bar.tabText(i))
    assert not any(b.isVisible() for b in bar.findChildren(QToolButton))


def test_compact_buttons_fit_the_subtitle_pane_and_spin_regions_work(app):
    for name, limit in (('cueStepPrevious', 40), ('cueStepNext', 40), ('cueLayerChip', 80)):
        button = QPushButton('双行' if name == 'cueLayerChip' else '‹')
        button.setObjectName(name)
        button.ensurePolished()
        assert button.sizeHint().width() <= limit
    spin = QSpinBox()
    spin.setButtonSymbols(QSpinBox.PlusMinus)
    spin.resize(100, 32)
    spin.show()
    settle(app)
    option = QStyleOptionSpinBox()
    spin.initStyleOption(option)
    for control, expected in ((QStyle.SC_SpinBoxUp, 1), (QStyle.SC_SpinBoxDown, 0)):
        rect = app.style().subControlRect(QStyle.CC_SpinBox, option, control, spin)
        QTest.mouseClick(spin, Qt.LeftButton, pos=rect.center())
        assert spin.value() == expected


def test_resize_placement_stable_on_repeat_and_after_language_or_action_change(app):
    from twobyteasr.app.ui_recognition import RecognitionPlanWidget
    plan = RecognitionPlanWidget()
    for card in plan.cards.values():
        card.set_state('示例模型', '本地', '已就绪', 'good')
    plan.show()
    for width in (800, 1300, 960):
        plan.resize(width, 186)
        immediate = [c.model_label.geometry() for c in plan.cards.values()]
        settle(app)
        assert immediate == [c.model_label.geometry() for c in plan.cards.values()]
    card = plan.cards['review']
    card.set_state('Qwen · 7B', '本地', '未安装', 'warn', '安装模型')
    assert card.recovery.isVisible() and card.model_sub_label.isVisible()
    card.retranslate('en')
    settle(app)
    assert card.role_label.width() == card.role_label.text_width()
    card.set_state('Qwen', '本地', '已就绪', 'good')
    assert not card.recovery.isVisible() and card.status_badge.isVisible()


def test_hidden_neutral_branch_restores_inheritance_before_first_child_show(app):
    from PySide6.QtGui import QPalette

    seen = []

    class Watch(QPushButton):
        def showEvent(self, event):
            seen.append((self.palette().color(QPalette.Button), self.parentWidget().palette().color(QPalette.Window)))
            super().showEvent(event)

    owner = QWidget()
    theme_scopes.prepare(owner)
    hidden = QWidget(owner)
    hidden.hide()
    primary = Watch("启动", hidden)
    secondary = QLabel("固定", hidden)
    local = secondary.palette()
    local.setColor(QPalette.WindowText, QColor("#889900"))
    secondary.setPalette(local)
    owner.show()
    settle(app)
    hidden.ensurePolished()
    assert not hidden.testAttribute(Qt.WA_SetPalette)
    for key in ("slate", "grape", "warm"):
        theme_manager.apply_theme(key, app)
        settle(app)
        assert hidden in app.style().deferred
        assert secondary.palette().color(QPalette.WindowText) == QColor("#889900")
    hidden.show()
    settle(app)
    assert seen == [(app.palette().color(QPalette.Button), app.palette().color(QPalette.Window))]
    assert hidden not in app.style().deferred
    assert not hidden.testAttribute(Qt.WA_SetPalette)
    assert primary.palette().color(QPalette.WindowText) == app.palette().color(QPalette.WindowText)
    assert secondary.palette().color(QPalette.WindowText) == QColor("#889900")


def test_hidden_group_reparent_custom_palette_and_deleted_owner(app):
    from PySide6.QtCore import QCoreApplication, QEvent

    a = QWidget()
    b = QWidget()
    theme_scopes.prepare(a)
    a.show()
    b.show()
    first, second, custom, deleted = [QWidget(a) for _ in range(4)]
    palette = QPalette()
    palette.setColor(QPalette.Window, QColor("#331166"))
    custom.setPalette(palette)
    for item in (first, second, custom, deleted):
        item.hide()
        item.ensurePolished()
    theme_manager.apply_theme('slate', app)
    settle(app)
    assert all(w in app.style().deferred for w in (first, second, deleted))
    assert custom not in app.style().deferred
    first.setParent(b)
    assert first not in app.style().deferred and not first.testAttribute(Qt.WA_SetPalette)
    assert first.palette().color(QPalette.Window) == b.palette().color(QPalette.Window)
    first.show()
    second.setPalette(palette)
    deleted.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    theme_manager.apply_theme('warm', app)
    second.show()
    custom.show()
    settle(app)
    assert custom.palette().color(QPalette.Window) == second.palette().color(QPalette.Window) == QColor("#331166")
    assert second not in app.style().deferred and first.palette().color(QPalette.Window) == app.palette().color(QPalette.Window)


def test_coloured_plate_icons_keep_device_coverage(app):
    from PySide6.QtCore import QSize
    import qtawesome as qta
    from twobyteasr.design.plate_paint import glyph

    for name in ('fa5s.cog', 'fa5s.check', 'fa5s.closed-captioning', 'mdi6.account'):
        for ratio in (1.0, 1.25, 1.75, 2.0):
            px = round(17 * ratio)
            for ink in ('#662233', '#559955', '#ffffff', '#9a116633'):
                wanted = qta.icon(name, color=ink).pixmap(QSize(px, px), 1.0).toImage()
                actual = glyph(name, ink, 17, ratio)
                assert actual.devicePixelRatioF() == ratio
                assert actual.toImage() == wanted


def test_delayed_palette_preserves_a_component_edit_to_its_inherited_copy(app):
    owner = QWidget()
    theme_scopes.prepare(owner)
    child = QWidget(owner)
    child.hide()
    owner.show()
    child.ensurePolished()
    theme_manager.apply_theme('slate', app)
    settle(app)
    assert child in app.style().deferred
    local = child.palette()
    local.setColor(QPalette.WindowText, QColor('#cc5511'))
    child.setPalette(local)
    theme_manager.apply_theme('warm', app)
    settle(app)
    child.show()
    settle(app)
    for key in ('warm', 'grape'):
        theme_manager.apply_theme(key, app)
        settle(app)
        assert child.palette().color(QPalette.WindowText) == QColor('#cc5511')
        assert child.palette().color(QPalette.Window) == app.palette().color(QPalette.Window)


def test_deferred_palette_rechecks_ownership_and_new_child_polish(app):
    from PySide6.QtCore import QEvent

    owner, other = QWidget(), QWidget()
    theme_scopes.prepare(owner)
    theme_scopes.prepare(other)
    branch, detached = QWidget(owner), QWidget(owner)
    both = branch, detached
    for w in both:
        w.hide()
    owner.show()
    other.show()
    settle(app)
    for w in both:
        w.ensurePolished()
    theme_manager.apply_theme('slate', app)
    settle(app)
    assert all(w in app.style().deferred for w in both)
    readings = []

    class Late(QLabel):
        def event(self, e):
            if e.type() == QEvent.Polish:
                readings.append(self.palette().color(QPalette.Window))
            return super().event(e)

    late = Late(branch)
    late.ensurePolished()
    assert readings == [app.palette().color(QPalette.Window)]
    assert branch not in app.style().deferred
    host = QWidget(other)
    host.show()
    detached.setParent(host)
    detached.hide()
    theme_manager.apply_theme('warm', app)
    settle(app)
    assert detached not in app.style().deferred
    assert detached.palette().color(QPalette.Window) == app.palette().color(QPalette.Window)
    unmanaged = QWidget()
    foreign = QWidget(unmanaged)
    foreign.hide()
    unmanaged.show()
    settle(app)
    foreign.ensurePolished()
    theme_manager.apply_theme('grape', app)
    settle(app)
    assert foreign not in app.style().deferred
    assert not foreign.testAttribute(Qt.WA_SetPalette)
