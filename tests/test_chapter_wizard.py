"""章节向导 (2026-12-10, user chose draft 2): AI 分章, the 「分章稿」, three AI looks, 「自动避开字幕」.

AI planning reads caption ids and never invents one, merges the chunks' overlap and joins too-short
chapters; the manuscript's click splits a chapter at a sentence and a second click takes it away; a
whole set (AI, markers, cuts, even) is previewed and written by 「采用」 as one undo step; a look
clicked in step ② only previews until 「套用」; 「取消」 puts the bar back; a new bar is moved off the
captions; old projects draw what they drew; my looks are saved, applied and deleted in step ②; step ②'s
「更多细调」 changes the previewed look and puts pictures on the bar; step ③ types a chapter's times and
gives it a colour, boxes the covered captions in red with 「让开字幕」, and steps through and plays each
boundary in its picture. The models are fakes: no network.
"""
import json
import re
import time
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QPoint, QRectF, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from tests.test_chapter_bar import CHAPTERS, array, frame
from twobyteasr.playback import chapter_bar_placement as placement
from twobyteasr.playback import chapter_progress_bar as bar
from twobyteasr.studio import chapter_plan_ai as plan

app = QApplication.instance() or QApplication([])


def _type(field, text):
    """A chapter row's title or time typed and finished (Enter)."""
    field.setText(text)
    field.editingFinished.emit()


def cue(index, start_s, text=None, length_s=3., speaker='S0'):
    return SimpleNamespace(id=f'c{index}', start_ms=int(start_s * 1000), end_ms=int((start_s + length_s) * 1000),
                           text=text or f'第 {index} 句', speaker_id=speaker)


class PlanModel:
    """Answers each chunk with the chapters it was told to start at (ids it sees), plus one invented id."""

    def __init__(self, starts, fail_chunk=None):
        self.starts, self.fail_chunk, self.calls = set(starts), fail_chunk, []

    def structured_complete(self, messages, schema, **kwargs):
        from twobyteasr.providers.ai_providers import AIProviderError
        self.calls.append((messages, schema, kwargs))
        if self.fail_chunk is not None and len(self.calls) - 1 == self.fail_chunk:
            raise AIProviderError('network down')
        ids = re.findall(r'^(c\d+) \| ', messages[1]['content'], flags=re.M)
        rows = [dict(start_ref=found, title=f'第1章 {found}标题。', summary=f'讲 {found}') for found in ids
                if found in self.starts]
        rows.append(dict(start_ref='made-up', title='编的', summary='不该出现'))
        return dict(chapters=rows)


# ---------------------------------------------------------------- AI 分章 without Qt

def test_ai_plan_reads_caption_ids_merges_the_chunks_and_never_invents():
    cues = [cue(index, index * 10) for index in range(120)]              # 20 minutes, one caption per 10 s
    model = PlanModel({'c0', 'c30', 'c47', 'c48', 'c90', 'c91'})
    seen = []
    result = plan.plan_chapters(cues, model, duration_ms=1_200_000, target='3-5', style='short',
                                extra='开头单独一章', progress=lambda index, count: seen.append((index, count)))
    assert result.chunks == len(model.calls) >= 3 and seen[-1] == (result.chunks, result.chunks)
    messages, schema, kwargs = model.calls[0]
    assert schema is plan.PLAN_SCHEMA and kwargs['stage'] == 'studio_chapter_plan' and kwargs['operation_kind'] == 'polish'
    assert '开头单独一章' in messages[0]['content'] and '3–5' in messages[0]['content']
    assert re.search(r'^c0 \| 0:00 \| S0 \| 第 0 句$', messages[1]['content'], flags=re.M)
    starts = [row['start_ms'] for row in result.chapters]
    # c47/c48 (10 s apart) and c90/c91 are one boundary each, the one further from its chunk's edge;
    # nothing from the invented id.
    assert starts == [0, 300_000, 480_000, 910_000]
    assert result.chapters[-1]['end_ms'] == 1_200_000
    assert all(row['end_ms'] == after['start_ms'] for row, after in zip(result.chapters, result.chapters[1:]))
    # Numbering and closing punctuation go; the title keeps to the style's length.
    assert result.chapters[1]['title'] == 'c30标题' and result.chapters[1]['summary'] == '讲 c30'
    assert all(len(row['title']) <= 8 for row in result.chapters)
    assert result.lines == 120 and not result.problems


def test_ai_plan_reports_a_failed_chunk_joins_short_chapters_and_needs_captions():
    cues = [cue(index, index * 10) for index in range(120)]
    model = PlanModel({'c0', 'c30', 'c33', 'c90'}, fail_chunk=1)
    result = plan.plan_chapters(cues, model, duration_ms=1_200_000, min_seconds=60)
    assert len(result.problems) == 1 and 'network down' in result.problems[0]
    # c33 starts 30 s after c30: shorter than the minute asked for, so it joins a neighbour.
    lengths = [row['end_ms'] - row['start_ms'] for row in result.chapters]
    assert min(lengths) >= 60_000
    with pytest.raises(plan.PlanError):
        plan.plan_chapters([], model, duration_ms=60_000)
    with pytest.raises(plan.PlanError):
        plan.plan_chapters(cues, PlanModel(set()), duration_ms=1_200_000)


