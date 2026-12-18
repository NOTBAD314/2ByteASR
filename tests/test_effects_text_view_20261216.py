"""The 动效 page as text: what is listed, the row that opens in place, putting it on, the search both views share."""
import pytest
from PySide6.QtCore import QEvent, QPoint, QSettings, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from tests.test_quick_palette_20261216 import app, choose, clips, enter, page as _page, workbench  # noqa: F401
from twobyteasr.projects.document_read import read_cues
from twobyteasr.studio import palette_effects
from twobyteasr.studio.effects_list_data import ALL, FAVOURITE, RECENT
from twobyteasr.studio.effects_list_rows import HEAD_HEIGHT, ROW_HEIGHT
from twobyteasr.studio.quick_command_palette import open_palette
from twobyteasr.studio.tool_panel_pages import library_in_front, show_effects_library, show_tool_panel

POP, GLITCH, ZOOM = 'motion:entry:char_pop', 'effect:digital_glitch', 'transition:impact_zoom'


@pytest.fixture
def page(_page):  # noqa: F811
    page = _page
    page.resize(1500, 1200)
    page._show_context_panel_now(True)
    choose(page, 'caption', 'cue-1')
    show_tool_panel(page, 'motion'); page.motion_page.show_segment(0)
    QTest.qWait(40)
    yield page
    page.motion_page.search.clear()
    page.motion_page.show_segment(0)
    if page.motion_page.text_view is not None:
        page.motion_page.text_view._places.clear()
    page.motion_page.set_view('cards')


@pytest.fixture
def view(page):
    page.motion_page.set_view('list')
    QTest.qWait(40)
    view = page.motion_page.text_view
    assert view.isVisible()
    return view


def names(view):
    return [row.name for row in view.list.rows()]


def entry_of(page, cue_id, stage='entry'):
    cue = next(cue for cue in read_cues(page.project) if cue.id == cue_id)
    return dict(page.project.effects.get(cue.effect_id, {}).get(stage, {}))


def looks(page, index):
    from twobyteasr.studio.effects_library_ui import Target, entries
    track, clip = clips(page)[index]
    return entries(page.project, Target(track.id, clip.id))


def click(view, ident, *, double=False):
    item = view.list.item_of(ident)
    view.list.scrollToItem(item)
    point = view.list.visualItemRect(item).topLeft() + QPoint(30, 12)
    QTest.mouseClick(view.list.viewport(), Qt.MouseButton.LeftButton, pos=point)
    if double:
        QTest.mouseDClick(view.list.viewport(), Qt.MouseButton.LeftButton, pos=point)
    QApplication.processEvents()


def drag(slider, steps):
    """What the mouse does to a slider: press, move, let go."""
    slider.setSliderDown(True)
    for position in steps:
        slider.setValue(position)
    slider.setSliderDown(False)


# ------------------------------------------------------------------ what is listed

def test_every_effect_is_one_line_with_a_name_and_a_sentence(view):
    everything = [row for family in ('motion', 'effect', 'transition') for row in view.source.of(family)]
    assert len(everything) == len(view.source.all) > 200
    assert [row.ident for row in everything if not row.name or not row.hint] == []
    tall = [view.list.item(at).sizeHint().height() for at in range(view.list.count())]
    assert set(tall) == {HEAD_HEIGHT, ROW_HEIGHT}
    page = view.page
    assert [label.text() for label in page.motion_page.counts] == [str(len(view.source.of(family)))
                                                                   for family in ('motion', 'effect', 'transition')]


def test_the_kinds_on_the_left_choose_what_is_listed(view):
    keys = [view.places.item(at).data(Qt.ItemDataRole.UserRole) for at in range(view.places.count())]
    keys = [place.key for place in keys if place is not None]
    assert keys[:3] == [FAVOURITE, RECENT, 'entry'] and keys[-3:] == ['loop', 'exit', 'words']
    assert all(row.stage == 'entry' for row in view.list.rows())

    def choose_place(key):
        item = next(view.places.item(at) for at in range(view.places.count())
                    if (place := view.places.item(at).data(Qt.ItemDataRole.UserRole)) is not None and place.key == key)
        QTest.mouseClick(view.places.viewport(), Qt.MouseButton.LeftButton, pos=view.places.visualItemRect(item).center())
        QTest.qWait(20)
    choose_place('loop')
    assert names(view) and all(row.stage == 'loop' for row in view.list.rows())
    inner = next(place.key for place in view.source.places('motion', 'loop') if place.level)
    choose_place(inner)
    assert view.list.rows() == view.source.of('motion', inner)
    view.page.motion_page.show_segment(1)
    assert view.place == ALL and view.list.rows() and all(row.family == 'effect' for row in view.list.rows())
    view.page.motion_page.show_segment(0)
    assert view.place == inner, 'each half remembers where it was'


