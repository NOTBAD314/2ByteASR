"""The 摄像机 card: what it shows for a camera, and that each change is one undo step."""
import pytest

from twobyteasr.studio import space_ui
from twobyteasr.timeline import camera3d, space_commands

from .studio_layers import planted, studio


@pytest.fixture
def page(tmp_path, monkeypatch):
    with studio(tmp_path, monkeypatch) as page:
        yield page


def camera(page, clip_id):
    return space_commands.place(page.project, clip_id)[1]


def stored(page, clip_id):
    return camera3d.cleaned(camera(page, clip_id).effects[camera3d.KEY])


def test_the_card_shows_only_for_a_camera(page):
    card, film = page.camera_card, page.project.video_tracks[0]
    page._video_clip_selected(film.id, film.clips[0].id)
    assert card.card.isHidden()
    made = space_ui.new_camera(page)
    assert made and not card.card.isHidden()
    assert page.layer_cards.layer_card.isHidden()                      # not the 调整图层 card: a camera has its own
    assert card.focal.value() == 50. and card.preset.currentData() == 50. and card.mode.currentData() == 'two_node'
    width, height = page.project.media.width, page.project.media.height
    assert [spin.value() for spin in card.point] == [width/2, height/2, 0.]
    assert card.near.value() == 0. and card.near.text() == '自动'
    page._video_clip_selected(film.id, film.clips[0].id)
    assert card.card.isHidden()


def test_presets_kind_point_and_clipping_are_one_step_each(page):
    card, made = page.camera_card, space_ui.new_camera(page)
    count = page.undo_stack.count()
    card.preset.setCurrentIndex(card.preset.findData(24.))
    card.preset.activated.emit(card.preset.currentIndex())
    assert stored(page, made)['focal_length'] == 24. and card.focal.value() == 24. and page.undo_stack.count() == count+1
    card.focal.setValue(70.)
    card.focal.editingFinished.emit()
    assert stored(page, made)['focal_length'] == 70. and card.preset.currentIndex() == -1          # between the presets
    height = page.project.media.height
    card.point[2].setValue(.5*height)
    card.point[2].editingFinished.emit()
    assert stored(page, made)['point_of_interest'] == pytest.approx([.5, .5, .5])
    card.near.setValue(.1*height)
    card.far.setValue(4*height)
    card.far.editingFinished.emit()
    assert stored(page, made)['near'] == pytest.approx(.1) and stored(page, made)['far'] == pytest.approx(4.)
    card.mode.setCurrentIndex(card.mode.findData('one_node'))
    card.mode.activated.emit(card.mode.currentIndex())
    assert stored(page, made)['mode'] == 'one_node'
    assert not card.point[0].isEnabled() and not card.point_key.isEnabled() and card.focal.isEnabled()
    assert page.undo_stack.count() == count+5
    card.focal.editingFinished.emit()                                    # nothing changed: no step
    assert page.undo_stack.count() == count+5
    for _ in range(5):
        page.undo_stack.undo()
    from PySide6.QtWidgets import QApplication
    QApplication.processEvents()
    assert stored(page, made) == camera3d.cleaned(dict(enabled=True)) and card.focal.value() == 50.
    assert card.point[0].isEnabled()


def test_keys_of_the_focal_length_and_the_point_of_interest(page):
    card, made = page.camera_card, space_ui.new_camera(page)
    count = page.undo_stack.count()
    assert not card.focal_key.isChecked()
    card.focal_key.click()
    assert stored(page, made)['keys'] == {'focal_length': [[0., 50., 'linear']]} and card.focal_key.isChecked()
    page.timeline.playhead_ms = 800                                      # the film is one second long
    card.refresh()
    assert not card.focal_key.isChecked()
    card.focal.setValue(100.)                                            # a keyed value writes a key where the playhead is
    card.focal.editingFinished.emit()
    now = stored(page, made)
    assert now['keys']['focal_length'] == [[0., 50., 'linear'], [800., 100., 'linear']] and now['focal_length'] == 50.
    assert card.focal_key.isChecked()
    page.timeline.playhead_ms = 400
    card.refresh()
    assert card.focal.value() == pytest.approx(75.) and not card.focal_key.isChecked()
    assert camera3d.lens(camera(page, made).effects, 400.)['focal_length'] == pytest.approx(75.)
    card.point_key.click()                                               # the three axes in one step
    assert set(stored(page, made)['keys']) == {'focal_length', 'poi_x', 'poi_y', 'poi_z'} and card.point_key.isChecked()
    assert page.undo_stack.count() == count+3
    card.point_key.click()
    assert set(stored(page, made)['keys']) == {'focal_length'} and not card.point_key.isChecked()
    page.timeline.playhead_ms = 800
    card.refresh()
    card.focal_key.click()
    assert stored(page, made)['keys']['focal_length'] == [[0., 50., 'linear']]


