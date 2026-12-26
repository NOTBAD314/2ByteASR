"""「本机分析」 in the 章节向导: chapters and key moments from the captions without AI or network.

The rows it proposes touch, start at a sentence and cover the film; they are previewed and 「采用」 writes them
as one undo step. The list of key moments moves the playhead and nothing else. A film whose captions the
rules cannot name gets cuts without titles, and traditional captions get traditional titles.
"""
import dataclasses
import json
import threading

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QPushButton

from tests.test_chapter_wizard import _close, _open, _page, _until
from tests.understanding_samples import ALL, analysed, stream
from twobyteasr.media.understanding import engine
from twobyteasr.media.understanding.contract import EVENT_KINDS, Cue, Source
from twobyteasr.playback import chapter_progress_bar as bar
from twobyteasr.studio import chapter_content as content
from twobyteasr.subtitle_rules.chinese_script import to_simplified, to_traditional


def _film(name='a-souls'):
    """A page whose project carries the captions of a sample stream."""
    from twobyteasr.projects.studio_project import StudioCue
    source = stream(name).source
    page = _page(cues=False, duration=source.duration_ms)
    page.project.cues = [StudioCue(cue.id, cue.start_ms, cue.end_ms, cue.text, 'S0') for cue in source.cues]
    page.project.validate()
    return page


def _read(step):
    step.source_buttons['content'].click()
    assert _until(lambda: step._content_job is None and step.content is not None)


# ---------------------------------------------------------------- without Qt

@pytest.mark.parametrize('name', ALL)
def test_the_rows_touch_start_at_a_sentence_and_cover_the_film(name):
    result = analysed(name)
    starts = {cue.start_ms for cue in result.cues}
    for level, _label in content.LEVELS:
        rows = content.chapters_of(result, level, result.video.duration_ms)
        assert rows[0]['start_ms'] == 0 and rows[-1]['end_ms'] == result.video.duration_ms
        assert all(row['end_ms'] == after['start_ms'] for row, after in zip(rows, rows[1:]))
        assert all(row['start_ms'] in starts for row in rows[1:])
        assert all(row['title'] for row in rows) and len({row['id'] for row in rows}) == len(rows)
        kept = bar.clean_chapters(rows)                                 # the bar takes them as they are
        assert [(row['id'], row['start_ms'], row['end_ms'], row['title']) for row in kept] == [
            (row['id'], row['start_ms'], row['end_ms'], row['title']) for row in rows]


def test_captions_past_the_end_of_the_film_make_no_chapter():
    result = analysed('a-souls')
    rows = content.chapters_of(result, 'standard', result.chapters['standard'][3].start_ms + 5_000)
    assert len(rows) == 4 and rows[-1]['end_ms'] == result.chapters['standard'][3].start_ms + 5_000


def test_a_long_goal_is_shortened_so_the_title_still_says_how_it_went():
    result = analysed('a-souls')
    chapter = result.chapters['standard'][0]
    named = dataclasses.replace(result, chapters=dict(result.chapters, standard=[
        dataclasses.replace(chapter, title='「主播敢不敢一口药不喝把公爵过了」：尝试，失败2次'), *result.chapters['standard'][1:]]))
    assert content.chapters_of(named, 'standard', result.video.duration_ms)[0]['title'] == '「主播敢不敢一口药…」：尝试，失败2次'


def test_traditional_captions_get_titles_in_one_script():
    source = stream('a-souls').source
    result = engine.analyze(dataclasses.replace(source, cues=tuple(
        dataclasses.replace(cue, text=to_traditional(cue.text)) for cue in source.cues)))
    assert any(chapter.title != to_traditional(chapter.title) for chapter in result.chapters['standard'])
    for row in content.chapters_of(result, 'standard', result.video.duration_ms):
        assert row['title'] == to_traditional(row['title']) and row['summary'] == to_traditional(row['summary'])
    plain = analysed('a-souls')                                         # simplified captions: nothing is converted
    for row, chapter in zip(content.chapters_of(plain, 'standard', plain.video.duration_ms), plain.chapters['standard']):
        assert row['title'] == to_simplified(row['title']) and chapter.summary_text.startswith(row['summary'])


@pytest.mark.parametrize('lines', [('now we open the case', 'the cooler goes on the socket', 'route the power cable'),
                                   ('今日はボスを倒します', 'もう一回やってみる', 'また負けた')])