def test_the_manuscript_edits_split_take_back_join_and_warn():
    rows = plan.split_at([], 30_000, 100_000)
    assert [(row['start_ms'], row['end_ms'], row['title']) for row in rows] == [(0, 30_000, '第 1 章'),
                                                                               (30_000, 100_000, '第 2 章')]
    split = plan.split_at(rows, 60_000, 100_000)                        # a click between two sentences
    assert [row['start_ms'] for row in split] == [0, 30_000, 60_000]
    back = plan.join_previous(split, 2)                                 # a click above its heading: gone
    assert [(row['start_ms'], row['end_ms']) for row in back] == [(0, 30_000), (30_000, 100_000)]
    titled = plan.retitle(split, 1, '  装 CPU  散热 ')
    assert titled[1]['title'] == '装 CPU 散热' and plan.renumber(titled)[2]['title'] == '第 3 章'
    assert [row['start_ms'] for row in plan.join_next(split, 0)] == [0, 60_000]
    notes = plan.notes([dict(id='a', start_ms=0, end_ms=5_000, title='开场'), dict(id='b', start_ms=5_000, end_ms=400_000, title='正文'),
                        dict(id='c', start_ms=400_000, end_ms=800_000, title='中段'),
                        dict(id='d', start_ms=800_000, end_ms=3_000_000, title='长尾')])
    kinds = {(note.kind, note.index) for note in notes}
    assert ('short', 0) in kinds and ('long', 3) in kinds
    short = next(note for note in notes if note.kind == 'short')
    assert short.into == 1 and '并入「正文」' in short.text
    assert plan.numbers(split)['count'] == 3 and plan.numbers([])['count'] == 0


def test_even_chapters_land_on_sentence_starts():
    cues = [cue(index, index * 7 + 1) for index in range(40)]            # sentences at 1 s, 8 s, 15 s …
    rows = plan.even_chapters(280_000, 4, cues)
    starts = {c.start_ms for c in cues}
    assert len(rows) == 4 and rows[0]['start_ms'] == 0 and rows[-1]['end_ms'] == 280_000
    assert all(row['start_ms'] in starts for row in rows[1:])
    assert [row['title'] for row in rows] == ['第 1 章', '第 2 章', '第 3 章', '第 4 章']
    assert [row['start_ms'] for row in plan.even_chapters(90_000, 3)] == [0, 30_000, 60_000]


# ---------------------------------------------------------------- three AI looks

class LookModel:
    def __init__(self, answer):
        self.answer, self.messages = answer, None

    def complete(self, messages, **kwargs):
        self.messages, self.kwargs = messages, kwargs
        return json.dumps(self.answer, ensure_ascii=False)


DRAWN = "<svg viewBox='0 0 40 40'><rect width='40' height='40' fill='#225588'/><circle cx='20' cy='20' r='12' fill='#ffcc33'/></svg>"
ANSWER = dict(candidates=[
    dict(name='霓虹闪电', note='斜切条纹', look=dict(shape='slant', track_svg=DRAWN, played='#00e5ff', glow=80)),
    dict(name='霓虹闪电', note='同名第二套', look=dict(shape='arrow', track_svg=DRAWN, played='#ff3df2')),
    dict(name='坏的', look='not a look'),
    dict(name='赛博细线', note='细线', look=dict(height=4, title_mode='current'))])


def test_three_ai_looks_are_checked_and_a_reference_picture_travels(monkeypatch, tmp_path):
    from functools import partial
    from twobyteasr.studio import chapter_bar_ai
    monkeypatch.setattr(chapter_bar_ai, 'design_looks',
                        partial(chapter_bar_ai.design_looks, folder=tmp_path, effort='high'))
    model = LookModel(ANSWER)
    found = chapter_bar_ai.design_looks('热血游戏实况', titles=['开场', '装 CPU 散热'], provider=model)
    assert [name for name, _note, _values in found] == ['霓虹闪电', '霓虹闪电2']   # the broken one is dropped; at most 3
    assert found[0][2]['shape'] == 'slant' and found[0][2]['glow'] == 80 and set(bar.LOOK_KEYS) <= set(found[0][2])
    payload = json.loads(model.messages[1]['content'])
    assert payload['章节标题'] == ['开场', '装 CPU 散热'] and model.kwargs['json_schema'] is chapter_bar_ai.CANDIDATES_SCHEMA
    picture = QImage(40, 20, QImage.Format.Format_RGB32)
    picture.fill(QColor('#ff0000'))
    for x in range(30, 40):
        for y in range(20):
            picture.setPixelColor(x, y, QColor('#0000ff'))
    colours = chapter_bar_ai.dominant_colours(picture)
    assert colours[0] == '#ff0000' and '#0000ff' in colours
    blind = chapter_bar_ai.reference_of(picture, can_see=False)
    assert 'picture' not in blind
    chapter_bar_ai.design_looks('', reference=blind, provider=model)
    assert json.loads(model.messages[1]['content'])['参考图主色'][0] == '#ff0000'
    seeing = chapter_bar_ai.reference_of(picture, can_see=True)
    chapter_bar_ai.design_looks('照这个', reference=seeing, provider=model)
    parts = model.messages[1]['content']
    assert isinstance(parts, list) and any(part.get('type') == 'image_url' for part in parts)
    with pytest.raises(chapter_bar_ai.LookDesignError):
        chapter_bar_ai.design_looks('', provider=model)
    with pytest.raises(chapter_bar_ai.LookDesignError):
        chapter_bar_ai.parse_designs('{"candidates": [{"name": "x", "look": 3}]}')


# ---------------------------------------------------------------- 自动避开字幕 and old projects

def test_the_bar_moves_off_the_captions_to_the_nearest_clear_place():
    caption = QRectF(560, 963, 800, 68)                                  # a bottom caption on 1920 x 1080
    current = bar.normalized(dict(enabled=True, chapters=CHAPTERS, title_mode='above'))
    assert placement.collisions(current, [caption], 1920, 1080) == [0]
    changes = placement.clear_place(current, [caption], 1920, 1080)
    assert set(changes) == {'edge'} and changes['edge'] > current['edge']
    moved = dict(current, **changes)
    assert placement.collisions(moved, [caption], 1920, 1080) == []
    assert placement.occupied(moved, 1920, 1080).bottom() < caption.top()
    assert placement.clear_place(moved, [caption], 1920, 1080) == {}
    # Nowhere to go on its side: the other edge; nowhere at all: None.
    tall = QRectF(0, 300, 1920, 780)
    assert placement.clear_place(current, [tall], 1920, 1080).get('position') == 'top'
    assert placement.clear_place(current, [QRectF(0, 0, 1920, 1080)], 1920, 1080) is None
    custom = bar.normalized(dict(current, position='custom', y=92))
    assert set(placement.clear_place(custom, [caption], 1920, 1080)) == {'y'}