def test_a_locked_track_cannot_be_changed(page):
    card, made = page.camera_card, space_ui.new_camera(page)
    track = space_commands.place(page.project, made)[0]
    track.locked = True
    card.refresh()
    assert not card.focal.isEnabled() and not card.mode.isEnabled() and not card.focal_key.isEnabled()
    planted(page)


def test_edits_at_the_playhead_keep_the_resting_values(page):
    """edit_layer / edit_camera with ``at``: a value that has keys changes its key, the others their base."""
    from twobyteasr.timeline import layer3d
    clip = page.project.video_tracks[0].clips[0].id
    page.undo_stack.push(space_commands.set_layer_3d(page.project, clip, True))
    page.undo_stack.push(space_commands.key_layer(page.project, clip, 'rotation_y', 0., 10.))
    page.undo_stack.push(space_commands.edit_layer(page.project, clip, dict(rotation_y=40., position_z=.25), at=500.))
    value = layer3d.cleaned(space_commands.place(page.project, clip)[1].effects[layer3d.KEY])
    assert value['keys'] == {'rotation_y': [[0., 10., 'linear'], [500., 40., 'linear']]}
    assert value['rotation_y'] == 0. and value['position_z'] == .25
    page.undo_stack.push(space_commands.edit_layer(page.project, clip, dict(rotation_y=5.)))       # no moment: the base
    value = layer3d.cleaned(space_commands.place(page.project, clip)[1].effects[layer3d.KEY])
    assert value['rotation_y'] == 5. and len(value['keys']['rotation_y']) == 2

    made = space_ui.new_camera(page)
    page.undo_stack.push(space_commands.key_camera(page.project, made, 'poi_x', 0., .5))
    page.undo_stack.push(space_commands.edit_camera(page.project, made, dict(point_of_interest=[.7, .6, .1]), at=300.))
    value = stored(page, made)
    assert value['keys'] == {'poi_x': [[0., .5, 'linear'], [300., .7, 'linear']]}
    assert value['point_of_interest'] == [.5, .6, .1]                   # the keyed axis keeps its resting value


def test_leaving_a_box_unchanged_writes_nothing_and_the_numbers_follow_the_playhead(page):
    from PySide6.QtWidgets import QApplication
    card, made = page.camera_card, space_ui.new_camera(page)
    card.focal_key.click()
    page.timeline.playhead_ms = 800
    card.refresh()
    card.focal.setValue(100.)
    card.focal.editingFinished.emit()
    page.timeline.playhead_ms = 400
    card.refresh()
    before, count = stored(page, made), page.undo_stack.count()
    page.timeline.playhead_ms = 600
    for spin in (card.focal, *card.point, card.near, card.far):
        spin.editingFinished.emit()                              # the caret leaves; nothing was typed
        assert page.undo_stack.count() == count and stored(page, made) == before
    card.focal_key.click()                                       # the key takes the value of now, not the one still shown
    assert [key[:2] for key in stored(page, made)['keys']['focal_length']] == [[0., 50.], [600., pytest.approx(87.5)], [800., 100.]]
    page.undo_stack.undo()
    QApplication.processEvents()
    page.timeline.playhead_ms = 200
    card.card.isVisible = lambda: True
    card.follow()
    assert card.focal.value() == pytest.approx(62.5)
