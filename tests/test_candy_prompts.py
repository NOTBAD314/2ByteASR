"""The two candy questions (2026-11-15): 「三颗糖」 save before leaving, 「两张卡片」 recovery."""
from __future__ import annotations

import os
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


def _shown(dialog, app):
    dialog.show()
    for _ in range(5):
        app.processEvents()


# ---------------------------------------------------------------- 三颗糖
@pytest.mark.parametrize('button, expected', [('save_button', 'save'), ('discard_button', 'discard'),
                                              ('cancel_button', 'cancel')])
def test_each_candy_gives_its_answer(app, button, expected):
    from twobyteasr.projects.save_changes_dialog import SaveChangesDialog
    dialog = SaveChangesDialog(None, '退出应用', '第3集')
    _shown(dialog, app)
    assert dialog.windowFlags() & Qt.WindowType.FramelessWindowHint          # our own round frame
    getattr(dialog, button).click()
    assert dialog.choice == expected and not dialog.isVisible()
    dialog.deleteLater()


def test_enter_saves_and_escape_cancels(app):
    from twobyteasr.projects.save_changes_dialog import SaveChangesDialog
    dialog = SaveChangesDialog(None, '退出应用', '第3集')
    _shown(dialog, app)
    assert dialog.save_button.isDefault()
    QTest.keyClick(dialog, Qt.Key.Key_Escape)
    assert dialog.choice == 'cancel'
    again = SaveChangesDialog(None, '退出应用')
    _shown(again, app)
    QTest.keyClick(again.save_button, Qt.Key.Key_Return)
    assert again.choice == 'save'
    for item in (dialog, again):
        item.deleteLater()


def test_the_candies_say_what_they_do_and_look_different(app):
    from twobyteasr.projects.save_changes_dialog import SaveChangesDialog
    dialog = SaveChangesDialog(None, '退出应用', '第3集')
    _shown(dialog, app)
    tiles = (dialog.save_button, dialog.discard_button, dialog.cancel_button)
    assert [tile.property('tone') for tile in tiles] == ['save', 'drop', 'back']
    assert all(tile.title.text() and tile.note.text() for tile in tiles)
    assert dialog.save_button.badge is not None and dialog.save_button.badge.isVisible()
    heights = {tile.height() for tile in tiles}
    # 2026-11-15 evening: compact candies (icon and name on one line), still not squashed buttons.
    assert 60 <= min(heights) <= 90, heights
    assert dialog.height() <= 290, dialog.height()                # the first build was about 400
    sticker = dialog.save_button.badge
    corner = dialog.save_button.mapTo(dialog, dialog.save_button.rect().topLeft())
    assert sticker.parentWidget() is dialog and sticker.text() == '推荐'
    assert sticker.geometry().contains(corner)                    # hangs over the save tile's corner
    texts = ' '.join(label.text() for label in dialog.findChildren(type(dialog.save_button.title)))
    assert '退出应用' in texts and '第3集' in texts
    dialog.deleteLater()


@pytest.mark.parametrize('standard, expected', [('Save', 'save'), ('Discard', 'discard'), ('Cancel', 'cancel')])
def test_audits_can_still_answer_by_standard_button(app, standard, expected):
    from PySide6.QtWidgets import QMessageBox
    from twobyteasr.acceptance.question_boxes import question_boxes
    from twobyteasr.projects.save_changes_dialog import SaveChangesDialog
    dialog = SaveChangesDialog(None, '退出应用', '第3集')
    _shown(dialog, app)
    which = QMessageBox.StandardButton
    assert isinstance(dialog, question_boxes())
    assert dialog.standardButtons() == which.Save | which.Discard | which.Cancel
    assert dialog.button(which.Yes) is None and len(dialog.buttons()) == 3
    assert '退出应用' in dialog.text() and '第3集' in dialog.informativeText()
    dialog.button(getattr(which, standard)).click()
    assert dialog.choice == expected
    dialog.deleteLater()