def test_old_projects_draw_what_they_drew_and_the_new_keys_survive():
    old = dict(enabled=True, chapters=CHAPTERS, plate='tint', playhead='dot', title_mode='above')
    assert bar.normalized(old)['avoid_captions'] is False
    assert 'avoid_captions' not in bar.LOOK_KEYS and 'avoid_captions' in bar.PLACE_KEYS
    first = frame(640, 360)
    bar.paint_on(first, bar.normalized(old), 3000)
    second = frame(640, 360)
    bar.paint_on(second, bar.normalized(dict(old, avoid_captions=True)), 3000)
    assert array(first).tolist() == array(second).tolist()             # a place switch, not a look
    rows = [dict(CHAPTERS[0], summary='  开场 白\n讲什么 '), CHAPTERS[1]]
    cleaned = bar.normalized(dict(old, chapters=rows, avoid_captions=True))
    assert cleaned['chapters'][0]['summary'] == '开场 白 讲什么' and 'summary' not in cleaned['chapters'][1]
    assert bar.normalized(json.loads(json.dumps(cleaned))) == cleaned
    assert all('summary' not in row for row in bar.normalized(old)['chapters'])


# ---------------------------------------------------------------- the wizard window

def _until(condition, seconds=20.):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        if condition():
            return True
        time.sleep(.01)
    return False


def _page(cues=True, duration=600_000):
    from PySide6.QtGui import QUndoStack
    from PySide6.QtWidgets import QVBoxLayout, QWidget
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, SubtitleStyle
    from twobyteasr.studio.chapter_bar_ui import build_chapter_bar_card
    rows = [StudioCue(f'c{index}', index * 10_000 + 500, index * 10_000 + 8_000, f'第 {index} 句，画面和字幕要一起走', 'S0')
            for index in range(duration // 10_000)] if cues else []
    page = QWidget()
    page.project = SubtitleProject(media=StudioMedia(path='', duration_ms=duration, width=1920, height=1080),
                                   styles=[SubtitleStyle('default', 'Default')], cues=rows)
    page.project.validate()
    page.undo_stack = QUndoStack(page)
    page.timeline = SimpleNamespace(playhead_ms=125_000)
    page.seeks = []
    page._seek = page.seeks.append
    page._sync_video_compositor = lambda *_: None
    build_chapter_bar_card(page, QVBoxLayout(page))
    page.chapter_bar.duration_ms = lambda: duration
    return page


def _open(page):
    from twobyteasr.studio.chapter_wizard import open_chapter_wizard
    wizard = open_chapter_wizard(page)
    assert _until(lambda: wizard.caption_boxes is not None and not wizard.frame_loading)
    return wizard


def _close(page, wizard):
    wizard.close()
    app.processEvents()
    page.deleteLater()
    app.processEvents()


def test_ai_chapters_preview_first_and_adopting_is_one_undo_step(monkeypatch):
    from twobyteasr.providers import llm_config
    monkeypatch.setattr(llm_config, 'text_ai_key_missing', lambda *_a, **_k: False)
    page = _page()
    wizard = _open(page)
    try:
        step = wizard.split
        assert step.mode == 'ai' and wizard.step == 0 and step.manuscript.cues
        step.make_provider = lambda _settings: PlanModel({'c0', 'c12', 'c30', 'c45'})
        step.run_ai()
        assert _until(lambda: step._job is None)
        assert wizard.pending_chapters is not None and len(wizard.pending_chapters) == 4
        assert 'chapter_bar' not in page.project.studio_state and page.undo_stack.count() == 0
        assert page.chapter_bar.current()['chapters'][1]['start_ms'] == 120_500     # the workbench previews it
        assert step.adopt_button.isVisible() and '采用' in wizard.next_button.text()
        assert wizard.pending_ai_titles == {row['id'] for row in wizard.pending_chapters}
        # An edit in the manuscript while previewing changes the preview, not the project.
        step.manuscript.retitled.emit(0, '开场')
        assert wizard.pending_chapters[0]['title'] == '开场' and page.undo_stack.count() == 0
        step.adopt_button.click()
        state = page.project.studio_state['chapter_bar']
        assert page.undo_stack.count() == 1 and state['enabled'] and state['avoid_captions']
        assert [row['start_ms'] for row in state['chapters']] == [0, 120_500, 300_500, 450_500]
        assert state['chapters'][0]['title'] == '开场' and state['chapters'][1]['summary'] == '讲 c12'
        assert wizard.pending_chapters is None and page.chapter_bar.dragging is None
        page.undo_stack.undo()
        assert 'chapter_bar' not in page.project.studio_state
    finally:
        _close(page, wizard)


def test_the_ai_line_tells_of_the_ai_chapters_only_while_they_are_the_preview(monkeypatch):
    """Review 2026-12-10: AI 分章 → 「均分」 → back to the AI tab said 「读了 60 句字幕，分成 9 章」 of the
    even chapters, and 「采用」 then wrote those."""
    from twobyteasr.providers import llm_config
    monkeypatch.setattr(llm_config, 'text_ai_key_missing', lambda *_a, **_k: False)
    page = _page()
    wizard = _open(page)
    try:
        step = wizard.split
        step.make_provider = lambda _settings: PlanModel({'c0', 'c12', 'c30', 'c45'})
        step.run_ai()
        assert _until(lambda: step._job is None) and len(wizard.pending_chapters) == 4
        assert step.status.text().startswith('读了 60 句字幕，分成 4 章')
        step.count.setValue(9)
        step.choose('even')
        step.choose('ai')
        assert len(wizard.pending_chapters) == 9 and '均分章节' in wizard.info.text()
        assert '读了' not in step.status.text() and '9 章' not in step.status.text()
        step.adopt_button.click()
        assert len(page.project.studio_state['chapter_bar']['chapters']) == 9
        assert page.undo_stack.text(page.undo_stack.index() - 1) == '均分章节'
        # A later run that gives nothing says so, though the earlier AI chapters are still previewed.
        step.run_ai()
        assert _until(lambda: step._job is None) and wizard.pending_label == 'AI 分章'
        step.make_provider = lambda _settings: PlanModel(set())
        step.run_ai()
        assert _until(lambda: step._job is None)
        assert step.status.text() == 'AI 没有给出能用的分章。' and step.action.text() == '重新分章'
        assert wizard.pending_label == 'AI 分章' and len(wizard.pending_chapters) == 4
    finally:
        _close(page, wizard)


def test_clicking_a_sentence_moves_the_words_and_marks_with_the_picture():
    """Review 2026-12-10: a click in the manuscript moved the picture but not 「画面停在 …（第 N 章）」,
    the current sentence or the strip's playhead."""
    page = _page()
    page.project.studio_state['chapter_bar'] = bar.normalized(dict(enabled=True, chapters=[
        dict(id='a', start_ms=0, end_ms=300_000, title='A'), dict(id='b', start_ms=300_000, end_ms=600_000, title='B')]))
    wizard = _open(page)
    try:
        step = wizard.split
        assert '（第 1 章）' in step.where.text()
        step.manuscript.seek.emit(400_500)                              # what a click on the sentence c40 says
        assert wizard.time_ms == 400_500 and page.seeks[-1] == pytest.approx(400.5)
        assert '6:40' in step.where.text() and '（第 2 章）' in step.where.text()
        assert step.manuscript.playing_cue == 40 and step.manuscript.current == 1
        assert step.strip.head == 400_500
    finally:
        _close(page, wizard)


def test_a_click_between_two_sentences_splits_and_a_click_on_it_takes_it_back():
    page = _page()
    page.project.studio_state['chapter_bar'] = bar.normalized(dict(enabled=True, chapters=[
        dict(id='a', start_ms=0, end_ms=600_000, title='全片')]))
    wizard = _open(page)
    try:
        view = wizard.split.manuscript
        view.expanded.add('a')
        view._layout()
        row = next(item for item in view.rows if item.kind == 'line' and item.cue == 5)
        view.verticalScrollBar().setValue(max(0, row.top - 100))
        app.processEvents()
        gap = QPoint(300, row.top - view.verticalScrollBar().value())
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, gap)
        chapters = page.project.studio_state['chapter_bar']['chapters']
        assert [row['start_ms'] for row in chapters] == [0, 50_500] and page.undo_stack.count() == 1
        header = next(item for item in view.rows if item.kind == 'header' and item.chapter == 1)
        view.verticalScrollBar().setValue(max(0, header.top - 100))
        app.processEvents()
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         QPoint(300, header.top - view.verticalScrollBar().value()))
        assert [row['start_ms'] for row in page.project.studio_state['chapter_bar']['chapters']] == [0]
        assert page.undo_stack.count() == 2
        line = next(item for item in view.rows if item.kind == 'line' and item.cue == 7)
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         QPoint(300, line.top + 14 - view.verticalScrollBar().value()))
        assert page.seeks[-1] == pytest.approx(70.5)                    # a sentence: the playhead goes there
    finally:
        _close(page, wizard)


