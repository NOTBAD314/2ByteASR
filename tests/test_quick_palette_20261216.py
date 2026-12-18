"""万能秒搜 on Ctrl+Space: other editors' names, effects put on what is selected, its place, the closing click."""
import ctypes
import os
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QPushButton, QVBoxLayout, QWidget

from twobyteasr.playback.playback_plan import invalidate_playback_plan
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
from twobyteasr.studio import palette_aliases, palette_effects, palette_key, shortcut_registry as reg
from twobyteasr.studio.palette_match import CaptionIndex, Hit, fold, near, score
from twobyteasr.studio.palette_place import GAP, MARGIN, place
from twobyteasr.studio.quick_command_palette import Catalog, QuickPalette, open_palette, studio_catalog

SCREEN = QRect(0, 0, 1920, 1040)


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture(scope='module')
def workbench(app, tmp_path_factory):
    """One workbench for the whole file: 10 s of video cut in two at 5 s, three captions."""
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    folder = tmp_path_factory.mktemp('palette')
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(reg, 'settings_path', lambda: folder / 'shortcuts.json')
        patch.setenv('TWOBYTEASR_EDITOR_TOOLS_DIR', str(folder / 'editor-tools'))
        page = SubtitleStudioPage()
        patch.setattr(page.video, 'load', lambda *args, **kwargs: None)
        patch.setattr(page.video, 'visual_position', lambda: page.timeline.playhead_ms / 1000)
        patch.setattr(page, '_generate_waveform', lambda *args, **kwargs: None)
        project = SubtitleProject(StudioMedia(str(folder / 'sample.mp4'), duration_ms=10000, width=1280, height=720), cues=[
            StudioCue('cue-1', 1200, 1750, '烟花验收'), StudioCue('cue-2', 3000, 3800, '前面有故障'),
            StudioCue('cue-3', 6000, 6900, '小心史莱姆')])
        page.resize(1400, 900)
        page.open_project(save_project(project, folder / 'palette.2byteproj'))
        page.show(); page.activateWindow(); page.timeline.setFocus(); app.processEvents()
        page.timeline.set_playhead(5000)
        page._command_callbacks['split_at_playhead'](); app.processEvents()
        page.undo_stack.clear()
        yield page
        page.undo_stack.setClean(); page.close_page(); page.close(); page.deleteLater(); app.processEvents()


@pytest.fixture
def page(app, workbench):
    page = workbench
    page.activateWindow(); page.timeline.setFocus(); page.timeline.set_playhead(5000)
    yield page
    if getattr(page, '_quick_palette', None) is not None:
        page._quick_palette.reject()
    while page.undo_stack.canUndo():
        page.undo_stack.undo()
    page.undo_stack.clear()
    page._manual_selection_hold = False
    QTest.qWait(300)                                                # what the closing click still swallows is over


def clips(page):
    return [(track, clip) for track in page.project.video_tracks for clip in sorted(track.clips, key=lambda clip: clip.timeline_in_ms)]


def choose(page, *what):
    """Select like the timeline does: ('clip', 0, 1), ('cut',) or ('caption', 'cue-1')."""
    timeline, rows = page.timeline, clips(page)
    timeline.selected_segment_ids, timeline.selected_video_clip_id, timeline.selected_clip_edge = set(), '', None
    if what[0] == 'clip':
        chosen = [rows[index] for index in what[1:]]
        timeline.selected_video_track_id, timeline.selected_video_clip_id = chosen[0][0].id, chosen[0][1].id
        timeline.selected_segment_ids = {clip.id for _track, clip in chosen}
        timeline.video_clip_selected.emit(chosen[0][0].id, chosen[0][1].id)
    elif what[0] == 'cut':
        timeline.selected_clip_edge = ('video', rows[0][0].id, rows[0][1].id, 'out')
    else:
        page.select_cue(what[1]); page._manual_selection_hold = True
    QApplication.processEvents()


def enter(page, text, *, kind=None):
    """Type in the open search and press Enter on the first result of ``kind``."""
    dialog = page._quick_palette
    dialog.query.setText(text)
    while kind and dialog.hits[dialog.current_index()].kind != kind:
        before = dialog.current_index()
        QTest.keyClick(dialog.query, Qt.Key.Key_Down)
        assert dialog.current_index() != before, [(hit.kind, hit.title) for hit in dialog.hits]
    hit = dialog.hits[dialog.current_index()]
    QTest.keyClick(dialog.query, Qt.Key.Key_Return); QApplication.processEvents()
    return hit