def test_the_dirty_guard_asks_with_the_candies(app, monkeypatch):
    from types import SimpleNamespace
    from twobyteasr.projects import save_changes_dialog
    from twobyteasr.projects.project_dirty_guard import DirtyGuardChoice, ProjectDirtyGuard
    asked = []
    monkeypatch.setattr(save_changes_dialog, 'ask_save_changes',
                        lambda parent, action, name, kept: asked.append((action, name, kept)) or 'discard')
    page = SimpleNamespace(project=SimpleNamespace(media=SimpleNamespace(display_name='第3集.mp4')))
    assert ProjectDirtyGuard(page)._prompt('退出应用') == DirtyGuardChoice.DISCARD
    page._versions_enabled = True                 # then 「不保存」 says where the edits can be found
    ProjectDirtyGuard(page)._prompt('退出应用')
    assert asked == [('退出应用', '第3集.mp4', False), ('退出应用', '第3集.mp4', True)]


@pytest.mark.parametrize('answer, kept', [('DISCARD', False), ('CANCEL', True)])
def test_dont_save_takes_the_recovery_point_with_it(tmp_path, answer, kept):
    """「不保存」 must not come back: opening restores a newer autosave without asking now."""
    from types import SimpleNamespace
    from tests.test_project_recovery_inspection import fixture
    from twobyteasr.projects.project_dirty_guard import DirtyGuardChoice, ProjectDirtyGuard
    from twobyteasr.projects.studio_project import recoverable_autosave
    path, official, candidate = fixture(tmp_path)
    assert recoverable_autosave(path) == candidate
    from twobyteasr.projects.project_read_cache import identity
    from twobyteasr.projects.project_recovery_inspection import signature
    from twobyteasr.projects.studio_project import autosave_effective_mtime_ns, load_project
    # Only the recovery actually loaded by this window can be declined.
    loaded = load_project(candidate)
    assert loaded.cues[0].text == 'recovered' and official.cues[0].text == 'official'
    loaded._loaded_recovery_source = candidate, identity(candidate), autosave_effective_mtime_ns(candidate)
    loaded._loaded_recovery_signature = signature(candidate)
    page = SimpleNamespace(project=loaded, project_path=path, _recovered_autosave_pending=True,
                           undo_stack=SimpleNamespace(isClean=lambda: False))
    ProjectDirtyGuard(page).confirm('退出应用', choice_provider=lambda _action: getattr(DirtyGuardChoice, answer))
    assert candidate.exists() is kept
    assert (recoverable_autosave(path) is not None) is kept


# ---------------------------------------------------------------- 两张卡片
def _request(tmp_path, error=''):
    from twobyteasr.projects.project_recovery_dialog import RecoveryChoice
    official, candidate = tmp_path / 'p.2byteproj', tmp_path / 'p.autosave'
    for path in (official, candidate):
        path.write_text('{}', 'utf8')
    yesterday = time.time() - 86400
    os.utime(official, (yesterday, yesterday))
    return RecoveryChoice(candidate, official, error)


def test_days_are_named_so_times_never_read_backwards(tmp_path):
    from twobyteasr.projects.project_recovery_dialog import saved_at
    path = tmp_path / 'f'
    path.write_text('x', 'utf8')
    stamp = datetime(2026, 11, 14, 22, 27).timestamp()
    os.utime(path, (stamp, stamp))
    assert saved_at(path, today=date(2026, 11, 14)) == ('22:27', '今天')
    assert saved_at(path, today=date(2026, 11, 15)) == ('22:27', '昨天')
    assert saved_at(path, today=date(2026, 11, 20)) == ('22:27', '11月14日')
    assert saved_at(tmp_path / 'missing') == ('--:--', '')


@pytest.mark.parametrize('name, expected', [('recovery_recover', 'recover'), ('recovery_saved', 'saved'),
                                            ('recovery_ignore', 'ignore')])
def test_a_card_or_the_link_is_the_answer(app, tmp_path, name, expected):
    from twobyteasr.projects.project_recovery_dialog import RecoveryDialog
    dialog = RecoveryDialog(None, _request(tmp_path))
    _shown(dialog, app)
    button = next(b for b in dialog.buttons() if b.objectName() == name)       # the audits' way in
    button.click()
    assert dialog.choice == expected and not dialog.isVisible()
    dialog.deleteLater()