def test_a_look_previews_until_it_is_applied_and_cancel_puts_the_bar_back():
    from twobyteasr.playback import chapter_bar_looks as looks
    page = _page()
    page.project.studio_state['chapter_bar'] = bar.normalized(dict(enabled=True, chapters=CHAPTERS))
    opened = dict(page.project.studio_state['chapter_bar'])
    wizard = _open(page)
    try:
        wizard.go(1)
        step = wizard.look
        assert step.tiles['soft'].isChecked()
        step.tiles['neon'].click()
        assert wizard.pending_look is not None and page.project.studio_state['chapter_bar']['look'] != 'neon'
        assert page.chapter_bar.current()['look'] == 'neon' and step.pill.isVisibleTo(wizard)
        assert step.tiles['neon'].isChecked() and '套用' in wizard.next_button.text()
        step.apply_button.click()
        assert page.project.studio_state['chapter_bar']['look'] == 'neon' and page.undo_stack.count() == 1
        step.show_candidates([('霓虹闪电', '斜切', dict(looks.builtin('sport'), look='ai:霓虹闪电'))])
        assert wizard.pending_look[0] == '霓虹闪电' and step.candidates[0].property('previewing') == 'true'
        wizard.go(2)                                                    # another step: the preview stops
        assert page.chapter_bar.dragging is None and wizard.pending_look is not None
        place = wizard.place                                            # a direct edit in step ③
        place.position.setCurrentIndex(place.position.findData('top'))
        place.position.activated.emit(place.position.currentIndex())
        assert page.project.studio_state['chapter_bar']['position'] == 'top' and page.undo_stack.count() == 2
        wizard.cancel()                                                 # both steps were the wizard's: undone
        assert page.project.studio_state['chapter_bar'] == opened and page.undo_stack.index() == 0
        assert not wizard.isVisible()
    finally:
        page.deleteLater()
        app.processEvents()


def test_without_captions_the_markers_cuts_and_even_chapters_are_the_way(monkeypatch):
    page = _page(cues=False, duration=90_000)
    wizard = _open(page)
    try:
        step = wizard.split
        assert step.mode == 'markers' and not step.source_buttons['ai'].isEnabled()
        step.choose('markers')
        assert wizard.pending_chapters is None and '按 M' in step.status.text()
        step.count.setValue(3)
        step.choose('even')
        assert [row['start_ms'] for row in wizard.pending_chapters] == [0, 30_000, 60_000]
        wizard.next()                                                   # 「采用并下一步」
        state = page.project.studio_state['chapter_bar']
        assert wizard.step == 1 and len(state['chapters']) == 3 and state['enabled'] and page.undo_stack.count() == 1
        wizard.go(2)
        assert wizard.place.tag.text() == '没有字幕' and not wizard.place.avoid.isEnabled()
        assert not wizard.place.alert.isVisibleTo(wizard)
    finally:
        _close(page, wizard)


