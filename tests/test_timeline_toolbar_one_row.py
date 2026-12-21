"""Timeline toolbar on one row, transport under the video, full tooltips (2026-10-21)."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QSize
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from twobyteasr.studio.studio_toolbar_layout import fold_plan, install_command_groups


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


def _bar(app, width, *, fold=("display", "view")):
    """editing 300 | transport 560 | view 120 | display 200 | output 160 (fixed widths)."""
    host = QWidget()
    outer = QVBoxLayout(host)
    old = QHBoxLayout()
    outer.addLayout(old)
    starts = {}
    for role, sizes in (("editing", [300]), ("transport", [560]), ("view", [120]),
                        ("display", [200]), ("output", [160])):
        for size in sizes:
            widget = QPushButton(role)
            widget.setFixedSize(QSize(size, 32))
            old.addWidget(widget)
            starts.setdefault(role, widget)
    page = type("Page", (), {})()
    install_command_groups(page, outer, old, starts["transport"], starts["view"],
                           toggles_start=starts["display"], output_start=starts["output"], fold=fold)
    host.resize(width, 200)
    host.show()
    app.processEvents()
    return host, page


def _roles(page):
    return {group.property("commandGroup"): group for group in page._timeline_group_widgets}


def test_transport_aims_at_the_anchor_and_folds_display_then_view(app):
    host, page = _bar(app, 1700)
    flow, bar, groups = page._timeline_command_layout, page._timeline_command_bar, _roles(page)
    foldable = {role: groups[role] for role in ("display", "view")}
    flow.center_anchor = lambda: 700
    # Everything fits with the transport centred on x=700.
    assert fold_plan(flow, 1700, foldable) == set()
    # Narrower: the right side cannot hold display and still centre -> fold it.
    assert fold_plan(flow, 1450, foldable) == {"display"}
    # Narrower still: fold the zoom group too.
    assert fold_plan(flow, 1300, foldable) == {"display", "view"}
    bar.refit()
    flow.invalidate()
    flow.activate()
    app.processEvents()
    transport = groups["transport"]
    centre = transport.mapTo(bar, transport.rect().topLeft()).x() + transport.width() / 2
    assert abs(centre - 700) <= 1
    assert not groups["display"].isHidden() and not groups["view"].isHidden()
    # The plan depends only on width and anchor: repeated refits agree.
    host.resize(1450, 200)
    app.processEvents()
    assert groups["display"].isHidden() and not groups["view"].isHidden()
    bar.refit()
    assert groups["display"].isHidden()
    host.resize(1700, 200)
    app.processEvents()
    assert not groups["display"].isHidden()
    host.close()


def test_bars_that_do_not_opt_in_still_wrap_and_keep_every_group(app):
    host, page = _bar(app, 900, fold=())
    groups = _roles(page)
    assert not any(group.isHidden() for group in groups.values())
    tops = {group.mapTo(page._timeline_command_bar, group.rect().topLeft()).y() for group in groups.values()}
    assert len(tops) > 1
    host.close()


def test_tooltip_grows_to_the_font_the_window_sheet_gave_it(app):
    from twobyteasr.design.theme_manager import _fit_tooltip
    tip = QLabel("添加字幕 (T) · 在播放头创建字幕块")
    font = QFont(tip.font())
    font.setPixelSize(12)
    tip.setFont(font)
    tip.resize(tip.sizeHint())
    small = tip.width()
    font.setPixelSize(14)  # the zoomed window sheet, applied on Show
    tip.setFont(font)
    _fit_tooltip(tip)
    assert tip.width() >= tip.sizeHint().width() > small
    screen = tip.screen().availableGeometry()
    assert screen.contains(tip.geometry()) or tip.width() > screen.width()


def test_studio_bar_moves_tracks_media_and_transitions_into_more_and_adds_plus(app):
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    page = SubtitleStudioPage()
    app.processEvents()
    try:
        # 2026-12-20 (toolbar layout 甲): 「新增」 says what each button makes.
        assert page.add_subtitle_button.text() == "字幕"
        for button in (page.media_pool_button, page.add_video_track_button, page.add_subtitle_track_button,
                       page.transition_button):
            assert button.isHidden() and button.parentWidget() is page
        more = page.cue_more_button.menu()
        more.aboutToShow.emit()
        texts = [action.text() for action in more.actions()]
        # 2026-11-10 (user): 编辑当前字幕 / 排版 / 素材与转场; new tracks only from "+",
        # AI commands only from「AI 工具」.
        assert texts[-3:] == ["打开媒体池", "镜头检测…", page.transition_button.toolTip()]
        assert "新建字幕轨" not in texts and not any("AI 断句" in text or "所有字幕操作" in text for text in texts)
        assert "排版" in texts and any("重新排版全部字幕" in text for text in texts)
        assert more.actions()[-1].menu() is page.transition_button.menu()
        # A second opening keeps the shared transition submenu alive.
        more.aboutToShow.emit()
        assert more.actions()[-1].menu() is page.transition_button.menu()
        plus = page.timeline_add_track_button
        assert plus.parentWidget() is page.timeline
        plus.menu().aboutToShow.emit()
        assert [action.text() for action in plus.menu().actions()] == ["新建字幕轨", "新建视频轨", "新建摄像机"]
        for toggle, name in ((page.waveform_toggle, "波形"), (page.filmstrip_toggle, "缩略图"),
                             (page.follow_playhead_toggle, "跟随播放头"), (page.snap_toggle, "自动吸附")):
            assert toggle.text() == "" and toggle.accessibleName() == name and toggle.toolTip()
        options = page.timeline_options_button.menu()
        options.aboutToShow.emit()
        names = [action.text() for action in options.actions()]
        # 2026-12-20 (toolbar layout 甲): every display switch left the bar and is listed here, then 次要角色.
        assert [name for name in names if name] == [
            "时间轴上显示", "波形", "缩略图", "频谱", "词时码", "待核时码", "声音事件", "编辑声音事件…",
            "播放头与吸附", page.selection_center_toggle.accessibleName(), "跟随播放头", "自动吸附", "精细打轴",
            "次要角色", "没有次要角色分组"]
        # Zoom commands appear only while folded off the bar; layout moved out.
        assert not any("缩小时间轴" in name or "排版" in name or "避让" in name for name in names)
        # Unchecking in the menu unchecks the switch.
        options.actions()[names.index("自动吸附")].setChecked(False)
        assert not page.snap_toggle.isChecked()
        # No group folds away any more: a narrow bar shortens its buttons instead (timeline_bar_jia.STEPS).
        assert page._timeline_command_bar._fold_groups == {} and page._timeline_bar_fit is not None
    finally:
        page.close_page()
        page.deleteLater()
        app.processEvents()


def test_shape_click_hold_corner_right_alt_and_selection(app):
    from types import SimpleNamespace
    from PySide6.QtCore import Qt, QPoint
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QToolButton
    from twobyteasr.studio import timeline_new_layer as layers
    made = []
    page = SimpleNamespace(project=object(), _tool_button=lambda *_: QToolButton(),
                           media_pool_panel=SimpleNamespace(_generate=lambda _, shape: made.append(shape)))
    layers._shape_button(page)
    button = page.new_shape_button
    button.resize(42, 42)
    button.show()
    QTest.qWait(30)
    try:
        menu = button.menu()
        QTest.mouseClick(button, Qt.LeftButton)
        assert made == ['rect'] and not menu.isVisible()
        QTest.mouseClick(button, Qt.LeftButton, Qt.AltModifier)
        assert made == ['rect'] and button.shape == 'ellipse' and '椭圆' in button.toolTip()
        QTest.mouseClick(button, Qt.LeftButton)
        assert made[-1] == 'ellipse'
        QTest.mouseClick(button, Qt.RightButton)
        assert menu.isVisible()
        menu.actions()[2].trigger()
        menu.close()
        QTest.mouseClick(button, Qt.LeftButton)
        assert made == ['rect', 'ellipse', 'polygon', 'polygon']
        QTest.mouseClick(button, Qt.LeftButton, pos=QPoint(38, 38))
        assert menu.isVisible()
        menu.close()
        QTest.mousePress(button, Qt.LeftButton)
        QTest.qWait(265)
        assert menu.isVisible()
        QTest.mouseRelease(button, Qt.LeftButton)
        assert len(made) == 4
    finally:
        button.menu().close()
        button.close()
        button.deleteLater()


def test_new_layers_are_made_from_the_bar_and_the_group_only_shrinks(app, monkeypatch):
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    page = SubtitleStudioPage()
    made = []
    page.media_pool_panel._generate = lambda kind, **how: made.append((kind, how))
    try:
        bar = page._timeline_command_bar
        group = page.new_layer_button.parentWidget()
        assert group.property("commandGroup") == "layers"
        quick = [page.new_text_button, page.new_shape_button, page.new_paint_button]
        bar.resize(2600, bar.height())
        bar.refit()
        assert not any(button.isHidden() for button in (*quick, page.new_layer_button)) and not group.isHidden()
        answers = {}
        for width in (1700, 2600, 900, 1700, 900):     # the same answer every time, whatever was folded before
            bar.resize(width, bar.height())
            bar.refit()
            answers.setdefault(width, [button.isHidden() for button in quick])
            assert [button.isHidden() for button in quick] == answers[width]
            assert not page.new_layer_button.isHidden() and not group.isHidden()
        # 2026-12-20 (toolbar layout 甲): they are the last to give way, and only where one row needs it.
        assert answers[1700] == [False, False, False] and answers[900] == [True, True, True]
        page.new_text_button.click()
        assert made == []                               # no project: told, nothing made
        monkeypatch.setattr(type(page), "project", object())
        page.new_text_button.click()
        menu = page.new_layer_button.menu()
        menu.aboutToShow.emit()
        rows = {action.text(): action for action in menu.actions() if action.text()}
        assert {"文字图层", "画笔图层", "矩形", "椭圆", "多角星", "钢笔路径（空白）", "调整图层", "色块…", "渐变…"} <= set(rows)
        rows["调整图层"].trigger()
        rows["渐变…"].trigger()
        shapes = page.new_shape_button.menu()
        shapes.aboutToShow.emit()
        shapes.actions()[1].trigger()
        assert made == [("text", {}), ("adjustment", {}), ("matte", {"gradient": True}), ("shape", {"shape": "ellipse"})]
    finally:
        monkeypatch.undo()
        page.close_page()
        page.deleteLater()
        app.processEvents()


def _layers_bar(app, width):
    """editing 300 | layers 60 + four 40 px buttons | cue 160 | transport 560 | output 160 (fixed widths)."""
    host = QWidget()
    outer = QVBoxLayout(host)
    old = QHBoxLayout()
    outer.addLayout(old)
    starts, quick = {}, []
    for role, sizes in (("editing", [300]), ("layers", [40, 40, 40, 40, 52]), ("cue", [160]), ("transport", [560]),
                        ("output", [160])):
        for size in sizes:
            widget = QPushButton(role)
            widget.setFixedSize(QSize(size, 32))
            old.addWidget(widget)
            starts.setdefault(role, widget)
            if role == "layers" and size == 40:
                quick.append(widget)
    page = type("Page", (), {})()
    install_command_groups(page, outer, old, starts["transport"], None, output_start=starts["output"],
                           layers_start=starts["layers"], cue_start=starts["cue"], shrink={"layers": quick},
                           fold=("layers", "cue"), gap=8)
    host.resize(width, 200)
    host.show()
    app.processEvents()
    return host, page


def test_the_layer_buttons_stay_longer_than_the_cue_pill_and_stay_when_the_bar_wraps_anyway(app):
    """2026-12-14 (user: 文字、画笔、木偶 gone again): on a 1920 window they had always folded."""
    host, page = _layers_bar(app, 1600)
    flow, groups = page._timeline_command_layout, _roles(page)
    foldable = {role: groups[role] for role in ("layers", "cue")}
    flow.center_anchor = None
    # Pills 308 + 228 + 168 + 584 + 168, 4 gaps of 8 and 22 of margins: all fits from 1510, the transport off centre.
    assert fold_plan(flow, 1520, foldable) == set()
    # Room for one of them: the cue pill goes, the layer buttons stay.
    assert fold_plan(flow, 1400, foldable) == {"cue"}
    # One row only without the buttons too.
    assert fold_plan(flow, 1250, foldable) == {"cue", "layers"}
    # Narrower than that the bar wraps anyway; the buttons stay unless they would need a row of their own.
    assert fold_plan(flow, 1100, foldable) == {"cue"}
    host.close()
