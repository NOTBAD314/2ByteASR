"""S（獨奏）按鈕亮不亮，要和真正聽到的一樣。舊工程把獨奏記在另一份清單裡，按一次就要能關掉。"""
import random
from types import MethodType, SimpleNamespace

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QUndoStack
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu

from tests.studio_layers import opened
from tests.test_a_nest_keeps_every_sound import film
from tests.test_a_nest_sounds_the_same import files, first_lane, heard, listed, with_music
from tests.test_the_sound_of_a_nest_follows_its_picture import everything
from twobyteasr.playback.audio_playback_graph import solo_track_ids, tracks_with_solo
from twobyteasr.playback.playback_plan import playback_plan
from twobyteasr.projects.studio_project import save_project
from twobyteasr.studio.studio_track_header import button_rect
from twobyteasr.studio.studio_video_flow import StudioVideoFlowMixin
from twobyteasr.timeline.studio_media_pool import set_video_track_state


def desk(project):
    """The two methods behind every S button, without the window."""
    page = SimpleNamespace(project=project, undo_stack=QUndoStack())
    for name in ('_video_track_action', '_audio_track_action'):
        setattr(page, name, MethodType(getattr(StudioVideoFlowMixin, name), page))
    return page


def pair_of(project, track_id):
    """The track itself, and the other half of its pair while the two are linked."""
    return next(({group.video_track_id, group.audio_track_id} for group in project.av_track_groups
                 if group.linked and track_id in (group.video_track_id, group.audio_track_id)), {track_id})


def every_track(project):
    return [track.id for track in (*project.video_tracks, *project.audio_tracks)]


# ---------------------------------------------------------------- which S are on

@pytest.mark.parametrize('name', ['picture', 'sound'])
@pytest.mark.parametrize('kept', ['list', 'flag'])
def test_a_linked_pair_has_one_s(name, kept):
    project = with_music(film(1))
    lane = first_lane(project)
    track = {'picture': project.video_tracks[1], 'sound': lane}[name]
    if kept == 'list':
        listed(project, track.id)
    else:
        track.soloed = True
    assert tracks_with_solo(project) == {'V2', lane.id} and files(project) == {'x'}


def test_a_lane_taken_off_its_picture_has_its_own_s():
    project = with_music(film(1))
    lane = first_lane(project)
    next(group for group in project.av_track_groups if group.audio_track_id == lane.id).linked = False
    listed(project, lane.id)
    assert tracks_with_solo(project) == {lane.id}
    project.studio_state['audio_solo_track_ids'] = [lane.id, 'V2']
    desk(project)._video_track_action('V2', 'solo')
    assert tracks_with_solo(project) == {lane.id}, 'the S of the picture track leaves the one of the lane alone'


def test_nothing_is_lit_in_an_ordinary_project():
    assert tracks_with_solo(film(2)) == frozenset()


# ---------------------------------------------------------------- one press

@pytest.mark.parametrize('sounds', [1, 2])
@pytest.mark.parametrize('kept_as', ['V2', 'lane', 'music'])
def test_one_press_ends_the_solo_of_an_old_project(kept_as, sounds):
    project = with_music(film(sounds))
    everywhere = heard(project)
    pressed = {'V2': first_lane(project).id, 'lane': first_lane(project).id, 'music': 'A9'}[kept_as]
    listed(project, 'V2' if kept_as == 'V2' else pressed)
    page, before, alone = desk(project), everything(project), heard(project)
    assert alone != everywhere
    assert playback_plan(project).audio_graph['solo_track_ids']
    page._audio_track_action(pressed, 'solo')
    assert heard(project) == everywhere and not tracks_with_solo(project)
    # What is playing has to hear of it, though no track changed: only the list did.
    assert not playback_plan(project).audio_graph['solo_track_ids']
    page.undo_stack.undo()
    assert everything(project) == before and heard(project) == alone
    assert playback_plan(project).audio_graph['solo_track_ids']
    page.undo_stack.redo()
    assert heard(project) == everywhere and not playback_plan(project).audio_graph['solo_track_ids']
    page._audio_track_action(pressed, 'solo')
    assert heard(project) == alone and not project.studio_state['audio_solo_track_ids']