def test_a_new_bar_is_moved_off_the_captions_and_the_check_says_so():
    page = _page()
    wizard = _open(page)
    try:
        assert wizard.caption_boxes and wizard.captions_sampled >= 1
        default = bar.normalized(dict(enabled=True, chapters=CHAPTERS))
        assert placement.collisions(default, wizard.caption_boxes, 1920, 1080)      # the old default covers them
        wizard.split.choose('even')
        wizard.adopt_pending(0)
        state = bar.normalized(page.project.studio_state['chapter_bar'])
        assert state['avoid_captions'] and not placement.collisions(state, wizard.caption_boxes, 1920, 1080)
        wizard.go(2)
        place = wizard.place
        assert place.tag.property('tone') == 'good' and place.avoid.isChecked() and not place.alert.isVisibleTo(wizard)
        place.avoid.click()                                             # off: the bar stays where it is
        assert page.project.studio_state['chapter_bar']['avoid_captions'] is False
        page.chapter_bar.update('条变高', edge=40)                       # moved onto the captions by hand
        # 2026-12-10 (「一版加二版红框」): a red notice with 「让开字幕」 on top of the 位置 card.
        assert place.tag.property('tone') == 'bad' and place.tag.text().startswith('压住')
        assert place.alert.isVisibleTo(wizard) and place.make_room.isVisibleTo(wizard) and '让开字幕' in place.result.text()
        count = page.undo_stack.count()
        place.make_room.click()                                         # moved off at once, one undo step
        state = page.project.studio_state['chapter_bar']
        assert state['avoid_captions'] and page.undo_stack.count() == count + 1 and place.avoid.isChecked()
        assert not placement.collisions(bar.normalized(state), wizard.caption_boxes, 1920, 1080)
        assert not place.alert.isVisibleTo(wizard) and place.tag.property('tone') == 'good'
    finally:
        _close(page, wizard)
    assert page.chapter_bar.adjust is None


def test_step_three_types_times_and_colours_and_more_tuning_puts_pictures_on_the_bar(monkeypatch, tmp_path):
    """The three things only the old 章节进度条 window had: each chapter's typed times and own colour (step
    ③'s 「逐章看一遍」) and pictures for the bar (step ②'s 「更多细调」 since 2026-12-10)."""
    from PySide6.QtWidgets import QFileDialog
    from twobyteasr.caption_style import studio_fill_editors
    from twobyteasr.studio.chapter_wizard_place import TABLE_HOW
    page = _page(duration=60_000)
    rows = [dict(id='a', start_ms=0, end_ms=20_000, title='开场'), dict(id='b', start_ms=20_000, end_ms=40_000, title='中段'),
            dict(id='c', start_ms=40_000, end_ms=60_000, title='结尾')]
    page.project.studio_state['chapter_bar'] = bar.normalized(dict(enabled=True, chapters=rows))
    wizard = _open(page)
    state = lambda: page.project.studio_state['chapter_bar']
    try:
        wizard.go(2)
        table = wizard.place.rows
        assert table.isVisibleTo(wizard) and wizard.place.rows_tag.text().startswith('3 章')
        assert [table.start(row).text() for row in range(3)] == ['0:00', '0:20', '0:40']

        _type(table.start(1), '0:25')                           # a typed start moves the shared edge too
        assert [(c['start_ms'], c['end_ms']) for c in state()['chapters']] == [
            (0, 25_000), (25_000, 40_000), (40_000, 60_000)]
        assert page.undo_stack.count() == 1 and wizard.shown(2)['chapters'][1]['start_ms'] == 25_000
        note = wizard.place.rows.note
        _type(table.end(1), 'abc')                              # refused: why, and the box is put back
        assert '没改' in note.text() and table.end(1).text() == '0:40'
        _type(table.start(2), '1:00')                           # after its own end
        assert '结束要比开始晚' in note.text() and page.undo_stack.count() == 1
        _type(table.title(2), '收尾')                            # the next edit: the note says how again
        assert state()['chapters'][2]['title'] == '收尾' and note.text() == TABLE_HOW
        field = table.start(1)                                  # typed keys: Enter writes it, shown as written
        field.selectAll()
        QTest.keyClicks(field, '0:26.500')
        QTest.keyClick(field, Qt.Key.Key_Return)
        assert state()['chapters'][1]['start_ms'] == 26_500 and field.text() == '0:26.5' and wizard.isVisible()
        QTest.keyClicks(field, '9')
        QTest.keyClick(field, Qt.Key.Key_Escape)                # Esc puts it back; the wizard stays open
        assert field.text() == '0:26.5' and wizard.isVisible() and page.undo_stack.count() == 3

        monkeypatch.setattr(studio_fill_editors, 'pick_colour', lambda *_a, **_k: QColor('#00ff00'))
        wizard.place.rows.dot(0).click()
        assert state()['chapters'][0]['color'] == '#00ff00' and wizard.place.rows.dot(0).property('hex') == '#00ff00'
        assert wizard.shown(2)['chapters'][0]['color'] == '#00ff00'
        wizard.place.rows.dot(0).customContextMenuRequested.emit(QPoint(2, 2))    # right click: cleared
        assert 'color' not in state()['chapters'][0] and page.undo_stack.count() == 5

        wizard.go(1)
        look = wizard.look
        look.more_button.click()
        tuning = look.tuning
        assert look.side.currentIndex() == 1 and tuning.isVisibleTo(wizard) and look.more_button.isChecked()
        picture = tmp_path / 'skin.png'
        image = QImage(40, 10, QImage.Format.Format_ARGB32)
        image.fill(QColor('#3366ff'))
        assert image.save(str(picture))
        assert not tuning.fit.isEnabled() and not tuning.skin_clear.isEnabled() and '颜色' in tuning.skin_name.text()
        monkeypatch.setattr(QFileDialog, 'getOpenFileName', staticmethod(lambda *_a, **_k: (str(picture), '')))
        tuning.played_pick.click()
        assert state()['played_image'] == str(picture) and 'skin.png' in tuning.skin_name.text()
        assert tuning.fit.isEnabled() and tuning.skin_clear.isEnabled()
        tuning.fit.setCurrentIndex(tuning.fit.findData('tile'))
        tuning.fit.activated.emit(tuning.fit.currentIndex())
        assert state()['image_fit'] == 'tile'
        broken = tmp_path / 'broken.png'
        broken.write_bytes(b'not a picture')
        monkeypatch.setattr(QFileDialog, 'getOpenFileName', staticmethod(lambda *_a, **_k: (str(broken), '')))
        tuning.track_pick.click()
        assert state()['track_image'] == '' and '打不开' in tuning.status.text()
        count = page.undo_stack.count()
        tuning.skin_clear.click()
        assert state()['played_image'] == '' and not tuning.skin_clear.isEnabled() and page.undo_stack.count() == count + 1
        page.undo_stack.undo()                                  # each change is one undo step
        assert state()['played_image'] == str(picture) and 'skin.png' in tuning.skin_name.text()
        tuning.back.click()
        assert look.side.currentIndex() == 0 and not look.more_button.isChecked()
    finally:
        _close(page, wizard)