def test_escape_cancels_and_the_newer_autosave_is_marked(app, tmp_path):
    from twobyteasr.projects.project_recovery_dialog import RecoveryDialog
    dialog = RecoveryDialog(None, _request(tmp_path, error='denied'))
    _shown(dialog, app)
    assert dialog.recover_button.property('newer') is True and dialog.recover_button.ribbon is not None
    assert dialog.saved_button.property('newer') is False and dialog.recover_button.isDefault()
    assert 'denied' in dialog.informativeText()
    assert dialog.recover_button.height() >= 120
    QTest.keyClick(dialog, Qt.Key.Key_Escape)
    assert dialog.choice == 'cancel'
    dialog.deleteLater()


def test_the_box_puts_the_default_back(app, tmp_path):
    from twobyteasr.app import application_settings as settings
    from twobyteasr.projects.project_recovery_dialog import RecoveryDialog
    settings.save_hub_preferences('', True, 60, 9, True, True, 'ask')
    assert settings.effective_recovery_policy(settings.read_studio_preferences()) == 'ask'
    dialog = RecoveryDialog(None, _request(tmp_path))
    _shown(dialog, app)
    dialog.always.setChecked(True)
    dialog.recover_button.click()
    assert settings.effective_recovery_policy(settings.read_studio_preferences()) == 'auto'
    dialog.deleteLater()


# ---------------------------------------------------------------- the interface zoom (2026-12-10)
SCREEN = 1920        # the free width of the screen the windows open on (the offscreen one is 800 wide)
SHADOW = 16          # rounded_window.SHADOW: the frame's shadow either side, in logical px


@pytest.fixture
def zoom(app, monkeypatch):
    """``zoom(percent, screen)`` sets the interface zoom. Windows then open the way they do in the app:
    the theme manager's own Show hook runs the zoom pass (``ui_zoom.window_shown``) on each of them."""
    from twobyteasr.app import candy_prompt, ui_zoom
    from twobyteasr.design.theme_manager import _ThemeRootFilter
    hook = None
    if getattr(app, '_theme_root_filter', None) is None:       # else the application's own is already there
        hook = _ThemeRootFilter(app)
        app.installEventFilter(hook)

    def set_zoom(percent: int, screen: int = SCREEN) -> float:
        monkeypatch.setitem(ui_zoom._state, 'percent', percent)
        monkeypatch.setitem(ui_zoom._state, 'touched', percent != 100)
        monkeypatch.setattr(candy_prompt, '_screen_width', lambda _dialog: screen, raising=False)
        return percent / 100
    yield set_zoom
    if hook is not None:
        app.removeEventFilter(hook)
        hook.deleteLater()


def _candy(kind: str, tmp_path):
    if kind == 'save':
        from twobyteasr.projects.save_changes_dialog import SaveChangesDialog
        return SaveChangesDialog(None, '退出应用', '第3集')
    if kind == 'recovery':
        from twobyteasr.projects.project_recovery_dialog import RecoveryDialog
        return RecoveryDialog(None, _request(tmp_path))
    if kind == 'message':
        from twobyteasr.app.candy_message import CandyChoice, CandyMessage
        return CandyMessage(None, title='提示', heading='要继续吗？', detail='这一步可以稍后再做。', default='cancel',
                            choices=[CandyChoice('go', '继续', '接着做', 'save'), CandyChoice('cancel', '取消', '先不做')])
    from twobyteasr.app.quota_alert import QuotaAlertDialog, QuotaProblem
    return QuotaAlertDialog(None, QuotaProblem('moss', 'MOSS', 'insufficient balance', 'https://example.invalid/'),
                            can_stop=True)


def _closed(dialog, app):
    dialog.close()
    dialog.deleteLater()
    app.processEvents()


def _frame_problems(dialog) -> list:
    """The frame against its window: cut off by it, or not the size its content asks for."""
    root, needed = dialog.chrome.root, dialog.layout().totalMinimumSize()
    shadow = (dialog.width() - root.width()) // 2
    found = []
    if root.x() != shadow or root.x() + root.width() + shadow != dialog.width():
        found.append(('frame not inside its window', root.geometry().getRect(), dialog.size().toTuple()))
    if dialog.width() < needed.width() or dialog.height() < needed.height():
        found.append(('window smaller than its content', dialog.size().toTuple(), needed.toTuple()))
    if dialog.height() != dialog.sizeHint().height():
        found.append(('height is not the content\'s', dialog.height(), dialog.sizeHint().height()))
    return found