# ------------------------------------------------------------------ names

def test_every_alias_leads_to_something_this_app_has():
    assert palette_aliases.missing() == []
    assert len(palette_aliases.ALIASES) > 150


@pytest.mark.parametrize('typed', ['超级键', '超級鍵', '超级', '超級', 'ultra key', 'Ultrakey', 'UltraKey', 'superkey', 'super key', 'Keylight',
                                   '抠像', '摳像', '绿幕', '綠幕', 'kouxiang', 'lvmu', 'green screen', 'chroma key',
                                   'ultrakye', 'keyligth', '超级建'])
def test_other_editors_names_for_keying_lead_to_the_green_screen(page, typed):
    hits = studio_catalog(page).search(typed)
    assert hits[0].ident == 'place:green_screen', [hit.title for hit in hits]


def test_a_glitch_is_found_as_motion_effect_and_transition_before_captions(page):
    hits = studio_catalog(page).search('故障')
    kinds = [hit.kind for hit in hits]
    assert {'字幕动效', '画面效果', '过渡', '字幕'} <= set(kinds)
    assert kinds.index('字幕') > max(kinds.index(kind) for kind in ('字幕动效', '画面效果', '过渡'))
    assert {'motion:entry:glitch_in', 'transition:impact_glitch'} <= {hit.ident for hit in hits}


def test_slips_find_a_few_and_nonsense_finds_nothing(page):
    catalog = studio_catalog(page)
    assert catalog.search('typewritter')[0].ident == 'motion:entry:typewriter'
    assert len([hit for hit in catalog.search('gausian blur')]) <= 8
    for nonsense in ('zzzzz', 'qwxv', '龘龘龘'):
        assert catalog.search(nonsense) == []


def test_folding_scoring_and_near_words():
    hit = Hit('功能', '绿幕抠像', '', None, ('Ultra Key', '超级键'))
    assert fold('Ultra Key') == fold('ultra-key') == 'ultrakey' and fold('超級鍵') == '超级键'
    assert score('绿幕抠像', hit) == 100 > score('ultrakey', hit) > score('绿幕', hit) > score('键', hit) > 0
    assert score('an', Hit('命令', '关闭', '', None)) == 0          # inside a syllable
    assert near('ul', [hit]) == []                                  # two letters have no room for a slip


def test_ten_thousand_captions_are_searched_in_one_text():
    index = CaptionIndex([(f'c{n}', n * 1000, f'第{n}句 大家 小心史莱姆' if n % 1000 == 7 else f'第{n}句 记得带药水') for n in range(10000)])
    assert [row[0] for row in index.search(fold('史萊姆'))][:2] == ['c7', 'c1007']
    assert [row[0] for row in index.search('shilaimu')][:2] == ['c7', 'c1007']
    assert len(index.search(fold('药水'))) == 20                    # no more than anyone reads
    assert index.search('meiyou') == []


# ------------------------------------------------------------------ applying

def test_a_motion_goes_on_the_selected_caption_and_opens_its_tab(page):
    choose(page, 'caption', 'cue-2')
    dialog = open_palette(page)
    assert dialog.small and dialog.width() < QuickPalette.WIDTH and dialog.count.text() == '1 条字幕'
    assert all(hit.kind == '字幕动效' for hit in dialog.hits)         # before typing: what fits a caption
    index = page.undo_stack.index()
    hit = enter(page, '故障')
    assert hit.kind == '字幕动效' and getattr(page, '_quick_palette', None) is None
    assert page.undo_stack.index() == index + 1
    stage, name = hit.ident.split(':')[1:]
    inspector = page.motion_inspector
    assert inspector.isVisible() and inspector.tabs.currentIndex() == palette_effects.STAGES.index(stage)
    page.undo_stack.undo()
    assert page.undo_stack.index() == index
    page.undo_stack.redo()
    assert palette_effects.recent()[0] == hit.ident


