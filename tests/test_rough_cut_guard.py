"""「先别剪」: what the 文稿粗剪 says before it cuts half of a goal or a joke. It reminds and changes nothing by itself."""
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import threading
from time import monotonic
from types import SimpleNamespace

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QUndoStack
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from tests.understanding_samples import ALL, DEV, FIRST_HELD_OUT, HELD_OUT, analysed, stream
from twobyteasr.media.understanding import evaluation, rough_cut
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.studio import rough_cut_guard as guard
from twobyteasr.studio.ai_rough_cut import (
    REASON_FILLER, REASON_NON_HIGHLIGHT, active_cut_cue_ids, clear_rough_cut_marks, get_rough_cut_marks,
    merge_suggested_marks, plan_project_rough_cut, set_cue_cut_mark,
)
from twobyteasr.studio.rough_cut_reminders import SHOWN
from twobyteasr.studio.cut_panel import CutPanel
from twobyteasr.studio import studio_cut_flow as flow
from twobyteasr.studio.studio_video_flow import StudioVideoFlowMixin

DARE = '弹幕有人说 敢不敢一只水系都不带去打潮汐道馆'
WIN = ('过了 过了 没带水系', '潮汐徽章到手 你们把刚才那句话收回去')
SUN = ('全没了 输了', '澜姨说 年轻人回去晒晒太阳吧', '她还补刀', '我一个打游戏的 她让我去晒太阳', '哈哈哈哈哈哈')


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


def ids_of(result, *texts):
    return [next(cue.id for cue in result.cues if cue.text == text) for text in texts]


def said(result, rows):
    text = {cue.id: cue.text for cue in result.cues}
    return [(row.kind, [text[cue_id] for cue_id in row.cue_ids], text.get(row.because, '')) for row in rows]


# ---------------------------------------------------------------- which marks are worth a second look

def test_a_kept_win_asks_for_the_dare_and_a_kept_dare_for_the_win():
    result = analysed('demo-evening')
    assert said(result, rough_cut.reminders(result, ids_of(result, DARE))) == [('goal', [DARE], WIN[0])]
    assert said(result, rough_cut.reminders(result, ids_of(result, *WIN))) == [('result', list(WIN), '')]
    assert rough_cut.reminders(result, ids_of(result, WIN[1])) == [], '还留着一句「过了」，结果没有丢'


def test_a_story_that_is_cut_as_a_whole_is_one_reminder_and_only_when_it_was_reached():
    result = analysed('a-creature')
    won, gave_up = (next(arc for arc in result.arcs if arc.stated and arc.status == status) for status in ('completed', 'abandoned'))
    everything = [cue_id for step in won.steps for cue_id in step.cue_ids]
    rows = rough_cut.reminders(result, everything)
    assert [row.kind for row in rows] == ['story']
    assert rows[0].cue_ids[0] == won.steps[0].cue_ids[0] and set(won.steps[-1].cue_ids) <= set(rows[0].cue_ids)
    assert rough_cut.reminders(result, [cue_id for step in gave_up.steps for cue_id in step.cue_ids]) == []


def test_the_change_that_made_the_win_possible():
    result = analysed('demo-evening')
    [row] = said(result, rough_cut.reminders(result, ids_of(result, '换成海盐护符 每回合回百分之六的血')))
    assert row == ('change', ['换成海盐护符 每回合回百分之六的血'], WIN[0])


def test_half_a_joke_and_a_joke_that_comes_back():
    result = analysed('demo-evening')
    assert said(result, rough_cut.reminders(result, ids_of(result, SUN[4]))) == [('punch', [SUN[4]], SUN[3])]
    assert said(result, rough_cut.reminders(result, ids_of(result, SUN[1], SUN[2]))) == [('set_up', [SUN[1], SUN[2]], SUN[3])]
    [(kind, lines, later)] = said(result, rough_cut.reminders(result, ids_of(result, *SUN)))
    assert kind == 'old_joke' and lines == list(SUN) and '晒太阳' in later
    alone = analysed('a-creature')          # nobody mentions this one again: cut as a whole, it is simply gone
    joke = next(event for event in alone.events if event.kind == 'joke' and '爱吃白粥' in alone.cues[alone.cue_ids.index(event.context_cue_ids[-1])].text)
    assert rough_cut.reminders(alone, [*joke.context_cue_ids, *joke.cue_ids]) == []