@pytest.mark.parametrize('percent', [125, 150, 200])
@pytest.mark.parametrize('kind', ['save', 'recovery', 'message', 'quota'])
def test_a_candy_window_is_scaled_once_when_it_opens(app, zoom, tmp_path, kind, percent):
    """Review 2026-12-10: ``finish_layout`` set the frame to ``px(WIDTH)`` and the zoom pass at Show took
    that for a 100 % size and scaled it again: at 150 % the save question was 1125 px wide, not 750."""
    from twobyteasr.app.ui_zoom import px
    from twobyteasr.design.bunny_mascot import BunnyMascot
    zoom(100)
    plain = _candy(kind, tmp_path)
    _shown(plain, app)
    bunny = plain.findChild(BunnyMascot)
    bunny_height = bunny.height() if bunny is not None else 0
    _closed(plain, app)
    factor = zoom(percent)
    dialog = _candy(kind, tmp_path)
    _shown(dialog, app)
    try:
        root = dialog.chrome.root
        assert root.width() == px(dialog.WIDTH) == round(dialog.WIDTH * factor)
        assert dialog.width() == root.width() + 2 * px(SHADOW)
        assert _frame_problems(dialog) == []
        bunny = dialog.findChild(BunnyMascot)
        if bunny is not None:                                   # her pictures are there
            assert abs(bunny.height() - bunny_height * factor) <= 2, (bunny.height(), bunny_height)
    finally:
        _closed(dialog, app)


def test_the_candies_keep_their_words_and_icons_at_150_percent(app, zoom):
    from twobyteasr.app.ui_zoom import px
    from twobyteasr.projects.save_changes_dialog import SaveChangesDialog
    zoom(150)
    dialog = SaveChangesDialog(None, '退出应用', '第3集')
    _shown(dialog, app)
    try:
        for tile in dialog.buttons():
            assert tile.title.width() >= tile.title.sizeHint().width(), tile.title.text()
            assert tile.title.height() >= tile.title.sizeHint().height(), tile.title.text()
            icon = next(label for label in tile.findChildren(type(tile.title)) if label.objectName() == 'candyIcon')
            picture = icon.pixmap().deviceIndependentSize()
            # The picture is drawn at the zoom, not a 100 % one in a box grown around it.
            assert (round(picture.width()), icon.width()) == (px(18), px(18)), tile.title.text()
    finally:
        _closed(dialog, app)


def test_a_candy_window_wider_than_the_screen_is_narrowed_not_cut(app, zoom, tmp_path):
    """The recovery question at 150 % on an 800 px screen: the window stopped at the screen's width with
    a wider frame inside, so the right card was cut off."""
    from twobyteasr.app.ui_zoom import px
    zoom(150, screen=800)
    dialog = _candy('recovery', tmp_path)
    _shown(dialog, app)
    try:
        assert dialog.width() == 800 and dialog.chrome.root.width() == 800 - 2 * px(SHADOW)
        assert _frame_problems(dialog) == []
    finally:
        _closed(dialog, app)


def test_a_zoom_step_while_a_candy_window_is_open_fits_it_again(app, zoom):
    from twobyteasr.app import ui_zoom
    from twobyteasr.projects.save_changes_dialog import SaveChangesDialog
    zoom(100)
    dialog = SaveChangesDialog(None, '退出应用', '第3集')
    _shown(dialog, app)
    try:
        assert dialog.chrome.root.width() == 500
        for percent in (150, 80):
            zoom(percent)
            ui_zoom.apply_to(dialog)                 # ZoomController.apply_all does this for every open window
            QTest.qWait(30)
            assert dialog.chrome.root.width() == ui_zoom.px(500)
            assert dialog.width() == ui_zoom.px(500) + 2 * ui_zoom.px(SHADOW)
            assert _frame_problems(dialog) == []
    finally:
        _closed(dialog, app)


def _save_question(app):
    """The save question, shown, and the sizes its bunny disc and 「推荐」 sticker had when it was built."""
    from twobyteasr.projects.save_changes_dialog import SaveChangesDialog
    dialog = SaveChangesDialog(None, '退出应用', '第3集')
    disc, sticker = dialog.bunny_disc, dialog.save_button.badge
    built = {'disc': disc.size().toTuple() if disc is not None else None, 'sticker': sticker.size().toTuple()}
    _shown(dialog, app)
    return dialog, built