def test_captions_that_are_not_chinese_get_no_made_up_titles(lines):
    cues = [Cue(f'c{index}', index * 4_000 + index // 60 * 9_000, index * 4_000 + index // 60 * 9_000 + 3_000, lines[index // 60])
            for index in range(180)]
    result = engine.analyze(Source.build('p', cues))
    assert not content.in_chinese(result)
    rows = content.chapters_of(result, 'fine', result.video.duration_ms)
    assert [row['title'] for row in rows] == [f'第 {index + 1} 章' for index in range(len(rows))]
    assert not any(row['summary'] for row in rows)


def test_every_kind_of_event_is_in_one_family_and_has_a_translation():
    from twobyteasr.i18n import tr
    kinds = [kind for _family, _label, kinds in content.FAMILIES for kind in kinds]
    assert sorted(kinds) == sorted(EVENT_KINDS)
    import tests.test_i18n_catalogs as catalogs
    for language in ('en', 'ja'):
        table = catalogs.i18n_locales.load(language)
        words = [*EVENT_KINDS.values(), *(label for _key, label, _kinds in content.FAMILIES), *(label for _key, label in content.LEVELS)]
        assert [word for word in words if word not in table] == []
    assert tr('笑点') == '笑点'


@pytest.mark.parametrize('name', ALL)
def test_the_moments_hold_every_step_of_a_goal_once_and_in_order(name):
    result = analysed(name)
    rows = content.moments(result)
    assert [row.ms for row in rows] == sorted(row.ms for row in rows) and len({(row.ms, row.text) for row in rows}) == len(rows)
    events = {event.id: event for event in result.events}
    listed = {(row.ms, kind) for row in rows for kind in row.kinds}
    for arc in result.arcs:
        assert {(events[step.event_id].start_ms, events[step.event_id].kind) for step in arc.steps} <= listed
        assert any(row.goal == arc.goal for row in rows)
    assert content.moment_at(rows, -1) == -1 and content.moment_at(rows, rows[-1].ms + 1) == len(rows) - 1


def test_the_names_come_from_the_projects_glossaries():
    from twobyteasr.media.understanding.lexicon import _profiles, shipped_terms
    game = next(name for name in _profiles() if shipped_terms(name))
    page = _film()
    page.project.glossary_ids = [game]
    before = json.dumps([dataclasses.asdict(cue) for cue in page.project.cues], default=str)
    from twobyteasr.studio.chapter_plan_ai import spoken
    from twobyteasr.timeline.studio_edit_sequence import projected_cues
    cues = spoken(projected_cues(page.project, domain='timeline'))
    source = content.source_of(page.project, cues)
    assert source.game == game and {term.text for term in shipped_terms(game)} <= {term.text for term in source.terms}
    assert [cue.id for cue in source.cues] == [str(cue.id) for cue in cues] and source.clock == 'timeline'
    assert json.dumps([dataclasses.asdict(cue) for cue in page.project.cues], default=str) == before
    page.project.glossary_ids = []
    assert content.source_of(page.project, cues).terms == ()
    page.deleteLater()


# ---------------------------------------------------------------- the window

def test_the_chapters_are_a_preview_until_adopted_and_need_no_key(monkeypatch):
    from twobyteasr.providers import llm_config
    monkeypatch.setattr(llm_config, 'text_ai_key_missing', lambda *_a, **_k: True)
    page = _film()
    wizard = _open(page)
    try:
        step = wizard.split
        step.make_provider = lambda _settings: pytest.fail('no AI here')
        assert '本机分析' in step.status.text()                           # the line about the missing key names it
        _read(step)
        rows = wizard.pending_chapters
        assert len(rows) >= 2 and wizard.pending_source == 'content' and wizard.pending_ai_titles == set()
        assert 'chapter_bar' not in page.project.studio_state and page.undo_stack.count() == 0
        assert [row['start_ms'] for row in page.chapter_bar.current()['chapters']] == [row['start_ms'] for row in rows]
        assert f'{len(rows)} 章' in step.status.text() and '词库' in step.status.text()
        assert step.level.isVisibleTo(wizard) and not step.target.isVisibleTo(wizard)
        step.adopt_button.click()
        assert [row['title'] for row in page.project.studio_state['chapter_bar']['chapters']] == [row['title'] for row in rows]
        assert page.undo_stack.count() == 1
        page.undo_stack.undo()
        assert 'chapter_bar' not in page.project.studio_state
    finally:
        _close(page, wizard)


def test_another_level_and_a_second_click_do_not_read_the_captions_again(monkeypatch):
    calls = []
    real = content.analyze
    monkeypatch.setattr(content, 'analyze', lambda source: calls.append(1) or real(source))
    page = _film()
    wizard = _open(page)
    try:
        step = wizard.split
        _read(step)
        counts = {}
        for level, _label in content.LEVELS:
            step.level.setCurrentIndex(step.level.findData(level))
            step.level.activated.emit(step.level.currentIndex())
            counts[level] = len(wizard.pending_chapters)
            assert f'{counts[level]} 章' in step.level.currentText()
        assert counts['coarse'] < counts['standard'] < counts['fine']
        step.drop_button.click()
        assert wizard.pending_chapters is None and step.moments.isVisibleTo(wizard)     # the list stays to walk by
        step.action.click()
        assert len(wizard.pending_chapters) == counts['fine'] and calls == [1]
    finally:
        _close(page, wizard)


def test_a_moment_moves_the_playhead_and_changes_nothing():
    page = _film()
    wizard = _open(page)
    try:
        step = wizard.split
        assert not step.moments.isVisibleTo(wizard)
        _read(step)
        moments, before = step.moments, [dict(row) for row in wizard.pending_chapters]
        assert moments.isVisibleTo(wizard) and moments.list.count() == len(moments.rows) > 5
        target = moments.shown[4]
        QTest.mouseClick(moments.list.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         moments.list.visualItemRect(moments.list.item(4)).center())
        assert wizard.time_ms == target.ms and page.seeks[-1] == pytest.approx(target.ms / 1000)
        assert moments.list.currentRow() == 4 and wizard.pending_chapters == before and page.undo_stack.count() == 0
        wizard.seek(moments.shown[9].ms + 1)                            # moved by something else: the row follows
        assert moments.list.currentRow() == 9
        moments.family.setCurrentIndex(moments.family.findData('goal'))
        moments.family.activated.emit(moments.family.currentIndex())
        assert 0 < moments.list.count() and all('goal' in row.families for row in moments.shown)
        moments.list.setFocus()
        moments.list.setCurrentRow(1)
        pressed = []
        for button in wizard.findChildren(QPushButton):
            button.clicked.connect(lambda *_args, name=button.objectName(): pressed.append(name))
        QTest.keyClick(moments.list, Qt.Key.Key_Return)                 # Enter goes there, not on to the default button
        assert wizard.time_ms == moments.shown[1].ms and pressed == []
        assert wizard.pending_chapters == before and page.undo_stack.count() == 0
        step.choose('manual')
        assert not moments.isVisibleTo(wizard) and step.no_captions.isVisibleTo(wizard)
    finally:
        _close(page, wizard)


def test_a_source_chosen_while_the_captions_are_read_keeps_its_preview(monkeypatch):
    gate, real = threading.Event(), content.analyze
    monkeypatch.setattr(content, 'analyze', lambda source: gate.wait(20) and real(source))
    page = _film()
    wizard = _open(page)
    try:
        step = wizard.split
        step.source_buttons['content'].click()
        assert '正在' in step.status.text() and not step.action.isEnabled() and wizard.pending_chapters is None
        step.count.setValue(4)
        step.choose('even')
        assert step.action.isEnabled() and len(wizard.pending_chapters) == 4
        gate.set()
        assert _until(lambda: step._content_job is None)
        assert wizard.pending_source == 'even' and len(wizard.pending_chapters) == 4 and '均分' in step.status.text()
        step.choose('content')                                          # read already: shown at once
        assert wizard.pending_source == 'content' and step._content_job is None
    finally:
        gate.set()
        _close(page, wizard)


def test_closing_while_the_captions_are_read_leaves_the_project_alone(monkeypatch):
    gate, real = threading.Event(), content.analyze
    monkeypatch.setattr(content, 'analyze', lambda source: gate.wait(20) and real(source))
    page = _film()
    wizard = _open(page)
    wizard.split.source_buttons['content'].click()
    wizard.close()
    gate.set()
    _until(lambda: False, seconds=.6)
    assert 'chapter_bar' not in page.project.studio_state and page.undo_stack.count() == 0
    page.deleteLater()


def test_a_failure_is_said_and_can_be_tried_again(monkeypatch):
    real = content.analyze
    monkeypatch.setattr(content, 'analyze', lambda _source: (_ for _ in ()).throw(ValueError('坏掉了')))
    page = _film()
    wizard = _open(page)
    try:
        step = wizard.split
        step.source_buttons['content'].click()
        assert _until(lambda: step._content_job is None)
        assert '坏掉了' in step.status.text() and wizard.pending_chapters is None and step.action.isEnabled()
        monkeypatch.setattr(content, 'analyze', real)
        step.action.click()
        assert _until(lambda: step.content is not None) and wizard.pending_source == 'content'
    finally:
        _close(page, wizard)


def test_without_captions_there_is_nothing_to_read():
    page = _page(cues=False, duration=90_000)
    wizard = _open(page)
    try:
        assert not wizard.split.source_buttons['content'].isEnabled()
    finally:
        _close(page, wizard)


def test_a_small_screen_keeps_the_window_at_its_size():
    from PySide6.QtCore import QSize
    from PySide6.QtWidgets import QLayout
    page = _film()
    wizard = _open(page)
    try:
        _read(wizard.split)
        for size in (QSize(1132, 712), QSize(1326, 728)):               # what Windows asks before it sizes a window
            wizard.resize(size)
            _until(lambda: False, seconds=.1)
            assert QLayout.closestAcceptableSize(wizard, size) == size
        foot = wizard.next_button
        assert foot.mapTo(wizard, foot.rect().bottomLeft()).y() < 728
    finally:
        _close(page, wizard)


def test_a_narrow_window_puts_the_options_under_the_tabs():
    from PySide6.QtWidgets import QHBoxLayout
    page = _film()
    wizard = _open(page)
    try:
        step = wizard.split
        for width, under in ((1600, False), (1120, True), (1600, False)):
            wizard.resize(width, 900)
            _until(lambda: False, seconds=.1)
            assert (step.top_line.direction() == QHBoxLayout.Direction.TopToBottom) is under
            assert all(button.width() >= button.sizeHint().width() for button in step.source_buttons.values())
    finally:
        _close(page, wizard)