def test_a_question_and_its_answer():
    result = analysed('demo-evening')
    question, answer = '弹幕问月卡值不值得买', '我自己是买的 主要是省体力'
    assert said(result, rough_cut.reminders(result, ids_of(result, question))) == [('question', [question], answer)]
    assert said(result, rough_cut.reminders(result, ids_of(result, answer))) == [('answer', [answer], question)]
    assert rough_cut.reminders(result, ids_of(result, question, answer)) == []


def test_nothing_marked_and_unknown_captions_say_nothing():
    result = analysed('demo-evening')
    assert rough_cut.reminders(result, []) == rough_cut.reminders(result, ['gone', '']) == []


@pytest.mark.parametrize('name', ALL)
def test_reminders_stay_few_name_only_marks_and_end_when_all_are_kept(name):
    result = analysed(name)
    order = {cue_id: at for at, cue_id in enumerate(result.cue_ids)}
    for seed in range(6):
        pick, kept = random.Random(seed), set()
        for _ in range(6):                  # 「只留高光」: six short stretches stay
            first = pick.randrange(len(order) - 12)
            kept |= set(result.cue_ids[first:first + 12])
        cut = [cue_id for cue_id in result.cue_ids if cue_id not in kept]
        rows = rough_cut.reminders(result, cut)
        named = [cue_id for row in rows for cue_id in row.cue_ids]
        assert len(rows) <= 12 and set(named) <= set(cut) and len(named) == len(set(named))
        assert [order[row.cue_ids[0]] for row in rows] == sorted(order[row.cue_ids[0]] for row in rows)
        assert all(row.kind in rough_cut.REMINDERS and row.cue_ids and (row.because in order or row.kind in ('result', 'story')) for row in rows)
        assert rough_cut.reminders(result, set(cut) - set(named)) == [], '全部保留之后不该再冒出新的提醒'


def test_the_measured_numbers_are_the_ones_in_the_readme():
    """A record, not a goal: on ways of speaking the rules were not written for, most goals are missed."""
    def total(names):
        rows = [evaluation.reminded(analysed(name), stream(name)) for name in names]
        return {key: tuple(sum(row[key][at] for row in rows) for at in (0, 1)) for key in rows[0]}
    readme = (Path(evaluation.__file__).parent / 'README.md').read_text(encoding='utf-8')
    for label, names in (('開發資料', DEV), ('第一組保留集', FIRST_HELD_OUT), ('現在的保留集', HELD_OUT)):
        got = total(names)
        cells = [f'{found}／{all_}' for found, all_ in (got[key] for key in ('goal', 'result', 'set_up', 'punch', 'old_joke'))]
        assert f'| {label} | {" | ".join(cells)} | {got["idle"][0]} 條／{got["idle"][1]} 句 |' in readme, (label, got)


def test_the_evaluation_command_prints_them(capsys):
    from twobyteasr.media.understanding.__main__ import SAMPLES, main
    assert main(['evaluate', str(SAMPLES / 'dev'), '--strategies', 'lexical']) == 0
    assert '粗剪提醒\tgoal 6/6\tresult 5/6' in capsys.readouterr().out


# ---------------------------------------------------------------- from the project

def project_of(name, *, extra=()):
    source = stream(name).source
    project = SubtitleProject(media=StudioMedia(path='video.mp4', duration_ms=source.duration_ms),
                              cues=[*(StudioCue(cue.id, cue.start_ms, cue.end_ms, cue.text, 'S01') for cue in source.cues), *extra])
    project.validate()
    return project


def test_the_guard_needs_no_qt():
    code = 'import sys, twobyteasr.studio.rough_cut_guard; sys.exit(any(name.startswith("PySide6") for name in sys.modules))'
    assert subprocess.run([sys.executable, '-c', code], cwd=Path(__file__).parents[1]).returncode == 0


def test_the_game_s_own_voices_are_not_part_of_the_story():
    npc = StudioCue('npc', 0, 900, '你敢不敢接受我的挑战', 'GAME_BACKGROUND')
    project = project_of('demo-evening', extra=[npc])
    captions = guard.Captions(project)
    assert 'npc' not in {cue.id for cue in captions.cues} and len(captions.cues) == len(project.cues) - 1
    set_cue_cut_mark(project, 'npc', marked=True)
    assert captions.marked(project) == []


