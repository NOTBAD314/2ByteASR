"""Where the picture's controls stand (2026-12-23, user: the black strip under the picture).

The bar takes the theme's surface; the user picks 完整工具栏, 并入播放栏 or 隐藏 and the choice is there after a
restart. In every layout every function of the bar can still be reached and does what it did; a hidden bar comes back
with a right click on the timeline bar; in a narrow window the picture's controls give way, never playing, the time,
the speed or the tools.
"""
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, QSettings, Qt
from PySide6.QtGui import QContextMenuEvent, QMouseEvent
from PySide6.QtWidgets import QApplication, QSlider, QWidgetAction

from tests.test_timeline_bar_jia_20261220 import _row, _shell
from twobyteasr.studio import picture_bar_layout as placed
from twobyteasr.studio import preview_foot_bar as under
from twobyteasr.studio import timeline_bar_jia as jia


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


def _page():
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    return SubtitleStudioPage()


def _end(app, page):
    page.close_page(); page.close(); page.deleteLater(); app.processEvents()


@pytest.fixture(scope='module')
def restarted(app):
    """The workbench opened a second time, once for this file: one costs about 2 s, all the folding steps 0.4 s. It opens
    with whatever layout is saved when it is first asked for."""
    built = []

    def page():
        if not built:
            built.append(_page())
        return built[0]
    yield page
    for one in built:
        _end(app, one)


def _open(menu):
    menu.aboutToShow.emit()
    return [action for action in menu.actions() if not action.isSeparator()]


def _entry(menu, text):
    return next(action for action in _open(menu) if action.text() == text)


def _shown(page, widget):
    """Whether ``widget`` stands on a bar that is there (the page itself is not on screen here)."""
    for bar in (page.preview_foot_bar, page._timeline_command_bar):
        if widget is bar:
            return not bar.isHidden()
        if bar.isAncestorOf(widget):
            return not bar.isHidden() and widget.isVisibleTo(bar)
    return False


def _picture_menu_check(page, monkeypatch):
    """A function that opens a menu of the picture's tools and uses what is in it."""
    quality, volume, counts, scales = page.preview_scale_box, page.volume_slider, [], []
    monkeypatch.setattr(page.space_views, 'set_count', lambda count, **_how: counts.append(count))
    monkeypatch.setattr(page, '_set_preview_scale', lambda value, **_how: scales.append(value))

    def use_picture_menu(menu, *, quality_in, volume_in):
        rows = _open(menu)
        texts = [action.text() for action in rows]
        assert page.canvas_guides.menu in [action.menu() for action in rows]
        assert page.capture_menu_button.menu() in [action.menu() for action in rows]
        next(action for action in rows if action.text() == '两个视图：摄像机和顶视图').trigger()
        assert counts.pop() == 2
        assert ('1/2 画质' in texts) == quality_in
        sliders = [action for action in rows if isinstance(action, QWidgetAction) and action.defaultWidget() is not None
                   and action.defaultWidget().objectName() == 'pictureVolumeRow']
        assert len(sliders) == int(volume_in)
        if quality_in:
            wanted = '1/2 画质' if quality.currentText() != '1/2 画质' else '1/4 画质'
            next(action for action in rows if action.text() == wanted).trigger()
            assert quality.currentText() == wanted and scales[-1] == float(quality.currentData())
        if volume_in:
            slider = sliders[0].defaultWidget().findChild(QSlider)
            assert slider.value() == volume.value()
            slider.setValue(33)
            assert volume.value() == 33
            volume.setValue(61)
            assert slider.value() == 61
    return use_picture_menu


def _click(app, widget):
    at, left = QPointF(widget.rect().center()), Qt.MouseButton.LeftButton
    for kind, held in ((QEvent.Type.MouseButtonPress, left), (QEvent.Type.MouseButtonRelease, Qt.MouseButton.NoButton)):
        event = QMouseEvent(kind, at, QPointF(widget.mapToGlobal(at.toPoint())), left, held, Qt.KeyboardModifier.NoModifier)
        app.sendEvent(widget, event)
        assert event.isAccepted()                       # passed on, a menu around it would take the click and close


def _cover_place(page):
    from twobyteasr.app import film_places
    return film_places.target_of(page, 'cover')[0]


def _narrow_places_check(page):
    """With the full bar: the 「做封面」 step in a very narrow column, the search's menu, and the title bar."""
    foot, layout = page.preview_foot_bar, page.picture_bar_layout
    foot.parentWidget().layout().removeWidget(foot)             # else the column gives the bar its width back
    foot.resize(60, under.HEIGHT)
    foot.refit()
    assert foot.level == len(under.STEPS) and foot.capture_button.isHidden()
    assert _cover_place(page) is foot.fold_button        # was 「更多」, which has no 截图 then
    # 万能秒搜: every tool in one menu, 画质 and 音量 too although the bar shows them.
    assert layout.folded() == ()
    menu = layout.show_tools()
    rows = [action for action in menu.actions() if not action.isSeparator()]
    assert {'1/2 画质', '画面工具栏', '截图', '标尺与参考线'} <= {action.text() for action in rows}
    assert [action.defaultWidget().objectName() for action in rows if isinstance(action, QWidgetAction)
            and action.defaultWidget() is not None].count('pictureVolumeRow') == 1
    menu.close()
    # The title bar in a window narrower than it can be: 对象蒙版与追踪 leaves it too, and 「•••」 holds it.
    page.width = lambda: 300
    try:
        page._fit_studio_toolbar(True)
    finally:
        del page.width
    assert page.object_mask_button.isHidden() and page._studio_toolbar_collapsed[-1] is page.object_mask_button
    assert page.object_mask_button.text() in [action.text() for action in _open(page.workspace_more_button.menu())]


