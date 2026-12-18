"""Windows that had the Windows title bar wear the app's own look and stand beside what was clicked."""
from types import SimpleNamespace

from PySide6.QtCore import QPoint, QRect, QSize, Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QApplication, QDialog, QDialogButtonBox, QInputDialog, QLabel, QLineEdit, QMessageBox,
                               QPushButton, QSpinBox, QVBoxLayout, QWidget)
import pytest

from twobyteasr.design import dialog_dress as dress_module
from twobyteasr.design.dialog_dress import dismiss, dress_of, dressed, spot_beside


@pytest.fixture(autouse=True)
def app(monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv('TWOBYTEASR_DIALOG_DRESS', '1')
    monkeypatch.setattr(dress_module, 'SETTLED_S', 0)
    dress_module.install(app)
    return app


@pytest.fixture
def owner():
    window = QWidget()
    window.resize(900, 600)
    window.show()
    yield window
    window.close()


def framed(owner, size=None):
    dialog = QDialog(owner)
    dialog.setWindowTitle('播放性能')
    column = QVBoxLayout(dialog)
    column.addWidget(QLabel('每 0.5 秒更新', dialog))
    if size:
        dialog.setFixedSize(*size)
    return dialog


def while_open(action):
    """Run ``action(dialog)`` once the next window is up; the caller opens it with exec()."""
    seen = {}

    def look():
        dialog = QApplication.activeModalWidget()
        seen['result'] = action(dialog)
        if QApplication.activeModalWidget() is dialog:
            dialog.reject()

    QTimer.singleShot(60, look)
    return seen


def test_a_framed_window_gets_the_title_row_and_the_room_for_it(app, owner):
    dialog = framed(owner, (300, 200))
    dialog.show()
    app.processEvents()
    header = dress_of(dialog).header
    assert dressed(dialog) and dialog.windowFlags() & Qt.WindowType.FramelessWindowHint
    assert header.title.text() == '播放性能' and header.width() == dialog.width()
    assert dialog.width() == 300 + 2 * dress_module.SIDE
    assert dialog.height() == 200 + dress_module.HEADER + dress_module.SIDE
    label = dialog.findChild(QLabel, options=Qt.FindChildOption.FindDirectChildrenOnly)
    assert label.geometry().top() >= header.height()
    dialog.setWindowTitle('改了名字')
    assert header.title.text() == '改了名字'
    header.close_button.click()
    assert not dialog.isVisible()
    dialog.show()                                   # a second time it does not grow again
    assert dialog.width() == 300 + 2 * dress_module.SIDE
    dialog.hide()


def test_windows_with_their_own_look_and_other_systems_are_left_alone(app, owner, monkeypatch):
    own = framed(owner)
    own.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
    native = framed(owner)
    native.setProperty('nativeFrame', True)
    for dialog in (own, native):
        dialog.show()
        assert not dressed(dialog)
        dialog.hide()
    monkeypatch.setenv('TWOBYTEASR_DIALOG_DRESS', '0')
    other = framed(owner)
    other.show()
    assert not dressed(other)
    other.hide()


def test_a_question_answers_as_before_and_names_its_buttons(owner):
    def press_yes(box):
        chief = [button.text() for button in box.buttons() if button.property('dress') == 'primary']
        box.button(QMessageBox.StandardButton.Yes).click()
        return dressed(box), chief

    seen = while_open(press_yes)
    answer = QMessageBox.question(owner, '删除轨道', '要删除吗？')
    assert answer == QMessageBox.StandardButton.Yes
    assert seen['result'][0] and len(seen['result'][1]) == 1 and '(&' not in seen['result'][1][0]


def test_a_click_beside_closes_only_what_loses_nothing(owner):
    seen = while_open(dismiss)
    assert QMessageBox.question(owner, '删除轨道', '要删除吗？') == QMessageBox.StandardButton.No and seen['result']
    seen = while_open(dismiss)
    QMessageBox.critical(owner, '保存失败', '磁盘已满。')
    assert seen['result'] is False
    seen = while_open(dismiss)
    assert QInputDialog.getText(owner, '改名', '新名字', text='主画面') == ('', False) and seen['result']

    def typed(dialog):
        dialog.setTextValue('另一个名字')
        return dismiss(dialog), dialog.isVisible()

    seen = while_open(typed)
    QInputDialog.getText(owner, '改名', '新名字', text='主画面')
    assert seen['result'] == (False, True)


def test_the_buttons_are_never_narrower_than_their_text(owner):
    box = QMessageBox(QMessageBox.Icon.Question, '关闭前要保存吗', '有没保存的修改。', parent=owner)
    for text, role in (('保存这次的全部修改并且关闭', QMessageBox.ButtonRole.AcceptRole), ('不保存', QMessageBox.ButtonRole.DestructiveRole),
                       ('取消', QMessageBox.ButtonRole.RejectRole), ('查看修改', QMessageBox.ButtonRole.ActionRole)):
        box.addButton(text, role)

    def look(dialog):
        row = dialog.findChild(QDialogButtonBox)
        return [(button.width(), button.sizeHint().width()) for button in row.buttons()], row.geometry().right() <= dialog.width()

    seen = while_open(look)
    box.exec()
    assert all(width >= need for width, need in seen['result'][0]) and seen['result'][1]


def test_it_stands_beside_what_was_clicked_without_covering_it():
    within, size = QRect(0, 0, 1000, 700), QSize(300, 200)
    middle = QRect(400, 100, 80, 30)
    assert spot_beside(size, middle, within) == QPoint(400 - dress_module.LEAN, 130 + dress_module.GAP)
    low = QRect(400, 600, 80, 30)
    assert spot_beside(size, low, within).y() == 600 - dress_module.GAP - 200            # no room below: above
    assert spot_beside(size, middle.translated(0, 250), within, 'above').y() == 350 - dress_module.GAP - 200
    corner = QRect(960, 100, 30, 30)
    assert within.contains(QRect(spot_beside(size, corner, within), size))
    assert spot_beside(QSize(990, 690), middle, within) is None                          # too large: the middle
    for anchor in (middle, low, corner):
        assert not QRect(spot_beside(size, anchor, within), size).intersects(anchor)


# ------------------------------------------------------------------ the two windows that change times
class _Timeline(QWidget):
    locked_speakers = frozenset()

    def __init__(self, cues, parent):
        super().__init__(parent)
        self._timeline_cue_by_id = {cue.id: cue for cue in cues}
        self.shown = []

    def rehearse_timing(self, values):
        self.shown.append(dict(values or {}))

    def _active_cue_rect(self, _cue_id):
        from PySide6.QtCore import QRectF
        return QRectF(100, 20, 120, 40)

    def reveal_cue(self, _cue_id):
        pass


@pytest.fixture
def page(owner, monkeypatch):
    from twobyteasr.projects.studio_project import StudioCue
    from twobyteasr.studio import studio_batch_timing as batch, studio_exact_timing as exact
    cues = [StudioCue('a', 1000, 2000, 'S00', '第一句'), StudioCue('b', 2300, 3000, 'S00', '第二句')]
    project = SimpleNamespace(cues=cues, studio_state={}, styles=[], speakers=[])
    for module in (batch, exact):
        monkeypatch.setattr(module, 'timeline_duration_ms', lambda _project: 10_000)
        monkeypatch.setattr(module, 'project_frame_rate', lambda _project: 25.0)
        monkeypatch.setattr(module, 'map_timing_to_source', lambda _project, _cue, start, end: (start, end))
    monkeypatch.setattr(exact, '_speaker_color', lambda *_args: QColor('#8c7f5f'))
    monkeypatch.setattr('twobyteasr.studio.studio_cue_table._speaker_color',
                        lambda *_args: QColor('#8c7f5f'))
    monkeypatch.setattr(batch, 'range_points', lambda _project: (None, None))
    monkeypatch.setattr(batch, 'protected_cue_ids', lambda *_args: set())
    monkeypatch.setattr(batch, 'load_timing_presets', dict)
    monkeypatch.setattr('twobyteasr.timeline.acoustic_span.acoustic_span', lambda *_args: None)
    page = QWidget(owner)
    page.project, page.selected_cue_id = project, 'a'
    page.timeline = _Timeline(cues, page)
    page._cue_lookup = {cue.id: cue for cue in cues}
    page.selected_cue_ids = lambda: ['a']
    page.written = []
    page.cue_controller = SimpleNamespace(set_timing=lambda *values: page.written.append(values),
                                          commit_timeline_edit=lambda values: page.written.append(values))
    page._show_studio_hint = lambda text: pytest.fail(text)
    return page


def test_the_exact_window_shows_each_step_and_writes_once(page):
    from twobyteasr.studio import studio_exact_timing as exact
    from twobyteasr.studio.timing_parts import NudgeBar

    def work(dialog):
        bar = dialog.findChild(NudgeBar)
        bar.buttons[5].click()                      # +100 on the start
        bar.turned.emit()                           # now the end
        bar.buttons[0].click()                      # -100
        live = page.timeline.shown[-1]['a'], list(page.written)
        dialog.findChild(QLineEdit, 'ExactCaptionEnd').setText('不是时间')
        dismiss(dialog)                             # it cannot finish with that
        still = dialog.isVisible()
        dialog.findChild(QLineEdit, 'ExactCaptionEnd').setText('00:00:01.950')
        dismiss(dialog)
        return live, still

    seen = while_open(work)
    exact.show(page)
    (live, written), still = seen['result']
    assert (live.start_ms, live.end_ms) == (1100, 1900) and not written and still
    assert page.written == [('a', 1100, 1950)] and page.timeline.shown[-1] == {}


def test_cancelling_the_exact_window_puts_the_timeline_back(page):
    from twobyteasr.studio import studio_exact_timing as exact
    from twobyteasr.studio.timing_parts import NudgeBar
    while_open(lambda dialog: (dialog.findChild(NudgeBar).buttons[5].click(), dialog.reject()))
    exact.show(page)
    assert not page.written and page.timeline.shown[-1] == {} and any(page.timeline.shown)


def test_the_batch_window_follows_its_numbers_and_keeps_what_was_set(app, page):
    from PySide6.QtTest import QTest
    from twobyteasr.studio import studio_batch_timing as batch

    def work(dialog):
        dialog.findChild(QSpinBox, 'BatchCaptionTiming_shift').setValue(50)
        dialog.findChild(QSpinBox, 'BatchCaptionTiming_fill_gap').setValue(0)
        QTest.qWait(120)
        live = page.timeline.shown[-1]['a'], list(page.written)
        dismiss(dialog)
        still = dialog.isVisible()
        dialog.findChild(QPushButton, 'ApplyBatchCaptionTiming').click()
        return live, still

    seen = while_open(work)
    batch.show(page)
    (live, written), still = seen['result']
    assert (live.start_ms, live.end_ms) == (1050, 2050) and not written and still
    assert len(page.written) == 1 and set(page.written[0]) == {'a'} and page.timeline.shown[-1] == {}


def test_a_rule_slider_drags_in_tens_and_ends_without_a_limit(app):
    from twobyteasr.studio.timing_parts import RuleSlider
    shift, longest = QSpinBox(), QSpinBox()
    shift.setRange(-60000, 60000)
    longest.setRange(0, 60000)
    offset, limit = RuleSlider('整体偏移', shift, (-1000, 1000)), RuleSlider('最长时长', longest, (1000, 12000), unlimited=True)
    assert offset.share() == .5 == offset.zero() and limit.share() == 1
    offset.set_share(.5617)
    assert shift.value() == 120
    offset.set_share(.5617, fine=True)
    assert shift.value() == 123
    shift.setValue(30000)                           # typed: the knob stays at its end
    assert offset.share() == 1
    limit.set_share(.5)
    assert 1000 <= longest.value() <= 12000 and limit.share() < .95
    limit.set_share(1)
    assert longest.value() == 0
    limit.step(-10)
    assert longest.value() == 12000
    limit.step(10)
    assert longest.value() == 0


def test_work_that_cannot_be_called_off_stays_up(app, owner):
    from twobyteasr.app.busy_dialog import BusyDialog
    box = BusyDialog('正在保存工程…', '', 0, 0, owner)
    box.setCancelButton(None)
    box.show()
    box.close()
    box.reject()
    assert box.isVisible() and not box.wasCanceled()
    box.hide()
    assert not box.isVisible()
