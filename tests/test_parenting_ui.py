"""The 「父级」 card: choose, pick with the whip, follow a tracked object, new control layer, one undo step each."""
import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from twobyteasr.caption_style import caption_parents
from twobyteasr.projects.studio_project import StudioCue
from twobyteasr.timeline import parenting

from .studio_layers import planted, add_adjustment, select, studio
from .test_caption_parents import pose
from .test_parenting import corners, find, mask, same
from .test_w2e_object_mask_and_tracking import await_gui


@pytest.fixture
def page(tmp_path, monkeypatch):
    with studio(tmp_path, monkeypatch, cues=[StudioCue('cue', 0, 900, '跟随父级')]) as page:
        yield page


def film(page):
    return page.project.video_tracks[0].clips[0]


def tracked(page, identity='m'):
    clip = film(page)
    clip.effects = dict(clip.effects, object_masks=[mask([(0, (.1, .4, .3, .6)), (400, (.5, .5, .7, .7))], identity)])


def entries(page):
    """{label: action} of the card's menu, as the user would open it."""
    from PySide6.QtWidgets import QMenu
    menu = QMenu()
    page.parent_card.fill(menu)
    page._menu_for_test = menu
    return {action.text(): action for action in menu.actions() if action.text()}


def choose(page, label):
    found = [action for text, action in entries(page).items() if label in text]
    assert len(found) == 1, list(entries(page))
    found[0].trigger()


def test_a_clip_gets_a_parent_from_the_list_and_loses_it_again(page):
    lane, parent = add_adjustment(page)
    _track, child = add_adjustment(page)
    card = page.parent_card
    assert card.card.isVisibleTo(page) and card.chip.text() == '无'
    place = corners(page.project, child.id)
    count = page.undo_stack.count()
    choose(page, lane.name)
    assert find(page.project, child.id).effects[parenting.KEY]['clip_id'] == parent.id
    assert page.undo_stack.count() == count+1 and same(corners(page.project, child.id), place)
    assert lane.name in card.chip.text()
    page._video_transform_committed(lane.id, parent.id, dict(position_x=.7, position_y=.5, scale_x=.5, scale_y=.5, rotation=20.))
    place = corners(page.project, child.id)
    choose(page, '无')
    assert parenting.KEY not in find(page.project, child.id).effects
    assert same(corners(page.project, child.id), place) and card.chip.text() == '无'
    page.undo_stack.undo()
    assert lane.name in card.chip.text()


def test_the_list_leaves_out_the_layer_itself_and_everything_below_it(page):
    lane, parent = add_adjustment(page)
    other, child = add_adjustment(page)
    choose(page, lane.name)
    select(page, lane, find(page.project, parent.id))
    labels = list(entries(page))
    assert not any(lane.name in label or other.name in label for label in labels), labels


def test_parent_summary_never_materializes_transform_targets(page, monkeypatch):
    page.timeline.selected_video_clip_id = ''
    page.select_cue('cue')
    monkeypatch.setattr(page.caption_transform_panel, 'targets', lambda: pytest.fail('materialized cues'))
    assert page.parent_card.target() == ('caption', ['cue'])
    page.parent_card.refresh()


def test_parent_summary_mixed_and_translated_rows(page):
    clip = film(page)
    family = page._layer_family()
    ref = family.reference(clip.id, 0, caption_parents.canvas_aspect(page.project))
    page.project.studio_state['caption_timeline'] = {'instances': {'cue': {'parentRef': ref}}}
    first, mixed = page.parent_card._ref(family, 'caption', ['cue#tr', 'other'])
    assert first['clip_id'] == clip.id and mixed
    assert page.parent_card._ref(family, 'caption', ['other', 'cue']) == (None, True)
    assert page.parent_card._ref(family, 'caption', ['cue', 'cue#tr']) == (first, False)


