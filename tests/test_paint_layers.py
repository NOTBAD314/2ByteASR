"""What reaches the outputs (motion workbench M3, M3-6): never the onion skin, never a stroke under the pen; and a
paint layer drawn by hand looks the same in all five painters, in a real export and after reopening the project."""
from __future__ import annotations

import traceback

import numpy as np
import pytest
from PySide6.QtGui import QImage, QPainter
from PySide6.QtTest import QTest

from tests.layer_parity import FILM_PAINTERS, SIZE, all_painters, assert_same, clip, graph_of, rgb_of, write_movie, write_picture
from tests.paint_page import LIFT, at, draw, kernel_or_skip, paint_page, pen, settle, shot, strokes, wave
from twobyteasr.playback import content_layer
from twobyteasr.playback import paint_store as ps
from twobyteasr.timeline import content_paint as cp


@pytest.fixture(autouse=True)
def kernel():
    kernel_or_skip()


def graph(tmp_path, layer):
    blank = write_picture(tmp_path / 'clear.png', SIZE, transform=lambda rgba: rgba * 0)
    return graph_of(write_movie(tmp_path / 'plain.mkv'), [clip('film'), clip('drawn', {cp.KEY: layer}, asset_id='clear')], pictures={'clear': blank})


def three_drawings(card):
    """Frame by frame: three cells with a line each, the playhead on the second."""
    card.set_frame_by_frame(True)
    for number, y in enumerate((60., 135., 210.)):
        if number:
            card.sheet_box._new(number - 1)
        draw(card.page, card, [(60., y), (420., y)], start=1000 + number * 3000)
    assert card.go_cell(1)
    settle()