def _disc_gap(dialog) -> float:
    """px from the right edge of the disc's circle to the question beside it."""
    disc = dialog.bunny_disc
    heading = next(label for label in dialog.findChildren(type(dialog.save_button.title))
                   if label.objectName() == 'candyHeading')
    circle_right = disc.mapTo(dialog, disc.rect().topLeft()).x() + disc.centre.x() + disc.diameter / 2
    return heading.mapTo(dialog, heading.rect().topLeft()).x() - circle_right


@pytest.mark.parametrize('percent', [100, 125, 150, 200])
def test_the_bunny_disc_is_scaled_once(app, zoom, percent):
    """Review 2026-12-10: the disc behind 兔白 sized itself from ``px(76)`` and the zoom pass scaled its box a
    second time (171×162 at 150 %, not about 114×110), which left a wide gap between her and the question."""
    zoom(100)
    plain, _ = _save_question(app)
    if plain.bunny_disc is None:
        _closed(plain, app)
        pytest.skip('her pictures are not there')
    base, base_gap = plain.bunny_disc.size().toTuple(), _disc_gap(plain)
    _closed(plain, app)
    assert base == (76, 73)                                     # the 100 % disc as it has always been
    factor = zoom(percent)
    dialog, built = _save_question(app)
    try:
        assert dialog.bunny_disc.size().toTuple() == built['disc']      # the Show pass left it alone
        assert all(abs(got - want * factor) <= 2 for got, want in zip(built['disc'], base)), (built['disc'], base)
        assert abs(_disc_gap(dialog) - base_gap * factor) <= 3, (_disc_gap(dialog), base_gap)
    finally:
        _closed(dialog, app)


@pytest.mark.parametrize('percent', [100, 125, 150, 200])
def test_the_recommended_sticker_is_scaled_once(app, zoom, percent):
    """Review 2026-12-10: the 「推荐」 sticker drew a 12 px word on a 100 % face, in a box the zoom pass had
    grown around it."""
    from PySide6.QtGui import QFontMetricsF
    from twobyteasr.app.ui_zoom import px
    zoom(100)
    plain, _ = _save_question(app)
    sticker = plain.save_button.badge
    face_base, box_base = sticker._face.size().toTuple(), sticker.size().toTuple()
    metrics = QFontMetricsF(sticker._font)
    # The 100 % sticker as it has always been: a 12 px word with 20×9 px of face around it, in a box with
    # 12×14 px of room for the tilt and the shadow, hanging 10×13 px over the tile's corner.
    assert sticker._font.pixelSize() == 12
    assert face_base == (metrics.horizontalAdvance('推荐') + 20, metrics.height() + 9)
    assert box_base == (int(face_base[0] + 12), int(face_base[1] + 14))
    _closed(plain, app)
    factor = zoom(percent)
    dialog, built = _save_question(app)
    try:
        sticker = dialog.save_button.badge
        face, box = sticker._face.size().toTuple(), sticker.size().toTuple()
        assert sticker._font.pixelSize() == px(12) == round(12 * factor)
        assert box == built['sticker']                                  # the Show pass left it alone
        for got, base in ((face, face_base), (box, box_base)):
            assert all(abs(g - b * factor) <= 2 for g, b in zip(got, base)), (got, base, factor)
        metrics = QFontMetricsF(sticker._font)
        assert metrics.horizontalAdvance(sticker.text()) < face[0] and metrics.height() < face[1]
        assert face[0] < box[0] and face[1] < box[1]
        corner = dialog.save_button.mapTo(dialog, dialog.save_button.rect().topLeft())
        assert (sticker.x() - corner.x(), sticker.y() - corner.y()) == (-px(10), -px(13))
    finally:
        _closed(dialog, app)


@pytest.mark.parametrize('percent', [100, 125, 150, 200])
def test_the_space_above_the_candies_is_scaled_once(app, zoom, percent):
    """The 8 px between the question and the candies was a spacer item, which the zoom pass does not scale."""
    factor = zoom(percent)
    dialog, _ = _save_question(app)
    try:
        head = dialog.body.itemAt(0).geometry()
        gap = dialog.save_button.geometry().top() - (head.y() + head.height())
        assert abs(gap - 16 * factor) <= 1, (gap, 16 * factor)          # the layout's 8 px spacing and 8 px more
    finally:
        _closed(dialog, app)
