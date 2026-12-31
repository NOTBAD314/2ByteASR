"""The 代码片段 card (2026-12-23): change a word without an AI, and never run somebody else's page unasked."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from twobyteasr.exports import code_render
from twobyteasr.playback import code_store as store
from twobyteasr.storage.atomic_files import replace_atomic
from twobyteasr.studio import code_clip_ui as ui, code_trust
from twobyteasr.timeline import code_clips as cc

from . import test_code_clips as made_up
from .studio_layers import opened, planted, save_page, select, studio, write
from .test_code_clips import FIELDS, asset_of, clip_of, machine, push
from .test_w2e_object_mask_and_tracking import await_gui

SOURCE = '<b>card</b><script type="application/json" id="params">{"each":36}</script><script>function frame(t){}</script>'


@pytest.fixture(autouse=True)
def computer(tmp_path, monkeypatch):
    monkeypatch.setattr(code_trust, '_file', lambda: tmp_path / 'allowed.json')
    monkeypatch.setattr(ui, 'WAIT_MS', 0)
    return machine(tmp_path, monkeypatch, 'data')


PAGE = SOURCE.replace('"each":36', '"each":36,"say":"哇","rate":0.6')
MORE = [*FIELDS, dict(key='say', label='哪句话', type='text', max=20), dict(key='rate', label='几倍', type='number', min=0, max=5)]


class Drawer:
    """In place of the browser: a flat film, at once or when ``hold`` is let go; ``wrong`` refuses."""

    def __init__(self):
        import threading
        self.asked, self.wrong, self.go = [], '', threading.Event()
        self.go.set()

    def __call__(self, source, params, *, width, height, fps, duration_ms, folder, cancelled=None, progress=None):
        self.asked.append(params)
        progress(1, 2)
        while not self.go.wait(.01):
            if cancelled():
                raise code_render.Cancelled
        if self.wrong:
            raise code_render.PageFailed(self.wrong)
        record, path = made_up.film(int(params['each']), ms=duration_ms)
        return dict(path=str(path), digest=path.stem, width=width, height=height, fps=str(fps), duration_ms=duration_ms, browser='149', warnings=[])


@pytest.fixture
def drawer(monkeypatch):
    drawer = Drawer()
    monkeypatch.setattr(code_render, 'render', drawer)
    yield drawer
    drawer.go.set()


@pytest.fixture
def page(tmp_path, monkeypatch, drawer):
    with studio(tmp_path, monkeypatch) as page:
        page.code_card._timer.setInterval(0)
        yield page


def put(page, *, ours=True):
    """A card on the timeline, selected."""
    record, path = made_up.film(36)
    record['source'] = store.keep_source(SOURCE)
    if ours:
        code_trust.allow(record['source'], 'made here')
    clip_id = push(page, '放一张图卡', lambda working: cc.place(working, record, path, start_ms=100))
    show(page, clip_id)
    return clip_id


def put_more(page):
    """A card with a word and a small number next to 「平均几抽」."""
    record, path = made_up.film(36)
    record.update(source=store.keep_source(PAGE), params=dict(each=36, say='哇', rate=.6), fields=cc.check_fields(MORE, dict(each=36, say='哇', rate=.6)))
    code_trust.allow(record['source'], 'made here')
    clip_id = push(page, '放一张图卡', lambda working: cc.place(working, record, path, start_ms=100))
    show(page, clip_id)
    return clip_id


def show(page, clip_id):
    track, clip = next((track, clip) for track in page.project.video_tracks for clip in track.clips if clip.id == clip_id)
    select(page, track, clip)


def value(page, clip_id):
    return cc.record_of(page.project, clip_of(page.project, clip_id).asset_id)['params']['each']


def type_in(page, number):
    page.code_card.rows['each'][1].setValue(number)


def test_only_a_code_clip_has_the_card(page):
    card = put(page)
    assert page.code_card.card.isVisibleTo(page) and page.code_card.rows['each'][1].value() == 36
    assert page.code_card.rows['each'][1].text() == '36' and not page.code_card.note.isVisibleTo(page.code_card.card)
    assert '36 抽一个' in page.video_transform_selection_label.text()                 # not the film's long file name
    track = page.project.video_tracks[0]
    select(page, track, track.clips[0])
    assert not page.code_card.card.isVisibleTo(page)
    show(page, card)
    page.undo_stack.undo()
    assert not page.code_card.card.isVisibleTo(page)


def test_a_new_number_is_drawn_and_one_undo_takes_it_back(page, drawer):
    card = put(page)
    steps = page.undo_stack.count()
    type_in(page, 48)
    await_gui(lambda: value(page, card) == 48)
    assert page.undo_stack.count() == steps + 1 and page.undo_stack.undoText() == ui.CHANGED and drawer.asked == [{'each': 48}]
    assert not page.code_card._typed and not page.code_card._jobs
    page.undo_stack.undo()
    assert value(page, card) == 36 and page.code_card.rows['each'][1].value() == 36


def test_while_it_draws_the_old_picture_stays_and_the_last_number_counts(page, drawer):
    card, before = put(page), None
    before = asset_of(page.project, card).canonical_source
    drawer.go.clear()
    type_in(page, 48)
    await_gui(lambda: '正在画' in page.code_card.note.text())
    assert asset_of(page.project, card).canonical_source == before
    type_in(page, 52)
    await_gui(lambda: len(drawer.asked) == 2)
    drawer.go.set()
    await_gui(lambda: value(page, card) == 52)
    assert page.undo_stack.count() == 2


def test_a_drawing_goes_to_its_own_clip_though_another_is_selected(page, drawer):
    first, second = put(page), put(page)
    show(page, first)
    drawer.go.clear()
    type_in(page, 48)
    await_gui(lambda: drawer.asked)
    show(page, second)
    assert page.code_card.rows['each'][1].value() == 36 and '正在画' not in page.code_card.note.text()
    drawer.go.set()
    await_gui(lambda: value(page, first) == 48)
    assert value(page, second) == 36


@pytest.mark.parametrize('meanwhile', ['deleted', 'undone', 'changed'])
def test_a_drawing_that_comes_too_late_is_dropped(page, drawer, meanwhile):
    card = put(page)
    record, path = made_up.film(60)
    if meanwhile == 'undone':
        push(page, '改', lambda working: cc.replace(working, card, dict(record, source=store.keep_source(SOURCE)), path))
    drawer.go.clear()
    type_in(page, 48)
    await_gui(lambda: drawer.asked)
    if meanwhile == 'deleted':
        def remove(working):
            for track in working.video_tracks:
                track.clips[:] = [clip for clip in track.clips if clip.id != card]
            return type('Gone', (), {'id': card})
        push(page, '删', remove)
    elif meanwhile == 'undone':
        page.undo_stack.undo()
    else:
        push(page, '改', lambda working: cc.replace(working, card, record, path))
    steps = page.undo_stack.index()
    drawer.go.set()
    await_gui(lambda: not page.code_card._jobs)
    QApplication.processEvents()
    assert page.undo_stack.index() == steps
    if meanwhile != 'deleted':
        assert value(page, card) == (36 if meanwhile == 'undone' else 60)


def test_a_failure_is_said_and_nothing_changes(page, drawer):
    card = put(page)
    steps = page.undo_stack.count()
    drawer.wrong = '网页报错：oops'
    type_in(page, 48)
    await_gui(lambda: 'oops' in page.code_card.note.text())
    assert page.undo_stack.count() == steps and value(page, card) == 36 and page.code_card.rows['each'][1].value() == 48
    drawer.wrong = ''
    page.code_card.again.click()
    await_gui(lambda: value(page, card) == 48)
    drawer.wrong = 'again'
    type_in(page, 49)
    await_gui(lambda: 'again' in page.code_card.note.text())
    page.code_card.back.click()
    assert page.code_card.rows['each'][1].value() == 48 and not page.code_card.note.isVisibleTo(page.code_card.card)


def test_somebody_elses_page_is_shown_and_not_run_until_allowed(page, drawer, tmp_path, monkeypatch):
    from twobyteasr.projects.studio_project import save_project
    put(page)
    saved = save_page(page, tmp_path / 'one' / 'p.2byteproj')
    shutil.move(tmp_path / 'one', tmp_path / 'two')
    # The first test machine keeps a last-good copy. A second machine
    # needs a separate profile, including its own recovery files.
    first = tmp_path / 'allowed.json'
    original = first.read_bytes()
    second = machine(tmp_path, monkeypatch, 'another') / 'allowed.json'
    monkeypatch.setattr(code_trust, '_file', lambda: second)
    assert not second.exists()
    with opened(tmp_path / 'two' / saved.name, monkeypatch) as other:
        card = next(clip.id for track in other.project.video_tracks for clip in track.clips if cc.record_of(other.project, clip.asset_id))
        show(other, card)
        box = other.code_card
        box._timer.setInterval(0)
        spin = box.rows['each'][1]
        assert not spin.isEnabled() and spin.value() == 36 and '别人的工程' in box.note.text()
        assert box.allow.isVisibleTo(box.card) and not box.source.isVisibleTo(box.card) and Path(asset_of(other.project, card).canonical_source).is_file()
        spin.setValue(48)                                            # even if something gets a value in
        QApplication.processEvents()
        assert drawer.asked == [] and not box._jobs
        box._forget_typed()
        assert 'codeClips' not in json.dumps(json.loads(second.read_text()) if second.exists() else {})
        box.allow.click()
        assert spin.isEnabled() and not box.allow.isVisibleTo(box.card)
        type_in(other, 48)
        await_gui(lambda: value(other, card) == 48)
    assert first.read_bytes() == original


def test_a_project_cannot_allow_itself(page, tmp_path):
    card = put(page, ours=False)
    record = page.project.studio_state[cc.KEY][clip_of(page.project, card).asset_id]
    record.update(allowed=True, trusted=[record['source']])
    page.project.studio_state['code-clips-allowed'] = {'pages': {record['source']: {}}}
    page.code_card._may = (None, False, False)
    page.code_card.refresh()
    assert not page.code_card.rows['each'][1].isEnabled() and not code_trust.allowed(record['source'])
    planted(page)


def test_a_film_that_was_cleaned_up_can_be_drawn_again(page, drawer):
    card = put(page)

    def elsewhere(project):                                          # as after an undo to a film of another computer
        asset = asset_of(project, card)
        asset.canonical_source = str(Path(asset.canonical_source).parent / 'gone' / Path(asset.canonical_source).name)
    write(page, elsewhere)
    page.code_card.refresh()
    assert '不在了' in page.code_card.note.text()
    page.code_card.again.click()
    await_gui(lambda: Path(asset_of(page.project, card).canonical_source).is_file())
    assert value(page, card) == 36


def test_the_page_can_be_changed_in_an_editor(page, drawer, monkeypatch):
    files = []
    monkeypatch.setattr(ui, 'open_in_editor', files.append)
    card = put(page)
    type_in(page, 48)
    await_gui(lambda: value(page, card) == 48)
    page.code_card.source.click()
    path = Path(files[0])
    text = path.read_text('utf-8')
    assert '"each": 48' in text
    temporary = path.with_suffix('.new')
    temporary.write_text(text.replace('card', 'my card').replace('48', '50'), 'utf-8')
    replace_atomic(temporary, path)                                  # as many editors do it
    await_gui(lambda: value(page, card) == 50)
    record = cc.record_of(page.project, clip_of(page.project, card).asset_id)
    assert 'my card' in store.read_source(record['source']) and code_trust.allowed(record['source'])
    assert page.undo_stack.undoText() == ui.SOURCE_CHANGED
    path.write_text(path.read_text('utf-8').replace('50', 'oops'), 'utf-8')
    await_gui(lambda: 'JSON' in page.code_card.note.text())
    assert value(page, card) == 50


def params(page, clip_id):
    return cc.record_of(page.project, clip_of(page.project, clip_id).asset_id)['params']


def edited(page, monkeypatch, card):
    """「改源代码」 pressed: the file the editor got."""
    files = []
    monkeypatch.setattr(ui, 'open_in_editor', files.append)
    page.code_card.source.click()
    return Path(files[-1])


def test_typing_goes_on_while_the_picture_arrives(page, drawer):
    from PySide6.QtTest import QTest
    card = put_more(page)
    _field, edit = page.code_card.rows['say']
    drawer.go.clear()
    QTest.keyClicks(edit, 'ab')
    await_gui(lambda: drawer.asked)
    QTest.keyClicks(edit, 'c')
    drawer.go.set()
    await_gui(lambda: params(page, card)['say'] == '哇abc')
    QApplication.processEvents()
    assert page.code_card.rows['say'][1] is edit                       # the same row, not a new one
    QTest.keyClicks(edit, 'd')
    await_gui(lambda: params(page, card)['say'] == '哇abcd')


def test_a_number_can_be_typed_with_pauses(page):
    from PySide6.QtTest import QTest
    card = put_more(page)
    _field, spin = page.code_card.rows['rate']
    assert spin.text() == '0.6' and spin.singleStep() == .1
    spin.selectAll()
    for letters, want in (('1', 1), ('.', 1), ('2', 1.2), ('5', 1.25)):
        QTest.keyClicks(spin, letters)
        await_gui(lambda: params(page, card)['rate'] == want and not page.code_card._jobs)
    assert spin.text() == '1.25'
    each = page.code_card.rows['each'][1]
    each.stepUp()
    await_gui(lambda: params(page, card)['each'] == 37)
    assert each.text() == '37' and type(params(page, card)['each']) is int


def test_the_persons_own_page_is_never_written_over(page, drawer, monkeypatch):
    card = put(page)
    path = edited(page, monkeypatch, card)
    mine = path.read_text('utf-8').replace('card', 'my long rewritten card')
    drawer.wrong = '网页报错：oops'
    path.write_text(mine, 'utf-8')
    await_gui(lambda: 'oops' in page.code_card.note.text())
    assert page.code_card.source.isVisibleTo(page.code_card.card)
    assert edited(page, monkeypatch, card) == path and path.read_text('utf-8') == mine            # back to where they were
    drawer.wrong = ''
    page.code_card.again.click()                                       # draws what they wrote, not the old page
    await_gui(lambda: 'my long' in store.read_source(cc.record_of(page.project, clip_of(page.project, card).asset_id)['source']))
    drawer.wrong = '网页报错：oops'
    path.write_text(mine.replace('long', 'longer'), 'utf-8')
    await_gui(lambda: 'oops' in page.code_card.note.text())
    page.code_card.back.click()                                        # given up: the old page again, theirs lies beside it
    edited(page, monkeypatch, card)
    assert 'longer' not in path.read_text('utf-8') and 'longer' in path.with_suffix('.last.html').read_text('utf-8')


def test_a_save_in_the_editor_keeps_what_was_changed_in_the_card(page, drawer, monkeypatch):
    card = put(page)
    path = edited(page, monkeypatch, card)
    type_in(page, 48)
    await_gui(lambda: value(page, card) == 48)
    path.write_text(path.read_text('utf-8').replace('card', 'blue card'), 'utf-8')             # it still says 36
    await_gui(lambda: page.undo_stack.undoText() == ui.SOURCE_CHANGED)
    assert value(page, card) == 48
    drawer.wrong = '网页报错：oops'
    path.write_text(path.read_text('utf-8').replace('36', '50'), 'utf-8')
    await_gui(lambda: 'oops' in page.code_card.note.text())
    drawer.wrong = ''
    path.write_text(path.read_text('utf-8').replace('blue', 'green'), 'utf-8')
    await_gui(lambda: value(page, card) == 50)                         # changed there, in the save that failed


def test_the_name_of_the_file_does_not_come_from_the_project(page, monkeypatch):
    card = put(page)
    clip_of(page.project, card).id = r'..\..\..\startup\mine'
    show(page, r'..\..\..\startup\mine')
    path = edited(page, monkeypatch, card)
    assert path.resolve().parent == (store.library() / 'edit').resolve() and path.is_file()


def test_a_label_of_somebody_else_is_text(page):
    from PySide6.QtWidgets import QLabel
    card = put(page)
    held = page.project.studio_state[cc.KEY][clip_of(page.project, card).asset_id]
    held['fields'] = [dict(held['fields'][0], label='<img src="x">')]
    page.code_card.refresh()
    label = next(label for label in page.code_card.card.findChildren(QLabel) if label.text() == '<img src="x">')
    assert label.textFormat() == page.code_card.note.textFormat() == page.code_card.card.summary.textFormat() == Qt.TextFormat.PlainText
    planted(page)


def test_steps_that_were_undone_meanwhile_are_not_lost(page, drawer):
    card = put(page)
    push(page, '挪一下', lambda working: _moved(working, card))
    drawer.go.clear()
    type_in(page, 48)
    await_gui(lambda: drawer.asked)
    page.undo_stack.undo()
    drawer.go.set()
    await_gui(lambda: '还没有放上去' in page.code_card.note.text())
    assert page.undo_stack.canRedo() and value(page, card) == 36 and page.code_card.again.text() == '放上去'
    page.code_card.again.click()
    await_gui(lambda: value(page, card) == 48)
    assert not page.code_card.note.isVisibleTo(page.code_card.card)


def _moved(working, clip_id):
    clip = clip_of(working, clip_id)
    clip.transform.position_x = .3
    return clip


def test_a_track_locked_meanwhile_stays_as_it_is(page, drawer):
    card = put(page)
    track = next(track for track in page.project.video_tracks if any(clip.id == card for clip in track.clips))
    drawer.go.clear()
    type_in(page, 48)
    await_gui(lambda: drawer.asked)
    track.locked = True
    drawer.go.set()
    await_gui(lambda: not page.code_card._jobs)
    assert value(page, card) == 36 and '锁定' in page.code_card.note.text()
    track.locked = False
    page.code_card.refresh()
    page.code_card.again.click()
    await_gui(lambda: value(page, card) == 48)


def test_a_value_typed_in_another_project_is_forgotten(page, drawer):
    import copy
    card = put(page)
    drawer.go.clear()
    type_in(page, 48)
    await_gui(lambda: drawer.asked)
    page.project = copy.deepcopy(page.project)                         # the same film opened again without saving
    show(page, card)
    assert page.code_card.rows['each'][1].value() == 36 and not page.code_card._typed


def test_an_accent_button_in_a_card_can_be_read(page):
    """The card's own grey used to win for the background and the accent's text colour stayed: dark on dark."""
    from PySide6.QtGui import QColor
    from twobyteasr.design.ui_theme import theme_definition
    put(page, ours=False)
    button = page.code_card.allow
    button.resize(button.sizeHint())
    picture = button.grab().toImage()
    spot = picture.pixelColor(picture.width() // 2, picture.height() - 4)
    want = QColor(theme_definition().accent)
    assert max(abs(spot.red() - want.red()), abs(spot.green() - want.green()), abs(spot.blue() - want.blue())) < 6


def test_made_an_ordinary_video_the_card_goes(page):
    card = put(page)
    page.code_card.plain.click()
    assert not page.code_card.card.isVisibleTo(page) and page.undo_stack.undoText() == '变成普通视频'
    page.undo_stack.undo()
    show(page, card)
    assert page.code_card.card.isVisibleTo(page)


def test_a_locked_track_stays_as_it_is(page):
    card = put(page)
    next(track for track in page.project.video_tracks if any(clip.id == card for clip in track.clips)).locked = True
    page.code_card.refresh()
    assert not page.code_card.rows['each'][1].isEnabled() and not page.code_card.plain.isEnabled()
    planted(page)


def test_every_kind_of_field_has_its_row(page, drawer):
    record, path = made_up.film(36)
    params = dict(each=36, say='哇', ink='#ff8800', side='左')
    fields = cc.check_fields([*FIELDS, dict(key='say', label='哪句话', type='text', max=6), dict(key='ink', label='颜色', type='colour'),
                              dict(key='side', label='哪一边', type='choice', choices=['左', '右'])], params)
    record.update(source=store.keep_source(SOURCE), params=params, fields=fields)
    code_trust.allow(record['source'], 'made here')
    card = push(page, '放', lambda working: cc.place(working, record, path, start_ms=0))
    show(page, card)
    rows = {key: control for key, (_field, control) in page.code_card.rows.items()}
    assert rows['say'].text() == '哇' and rows['say'].maxLength() == 6 and rows['ink'].colour == '#ff8800' and rows['side'].currentText() == '左'
    rows['say'].setText('哦哦')
    rows['say'].textEdited.emit('哦哦')
    rows['side'].setCurrentIndex(1)
    rows['side'].activated.emit(1)
    await_gui(lambda: cc.record_of(page.project, clip_of(page.project, card).asset_id)['params'] == {**params, 'say': '哦哦', 'side': '右'})


def test_old_films_are_cleaned_up_and_what_anybody_needs_stays(page, drawer):
    import os
    import time
    from twobyteasr.studio.nested_sequence_ui import schedule_code_cleanup
    card = put(page)
    type_in(page, 48)
    await_gui(lambda: value(page, card) == 48)
    shown, undone = Path(asset_of(page.project, card).canonical_source), made_up.film(36)[1]
    unused, fresh = made_up.film(90)[1], made_up.film(91)[1]
    recovery = store.library().parent / 'autosaves' / 'one.2byteproj'
    recovery.parent.mkdir(parents=True, exist_ok=True)
    recovered = made_up.film(92)[1]
    recovery.write_text(json.dumps(dict(path=str(recovered))), 'utf-8')
    old = time.time() - 40 * 86400
    for path in (shown, undone, unused, recovered):
        os.utime(path, (old, old))
    schedule_code_cleanup(30).join(20)
    assert [path.is_file() for path in (shown, undone, unused, fresh, recovered)] == [True, True, False, True, True]
    assert store.read_source(cc.record_of(page.project, clip_of(page.project, card).asset_id)['source'])