def test_the_volume_is_kept_and_the_speaker_mutes_and_restores(app):
    """It went back to 70 at every start, and the speaker beside the slider did nothing."""
    settings = QSettings('2ByteASR', '2ByteASR')
    settings.remove(under.VOLUME_KEY)
    slider, speaker = QSlider(Qt.Orientation.Horizontal), under._IconLabel('fa5s.volume-up')
    try:
        slider.setRange(0, 100)
        slider.setValue(under.saved_volume())
        assert slider.value() == 70
        sound = under.PlayVolume(slider)
        sound.glyph(speaker)
        slider.setSliderPosition(30)                    # what a drag, a click on the groove and the wheel do
        assert slider.value() == 30 == under.saved_volume()
        _click(app, speaker)
        assert slider.value() == 0 and speaker.name == 'fa5s.volume-mute' and under.saved_volume() == 30
        _click(app, speaker)
        assert slider.value() == 30 and speaker.name == 'fa5s.volume-up'
        slider.setValue(5)                              # the program's own change is not the user's choice
        assert under.saved_volume() == 30
        slider.setSliderPosition(0)                     # dragged to silence: that is a choice, and it is visible
        assert under.saved_volume() == 0 and speaker.name == 'fa5s.volume-mute'
        _click(app, speaker)
        assert slider.value() == 70 == under.saved_volume()
        for stored, read in (('nonsense', 70), (400, 100), ('12', 12)):
            settings.setValue(under.VOLUME_KEY, stored)
            assert under.saved_volume() == read
    finally:
        settings.remove(under.VOLUME_KEY)
        slider.deleteLater(); speaker.deleteLater()


def test_the_bar_is_the_themes_surface_and_reads_on_it():
    from twobyteasr.design.ui_theme import contrast_ratio, theme_definition
    from twobyteasr.studio.preview_foot_bar import foot_colours
    for key in ('matcha', 'sand', 'paper', 'bunny_day', 'taro', 'cinema', 'bunny_night', 'graphite'):
        theme = theme_definition(key)
        c = foot_colours(theme)
        assert c['ground'] == theme.shell, key                                   # one ground with the timeline bar
        assert contrast_ratio(c['ink'], c['chip']) >= 4.5, (key, c)
        assert contrast_ratio(c['on_accent'], c['accent']) >= 3.0, (key, c)
        if theme.is_light:
            assert contrast_ratio(c['ground'], '#000000') >= 12, (key, c['ground'])       # was near black in every theme