def test_the_choice_of_view_is_remembered_and_the_stage_is_shared(page):
    host = page.motion_page
    page.motion_inspector.tabs.setCurrentIndex(page.motion_inspector.stages.index('exit'))
    host.set_view('list')
    assert QSettings('2ByteASR', '2ByteASR').value('studio/motion_page/view') == 'list'
    assert {row.stage for row in host.text_view.list.rows()} == {'exit'}
    host.text_view.stand_at('words')
    host.set_view('cards')
    assert QSettings('2ByteASR', '2ByteASR').value('studio/motion_page/view') == 'cards'
    assert page.motion_inspector.stages[page.motion_inspector.tabs.currentIndex()] == 'words'
    page.motion_inspector.tabs.setCurrentIndex(0)


def test_the_captions_targets_move_to_the_foot_and_back(page):
    host, targets = page.motion_page, page.motion_targets
    assert page.motion_panel.isAncestorOf(targets)
    host.set_view('list'); QTest.qWait(20)
    assert host.text_view.isAncestorOf(targets) and targets.isVisible()
    host.show_segment(1)
    assert not targets.isVisible() and host.text_view.bar.isVisible()
    host.set_view('cards'); host.show_segment(0); QTest.qWait(20)
    assert page.motion_panel.isAncestorOf(targets) and targets.isVisible()


# ------------------------------------------------------------------ search

@pytest.mark.parametrize('typed', ['故障', 'guzhang', '色散'])
def test_the_search_covers_all_three_halves(view, typed):
    host = view.page.motion_page
    host.search.setText(typed)
    found = view.list.rows()
    assert {'effect', 'motion'} <= {row.family for row in found} and len(found) < 60
    assert [int(label.text()) for label in host.counts if label.text() != '0'] == [
        count for family in ('motion', 'effect', 'transition') if (count := sum(row.family == family for row in found))]
    host.search.clear()
    assert all(row.stage == 'entry' for row in view.list.rows())


def test_the_sentence_is_searched_and_a_slip_still_finds_something(view):
    host = view.page.motion_page
    row = next(row for row in view.source.all if row.ident == GLITCH)
    host.search.setText(row.hint[:4])
    assert GLITCH in [row.ident for row in view.list.rows()]
    host.search.setText('下雪天的感觉啊啊')
    assert not view.list.isVisible() and view.nothing.isVisible()


def test_the_same_box_filters_the_cards(page):
    host = page.motion_page
    inspector = page.motion_inspector
    everything = [key for (stage, key), card in inspector._cards.items() if stage == 'entry' and not card.isHidden()]
    host.search.setText('淡入')
    shown = [key for (stage, key), card in inspector._cards.items() if stage == 'entry' and not card.isHidden()]
    assert 0 < len(shown) < len(everything)
    host.show_segment(1)
    assert host.library.query.text() == '淡入' and not host.library.find_button.isVisible()
    host.search.setText('故障')
    assert 0 < host.library.cards.count() < 60
    host.search.clear()
    assert host.library.cards.count() == 80


# ------------------------------------------------------------------ the row opens where it is

def test_a_click_opens_the_row_in_place_and_changes_nothing(view):
    before = view.page.undo_stack.index()
    top = view.list.visualItemRect(view.list.item_of('motion:entry:float_up')).top()
    click(view, 'motion:entry:float_up')
    assert view.list.open_ident == 'motion:entry:float_up' and view.card.isVisible()
    box = view.list.visualItemRect(view.list.item_of('motion:entry:float_up'))
    assert box.top() == top and box.height() > 120
    assert box.contains(view.card.geometry())
    assert view.page.undo_stack.index() == before and entry_of(view.page, 'cue-1').get('type', 'none') == 'none'