def test_more_tuning_changes_the_previewed_look_else_writes_at_once():
    """「更多细调」 behaves like the three choices under the picture: a previewed look is changed (nothing
    written until 「套用」), without a preview every change is one undo step; 「恢复这套的默认值」 puts the
    look's own values back."""
    from twobyteasr.playback import chapter_bar_looks as looks
    page = _page(duration=60_000)
    page.project.studio_state['chapter_bar'] = bar.normalized(dict(enabled=True, chapters=CHAPTERS))
    wizard = _open(page)
    state = lambda: page.project.studio_state['chapter_bar']
    try:
        wizard.go(1)
        look = wizard.look
        look.tiles['neon'].click()
        look.more_button.click()
        tuning = look.tuning
        assert '预览中' in tuning.name.text()
        tuning.shape.setCurrentIndex(tuning.shape.findData('beads'))
        tuning.shape.activated.emit(tuning.shape.currentIndex())
        radius = next(row for row in tuning._rows if row.key == 'radius')
        radius.spin.setValue(14.)                               # a slider moving: the preview follows
        assert wizard.pending_look[1]['shape'] == 'beads' and wizard.pending_look[1]['radius'] == 14
        assert state()['shape'] != 'beads' and page.undo_stack.count() == 0
        assert page.chapter_bar.current()['shape'] == 'beads'
        look.apply_button.click()
        assert state()['shape'] == 'beads' and state()['radius'] == 14 and page.undo_stack.count() == 1
        before = state()['shadow']
        tuning.shadow.click()                                   # no preview now: written at once
        assert state()['shadow'] is not before and page.undo_stack.count() == 2 and '预览中' not in tuning.name.text()
        assert '改过' in tuning.name.text() and tuning.reset.isEnabled()
        tuning.reset.click()                                    # 「恢复这套的默认值」: 霓虹 again, one undo step
        assert state()['shape'] == looks.builtin('neon')['shape'] and state()['shadow'] == looks.builtin('neon')['shadow']
        assert page.undo_stack.count() == 3 and not tuning.reset.isEnabled() and '改过' not in tuning.name.text()
        wizard.go(2)
        assert wizard.place.look_summary.text().startswith('条高') and wizard.place.look_picture.pixmap()
        wizard.place._back_to_look()                            # 「回第 ② 步改」: the looks list
        assert wizard.step == 1 and look.side.currentIndex() == 0
    finally:
        _close(page, wizard)


def test_step_three_steps_through_and_plays_the_boundaries(monkeypatch):
    """「上一个 / 下一个分界」 move the picture (and the workbench playhead); 「播分界前后 3 秒」 plays in the
    wizard's picture and ticks the boundary; 「连播」 plays them all; leaving the step stops it."""
    from twobyteasr.studio import chapter_wizard_place as place_module
    monkeypatch.setattr(place_module, 'AROUND_MS', 300)
    monkeypatch.setattr(place_module, 'FRAME_STEP_MS', 150)
    page = _page(duration=60_000)
    rows = [dict(id='a', start_ms=0, end_ms=20_000, title='开场'), dict(id='b', start_ms=20_000, end_ms=40_000, title='中段'),
            dict(id='c', start_ms=40_000, end_ms=60_000, title='结尾')]
    page.project.studio_state['chapter_bar'] = bar.normalized(dict(enabled=True, chapters=rows))
    wizard = _open(page)
    try:
        wizard.go(2)
        place = wizard.place
        assert place.boundary == 2 and re.sub('<[^>]+>', '', place.where.text()) == '分界 2 / 2：中段 → 结尾'  # in 「结尾」
        assert not place.next_button.isEnabled() and place.all_button.isEnabled()
        place.prev_button.click()
        assert place.boundary == 1 and wizard.time_ms == 20_000 and page.seeks[-1] == pytest.approx(20.)
        assert place.rows_tag.text() == '3 章 · 分界看过 1 / 2' and place.strip.seen_edges == {1}
        assert place.strip.current_edge == 1 and place.rows.tick(1).text() == '✓'

        place.play_button.click()
        assert place.player.state in ('loading', 'playing') and wizard.playing and place.play_button.text() == '停'
        assert not place.prev_button.isEnabled() and place.preview.quiet
        assert _until(lambda: place.player.state == 'playing', 5) and place.preview.badge.startswith('▶ 正在播 分界 1→2')
        assert _until(lambda: place.player.state == 'idle', 8)
        assert wizard.time_ms == 20_000 and not wizard.playing and not place.preview.quiet and not place.preview.badge

        place.all_button.click()                                # both boundaries, one after the other
        assert len(place.player.spans) == 2 and place.all_button.text() == '停' and not place.play_button.isEnabled()
        assert _until(lambda: place.player.state == 'idle', 12)
        assert place.seen == {'b', 'c'} and wizard.time_ms == 40_000 and place.rows_tag.text().endswith('2 / 2')

        place.rows.play_button(0).click()                       # ▶ of the first row: the opening
        assert place.player.spans == [(0, 0, 0, 300)]
        assert _until(lambda: place.player.state == 'idle', 8) and wizard.time_ms == 0

        place.all_button.click()
        place.all_button.click()                                # 「停」
        assert place.player.state == 'idle' and not wizard.playing
        place.play_button.click()
        wizard.go(1)                                            # another step: it stops
        assert place.player.state == 'idle' and not wizard.playing
    finally:
        _close(page, wizard)