def test_the_onion_skin_is_on_the_editor_and_in_no_output(tmp_path, monkeypatch):
    with paint_page(tmp_path, monkeypatch) as (page, card):
        three_drawings(card)
        layer, ms = card.stored_layer(), card.source_ms()
        card._onion(on=False)
        without = all_painters(graph(tmp_path, layer), ms, FILM_PAINTERS)
        card._onion(on=True, before=1, after=1, opacity=.9)
        skin = card.editor.onion_image(layer, 1.)
        assert skin is not None and skin.pixelColor(240, 60).red() > skin.pixelColor(240, 60).green()     # before: red
        assert skin.pixelColor(240, 210).green() > skin.pixelColor(240, 210).red()                        # after: green
        assert skin.pixelColor(240, 135).alpha() == 0                                                     # cut out under the drawing
        with_skin = all_painters(graph(tmp_path, layer), ms, FILM_PAINTERS)
        assert_same(with_skin, mean=.6)
        for name, picture in with_skin.items():
            assert (picture == without[name]).all(), name
        scene = page.video_compositor
        composed = scene._rendered_frames[0]
        plain = composed.pixelColor(composed.width() // 2, round(composed.height() * 60 / 270))
        film = composed.pixelColor(composed.width() // 2, round(composed.height() * 85 / 270))
        assert abs(plain.red() - film.red()) < 30               # the composed picture has the film there, no red line


def test_the_stroke_under_the_pen_is_in_no_export(tmp_path, monkeypatch):
    with paint_page(tmp_path, monkeypatch) as (page, card):
        draw(page, card)
        layer = card.stored_layer()
        blank = (*SIZE, bytes(SIZE[0] * SIZE[1] * 4)), {}
        before = bytes(content_layer.frame_bytes(blank, {cp.KEY: layer}, 0)[0][2])
        draw(page, card, [(240., 60. + 5 * step) for step in range(31)], step=16, eraser=True, lift=False)
        card.editor.buffer.flush()
        assert content_layer.live is not None
        picture = QImage(*SIZE, QImage.Format.Format_ARGB32)
        picture.fill(0)
        live = content_layer.layer_picture(picture, {cp.KEY: layer}, 0)
        assert bytes(content_layer.frame_bytes(blank, {cp.KEY: layer}, 0)[0][2]) == before        # an export running meanwhile
        assert live.pixelColor(240, 135).alpha() < 255 and bytes(live.constBits()) != before
        first = content_layer.frame_key({cp.KEY: layer}, 0)
        assert first != content_layer.frame_key({cp.KEY: layer}, 0)                          # no cache keeps it
        pen(page, LIFT, at(card, 240, 210), eraser=True)
        assert content_layer.frame_key({cp.KEY: layer}, 0) == content_layer.frame_key({cp.KEY: layer}, 0)


def test_a_drawn_layer_is_the_same_in_every_painter_and_after_reopening(tmp_path, monkeypatch):
    from tests.studio_layers import opened
    from twobyteasr.projects.studio_project_controller import save_project
    with paint_page(tmp_path, monkeypatch) as (page, card):
        draw(page, card)
        card.choose_brush('pencil')
        draw(page, card, wave(middle=80, high=30), start=4000)
        draw(page, card, [(240., 30.), (240., 240.)], eraser=True, start=8000)
        layer = card.stored_layer()
        ids = [stroke['id'] for stroke in strokes(card)]
        assert len(ids) == 3
        assert_same(all_painters(graph(tmp_path, layer), 200, FILM_PAINTERS), mean=.6)
        path = save_project(page.project, tmp_path / 'drawn.2byteproj')
    ps.forget()
    with opened(path, monkeypatch) as page:
        found = next(one for track in page.project.video_tracks for one in track.clips if cp.has_paint(one.effects))
        again = cp.layer_of(found.effects)
        assert again == layer
        assert [stroke['id'] for stroke in ps.get_strokes(again['doc']['drawings'][0]['strokes'])] == ids


def test_the_overlay_and_the_composed_picture_agree(tmp_path, monkeypatch):
    """Pen up: what replaces the stroke shown over the picture is the same picture."""
    with paint_page(tmp_path, monkeypatch) as (page, card):
        scene, show = page.video_compositor, card.editor.show
        monkeypatch.setattr(show, 'mirrored', lambda: False)
        draw(page, card, wave(middle=230, high=10))             # from here on the film is in the composed picture
        for _ in range(100):
            QTest.qWait(50)
            if scene._rendered_frames is not None and not scene._rendered_frames[0].isNull():
                break
        assert not scene._rendered_frames[0].isNull()
        draw(page, card, wave(middle=110), start=5000, lift=False)
        card.editor.buffer.flush()
        before, stroke = scene._rendered_frames[0].copy(), show.picture.copy()
        pen(page, LIFT, at(card, 420, 110), time=5400)
        assert not show.strokes and not stroke.isNull()         # both are painted in the same turn here
        QTest.qWait(80)
        after = scene._rendered_frames[0]
        assert not after.isNull()

        both = QImage(before)
        painter = QPainter(both)
        painter.drawImage(both.rect(), stroke)
        painter.end()
        shown, composed, start = rgb_of(both), rgb_of(after), rgb_of(before)
        difference = np.abs(shown - composed)
        assert (np.abs(composed - start).max(axis=2) > 40).sum() > 1000
        assert difference.mean() < .5, float(difference.mean())
        assert np.percentile(difference, 99.5) <= 24, float(np.percentile(difference, 99.5))
        shot(card.card, 'card-pen')


def test_a_stroke_does_not_open_the_film_anew(tmp_path, monkeypatch):
    """A changed composition is sought again, which pauses a playing film. A stroke only redraws the picture,
    and so does taking it back and putting it back."""
    with paint_page(tmp_path, monkeypatch) as (page, card):
        sought, shown = [], []
        seek = page._sync_multitrack_preview_at

        def asked(*args, **kwargs):             # by an edit; the page's own opening may still ask on a slow machine
            frames = [frame.name for frame in traceback.extract_stack()]
            return sought.append(frames[-6:]) if '_dispatch_state_delta' in frames else seek(*args, **kwargs)
        monkeypatch.setattr(page, '_sync_multitrack_preview_at', asked)
        real = page._sync_video_compositor
        monkeypatch.setattr(page, '_sync_video_compositor', lambda *args, **kwargs: (shown.append(args), real(*args, **kwargs))[1])
        draw(page, card)
        assert len(strokes(card)) == 1 and shown
        card.chosen = frozenset({strokes(card)[0]['id']})
        for step, left in ((page.undo_stack.undo, 0), (page.undo_stack.redo, 1)):
            shown.clear()
            step()
            QTest.qWait(30)
            assert len(strokes(card)) == left and shown
            assert not card.chosen                  # the card followed: the stroke it had chosen is gone
        assert not sought