def test_the_arrow_keys_go_on_and_the_picture_follows(view):
    view.close_row()
    view.page.motion_page.search.setFocus()
    QTest.keyClick(view.page.motion_page.search, Qt.Key.Key_Down)
    rows = view.list.rows()
    assert view.list.open_ident == rows[0].ident
    QTest.keyClick(view.list, Qt.Key.Key_Down)
    assert view.list.open_ident == rows[1].ident and view.card.row == rows[1]
    for key, at in ((Qt.Key.Key_PageDown, 11), (Qt.Key.Key_Up, 10), (Qt.Key.Key_PageUp, 0), (Qt.Key.Key_Up, 0)):
        QTest.keyClick(view.list, key)
        assert view.list.open_ident == rows[at].ident
        box = view.list.visualItemRect(view.list.item_of(rows[at].ident))
        assert view.list.viewport().rect().contains(box.adjusted(0, 2, 0, -2)), 'the open row is in sight'
    QTest.keyClick(view.list, Qt.Key.Key_Escape)
    assert view.list.open_ident == '' and not view.card.isVisible()


def test_the_walking_keys_stay_in_the_list_and_the_others_are_the_workbenchs(view):
    page = view.page
    view.close_row()
    view.enter()
    here = page.selected_cue_id
    for key, name, kept in ((Qt.Key.Key_Down, 'Down', True), (Qt.Key.Key_Return, 'Return', True), (Qt.Key.Key_Escape, 'Esc', True),
                            (Qt.Key.Key_Left, 'Left', False), (Qt.Key.Key_Space, 'Space', False), (Qt.Key.Key_G, 'G', False)):
        event = QKeyEvent(QEvent.Type.ShortcutOverride, key, Qt.KeyboardModifier.NoModifier)
        event.ignore()
        QApplication.sendEvent(view.list, event)
        assert event.isAccepted() is kept and view.list.owns_shortcut(name) is kept, name
    # What Windows hands over before Qt sees it: 'Down' is also 「下一条字幕」.
    assert page._shortcut_lookup['Down'] == 'next_cue'
    assert page._dispatch_shortcut_key('Down') is False and page.selected_cue_id == here
    view.close_row()
    assert not view.list.owns_shortcut('Esc')


def test_opening_twice_at_a_narrow_width_tells_the_sentence_once(view):
    drawer = view.page.context_drawer
    was = drawer.minimumWidth(), drawer.maximumWidth()
    try:
        drawer.setMinimumWidth(0); drawer.setFixedWidth(300); QTest.qWait(40)
        view.page.motion_page.show_segment(1)
        view.open(GLITCH)
        for _again in range(3):
            view.list.refit()
            assert view.list.narrow and view.card.below.isVisible() and view.card.beside.text() == ''
        assert view.card.rect().contains(view.card.button.geometry().translated(view.card.controls.pos()))
        assert not any(label.isVisible() for label in view.page.motion_page.counts)
    finally:
        drawer.setMinimumWidth(was[0]); drawer.setMaximumWidth(was[1])


# ------------------------------------------------------------------ putting it on