def test_every_press_changes_the_s_that_was_pressed_and_no_other():
    lit = dark = 0
    for seed in range(60):
        chance = random.Random(seed)
        project = with_music(film(chance.choice((1, 2, 3))))
        tracks = every_track(project)
        for track in (*project.video_tracks, *project.audio_tracks):
            track.soloed = chance.random() < .25
        project.studio_state['audio_solo_track_ids'] = [name for name in tracks if chance.random() < .3]
        for group in project.av_track_groups:
            group.linked = chance.random() > .3
        page = desk(project)
        for _ in range(5):
            name, before, there = chance.choice(tracks), tracks_with_solo(project), everything(project)
            press = page._video_track_action if name.startswith('V') else page._audio_track_action
            press(name, 'solo')
            assert tracks_with_solo(project) == before ^ pair_of(project, name), (seed, name)
            assert bool(solo_track_ids(project)) == bool(tracks_with_solo(project))
            page.undo_stack.undo()
            assert everything(project) == there, (seed, name)
            page.undo_stack.redo()
            lit, dark = lit + (name in before), dark + (name not in before)
    assert lit > 50 and dark > 50


# ---------------------------------------------------------------- in the window

@pytest.fixture
def drawn_buttons(monkeypatch):
    from twobyteasr.studio import timeline_waveform_lanes as lanes
    real, seen = lanes.paint_button, {}

    def paint(painter, palette, kind, action, row, icon, **looks):
        if (kind, action) == ('audio', 'solo'):
            seen[round(row.top())] = looks['solo']
        return real(painter, palette, kind, action, row, icon, **looks)
    monkeypatch.setattr(lanes, 'paint_button', paint)
    return seen


@pytest.mark.parametrize('kept_as', ['V2', 'lane'])
def test_in_the_window(kept_as, tmp_path, monkeypatch, drawn_buttons):
    project = with_music(film(1))
    lane, everywhere = first_lane(project).id, {asset.asset_id for asset in project.media_pool}
    listed(project, 'V2' if kept_as == 'V2' else lane)
    with opened(save_project(project, tmp_path / 'old.2byteproj'), monkeypatch) as page:
        project, timeline = page.project, page.timeline
        lane = first_lane(project).id
        page._video_clip_selected('V2', 'cx')

        def sounding():
            for asset in project.media_pool:
                asset.offline = False            # the files are made up, and the page looks for them in the background
            return files(project)

        def lit():
            """Which lanes show S on; the side panel and the right-click menu have to agree with the timeline."""
            from twobyteasr.design import studio_theme
            from twobyteasr.timeline.studio_track_delete import track_menu
            QApplication.processEvents()
            drawn_buttons.clear()
            timeline.update()
            timeline.grab()
            shown = {name for name, row in timeline._audio_track_rects().items() if drawn_buttons[round(row.top())]}
            menus = []

            class Menu(QMenu):
                def exec(self, *_at):
                    menus.append([action.text() for action in self.actions()])
            with monkeypatch.context() as patch:
                patch.setattr(studio_theme, 'create_studio_menu', lambda parent=None, **_options: Menu(parent))
                for name in timeline._audio_track_rects():
                    track_menu(page, 'audio', name, QPoint(0, 0))
            assert {name for name, texts in zip(timeline._audio_track_rects(), menus) if '取消 Solo' in texts} == shown
            page._refresh_video_transform_panel()
            assert page.video_audio_solo.isChecked() == (lane in shown)
            return shown

        def press():
            spot = button_rect('audio', 'solo', timeline._audio_track_rects()[lane]).center().toPoint()
            QTest.mouseClick(timeline, Qt.MouseButton.LeftButton, pos=spot)

        assert lit() == {lane} and sounding() == {'x'}
        press()
        assert lit() == set() and sounding() == everywhere
        page.undo_stack.undo()
        assert lit() == {lane} and sounding() == {'x'}
        page.video_audio_solo.click()                          # the same button in the side panel
        assert lit() == set() and sounding() == everywhere
        press()
        assert lit() == {lane} and sounding() == {'x'}
        set_video_track_state(project, 'V2', soloed=False)
        assert lit() == set()