def test_captions_use_the_same_card(page):
    lane, parent = add_adjustment(page)
    page.timeline.selected_video_track_id = page.timeline.selected_video_clip_id = ''
    page.select_cue('cue')
    page._refresh_video_transform_panel()
    card = page.parent_card
    assert card.card.isVisibleTo(page)
    choose(page, lane.name)
    assert caption_parents.ref_of(page.project, 'cue')['clip_id'] == parent.id
    assert lane.name in card.chip.text()
    page.undo_stack.undo()
    assert caption_parents.ref_of(page.project, 'cue') is None
    await_gui(lambda: card.chip.text() == '无', card.chip.text, seconds=2)     # the panels follow in the next turns


def test_an_object_mask_can_be_followed(page):
    tracked(page)
    _track, child = add_adjustment(page)
    assert page.parent_card.sized.isHidden()
    choose(page, '蒙版 1')
    ref = find(page.project, child.id).effects[parenting.KEY]
    assert (ref['kind'], ref['mask_id'], ref['follow_size']) == ('mask_anchor', 'm', True)
    assert not page.parent_card.sized.isHidden() and page.parent_card.sized.isChecked()
    place = corners(page.project, child.id)
    page.parent_card.sized.click()
    assert find(page.project, child.id).effects[parenting.KEY]['follow_size'] is False
    assert same(corners(page.project, child.id), place)
    planted(page)


def test_without_masks_the_entry_starts_the_mask_tool(page, monkeypatch):
    add_adjustment(page)
    started = []
    monkeypatch.setattr(page, '_set_timeline_tool', started.append)
    choose(page, '框选要跟随的对象')
    assert started == ['object_mask']


def test_a_new_control_layer_is_made_and_bound_in_one_step(page):
    from twobyteasr.playback import adjustment_transform
    page.timeline.selected_video_track_id = page.timeline.selected_video_clip_id = ''
    page.select_cue('cue')
    page._refresh_video_transform_panel()
    words, count, tracks = pose(page.project, 0, 'cue'), page.undo_stack.count(), len(page.project.video_tracks)
    page.parent_card.control.click()
    ref = caption_parents.ref_of(page.project, 'cue')
    layer = find(page.project, ref['clip_id'])
    assert adjustment_transform.is_control(layer.effects)
    assert (layer.timeline_in_ms, layer.timeline_out_ms) == (0, 900)
    assert pose(page.project, 0, 'cue') == pytest.approx(words)
    assert page.undo_stack.count() == count+1 and len(page.project.video_tracks) == tracks+1
    page.undo_stack.undo()
    assert caption_parents.ref_of(page.project, 'cue') is None and len(page.project.video_tracks) == tracks


def test_a_locked_layer_keeps_its_parent(page):
    lane, _parent = add_adjustment(page)
    track, child = add_adjustment(page)
    track.locked = True
    page._refresh_video_transform_panel()
    assert not page.parent_card.chip.isEnabled() and not page.parent_card.whip.isEnabled()
    page.parent_card.bind(_parent.id)
    assert parenting.KEY not in find(page.project, child.id).effects
    planted(page)


# ---- the whip

def send(widget, kind, place):
    button = Qt.MouseButton.NoButton if kind is QEvent.Type.MouseMove else Qt.MouseButton.LeftButton
    QApplication.sendEvent(widget, QMouseEvent(kind, QPointF(widget.mapFromGlobal(place)), QPointF(place), button,
                                               Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))


def over_clip(page, track_id, clip):
    timeline = page.timeline
    y = timeline._video_track_rects()[track_id].center().y()
    x = timeline._time_to_x((clip.timeline_in_ms+clip.timeline_out_ms)/2)
    return timeline.mapToGlobal(QPoint(round(x), round(y)))


def whip(page, place, release=True):
    """Press the whip that is on screen (the header's while the card is folded), move, let go."""
    card = page.parent_card
    button = card.whip if card.card.is_expanded() else card.header_whip
    send(button, QEvent.Type.MouseButtonPress, button.mapToGlobal(button.rect().center()))
    send(button, QEvent.Type.MouseMove, place)
    found = button.found
    if release:
        send(button, QEvent.Type.MouseButtonRelease, place)
    return found


