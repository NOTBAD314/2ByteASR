"""The right-click menu of a clip and a caption in the real Studio page (2026-12-16): frame holds, copy and paste
attributes, the volume of one clip; and what Looks says when a caption is selected."""
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QApplication, QMenu

from twobyteasr.studio import clip_attributes_ui, frame_hold_menu, looks_studio_dialog
from twobyteasr.timeline.freeze_frame import is_freeze

from .studio_layers import planted, select, studio

MENUS = []                # kept: a menu that is collected takes its entries along
KEY = {'enabled': True, 'color': '#00FF00', 'similarity': .4, 'smoothness': .1, 'spillSuppression': True}


@pytest.fixture(autouse=True)
def _menus_go_before_the_program_ends():
    yield
    MENUS.clear()
    QApplication.clipboard().clear()        # off screen, data left on it ends the process with a crash


def entries(menu):
    found = {}
    for action in menu.actions():
        sub = action.menu()
        if sub is not None:
            MENUS.extend((action, sub))         # PySide deletes the submenu when the action it was asked from goes
            found[action.text().split('    ')[0]] = entries(sub)
        elif action.text():
            found[action.text().split('    ')[0]] = action
    return found


def opened_menu(monkeypatch, show):
    """The menu ``show()`` would pop up, without the blocking loop."""
    from twobyteasr.design import studio_theme
    from twobyteasr.studio import studio_ui, studio_video_flow
    def menu_without_exec(parent=None, **_options):
        menu = QMenu(parent)
        menu.exec = lambda *_args: None
        MENUS.append(menu)
        return menu
    for module in (studio_theme, studio_ui, studio_video_flow):
        if hasattr(module, 'create_studio_menu'):
            monkeypatch.setattr(module, 'create_studio_menu', menu_without_exec)
    show()
    return entries(MENUS[-1])


def clip_menu(page, monkeypatch, track, clip, at_ms=None):
    timeline = page.timeline
    x = timeline._time_to_x(at_ms if at_ms is not None else clip.timeline_in_ms + 10)
    return opened_menu(monkeypatch, lambda: page._show_video_track_menu(track.id, clip.id, timeline.mapToGlobal(QPoint(round(x), 5))))


def two_clips(page):
    from twobyteasr.timeline.studio_clip_edit import push_playhead_edit
    page.timeline.playhead_ms = 500
    push_playhead_edit(page.undo_stack, page.project, 'split', 500, page=page)
    return (first(page), *first(page).clips)


def first(page):
    """The film's track as it is now: an edit may put new records in the project."""
    return page.project.video_tracks[0]


def spans(page):
    return [(clip.timeline_in_ms, clip.timeline_out_ms) for clip in first(page).clips]


def test_freezing_from_the_menu(tmp_path, monkeypatch):
    with studio(tmp_path, monkeypatch) as page:
        page.timeline.playhead_ms = 400
        holds = clip_menu(page, monkeypatch, first(page), first(page).clips[0])['静止帧']
        names = list(holds)
        assert len(names) == 3 and all('播放头' in name for name in names)
        holds[names[0]].trigger()
        assert spans(page) == [(0, 400), (400, 1000)] and page.timeline.playhead_ms == 400
        held = first(page).clips[1]
        assert is_freeze(next(a for a in page.project.media_pool if a.asset_id == held.asset_id))
        assert page.timeline.selected_video_clip_id == held.id
        # the held picture itself has nothing left to hold, and the menu says so
        again = clip_menu(page, monkeypatch, first(page), held)['静止帧']
        assert not any(action.isEnabled() for action in again.values()) and any('静止' in name for name in list(again)[3:])
        page.undo_stack.undo()
        assert spans(page) == [(0, 1000)]
        assert frame_hold_menu.run(page, 'insert', first(page).id, first(page).clips[0].id), (page.save_state.text(), page.timeline.playhead_ms)
        assert spans(page) == [(0, 400), (400, 2400), (2400, 3000)] and page.timeline.playhead_ms == 400
        page.undo_stack.undo()
        assert spans(page) == [(0, 1000)] and page.timeline.playhead_ms == 400


def test_away_from_the_playhead_the_clicked_place_is_held(tmp_path, monkeypatch):
    with studio(tmp_path, monkeypatch) as page:
        page.timeline.playhead_ms = 5000
        sought = []
        monkeypatch.setattr(page, '_seek', lambda seconds, *_a, **_k: sought.append(round(seconds*1000)))
        holds = clip_menu(page, monkeypatch, first(page), first(page).clips[0], 600)['静止帧']
        assert all('点的位置' in name for name in holds)
        list(holds.values())[0].trigger()
        assert sought and abs(sought[0]-600) <= 15 and first(page).clips[1].timeline_in_ms == sought[0]