def test_an_effect_goes_on_the_selected_clips_as_one_step(page):
    for chosen in ((0,), (0, 1)):
        choose(page, 'clip', *chosen)
        dialog = open_palette(page)
        assert dialog.small and dialog.count.text() == f'{len(chosen)} 个片段'
        index = page.undo_stack.index()
        hit = enter(page, 'vhs')
        assert hit.ident == 'effect:vhs' and page.undo_stack.index() == index + 1
        stacks = [clip.effects.get('fxStack', []) for _track, clip in clips(page)]
        assert [bool(stack) for stack in stacks] == [number in chosen for number in (0, 1)]
        browser = page.effects_library
        assert browser.isVisible() and browser.target.clip == clips(page)[0][1].id
        assert page.motion_page.isVisible()
        page.undo_stack.undo()
        assert not any(clip.effects.get('fxStack') for _track, clip in clips(page))
    open_palette(page)                                              # used ones come first, before anything is typed
    assert page._quick_palette.hits[0].ident == 'effect:vhs'


def test_a_transition_goes_on_the_selected_cut(page):
    from twobyteasr.timeline.studio_transitions import KEY
    choose(page, 'cut')
    dialog = open_palette(page)
    assert dialog.small and dialog.count.text() == '剪接点' and all(hit.kind == '过渡' for hit in dialog.hits)
    index = page.undo_stack.index()
    hit = enter(page, '故障')
    assert hit.kind == '过渡' and page.undo_stack.index() == index + 1
    row, = page.project.studio_state[KEY]
    assert (row['left_clip_id'], row['right_clip_id']) == tuple(clip.id for _track, clip in clips(page))
    assert row['look']['id'] == hit.ident.partition(':')[2]
    page.undo_stack.undo()
    assert not page.project.studio_state.get(KEY)


def test_what_does_not_fit_says_what_to_select_and_stays_open(page):
    choose(page, 'caption', 'cue-1')
    dialog = open_palette(page)
    index = page.undo_stack.index()
    enter(page, 'vhs', kind='画面效果')
    assert page._quick_palette is dialog and dialog.isVisible() and page.undo_stack.index() == index
    assert '先在时间轴上选中视频片段' in dialog.details.text() and dialog.details.isVisible()
    dialog.reject()
    choose(page, 'clip', 0)
    page.timeline.set_playhead(1000)
    dialog = open_palette(page)
    enter(page, '溶解', kind='过渡')
    assert dialog.isVisible() and '剪接点' in dialog.details.text()


def test_without_a_selection_the_whole_search_opens(page):
    page._manual_selection_hold = False                             # the playhead selects captions on its own
    page.timeline.selected_segment_ids, page.timeline.selected_video_clip_id = set(), ''
    dialog = open_palette(page)
    assert not dialog.small and dialog.footer.isVisible()
    assert open_palette(page) is None and page._quick_palette is None   # asked for again: it closes


@pytest.mark.parametrize('selected', [True, False])
def test_the_green_screen_hit_opens_its_card(page, selected):
    said = []
    if selected:
        choose(page, 'clip', 1)
    else:                                                           # a caption: the film at the playhead is taken, and said
        choose(page, 'caption', 'cue-1')
        for asset in page.project.media_pool:
            asset.offline = False                                   # there is no such file; nothing here reads it
        invalidate_playback_plan(page.project, 'test')
        page._show_studio_hint = lambda text, *_rest: said.append(text)
    try:
        open_palette(page)
        enter(page, '超级键')
    finally:
        page.__dict__.pop('_show_studio_hint', None)
    assert page.video_chroma_card.isVisible() and page.video_chroma_card.is_expanded(), (said, page.timeline.selected_video_clip_id)
    assert page.timeline.selected_video_clip_id == clips(page)[1][1].id
    assert bool(said) != selected and all('播放头处' in text for text in said)


def test_beside_a_clip_its_effects_come_before_a_motion_of_the_same_name(page):
    choose(page, 'clip', 0)
    hits = open_palette(page).catalog.search('故障')
    assert [hit.kind for hit in hits[:2]] == ['画面效果'] * 2 and '故障' in hits[0].title
    assert {'字幕动效', '过渡'} <= {hit.kind for hit in hits}
    for typed, ident in (('调色', 'page:color'), ('超级键', 'place:green_screen'), ('导出视频', 'export_video')):
        assert page._quick_palette.catalog.search(typed)[0].ident.endswith(ident), typed


# ------------------------------------------------------------------ the key