def test_the_whip_picks_a_layer_on_the_timeline(page):
    lane, parent = add_adjustment(page)
    _track, child = add_adjustment(page)
    found = whip(page, over_clip(page, lane.id, parent))
    assert (found.clip_id, found.mask_id, found.reason) == (parent.id, '', '')
    assert find(page.project, child.id).effects[parenting.KEY]['clip_id'] == parent.id
    assert page.parent_card.header_whip.line is None


def test_the_whip_refuses_a_layer_that_hangs_on_the_child(page):
    lane, parent = add_adjustment(page)
    other, child = add_adjustment(page)
    choose(page, lane.name)
    select(page, lane, find(page.project, parent.id))
    count = page.undo_stack.count()
    found = whip(page, over_clip(page, other.id, child))
    assert found.reason and page.undo_stack.count() == count


def test_the_whip_picks_the_tracked_object_under_the_pointer_on_the_canvas(page):
    tracked(page)
    _track, child = add_adjustment(page)
    overlay = page.position_overlay
    box = overlay._content_rect()
    place = overlay.mapToGlobal(QPoint(round(box.left()+.2*box.width()), round(box.top()+.5*box.height())))
    found = whip(page, place)
    assert (found.clip_id, found.mask_id) == (film(page).id, 'm')
    assert find(page.project, child.id).effects[parenting.KEY]['mask_id'] == 'm'
    page.undo_stack.undo()
    beside = overlay.mapToGlobal(QPoint(round(box.left()+.8*box.width()), round(box.top()+.2*box.height())))
    found = whip(page, beside, release=False)
    assert (found.clip_id, found.mask_id) == (film(page).id, '')
    QApplication.sendEvent(page.parent_card.header_whip, _escape())
    assert page.parent_card.header_whip.line is None and parenting.KEY not in find(page.project, child.id).effects
    planted(page)


def _escape():
    from PySide6.QtGui import QKeyEvent
    return QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)


def test_the_timeline_menu_offers_the_parents(page):
    from PySide6.QtWidgets import QMenu
    lane, parent = add_adjustment(page)
    _track, child = add_adjustment(page)
    menu = QMenu()
    page.parent_card.add_menu(menu)
    (entry,) = [action for action in menu.actions() if action.menu() is not None]
    entry.menu().aboutToShow.emit()
    next(action for action in entry.menu().actions() if lane.name in action.text()).trigger()
    assert find(page.project, child.id).effects[parenting.KEY]['clip_id'] == parent.id


def test_the_whip_is_not_cut_by_its_header(page):
    add_adjustment(page)
    card = page.parent_card
    whip, header = card.header_whip, card.card.header
    QApplication.processEvents()
    place = whip.geometry().translated(whip.parentWidget().mapTo(header, QPoint(0, 0)))
    assert whip.isVisibleTo(page) and header.rect().contains(place), (header.rect(), place)
    card.card.set_expanded(True)
    assert not whip.isVisibleTo(page) and card.whip.isVisibleTo(page)


def test_a_control_layer_is_called_that_everywhere(page):
    from twobyteasr.studio.studio_video_track import clip_label
    _track, clip = add_adjustment(page)
    assert clip_label(clip, page.project.media_pool) == '调整图层' and '调整图层' in page.video_transform_selection_label.text()
    page.layer_cards.below.click()
    QApplication.processEvents()
    assert clip_label(find(page.project, clip.id), page.project.media_pool) == '控制层'
    assert '控制层' in page.video_transform_selection_label.text()


# ---- draft B of 2026-12-10: the chip, its ×, the tags, the whip's preview, tracking on the card

