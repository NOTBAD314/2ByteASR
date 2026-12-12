"""仿制图章 on the picture and on the 「画笔」 card (motion workbench M4): the source point, what a stroke copies, what is said."""
from __future__ import annotations

import numpy as np
import pytest
from PySide6.QtCore import Qt

from tests.layer_parity import SIZE
from tests.paint_page import at, draw, key, mouse, paint_page, pixels, shot, strokes
from tests.text_page import settle
from twobyteasr.playback import content_layer, paint_sources, paint_store as ps
from twobyteasr.timeline import content_paint as cp

ALT = Qt.KeyboardModifier.AltModifier
LINE = [(300. + step * 4, 60. + step * 2) for step in range(12)]


@pytest.fixture(autouse=True)
def kernel(request):
    if not ps.available():
        pytest.skip('this checkout has no paint kernel')
    if not ps.can('clone') and 'older_kernel' not in request.node.name:
        pytest.skip('the engine module is not built, or is one from before clone stamps')
    yield
    paint_sources.forget()


def until(wanted, seconds=15):
    import time
    end = time.monotonic() + seconds
    while time.monotonic() < end and not wanted():
        settle(20)
    assert wanted()


def ready(card):
    until(lambda: card.editor.clone.ready())


def pick(page, card, x, y):
    """Alt+click at a layer point, and the source's picture is there."""
    from PySide6.QtCore import QEvent
    mouse(page, QEvent.Type.MouseButtonPress, at(card, x, y), modifiers=ALT)
    mouse(page, QEvent.Type.MouseButtonRelease, at(card, x, y), modifiers=ALT)
    ready(card)


def source_picture(card):
    """The plain picture of the film at the playhead, in the layer's size."""
    clone = card.editor.clone
    wish = clone._wanted()
    data = paint_sources.frame_pixels(wish['row'], wish['ms'], wish['size'])
    return np.frombuffer(data, np.uint8).reshape(SIZE[1], SIZE[0], 4)


def test_alt_click_sets_the_point_and_a_stroke_copies_from_there(tmp_path, monkeypatch):
    with paint_page(tmp_path, monkeypatch, start='clone') as (page, card):
        clone = card.editor.clone
        assert card.editor.tool == 'clone' and clone.point is None and '选从哪里取' in card.editor.hint()
        draw(page, card, LINE)
        assert not strokes(card)                        # nothing to copy from yet: said, not guessed
        pick(page, card, 100, 80)
        assert clone.point == pytest.approx((100, 80), abs=1) and not strokes(card)
        draw(page, card, LINE)
        done, = strokes(card)
        assert done['tool'] == 'clone' and done['source']['shift_ms'] == 0. and done['source']['rate'] == 1.
        assert done['offset'] == [-200 * 64, 20 * 64]   # whole pixels: what is copied stays sharp
        assert list(card.stored_layer()['doc']['media']) == [cp.follows(done)]
        picture, film = pixels(card), source_picture(card)
        assert picture[70, 320, 3] == 255 and np.array_equal(picture[70, 320], film[90, 120])
        assert page.undo_stack.index() == 1
        page.undo_stack.undo()
        assert not strokes(card) and 'media' not in card.stored_layer()['doc']


def test_aligned_strokes_go_on_and_others_start_again(tmp_path, monkeypatch):
    with paint_page(tmp_path, monkeypatch, start='clone') as (page, card):
        pick(page, card, 100, 80)
        draw(page, card, LINE)
        draw(page, card, [(x - 60, y + 90) for x, y in LINE], start=3000)
        first, second = strokes(card)
        assert first['offset'] == second['offset']
        card.clone_aligned.click()
        assert not card.pen.clone['aligned']
        draw(page, card, LINE, start=6000)
        draw(page, card, [(x - 60, y + 90) for x, y in LINE], start=9000)
        third, fourth = strokes(card)[2:]
        assert third['offset'] == first['offset'] and fourth['offset'] == [-140 * 64, -70 * 64]


def test_a_locked_frame_is_kept_beside_the_strokes(tmp_path, monkeypatch):
    with paint_page(tmp_path, monkeypatch, start='clone') as (page, card):
        page._seek(.2)
        card.clone_time.buttons['locked'].click()
        pick(page, card, 100, 80)
        assert '0.20' in card.clone_note.text() and not card.number_fields['shift'].isVisibleTo(card.card)
        film = source_picture(card)
        page._seek(.6)
        settle(50)
        draw(page, card, LINE)
        done, = strokes(card)
        assert set(done['source']) == {'still'} and 'media' not in card.stored_layer()['doc']
        assert np.array_equal(pixels(card)[70, 320], film[90, 120])


def test_the_time_shift_and_the_moment_of_a_following_stroke(tmp_path, monkeypatch):
    with paint_page(tmp_path, monkeypatch, start='clone') as (page, card):
        page._seek(.4)
        card.changed('shift', -.2, True)
        card.changed('shift', None, False)
        pick(page, card, 100, 80)
        draw(page, card, LINE)
        done, = strokes(card)
        assert done['source']['shift_ms'] == -200. and cp.media_ms(done['source'], 400.) == 200.