def test_marks_and_restored_marks_are_read_from_the_project():
    project = project_of('demo-evening')
    captions = guard.Captions(project)
    result = guard.read(captions.source(project))
    dare, = ids_of(result, DARE)
    merge_suggested_marks(project, {dare: REASON_FILLER})
    assert captions.marked(project) == [dare]
    [row] = guard.reminders(result, captions.marked(project))
    assert (row.kind, row.lines, row.ms) == ('goal', (DARE,), next(cue.start_ms for cue in project.cues if cue.id == dare))
    assert row.because_ms == next(cue.start_ms for cue in project.cues if cue.text == WIN[0])
    set_cue_cut_mark(project, dare, marked=False)
    assert captions.marked(project) == []


def test_every_reason_is_worded_and_translated():
    assert set(guard.WHY) == set(rough_cut.REMINDERS)
    folder = Path(guard.__file__).parents[1] / 'locales'
    for language in ('en', 'ja'):
        table = json.loads((folder / f'{language}.json').read_text(encoding='utf-8'))
        for text in guard.WHY.values():
            assert table[text] and ('{time}' in text) == ('{time}' in table[text])


# ---------------------------------------------------------------- in the panel

class Page(StudioVideoFlowMixin):
    """The part of the Studio page the panel talks to."""

    def __init__(self, project):
        self.project, self.undo_stack, self.went = project, QUndoStack(), []
        self.video = SimpleNamespace(set_paused=lambda paused: self.went.append(('paused', paused)))
        self.bar = CutPanel()
        self._highlight_surface = SimpleNamespace(cut_panel=self.bar)
        self.bar.refresh_from_page = self.refresh
        self.bar.reminders.jump_requested.connect(lambda cue: flow._context_action(self, self.bar, [cue], keep=False))
        self.bar.reminders.keep_requested.connect(lambda ids: flow._context_action(self, self.bar, ids, keep=True))
        self.bar.set_project(project)

    def refresh(self):
        flow.refresh(self)
        if self.bar.isVisible() and self.bar.context_button.isEnabled() and not self.bar.context_button.isChecked():
            self.bar.context_button.click()

    def select_cue(self, cue_id, **_kwargs):
        self.went.append(('cue', cue_id))

    def _seek(self, seconds):
        self.went.append(('seek', round(seconds * 1000)))

    def mark(self, *texts, reason=REASON_NON_HIGHLIGHT):
        merge_suggested_marks(self.project, {cue.id: reason for cue in self.project.cues if cue.text in texts})
        self.refresh()


def wait(predicate, seconds=10):
    end = monotonic() + seconds
    while not predicate() and monotonic() < end:
        QTest.qWait(15)
    assert predicate()


@pytest.fixture
def panel(app):
    pages = []

    def make(name='demo-evening', *, shown=True, project=None):
        page = Page(project or project_of(name))
        page.bar.resize(451, 700)
        if shown:
            page.bar.show()
        pages.append(page)
        return page
    yield make
    for page in pages:
        wait(lambda page=page: page.bar.reminders._job is None)
        page.bar.close()
        page.bar.deleteLater()


def read(page):
    wait(lambda: page.bar.reminders._job is None and not page.bar.reminders._again.isActive())
    return page.bar.reminders


def test_a_reminder_shows_the_line_and_the_reason_and_changes_nothing(panel):
    page = panel()
    assert not page.bar.reminders.isVisible() and page.bar.reminders._job is None, '没有标记时不分析'
    page.mark(DARE, SUN[4])
    marks, plan = get_rough_cut_marks(page.project), plan_project_rough_cut(page.project)
    assert '正在看前后文' in page.bar.reminders.note.text()
    box = read(page)
    assert box.isVisible() and box.title.text() == '这 2 处先别剪' and box.keep_all.isVisible()
    first, second = box.row_widgets
    assert DARE in first.text.text() and first.text.text().startswith('8:') and '38:0' in first.why.text()
    assert SUN[4] in second.text.text() and '同一个笑点' in second.why.text()
    assert '可能漏掉' in box.note.text() and '不会自动改' in box.note.text()
    assert page.bar.context_scroll.isVisible() and len(box.rows) == 2 and page.bar.apply_button.isEnabled()
    assert get_rough_cut_marks(page.project) == marks and plan_project_rough_cut(page.project) == plan
    assert not page.undo_stack.count()