def test_the_chip_shows_the_parent_and_its_x_lets_go(page):
    lane, parent = add_adjustment(page)
    _track, child = add_adjustment(page)
    card = page.parent_card
    card.card.set_expanded(True)
    assert card.chip.shown.state == 'none' and card.chip.clear.isHidden() and card.hint.isVisibleTo(page)
    assert card.follows.isHidden() and card.pill.text() == '未绑定'
    choose(page, lane.name)
    shown = card.chip.shown
    assert (shown.state, shown.track) == ('clip', lane.name) and lane.name in card.chip.text()
    assert not card.chip.clear.isHidden() and card.follows.isVisibleTo(page) and card.hint.isHidden()
    assert all(card.tags[name].isVisibleTo(page) for name in ('position', 'scale', 'rotation'))
    assert card.tags['centre'].isHidden() and card.sized.isHidden() and card.track_line.isHidden()
    assert card.still.isVisibleTo(page) and card.pill.text() == '跟随中'
    page._video_transform_committed(lane.id, parent.id, dict(position_x=.7, position_y=.5, scale_x=.5, scale_y=.5, rotation=20.))
    place, count = corners(page.project, child.id), page.undo_stack.count()
    card.chip.clear.click()
    assert parenting.KEY not in find(page.project, child.id).effects and page.undo_stack.count() == count+1
    assert same(corners(page.project, child.id), place)
    assert card.chip.shown.state == 'none' and card.chip.clear.isHidden() and card.follows.isHidden()


def test_the_folded_header_shows_the_parent_and_the_open_card_a_pill(page):
    lane, _parent = add_adjustment(page)
    add_adjustment(page)
    card = page.parent_card
    choose(page, lane.name)
    assert not card.card.is_expanded()
    assert card.summary.isVisibleTo(page) and lane.name in card.summary.words() and card.pill.isHidden()
    card.card.set_expanded(True)
    assert card.summary.isHidden() and card.pill.isVisibleTo(page) and card.pill.tone == 'accent'


def test_dragging_the_whip_says_what_letting_go_binds_to(page):
    lane, parent = add_adjustment(page)
    other, child = add_adjustment(page)
    card = page.parent_card
    card.card.set_expanded(True)
    button = card.whip
    send(button, QEvent.Type.MouseButtonPress, button.mapToGlobal(button.rect().center()))
    send(button, QEvent.Type.MouseMove, over_clip(page, lane.id, parent))
    target, reason = card.chip.preview
    assert not reason and target.track == lane.name and card.chip.clear.isHidden()
    assert card.summary.words().startswith('松开就绑定到') and lane.name in card.summary.words()
    send(button, QEvent.Type.MouseMove, over_clip(page, other.id, child))
    assert card.chip.preview[1] == '不能把自己设为父级'
    QApplication.sendEvent(button, _escape())
    assert card.chip.preview is None and card.summary.preview is None and card.chip.shown.state == 'none'
    assert parenting.KEY not in find(page.project, child.id).effects
    send(button, QEvent.Type.MouseButtonPress, button.mapToGlobal(button.rect().center()))
    send(button, QEvent.Type.MouseMove, over_clip(page, lane.id, parent))
    send(button, QEvent.Type.MouseButtonRelease, over_clip(page, lane.id, parent))
    assert card.chip.preview is None and card.chip.shown.state == 'clip' and card.chip.shown.track == lane.name