def test_my_looks_are_saved_previewed_applied_and_deleted_in_step_two(monkeypatch):
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QInputDialog
    from twobyteasr.playback import chapter_bar_looks as looks
    from twobyteasr.studio import chapter_wizard_look as look_module
    QSettings('2ByteASR', '2ByteASR').remove(looks.MY_LOOKS_KEY)
    page = _page(duration=60_000)
    page.project.studio_state['chapter_bar'] = bar.normalized(dict(enabled=True, chapters=CHAPTERS, shape='slant',
                                                                   played='#ffcc00'))
    wizard = _open(page)
    state = lambda: page.project.studio_state['chapter_bar']
    stored = lambda: QSettings('2ByteASR', '2ByteASR').value(looks.MY_LOOKS_KEY, '', type=str)
    try:
        wizard.go(1)
        step = wizard.look
        assert not step.mine_tiles and step.mine_title.isHidden()
        monkeypatch.setattr(QInputDialog, 'getText', staticmethod(lambda *_a, **_k: ('我的体育风', True)))
        step.save_button.click()
        mine = looks.parse_my_looks(stored())
        assert [row['name'] for row in mine] == ['我的体育风'] and mine[0]['look']['shape'] == 'slant'
        assert len(step.mine_tiles) == 1 and not step.mine_title.isHidden()

        step.tiles['wire'].click()
        step.apply_button.click()
        assert state()['shape'] != 'slant'
        step.mine_tiles[0].click()                              # previewed first, written by 「套用」
        assert wizard.pending_look[0] == '我的体育风' and state()['shape'] != 'slant'
        step.apply_button.click()
        assert state()['shape'] == 'slant' and state()['look'] == 'mine:我的体育风'

        class Menu:                                             # right click → 删除 (no real popup)
            def __init__(self, *_a):
                self.items = []

            def addAction(self, text):
                self.items.append(text)
                return text

            def exec(self, *_a):
                return self.items[0]
        monkeypatch.setattr(look_module, 'QMenu', Menu)
        step.menu_mine(0)
        assert stored() == '[]' and not step.mine_tiles and step.mine_title.isHidden()
    finally:
        QSettings('2ByteASR', '2ByteASR').remove(looks.MY_LOOKS_KEY)
        _close(page, wizard)


def test_the_card_opens_the_wizard_and_alt_c_is_its_key():
    from twobyteasr.studio import shortcut_registry as reg
    from twobyteasr.studio.studio_shortcut_actions import extra_command_callbacks
    for platform in ('win32', 'darwin'):
        values = reg.platform_defaults(platform)
        assert values['chapter_wizard'] == 'Alt+C'
        assert not [c for c in reg.blocking_conflicts(values) if 'chapter_wizard' in (c.first, c.second)]
        assert not reg.reserved_reason('Alt+C', platform)
    page = _page(duration=60_000)
    try:
        assert page.chapter_bar_card.is_expanded()
        assert page.chapter_bar_edit_button.text() == '打开章节向导'
        page.chapter_bar_edit_button.click()
        wizard = page._chapter_wizard
        assert wizard is not None and wizard.isVisible() and wizard.chips[0].isChecked()
        wizard.close()
        app.processEvents()
        assert page._chapter_wizard is None
        # The key's command (what the studio page's table holds for 「打开章节向导」).
        for name in ('_toggle_loop_current', '_jump_current_subtitle_boundary', '_smart_align_current', '_reasr_current',
                     '_fit_timeline', '_clear_range', 'open_project_dialog', 'import_media_dialog', 'export_subtitles',
                     '_open_render_dialog', '_toggle_cue_list', '_toggle_context_panel', '_toggle_fullscreen',
                     '_open_speaker_manager'):
            setattr(page, name, lambda *_a, **_k: None)
        extra_command_callbacks(page)['chapter_wizard']()
        assert page._chapter_wizard is not None and page._chapter_wizard.isVisible()
        page._chapter_wizard.close()
        app.processEvents()
    finally:
        page.deleteLater()
        app.processEvents()


# ---------------------------------------------------------------- 2026-12-14 user report: reference picture → error, 兔白 in a 哆啦A梦 look

LOOK = dict(shape='round', played='#1e90ff', playhead='capsule', track_svg=DRAWN)


def test_wordy_and_fenced_answers_still_give_the_looks():
    """A model that drops the JSON mode (some endpoints do when a picture goes along) writes words around
    its JSON, a fenced block per look, trailing commas or its own list key: every look in it is kept."""
    from twobyteasr.studio import chapter_bar_ai
    one = lambda name: json.dumps(dict(name=name, note='说明', look=LOOK), ensure_ascii=False)
    answers = {
        'words around': '好的，下面是三套设计：\n' + json.dumps({'candidates': [json.loads(one('甲'))]}, ensure_ascii=False)
                        + '\n希望你喜欢 {笑}',
        'block per look': '方案一：\n```json\n' + one('甲') + '\n```\n方案二：\n```json\n' + one('乙') + '\n```\n'
                          '方案三：\n```\n' + one('丙') + '\n```',
        'objects in prose': '第一套 ' + one('甲') + ' 第二套 ' + one('乙') + ' 第三套 ' + one('丙'),
        'trailing commas': '{"candidates": [{"name": "甲", "look": {"shape": "round", "played": "#1e90ff",},},]}',
        'bare list': '[' + one('甲') + ',' + one('乙') + ']',
        'own list key': json.dumps({'designs': [json.loads(one('甲')), json.loads(one('乙'))]}, ensure_ascii=False),
        'named looks': json.dumps({'方案一': json.loads(one('甲')), '方案二': json.loads(one('乙'))}, ensure_ascii=False),
    }
    expected = {'words around': ['甲'], 'block per look': ['甲', '乙', '丙'], 'objects in prose': ['甲', '乙', '丙'],
                'trailing commas': ['甲'], 'bare list': ['甲', '乙'], 'own list key': ['甲', '乙'],
                'named looks': ['甲', '乙']}
    for kind, raw in answers.items():
        found = chapter_bar_ai.parse_designs(raw)
        assert [name for name, _note, _values in found] == expected[kind], kind
        assert found[0][2]['played'] == '#1e90ff' and found[0][2]['shape'] == 'round', kind
    with pytest.raises(chapter_bar_ai.LookDesignError, match='一段话'):
        chapter_bar_ai.parse_designs('抱歉，我没法看这张图。')


