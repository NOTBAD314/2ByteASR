"""2026-12-11 (motion workbench M4): the 「遮罩」 card, the timeline's menu entries and marks.

A real Studio page with a shape layer above the film: taking the layer above in one click, picking from
the list, 形状透明度 / 亮暗, 反过来, 显示遮罩层, taking it off again — each one undo step — and what is
said (and not shown) when a thing cannot apply.
"""
import pytest
from PySide6.QtWidgets import QApplication, QMenu

from tests.studio_layers import planted, add_adjustment, select
from tests.test_shape_pen_editor import shape_page
from twobyteasr.timeline import clip_matte


@pytest.fixture
def page(tmp_path, monkeypatch):
    """The film selected, a star above it."""
    with shape_page(tmp_path, monkeypatch, 'star') as (page, _card):
        select(page, page.project.video_tracks[0], film(page))
        page.undo_stack.clear()
        yield page


def film(page):
    return page.project.video_tracks[0].clips[0]


def star(page):
    return next(clip for track in page.project.video_tracks for clip in track.clips if 'contentLayer' in clip.effects)


def lane(page, clip_id):
    return next(track for track in page.project.video_tracks if any(clip.id == clip_id for clip in track.clips))


def labels(page):
    menu = page._kept_menu = QMenu()
    page.matte_card.fill(menu)
    return [action.text() for action in menu.actions() if action.text()]


def shown(widget):
    return not widget.isHidden()


def test_the_layer_above_becomes_the_matte_in_one_click_and_one_step(page):
    card = page.matte_card
    assert shown(card.card) and shown(card.above) and not any(map(shown, (card.use_segments, card.invert, card.show_source, card.note)))
    card.above.click()
    assert page.undo_stack.count() == 1
    assert clip_matte.use_of(film(page).effects)['source'] == clip_matte.source_of(star(page).effects)['id']
    assert all(map(shown, (card.use_segments, card.invert, card.show_source))) and not shown(card.above)
    assert lane(page, star(page).id).name in card.chip.text() and card.shown.picture is not None
    page.undo_stack.undo()
    assert not clip_matte.any_in(film(page).effects) and not clip_matte.any_in(star(page).effects) and shown(card.above)


def test_every_switch_is_one_step(page):
    card = page.matte_card
    card.bind(star(page).id)
    card.use.setCurrentIndex(1)
    card.use.activated.emit(1)
    assert clip_matte.use_of(film(page).effects)['use'] == 'luma' and page.undo_stack.count() == 2
    card.invert.click()
    assert clip_matte.use_of(film(page).effects)['invert'] and page.undo_stack.count() == 3
    card.show_source.click()
    assert clip_matte.source_of(star(page).effects)['show'] and page.undo_stack.count() == 4
    card.chip.clear.click()
    assert not clip_matte.any_in(film(page).effects) and not clip_matte.any_in(star(page).effects) and page.undo_stack.count() == 5
    for _ in range(5):
        page.undo_stack.undo()
    assert not clip_matte.any_in(film(page).effects) and not card.invert.isChecked()


def test_the_list_names_the_layers_and_ticks_the_one_in_use(page):
    card = page.matte_card
    rows = labels(page)
    assert len(rows) == 2 and lane(page, star(page).id).name in rows[1]         # the heading and the star
    card.bind(star(page).id)
    assert labels(page)[0] == '无'
    assert [action.isChecked() for action in page._kept_menu.actions() if getattr(action, 'picture', None) is not None] == [True]


def test_a_loop_and_a_layer_without_a_picture_are_not_offered(page):
    card = page.matte_card
    card.bind(star(page).id)
    select(page, lane(page, star(page).id), star(page))
    assert not shown(card.card)                                 # only the film overlaps it, and that would go round
    add_adjustment(page)
    select(page, lane(page, star(page).id), star(page))
    assert not shown(card.card)


def test_a_deleted_matte_says_so_and_can_be_taken_off(page):
    card = page.matte_card
    card.bind(star(page).id)
    home = lane(page, star(page).id)
    home.clips = [clip for clip in home.clips if clip.id != star(page).id]
    card.refresh()
    assert shown(card.card) and '删掉' in card.chip.text() and not shown(card.use_segments)
    assert labels(page)[0] == '无'
    card.release()
    assert not clip_matte.any_in(film(page).effects) and not shown(card.card)
    planted(page)


def test_locked_tracks(page):
    card = page.matte_card
    lane(page, star(page).id).locked = True
    assert not card.bind(star(page).id) and '锁定' in page.save_state.text() and not clip_matte.any_in(film(page).effects)
    lane(page, star(page).id).locked = False
    card.bind(star(page).id)
    lane(page, star(page).id).locked = True                     # its mark stays behind and means nothing
    assert card.release() and clip_matte.use_of(film(page).effects) is None
    assert clip_matte.links(page.project.video_tracks) is None
    planted(page)


def test_the_menu_offers_only_what_can_be_done(page):
    card = page.matte_card

    def menu(clip):
        page._kept_menu = made = QMenu()
        card.add_menu(made, clip.id)
        return {action.text(): action for action in made.actions()}
    assert list(menu(film(page))) == ['用上面的图层当遮罩'] and not menu(star(page))
    menu(film(page))['用上面的图层当遮罩'].trigger()
    assert page.undo_stack.count() == 1 and list(menu(film(page))) == ['去掉遮罩']
    menu(film(page))['去掉遮罩'].trigger()
    assert not clip_matte.any_in(film(page).effects)


def test_the_note_is_about_time_only_when_the_matte_is_shorter(page):
    card = page.matte_card
    card.bind(star(page).id)
    assert not shown(card.note)
    star(page).timeline_out_ms = film(page).timeline_in_ms+300
    card.refresh()
    assert shown(card.note) and '不显示' in card.note.text()
    card.change(invert=True)
    assert '整个显示' in card.note.text()
    planted(page)


def test_the_timeline_marks_both_layers(page):
    from functools import cache
    from twobyteasr.studio.studio_video_track import matte_mark
    page.matte_card.bind(star(page).id)
    found = cache(lambda: clip_matte.Links(page.project.video_tracks))
    assert matte_mark(star(page).id, star(page).effects, found) == '遮罩 · '
    assert matte_mark(film(page).id, film(page).effects, found) == '用遮罩 · '
    page.timeline.repaint()
    QApplication.processEvents()
    assert not found.cache_info().currsize or found().serves(star(page).id)
    page.undo_stack.undo()
    assert matte_mark(film(page).id, film(page).effects, None) == ''


def test_the_picture_is_cut_as_soon_as_the_matte_is_set(page):
    page._sync_video_compositor(0)
    layers = page._multitrack_preview_layers(0)
    assert not any(clip_matte.any_in(layer.get('effects')) for layer in layers)
    page.matte_card.bind(star(page).id)
    marks = {layer['clip_id']: layer['effects'] for layer in page._multitrack_preview_layers(0)}
    assert clip_matte.hidden(marks[star(page).id]) and clip_matte.use_of(marks[film(page).id])