def test_the_key_moves_once_and_the_users_own_stays():
    for stored, key in (({}, 'Ctrl+Space'), ({'quick_palette': 'Ctrl+P'}, 'Ctrl+Space'), ({'quick_palette': 'Alt+X'}, 'Alt+X'),
                        ({'quick_palette': ''}, ''), ({'quick_palette': 'Ctrl+P', reg.CTRL_SPACE_MIGRATION: '1'}, 'Ctrl+P'),
                        ({'quick_palette': 'Ctrl+P', 'add_marker': 'Ctrl+Space'}, 'Ctrl+P')):
        values, _unbound = reg.load_values(stored, 'win32')
        assert values['quick_palette'] == key, stored
        assert values['home.search'] == 'Ctrl+P'
    assert reg.load_values({'quick_palette': 'Ctrl+P'}, 'darwin')[0]['quick_palette'] == 'Ctrl+P'
    assert reg.reserved_reason('Ctrl+Space', 'darwin') and not reg.reserved_reason('Ctrl+Space', 'win32')


def test_saving_marks_the_move_as_done(tmp_path, monkeypatch):
    monkeypatch.setattr(reg, 'settings_path', lambda: tmp_path / 'keys.json')
    reg.save_values(dict(reg.platform_defaults('win32'), quick_palette='Ctrl+P'))
    assert reg.load_values(reg.read_stored(), 'win32')[0]['quick_palette'] == 'Ctrl+P'


@pytest.mark.skipif(os.name != 'nt', reason='Win32 message ABI')
def test_the_key_is_heard_when_the_input_method_took_it(monkeypatch):
    from twobyteasr.studio.studio_shortcuts import _StudioNativeKeyFilter, _WindowsMessage
    sent = []
    page = SimpleNamespace(isVisible=lambda: True, _editing_has_focus=lambda: False, window=lambda: SimpleNamespace(winId=lambda: 123),
                           palette_key=SimpleNamespace(pressed=lambda: sent.append('hotkey')),
                           _dispatch_shortcut_key=lambda value, **_how: sent.append(value) or True)
    held = {0x11}
    real = {'key': 0}
    monkeypatch.setattr(ctypes, 'windll', SimpleNamespace(
        user32=SimpleNamespace(IsChild=lambda *args: True, GetKeyState=lambda key: 0x8000 if key in held else 0),
        imm32=SimpleNamespace(ImmGetVirtualKey=lambda hwnd: real['key'])))
    keys = _StudioNativeKeyFilter(page)

    def press(key, scan, message=0x0100):
        msg = _WindowsMessage(hwnd=123, message=message, wParam=key, lParam=1 | scan << 16)
        return keys.nativeEventFilter(b'windows_generic_MSG', ctypes.addressof(msg))
    assert press(0x20, 0x39) == (True, 0) and sent == ['Ctrl+Space']             # no input method
    assert press(0xE5, 0x39) == (True, 0) and sent == ['Ctrl+Space'] * 2         # it took the key: the scan code says space
    real['key'] = 0x20
    assert press(0xE5, 0) == (True, 0) and sent == ['Ctrl+Space'] * 3            # no scan code: the input method says space
    real['key'] = 0x41
    assert press(0xE5, 0x1E) == (False, 0)                                       # Ctrl+A is not ours to guess
    held.clear()
    assert press(0xE5, 0x39) == (False, 0) and len(sent) == 3                    # the space that picks a word
    assert press(palette_key.HOTKEY_ID, 0, palette_key.WM_HOTKEY) == (True, 0) and sent[-1] == 'hotkey'


def test_tests_and_private_desktops_never_take_the_key(page):
    assert not page.palette_key.possible and not page.palette_key.held


# ------------------------------------------------------------------ its place

@pytest.mark.parametrize('area', [SCREEN, QRect(0, 0, 960, 520), QRect(-2560, -300, 2560, 1400), QRect(1920, 200, 1280, 680)])
@pytest.mark.parametrize('size', [(620, 500), (400, 330)])
def test_it_is_whole_on_the_screen_of_the_pointer(area, size):
    room = area.adjusted(MARGIN, MARGIN, -MARGIN, -MARGIN)
    for x in (area.left(), area.center().x(), area.right()):
        for y in (area.top(), area.center().y(), area.bottom()):
            spot = place(QRect(x, y, 1, 1), x, *size, area)
            assert room.contains(spot.rect), (x, y, spot)
            near_edge = spot.rect.bottom() if spot.upward else spot.rect.top()
            # The line to type in is beside the pointer; only a screen too small for both halves pushes it over.
            assert abs(near_edge - y) <= GAP + 2 * MARGIN + 46 or spot.rect.height() >= 220 and area.height() < 600