def test_keep_takes_the_marks_off_one_place_in_one_undo_step(panel):
    page = panel()
    page.mark(DARE, *SUN, '晚上好晚上好 更新还没下完')
    box = read(page)
    joke = next(row for row in box.rows if row.kind == 'old_joke')
    before = get_rough_cut_marks(page.project)
    box.row_widgets[box.rows.index(joke)].keep.click()
    assert page.undo_stack.count() == 1 and not set(joke.cue_ids) & set(active_cut_cue_ids(page.project))
    assert [row.kind for row in box.rows] == ['goal'] and not box.keep_all.isVisible(), '只剩一处时不需要「都保留」'
    assert len(set(before) - set(active_cut_cue_ids(page.project))) == 5
    page.undo_stack.undo()
    assert get_rough_cut_marks(page.project) == before and [row.kind for row in box.rows] == ['goal', 'old_joke']
    box.keep_all.click()
    assert page.undo_stack.count() == 1 and box.rows == []
    assert [cue.text for cue in page.project.cues if cue.id in active_cut_cue_ids(page.project)] == ['晚上好晚上好 更新还没下完']
    assert '没有发现' in box.note.text() and '可能漏掉' in box.note.text() and not box.row_widgets


def test_a_kept_line_is_not_marked_again_by_the_next_pass(panel):
    page = panel()
    page.mark(DARE)
    read(page).row_widgets[0].keep.click()
    page.mark(DARE)
    assert active_cut_cue_ids(page.project) == []


def test_a_click_or_enter_goes_to_the_line_paused(panel):
    page = panel()
    page.mark(DARE)
    box = read(page)
    cue = next(cue for cue in page.project.cues if cue.text == DARE)
    row = box.row_widgets[0]
    QTest.mouseClick(row, Qt.MouseButton.LeftButton, pos=row.text.geometry().center())
    assert page.went == [('paused', True), ('cue', cue.id), ('seek', cue.start_ms)]
    page.went.clear()
    row.setFocus()
    QTest.keyClick(row, Qt.Key.Key_Return)
    assert page.went[-1] == ('seek', cue.start_ms) and active_cut_cue_ids(page.project) == [cue.id]
    QTest.mouseClick(row.keep, Qt.MouseButton.LeftButton)
    assert len(page.went) == 3, '「保留」 不会跳转'


def test_many_places_wait_behind_one_button(panel, monkeypatch):
    page = panel()
    cues = page.project.cues[:SHOWN + 3]
    monkeypatch.setattr(guard, 'reminders', lambda _result, marked: [guard.Reminder(cue.start_ms, (cue.id,), (cue.text,), 'result')
                                                                    for cue in cues if cue.id in marked])
    page.mark(*(cue.text for cue in cues))
    box = read(page)
    assert len(box.rows) == SHOWN + 3 and len(box.row_widgets) == SHOWN
    assert box.more.isVisible() and box.more.text() == '再看 3 处'
    box.more.click()
    assert len(box.row_widgets) == SHOWN + 3 and not box.more.isVisible()
    box.row_widgets[0].keep.click()
    assert len(box.row_widgets) == SHOWN + 2, '展开之后保持展开'


def test_what_the_rules_cannot_read_is_said_and_not_called_fine(panel):
    foreign = SubtitleProject(media=StudioMedia(path='v.mp4', duration_ms=60_000),
                              cues=[StudioCue(f'c{at}', at * 2000, at * 2000 + 1500, 'もう一回やってみましょう') for at in range(20)])
    page = panel(project=foreign)
    page.mark('もう一回やってみましょう')
    set_cue_cut_mark(foreign, 'c3', marked=False)
    page.refresh()
    assert '不是中文' in read(page).note.text() and not page.bar.reminders.rows
    page = panel('c-story')
    page.mark(page.project.cues[3].text)
    assert '看不太懂' in read(page).note.text()


def test_a_reminder_does_not_hide_that_the_rest_was_not_understood(panel):
    page = panel('b-shooter')                       # the rules read few of its lines, and still find a joke
    page.mark('哈哈哈哈哈哈', page.project.cues[0].text)       # the second one is still to be cut after 「保留」
    box = read(page)
    assert box.rows and '看不太懂' in box.note.text() and '可能是错的' in box.note.text()
    assert box.note.y() < box.row_widgets[0].mapTo(box, box.row_widgets[0].rect().topLeft()).y(), '先说看不懂，再列提醒'
    box.row_widgets[0].keep.click()
    assert not box.rows and '看不太懂' in box.note.text()