def test_a_drawn_layer_can_only_be_locked(tmp_path, monkeypatch):
    from twobyteasr.timeline.media_generators import CreateGeneratorCommand, GeneratorSpec
    with paint_page(tmp_path, monkeypatch, start='clone') as (page, card):
        page.undo_stack.push(CreateGeneratorCommand(page.project, GeneratorSpec('shape', width=SIZE[0], height=SIZE[1], duration_ms=4000), 0, ''))
        clone = card.editor.clone
        card.refresh()
        rows = clone.choices()
        assert len(rows) == 2 and clone.can_follow()
        shape = next(clip for clip, _name in rows if clip.effects.get(cp.KEY))
        clone.choose(shape.id)
        assert clone.locked() and not clone.can_follow() and not card.clone_time.buttons['follow'].isEnabled()
        pick(page, card, 240, 135)
        assert clone.picture[2] and not clone.trouble


def test_the_brush_shows_what_it_would_copy_and_the_cross_follows(tmp_path, monkeypatch):
    with paint_page(tmp_path, monkeypatch, start='clone') as (page, card):
        from PySide6.QtCore import QEvent
        clone, show = card.editor.clone, card.editor.show
        pick(page, card, 100, 80)
        mouse(page, QEvent.Type.MouseMove, at(card, 300, 60), button=Qt.MouseButton.NoButton)
        until(lambda: clone._ghost is not None and clone._ghost.image.pixelColor(300, 60).alpha() == 255)
        settle(40)
        ghost, film = clone._ghost.image, source_picture(card)
        seen, real = ghost.pixelColor(300, 60), film[80, 100]
        assert seen.alpha() == 255 and np.abs(np.array(seen.getRgb()[:3]) - real[2::-1].astype(int)).max() <= 2
        assert ghost.pixelColor(100, 80).alpha() == 255 and ghost.pixelColor(200, 200).alpha() == 0
        shot(page.video_compositor, 'clone-hover')
        card.editor.start('brush')
        assert clone._ghost is None and not show.strokes


def test_keys_size_and_what_the_card_shows(tmp_path, monkeypatch):
    with paint_page(tmp_path, monkeypatch) as (page, card):
        page.show()
        assert card.brush_box.isVisibleTo(card.card) and not card.clone_box.isVisibleTo(card.card)
        key(page, Qt.Key.Key_S)
        assert card.editor.tool == 'clone' and card.clone_box.isVisibleTo(card.card) and not card.brush_box.isVisibleTo(card.card)
        assert not card.swatch.isVisibleTo(card.card) and card.number_fields['hardness'].isVisibleTo(card.card)
        assert card.value('size') == 60.
        key(page, Qt.Key.Key_BracketRight)
        assert card.value('size') > 60. and card.pen.size() < 60.
        card.changed('hardness', 80., True)
        card.changed('hardness', None, False)
        assert card.pen.clone['hardness'] == .8
        pick(page, card, 100, 80)
        draw(page, card, LINE)
        assert strokes(card)[0]['hardness'] == .8 and strokes(card)[0]['size'] == card.value('size')
        shot(card.card, 'clone-card')


def test_a_missing_film_is_said_on_the_card(tmp_path, monkeypatch):
    with paint_page(tmp_path, monkeypatch, start='clone') as (page, card):
        pick(page, card, 100, 80)
        draw(page, card, LINE)
        assert not card.trouble.isVisibleTo(card.card)
        monkeypatch.setattr(paint_sources, 'missing', lambda layer: [r'D:\gone.mp4'])
        card.refresh()
        assert 'gone.mp4' in card.trouble.text()


def test_a_frame_read_later_comes_into_the_picture(tmp_path, monkeypatch):
    with paint_page(tmp_path, monkeypatch, start='clone') as (page, card):
        pick(page, card, 100, 80)
        draw(page, card, LINE)
        paint_sources.forget()                          # as after opening the project
        content_layer.forget()
        paint_sources.watch(card._source_read)
        told = []
        card.sources_read.connect(lambda: told.append(1))
        card.editor.stop()
        page._seek(.4)
        until(lambda: told)
        settle(60)
        pixels(card)
        until(lambda: not paint_sources.stood_in() and pixels(card)[70, 320, 3] == 255)


def test_a_smudge_brush_paints_on_the_layer_and_says_where_it_picks_up(tmp_path, monkeypatch):
    with paint_page(tmp_path, monkeypatch) as (page, card):
        draw(page, card)
        before = pixels(card)
        card.choose_brush('finger')
        assert '只沾这个图层' in card.editor.hint()
        draw(page, card, [(240. + step, 135. + step * 3) for step in range(20)], start=5000, lift=False)
        assert card.editor.stroke.in_place
        card.editor.finish_stroke()
        assert len(strokes(card)) == 2 and ps.smudges(strokes(card)[1]['preset'])
        assert not np.array_equal(pixels(card), before)


def test_an_older_kernel_has_no_clone_tool_and_says_why(tmp_path, monkeypatch):
    monkeypatch.setattr(ps, 'can', lambda feature: False)
    with paint_page(tmp_path, monkeypatch) as (page, card):
        said = []
        monkeypatch.setattr(card, 'say', lambda words, **_values: said.append(words))
        names = [entry[0] for entry in card.editor.tools.column.ENTRIES if entry]
        assert 'clone' not in names and {'brush', 'eraser', 'picker'} <= set(names)
        assert not any(entry.get('smudge') for entry in card.pen.brushes())
        assert not card.editor.start('clone') and card.editor.tool == 'brush' and '仿制图章' in said[0]
        draw(page, card, LINE)
        assert [stroke['tool'] for stroke in strokes(card)] == ['ink']
