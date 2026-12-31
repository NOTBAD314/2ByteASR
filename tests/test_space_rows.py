"""3D in the 变换 card: the switch beside the title and the rows of a 3D layer."""
import pytest

from twobyteasr.studio import space_ui
from twobyteasr.timeline import layer3d, space_commands, space_math

from .studio_layers import planted, studio


@pytest.fixture
def page(tmp_path, monkeypatch):
    with studio(tmp_path, monkeypatch) as page:
        yield page


def film(page):
    return page.project.video_tracks[0].clips[0]


def select(page):
    page._video_clip_selected(page.project.video_tracks[0].id, film(page).id)
    return page.space_rows


def stored(page):
    return layer3d.cleaned(film(page).effects.get(layer3d.KEY))


def typed(box, value):
    box.setValue(value)
    box.editingFinished.emit()


def undone(page):
    """Undo, then let the panels take the history signal the stack posts for the next GUI turn."""
    from PySide6.QtWidgets import QApplication
    page.undo_stack.undo()
    QApplication.processEvents()


def test_euler_angles_round_trip():
    for angles in ((10., 20., 30.), (-170., 45., 3.), (0., -80., 120.), (30., 90., 0.)):
        assert space_math.to_euler(space_math.from_euler(*angles)) == pytest.approx(angles, abs=1e-6)
    assert space_math.to_euler(space_math.NO_TURN) == pytest.approx((0., 0., 0.))


def test_the_switch_sits_by_the_title_and_shows_the_rows(page):
    rows = select(page)
    header = page.video_motion_card.header.layout()
    assert header.indexOf(rows.switch) == header.indexOf(page.video_motion_card.title)+1
    assert not rows.switch.isHidden() and not rows.switch.isChecked() and rows.switch.isEnabled()
    listed = page.video_motion_list
    assert all(listed.rows[name].isHidden() for name in rows.keys)
    assert [row.name for row in listed.order] == ['position', 'position_z', 'scale', 'anchor', 'orientation', 'rotation_x',
                                                 'rotation_y', 'rotation', 'opacity']
    assert listed.rows['opacity'].track.last and not listed.rows['rotation_y'].track.last
    count = page.undo_stack.count()
    assert not listed.rows['rotation'].isHidden()                  # a flat layer: its one 旋转 row
    rows.switch.click()
    assert layer3d.enabled(film(page).effects) and page.undo_stack.count() == count+1
    # 2026-12-10 (user): a 3D layer turns with 方向 alone (X Y Z on one line); X / Y 旋转 and 旋转 hide.
    assert rows.switch.isChecked() and [name for name in rows.keys if not listed.rows[name].isHidden()] == [
        'position_z', 'orientation']
    assert listed.rows['rotation'].isHidden()
    assert listed.rows['orientation'].curve and not listed.rows['position_z'].curve
    rows.switch.click()
    assert not layer3d.enabled(film(page).effects) and all(listed.rows[name].isHidden() for name in rows.keys)
    assert not listed.rows['rotation'].isHidden()


def test_numbers_are_pixels_and_degrees_and_each_change_is_one_step(page):
    rows = select(page)
    rows.switch.click()
    height, count = page.project.media.height, page.undo_stack.count()
    typed(rows.depth, 54.)                                               # pixels of the canvas
    assert stored(page)['position_z'] == pytest.approx(54/height) and page.undo_stack.undoText() == '调整 3D 图层'
    typed(rows.turn_x, 12.5)
    typed(rows.turn_y, -40.)
    assert (stored(page)['rotation_x'], stored(page)['rotation_y']) == (12.5, -40.)
    rows.facing[1].setValue(30.)
    typed(rows.facing[2], 90.)
    assert stored(page)['orientation'] == pytest.approx(list(space_math.from_euler(0., 30., 90.)))
    assert page.undo_stack.count() == count+4
    rows.depth.editingFinished.emit()                                   # nothing changed: no step
    assert page.undo_stack.count() == count+4
    undone(page)
    assert [box.value() for box in rows.facing] == [0., 0., 0.] and rows.turn_y.value() == -40.
    undone(page)
    assert rows.turn_y.value() == 0. and rows.turn_x.value() == 12.5 and rows.depth.value() == 54.