def test_reminders_in_a_mostly_foreign_film_say_what_was_checked(panel):
    source = stream('demo-evening').source
    after = source.duration_ms
    foreign = [StudioCue(f'f{at}', after + at * 2000, after + at * 2000 + 1500, 'もう一回やってみましょう') for at in range(len(source.cues) + 20)]
    project = SubtitleProject(media=StudioMedia(path='v.mp4', duration_ms=after + 2000 * len(foreign)),
                              cues=[*(StudioCue(cue.id, cue.start_ms, cue.end_ms, cue.text, 'S01') for cue in source.cues), *foreign])
    project.validate()
    page = panel(project=project)
    page.mark(DARE)
    box = read(page)
    assert [row.kind for row in box.rows] == ['goal'] and '不是中文' in box.note.text() and '只看了中文' in box.note.text()


def test_nobody_looking_means_no_reading_and_opening_the_panel_reads(panel, monkeypatch):
    calls = []
    real = guard.read
    monkeypatch.setattr(guard, 'read', lambda source: calls.append(1) or real(source))
    page = panel(shown=False)
    page.mark(DARE)
    QTest.qWait(50)
    assert not calls and page.bar.reminders._job is None
    page.bar.show()
    assert [row.kind for row in read(page).rows] == ['goal'] and calls == [1]
    page.bar.hide()
    page.bar.show()
    page.mark(SUN[4])
    assert [row.kind for row in read(page).rows] == ['goal', 'punch'] and calls == [1], '标记变了不用重读'
    clear_rough_cut_marks(page.project)
    page.refresh()
    assert not page.bar.reminders.isVisible() and calls == [1]


def test_changed_captions_are_read_again(panel):
    page = panel()
    page.mark(DARE)
    assert len(read(page).rows) == 1
    next(cue for cue in page.project.cues if cue.text == DARE).text = '今天先随便逛逛'
    page.refresh()
    wait(lambda: page.bar.reminders.rows == [])
    assert '没有发现' in read(page).note.text()


def test_a_reading_of_another_project_is_not_used(panel, monkeypatch):
    gate, real = threading.Event(), guard.read
    monkeypatch.setattr(guard, 'read', lambda source: gate.wait(10) and real(source))
    page = panel()
    page.mark(DARE)
    wait(lambda: page.bar.reminders._job is not None)
    other = project_of('a-souls')
    page.project = other
    page.refresh()
    page.mark('那先把戟弄到加八再回来找他')
    gate.set()
    wait(lambda: page.bar.reminders.rows)
    assert [row.lines for row in page.bar.reminders.rows] == [('那先把戟弄到加八再回来找他',)]


def test_the_next_project_starts_without_the_reminders_of_the_last(panel, monkeypatch):
    page = panel()
    page.mark(DARE)
    assert read(page).rows
    gate, real = threading.Event(), guard.read
    monkeypatch.setattr(guard, 'read', lambda source: gate.wait(10) and real(source))
    other = project_of('demo-evening')          # the same captions under the same ids, but another project
    other.cues[0].text = '晚上好'
    page.project = other
    merge_suggested_marks(other, {cue.id: REASON_FILLER for cue in other.cues if cue.text == DARE})
    page.refresh()
    assert page.bar.reminders.rows == [] and '正在看前后文' in page.bar.reminders.note.text()
    gate.set()
    assert [row.kind for row in read(page).rows] == ['goal']


def test_captions_that_cannot_be_read_stop_nothing(panel, monkeypatch):
    calls = []

    def broken(_source):
        calls.append(1)
        raise ValueError('no')
    monkeypatch.setattr(guard, 'read', broken)
    page = panel()
    page.mark(DARE)
    assert not read(page).isVisible() and page.bar.apply_button.isEnabled()
    page.refresh()
    QTest.qWait(50)
    assert calls == [1], '同样的字幕不再试一次'


def test_reminders_rest_while_the_ai_marks(panel):
    page = panel()
    page.mark(DARE)
    box = read(page)
    box.rest(True)
    assert not box.row_widgets[0].keep.isEnabled()
    page.bar.show_finding()
    assert box._resting and not box.row_widgets and not box.isVisible()
    page.bar.leave_finding()
    page.refresh()
    assert box.row_widgets[0].keep.isEnabled()


def test_the_buttons_stay_short_and_there_is_one_filled_button(panel):
    page = panel()
    page.mark(DARE, SUN[4])
    box = read(page)
    assert all(len(button.text()) <= 6 for button in (box.keep_all, *(row.keep for row in box.row_widgets)))
    assert {button.objectName() for button in (box.keep_all, *(row.keep for row in box.row_widgets))} == {'roughCutKeepBtn'}