def test_the_reference_picture_can_be_the_playhead_and_bunny_only_when_asked(tmp_path, monkeypatch):
    from functools import partial
    from twobyteasr.studio import chapter_bar_ai
    monkeypatch.setattr(chapter_bar_ai, 'design_looks',
                        partial(chapter_bar_ai.design_looks, folder=tmp_path / 'drawn', effort='high'))
    picture = QImage(1200, 900, QImage.Format.Format_ARGB32)
    picture.fill(QColor('#ff8a1e'))
    kept = chapter_bar_ai.reference_of(picture, can_see=False, folder=tmp_path / 'chapter-bar')
    path = kept['path']
    assert path and QImage(path).width() == chapter_bar_ai.PLAYHEAD_SIDE and QImage(path).height() == 384
    assert chapter_bar_ai.reference_of(picture, can_see=False, folder=tmp_path / 'chapter-bar')['path'] == path
    assert len(list((tmp_path / 'chapter-bar').iterdir())) == 1          # the same picture is kept once

    answer = dict(candidates=[
        dict(name='机器人头', note='天蓝胶囊+参考图播放头', look=dict(LOOK, playhead='image', playhead_image='reference')),
        dict(name='铃铛圆珠', note='天蓝圆珠，兔白头像行走', look=dict(LOOK, playhead='image', playhead_image='builtin:bunny')),
        dict(name='细线', note='细线', look=dict(LOOK, playhead='image', playhead_image='C:/evil.png')),
        dict(name='橙块', note='圆角橙灰分段，机器人兔头作播放头', look=dict(LOOK, playhead='image', playhead_image='builtin:bunny'))])
    model = LookModel(answer)
    found = chapter_bar_ai.design_looks('以橙色机器人为主题，用参考图当播放头', reference=kept, provider=model)
    looks = {name: (note, values) for name, note, values in found}
    assert looks['机器人头'][1]['playhead'] == 'image' and looks['机器人头'][1]['playhead_image'] == path
    # 兔白 was not asked for: her face becomes the reference picture, and the note stops talking about her
    assert looks['铃铛圆珠'][1]['playhead_image'] == path and looks['铃铛圆珠'][0] == '天蓝圆珠'
    assert looks['细线'][1]['playhead'] == 'dot' and looks['细线'][1]['playhead_image'] == ''
    assert '橙块' not in looks                                           # at most three candidates
    note = chapter_bar_ai.parse_designs(json.dumps(dict(candidates=answer['candidates'][3:]), ensure_ascii=False),
                                        reference_path=path, bunny_ok=False)[0][1]
    assert note == '圆角橙灰分段'                                        # a live DeepSeek note said 「兔头」
    payload = json.loads(model.messages[1]['content'])
    assert 'reference' in payload['参考图能当播放头']
    assert 'reference' in model.kwargs['json_schema']['properties']['candidates']['items']['properties']['look'][
        'properties']['playhead_image']['enum']
    assert '只回一个 JSON 对象' in model.messages[0]['content'] and '只在用户点名要兔白时用' in model.messages[0]['content']

    # no reference picture: "reference" and an unasked 兔白 both fall back to a dot
    found = chapter_bar_ai.design_looks('哆啦A梦配色', provider=LookModel(answer))
    assert [values['playhead'] for _name, _note, values in found] == ['dot', 'dot', 'dot']
    # asked for 兔白: she stays
    found = chapter_bar_ai.design_looks('兔白在条上走', provider=LookModel(answer))
    assert found[1][2]['playhead_image'] == 'builtin:bunny' and '兔白' in found[1][1]


def test_wizard_still_has_the_same_video_graph_without_reading_caption_history():
    from twobyteasr.exports.video_export import capture_video_graph
    from twobyteasr.projects.project_snapshot import document_snapshot, video_frame_snapshot

    class IndexedState(dict):
        def __getitem__(self, key):
            assert key not in ("caption_timeline", "editor_branch_journal_v1")
            return super().__getitem__(key)

    page = _page()
    project = page.project
    project.studio_state.update(chapter_bar=bar.normalized(dict(enabled=True, chapters=CHAPTERS)),
                                caption_timeline={"instances": {}}, editor_branch_journal_v1={"nodes": []})
    project.generation_metadata["translations"] = {"c1": "line"}
    project.asr_evidence["line"] = {"words": []}
    full = document_snapshot(project)
    expected = capture_video_graph(document_snapshot(project, cues=[]))
    project.studio_state = IndexedState(project.studio_state)
    frame = video_frame_snapshot(project)
    assert capture_video_graph(frame) == expected
    assert not frame.cues and not frame.asr_evidence and "translations" not in frame.generation_metadata
    assert full.cues and full.asr_evidence and full.generation_metadata["translations"]["c1"] == "line"
    frame.studio_state["chapter_bar"]["chapters"].clear()
    assert project.studio_state["chapter_bar"]["chapters"]
    project._studio_state_runtime = SimpleNamespace(_active=object())
    with pytest.raises(RuntimeError):
        video_frame_snapshot(project)
    page.deleteLater()
