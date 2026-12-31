"""3D in the workbench: the new camera entry of the timeline's "+" menu and what the clips are called."""
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from twobyteasr.studio import space_ui
from twobyteasr.studio.studio_video_track import clip_label
from twobyteasr.timeline import camera3d, layer3d, space_commands

from .studio_layers import planted, studio


@pytest.fixture
def page(tmp_path, monkeypatch):
    with studio(tmp_path, monkeypatch) as page:
        yield page


def film(page):
    return page.project.video_tracks[0].clips[0]


def menu_action(page, text):
    button = page.timeline_add_track_button
    menu = button.menu()
    QTest.mouseClick(button, Qt.LeftButton)
    QTest.qWait(60)
    action = next(action for action in menu.actions() if action.text() == text)
    menu.close()
    return action


def test_the_right_click_menu_has_the_3d_switch(page, monkeypatch):
    from PySide6.QtWidgets import QMenu
    track, clip = page.project.video_tracks[0], film(page)
    from twobyteasr.studio import studio_video_flow
    shown = []

    class Shown(QMenu):
        def exec(self, *_args):                 # never block the test
            shown.append(self)
    monkeypatch.setattr(studio_video_flow, 'create_studio_menu', lambda parent=None, **_options: Shown(parent))

    def switch():
        shown.clear()
        page._show_video_track_menu(track.id, film(page).id, page.mapToGlobal(page.rect().center()))
        return next((action for action in shown[-1].actions() if action.text() == '3D 图层'), None)
    action = switch()
    assert action.isCheckable() and not action.isChecked() and action.isEnabled()
    action.trigger()
    assert layer3d.enabled(film(page).effects) and page.undo_stack.undoText() == '转为 3D 图层'
    action = switch()
    assert action.isChecked()
    action.trigger()
    assert not layer3d.enabled(film(page).effects)
    made = space_ui.new_camera(page)
    camera_track = space_commands.place(page.project, made)[0]
    shown.clear()
    page._show_video_track_menu(camera_track.id, made, page.mapToGlobal(page.rect().center()))
    assert all(action.text() != '3D 图层' for action in shown[-1].actions())      # a camera is always in space
    del clip


def test_the_plus_menu_makes_a_camera_over_the_whole_film_in_one_step(page):
    project = page.project
    count, tracks = page.undo_stack.count(), len(project.video_tracks)
    menu_action(page, '新建摄像机').trigger()
    cameras = [(track, clip) for track in project.video_tracks for clip in track.clips if camera3d.enabled(clip.effects)]
    assert len(cameras) == 1 and len(project.video_tracks) == tracks+1
    track, clip = cameras[0]
    assert (clip.timeline_in_ms, clip.timeline_out_ms) == (0, space_ui.sequence_end_ms(project))
    assert page.timeline.selected_video_clip_id == clip.id and page.timeline.selected_video_track_id == track.id
    assert page.undo_stack.count() == count+1 and page.undo_stack.undoText() == '新建摄像机'
    assert clip_label(clip, project.media_pool) == '摄像机 · 50 mm'
    page.undo_stack.undo()
    assert len(project.video_tracks) == tracks


def test_the_3d_switch_of_the_selected_clip_and_its_name_on_the_timeline(page):
    clip = film(page)
    plain = clip_label(clip, page.project.media_pool)
    page._video_clip_selected(page.project.video_tracks[0].id, clip.id)
    assert space_ui.set_layer_3d(page, True)
    assert layer3d.enabled(film(page).effects) and clip_label(film(page), page.project.media_pool) == f'3D · {plain}'
    assert not space_ui.set_layer_3d(page, True)                 # nothing to do: no history entry
    count = page.undo_stack.count()
    assert space_ui.set_layer_3d(page, False) and page.undo_stack.count() == count+1
    assert clip_label(film(page), page.project.media_pool) == plain


def test_a_refused_edit_is_said_on_the_status_line(page):
    page.project.video_tracks[0].locked = True
    count = page.undo_stack.count()
    assert not space_ui.set_layer_3d(page, True, film(page).id)
    assert page.undo_stack.count() == count and '锁定' in page.save_state.text()
    assert not space_ui.push(page, lambda: space_commands.edit_layer(page.project, film(page).id, dict(position_z=1)))
    planted(page)
