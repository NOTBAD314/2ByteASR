"""The top of the completion page and 兔白's one-click card (2026-12-24)."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QObject
from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget

from twobyteasr.app import completion_ai_repair as repair
from twobyteasr.app import completion_ai_repair_ui as ui
from twobyteasr.app.completion_hero import STILL_WIDTH, CompletionTop, FilmHeadline, SummaryCard, film_title

APP = QApplication.instance() or QApplication([])


@pytest.mark.parametrize('name, title, facts', [
    ('2026-12-14 16-56-06 沉浸体验白银之城！ - 复制.mp4', '沉浸体验白银之城！', ['2026-12-14 16:56', 'MP4', '副本']),
    ('录制-企鹅带带北极熊-2026_12_23-16_32_03_673-一起看S6新精灵！.flv', '一起看S6新精灵！', ['企鹅带带北极熊', '2026-12-23 16:32', 'FLV']),
    ('异环 第3集.mkv', '异环 第3集', ['MKV']),
    ('2026-12-14 16-56-06.mp4', '2026-12-14 16-56-06', ['MP4']),          # nothing but a date: it is the name
    ('主播小明-20261214.mp4', '主播小明', ['2026-12-14', 'MP4']),
    ('录制-20261214-165606-123-标题 (1).flv', '标题', ['2026-12-14 16:56', 'FLV', '副本']),
    ('1.3.3 更新说明.mp4', '1.3.3 更新说明', ['MP4']),
    ('我的视频 (2).mov', '我的视频', ['MOV', '副本']),
    ('copy.mp4', 'copy', ['MP4']),
    ('Vol. 12', 'Vol. 12', []),
    ('', '', []),
])
def test_a_file_name_becomes_a_title_and_small_facts(name, title, facts):
    assert film_title(name) == (title, facts)


def test_the_name_is_large_in_the_title_face_and_never_more_than_two_lines():
    from twobyteasr.design.typography import TITLE_FONT_FAMILIES
    label = FilmHeadline()
    label.set_full_name('2026-12-14 16-56-06 沉浸体验白银之城！ - 复制.mp4')
    font, lines, _step = label.shape_for(700)
    assert lines == ['沉浸体验白银之城！'] and font.families() == list(TITLE_FONT_FAMILIES)
    assert font.pixelSize() >= 34 and font.weight() >= 700
    assert label.toolTip() == '2026-12-14 16-56-06 沉浸体验白银之城！ - 复制.mp4'
    label.set_full_name('很长的名字' * 40 + '.mp4')
    font, lines, step = label.shape_for(500)
    assert len(lines) == 2 and lines[1].endswith('…') and font.pixelSize() >= 24
    assert label.heightForWidth(500) >= 2 * step


def _card(name):
    page = QWidget()                          # the page decides the width, as in the window
    card, copy, title, stats = SummaryCard(page), QVBoxLayout(), FilmHeadline(), QWidget()
    still = SimpleNamespace(room=None)
    picture = QWidget()
    picture.setFixedWidth(STILL_WIDTH)
    picture.set_room = lambda room: setattr(still, 'room', room)
    title.set_full_name(name)
    copy.addWidget(title)
    stats.setFixedSize(430, 92)
    card.place(picture, copy, stats, title)
    card.page = page                          # Python keeps it alive as long as the card
    return card, still, stats


def test_the_picture_gives_way_before_the_name_gets_small_and_numbers_wrap_when_narrow():
    card, still, stats = _card('短名.mp4')
    card.parentWidget().show()
    card.resize(1270, 178)
    APP.processEvents()
    assert still.room and card.grid.getItemPosition(card.grid.indexOf(stats))[:2] == (0, 2)
    card.resize(600, 260)
    APP.processEvents()
    assert not still.room and card.grid.getItemPosition(card.grid.indexOf(stats))[:2] == (1, 1)
    long, still, _stats = _card('一个很长很长的录播标题' * 5 + '.mp4')
    long.parentWidget().show()
    long.resize(1000, 178)
    APP.processEvents()
    assert not still.room
    long.parentWidget().close()
    card.parentWidget().close()


def test_bunny_stands_over_the_fourth_card_or_under_the_film():
    bunny = QWidget()
    bunny.set_upright = lambda upright: setattr(bunny, 'upright', upright)
    top = CompletionTop(QWidget(), bunny)
    top.show()
    top.resize(1702, 180)
    APP.processEvents()
    assert top.beside and bunny.upright and bunny.width() == (1702 - 3 * top.box.spacing()) // 4
    top.resize(1000, 260)
    APP.processEvents()
    assert not top.beside and not bunny.upright and bunny.width() == 1000
    top.close()


# ---------------------------------------------------------------- 「交给兔白」

class _Studio:
    def __init__(self, path, *, dirty=False):
        self.project_path, self.dirty, self.waiting = path, dirty, None

    def _confirm_leave_project(self, _message, *, on_saved=None):
        if self.dirty:
            self.waiting = on_saved        # the workbench asks and saves in the background
        return not self.dirty

    def show_project_hub(self, *, skip_dirty_guard=False):
        self.project_path = None
        return True


class _Window(QObject):
    def __init__(self, studio=None):
        super().__init__()
        self.studio, self.saved = studio, []

    def built_page(self, name):
        return self.studio if name == 'studio' else None

    def _ai_repair_saved(self, path):
        self.saved.append(path)


class _Worker(QObject):
    """What the thread would do, without a thread."""
    started = []
    from PySide6.QtCore import Signal
    progressed, finished_ok, failed, cancelled, finished = Signal(object), Signal(object), Signal(str), Signal(), Signal()

    def __init__(self, plan, selected, parent=None):
        super().__init__(parent)
        self.plan, self.selected = plan, selected

    def start(self):
        self.started.append(self)


@pytest.fixture
def desk(tmp_path, monkeypatch):
    path = tmp_path / 'film.2byteproj'
    path.write_bytes(b'project')
    monkeypatch.setattr(ui, 'RepairWorker', _Worker)
    _Worker.started = []
    monkeypatch.setattr(repair, 'commit_repair', lambda plan, result: dict(project_path=str(path)))
    monkeypatch.setattr(repair, 'read_record', lambda p: dict(project_path=str(path)))

    def make(studio=None, *, price=.004, dirty=False):
        plan = repair.RepairPlan([repair.Category('short', rows=[{}] * 6), repair.Category('speaker', rows=[{}])], {},
                                 str(path), {}, repair.file_identity(path))
        monkeypatch.setattr(repair, 'estimate_cost', lambda chosen, settings: repair.Estimate(
            requests=2, cost_low=price, cost_high=price, priced=price is not None))
        window = _Window(_Studio(str(path), dirty=dirty) if studio else None)
        controller = ui.RepairController(window)
        controller.plan = plan
        window._ai_repair = controller
        return window, controller, ui.RepairCard(controller)
    return make


RESULT = SimpleNamespace(fixed=5, left=1)


def test_one_click_starts_and_writes(desk):
    window, controller, card = desk()
    opened = []
    card.start_requested.connect(controller.begin)
    card.open_requested.connect(lambda: opened.append(1))
    controller.changed.emit()
    assert '6' in card.title.text() and not card.isHidden()
    card.button.click()
    assert controller.state == 'running' and controller.selected == {'short'} and not opened
    controller._progressed(dict(category='short', done=3, total=6, phase='用前后的空档延长'))
    assert card.bar.value() == 50 and not card.bar.isHidden() and '用前后的空档延长' in card.note.text()
    controller._finished(RESULT)
    assert controller.state == 'done' and window.saved == [controller.plan.project_path]
    assert '5' in card.title.text() and card.bar.isHidden()
    card.button.click()
    assert opened == [1]                                    # now it shows what was changed


@pytest.mark.parametrize('price', [None, .4])
def test_an_unknown_or_larger_price_is_asked_about_first(desk, price):
    _window, controller, _card = desk(price=price)
    assert not controller.begin() and controller.state == 'idle' and not _Worker.started


def test_a_project_open_in_the_workbench_is_put_away_by_itself(desk):
    window, controller, _card = desk(studio=True)
    assert controller.begin() and controller.state == 'running' and window.studio.project_path is None


def test_unsaved_work_is_saved_first_and_then_she_starts(desk):
    window, controller, _card = desk(studio=True, dirty=True)
    controller.begin()
    assert controller.state == 'idle' and not _Worker.started and window.studio.project_path
    window.studio.dirty = False                              # the user chose 「保存」 and it is on disk
    window.studio.waiting()
    assert controller.state == 'running' and window.studio.project_path is None


def test_a_project_opened_while_she_works_is_not_overwritten_and_nothing_is_lost(desk):
    window, controller, card = desk()
    controller.begin()
    window.studio = _Studio(controller.plan.project_path)
    controller._finished(RESULT)
    assert controller.state == 'waiting' and not window.saved and '还没写进' in card.title.text()
    controller.refresh(controller.plan.project_path, {}, None)      # the page refreshes: the result still waits
    assert controller.state == 'waiting' and controller.plan is not None
    card.button.click()
    assert controller.state == 'done' and window.saved and window.studio.project_path is None


def test_stop_changes_nothing(desk):
    window, controller, card = desk()
    controller.begin()
    controller.worker.requestInterruption = lambda: None
    card.pick.click()
    assert controller.cancel_requested and '停下' in card.note.text()
    controller._finished(RESULT)                             # it had just finished: still nothing is written
    assert controller.state == 'cancelled' and not window.saved


def _other_film(tmp_path):
    other = tmp_path / 'other.2byteproj'
    other.write_bytes(b'another')
    return other, repair.RepairPlan([repair.Category('fast', rows=[{}] * 3)], {}, str(other), {}, repair.file_identity(other))


def test_a_result_belongs_to_the_film_it_was_made_for(desk, tmp_path, monkeypatch):
    window, controller, card = desk()
    written = []
    monkeypatch.setattr(repair, 'commit_repair', lambda plan, result: written.append(plan.project_path) or {})
    film = controller.plan.project_path
    controller.show_plan(film, controller.plan)
    controller.begin()
    other, plan = _other_film(tmp_path)
    controller.show_plan(other, plan)                        # the user looks at another film meanwhile
    assert controller.plan.project_path == film and controller.elsewhere and 'film' in card.note.text()
    window.studio = _Studio(film)
    controller._finished(RESULT)
    assert controller.state == 'waiting' and 'film' in card.note.text()
    again = []
    window.result_task_selector = SimpleNamespace(currentIndex=lambda: 1)
    window._select_completion_task = lambda index: again.append(index) or controller.show_plan(other, plan)
    controller.write()
    assert written == [film] and again == [1]
    # What is on the page now is the other film: hers to begin, not finished.
    assert controller.state == 'idle' and controller.plan is plan and '3' in card.title.text()
    controller.show_plan(film, None)
    assert controller.state == 'done'


def test_a_file_in_use_can_be_written_with_another_click(desk, monkeypatch):
    window, controller, card = desk()
    controller.begin()
    commit = repair.commit_repair

    def busy(plan, result):
        raise PermissionError(13, 'in use')
    monkeypatch.setattr(repair, 'commit_repair', busy)
    controller._finished(RESULT)
    assert controller.state == 'waiting' and controller.result is RESULT and '写不进去' in card.note.text()
    monkeypatch.setattr(repair, 'commit_repair', commit)
    card.button.click()
    assert controller.state == 'done'


@pytest.mark.parametrize('width', [760, 1200, 1900])
@pytest.mark.parametrize('name', ['2026-12-14 16-56-06 沉浸体验白银之城！和大家一起看新的精灵首领战到底有多难打.mp4',
                                  'the_long_recording_of_a_whole_evening_with_everyone_playing_together_final_cut_v3.mp4'])
def test_a_name_of_two_lines_is_shown_whole(name, width):
    card, _still, _stats = _card(name)
    QVBoxLayout(card.page).addWidget(card)
    card.page.resize(width, 400)
    card.page.show()
    for _ in range(4):
        APP.processEvents()
    headline = card.findChild(FilmHeadline)
    assert headline.height() >= headline.heightForWidth(headline.width())
    card.page.close()