def test_copy_and_paste_attributes_from_the_menu(tmp_path, monkeypatch):
    with studio(tmp_path, monkeypatch) as page:
        track, one, two = two_clips(page)
        one.effects['chromaKey'], one.transform.opacity = dict(KEY), .5
        menu = clip_menu(page, monkeypatch, track, two)
        assert not menu['粘贴属性…'].isEnabled(), 'nothing was copied yet'
        clip_menu(page, monkeypatch, track, one)['复制'].trigger()
        asked = []

        def answer(dialog):
            asked.append({key: box.isChecked() for key, box in dialog.boxes.items()})
            dialog.boxes['opacity'].setChecked(False)
            return 1
        monkeypatch.setattr(clip_attributes_ui.PasteAttributesDialog, 'exec', answer)
        menu = clip_menu(page, monkeypatch, track, two)
        assert menu['粘贴属性…'].isEnabled()
        menu['粘贴属性…'].trigger()
        assert [key for key, on in asked[0].items() if on] == ['opacity', 'key']
        now = first(page).clips[1]
        assert now.effects['chromaKey'] == KEY and now.transform.opacity == 1.
        page.undo_stack.undo()
        assert not (first(page).clips[1].effects.get('chromaKey') or {}).get('enabled')
        # nothing ticked: there is nothing to paste
        dialog = clip_attributes_ui.PasteAttributesDialog(page, 'clip', page._copied_attributes[1], [two.id])
        for box in dialog.boxes.values():
            box.setChecked(False)
        assert not dialog.paste_button.isEnabled()
        dialog.all_button.click()
        assert dialog.paste_button.isEnabled() and len(dialog.chosen()) == 8
        dialog.deleteLater()
        planted(page)


def test_captions_have_the_same_two_entries(tmp_path, monkeypatch):
    from twobyteasr.caption_style.scoped_style import style_patch_command
    from twobyteasr.caption_style.style_resolution import resolve_cue_visual
    from twobyteasr.projects.studio_project import StudioCue
    with studio(tmp_path, monkeypatch, cues=[StudioCue('a', 0, 300, '一'), StudioCue('b', 400, 800, '二')]) as page:
        page.undo_stack.push(style_patch_command(page.project, ['a'], {'primary_color': '#12AB34'}))
        menu = opened_menu(monkeypatch, lambda: page._show_timeline_menu('a', QPoint(0, 0)))
        menu['复制'].trigger()
        monkeypatch.setattr(clip_attributes_ui.PasteAttributesDialog, 'exec', lambda dialog: 1)
        page.select_cue('b')
        menu = opened_menu(monkeypatch, lambda: page._show_timeline_menu('b', QPoint(0, 0)))
        menu['粘贴属性…'].trigger()
        assert resolve_cue_visual(page.project, page.project.cues[1]).style.primary_color == '#12AB34'
        assert page.project.cues[1].text == '二'


def test_looks_says_which_film_it_opened_when_a_caption_is_selected(tmp_path, monkeypatch):
    """The user: 「我发现 Looks 打不开是因为我选到字幕了而非视频，最好有相应的提醒」."""
    from twobyteasr.timeline.studio_selection import ClipSelection
    with studio(tmp_path, monkeypatch) as page:
        hints = []
        monkeypatch.setattr(page, '_show_studio_hint', lambda text: hints.append(str(text)))
        page.timeline._publish_clip_selection(ClipSelection(set(), set(), {'cue'}, 'original'))
        page.timeline.selected_video_clip_id = ''
        dialog = looks_studio_dialog.open_looks_studio(page)
        assert dialog is not None and '字幕' in hints[-1] and 'film.mkv' in hints[-1]
        assert '字幕' in dialog.status.text()
        dialog.reject()
        page.timeline.playhead_ms = 5_000_000
        assert looks_studio_dialog.open_looks_studio(page) is None and '先点一个视频片段' in hints[-1]
        page.timeline.playhead_ms = 0
        select(page, page.project.video_tracks[0], page.project.video_tracks[0].clips[0])
        hints.clear()
        dialog = looks_studio_dialog.open_looks_studio(page)
        assert dialog is not None and not hints, 'a selected film needs no explanation'
        dialog.reject()


def test_a_right_click_on_a_waveform_chooses_that_clip(tmp_path, monkeypatch):
    from twobyteasr.studio.clip_gain_popup import chosen
    with studio(tmp_path, monkeypatch) as page:
        track, one, two = two_clips(page)
        if not page.project.audio_tracks or not page.project.audio_tracks[0].clips:
            pytest.skip('the test film has no sound')
        lane = page.project.audio_tracks[0]
        select(page, track, one)
        page.timeline._choose_sound_at(lane.id, 700)
        assert page.timeline.clip_selection().video_ids == {two.id}
        assert [sound.start_ms for sound in chosen(page)] == [500]