def test_each_layout_is_remembered_and_reaches_every_function(app, restarted, monkeypatch):
    QSettings('2ByteASR', '2ByteASR').remove(placed.KEY)
    page = _page()
    from twobyteasr.app import film_places
    monkeypatch.setattr(film_places, '_shown', lambda widget: widget is not None and _shown(page, widget))
    said = []
    monkeypatch.setattr(page, '_show_studio_hint', lambda text: said.append(text) if '画面工具' in text else None)
    try:
        layout, foot, bar = page.picture_bar_layout, page.preview_foot_bar, page._timeline_command_bar
        quality, volume = page.preview_scale_box, page.volume_slider
        use_picture_menu = _picture_menu_check(page, monkeypatch)
        assert layout.layout == placed.FULL and _shown(page, foot)
        assert all(_shown(page, widget) for widget in (quality, volume, foot.fold_button if foot.level == 5 else foot.capture_button))
        bar.resize(2600, bar.height())
        bar.refit()
        fit = page._timeline_bar_fit
        full_plans = [fit.row_width(level) for level in range(len(jia.STEPS) + 1)]

        # 并入播放栏, from 「显示」: 画质 and 音量 before the speed, the rest in the capsule's 「⋯」.
        _entry(_entry(page.timeline_options_button.menu(), '画面工具栏').menu(), '并入播放栏').trigger()
        assert layout.layout == placed.INLINE == placed.saved_layout() and not _shown(page, foot)
        capsule = page.play_button.parentWidget()
        inner = capsule.layout()
        assert {widget.parentWidget() for widget in (quality, volume, page.speed_box, page.picture_more_button)} == {capsule}
        order = [inner.indexOf(widget) for widget in (page.play_button, page.timecode_input, quality, foot.volume_icon, volume,
                                                      page.speed_box, page.picture_more_button)]
        assert order == sorted(order)
        assert all(_shown(page, widget) for widget in (quality, volume, page.speed_box, page.picture_more_button))
        use_picture_menu(page.picture_more_button.menu(), quality_in=False, volume_in=False)
        assert _cover_place(page) is page.picture_more_button and not said
        volume.setSliderPosition(35)

        # A restart: the new window opens in the same layout.
        second = restarted()
        assert second.picture_bar_layout.layout == placed.INLINE and not _shown(second, second.preview_foot_bar)
        assert second.volume_slider.value() == 35                            # was 70 again
        assert second.preview_scale_box.parentWidget() is second.play_button.parentWidget()

        # 隐藏, from the 「⋯」 itself: all of it in 「更多」 > 画面工具.
        _entry(_entry(page.picture_more_button.menu(), '画面工具栏').menu(), '隐藏').trigger()
        assert layout.layout == placed.HIDDEN == placed.saved_layout() and not _shown(page, foot)
        assert len(said) == 1 and '更多' in said[0]                          # where the tools went
        assert _cover_place(page) is page.cue_more_button
        assert not any(_shown(page, widget) for widget in (quality, volume, page.picture_more_button))
        use_picture_menu(_entry(page.cue_more_button.menu(), '画面工具').menu(), quality_in=True, volume_in=True)
        assert _shown(page, page.play_button) and _shown(page, page.speed_box)

        # A hidden bar comes back with a right click on the timeline bar, on a button of it too.
        point = QPoint(4, 4)
        app.sendEvent(page.play_button, QContextMenuEvent(QContextMenuEvent.Reason.Mouse, point, page.play_button.mapToGlobal(point)))
        menu = layout._menu
        rows = {action.text(): action for action in menu.actions() if action.text()}
        assert list(rows) == ['画面工具栏', '完整工具栏', '并入播放栏', '隐藏', '恢复默认']
        assert [rows[name].isChecked() for name in list(rows)[1:4]] == [False, False, True] and rows['恢复默认'].isEnabled()
        rows['恢复默认'].trigger()
        menu.close()
        assert layout.layout == placed.FULL == placed.saved_layout() and _shown(page, foot)
        assert quality.parentWidget() is foot and volume.parentWidget() is foot and foot.lent()[-1] is volume
        assert [foot.row.indexOf(widget) for widget in foot.lent()] == [0, 1, 2]
        assert not _entry(layout.choices_menu(page.cue_more_button.menu()), '恢复默认').isEnabled()
        assert '画面工具' not in [action.text() for action in _open(page.cue_more_button.menu())]
        # The bar's own order of giving way is what it was.
        assert [fit.row_width(level) for level in range(len(jia.STEPS) + 1)] == full_plans
        _narrow_places_check(page)
    finally:
        QSettings('2ByteASR', '2ByteASR').remove(placed.KEY)
        QSettings('2ByteASR', '2ByteASR').remove(under.VOLUME_KEY)
        _end(app, page)


def test_in_the_playback_capsule_the_picture_gives_way_before_playing_and_the_tools(app, restarted, monkeypatch):
    """并入播放栏 in narrower and narrower windows. What a step takes off the bar is in the 「⋯」 from then on."""
    QSettings('2ByteASR', '2ByteASR').setValue(placed.KEY, placed.INLINE)
    page = restarted()
    try:
        foot, fit, quality, volume = page.preview_foot_bar, page._timeline_bar_fit, page.preview_scale_box, page.volume_slider
        use_picture_menu = _picture_menu_check(page, monkeypatch)
        assert page.picture_bar_layout.layout == placed.INLINE
        shell, bar = _shell(app, page, 1920)
        try:
            always = [page.play_button, page.timecode_input, page.speed_box, page.picture_more_button, page.selection_tool_button,
                      page.razor_tool_button, page.merge_tool_button, page.add_subtitle_button, page.new_layer_button]
            plans = [fit.row_width(level) for level in range(len(jia.PICTURE_STEPS) + 1)]
            assert plans == sorted(plans, reverse=True) and len(set(plans)) == len(plans)
            for level in range(len(jia.PICTURE_STEPS) + 1):
                got = _row(app, page, shell, bar, plans[level] + jia.SLACK)
                assert got['rows'] == 1 and got['level'] == level, (level, got)
                assert all(widget.isVisible() for widget in always), level
                assert quality.isHidden() == (level >= 5) and volume.isHidden() == foot.volume_icon.isHidden() == (level >= 7)
                worded = page.add_subtitle_button.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonTextBesideIcon
                assert worded == (level < 6)
                if level >= 5:
                    use_picture_menu(page.picture_more_button.menu(), quality_in=True, volume_in=level >= 7)
            assert _row(app, page, shell, bar, plans[0] + 40)['level'] == 0 and quality.isVisible() and volume.isVisible()
        finally:
            shell.close(); shell.deleteLater()
    finally:
        QSettings('2ByteASR', '2ByteASR').remove(placed.KEY)