def test_a_dragged_number_is_previewed_before_it_is_written(page, monkeypatch):
    rows = select(page)
    rows.switch.click()
    clip, count = film(page), page.undo_stack.count()
    monkeypatch.setattr(page.video_compositor, 'retransform', lambda layers: True)
    rows.turn_y.setValue(25.)
    assert page._video_effects_preview_overrides[clip.id][layer3d.KEY]['rotation_y'] == 25.
    assert stored(page)['rotation_y'] == 0. and page.undo_stack.count() == count
    rows.turn_y.scrubFinished.emit()
    assert stored(page)['rotation_y'] == 25. and clip.id not in page._video_effects_preview_overrides
    rows.turn_y.setValue(0.)                                             # dragged away and back: nothing to write
    rows.turn_y.setValue(25.)
    rows.turn_y.scrubFinished.emit()
    assert page.undo_stack.count() == count+1 and film(page).id not in page._video_effects_preview_overrides


def test_the_diamond_keys_the_value_and_the_numbers_follow_the_playhead(page):
    rows = select(page)
    rows.switch.click()
    keys = rows.keys['rotation_y']
    keys.refresh(force=True)
    assert keys.diamond.isEnabled() and not keys.diamond.isChecked() and not keys.next.isEnabled()
    keys.toggle()
    assert stored(page)['keys'] == {'rotation_y': [[0., 0., 'linear']]} and keys.diamond.isChecked()
    page.timeline.playhead_ms = 800
    keys.refresh(force=True)
    assert not keys.diamond.isChecked() and keys.prev.isEnabled()
    typed(rows.turn_y, 60.)                                              # a keyed value: a key where the playhead is
    assert stored(page)['keys']['rotation_y'] == [[0., 0., 'linear'], [800., 60., 'linear']] and stored(page)['rotation_y'] == 0.
    page.timeline.playhead_ms = 400
    rows.follow(force=True)
    assert rows.turn_y.value() == pytest.approx(30.)
    lane = page.video_motion_list.rows['rotation_y'].track
    assert lane.times() == [0., 800.] and lane.value_at(400.) == pytest.approx(30.)
    assert page.video_motion_list.rows['orientation'].track.data.points(film(page)) == []
    keys.refresh(force=True)
    seeks = []
    page._seek = lambda seconds, **_options: seeks.append(seconds)
    assert keys.jump(1) and seeks == [pytest.approx(.8)]
    keys.refresh(force=True)
    assert keys.diamond.isChecked()
    keys.toggle()
    assert stored(page)['keys']['rotation_y'] == [[0., 0., 'linear']]


def test_a_camera_shows_the_rows_and_cannot_be_made_flat(page):
    made = space_ui.new_camera(page)
    rows = page.space_rows
    assert rows.switch.isChecked() and not rows.switch.isEnabled()
    assert [name for name in rows.keys if not page.video_motion_list.rows[name].isHidden()] == ['position_z', 'orientation']
    height = page.project.media.height
    assert rows.depth.value() == pytest.approx(round(stored_of(page, made)['position_z']*height))
    typed(rows.turn_y, 15.)
    assert stored_of(page, made)['rotation_y'] == 15.


def stored_of(page, clip_id):
    return layer3d.cleaned(space_commands.place(page.project, clip_id)[1].effects[layer3d.KEY])


def test_a_locked_track_greys_the_rows(page):
    rows = select(page)
    rows.switch.click()
    page.project.video_tracks[0].locked = True
    rows.refresh()
    assert not rows.switch.isEnabled() and not rows.depth.isEnabled() and not rows.facing[0].isEnabled()
    planted(page)


def test_leaving_a_box_unchanged_writes_nothing_wherever_the_playhead_went(page):
    """The caret in a box keeps its number while the film plays on. That number is of an earlier moment, not an edit."""
    rows = select(page)
    rows.switch.click()
    rows.keys['position_z'].refresh(force=True)
    rows.keys['position_z'].toggle()
    page.timeline.playhead_ms = 800
    typed(rows.depth, 500.)
    page.timeline.playhead_ms = 400
    rows.follow(force=True)
    before, count = stored(page), page.undo_stack.count()
    for box in (rows.depth, rows.turn_x, rows.turn_y, *rows.facing):
        page.timeline.playhead_ms = 600
        box.editingFinished.emit()
        assert page.undo_stack.count() == count and stored(page) == before
    typed(rows.turn_x, 20.)                                      # one that is typed is written, and only that one
    assert page.undo_stack.count() == count+1 and stored(page) == dict(before, rotation_x=20.)