def test_a_followed_object_shows_how_far_tracking_got(page, monkeypatch):
    from types import SimpleNamespace
    tracked(page)
    _track, child = add_adjustment(page)
    card = page.parent_card
    card.card.set_expanded(True)
    choose(page, '蒙版 1')
    assert card.chip.shown.state == 'mask' and card.chip.shown.tail == '0.4 秒' and card.chip.shown.progress is None
    assert card.tags['centre'].isVisibleTo(page) and card.sized.isVisibleTo(page) and card.track_line.isVisibleTo(page)
    assert not card.tags['position'].isVisibleTo(page) and not card.track_line.state['live']
    controller = page.video.object_masks
    clip = film(page)
    info = dict(tone='run', percent=40, bar=(0, 1000, 0, 400, 400, ()), now='00:00.4', end='00:01.0', left=3.)
    monkeypatch.setattr(controller, 'track_info', lambda: info)
    refreshed = []
    monkeypatch.setattr(card, 'refresh', lambda *args, real=card.refresh: refreshed.append(1) or real(*args))
    controller.tracking = (object(), (id(page.project), 'v1', clip.id, clip.asset_id, ''), SimpleNamespace(id='other'))
    controller.tracking_changed.emit()             # a run on another object: the card stays as it was
    assert card.chip.shown.tail == '0.4 秒' and not refreshed
    controller.tracking = (object(), (id(page.project), 'v1', clip.id, clip.asset_id, ''), SimpleNamespace(id='m'))
    controller.tracking_changed.emit()
    assert (card.chip.shown.tail, card.chip.shown.progress) == ('40%', .4) and card.pill.text() == '追踪中'
    assert card.track_line.state['live'] and '还剩约 3 秒' in card.track_line.state['words']
    info.update(percent=75, bar=(0, 1000, 0, 750, 750, ()))
    controller.tracking_changed.emit()
    assert card.chip.shown.tail == '75%' and card.track_line.state['span'] == (0, 1000, 0, 750)
    assert not refreshed                           # each step repaints the chip and the bar, not the whole card
    controller.abandon_tracking()                  # the real stop: the card reads the saved keys again
    assert card.chip.shown.tail == '0.4 秒' and card.pill.text() == '跟随中' and not card.track_line.state['live']
    assert find(page.project, child.id).effects[parenting.KEY]['mask_id'] == 'm'
    planted(page)


def test_the_list_rows_carry_a_second_line_and_tick_the_current_parent(page):
    from twobyteasr.studio.parenting_ui import ParentAction
    lane, _parent = add_adjustment(page)
    add_adjustment(page)
    rows = entries(page)
    assert rows['无'].current and isinstance(rows['无'], ParentAction) and rows['无'].caption
    choose(page, lane.name)
    rows = entries(page)
    (mine,) = [action for text, action in rows.items() if lane.name in text]
    assert mine.current and mine.caption and not rows['无'].current


def test_several_parents_grey_the_tags_and_say_so(page):
    lane, parent = add_adjustment(page)
    first_track, first = add_adjustment(page)
    choose(page, lane.name)
    second_track, second = add_adjustment(page)
    select(page, second_track, find(page.project, second.id))
    page.timeline.selected_segment_ids = {first.id, second.id}
    card = page.parent_card
    card.card.set_expanded(True)
    card.refresh()
    assert card.chip.shown.state == 'mixed' and card.chip.text() == '多个父级'
    assert card.follows.isHidden() and card.pill.text() == '多个父级' and card.hint.isVisibleTo(page)


def test_the_chip_picture_comes_from_the_caches_only_and_arrives_later(page, monkeypatch):
    from PySide6.QtGui import QImage
    from PySide6.QtTest import QTest
    from twobyteasr.studio import parenting_ui
    add_adjustment(page)
    card = page.parent_card
    caches = [page.timeline._thumbnails]
    pool = getattr(getattr(page, 'media_pool_panel', None), 'assets', None)
    if pool is not None and getattr(pool, 'thumbnails', None) is not None:
        caches.append(pool.thumbnails)
    asked = []
    real_picture, ready = parenting_ui.layer_picture, []
    monkeypatch.setattr(parenting_ui, 'layer_picture', lambda page, clip: ready[0] if ready else real_picture(page, clip))
    for cache in caches:                                   # nothing decoded yet; note how the card asks
        monkeypatch.setattr(cache, 'get', lambda *args, **kwargs: asked.append(kwargs))
    card.bind(film(page).id)
    assert card.chip.shown.picture is None and card.chip.shown.waiting
    assert asked and all(kwargs.get('request_missing') is False for kwargs in asked)
    ready.append(QImage(16, 9, QImage.Format.Format_RGB32))
    page.timeline._thumbnails.updated.emit('decoded')
    QTest.qWait(400)
    assert card.chip.shown.picture is ready[0] and not card.chip.shown.waiting