def test_a_caption_motion_goes_on_with_its_values_as_one_step(view):
    page = view.page
    view.open(POP)
    strength = view.card.rows[0].widget
    drag(strength, [strength.maximum() // 2, strength.maximum()])
    wanted = view.card.settings()
    before = page.undo_stack.index()
    assert entry_of(page, 'cue-1').get('type', 'none') == 'none', 'the values wait in the card'
    QTest.mouseClick(view.card.button, Qt.MouseButton.LeftButton)
    put = entry_of(page, 'cue-1')
    assert put['type'] == 'char_pop' and put['strength'] == pytest.approx(wanted['strength']) and put['duration'] == wanted['duration']
    assert page.undo_stack.index() == before + 1 and view.card.on and POP in view.list.applied
    page.undo_stack.undo(); QTest.qWait(20)
    assert entry_of(page, 'cue-1').get('type', 'none') == 'none' and not view.card.on


def test_what_is_already_on_changes_live_and_comes_off(view):
    page = view.page
    view.open(POP); view.put()
    before = page.undo_stack.index()
    length = view.card.rows[1].widget
    drag(length, [10, 20, 30])
    assert page.undo_stack.index() == before + 1, 'one drag, one step'
    assert entry_of(page, 'cue-1')['duration'] == view.card.settings()['duration']
    QTest.mouseClick(view.card.button, Qt.MouseButton.LeftButton)
    assert entry_of(page, 'cue-1').get('type', 'none') == 'none' and not view.card.on
    assert page.undo_stack.index() == before + 2


def test_another_captions_motion_is_not_carried_over_while_the_page_is_out_of_sight(page):
    """The controls were still the last caption's when the 动效 page was hidden (found 2026-12-16)."""
    page.motion_inspector.choose('exit', 'fade'); QTest.qWait(40)
    assert entry_of(page, 'cue-1', 'exit').get('type') == 'fade'
    show_tool_panel(page, 'video'); QTest.qWait(20)
    choose(page, 'caption', 'cue-2')
    assert not palette_effects.put(page, POP)
    assert entry_of(page, 'cue-2')['type'] == 'char_pop'
    assert entry_of(page, 'cue-2', 'exit').get('type', 'none') == 'none'


def test_a_look_goes_on_every_selected_clip_and_off_again(view):
    page = view.page
    choose(page, 'clip', 0, 1); show_tool_panel(page, 'motion'); page.motion_page.show_segment(1)
    before = page.undo_stack.index()
    click(view, GLITCH, double=True)
    assert [[entry['id'] for entry in looks(page, index)] for index in (0, 1)] == [['digital_glitch']] * 2
    assert page.undo_stack.index() == before + 1 and view.card.on
    view.take_off()
    assert [looks(page, index) for index in (0, 1)] == [[], []] and page.undo_stack.index() == before + 2


def test_a_transition_goes_on_the_cut_with_its_length(view):
    page = view.page
    choose(page, 'clip', 0); show_tool_panel(page, 'motion'); page.motion_page.show_segment(2)
    view.open(ZOOM)
    length = next(row for row in view.card.rows if row.value.key == 'duration')
    drag(length.widget, [length.widget.maximum() // 2])
    before = page.undo_stack.index()
    QTest.keyClick(view.list, Qt.Key.Key_Return)
    from twobyteasr.studio.effects_library_ui import seam_record
    record = seam_record(page.project, view.cut)
    assert record['look']['id'] == 'impact_zoom' and record['duration_ms'] == length.now and page.undo_stack.index() == before + 1
    view.take_off()
    assert seam_record(page.project, view.cut) is None or not (seam_record(page.project, view.cut).get('look') or {})


def test_nothing_selected_says_so_and_changes_nothing(view):
    page = view.page
    page.motion_page.show_segment(1)
    timeline = page.timeline
    timeline.selected_segment_ids, timeline.selected_video_clip_id = set(), ''
    view.refresh_state()
    assert '先在时间轴上选中' in view.target_label.text()
    before = page.undo_stack.index()
    view.open(GLITCH); view.put()
    assert page.undo_stack.index() == before and not view.card.on


# ------------------------------------------------------------------ favourites, dragging, the other ways in

def test_stars_and_what_was_used_are_listed_apart(view):
    page = view.page
    row = view.source.by_ident[POP]
    try:
        view.list.starred.emit(row); QTest.qWait(20)
        assert [found.ident for found in view.source.of('motion', FAVOURITE)] == [POP]
        view.open(POP); view.put()
        assert view.source.of('motion', RECENT)[0].ident == POP
    finally:
        if view.source.prefs.is_favourite(row.card):
            view.source.prefs.toggle_favourite(row.card)
    page.motion_page.show_segment(0)


def test_captions_clips_and_cuts_take_a_drag(view):
    flag = Qt.ItemFlag.ItemIsDragEnabled
    assert view.list.item_of(POP).flags() & flag
    view.page.motion_page.show_segment(1)
    assert view.list.item_of(GLITCH).flags() & flag


def test_the_quick_search_opens_the_row_it_put_on(view):
    page = view.page
    choose(page, 'clip', 0)
    open_palette(page)
    hit = enter(page, '数码故障', kind='画面效果')
    assert hit.ident == GLITCH and [entry['id'] for entry in looks(page, 0)] == ['digital_glitch']
    assert page.context_drawer.currentWidget() is page.motion_page and view.list.open_ident == GLITCH and view.card.on


def test_the_other_doors_lead_into_the_text_view(view):
    from twobyteasr.studio.effects_library_ui import open_library
    page = view.page
    shown = show_effects_library(page, 'transition')
    assert shown is view and view.family == 'transition' and library_in_front(page)
    assert open_library(page, '故障') is view and view.shown() == len(view.list.rows()) > 3
    assert page.motion_page.library is None or page.motion_page.stack.currentWidget() is view