def test_beside_an_item_it_leaves_the_item_visible():
    for item in (QRect(800, 300, 200, 40), QRect(800, 960, 200, 40), QRect(1700, 980, 200, 40)):
        spot = place(item, item.left(), 400, 330, SCREEN)
        assert not spot.rect.intersects(item) and spot.upward == (item.top() > 700)


def test_at_the_bottom_the_best_match_is_next_to_the_typed_line(app):
    noop = lambda: None
    rows = [Hit('命令', name, '', noop) for name in ('剪切一', '剪切二', '剪切三')]
    down, up = QuickPalette(Catalog(rows)), QuickPalette(Catalog(rows), upward=True)
    for dialog in (down, up):
        dialog.show(); dialog.query.setText('剪切'); app.processEvents()
        assert dialog.hits[dialog.current_index()].title == '剪切一'
    assert down.results.currentRow() == 0 and up.results.currentRow() == up.results.count() - 1
    assert down.query.mapTo(down, QPoint()).y() < down.results.y() and up.query.mapTo(up, QPoint()).y() > up.results.y()
    QTest.keyClick(up.query, Qt.Key.Key_Up)
    assert up.hits[up.current_index()].title == '剪切二'
    down.reject(); up.reject()
    QTest.qWait(300)                                                # the first one closed when the second came to the front


# ------------------------------------------------------------------ a click outside

def press(widget, kind, button=Qt.MouseButton.LeftButton):
    spot = QPointF(5, 5)
    event = QMouseEvent(kind, spot, QPointF(widget.mapToGlobal(spot.toPoint())), button,
                        button if kind == QEvent.Type.MouseButtonPress else Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(widget, event)


def test_a_click_outside_closes_it_and_does_nothing_else(app):
    window = QWidget(); button = QPushButton('切', window); QVBoxLayout(window).addWidget(button)
    clicked = []
    button.clicked.connect(lambda: clicked.append(1))
    window.show(); app.processEvents()
    dialog = QuickPalette(Catalog([Hit('命令', '甲', '', lambda: None)]), window); dialog.show(); app.processEvents()
    press(dialog.query, QEvent.Type.MouseButtonPress); press(dialog.query, QEvent.Type.MouseButtonRelease)
    assert dialog.isVisible()
    press(button, QEvent.Type.MouseButtonPress)
    assert not dialog.isVisible()
    press(button, QEvent.Type.MouseButtonRelease); app.processEvents()
    assert clicked == []
    press(button, QEvent.Type.MouseButtonPress); press(button, QEvent.Type.MouseButtonRelease)
    assert clicked == [1]                                           # the next click is an ordinary one
    window.close()


def test_the_window_losing_the_front_closes_it_and_the_click_that_did_it_is_swallowed(app):
    window = QWidget(); button = QPushButton('切', window); QVBoxLayout(window).addWidget(button)
    clicked = []
    button.clicked.connect(lambda: clicked.append(1))
    window.show(); app.processEvents()
    dialog = QuickPalette(Catalog([Hit('命令', '甲', '', lambda: None)]), window); dialog.show(); app.processEvents()
    QApplication.sendEvent(dialog, QEvent(QEvent.Type.WindowDeactivate))
    assert not dialog.isVisible()
    press(button, QEvent.Type.MouseButtonPress); press(button, QEvent.Type.MouseButtonRelease); app.processEvents()
    assert clicked == []
    dialog.show(); app.processEvents()
    QApplication.sendEvent(dialog, QEvent(QEvent.Type.WindowDeactivate))
    QTest.qWait(400)                                                # another program came to the front; back later
    press(button, QEvent.Type.MouseButtonPress); press(button, QEvent.Type.MouseButtonRelease)
    assert clicked == [1]
    window.close()


def test_the_click_that_closes_it_leaves_the_timeline_alone(page):
    choose(page, 'clip', 0)
    before = (page.timeline.playhead_ms, page.timeline.selected_video_clip_id, page.undo_stack.index())
    open_palette(page)
    timeline = page.timeline
    spot = QPoint(timeline.width() - 60, timeline.height() // 2)
    for kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseMove, QEvent.Type.MouseButtonRelease):
        QApplication.sendEvent(timeline, QMouseEvent(kind, QPointF(spot), QPointF(timeline.mapToGlobal(spot)), Qt.MouseButton.LeftButton,
                                                     Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
    QApplication.processEvents()
    assert getattr(page, '_quick_palette', None) is None
    assert (page.timeline.playhead_ms, page.timeline.selected_video_clip_id, page.undo_stack.index()) == before
